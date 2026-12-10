"""Site channel inventory end to end (ADR-026 §4.4, §5, §6; ADR-016 §5.1 C6).

Every test goes through the production paths: ``run_cold_run_upload`` with
``persist_db`` (upload trigger), ``run_daily_refresh_once`` (daily trigger) and
the read API ``GET /api/greenhouses/{id}/channels`` and ``.../channels/events``.
Variant CSVs are derived in ``tmp_path`` from ``native_july_clearsky.csv``
(7 days at 5 minutes, Connext header, no CO2 column).
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any, AsyncIterator, Callable

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.api.services import site_inventory_daily as daily_mod
from src.api.services.cold_run_upload import run_cold_run_upload
from src.config import SITE_INVENTORY_DAILY_WINDOW_HOURS
from src.db.models import Base, RawReading, SiteChannelEvent
from src.db.session import get_db
from src.vendors.csv_adapter import CSVAdapter
from tests.api.test_anomaly_episode_persistence import _mock_detector

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "native_july_clearsky.csv"

TENANT = "inv_e2e_tenant"
GH = "inv_e2e_gh"
OTHER_TENANT = "inv_e2e_other"
KEY = {"X-API-Key": "inv-e2e-secret"}
OTHER_KEY = {"X-API-Key": "inv-e2e-other-secret"}

TS_FMT = "%d.%m.%Y %H:%M"
TEMP_COL = "Measured Greenhouse Temp"
HUM_COL = "Measured Relative Humidity"
FIXTURE_START = dt.datetime(2026, 7, 1, 0, 0, tzinfo=dt.timezone.utc)


# --------------------------------------------------------------------------- #
# CSV variants
# --------------------------------------------------------------------------- #


def _read_fixture() -> tuple[list[str], list[list[str]]]:
    lines = [ln for ln in FIXTURE.read_text(encoding="utf-8").splitlines() if ln.strip()]
    header = lines[0].split(";")
    rows = [ln.split(";") for ln in lines[1:]]
    assert header[0] == "Timestamp" and len(rows) > 2000
    return header, rows


def _col(header: list[str], prefix: str) -> int:
    matches = [i for i, h in enumerate(header) if h.startswith(prefix)]
    assert len(matches) == 1, (prefix, header)
    return matches[0]


def _variant(
    tmp_path: Path,
    name: str,
    *,
    shift_days: int = 0,
    constant: dict[str, str] | None = None,
    extra: dict[str, str] | None = None,
    keep: list[str] | None = None,
    rows: int | None = None,
) -> Path:
    """Write a variant of the fixture: shifted, columns frozen, added or kept.

    ``rows`` keeps only the first N data rows of the fixture.
    """
    header, data = _read_fixture()
    if rows is not None:
        assert 0 < rows <= len(data), rows
        data = data[:rows]
    for prefix, value in (constant or {}).items():
        idx = _col(header, prefix)
        for r in data:
            r[idx] = value
    if shift_days:
        delta = dt.timedelta(days=shift_days)
        for r in data:
            r[0] = (dt.datetime.strptime(r[0], TS_FMT) + delta).strftime(TS_FMT)
    for col, value in (extra or {}).items():
        header = header + [col]
        data = [r + [value] for r in data]
    if keep is not None:
        idxs = [0] + [_col(header, p) for p in keep]
        header = [header[i] for i in idxs]
        data = [[r[i] for i in idxs] for r in data]
    path = tmp_path / name
    path.write_text(
        "\n".join([";".join(header)] + [";".join(r) for r in data]) + "\n",
        encoding="utf-8",
    )
    return path


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #


@pytest.fixture(autouse=True)
def _inventory_enabled(monkeypatch):
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)


@pytest_asyncio.fixture
async def factory(monkeypatch) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """One shared in-memory DB for the upload, the daily refresh and the API."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    fac = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(daily_mod, "AsyncSessionLocal", fac)
    yield fac
    await engine.dispose()


@pytest_asyncio.fixture
async def client(factory, monkeypatch) -> AsyncIterator[httpx.AsyncClient]:
    async def override_get_db():
        async with factory() as s:
            yield s

    monkeypatch.setattr("src.config.AUTH_ENABLED", True)
    monkeypatch.setattr("src.api.auth.AUTH_ENABLED", True)
    clear_test_api_keys()
    register_test_api_key(TENANT, KEY["X-API-Key"])
    register_test_api_key(OTHER_TENANT, OTHER_KEY["X-API-Key"])
    app.dependency_overrides[get_db] = override_get_db
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
    finally:
        app.dependency_overrides.pop(get_db, None)
        clear_test_api_keys()


async def _upload(factory: Callable[[], AsyncSession], path: Path) -> None:
    adapter = CSVAdapter({"filepath": str(path)})
    adapter.connect()
    async with factory() as db:
        response, _ = await run_cold_run_upload(
            tmp_path=str(path),
            adapter=adapter,
            detector=_mock_detector(),
            tenant_id=TENANT,
            greenhouse_id=GH,
            chunk_size=500,
            persist_db=db,
        )
        await db.commit()
    assert response.data_persisted is True


async def _channels(client: httpx.AsyncClient) -> dict[str, dict[str, Any]]:
    r = await client.get(
        f"/api/greenhouses/{GH}/channels", params={"tenant_id": TENANT}, headers=KEY
    )
    assert r.status_code == 200, r.text
    channels = r.json()["channels"]
    assert channels, "inventory is empty"
    return {c["channel_key"]: c for c in channels}


async def _events(
    client: httpx.AsyncClient, channel_key: str | None = None
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"tenant_id": TENANT, "limit": 1000}
    if channel_key is not None:
        params["channel_key"] = channel_key
    r = await client.get(
        f"/api/greenhouses/{GH}/channels/events", params=params, headers=KEY
    )
    assert r.status_code == 200, r.text
    return r.json()["events"]


async def _event_count(factory) -> int:
    async with factory() as db:
        return int((await db.execute(select(func.count(SiteChannelEvent.id)))).scalar_one())


def _status_map(channels: dict[str, dict[str, Any]]) -> dict[str, tuple[Any, Any]]:
    return {k: (c["status"], c["status_reason"]) for k, c in channels.items()}


def _assert_only_first_declaration(
    events: list[dict[str, Any]], channel_key: str, status: str
) -> None:
    """The channel's history is exactly its first declaration from an upload."""
    assert len(events) == 1, events
    (event,) = events
    assert event["channel_key"] == channel_key
    assert event["trigger"] == "upload"
    assert event["old_status"] is None
    assert event["new_status"] == status


async def _insert_temperature_only_rows(factory, now: dt.datetime) -> int:
    """26 h of non-synthetic raw rows at 5 min ending at ``now``, temperature only."""
    step = dt.timedelta(minutes=5)
    ts = now - dt.timedelta(hours=26) + step
    rows = []
    i = 0
    while ts <= now:
        rows.append(
            RawReading(
                tenant_id=TENANT,
                greenhouse_id=GH,
                timestamp=ts,
                source="csv_upload",
                data={"temperature": 18.0 + (i % 37) * 0.1},
            )
        )
        ts += step
        i += 1
    async with factory() as db:
        db.add_all(rows)
        await db.commit()
    return len(rows)


# --------------------------------------------------------------------------- #
# Tests
# --------------------------------------------------------------------------- #


async def test_clearsky_upload_inventory_via_api(factory, client) -> None:
    await _upload(factory, FIXTURE)
    ch = await _channels(client)
    assert ch["temperature"]["status"] == "measured"
    assert ch["humidity"]["status"] == "measured"
    assert ch["co2"]["status"] == "imputed"
    # ADR-038 §2: light is a measured weather channel.
    assert ch["light"]["status"] == "measured"
    assert ch["light"]["role"] == "exogenous_weather"
    assert ch["light"]["quantity"] == "global_radiation"
    assert ch["outdoor_temp"]["status"] == "measured"
    assert ch["outdoor_temp"]["role"] == "exogenous_weather"
    # ADR-034 §2: the Connext plant temperature has a role and is classified by its data.
    assert ch["measured_plant_temp"]["role"] == "indoor_sensor"
    assert ch["measured_plant_temp"]["quantity"] == "canopy_temperature"
    assert ch["measured_plant_temp"]["status"] == "measured"
    # Every declaration is a first event from the upload trigger.
    events = await _events(client)
    first = [e for e in events if e["channel_key"] == "temperature"]
    assert len(first) == 1
    assert first[0]["old_status"] is None and first[0]["new_status"] == "measured"
    assert first[0]["trigger"] == "upload"


async def test_placeholder_co2_column(factory, client, tmp_path) -> None:
    """ADR-016 §5.1 C6a: a constant CO2 column is a placeholder, not data."""
    path = _variant(tmp_path, "co2_400.csv", extra={"CO2 (ppm)": "400"})
    await _upload(factory, path)
    ch = await _channels(client)
    assert ch["co2"]["status"] == "placeholder"
    assert ch["co2"]["status"] not in ("imputed", "measured")
    assert ch["co2"]["metrics"]["distinct_values"] == 1
    assert ch["co2"]["metrics"]["mode_value"] == 400.0
    # The other channels are unaffected by the extra column.
    assert ch["temperature"]["status"] == "measured"


async def test_frozen_temperature_becomes_suspect(factory, client, tmp_path) -> None:
    await _upload(factory, FIXTURE)
    assert (await _channels(client))["temperature"]["status"] == "measured"

    frozen = _variant(tmp_path, "frozen.csv", shift_days=7, constant={TEMP_COL: "21"})
    await _upload(factory, frozen)
    ch = await _channels(client)
    assert ch["temperature"]["status"] == "suspect"
    assert ch["temperature"]["status_reason"] == "check:placeholder"
    # A channel that kept varying stays measured.
    assert ch["humidity"]["status"] == "measured"

    events = await _events(client, "temperature")
    assert [(e["old_status"], e["new_status"]) for e in events] == [
        ("measured", "suspect"),
        (None, "measured"),
    ]
    assert events[0]["trigger"] == "upload"
    assert events[0]["reason"] == "check:placeholder"
    assert events[1]["old_status"] is None
    assert all(e["channel_key"] == "temperature" for e in events)


async def test_recovery_after_suspect(factory, client, tmp_path) -> None:
    await _upload(factory, FIXTURE)
    await _upload(
        factory, _variant(tmp_path, "frozen.csv", shift_days=7, constant={TEMP_COL: "21"})
    )
    assert (await _channels(client))["temperature"]["status"] == "suspect"

    await _upload(factory, _variant(tmp_path, "recovered.csv", shift_days=14))
    ch = await _channels(client)
    assert ch["temperature"]["status"] == "measured"
    assert ch["temperature"]["status_reason"] == "recovered"

    events = await _events(client, "temperature")
    assert [(e["old_status"], e["new_status"], e["reason"]) for e in events] == [
        ("suspect", "measured", "recovered"),
        ("measured", "suspect", "check:placeholder"),
        (None, "measured", None),
    ]
    assert events[0]["trigger"] == "upload"


async def test_daily_refresh_flags_silent_channel(factory, client) -> None:
    await _upload(factory, FIXTURE)
    before = await _channels(client)
    assert before["temperature"]["status"] == "measured"
    assert before["humidity"]["status"] == "measured"

    now = dt.datetime(2026, 8, 1, 12, 0, tzinfo=dt.timezone.utc)
    start = now - dt.timedelta(hours=26)
    step = dt.timedelta(minutes=5)
    rows = []
    ts = start + step
    i = 0
    while ts <= now:
        rows.append(
            RawReading(
                tenant_id=TENANT,
                greenhouse_id=GH,
                timestamp=ts,
                source="csv_upload",
                data={"temperature": 18.0 + (i % 37) * 0.1},
            )
        )
        ts += step
        i += 1
    assert len(rows) == 26 * 12
    async with factory() as db:
        db.add_all(rows)
        await db.commit()

    events_before = await _event_count(factory)
    assert await daily_mod.run_daily_refresh_once(now) == 1

    ch = await _channels(client)
    assert ch["humidity"]["status"] == "suspect"
    assert ch["humidity"]["status_reason"] == "check:sparse"
    assert ch["temperature"]["status"] == "measured"

    hum_events = await _events(client, "humidity")
    assert hum_events[0]["old_status"] == "measured"
    assert hum_events[0]["new_status"] == "suspect"
    assert hum_events[0]["trigger"] == "daily"
    temp_events = await _events(client, "temperature")
    assert [e["trigger"] for e in temp_events] == ["upload"]
    assert await _event_count(factory) > events_before

    # ADR-028 §2: an absent ``imputed`` channel is not touched by the daily run.
    assert ch["co2"]["status"] == "imputed"
    _assert_only_first_declaration(await _events(client, "co2"), "co2", "imputed")


async def test_daily_refresh_ignores_upload_only_site(factory, client) -> None:
    await _upload(factory, FIXTURE)
    before = _status_map(await _channels(client))
    events_before = await _event_count(factory)
    assert events_before > 0

    # The site is listed as active (its upload rows lie after ``since``) but no
    # raw row falls inside the daily window [now - 26 h, now]: the window ends
    # one hour before the uploaded file starts.
    now = FIXTURE_START - dt.timedelta(hours=1)
    async with factory() as db:
        scopes = await daily_mod.list_active_scopes(
            db, since=now - dt.timedelta(hours=SITE_INVENTORY_DAILY_WINDOW_HOURS)
        )
    assert scopes == [(TENANT, GH)]
    assert await daily_mod.run_daily_refresh_once(now) == 1

    # And with no raw row after the window start at all.
    later = FIXTURE_START + dt.timedelta(days=60)
    assert await daily_mod.run_daily_refresh_once(later) == 0

    assert _status_map(await _channels(client)) == before
    assert await _event_count(factory) == events_before
    assert all(e["trigger"] == "upload" for e in await _events(client))


async def test_other_tenant_cannot_read_inventory(factory, client) -> None:
    await _upload(factory, FIXTURE)
    assert "temperature" in await _channels(client)
    assert any(e["channel_key"] == "temperature" for e in await _events(client))

    for path in (f"/api/greenhouses/{GH}/channels", f"/api/greenhouses/{GH}/channels/events"):
        r = await client.get(path, params={"tenant_id": TENANT}, headers=OTHER_KEY)
        assert r.status_code in (401, 403), (path, r.status_code, r.text)
        assert "temperature" not in r.text
        # No key at all is refused too.
        r = await client.get(path, params={"tenant_id": TENANT})
        assert r.status_code in (401, 403), (path, r.status_code)
        # The other tenant's own scope holds nothing of this site.
        r = await client.get(path, params={"tenant_id": OTHER_TENANT}, headers=OTHER_KEY)
        assert r.status_code == 200
        assert "temperature" not in r.text


async def test_partial_file_leaves_other_channels(factory, client, tmp_path) -> None:
    await _upload(factory, FIXTURE)
    before = await _channels(client)
    weather = ("outdoor_temp", "wind_speed")
    for key in weather:
        assert before[key]["status"] == "measured"
    weather_events_before = {k: await _events(client, k) for k in weather}
    for key in weather:
        assert len(weather_events_before[key]) == 1

    partial = _variant(tmp_path, "partial.csv", shift_days=7, keep=[TEMP_COL, HUM_COL])
    assert partial.read_text(encoding="utf-8").splitlines()[0].count(";") == 2
    await _upload(factory, partial)

    after = await _channels(client)
    for key in weather:
        assert after[key]["status"] == before[key]["status"]
        assert after[key]["status_reason"] == before[key]["status_reason"]
        assert after[key]["last_seen"] == before[key]["last_seen"]
        assert await _events(client, key) == weather_events_before[key]
    # The partial upload did reach the inventory for the channels it carries.
    assert after["temperature"]["last_seen"] != before["temperature"]["last_seen"]
    assert after["temperature"]["status"] == "measured"


async def test_one_day_file_is_decided_via_api(factory, client, tmp_path) -> None:
    """ADR-028 §1: 288 rows at 5 min span 24.0 h, so the first upload decides."""
    one_day = _variant(tmp_path, "one_day.csv", rows=288)
    data_lines = one_day.read_text(encoding="utf-8").splitlines()[1:]
    assert len(data_lines) == 288
    assert data_lines[0].startswith(FIXTURE_START.strftime(TS_FMT))
    assert data_lines[-1].startswith(
        (FIXTURE_START + dt.timedelta(minutes=5 * 287)).strftime(TS_FMT)
    )

    await _upload(factory, one_day)
    ch = await _channels(client)
    assert ch["temperature"]["status"] == "measured"
    assert ch["humidity"]["status"] == "measured"
    assert ch["co2"]["status"] == "imputed"
    for key in ("temperature", "humidity", "co2"):
        assert ch[key]["status"] != "calibrating", (key, ch[key])
    _assert_only_first_declaration(
        await _events(client, "temperature"), "temperature", "measured"
    )


async def test_one_day_placeholder_co2_via_api(factory, client, tmp_path) -> None:
    """ADR-016 §5.1 C6a for a site that exports one day at a time (ADR-028 §1)."""
    path = _variant(tmp_path, "one_day_co2_400.csv", rows=288, extra={"CO2 (ppm)": "400"})
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0].endswith(";CO2 (ppm)") and len(lines) == 289

    await _upload(factory, path)
    ch = await _channels(client)
    assert ch["co2"]["status"] == "placeholder"
    assert ch["co2"]["metrics"]["distinct_values"] == 1
    assert ch["co2"]["metrics"]["mode_value"] == 400.0
    assert ch["temperature"]["status"] == "measured"
    _assert_only_first_declaration(await _events(client, "co2"), "co2", "placeholder")


async def test_daily_refresh_keeps_imputed_channel(factory, client, tmp_path) -> None:
    """ADR-028 §2: daily runs and later uploads leave an absent imputed channel alone."""

    async def check_untouched(step: str) -> None:
        ch = await _channels(client)
        assert ch["co2"]["status"] == "imputed", (step, ch["co2"])
        _assert_only_first_declaration(await _events(client, "co2"), "co2", "imputed")
        daily = [
            e
            for e in await _events(client)
            if e["trigger"] == "daily" and e["channel_key"] in ("co2",)
        ]
        assert daily == [], (step, daily)

    await _upload(factory, FIXTURE)
    before = await _channels(client)
    assert before["light"]["status"] == "measured"  # ADR-038 §2
    await check_untouched("upload")

    now = dt.datetime(2026, 8, 1, 12, 0, tzinfo=dt.timezone.utc)
    assert await _insert_temperature_only_rows(factory, now) == 26 * 12
    events_before = await _event_count(factory)
    assert await daily_mod.run_daily_refresh_once(now) == 1
    # The daily run did act on this scope: humidity (measured, absent) is flagged.
    after_daily = await _channels(client)
    assert after_daily["humidity"]["status"] == "suspect"
    assert await _event_count(factory) > events_before
    await check_untouched("daily")

    await _upload(factory, _variant(tmp_path, "shifted.csv", shift_days=7))
    await check_untouched("second upload")

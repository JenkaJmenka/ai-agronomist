"""GET /api/anomalies/episodes/{episode_id}/detector-series (ADR-099 D5).

The detector is the registry's real RedundantPairCheck with hand-built stored
params, so its own ``residual_view`` runs on readings seeded into
``raw_readings``. Channel keys are made up.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import math
from typing import Any, AsyncIterator, Generator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.api.schemas.detector_evidence import DetectorSeriesResponse
from src.api.services import detector_evidence_service as svc
from src.db.models import AnomalyEpisodeRecord, Base, RawReading, SiteDetector, SiteDetectorEpisode
from src.db.session import get_db
from src.models.site_detection.pair_checks import RedundantPairCheck
from src.models.site_detection.registry import registered_detectors
from src.models.site_detection.stuck_tolerant import StuckTolerantDetector

UTC = dt.timezone.utc
TENANT = "tenant_series_api"
OTHER_TENANT = "other_tenant_series"
GH = "gh_series_api"
OTHER_GH = "gh_series_api_other"
KEY = {"X-API-Key": "secret-series"}
OTHER_KEY = {"X-API-Key": "secret-series-other"}
PARAMS = {"tenant_id": TENANT, "greenhouse_id": GH}
T0 = dt.datetime(2026, 9, 1, 12, 0, tzinfo=UTC)
HOUR = dt.timedelta(hours=1)
STEP = dt.timedelta(minutes=10)
REC_ID = "rec-series-1"
CH_A, CH_B = "zz1", "zz2"
BINDING = "zz1|zz2"
CALIBRATED_TO = dt.datetime(2026, 8, 24, tzinfo=UTC)
# Seeded readings: T0 - 6 h .. T0 + 9 h every 10 minutes.
SEED_START = T0 - 6 * HOUR
SEED_N = 91
K = 2.5


def _kind(cls: type) -> Any:
    for det in registered_detectors():
        if isinstance(det, cls):
            return det
    pytest.fail(f"{cls.__name__} is not registered")


PAIR = _kind(RedundantPairCheck)
STUCK = _kind(StuckTolerantDetector)


def _centre(h: int) -> float:
    return 0.1 * h - 0.4


def _scale(h: int) -> float:
    return 0.5 + 0.05 * h


def _params(**over: Any) -> dict[str, Any]:
    params: dict[str, Any] = {
        "usable": True,
        "k": K,
        "window_minutes": 30.0,
        "share": 0.5,
        "hour_scale": {
            "centre": {str(h): _centre(h) for h in range(24)},
            "scale": {str(h): _scale(h) for h in range(24)},
        },
    }
    params.update(over)
    return params


def _a(i: int) -> float:
    return 20.0 + 0.01 * i + (i % 7) * 0.3


def _b(i: int) -> float:
    return 19.0 + 0.02 * i


def _ts(i: int) -> dt.datetime:
    return SEED_START + i * STEP


def _readings(
    *, gh: str = GH, tenant: str = TENANT, offset: float = 0.0, shift: dt.timedelta = dt.timedelta(0)
) -> list[RawReading]:
    return [
        RawReading(
            tenant_id=tenant, greenhouse_id=gh, timestamp=_ts(i) + shift, source="csv",
            data={CH_A: _a(i) + offset, CH_B: _b(i)},
        )
        for i in range(SEED_N)
    ]


def _rec(rec_id: str = REC_ID, *, gh: str = GH, tenant: str = TENANT) -> AnomalyEpisodeRecord:
    return AnomalyEpisodeRecord(
        id=rec_id, tenant_id=tenant, greenhouse_id=gh, channel=f"{CH_A}-{rec_id}", detector="zz_kind",
        fault_type="zz_fault", onset_ts=T0, end_ts=T0 + 5 * HOUR, detected_ts=T0,
        severity="warning", is_ongoing=False, path="upload", channels=[CH_A], detectors=["zz_kind"],
    )


def _site(
    *,
    linked: str = REC_ID,
    detector_id: str = PAIR.detector_id,
    onset: dt.datetime = T0,
    end: dt.datetime | None = T0 + 3 * HOUR,
    gh: str = GH,
    tenant: str = TENANT,
    site_id: str | None = None,
) -> SiteDetectorEpisode:
    return SiteDetectorEpisode(
        id=site_id or f"sde-{linked}", tenant_id=tenant, greenhouse_id=gh, detector_id=detector_id,
        binding_key=BINDING, channel=CH_A, channels=[CH_A, CH_B], mode="alert", onset_ts=onset,
        detected_ts=onset + HOUR, end_ts=end, is_ongoing=end is None, evidence={"k": K},
        trigger="upload", anomaly_episode_id=linked,
    )


def _detector_row(
    *, params: Any = None, gh: str = GH, tenant: str = TENANT, detector_id: str = PAIR.detector_id
) -> SiteDetector:
    return SiteDetector(
        tenant_id=tenant, greenhouse_id=gh, detector_id=detector_id, binding_key=BINDING,
        channels=[CH_A, CH_B], state="shadow", params=_params() if params is None else params,
        calibrated_from=CALIBRATED_TO - 28 * 24 * HOUR, calibrated_to=CALIBRATED_TO,
    )


@pytest_asyncio.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        yield s
    await engine.dispose()


@pytest.fixture
def client(session, monkeypatch) -> Generator[TestClient, None, None]:
    async def override_get_db():
        yield session

    monkeypatch.setattr("src.config.AUTH_ENABLED", True)
    monkeypatch.setattr("src.api.auth.AUTH_ENABLED", True)
    clear_test_api_keys()
    register_test_api_key(TENANT, "secret-series")
    register_test_api_key(OTHER_TENANT, "secret-series-other")
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    clear_test_api_keys()


def _url(episode_id: str) -> str:
    return f"/api/anomalies/episodes/{episode_id}/detector-series"


def _parse(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s)


def _iso(ts: dt.datetime) -> str:
    return ts.isoformat()


def _get(client: TestClient, episode_id: str = REC_ID, **params: str) -> dict[str, Any]:
    r = client.get(_url(episode_id), params={**PARAMS, **params}, headers=KEY)
    assert r.status_code == 200, r.text
    body = r.json()
    DetectorSeriesResponse.model_validate(body)
    return body


async def _seed(session: AsyncSession, *extra: Any) -> None:
    session.add_all([*_readings(), _rec(), _site(), _detector_row(), *extra])
    await session.commit()


def _index_of(ts: dt.datetime) -> int:
    i, rem = divmod(ts - SEED_START, STEP)
    assert rem == dt.timedelta(0)
    return i


def _seeded_between(lo: dt.datetime, hi: dt.datetime) -> list[dt.datetime]:
    return [_ts(i) for i in range(SEED_N) if lo <= _ts(i) <= hi]


@pytest.mark.asyncio
async def test_series_returns_the_residual_and_band_of_the_bound_channels(session, client) -> None:
    await _seed(session)
    body = _get(client)

    assert body["available"] is True
    assert body["reason"] is None
    assert body["episode_id"] == REC_ID
    assert body["detector_id"] == PAIR.detector_id
    assert body["channels"] == [CH_A, CH_B]
    assert body["k"] == K
    assert body["residual_description"] == PAIR.residual_formula
    assert body["residual_description"]
    assert _parse(body["onset_ts"]) == T0
    assert _parse(body["detected_ts"]) == T0 + HOUR
    assert _parse(body["end_ts"]) == T0 + 3 * HOUR
    assert body["is_ongoing"] is False
    assert body["band_source"] == "current_calibration"
    assert _parse(body["calibrated_to"]) == CALIBRATED_TO
    assert body["downsampled"] is False

    points = body["points"]
    assert len(points) == len(_seeded_between(T0 - 1.5 * HOUR, T0 + 4.5 * HOUR)) > 20
    hours_seen = set()
    for p in points:
        ts = _parse(p["ts"])
        assert ts.utcoffset() == dt.timedelta(0)
        i = _index_of(ts)
        h = ts.astimezone(UTC).hour
        hours_seen.add(h)
        assert p["residual"] == pytest.approx(_a(i) - _b(i), abs=1e-9)
        assert p["centre"] == pytest.approx(_centre(h), abs=1e-9)
        assert p["lower"] == pytest.approx(_centre(h) - K * _scale(h), abs=1e-9)
        assert p["upper"] == pytest.approx(_centre(h) + K * _scale(h), abs=1e-9)
    # The band follows the UTC hour: several hours with different scales are covered.
    assert len(hours_seen) >= 5


@pytest.mark.asyncio
async def test_series_default_window_is_the_padded_episode_span(session, client) -> None:
    # Long episode (3 h): pad = half the duration (1.5 h).
    # Short episode (40 min): half is 20 min, so pad = one hour.
    await _seed(
        session,
        _rec("rec-short"),
        _site(linked="rec-short", onset=T0 + 2 * HOUR, end=T0 + 2 * HOUR + 40 * dt.timedelta(minutes=1)),
    )

    long_body = _get(client)
    lo, hi = T0 - 1.5 * HOUR, T0 + 4.5 * HOUR
    assert _parse(long_body["window_start"]) == lo
    assert _parse(long_body["window_end"]) == hi
    assert long_body["window_clamped"] is False
    assert [_parse(p["ts"]) for p in long_body["points"]] == _seeded_between(lo, hi)

    short_body = _get(client, "rec-short")
    lo, hi = T0 + HOUR, T0 + 3 * HOUR + 40 * dt.timedelta(minutes=1)
    assert _parse(short_body["window_start"]) == lo
    assert _parse(short_body["window_end"]) == hi
    assert [_parse(p["ts"]) for p in short_body["points"]] == _seeded_between(lo, hi)


@pytest.mark.asyncio
async def test_series_end_of_the_window_is_inclusive(session, client) -> None:
    await _seed(session)
    body = _get(client, start=_iso(T0), end=_iso(T0 + HOUR))
    stamps = [_parse(p["ts"]) for p in body["points"]]
    assert stamps[0] == T0
    assert stamps[-1] == T0 + HOUR
    assert stamps == _seeded_between(T0, T0 + HOUR)
    assert _parse(body["window_start"]) == T0
    assert _parse(body["window_end"]) == T0 + HOUR


@pytest.mark.asyncio
async def test_series_cuts_a_window_longer_than_the_limit(session, client, monkeypatch) -> None:
    monkeypatch.setattr(svc, "SERIES_MAX_SPAN_DAYS", 1)
    await _seed(session)
    body = _get(client, start=_iso(T0 - 5 * 24 * HOUR), end=_iso(T0 + 5 * 24 * HOUR))

    assert body["window_clamped"] is True
    lo, hi = _parse(body["window_start"]), _parse(body["window_end"])
    assert hi - lo == dt.timedelta(days=1)
    # Centred on the middle of the episode (onset T0, end T0 + 3 h).
    assert lo + (hi - lo) / 2 == T0 + 1.5 * HOUR
    assert lo <= T0 and hi >= T0 + 3 * HOUR
    stamps = [_parse(p["ts"]) for p in body["points"]]
    assert stamps == _seeded_between(lo, hi)


@pytest.mark.asyncio
async def test_series_thins_more_rows_than_the_limit(session, client, monkeypatch) -> None:
    limit = 5
    monkeypatch.setattr(svc, "SERIES_MAX_POINTS", limit)
    await _seed(session)
    body = _get(client)

    full = _seeded_between(T0 - 1.5 * HOUR, T0 + 4.5 * HOUR)
    assert len(full) == 37
    stamps = [_parse(p["ts"]) for p in body["points"]]
    assert body["downsampled"] is True
    assert len(stamps) <= limit + 1
    assert stamps[-1] == full[-1]
    assert stamps == sorted(stamps) and len(set(stamps)) == len(stamps)
    # Every 8th row (ceil(37 / 5)) and the last one.
    assert stamps == full[::8] + [full[-1]]


@pytest.mark.asyncio
async def test_series_non_finite_values_are_null(session, client) -> None:
    session.add_all([_rec(), _site(), _detector_row()])
    gap_i = _index_of(T0 + HOUR)
    rows = _readings()
    rows[gap_i].data = {CH_A: _a(gap_i)}  # CH_B missing at T0 + 1 h
    session.add_all(rows)
    await session.commit()

    r = client.get(_url(REC_ID), params=PARAMS, headers=KEY)
    assert r.status_code == 200, r.text

    def _reject(token: str) -> None:
        raise AssertionError(f"non-JSON constant {token}")

    body = json.loads(r.text, parse_constant=_reject)
    DetectorSeriesResponse.model_validate(body)
    by_ts = {_parse(p["ts"]): p for p in body["points"]}
    gap = by_ts[T0 + HOUR]
    assert gap["residual"] is None
    h = (T0 + HOUR).hour
    assert gap["centre"] == pytest.approx(_centre(h))
    neighbour = by_ts[T0 + HOUR + STEP]
    assert neighbour["residual"] == pytest.approx(_a(gap_i + 1) - _b(gap_i + 1))


@pytest.mark.asyncio
async def test_series_unavailable_reasons(session, client) -> None:
    quiet_onset = T0 + 30 * 24 * HOUR  # no reading near it
    session.add_all([
        *_readings(),
        # no site row
        _rec("rec-none"),
        # a site row of the stuck_tolerant kind (no difference view)
        _rec("rec-stuck"),
        _site(linked="rec-stuck", detector_id=STUCK.detector_id),
        _detector_row(detector_id=STUCK.detector_id, params={"dwell_width": 0.5}),
        # a pair site row without a site_detectors row (added later, unusable, then not a dict)
        _rec("rec-norow"),
        _site(linked="rec-norow", site_id="sde-norow", onset=T0 + HOUR),
        # a pair site row with no reading in its window
        _rec("rec-quiet"),
        _site(linked="rec-quiet", onset=quiet_onset, end=quiet_onset + 2 * HOUR),
    ])
    await session.commit()

    def _unavailable(rec_id: str, reason: str) -> dict[str, Any]:
        body = _get(client, rec_id)
        assert body["available"] is False
        assert body["reason"] == reason
        assert body["points"] == []
        assert body["band_source"] == "current_calibration"
        assert body["episode_id"] == rec_id
        return body

    none_body = _unavailable("rec-none", "no_site_detector_episode")
    assert none_body["onset_ts"] is None

    stuck_body = _unavailable("rec-stuck", "no_difference_view")
    assert _parse(stuck_body["onset_ts"]) == T0

    norow_body = _unavailable("rec-norow", "no_params")
    assert _parse(norow_body["onset_ts"]) == T0 + HOUR
    assert norow_body["calibrated_to"] is None

    # A site_detectors row whose params are unusable: the view draws nothing.
    session.add(_detector_row(params={"usable": False, "reason": "zz calibrating"}))
    await session.commit()
    unusable = _unavailable("rec-norow", "no_params")
    assert _parse(unusable["calibrated_to"]) == CALIBRATED_TO

    # Params that are not a dict.
    row = await session.get(SiteDetector, (TENANT, GH, PAIR.detector_id, BINDING))
    row.params = ["zz"]
    await session.commit()
    _unavailable("rec-norow", "no_params")

    row.params = _params()
    await session.commit()
    quiet = _unavailable("rec-quiet", "no_readings")
    assert _parse(quiet["onset_ts"]) == quiet_onset
    # With the same usable params, an episode over readings is available.
    assert _get(client, "rec-norow")["available"] is True


@pytest.mark.asyncio
async def test_series_reads_only_the_scope_of_the_request(session, client) -> None:
    off_grid = dt.timedelta(minutes=5)
    session.add_all([
        # Same keys in another greenhouse and another tenant: other values, off-grid stamps.
        *_readings(gh=OTHER_GH, offset=100.0, shift=off_grid),
        *_readings(tenant=OTHER_TENANT, offset=200.0, shift=2 * off_grid - dt.timedelta(minutes=3)),
        _detector_row(gh=OTHER_GH, params=_params(k=9.0)),
        _detector_row(tenant=OTHER_TENANT, params=_params(k=7.0)),
    ])
    await session.commit()
    await _seed(session)

    body = _get(client)
    assert body["available"] is True
    assert body["k"] == K
    stamps = [_parse(p["ts"]) for p in body["points"]]
    assert stamps == _seeded_between(T0 - 1.5 * HOUR, T0 + 4.5 * HOUR)
    for p in body["points"]:
        i = _index_of(_parse(p["ts"]))
        assert p["residual"] == pytest.approx(_a(i) - _b(i), abs=1e-9)


@pytest.mark.asyncio
async def test_series_404_and_auth(session, client) -> None:
    await _seed(session)
    session.add_all([
        _rec("rec-other-gh", gh=OTHER_GH),
        _site(linked="rec-other-gh", gh=OTHER_GH),
        _rec("rec-other-tenant", tenant=OTHER_TENANT),
        _site(linked="rec-other-tenant", tenant=OTHER_TENANT),
    ])
    await session.commit()

    assert client.get(_url("rec-unknown"), params=PARAMS, headers=KEY).status_code == 404
    # A row of another greenhouse is not found under this greenhouse.
    assert client.get(_url("rec-other-gh"), params=PARAMS, headers=KEY).status_code == 404
    # The other greenhouse's own row is found there (no site_detectors row: no_params).
    assert _get(client, "rec-other-gh", greenhouse_id=OTHER_GH)["reason"] == "no_params"

    no_key = client.get(_url(REC_ID), params=PARAMS)
    assert no_key.status_code in (401, 403)
    other_key = client.get(_url(REC_ID), params=PARAMS, headers=OTHER_KEY)
    assert other_key.status_code in (401, 403)
    # Another tenant's key on its own tenant does not see this tenant's row.
    own = client.get(
        _url(REC_ID), params={"tenant_id": OTHER_TENANT, "greenhouse_id": GH}, headers=OTHER_KEY
    )
    assert own.status_code == 404
    # The happy path under the right key still answers.
    assert _get(client)["available"] is True


@pytest.mark.asyncio
async def test_series_rejects_a_half_or_reversed_window(session, client) -> None:
    await _seed(session)
    cases = [
        {"start": _iso(T0)},
        {"end": _iso(T0 + HOUR)},
        {"start": _iso(T0), "end": _iso(T0)},
        {"start": _iso(T0 + HOUR), "end": _iso(T0)},
    ]
    for extra in cases:
        r = client.get(_url(REC_ID), params={**PARAMS, **extra}, headers=KEY)
        assert r.status_code == 422, (extra, r.status_code, r.text)
    assert client.get(
        _url(REC_ID), params={**PARAMS, "start": _iso(T0), "end": _iso(T0 + HOUR)}, headers=KEY
    ).status_code == 200


@pytest.mark.asyncio
async def test_series_runs_the_view_off_the_event_loop(session, client, monkeypatch) -> None:
    await _seed(session)
    original = asyncio.to_thread
    calls: list[Any] = []

    async def recording(func, /, *args, **kwargs):
        calls.append(func)
        return await original(func, *args, **kwargs)

    monkeypatch.setattr(svc.asyncio, "to_thread", recording)
    body = _get(client)
    assert body["available"] is True

    view_calls = [
        f for f in calls
        if getattr(f, "__self__", None) is PAIR
        and getattr(f, "__func__", None) is type(PAIR).residual_view
    ]
    assert len(view_calls) == 1, calls

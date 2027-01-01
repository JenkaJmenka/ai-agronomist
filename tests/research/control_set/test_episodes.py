"""One plain upload into a scratch site, and the three episode tables normalised (ADR-102 D3, D4; task CS-2)."""

from __future__ import annotations

import asyncio
import copy
import datetime as dt
import os
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.db.models import (
    AnomalyEpisodeRecord,
    Base,
    DriftWatchEpisode,
    OperationalConfig,
    RawReading,
    SiteDetector,
    SiteDetectorEpisode,
)
from tests.api.test_fixture_a_stuck_contract import EXPECTED_ONSETS, FIXTURE_A
from tests.research.control_set import episodes as ep_mod
from tests.research.product.conftest import product_frame

TENANT = "research_cs_test"
GH = "research_cs_test_gh"
FILE_END = dt.datetime(2026, 3, 1, 0, 0, tzinfo=dt.timezone.utc)


def t(day: int, hour: int = 0, minute: int = 0) -> dt.datetime:
    return dt.datetime(2026, 2, day, hour, minute, tzinfo=dt.timezone.utc)


def iso(value: dt.datetime) -> str:
    return value.astimezone(dt.timezone.utc).isoformat()


def anomaly_row(*, id: str, channel: str, detector: str, onset: dt.datetime, end: dt.datetime,
                channels: list[str] | None = None, ongoing: bool = False, tenant: str = TENANT) -> AnomalyEpisodeRecord:
    return AnomalyEpisodeRecord(
        id=id, tenant_id=tenant, greenhouse_id=GH, channel=channel, channels=channels, detector=detector,
        fault_type="stuck", onset_ts=onset, end_ts=end, detected_ts=onset, severity="warning", is_ongoing=ongoing,
    )


def site_row(*, detector_id: str, mode: str, onset: dt.datetime, end: dt.datetime | None, channel: str | None = None,
             channels: list[str] | None = None, ongoing: bool = False, linked: str | None = None,
             binding: str = "b") -> SiteDetectorEpisode:
    return SiteDetectorEpisode(
        tenant_id=TENANT, greenhouse_id=GH, detector_id=detector_id, binding_key=binding, channel=channel,
        channels=channels, mode=mode, onset_ts=onset, end_ts=end, is_ongoing=ongoing, trigger="upload",
        anomaly_episode_id=linked,
    )


def drift_row(*, episode_id: str, target: str, first: dt.datetime, last: dt.datetime,
              onset: dt.datetime | None) -> DriftWatchEpisode:
    return DriftWatchEpisode(
        tenant_id=TENANT, greenhouse_id=GH, input_id="in", episode_id=episode_id, target_channel=target,
        direction="+", first_detected_ts=first, last_confirmed_ts=last, onset_estimate_ts=onset,
        input_status_at_detection="armed",
    )


def read_rows(tmp_path: Path, rows: list[Any], file_end: Any = FILE_END) -> tuple[list[dict], dict]:
    """Insert rows into an empty scratch database by hand and read them back through the module."""

    async def go() -> tuple[list[dict], dict]:
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'hand.sqlite'}")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            sessions = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
            async with sessions() as db:
                db.add_all(rows)
                await db.commit()
            async with sessions() as db:
                plain = await ep_mod.read_episodes(db, tenant_id=TENANT, greenhouse_id=GH, file_end=file_end)
                counted, counts = await ep_mod.read_episodes_counted(db, tenant_id=TENANT, greenhouse_id=GH,
                                                                     file_end=file_end)
            assert plain == counted
            return plain, counts
        finally:
            await engine.dispose()

    return asyncio.run(go())


# ---------------------------------------------------------------------------
# through the one upload
# ---------------------------------------------------------------------------


def test_fixture_a_gives_the_stuck_humidity_episodes_through_the_upload() -> None:
    result = ep_mod.run_upload(FIXTURE_A)
    episodes, meta = result["episodes"], result["meta"]
    stuck = [e for e in episodes if "stuck_fault" in e["sources"]]
    assert stuck, "fixture A must give stuck_fault episodes through the upload"
    assert [e["start"] for e in stuck if "humidity" in e["channels"]] == list(EXPECTED_ONSETS)
    assert all(e["channels"] == ["humidity"] for e in stuck)
    assert all(e["table"] == "anomaly_episodes" for e in stuck)
    assert meta["episodes_by_source"]["stuck_fault"] == len(EXPECTED_ONSETS)
    assert meta["raw_rows"] > 0 and meta["file_start"] == "2026-12-14T00:00:00+00:00"
    starts = [e["start"] for e in episodes]
    assert starts == sorted(starts)


def test_site_layer_runs_in_the_one_upload() -> None:
    frame = product_frame(weeks=tuple(range(7)))
    on = ep_mod.run_upload_frame(frame)
    assert on["meta"]["site_detector_bindings"] > 0
    assert on["episodes"], "the plain upload of the product frame must give episodes"
    off = ep_mod.run_upload_frame(frame, extra_env={"SITE_DETECTORS_ENABLED": "false"})
    assert off["meta"]["site_detector_bindings"] == 0
    assert not [e for e in off["episodes"] if e["table"] == "site_detector_episodes"]
    assert off["meta"]["rows_by_table"]["site_detector_episodes"] == 0


# ---------------------------------------------------------------------------
# rows inserted by hand
# ---------------------------------------------------------------------------


def test_linked_alert_row_is_one_episode(tmp_path: Path) -> None:
    rows = [
        anomaly_row(id="linked-1", channel="humidity", detector="stuck_tolerant", onset=t(2, 3), end=t(2, 9)),
        site_row(detector_id="stuck_tolerant", mode="alert", onset=t(2, 3), end=t(2, 9), channel="humidity",
                 linked="linked-1"),
        anomaly_row(id="free-1", channel="temperature", detector="noise", onset=t(4), end=t(4, 1)),
    ]
    episodes, counts = read_rows(tmp_path, rows)
    on_humidity = [e for e in episodes if e["channels"] == ["humidity"]]
    assert len(on_humidity) == 1
    assert on_humidity[0] == {"channels": ["humidity"], "start": iso(t(2, 3)), "end": iso(t(2, 9)),
                              "sources": ["stuck_tolerant"], "table": "site_detector_episodes", "mode": "alert",
                              "ongoing": False}
    # the unlinked anomaly_episodes row is still read
    assert [e["sources"] for e in episodes if e["table"] == "anomaly_episodes"] == [["noise"]]
    assert counts["dropped_linked_rows"] == 1
    assert counts["rows_by_table"] == {"anomaly_episodes": 2, "site_detector_episodes": 1, "drift_watch_episodes": 0}


def test_shadow_site_row_is_read_with_its_listed_channels(tmp_path: Path) -> None:
    rows = [
        site_row(detector_id="pair_air_canopy", mode="shadow", onset=t(3, 1), end=t(3, 5), channel="temperature",
                 channels=["temperature", "measured_plant_temp"], binding="temperature|measured_plant_temp"),
        site_row(detector_id="stuck_tolerant", mode="shadow", onset=t(3, 2), end=t(3, 4), channel="humidity",
                 channels=None, binding="humidity"),
    ]
    episodes, _ = read_rows(tmp_path, rows)
    assert episodes == [
        {"channels": ["temperature", "measured_plant_temp"], "start": iso(t(3, 1)), "end": iso(t(3, 5)),
         "sources": ["pair_air_canopy"], "table": "site_detector_episodes", "mode": "shadow", "ongoing": False},
        {"channels": ["humidity"], "start": iso(t(3, 2)), "end": iso(t(3, 4)),
         "sources": ["stuck_tolerant"], "table": "site_detector_episodes", "mode": "shadow", "ongoing": False},
    ]


def test_drift_row_starts_at_the_onset_estimate_or_the_first_detection(tmp_path: Path) -> None:
    rows = [
        drift_row(episode_id="d1", target="humidity", first=t(10), last=t(12), onset=t(8)),
        drift_row(episode_id="d2", target="temperature", first=t(11), last=t(13), onset=None),
    ]
    episodes, counts = read_rows(tmp_path, rows)
    assert [(e["channels"], e["start"], e["end"], e["sources"], e["table"], e["mode"]) for e in episodes] == [
        (["humidity"], iso(t(8)), iso(t(12)), ["drift_watch"], "drift_watch_episodes", None),
        (["temperature"], iso(t(11)), iso(t(13)), ["drift_watch"], "drift_watch_episodes", None),
    ]
    assert counts["episodes_by_source"] == {"drift_watch": 2}


def test_ongoing_rows_end_at_the_file_end(tmp_path: Path) -> None:
    rows = [
        anomaly_row(id="a-ongoing", channel="humidity", detector="stuck_fault", onset=t(5), end=t(5, 6),
                    ongoing=True),
        anomaly_row(id="a-closed", channel="humidity", detector="stuck_fault", onset=t(6), end=t(6, 6)),
        site_row(detector_id="stuck_tolerant", mode="shadow", onset=t(7), end=None, channel="temperature",
                 binding="temperature"),
        site_row(detector_id="stuck_tolerant", mode="alert", onset=t(8), end=t(8, 2), channel="temperature",
                 ongoing=True, binding="temperature"),
        site_row(detector_id="stuck_tolerant", mode="alert", onset=t(9), end=t(9, 2), channel="temperature",
                 binding="temperature"),
        # another tenant: never read
        anomaly_row(id="other", channel="humidity", detector="stuck_fault", onset=t(5), end=t(5, 6),
                    tenant="someone_else"),
    ]
    episodes, _ = read_rows(tmp_path, rows)
    ends = [(e["start"], e["end"], e["ongoing"]) for e in episodes]
    assert ends == [
        (iso(t(5)), iso(FILE_END), True),
        (iso(t(6)), iso(t(6, 6)), False),
        (iso(t(7)), iso(FILE_END), True),
        (iso(t(8)), iso(FILE_END), True),
        (iso(t(9)), iso(t(9, 2)), False),
    ]
    assert all(e["start"].endswith("+00:00") and e["end"].endswith("+00:00") for e in episodes)


def test_composite_detector_label_is_split_and_lstm_is_dropped(tmp_path: Path) -> None:
    rows = [
        anomaly_row(id="c1", channel="temperature", detector="stuck_fault+statistical+lstm", onset=t(1), end=t(1, 1)),
        anomaly_row(id="c2", channel="temperature", detector="lstm+noise", onset=t(2), end=t(2, 1)),
        anomaly_row(id="c3", channel="temperature", detector="lstm", onset=t(3), end=t(3, 1)),
        anomaly_row(id="c4", channel="temperature", detector="statistical++", onset=t(4), end=t(4, 1)),
    ]
    episodes, counts = read_rows(tmp_path, rows)
    assert [e["sources"] for e in episodes] == [["stuck_fault", "statistical"], ["noise"], ["statistical"]]
    assert counts["dropped_lstm_only_rows"] == 1
    assert counts["episodes_by_source"] == {"noise": 1, "statistical": 2, "stuck_fault": 1}


# ---------------------------------------------------------------------------
# scratch directory and environment
# ---------------------------------------------------------------------------


def test_scratch_directory_is_outside_the_repository_and_removed_also_on_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    temp_root = tmp_path / "system_temp"
    temp_root.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(temp_root))
    seen: list[Path] = []
    real_upload = ep_mod.cold_run_upload.run_cold_run_upload

    async def spy(**kw):
        path = Path(kw["tmp_path"])
        seen.append(path)
        assert path.is_file() and path.parent.parent == temp_root.resolve()
        return await real_upload(**kw)

    monkeypatch.setattr(ep_mod.cold_run_upload, "run_cold_run_upload", spy)
    result = ep_mod.run_upload(FIXTURE_A)
    assert result["episodes"]
    assert len(seen) == 1 and not seen[0].parent.is_relative_to(ep_mod.REPO_ROOT)
    assert list(temp_root.iterdir()) == []

    async def boom(**kw):
        seen.append(Path(kw["tmp_path"]))
        raise RuntimeError("upload failed on purpose")

    monkeypatch.setattr(ep_mod.cold_run_upload, "run_cold_run_upload", boom)
    with pytest.raises(RuntimeError, match="on purpose"):
        ep_mod.run_upload(FIXTURE_A)
    assert len(seen) == 2 and seen[1].parent.parent == temp_root.resolve()
    assert list(temp_root.iterdir()) == []

    # a temp directory inside the repository is refused, and nothing is left there
    inside = Path(ep_mod.__file__).resolve().parent
    monkeypatch.setattr("tempfile.tempdir", str(inside))
    with pytest.raises(RuntimeError, match="inside the repository"):
        ep_mod.run_upload(FIXTURE_A)
    assert len(seen) == 2
    assert not list(inside.glob(ep_mod.SCRATCH_PREFIX + "*"))


def test_environment_is_restored_after_the_upload(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SITE_DETECTORS_ENABLED", "before")
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)
    monkeypatch.delenv("RESEARCH_CS_EXTRA", raising=False)
    names = ("SITE_DETECTORS_ENABLED", "SITE_INVENTORY_ENABLED", "RESEARCH_CS_EXTRA")
    during: list[dict] = []
    real_upload = ep_mod.cold_run_upload.run_cold_run_upload

    async def spy(**kw):
        during.append({k: os.environ.get(k) for k in names})
        return await real_upload(**kw)

    monkeypatch.setattr(ep_mod.cold_run_upload, "run_cold_run_upload", spy)
    ep_mod.run_upload(FIXTURE_A, extra_env={"RESEARCH_CS_EXTRA": "1"})
    assert during == [{"SITE_DETECTORS_ENABLED": "true", "SITE_INVENTORY_ENABLED": "true", "RESEARCH_CS_EXTRA": "1"}]
    after = {k: os.environ.get(k) for k in names}
    assert after == {"SITE_DETECTORS_ENABLED": "before", "SITE_INVENTORY_ENABLED": None, "RESEARCH_CS_EXTRA": None}

    async def boom(**kw):
        during.append({k: os.environ.get(k) for k in names})
        raise RuntimeError("upload failed on purpose")

    monkeypatch.setattr(ep_mod.cold_run_upload, "run_cold_run_upload", boom)
    with pytest.raises(RuntimeError):
        ep_mod.run_upload(FIXTURE_A, extra_env={"SITE_DETECTORS_ENABLED": "false"})
    assert during[1]["SITE_DETECTORS_ENABLED"] == "false"
    assert {k: os.environ.get(k) for k in names} == after


# ---------------------------------------------------------------------------
# the optional stored season map and the counts-only rest-rule view (ADR-102 D11, D13; CS-10)
# ---------------------------------------------------------------------------

# The document the control set stores for --stored-config season_map_only: a season map only.
SEASON_DOCUMENT = {"season_map": {str(m): ("summer" if 4 <= m <= 9 else "winter") for m in range(1, 13)}}
SEASON_FRAME_WEEKS = tuple(range(7))
FORBIDDEN_KEYS = {"levels", "dwell_values", "dwell_values_by_season", "dwell_width"}


class _ConfigRowSpy:
    """Wraps ``run_cold_run_upload``: reads the scope's operational_config rows through its own session."""

    def __init__(self, mp: pytest.MonkeyPatch) -> None:
        self.seen: list[list[dict]] = []
        self._real = ep_mod.cold_run_upload.run_cold_run_upload
        mp.setattr(ep_mod.cold_run_upload, "run_cold_run_upload", self)

    async def __call__(self, **kw):
        rows = (
            await kw["persist_db"].execute(
                select(OperationalConfig).where(
                    OperationalConfig.tenant_id == kw["tenant_id"],
                    OperationalConfig.greenhouse_id == kw["greenhouse_id"],
                )
            )
        ).scalars().all()
        self.seen.append([copy.deepcopy(r.config_json) for r in rows])
        return await self._real(**kw)


@pytest.fixture(scope="module")
def season_frame():
    return product_frame(weeks=SEASON_FRAME_WEEKS)


@pytest.fixture(scope="module")
def stored_run(season_frame):
    """ONE upload of the product frame with the season document stored and rest_rule on."""
    document = copy.deepcopy(SEASON_DOCUMENT)
    with pytest.MonkeyPatch.context() as mp:
        spy = _ConfigRowSpy(mp)
        result = ep_mod.run_upload_frame(season_frame, stored_config=document, rest_rule=True)
    return {"result": result, "seen": spy.seen, "document": document}


@pytest.fixture(scope="module")
def omitted_run(season_frame):
    """ONE upload of the same frame as today's call, without the new arguments."""
    with pytest.MonkeyPatch.context() as mp:
        spy = _ConfigRowSpy(mp)
        result = ep_mod.run_upload_frame(season_frame)
    return {"result": result, "seen": spy.seen}


def _without_seconds(meta: dict) -> dict:
    return {k: v for k, v in meta.items() if k != "seconds"}


def _walk(value: Any, path: str = "$"):
    yield path, value
    if isinstance(value, dict):
        for k, v in value.items():
            yield f"{path}.{k}#key", k
            yield from _walk(v, f"{path}.{k}")
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            yield from _walk(v, f"{path}[{i}]")


def test_stored_config_row_is_there_at_the_upload(stored_run, omitted_run) -> None:
    # With a document: exactly one row of the scope is visible to the upload, holding the document.
    assert stored_run["seen"] == [[SEASON_DOCUMENT]]
    # The caller's document object is not mutated by the run.
    assert stored_run["document"] == SEASON_DOCUMENT
    # Without a document: the upload sees no row.
    assert omitted_run["seen"] == [[]]
    assert stored_run["result"]["episodes"], "the stored-config upload must still give episodes"


def test_stored_config_row_holds_a_deep_copy(monkeypatch: pytest.MonkeyPatch) -> None:
    """The row is written from a copy: changing the document after the call cannot reach the stored row."""
    added: list[Any] = []
    real_store = ep_mod._store_config

    async def spy(sessions, document):
        await real_store(sessions, document)
        async with sessions() as db:
            row = (await db.execute(select(OperationalConfig))).scalars().one()
        added.append(row.config_json)

    monkeypatch.setattr(ep_mod, "_store_config", spy)

    async def stop(**kw):
        raise RuntimeError("stopped at the upload on purpose")

    monkeypatch.setattr(ep_mod.cold_run_upload, "run_cold_run_upload", stop)
    document = {"season_map": {"1": "winter"}, "nested": {"list": [1, 2]}}
    with pytest.raises(RuntimeError, match="on purpose"):
        ep_mod.run_upload(FIXTURE_A, stored_config=document)
    assert added == [{"season_map": {"1": "winter"}, "nested": {"list": [1, 2]}}]
    assert document == {"season_map": {"1": "winter"}, "nested": {"list": [1, 2]}}


def test_operational_config_store_is_reset_before_the_upload_and_at_the_end(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.models.operational_config_store import get_operational_config_store

    store = get_operational_config_store()
    events: list[str] = []
    real_reset = store.reset
    monkeypatch.setattr(store, "reset", lambda *a, **k: (events.append("reset"), real_reset(*a, **k))[1])

    async def stop(**kw):
        events.append("upload")
        raise RuntimeError("stopped at the upload on purpose")

    monkeypatch.setattr(ep_mod.cold_run_upload, "run_cold_run_upload", stop)
    with pytest.raises(RuntimeError, match="on purpose"):
        ep_mod.run_upload(FIXTURE_A, stored_config={"season_map": {"1": "winter"}})
    assert events == ["reset", "upload", "reset"]

    events.clear()
    with pytest.raises(RuntimeError, match="on purpose"):
        ep_mod.run_upload(FIXTURE_A)
    assert events == ["upload"]


def test_without_stored_config_the_run_is_unchanged(season_frame, omitted_run) -> None:
    explicit = ep_mod.run_upload_frame(season_frame, stored_config=None, rest_rule=False)
    omitted = omitted_run["result"]
    assert omitted["episodes"], "the plain upload of the product frame must give episodes"
    assert explicit["episodes"] == omitted["episodes"]
    assert _without_seconds(explicit["meta"]) == _without_seconds(omitted["meta"])
    assert "rest_rule" not in explicit["meta"] and "rest_rule" not in omitted["meta"]
    assert set(omitted["meta"]) == {
        "file_start", "file_end", "raw_rows", "rows_by_table", "dropped_linked_rows", "dropped_lstm_only_rows",
        "episodes_by_source", "site_detector_bindings", "seconds",
    }


def test_rest_rule_holds_counts_only(stored_run, tmp_path: Path) -> None:
    meta = stored_run["result"]["meta"]
    assert "rest_rule" in meta
    rule = meta["rest_rule"]
    assert isinstance(rule["humidity_bindings"], int) and not isinstance(rule["humidity_bindings"], bool)
    # The product frame binds stuck_tolerant on humidity once, so the season view is there.
    assert rule["humidity_bindings"] == 1
    assert isinstance(rule["season_levels_present"], bool)
    assert isinstance(rule["seasons"], dict)
    for path, value in _walk(rule):
        assert not isinstance(value, float), f"a float at {path}"
        if path.endswith("#key"):
            assert value not in FORBIDDEN_KEYS, f"a params key copied at {path}"
    for name, season in rule["seasons"].items():
        assert set(season) == {"weeks", "count", "over_limit", "levels_count"}, name

    # The same walk on a stored block full of floats (levels, widths, hours): none of them is copied.
    # Needed beside the upload: a checkout without the rule stores no season block, so there the
    # upload's view has no season entry to walk.
    params = {"dwell_width": 0.25, "dwell_values": [70.5, 81.0], "rest_hours": 6.5,
              "dwell_values_by_season": {"season_map": {"1": "winter"}, "seasons": {
                  "summer": {"weeks": 9, "count": 2, "over_limit": False, "levels": [61.5, 74.25],
                             "max_rest_hours": [5.5, 7.0]}}}}
    rule = _read_scope(tmp_path, [_scope_detector(detector_id="stuck_tolerant", binding="humidity",
                                                  channels=["humidity"], params=params)])["rest_rule"]
    assert rule["humidity_bindings"] == 1 and rule["season_levels_present"] is True
    assert rule["seasons"]["summer"]["levels_count"] == 2
    for path, value in _walk(rule):
        assert not isinstance(value, float), f"a float at {path}"
        if path.endswith("#key"):
            assert value not in FORBIDDEN_KEYS | {"max_rest_hours", "season_map"}, f"a params key copied at {path}"


def _scope_detector(*, detector_id: str, binding: str, channels: list[str] | None, params: Any,
                    tenant: str = ep_mod.TENANT_ID) -> SiteDetector:
    return SiteDetector(tenant_id=tenant, greenhouse_id=ep_mod.GREENHOUSE_ID, detector_id=detector_id,
                        binding_key=binding, channels=channels, state="shadow", params=params)


def _read_scope(tmp_path: Path, rows: list[Any], *, rest_rule: bool = True) -> dict:
    async def go() -> dict:
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'scope.sqlite'}")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            sessions = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
            async with sessions() as db:
                db.add_all(rows)
                await db.commit()
            return (await ep_mod._read_all(sessions, rest_rule=rest_rule))["meta"]
        finally:
            await engine.dispose()

    return asyncio.run(go())


def test_rest_rule_reads_a_season_block(tmp_path: Path) -> None:
    block = {
        "season_map": {"1": "winter", "7": "summer"},
        "seasons": {
            "summer": {"weeks": 9, "count": 3, "over_limit": False, "levels": [61.5, 74.25, 88.0],
                       "max_rest_hours": [5.5, 7.0, 12.25]},
            "winter": {"weeks": 14, "count": 41, "over_limit": True, "levels": [], "max_rest_hours": []},
        },
    }
    rows = [
        _scope_detector(detector_id="stuck_tolerant", binding="humidity", channels=["humidity"],
                        params={"dwell_width": 0.25, "dwell_values": [70.5], "dwell_values_by_season": block}),
        # not on humidity alone, another detector, another tenant: none of them counts
        _scope_detector(detector_id="stuck_tolerant", binding="temperature", channels=["temperature"],
                        params={"dwell_values_by_season": {"seasons": {"x": {"levels": [1.0]}}}}),
        _scope_detector(detector_id="pair_air_canopy", binding="humidity|x", channels=["humidity"], params={}),
        _scope_detector(detector_id="stuck_tolerant", binding="humidity", channels=["humidity"], params={},
                        tenant="someone_else"),
    ]
    meta = _read_scope(tmp_path, rows)
    assert meta["site_detector_bindings"] == 3
    assert meta["rest_rule"] == {
        "humidity_bindings": 1,
        "season_levels_present": True,
        "seasons": {
            "summer": {"weeks": 9, "count": 3, "over_limit": False, "levels_count": 3},
            "winter": {"weeks": 14, "count": 41, "over_limit": True, "levels_count": 0},
        },
    }


def test_rest_rule_without_a_season_block_or_with_two_bindings(tmp_path: Path) -> None:
    one = [_scope_detector(detector_id="stuck_tolerant", binding="humidity", channels=["humidity"],
                           params={"dwell_width": 0.25, "dwell_values": [70.5]})]
    assert _read_scope(tmp_path, one)["rest_rule"] == {
        "humidity_bindings": 1, "season_levels_present": False, "seasons": {},
    }
    two = [
        _scope_detector(detector_id="stuck_tolerant", binding="humidity_a", channels=["humidity"], params={}),
        _scope_detector(detector_id="stuck_tolerant", binding="humidity_b", channels=["humidity"], params={}),
    ]
    (tmp_path / "two").mkdir()
    assert _read_scope(tmp_path / "two", two)["rest_rule"] == {"humidity_bindings": 2}
    (tmp_path / "off").mkdir()
    assert "rest_rule" not in _read_scope(tmp_path / "off", one, rest_rule=False)


# ---------------------------------------------------------------------------
# the optional counts-only calibration view (ADR-101 section 11.7.3; T-ST-1)
# ---------------------------------------------------------------------------

VIEW_KEYS = {"detector_id", "channels", "state", "reason", "clean_weeks_used", "weeks"}
PARAMS_VIEW_KEYS = {"usable", "min_hours_minutes", "tolerance_factor_x100", "dwell_values_count", "min_samples"}
CALIBRATION_FORBIDDEN = {"tolerance", "noise_floor", "dwell_values", "dwell_width"}
# 2026-01-01 is a Thursday: the week origin is Monday 2025-12-29 00:00 UTC.
FIRST_RAW = dt.datetime(2026, 1, 1, 7, 30, tzinfo=dt.timezone.utc)
STUCK_PARAMS = {
    "usable": True, "noise_floor": 0.28, "diff_robust_std": 0.11, "smallest_step": 0.1, "cadence_seconds": 300.0,
    "weeks": 3, "min_hours": 6.0, "tolerance_factor": 1.5, "tolerance": 0.42, "min_samples": 55,
    "dwell_values": [70.5, 81.0, 90.25], "dwell_width": 0.28, "clean_spread_quantiles": [0.1, 0.2],
    "clean_budget": {"median": 0.5, "p90": 1.0, "max": 2.0},
}


def _assert_counts_only_view(view: Any) -> None:
    from tests.research.control_set import score

    score._check_value(view, "$")   # no float and no timestamp text anywhere
    for path, value in _walk(view):
        assert not isinstance(value, float), f"a float at {path}"
        if path.endswith("#key"):
            assert value not in CALIBRATION_FORBIDDEN, f"a params key copied at {path}"


def _raw(ts: dt.datetime) -> RawReading:
    return RawReading(tenant_id=ep_mod.TENANT_ID, greenhouse_id=ep_mod.GREENHOUSE_ID, timestamp=ts,
                      data={"temperature": 20.5})


def _calibrated(*, detector_id: str, binding: str, channels: list[str] | None, params: Any, budget: Any,
                state: str = "alerting", reason: str | None = None, used: int | None = None,
                tenant: str = ep_mod.TENANT_ID) -> SiteDetector:
    return SiteDetector(tenant_id=tenant, greenhouse_id=ep_mod.GREENHOUSE_ID, detector_id=detector_id,
                        binding_key=binding, channels=channels, state=state, state_reason=reason, params=params,
                        budget=budget, clean_weeks_used=used)


def _read_calibration_scope(tmp_path: Path, rows: list[Any], *, calibration: bool = True) -> dict:
    async def go() -> dict:
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'calib.sqlite'}")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            sessions = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
            async with sessions() as db:
                db.add_all(rows)
                await db.commit()
            return (await ep_mod._read_all(sessions, calibration=calibration))["meta"]
        finally:
            await engine.dispose()

    return asyncio.run(go())


def test_calibration_view_holds_names_integer_weeks_and_five_params_fields(tmp_path: Path) -> None:
    budget = {"median": 0.5, "p90": 1.5, "max": 2.0, "weeks": 3, "week_counts": {
        "2026-01-19T00:00:00+00:00": 2,     # week 3
        "2026-01-05T00:00:00+00:00": 0,     # week 1
        "2026-02-02T00:00:00": 1,           # naive = UTC: week 5
        "not a week": 4,                    # skipped
    }}
    rows = [
        _raw(FIRST_RAW), _raw(FIRST_RAW + dt.timedelta(days=40)),
        _calibrated(detector_id="stuck_tolerant", binding="humidity", channels=["humidity"], params=STUCK_PARAMS,
                    budget=budget, reason="calibrated on 3 of 8 clean weeks, tolerance 0.42 from 2026-01-05",
                    used=3),
        _calibrated(detector_id="pair_air_canopy", binding="temperature|measured_plant_temp",
                    channels=["temperature", "measured_plant_temp"],
                    params={"band_low": -1.25, "band_high": 2.5, "noise_floor": 0.3},
                    budget={"week_counts": {"2025-12-29T00:00:00+00:00": 0}}, used=1),
        _calibrated(detector_id="stuck_tolerant", binding="measured_pipe_1_temp", channels=["measured_pipe_1_temp"],
                    params={"usable": False, "reason": "calibrating: 1 of 4 clean weeks", "noise_floor": 0.2},
                    budget=None, state="calibrating", reason="calibrating: 1 of 4 clean weeks"),
        _calibrated(detector_id="activity_in_empty_house", binding="vent", channels=None, params=None, budget=None,
                    state="inactive", reason="missing: actuator_state/vent_position"),
        # another tenant: never read
        _calibrated(detector_id="stuck_tolerant", binding="humidity", channels=["humidity"], params=STUCK_PARAMS,
                    budget=budget, tenant="someone_else"),
    ]
    meta = _read_calibration_scope(tmp_path, rows)
    view = meta["calibration"]
    assert view == [
        {"detector_id": "activity_in_empty_house", "channels": [], "state": "inactive",
         "reason": "missing: actuator_state/vent_position", "clean_weeks_used": None, "weeks": []},
        {"detector_id": "pair_air_canopy", "channels": ["temperature", "measured_plant_temp"], "state": "alerting",
         "reason": None, "clean_weeks_used": 1, "weeks": [0]},
        {"detector_id": "stuck_tolerant", "channels": ["humidity"], "state": "alerting",
         "reason": "calibrated on # of # clean weeks, tolerance #.# from #-#-#", "clean_weeks_used": 3,
         "weeks": [1, 3, 5],
         "params_view": {"usable": True, "min_hours_minutes": 360, "tolerance_factor_x100": 150,
                         "dwell_values_count": 3, "min_samples": 55}},
        {"detector_id": "stuck_tolerant", "channels": ["measured_pipe_1_temp"], "state": "calibrating",
         "reason": "calibrating: # of # clean weeks", "clean_weeks_used": None, "weeks": [],
         "params_view": {"usable": False, "min_hours_minutes": None, "tolerance_factor_x100": None,
                         "dwell_values_count": 0, "min_samples": None}},
    ]
    _assert_counts_only_view(view)
    assert meta["site_detector_bindings"] == len(view)
    # Without the option the same scope gives no calibration key.
    (tmp_path / "off").mkdir()
    assert "calibration" not in _read_calibration_scope(tmp_path / "off", rows, calibration=False)


def test_calibration_weeks_count_from_the_monday_of_the_first_raw_row() -> None:
    origin = ep_mod.week_origin(FIRST_RAW)
    assert origin == dt.datetime(2025, 12, 29, tzinfo=dt.timezone.utc)
    # A file starting on a Monday at 00:00 is its own origin; one starting on Sunday belongs to the week before.
    monday = dt.datetime(2026, 1, 5, tzinfo=dt.timezone.utc)
    assert ep_mod.week_origin(monday) == monday
    assert ep_mod.week_origin(monday - dt.timedelta(minutes=5)) == monday - dt.timedelta(days=7)
    assert ep_mod.week_origin(None) is None
    assert ep_mod.week_index(origin, monday) == 1
    assert ep_mod.week_index(origin, monday - dt.timedelta(seconds=1)) == 0
    assert ep_mod.calibration_weeks({"week_counts": {"2026-01-05T00:00:00+00:00": 1}}, None) == []
    assert ep_mod.calibration_weeks({"week_counts": ["2026-01-05"]}, origin) == []


def test_params_view_copies_no_float_of_params() -> None:
    view = ep_mod.params_view(STUCK_PARAMS)
    assert view == {"usable": True, "min_hours_minutes": 360, "tolerance_factor_x100": 150,
                    "dwell_values_count": 3, "min_samples": 55}
    assert set(view) == PARAMS_VIEW_KEYS
    assert all(isinstance(v, int) for v in view.values())
    # Odd stored values never pass through as floats.
    odd = ep_mod.params_view({"usable": "yes", "min_hours": float("nan"), "tolerance_factor": 0.333,
                              "min_samples": True, "dwell_values": "x"})
    assert odd == {"usable": False, "min_hours_minutes": None, "tolerance_factor_x100": 33,
                   "dwell_values_count": 0, "min_samples": None}
    assert ep_mod.params_view(None)["usable"] is False


def test_calibration_view_through_the_upload_and_nothing_else_changes(season_frame, omitted_run) -> None:
    with_view = ep_mod.run_upload_frame(season_frame, calibration=True)
    view = with_view["meta"]["calibration"]
    assert view, "the product frame binds site detectors, so the view must have entries"
    assert len(view) == with_view["meta"]["site_detector_bindings"] > 0
    stuck = [v for v in view if v["detector_id"] == "stuck_tolerant"]
    assert stuck, "the product frame binds stuck_tolerant"
    for v in view:
        assert set(v) == VIEW_KEYS | ({"params_view"} if v["detector_id"] == "stuck_tolerant" else set())
        assert all(isinstance(w, int) and not isinstance(w, bool) for w in v["weeks"])
        assert v["weeks"] == sorted(v["weeks"])
    for v in stuck:
        assert set(v["params_view"]) == PARAMS_VIEW_KEYS
    assert [v["detector_id"] for v in view] == sorted(v["detector_id"] for v in view)
    _assert_counts_only_view(view)
    # Everything else is the plain upload's.
    omitted = omitted_run["result"]
    assert with_view["episodes"] == omitted["episodes"]
    rest = {k: v for k, v in _without_seconds(with_view["meta"]).items() if k != "calibration"}
    assert rest == _without_seconds(omitted["meta"])
    assert "calibration" not in omitted["meta"]


def test_probe_value_is_returned_beside_meta_and_nothing_else_changes() -> None:
    marker = {"probe_marker": 7}
    seen: list[tuple[Any, dict]] = []

    async def probe(db: Any, meta: dict) -> dict:
        # Inside the reading session: the scope's rows are still readable here.
        raw = (await db.execute(select(RawReading.id).limit(1))).first()
        seen.append((raw, meta))
        return marker

    with_probe = ep_mod.run_upload(FIXTURE_A, probe=probe)
    plain = ep_mod.run_upload(FIXTURE_A)
    assert len(seen) == 1, "the probe is awaited exactly once"
    raw, meta_seen = seen[0]
    assert raw is not None
    assert meta_seen["raw_rows"] > 0 and meta_seen["file_start"] == plain["meta"]["file_start"]
    assert with_probe["probe"] == marker
    assert set(with_probe) == {"episodes", "meta", "probe"}
    assert "probe" not in plain and set(plain) == {"episodes", "meta"}
    assert with_probe["episodes"] and with_probe["episodes"] == plain["episodes"]
    assert set(with_probe["meta"]) == set(plain["meta"])
    assert _without_seconds(with_probe["meta"]) == _without_seconds(plain["meta"])
    assert marker not in with_probe["meta"].values()

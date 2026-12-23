"""One plain upload into a scratch site, and the three episode tables normalised (ADR-102 D3, D4; task CS-2)."""

from __future__ import annotations

import asyncio
import datetime as dt
import os
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.db.models import AnomalyEpisodeRecord, Base, DriftWatchEpisode, SiteDetectorEpisode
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

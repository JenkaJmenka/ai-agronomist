"""Alert rows for alerting site detectors and their place in the episode list (ADR-030 §9.3).

Most tests seed ``site_detector_episodes`` rows directly and call
``write_alert_rows``; one goes through ``run_site_detectors`` with a fake
detector and its switch on, and one runs the real registry, switching every
``SITE_DETECTOR_ALERTING_ENABLED`` value off itself, on a simulated site with
a frozen channel.
"""

from __future__ import annotations

import datetime as dt
import logging

import numpy as np
import pytest
from sqlalchemy import func, select

from src.api.services.anomaly_episode_service import _site_detector_episode_dict, fetch_anomaly_episodes
from src.api.services.site_detection_alerts import fault_type_for, write_alert_rows
from src.api.services.site_detection_runner import run_site_detectors
from src.api.services.site_detector_mutes import set_detector_mute
from src.config import SITE_DETECTOR_ALERTING_ENABLED
from src.db.models import (
    AnomalyEpisodeRecord,
    RawReading,
    SiteChannel,
    SiteDetector,
    SiteDetectorEpisode,
)
from src.models.site_detection.registry import registered_detectors
from tests.api.test_site_detection_runner import T_EP, FakeDetector, _seed, at
from tests.api.test_site_detection_runner import GH as RUN_GH
from tests.api.test_site_detection_runner import TENANT as RUN_TENANT
from tests.api.test_site_detection_runner import _run as _runner_run

UTC = dt.timezone.utc
T, G = "t_sda", "g_sda"
HOUR = dt.timedelta(hours=1)
ONSET = dt.datetime(2026, 6, 3, 8, 0, tzinfo=UTC)
END = ONSET + 6 * HOUR
WINDOW = (dt.datetime(2026, 6, 1, tzinfo=UTC), dt.datetime(2026, 6, 10, tzinfo=UTC))
SITE_IDS = {d.detector_id for d in registered_detectors()}


def _utc(ts: dt.datetime | None) -> dt.datetime | None:
    if ts is None:
        return None
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


def _site_ep(
    *,
    detector: str = "stuck_tolerant",
    mode: str = "alert",
    channel: str = "temperature",
    channels: list[str] | None = None,
    onset: dt.datetime = ONSET,
    end: dt.datetime | None = END,
    ongoing: bool = False,
    binding_key: str | None = None,
) -> SiteDetectorEpisode:
    return SiteDetectorEpisode(
        tenant_id=T,
        greenhouse_id=G,
        detector_id=detector,
        binding_key=binding_key or channel,
        channel=channel,
        channels=channels or [channel],
        mode=mode,
        onset_ts=onset,
        detected_ts=onset + HOUR,
        end_ts=end,
        is_ongoing=ongoing,
        evidence={"n": 1},
        trigger="upload",
    )


def _exact_stuck(*, channel: str = "temperature", onset: dt.datetime, end: dt.datetime) -> AnomalyEpisodeRecord:
    return AnomalyEpisodeRecord(
        id=f"stuck-{channel}-{onset:%H%M}",
        tenant_id=T,
        greenhouse_id=G,
        channel=channel,
        detector="stuck_fault",
        fault_type="stuck_fault",
        onset_ts=onset,
        end_ts=end,
        detected_ts=onset,
        duration_seconds=int((end - onset).total_seconds()),
        severity="warning",
        is_ongoing=False,
        path="upload",
    )


async def _add(db, *rows) -> None:
    db.add_all(rows)
    await db.commit()


async def _site_rows(db) -> list[SiteDetectorEpisode]:
    stmt = (
        select(SiteDetectorEpisode)
        .where(SiteDetectorEpisode.tenant_id == T, SiteDetectorEpisode.greenhouse_id == G)
        .order_by(SiteDetectorEpisode.onset_ts, SiteDetectorEpisode.detector_id)
        .execution_options(populate_existing=True)
    )
    return list((await db.execute(stmt)).scalars().all())


async def _alert_rows(db, tenant: str = T, gh: str = G) -> list[AnomalyEpisodeRecord]:
    stmt = (
        select(AnomalyEpisodeRecord)
        .where(
            AnomalyEpisodeRecord.tenant_id == tenant,
            AnomalyEpisodeRecord.greenhouse_id == gh,
            AnomalyEpisodeRecord.detector.in_(SITE_IDS),
        )
        .order_by(AnomalyEpisodeRecord.onset_ts, AnomalyEpisodeRecord.detector)
        .execution_options(populate_existing=True)
    )
    return list((await db.execute(stmt)).scalars().all())


async def _write(db, trigger: str = "upload") -> list[str]:
    ids = await write_alert_rows(db, tenant_id=T, greenhouse_id=G, trigger=trigger)
    await db.commit()
    return ids


async def _list(db) -> list[dict]:
    return await fetch_anomaly_episodes(
        db,
        tenant_id=T,
        greenhouse_id=G,
        start=WINDOW[0],
        end=WINDOW[1],
        threshold=0.5,
        sample_limit=10,
        incidents=[],
    )


# --------------------------------------------------------------------------- #
# write_alert_rows
# --------------------------------------------------------------------------- #


async def test_alert_mode_episode_gets_one_anomaly_row_and_link(db_session):
    await _add(db_session, _site_ep(channels=["temperature"]))
    ids = await _write(db_session)

    rows = await _alert_rows(db_session)
    assert len(rows) == 1
    row = rows[0]
    assert ids == [row.id]
    assert row.channel == "temperature"
    assert row.detector == "stuck_tolerant"
    assert row.channels == ["temperature"]
    assert row.detectors == ["stuck_tolerant"]
    assert _utc(row.onset_ts) == ONSET
    assert _utc(row.detected_ts) == ONSET + HOUR
    assert _utc(row.end_ts) == END
    assert row.duration_seconds == 6 * 3600
    assert row.is_ongoing is False
    assert row.severity == "unclassified"
    assert row.peak_score is None
    assert row.path == "upload"
    assert row.source is None
    (site,) = await _site_rows(db_session)
    assert site.anomaly_episode_id == row.id


async def test_shadow_mode_episode_gets_no_anomaly_row(db_session):
    await _add(db_session, _site_ep(mode="shadow"))
    assert await _write(db_session) == []
    assert await _alert_rows(db_session) == []
    (site,) = await _site_rows(db_session)
    assert site.anomaly_episode_id is None


async def test_second_call_is_idempotent(db_session):
    await _add(db_session, _site_ep())
    first = await _write(db_session)
    assert len(first) == 1
    assert await _write(db_session) == []
    rows = await _alert_rows(db_session)
    assert [r.id for r in rows] == first

    # Even with the link lost, the conflict key keeps it one row; the episode
    # is re-linked to that row and nothing counts as inserted.
    (site,) = await _site_rows(db_session)
    site.anomaly_episode_id = None
    await db_session.commit()
    assert await _write(db_session) == []
    assert [r.id for r in await _alert_rows(db_session)] == first
    (site,) = await _site_rows(db_session)
    assert site.anomaly_episode_id == first[0]


@pytest.mark.parametrize(("trigger", "path"), [("upload", "upload"), ("timer", "live")])
async def test_path_follows_trigger(db_session, trigger, path):
    await _add(db_session, _site_ep())
    await _write(db_session, trigger=trigger)
    (row,) = await _alert_rows(db_session)
    assert row.path == path


async def test_unknown_trigger_is_rejected(db_session):
    with pytest.raises(ValueError):
        await write_alert_rows(db_session, tenant_id=T, greenhouse_id=G, trigger="live")


async def test_fault_type_stuck_for_stuck_tolerant_and_unknown_for_pair(db_session):
    await _add(
        db_session,
        _site_ep(detector="stuck_tolerant", channel="humidity"),
        _site_ep(
            detector="pair_psychrometric",
            channel="temperature",
            channels=["temperature", "humidity"],
        ),
    )
    await _write(db_session)
    by_detector = {r.detector: r for r in await _alert_rows(db_session)}
    assert by_detector["stuck_tolerant"].fault_type == "stuck_fault"
    assert by_detector["pair_psychrometric"].fault_type == "unknown"
    assert by_detector["pair_psychrometric"].channels == ["temperature", "humidity"]
    assert by_detector["pair_psychrometric"].detectors == ["pair_psychrometric"]


def test_fault_type_names_the_two_shown_kinds_and_stays_unknown_for_the_rest():
    # ADR-101 §11.10: the two kinds Eugene lets into the episode list name themselves.
    assert fault_type_for("setpoint_not_reached") == "setpoint_not_reached"
    assert fault_type_for("pinned_at_limit") == "pinned_at_limit"
    assert fault_type_for("stuck_tolerant") == "stuck_fault"
    for other in (
        "pair_psychrometric",
        "pair_air_canopy",
        "pair_redundant",
        "activity_in_empty_house",
        "made_up_detector_zz",
    ):
        assert fault_type_for(other) == "unknown", other


def _alert_record(detector: str, channel: str, severity: str = "unclassified") -> AnomalyEpisodeRecord:
    return AnomalyEpisodeRecord(
        id=f"site-{detector}-{channel}",
        tenant_id=T,
        greenhouse_id=G,
        channel=channel,
        detector=detector,
        fault_type=fault_type_for(detector),
        onset_ts=ONSET,
        end_ts=END,
        detected_ts=ONSET,
        duration_seconds=int((END - ONSET).total_seconds()),
        severity=severity,
        is_ongoing=False,
        path="upload",
        channels=[channel],
    )


def test_headline_of_the_two_shown_kinds_and_the_unchanged_shape_of_the_rest():
    pinned = _site_detector_episode_dict(_alert_record("pinned_at_limit", "humidity", severity="warning"))
    setpoint = _site_detector_episode_dict(_alert_record("setpoint_not_reached", "temperature"))
    pair = _site_detector_episode_dict(_alert_record("pair_air_canopy", "temperature"))
    assert pinned["headline"] == "Sensor probably faulty, reading held at its physical limit: humidity"
    assert setpoint["headline"] == "Air below its heating setpoint, cause unknown: temperature"
    assert pair["headline"] == "Sensor check (pair air canopy): temperature"
    for d in (pinned, setpoint):
        assert not any(ch.isdigit() for ch in d["headline"]), d["headline"]
    # Severity is the record's, not rewritten by the headline change.
    assert pinned["severity"] == "warning"
    assert setpoint["severity"] == "unclassified"
    assert pair["severity"] == "unclassified"
    # Only the headline differs between kinds; every key is the same.
    assert pinned.keys() == setpoint.keys() == pair.keys()
    assert pinned["fault_type"] == "pinned_at_limit" and pair["fault_type"] == "unknown"
    # Underscores in a channel become spaces, as before.
    assert _site_detector_episode_dict(_alert_record("pinned_at_limit", "measured_plant_temp"))[
        "headline"
    ] == "Sensor probably faulty, reading held at its physical limit: measured plant temp"


async def test_extending_episode_updates_end_on_linked_row(db_session):
    await _add(db_session, _site_ep(end=ONSET + 2 * HOUR, ongoing=True))
    (rid,) = await _write(db_session)

    (site,) = await _site_rows(db_session)
    site.end_ts = ONSET + 9 * HOUR
    site.is_ongoing = False
    await db_session.commit()
    assert await _write(db_session) == []

    (row,) = await _alert_rows(db_session)
    assert row.id == rid
    assert _utc(row.end_ts) == ONSET + 9 * HOUR
    assert row.duration_seconds == 9 * 3600
    assert row.is_ongoing is False


async def test_linked_row_of_another_detector_is_not_updated(db_session):
    other = _exact_stuck(onset=ONSET, end=ONSET + HOUR)
    site = _site_ep(end=ONSET + 9 * HOUR)
    site.anomaly_episode_id = other.id
    await _add(db_session, other, site)
    assert await _write(db_session) == []
    row = (
        await db_session.execute(
            select(AnomalyEpisodeRecord)
            .where(AnomalyEpisodeRecord.id == other.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert _utc(row.end_ts) == ONSET + HOUR
    assert row.duration_seconds == 3600


async def test_stuck_tolerant_covered_by_exact_stuck_writes_no_row(db_session, caplog):
    await _add(
        db_session,
        _exact_stuck(onset=ONSET + 2 * HOUR, end=ONSET + 10 * HOUR),
        _site_ep(),
    )
    with caplog.at_level(logging.INFO, logger="src.api.services.site_detection_alerts"):
        assert await _write(db_session) == []
    assert await _alert_rows(db_session) == []
    (site,) = await _site_rows(db_session)
    assert site.anomaly_episode_id is None
    assert "'covered_by': 'stuck_fault'" in caplog.text


async def test_exact_stuck_on_other_channel_or_time_does_not_suppress(db_session):
    await _add(
        db_session,
        _exact_stuck(channel="humidity", onset=ONSET, end=END),
        _exact_stuck(onset=END + HOUR, end=END + 3 * HOUR),
        _site_ep(),
    )
    assert len(await _write(db_session)) == 1
    assert [r.detector for r in await _alert_rows(db_session)] == ["stuck_tolerant"]


async def test_pair_episode_is_not_suppressed_by_exact_stuck(db_session):
    await _add(
        db_session,
        _exact_stuck(onset=ONSET, end=END),
        _site_ep(detector="pair_redundant", channels=["temperature", "temperature_2"]),
    )
    ids = await _write(db_session)
    rows = await _alert_rows(db_session)
    assert [r.detector for r in rows] == ["pair_redundant"]
    assert ids == [rows[0].id]
    (site,) = await _site_rows(db_session)
    assert site.anomaly_episode_id == rows[0].id


async def test_two_bindings_with_same_key_share_one_row(db_session):
    await _add(
        db_session,
        _site_ep(detector="pair_redundant", binding_key="a", channels=["temperature", "t2"]),
        _site_ep(detector="pair_redundant", binding_key="b", channels=["temperature", "t3"]),
    )
    ids = await _write(db_session)
    rows = await _alert_rows(db_session)
    assert len(rows) == 1 and ids == [rows[0].id]
    assert {s.anomaly_episode_id for s in await _site_rows(db_session)} == {rows[0].id}


# --------------------------------------------------------------------------- #
# operator mute (ADR-081 §2)
# --------------------------------------------------------------------------- #


async def _set_mute(db, detector: str, muted: bool = True) -> None:
    await set_detector_mute(
        db, tenant_id=T, greenhouse_id=G, detector_id=detector, muted=muted, operator_id="op-1"
    )
    await db.commit()


async def test_alert_open_at_mute_time_runs_out_without_new_rows(db_session):
    # An alert-mode episode is open and linked when the operator mutes its kind.
    await _add(db_session, _site_ep(end=ONSET + 2 * HOUR, ongoing=True))
    (rid,) = await _write(db_session)
    await _set_mute(db_session, "stuck_tolerant")

    # It keeps extending (upsert_episodes keeps its mode); a second alert-mode
    # episode of the muted kind and one of an unmuted kind appear.
    (site,) = await _site_rows(db_session)
    site.end_ts = ONSET + 9 * HOUR
    site.is_ongoing = False
    later = ONSET + 12 * HOUR
    await _add(
        db_session,
        _site_ep(onset=later, end=later + HOUR),
        _site_ep(detector="pair_redundant", onset=later, end=later + HOUR,
                 channels=["temperature", "temperature_2"]),
    )
    ids = await _write(db_session)

    rows = await _alert_rows(db_session)
    # Only the unmuted kind got a new row; the open alert was not rewritten
    # beyond following its own end, and it was not closed by the mute.
    assert sorted(r.detector for r in rows) == ["pair_redundant", "stuck_tolerant"]
    (pair_row,) = [r for r in rows if r.detector == "pair_redundant"]
    assert ids == [pair_row.id]
    (open_row,) = [r for r in rows if r.detector == "stuck_tolerant"]
    assert open_row.id == rid
    assert _utc(open_row.end_ts) == ONSET + 9 * HOUR and open_row.is_ongoing is False
    links = {(s.detector_id, _utc(s.onset_ts)): s.anomaly_episode_id for s in await _site_rows(db_session)}
    assert links == {
        ("stuck_tolerant", ONSET): rid,
        ("stuck_tolerant", later): None,
        ("pair_redundant", later): pair_row.id,
    }


async def test_muted_stuck_tolerant_no_longer_covered_gets_no_row(db_session):
    # Review M4: a stuck_tolerant alert episode skipped because an exact
    # stuck_fault row covered it must not get a row once the cover is gone
    # while its kind is muted.
    stuck = _exact_stuck(onset=ONSET + 2 * HOUR, end=ONSET + 10 * HOUR)
    await _add(db_session, stuck, _site_ep())
    assert await _write(db_session) == []
    await _set_mute(db_session, "stuck_tolerant")
    await db_session.delete(stuck)
    await db_session.commit()

    assert await _write(db_session) == []
    assert await _alert_rows(db_session) == []
    (site,) = await _site_rows(db_session)
    assert site.anomaly_episode_id is None

    # Control: unmuted, the same uncovered episode gets its row.
    await _set_mute(db_session, "stuck_tolerant", muted=False)
    assert len(await _write(db_session)) == 1


async def test_explicit_mute_snapshot_wins_over_stored_mutes(db_session):
    # The runner passes its one snapshot per run; write_alert_rows does not
    # re-read the table then.
    await _add(db_session, _site_ep())
    ids = await write_alert_rows(
        db_session, tenant_id=T, greenhouse_id=G, trigger="upload", muted={"stuck_tolerant"}
    )
    await db_session.commit()
    assert ids == [] and await _alert_rows(db_session) == []
    await _set_mute(db_session, "stuck_tolerant")
    ids = await write_alert_rows(
        db_session, tenant_id=T, greenhouse_id=G, trigger="upload", muted=frozenset()
    )
    assert len(ids) == 1


# --------------------------------------------------------------------------- #
# run_site_detectors calls write_alert_rows
# --------------------------------------------------------------------------- #


async def test_runner_writes_alert_row_for_alerting_binding(db_session, monkeypatch):
    monkeypatch.setitem(SITE_DETECTOR_ALERTING_ENABLED, "stuck_tolerant", True)
    await _seed(db_session)
    await _runner_run(db_session, [FakeDetector("stuck_tolerant", episodes=at(T_EP))], trigger="timer")
    await db_session.commit()
    rows = await _alert_rows(db_session, tenant=RUN_TENANT, gh=RUN_GH)
    assert [(r.detector, _utc(r.onset_ts), r.path) for r in rows] == [("stuck_tolerant", T_EP, "live")]
    site = (
        await db_session.execute(
            select(SiteDetectorEpisode).execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert site.mode == "alert" and site.anomaly_episode_id == rows[0].id


# --------------------------------------------------------------------------- #
# episode list
# --------------------------------------------------------------------------- #


async def test_list_shows_site_detector_alert_with_record_id(db_session):
    await _add(db_session, _site_ep(ongoing=True))
    (rid,) = await _write(db_session)

    eps = await _list(db_session)
    site_eps = [e for e in eps if e["detector"] in SITE_IDS]
    assert len(site_eps) == 1
    ep = site_eps[0]
    assert ep["episode_id"] == rid
    assert ep["record_id"] == rid
    assert ep["channel"] == "temperature"
    assert ep["detector"] == "stuck_tolerant"
    assert ep["fault_type"] == "stuck_fault"
    assert ep["is_ongoing"] is True
    assert dt.datetime.fromisoformat(ep["start_ts"].replace("Z", "+00:00")) == ONSET
    assert dt.datetime.fromisoformat(ep["end_ts"].replace("Z", "+00:00")) == END


async def test_list_does_not_show_shadow_episode(db_session):
    await _add(db_session, _site_ep(mode="shadow"))
    await _write(db_session)
    eps = await _list(db_session)
    assert [e for e in eps if e["detector"] in SITE_IDS] == []


# --------------------------------------------------------------------------- #
# real registry, every alerting switch forced off
# --------------------------------------------------------------------------- #

_SIM_TENANT, _SIM_GH, _SIM_KEY = "t_sda_sim", "g_sda_sim", "ch_01"
_SIM_T0 = dt.datetime(2026, 3, 2, tzinfo=UTC)  # a Monday
_SIM_WEEKS = 6
_FIVE_MIN = dt.timedelta(minutes=5)
_FAULT_START = _SIM_T0 + dt.timedelta(days=7 * 5 + 2)
_FAULT_END = _FAULT_START + 8 * HOUR


def _simulated_channel() -> list[tuple[dt.datetime, float]]:
    """Diurnal signal + control cycling + noise, quantised; frozen for 8 h in week 5."""
    rng = np.random.default_rng(11)
    n = _SIM_WEEKS * 2016
    h = np.arange(n) * 5 / 60.0
    day = (h // 24).astype(int)
    day_amp = rng.uniform(0.6, 1.4, day.max() + 1)[day]
    x = (
        60.0
        + 8.0 * day_amp * np.sin(2 * np.pi * h / 24.0)
        + 0.6 * np.sin(2 * np.pi * h * 60.0 / 50.0)
        + np.cumsum(rng.normal(0.0, 0.02, n))
        + rng.normal(0.0, 0.15, n)
    )
    x = np.round(x / 0.1) * 0.1
    ts = [_SIM_T0 + i * _FIVE_MIN for i in range(n)]
    frozen = None
    for i, t in enumerate(ts):
        if _FAULT_START <= t < _FAULT_END:
            frozen = x[i] if frozen is None else frozen
            x[i] = frozen
    return list(zip(ts, (float(v) for v in x)))


async def test_no_rows_written_while_every_switch_is_false(db_session, monkeypatch):
    # The test switches every value off itself, so the shipped values do not matter
    # here; they are pinned in tests/models/test_site_detection_switch.py.
    for detector_id in SITE_DETECTOR_ALERTING_ENABLED:
        monkeypatch.setitem(SITE_DETECTOR_ALERTING_ENABLED, detector_id, False)
    db_session.add_all(
        RawReading(
            tenant_id=_SIM_TENANT,
            greenhouse_id=_SIM_GH,
            timestamp=ts,
            source="csv",
            data={_SIM_KEY: value},
        )
        for ts, value in _simulated_channel()
    )
    db_session.add(
        SiteChannel(
            tenant_id=_SIM_TENANT,
            greenhouse_id=_SIM_GH,
            channel_key=_SIM_KEY,
            role="indoor_sensor",
            quantity="humidity",
            unit="%",
            status="measured",
        )
    )
    await db_session.commit()

    await run_site_detectors(
        db_session,
        tenant_id=_SIM_TENANT,
        greenhouse_id=_SIM_GH,
        span_start=_FAULT_START - 2 * HOUR,
        span_end=_FAULT_END + 4 * HOUR,
        trigger="upload",
        raise_on_error=True,
    )
    await db_session.commit()

    episodes = (
        await db_session.execute(
            select(SiteDetectorEpisode).where(SiteDetectorEpisode.tenant_id == _SIM_TENANT)
        )
    ).scalars().all()
    # The fault was detected (shadow), so the check below is not vacuous.
    assert any(
        e.detector_id == "stuck_tolerant" and _utc(e.onset_ts) < _FAULT_END for e in episodes
    ), episodes
    assert {e.mode for e in episodes} == {"shadow"}
    assert all(e.anomaly_episode_id is None for e in episodes)
    count = (
        await db_session.execute(
            select(func.count())
            .select_from(AnomalyEpisodeRecord)
            .where(AnomalyEpisodeRecord.detector.in_(SITE_IDS))
        )
    ).scalar_one()
    assert count == 0
    # The switch, not an unmet budget, kept the site in shadow (REASON_NOT_ENABLED).
    states = (
        await db_session.execute(
            select(SiteDetector)
            .where(
                SiteDetector.tenant_id == _SIM_TENANT,
                SiteDetector.detector_id == "stuck_tolerant",
            )
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    assert states
    for row in states:
        assert (row.state, row.state_reason) == ("shadow", "shadow: alerting not enabled"), (
            row.binding_key,
            row.state,
            row.state_reason,
        )

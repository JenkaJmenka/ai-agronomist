"""A regime-period change applied to stored data at once (ADR-107 D9; task RP-4).

``reconcile_regime_episodes`` deletes the stored site-detector episodes the
marks contradict (crop-assumption episodes with onset in a marked period,
activity episodes whose onset is no longer in an ``empty`` period) and their
linked ``anomaly_episodes`` row of the same detector; ``apply_regime_change``
then recalibrates and re-runs the touched span; the background wrapper owns
the session and swallows errors.

Tenant and greenhouse ids are made up (D12). Fake kinds are this file's own;
the declarations are class attributes, as the runner reads them.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any, Optional

from sqlalchemy import select

from src.api.services import regime_apply
from src.api.services.regime_apply import (
    apply_regime_change,
    reconcile_regime_episodes,
    run_regime_change_in_background,
)
from src.db.models import (
    AnomalyEpisodeRecord,
    GreenhouseRegimePeriod,
    RawReading,
    SiteDetectorEpisode,
)
from src.models.site_detection.contracts import Bound

UTC = dt.timezone.utc
TENANT, GH, GH2 = "t_regime_apply", "gh_regime_apply", "gh_regime_apply_2"
HOUR = dt.timedelta(hours=1)
DAY = dt.timedelta(days=1)

MARK_START, MARK_END = dt.date(2026, 4, 6), dt.date(2026, 4, 10)
IN_PERIOD = dt.datetime(2026, 4, 7, 12, tzinfo=UTC)
OUTSIDE = dt.datetime(2026, 4, 20, 12, tzinfo=UTC)
NEWEST = dt.datetime(2026, 5, 1, 6, tzinfo=UTC)


# --------------------------------------------------------------------------- #
# fake kinds
# --------------------------------------------------------------------------- #


class PlainKind:
    """Declares nothing: no crop assumption, no context in detect."""

    def __init__(self, detector_id: str) -> None:
        self.detector_id = detector_id
        self.lookback_hours = 0.0

    def plan(self, bindings):
        return [Bound("a", ("a",))]

    def calibrate(self, bound, clean_frames_by_week):
        return {}

    def detect(self, bound, frame, params):
        return []


class CropKind(PlainKind):
    """Declares a crop assumption for every episode."""

    declares_crop_assumption = True

    def assumes_crop(self, bound, context, episode):
        return True


class ActivityKind(PlainKind):
    """``detects_with_context = True`` as a class attribute: the activity rule applies."""

    detects_with_context = True

    def detect(self, bound, frame, params, context=None):
        return []


CROP, PLAIN, ACTIVITY = "crop_kind", "plain_kind", "activity_kind"


def _register(monkeypatch, *kinds) -> None:
    monkeypatch.setattr(regime_apply, "registered_detectors", lambda: tuple(kinds))


# --------------------------------------------------------------------------- #
# seeding and reading
# --------------------------------------------------------------------------- #


async def _mark(db, kind: str, start: dt.date = MARK_START, end: Optional[dt.date] = MARK_END,
                *, gh: str = GH) -> GreenhouseRegimePeriod:
    row = GreenhouseRegimePeriod(tenant_id=TENANT, greenhouse_id=gh, kind=kind, start_date=start, end_date=end)
    db.add(row)
    await db.commit()
    return row


def _site_episode(db, det: str, onset: dt.datetime, *, gh: str = GH,
                  anomaly_id: Optional[str] = None) -> SiteDetectorEpisode:
    row = SiteDetectorEpisode(
        tenant_id=TENANT,
        greenhouse_id=gh,
        detector_id=det,
        binding_key="a",
        channel="a",
        channels=["a"],
        mode="alert",
        onset_ts=onset,
        detected_ts=onset,
        end_ts=onset + 2 * HOUR,
        is_ongoing=False,
        evidence={"n": 1},
        trigger="upload",
        anomaly_episode_id=anomaly_id,
    )
    db.add(row)
    return row


def _anomaly(db, episode_id: str, detector: str, onset: dt.datetime, *, gh: str = GH) -> None:
    db.add(
        AnomalyEpisodeRecord(
            id=episode_id,
            tenant_id=TENANT,
            greenhouse_id=gh,
            channel="a",
            detector=detector,
            fault_type="unknown",
            onset_ts=onset,
            end_ts=onset + 2 * HOUR,
            detected_ts=onset,
            duration_seconds=7200,
            severity="unclassified",
            is_ongoing=False,
            path="upload",
        )
    )


async def _seed_rows(db, *, gh: str = GH, newest: dt.datetime = NEWEST) -> None:
    db.add_all(
        RawReading(tenant_id=TENANT, greenhouse_id=gh, timestamp=newest - i * HOUR, source="csv", data={"a": 20.0})
        for i in range(3)
    )
    await db.commit()


async def _site_ids(db, *, gh: str = GH) -> set[str]:
    rows = await db.execute(
        select(SiteDetectorEpisode.id).where(
            SiteDetectorEpisode.tenant_id == TENANT, SiteDetectorEpisode.greenhouse_id == gh
        )
    )
    return set(rows.scalars().all())


async def _anomaly_ids(db) -> set[str]:
    rows = await db.execute(select(AnomalyEpisodeRecord.id).where(AnomalyEpisodeRecord.tenant_id == TENANT))
    return set(rows.scalars().all())


async def _reconcile(db, gh: str = GH) -> int:
    return await reconcile_regime_episodes(db, tenant_id=TENANT, greenhouse_id=gh)


# --------------------------------------------------------------------------- #
# reconcile: crop-assumption episodes
# --------------------------------------------------------------------------- #


async def test_removes_a_crop_assumption_episode_with_onset_in_a_newly_marked_period_and_its_linked_anomaly_row(
    db_session, monkeypatch
):
    _register(monkeypatch, CropKind(CROP))
    _anomaly(db_session, "ae-crop", CROP, IN_PERIOD)
    gone = _site_episode(db_session, CROP, IN_PERIOD, anomaly_id="ae-crop")
    await db_session.commit()
    assert await _site_ids(db_session) == {gone.id}
    await _mark(db_session, "no_crop")

    assert await _reconcile(db_session) == 1
    assert await _site_ids(db_session) == set()
    assert await _anomaly_ids(db_session) == set()


async def test_keeps_a_crop_assumption_episode_with_onset_outside_every_period(db_session, monkeypatch):
    _register(monkeypatch, CropKind(CROP))
    _anomaly(db_session, "ae-out", CROP, OUTSIDE)
    kept = _site_episode(db_session, CROP, OUTSIDE, anomaly_id="ae-out")
    # One hour before the period's first day: outside too.
    before = _site_episode(db_session, CROP, dt.datetime(2026, 4, 5, 23, tzinfo=UTC))
    await db_session.commit()
    await _mark(db_session, "empty")

    assert await _reconcile(db_session) == 0
    assert await _site_ids(db_session) == {kept.id, before.id}
    assert await _anomaly_ids(db_session) == {"ae-out"}


async def test_keeps_an_episode_of_a_kind_that_declares_no_crop_assumption(db_session, monkeypatch):
    _register(monkeypatch, PlainKind(PLAIN), CropKind(CROP))
    _anomaly(db_session, "ae-plain", PLAIN, IN_PERIOD)
    kept = _site_episode(db_session, PLAIN, IN_PERIOD, anomaly_id="ae-plain")
    # Control: a crop-assumption episode at the same onset does go.
    _site_episode(db_session, CROP, IN_PERIOD)
    await db_session.commit()
    await _mark(db_session, "no_crop")

    assert await _reconcile(db_session) == 1
    assert await _site_ids(db_session) == {kept.id}
    assert await _anomaly_ids(db_session) == {"ae-plain"}


async def test_does_not_delete_a_linked_anomaly_row_of_another_detector(db_session, monkeypatch):
    _register(monkeypatch, CropKind(CROP))
    # The link points at a row another detector wrote: it is not this episode's row.
    _anomaly(db_session, "ae-other", "stuck_fault", IN_PERIOD)
    _site_episode(db_session, CROP, IN_PERIOD, anomaly_id="ae-other")
    await db_session.commit()
    await _mark(db_session, "empty")

    assert await _reconcile(db_session) == 1
    assert await _site_ids(db_session) == set()
    assert await _anomaly_ids(db_session) == {"ae-other"}


async def test_does_not_touch_a_legacy_upload_episode_in_the_period(db_session, monkeypatch):
    _register(monkeypatch, CropKind(CROP), ActivityKind(ACTIVITY))
    # Legacy upload rules write anomaly_episodes rows only (no site_detector_episodes row).
    _anomaly(db_session, "ae-legacy-stuck", "stuck_fault", IN_PERIOD)
    _anomaly(db_session, "ae-legacy-stat", "statistical", OUTSIDE)
    _anomaly(db_session, "ae-crop", CROP, IN_PERIOD)
    _site_episode(db_session, CROP, IN_PERIOD, anomaly_id="ae-crop")
    await db_session.commit()
    await _mark(db_session, "empty")

    assert await _reconcile(db_session) == 1
    assert await _anomaly_ids(db_session) == {"ae-legacy-stuck", "ae-legacy-stat"}


# --------------------------------------------------------------------------- #
# reconcile: activity episodes
# --------------------------------------------------------------------------- #


async def test_removes_an_activity_episode_whose_period_was_deleted(db_session, monkeypatch):
    _register(monkeypatch, ActivityKind(ACTIVITY))
    period = await _mark(db_session, "empty")
    _anomaly(db_session, "ae-act", ACTIVITY, IN_PERIOD)
    _site_episode(db_session, ACTIVITY, IN_PERIOD, anomaly_id="ae-act")
    await db_session.commit()
    await db_session.delete(period)
    await db_session.commit()

    assert await _reconcile(db_session) == 1
    assert await _site_ids(db_session) == set()
    assert await _anomaly_ids(db_session) == set()


async def test_keeps_an_activity_episode_whose_onset_is_still_in_an_empty_period(db_session, monkeypatch):
    _register(monkeypatch, ActivityKind(ACTIVITY))
    period = await _mark(db_session, "empty")
    _anomaly(db_session, "ae-act", ACTIVITY, IN_PERIOD)
    kept = _site_episode(db_session, ACTIVITY, IN_PERIOD, anomaly_id="ae-act")
    # The period was shortened but still holds the onset; another onset fell out of it.
    gone = _site_episode(db_session, ACTIVITY, dt.datetime(2026, 4, 9, 12, tzinfo=UTC))
    period.end_date = dt.date(2026, 4, 8)
    await db_session.commit()

    assert await _reconcile(db_session) == 1
    ids = await _site_ids(db_session)
    assert ids == {kept.id} and gone.id not in ids
    assert await _anomaly_ids(db_session) == {"ae-act"}


async def test_removes_an_activity_episode_when_its_period_changed_to_no_crop(db_session, monkeypatch):
    _register(monkeypatch, ActivityKind(ACTIVITY))
    period = await _mark(db_session, "empty")
    _anomaly(db_session, "ae-act", ACTIVITY, IN_PERIOD)
    _site_episode(db_session, ACTIVITY, IN_PERIOD, anomaly_id="ae-act")
    await db_session.commit()
    assert await _reconcile(db_session) == 0  # still empty: kept
    period.kind = "no_crop"
    await db_session.commit()

    assert await _reconcile(db_session) == 1
    assert await _site_ids(db_session) == set()
    assert await _anomaly_ids(db_session) == set()


# --------------------------------------------------------------------------- #
# apply: recalibrate and re-run
# --------------------------------------------------------------------------- #


class _Recorder:
    def __init__(self, monkeypatch) -> None:
        self.calls: list[tuple[str, dict]] = []

        async def calibrate(db, **kw):
            self.calls.append(("calibrate", kw))

        async def run(db, **kw):
            self.calls.append(("run", kw))
            return 0

        monkeypatch.setattr(regime_apply, "calibrate_site_detectors", calibrate)
        monkeypatch.setattr(regime_apply, "run_site_detectors", run)

    def of(self, name: str) -> list[dict]:
        return [kw for n, kw in self.calls if n == name]


async def _apply(db, span_start: dt.datetime, span_end: Optional[dt.datetime], gh: str = GH) -> None:
    await apply_regime_change(db, tenant_id=TENANT, greenhouse_id=gh, span_start=span_start, span_end=span_end)


async def test_recalibrates_and_re_runs_the_touched_span_with_trigger_upload_and_without_calibration_in_the_run(
    db_session, monkeypatch
):
    monkeypatch.delenv("SITE_DETECTORS_ENABLED", raising=False)
    _register(monkeypatch, CropKind(CROP))
    _site_episode(db_session, CROP, IN_PERIOD)
    await _seed_rows(db_session)
    await _mark(db_session, "empty")
    rec = _Recorder(monkeypatch)
    start = dt.datetime(2026, 4, 6, tzinfo=UTC)
    end = dt.datetime(2026, 4, 11, tzinfo=UTC)

    await _apply(db_session, start, end)

    assert [n for n, _ in rec.calls] == ["calibrate", "run"]
    (cal,) = rec.of("calibrate")
    assert cal == {"tenant_id": TENANT, "greenhouse_id": GH, "until": NEWEST}
    (run,) = rec.of("run")
    assert run == {
        "tenant_id": TENANT,
        "greenhouse_id": GH,
        "span_start": start,
        "span_end": end,
        "trigger": "upload",
        "calibrate": False,
    }
    # The reconcile ran first: the contradicted episode is gone.
    assert await _site_ids(db_session) == set()


async def test_cuts_the_span_at_the_newest_stored_row(db_session, monkeypatch):
    monkeypatch.delenv("SITE_DETECTORS_ENABLED", raising=False)
    _register(monkeypatch)
    await _seed_rows(db_session)
    # A synthetic row later than the newest real row does not count.
    db_session.add(
        RawReading(tenant_id=TENANT, greenhouse_id=GH, timestamp=NEWEST + 5 * DAY,
                   source="synthetic:spike", data={"a": 1.0})
    )
    await db_session.commit()
    rec = _Recorder(monkeypatch)
    start = dt.datetime(2026, 4, 6, tzinfo=UTC)

    await _apply(db_session, start, None)  # open end
    await _apply(db_session, start, NEWEST + 10 * DAY)  # end after the newest row
    await _apply(db_session, NEWEST + DAY, NEWEST + 3 * DAY)  # wholly after the newest row: no run

    assert [kw["span_end"] for kw in rec.of("run")] == [NEWEST, NEWEST]
    assert [kw["span_start"] for kw in rec.of("run")] == [start, start]
    assert [kw["until"] for kw in rec.of("calibrate")] == [NEWEST, NEWEST, NEWEST]


async def test_does_nothing_when_the_site_detectors_are_disabled(db_session, monkeypatch):
    _register(monkeypatch, CropKind(CROP))
    kept = _site_episode(db_session, CROP, IN_PERIOD)
    await _seed_rows(db_session)
    await _mark(db_session, "empty")
    rec = _Recorder(monkeypatch)
    monkeypatch.setenv("SITE_DETECTORS_ENABLED", "false")

    await _apply(db_session, dt.datetime(2026, 4, 6, tzinfo=UTC), None)

    assert rec.calls == []
    assert await _site_ids(db_session) == {kept.id}

    # Control: switched on, the same call reconciles and runs.
    monkeypatch.setenv("SITE_DETECTORS_ENABLED", "true")
    await _apply(db_session, dt.datetime(2026, 4, 6, tzinfo=UTC), None)
    assert [n for n, _ in rec.calls] == ["calibrate", "run"]
    assert await _site_ids(db_session) == set()


async def test_another_greenhouse_of_the_tenant_is_not_touched(db_session, monkeypatch):
    monkeypatch.delenv("SITE_DETECTORS_ENABLED", raising=False)
    _register(monkeypatch, CropKind(CROP), ActivityKind(ACTIVITY))
    # GH2 has no period: its activity episode would go if GH2 were reconciled.
    _anomaly(db_session, "ae-gh2-crop", CROP, IN_PERIOD, gh=GH2)
    gh2_crop = _site_episode(db_session, CROP, IN_PERIOD, gh=GH2, anomaly_id="ae-gh2-crop")
    gh2_act = _site_episode(db_session, ACTIVITY, IN_PERIOD, gh=GH2)
    # A GH episode whose link names a GH2 row of the same detector: not GH's row.
    _site_episode(db_session, CROP, IN_PERIOD + HOUR, anomaly_id="ae-gh2-linked")
    _anomaly(db_session, "ae-gh2-linked", CROP, IN_PERIOD + HOUR, gh=GH2)
    await _seed_rows(db_session)
    await _mark(db_session, "empty")
    rec = _Recorder(monkeypatch)

    await _apply(db_session, dt.datetime(2026, 4, 6, tzinfo=UTC), None)

    assert await _site_ids(db_session) == set()
    assert await _site_ids(db_session, gh=GH2) == {gh2_crop.id, gh2_act.id}
    assert await _anomaly_ids(db_session) == {"ae-gh2-crop", "ae-gh2-linked"}
    assert {kw["greenhouse_id"] for _, kw in rec.calls} == {GH}


# --------------------------------------------------------------------------- #
# the background wrapper
# --------------------------------------------------------------------------- #


async def test_the_background_wrapper_logs_and_swallows_an_error(monkeypatch, caplog):
    class _Session:
        committed = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc: Any) -> bool:
            return False

        async def commit(self) -> None:
            _Session.committed = True

    seen: list[dict] = []

    async def boom(db, **kw):
        seen.append(kw)
        raise RuntimeError("pass failed")

    monkeypatch.setattr(regime_apply, "AsyncSessionLocal", _Session)
    monkeypatch.setattr(regime_apply, "apply_regime_change", boom)
    start = dt.datetime(2026, 4, 6, tzinfo=UTC)

    with caplog.at_level(logging.WARNING, logger=regime_apply.__name__):
        await run_regime_change_in_background(TENANT, GH, start, None)  # must not raise

    assert seen == [{"tenant_id": TENANT, "greenhouse_id": GH, "span_start": start, "span_end": None}]
    assert _Session.committed is False
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING and r.name == regime_apply.__name__]
    assert len(warnings) == 1
    assert TENANT in warnings[0].getMessage() and GH in warnings[0].getMessage()
    assert warnings[0].exc_info is not None


async def test_the_background_wrapper_commits_after_a_pass(monkeypatch):
    class _Session:
        committed = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc: Any) -> bool:
            return False

        async def commit(self) -> None:
            _Session.committed = True

    async def ok(db, **kw):
        return None

    monkeypatch.setattr(regime_apply, "AsyncSessionLocal", _Session)
    monkeypatch.setattr(regime_apply, "apply_regime_change", ok)

    await run_regime_change_in_background(TENANT, GH, dt.datetime(2026, 4, 6, tzinfo=UTC), None)

    assert _Session.committed is True

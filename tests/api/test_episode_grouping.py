"""Detection-time episode grouping (Tasks 3 + 5).

Acceptance tests:
  1. The post-release run is grouped into episodes, not one per row
  2. Every episode reports start, end, duration
  3. The stuck fault, not a post-release excursion, is the top-scoring event
  4. A genuine out-of-bounds excursion still produces an alert
  5. Two anomalies separated by a long gap remain TWO episodes
  6. Different channels at the same timestamp are distinct episodes
  7. The upload path never tags ``is_recovery``

Scope note (Task 5): ``is_recovery`` was repurposed from a same-channel
score cap into cross-channel tagging, and the tagging is computed at QUERY
time only -- ``src/api/services/anomaly_episode_service.py``, because a
fault can release in a different upload from the one that produced the hit
(``docs/handoff/task5_spec.md`` §2).  The upload path this module exercises
therefore reports ``is_recovery=False`` on every episode, which
``TestFixtureAEpisodes.test_upload_path_never_tags_is_recovery`` pins.  The
tagging behaviour itself is covered by
``tests/api/test_recovery_tag_window.py`` and
``tests/api/test_recovery_tag_fixture_a.py``.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from src.api.schemas.sensor_data import UploadHighAnomalyDetail
from src.api.services.upload_portions import (
    PortionScores,
    StatCarry,
    finalize_scores_with_screen,
    score_portion,
)
from src.config import (
    EPISODE_GAP_SECONDS,
    LATENT_DIM,
    STUCK_WALLCLOCK_MIN_HOURS,
)
from src.models.episode_grouper import (
    AnomalyEpisode,
    group_alerts_into_episodes,
)
from src.models.inference import AnomalyDetector
from src.models.stuck_fault_detector import (
    FaultWindow,
    StuckCarry,
    WallclockStuckDetector,
)
from tests._rolling_z_alert_list import every_scored_column_alerts

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
FIXTURE_A = FIXTURES / "native_dec_stuck_fault.csv"
FIXTURE_B = FIXTURES / "native_july_clearsky.csv"

FAULT_ONSET = datetime(2026, 12, 18, 13, 0, 0, tzinfo=timezone.utc)
FREEZE_END = datetime(2026, 12, 25, 8, 55, 0, tzinfo=timezone.utc)


def _parse_onset(ts: str) -> datetime:
    """Parse an ISO timestamp to a UTC-aware datetime for onset comparison."""
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _make_enriched_side_effect(score_fn):
    """Build a predict_batch_enriched mock."""
    def side_effect(seqs):
        scores = score_fn(seqs)
        batch_size = len(scores)
        embeddings = np.zeros((batch_size, LATENT_DIM), dtype=np.float32)
        uncertainties = np.full(batch_size, 0.1, dtype=np.float32)
        return scores, embeddings, uncertainties
    return side_effect


def _run_fixture_through_upload(fixture_path: Path):
    """Score a native fixture CSV, returning (response, stuck_carry)."""
    from src.api.services.cold_run_upload import run_cold_run_upload
    from src.vendors.csv_adapter import CSVAdapter
    import asyncio

    adapter = CSVAdapter({"filepath": str(fixture_path)})
    adapter.connect()

    with patch("src.models.inference.AnomalyDetector.predict_batch_enriched") as mock_pred:
        mock_pred.side_effect = _make_enriched_side_effect(
            lambda seqs: np.full(len(seqs), 0.05, dtype=np.float32)
        )
        detector = AnomalyDetector.__new__(AnomalyDetector)
        detector._model = None
        detector.predict_batch_enriched = mock_pred

        captured_carry: list[StuckCarry] = []
        finalize_calls: list[int] = []
        original_finalize = finalize_scores_with_screen

        def _capturing_finalize(portions, **kwargs):
            # The carry after the end-of-file flush (what the in-place
            # mutation of the old StuckCarry used to expose). The result is
            # returned unchanged (all four values).
            finalize_calls.append(1)
            result = original_finalize(portions, **kwargs)
            if result[2].stuck is not None:
                captured_carry.append(result[2].stuck.to_carry())
            return result

        with patch(
            "src.api.services.cold_run_upload.finalize_scores_with_screen",
            side_effect=_capturing_finalize,
        ):
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None

            coro = run_cold_run_upload(
                tmp_path=str(fixture_path),
                adapter=adapter,
                detector=detector,
                tenant_id="test_tenant",
                greenhouse_id="test_gh",
            )

            if loop is not None and loop.is_running():
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                    response, _ = pool.submit(asyncio.run, coro).result()
            else:
                response, _ = asyncio.run(coro)

    assert len(finalize_calls) > 0, (
        "the patch of src.api.services.cold_run_upload.finalize_scores_with_screen "
        "was never called: the stuck carry capture did not fire"
    )
    assert captured_carry, (
        "src.api.services.cold_run_upload.finalize_scores_with_screen returned "
        "no stuck state after the flush"
    )
    carry = captured_carry[0]
    return response, carry


# ---------------------------------------------------------------------------
# Fixture A integration tests
# ---------------------------------------------------------------------------

class TestFixtureAEpisodes:
    """Fixture A (native_dec_stuck_fault.csv) episode grouping."""

    @pytest.fixture(autouse=True)
    def _load_fixture(self):
        assert FIXTURE_A.is_file(), f"Fixture A not found: {FIXTURE_A}"
        # T-ST-3: fixture A's statistical rows are on pipe, deficit and canopy
        # columns; this grouping mechanism test runs on the path before the
        # rolling-z allow-list.
        with every_scored_column_alerts():
            self.response, self.stuck_carry = _run_fixture_through_upload(FIXTURE_A)
        self.episodes = self.response.episodes
        self.stuck_episodes = [
            e for e in self.episodes if e.detector == "stuck_fault"
        ]
        self.statistical_episodes = [
            e for e in self.episodes if e.detector == "statistical"
        ]
        self.post_release_episodes = [
            e for e in self.statistical_episodes
            if _parse_onset(e.start_ts) > FREEZE_END
        ]

    def test_post_release_alerts_group_into_episodes_not_raw_rows(self):
        """The run after the 2026-12-25 release is grouped, not one-per-row.

        Task 3 acceptance 1.  The alerts that follow the final release are
        contiguous 5-minute samples; emitting one episode per alert row is
        the defect this guards.  Measured on fixture A: 9 contiguous
        ``measured_hd`` alert rows (09:10-09:50) collapse into 1 episode.

        ``calculated_heating_temp`` is deliberately absent.  It is a
        climate-computer setpoint, not a sensor, so it is excluded from
        cold-run statistical scoring by ``COLD_RUN_STAT_EXCLUDE_SUBSTRINGS``
        ("heating", orchestrator decision 2026-11-23).  Before that change
        it contributed 27 more post-release rows and a second episode, all
        knock-on effects of the stuck fault that ``stuck_fault`` already
        reports.  The separate setpoint assertion at the end catches a
        regression that re-includes setpoints.
        """
        episodes = [(e.channel, e.start_ts) for e in self.post_release_episodes]
        assert len(self.post_release_episodes) == 1, (
            f"Expected 1 post-release episode, got {episodes}"
        )
        assert self.post_release_episodes[0].channel == "measured_hd", (
            f"Expected the post-release episode on measured_hd, got {episodes}"
        )
        total_samples = sum(e.sample_count for e in self.post_release_episodes)
        assert total_samples == 9, (
            f"Expected 9 grouped alert rows, got {total_samples}"
        )
        # The property itself: rows are grouped, not one episode per row.
        assert total_samples > len(self.post_release_episodes), (
            f"{total_samples} alert rows produced "
            f"{len(self.post_release_episodes)} episodes -- not grouped"
        )
        # Setpoints stay excluded.  Checked over every statistical episode,
        # not only post-release ones, so a regression that re-includes
        # setpoints fails here in whichever window it shows up.
        setpoint_episodes = [
            (e.channel, e.start_ts)
            for e in self.statistical_episodes
            if e.channel == "calculated_heating_temp"
        ]
        assert setpoint_episodes == [], (
            f"Setpoint calculated_heating_temp produced statistical "
            f"episodes: {setpoint_episodes}"
        )

    def test_episode_has_start_end_duration(self):
        """Each episode reports start_ts, end_ts, and duration_seconds."""
        for ep in self.episodes:
            assert ep.start_ts is not None, "Missing start_ts"
            assert ep.end_ts is not None, "Missing end_ts"
            assert ep.duration_seconds >= 0.0, "Negative duration"
            assert ep.sample_count >= 1, "Empty episode"

    def test_stuck_fault_is_the_highest_scoring_episode(self):
        """Task 3 acceptance 3: no excursion outranks the fault itself.

        Stated over every statistical episode rather than over the tagged
        ones: Task 5 moved tagging to query time, so an ``is_recovery``
        filter here would select nothing and the check would pass
        vacuously.  The invariant it was guarding -- a post-fault
        excursion must not be the loudest event in the run -- is
        unchanged and is what this asserts.
        """
        assert self.episodes, "No episodes produced — the check would be vacuous"
        highest_episode = max(self.episodes, key=lambda e: e.peak_score)
        assert highest_episode.detector == "stuck_fault", (
            f"Expected stuck_fault as highest scorer, got {highest_episode.detector}"
        )
        for episode in self.statistical_episodes:
            assert episode.peak_score < highest_episode.peak_score, (
                f"Statistical episode on {episode.channel} "
                f"(peak={episode.peak_score}) outranks the stuck fault "
                f"(peak={highest_episode.peak_score})"
            )

    def test_stuck_fault_episode_exists(self):
        """At least one stuck_fault episode for humidity must exist."""
        humidity_stuck = [
            e for e in self.stuck_episodes if e.channel == "humidity"
        ]
        assert len(humidity_stuck) >= 1, (
            f"Expected ≥1 humidity stuck_fault episode, "
            f"got {len(humidity_stuck)}"
        )

    # ``test_stuck_fault_outranks_recovery`` stood here as a strict xfail
    # waiting for Task 5.  It is removed rather than unmarked: it asserted a
    # non-empty ``humidity_recovery`` list as its own precondition, and
    # ``is_recovery`` no longer means "same channel as a just-released
    # fault" — it now means the OPPOSITE, a channel other than the faulted
    # one, so a humidity episode can never be tagged against a humidity
    # fault and that precondition is unsatisfiable by construction, not
    # merely unmet today.  The invariant it expressed — a stuck fault
    # outranks the excursions around it, and tagging changes no ranking —
    # survives in ``test_stuck_fault_is_the_highest_scoring_episode`` above
    # and, for the tagged cross-channel case the field now describes, in
    # ``tests/api/test_recovery_tag_fixture_a.py``.
    #
    # ``test_recovery_score_capped`` stood beside it, asserting
    # ``peak_score <= RECOVERY_SCORE_CAP``.  That constant is deleted and
    # tagging must not touch ``peak_score`` at all, so the assertion is
    # replaced by its inverse — scores are left alone — pinned where
    # tagging actually happens, in
    # ``test_recovery_tag_window.py::TestTaggingDoesNotRescore``.

    def test_upload_path_never_tags_is_recovery(self):
        """The upload response reports ``is_recovery=False`` on every episode.

        Not an accident of this fixture: the tagging needs a released
        fault's ``release_ts``, which can belong to an earlier upload that
        this in-memory detection pass never sees, so the upload path
        deliberately computes nothing (``docs/handoff/task5_spec.md`` §2).
        A True here means the deleted detection-time computation came back.
        """
        tagged = [e for e in self.episodes if e.is_recovery]
        assert tagged == [], (
            f"Upload path tagged {[(e.channel, e.start_ts) for e in tagged]}; "
            f"is_recovery is query-time only"
        )

    # --- Regression assertions (Correction 2) ----------------------------

    def test_main_fault_episode_exists_by_onset(self):
        """A stuck_fault episode on humidity with onset 2026-12-18T13:00:00Z
        must exist — the 163 h main fault specifically, not 'at least one'."""
        humidity_stuck = [
            e for e in self.stuck_episodes if e.channel == "humidity"
        ]
        main_faults = [
            e for e in humidity_stuck
            if e.onset_ts is not None
            and _parse_onset(e.onset_ts) == FAULT_ONSET
        ]
        assert len(main_faults) == 1, (
            f"Expected exactly 1 main-fault episode (onset {FAULT_ONSET}), "
            f"got {len(main_faults)}; onsets: "
            f"{[e.onset_ts for e in humidity_stuck]}"
        )

    def test_main_fault_duration_is_163_83h(self):
        """The main fault's frozen duration must be 163.83 h (ground truth
        from NATIVE_FIXTURES.md: onset 2026-12-18T13:00 → last frozen
        sample 2026-12-25T08:50, wall-clock 163.83 h)."""
        humidity_stuck = [
            e for e in self.stuck_episodes if e.channel == "humidity"
        ]
        main_faults = [
            e for e in humidity_stuck
            if e.onset_ts is not None
            and _parse_onset(e.onset_ts) == FAULT_ONSET
        ]
        assert len(main_faults) == 1, "Main fault episode missing"
        ep = main_faults[0]
        duration_hours = ep.duration_seconds / 3600.0
        assert round(duration_hours, 2) == 163.83, (
            f"Main fault duration {duration_hours:.4f} h "
            f"(rounded: {round(duration_hours, 2)}) != 163.83 h"
        )

    def test_no_statistical_episode_with_urgent_severity(self):
        """No episode may combine detector='statistical' with
        severity='urgent' — that combination is an artefact of
        cross-detector merge and must not exist."""
        bad_episodes = [
            e for e in self.episodes
            if e.detector == "statistical" and e.severity == "urgent"
        ]
        assert len(bad_episodes) == 0, (
            f"Found {len(bad_episodes)} statistical+urgent episodes; "
            f"channels: {[e.channel for e in bad_episodes]}"
        )

    def test_every_stuck_fault_has_positive_duration(self):
        """Every stuck_fault episode must have duration_seconds > 0."""
        for ep in self.stuck_episodes:
            assert ep.duration_seconds > 0, (
                f"stuck_fault episode on {ep.channel} "
                f"(onset={ep.onset_ts}) has duration_seconds=0"
            )

    def test_prior_freeze_durations_match_ground_truth(self):
        """The three prior freezes (before the main fault) must report
        their ground-truth durations from NATIVE_FIXTURES.md:
        34.83 h, 22.08 h, 47.92 h."""
        humidity_stuck = [
            e for e in self.stuck_episodes if e.channel == "humidity"
        ]
        # Expected: (onset_iso_prefix, duration_hours)
        expected_prior = [
            ("2026-12-14T00:00:00", 34.83),
            ("2026-12-15T11:05:00", 22.08),
            ("2026-12-16T11:20:00", 47.92),
        ]
        for onset_prefix, expected_h in expected_prior:
            matching = [
                e for e in humidity_stuck
                if e.onset_ts is not None
                and e.onset_ts.startswith(onset_prefix)
            ]
            assert len(matching) == 1, (
                f"Expected 1 episode with onset {onset_prefix}, "
                f"got {len(matching)}; onsets: "
                f"{[e.onset_ts for e in humidity_stuck]}"
            )
            actual_h = round(matching[0].duration_seconds / 3600.0, 2)
            assert actual_h == expected_h, (
                f"Episode onset={onset_prefix}: "
                f"duration {actual_h} h != expected {expected_h} h"
            )


# ---------------------------------------------------------------------------
# Fixture B — no stuck_fault episodes
# ---------------------------------------------------------------------------

class TestFixtureBNoStuckEpisodes:
    """Fixture B (native_july_clearsky.csv) — zero stuck_fault episodes."""

    @pytest.fixture(autouse=True)
    def _load_fixture(self):
        assert FIXTURE_B.is_file(), f"Fixture B not found: {FIXTURE_B}"
        self.response, self.stuck_carry = _run_fixture_through_upload(FIXTURE_B)
        self.episodes = self.response.episodes

    def test_zero_stuck_fault_episodes(self):
        """Clean July data must not produce stuck_fault episodes."""
        stuck = [e for e in self.episodes if e.detector == "stuck_fault"]
        assert len(stuck) == 0, (
            f"Expected 0 stuck_fault episodes, got {len(stuck)}"
        )


# ---------------------------------------------------------------------------
# Genuine excursion regression
# ---------------------------------------------------------------------------

class TestGenuineExcursionStillAlerted:
    """A real out-of-bounds excursion must still produce an alert."""

    def test_synthetic_excursion_detected(self):
        """Inject a genuine anomaly and verify it's not suppressed."""
        alerts = [
            UploadHighAnomalyDetail(
                score=0.85,
                timestamp="2026-06-01T12:00:00+00:00",
                detector="statistical",
                column="temperature",
                severity="critical",
                z_score=8.5,
            ),
        ]
        episodes = group_alerts_into_episodes(alerts)
        assert len(episodes) == 1
        assert episodes[0].channel == "temperature"
        assert episodes[0].peak_score == 0.85
        assert not episodes[0].is_recovery


# ---------------------------------------------------------------------------
# Gap separation
# ---------------------------------------------------------------------------

class TestGapSeparatesEpisodes:
    """Two anomalies on the same channel separated by a long quiet gap
    must remain TWO episodes, not one merged episode."""

    def test_long_gap_splits_episodes(self):
        """Gap > EPISODE_GAP_SECONDS → two episodes."""
        gap = EPISODE_GAP_SECONDS + 60  # 1 minute beyond threshold
        t1 = "2026-06-01T10:00:00+00:00"
        t2_dt = datetime(2026, 6, 1, 10, 0, 0, tzinfo=timezone.utc) + timedelta(seconds=gap)
        t2 = t2_dt.isoformat()

        alerts = [
            UploadHighAnomalyDetail(
                score=0.7,
                timestamp=t1,
                detector="statistical",
                column="humidity",
                severity="warning",
                z_score=6.0,
            ),
            UploadHighAnomalyDetail(
                score=0.8,
                timestamp=t2,
                detector="statistical",
                column="humidity",
                severity="critical",
                z_score=7.5,
            ),
        ]
        episodes = group_alerts_into_episodes(alerts)
        humidity_episodes = [e for e in episodes if e.channel == "humidity"]
        assert len(humidity_episodes) == 2, (
            f"Expected 2 humidity episodes with gap {gap}s, "
            f"got {len(humidity_episodes)}"
        )

    def test_short_gap_merges_episodes(self):
        """Gap < EPISODE_GAP_SECONDS → one episode."""
        gap = EPISODE_GAP_SECONDS - 60  # 1 minute within threshold
        t1 = "2026-06-01T10:00:00+00:00"
        t2_dt = datetime(2026, 6, 1, 10, 0, 0, tzinfo=timezone.utc) + timedelta(seconds=gap)
        t2 = t2_dt.isoformat()

        alerts = [
            UploadHighAnomalyDetail(
                score=0.7,
                timestamp=t1,
                detector="statistical",
                column="humidity",
                severity="warning",
                z_score=6.0,
            ),
            UploadHighAnomalyDetail(
                score=0.8,
                timestamp=t2,
                detector="statistical",
                column="humidity",
                severity="critical",
                z_score=7.5,
            ),
        ]
        episodes = group_alerts_into_episodes(alerts)
        humidity_episodes = [e for e in episodes if e.channel == "humidity"]
        assert len(humidity_episodes) == 1, (
            f"Expected 1 merged humidity episode with gap {gap}s, "
            f"got {len(humidity_episodes)}"
        )
        assert humidity_episodes[0].peak_score == 0.8
        assert humidity_episodes[0].sample_count == 2


# ---------------------------------------------------------------------------
# Different channels are distinct episodes
# ---------------------------------------------------------------------------

class TestDifferentChannelsDistinct:
    """Anomalies on different channels at the same timestamp must be
    distinct episodes, not merged."""

    def test_concurrent_different_channels(self):
        """Two channels at the same instant → two episodes."""
        ts = "2026-06-01T12:00:00+00:00"
        alerts = [
            UploadHighAnomalyDetail(
                score=0.75,
                timestamp=ts,
                detector="statistical",
                column="humidity",
                severity="warning",
                z_score=7.0,
            ),
            UploadHighAnomalyDetail(
                score=0.80,
                timestamp=ts,
                detector="statistical",
                column="temperature",
                severity="critical",
                z_score=8.0,
            ),
        ]
        episodes = group_alerts_into_episodes(alerts)
        channels = {e.channel for e in episodes}
        assert "humidity" in channels
        assert "temperature" in channels
        assert len(episodes) == 2


# ---------------------------------------------------------------------------
# Task 2b: early detection acceptance
# ---------------------------------------------------------------------------

class TestEarlyDetectionFixtureA:
    """Task 2b: stuck_fault alert is emitted STRICTLY EARLIER than freeze end."""

    @pytest.fixture(autouse=True)
    def _load_fixture(self):
        assert FIXTURE_A.is_file()
        self.response, self.carry = _run_fixture_through_upload(FIXTURE_A)
        self.stuck_alerts = [
            h for h in self.response.high_anomalies
            if h.detector == "stuck_fault" and h.column == "humidity"
        ]

    def test_alert_emitted_before_freeze_end(self):
        """detected_ts must be STRICTLY EARLIER than 2026-12-25T08:55:00Z."""
        # Find the main fault alert (onset near FAULT_ONSET)
        main_alert = None
        for alert in self.stuck_alerts:
            ts = datetime.fromisoformat(
                alert.timestamp.replace("Z", "+00:00")
            )
            if abs((ts - FAULT_ONSET).total_seconds()) < 3600:
                main_alert = alert
                break
        assert main_alert is not None, "No alert near main fault onset"
        assert main_alert.detected_ts is not None

        detected_dt = datetime.fromisoformat(
            main_alert.detected_ts.replace("Z", "+00:00")
        )
        assert detected_dt < FREEZE_END, (
            f"detected_ts {detected_dt} not before freeze end {FREEZE_END}"
        )

    def test_latency_bounded_by_gate(self):
        """Measured latency must be <= gate + one sampling interval."""
        main_alert = None
        for alert in self.stuck_alerts:
            ts = datetime.fromisoformat(
                alert.timestamp.replace("Z", "+00:00")
            )
            if abs((ts - FAULT_ONSET).total_seconds()) < 3600:
                main_alert = alert
                break
        assert main_alert is not None
        assert main_alert.detected_ts is not None

        onset_dt = datetime.fromisoformat(
            main_alert.timestamp.replace("Z", "+00:00")
        )
        detected_dt = datetime.fromisoformat(
            main_alert.detected_ts.replace("Z", "+00:00")
        )
        latency_h = (detected_dt - onset_dt).total_seconds() / 3600.0

        # Gate + one sampling interval (300s = 0.083h)
        max_latency = STUCK_WALLCLOCK_MIN_HOURS + 0.1
        assert latency_h <= max_latency, (
            f"Latency {latency_h:.2f}h exceeds gate+margin {max_latency}h"
        )
        assert latency_h > 0.0, (
            "Latency is 0.00h — tautological bug"
        )

    def test_onset_field_still_reports_freeze_onset(self):
        """The alert's timestamp (onset) must still be 2026-12-18T13:00:00Z."""
        main_alert = None
        for alert in self.stuck_alerts:
            ts = datetime.fromisoformat(
                alert.timestamp.replace("Z", "+00:00")
            )
            if abs((ts - FAULT_ONSET).total_seconds()) < 3600:
                main_alert = alert
                break
        assert main_alert is not None
        onset_dt = datetime.fromisoformat(
            main_alert.timestamp.replace("Z", "+00:00")
        )
        assert onset_dt == FAULT_ONSET, (
            f"Onset {onset_dt} != expected {FAULT_ONSET}"
        )

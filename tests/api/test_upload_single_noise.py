"""Upload rule SR1 (ADR-101 section 11.18.3): a noise group of one instant goes.

After the fault-window suppression, ``_finalize_scores_shared`` drops every
noise hit whose channel and instant are those of a grouper group whose start
and end are the same instant. Such a hit is then neither a high anomaly, nor an
episode, nor a reading mark. Every other noise hit, every hit of another
detector and every hit whose timestamp does not parse stays.

Inputs are built by hand; all timestamps come from a closed formula. The gap is
read from ``src.config.EPISODE_GAP_SECONDS``, never typed.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.api.schemas.sensor_data import StatisticalAnomalyDetail, UploadHighAnomalyDetail
from src.api.services.upload_portions import (
    PortionScores,
    _drop_single_noise_hits,
    finalize_scores,
    finalize_scores_with_screen,
)
from src.config import COLD_RUN_STAT_POST_RELEASE_SUPPRESS_HOURS, EPISODE_GAP_SECONDS
from src.models.episode_grouper import group_alerts_into_episodes
from src.models.scoring.stream_stages import RollingZState, StuckStageState, UploadStreamState
from src.models.stuck_fault_detector import FaultWindow, StuckCarry

T0 = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
GAP = timedelta(seconds=EPISODE_GAP_SECONDS)
STEP = timedelta(minutes=5)
TEMP = "temperature"
HUM = "humidity"


def _at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def _noise(when: datetime | str, column: str) -> UploadHighAnomalyDetail:
    stamp = when if isinstance(when, str) else when.isoformat()
    return UploadHighAnomalyDetail(
        score=1.0,
        timestamp=stamp,
        detector="noise",
        column=column,
        severity="high",
        method="variance_ratio",
    )


def _state(stuck: StuckStageState | None = None) -> UploadStreamState:
    return UploadStreamState(
        rolling_z=RollingZState.from_parts(total_rows=25, columns=[TEMP, HUM]),
        spike_tail=UploadStreamState.initial(20).spike_tail,
        stuck=stuck if stuck is not None else StuckStageState.initial(),
    )


def _finalize(portions: list[PortionScores], state: UploadStreamState | None = None):
    response, _, _ = finalize_scores(
        portions,
        tenant_id="t-sr1",
        greenhouse_id="g1",
        imputed_channels=[],
        state=state if state is not None else _state(),
    )
    return response


def _noise_rows(response, column: str) -> list[UploadHighAnomalyDetail]:
    return [h for h in response.high_anomalies if h.detector == "noise" and h.column == column]


def _noise_episodes(response, column: str):
    return [e for e in response.episodes if e.detector == "noise" and e.channel == column]


def test_a_noise_hit_alone_on_its_channel_is_neither_an_alert_nor_an_episode() -> None:
    assert STEP <= GAP
    hits = [_noise(_at(30), TEMP)] + [_noise(_at(5 * i), HUM) for i in range(3)]
    response = _finalize([PortionScores(noise_hits=hits, rows_processed=25)])

    assert _noise_rows(response, TEMP) == []
    assert _noise_episodes(response, TEMP) == []
    assert len(_noise_rows(response, HUM)) == 3
    (humidity_episode,) = _noise_episodes(response, HUM)
    assert humidity_episode.sample_count == 3
    assert response.anomalies_detected == len(response.high_anomalies)


def test_two_hits_exactly_the_gap_apart_stay_and_two_hits_above_the_gap_both_go() -> None:
    at_gap = [_noise(T0, HUM), _noise(T0 + GAP, HUM)]
    kept = _finalize([PortionScores(noise_hits=at_gap, rows_processed=25)])
    assert [h.timestamp for h in _noise_rows(kept, HUM)] == [h.timestamp for h in at_gap]
    (episode,) = _noise_episodes(kept, HUM)
    assert episode.sample_count == 2

    above_gap = [_noise(T0, HUM), _noise(T0 + GAP + timedelta(seconds=1), HUM)]
    gone = _finalize([PortionScores(noise_hits=above_gap, rows_processed=25)])
    assert _noise_rows(gone, HUM) == []
    assert _noise_episodes(gone, HUM) == []
    assert gone.anomalies_detected == 0


def test_two_hits_of_one_channel_at_one_instant_are_both_dropped() -> None:
    # One instant, two text forms, neither equal to the grouper's own text.
    utc_form = T0.strftime("%Y-%m-%dT%H:%M:%SZ")
    plus_two = T0.astimezone(timezone(timedelta(hours=2))).isoformat()
    assert utc_form != plus_two
    pair = [_noise(utc_form, HUM), _noise(plus_two, HUM)]
    # Precondition: the grouper makes them one group of two rows, start == end.
    (group,) = group_alerts_into_episodes(pair)
    assert group.sample_count == 2
    assert group.start_ts == group.end_ts

    run = [_noise(_at(60 + 5 * i), TEMP) for i in range(2)]
    response = _finalize([PortionScores(noise_hits=pair + run, rows_processed=25)])
    assert _noise_rows(response, HUM) == []
    assert _noise_episodes(response, HUM) == []
    assert len(_noise_rows(response, TEMP)) == 2


def test_the_same_instant_on_two_channels_is_judged_per_channel() -> None:
    assert STEP <= GAP
    hits = [_noise(T0, TEMP), _noise(T0 + STEP, TEMP), _noise(T0, HUM)]
    response = _finalize([PortionScores(noise_hits=hits, rows_processed=25)])

    assert _noise_rows(response, HUM) == []
    assert _noise_episodes(response, HUM) == []
    assert [h.timestamp for h in _noise_rows(response, TEMP)] == [
        T0.isoformat(),
        (T0 + STEP).isoformat(),
    ]
    (temperature_episode,) = _noise_episodes(response, TEMP)
    assert temperature_episode.sample_count == 2


def test_a_single_hit_of_another_detector_stays() -> None:
    far = 3 * GAP
    oob = UploadHighAnomalyDetail(
        score=1.0, timestamp=T0.isoformat(), detector="out_of_bounds",
        column=HUM, severity="high", method="oob", value=104.0,
    )
    spike = UploadHighAnomalyDetail(
        score=1.0, timestamp=(T0 + far).isoformat(), detector="spike_mad",
        column=TEMP, severity="high", method="mad", value=40.0,
    )
    stat = StatisticalAnomalyDetail(
        timestamp=(T0 + 2 * far).isoformat(), column=TEMP, value=35.0,
        z_score=7.5, severity="critical", method="zscore",
    )
    lone_noise = _noise(T0 + 3 * far, HUM)
    portion = PortionScores(
        oob_hits=[oob], mad_hits=[spike], stat_hits=[stat],
        noise_hits=[lone_noise], rows_processed=25,
    )
    response = _finalize([portion])

    detectors = sorted(h.detector for h in response.high_anomalies)
    assert detectors == ["out_of_bounds", "spike_mad", "statistical"]
    episodes = sorted((e.detector, e.sample_count) for e in response.episodes)
    assert episodes == [("out_of_bounds", 1), ("spike_mad", 1), ("statistical", 1)]


def _released_fault_state(channel: str, onset: datetime, release: datetime) -> UploadStreamState:
    carry = StuckCarry(
        completed_faults=[
            FaultWindow(
                channel=channel,
                onset_ts=onset.isoformat(),
                onset_dt=onset,
                release_ts=release.isoformat(),
                release_dt=release,
                last_frozen_ts=(release - STEP).isoformat(),
                last_frozen_dt=release - STEP,
                frozen_sample_count=100,
                raw_slot_count=100,
                has_fired=True,
            )
        ]
    )
    return _state(StuckStageState.from_carry(carry))


def test_the_rule_runs_after_the_fault_window_suppression() -> None:
    assert STEP <= GAP
    onset = T0
    release = T0 + timedelta(hours=1)
    window_end = release + timedelta(hours=COLD_RUN_STAT_POST_RELEASE_SUPPRESS_HOURS)
    inside = _noise(window_end, HUM)  # the bound is inclusive
    outside = _noise(window_end + STEP, HUM)
    portion = PortionScores(noise_hits=[inside, outside], rows_processed=25)

    # Without a fault the two form one group of two instants: both stay.
    plain = _finalize([portion])
    assert len(_noise_rows(plain, HUM)) == 2

    # The fault window removes `inside`; `outside` is then alone and goes.
    faulted = _finalize([portion], _released_fault_state(HUM, onset, release))
    assert _noise_rows(faulted, HUM) == []
    assert _noise_episodes(faulted, HUM) == []


def test_a_hit_whose_timestamp_does_not_parse_is_kept() -> None:
    unparsable = _noise("unknown", HUM)
    lone = _noise(T0, HUM)
    assert _drop_single_noise_hits([unparsable, lone]) == [unparsable]
    assert _drop_single_noise_hits([unparsable]) == [unparsable]


def test_the_input_list_is_not_changed_and_the_kept_hits_keep_their_order() -> None:
    hits = [
        _noise(_at(10), TEMP),
        _noise(_at(300), HUM),  # alone: dropped
        _noise(_at(0), TEMP),
        _noise(_at(5), HUM),
        _noise(_at(0), HUM),
        _noise(_at(200), TEMP),  # alone: dropped
        _noise(_at(5), TEMP),
    ]
    before = list(hits)
    result = _drop_single_noise_hits(hits)

    assert hits == before
    assert result is not hits
    assert result == [hits[0], hits[2], hits[3], hits[4], hits[6]]


def test_the_result_does_not_depend_on_where_the_portions_are_cut() -> None:
    hits = sorted(
        [_noise(_at(5 * i), TEMP) for i in range(3)]
        + [_noise(_at(100), TEMP)]
        + [_noise(_at(2), HUM), _noise(_at(200), HUM), _noise(_at(205), HUM)],
        key=lambda h: h.timestamp,
    )
    whole = _finalize([PortionScores(noise_hits=hits, rows_processed=25)])
    assert len(whole.high_anomalies) == 5
    for cut in (2, 5):
        response, _, _, _ = finalize_scores_with_screen(
            [
                PortionScores(noise_hits=hits[:cut], rows_processed=12),
                PortionScores(noise_hits=hits[cut:], rows_processed=13),
            ],
            tenant_id="t-sr1",
            greenhouse_id="g1",
            imputed_channels=[],
            state=_state(),
        )
        assert response.high_anomalies == whole.high_anomalies
        assert response.episodes == whole.episodes


def _patterns() -> list[list[UploadHighAnomalyDetail]]:
    """Closed-formula hit patterns over two channels."""
    seconds = EPISODE_GAP_SECONDS
    return [
        # Lone hits only.
        [_noise(T0 + k * 3 * GAP, TEMP) for k in range(3)] + [_noise(T0 + GAP / 2, HUM)],
        # Pairs at the gap and just above it.
        [_noise(T0, TEMP), _noise(T0 + GAP, TEMP),
         _noise(T0, HUM), _noise(T0 + timedelta(seconds=seconds + 1), HUM)],
        # A run, then a lone hit, on each channel.
        [_noise(_at(5 * i), TEMP) for i in range(4)] + [_noise(_at(15) + 4 * GAP, TEMP)]
        + [_noise(_at(20 + 5 * i), HUM) for i in range(2)] + [_noise(_at(25) + 3 * GAP, HUM)],
        # Same-instant duplicates, alone and inside a run.
        [_noise(T0, HUM), _noise(T0.astimezone(timezone(timedelta(hours=-3))).isoformat(), HUM),
         _noise(T0 + 5 * GAP, TEMP), _noise(T0 + 5 * GAP, TEMP), _noise(T0 + 5 * GAP + STEP, TEMP)],
        # Interleaved channels at the same instants.
        [_noise(_at(5 * i), TEMP if i % 2 else HUM) for i in range(6)] + [_noise(_at(0), TEMP)],
        # Alternating lone hits and pairs, gaps growing by a closed formula.
        [_noise(T0 + k * k * GAP, TEMP) for k in range(5)]
        + [_noise(T0 + k * 4 * GAP + (k % 2) * STEP, HUM) for k in range(4)]
        + [_noise(T0 + k * 4 * GAP, HUM) for k in range(1, 4, 2)],
    ]


def _noise_spans(hits) -> list[tuple[str, str, str, int]]:
    return sorted(
        (e.channel, e.start_ts, e.end_ts, e.sample_count)
        for e in group_alerts_into_episodes(hits)
        if e.detector == "noise"
    )


def test_what_is_left_is_what_the_grouper_stores_without_its_one_instant_noise_groups() -> None:
    patterns = _patterns()
    assert len(patterns) >= 6
    dropped_any = kept_any = False
    for before in patterns:
        expected = [span for span in _noise_spans(before) if span[1] != span[2]]
        after = _drop_single_noise_hits(before)
        actual = _noise_spans(after)
        assert actual == expected
        assert all(start != end for _, start, end, _ in actual)
        dropped_any |= len(after) < len(before)
        kept_any |= bool(after)
    assert dropped_any and kept_any

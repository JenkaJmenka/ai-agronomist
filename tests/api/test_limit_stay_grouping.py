"""The pure rule of ADR-101 section 11.23.2 D144: which rows belong to a stay at the limit.

Hand-built rows only; every instant by a closed formula; channel keys made up.
"""

from __future__ import annotations

import copy
import datetime as dt

from src.api.services.limit_stay_grouping import (
    ANCHOR_DETECTOR,
    FAMILY_DETECTORS,
    GroupRow,
    lead_window,
    members_of_limit_stays,
)
from src.models.site_detection import pinned_at_limit, setpoint_check

UTC = dt.timezone.utc
HOUR = dt.timedelta(hours=1)
US = dt.timedelta(microseconds=1)
CH = "rh_probe_k"
OTHER = "rh_probe_m"
STAY_START = dt.datetime(2026, 12, 10, 6, 0, tzinfo=UTC)
STAY_END = STAY_START + 96 * HOUR
WINDOW = lead_window()


def _row(detectors, start, end, channels=(CH,)) -> GroupRow:
    if isinstance(detectors, str):
        detectors = (detectors,)
    return GroupRow(channels=tuple(channels), detectors=tuple(detectors), start=start, end=end)


def _stay(start=STAY_START, end=STAY_END, channels=(CH,)) -> GroupRow:
    return _row(ANCHOR_DETECTOR, start, end, channels)


def _members(rows):
    return members_of_limit_stays(rows, window=WINDOW)


def test_family_rows_inside_the_stay_on_its_channel_are_members():
    rows = [_stay()]
    for k, det in enumerate(["stuck_fault", "stuck_tolerant", "noise"]):
        start = STAY_START + (k + 1) * HOUR
        rows.append(_row(det, start, start + HOUR))
    # Touches only the stay's start instant / only its end instant (closed spans).
    rows.append(_row("noise", STAY_START - 2 * HOUR, STAY_START))
    rows.append(_row("stuck_fault", STAY_END, STAY_END + 2 * HOUR))
    # A row spanning the whole stay on its channel.
    rows.append(_row("stuck_tolerant", STAY_START - HOUR, STAY_END + HOUR))
    assert _members(rows) == {i: 0 for i in range(1, len(rows))}


def test_a_family_row_ending_within_the_window_before_the_stay_is_a_member_and_one_microsecond_more_is_not():
    plus5 = dt.timezone(dt.timedelta(hours=5))
    exact_end = (STAY_START - WINDOW).astimezone(plus5)
    assert exact_end.utcoffset() != dt.timedelta(0)
    exact = _row("noise", exact_end - 3 * HOUR, exact_end)
    beyond = _row("noise", STAY_START - WINDOW - US - 3 * HOUR, STAY_START - WINDOW - US)
    near = _row("stuck_tolerant", STAY_START - 2 * HOUR, STAY_START - HOUR)
    rows = [exact, beyond, near, _stay()]
    assert _members(rows) == {0: 3, 2: 3}


def test_the_silence_is_measured_from_the_stay_start_and_never_from_a_member():
    # ``near`` is a member; ``far`` ends within the window of ``near``'s start
    # but more than the window before the stay's start: not a member.
    near = _row("noise", STAY_START - 6 * HOUR, STAY_START - 5 * HOUR)
    far_end = STAY_START - WINDOW - HOUR
    far = _row("noise", far_end - HOUR, far_end)
    assert near.start - far.end <= WINDOW
    rows = [_stay(), near, far]
    assert _members(rows) == {1: 0}


def test_a_row_that_starts_after_the_stay_ends_is_not_a_member():
    rows = [
        _stay(),
        _row("noise", STAY_END + US, STAY_END + HOUR),
        _row("stuck_fault", STAY_END + 2 * HOUR, STAY_END + 3 * HOUR),
    ]
    assert _members(rows) == {}


def test_rows_of_another_detector_another_channel_or_two_channels_are_never_members():
    inside = STAY_START + 10 * HOUR
    before = STAY_START - 3 * HOUR
    rows = [_stay()]
    for start in (inside, before):
        end = start + HOUR
        rows += [
            _row("statistical", start, end),
            _row("pair_redundant", start, end, channels=(CH, OTHER)),
            _row(("noise", "statistical"), start, end),
            _row("noise", start, end, channels=(OTHER,)),
            _row("stuck_fault", start, end, channels=(CH, OTHER)),
            _row((), start, end),
        ]
    assert _members(rows) == {}


def test_a_row_that_fits_two_stays_joins_the_first():
    second_start = STAY_END + 2 * HOUR
    second = _stay(second_start, second_start + 48 * HOUR)
    first = _stay()
    # Inside the first stay, and within the window before the second.
    shared = _row("noise", STAY_END - HOUR, STAY_END + HOUR)
    # Input order puts the later stay first: the order of start decides.
    rows = [second, shared, first]
    assert _members(rows) == {1: 2}


def test_a_stay_is_never_a_member_and_a_stay_on_two_channels_is_no_anchor():
    inner = _stay(STAY_START + HOUR, STAY_START + 2 * HOUR)
    rows = [_stay(), inner]
    assert _members(rows) == {}

    wide = _stay(channels=(CH, OTHER))
    rows = [wide, _row("noise", STAY_START + HOUR, STAY_START + 2 * HOUR)]
    assert _members(rows) == {}


def test_the_window_is_the_day_window_of_the_setpoint_kind_and_the_anchor_is_the_pinned_kind():
    assert lead_window() == dt.timedelta(hours=setpoint_check.WINDOW_HOURS)
    assert ANCHOR_DETECTOR == pinned_at_limit.DETECTOR_ID
    assert FAMILY_DETECTORS == frozenset(
        {pinned_at_limit.DETECTOR_ID, "stuck_fault", "stuck_tolerant", "noise"}
    )


def test_the_input_rows_are_not_changed():
    rows = [
        _row("noise", STAY_START - 2 * HOUR, STAY_START - HOUR),
        _stay(),
        _row("stuck_fault", STAY_START + HOUR, STAY_START + 2 * HOUR),
        _row("statistical", STAY_START + HOUR, STAY_START + 2 * HOUR),
    ]
    before = copy.deepcopy(rows)
    ids = [id(r) for r in rows]
    assert _members(rows) == {0: 1, 2: 1}
    assert rows == before
    assert [id(r) for r in rows] == ids

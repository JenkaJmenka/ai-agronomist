"""Rule RG2 with the day window: which rows of the episode list belong to a stay at the limit.

ADR-101 section 11.23 (decisions D143 to D149; the rule comes from section
11.22.5). A stay at the physical limit (``pinned_at_limit``) on one channel is
shown as ONE row of the episode list: the stuck and noise rows of the same
channel that lie inside the stay, or end at most one day before its start, are
not rows of their own.

Pure: no database, no I/O, no pandas, no environment variable. The caller
(``anomaly_episode_service._collect_episodes``) builds one ``GroupRow`` per
episode of the page and drops the members this module names; stored rows are
never touched.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Sequence

from src.models.site_detection.setpoint_check import WINDOW_HOURS

ANCHOR_DETECTOR = "pinned_at_limit"

# ADR-101 section 11.23.2 D145: these are the sources whose control-set target
# is stuck, stuck_at_physical_limit or noise.
FAMILY_DETECTORS: frozenset[str] = frozenset(
    {"pinned_at_limit", "stuck_fault", "stuck_tolerant", "noise"}
)


def lead_window() -> dt.timedelta:
    """The silence a row before the stay may have and still join it.

    D146: the day of rule D24a (``setpoint_check.WINDOW_HOURS``, imported, not
    copied), the value the Mac run M26 measured.
    """
    return dt.timedelta(hours=WINDOW_HOURS)


@dataclass(frozen=True)
class GroupRow:
    """One row of the episode list as the rule sees it; start and end are timezone-aware."""

    channels: tuple[str, ...]
    detectors: tuple[str, ...]
    start: dt.datetime
    end: dt.datetime


def _is_anchor(row: GroupRow) -> bool:
    return row.detectors == (ANCHOR_DETECTOR,) and len(row.channels) == 1


def _is_member_of(row: GroupRow, anchor: GroupRow, window: dt.timedelta) -> bool:
    if row.channels != anchor.channels:
        return False
    if not row.detectors or not all(d in FAMILY_DETECTORS for d in row.detectors):
        return False
    inside = row.start <= anchor.end and row.end >= anchor.start
    # The silence is measured from the anchor's start only, never from another member.
    lead = row.end < anchor.start and anchor.start - row.end <= window
    return inside or lead


def members_of_limit_stays(
    rows: Sequence[GroupRow], *, window: dt.timedelta
) -> dict[int, int]:
    """Map the index of each member row to the index of its anchor row.

    An anchor is a row whose detectors are exactly ``(ANCHOR_DETECTOR,)`` and
    that has exactly one channel; anchors are tried in the order of their start
    instant, then input index. A member is a row that is not an anchor, on
    exactly the anchor's channel, whose detectors are not empty and all in
    ``FAMILY_DETECTORS``, and that overlaps the anchor as closed spans or ends
    before its start with a silence not longer than ``window``. A row that fits
    two anchors joins the first. ``rows`` is not changed.
    """
    anchors = sorted(
        (i for i, row in enumerate(rows) if _is_anchor(row)),
        key=lambda i: (rows[i].start, i),
    )
    members: dict[int, int] = {}
    for a in anchors:
        anchor = rows[a]
        for i, row in enumerate(rows):
            if i in members or _is_anchor(row):
                continue
            if _is_member_of(row, anchor, window):
                members[i] = a
    return members

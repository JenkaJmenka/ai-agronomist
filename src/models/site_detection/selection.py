"""Channel selection by role, quantity and status (ADR-030 §4, ADR-016 §2.2, §3.2, §4.1).

No function here takes or compares a channel name: a channel is chosen by its
inventory ``role``, ``quantity`` and ``status`` only. ``channel_key`` is used
only to report which channel a reason refers to.
"""

from __future__ import annotations

from typing import List, Sequence

from src.config import SITE_DETECTOR_SCORABLE_ROLES, SITE_DETECTOR_USABLE_STATUSES
from src.models.site_detection.contracts import ChannelBinding


def usable(bindings: Sequence[ChannelBinding]) -> List[ChannelBinding]:
    """Bindings whose status satisfies a requirement (``measured`` or ``suspect``)."""
    return [b for b in bindings if b.status in SITE_DETECTOR_USABLE_STATUSES]


def scorable(bindings: Sequence[ChannelBinding]) -> List[ChannelBinding]:
    """Usable bindings whose role a per-channel detector may score."""
    return [b for b in usable(bindings) if b.role in SITE_DETECTOR_SCORABLE_ROLES]


def by_quantity(bindings: Sequence[ChannelBinding], role: str, quantity: str) -> List[ChannelBinding]:
    """Usable bindings with exactly this ``role`` and ``quantity``."""
    return [b for b in usable(bindings) if b.role == role and b.quantity == quantity]


def missing_reason(role: str, quantity: str) -> str:
    """ADR-016 §3.2 reason for an unmet requirement: ``missing: <role>/<quantity>``."""
    return f"missing: {role}/{quantity}"


def status_reason(binding: ChannelBinding) -> str:
    """ADR-016 §3.2 reason for a channel that is present but not usable."""
    return f"channel {binding.channel_key} is {binding.status}"


def calibrating_reason(clean_weeks: int, needed_weeks: int) -> str:
    """ADR-016 §3.2 reason while calibration lacks clean weeks."""
    return f"calibrating: {clean_weeks} of {needed_weeks} clean weeks"

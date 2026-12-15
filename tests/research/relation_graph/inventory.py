"""One greenhouse's channel inventory by the production path, and its graph nodes (ADR-064 §4, §7).

``site_rows`` runs the CSVs through ``run_cold_run_upload`` with ``persist_db`` on a scratch
in-memory database (the F2 harness's ``abuild_inventory``), so the rows are what the product
would store after an upload, ``vendor_field`` included. Roles are never built by hand
(lesson: reproduce the production path before trusting a harness number).
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Sequence
from pathlib import Path

from src.config import SITE_DETECTOR_USABLE_STATUSES
from src.db.models import SiteChannel
from src.models.site_detection.contracts import ChannelBinding
from tests.research.f2_mapping import harness

UNCLASSIFIED = "unclassified"


def site_rows(csv_paths: Sequence[str | Path]) -> list[SiteChannel]:
    """``site_channels`` rows of one scratch site after uploading every CSV in order.

    Calls ``harness.abuild_inventory`` through the module attribute, so a test can see the call.
    """
    return asyncio.run(harness.abuild_inventory(list(csv_paths)))


def nodes(rows: Iterable[SiteChannel]) -> list[ChannelBinding]:
    """The graph's nodes: rows whose role is not ``unclassified`` and whose status is usable, by key."""
    out = [
        ChannelBinding(
            channel_key=r.channel_key,
            role=r.role or "",
            quantity=r.quantity or "",
            unit=r.unit or "",
            location=r.location or "",
            status=r.status or "",
        )
        for r in rows
        if r.role != UNCLASSIFIED and r.status in SITE_DETECTOR_USABLE_STATUSES
    ]
    return sorted(out, key=lambda b: b.channel_key)

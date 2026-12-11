"""F2 evidence builder: one MappingEvidencePack from a site's inventory (ADR-041 §5.2).

Reads ``site_channels`` through ``list_site_channels`` (tenant- and greenhouse-scoped).
No DB writes. A target never carries a descriptor (no answer leak); context carries
the site's own known roles. Only summary metrics are copied, by name: no series,
no ``mode_value``, no ``span_start``/``span_end``, no ids, no override or reason.

``site`` is None: F1's ``build_f1_evidence`` never fills ``SiteEvidence`` (there is
no reader to share), so F2 sends what F1 sends.
"""
from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Sequence
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.llm.types import VENDOR_FIELD_MAX, ChannelStats, MappingChannel, MappingEvidencePack
from src.api.services.site_inventory import list_site_channels
from src.db.models import SiteChannel

_STATS_FIELDS: tuple[str, ...] = tuple(ChannelStats.model_fields)
_CONTEXT_STATUSES = frozenset({"measured", "suspect"})
_CONTEXT_ROLE_ORDER = {"exogenous_weather": 0, "indoor_sensor": 1}


class NoTargets(LookupError):
    """No requested channel is unclassified on this site."""


def _num(x: Any) -> float | int | None:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    if isinstance(x, float) and not math.isfinite(x):
        return None
    return x


def _stats(metrics: Any) -> ChannelStats:
    m = metrics if isinstance(metrics, dict) else {}
    return ChannelStats(**{name: _num(m.get(name)) for name in _STATS_FIELDS})


def _vendor_field(value: str | None) -> str | None:
    return None if value is None else value[:VENDOR_FIELD_MAX]


def _declared_by(value: str | None) -> str:
    return "operator" if value == "operator" else "adapter"


def select_targets(
    rows: Iterable[SiteChannel],
    newest_open_proposal_keys: Collection[str],
    requested: Collection[str] | None = None,
) -> list[str]:
    """Unclassified keys, minus keys whose newest proposal is undecided, within ``requested`` when given.

    ``requested=None`` means no filter; an empty ``requested`` is given and selects nothing (ADR-041 §5.6:
    the API answers 422 ``no_targets``), the same as ``build_mapping_pack`` with no keys.
    """
    keys = {r.channel_key for r in rows if r.status == "unclassified"}
    keys -= set(newest_open_proposal_keys)
    if requested is not None:
        keys &= set(requested)
    return sorted(keys)


async def build_mapping_pack(
    db: AsyncSession,
    *,
    tenant_id: str,
    greenhouse_id: str,
    channel_keys: Sequence[str],
    max_items: int,
) -> MappingEvidencePack:
    rows = await list_site_channels(db, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    wanted = set(channel_keys)
    target_rows = sorted(
        (r for r in rows if r.channel_key in wanted and r.status == "unclassified"),
        key=lambda r: r.channel_key,
    )[:max_items]
    if not target_rows:
        raise NoTargets(greenhouse_id)

    context_rows = sorted(
        (r for r in rows if r.role != "unclassified" and r.status in _CONTEXT_STATUSES),
        key=lambda r: (_CONTEXT_ROLE_ORDER.get(r.role, 2), r.channel_key),
    )[:max_items]

    n = 0

    def ref() -> str:
        nonlocal n
        n += 1
        return f"ev{n}"

    targets = [
        MappingChannel(
            ref=ref(), channel_key=r.channel_key, vendor_field=_vendor_field(r.vendor_field),
            role=None, quantity=None, unit=None, location=None,
            status=r.status, declared_by=_declared_by(r.declared_by), stats=_stats(r.metrics),
        )
        for r in target_rows
    ]
    context = [
        MappingChannel(
            ref=ref(), channel_key=r.channel_key, vendor_field=_vendor_field(r.vendor_field),
            role=r.role, quantity=r.quantity, unit=r.unit, location=r.location,
            status=r.status, declared_by=_declared_by(r.declared_by), stats=_stats(r.metrics),
        )
        for r in context_rows
    ]
    return MappingEvidencePack(site=None, targets=targets, context=context)

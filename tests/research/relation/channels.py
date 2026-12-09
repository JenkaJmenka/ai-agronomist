"""Model plan from a channel table (ADR-029 §2.1, ADR-016 §2.1-§2.2).

A *channel table* is data: one row per channel with its key, role, quantity,
status and, for a ``derived`` or ``duplicate`` channel, the channels it comes
from (``sources``). Roles are the ADR-016 §2.1 vocabulary
(``src/vendors/channel_roles.py`` ``ROLES``); statuses are the ADR-026 §1
vocabulary (``src/db/models.py`` ``SITE_CHANNEL_STATUSES``).

Plan rules:

* **Ignored:** a channel with role ``unclassified`` (ADR-016 decision 3), a
  channel absent from the frame, and a channel whose status is neither
  ``measured`` nor ``derived`` / ``duplicate`` (sparse, placeholder, ...).
* **Targets:** status ``measured`` and role ``indoor_sensor``.
* **Covariates:** roles ``exogenous_weather``, ``setpoint``, ``actuator_state``.
  Inputs only, never targets.
* **Predictors of a target:** every other usable channel that is not a
  covariate, except one that is duplicate or derived with respect to that
  target (it carries the target inside it). The same exception applies to
  covariates. ``include_related=True`` lifts the exception; it exists only for
  the run ADR-029 §2.1 labels *optimistic*.
* **No model:** a site with fewer than two usable independent channels (status
  ``measured``; a derived or duplicate channel is not an independent sensor),
  or without any target, gets no model and a stated reason.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from src.db.models import SITE_CHANNEL_STATUSES
from src.vendors.channel_roles import ROLES

TABLES_DIR = Path(__file__).resolve().parent / "tables"

TARGET_ROLE = "indoor_sensor"
COVARIATE_ROLES: frozenset[str] = frozenset({"exogenous_weather", "setpoint", "actuator_state"})
IGNORED_ROLES: frozenset[str] = frozenset({"unclassified"})
MEASURED = "measured"
RELATED_STATUSES: frozenset[str] = frozenset({"derived", "duplicate"})
USABLE_STATUSES: frozenset[str] = frozenset({MEASURED}) | RELATED_STATUSES
MIN_INDEPENDENT_CHANNELS = 2


@dataclass(frozen=True)
class ChannelRow:
    channel_key: str
    role: str
    status: str
    quantity: str | None = None
    sources: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.role not in ROLES:
            raise ValueError(f"{self.channel_key}: unknown role {self.role!r}; known: {ROLES}")
        if self.status not in SITE_CHANNEL_STATUSES:
            raise ValueError(
                f"{self.channel_key}: unknown status {self.status!r}; known: {SITE_CHANNEL_STATUSES}"
            )
        object.__setattr__(self, "sources", tuple(self.sources))
        if self.status in RELATED_STATUSES and not self.sources:
            raise ValueError(f"{self.channel_key}: status {self.status!r} needs its sources")

    @classmethod
    def from_dict(cls, row: Mapping) -> ChannelRow:
        return cls(
            channel_key=str(row["channel_key"]),
            role=str(row["role"]),
            status=str(row["status"]),
            quantity=row.get("quantity"),
            sources=tuple(row.get("sources") or ()),
        )


@dataclass(frozen=True)
class ChannelTable:
    rows: tuple[ChannelRow, ...]
    name: str = ""

    def __post_init__(self) -> None:
        keys = [r.channel_key for r in self.rows]
        dupes = sorted({k for k in keys if keys.count(k) > 1})
        if dupes:
            raise ValueError(f"channel table {self.name!r} lists a key twice: {dupes}")

    @classmethod
    def from_rows(cls, rows: Iterable[Mapping | ChannelRow], name: str = "") -> ChannelTable:
        return cls(
            tuple(r if isinstance(r, ChannelRow) else ChannelRow.from_dict(r) for r in rows), name
        )

    @classmethod
    def load(cls, path: str | Path) -> ChannelTable:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_rows(data["channels"], name=str(data.get("name", Path(path).stem)))


def load_table(name: str) -> ChannelTable:
    """A table file of ``tables/`` by file stem (for example ``tenant_1_s_roles``)."""
    return ChannelTable.load(TABLES_DIR / f"{name}.json")


@dataclass(frozen=True)
class TargetPlan:
    target: str
    predictors: tuple[str, ...]
    covariates: tuple[str, ...]

    @property
    def inputs(self) -> tuple[str, ...]:
        return self.predictors + self.covariates


@dataclass(frozen=True)
class ModelPlan:
    targets: tuple[TargetPlan, ...]
    reason: str | None = None
    ignored: Mapping[str, str] = field(default_factory=dict)
    skipped_targets: Mapping[str, str] = field(default_factory=dict)

    @property
    def has_model(self) -> bool:
        return bool(self.targets)

    @property
    def target_keys(self) -> tuple[str, ...]:
        return tuple(t.target for t in self.targets)

    def channels(self) -> tuple[str, ...]:
        """Every channel the plan reads (targets and their inputs), sorted."""
        out: set[str] = set()
        for t in self.targets:
            out.add(t.target)
            out.update(t.inputs)
        return tuple(sorted(out))

    def for_target(self, target: str) -> TargetPlan:
        for t in self.targets:
            if t.target == target:
                return t
        raise KeyError(target)


def _related(a: ChannelRow, b: ChannelRow) -> bool:
    """True when one channel is derived from or a duplicate of the other."""
    return b.channel_key in a.sources or a.channel_key in b.sources


def build_plan(
    table: ChannelTable,
    available: Sequence[str] | None = None,
    *,
    include_related: bool = False,
) -> ModelPlan:
    """The model plan of ``table``; ``available`` limits it to the frame's channels."""
    available_set = None if available is None else set(available)
    ignored: dict[str, str] = {}
    usable: list[ChannelRow] = []
    for row in table.rows:
        if row.role in IGNORED_ROLES:
            ignored[row.channel_key] = f"role {row.role}: not scored (ADR-016 decision 3)"
        elif row.status not in USABLE_STATUSES:
            ignored[row.channel_key] = f"status {row.status}: not a usable channel"
        elif available_set is not None and row.channel_key not in available_set:
            ignored[row.channel_key] = "absent from the frame"
        else:
            usable.append(row)

    independent = [r for r in usable if r.status == MEASURED]
    if len(independent) < MIN_INDEPENDENT_CHANNELS:
        return ModelPlan(
            (),
            reason=(
                f"{len(independent)} usable measured channel(s); a relation model needs at least "
                f"{MIN_INDEPENDENT_CHANNELS} (a derived or duplicate channel does not count)"
            ),
            ignored=ignored,
        )

    targets: list[TargetPlan] = []
    skipped: dict[str, str] = {}
    for tgt in independent:
        if tgt.role != TARGET_ROLE:
            continue
        predictors: list[str] = []
        covariates: list[str] = []
        for other in usable:
            if other.channel_key == tgt.channel_key:
                continue
            if not include_related and _related(other, tgt):
                continue
            (covariates if other.role in COVARIATE_ROLES else predictors).append(other.channel_key)
        if not predictors and not covariates:
            skipped[tgt.channel_key] = "no input channel left after the derived/duplicate exclusion"
            continue
        targets.append(TargetPlan(tgt.channel_key, tuple(sorted(predictors)), tuple(sorted(covariates))))

    reason = None
    if not targets:
        reason = (
            f"no target: no usable channel has status {MEASURED} and role {TARGET_ROLE} with an input"
        )
    return ModelPlan(tuple(targets), reason=reason, ignored=ignored, skipped_targets=skipped)

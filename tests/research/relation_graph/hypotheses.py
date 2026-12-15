"""The three hypothesis sources of ADR-064 §4.1, opaque pack rows, agreement, and the hypothesis file.

Sources:

- ``from_catalogue(nodes)``: ``expand_catalogue`` over the nodes (no LLM).
- ``control(nodes, exclude)``: every ordered pair of different nodes that is not a (driver, response)
  pair of ``exclude``; sign ``either``, the full lag grid, condition ``always``, kind ``physical``.
- ``from_llm_result(result)``: the validated hypotheses of one ``RelationResult`` (RG-4).

The hypothesis file (JSON, sorted keys) holds ``meta``, ``nodes``, ``answers`` and, for an LLM run with
more than one answer, ``agreement``. The first answer is the graph later tasks read (``graph``); the others
are for agreement only (ADR-064 §7). Keys that belong to the LLM source only are present exactly when
``meta.source`` is ``llm``. The loader rejects any unknown key at any level.

Never in the file: a vendor field, a stats field, a rationale, the result's ``raw_text``, a real tenant
or greenhouse id, the API key.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, model_validator

from src.api.services.llm.relations import RelationResult
from src.config import RELATION_GRAPH_LAG_GRID_MINUTES
from src.models.site_detection.contracts import ChannelBinding
from src.models.site_detection.relation_catalogue import Hypothesis, expand_catalogue
from tests.research.f2_mapping.harness import opaque_keys

Source = Literal["catalogue", "control", "llm"]
Variant = Literal["named", "opaque"]
# The value sets of relation_catalogue.SIGNS / CONDITIONS / KINDS: the loader rejects unknown values too.
Sign = Literal["positive", "negative", "either"]
Condition = Literal["always", "day", "night"]
Kind = Literal["physical", "control", "identity"]
NOVEL = "novel"
CONTROL_LAG_MAX = max(RELATION_GRAPH_LAG_GRID_MINUTES)

# --------------------------------------------------------------------------- #
# Sources
# --------------------------------------------------------------------------- #


def from_catalogue(nodes: Sequence[ChannelBinding]) -> tuple[Hypothesis, ...]:
    """The catalogue source: exactly ``expand_catalogue(nodes)``."""
    return expand_catalogue(nodes)


def control(nodes: Sequence[ChannelBinding], exclude: Iterable[Hypothesis]) -> tuple[Hypothesis, ...]:
    """One hypothesis per ordered pair of different nodes that is not a (driver, response) pair of ``exclude``."""
    taken = {(h.driver, h.response) for h in exclude}
    keys = sorted({n.channel_key for n in nodes})
    return tuple(
        Hypothesis(
            driver=d,
            response=r,
            relation_id=None,
            sign="either",
            lag_min_minutes=0,
            lag_max_minutes=CONTROL_LAG_MAX,
            condition="always",
            kind="physical",
            source="control",
        )
        for d in keys
        for r in keys
        if d != r and (d, r) not in taken
    )


def from_llm_result(result: RelationResult) -> tuple[Hypothesis, ...]:
    """The validated hypotheses of one RG-4 result (empty for a rejected answer)."""
    return result.hypotheses


# --------------------------------------------------------------------------- #
# Opaque pack rows
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class PackRow:
    """A copy of a SiteChannel row with the attributes ``build_relation_pack`` reads."""

    channel_key: str
    vendor_field: str | None
    role: str
    quantity: str | None
    unit: str | None
    location: str | None
    status: str
    declared_by: str | None
    metrics: Mapping[str, Any] | None


def opaque(rows: Iterable[Any]) -> tuple[list[PackRow], dict[str, str]]:
    """Copies of the rows with every key replaced by ``col_<n>`` (hash order) and no vendor field.

    Returns the copies and the map from each ``col_<n>`` back to the real key.
    """
    rows = list(rows)
    forward = opaque_keys(r.channel_key for r in rows)
    copies = [
        PackRow(
            channel_key=forward[r.channel_key],
            vendor_field=None,
            role=r.role,
            quantity=r.quantity,
            unit=r.unit,
            location=r.location,
            status=r.status,
            declared_by=r.declared_by,
            metrics=dict(r.metrics) if isinstance(r.metrics, Mapping) else None,
        )
        for r in rows
    ]
    return copies, {col: real for real, col in forward.items()}


# --------------------------------------------------------------------------- #
# File format
# --------------------------------------------------------------------------- #


class _Closed(BaseModel):
    """An unknown key fails the load."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Edge(_Closed):
    driver: str
    response: str
    relation_id: str | None
    sign: Sign
    lag_min_minutes: int
    lag_max_minutes: int
    condition: Condition
    kind: Kind
    source: Source
    confidence: str | None = None  # llm only


class Node(_Closed):
    channel_key: str
    role: str
    quantity: str
    unit: str
    location: str
    status: str


class Answer(_Closed):
    edges: list[Edge]
    rejections_by_rule: dict[str, int]
    error: str | None
    # llm only
    rule: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    max_output_tokens: int | None = None
    output_at_cap: bool | None = None


class PackInfo(_Closed):
    channels: int
    left_out: int


class Meta(_Closed):
    date: str
    git_commit: str | None
    source: Source
    variant: Variant | None
    catalogue_version: str
    csv_sha256: str
    repeat: int
    # llm only
    prompt_version: str | None = None
    model_requested: str | None = None
    models_observed: list[str] | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    pack: PackInfo | None = None
    max_output_tokens: int | None = None
    answers_at_cap: int | None = None
    answers_read: int | None = None


class EdgeKey(_Closed):
    driver: str
    response: str
    relation: str  # relation_id, or "novel"


class AgreementPair(_Closed):
    answers: list[int]  # two answer numbers, 1-based
    jaccard: float | None  # None when both answers hold no edge


class Agreement(_Closed):
    answers: list[int]  # the numbers (1-based) of the answers that were read
    pairs: list[AgreementPair]
    in_all: list[EdgeKey]


LLM_META_FIELDS = frozenset(
    {
        "prompt_version", "model_requested", "models_observed", "input_tokens", "output_tokens",
        "pack", "max_output_tokens", "answers_at_cap", "answers_read",
    }
)
LLM_ANSWER_FIELDS = frozenset({"rule", "input_tokens", "output_tokens", "max_output_tokens", "output_at_cap"})
LLM_EDGE_FIELDS = frozenset({"confidence"})


def _check_fields(obj: BaseModel, names: frozenset[str], llm: bool, where: str) -> None:
    present = names & obj.model_fields_set
    if llm and present != names:
        raise ValueError(f"{where}: an llm file needs {sorted(names - present)}")
    if not llm and present:
        raise ValueError(f"{where}: {sorted(present)} belong to an llm file only")


class HypothesisFile(_Closed):
    meta: Meta
    nodes: list[Node]
    answers: list[Answer]
    agreement: Agreement | None = None

    @model_validator(mode="after")
    def _consistent(self) -> HypothesisFile:
        llm = self.meta.source == "llm"
        _check_fields(self.meta, LLM_META_FIELDS, llm, "meta")
        if not self.answers:
            raise ValueError("a hypothesis file holds at least one answer")
        if len(self.answers) != self.meta.repeat:
            raise ValueError(f"{len(self.answers)} answers for repeat {self.meta.repeat}")
        if not llm and self.meta.repeat != 1:
            raise ValueError("catalogue and control files hold exactly one answer")
        if (self.meta.variant is not None) != llm:
            raise ValueError("variant is set exactly for an llm file")
        for i, a in enumerate(self.answers, start=1):
            _check_fields(a, LLM_ANSWER_FIELDS, llm, f"answer {i}")
            for e in a.edges:
                _check_fields(e, LLM_EDGE_FIELDS, llm, f"answer {i} edge")
                if e.source != self.meta.source:
                    raise ValueError(f"answer {i}: edge source {e.source} in a {self.meta.source} file")
        wants_agreement = llm and self.meta.repeat > 1
        if wants_agreement != ("agreement" in self.model_fields_set):
            raise ValueError("agreement is present exactly for an llm file with repeat above 1")
        return self


def edge_from_hypothesis(h: Hypothesis, confidence: str | None = None, *, llm: bool = False) -> Edge:
    """A file edge; ``confidence`` is written only when ``llm`` is true."""
    fields: dict[str, Any] = {
        "driver": h.driver, "response": h.response, "relation_id": h.relation_id, "sign": h.sign,
        "lag_min_minutes": h.lag_min_minutes, "lag_max_minutes": h.lag_max_minutes,
        "condition": h.condition, "kind": h.kind, "source": h.source,
    }
    if llm:
        fields["confidence"] = confidence
    return Edge(**fields)


def hypothesis_from_edge(e: Edge) -> Hypothesis:
    return Hypothesis(
        driver=e.driver, response=e.response, relation_id=e.relation_id, sign=e.sign,
        lag_min_minutes=e.lag_min_minutes, lag_max_minutes=e.lag_max_minutes,
        condition=e.condition, kind=e.kind, source=e.source,
    )


def node_from_binding(b: ChannelBinding) -> Node:
    return Node(
        channel_key=b.channel_key, role=b.role, quantity=b.quantity, unit=b.unit,
        location=b.location, status=b.status,
    )


def graph(doc: HypothesisFile) -> tuple[Hypothesis, ...]:
    """The graph later tasks read: the edges of the FIRST answer (ADR-064 §7)."""
    return tuple(hypothesis_from_edge(e) for e in doc.answers[0].edges)


def to_text(doc: HypothesisFile) -> str:
    """JSON with sorted keys; llm-only keys appear only when they were set."""
    return json.dumps(doc.model_dump(mode="json", exclude_unset=True), sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def to_file(path: str | Path, doc: HypothesisFile) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(to_text(doc), encoding="utf-8")


def from_file(path: str | Path) -> HypothesisFile:
    """Strict load: an unknown key, a missing key or an inconsistent llm block raises ValueError."""
    return HypothesisFile.model_validate_json(Path(path).read_text(encoding="utf-8"))


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------- #
# Agreement
# --------------------------------------------------------------------------- #


class EdgeLike(Protocol):
    """What ``edge_key`` reads: a ``Hypothesis`` and a file ``Edge`` both qualify."""

    @property
    def driver(self) -> str: ...

    @property
    def response(self) -> str: ...

    @property
    def relation_id(self) -> str | None: ...


def edge_key(e: EdgeLike) -> tuple[str, str, str]:
    """(driver, response, relation_id or 'novel') of a Hypothesis or a file Edge."""
    return (e.driver, e.response, e.relation_id if e.relation_id is not None else NOVEL)


def _jaccard(a: set[tuple[str, str, str]], b: set[tuple[str, str, str]]) -> float | None:
    union = a | b
    if not union:
        return None
    return len(a & b) / len(union)


def agreement(edge_sets: Sequence[Iterable[EdgeLike]], labels: Sequence[int] | None = None) -> Agreement:
    """Jaccard index per pair of answers over (driver, response, relation_id or 'novel'); edges in all.

    ``labels`` names the answers (1-based answer numbers); by default 1..len(edge_sets).
    """
    sets = [{edge_key(e) for e in s} for s in edge_sets]
    names = list(labels) if labels is not None else list(range(1, len(sets) + 1))
    if len(names) != len(sets):
        raise ValueError("one label per edge set")
    pairs = [
        AgreementPair(answers=[names[i], names[j]], jaccard=_jaccard(sets[i], sets[j]))
        for i, j in combinations(range(len(sets)), 2)
    ]
    common = set.intersection(*sets) if sets else set()
    return Agreement(
        answers=names,
        pairs=pairs,
        in_all=[EdgeKey(driver=d, response=r, relation=rel) for d, r, rel in sorted(common)],
    )

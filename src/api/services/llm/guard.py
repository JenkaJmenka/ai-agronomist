"""Egress guard (ADR-018 §4.3): the single choke point before any provider call."""
from __future__ import annotations

import json
import math
import re
import typing
from functools import lru_cache
from typing import Any

from pydantic import BaseModel

from src.api.services.llm.errors import EgressViolation
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import EvidencePack, MappingEvidencePack, RelationEvidencePack

# Ids of at least this length match inside a string when no letter/digit touches them;
# shorter ids match only a whole key or value.
MIN_EMBEDDED_ID_LEN = 4
# Route defaults that are ordinary words, never an identifying value.
GENERIC_IDS = frozenset({"default"})

# The closed registry of packs the guard knows (ADR-041 §5.2). Adding a pack is a reviewed
# edit here; any other class, a subclass included, is refused with rule ``unknown_pack``.
PACK_TYPES: frozenset[type[BaseModel]] = frozenset({EvidencePack, MappingEvidencePack, RelationEvidencePack})

_EMAIL = re.compile(r"[\w.%+\-]+@[\w\-]+(?:\.[\w\-]+)+")


def _models_in(annotation: Any) -> list[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    out: list[type[BaseModel]] = []
    for arg in typing.get_args(annotation):
        out += _models_in(arg)
    return out


def allowed_keys(pack_type: type[BaseModel] = EvidencePack) -> frozenset[str]:
    """Every field name of ``pack_type`` (default EvidencePack) and its nested models (ADR-041 §5.2).

    Raises EgressViolation('unknown_pack') for a class outside PACK_TYPES (exact type, not issubclass).
    """
    if pack_type not in PACK_TYPES:
        raise EgressViolation("unknown_pack")
    return _allowed_keys_of(pack_type)


@lru_cache(maxsize=8)
def _allowed_keys_of(pack_type: type[BaseModel]) -> frozenset[str]:
    """Cached per pack class."""
    keys: set[str] = set()
    seen: set[type] = set()
    todo: list[type[BaseModel]] = [pack_type]
    while todo:
        model = todo.pop()
        if model in seen:
            continue
        seen.add(model)
        for name, info in model.model_fields.items():
            keys.add(name)
            todo += _models_in(info.annotation)
    return frozenset(keys)


def _numeric_leaves(node: list[Any]) -> int:
    """Count numeric-like leaves of a list: numbers, numeric strings, recursively nested lists."""
    n = 0
    for x in node:
        if isinstance(x, list):
            n += _numeric_leaves(x)
        elif isinstance(x, (int, float)) and not isinstance(x, bool):
            n += 1
        elif isinstance(x, str):
            try:
                if math.isfinite(float(x.strip())):
                    n += 1
            except ValueError:
                pass
    return n


def _check_series(node: list[Any], max_len: int) -> None:
    count = _numeric_leaves(node)
    if count > max_len:
        raise EgressViolation("numeric_array", f"{count} > {max_len}")


def _walk(node: Any, allowed: frozenset[str], max_len: int, ids: list[tuple[str, str]]) -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            if k not in allowed:
                raise EgressViolation("unknown_key", f"key {k!r}")
            _walk(v, allowed, max_len, ids)
    elif isinstance(node, list):
        _check_series(node, max_len)
        for v in node:
            _walk(v, allowed, max_len, ids)
    elif isinstance(node, str):
        _check_ids(node, ids)
        if _EMAIL.search(node):
            raise EgressViolation("email")
        if node.lstrip().startswith(("[", "{")):
            try:
                inner = json.loads(node)
            except ValueError:
                inner = None
            _check_decoded(inner, max_len)


def _check_decoded(node: Any, max_len: int) -> None:
    """Series check on a JSON text found inside a string value: every list at any depth."""
    if isinstance(node, list):
        _check_series(node, max_len)
        for v in node:
            _check_decoded(v, max_len)
    elif isinstance(node, dict):
        for v in node.values():
            _check_decoded(v, max_len)


def _check_ids(text: str, ids: list[tuple[str, str]]) -> None:
    folded = text.casefold()
    for label, ident in ids:
        if len(ident) < MIN_EMBEDDED_ID_LEN:
            if folded == ident:
                raise EgressViolation("real_id", label)
        elif re.search(rf"(?<![0-9a-z]){re.escape(ident)}(?![0-9a-z])", folded):
            raise EgressViolation("real_id", label)


def check_egress(
    serialized_payload: str,
    *,
    tenant_id: str | None,
    greenhouse_id: str | None,
    max_series_len: int | None = None,
    pack_type: type[BaseModel] = EvidencePack,
) -> None:
    """Raise EgressViolation when the payload breaks a §4.3 rule. Never logs the payload.

    ``pack_type`` selects the key allowlist (ADR-041 §5.2); the rules are the same for every pack.
    A class outside PACK_TYPES is refused with ``unknown_pack`` before the payload is read.
    """
    if pack_type not in PACK_TYPES:
        raise EgressViolation("unknown_pack")
    limit = LlmSettings.from_env().max_series_len if max_series_len is None else max_series_len

    try:
        _check_egress(serialized_payload, tenant_id, greenhouse_id, limit, pack_type)
    except RecursionError:
        pass
    else:
        return
    # Raised outside the except block: no __cause__, no __context__ (ADR-020 §2.1).
    raise EgressViolation("too_deep")


def _check_egress(
    serialized_payload: str,
    tenant_id: str | None,
    greenhouse_id: str | None,
    limit: int,
    pack_type: type[BaseModel],
) -> None:
    try:
        data = json.loads(serialized_payload)
    except ValueError:
        decoded = False
    else:
        decoded = True
    if not decoded:  # raised outside the except block: __cause__ and __context__ stay None
        raise EgressViolation("not_json")

    ids: list[tuple[str, str]] = []
    for label, value in (("tenant_id", tenant_id), ("greenhouse_id", greenhouse_id)):
        text = "" if value is None else str(value).casefold()
        if text and text not in GENERIC_IDS:
            ids.append((label, text))

    if _EMAIL.search(serialized_payload):
        raise EgressViolation("email")

    _walk(data, allowed_keys(pack_type), limit, ids)

"""Egress guard (ADR-018 §4.3): the single choke point before any provider call."""
from __future__ import annotations

import json
import re
import typing
from functools import lru_cache
from typing import Any

from pydantic import BaseModel

from src.api.services.llm.errors import EgressViolation
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import EvidencePack

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")


def _models_in(annotation: Any) -> list[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    out: list[type[BaseModel]] = []
    for arg in typing.get_args(annotation):
        out += _models_in(arg)
    return out


@lru_cache(maxsize=1)
def allowed_keys() -> frozenset[str]:
    """Every field name of EvidencePack and its nested models."""
    keys: set[str] = set()
    seen: set[type] = set()
    todo: list[type[BaseModel]] = [EvidencePack]
    while todo:
        model = todo.pop()
        if model in seen:
            continue
        seen.add(model)
        for name, info in model.model_fields.items():
            keys.add(name)
            todo += _models_in(info.annotation)
    return frozenset(keys)


def _walk(node: Any, allowed: frozenset[str], max_len: int) -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            if k not in allowed:
                raise EgressViolation("unknown_key", f"key {k!r}")
            _walk(v, allowed, max_len)
    elif isinstance(node, list):
        numeric = [x for x in node if isinstance(x, (int, float)) and not isinstance(x, bool)]
        if len(node) > max_len and len(numeric) == len(node):
            raise EgressViolation("numeric_array", f"{len(node)} > {max_len}")
        for v in node:
            _walk(v, allowed, max_len)


def check_egress(
    serialized_payload: str,
    *,
    tenant_id: Any,
    greenhouse_id: Any,
    max_series_len: int | None = None,
) -> None:
    """Raise EgressViolation when the payload breaks a §4.3 rule. Never logs the payload."""
    limit = LlmSettings.from_env().max_series_len if max_series_len is None else max_series_len

    for label, value in (("tenant_id", tenant_id), ("greenhouse_id", greenhouse_id)):
        text = "" if value is None else str(value)
        if text and text in serialized_payload:
            raise EgressViolation("real_id", label)

    if _EMAIL.search(serialized_payload):
        raise EgressViolation("email")

    try:
        data = json.loads(serialized_payload)
    except ValueError as exc:
        raise EgressViolation("not_json") from exc
    _walk(data, allowed_keys(), limit)

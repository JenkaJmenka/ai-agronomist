"""Golden F1 evidence packs (ADR-018 §4.1, §4.3, §11 F1-d).

Each fixture in tests/fixtures/llm/*.json is ``EvidencePack.to_json()`` of a pack
that ``build_f1_evidence`` built from one seed below. Rebuilding from the same seed
must give the same bytes, and every pack must pass the egress guard.

Regenerate (only after an intended builder change, and review the diff):
    F1D_GOLDEN_REGEN=1 scripts/agents/venv-python.sh -m pytest tests/api/llm/test_f1_golden_packs.py
The regenerating run always fails, so it can never stand in for a comparison.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from src.api.services.llm.evidence import build_f1_evidence
from src.api.services.llm.guard import check_egress
from src.db.models import OperationalConfig
from tests.fixtures.llm.f1_harness import (
    GH,
    MAX_SERIES_LEN,
    ONSET,
    TENANT,
    chan,
    episode,
    incident,
    llm_env,
    make_factory,
    readings,
    seed,
)

BASELINE_PREFIXES = ("Rule-based pattern: ", "Rule-based fault type: ", "Rule ", "Affected sensors: ")
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "llm"
REGEN = os.environ.get("F1D_GOLDEN_REGEN") == "1"


def _upload_rule_incident() -> tuple[str, list[Any]]:
    """Upload rule episode on two channels with an Incident (baseline hypothesis) and setpoints."""
    eid = "ep-golden-upload"
    return eid, [
        episode(id=eid, path="upload", channel="air_temp", channels=["air_temp", "rh"],
                detector="statistical", detectors=["statistical", "stuck_fault"], fault_type="band_breach",
                severity="high", end_ts=ONSET + dt.timedelta(hours=2), peak_score=0.81),
        chan("air_temp", quantity="air_temperature", unit="C", location="bay_1"),
        chan("rh", quantity="relative_humidity", unit="%", location="bay_1"),
        chan("outside_temp", quantity="air_temperature", unit="C", location="outside"),
        chan("vent_position", status="placeholder", quantity="vent_position", unit="%"),
        *readings(["air_temp", "rh", "outside_temp"]),
        OperationalConfig(tenant_id=TENANT, greenhouse_id=GH, config_json={
            "day_window": {"start_hour": 6, "end_hour": 20},
            "setpoints": {"air_temp": {"day": [18, 24], "night": [16, 20]}, "rh": {"day": [60, 85]}},
        }),
        incident(ONSET + dt.timedelta(minutes=40), root_cause="ventilation_failure", details={
            "pattern_type": "dependency",
            "fault_type": "temp_band_high",
            "rule_votes": {"band_breach": ["air_temp"]},
            "affected_sensors": ["air_temp", "rh"],
            "reasoning": "Vents closed while temperature rose",
            "evidence": ["Air temperature above the day band", "Humidity rising with temperature"],
        }),
    ]


def _rules_only_no_model() -> tuple[str, list[Any]]:
    """Rules-only upload episode: no LSTM score (lstm skip_reason no_model), no Incident, no config."""
    eid = "ep-golden-rules-only"
    return eid, [
        episode(id=eid, path="upload", channel="rh", channels=["rh"], detector="stuck_fault",
                detectors=["stuck_fault"], fault_type="stuck_sensor", severity="warning",
                end_ts=ONSET + dt.timedelta(minutes=90), peak_score=None),
        chan("rh", quantity="relative_humidity", unit="%"),
        *readings(["rh"]),
    ]


def _live_episode() -> tuple[str, list[Any]]:
    """Live episode as LiveEpisodeSink writes it (severity "unclassified"), still ongoing, with weather."""
    eid = "0123456789abcdef0123456789abcdef"  # live ids are uuid4().hex (ADR-018 §6)
    return eid, [
        episode(id=eid, path="live", channel="air_temp", channels=["air_temp"], detector="statistical",
                detectors=["statistical"], fault_type="band_breach", severity="unclassified", is_ongoing=True,
                end_ts=ONSET + dt.timedelta(minutes=45), peak_score=0.62),
        chan("air_temp", quantity="air_temperature", unit="C"),
        chan("co2", quantity="co2_concentration", unit="ppm"),
        chan("outside_temp", quantity="air_temperature", unit="C", location="outside"),
        *readings(["air_temp", "co2", "outside_temp"]),
    ]


SEEDS: dict[str, Callable[[], tuple[str, list[Any]]]] = {
    "upload_rule_incident": _upload_rule_incident,
    "rules_only_no_model": _rules_only_no_model,
    "live_episode": _live_episode,
}


@pytest.fixture(autouse=True)
def _llm_env(monkeypatch):
    llm_env(monkeypatch)


async def _build(name: str, tmp_path: Path) -> str:
    episode_id, rows = SEEDS[name]()
    engine, factory = await make_factory(tmp_path / f"golden_{name}.db")
    try:
        await seed(factory, *rows)
        async with factory() as db:
            pack = await build_f1_evidence(db, episode_id=episode_id, tenant_id=TENANT, greenhouse_id=GH)
    finally:
        await engine.dispose()
    return pack.to_json()


def _fixture(name: str) -> Path:
    return FIXTURES / f"{name}.json"


@pytest.mark.parametrize("name", sorted(SEEDS))
async def test_golden_packs_are_reproducible(name, tmp_path):
    built = await _build(name, tmp_path)
    if REGEN:
        _fixture(name).write_bytes(built.encode("utf-8"))
        pytest.fail(f"regenerated {_fixture(name).name}; re-run without F1D_GOLDEN_REGEN to compare")
    expected = _fixture(name).read_bytes()
    assert len(expected) > 0
    assert built.encode("utf-8") == expected, f"{name}: rebuilt pack differs from the golden fixture"


@pytest.mark.parametrize("name", sorted(SEEDS))
def test_golden_packs_pass_guard(name):
    text = _fixture(name).read_text(encoding="utf-8")
    pack = json.loads(text)
    assert pack["episode"]["ref"] == "ev1" and pack["inventory"]["items"]
    check_egress(text, tenant_id=TENANT, greenhouse_id=GH, max_series_len=MAX_SERIES_LEN)


def test_golden_packs_cover_the_three_cases():
    """The fixtures really are the three cases they are named after."""
    packs = {n: json.loads(_fixture(n).read_text(encoding="utf-8")) for n in SEEDS}
    up, rules, live = packs["upload_rule_incident"], packs["rules_only_no_model"], packs["live_episode"]
    assert up["episode"]["path"] == "upload"
    assert up["baseline_hypothesis"]["cause_code"] == "ventilation_failure"
    assert up["setpoints"] and up["weather"] and up["channel_windows"]
    assert rules["lstm"] == {**rules["lstm"], "peak_score": None, "skip_reason": "no_model"}
    assert rules["baseline_hypothesis"] is None
    assert live["episode"]["path"] == "live" and live["episode"]["severity"] == "unclassified"
    assert live["episode"]["ongoing"] is True and live["weather"] and live["lstm"]["peak_score"] == 0.62
    assert sorted(p.name for p in FIXTURES.glob("*.json")) == sorted(f"{n}.json" for n in SEEDS)

    # ADR-031 §6: baseline evidence is template-only; the Incident's free text is in no fixture.
    evidence = up["baseline_hypothesis"]["evidence"]
    assert evidence and all(e.startswith(BASELINE_PREFIXES) for e in evidence), evidence
    for n in SEEDS:
        assert "Vents closed" not in _fixture(n).read_text(encoding="utf-8"), n
    hits = [h for p in packs.values() for h in p["rule_hits"]]
    assert len(hits) == 4 and all(h["rule_id"] == h["detector_id"] for h in hits)
    windows = [w for p in packs.values() for w in p["channel_windows"] + p["weather"]]
    assert windows
    for w in windows:
        assert w["baseline"]["span_minutes"] is not None and w["episode"]["span_minutes"] is not None, w

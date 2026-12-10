"""F1 evidence builder (ADR-018 §4.1, §4.3): typed, scoped, capped."""
from __future__ import annotations

import datetime as dt
import json

import pytest

from src.api.services.llm.evidence import build_f1_evidence
from src.api.services.llm.guard import check_egress
from src.api.services.llm.types import EvidencePack
from src.db.models import AnomalyEpisodeRecord, Incident, OperationalConfig, RawReading, SiteChannel

TENANT = "tenant_acme_77"
GH = "gh_north_42"
OTHER = "tenant_other_99"
ONSET = dt.datetime(2026, 12, 1, 10, 0, tzinfo=dt.timezone.utc)
END = ONSET + dt.timedelta(hours=2)
CAP = 8  # pinned in env by _pin_cap(), so the builder's cap does not depend on the host


@pytest.fixture(autouse=True)
def _pin_cap(monkeypatch):
    """The builder and the guard read LLM_MAX_SERIES_LEN at call time; pin it to CAP."""
    monkeypatch.setenv("LLM_MAX_SERIES_LEN", str(CAP))


def _episode(**kw) -> AnomalyEpisodeRecord:
    base = dict(
        id="ep-1", tenant_id=TENANT, greenhouse_id=GH, channel="air_temp", detector="statistical",
        fault_type="band_breach", onset_ts=ONSET, end_ts=END, detected_ts=ONSET, severity="high",
        is_ongoing=False, path="live", channels=["air_temp"], detectors=["statistical"], peak_score=0.8,
    )
    base.update(kw)
    return AnomalyEpisodeRecord(**base)


def _chan(key, status="measured", tenant=TENANT, **kw) -> SiteChannel:
    return SiteChannel(
        tenant_id=tenant, greenhouse_id=GH, channel_key=key, status=status, role=kw.pop("role", "unclassified"),
        quantity=kw.pop("quantity", None), unit=kw.pop("unit", None), **kw,
    )


def _readings(channels, tenant=TENANT, start=ONSET - dt.timedelta(hours=2), minutes=240, step=10):
    return [
        RawReading(
            tenant_id=tenant, greenhouse_id=GH, timestamp=start + dt.timedelta(minutes=m),
            data={c: 20.0 + m / 60.0 for c in channels},
        )
        for m in range(0, minutes + 1, step)
    ]


async def _seed(db, *rows):
    db.add_all(rows)
    await db.commit()


async def _build(db, episode_id="ep-1", tenant=TENANT):
    return await build_f1_evidence(db, episode_id=episode_id, tenant_id=tenant, greenhouse_id=GH)


async def test_built_pack_passes_guard(db_session):
    await _seed(db_session, _episode(), _chan("air_temp"), _chan("outside_temp"), *_readings(["air_temp", "outside_temp"]))
    pack = await _build(db_session)
    check_egress(pack.to_json(), tenant_id=TENANT, greenhouse_id=GH)
    assert [w.channel for w in pack.channel_windows] == ["air_temp"]
    assert [w.channel for w in pack.weather] == ["outside_temp"]
    assert pack.channel_windows[0].episode.count > 0 and pack.channel_windows[0].baseline.count > 0
    assert pack.channel_windows[0].episode.slope_per_hour == pytest.approx(1.0, abs=1e-3)


async def test_pack_contains_no_ids_or_series(db_session):
    await _seed(db_session, _episode(), _chan("air_temp"), *_readings(["air_temp"]))
    text = (await _build(db_session)).to_json()
    assert TENANT not in text and GH not in text and "ep-1" not in text

    def longest(node):
        if isinstance(node, list):
            nums = sum(isinstance(x, (int, float)) and not isinstance(x, bool) for x in node)
            return max([nums] + [longest(x) for x in node])
        if isinstance(node, dict):
            return max([0] + [longest(v) for v in node.values()])
        return 0

    assert longest(json.loads(text)) <= CAP


async def test_unmeasured_channel_has_no_window(db_session):
    await _seed(
        db_session, _episode(), _chan("air_temp"), _chan("humidity", status="flatlined"),
        *_readings(["air_temp", "humidity"]),
    )
    pack = await _build(db_session)
    assert "humidity" in [i.channel_key for i in pack.inventory.items]
    assert "humidity" not in [w.channel for w in pack.channel_windows]


async def test_no_model_gives_null_lstm_with_reason(db_session):
    await _seed(db_session, _episode(peak_score=None), _chan("air_temp"))
    pack = await _build(db_session)
    assert pack.lstm.peak_score is None and pack.lstm.skip_reason == "no_model"
    assert pack.episode.peak_score is None


async def _incident(tenant, detected, **kw) -> Incident:
    return Incident(
        id=kw.pop("id", "inc-1"), tenant_id=tenant, greenhouse_id=GH, detected_at=detected, sequence=[[1.0]],
        sequence_length=1, anomaly_score=0.9, embedding=[0.0] * Incident.embedding.type.dim
        if hasattr(Incident.embedding.type, "dim") else [0.0], embedding_uncertainty=0.1,
        root_cause=kw.pop("root_cause", "ventilation_failure"), root_cause_confidence=0.7,
        root_cause_details=kw.pop("details", {"reasoning": "Vents closed while temperature rose", "attribution": "x"}),
        notes=kw.pop("notes", "grower Jane called"),
    )


INCIDENT_DETAILS = {
    "pattern_type": "dependency",
    "fault_type": "temp_band_high",
    "rule_votes": {"band_breach": ["air_temp"]},
    "affected_sensors": ["air_temp"],
    "reasoning": "Vents closed while temperature rose",
}


async def test_baseline_hypothesis_from_incident_in_span(db_session):
    """Evidence strings come from the four templates only; free text and notes never travel (ADR-031 §6)."""
    await _seed(
        db_session, _episode(), _chan("air_temp"),
        await _incident(TENANT, ONSET + dt.timedelta(minutes=30), details=dict(INCIDENT_DETAILS)),
    )
    pack = await _build(db_session)
    bh = pack.baseline_hypothesis
    assert bh is not None
    assert bh.cause_code == "ventilation_failure" and bh.confidence == 0.7
    assert bh.evidence == [
        "Rule-based pattern: dependency",
        "Rule-based fault type: temp_band_high",
        "Rule band_breach fired on: air_temp",
        "Affected sensors: air_temp",
    ]
    text = pack.to_json()
    assert "Vents closed" not in text
    assert "Jane" not in text


@pytest.mark.parametrize(
    "bad", ["vents and heat", "20.5", "air_temp,rh,co2", 20.5],
    ids=["spaces", "number_string", "commas", "non_string"],
)
async def test_baseline_strings_drop_non_tokens(db_session, bad):
    """A pattern_type, rule name or sensor that is not an identifier token is in no evidence string."""
    bad_rule = bad if isinstance(bad, str) else str(bad)  # JSON object keys are always strings
    details = {
        "pattern_type": bad,
        "fault_type": "temp_band_high",
        "rule_votes": {bad_rule: ["air_temp"], "band_breach": [bad, "air_temp"]},
        "affected_sensors": [bad, "rh"],
    }
    await _seed(
        db_session, _episode(), _chan("air_temp"),
        await _incident(TENANT, ONSET + dt.timedelta(minutes=30), details=details),
    )
    evidence = (await _build(db_session)).baseline_hypothesis.evidence
    # The token values around the planted one still come through, so the list is not empty by accident.
    assert evidence == [
        "Rule-based fault type: temp_band_high",
        "Rule band_breach fired on: air_temp",
        "Affected sensors: rh",
    ]
    assert not any(str(bad) in e for e in evidence)


async def test_no_baseline_without_incident(db_session):
    await _seed(db_session, _episode(), _chan("air_temp"), await _incident(TENANT, END + dt.timedelta(hours=1)))
    assert (await _build(db_session)).baseline_hypothesis is None


async def test_other_tenant_rows_ignored(db_session):
    await _seed(
        db_session, _episode(), _chan("air_temp"), _chan("secret_probe", tenant=OTHER),
        *_readings(["air_temp"], tenant=OTHER),
        await _incident(OTHER, ONSET + dt.timedelta(minutes=5)),
        OperationalConfig(tenant_id=OTHER, greenhouse_id=GH, config_json={"setpoints": {"air_temp": {"day": [1, 2]}}}),
    )
    pack = await _build(db_session)
    assert [i.channel_key for i in pack.inventory.items] == ["air_temp"]
    assert pack.channel_windows[0].episode.count == 0
    assert pack.baseline_hypothesis is None and pack.setpoints == []
    with pytest.raises(LookupError):
        await _build(db_session, tenant=OTHER)


async def test_refs_are_unique_and_stable(db_session):
    await _seed(
        db_session, _episode(), _chan("air_temp"), _chan("outside_temp"), _chan("rh"),
        *_readings(["air_temp", "outside_temp", "rh"]),
        OperationalConfig(tenant_id=TENANT, greenhouse_id=GH, config_json={"setpoints": {"air_temp": {"day": [18, 24]}}}),
    )
    a, b = await _build(db_session), await _build(db_session)
    assert a.refs() == b.refs() and len(set(a.refs())) == len(a.refs())
    assert a.to_json() == b.to_json()
    sp = a.setpoints[0]
    assert (sp.channel, sp.band_low, sp.band_high) == ("air_temp", 18.0, 24.0)


async def test_list_items_capped(db_session):
    others = [f"ch_{i:02d}" for i in range(CAP + 4)]
    ep_channels = ["zz_a", "zz_b"]  # sort after the others in inventory order
    await _seed(
        db_session, _episode(channels=ep_channels, channel="zz_a"),
        *[_chan(c) for c in others + ep_channels], *_readings(others + ep_channels),
    )
    pack = await _build(db_session)
    assert len(pack.channel_windows) == CAP
    assert {"zz_a", "zz_b"} <= {w.channel for w in pack.channel_windows}
    assert [w.channel for w in pack.channel_windows][:2] == ep_channels
    assert len(pack.inventory.items) == len(others) + 2


async def test_rule_hits_have_null_counts_without_per_tick_source(db_session):
    await _seed(db_session, _episode(detectors=["statistical", "stuck_fault"]), _chan("air_temp"))
    dumped = json.loads((await _build(db_session)).to_json())
    assert [h["detector_id"] for h in dumped["rule_hits"]] == ["statistical", "stuck_fault"]
    assert all(h["hit_count"] is None and h["first_offset_min"] is None for h in dumped["rule_hits"])


async def test_rule_hits_use_detector_id_and_single_channel(db_session):
    """rule_id is the detector id; channel is set only when the episode has exactly one channel."""
    await _seed(
        db_session,
        _episode(detectors=["statistical", "stuck_fault"], fault_type="band_breach"),
        _episode(id="ep-2", channel="rh", channels=["rh", "air_temp"],
                 detectors=["statistical", "stuck_fault"], fault_type="band_breach"),
        _chan("air_temp"), _chan("rh"),
    )
    one = (await _build(db_session)).rule_hits
    two = (await _build(db_session, episode_id="ep-2")).rule_hits
    assert [h.detector_id for h in one] == ["statistical", "stuck_fault"]
    assert [h.detector_id for h in two] == ["statistical", "stuck_fault"]
    assert (await _build(db_session, episode_id="ep-2")).episode.channels == ["rh", "air_temp"]
    for h in one + two:
        assert h.rule_id == h.detector_id
    assert [h.channel for h in one] == ["air_temp", "air_temp"]
    assert [h.channel for h in two] == [None, None]


async def test_built_pack_round_trips(db_session):
    """model_dump(mode='json') validates back into an equal EvidencePack (ADR-031 §6)."""
    await _seed(
        db_session, _episode(detectors=["statistical", "stuck_fault"]), _chan("air_temp"),
        _chan("outside_temp"), *_readings(["air_temp", "outside_temp"]),
        OperationalConfig(tenant_id=TENANT, greenhouse_id=GH, config_json={"setpoints": {"air_temp": {"day": [18, 24]}}}),
        await _incident(TENANT, ONSET + dt.timedelta(minutes=30), details=dict(INCIDENT_DETAILS)),
    )
    pack = await _build(db_session)
    assert pack.rule_hits and pack.channel_windows and pack.weather and pack.setpoints
    assert pack.baseline_hypothesis is not None and pack.baseline_hypothesis.evidence
    dumped = pack.model_dump(mode="json")
    again = EvidencePack.model_validate(dumped)
    assert again.model_dump(mode="json") == dumped
    assert again.to_json() == pack.to_json()


async def test_rule_hits_capped(db_session):
    detectors = [f"det_{i:02d}" for i in reversed(range(CAP + 3))]  # not sorted: order must be the episode's
    await _seed(db_session, _episode(detectors=detectors), _chan("air_temp"), _chan("rh"))
    pack = await _build(db_session)
    assert [h.detector_id for h in pack.rule_hits] == detectors[:CAP]
    assert pack.episode.detector_ids == detectors
    assert [i.channel_key for i in pack.inventory.items] == ["air_temp", "rh"]


async def test_setpoints_capped(db_session):
    others = [f"sp_{i:02d}" for i in range(CAP + 2)]
    ep_channel = "zz_temp"  # sorts after the others, so first place proves the episode ordering
    sp_cfg = {c: {"day": [10, 20]} for c in others + [ep_channel]}
    assert len(sp_cfg) == CAP + 3
    await _seed(
        db_session, _episode(channel=ep_channel, channels=[ep_channel]),
        *[_chan(c) for c in others + [ep_channel]],
        OperationalConfig(tenant_id=TENANT, greenhouse_id=GH, config_json={"setpoints": sp_cfg}),
    )
    pack = await _build(db_session)
    assert [s.channel for s in pack.setpoints] == [ep_channel, *others[: CAP - 1]]
    assert all((s.band_low, s.band_high) == (10.0, 20.0) for s in pack.setpoints)
    assert len(pack.inventory.items) == CAP + 3


async def test_weather_capped(db_session):
    from src.models.cold_run_detector import is_exogenous_weather_column

    weather = [f"outside_temp_{i:02d}" for i in range(CAP + 3)]
    assert all(is_exogenous_weather_column(c) for c in weather)
    await _seed(
        db_session, _episode(), _chan("air_temp"), *[_chan(c) for c in weather],
        *_readings(["air_temp", *weather]),
    )
    pack = await _build(db_session)
    assert [w.channel for w in pack.weather] == weather[:CAP]
    assert all(w.episode.count > 0 for w in pack.weather)
    assert [w.channel for w in pack.channel_windows] == ["air_temp"]
    assert {i.channel_key for i in pack.inventory.items} == {"air_temp", *weather}
    assert len(pack.inventory.items) == CAP + 4


# --- ADR-038 §3-§4: weather by stored role; annotation fields are not inventory items -------

def _light(status="measured") -> SiteChannel:
    return _chan("light", status=status, role="exogenous_weather", quantity="global_radiation", location="meteo")


async def test_exogenous_role_channel_goes_to_weather(db_session):
    await _seed(
        db_session, _episode(), _chan("air_temp"), _light(), _chan("outside_temp"),
        *_readings(["air_temp", "light", "outside_temp"]),
    )
    pack = await _build(db_session)
    assert [w.channel for w in pack.weather] == ["light", "outside_temp"]
    assert [w.channel for w in pack.channel_windows] == ["air_temp"]
    (light_w,) = [w for w in pack.weather if w.channel == "light"]
    assert light_w.episode.count > 0 and light_w.baseline.count > 0
    (item,) = [i for i in pack.inventory.items if i.channel_key == "light"]
    assert (item.status, item.role, item.quantity, item.unit, item.location) == (
        "measured", "exogenous_weather", "global_radiation", None, "meteo",
    )
    text = pack.to_json()
    assert "W/m" not in text
    check_egress(text, tenant_id=TENANT, greenhouse_id=GH)


async def test_unmeasured_exogenous_role_channel_gets_no_window(db_session):
    await _seed(
        db_session, _episode(), _chan("air_temp"), _light(status="calibrating"), _chan("outside_temp"),
        *_readings(["air_temp", "light", "outside_temp"]),
    )
    pack = await _build(db_session)
    assert "light" not in [w.channel for w in pack.weather]
    assert "light" not in [w.channel for w in pack.channel_windows]
    assert [w.channel for w in pack.weather] == ["outside_temp"]
    assert [w.channel for w in pack.channel_windows] == ["air_temp"]
    (item,) = [i for i in pack.inventory.items if i.channel_key == "light"]
    assert item.status == "calibrating"


async def test_annotation_fields_are_not_inventory_items(db_session):
    from src.api.services.llm.f1 import validate_f1

    await _seed(
        db_session, _episode(), _chan("air_temp"),
        _chan("anomaly_columns", status="unclassified"), _chan("anomaly_detectors", status="unclassified"),
        _chan("weird_col", status="unclassified"), *_readings(["air_temp"]),
    )
    pack = await _build(db_session)
    assert {i.channel_key for i in pack.inventory.items} == {"air_temp", "weird_col"}
    text = pack.to_json()
    assert "anomaly_columns" not in text and "anomaly_detectors" not in text

    def answer(label: str) -> dict:
        return {
            "status": "explained",
            "likely_cause": {"code": "sensor_fault", "label": label, "confidence": "medium"},
            "hypotheses": [{"code": "sensor_fault", "label": label, "confidence": "medium",
                            "supports": ["ev1"], "contradicts": []}],
            "missing_data": [],
            "checks": [{"step": "Ask the grower whether the vents moved", "kind": "ask_grower"}],
            "unknown_reason": None,
        }

    ok = validate_f1(answer("Two anomaly detectors flagged the same window"), pack)
    assert (ok.status, ok.rule) == ("explained", None)
    bad = validate_f1(answer("The weird_col reading drifted"), pack)
    assert (bad.status, bad.rule) == ("unknown", "unmeasured_channel")

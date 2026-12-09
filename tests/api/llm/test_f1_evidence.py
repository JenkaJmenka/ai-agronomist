"""F1 evidence builder (ADR-018 §4.1, §4.3): typed, scoped, capped."""
from __future__ import annotations

import datetime as dt
import json

import pytest

from src.api.services.llm.evidence import build_f1_evidence
from src.api.services.llm.guard import check_egress
from src.api.services.llm.settings import LlmSettings
from src.db.models import AnomalyEpisodeRecord, Incident, OperationalConfig, RawReading, SiteChannel

TENANT = "tenant_acme_77"
GH = "gh_north_42"
OTHER = "tenant_other_99"
ONSET = dt.datetime(2026, 12, 1, 10, 0, tzinfo=dt.timezone.utc)
END = ONSET + dt.timedelta(hours=2)
CAP = LlmSettings.from_env().max_series_len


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


async def test_baseline_hypothesis_from_incident_in_span(db_session):
    await _seed(db_session, _episode(), _chan("air_temp"), await _incident(TENANT, ONSET + dt.timedelta(minutes=30)))
    pack = await _build(db_session)
    bh = pack.baseline_hypothesis
    assert bh.cause_code == "ventilation_failure" and bh.confidence == 0.7
    assert bh.evidence == ["Vents closed while temperature rose"]
    assert "Jane" not in pack.to_json()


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

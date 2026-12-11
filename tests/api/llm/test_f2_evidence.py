"""F2 evidence builder (ADR-041 §5.2): targets without descriptor, ordered context, caps, no ids or series."""
from __future__ import annotations

import json

import pytest

from src.api.services.llm.f2_evidence import NoTargets, build_mapping_pack, select_targets
from src.api.services.llm.guard import _numeric_leaves, check_egress
from src.api.services.llm.types import MappingEvidencePack
from src.db.models import SiteChannel

TENANT = "tenant_acme_77"
GH = "gh_north_42"
OTHER = "tenant_other_99"
CAP = 3


def _metrics(i: int = 0) -> dict:
    return {
        "span_start": "2026-11-01T00:00:00+00:00", "span_end": "2026-12-01T00:00:00+00:00",
        "row_count": 1000, "finite_count": 990, "coverage_ratio": 0.99, "span_hours": 720.0,
        "distinct_values": 300 + i, "mode_value": 21.5, "mode_share": 0.02, "longest_constant_run": 4,
        "min_nonzero_step": 0.1, "diff_robust_std": 0.3, "min": 5.0 + i, "max": 35.0, "mean": 20.0,
        "oob_share": 0.0, "diurnal_hours_covered": 24, "diurnal_amplitude": 8.0, "diurnal_peak_hour_utc": 13,
        "diurnal_corr_light": 0.8, "diurnal_corr_outdoor_temp": 0.6,
        "diurnal_computed_to": "2026-12-01T00:00:00+00:00",
    }


def _chan(key, *, role="unclassified", status="unclassified", tenant=TENANT, gh=GH, metrics=None, **kw):
    return SiteChannel(
        tenant_id=tenant, greenhouse_id=gh, channel_key=key, role=role, status=status,
        quantity=kw.pop("quantity", None), unit=kw.pop("unit", None), location=kw.pop("location", None),
        declared_by=kw.pop("declared_by", "adapter"), metrics=_metrics() if metrics is None else metrics, **kw,
    )


def _site_rows() -> list[SiteChannel]:
    return [
        # unclassified targets (stored descriptor set on one, to prove nothing leaks)
        _chan("u_delta"), _chan("u_alpha"), _chan("u_charlie"), _chan("u_bravo"), _chan("u_echo"),
        _chan("u_leak", quantity="co2", unit="ppm", location="compartment:A",
              vendor_field="V" * 300, operator_override={"role": "gas"}, status_reason="secret"),
        # context candidates
        _chan("z_air", role="indoor_sensor", status="measured", quantity="air_temperature", unit="°C"),
        _chan("a_pipe", role="heating_circuit", status="measured", quantity="pipe_temperature"),
        _chan("m_out", role="exogenous_weather", status="measured", quantity="air_temperature"),
        _chan("b_rh", role="indoor_sensor", status="suspect", quantity="relative_humidity"),
        _chan("c_vent", role="actuator_state", status="measured", quantity="vent_position"),
        # never context: wrong status
        _chan("d_flat", role="indoor_sensor", status="placeholder", quantity="co2"),
        _chan("e_cal", role="exogenous_weather", status="calibrating", quantity="rain"),
        # other tenant / greenhouse: never read
        _chan("u_foreign", tenant=OTHER),
        _chan("u_other_gh", gh="gh_south_01"),
    ]


ALL_U = ["u_alpha", "u_bravo", "u_charlie", "u_delta", "u_echo", "u_leak", "u_foreign", "u_other_gh"]


async def _seed(db, rows):
    db.add_all(rows)
    await db.commit()


async def _build(db, keys=ALL_U, cap=CAP) -> MappingEvidencePack:
    return await build_mapping_pack(db, tenant_id=TENANT, greenhouse_id=GH, channel_keys=keys, max_items=cap)


async def test_targets_carry_no_descriptor_sorted_and_capped(db_session):
    await _seed(db_session, _site_rows())
    pack = await _build(db_session, cap=10)
    assert [t.channel_key for t in pack.targets] == ["u_alpha", "u_bravo", "u_charlie", "u_delta", "u_echo",
                                                     "u_leak"]
    for t in pack.targets:
        assert (t.role, t.quantity, t.unit, t.location) == (None, None, None, None)
        assert t.status == "unclassified"
    leak = pack.targets[-1]
    assert leak.vendor_field == "V" * 128

    capped = await _build(db_session, cap=CAP)
    assert [t.channel_key for t in capped.targets] == ["u_alpha", "u_bravo", "u_charlie"]
    assert [t.ref for t in capped.targets] == ["ev1", "ev2", "ev3"]


async def test_targets_only_requested_unclassified_keys(db_session):
    await _seed(db_session, _site_rows())
    pack = await _build(db_session, keys=["u_echo", "z_air", "u_bravo", "missing"])
    assert [t.channel_key for t in pack.targets] == ["u_bravo", "u_echo"]


async def test_context_order_and_cap(db_session):
    await _seed(db_session, _site_rows())
    pack = await _build(db_session, cap=10)
    assert [c.channel_key for c in pack.context] == ["m_out", "b_rh", "z_air", "a_pipe", "c_vent"]
    assert pack.context[0].role == "exogenous_weather" and pack.context[0].quantity == "air_temperature"
    assert pack.context[2].unit == "°C"
    capped = await _build(db_session, cap=CAP)
    assert [c.channel_key for c in capped.context] == ["m_out", "b_rh", "z_air"]
    assert [c.ref for c in capped.context] == ["ev4", "ev5", "ev6"]


async def test_stats_copied_by_name(db_session):
    await _seed(db_session, [_chan("u_a", metrics=_metrics(7)), _chan("u_b", metrics={"min": 1.0})])
    pack = await _build(db_session, keys=["u_a", "u_b"])
    a, b = pack.targets
    assert (a.stats.min, a.stats.max, a.stats.distinct_values, a.stats.diurnal_peak_hour_utc) == (12.0, 35.0, 307, 13)
    assert (a.stats.diurnal_corr_light, a.stats.diurnal_corr_outdoor_temp, a.stats.diurnal_amplitude) == (0.8, 0.6, 8.0)
    assert b.stats.min == 1.0 and b.stats.max is None and b.stats.diurnal_amplitude is None


async def test_serialized_pack_has_no_series_ids_or_forbidden_fields(db_session):
    await _seed(db_session, _site_rows())
    pack = await _build(db_session)
    text = pack.to_json()
    check_egress(text, tenant_id=TENANT, greenhouse_id=GH, max_series_len=CAP, pack_type=MappingEvidencePack)
    for forbidden in ("span_start", "span_end", "mode_value", "operator_override", "status_reason", "secret",
                      "oob_share", "diurnal_computed_to", "row_count", TENANT, GH, "u_foreign", "u_other_gh"):
        assert forbidden not in text, forbidden

    lists: list[list] = []

    def walk(node):
        if isinstance(node, list):
            lists.append(node)
            for v in node:
                walk(v)
        elif isinstance(node, dict):
            for v in node.values():
                walk(v)

    walk(json.loads(text))
    assert lists and len(pack.targets) == CAP and len(pack.context) == CAP
    # The counter is the guard's own; prove it sees a too-long list, then that the pack has none.
    assert _numeric_leaves(list(range(CAP + 1))) > CAP
    assert all(_numeric_leaves(x) <= CAP for x in lists)
    # Every list in the pack is a list of channels, each at most CAP long.
    assert all(len(x) <= CAP for x in lists)


async def test_no_targets_without_unclassified_channels(db_session):
    await _seed(db_session, [
        _chan("air", role="indoor_sensor", status="measured", quantity="air_temperature"),
        _chan("u_foreign", tenant=OTHER),
    ])
    with pytest.raises(NoTargets):
        await _build(db_session, keys=["air", "u_foreign"])


def test_select_targets_drops_keys_with_open_proposal():
    rows = _site_rows()
    assert select_targets(rows, set()) == sorted(
        r.channel_key for r in rows if r.status == "unclassified"
    )
    got = select_targets(rows, {"u_bravo", "u_leak"})
    assert "u_bravo" not in got and "u_leak" not in got and "u_alpha" in got
    assert got == sorted(got)
    assert select_targets(rows, {"u_bravo"}, ["u_bravo", "u_echo", "z_air"]) == ["u_echo"]


def test_select_targets_empty_requested_selects_nothing():
    rows = _site_rows()
    assert select_targets(rows, set(), None) != []
    assert select_targets(rows, set(), []) == []

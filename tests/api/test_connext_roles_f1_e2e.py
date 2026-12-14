"""Connext fixture upload -> inventory roles -> F1 pack -> validator -> consumer (ADR-034 §2-§4).

Every test uploads the real fixture ``native_dec_stuck_fault.csv`` (12 days at
5 minutes, the production Connext header) unmodified through the production
runner ``run_cold_run_upload`` with ``persist_db`` and the mock detector, into
one shared in-memory database per test (as ``test_site_inventory_e2e.py``).
The inventory is written only by that upload: this file inserts no
``SiteChannel`` row and calls neither ``refresh_site_inventory`` nor
``declare_interim``. One upload takes about 1.5 s, so each test runs its own
(function scope, no shared state between tests).
"""

from __future__ import annotations

import datetime as dt
import json
import math
from pathlib import Path
from typing import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.api.services.cold_run_upload import run_cold_run_upload
from src.api.services.llm.evidence import build_f1_evidence
from src.api.services.llm.f1 import ALLOWED_CAUSE_CODES, validate_f1
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import EvidencePack, InventoryItem
from src.api.services.site_inventory import list_site_channels
from src.db.models import AnomalyEpisodeRecord, Base, EpisodeExplanation, RawReading
from src.mq.schemas import LlmExplainMessage
from src.vendors.csv_adapter import CSVAdapter
from src.workers.llm_explain_consumer import handle_llm_explain
from tests.api.test_anomaly_episode_persistence import _mock_detector
from tests.fixtures.llm.f1_harness import MAX_SERIES_LEN, RecordingProvider, _nosleep, llm_env

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "native_dec_stuck_fault.csv"

# Ids that cannot occur inside an answer or a channel key (the egress guard rejects them).
TENANT = "tenant_cnx_91"
GH = "gh_cnx_south_17"
EPISODE_ID = "ep-cnx-pipe2-1"
PIPE = "measured_pipe_2_temp"
# The fixture spans 14.12.2026 00:00 .. 26.12.2026 00:00; the episode lies well inside.
ONSET = dt.datetime(2026, 12, 20, 10, 0, tzinfo=dt.timezone.utc)
END = ONSET + dt.timedelta(hours=2)

# ADR-034 §1.1: the 12 channel keys the fixture header produces.
ADR_034_KEYS = {
    "outdoor_temp", "measured_hd", "humidity", "measured_plant_temp", "temperature",
    "calculated_heating_temp", "measured_pipe_1_temp", "measured_pipe_2_temp",
    "measured_screen_1", "light", "measured_leeward_vent_2", "wind_speed",
}
# Keys the upload adds that are not CSV columns (measured by the run, not in ADR-034 §1.1):
# co2 is the imputed optional sensor (upload ``imputed_channels``); anomaly_columns and
# anomaly_detectors are the per-row anomaly annotations csv_persist writes into
# RawReading.data (csv_persist.py:154-156), which the inventory then declares as channels.
NON_COLUMN_KEYS = {"co2", "anomaly_columns", "anomaly_detectors"}

# (role, quantity, unit, location) per key: ADR-034 §2 rows plus the unchanged
# interim entries (channel_roles.py), the alias rows of ADR-035 §2 (outdoor_temp)
# and the weather branch.
DESCRIPTORS = {
    "measured_hd": ("indoor_sensor", "humidity_deficit", "g/m³", None),
    "measured_plant_temp": ("indoor_sensor", "canopy_temperature", "°C", None),
    "calculated_heating_temp": ("setpoint", "heating_temperature_setpoint", "°C", None),
    "measured_pipe_1_temp": ("heating_circuit", "pipe_temperature", "°C", "circuit:1"),
    "measured_pipe_2_temp": ("heating_circuit", "pipe_temperature", "°C", "circuit:2"),
    "measured_screen_1": ("actuator_state", "screen_position", "%", None),
    "measured_leeward_vent_2": ("actuator_state", "vent_position", "%", None),
    "temperature": ("indoor_sensor", "air_temperature", "°C", None),
    "humidity": ("indoor_sensor", "relative_humidity", "%", None),
    "light": ("exogenous_weather", "global_radiation", None, "meteo"),  # ADR-038 §2
    "outdoor_temp": ("exogenous_weather", "air_temperature", "°C", "meteo"),
    "wind_speed": ("exogenous_weather", "wind_speed", None, "meteo"),
    "co2": ("indoor_sensor", "co2", "ppm", None),
    "anomaly_columns": ("unclassified", None, None, None),
    "anomaly_detectors": ("unclassified", None, None, None),
}

# Statuses the upload really produces (pinned from the run, not from the spec).
STATUSES = {
    "calculated_heating_temp": "measured",
    "humidity": "measured",
    "light": "measured",
    "measured_hd": "measured",
    "measured_leeward_vent_2": "measured",
    "measured_pipe_1_temp": "measured",
    "measured_pipe_2_temp": "measured",
    "measured_plant_temp": "measured",
    "measured_screen_1": "measured",
    "outdoor_temp": "measured",
    "temperature": "measured",
    "wind_speed": "measured",
    "co2": "imputed",
    "anomaly_columns": "unclassified",
    "anomaly_detectors": "unclassified",
}

SEVEN_ADR_034_KEYS = (
    "measured_hd", "measured_plant_temp", "calculated_heating_temp", "measured_pipe_1_temp",
    "measured_pipe_2_temp", "measured_screen_1", "measured_leeward_vent_2",
)
WEATHER = ("outdoor_temp", "wind_speed", "light")  # ADR-038 §3: light is weather by role
CAUSE = "heating_efficiency_loss"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("SITE_INVENTORY_ENABLED", raising=False)
    monkeypatch.delenv("LLM_ENABLED", raising=False)  # the upload enqueues nothing


@pytest_asyncio.fixture
async def factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """One shared in-memory DB for the upload, the pack and the consumer."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def uploaded(factory) -> async_sessionmaker[AsyncSession]:
    adapter = CSVAdapter({"filepath": str(FIXTURE)})
    adapter.connect()
    async with factory() as db:
        response, _ = await run_cold_run_upload(
            tmp_path=str(FIXTURE),
            adapter=adapter,
            detector=_mock_detector(),
            tenant_id=TENANT,
            greenhouse_id=GH,
            chunk_size=500,
            persist_db=db,
        )
        await db.commit()
    assert response.data_persisted is True
    return factory


async def _channels(factory) -> dict:
    async with factory() as db:
        rows = await list_site_channels(db, tenant_id=TENANT, greenhouse_id=GH)
    assert rows, "inventory is empty"
    return {c.channel_key: c for c in rows}


async def _pipe_episode_pack(factory, monkeypatch) -> EvidencePack:
    llm_env(monkeypatch)  # pins LLM_MAX_SERIES_LEN
    async with factory() as db:
        db.add(
            AnomalyEpisodeRecord(
                id=EPISODE_ID, tenant_id=TENANT, greenhouse_id=GH, channel=PIPE,
                detector="statistical", fault_type="band_breach", onset_ts=ONSET, end_ts=END,
                detected_ts=ONSET, severity="warning", is_ongoing=False, path="upload",
                source=None, channels=[PIPE], detectors=["statistical"], peak_score=0.8,
            )
        )
        await db.commit()
    async with factory() as db:
        return await build_f1_evidence(db, episode_id=EPISODE_ID, tenant_id=TENANT, greenhouse_id=GH)


def _pipe_window_ref(pack: EvidencePack) -> str:
    refs = [w.ref for w in pack.channel_windows if w.channel == PIPE]
    assert len(refs) == 1, [w.channel for w in pack.channel_windows]
    return refs[0]


def _answer(ref: str, label: str, step: str) -> str:
    assert CAUSE in ALLOWED_CAUSE_CODES
    return json.dumps({
        "status": "explained",
        "likely_cause": {"code": CAUSE, "label": label, "confidence": "low"},
        "hypotheses": [{"code": CAUSE, "label": label, "confidence": "low",
                        "supports": ["ev1", ref], "contradicts": []}],
        "missing_data": [],
        "checks": [{"step": step, "kind": "inspect"}],
        "unknown_reason": None,
    })


def _answer_a(ref: str) -> str:  # names only "heating pipe"
    return _answer(ref, "Heating pipe ran colder than usual", "Inspect the heating pipe sensor of circuit 2")


def _answer_b(ref: str) -> str:  # names "pipe temperature"
    return _answer(
        ref, "Pipe temperature fell below its usual level",
        "Compare the pipe temperature with a handheld reading",
    )


# --------------------------------------------------------------------------- #


async def test_fixture_upload_declares_connext_roles(uploaded) -> None:
    ch = await _channels(uploaded)
    assert set(ch) == ADR_034_KEYS | NON_COLUMN_KEYS
    assert ADR_034_KEYS <= set(ch)
    for absent in ("rain", "measured_greenhouse_temp", "measured_relative_humidity"):
        assert absent not in ch, absent
    assert set(DESCRIPTORS) == set(ch) == set(STATUSES)
    for key, want in DESCRIPTORS.items():
        c = ch[key]
        assert (c.role, c.quantity, c.unit, c.location) == want, key
    assert {k: c.status for k, c in ch.items()} == STATUSES

    # Premises of the tests below, asserted on their own.
    for key in ("temperature", "measured_pipe_1_temp", "measured_pipe_2_temp"):
        assert ch[key].status == "measured", (key, ch[key].status, ch[key].metrics)
    for key in SEVEN_ADR_034_KEYS:
        assert ch[key].status != "unclassified", key
        assert ch[key].role != "unclassified", key
    assert ch["light"].status == "measured", (ch["light"].status, ch["light"].metrics)


async def test_pipe_episode_pack_lists_measured_channels(uploaded, monkeypatch) -> None:
    pack = await _pipe_episode_pack(uploaded, monkeypatch)
    assert LlmSettings.from_env().max_series_len == MAX_SERIES_LEN

    items = {i.channel_key: i for i in pack.inventory.items}
    pipe = items[PIPE]
    assert (pipe.status, pipe.role, pipe.quantity, pipe.location) == (
        "measured", "heating_circuit", "pipe_temperature", "circuit:2",
    )

    assert pack.channel_windows, "no channel window"
    first = pack.channel_windows[0]
    assert first.channel == PIPE
    assert first.episode is not None and first.episode.count > 0
    assert first.baseline is not None and first.baseline.count > 0

    measured_plain = sorted(
        k for k, s in STATUSES.items() if s == "measured" and k not in WEATHER
    )
    assert len(measured_plain) > MAX_SERIES_LEN  # the cap really cuts here
    expected = ([PIPE] + [k for k in measured_plain if k != PIPE])[:MAX_SERIES_LEN]
    assert [w.channel for w in pack.channel_windows] == expected

    weather = [w.channel for w in pack.weather]
    for key in WEATHER:
        if STATUSES[key] == "measured":
            assert key in weather, (key, weather)
    assert weather


async def test_validator_accepts_pipe_temperature_answer(uploaded, monkeypatch) -> None:
    pack = await _pipe_episode_pack(uploaded, monkeypatch)
    ref = _pipe_window_ref(pack)

    for answer in (_answer_a(ref), _answer_b(ref)):
        res = validate_f1(answer, pack)
        assert (res.status, res.rule, res.unknown_reason) == ("explained", None, None), answer

    # Control: the production state before ADR-034 (pipes unclassified, no quantity).
    before = pack.model_copy(update={
        "inventory": pack.inventory.model_copy(update={
            "items": [
                i.model_copy(update={"status": "unclassified", "quantity": None})
                if i.role == "heating_circuit" else i
                for i in pack.inventory.items
            ]
        })
    })
    assert sum(i.role == "heating_circuit" for i in before.inventory.items) == 2
    for answer in (_answer_a(ref), _answer_b(ref)):
        res = validate_f1(answer, before)
        assert (res.status, res.rule) == ("unknown", "unmeasured_channel"), answer


async def test_consumer_explains_pipe_episode(uploaded, monkeypatch) -> None:
    pack = await _pipe_episode_pack(uploaded, monkeypatch)
    provider = RecordingProvider(_answer_b(_pipe_window_ref(pack)))
    async with uploaded() as db:
        db.add(EpisodeExplanation(episode_id=EPISODE_ID, tenant_id=TENANT, greenhouse_id=GH, status="pending"))
        await db.commit()

    msg = LlmExplainMessage(episode_id=EPISODE_ID, tenant_id=TENANT, greenhouse_id=GH, reason="upload")
    gateway = LlmGateway(LlmSettings.from_env(), provider=provider, sleep=_nosleep)
    async with uploaded() as db:
        await handle_llm_explain(msg, db, gateway=gateway)
    async with uploaded() as db:
        row = (await db.execute(
            select(EpisodeExplanation).where(EpisodeExplanation.episode_id == EPISODE_ID)
        )).scalar_one()

    assert provider.calls == 1
    assert (row.status, row.unknown_reason, row.error) == ("explained", None, None)
    assert row.likely_cause_code == CAUSE
    payload = provider.payloads[0]
    assert "pipe_temperature" in payload
    assert "circuit:2" in payload
    assert PIPE in payload


# --------------------------------------------------------------------------- #
# ADR-038: light is measured weather evidence; annotation fields leave the pack.

ANNOTATION_KEYS = ("anomaly_columns", "anomaly_detectors")


def _light_weather_ref(pack: EvidencePack) -> str:
    refs = [w.ref for w in pack.weather if w.channel == "light"]
    assert len(refs) == 1, [w.channel for w in pack.weather]
    return refs[0]


def _cited_answer(refs: list[str], label: str, step: str) -> str:
    """As ``_answer``, citing every ref of ``refs`` after ``ev1``."""
    assert CAUSE in ALLOWED_CAUSE_CODES
    return json.dumps({
        "status": "explained",
        "likely_cause": {"code": CAUSE, "label": label, "confidence": "low"},
        "hypotheses": [{"code": CAUSE, "label": label, "confidence": "low",
                        "supports": ["ev1", *refs], "contradicts": []}],
        "missing_data": [],
        "checks": [{"step": step, "kind": "inspect"}],
        "unknown_reason": None,
    })


def _answer_l(pipe: str, light: str) -> str:  # "light", "light sensor"
    return _cited_answer(
        [pipe, light], "Strong light around midday warmed the heating pipe",
        "Compare the light sensor with a handheld meter",
    )


def _answer_r(pipe: str, light: str) -> str:  # "solar radiation", "light intensity"
    return _cited_answer(
        [pipe, light], "Solar radiation raised the humidity deficit while the vents stayed closed",
        "Compare the light intensity with the outdoor reading",
    )


def _answer_d(pipe: str, light: str) -> str:  # "anomaly detectors"
    return _cited_answer(
        [pipe, light], "Two anomaly detectors flagged the same window",
        "Inspect the heating pipe sensor of circuit 2",
    )


async def test_light_is_weather_evidence_in_the_pack(uploaded, monkeypatch) -> None:
    pack = await _pipe_episode_pack(uploaded, monkeypatch)

    items = {i.channel_key: i for i in pack.inventory.items}
    light = items["light"]
    assert (light.status, light.role, light.quantity, light.unit, light.location) == (
        "measured", "exogenous_weather", "global_radiation", None, "meteo",
    )

    windows = [w for w in pack.weather if w.channel == "light"]
    assert len(windows) == 1, [w.channel for w in pack.weather]
    assert windows[0].episode is not None and windows[0].episode.count > 0
    assert windows[0].baseline is not None and windows[0].baseline.count > 0
    assert pack.channel_windows, "no channel window"
    assert "light" not in [w.channel for w in pack.channel_windows]
    assert "W/m" not in pack.to_json()


async def test_annotation_fields_stay_out_of_the_pack(uploaded, monkeypatch) -> None:
    ch = await _channels(uploaded)
    for key in ANNOTATION_KEYS:
        assert key in ch, key  # the inventory itself is unchanged (ADR-038 §7 q1)

    pack = await _pipe_episode_pack(uploaded, monkeypatch)
    keys = {i.channel_key for i in pack.inventory.items}
    assert PIPE in keys and "light" in keys
    assert not keys & set(ANNOTATION_KEYS), keys
    blob = pack.to_json()
    for key in ANNOTATION_KEYS:
        assert key not in blob, key


async def test_validator_accepts_light_and_solar_radiation_answer(uploaded, monkeypatch) -> None:
    pack = await _pipe_episode_pack(uploaded, monkeypatch)
    pipe = _pipe_window_ref(pack)
    light = _light_weather_ref(pack)
    answer_l, answer_r, answer_d = (
        _answer_l(pipe, light), _answer_r(pipe, light), _answer_d(pipe, light),
    )

    for answer in (answer_l, answer_r, answer_d):
        res = validate_f1(answer, pack)
        assert (res.status, res.rule, res.unknown_reason) == ("explained", None, None), (answer, res)

    # Control (i): the production state before ADR-038 (light unclassified, no quantity).
    before = pack.model_copy(update={
        "inventory": pack.inventory.model_copy(update={
            "items": [
                i.model_copy(update={"status": "unclassified", "quantity": None})
                if i.channel_key == "light" else i
                for i in pack.inventory.items
            ]
        })
    })
    assert sum(
        i.channel_key == "light" and i.status == "unclassified" for i in before.inventory.items
    ) == 1
    for answer in (answer_l, answer_r):
        res = validate_f1(answer, before)
        assert (res.status, res.rule) == ("unknown", "unmeasured_channel"), answer

    # Control (ii): an annotation field as an inventory item rejects the detector wording.
    with_annotation = pack.model_copy(update={
        "inventory": pack.inventory.model_copy(update={
            "items": [
                *pack.inventory.items,
                InventoryItem(ref="ev9999", channel_key="anomaly_detectors",
                              role="unclassified", status="unclassified"),
            ]
        })
    })
    res = validate_f1(answer_d, with_annotation)
    assert (res.status, res.rule) == ("unknown", "unmeasured_channel"), answer_d


async def test_consumer_explains_episode_with_solar_radiation_answer(uploaded, monkeypatch) -> None:
    pack = await _pipe_episode_pack(uploaded, monkeypatch)
    provider = RecordingProvider(_answer_r(_pipe_window_ref(pack), _light_weather_ref(pack)))
    async with uploaded() as db:
        db.add(EpisodeExplanation(episode_id=EPISODE_ID, tenant_id=TENANT, greenhouse_id=GH, status="pending"))
        await db.commit()

    msg = LlmExplainMessage(episode_id=EPISODE_ID, tenant_id=TENANT, greenhouse_id=GH, reason="upload")
    gateway = LlmGateway(LlmSettings.from_env(), provider=provider, sleep=_nosleep)
    async with uploaded() as db:
        await handle_llm_explain(msg, db, gateway=gateway)
    async with uploaded() as db:
        row = (await db.execute(
            select(EpisodeExplanation).where(EpisodeExplanation.episode_id == EPISODE_ID)
        )).scalar_one()

    assert provider.calls == 1
    assert (row.status, row.unknown_reason, row.error) == ("explained", None, None)
    assert row.likely_cause_code == CAUSE
    payload = provider.payloads[0]
    assert "global_radiation" in payload
    assert "meteo" in payload
    for absent in ("anomaly_columns", "anomaly_detectors", "W/m"):
        assert absent not in payload, absent


async def test_fixture_pack_baseline_is_at_least_six_hours(uploaded, monkeypatch) -> None:
    """ADR-039 §2: every baseline is the episode window clamped to [6 h, 24 h], on the real upload."""
    pack = await _pipe_episode_pack(uploaded, monkeypatch)
    windows = list(pack.channel_windows) + list(pack.weather)
    assert pack.channel_windows and pack.weather
    for w in windows:
        assert w.baseline is not None and w.episode is not None, w.channel
        assert w.baseline.span_minutes >= 360.0, (w.channel, w.baseline.span_minutes)
        assert w.baseline.span_minutes == max(360.0, min(w.episode.span_minutes, 1440.0)), w.channel

    first = pack.channel_windows[0]
    assert first.channel == PIPE
    # The fixture's pipe episode is 2 h, shorter than the 6 h minimum.
    assert first.episode.span_minutes == 120.0
    # What a baseline as long as the episode (the rule before ADR-039) would count:
    # finite PIPE values in [onset - episode span, onset), read from the stored rows.
    ep_span = dt.timedelta(minutes=first.episode.span_minutes)
    async with uploaded() as db:
        rows = (await db.execute(
            select(RawReading.timestamp, RawReading.data).where(
                RawReading.tenant_id == TENANT, RawReading.greenhouse_id == GH,
                RawReading.timestamp >= ONSET - dt.timedelta(minutes=first.baseline.span_minutes),
                RawReading.timestamp < ONSET,
            )
        )).all()

    def _finite(v) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)

    def _utc(ts: dt.datetime) -> dt.datetime:
        return ts if ts.tzinfo else ts.replace(tzinfo=dt.timezone.utc)

    in_six_h = sum(_finite(d.get(PIPE)) for _, d in rows)
    in_episode_len = sum(_finite(d.get(PIPE)) for t, d in rows if _utc(t) >= ONSET - ep_span)
    assert first.baseline.count == in_six_h
    assert 0 < in_episode_len < first.baseline.count, (in_episode_len, first.baseline.count)
    assert (in_episode_len, first.baseline.count) == (24, 58)  # the values the run shows

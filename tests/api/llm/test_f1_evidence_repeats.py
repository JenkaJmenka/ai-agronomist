"""The F1 pack's `repeats` item and the evidence hash that leaves it out (ADR-085 §3.5, D4)."""
from __future__ import annotations

import datetime as dt
import logging
import re

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from src.api.services.llm import evidence as evidence_mod
from src.api.services.llm import explain_enqueue
from src.api.services.llm.evidence import build_f1_evidence
from src.api.services.llm.explain_enqueue import enqueue_explanations
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.guard import check_egress
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import evidence_hash
from src.db.models import EpisodeExplanation, SiteDetector, SiteDetectorEpisode
from src.mq.schemas import LlmExplainMessage
from src.workers.llm_explain_consumer import handle_llm_explain
from tests.fixtures.llm.f1_harness import (
    GH,
    MAX_SERIES_LEN,
    ONSET,
    TENANT,
    RecordingProvider,
    chan,
    episode,
    incident,
    llm_env,
    make_factory,
    readings,
    seed,
)

DAY = dt.timedelta(days=1)
EID = "ep-rep-1"


@pytest.fixture(autouse=True)
def _llm_env(monkeypatch):
    llm_env(monkeypatch)


@pytest_asyncio.fixture
async def factory(tmp_path):
    engine, fac = await make_factory(tmp_path / "f1rep.db")
    yield fac
    await engine.dispose()


def _base_rows(**kw):
    """One statistical episode on air_temp with readings and an Incident (so a baseline hypothesis exists)."""
    return [
        episode(id=EID, **kw),
        chan("air_temp", quantity="air_temperature", unit="C"),
        *readings(["air_temp"]),
        incident(ONSET + dt.timedelta(minutes=40)),
    ]


def _neighbour(eid: str, days: int):
    return episode(id=eid, onset_ts=ONSET - days * DAY, end_ts=ONSET - days * DAY + dt.timedelta(hours=1),
                   detected_ts=ONSET - days * DAY)


async def _pack(factory, eid: str = EID):
    async with factory() as db:
        return await build_f1_evidence(db, episode_id=eid, tenant_id=TENANT, greenhouse_id=GH)


def _ref_no(ref: str) -> int:
    return int(ref[2:])


async def test_pack_has_repeats_with_the_last_ref(factory):
    await seed(factory, *_base_rows(), _neighbour("ep-rep-2", 3), _neighbour("ep-rep-3", 9))
    pack = await _pack(factory)
    assert pack.repeats is not None
    assert pack.baseline_hypothesis is not None
    assert pack.repeats.ref == max(pack.refs(), key=_ref_no)
    assert _ref_no(pack.repeats.ref) == len(pack.refs())
    assert _ref_no(pack.repeats.ref) > _ref_no(pack.baseline_hypothesis.ref)
    r = pack.repeats
    assert (r.detector_id, r.channel, r.source, r.includes_shadow) == (
        "statistical", "air_temp", "anomaly_episodes", False)
    assert (r.same_detector.count, r.same_detector.earlier_count) == (2, 2)
    assert r.same_detector.first_onset == ONSET - 9 * DAY and r.same_detector.last_onset == ONSET - 3 * DAY
    assert r.same_level is None and r.no_level_reason == "detector_gives_no_level"


async def test_hash_json_leaves_repeats_out(factory):
    await seed(factory, *_base_rows(), _neighbour("ep-rep-2", 3))
    pack = await _pack(factory)
    assert pack.repeats is not None
    without = pack.model_copy(update={"repeats": None})
    assert pack.hash_json() == without.to_json()
    assert pack.hash_json() != pack.to_json()
    assert '"repeats"' in pack.to_json() and '"repeats"' not in pack.hash_json()
    assert evidence_hash(pack.hash_json()) != evidence_hash(pack.to_json())


async def test_repeats_error_gives_null_item(factory, monkeypatch, caplog):
    await seed(factory, *_base_rows())

    async def boom(*_a, **_kw):
        raise OperationalError("SELECT 1", {}, Exception("db gone"))

    monkeypatch.setattr(evidence_mod, "compute_repeat_facts", boom)
    with caplog.at_level(logging.WARNING, logger=evidence_mod.logger.name):
        pack = await _pack(factory)
    assert pack.repeats is None
    assert pack.baseline_hypothesis is not None and pack.channel_windows
    warnings = [r for r in caplog.records if r.name == evidence_mod.logger.name and r.levelno == logging.WARNING]
    assert len(warnings) == 1
    text = warnings[0].getMessage()
    assert EID not in text and TENANT not in text and GH not in text


async def test_repeats_other_error_propagates(factory, monkeypatch):
    await seed(factory, *_base_rows())

    async def boom(*_a, **_kw):
        raise ValueError("not a db error")

    monkeypatch.setattr(evidence_mod, "compute_repeat_facts", boom)
    with pytest.raises(ValueError):
        await _pack(factory)


async def test_pack_with_repeats_passes_the_guard(factory):
    # A stuck_tolerant record linked from a site row: every repeats field is filled.
    rows = [
        episode(id=EID, detector="stuck_tolerant", detectors=["stuck_tolerant"], channel="air_temp",
                fault_type="stuck_sensor"),
        chan("air_temp", quantity="air_temperature", unit="C"),
        *readings(["air_temp"]),
        SiteDetector(tenant_id=TENANT, greenhouse_id=GH, detector_id="stuck_tolerant", binding_key="air_temp",
                     state="alerting", params={"dwell_width": 0.4}),
    ]
    for i, (days, level, mode) in enumerate([(0, 21.0, "alert"), (5, 21.2, "shadow"), (40, 25.0, "shadow"),
                                             (60, None, "shadow")]):
        rows.append(SiteDetectorEpisode(
            id=f"sde-{i}", tenant_id=TENANT, greenhouse_id=GH, detector_id="stuck_tolerant",
            binding_key="air_temp", channel="air_temp", channels=["air_temp"], mode=mode,
            onset_ts=ONSET - days * DAY, evidence={"frozen_level": level}, trigger="upload",
            anomaly_episode_id=EID if days == 0 else None,
        ))
    await seed(factory, *rows)
    pack = await _pack(factory)
    r = pack.repeats
    assert r is not None and r.source == "site_detector_episodes" and r.includes_shadow is True
    assert r.same_detector.count == 3 and r.same_level is not None and r.same_level.count == 1
    assert r.level_rule == "frozen_level_within_dwell_width" and r.others_without_level == 1
    text = pack.to_json()
    check_egress(text, tenant_id=TENANT, greenhouse_id=GH, max_series_len=MAX_SERIES_LEN)
    assert TENANT not in text and GH not in text and EID not in text


async def test_unknown_row_with_old_hash_is_not_requeued_when_only_repeats_changed(
    factory, monkeypatch, caplog
):
    await seed(factory, *_base_rows())
    before = await _pack(factory)
    old = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=2)
    await seed(factory, EpisodeExplanation(
        episode_id=EID, tenant_id=TENANT, greenhouse_id=GH, status="unknown", unknown_reason="thin",
        evidence_hash=evidence_hash(before.hash_json()), created_at=old,
    ))
    # Another episode of the same detector and channel arrives: only `repeats` changes.
    await seed(factory, _neighbour("ep-rep-2", 3))
    after = await _pack(factory)
    assert before.repeats.same_detector.count == 0 and after.repeats.same_detector.count == 1
    assert after.to_json() != before.to_json()

    published: list[tuple[str, LlmExplainMessage]] = []

    async def capture(routing_key, payload, *, attempt=0):
        published.append((routing_key, payload))

    monkeypatch.setattr(explain_enqueue, "publish_json", capture)
    with caplog.at_level(logging.INFO, logger=explain_enqueue.logger.name):
        async with factory() as db:
            await enqueue_explanations(db, tenant_id=TENANT, greenhouse_id=GH, episode_ids=[EID], reason="upload")
    assert published == []
    async with factory() as db:
        row = (await db.execute(select(EpisodeExplanation).where(EpisodeExplanation.episode_id == EID))).scalar_one()
    assert (row.status, row.evidence_hash) == ("unknown", evidence_hash(before.hash_json()))
    summaries = [r.getMessage() for r in caplog.records if "llm explain enqueue summary" in r.getMessage()]
    assert len(summaries) == 1
    fields = dict(re.findall(r"(\w+)=(\S+)", summaries[0]))
    assert fields["skipped_unknown_unchanged"] == "1" and fields["requeued_unknown_changed"] == "0"
    assert fields["requeued"] == "0" and fields["unknown_unchecked"] == "0"


async def test_consumer_skips_when_only_repeats_changed(factory):
    await seed(factory, *_base_rows())
    before = await _pack(factory)
    await seed(factory, EpisodeExplanation(
        episode_id=EID, tenant_id=TENANT, greenhouse_id=GH, status="explained", likely_cause_code="sensor_fault",
        evidence_hash=evidence_hash(before.hash_json()),
    ))
    await seed(factory, _neighbour("ep-rep-2", 3))
    fresh = await _pack(factory)
    assert fresh.to_json() != before.to_json()
    assert evidence_hash(fresh.hash_json()) == evidence_hash(before.hash_json())

    provider = RecordingProvider()

    async def _nosleep(_):
        return None

    gateway = LlmGateway(LlmSettings.from_env(), provider=provider, sleep=_nosleep)
    msg = LlmExplainMessage(episode_id=EID, tenant_id=TENANT, greenhouse_id=GH, reason="upload")
    async with factory() as db:
        await handle_llm_explain(msg, db, gateway=gateway)
    assert provider.calls == 0
    async with factory() as db:
        row = (await db.execute(select(EpisodeExplanation).where(EpisodeExplanation.episode_id == EID))).scalar_one()
    assert (row.status, row.likely_cause_code, row.evidence_hash) == (
        "explained", "sensor_fault", evidence_hash(before.hash_json()))

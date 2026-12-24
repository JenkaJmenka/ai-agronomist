"""Tests of the card tool with linked repeat facts (ADR-094 section 3, ADR-096 section 3). Synthetic data only, no
tenant file."""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NoReturn

import pandas as pd
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services.llm.evidence import build_f1_evidence
from src.api.services.llm.types import EvidencePack
from src.db.models import Base, OperationalConfig, SiteDetector, SiteDetectorEpisode
from tests.research.ai_review_eval import cards
from tests.research.kb_eval.cards import alert_row
from tests.research.kb_eval.test_cards import START, _synthetic_csv
from tests.research.product import run_real_data_check as real1
from tests.research.product.run_real_data_recheck import inside_repository

UTC = dt.timezone.utc
FORBIDDEN_FACT_KEYS = {
    "frozen_level", "dwell_width", "tolerance", "min", "max", "mean", "slope_per_hour", "band_low", "band_high",
    "setpoint",
}
FACT_KEYS = {
    "episode_id", "repeats_ref", "source", "same_detector_count", "same_detector_earlier_count", "same_level_count",
    "same_level_earlier_count", "no_level_reason", "others_without_level", "split",
}
DOCUMENT = json.loads(cards.DEFAULT_RECHECK.read_text(encoding="utf-8"))["meta"]["document"]
WIDTH = 0.2
ERROR_TEXT = "nothing more is printed because the text can quote channel levels"
MARKER = "MARKER-humidity-80.05-level"


def _walk_keys(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _walk_keys(v)
    elif isinstance(value, list):
        for v in value:
            yield from _walk_keys(v)


def _at(days: int, hours: int = 4) -> dt.datetime:
    return (START + pd.Timedelta(days=days, hours=hours)).to_pydatetime().astimezone(UTC)


def _episode(onset: dt.datetime, split: str, label: str = "false") -> dict[str, Any]:
    return {
        "episode_id": f"humidity|{onset.isoformat()}", "channel": "humidity", "onset": onset.isoformat(),
        "end": (onset + dt.timedelta(hours=3)).isoformat(), "label": label, "split": split, "repeat": False,
        "arm_order": ["no_kb", "kb"],
    }


def _site_row(onset: dt.datetime, level: float | None, *, channel: str = "humidity", detector: str = "stuck_tolerant",
              linked: str | None = None) -> SiteDetectorEpisode:
    return SiteDetectorEpisode(
        tenant_id=real1.TENANT_ID, greenhouse_id=real1.GREENHOUSE_ID, detector_id=detector, binding_key=channel,
        channel=channel, channels=[channel], mode="shadow", onset_ts=onset, end_ts=onset + dt.timedelta(hours=2),
        is_ongoing=False, evidence={} if level is None else {"frozen_level": level}, trigger="upload",
        anomaly_episode_id=linked,
    )


async def _set_width(db: AsyncSession, width: float) -> None:
    row = (
        await db.execute(
            select(SiteDetector).where(
                SiteDetector.tenant_id == real1.TENANT_ID, SiteDetector.greenhouse_id == real1.GREENHOUSE_ID,
                SiteDetector.detector_id == "stuck_tolerant", SiteDetector.binding_key == "humidity",
            )
        )
    ).scalar_one_or_none()
    if row is None:
        db.add(SiteDetector(
            tenant_id=real1.TENANT_ID, greenhouse_id=real1.GREENHOUSE_ID, detector_id="stuck_tolerant",
            binding_key="humidity", channels=["humidity"], state="alerting", params={"dwell_width": width, "tolerance": 5.0},
        ))
    else:
        row.params = {**(row.params or {}), "dwell_width": width, "tolerance": 5.0}


# ---------------------------------------------------------------------------- the link, on a seeded database

T = dt.datetime(2025, 6, 15, 3, 0, tzinfo=UTC)


async def _seed(tmp_path: Path) -> tuple[async_sessionmaker[AsyncSession], dict[str, Any], str, Any]:
    """One SiteDetector with dwell_width, stuck_tolerant humidity site rows and one alert row at ``T``."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'seed.sqlite'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    episode = {"episode_id": f"humidity|{T.isoformat()}", "channel": "humidity", "onset": T, "end": T + dt.timedelta(hours=3)}
    async with sessions() as db:
        db.add(SiteDetector(
            tenant_id=real1.TENANT_ID, greenhouse_id=real1.GREENHOUSE_ID, detector_id="stuck_tolerant",
            binding_key="humidity", channels=["humidity"], state="alerting",
            params={"dwell_width": WIDTH, "tolerance": 1.0},
        ))
        db.add_all([
            _site_row(T, 80.0, linked="an-earlier-alert-row"),           # the episode's own row, linked elsewhere
            _site_row(T - dt.timedelta(days=10), 80.1),                   # at the level, earlier
            _site_row(T + dt.timedelta(days=5), 80.15),                   # at the level, later
            _site_row(T - dt.timedelta(days=20), 85.0),                   # another level
            _site_row(T + dt.timedelta(days=30), 79.0),                   # within the tolerance, not the width
            _site_row(T - dt.timedelta(days=40), None),                   # no level
            _site_row(T, 50.0, channel="temperature"),                    # same onset, another channel
            _site_row(T, 80.0, detector="stuck_strict"),                  # same onset, another detector
        ])
        row = alert_row(episode)
        db.add(row)
        await db.commit()
        alert_id = row.id
    return sessions, episode, alert_id, engine


async def test_link_gives_site_source_and_same_level(tmp_path: Path, ok: dict[str, Any]) -> None:
    # Through the tool's main: every card's repeats come from the linked site rows, with a same_level.
    assert ok["code"] == 0, ok["stderr"]
    for card in ok["out"]["cards"].values():
        assert card["repeats"]["source"] == "site_detector_episodes"
        assert card["repeats"]["same_level"] is not None
    # Through the link function on a seeded database.
    sessions, episode, alert_id, engine = await _seed(tmp_path)
    try:
        async with sessions() as db:
            links = await cards.link_site_episodes(db, [(episode, alert_id)])
            await db.commit()
        assert (links.made, links.overwritten, links.unmatched) == (1, 1, [])
        async with sessions() as db:
            rows = (await db.execute(select(SiteDetectorEpisode))).scalars().all()
            linked = [r for r in rows if r.anomaly_episode_id == alert_id]
            assert [(r.detector_id, r.channel) for r in linked] == [("stuck_tolerant", "humidity")]
            assert sum(1 for r in rows if r.anomaly_episode_id is not None) == 1
            pack = await build_f1_evidence(
                db, episode_id=alert_id, tenant_id=real1.TENANT_ID, greenhouse_id=real1.GREENHOUSE_ID
            )
        r = pack.repeats
        assert r is not None
        assert r.source == "site_detector_episodes"
        assert r.no_level_reason is None
        assert r.same_detector.count == 5 and r.same_detector.earlier_count == 3
        assert r.same_level is not None
        assert (r.same_level.count, r.same_level.earlier_count) == (2, 1)
        assert r.same_level.count != r.same_detector.count
        assert r.others_without_level == 1
    finally:
        await engine.dispose()


async def test_unlinked_row_has_no_same_level(tmp_path: Path) -> None:
    sessions, _episode_, alert_id, engine = await _seed(tmp_path)
    try:
        async with sessions() as db:
            pack = await build_f1_evidence(
                db, episode_id=alert_id, tenant_id=real1.TENANT_ID, greenhouse_id=real1.GREENHOUSE_ID
            )
        r = pack.repeats
        assert r is not None
        assert r.source == "anomaly_episodes"
        assert r.no_level_reason == "detector_gives_no_level"
        assert r.same_level is None
    finally:
        await engine.dispose()


# ---------------------------------------------------------------------------- main, on the synthetic Connext file

# Three test episodes and one dev episode, each with a site row: ADR-096 reads both splits.
TEST_ONSETS = (_at(10), _at(20), _at(30))
DEV_ONSET = _at(5)
DEV_LEVEL = 70.0
DEV_ROWS = ((DEV_ONSET, DEV_LEVEL),)
EXTRA_ROWS = ((_at(15), 80.1), (_at(25), None))
LEVELS = (80.0, 80.05, 90.0)
# Per test episode: (same_detector count, earlier, same_level count, earlier, others_without_level); the dev
# episode's site row (day 5, another level) is one more same_detector row, earlier than every test episode.
EXPECTED = ((5, 1, 2, 0, 1), (5, 3, 2, 2, 1), (5, 5, 0, 0, 1))
EXPECTED_DEV = (5, 0, 0, 0, 1)


def _episode_file(tmp: Path, source: Path, onsets: tuple[dt.datetime, ...] = TEST_ONSETS,
                  dev_onsets: tuple[dt.datetime, ...] = (DEV_ONSET,)) -> Path:
    eps = [_episode(o, "test") for o in onsets] + [_episode(o, "dev") for o in dev_onsets]
    path = tmp / "episodes.json"
    path.write_text(json.dumps({"source": {"tenant_sha256": real1.file_sha256(source)}, "seed": 1, "episodes": eps}),
                    encoding="utf-8")
    return path


def _injecting_upload(log: list[Any], onsets: tuple[dt.datetime, ...],
                      dev_rows: tuple[tuple[dt.datetime, float], ...] = DEV_ROWS) -> Any:
    """Around REAL-1's upload: record what is stored before it, then add stuck_tolerant humidity site rows."""
    real_upload = real1._upload

    async def upload(sessions: async_sessionmaker[AsyncSession], copy: Path) -> Any:
        async with sessions() as db:
            stored = [r.config_json for r in (await db.execute(select(OperationalConfig))).scalars()]
        log.append(("upload", stored))
        response = await real_upload(sessions, copy)
        async with sessions() as db:
            await _set_width(db, WIDTH)
            for i, onset in enumerate(onsets):
                db.add(_site_row(onset, LEVELS[i], linked="pre-linked-row" if i == 0 else None))
            for onset, level in (*EXTRA_ROWS, *dev_rows):
                db.add(_site_row(onset, level))
            await db.commit()
        return response

    return upload


class _StoreSpy:
    def __init__(self, log: list[Any], real: Any) -> None:
        self.log, self.real = log, real

    def reset(self) -> None:
        self.log.append("reset")
        self.real.reset()


def _main(tmp: Path, source: Path, mp: pytest.MonkeyPatch, *extra: str, onsets: tuple[dt.datetime, ...] = TEST_ONSETS,
          inject: tuple[dt.datetime, ...] | None = None, dev_onsets: tuple[dt.datetime, ...] = (DEV_ONSET,),
          dev_rows: tuple[tuple[dt.datetime, float], ...] = DEV_ROWS) -> dict[str, Any]:
    log: list[Any] = []
    scratches: list[Path] = []
    real_scratch, real_build, real_store = real1._make_scratch, cards.build_f1_evidence, cards.get_operational_config_store

    def scratch_spy() -> Path:
        path = real_scratch()
        scratches.append(path)
        return path

    async def build_spy(db: AsyncSession, **kw: Any) -> EvidencePack:
        log.append("build")
        return await real_build(db, **kw)

    mp.delenv(cards.TENANT_ENV, raising=False)
    mp.setattr(real1, "_make_scratch", scratch_spy)
    mp.setattr(real1, "_upload", _injecting_upload(log, onsets if inject is None else inject, dev_rows))
    mp.setattr(cards, "build_f1_evidence", build_spy)
    mp.setattr(cards, "get_operational_config_store", lambda: _StoreSpy(log, real_store()))
    out, facts = tmp / "cards.json", tmp / "facts.json"
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        code = cards.main(
            ["--episodes", str(_episode_file(tmp, source, onsets, dev_onsets)), "--out", str(out), "--facts-out", str(facts),
             *extra],
            source=source,
        )
    return {
        "code": code, "stderr": err.getvalue(), "log": log, "scratches": scratches,
        "out": json.loads(out.read_text(encoding="utf-8")) if out.exists() else None,
        "facts": json.loads(facts.read_text(encoding="utf-8")) if facts.exists() else None,
        "out_path": out, "facts_path": facts,
    }


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _synthetic_csv(tmp_path_factory.mktemp("ag31_src") / "synthetic.csv")


@pytest.fixture(scope="module")
def ok(source: Path, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    with pytest.MonkeyPatch.context() as mp:
        return _main(tmp_path_factory.mktemp("ag31_ok"), source, mp)


def _ids(onsets: tuple[dt.datetime, ...] = TEST_ONSETS) -> list[str]:
    return [f"humidity|{o.isoformat()}" for o in onsets]


DEV_ID = f"humidity|{DEV_ONSET.isoformat()}"


def test_main_links_and_writes_cards_and_facts(ok: dict[str, Any]) -> None:
    assert ok["code"] == 0, ok["stderr"]
    # ADR-096: the dev episode is read, linked and carded like the test episodes.
    assert sorted(ok["out"]["cards"]) == sorted([*_ids(), DEV_ID])
    facts = {f["episode_id"]: f for f in ok["facts"]["episodes"]}
    assert sorted(facts) == sorted([*_ids(), DEV_ID])
    for eid, split, (sd, sde, sl, sle, without) in zip(
        [*_ids(), DEV_ID], ["test"] * 3 + ["dev"], [*EXPECTED, EXPECTED_DEV], strict=True
    ):
        pack = EvidencePack.model_validate(ok["out"]["cards"][eid])
        assert pack.repeats is not None and pack.setpoints == []
        f = facts[eid]
        assert f["split"] == split
        assert f["source"] == "site_detector_episodes" and f["no_level_reason"] is None
        assert (f["same_detector_count"], f["same_detector_earlier_count"]) == (sd, sde)
        assert (f["same_level_count"], f["same_level_earlier_count"]) == (sl, sle)
        assert f["others_without_level"] == without
        assert f["repeats_ref"] == pack.repeats.ref
    meta = ok["facts"]["meta"]
    assert (meta["links_made"], meta["links_overwritten"]) == (4, 1)
    assert meta["episodes_by_split"] == {"dev": 1, "test": 3}
    assert meta["s3_same_level_limit"] == 2
    assert meta["document_sha256"] == cards.document_sha256(DOCUMENT)
    assert meta["kb13_compare"] is None
    assert meta["tenant_sha256"] == ok["out"]["meta"]["tenant_sha256"]
    err = ok["stderr"]
    assert "cards: 4; pack.to_json() characters: smallest" in err
    assert "episodes: dev 1, test 3" in err.splitlines()
    assert "links: made 4, overwritten 1" in err
    assert "repeats source: site_detector_episodes 4" in err
    assert "no_level_reason: none 4" in err
    assert "kb13 compare" not in err


def test_document_is_stored_before_the_upload(ok: dict[str, Any]) -> None:
    assert ok["code"] == 0, ok["stderr"]
    log = ok["log"]
    uploads = [e for e in log if isinstance(e, tuple)]
    assert uploads == [("upload", [DOCUMENT])]
    names = [e if isinstance(e, str) else e[0] for e in log]
    assert names[0] == "reset" and names[1] == "upload"
    assert names[-1] == "reset"
    assert names.count("build") == 4 and names.index("build") > names.index("upload")
    assert names.count("reset") == 2


def test_facts_file_holds_no_level(ok: dict[str, Any]) -> None:
    assert ok["code"] == 0, ok["stderr"]
    # The walk sees level keys nested in lists: the card file next to the facts file holds them.
    assert {"min", "max", "mean"} <= set(_walk_keys(ok["out"]))
    keys = set(_walk_keys(ok["facts"]))
    assert not (keys & FORBIDDEN_FACT_KEYS), keys & FORBIDDEN_FACT_KEYS
    for f in ok["facts"]["episodes"]:
        assert set(f) == FACT_KEYS
    text = json.dumps(ok["facts"])
    for level in (*LEVELS, 80.1, DEV_LEVEL):
        assert str(level) not in text
    assert "onset" not in keys and "first_onset" not in keys and "last_onset" not in keys


def test_compare_with_kb13_cards_counts(ok: dict[str, Any], source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert ok["code"] == 0, ok["stderr"]
    a, b, c = _ids()
    kb13 = {
        a: {**ok["out"]["cards"][a], "repeats": None},                     # differs only in repeats: equal
        b: {**ok["out"]["cards"][b], "inventory": {"items": [], "inactive_detectors": [], "unwatched_faults": []},
            "rule_hits": [{"x": 1}]},                                          # differs: differ
    }                                                                         # c missing
    assert cards.compare_cards(ok["out"]["cards"], kb13, [a, b, c]) == {"compared": 3, "equal": 1, "differ": 1, "missing": 1}
    kb13_path = tmp_path / "kb13_cards.json"
    kb13_path.write_text(json.dumps({"meta": {}, "cards": kb13}), encoding="utf-8")
    res = _main(tmp_path, source, monkeypatch, "--compare-with", str(kb13_path))
    assert res["code"] == 0, res["stderr"]
    # Every episode is compared; KB-13 has no card of the dev episode, so it counts as missing.
    assert DEV_ID not in kb13
    assert res["facts"]["meta"]["kb13_compare"] == {"compared": 4, "equal": 1, "differ": 1, "missing": 2}
    assert "kb13 compare: equal 1, differ 1, missing 2 of 4" in res["stderr"]
    # The new run built the same cards as the fixture: compared with itself everything is equal.
    same = cards.compare_cards(res["out"]["cards"], ok["out"]["cards"], [*_ids(), DEV_ID])
    assert same == {"compared": 4, "equal": 4, "differ": 0, "missing": 0}


def test_unmatched_episode_is_blocked(source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Site rows only at the first test onset; the synthetic file itself gives no humidity stuck_tolerant episode.
    res = _main(tmp_path, source, monkeypatch, onsets=TEST_ONSETS[:2], inject=TEST_ONSETS[:1])
    assert res["code"] == 3
    assert res["stderr"].startswith("blocked:")
    assert "1 of 3 episodes have no stuck_tolerant site episode" in res["stderr"]
    assert "unmatched per split: dev 0 of 1, test 1 of 2" in res["stderr"]
    assert res["out"] is None and res["facts"] is None
    assert not res["out_path"].exists() and not res["facts_path"].exists()
    assert "build" not in res["log"]
    assert len(res["scratches"]) == 1 and not res["scratches"][0].exists()


@pytest.mark.parametrize("case", ["setpoints", "missing", "not_object"])
def test_document_with_setpoints_is_refused(
    case: str, source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    recheck = json.loads(cards.DEFAULT_RECHECK.read_text(encoding="utf-8"))
    meta = recheck["meta"]
    if case == "setpoints":
        meta["document"] = {**DOCUMENT, "setpoints": {"humidity": {"setpoint": 80}}}
    elif case == "missing":
        del meta["document"]
    else:
        meta["document"] = ["day_window"]
    path = tmp_path / "recheck.json"
    path.write_text(json.dumps({"meta": meta}), encoding="utf-8")
    uploads: list[Any] = []

    async def no_upload(*a: Any, **k: Any) -> None:
        uploads.append(a)

    monkeypatch.setattr(real1, "_upload", no_upload)
    out, facts = tmp_path / "cards.json", tmp_path / "facts.json"
    code = cards.main(
        ["--episodes", str(_episode_file(tmp_path, source)), "--out", str(out), "--facts-out", str(facts),
         "--recheck", str(path)],
        source=source,
    )
    err = capsys.readouterr().err
    assert code == 3
    assert err.startswith("blocked:")
    assert {"setpoints": "setpoints", "missing": "no meta.document", "not_object": "not a JSON object"}[case] in err
    assert uploads == []
    assert not out.exists() and not facts.exists()


def test_out_inside_the_repository_is_refused(source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                               capsys: pytest.CaptureFixture[str]) -> None:
    out = cards.REPO_ROOT / "tests" / "research" / "ai_review_eval" / "_refused_cards.json"
    assert inside_repository(out) and not out.exists()
    facts = tmp_path / "facts.json"
    uploads: list[Any] = []

    async def no_upload(*a: Any, **k: Any) -> None:
        uploads.append(a)

    monkeypatch.setattr(real1, "_upload", no_upload)
    try:
        code = cards.main(
            ["--episodes", str(_episode_file(tmp_path, source)), "--out", str(out), "--facts-out", str(facts)],
            source=source,
        )
        err = capsys.readouterr().err
        assert code == 3
        assert err.startswith("blocked:") and "inside the repository" in err
        assert uploads == []
        assert not out.exists() and not facts.exists()
    finally:
        out.unlink(missing_ok=True)


def test_scratch_directory_is_removed(ok: dict[str, Any], source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                      capsys: pytest.CaptureFixture[str]) -> None:
    assert ok["code"] == 0, ok["stderr"]
    assert len(ok["scratches"]) == 1
    assert not inside_repository(ok["scratches"][0])
    assert not ok["scratches"][0].exists()

    # Again when the builder raises: the scratch directory goes, the store is reset, nothing is written.
    log: list[Any] = []
    scratches: list[Path] = []
    real_scratch, real_store = real1._make_scratch, cards.get_operational_config_store

    def scratch_spy() -> Path:
        path = real_scratch()
        scratches.append(path)
        return path

    async def boom(db: AsyncSession, **kw: Any) -> NoReturn:
        assert scratches and any(scratches[0].iterdir()), "the scratch directory is in use while the packs are built"
        raise RuntimeError("builder failed")

    monkeypatch.setattr(real1, "_make_scratch", scratch_spy)
    monkeypatch.setattr(real1, "_upload", _injecting_upload(log, TEST_ONSETS))
    monkeypatch.setattr(cards, "build_f1_evidence", boom)
    monkeypatch.setattr(cards, "get_operational_config_store", lambda: _StoreSpy(log, real_store()))
    out, facts = tmp_path / "cards.json", tmp_path / "facts.json"
    # ADR-095 N5: main reports the builder's exception by its class only (exit 1).
    code = cards.main(
        ["--episodes", str(_episode_file(tmp_path, source)), "--out", str(out), "--facts-out", str(facts)],
        source=source,
    )
    err = capsys.readouterr().err
    assert code == cards.EXIT_ERROR == 1
    assert err.splitlines() == [f"error: RuntimeError; {ERROR_TEXT}"]
    assert "builder failed" not in err
    assert len(scratches) == 1 and not scratches[0].exists()
    assert log[-1] == "reset"
    assert not out.exists() and not facts.exists()


def test_blocked_without_the_tenant_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delenv(cards.TENANT_ENV, raising=False)
    path = tmp_path / "episodes.json"
    path.write_text(json.dumps({"source": {"tenant_sha256": "0" * 64}, "episodes": [_episode(TEST_ONSETS[0], "test")]}),
                    encoding="utf-8")
    out, facts = tmp_path / "cards.json", tmp_path / "facts.json"
    assert cards.main(["--episodes", str(path), "--out", str(out), "--facts-out", str(facts)]) == 3
    assert capsys.readouterr().err.startswith(f"blocked: {cards.TENANT_ENV}")
    assert not out.exists() and not facts.exists()


@pytest.mark.parametrize("case", ["episodes_missing", "episodes_not_json", "run_raises"])
def test_cards_error_is_reported_by_class_only(
    case: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(cards.TENANT_ENV, raising=False)
    source = tmp_path / "tenant.csv"
    source.write_text("timestamp,humidity\n2025-01-01T00:00:00,80.05\n", encoding="utf-8")
    episodes = tmp_path / "episodes.json"
    episodes.write_text(json.dumps({"source": {"tenant_sha256": "0" * 64}, "episodes": [_episode(TEST_ONSETS[0], "test")]}),
                        encoding="utf-8")
    calls: list[Any] = []

    def run_raises(*a: Any, **k: Any) -> NoReturn:
        calls.append(a)
        raise ValueError(MARKER)

    monkeypatch.setattr(cards, "run", run_raises)
    expected = {"episodes_missing": "FileNotFoundError", "episodes_not_json": "JSONDecodeError", "run_raises": "ValueError"}
    if case == "episodes_missing":
        episodes = tmp_path / "no-such-episodes.json"
    elif case == "episodes_not_json":
        episodes.write_text("{not json " + MARKER, encoding="utf-8")
    out, facts = tmp_path / "out" / "cards.json", tmp_path / "out" / "facts.json"
    code = cards.main(["--episodes", str(episodes), "--out", str(out), "--facts-out", str(facts)], source=source)
    err = capsys.readouterr().err
    assert code == cards.EXIT_ERROR == 1
    assert err.splitlines() == [f"error: {expected[case]}; {ERROR_TEXT}"], err
    assert err.startswith(f"error: {expected[case]}")
    assert MARKER not in err and "Traceback" not in err and str(episodes) not in err
    assert len(calls) == (1 if case == "run_raises" else 0)
    assert not out.exists() and not facts.exists()


# ---------------------------------------------------------------------------- ADR-096: both splits

DEV_ONSETS = (_at(5), _at(2))
DEV_LEVELS = ((_at(5), 70.0), (_at(2), 60.0))


def test_cards_cover_dev_and_test_episodes(source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    res = _main(tmp_path, source, monkeypatch, dev_onsets=DEV_ONSETS, dev_rows=DEV_LEVELS)
    assert res["code"] == 0, res["stderr"]
    dev_ids, test_ids = _ids(DEV_ONSETS), _ids()
    facts = {f["episode_id"]: f for f in res["facts"]["episodes"]}
    assert len(facts) == len(res["facts"]["episodes"]) == 5
    assert {eid: f["split"] for eid, f in facts.items()} == {
        **dict.fromkeys(dev_ids, "dev"), **dict.fromkeys(test_ids, "test"),
    }
    assert sorted(res["out"]["cards"]) == sorted(facts)
    for eid, f in facts.items():
        assert set(f) == FACT_KEYS
        # Every card, dev and test, has its site row linked: repeats from the site rows, with a same_level.
        assert f["source"] == "site_detector_episodes" and f["same_level_count"] is not None
        assert EvidencePack.model_validate(res["out"]["cards"][eid]).repeats.ref == f["repeats_ref"]  # type: ignore[union-attr]
    assert res["facts"]["meta"]["episodes_by_split"] == {"dev": 2, "test": 3}
    assert res["out"]["meta"]["episodes"] == 5
    assert "episodes: dev 2, test 3" in res["stderr"].splitlines()


def test_cards_block_on_a_dev_episode_without_a_site_row(
    source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # ADR-097 N8: its own test with its own function monkeypatch (_main wraps REAL-1's upload once per test).
    # A dev episode with no site row blocks the whole run (exit 3) and writes neither file.
    blocked = tmp_path / "blocked"
    blocked.mkdir()
    res = _main(blocked, source, monkeypatch, dev_onsets=DEV_ONSETS, dev_rows=DEV_LEVELS[:1])
    assert res["code"] == 3
    assert res["stderr"].startswith("blocked:")
    assert "1 of 5 episodes" in res["stderr"] and "unmatched per split: dev 1 of 2, test 0 of 3" in res["stderr"]
    assert not res["out_path"].exists() and not res["facts_path"].exists()
    assert "build" not in res["log"]
    assert len(res["scratches"]) == 1 and not res["scratches"][0].exists()


@pytest.mark.parametrize("case", ["no_episode", "other_split", "no_split"])
def test_episode_file_without_episodes_or_with_another_split_is_blocked(
    case: str, source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    uploads: list[Any] = []

    async def no_upload(*a: Any, **k: Any) -> None:
        uploads.append(a)

    monkeypatch.setattr(real1, "_upload", no_upload)
    eps = [_episode(o, "test") for o in TEST_ONSETS] + [_episode(DEV_ONSET, "dev")]
    if case == "no_episode":
        eps = []
    elif case == "other_split":
        eps[-1]["split"] = "holdout"
    else:
        del eps[0]["split"]
    path = tmp_path / "episodes.json"
    path.write_text(json.dumps({"source": {"tenant_sha256": real1.file_sha256(source)}, "episodes": eps}), encoding="utf-8")
    out, facts = tmp_path / "cards.json", tmp_path / "facts.json"
    code = cards.main(["--episodes", str(path), "--out", str(out), "--facts-out", str(facts)], source=source)
    err = capsys.readouterr().err
    assert code == 3
    assert err.startswith("blocked:")
    assert {"no_episode": "has no episode", "other_split": "split 'holdout'", "no_split": "split None"}[case] in err
    assert uploads == []
    assert not out.exists() and not facts.exists()

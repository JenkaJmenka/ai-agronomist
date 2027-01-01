"""Tests of the AI-check card tool (ADR-113 D3, D4; task PC-3). Synthetic data only, no tenant file, no paid call.

Fixture: ``tests/fixtures/native_dec_stuck_fault.csv`` (``FIXTURE_A``) goes through the control set's own
upload for the rule episodes (``stuck_fault`` humidity and ``statistical`` rows of ``anomaly_episodes``). Site
and drift episodes are seeded right after that upload, inside the same scratch database, by wrapping
``control_set.episodes._upload``: one shadow ``pair_air_canopy`` episode on two channels, one shadow ongoing
``stuck_tolerant`` episode, one shadow episode with detector id ``stuck_fault`` on humidity (it shares detector
and channel with the rule rows, so it pins the build order), one alert-mode ``stuck_tolerant`` episode linked
by the product's ``write_alert_rows`` and one ``drift_watch_episodes`` row.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import datetime as dt
import io
import json
import re
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services.llm.types import EvidencePack
from src.api.services.site_detection_alerts import write_alert_rows
from src.db.models import AnomalyEpisodeRecord, Base, DriftWatchEpisode, OperationalConfig, SiteDetectorEpisode
from tests._rolling_z_alert_list import every_scored_column_alerts
from tests.api.test_fixture_a_stuck_contract import FIXTURE_A
from tests.research.ai_review_eval import run as review_run
from tests.research.control_set import episodes as ep_mod
from tests.research.control_set.ai_check import cards
from tests.research.product.run_real_data_check import file_sha256

UTC = dt.timezone.utc
TENANT, GH = ep_mod.TENANT_ID, ep_mod.GREENHOUSE_ID
ERROR_TEXT = "nothing more is printed because the text can quote channel levels"
MARKER = "MARKER-humidity-80.05-level"
FORBIDDEN_FACT_KEYS = {
    "frozen_level", "dwell_width", "tolerance", "min", "max", "mean", "slope_per_hour", "band_low", "band_high",
    "setpoint",
}
FACT_KEYS = {"episode_id", "case_ids", "row", "repeats_source", "same_detector_count", "same_level_count",
             "no_level_reason", "has_readings"}
META_KEYS = {"commit", "tracked_changes_at_run", "tenant_sha256", "builder", "max_series_len", "episodes", "cards",
             "by_row", "shared_rows", "skipped_no_card", "episodes_sha256"}


def t(day: int, hour: int = 0, minute: int = 0) -> dt.datetime:
    """A time inside the fixture file (2026-12-14 to 2026-12-26)."""
    return dt.datetime(2026, 12, day, hour, minute, tzinfo=UTC)


def _site(detector: str, *, channel: str, onset: dt.datetime, end: dt.datetime | None, mode: str = "shadow",
          channels: list[str] | None = None, detected: dt.datetime | None = None, ongoing: bool = False,
          binding: str | None = None) -> SiteDetectorEpisode:
    return SiteDetectorEpisode(
        tenant_id=TENANT, greenhouse_id=GH, detector_id=detector, binding_key=binding or channel, channel=channel,
        channels=channels or [channel], mode=mode, onset_ts=onset, detected_ts=detected, end_ts=end,
        is_ongoing=ongoing, evidence={}, trigger="upload",
    )


# The seeded site rows, as keyword arguments of _site (a fresh ORM object is made per database).
PAIR = dict(detector="pair_air_canopy", channel="temperature", channels=["temperature", "measured_plant_temp"],
            binding="temperature|measured_plant_temp", onset=t(20, 3), detected=t(20, 3, 30), end=t(20, 6))
ONGOING = dict(detector="stuck_tolerant", channel="humidity", onset=t(22, 5), detected=t(22, 6), end=None,
               ongoing=True)
# Same detector id and channel as the upload's stuck_fault rows: an inserted row of it is a repeat of them.
ORDER = dict(detector="stuck_fault", channel="humidity", onset=t(19, 7), detected=t(19, 7, 15), end=t(19, 9))
LINKED = dict(detector="stuck_tolerant", channel="measured_plant_temp", onset=t(21, 2), detected=t(21, 2, 20),
              end=t(21, 4), mode="alert")
# Five weeks before the file starts: neither the episode window nor the baseline holds a reading.
NO_READINGS = dict(detector="stuck_tolerant", channel="temperature", onset=dt.datetime(2026, 11, 1, 3, tzinfo=UTC),
                   detected=dt.datetime(2026, 11, 1, 4, tzinfo=UTC), end=dt.datetime(2026, 11, 1, 6, tzinfo=UTC))
SHADOWS = (PAIR, ONGOING, ORDER)


def _drift() -> DriftWatchEpisode:
    return DriftWatchEpisode(
        tenant_id=TENANT, greenhouse_id=GH, input_id="in", episode_id="drift-1", target_channel="temperature",
        direction="+", first_detected_ts=t(17), last_confirmed_ts=t(17, 12), onset_estimate_ts=t(16, 20),
        input_status_at_detection="armed",
    )


def _walk_keys(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _walk_keys(v)
    elif isinstance(value, list):
        for v in value:
            yield from _walk_keys(v)


def _utc(value: Any) -> Any:
    if isinstance(value, dt.datetime):
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return value


def _columns(rec: AnomalyEpisodeRecord) -> dict[str, Any]:
    return {a.key: _utc(getattr(rec, a.key)) for a in inspect(AnomalyEpisodeRecord).column_attrs}


# ---------------------------------------------------------------------------- the upload, wrapped


def _seeding_upload(log: dict[str, Any], extra: tuple[dict[str, Any], ...] = ()) -> Any:
    """Around the control set's upload: record what is stored, then seed the site and drift rows."""
    real_upload = ep_mod._upload

    async def upload(sessions: async_sessionmaker[AsyncSession], path: Path) -> None:
        async with sessions() as db:
            log["config_rows_before_upload"] = (await db.execute(select(func.count()).select_from(OperationalConfig))).scalar_one()
        await real_upload(sessions, path)
        async with sessions() as db:
            log["config_rows_after_upload"] = (await db.execute(select(func.count()).select_from(OperationalConfig))).scalar_one()
            log["upload_ids"] = set((await db.execute(select(AnomalyEpisodeRecord.id))).scalars())
            for kw in (*SHADOWS, LINKED, *extra):
                db.add(_site(**kw))
            db.add(_drift())
            await db.flush()
            # The product's writer links the alert-mode episode, as the upload does for an alerting binding.
            log["linked_ids"] = await write_alert_rows(db, tenant_id=TENANT, greenhouse_id=GH, trigger="upload")
            await db.commit()

    return upload


def _entry(e: dict[str, Any], case_id: str) -> dict[str, Any]:
    eid = f"{e['table']}|{'+'.join(e['sources'])}|{'+'.join(e['channels'])}|{e['start']}"
    return {
        "episode_id": eid, "channel": e["channels"][0], "channels": e["channels"], "onset": e["start"],
        "end": e["end"], "table": e["table"], "sources": e["sources"], "mode": e["mode"], "ongoing": e["ongoing"],
        "cases": [{"case_id": case_id, "expected_episodes": "1+", "expected_verdict": "true",
                   "label_status": "proposed"}],
        "expected_verdict": "true", "label_status": "proposed", "split": "test", "repeat": False,
    }


def _case_of(e: dict[str, Any]) -> str:
    if e["table"] == ep_mod.TABLE_DRIFT:
        return "R14"
    if e["table"] == ep_mod.TABLE_SITE:
        return "R08"
    return "R01" if "stuck_fault" in e["sources"] else "R11"


def _uploaded_episodes(extra: tuple[dict[str, Any], ...] = ()) -> list[dict[str, Any]]:
    """The normalised episodes of the control set's own run over the same seeded upload."""
    # T-ST-3: fixture A's rule episodes besides stuck_fault are rolling-z
    # episodes on pipe, deficit and canopy columns; the upload runs on the
    # path before the allow-list (here and in _main).
    with pytest.MonkeyPatch.context() as mp, every_scored_column_alerts():
        mp.setattr(ep_mod, "_upload", _seeding_upload({}, extra))
        return ep_mod.run_upload(FIXTURE_A)["episodes"]


def _episode_file(path: Path, entries: list[dict[str, Any]]) -> Path:
    path.write_text(json.dumps({"source": {"tenant_sha256": file_sha256(FIXTURE_A)}, "episodes": entries}),
                    encoding="utf-8")
    return path


def _clean_env(mp: pytest.MonkeyPatch) -> None:
    import os

    for name in [k for k in os.environ if k.startswith("LLM_")] + [cards.FORCE_OFF_ENV, cards.TENANT_ENV]:
        mp.delenv(name, raising=False)


def _main(tmp: Path, mp: pytest.MonkeyPatch, entries: list[dict[str, Any]], *, extra: tuple[dict[str, Any], ...] = (),
          upload: Any = None, source: Path | None = FIXTURE_A, out: Path | None = None,
          facts_out: Path | None = None, env: dict[str, str] | None = None) -> dict[str, Any]:
    log: dict[str, Any] = {"builds": [], "order": []}
    scratches: list[Path] = []
    real_scratch, real_build, real_row = ep_mod._make_scratch, cards.build_f1_evidence, cards.shadow_alert_row

    def scratch_spy() -> Path:
        path = real_scratch()
        scratches.append(path)
        return path

    async def build_spy(db: AsyncSession, **kw: Any) -> EvidencePack:
        rec = await db.get(AnomalyEpisodeRecord, kw["episode_id"])
        log["builds"].append({
            "row_id": kw["episode_id"], "columns": None if rec is None else _columns(rec),
            "anomaly_rows": (await db.execute(select(func.count()).select_from(AnomalyEpisodeRecord))).scalar_one(),
            "config_rows": (await db.execute(select(func.count()).select_from(OperationalConfig))).scalar_one(),
        })
        log["order"].append(("build", kw["episode_id"]))
        return await real_build(db, **kw)

    def row_spy(site: SiteDetectorEpisode) -> AnomalyEpisodeRecord:
        log["order"].append(("insert", site.detector_id))
        return real_row(site)

    _clean_env(mp)
    for name, value in (env or {}).items():
        mp.setenv(name, value)
    mp.setattr(ep_mod, "_make_scratch", scratch_spy)
    mp.setattr(ep_mod, "_upload", upload or _seeding_upload(log, extra))
    mp.setattr(cards, "build_f1_evidence", build_spy)
    mp.setattr(cards, "shadow_alert_row", row_spy)
    out = out or tmp / "cards.json"
    facts_out = facts_out or tmp / "facts.json"
    episodes = _episode_file(tmp / "episodes.json", entries)
    err = io.StringIO()
    with contextlib.redirect_stderr(err), every_scored_column_alerts():
        code = cards.main(["--episodes", str(episodes), "--out", str(out), "--facts-out", str(facts_out)],
                          source=source)
    return {
        "code": code, "stderr": err.getvalue(), "log": log, "scratches": scratches, "episodes_path": episodes,
        "out_path": out, "facts_path": facts_out,
        "out": json.loads(out.read_text(encoding="utf-8")) if out.exists() else None,
        "facts": json.loads(facts_out.read_text(encoding="utf-8")) if facts_out.exists() else None,
    }


@pytest.fixture(scope="module")
def entries() -> list[dict[str, Any]]:
    eps = _uploaded_episodes()
    out = [_entry(e, _case_of(e)) for e in eps]
    tables = [e["table"] for e in out]
    assert tables.count(ep_mod.TABLE_ANOMALY) >= 5, "the fixture must give rule episodes through the upload"
    assert tables.count(ep_mod.TABLE_SITE) == 4 and tables.count(ep_mod.TABLE_DRIFT) == 1
    return out


@pytest.fixture(scope="module")
def ok(entries: list[dict[str, Any]], tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    with pytest.MonkeyPatch.context() as mp:
        return _main(tmp_path_factory.mktemp("pc3_ok"), mp, entries)


def _by(entries: list[dict[str, Any]], **match: Any) -> list[dict[str, Any]]:
    return [e for e in entries if all(e[k] == v for k, v in match.items())]


def _site_entry(entries: list[dict[str, Any]], kw: dict[str, Any]) -> dict[str, Any]:
    (found,) = [e for e in entries if e["table"] == ep_mod.TABLE_SITE and e["sources"] == [kw["detector"]]
                and e["onset"] == kw["onset"].isoformat()]
    return found


def _rule_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return _by(entries, table=ep_mod.TABLE_ANOMALY)


# ---------------------------------------------------------------------------- rows


def test_rule_episode_card_is_built_from_the_uploads_own_row(ok: dict[str, Any], entries: list[dict[str, Any]]) -> None:
    assert ok["code"] == 0, ok["stderr"]
    rules = _rule_entries(entries)
    facts = {f["episode_id"]: f for f in ok["facts"]["episodes"]}
    assert rules and all(facts[e["episode_id"]]["row"] == "upload" for e in rules)
    upload_ids = ok["log"]["upload_ids"]
    rule_builds = [b for b in ok["log"]["builds"] if b["row_id"] in upload_ids]
    assert len(rule_builds) == len(rules) and len(upload_ids) == len(rules)
    # Every rule card is the pack of the upload's own row: the same onset, channels and detector.
    by_onset = {b["columns"]["onset_ts"].isoformat(): b["columns"] for b in rule_builds}
    for e in rules:
        cols = by_onset[e["onset"]]
        card = ok["out"]["cards"][e["episode_id"]]
        assert card["episode"]["channels"] == e["channels"] == (cols["channels"] or [cols["channel"]])
        assert ep_mod.split_detector_label(cols["detector"]) == e["sources"]
    # No anomaly_episodes row was added for a rule episode: while the rule packs were built the table held
    # the upload's rows and the one row the product linked to the alert-mode site episode.
    assert {b["anomaly_rows"] for b in rule_builds} == {len(upload_ids) + 1}


def test_linked_site_episode_uses_its_linked_row(ok: dict[str, Any], entries: list[dict[str, Any]]) -> None:
    assert ok["code"] == 0, ok["stderr"]
    linked_ids = ok["log"]["linked_ids"]
    assert len(linked_ids) == 1
    e = _site_entry(entries, LINKED)
    assert e["mode"] == "alert"
    fact = next(f for f in ok["facts"]["episodes"] if f["episode_id"] == e["episode_id"])
    assert fact["row"] == "linked"
    builds = [b for b in ok["log"]["builds"] if b["row_id"] == linked_ids[0]]
    assert len(builds) == 1
    assert builds[0]["columns"]["detector"] == "stuck_tolerant"
    assert builds[0]["columns"]["channel"] == "measured_plant_temp"
    card = EvidencePack.model_validate(ok["out"]["cards"][e["episode_id"]])
    assert card.repeats is not None and card.repeats.source == "site_detector_episodes"
    assert fact["repeats_source"] == "site_detector_episodes"
    assert ok["out"]["meta"]["by_row"] == {"upload": len(_rule_entries(entries)), "linked": 1, "inserted": 3}


async def _product_row(tmp: Path, kw: dict[str, Any]) -> dict[str, Any]:
    """The row the product's write_alert_rows writes for an alert-mode episode of the same shape."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp / 'product.sqlite'}")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        sessions = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        async with sessions() as db:
            db.add(_site(**{**kw, "mode": "alert"}))
            await db.flush()
            ids = await write_alert_rows(db, tenant_id=TENANT, greenhouse_id=GH, trigger="upload")
            await db.commit()
        assert len(ids) == 1
        async with sessions() as db:
            return _columns((await db.execute(select(AnomalyEpisodeRecord))).scalar_one())
    finally:
        await engine.dispose()


@pytest.mark.parametrize("name,kw", [("pair", PAIR), ("ongoing", ONGOING)])
def test_shadow_site_episode_gets_the_row_write_alert_rows_would_write(
    name: str, kw: dict[str, Any], ok: dict[str, Any], entries: list[dict[str, Any]], tmp_path: Path
) -> None:
    assert ok["code"] == 0, ok["stderr"]
    e = _site_entry(entries, kw)
    assert e["mode"] == "shadow"
    fact = next(f for f in ok["facts"]["episodes"] if f["episode_id"] == e["episode_id"])
    assert fact["row"] == "inserted"
    (mine,) = [b["columns"] for b in ok["log"]["builds"]
               if b["columns"]["detector"] == kw["detector"] and b["columns"]["onset_ts"] == kw["onset"]]
    product = asyncio.run(_product_row(tmp_path, kw))
    skip = {"id", "tenant_id"}
    assert {k: v for k, v in mine.items() if k not in skip} == {k: v for k, v in product.items() if k not in skip}
    if name == "pair":
        # a detector other than stuck_tolerant: fault_type 'unknown', both channels listed
        assert mine["fault_type"] == "unknown" and mine["channels"] == ["temperature", "measured_plant_temp"]
    else:
        assert mine["fault_type"] == "stuck_fault" and mine["is_ongoing"] is True and mine["end_ts"] == kw["detected"]


def test_packs_of_upload_rows_are_built_before_any_insert(
    ok: dict[str, Any], entries: list[dict[str, Any]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert ok["code"] == 0, ok["stderr"]
    rules = _rule_entries(entries)
    # The seeded ORDER episode's inserted row has the rule rows' detector and channel inside the repeat window:
    # inserted before the rule packs, it would count as one more same_detector repeat on their cards.
    stuck_rule = next(e for e in rules if e["sources"] == ["stuck_fault"])
    repeats = ok["out"]["cards"][stuck_rule["episode_id"]]["repeats"]
    assert (repeats["detector_id"], repeats["channel"], repeats["source"]) == ("stuck_fault", "humidity",
                                                                                "anomaly_episodes")
    order_card = ok["out"]["cards"][_site_entry(entries, ORDER)["episode_id"]]
    assert order_card["repeats"]["detector_id"] == "stuck_fault" and order_card["repeats"]["channel"] == "humidity"
    # The rule cards are equal whether or not the shadow entries are in the file.
    alone = _main(tmp_path, monkeypatch, rules)
    assert alone["code"] == 0, alone["stderr"]
    assert alone["out"]["meta"]["by_row"] == {"upload": len(rules), "linked": 0, "inserted": 0}
    for e in rules:
        assert ok["out"]["cards"][e["episode_id"]] == alone["out"]["cards"][e["episode_id"]], e["sources"]
    # And in the run with the shadow entries, every build of an upload or linked row precedes the first insert.
    order = ok["log"]["order"]
    first_insert = next(i for i, (what, _) in enumerate(order) if what == "insert")
    early = {r for what, r in order[:first_insert] if what == "build"}
    assert early == ok["log"]["upload_ids"] | set(ok["log"]["linked_ids"])


# ---------------------------------------------------------------------------- readings


def test_every_card_has_readings_of_its_own_channel(ok: dict[str, Any], entries: list[dict[str, Any]]) -> None:
    assert ok["code"] == 0, ok["stderr"]
    carded = [e for e in entries if e["table"] != ep_mod.TABLE_DRIFT]
    assert sorted(ok["out"]["cards"]) == sorted(e["episode_id"] for e in carded)
    for e in carded:
        card = ok["out"]["cards"][e["episode_id"]]
        own = [w for w in card["channel_windows"] if w["channel"] in e["channels"]]
        assert own, e["channels"]
        assert any(w["episode"]["count"] >= 1 or w["baseline"]["count"] >= 1 for w in own)
    assert all(f["has_readings"] is True for f in ok["facts"]["episodes"])
    pair = ok["out"]["cards"][_site_entry(entries, PAIR)["episode_id"]]
    assert {"temperature", "measured_plant_temp"} <= {w["channel"] for w in pair["channel_windows"]}
    for line in ("R01: episodes", "R08: episodes 4, cards 4, with readings 4", "R11: episodes"):
        assert line in ok["stderr"]


def test_card_without_readings_is_blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    eps = _uploaded_episodes((NO_READINGS,))
    entries = [_entry(e, _case_of(e)) for e in eps]
    bare = _site_entry(entries, NO_READINGS)
    bare["cases"] = [{**bare["cases"][0], "case_id": "R12"}]
    res = _main(tmp_path, monkeypatch, entries, extra=(NO_READINGS,))
    assert res["code"] == 3, res["stderr"]
    assert res["stderr"].startswith("blocked:")
    assert "1 cards have no reading of their own channel (per case: R12 1)" in res["stderr"]
    assert not res["out_path"].exists() and not res["facts_path"].exists()
    # it was carded: the block is the readings rule, not a missing row
    assert any(b["columns"]["onset_ts"] == NO_READINGS["onset"] for b in res["log"]["builds"])


def test_has_readings_needs_a_window_of_the_own_channel(ok: dict[str, Any], entries: list[dict[str, Any]]) -> None:
    e = _site_entry(entries, PAIR)
    pack = EvidencePack.model_validate(ok["out"]["cards"][e["episode_id"]])
    assert cards.has_readings(pack, e["channels"])
    assert not cards.has_readings(pack, ["no_such_channel"])
    empty = pack.model_copy(update={"channel_windows": [
        w.model_copy(update={"episode": None, "baseline": None}) for w in pack.channel_windows]})
    assert not cards.has_readings(empty, e["channels"])


# ---------------------------------------------------------------------------- blocks of the episode file


def test_entry_missing_after_the_upload_is_blocked(entries: list[dict[str, Any]], tmp_path: Path,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    # Same table, sources, channels and onset as an uploaded rule episode (so a row would fit), another end.
    moved = [dict(e) for e in entries]
    rule = next(e for e in moved if e["table"] == ep_mod.TABLE_ANOMALY)
    rule["end"] = (dt.datetime.fromisoformat(rule["end"]) + dt.timedelta(minutes=5)).isoformat()
    res = _main(tmp_path, monkeypatch, moved)
    assert res["code"] == 3, res["stderr"]
    assert res["stderr"].startswith("blocked:")
    assert (f"1 of {len(moved)} entries are not among the uploaded episodes (not found per table: "
            "anomaly_episodes 1, site_detector_episodes 0, drift_watch_episodes 0)") in res["stderr"]
    assert res["log"]["builds"] == []
    assert not res["out_path"].exists() and not res["facts_path"].exists()


def test_entry_without_a_row_is_blocked(entries: list[dict[str, Any]], tmp_path: Path,
                                        monkeypatch: pytest.MonkeyPatch) -> None:
    # Past the presence check (switched off here), an entry no row fits is blocked before any pack.
    ghost = {**_site_entry(entries, PAIR), "sources": ["no_such_detector"], "episode_id": "ghost"}
    monkeypatch.setattr(cards, "check_entries_present", lambda *a: None)
    res = _main(tmp_path, monkeypatch, [*entries, ghost])
    assert res["code"] == 3, res["stderr"]
    assert "1 entries have no row to build a pack from (site_detector_episodes 1)" in res["stderr"]
    assert res["log"]["builds"] == []


def test_drift_entry_is_skipped_and_counted(ok: dict[str, Any], entries: list[dict[str, Any]]) -> None:
    assert ok["code"] == 0, ok["stderr"]
    (drift,) = _by(entries, table=ep_mod.TABLE_DRIFT)
    assert drift["sources"] == ["drift_watch"]
    assert drift["episode_id"] not in ok["out"]["cards"]
    assert drift["episode_id"] not in {f["episode_id"] for f in ok["facts"]["episodes"]}
    assert ok["out"]["meta"]["skipped_no_card"] == 1 and ok["facts"]["meta"]["skipped_no_card"] == 1
    assert ok["out"]["meta"]["episodes"] == len(entries) and ok["out"]["meta"]["cards"] == len(entries) - 1
    lines = ok["stderr"].splitlines()
    assert "skipped without a card: drift_watch 1" in lines
    assert "R14: episodes 1, cards 0, with readings 0" in lines
    assert f"rows: upload {len(_rule_entries(entries))}, linked 1, inserted 3, shared 0, skipped 1" in lines


def test_no_operational_config_row_is_stored(ok: dict[str, Any]) -> None:
    assert ok["code"] == 0, ok["stderr"]
    log = ok["log"]
    assert log["config_rows_before_upload"] == 0 and log["config_rows_after_upload"] == 0
    assert log["builds"] and {b["config_rows"] for b in log["builds"]} == {0}
    assert all(card["setpoints"] == [] for card in ok["out"]["cards"].values())


# ---------------------------------------------------------------------------- outputs


def test_card_file_is_read_by_the_runner(ok: dict[str, Any], entries: list[dict[str, Any]], tmp_path: Path) -> None:
    assert ok["code"] == 0, ok["stderr"]
    # The drift entry has no card (skipped above); the runner reads the entries that have one.
    carded = [e for e in entries if e["table"] != ep_mod.TABLE_DRIFT]
    episodes = _episode_file(tmp_path / "runner_episodes.json", carded)
    inputs, plan = review_run.load_inputs(argparse.Namespace(episodes=str(episodes), cards=str(ok["out_path"])))
    assert len(plan) == 2 * len(carded)
    for arm in review_run.ARMS:
        assert sorted(inputs.packs[arm]) == sorted(e["episode_id"] for e in carded)
    assert all(p.repeats is not None for p in inputs.packs["with_repeats"].values())
    assert all(p.repeats is None for p in inputs.packs["no_repeats"].values())


def test_facts_file_holds_no_level(ok: dict[str, Any]) -> None:
    assert ok["code"] == 0, ok["stderr"]
    # The walk sees level keys nested in lists: the card file next to the facts file holds them.
    assert {"min", "max", "mean", "slope_per_hour"} <= set(_walk_keys(ok["out"]))
    keys = set(_walk_keys(ok["facts"]))
    assert not (keys & FORBIDDEN_FACT_KEYS), keys & FORBIDDEN_FACT_KEYS
    assert ok["facts"]["episodes"] and all(set(f) == FACT_KEYS for f in ok["facts"]["episodes"])
    assert set(ok["facts"]["meta"]) == META_KEYS and ok["facts"]["meta"] == ok["out"]["meta"]


def test_meta_names_the_inputs(ok: dict[str, Any]) -> None:
    meta = ok["out"]["meta"]
    assert meta["builder"] == "build_f1_evidence" and meta["tenant_sha256"] == file_sha256(FIXTURE_A)
    assert meta["episodes_sha256"] == file_sha256(ok["episodes_path"])
    assert meta["max_series_len"] == 8 and meta["shared_rows"] == 0


def test_out_inside_the_repository_is_blocked(entries: list[dict[str, Any]], tmp_path: Path,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    inside = cards.REPO_ROOT / "tests" / "research" / "control_set" / "ai_check"
    for out, facts in ((inside / "_refused_cards.json", tmp_path / "f.json"),
                       (tmp_path / "c.json", inside / "_refused_facts.json")):
        res = _main(tmp_path, monkeypatch, entries, out=out, facts_out=facts)
        assert res["code"] == 3
        assert res["stderr"].startswith("blocked:") and "lies inside the repository" in res["stderr"]
        assert not out.exists() and not facts.exists()
        assert res["scratches"] == []


def test_blocked_without_the_tenant_file(entries: list[dict[str, Any]], tmp_path: Path,
                                         monkeypatch: pytest.MonkeyPatch) -> None:
    res = _main(tmp_path, monkeypatch, entries, source=None)
    assert res["code"] == 3 and res["stderr"] == "blocked: PASS1_TENANT_CSV is unset or names no file\n"
    assert res["scratches"] == [] and res["out"] is None and res["facts"] is None
    monkeypatch.setenv("PASS1_TENANT_CSV", str(tmp_path / "absent.csv"))
    episodes = _episode_file(tmp_path / "e.json", entries)
    code = cards.main(["--episodes", str(episodes), "--out", str(tmp_path / "c.json"),
                       "--facts-out", str(tmp_path / "f.json")])
    assert code == 3 and not (tmp_path / "c.json").exists()


def test_blocked_when_the_tenant_file_differs(entries: list[dict[str, Any]], tmp_path: Path,
                                              monkeypatch: pytest.MonkeyPatch,
                                              capsys: pytest.CaptureFixture[str]) -> None:
    _clean_env(monkeypatch)
    other = tmp_path / "other.csv"
    shutil.copyfile(FIXTURE_A, other)
    with other.open("a", encoding="utf-8") as fh:
        fh.write("\n")
    monkeypatch.setenv("PASS1_TENANT_CSV", str(other))
    scratches: list[Path] = []
    monkeypatch.setattr(ep_mod, "_make_scratch", lambda: scratches.append(tmp_path) or tmp_path)
    episodes = _episode_file(tmp_path / "e.json", entries)
    code = cards.main(["--episodes", str(episodes), "--out", str(tmp_path / "c.json"),
                       "--facts-out", str(tmp_path / "f.json")])
    err = capsys.readouterr().err
    assert code == 3 and err.startswith("blocked: the tenant file's sha256")
    assert scratches == [] and not (tmp_path / "c.json").exists()


@pytest.mark.parametrize("case,expected", [
    ("not_json", "is not a readable JSON file"), ("empty", "has no list 'episodes' with an entry"),
    ("missing_key", "lacks one of the keys"), ("not_list", "are not lists"), ("twice", "repeats an episode id"),
])
def test_malformed_episode_file_is_blocked(case: str, expected: str, entries: list[dict[str, Any]], tmp_path: Path,
                                           monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _clean_env(monkeypatch)
    first = dict(entries[0])
    path = tmp_path / "e.json"
    if case == "not_json":
        path.write_text("{", encoding="utf-8")
    else:
        eps = {"empty": [], "missing_key": [{k: v for k, v in first.items() if k != "end"}],
               "not_list": [{**first, "channels": "humidity"}], "twice": [first, first]}[case]
        _episode_file(path, eps)
    scratches: list[Path] = []
    monkeypatch.setattr(ep_mod, "_make_scratch", lambda: scratches.append(tmp_path) or tmp_path)
    code = cards.main(["--episodes", str(path), "--out", str(tmp_path / "c.json"),
                       "--facts-out", str(tmp_path / "f.json")], source=FIXTURE_A)
    err = capsys.readouterr().err
    assert code == 3 and err.startswith("blocked:") and expected in err
    assert scratches == [] and not (tmp_path / "c.json").exists()


@pytest.mark.parametrize("name", ["LLM_ENABLED", "LLM_MAX_SERIES_LEN", "SITE_DETECTOR_ALERTING_FORCE_OFF"])
def test_blocked_when_an_llm_variable_is_set(name: str, entries: list[dict[str, Any]], tmp_path: Path,
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []

    async def no_upload(*a: Any) -> None:
        calls.append(a)

    res = _main(tmp_path, monkeypatch, entries, upload=no_upload, env={name: "4"})
    assert res["code"] == 3
    assert res["stderr"].startswith("blocked:") and name in res["stderr"]
    assert calls == [] and res["scratches"] == []
    assert not res["out_path"].exists() and not res["facts_path"].exists()


# ---------------------------------------------------------------------------- scratch, errors, stderr


def test_scratch_directory_is_removed(ok: dict[str, Any], entries: list[dict[str, Any]], tmp_path: Path,
                                      monkeypatch: pytest.MonkeyPatch) -> None:
    assert ok["code"] == 0, ok["stderr"]
    assert len(ok["scratches"]) == 1 and not ok["scratches"][0].exists()
    assert not ok["scratches"][0].is_relative_to(cards.REPO_ROOT)
    seen: list[bool] = []

    async def raising_upload(sessions: Any, path: Path) -> None:
        seen.append(path.is_file() and file_sha256(path) == file_sha256(FIXTURE_A))
        raise RuntimeError(MARKER)

    res = _main(tmp_path, monkeypatch, entries, upload=raising_upload)
    assert res["code"] == 1 and seen == [True]
    assert len(res["scratches"]) == 1 and not res["scratches"][0].exists()
    assert not res["out_path"].exists() and not res["facts_path"].exists()


def test_error_is_reported_by_class_only(entries: list[dict[str, Any]], tmp_path: Path,
                                         monkeypatch: pytest.MonkeyPatch) -> None:
    async def raising_upload(sessions: Any, path: Path) -> None:
        raise ValueError(MARKER)

    res = _main(tmp_path, monkeypatch, entries, upload=raising_upload)
    assert res["code"] == 1
    assert res["stderr"] == f"error: ValueError; {ERROR_TEXT}\n"
    assert MARKER not in res["stderr"] and "Traceback" not in res["stderr"]


def test_stderr_holds_no_timestamp_and_no_episode_id(ok: dict[str, Any], entries: list[dict[str, Any]]) -> None:
    assert ok["code"] == 0, ok["stderr"]
    err = ok["stderr"]
    lines = err.splitlines()
    assert re.fullmatch(r"cards: \d+; pack\.to_json\(\) characters: smallest \d+, median [\d.]+, largest \d+",
                        lines[0])
    assert lines[0].startswith(f"cards: {len(entries) - 1};")
    assert lines[-1].startswith("wrote ")
    assert any(line.startswith("repeats source: anomaly_episodes ") for line in lines)
    assert not re.search(r"\d{4}-\d{2}-\d{2}", err)
    assert not re.search(r"\d{2}:\d{2}", err)
    for e in entries:
        assert e["episode_id"] not in err and e["onset"] not in err

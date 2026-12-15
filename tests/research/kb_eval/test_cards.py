"""Tests of the card tool (task KB-10) on a synthetic Connext file. No tenant data, no service."""

from __future__ import annotations

import contextlib
import io
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

import numpy as np
import pandas as pd
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.api.services.llm.guard import check_egress
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import EvidencePack
from tests.research.injection.corpus import timestamps, write_raw_csv
from tests.research.kb_eval import cards
from tests.research.product import run_real_data_check as real1
from tests.research.product.run_real_data_recheck import inside_repository

TEMP_COL = "Measured Greenhouse Temp (°C) [connext2:Compartment 1]"
RH_COL = "Measured Relative Humidity (%) [connext2:Compartment 1]"
LIGHT_COL = "Light Intensity (W/m²) [connext2:METEO LIGHT SENSOR]"
OUTDOOR_COL = "Outdoor Temp (°C) [connext2:METEO]"
PLANT_COL = "Measured Plant Temp (°C) [connext2:Compartment 1]"
PIPE_COL = "Measured Pipe 1 Temp (°C) [connext2:Compartment 1]"
FORBIDDEN_KEYS = {"label", "verdict", "split", "repeat", "arm_order"}
START = pd.Timestamp("2025-01-06 00:00", tz="UTC")  # a Monday


def _synthetic_csv(path: Path) -> Path:
    """Seven contiguous 5-minute weeks with Connext headers, in the shape of the REAL-1 test file."""
    ts = pd.date_range(START, periods=7 * 7 * 288, freq="5min")
    rng = np.random.default_rng(21)
    hours = (ts.hour + ts.minute / 60.0).to_numpy()
    day_index = ((ts - ts[0]) // pd.Timedelta(days=1)).to_numpy()
    day_scale = rng.uniform(0.2, 1.0, day_index.max() + 1)[day_index]
    daylight = np.clip(np.sin((hours - 6.0) / 12.0 * np.pi), 0.0, None)
    temp = 18.0 + 6.0 * daylight + rng.normal(0, 0.02, ts.size)
    frame = pd.DataFrame(
        {
            "Timestamp": ts,
            OUTDOOR_COL: np.round(12.0 + 4.0 * daylight + rng.normal(0, 0.5, ts.size), 2) + 0.003,
            RH_COL: np.round(80.0 + 10.0 * np.cos((hours - 4.0) / 24.0 * 2 * np.pi) + rng.normal(0, 0.05, ts.size), 1),
            TEMP_COL: np.round(temp, 2) + 0.004,
            LIGHT_COL: np.round(700.0 * daylight * day_scale + rng.uniform(0.0, 3.0, ts.size), 2) + 0.001,
            PLANT_COL: np.round(temp - 1.0 + rng.normal(0, 0.02, ts.size), 2),
            PIPE_COL: np.round(40.0 + 5.0 * np.sin(np.arange(ts.size) / 50.0) + rng.normal(0.0, 0.3, ts.size), 1),
        }
    )
    t = timestamps(frame)
    last = pd.Timestamp(t.max())
    monday = (last - pd.Timedelta(days=last.weekday())).normalize()
    fault_start = monday + pd.Timedelta(hours=3)
    frozen = ((t >= fault_start) & (t < fault_start + pd.Timedelta(hours=24))).to_numpy()
    frame.loc[frozen, PIPE_COL] = float(frame.loc[frozen, PIPE_COL].iloc[0])
    return write_raw_csv(frame, path)


def _iso(ts: pd.Timestamp) -> str:
    return ts.to_pydatetime().astimezone(UTC).isoformat()


def _episode_doc(*, sha: str, null_end: bool = False) -> dict[str, Any]:
    """Three humidity episodes inside the file's span, in the shape of episodes.py (labels included)."""
    spans = [
        (START + pd.Timedelta(days=10, hours=2), pd.Timedelta(hours=3), "true", "dev"),
        (START + pd.Timedelta(days=20, hours=13, minutes=5), pd.Timedelta(hours=30), "false", "test"),
        (START + pd.Timedelta(days=33, hours=22), pd.Timedelta(minutes=55), "unclear", "test"),
    ]
    episodes = []
    for i, (onset, length, label, part) in enumerate(spans):
        end = None if (null_end and i == 1) else _iso(onset + length)
        episodes.append({
            "episode_id": f"humidity|{_iso(onset)}", "channel": "humidity", "onset": _iso(onset), "end": end,
            "label": label, "split": part, "repeat": i == 2, "arm_order": ["no_kb", "kb"],
        })
    return {"source": {"path": "synthetic", "commit": None, "tenant_sha256": sha}, "seed": 1, "episodes": episodes}


def _write(path: Path, doc: dict[str, Any]) -> Path:
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _walk_keys(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _walk_keys(v)
    elif isinstance(value, list):
        for v in value:
            yield from _walk_keys(v)


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _synthetic_csv(tmp_path_factory.mktemp("kb10_src") / "synthetic.csv")


@pytest.fixture(scope="module")
def run(source: Path, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """One run of ``main`` on the synthetic file with a recorder around build_f1_evidence."""
    tmp = tmp_path_factory.mktemp("kb10_run")
    doc = _episode_doc(sha=real1.file_sha256(source))
    episodes_path = _write(tmp / "episodes.json", doc)
    out = tmp / "cards.json"
    calls: list[dict[str, Any]] = []
    scratches: list[Path] = []
    real_build, real_scratch = cards.build_f1_evidence, real1._make_scratch

    async def recorder(db: AsyncSession, **kw: Any) -> EvidencePack:
        pack = await real_build(db, **kw)
        calls.append({"kwargs": kw, "pack": pack})
        return pack

    def scratch_spy() -> Path:
        path = real_scratch()
        scratches.append(path)
        return path

    err = io.StringIO()
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv(cards.TENANT_ENV, raising=False)
        mp.setattr(cards, "build_f1_evidence", recorder)
        mp.setattr(real1, "_make_scratch", scratch_spy)
        with contextlib.redirect_stderr(err):
            code = cards.main(["--episodes", str(episodes_path), "--out", str(out)], source=source)
    return {
        "code": code,
        "stderr": err.getvalue(),
        "doc": doc,
        "out": json.loads(out.read_text(encoding="utf-8")) if out.exists() else None,
        "calls": calls,
        "scratches": scratches,
    }


def _ok(run: dict[str, Any]) -> dict[str, Any]:
    assert run["code"] == 0, run["stderr"]
    assert run["out"] is not None
    return run["out"]


def test_card_is_the_f1_pack_of_the_episode(run: dict[str, Any]) -> None:
    out = _ok(run)
    episodes = run["doc"]["episodes"]
    assert len(episodes) == 3
    assert sorted(out["cards"]) == sorted(e["episode_id"] for e in episodes)
    assert out["meta"]["episodes"] == 3
    for ep in episodes:
        pack = EvidencePack.model_validate(out["cards"][ep["episode_id"]])
        assert pack.episode.detector_ids == ["stuck_tolerant"]
        assert pack.episode.channels == ["humidity"]
        assert pack.episode.onset == _utc(ep["onset"])
        assert pack.episode.end == _utc(ep["end"])
        assert pack.episode.ongoing is False
        windows = [w for w in pack.channel_windows if w.channel == "humidity"]
        assert len(windows) == 1
        assert windows[0].episode is not None and windows[0].episode.count > 0


def test_cards_come_from_build_f1_evidence(run: dict[str, Any]) -> None:
    out = _ok(run)
    episodes = run["doc"]["episodes"]
    calls = run["calls"]
    assert len(calls) == len(episodes) == 3
    assert len({c["kwargs"]["episode_id"] for c in calls}) == 3
    for call in calls:
        assert call["kwargs"]["tenant_id"] == real1.TENANT_ID
        assert call["kwargs"]["greenhouse_id"] == real1.GREENHOUSE_ID
    for ep, call in zip(episodes, calls, strict=True):
        assert out["cards"][ep["episode_id"]] == call["pack"].model_dump(mode="json")
        assert call["pack"].episode.onset == _utc(ep["onset"])
    assert out["meta"]["builder"] == "build_f1_evidence"
    assert out["meta"]["max_series_len"] == LlmSettings.from_env().max_series_len
    assert out["meta"]["tenant_sha256"] == run["doc"]["source"]["tenant_sha256"]
    lengths = sorted(len(c["pack"].to_json()) for c in calls)
    assert "cards: 3;" in run["stderr"]
    assert f"smallest {lengths[0]}" in run["stderr"] and f"largest {lengths[-1]}" in run["stderr"]


def test_card_file_holds_no_label(run: dict[str, Any]) -> None:
    out = _ok(run)
    # The walk sees the labels of the input document and keys nested in lists, so it would see them in
    # the output too.
    assert {"label", "split", "repeat", "arm_order"} <= set(_walk_keys(run["doc"]))
    assert set(_walk_keys({"a": [{"b": {"verdict": 1}}]})) == {"a", "b", "verdict"}
    keys = set(_walk_keys(out))
    assert {"meta", "cards", "episode", "channel_windows"} <= keys
    assert not (keys & FORBIDDEN_KEYS), keys & FORBIDDEN_KEYS


def test_every_card_passes_the_egress_guard(run: dict[str, Any]) -> None:
    out = _ok(run)
    assert len(out["cards"]) == 3
    for card in out["cards"].values():
        pack = EvidencePack.model_validate(card)
        check_egress(
            pack.to_json(), tenant_id=real1.TENANT_ID, greenhouse_id=real1.GREENHOUSE_ID,
            max_series_len=out["meta"]["max_series_len"], pack_type=EvidencePack,
        )


@pytest.mark.parametrize("value", [None, "missing"])
def test_blocked_without_the_tenant_file(
    value: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    if value is None:
        monkeypatch.delenv(cards.TENANT_ENV, raising=False)
    else:
        monkeypatch.setenv(cards.TENANT_ENV, str(tmp_path / "no_such_file.csv"))
    episodes_path = _write(tmp_path / "episodes.json", _episode_doc(sha="0" * 64))
    out = tmp_path / "cards.json"
    assert cards.main(["--episodes", str(episodes_path), "--out", str(out)]) == 3
    assert capsys.readouterr().err.startswith("blocked:")
    assert not out.exists()


def test_blocked_when_the_sha_differs(
    source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(cards.TENANT_ENV, str(source))
    other = "0" * 64
    assert real1.file_sha256(source) != other
    episodes_path = _write(tmp_path / "episodes.json", _episode_doc(sha=other))
    out = tmp_path / "cards.json"
    uploads: list[Any] = []
    real_upload = real1._upload

    async def upload_spy(sessions: async_sessionmaker[AsyncSession], copy: Path) -> Any:
        uploads.append(copy)
        return await real_upload(sessions, copy)

    monkeypatch.setattr(real1, "_upload", upload_spy)
    code = cards.main(["--episodes", str(episodes_path), "--out", str(out)])
    err = capsys.readouterr().err
    assert code == 3
    assert err.startswith("blocked:") and "sha256" in err
    assert uploads == []
    assert not out.exists()


def test_out_inside_the_repository_is_refused(
    source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    episodes_path = _write(tmp_path / "episodes.json", _episode_doc(sha=real1.file_sha256(source)))
    out = cards.REPO_ROOT / "tests" / "research" / "kb_eval" / "_kb10_refused_cards.json"
    assert inside_repository(out)
    assert not out.exists()
    uploads: list[Any] = []
    monkeypatch.setattr(real1, "_upload", lambda *a, **k: uploads.append(a) or _noop())
    try:
        code = cards.main(["--episodes", str(episodes_path), "--out", str(out)], source=source)
        err = capsys.readouterr().err
        assert code == 3
        assert err.startswith("blocked:") and "inside the repository" in err
        assert not out.exists()
        assert uploads == []
    finally:
        out.unlink(missing_ok=True)


async def _noop() -> None:
    return None


def test_episode_without_end_is_blocked(
    source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    doc = _episode_doc(sha=real1.file_sha256(source), null_end=True)
    episodes_path = _write(tmp_path / "episodes.json", doc)
    out = tmp_path / "cards.json"
    uploads: list[Any] = []
    monkeypatch.setattr(real1, "_upload", lambda *a, **k: uploads.append(a) or _noop())
    code = cards.main(["--episodes", str(episodes_path), "--out", str(out)], source=source)
    err = capsys.readouterr().err
    assert code == 3
    assert err.startswith("blocked:")
    assert doc["episodes"][1]["episode_id"] in err
    assert not out.exists()
    assert uploads == []


def test_scratch_directory_is_removed_and_was_outside_the_repository(
    run: dict[str, Any], source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ok(run)
    assert len(run["scratches"]) == 1
    scratch = run["scratches"][0]
    assert not inside_repository(scratch)
    assert not scratch.exists()

    # Again when build_f1_evidence raises: the scratch directory still goes, nothing is written.
    scratches: list[Path] = []
    real_scratch = real1._make_scratch

    def scratch_spy() -> Path:
        path = real_scratch()
        scratches.append(path)
        return path

    async def boom(db: AsyncSession, **kw: Any) -> NoReturn:
        assert any(scratches[0].iterdir()), "the scratch directory is in use while the packs are built"
        raise RuntimeError("builder failed")

    monkeypatch.setattr(real1, "_make_scratch", scratch_spy)
    monkeypatch.setattr(cards, "build_f1_evidence", boom)
    episodes_path = _write(tmp_path / "episodes.json", _episode_doc(sha=real1.file_sha256(source)))
    out = tmp_path / "cards.json"
    with pytest.raises(RuntimeError, match="builder failed"):
        cards.main(["--episodes", str(episodes_path), "--out", str(out)], source=source)
    assert len(scratches) == 1
    assert not inside_repository(scratches[0])
    assert not scratches[0].exists()
    assert not out.exists()


def test_episode_ending_before_its_onset_is_blocked(
    source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    doc = _episode_doc(sha=real1.file_sha256(source))
    bad = doc["episodes"][1]
    bad["end"] = _iso(pd.Timestamp(bad["onset"]) - pd.Timedelta(hours=1))
    assert _utc(bad["end"]) < _utc(bad["onset"])
    episodes_path = _write(tmp_path / "episodes.json", doc)
    out = tmp_path / "cards.json"
    uploads: list[Any] = []
    monkeypatch.setattr(real1, "_upload", lambda *a, **k: uploads.append(a) or _noop())
    code = cards.main(["--episodes", str(episodes_path), "--out", str(out)], source=source)
    err = capsys.readouterr().err
    assert code == 3
    assert err.startswith("blocked:")
    assert f"episode {bad['episode_id']} ends before its onset" in err
    assert not out.exists()
    assert uploads == []

    # An end equal to the onset stays allowed: a zero-length episode.
    bad["end"] = bad["onset"]
    same_path = _write(tmp_path / "same.json", doc)
    episodes, sha = cards.load_episodes(same_path)
    assert sha == doc["source"]["tenant_sha256"]
    assert len(episodes) == 3
    assert episodes[1]["end"] == episodes[1]["onset"] == _utc(bad["onset"])
    assert cards.alert_row(episodes[1]).duration_seconds == 0

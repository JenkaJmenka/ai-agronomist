"""The labelled episode set of the KB keep-gate, its split and its run plan (ADR-066 section 10).

Set 1: the ``stuck_tolerant`` episodes on one channel (humidity by default) in arm ``full`` of the
REAL-1 recheck file. The labels are REAL-1's rules, not ground truth.

The written episode file holds ids, times and labels only, no level of any channel (ADR-047 D5).

    python -m tests.research.kb_eval.episodes --out FILE [--recheck FILE] [--seed N] [--channel NAME]
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_RECHECK = REPO_ROOT / "tests" / "research" / "results" / "real_data_recheck_deficit_min_duration.json"
DEFAULT_SEED = 20261215

ARM = "full"
DETECTOR = "stuck_tolerant"
LABELS = ("true", "false", "unclear")
ARMS = ("no_kb", "kb")
EPISODE_KEYS = ("episode_id", "channel", "onset", "end", "label", "split", "repeat", "arm_order")


@dataclass(frozen=True)
class Episode:
    episode_id: str
    channel: str
    onset: datetime
    end: datetime | None
    label: str


def _utc(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"expected an ISO timestamp string, got {value!r}")
    ts = datetime.fromisoformat(value)
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


def iso(ts: datetime | None) -> str | None:
    return None if ts is None else ts.astimezone(UTC).isoformat()


def select_set1(recheck: Mapping[str, Any], *, channel: str = "humidity") -> list[Episode]:
    """Arm ``full``, detector ``stuck_tolerant``, exactly one channel and it equals ``channel``."""
    records = recheck["arms"][ARM].get("episodes") or []
    out: list[Episode] = []
    seen: set[str] = set()
    for rec in records:
        if rec.get("detector") != DETECTOR:
            continue
        channels = rec.get("channels") or []
        if len(channels) != 1 or channels[0] != channel:
            continue
        label = rec.get("verdict")
        if label not in LABELS:
            raise ValueError(f"episode at {rec.get('onset')!r} has verdict {label!r}, not one of {LABELS}")
        onset = _utc(rec["onset"])
        end = rec.get("end")
        episode_id = f"{channel}|{iso(onset)}"
        if episode_id in seen:
            raise ValueError(f"duplicate episode_id {episode_id}")
        seen.add(episode_id)
        out.append(Episode(episode_id, channel, onset, None if end is None else _utc(end), label))
    return out


def load_recheck(path: Path | str = DEFAULT_RECHECK) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_set1(path: Path | str = DEFAULT_RECHECK, *, channel: str = "humidity") -> list[Episode]:
    return select_set1(load_recheck(path), channel=channel)


def split(episodes: Iterable[Episode]) -> dict[str, str]:
    """Per label, sorted by onset then episode_id: the first floor(n/2) are ``dev``, the rest ``test``."""
    by_label: dict[str, list[Episode]] = {}
    for ep in episodes:
        by_label.setdefault(ep.label, []).append(ep)
    out: dict[str, str] = {}
    for group in by_label.values():
        group.sort(key=lambda e: (e.onset, e.episode_id))
        n_dev = len(group) // 2
        for i, ep in enumerate(group):
            out[ep.episode_id] = "dev" if i < n_dev else "test"
    return out


def repeat_sample(test_ids: Mapping[str, str], seed: int) -> list[str]:
    """A fixed random fifth (ceil(n/5)) of the test episodes per label, drawn by ``random.Random(seed)``.

    ``test_ids`` maps each test episode_id to its label (the per-label draw needs the label).
    Labels are drawn in sorted order from one generator, ids in sorted order, so the result
    depends only on the ids, their labels and the seed. The returned list is sorted.
    """
    rng = random.Random(seed)
    by_label: dict[str, list[str]] = {}
    for episode_id, label in test_ids.items():
        by_label.setdefault(label, []).append(episode_id)
    chosen: list[str] = []
    for label in sorted(by_label):
        ids = sorted(by_label[label])
        chosen.extend(rng.sample(ids, math.ceil(len(ids) / 5)))
    return sorted(chosen)


def arm_order(episode_id: str, seed: int) -> tuple[str, str]:
    """Which arm runs first for this episode: deterministic in (episode_id, seed)."""
    rng = random.Random(f"{seed}|{episode_id}")
    return ARMS if rng.random() < 0.5 else (ARMS[1], ARMS[0])


def _source_path(path: Path | str) -> str:
    p = Path(path).resolve()
    try:
        return str(p.relative_to(REPO_ROOT))
    except ValueError:
        return str(p)


def build_episode_file(recheck_path: Path | str, *, seed: int, channel: str = "humidity") -> dict[str, Any]:
    recheck = load_recheck(recheck_path)
    meta = recheck.get("meta") or {}
    episodes = select_set1(recheck, channel=channel)
    parts = split(episodes)
    test_ids = {e.episode_id: e.label for e in episodes if parts[e.episode_id] == "test"}
    repeat = set(repeat_sample(test_ids, seed))
    ordered = sorted(episodes, key=lambda e: (e.onset, e.episode_id))
    return {
        "source": {
            "path": _source_path(recheck_path),
            "commit": meta.get("commit"),
            "tenant_sha256": (meta.get("tenant") or {}).get("sha256"),
        },
        "seed": seed,
        "episodes": [
            {
                "episode_id": e.episode_id,
                "channel": e.channel,
                "onset": iso(e.onset),
                "end": iso(e.end),
                "label": e.label,
                "split": parts[e.episode_id],
                "repeat": e.episode_id in repeat,
                "arm_order": list(arm_order(e.episode_id, seed)),
            }
            for e in ordered
        ],
    }


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--recheck", type=Path, default=DEFAULT_RECHECK)
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    ap.add_argument("--channel", default="humidity")
    args = ap.parse_args(argv)
    data = build_episode_file(args.recheck, seed=args.seed, channel=args.channel)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    counts = {label: sum(1 for e in data["episodes"] if e["label"] == label) for label in LABELS}
    print(f"wrote {len(data['episodes'])} episodes to {args.out}: {counts}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Tests of the KB evaluation episode set, its split and its run plan (ADR-066 section 10, task KB-4)."""

from __future__ import annotations

import json
import math
from collections import Counter
from datetime import UTC, datetime

from tests.research.kb_eval import episodes as ep_mod
from tests.research.kb_eval.episodes import (
    DEFAULT_RECHECK,
    arm_order,
    EPISODE_KEYS,
    Episode,
    load_set1,
    repeat_sample,
    split,
)


def _rec(detector, channels, onset, verdict, *, end="2026-03-01T12:00:00+00:00", **extra):
    return {"detector": detector, "channels": channels, "onset": onset, "end": end, "verdict": verdict, **extra}


def _ep(label, onset, eid=None):
    ts = datetime.fromisoformat(onset).astimezone(UTC)
    return Episode(eid or f"humidity|{ts.isoformat()}", "humidity", ts, None, label)


def test_set1_selection_reads_arm_full_stuck_tolerant_humidity(tmp_path):
    recheck = {
        "meta": {"commit": "abc", "tenant": {"sha256": "f00"}},
        "arms": {
            "full": {
                "episodes": [
                    # kept: stuck_tolerant, exactly one channel, humidity
                    _rec("stuck_tolerant", ["humidity"], "2026-03-01T10:00:00+00:00", "true"),
                    _rec("stuck_tolerant", ["humidity"], "2026-03-02T11:00:00+01:00", "false", end=None),
                    _rec("stuck_tolerant", ["humidity"], "2026-03-03T09:00:00", "unclear"),  # naive: read as UTC
                    # left out: other detector, other channel, multi-channel
                    _rec("pair_air_canopy", ["humidity"], "2026-03-04T10:00:00+00:00", "true"),
                    _rec("stuck_tolerant", ["temperature"], "2026-03-05T10:00:00+00:00", "false"),
                    _rec("stuck_tolerant", ["humidity", "temperature"], "2026-03-06T10:00:00+00:00", "true"),
                    _rec("stuck_tolerant", [], "2026-03-07T10:00:00+00:00", "true"),
                ]
            },
            # left out: other arm, even though it matches detector and channel
            "no_config": {"episodes": [_rec("stuck_tolerant", ["humidity"], "2026-03-08T10:00:00+00:00", "true")]},
        },
    }
    path = tmp_path / "recheck.json"
    path.write_text(json.dumps(recheck))

    got = load_set1(path)

    assert [e.episode_id for e in got] == [
        "humidity|2026-03-01T10:00:00+00:00",
        "humidity|2026-03-02T10:00:00+00:00",  # +01:00 converted to UTC
        "humidity|2026-03-03T09:00:00+00:00",
    ]
    assert [e.label for e in got] == ["true", "false", "unclear"]
    assert all(e.channel == "humidity" for e in got)
    assert got[0].end == datetime(2026, 3, 1, 12, tzinfo=UTC)
    assert got[1].end is None
    # the channel argument selects the other single-channel episode instead
    temp = load_set1(path, channel="temperature")
    assert [e.episode_id for e in temp] == ["temperature|2026-03-05T10:00:00+00:00"]


def test_set1_counts_on_the_committed_file():
    # ADR-064 section 14.6, measured 2026-12-14 on code e250d16: 8 true, 136 false, 11 unclear.
    got = load_set1(DEFAULT_RECHECK)
    assert Counter(e.label for e in got) == {"true": 8, "false": 136, "unclear": 11}
    assert len({e.episode_id for e in got}) == 155


def test_split_is_per_label_by_onset_and_deterministic():
    # true: 5 episodes -> first 2 by onset are dev. false: 2 -> first 1 dev. unclear: 1 -> 0 dev.
    eps = [
        _ep("true", "2026-05-01T00:00:00+00:00"),
        _ep("true", "2026-01-01T00:00:00+00:00"),
        _ep("false", "2026-04-01T00:00:00+00:00"),
        _ep("true", "2026-03-01T00:00:00+00:00"),
        _ep("unclear", "2026-01-15T00:00:00+00:00"),
        _ep("true", "2026-02-01T00:00:00+00:00"),
        _ep("false", "2026-01-10T00:00:00+00:00"),
        _ep("true", "2026-02-01T00:00:00+00:00", eid="humidity|b-tie"),
    ]
    parts = split(eps)
    # true sorted by (onset, id): 01-01, 02-01 'humidity|2026-02-01...' vs 'humidity|b-tie' -> '2' < 'b'
    assert parts == {
        "humidity|2026-01-01T00:00:00+00:00": "dev",
        "humidity|2026-02-01T00:00:00+00:00": "dev",
        "humidity|b-tie": "test",
        "humidity|2026-03-01T00:00:00+00:00": "test",
        "humidity|2026-05-01T00:00:00+00:00": "test",
        "humidity|2026-01-10T00:00:00+00:00": "dev",
        "humidity|2026-04-01T00:00:00+00:00": "test",
        "humidity|2026-01-15T00:00:00+00:00": "test",
    }
    # per label, not at one date: the true dev episode of 02-01 is later than the false dev episode of 01-10,
    # and the unclear episode of 01-15 is test because its label has one episode only.
    # Deterministic: the input order does not matter.
    assert split(list(reversed(eps))) == parts
    assert split(eps) == parts


def test_split_of_the_committed_file_gives_4_68_5_dev():
    eps = load_set1(DEFAULT_RECHECK)
    parts = split(eps)
    dev = Counter(e.label for e in eps if parts[e.episode_id] == "dev")
    test = Counter(e.label for e in eps if parts[e.episode_id] == "test")
    assert dev == {"true": 8 // 2, "false": 136 // 2, "unclear": 11 // 2}
    assert test == {"true": 4, "false": 68, "unclear": 6}
    # dev precedes test inside each label
    for label in ("true", "false", "unclear"):
        last_dev = max(e.onset for e in eps if e.label == label and parts[e.episode_id] == "dev")
        first_test = min(e.onset for e in eps if e.label == label and parts[e.episode_id] == "test")
        assert last_dev <= first_test


def test_repeat_sample_is_a_fixed_fifth_per_label():
    test_ids = {f"t{i:02d}": "true" for i in range(4)}
    test_ids |= {f"f{i:02d}": "false" for i in range(68)}
    test_ids |= {f"u{i:02d}": "unclear" for i in range(6)}

    a = repeat_sample(test_ids, seed=7)
    per_label = Counter(test_ids[i] for i in a)
    assert per_label == {"true": math.ceil(4 / 5), "false": math.ceil(68 / 5), "unclear": math.ceil(6 / 5)}
    assert per_label == {"true": 1, "false": 14, "unclear": 2}
    assert len(set(a)) == len(a)
    assert set(a) <= set(test_ids)
    # fixed: same seed and ids (in any insertion order) give the same sample
    assert repeat_sample(dict(reversed(list(test_ids.items()))), seed=7) == a
    # random: other seeds draw other samples
    assert any(repeat_sample(test_ids, seed=s) != a for s in range(8, 18))


def test_episode_file_holds_no_level(tmp_path):
    out = tmp_path / "episodes.json"
    assert ep_mod.main(["--out", str(out)]) == 0
    doc = json.loads(out.read_text())

    assert set(doc) == {"source", "seed", "episodes"}
    assert set(doc["source"]) == {"path", "commit", "tenant_sha256"}
    assert doc["source"]["path"] == "tests/research/results/real_data_recheck_deficit_min_duration.json"
    assert doc["source"]["commit"] and doc["source"]["tenant_sha256"]
    assert len(doc["episodes"]) == 155
    for e in doc["episodes"]:
        assert tuple(e) == EPISODE_KEYS
        assert e["split"] in ("dev", "test")
        assert e["repeat"] in (True, False)
        assert not (e["split"] == "dev" and e["repeat"])
        assert sorted(e["arm_order"]) == ["kb", "no_kb"]
        assert tuple(e["arm_order"]) == arm_order(e["episode_id"], doc["seed"])
    # the order varies between episodes (random per episode, fixed seed)
    assert len({tuple(e["arm_order"]) for e in doc["episodes"]}) == 2
    # the recheck file's levels and measures are not copied
    text = out.read_text()
    for forbidden in ("measures", "gap_median", "reason", "rule", "binding_key"):
        assert forbidden not in text

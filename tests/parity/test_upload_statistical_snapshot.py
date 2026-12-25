"""ADR-101 sections 11.7.2, 11.7.3 and 11.7.6: BEFORE snapshot of the upload path's rolling-z rule.

T-ST-3 narrows the rolling-z ``statistical`` rule of the upload path and T-ST-4
switches it off. This module pins, per named situation, what the upload path
reports today, in CI and with no tenant data.

Each of the nine cases is ONE call of
``src.api.services.cold_run_upload.run_cold_run_upload`` on a CSV written into
``tmp_path``: ``persist_db`` None, the CSV adapter built as
``tests/research/control_set/episodes.py`` builds it, and the constant-score
stand-in ``_mock_detector()`` of ``tests/api/test_fixture_a_stuck_contract.py``.
No database, no site detector, no network.

The CSVs come from ONE generated base (``tests/parity/_upload_synthetic_base.py``):
closed formulas of the row index, no random generator, no fixture row. The base
is quieter than a real day, so **the snapshot shows WHICH channels and rules
report, not how large an event must be**; sizes are read on the real file (the
Mac control set), not here.

The record of a case is built from the response only and holds no reading
value, score or z value:

* ``alerts``       -- the sorted distinct ``[detector, column, method]`` of ``high_anomalies``;
* ``episodes``     -- the count per ``detector|channel`` of ``episodes``;
* ``stat_columns`` -- the sorted distinct columns of ``statistical_summary.anomalies``;
* ``is_alert``     -- a ``high_anomalies`` row lies on one of the case's ``channels``
  inside the case's window (the event rows plus ``WINDOW_MARGIN_ROWS``).

``tests/fixtures/upload_statistical_snapshot.json`` is the BEFORE snapshot;
``UPLOAD_STAT_SNAPSHOT_UPDATE=1`` rewrites it. Each later T-ST task prints the
per-case table with ``tests/parity/_upload_before_after.py``.

The ``situation`` and ``expect`` labels are the architect's proposal, not
Eugene's confirmation; this module does not choose them.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import os
import statistics
from pathlib import Path
from typing import Any

import pytest

from tests.parity import _upload_before_after as before_after
from tests.parity import _upload_synthetic_base as usb

SNAPSHOT = Path(__file__).resolve().parents[1] / "fixtures" / "upload_statistical_snapshot.json"
UPDATE_ENV = "UPLOAD_STAT_SNAPSHOT_UPDATE"
TENANT = "upload-stat-snapshot"
GREENHOUSE = "gh-upload-stat-snapshot"
RECORD_FIELDS = {"alerts", "episodes", "stat_columns", "is_alert"}


# --------------------------------------------------------------------------
# Running a case
# --------------------------------------------------------------------------


def run_upload(csv_path: Path) -> Any:
    """One upload call on ``csv_path``, quiet logs; returns the response."""
    from src.api.services.cold_run_upload import run_cold_run_upload
    from src.vendors.csv_adapter import CSVAdapter
    from tests.api.test_fixture_a_stuck_contract import _mock_detector

    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    adapter = CSVAdapter({"filepath": str(csv_path)})
    adapter.connect()
    try:
        response, _ = asyncio.run(
            run_cold_run_upload(
                tmp_path=str(csv_path),
                adapter=adapter,
                detector=_mock_detector(),
                tenant_id=TENANT,
                greenhouse_id=GREENHOUSE,
                persist_db=None,
            )
        )
    finally:
        adapter.disconnect()
        logging.disable(previous)
    return response


def in_window(case: usb.UploadCase, timestamp: str) -> bool:
    lo, hi = case.window
    return lo <= usb.row_index(timestamp) <= hi


def detectors_of(label: str | None) -> set[str]:
    """A compound detector label is split; never compare the label for equality."""
    return set((label or "").split("+"))


def case_record(case: usb.UploadCase, response: Any) -> dict[str, Any]:
    alerts = sorted(
        {(str(h.detector), h.column, h.method) for h in response.high_anomalies},
        key=lambda t: tuple("" if x is None else x for x in t),
    )
    episodes: dict[str, int] = {}
    for episode in response.episodes:
        key = f"{episode.detector}|{episode.channel}"
        episodes[key] = episodes.get(key, 0) + 1
    is_alert = any(
        h.column in case.channels and in_window(case, h.timestamp) for h in response.high_anomalies
    )
    return {
        "alerts": [list(a) for a in alerts],
        "episodes": dict(sorted(episodes.items())),
        "stat_columns": sorted({str(a.column) for a in response.statistical_summary.anomalies}),
        "is_alert": is_alert,
    }


def serialise(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=1, sort_keys=True, ensure_ascii=True) + "\n"


@pytest.fixture(scope="module")
def cases_by_id() -> dict[str, usb.UploadCase]:
    return {c.case_id: c for c in usb.build_cases()}


@pytest.fixture(scope="module")
def responses(
    cases_by_id: dict[str, usb.UploadCase], tmp_path_factory: pytest.TempPathFactory
) -> dict[str, Any]:
    workdir = tmp_path_factory.mktemp("upload_stat_snapshot")
    return {
        case_id: run_upload(usb.write_csv(case.rows, workdir / f"{case_id}.csv"))
        for case_id, case in cases_by_id.items()
    }


@pytest.fixture(scope="module")
def snapshot(cases_by_id: dict[str, usb.UploadCase], responses: dict[str, Any]) -> dict[str, Any]:
    return {
        case_id: {
            "situation": case.situation,
            "expect": case.expect,
            "channels": list(case.channels),
            "record": case_record(case, responses[case_id]),
        }
        for case_id, case in cases_by_id.items()
    }


# --------------------------------------------------------------------------
# The snapshot
# --------------------------------------------------------------------------


def test_upload_snapshot_reproduced_exactly(snapshot: dict[str, Any]) -> None:
    """Today's nine records equal the committed BEFORE snapshot, byte for byte."""
    assert list(snapshot) == list(usb.CASE_IDS)
    for case_id, entry in snapshot.items():
        assert set(entry) == {"situation", "expect", "channels", "record"}, case_id
        assert set(entry["record"]) == RECORD_FIELDS, case_id
        assert entry["channels"], case_id
    text = serialise(snapshot)
    if os.environ.get(UPDATE_ENV, "").strip() == "1":
        SNAPSHOT.write_text(text, encoding="utf-8")
        print(f"snapshot regenerated at {SNAPSHOT}; review the diff")
    assert SNAPSHOT.is_file(), f"missing {SNAPSHOT}; run with {UPDATE_ENV}=1"
    expected = SNAPSHOT.read_text(encoding="utf-8")
    if text != expected:
        committed = json.loads(expected)
        rows, status = before_after.compare(committed, json.loads(text))
        if status == before_after.STATUS_REFUSED:
            pytest.fail("Upload snapshot labels changed:\n" + "\n".join(
                before_after.label_problems(committed, json.loads(text))))
        pytest.fail(
            "Upload snapshot changed (committed -> today):\n"
            + before_after.render([r for r in rows if r.verdict != "same"] or rows)
        )


def _stat_rows(response: Any, case: usb.UploadCase, column: str) -> list[Any]:
    return [
        h for h in response.high_anomalies
        if "statistical" in detectors_of(h.detector) and h.column == column and in_window(case, h.timestamp)
    ]


# The channel each single-channel case must show a statistical row on today.
_SINGLE_CHANNEL_FIRES: dict[str, str] = {
    "humidity_step": "humidity",
    "air_temp_step": "temperature",
}
# T-ST-3 (ADR-101 section 11.7.9): rolling z alerts only on the air temperature
# and humidity columns, so these cases fired before and show NO statistical row
# (and no alert) on their own channel now. Rolling z still scores the channel.
_SINGLE_CHANNEL_QUIET: dict[str, str] = {
    "pipe_cycle": "measured_pipe_1_temp",
    "deficit_midday": "measured_hd",
    "pipe_step": "measured_pipe_1_temp",
    "canopy_step": "measured_plant_temp",
}


def test_each_case_fires_what_it_is_named_for(
    cases_by_id: dict[str, usb.UploadCase], responses: dict[str, Any]
) -> None:
    """The ``fires today`` of every case, on the case's own channels only (T-ST-2 spec).

    Deleted or re-pointed only by the task that changes the behaviour (T-ST-3, T-ST-4).
    """
    failures: list[str] = []

    clean = responses["clean_day"]
    if clean.high_anomalies or clean.episodes:
        failures.append(f"clean_day: {len(clean.high_anomalies)} alerts, {len(clean.episodes)} episodes")

    for case_id, column in _SINGLE_CHANNEL_FIRES.items():
        case = cases_by_id[case_id]
        assert case.channels == (column,), case_id
        if not _stat_rows(responses[case_id], case, column):
            failures.append(f"{case_id}: no statistical row on {column} inside {case.window}")

    for case_id, column in _SINGLE_CHANNEL_QUIET.items():
        case = cases_by_id[case_id]
        assert case.channels == (column,), case_id
        response = responses[case_id]
        stat = _stat_rows(response, case, column)
        if stat or response.high_anomalies or response.episodes:
            failures.append(
                f"{case_id}: {len(stat)} statistical rows on {column}, "
                f"{len(response.high_anomalies)} alerts, {len(response.episodes)} episodes"
            )

    mismatch, case = responses["hd_mismatch_pair"], cases_by_id["hd_mismatch_pair"]
    temp_ts = {h.timestamp for h in _stat_rows(mismatch, case, "temperature")}
    hum_ts = {h.timestamp for h in _stat_rows(mismatch, case, "humidity")}
    marker_ts = {
        h.timestamp for h in mismatch.high_anomalies
        if h.method == "psychrometric_inconsistency" and in_window(case, h.timestamp)
    }
    if not temp_ts or not hum_ts:
        failures.append(f"hd_mismatch_pair: statistical temperature {len(temp_ts)}, humidity {len(hum_ts)}")
    if not marker_ts or marker_ts != (temp_ts & hum_ts):
        failures.append(
            f"hd_mismatch_pair: psychrometric_inconsistency at {sorted(marker_ts)}, "
            f"paired statistical rows at {sorted(temp_ts & hum_ts)}"
        )

    agree, case = responses["hd_agree_pair"], cases_by_id["hd_agree_pair"]
    paired = [
        (h.column, h.timestamp) for h in agree.high_anomalies
        if "statistical" in detectors_of(h.detector) and h.column in ("temperature", "humidity")
    ]
    if paired:
        failures.append(f"hd_agree_pair: statistical rows on the air pair {paired}")
    if any(h.method == "psychrometric_inconsistency" for h in agree.high_anomalies):
        failures.append("hd_agree_pair: psychrometric_inconsistency row")

    assert not failures, "\n".join(failures)


def test_records_say_what_the_cases_are_named_for(snapshot: dict[str, Any]) -> None:
    """The committed record fields carry the same facts (is_alert, alerts, episodes)."""
    clean = snapshot["clean_day"]["record"]
    assert clean == {"alerts": [], "episodes": {}, "stat_columns": [], "is_alert": False}
    for case_id, column in _SINGLE_CHANNEL_FIRES.items():
        record = snapshot[case_id]["record"]
        assert record["is_alert"] is True, case_id
        assert any("statistical" in detectors_of(a[0]) and a[1] == column for a in record["alerts"]), case_id
        assert column in record["stat_columns"], case_id
    for case_id in _SINGLE_CHANNEL_QUIET:
        record = snapshot[case_id]["record"]
        assert record == {"alerts": [], "episodes": {}, "stat_columns": [], "is_alert": False}, case_id
    mismatch = snapshot["hd_mismatch_pair"]["record"]
    assert mismatch["is_alert"] is True
    assert ["statistical", "psychrometric", "psychrometric_inconsistency"] in mismatch["alerts"]
    for column in ("temperature", "humidity"):
        assert ["statistical", column, "rolling_z_score"] in mismatch["alerts"], column
    agree = snapshot["hd_agree_pair"]["record"]
    assert not any(
        "statistical" in detectors_of(a[0]) and a[1] in ("temperature", "humidity") for a in agree["alerts"]
    ), agree


# --------------------------------------------------------------------------
# The generated base
# --------------------------------------------------------------------------


def _longest_run(values: list[float]) -> int:
    longest = run = 1
    for prev, cur in itertools.pairwise(values):
        run = run + 1 if cur == prev else 1
        longest = max(longest, run)
    return longest


def test_base_is_generated_and_clean(responses: dict[str, Any]) -> None:
    """Two builds are equal; no flat run; humidity in (0, 100); measured_hd computed; clean_day quiet."""
    from src.models.psychrometric_validator import calculate_humidity_deficit

    first, second = usb.build_base(), usb.build_base()
    assert len(first) == usb.N_ROWS >= 2 * usb.ROWS_PER_DAY
    assert first == second
    assert all(list(row) == list(usb.COLUMNS) for row in first)

    tolerance = 0.5 * 10 ** -usb.DECIMALS + 1e-9
    for column in usb.COLUMNS:
        values = [row[column] for row in first]
        assert _longest_run(values) <= 3, (column, _longest_run(values))
        measured = statistics.pstdev(values[: usb.ROWS_PER_DAY])
        assert round(measured, 3) == usb.BASE_24H_STD[column], (column, measured)
    assert all(0.0 < row["humidity"] < 100.0 for row in first)
    for row in first:
        computed = calculate_humidity_deficit(row["temperature"], row["humidity"])
        assert abs(row["measured_hd"] - computed) <= tolerance, row

    clean = responses["clean_day"]
    assert clean.statistical_summary.baseline_columns, "rolling z scored no column"
    assert set(usb.COLUMNS) <= set(clean.statistical_summary.baseline_columns)
    assert clean.high_anomalies == [], [(h.detector, h.column) for h in clean.high_anomalies]
    assert clean.episodes == [], [(e.detector, e.channel) for e in clean.episodes]


def test_cases_leave_the_base_only_where_named(cases_by_id: dict[str, usb.UploadCase]) -> None:
    """Only the named columns move; measured_hd by rule (e); values inside the limits."""
    from src.config import PLAUSIBILITY_LIMITS
    from src.models.psychrometric_validator import calculate_humidity_deficit

    base = usb.build_base()
    t_lo, t_hi = PLAUSIBILITY_LIMITS["temperature"]
    tolerance = 0.5 * 10 ** -usb.DECIMALS + 1e-9
    assert list(cases_by_id) == list(usb.CASE_IDS)
    for case_id, case in cases_by_id.items():
        assert len(case.rows) == len(base), case_id
        if case.event_rows:
            assert min(case.event_rows) >= usb.ROWS_PER_DAY, case_id
            lo, hi = case.window
            assert lo <= min(case.event_rows) and max(case.event_rows) <= hi, case_id
        moved = {
            c for c in usb.FORMULA_COLUMNS
            if any(row[c] != b[c] for row, b in zip(case.rows, base))
        }
        assert moved == set(case.changed_columns), (case_id, moved)
        for row in case.rows:
            assert 0.0 < row["humidity"] < 100.0, case_id
            for column in ("temperature", "measured_plant_temp"):
                assert t_lo < row[column] < t_hi, (case_id, column, row[column])
            if case_id == "hd_mismatch_pair":
                continue
            computed = calculate_humidity_deficit(row["temperature"], row["humidity"])
            assert abs(row["measured_hd"] - computed) <= tolerance, (case_id, row)
    mismatch_hd = [row["measured_hd"] for row in cases_by_id["hd_mismatch_pair"].rows]
    assert mismatch_hd == [row["measured_hd"] for row in base]


def test_pair_cases_share_their_air_series(cases_by_id: dict[str, usb.UploadCase]) -> None:
    """Same temperature and humidity, value for value; only measured_hd differs, at every event row."""
    from src.models.psychrometric_validator import validate_row

    mismatch, agree = cases_by_id["hd_mismatch_pair"], cases_by_id["hd_agree_pair"]
    assert mismatch.event_rows == agree.event_rows and len(agree.event_rows) >= 3
    for column in ("temperature", "humidity"):
        assert [r[column] for r in mismatch.rows] == [r[column] for r in agree.rows], column
    for i in agree.event_rows:
        m, a = mismatch.rows[i], agree.rows[i]
        assert m["measured_hd"] != a["measured_hd"], i
        assert validate_row(a["temperature"], a["humidity"], a["measured_hd"]) == "OK", (i, a)
        assert validate_row(m["temperature"], m["humidity"], m["measured_hd"]) == "FAILED_PSYCHROMETRIC_LIMIT", (i, m)


# --------------------------------------------------------------------------
# The before/after table tool
# --------------------------------------------------------------------------


def _entry(expect: str, alert: bool, *, extra: str | None = None) -> dict[str, Any]:
    alerts = [["statistical", "humidity", "rolling_z_score"]] if alert else []
    if extra:
        alerts.append(["noise", extra, "variance_ratio"])
    return {
        "situation": f"s-{expect}",
        "expect": expect,
        "channels": ["humidity"],
        "record": {
            "alerts": alerts,
            "episodes": {"statistical|humidity": 1} if alert else {},
            "stat_columns": ["humidity"] if alert else [],
            "is_alert": alert,
        },
    }


def test_before_after_gives_every_verdict_word(capsys: pytest.CaptureFixture[str]) -> None:
    before = {
        "a_same": _entry("alarm", True),
        "b_changed": _entry("quiet", True),
        "c_gained": _entry("quiet", False),
        "d_quieted": _entry("quiet", True),
        "e_lost": _entry("alarm", True),
        "f_open": _entry("undecided", True),
    }
    after = {
        "a_same": _entry("alarm", True),
        "b_changed": _entry("quiet", True, extra="temperature"),
        "c_gained": _entry("quiet", True),
        "d_quieted": _entry("quiet", False),
        "e_lost": _entry("alarm", False),
        "f_open": _entry("undecided", False),
    }
    rows, status = before_after.compare(before, after)
    assert status == before_after.STATUS_LOST == 3
    assert {r.case: r.verdict for r in rows} == {
        "a_same": "same", "b_changed": "changed", "c_gained": "gained",
        "d_quieted": "quieted", "e_lost": "LOST", "f_open": "open",
    }
    lines = before_after.render(rows).splitlines()
    assert lines[-2:] == ["open: 1", "lost: 1"]
    assert len(lines) == 2 + len(rows) + 2

    # No LOST row: exit 0 even with open and quieted rows.
    no_loss = {k: v for k, v in after.items() if k != "e_lost"}
    rows, status = before_after.compare({k: before[k] for k in no_loss}, no_loss)
    assert status == 0 and "LOST" not in {r.verdict for r in rows}
    assert before_after.render(rows).splitlines()[-2:] == ["open: 1", "lost: 0"]


def test_before_after_refuses_other_cases_or_labels(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = {"c": _entry("alarm", True)}
    # Refusal 1: the case ids differ.
    for after in ({"other": _entry("alarm", True)}, {"c": _entry("alarm", True), "x": _entry("quiet", False)}, {}):
        assert before_after.compare(base, after) == ([], 2), after
    # Refusal 2: a label differs (situation, expect or channels), or is malformed.
    for field, value in (("situation", "other"), ("expect", "quiet"), ("channels", ["temperature"])):
        changed = {"c": {**_entry("alarm", True), field: value}}
        assert before_after.compare(base, changed) == ([], 2), field
        problems = before_after.label_problems(base, changed)
        assert problems and f"case c: {field} changed" in problems[0], problems
    for broken in ({"c": {**_entry("alarm", True), "record": None}}, ):
        assert before_after.compare(broken, broken) == ([], 2)
    odd = {"c": {**_entry("alarm", True), "expect": "maybe"}}
    assert before_after.compare(odd, odd) == ([], 2)
    assert before_after.compare(base, base)[1] == 0

    # By the command-line entry: exit 2 with a message that names the case.
    before_path, after_path = tmp_path / "before.json", tmp_path / "after.json"
    before_path.write_text(json.dumps(base), encoding="utf-8")
    after_path.write_text(json.dumps({"c": {**_entry("alarm", True), "expect": "quiet"}}), encoding="utf-8")
    assert before_after.main([str(before_path), str(after_path)]) == 2
    assert "refused: case c: expect changed" in capsys.readouterr().out
    assert before_after.main([str(before_path)]) == 2
    after_path.write_text(json.dumps({"c": _entry("alarm", False)}), encoding="utf-8")
    assert before_after.main([str(before_path), str(after_path)]) == 3
    assert capsys.readouterr().out.splitlines()[-1] == "lost: 1"


def test_before_after_of_the_committed_snapshot_with_itself_is_all_same(
    capsys: pytest.CaptureFixture[str],
) -> None:
    document = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert sorted(document) == sorted(usb.CASE_IDS)
    rows, status = before_after.compare(document, document)
    assert status == 0
    assert [r.case for r in rows] == sorted(usb.CASE_IDS)
    assert all(r.verdict == "same" for r in rows)
    text = before_after.render(rows)
    assert text.splitlines()[-2:] == ["open: 0", "lost: 0"]
    assert before_after.main([str(SNAPSHOT), str(SNAPSHOT)]) == 0
    assert capsys.readouterr().out == text + "\n"

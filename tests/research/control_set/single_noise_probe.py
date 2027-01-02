"""Probe of rule SR1 (leave out the ``noise`` episodes made of one reading), two arms in one process, counts only
(ADR-101 section 11.17; T-N1-1).

One process, two uploads one after the other (real, generated), no child, no switch. Each upload runs
``episodes.run_upload`` / ``episodes.run_upload_frame`` with ``calibration=True`` and a probe callable
(:func:`make_probe`) read in the upload's own scratch session. The two arms are two views of the same stored
episodes:

- ``today``: the stored episodes of each upload, untouched;
- ``without_single``: the same list without the LEFT-OUT episodes of rule SR1.

Each arm is scored as ``run.run_arm`` scores in its steps (e) and (f): the real cases on the real upload's
episodes and the generated cases on the generated upload's, with ``run._case_errors`` and ``run._merge``.
No file under ``src/`` changes, no production flag is touched, and nothing of rule SR1 is a parameter of this
module: no function, command-line option or environment variable varies it.

Rule SR1, as fixed by ADR-101 section 11.17.3:

- NOISE episode: a normalised episode whose ``table`` is ``anomaly_episodes`` (:data:`TABLE_ANOMALY`, the value of
  ``episodes.TABLE_ANOMALY``, spelled out so that importing this module imports nothing under ``src``) and whose
  ``sources`` hold :data:`SOURCE` (:func:`is_noise`);
- SINGLE: a noise episode whose ``ongoing`` is not true and whose start and end are the same instant, compared
  through ``stuck_probe._utc`` (:func:`is_single`);
- LEFT OUT: a single noise episode whose ``sources`` are exactly ``[SOURCE]`` (:func:`is_left_out`); a single noise
  episode with another source is MIXED and stays; every other episode stays;
- READINGS of a stored noise row: the finite samples of its first channel (``noise_probe.finite_series`` of the
  ``load_channel_frame`` frame of the whole file) with ``start <= t <= end``; an ongoing row ends at the file's
  last timestamp; None without the column (:func:`reading_count`, :func:`reading_band`);
- LABELS (real upload only): ``noise_probe.make_probe(rule=False, labels=True)``; the word of a noise episode is
  ``noise_probe.row_word``; TRUE LOST = the left-out episodes of the real upload whose word is ``under_true``;
- WEEKS: from ``episodes.week_origin(file start)``; a stored row MEETS a week as ``site_detection_data`` says
  (onset before the week's end, and ongoing, or no end, or an end at or after the week's start:
  :func:`meets_week`, written out here); per week a raw left-out row meets, the other ``anomaly_episodes``
  rows, the alert-mode ``site_detector_episodes`` rows and the ``calibration_screen_spans`` rows that meet it;
  FREED AT MOST = the weeks where all three are 0 (:func:`weeks_of`).

The verdict is one word, the first that applies (:data:`VERDICTS`): ``not_run``, ``no_single``,
``not_comparable``, ``true_lost``, ``lost_case``, ``noise_missed``, ``no_gain``, ``weeks_move``, ``go``.

The raw value (episodes, rows and labelled rows, with timestamps) is written only to
``<out-dir>/single_noise_probe_work/raw.json`` outside the repository; only the counts-only report is written
and printed (checked by :func:`check_counts_only` before it is written).

Command line::

    # PASS1_TENANT_CSV names the tenant file
    python -m tests.research.control_set.single_noise_probe --out-dir <dir outside the repository> [--cases <path>]

Import rule: importing this module imports nothing under ``src``. At the top it imports only ``noise_probe``,
``run``, ``schema``, ``score``, ``leave_one_out`` and ``stuck_probe`` of this package (they import nothing under
``src``). Product imports are inside functions and limited to ``src.api.services.site_detection_data``
(``load_channel_frame``) and ``src.db.models`` (``AnomalyEpisodeRecord``, ``SiteDetectorEpisode``,
``CalibrationScreenSpan``); plus ``episodes`` and ``generated`` of this package and
``tests.research.injection.corpus`` (which import the product), all imported inside functions too.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

from tests.research.control_set import leave_one_out, noise_probe, run, schema, score, stuck_probe

MODULE = "tests.research.control_set.single_noise_probe"

RULE = "SR1"
SOURCE = "noise"
NOISE_TYPE = "noise"
TARGET_ID = "R13"
ALERT_MODE = "alert"
LABELLED: tuple[str, ...] = ("stuck_tolerant", "pair_air_canopy")
LABEL_WORDS: tuple[str, ...] = ("true", "false", "unclear")
READING_BANDS: tuple[str, ...] = ("readings_0", "readings_1", "readings_2", "readings_3_plus", "unknown")
REPORT_FILE = "control_set_single_noise_probe.json"
WORK_DIR_NAME = "single_noise_probe_work"
RAW_FILE = "raw.json"

ARM_TODAY = "today"
ARM_WITHOUT = "without_single"
ARMS: tuple[str, ...] = (ARM_TODAY, ARM_WITHOUT)

NOT_RUN = "not_run"
NO_SINGLE = "no_single"
NOT_COMPARABLE = "not_comparable"
TRUE_LOST = "true_lost"
LOST_CASE = "lost_case"
NOISE_MISSED = "noise_missed"
NO_GAIN = "no_gain"
WEEKS_MOVE = "weeks_move"
GO = "go"
VERDICTS: tuple[str, ...] = (NOT_RUN, NO_SINGLE, NOT_COMPARABLE, TRUE_LOST, LOST_CASE, NOISE_MISSED, NO_GAIN,
                             WEEKS_MOVE, GO)

# Same value as ``episodes.TABLE_ANOMALY`` (a test pins the equality); spelled out so that importing this module
# imports nothing under ``src``.
TABLE_ANOMALY = "anomaly_episodes"
REAL, GENERATED = run.REAL, run.GENERATED
UPLOADS: tuple[str, ...] = (REAL, GENERATED)

WEEK = dt.timedelta(days=7)
_TICK = dt.timedelta(microseconds=1)

Probe = Callable[[Any, dict[str, Any]], Awaitable[Any]]


# ---------------------------------------------------------------------------
# rule SR1 (pure; imports nothing under src)
# ---------------------------------------------------------------------------


def _utc(value: Any) -> dt.datetime | None:
    return stuck_probe._utc(value)


def _iso(value: Any) -> str | None:
    t = _utc(value)
    return None if t is None else t.isoformat()


def _same_instant(start: Any, end: Any) -> bool:
    a, b = _utc(start), _utc(end)
    return a is not None and b is not None and a == b


def is_noise(episode: Mapping[str, Any]) -> bool:
    """A normalised episode of the table ``anomaly_episodes`` whose sources hold :data:`SOURCE`."""
    return episode.get("table") == TABLE_ANOMALY and SOURCE in (episode.get("sources") or [])


def is_single(episode: Mapping[str, Any]) -> bool:
    """A noise episode that is not ongoing and whose start and end are the same instant (compared as instants)."""
    return (is_noise(episode) and episode.get("ongoing") is not True
            and _same_instant(episode.get("start"), episode.get("end")))


def is_left_out(episode: Mapping[str, Any]) -> bool:
    """A single noise episode whose sources are exactly ``[SOURCE]``."""
    return is_single(episode) and list(episode.get("sources") or []) == [SOURCE]


def split_episodes(episodes: Sequence[Mapping[str, Any]]) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]]]:
    """``(kept, left_out)``, in the input order; the input is not changed."""
    kept: list[Mapping[str, Any]] = []
    left: list[Mapping[str, Any]] = []
    for e in episodes:
        (left if is_left_out(e) else kept).append(e)
    return kept, left


def reading_count(series: pd.Series, start: Any, end: Any) -> int:
    """The finite samples of ``series`` with ``start <= t <= end`` (both ends counted)."""
    s = noise_probe.clean_series(series)
    lo, hi = pd.Timestamp(_utc(start)), pd.Timestamp(_utc(end))
    return int(((s.index >= lo) & (s.index <= hi)).sum())


def reading_band(count: int | None) -> str:
    """readings_0, readings_1, readings_2 or readings_3_plus for 0, 1, 2, 3 or more; unknown for None."""
    if count is None:
        return READING_BANDS[4]
    n = int(count)
    if n <= 0:
        return READING_BANDS[0]
    if n == 1:
        return READING_BANDS[1]
    if n == 2:
        return READING_BANDS[2]
    return READING_BANDS[3]


def is_raw_noise(row: Mapping[str, Any]) -> bool:
    """A stored anomaly_episodes row that is not linked and whose sources hold :data:`SOURCE` (a raw row that
    becomes a noise episode)."""
    return not row.get("linked") and SOURCE in (row.get("sources") or [])


def raw_left_out(row: Mapping[str, Any]) -> bool:
    """A stored anomaly_episodes row no site row links, whose sources (``split_detector_label`` of its detector)
    are exactly ``[SOURCE]``, not ongoing, whose onset and end are the same instant."""
    return (not row.get("linked") and list(row.get("sources") or []) == [SOURCE]
            and row.get("ongoing") is not True and _same_instant(row.get("start"), row.get("end")))


def meets_week(row: Mapping[str, Any], week_start: Any) -> bool:
    """The stored row meets ``[week_start, week_start + 7 days)``: its onset is before the week's end, and it is
    ongoing, or has no end, or its end is at or after the week's start (the rule of ``site_detection_data``)."""
    ws = _utc(week_start)
    onset = _utc(row.get("start"))
    if ws is None or onset is None or onset >= ws + WEEK:
        return False
    if row.get("ongoing") or row.get("end") is None:
        return True
    return _utc(row["end"]) >= ws


def weeks_of(anomaly_rows: Sequence[Mapping[str, Any]], alert_rows: Sequence[Mapping[str, Any]],
             screen_rows: Sequence[Mapping[str, Any]], file_start: Any) -> list[dict[str, int]]:
    """Per week a raw left-out row meets (week order): ``{week, single, other_anomaly, alert_site, screen}``.

    ``single``: the raw left-out rows that meet it; ``other_anomaly``: every other anomaly row that meets it
    (linked rows and rows of any detector included); ``alert_site``: the alert-mode site rows that meet it;
    ``screen``: the screen spans that meet it. Empty without a file start.
    """
    from tests.research.control_set import episodes

    origin = episodes.week_origin(file_start)
    if origin is None:
        return []
    left = [r for r in anomaly_rows if raw_left_out(r)]
    other = [r for r in anomaly_rows if not raw_left_out(r)]
    weeks: set[int] = set()
    for r in left:
        first = episodes.week_index(origin, r["start"])
        last = episodes.week_index(origin, r["end"])
        weeks.update(k for k in range(first, last + 1) if meets_week(r, origin + WEEK * k))
    out: list[dict[str, int]] = []
    for k in sorted(weeks):
        ws = origin + WEEK * k
        out.append({
            "week": int(k),
            "single": sum(1 for r in left if meets_week(r, ws)),
            "other_anomaly": sum(1 for r in other if meets_week(r, ws)),
            "alert_site": sum(1 for r in alert_rows if meets_week(r, ws)),
            "screen": sum(1 for r in screen_rows if meets_week(r, ws)),
        })
    return out


def freed_weeks(entries: Sequence[Mapping[str, Any]]) -> list[int]:
    """The week numbers of the entries whose other_anomaly, alert_site and screen are all 0."""
    return [int(e["week"]) for e in entries
            if e["other_anomaly"] == 0 and e["alert_site"] == 0 and e["screen"] == 0]


def freed_newer_than_oldest_used(entries: Sequence[Mapping[str, Any]],
                                 calibration: Sequence[Mapping[str, Any]] | None) -> int | None:
    """The freed weeks whose number is above the smallest week of the calibration entries; None without one."""
    used = [int(w) for c in calibration or [] for w in (c.get("weeks") or [])]
    if not used:
        return None
    oldest = min(used)
    return sum(1 for w in freed_weeks(entries) if w > oldest)


# ---------------------------------------------------------------------------
# the probe callable (runs inside the upload's reading session)
# ---------------------------------------------------------------------------


def make_probe(*, labels: bool) -> Probe:
    """An async ``(db, meta) -> raw`` for ``episodes.run_upload(..., calibration=True, probe=...)``.

    The raw value: ``file_start``, ``file_end``; ``anomaly_rows`` (every anomaly_episodes row of the scratch
    scope as ``{channels, sources, start, end, ongoing, linked, readings}``; ``readings`` is counted for the rows
    of :func:`is_raw_noise`, else None); ``alert_rows`` and ``screen_rows`` (``{start, end, ongoing}``); with
    ``labels`` the ``labelled`` rows and ``labels_complete`` of ``noise_probe.make_probe(rule=False,
    labels=True)``, else both None.
    """
    want_labels = bool(labels)

    async def probe(db: Any, meta: dict[str, Any]) -> dict[str, Any]:
        return await _probe(db, meta, labels=want_labels)

    return probe


def count_readings(rows: Sequence[Mapping[str, Any]], frame: pd.DataFrame | None, file_end: Any) -> list[int | None]:
    """Per row (in order) the readings of its first channel in ``frame``; None without the column (or without a
    frame). An ongoing row, or one without an end, ends at ``file_end``."""
    out: list[int | None] = []
    for r in rows:
        channels = list(r.get("channels") or [])
        if frame is None or not channels or channels[0] not in frame.columns:
            out.append(None)
            continue
        ongoing = bool(r.get("ongoing")) or r.get("end") is None
        end = file_end if ongoing else r["end"]
        if _utc(end) is None:
            out.append(None)
            continue
        out.append(reading_count(noise_probe.finite_series(frame, channels[0]), r["start"], end))
    return out


async def _probe(db: Any, meta: Mapping[str, Any], *, labels: bool) -> dict[str, Any]:
    import asyncio

    from sqlalchemy import select

    from src.api.services.site_detection_data import load_channel_frame
    from src.db.models import AnomalyEpisodeRecord, CalibrationScreenSpan, SiteDetectorEpisode
    from tests.research.control_set import episodes

    tenant, gh = episodes.TENANT_ID, episodes.GREENHOUSE_ID
    file_start, file_end = _utc(meta.get("file_start")), _utc(meta.get("file_end"))

    site = (await db.execute(select(SiteDetectorEpisode).where(
        SiteDetectorEpisode.tenant_id == tenant, SiteDetectorEpisode.greenhouse_id == gh,
    ))).scalars().all()
    anomaly = (await db.execute(select(AnomalyEpisodeRecord).where(
        AnomalyEpisodeRecord.tenant_id == tenant, AnomalyEpisodeRecord.greenhouse_id == gh,
    ))).scalars().all()
    screen = (await db.execute(select(CalibrationScreenSpan).where(
        CalibrationScreenSpan.tenant_id == tenant, CalibrationScreenSpan.greenhouse_id == gh,
    ))).scalars().all()

    linked = {r.anomaly_episode_id for r in site if r.anomaly_episode_id}
    anomaly_rows: list[dict[str, Any]] = []
    for r in anomaly:
        channels = [str(c) for c in r.channels] if r.channels else ([str(r.channel)] if r.channel else [])
        anomaly_rows.append({
            "channels": channels, "sources": episodes.split_detector_label(r.detector),
            "start": _iso(r.onset_ts), "end": _iso(r.end_ts), "ongoing": bool(r.is_ongoing),
            "linked": r.id in linked, "readings": None,
        })
    alert_rows = [{"start": _iso(r.onset_ts), "end": _iso(r.end_ts), "ongoing": bool(r.is_ongoing)}
                  for r in site if r.mode == ALERT_MODE]
    screen_rows = [{"start": _iso(r.onset_ts), "end": _iso(r.end_ts), "ongoing": False} for r in screen]

    counted = [r for r in anomaly_rows if is_raw_noise(r)]
    keys = list(dict.fromkeys(r["channels"][0] for r in counted if r["channels"]))
    frame = None
    if counted and keys and file_start is not None and file_end is not None:
        frame = await load_channel_frame(db, tenant_id=tenant, greenhouse_id=gh, since=file_start,
                                         until=file_end + _TICK, channel_keys=keys)
    readings = await asyncio.to_thread(count_readings, counted, frame, file_end)
    for r, n in zip(counted, readings, strict=True):
        r["readings"] = n

    out: dict[str, Any] = {"file_start": _iso(file_start), "file_end": _iso(file_end),
                           "anomaly_rows": anomaly_rows, "alert_rows": alert_rows, "screen_rows": screen_rows,
                           "labelled": None, "labels_complete": None}
    if labels:
        lab = await noise_probe.make_probe(rule=False, labels=True)(db, dict(meta))
        out["labelled"], out["labels_complete"] = lab["labelled"], lab["labels_complete"]
    return out


# ---------------------------------------------------------------------------
# the run (one process, two uploads one after the other)
# ---------------------------------------------------------------------------


def measure(tenant_csv: str | Path, cases_path: str | Path) -> dict[str, Any]:
    """Both uploads with the probe; the raw value (HOLDS TIMESTAMPS; for the work directory only).

    ``{errors, real: {episodes, meta, probe}, generated: {episodes, meta, probe}}``; ``errors`` are
    ``run._case_errors`` of the cases on the tenant file's channels and the injection report.
    """
    tenant = Path(tenant_csv)
    cases_path = Path(cases_path)
    types_path = cases_path.with_name("types.json")

    # (a) cases and types, validated
    schema.load_types(types_path)
    doc = schema.load_cases(cases_path, types_path)
    cases = list(doc["cases"])

    # Imported here: they import src.
    from tests.research.control_set import episodes, generated
    from tests.research.injection import corpus

    frame = corpus.read_raw_csv(tenant)
    channel_keys = set(corpus.channel_columns(frame))

    # (b) the real upload, with the labels
    real = episodes.run_upload(tenant, calibration=True, probe=make_probe(labels=True))

    # (c) the generated upload, after the real one
    injected, injection = generated.build_generated(frame, cases, seed=doc["generated_seed"])
    del frame
    gen = episodes.run_upload_frame(injected, calibration=True, probe=make_probe(labels=False))
    del injected

    return {
        "errors": run._case_errors(cases, channel_keys, injection),
        REAL: {"episodes": real["episodes"], "meta": real["meta"], "probe": real.get("probe")},
        GENERATED: {"episodes": gen["episodes"], "meta": gen["meta"], "probe": gen.get("probe")},
    }


# ---------------------------------------------------------------------------
# the report (pure; counts only)
# ---------------------------------------------------------------------------


def score_arms(doc: Mapping[str, Any], types: Mapping[str, Any], cases_sha: str,
               raw: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Both arms scored as ``run.run_arm`` steps (e) and (f): each kind on its own upload, one merged result."""
    cases = list(doc["cases"])
    errors = dict(raw.get("errors") or {})
    real_cases = [c for c in cases if c["kind"] == REAL]
    gen_cases = [c for c in cases if c["kind"] == GENERATED]
    out: dict[str, dict[str, Any]] = {}
    for arm in ARMS:
        eps = {}
        for kind in UPLOADS:
            stored = list(raw[kind]["episodes"])
            eps[kind] = stored if arm == ARM_TODAY else split_episodes(stored)[0]
        parts = [
            score.score_cases(real_cases, eps[REAL], types, file_start=raw[REAL]["meta"]["file_start"],
                              file_end=raw[REAL]["meta"]["file_end"], errors=errors),
            score.score_cases(gen_cases, eps[GENERATED], types, file_start=raw[GENERATED]["meta"]["file_start"],
                              file_end=raw[GENERATED]["meta"]["file_end"], errors=errors),
        ]
        out[arm] = {"set_version": doc["set_version"], "cases_sha256": cases_sha,
                    **run._merge([c["id"] for c in cases], parts)}
    return out


def _ran(raw: Mapping[str, Any] | None) -> bool:
    if not raw:
        return False
    for kind in UPLOADS:
        up = raw.get(kind)
        if not up or up.get("episodes") is None or up.get("meta") is None or up.get("probe") is None:
            return False
    return True


def noise_counts(episodes: Sequence[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The ``noise`` entry of one upload: episode counts, raw row counts and the reading bands over raw_rows."""
    noise = [e for e in episodes if is_noise(e)]
    single = [e for e in noise if is_single(e)]
    left = [e for e in single if is_left_out(e)]
    raw_rows = [r for r in rows if is_raw_noise(r)]
    raw_left = [r for r in rows if raw_left_out(r)]
    bands = [reading_band(r.get("readings")) for r in raw_rows]
    return {
        "episodes": len(noise), "single": len(single), "left_out": len(left), "mixed": len(single) - len(left),
        "ongoing": sum(1 for e in noise if e.get("ongoing") is True),
        "raw_rows": len(raw_rows), "raw_left_out": len(raw_left),
        "lengths": {b: bands.count(b) for b in READING_BANDS},
        "left_out_not_one_reading": sum(1 for r in raw_left if reading_band(r.get("readings")) != READING_BANDS[1]),
    }


def _empty_noise() -> dict[str, Any]:
    return {"episodes": None, "single": None, "left_out": None, "mixed": None, "ongoing": None, "raw_rows": None,
            "raw_left_out": None, "lengths": None, "left_out_not_one_reading": None}


def label_counts(labelled: Sequence[Mapping[str, Any]] | None, complete: Any) -> dict[str, Any]:
    """``{complete, <kind>: {word: count}, single: {<kind>: {word: count}}}``; the counts None without rows."""
    out: dict[str, Any] = {"complete": complete is True}
    if labelled is None:
        out.update({did: None for did in LABELLED}, single=None)
        return out
    for did in LABELLED:
        out[did] = {w: sum(1 for r in labelled if r.get("detector_id") == did and r.get("label") == w)
                    for w in LABEL_WORDS}
    out["single"] = {
        did: {w: sum(1 for r in labelled if r.get("detector_id") == did and r.get("label") == w
                     and _same_instant(r.get("start"), r.get("end")))
              for w in LABEL_WORDS}
        for did in LABELLED
    }
    return out


def word_counts(episodes: Sequence[Mapping[str, Any]], labelled: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Per word of ``noise_probe.ROW_WORDS`` the episodes ``noise_probe.row_word`` gives it."""
    words = [noise_probe.row_word(e, labelled) for e in episodes]
    return {w: words.count(w) for w in noise_probe.ROW_WORDS}


def true_lost_of(left_out: Sequence[Mapping[str, Any]], labelled: Sequence[Mapping[str, Any]]) -> int:
    """The left-out episodes whose word is ``under_true``."""
    return sum(1 for e in left_out if noise_probe.row_word(e, labelled) == noise_probe.UNDER_TRUE)


def _noise_of(entry: Mapping[str, Any] | None) -> int | None:
    return None if entry is None else int((entry.get("matched_by_source") or {}).get(SOURCE, 0))


def noise_missed_of(cases: Sequence[Mapping[str, Any]], today: Mapping[str, Any],
                    arm: Mapping[str, Any]) -> list[str]:
    """The generated cases of type :data:`NOISE_TYPE` that a noise episode matches in arm today and none in the
    arm (whatever their result)."""
    by_today = {c["id"]: c for c in today["cases"]}
    by_arm = {c["id"]: c for c in arm["cases"]}
    out = []
    for case in cases:
        if case.get("kind") != GENERATED or case.get("type") != NOISE_TYPE:
            continue
        nt, na = _noise_of(by_today.get(case["id"])), _noise_of(by_arm.get(case["id"]))
        if (nt or 0) > 0 and not (na or 0) > 0:
            out.append(str(case["id"]))
    return sorted(out)


def case_entries(cases: Sequence[Mapping[str, Any]], types: Mapping[str, Any], today: Mapping[str, Any],
                 arm: Mapping[str, Any], episodes_of: Mapping[str, Sequence[Mapping[str, Any]]]) -> list[dict[str, Any]]:
    """One entry per case that a noise episode matches in either arm, per case whose result differs, and
    :data:`TARGET_ID`; in the order of ``cases``. ``episodes_of`` are the stored episodes per upload kind."""
    by_today = {c["id"]: c for c in today["cases"]}
    by_arm = {c["id"]: c for c in arm["cases"]}
    out = []
    for case in cases:
        cid = str(case["id"])
        t, a = by_today.get(cid), by_arm.get(cid)
        if t is None or a is None:
            continue
        holds = SOURCE in (t.get("matched_by_source") or {}) or SOURCE in (a.get("matched_by_source") or {})
        if not holds and t["result"] == a["result"] and cid != TARGET_ID:
            continue
        expected = str(case["expected"]["episodes"])
        if score.ERROR in (t["result"], a["result"]):
            left, only = None, None
        else:
            left = sum(1 for e in episodes_of.get(str(case["kind"])) or []
                       if score.matches(case, e, types) and is_left_out(e))
            only = (t["result"] == score.PASS and expected != "0" and int(t["matched"]) > 0
                    and int(t["matched"]) == left)
        out.append({
            "id": cid, "kind": str(case["kind"]), "type": str(case["type"]), "expected": expected,
            "result_today": str(t["result"]), "result_arm": str(a["result"]),
            "reason_today": None if t["reason"] is None else str(t["reason"]),
            "reason_arm": None if a["reason"] is None else str(a["reason"]),
            "matched_today": int(t["matched"]), "matched_arm": int(a["matched"]),
            "noise_today": _noise_of(t), "noise_arm": _noise_of(a),
            "left_out": left,
            "by_source_arm": {str(k): int(v) for k, v in (a.get("matched_by_source") or {}).items()},
            "only_on_left_out": only,
        })
    return out


def week_entry(probe: Mapping[str, Any] | None, meta: Mapping[str, Any] | None) -> dict[str, Any]:
    """The ``weeks`` entry of one upload: with_single, freed_at_most, freed_newer_than_oldest_used, list."""
    if probe is None or meta is None:
        return {"with_single": None, "freed_at_most": None, "freed_newer_than_oldest_used": None, "list": None}
    entries = weeks_of(probe.get("anomaly_rows") or [], probe.get("alert_rows") or [],
                       probe.get("screen_rows") or [], meta.get("file_start"))
    return {"with_single": len(entries), "freed_at_most": len(freed_weeks(entries)),
            "freed_newer_than_oldest_used": freed_newer_than_oldest_used(entries, meta.get("calibration")),
            "list": entries}


def verdict_of(*, ran: bool, noise: Mapping[str, Mapping[str, Any]], labels_complete: Any, true_lost: int | None,
               cases_lost: Sequence[str] | None, noise_missed: Sequence[str] | None,
               cases_gained: Sequence[str] | None, weeks: Mapping[str, Mapping[str, Any]]) -> str:
    """The first that applies, in the order of :data:`VERDICTS`."""
    if not ran:
        return NOT_RUN
    if sum(int(noise[k]["left_out"] or 0) for k in UPLOADS) == 0:
        return NO_SINGLE
    if labels_complete is not True or any(
            noise[k]["raw_rows"] != noise[k]["episodes"] or noise[k]["raw_left_out"] != noise[k]["left_out"]
            for k in UPLOADS):
        return NOT_COMPARABLE
    if int(true_lost or 0) > 0:
        return TRUE_LOST
    if cases_lost:
        return LOST_CASE
    if noise_missed:
        return NOISE_MISSED
    if not cases_gained:
        return NO_GAIN
    if any(int(weeks[k]["freed_at_most"] or 0) > 0 for k in UPLOADS):
        return WEEKS_MOVE
    return GO


def build_report(cases_path: str | Path, raw: Mapping[str, Any] | None) -> dict[str, Any]:
    """The counts-only report of :func:`measure`'s raw value; checked by :func:`check_counts_only` before it is
    returned. A value that does not exist is None, not 0."""
    cases_path = Path(cases_path)
    types_path = cases_path.with_name("types.json")
    types = schema.load_types(types_path)
    doc = schema.load_cases(cases_path, types_path)
    cases = list(doc["cases"])
    cases_sha = schema.file_sha256(cases_path)
    ran = _ran(raw)

    noise: dict[str, Any] = {k: _empty_noise() for k in UPLOADS}
    weeks: dict[str, Any] = {k: week_entry(None, None) for k in UPLOADS}
    labels = label_counts(None, None)
    noise_words: dict[str, Any] = {"all": None, "left_out": None}
    true_lost: int | None = None
    scores: dict[str, Any] = {arm: {"passed": None, "cases": None} for arm in ARMS}
    gained: list[str] | None = None
    lost: list[str] | None = None
    missed: list[str] | None = None
    entries: list[dict[str, Any]] = []

    if ran:
        assert raw is not None
        for kind in UPLOADS:
            up = raw[kind]
            noise[kind] = noise_counts(up["episodes"], up["probe"].get("anomaly_rows") or [])
            weeks[kind] = week_entry(up["probe"], up["meta"])
        real_probe = raw[REAL]["probe"]
        labelled = real_probe.get("labelled")
        labels = label_counts(labelled, real_probe.get("labels_complete"))
        real_noise = [e for e in raw[REAL]["episodes"] if is_noise(e)]
        real_left = split_episodes(raw[REAL]["episodes"])[1]
        if labelled is not None:
            noise_words = {"all": word_counts(real_noise, labelled), "left_out": word_counts(real_left, labelled)}
            true_lost = true_lost_of(real_left, labelled)
        arms = score_arms(doc, types, cases_sha, raw)
        today, arm = arms[ARM_TODAY], arms[ARM_WITHOUT]
        scores = {name: {"passed": int(arms[name]["total"]["passed"]), "cases": int(arms[name]["total"]["cases"])}
                  for name in ARMS}
        compared = leave_one_out.compare(today, arm)
        gained, lost = sorted(compared["gained"]), sorted(compared["lost"])
        missed = noise_missed_of(cases, today, arm)
        entries = case_entries(cases, types, today, arm, {k: raw[k]["episodes"] for k in UPLOADS})

    report: dict[str, Any] = {
        "rule": RULE,
        "set_version": doc["set_version"],
        "cases_sha256": cases_sha,
        "commit": run._git("rev-parse", "HEAD"),
        "verdict": None,
        "target": TARGET_ID,
        "target_gained": None if gained is None else TARGET_ID in gained,
        "scores": scores,
        "cases_gained": gained,
        "cases_lost": lost,
        "noise": noise,
        "labels": labels,
        "noise_words": noise_words,
        "true_lost": true_lost,
        "noise_missed": missed,
        "cases": entries,
        "weeks": weeks,
    }
    report["verdict"] = verdict_of(ran=ran, noise=noise, labels_complete=labels["complete"], true_lost=true_lost,
                                   cases_lost=lost, noise_missed=missed, cases_gained=gained, weeks=weeks)
    check_counts_only(report)
    return report


def check_counts_only(report: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` when the report holds a float or a timestamp text (``stuck_probe.check_counts_only``)."""
    stuck_probe.check_counts_only(report)


# ---------------------------------------------------------------------------
# printed lines
# ---------------------------------------------------------------------------


def _ids(ids: Sequence[str] | None) -> str:
    if ids is None:
        return "None"
    return ",".join(ids) if ids else "-"


def _pairs(d: Mapping[str, Any] | None) -> str:
    if d is None:
        return "None"
    return ",".join(f"{k}:{v}" for k, v in d.items()) or "-"


def render_text(report: Mapping[str, Any]) -> list[str]:
    """The first line with the verdict; one ``noise`` line per upload, one ``labels`` line, one ``case`` line per
    case entry and one ``week`` line per week entry."""
    s = report["scores"]
    w = report["weeks"]
    lines = [
        f"single noise probe: verdict={report['verdict']} rule={report['rule']} target={report['target']} "
        f"today={s[ARM_TODAY]['passed']}/{s[ARM_TODAY]['cases']} "
        f"without_single={s[ARM_WITHOUT]['passed']}/{s[ARM_WITHOUT]['cases']} "
        f"cases_gained={_ids(report['cases_gained'])} cases_lost={_ids(report['cases_lost'])} "
        f"target_gained={report['target_gained']} true_lost={report['true_lost']} "
        f"noise_missed={_ids(report['noise_missed'])} "
        + " ".join(f"freed_at_most[{k}]={w[k]['freed_at_most']}" for k in UPLOADS)
    ]
    for kind in UPLOADS:
        n = report["noise"][kind]
        lines.append(
            f"noise {kind} episodes={n['episodes']} single={n['single']} left_out={n['left_out']} "
            f"mixed={n['mixed']} ongoing={n['ongoing']} raw_rows={n['raw_rows']} raw_left_out={n['raw_left_out']} "
            f"lengths={_pairs(n['lengths'])} left_out_not_one_reading={n['left_out_not_one_reading']}"
        )
    lab = report["labels"]
    single = lab.get("single") or {}
    lines.append(
        f"labels complete={lab['complete']} "
        + " ".join(f"{did}={_pairs(lab.get(did))}" for did in LABELLED) + " "
        + " ".join(f"single_{did}={_pairs(single.get(did)) if lab.get('single') is not None else 'None'}"
                   for did in LABELLED)
        + f" words_all={_pairs(report['noise_words']['all'])} words_left_out={_pairs(report['noise_words']['left_out'])}"
    )
    for c in report["cases"]:
        lines.append(
            f"case {c['id']} kind={c['kind']} type={c['type']} expected={c['expected']} "
            f"result={c['result_today']}->{c['result_arm']} reason={c['reason_today'] or '-'}->{c['reason_arm'] or '-'} "
            f"matched={c['matched_today']}->{c['matched_arm']} noise={c['noise_today']}->{c['noise_arm']} "
            f"left_out={c['left_out']} by_source_arm={_pairs(c['by_source_arm'])} "
            f"only_on_left_out={c['only_on_left_out']}"
        )
    for kind in UPLOADS:
        for e in w[kind]["list"] or []:
            lines.append(f"week {kind} week={e['week']} single={e['single']} other_anomaly={e['other_anomaly']} "
                         f"alert_site={e['alert_site']} screen={e['screen']}")
    return lines


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=f"python -m {MODULE}", description=__doc__.split("\n")[0])
    parser.add_argument("--cases", type=Path, default=schema.CASES_PATH, help="cases.json (default: the set)")
    parser.add_argument("--out-dir", type=Path, default=None, help="directory outside the repository")
    args = parser.parse_args(argv)

    if args.out_dir is None:
        parser.error("--out-dir is required")
    tenant = os.environ.get(run.TENANT_ENV, "").strip()
    if not tenant or not Path(tenant).is_file():
        print(run.BLOCKED_TENANT)
        return run.EXIT_BLOCKED
    if os.environ.get(run.FORCE_OFF_ENV, "").strip():
        print(f"blocked: {run.FORCE_OFF_ENV} is set; this run measures the alerting switch as merged")
        return run.EXIT_BLOCKED
    try:
        out_dir = run.refuse_inside_repository(args.out_dir, "the single noise probe report")
    except ValueError as exc:
        print(f"blocked: {exc}")
        return run.EXIT_BLOCKED

    out_dir.mkdir(parents=True, exist_ok=True)
    work = out_dir / WORK_DIR_NAME
    work.mkdir(parents=True, exist_ok=True)
    raw = measure(tenant, args.cases)
    raw_path = work / RAW_FILE
    raw_path.write_text(json.dumps(raw, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    report = build_report(args.cases, raw)
    check_counts_only(report)
    path = out_dir / REPORT_FILE
    path.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    for line in render_text(report):
        print(line)
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

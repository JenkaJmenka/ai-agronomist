"""Response figures of RR-8: the cause of ``undefined`` and the share before and after the fix (ADR-029 §9A.4).

Every alert window is read twice:

* ``before``: RR-4's test, ``response.response`` over the alert window ``L``
  with the levels ``response.fit_levels`` gives for ``L``;
* ``after``: the fix, ``response_v2.response_v2`` over the response window ``R``
  ending at the alert, with the levels refitted for ``R``
  (``response_v2.choose_response_window``).

A window that reads ``undefined`` gets its cause (``response_diagnosis``).
Sources: the alert windows of the clean run (per split), the alert windows in
the hit windows of each family's events (per split of the event week), and the
clean out-of-fold calibration windows the levels are fitted on. Only counts
leave this module.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

from tests.research.injection.faults import FAMILIES, inject, schedule_events
from tests.research.injection.metrics import hit_window
from tests.research.injection.weeks import split_of
from tests.research.relation.response import UNDEFINED, VERDICTS, ResponseLevels, _windows, response
from tests.research.relation.response_diagnosis import CAUSES, GAIN_UNCERTAIN, undefined_cause
from tests.research.relation.response_v2 import (
    ResponseLevelsV2,
    response_v2,
    undefined_cause_v2,
    window_slice,
)

BEFORE = "before"
AFTER = "after"
PHASES: tuple[str, ...] = (BEFORE, AFTER)
SPLITS: tuple[str, ...] = ("test", "calibration")
CLEAN = "clean"
DIAGNOSIS_FAMILIES: tuple[str, ...] = ("humidity_offset", "humidity_stuck")


class AlertScorer:
    """Alert flags of one scored frame and the before/after reading of any alert window."""

    def __init__(self, obs: pd.DataFrame, pred: pd.DataFrame, mask: pd.DataFrame,
                 centre: Callable[[str, pd.DatetimeIndex], np.ndarray],
                 before: Mapping[str, ResponseLevels], before_minutes: float,
                 after: Mapping[str, ResponseLevelsV2]) -> None:
        self.index = mask.index
        self.targets = list(mask.columns)
        self.flags = {t: mask[t].to_numpy(dtype=bool) for t in self.targets}
        self.obs = {t: obs[t].to_numpy(dtype="float64") for t in self.targets}
        self.pred = {t: pred[t].to_numpy(dtype="float64") for t in self.targets}
        self.centre = {t: centre(t, self.index) for t in self.targets}
        self.before, self.before_minutes, self.after = before, float(before_minutes), after

    def read(self, target: str, pos: int, phase: str) -> tuple[str, str | None, bool]:
        """``(verdict, cause of undefined or None, n_eff at its floor)`` of the window ending at ``pos``."""
        o, p, c = self.obs[target], self.pred[target], self.centre[target]
        if phase == BEFORE:
            sl = window_slice(self.index, pos, self.before_minutes)
            lv = self.before[target]
            cause = undefined_cause(o[sl], p[sl], lv, c[sl])
            verdict = UNDEFINED if cause else response(o[sl], p[sl], lv, c[sl]).verdict
        else:
            lv2 = self.after[target]
            sl = window_slice(self.index, pos, lv2.response_minutes)
            cause = undefined_cause_v2(o[sl], p[sl], lv2, c[sl], self.index[sl])
            verdict = UNDEFINED if cause else response_v2(o[sl], p[sl], lv2, c[sl], self.index[sl]).verdict
        return verdict, (cause.cause if cause else None), bool(cause and cause.n_eff_at_floor)


class _Tally:
    def __init__(self) -> None:
        self.verdicts: dict[tuple, Counter] = defaultdict(Counter)
        self.causes: dict[tuple, Counter] = defaultdict(Counter)
        self.hits: dict[tuple, Counter] = defaultdict(Counter)

    def add(self, key: tuple, verdict: str, cause: str | None, at_floor: bool) -> None:
        self.verdicts[key][verdict] += 1
        if cause:
            self.causes[key][cause] += 1
            if cause == GAIN_UNCERTAIN and at_floor:
                self.causes[key]["gain_too_uncertain_with_n_eff_at_floor"] += 1


def _cause_block(verdicts: Counter, causes: Counter) -> dict:
    n = int(sum(verdicts.values()))
    u = int(verdicts.get(UNDEFINED, 0))
    return {"windows": n, "defined": n - u, "undefined": u, "undefined_share": u / n if n else None,
            "causes": {c: int(causes.get(c, 0)) for c in CAUSES},
            "gain_too_uncertain_with_n_eff_at_floor": int(causes.get("gain_too_uncertain_with_n_eff_at_floor", 0))}


def collect(scorer_for: Callable[[pd.DataFrame], AlertScorer], raw_frame: pd.DataFrame, *, seed: int,
            families: Iterable[str] = tuple(FAMILIES)) -> _Tally:
    """Read every alert window of the clean run and of each family's event hit windows, before and after."""
    tally = _Tally()
    sc = scorer_for(raw_frame)
    weeks = np.asarray([split_of(w) for w in _weeks(sc.index)])
    for t in sc.targets:
        for pos in np.flatnonzero(sc.flags[t]):
            split = weeks[pos]
            if split not in SPLITS:
                continue
            for phase in PHASES:
                tally.add((CLEAN, split, t, phase), *sc.read(t, int(pos), phase))
    for fam in families:
        for variant in FAMILIES[fam]:
            edited, rep = inject(raw_frame, schedule_events(fam, variant), seed=seed)
            sc = scorer_for(edited)
            for ev in (r.event for r in rep.events if r.samples > 0):
                split = split_of(ev.week)
                if split not in SPLITS:
                    continue
                lo_ts, hi_ts = hit_window(ev)
                lo = int(sc.index.searchsorted(lo_ts, side="left"))
                hi = int(sc.index.searchsorted(hi_ts, side="right"))
                first: tuple[pd.Timestamp, str, int] | None = None
                for t in sc.targets:
                    pos = lo + np.flatnonzero(sc.flags[t][lo:hi])
                    for p in pos:
                        for phase in PHASES:
                            tally.add((fam, split, t, phase), *sc.read(t, int(p), phase))
                    if pos.size and t in ev.channels and (first is None or sc.index[pos[0]] < first[0]):
                        first = (sc.index[pos[0]], t, int(pos[0]))
                for phase in PHASES:
                    hit_v = sc.read(first[1], first[2], phase)[0] if first else None
                    if hit_v is not None:
                        tally.hits[(fam, split, phase)][hit_v] += 1
    return tally


def _weeks(index: pd.DatetimeIndex) -> np.ndarray:
    from tests.research.injection.weeks import WEEK, YEAR_START

    return np.asarray((index - YEAR_START) // WEEK, dtype="int64")


def clean_window_causes(oof: Sequence[tuple[pd.DataFrame, pd.DataFrame]], centre, before: Mapping[str, ResponseLevels],
                        before_minutes: float, after: Mapping[str, ResponseLevelsV2]) -> dict:
    """Causes over the clean out-of-fold calibration windows (as the levels walk them), per target and phase."""
    out: dict = {BEFORE: {}, AFTER: {}}
    for t in before:
        for phase in PHASES:
            verdicts, causes = Counter(), Counter()
            minutes = before_minutes if phase == BEFORE else after[t].response_minutes
            for pred, r in oof:
                p = pred[t].to_numpy(dtype="float64")
                rr = r[t].to_numpy(dtype="float64")
                c = centre(t, r.index)
                for sl in _windows(r.index, minutes):
                    if phase == BEFORE:
                        cause = undefined_cause(p[sl] + rr[sl], p[sl], before[t], c[sl])
                        v = UNDEFINED if cause else response(p[sl] + rr[sl], p[sl], before[t], c[sl]).verdict
                    else:
                        cause = undefined_cause_v2(p[sl] + rr[sl], p[sl], after[t], c[sl], r.index[sl])
                        v = UNDEFINED if cause else response_v2(p[sl] + rr[sl], p[sl], after[t], c[sl],
                                                                r.index[sl]).verdict
                    verdicts[v] += 1
                    if cause:
                        causes[cause.cause] += 1
                        if cause.cause == GAIN_UNCERTAIN and cause.n_eff_at_floor:
                            causes["gain_too_uncertain_with_n_eff_at_floor"] += 1
            out[phase][t] = _cause_block(verdicts, causes)
    return out


def summarize(tally: _Tally, targets: Sequence[str], families: Sequence[str]) -> dict:
    """Undefined share per source and split, per phase; causes per target; verdict counts for two families."""
    shares: dict = {p: {} for p in PHASES}
    causes: dict = {p: {} for p in PHASES}
    verdicts: dict = {p: {} for p in PHASES}
    for phase in PHASES:
        for source in (CLEAN, *families):
            shares[phase][source], causes[phase][source] = {}, {}
            for split in SPLITS:
                tot = Counter()
                causes[phase][source][split] = {}
                for t in targets:
                    v = tally.verdicts.get((source, split, t, phase), Counter())
                    tot.update(v)
                    causes[phase][source][split][t] = _cause_block(v, tally.causes.get((source, split, t, phase),
                                                                                       Counter()))
                n = int(sum(tot.values()))
                u = int(tot.get(UNDEFINED, 0))
                shares[phase][source][split] = {"alert_windows": n, "undefined": u,
                                                "undefined_share": u / n if n else None}
        for fam in DIAGNOSIS_FAMILIES:
            if fam not in families:
                continue
            verdicts[phase][fam] = {}
            for split in SPLITS:
                win = Counter()
                for t in targets:
                    win.update(tally.verdicts.get((fam, split, t, phase), Counter()))
                hits = tally.hits.get((fam, split, phase), Counter())
                verdicts[phase][fam][split] = {
                    "alert_window_verdicts": {v: int(win.get(v, 0)) for v in VERDICTS},
                    "hit_verdicts": {v: int(hits.get(v, 0)) for v in VERDICTS},
                }
    return {"undefined_share": shares, "causes": causes, "verdicts": verdicts}


def alert_window_share(summary: Mapping, phase: str, sources: Sequence[str], split: str | None = None) -> dict:
    """Pooled undefined share over the alert windows of ``sources`` (one split or both)."""
    n = u = 0
    for s in sources:
        for sp in (SPLITS if split is None else (split,)):
            block = summary["undefined_share"][phase][s][sp]
            n += block["alert_windows"]
            u += block["undefined"]
    return {"alert_windows": n, "undefined": u, "undefined_share": u / n if n else None}

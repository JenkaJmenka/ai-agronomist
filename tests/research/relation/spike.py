"""Spike machinery for RR-4: one fitted model set per (family, channel set, ablation), one detector per window.

``SpikeModelSet.fit(raw_frame)`` follows ``RelationResidualDetector.fit`` (RR-3)
on the 13 calibration weeks:

1. the model plan from the channel table and the channels of those weeks;
2. a leave-one-week-out model per calibration week (fitted on the other 12),
   giving the out-of-fold clean residuals;
3. the per-hour robust scale on those residuals (``rule.fit_scale``);
4. the final model on all 13 weeks.

``SpikeDetector(model_set, L)`` then takes ``k`` (``rule.calibrate_k``) and the
response levels (``response.fit_levels``) from the same out-of-fold residuals
for its window ``L``. Nothing in the fit sees a fault or a test week.

**Scoring.** Test weeks and every other non-calibration row are predicted by the
final model, exactly as ``RelationResidualDetector`` does. A calibration-week row
is predicted by the model that left that week out, so calibration-week figures
are out of sample and use the same residuals ``k`` was calibrated on (an
in-sample fit would make calibration figures look better than they are and
would favour the family that overfits most). ``z``, the window rule and the
alerts are then computed on the whole year at once.

The models do not depend on ``L``, so predictions are cached per input frame
and shared by the three windows (``evaluate`` re-injects the same frames for
each detector; the injection is deterministic).

**Ridge.** ``FastRidgeRelationModel`` is ``RidgeRelationModel`` with the
leave-one-week-out choice of the penalty computed from per-week sufficient
statistics (the same standardise-then-ridge algebra, solved in closed form)
instead of 13 x (weeks) refits per target. The chosen penalty's model is then
fitted with the very same ``StandardScaler`` + ``Ridge`` pipeline. The tests
check that it chooses the same penalty and predicts the same values as
``RidgeRelationModel``; the full run repeats that check on the tenant data.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

import numpy as np
import pandas as pd

from tests.research.injection.metrics import Alert
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, WEEK, YEAR_START, week_slice
from tests.research.relation.channels import ChannelTable, ModelPlan, build_plan
from tests.research.relation.detector import NoRelationModel
from tests.research.relation.features import DEFAULT_LAGS_MINUTES, channel_frame
from tests.research.relation.models import DEFAULT_SEED, RidgeRelationModel, make_model
from tests.research.relation.response import ResponseLevels, fit_levels
from tests.research.relation.rule import (
    DEFAULT_WINDOW_SHARE,
    HourScale,
    alert_mask,
    calibrate_k,
    episodes_per_week,
    fit_scale,
    mask_alerts,
)

_EPS = np.finfo(np.float64).eps


class FastRidgeRelationModel(RidgeRelationModel):
    """``RidgeRelationModel`` with the leave-one-week-out penalty search in closed form."""

    family = "ridge"

    def _fit_target(self, target: str, x: np.ndarray, y: np.ndarray, groups: np.ndarray):
        weeks = np.unique(groups)
        if len(weeks) < 2:
            return super()._fit_target(target, x, y, groups)
        errors = loo_week_sse(x, y, groups, self.alphas)
        alpha = self.alphas[int(np.argmin(errors))]
        from sklearn.linear_model import Ridge
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler

        pipe = make_pipeline(StandardScaler(), Ridge(alpha=alpha)).fit(x, y)
        self.alpha_[target] = alpha
        return pipe


def loo_week_sse(x: np.ndarray, y: np.ndarray, groups: np.ndarray, alphas: Sequence[float]) -> np.ndarray:
    """Leave-one-week-out squared error of ``StandardScaler`` + ``Ridge(alpha)`` for every alpha.

    For each held-out week the scaler and the ridge are fitted on the other weeks
    (population variance, intercept fitted, near-constant columns scaled by 1 as
    ``StandardScaler`` does), and the held-out squared error is summed.
    """
    weeks = np.unique(groups)
    # Shift by the overall mean so the sums of squares stay small (no cancellation).
    x_ref, y_ref = x.mean(axis=0), float(y.mean())
    xc, yc = x - x_ref, y - y_ref
    stats = []
    for w in weeks:
        sel = groups == w
        xs, ys = xc[sel], yc[sel]
        stats.append((
            float(sel.sum()), xs.sum(axis=0), float(ys.sum()),
            np.einsum("ij,ik->jk", xs, xs), np.einsum("ij,i->j", xs, ys), float(np.dot(ys, ys)),
        ))
    total = [sum(s[i] for s in stats) for i in range(6)]
    alphas = np.asarray(alphas, dtype="float64")
    errors = np.zeros(alphas.size)
    for held in stats:
        n, sx, sy, sxx, sxy, _ = (total[i] - held[i] for i in range(6))
        nh, hx, hy, hxx, hxy, hyy = held
        mx, my = sx / n, sy / n
        c = sxx - n * np.outer(mx, mx)
        var = np.clip(np.diag(c) / n, 0.0, None)
        mean_raw = mx + x_ref
        constant = var <= n * _EPS * var + (n * mean_raw * _EPS) ** 2
        s = np.sqrt(var)
        s[constant] = 1.0
        g_mat = c / np.outer(s, s)
        g_vec = (sxy - n * mx * my) / s
        evals, evecs = np.linalg.eigh(g_mat)
        proj = evecs.T @ g_vec
        svv = hyy - 2.0 * my * hy + nh * my * my
        suv = hxy - mx * hy - my * hx + nh * mx * my
        suu = hxx - np.outer(mx, hx) - np.outer(hx, mx) + nh * np.outer(mx, mx)
        for i, a in enumerate(alphas):
            w = evecs @ (proj / (evals + a))
            b = w / s
            errors[i] += svv - 2.0 * float(b @ suv) + float(b @ suu @ b)
    return errors


def new_model(family: str, plan: ModelPlan, *, include_target_lags: bool, seed: int,
              lags_minutes: Sequence[int] = DEFAULT_LAGS_MINUTES):
    kwargs = dict(lags_minutes=lags_minutes, include_target_lags=include_target_lags, seed=seed)
    if family == "ridge":
        return FastRidgeRelationModel(plan, **kwargs)
    return make_model(family, plan, **kwargs)


def frame_key(cf: pd.DataFrame) -> str:
    h = hashlib.sha1()
    h.update(np.asarray(cf.index.asi8).tobytes())
    h.update("|".join(map(str, cf.columns)).encode())
    h.update(np.ascontiguousarray(cf.to_numpy(dtype="float64")).tobytes())
    return h.hexdigest()


def week_index(index: pd.DatetimeIndex) -> np.ndarray:
    return np.asarray((index - YEAR_START) // WEEK, dtype="int64")


class SpikeModelSet:
    """Fold models, final model and scale of one (family, channel table, ablation) on the calibration weeks."""

    def __init__(
        self,
        table: ChannelTable,
        family: str,
        *,
        include_related: bool = False,
        include_target_lags: bool = False,
        seed: int = DEFAULT_SEED,
        weeks: Sequence[int] = CLEAN_WEEKS_CALIBRATION,
    ) -> None:
        self.table = table
        self.family = family
        self.include_related = bool(include_related)
        self.include_target_lags = bool(include_target_lags)
        self.seed = int(seed)
        self.weeks = tuple(int(k) for k in weeks)
        self.plan: ModelPlan | None = None
        self.fold_models: list = []
        self.final = None
        self.oof: list[tuple[pd.DataFrame, pd.DataFrame]] = []
        self.scale: HourScale | None = None
        self._cache: dict[str, pd.DataFrame] = {}

    def _new(self):
        return new_model(self.family, self.plan, include_target_lags=self.include_target_lags, seed=self.seed)

    def fit(self, raw_frame: pd.DataFrame) -> SpikeModelSet:
        frames = [channel_frame(week_slice(raw_frame, k)) for k in self.weeks]
        if len(frames) < 2:
            raise ValueError("need at least two calibration weeks")
        available = sorted(set.intersection(*(set(f.columns) for f in frames)))
        self.plan = build_plan(self.table, available, include_related=self.include_related)
        if not self.plan.has_model:
            raise NoRelationModel(self.plan.reason)
        self.fold_models, self.oof = [], []
        for i, held in enumerate(frames):
            model = self._new().fit([f for j, f in enumerate(frames) if j != i])
            pred = model.predict(held)
            self.fold_models.append(model)
            self.oof.append((pred, held[list(pred.columns)] - pred))
        self.final = self._new().fit(frames)
        self.scale = fit_scale([r for _, r in self.oof])
        self._cache = {}
        return self

    @property
    def oof_residuals(self) -> list[pd.DataFrame]:
        return [r for _, r in self.oof]

    def predict(self, raw_frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
        """``(observed, predicted)`` per target; calibration-week rows by their leave-out model."""
        if self.final is None:
            raise RuntimeError("predict before fit")
        cf = raw_frame if isinstance(raw_frame.index, pd.DatetimeIndex) else channel_frame(raw_frame)
        targets = list(self.plan.target_keys)
        key = frame_key(cf)
        if key not in self._cache:
            weeks = week_index(cf.index)
            in_cal = np.isin(weeks, self.weeks)
            out = {}
            for t in targets:
                x = self.final.features(cf, t).to_numpy()
                ok = np.isfinite(x).all(axis=1)
                p = np.full(len(cf), np.nan)
                rows = ok & ~in_cal
                if rows.any():
                    p[rows] = self.final.estimators_[t].predict(x[rows])
                for k, model in zip(self.weeks, self.fold_models):
                    rows = ok & (weeks == k)
                    if rows.any():
                        p[rows] = model.estimators_[t].predict(x[rows])
                out[t] = p
            self._cache[key] = pd.DataFrame(out, index=cf.index)
        return cf[targets], self._cache[key]

    def clear_cache(self) -> None:
        self._cache = {}

    def settings(self) -> dict:
        out: dict = {
            "plan": {
                "targets": {
                    tp.target: {"predictors": list(tp.predictors), "covariates": list(tp.covariates)}
                    for tp in self.plan.targets
                },
                "ignored": dict(self.plan.ignored),
            },
            "lags_minutes": list(self.final.lags_minutes),
            "calibration_weeks": list(self.weeks),
        }
        if self.family == "ridge":
            out["ridge_alpha"] = {
                "final": dict(self.final.alpha_),
                "folds": {str(k): dict(m.alpha_) for k, m in zip(self.weeks, self.fold_models)},
            }
        else:
            out["boosted_trees"] = {"max_iter": self.final.max_iter, "learning_rate": self.final.learning_rate,
                                    "early_stopping": False, "random_state": self.seed}
        return out


class SpikeDetector:
    """A Detector of the injection harness for one window ``L`` on a fitted model set."""

    def __init__(self, model_set: SpikeModelSet, window_minutes: float, *,
                 share: float = DEFAULT_WINDOW_SHARE, k: float | None = None, name: str | None = None) -> None:
        self.model_set = model_set
        self.window_minutes = float(window_minutes)
        self.share = float(share)
        self.k = k
        self.name = name or f"relation_residual_{model_set.family}_{int(window_minutes)}min"
        self.k_: float | None = None
        self.levels_: dict[str, ResponseLevels] = {}

    def fit(self) -> SpikeDetector:
        ms = self.model_set
        res = ms.oof_residuals
        self.k_ = self.k if self.k is not None else calibrate_k(res, self.window_minutes, self.share)
        if self.k_ is None:
            raise ValueError("no k of the grid meets the budget on the calibration weeks")
        self.levels_ = {
            t: fit_levels(ms.oof, t, self.window_minutes, ms.scale.centre) for t in ms.plan.target_keys
        }
        return self

    def calibration_episodes(self) -> list[int]:
        """Episodes per calibration week on the out-of-fold residuals at ``k`` (as ``calibrate_k`` counts)."""
        return episodes_per_week(self.model_set.oof_residuals, self.model_set.scale, self.k_,
                                 self.window_minutes, self.share)

    def score(self, raw_frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """``(observed, predicted, alert mask)`` per target."""
        obs, pred = self.model_set.predict(raw_frame)
        z = self.model_set.scale.z(obs - pred)
        return obs, pred, alert_mask(z, self.k_, self.window_minutes, self.share)

    def alerts(self, raw_frame: pd.DataFrame) -> list[Alert]:
        _, _, mask = self.score(raw_frame)
        return sorted(mask_alerts(mask, self.name), key=lambda a: (a.timestamp, a.channel))

"""Relation models: one interface, two families (ADR-029 §2.2).

``fit(clean_frames)`` learns, for every target of the plan, the target from its
inputs (``features.build_features``) on the given clean frames (one frame per
clean week). ``predict(frame)`` returns one column per target on ``frame``'s
index, NaN where an input is missing.

* ``RidgeRelationModel``: standardised inputs, ridge penalty chosen on the
  weeks given to ``fit`` by leave-one-week-out error (generalised
  cross-validation when only one week is given).
* ``BoostedTreesRelationModel``: ``sklearn.ensemble.HistGradientBoostingRegressor``
  with a fixed seed and no random early-stopping split.

Frames may be channel frames or raw harness frames (converted on the way in).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Protocol, runtime_checkable

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge, RidgeCV
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import StandardScaler

from tests.research.relation.channels import ModelPlan
from tests.research.relation.features import (
    DEFAULT_LAGS_MINUTES,
    build_features,
    channel_frame,
)

RIDGE_ALPHAS: tuple[float, ...] = tuple(float(a) for a in np.logspace(-3, 3, 13))
HGB_MAX_ITER = 200
HGB_LEARNING_RATE = 0.1
DEFAULT_SEED = 0
FAMILIES: tuple[str, ...] = ("ridge", "boosted_trees")


def as_channel_frame(frame: pd.DataFrame) -> pd.DataFrame:
    return frame if isinstance(frame.index, pd.DatetimeIndex) else channel_frame(frame)


@runtime_checkable
class RelationModel(Protocol):
    family: str
    plan: ModelPlan

    def fit(self, clean_frames: Sequence[pd.DataFrame]) -> RelationModel:
        ...

    def predict(self, frame: pd.DataFrame) -> pd.DataFrame:
        ...


class _PerTargetModel:
    family = ""

    def __init__(
        self,
        plan: ModelPlan,
        *,
        lags_minutes: Sequence[int] = DEFAULT_LAGS_MINUTES,
        include_target_lags: bool = False,
        seed: int = DEFAULT_SEED,
    ) -> None:
        if not plan.has_model:
            raise ValueError(f"the plan has no model: {plan.reason}")
        self.plan = plan
        self.lags_minutes = tuple(int(m) for m in lags_minutes)
        self.include_target_lags = bool(include_target_lags)
        self.seed = int(seed)
        self.estimators_: dict[str, object] = {}
        self.feature_names_: dict[str, tuple[str, ...]] = {}

    def features(self, frame: pd.DataFrame, target: str) -> pd.DataFrame:
        tp = self.plan.for_target(target)
        return build_features(
            frame,
            target,
            tp.inputs,
            lags_minutes=self.lags_minutes,
            include_target_lags=self.include_target_lags,
        )

    def fit(self, clean_frames: Sequence[pd.DataFrame]) -> _PerTargetModel:
        frames = [as_channel_frame(f) for f in clean_frames]
        if not frames:
            raise ValueError("fit needs at least one clean frame")
        for tp in self.plan.targets:
            xs, ys, groups = [], [], []
            for g, frame in enumerate(frames):
                x = self.features(frame, tp.target)
                y = frame[tp.target].to_numpy(dtype="float64")
                ok = np.isfinite(x.to_numpy()).all(axis=1) & np.isfinite(y)
                xs.append(x.to_numpy()[ok])
                ys.append(y[ok])
                groups.append(np.full(int(ok.sum()), g))
                self.feature_names_[tp.target] = tuple(x.columns)
            x_all, y_all, g_all = np.vstack(xs), np.concatenate(ys), np.concatenate(groups)
            if len(y_all) == 0:
                raise ValueError(f"no complete clean row for target {tp.target!r}")
            self.estimators_[tp.target] = self._fit_target(tp.target, x_all, y_all, g_all)
        return self

    def predict(self, frame: pd.DataFrame) -> pd.DataFrame:
        if not self.estimators_:
            raise RuntimeError("predict before fit")
        frame = as_channel_frame(frame)
        out: dict[str, np.ndarray] = {}
        for tp in self.plan.targets:
            x = self.features(frame, tp.target).to_numpy()
            ok = np.isfinite(x).all(axis=1)
            pred = np.full(len(frame), np.nan)
            if ok.any():
                pred[ok] = self.estimators_[tp.target].predict(x[ok])
            out[tp.target] = pred
        return pd.DataFrame(out, index=frame.index)

    def _fit_target(self, target: str, x: np.ndarray, y: np.ndarray, groups: np.ndarray):
        raise NotImplementedError


class RidgeRelationModel(_PerTargetModel):
    family = "ridge"

    def __init__(self, plan: ModelPlan, *, alphas: Sequence[float] = RIDGE_ALPHAS, **kwargs) -> None:
        super().__init__(plan, **kwargs)
        self.alphas = tuple(float(a) for a in alphas)
        self.alpha_: dict[str, float] = {}

    def _fit_target(self, target: str, x: np.ndarray, y: np.ndarray, groups: np.ndarray) -> Pipeline:
        weeks = np.unique(groups)
        if len(weeks) < 2:
            pipe = make_pipeline(StandardScaler(), RidgeCV(alphas=self.alphas)).fit(x, y)
            alpha = float(pipe[-1].alpha_)
        else:
            errors = []
            for a in self.alphas:
                sse = 0.0
                for w in weeks:
                    train, test = groups != w, groups == w
                    pipe = make_pipeline(StandardScaler(), Ridge(alpha=a)).fit(x[train], y[train])
                    sse += float(np.sum((pipe.predict(x[test]) - y[test]) ** 2))
                errors.append(sse)
            alpha = self.alphas[int(np.argmin(errors))]
            pipe = make_pipeline(StandardScaler(), Ridge(alpha=alpha)).fit(x, y)
        self.alpha_[target] = alpha
        return pipe


class BoostedTreesRelationModel(_PerTargetModel):
    family = "boosted_trees"

    def __init__(
        self,
        plan: ModelPlan,
        *,
        max_iter: int = HGB_MAX_ITER,
        learning_rate: float = HGB_LEARNING_RATE,
        **kwargs,
    ) -> None:
        super().__init__(plan, **kwargs)
        self.max_iter = int(max_iter)
        self.learning_rate = float(learning_rate)

    def _fit_target(self, target: str, x: np.ndarray, y: np.ndarray, groups: np.ndarray):
        return HistGradientBoostingRegressor(
            max_iter=self.max_iter,
            learning_rate=self.learning_rate,
            early_stopping=False,
            random_state=self.seed,
        ).fit(x, y)


def make_model(family: str, plan: ModelPlan, **kwargs) -> _PerTargetModel:
    if family == "ridge":
        return RidgeRelationModel(plan, **kwargs)
    if family == "boosted_trees":
        return BoostedTreesRelationModel(plan, **kwargs)
    raise ValueError(f"unknown model family {family!r}; known: {FAMILIES}")


def residuals(model: RelationModel, frame: pd.DataFrame) -> pd.DataFrame:
    """``observed - predicted`` per target on ``frame``'s index."""
    frame = as_channel_frame(frame)
    pred = model.predict(frame)
    return frame[list(pred.columns)] - pred


def out_of_fold(
    factory: Callable[[], RelationModel], clean_frames: Sequence[pd.DataFrame]
) -> list[tuple[pd.DataFrame, pd.DataFrame]]:
    """Leave-one-week-out ``(predicted, residual)`` for each clean frame, in order.

    Each frame is predicted by a model fitted on the other frames only.
    """
    frames = [as_channel_frame(f) for f in clean_frames]
    if len(frames) < 2:
        raise ValueError("out-of-fold residuals need at least two clean weeks")
    out = []
    for i, held in enumerate(frames):
        model = factory().fit([f for j, f in enumerate(frames) if j != i])
        pred = model.predict(held)
        out.append((pred, held[list(pred.columns)] - pred))
    return out

"""RelationResidualDetector: a Detector of the injection harness (ADR-029 §2).

``fit(clean_frames)`` takes the clean weeks it is given (one raw or channel
frame per week) and:

1. builds the model plan from the channel table and the frame's channels;
2. computes leave-one-week-out residuals with the chosen family;
3. fits the per-hour robust scale on them and, unless ``k`` is given,
   calibrates ``k`` on them (``rule.calibrate_k``);
4. derives the response-test levels per target from them;
5. fits the final model on all the given weeks.

``alerts(raw_frame)`` returns one ``Alert`` per alert sample on its target
channel. ``alert_details(raw_frame)`` returns the same alerts with the response
verdict of the window ending at each alert and the targets that alert in that
window. The detector gives alerts only for the channels of its plan; a site
without a plan has no detector (``fit`` raises with the plan's reason).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from tests.research.injection.metrics import Alert
from tests.research.injection.weeks import week_slice
from tests.research.relation.channels import ChannelTable, ModelPlan, build_plan
from tests.research.relation.features import DEFAULT_LAGS_MINUTES
from tests.research.relation.models import (
    DEFAULT_SEED,
    as_channel_frame,
    make_model,
    out_of_fold,
)
from tests.research.relation.response import (
    ResponseLevels,
    ResponseResult,
    fit_levels,
    response,
)
from tests.research.relation.rule import (
    DEFAULT_WINDOW_MINUTES,
    DEFAULT_WINDOW_SHARE,
    HourScale,
    alert_mask,
    calibrate_k,
    fit_scale,
    mask_alerts,
)


@dataclass(frozen=True)
class AlertDetail:
    alert: Alert
    verdict: str
    response: ResponseResult
    targets_in_window: tuple[str, ...]


class NoRelationModel(ValueError):
    """The site's channel table gives no relation model."""


class RelationResidualDetector:
    def __init__(
        self,
        table: ChannelTable,
        *,
        family: str = "ridge",
        window_minutes: float = DEFAULT_WINDOW_MINUTES,
        share: float = DEFAULT_WINDOW_SHARE,
        k: float | None = None,
        include_target_lags: bool = False,
        include_related: bool = False,
        lags_minutes: Sequence[int] = DEFAULT_LAGS_MINUTES,
        seed: int = DEFAULT_SEED,
        name: str | None = None,
    ) -> None:
        self.table = table
        self.family = family
        self.window_minutes = float(window_minutes)
        self.share = float(share)
        self.k = k
        self.include_target_lags = bool(include_target_lags)
        self.include_related = bool(include_related)
        self.lags_minutes = tuple(lags_minutes)
        self.seed = int(seed)
        self.name = name or f"relation_residual_{family}"
        self.plan: ModelPlan | None = None
        self.model_ = None
        self.scale_: HourScale | None = None
        self.levels_: dict[str, ResponseLevels] = {}
        self.k_: float | None = None

    def _new_model(self):
        return make_model(
            self.family,
            self.plan,
            lags_minutes=self.lags_minutes,
            include_target_lags=self.include_target_lags,
            seed=self.seed,
        )

    def fit(self, clean_frames: Sequence[pd.DataFrame]) -> RelationResidualDetector:
        frames = [as_channel_frame(f) for f in clean_frames]
        if len(frames) < 2:
            raise ValueError("fit needs at least two clean weeks (out-of-fold residuals)")
        available = sorted(set.intersection(*(set(f.columns) for f in frames)))
        self.plan = build_plan(self.table, available, include_related=self.include_related)
        if not self.plan.has_model:
            raise NoRelationModel(self.plan.reason)
        oof = out_of_fold(self._new_model, frames)
        residuals_by_week = [r for _, r in oof]
        self.scale_ = fit_scale(residuals_by_week)
        self.k_ = self.k if self.k is not None else calibrate_k(
            residuals_by_week, self.window_minutes, self.share
        )
        if self.k_ is None:
            raise ValueError("no k of the grid meets the budget on the clean weeks")
        self.levels_ = {
            t: fit_levels(oof, t, self.window_minutes, self.scale_.centre) for t in self.plan.target_keys
        }
        self.model_ = self._new_model().fit(frames)
        return self

    @classmethod
    def fit_weeks(cls, table: ChannelTable, raw_frame: pd.DataFrame, weeks: Sequence[int], **kwargs):
        """Fit on the given harness weeks of one raw frame."""
        return cls(table, **kwargs).fit([week_slice(raw_frame, k) for k in weeks])

    # -- scoring ----------------------------------------------------------

    def score(self, frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """``(observed, predicted, z, alert mask)`` per target on ``frame``'s index."""
        if self.model_ is None:
            raise RuntimeError("score before fit")
        frame = as_channel_frame(frame)
        pred = self.model_.predict(frame)
        obs = frame[list(pred.columns)]
        z = self.scale_.z(obs - pred)
        mask = alert_mask(z, self.k_, self.window_minutes, self.share)
        return obs, pred, z, mask

    def alert_details(self, raw_frame: pd.DataFrame) -> list[AlertDetail]:
        obs, pred, _, mask = self.score(raw_frame)
        idx = mask.index
        window = pd.Timedelta(minutes=self.window_minutes)
        details: list[AlertDetail] = []
        for target in mask.columns:
            flags = mask[target].to_numpy(dtype=bool)
            if not flags.any():
                continue
            o = obs[target].to_numpy(dtype="float64")
            p = pred[target].to_numpy(dtype="float64")
            centre = self.scale_.centre(target, idx)
            for pos in np.flatnonzero(flags):
                ts = idx[pos]
                lo = int(idx.searchsorted(ts - window, side="right"))
                sl = slice(lo, pos + 1)
                res = response(o[sl], p[sl], self.levels_[target], centre[sl])
                in_window = tuple(t for t in mask.columns if mask[t].iloc[sl].any())
                details.append(AlertDetail(Alert(target, ts, self.name), res.verdict, res, in_window))
        return sorted(details, key=lambda d: (d.alert.timestamp, d.alert.channel))

    def alerts(self, raw_frame: pd.DataFrame) -> list[Alert]:
        """One alert per alert sample on its target (the same alerts as ``alert_details``)."""
        _, _, _, mask = self.score(raw_frame)
        return sorted(mask_alerts(mask, self.name), key=lambda a: (a.timestamp, a.channel))


"""Spike machinery for RR-8 (ADR-029 §9A.5): the forward fit, ``k`` from two checks, one detector per (L, m, D).

``ModelSetPair.fit(raw_frame)`` fits two ``spike.SpikeModelSet`` of one (family,
channel table, ablation):

* ``all``: on the 13 calibration weeks, exactly as RR-4 (leave-one-week-out
  models, their clean residuals, the per-hour scale, the final model). It
  scores the test weeks and every other row; a calibration-week row is scored
  by the model that left its week out (``SpikeModelSet.predict``).
* ``forward``: on the early calibration weeks ``rule_v2.EARLY_WEEKS`` only. Its
  leave-one-week-out residuals inside those seven weeks give the forward scale;
  its final model scores the late calibration weeks ``rule_v2.LATE_WEEKS``.

``ModelSetPair.calibrate(L, m, Ds)`` hands the three sets of clean residuals to
``rule_v2.calibrate_k_v2_many``. Nothing here sees a fault or a test week.

``SpikeDetectorV2`` is a Detector of the injection harness for one (L, m, D, k)
on the ``all`` model set. The models do not depend on L, m, D or k, so the
standardised residuals ``z`` are cached per input frame (``spike.frame_key``)
and shared by every configuration of the pair.
"""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd

from tests.research.injection.metrics import Alert
from tests.research.injection.weeks import week_slice
from tests.research.relation.channels import ChannelTable
from tests.research.relation.features import channel_frame
from tests.research.relation.models import DEFAULT_SEED
from tests.research.relation.rule import mask_alerts
from tests.research.relation.rule_v2 import (
    EARLY_WEEKS,
    LATE_WEEKS,
    alert_mask_v2,
    calibrate_k_v2_many,
)
from tests.research.relation.spike import SpikeModelSet, frame_key


class ModelSetPair:
    """The RR-4 model set on all calibration weeks and the forward model set on the early weeks."""

    def __init__(self, table: ChannelTable, family: str, *, include_related: bool = False,
                 include_target_lags: bool = False, seed: int = DEFAULT_SEED) -> None:
        kw = dict(include_related=include_related, include_target_lags=include_target_lags, seed=seed)
        self.family = family
        self.all = SpikeModelSet(table, family, **kw)
        self.forward = SpikeModelSet(table, family, weeks=EARLY_WEEKS, **kw)
        self.late_residuals: list[pd.DataFrame] = []
        self._z: dict[str, pd.DataFrame] = {}

    def fit(self, raw_frame: pd.DataFrame) -> ModelSetPair:
        self.all.fit(raw_frame)
        self.forward.fit(raw_frame)
        if list(self.forward.plan.target_keys) != list(self.all.plan.target_keys):
            raise ValueError(
                f"forward plan targets {list(self.forward.plan.target_keys)} differ from "
                f"{list(self.all.plan.target_keys)}"
            )
        self.late_residuals = []
        for k in LATE_WEEKS:
            cf = channel_frame(week_slice(raw_frame, k))
            obs, pred = self.forward.predict(cf)
            self.late_residuals.append(obs - pred)
        self.forward.clear_cache()
        self._z = {}
        return self

    def calibrate(self, L: float, m: float, Ds: Sequence[float]) -> dict[float, dict]:
        return calibrate_k_v2_many(self.all.oof_residuals, self.forward.oof_residuals, self.late_residuals,
                                   L, m, Ds)

    def z(self, raw_frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """``(observed, predicted, z)`` of the ``all`` model set; ``z`` cached per frame content."""
        cf = raw_frame if isinstance(raw_frame.index, pd.DatetimeIndex) else channel_frame(raw_frame)
        obs, pred = self.all.predict(cf)
        key = frame_key(cf)
        if key not in self._z:
            self._z[key] = self.all.scale.z(obs - pred)
        return obs, pred, self._z[key]

    def clear_cache(self) -> None:
        self._z = {}
        self.all.clear_cache()
        self.forward.clear_cache()

    def settings(self) -> dict:
        out = self.all.settings()
        fwd = self.forward.settings()
        out["forward"] = {"fit_weeks": list(EARLY_WEEKS), "scored_weeks": list(LATE_WEEKS),
                          **{k: v for k, v in fwd.items() if k != "plan"}}
        return out


class SpikeDetectorV2:
    """Harness Detector: window rule (L, m), minimum episode length D, level k, on a fitted pair."""

    def __init__(self, pair: ModelSetPair, window_minutes: float, share: float, min_minutes: float, k: float,
                 name: str) -> None:
        self.pair = pair
        self.window_minutes = float(window_minutes)
        self.share = float(share)
        self.min_minutes = float(min_minutes)
        self.k_ = float(k)
        self.name = name

    def score(self, raw_frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        obs, pred, z = self.pair.z(raw_frame)
        return obs, pred, alert_mask_v2(z, self.k_, self.window_minutes, self.share, self.min_minutes)

    def alerts(self, raw_frame: pd.DataFrame) -> list[Alert]:
        _, _, mask = self.score(raw_frame)
        return sorted(mask_alerts(mask, self.name), key=lambda a: (a.timestamp, a.channel))

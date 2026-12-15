"""The relation graph as a Detector of RR-1's harness (``tests/research/injection/detector_api.py``; ADR-064 §7 M4; RG-7).

``GraphDetector`` is built ONCE from the clean frame: the links, their gain scales, k, the light channel and its
dark level are frozen on the calibration weeks (``breaks.graph_model``). ``alerts(raw_frame)``:

1. converts the raw frame to channel-key columns with ``frame.levels_from_raw`` (what ``frame.site_frame`` does
   for the clean file);
2. computes the anomalies of THAT frame (``relation_validation.anomalies``);
3. builds the day and night masks from THAT frame's light column and the FROZEN dark level, never from a level
   learned on the scored frame (ADR-064 §16);
4. returns ``Alert(channel, timestamp)`` for every broken channel window (``relation_breaks.graph_alerts``).

Nothing is re-fitted on a scored frame. The frames ``evaluate`` hands over are not frame-checked again
(ADR-064 §17.4); an off-grid timestamp there raises in the library.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pandas as pd

from src.models.site_detection import relation_breaks as rb
from src.models.site_detection import relation_validation as rv
from src.models.site_detection.contracts import ChannelBinding
from tests.research.injection.metrics import Alert
from tests.research.relation_graph import breaks
from tests.research.relation_graph import frame as frame_mod
from tests.research.relation_graph import hypotheses as hyp

DETECTOR_NAME = "relation_graph"


class GraphDetector:
    """A ``Detector`` (``name``, ``alerts(raw_frame)``) over a graph model frozen on the clean frame."""

    name: str = DETECTOR_NAME

    def __init__(self, run: breaks.GraphRun) -> None:
        self.run = run
        self.model: rb.GraphModel = run.model
        self.columns: list[str] = list(run.levels.columns)
        self.light_key: str | None = run.light_key
        self.dark_level: float | None = run.dark_level

    @classmethod
    def from_clean_frame(
        cls,
        clean_levels: pd.DataFrame,
        hypothesis_file: str | Path | hyp.HypothesisFile,
        nodes: Sequence[ChannelBinding],
    ) -> GraphDetector:
        return cls(breaks.graph_model(clean_levels, hypothesis_file, nodes))

    def levels(self, raw_frame: pd.DataFrame) -> pd.DataFrame:
        """The raw frame as channel-key levels, the model's columns only."""
        levels = frame_mod.levels_from_raw(raw_frame)
        missing = [c for c in self.columns if c not in levels.columns]
        if missing:
            raise ValueError(f"channel keys not in the raw frame: {missing}")
        return levels[self.columns]

    def masks(self, levels: pd.DataFrame) -> dict[str, pd.Series] | None:
        """The masks of THIS frame: its own light column against the frozen dark level."""
        return breaks.masks_for(levels, self.light_key, self.dark_level)

    def score(self, raw_frame: pd.DataFrame) -> rb.GraphScore:
        levels = self.levels(raw_frame)
        return rb.score_graph(rv.anomalies(levels), self.model, self.masks(levels))

    def alerts(self, raw_frame: pd.DataFrame) -> list[Alert]:
        levels = self.levels(raw_frame)
        anom = rv.anomalies(levels)
        return [Alert(channel, ts) for channel, ts in rb.graph_alerts(anom, self.model, self.masks(levels))]

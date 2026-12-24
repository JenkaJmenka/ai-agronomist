"""
Drift detection (Gap 3 — Online Learning Pipeline).

Detects when model performance degrades by comparing recent reconstruction
losses against the historical baseline. A sustained, normalized increase
above the threshold indicates the data distribution has drifted and the
model should be retrained rather than incrementally updated.
"""

import logging
from collections import deque
from typing import Any, Dict

import numpy as np

from src.config import DRIFT_THRESHOLD, DRIFT_WINDOW_SIZE, NUMERICAL_EPSILON

logger = logging.getLogger(__name__)


class DriftDetector:
    """
    Detect data drift from reconstruction-error statistics.

    Keeps a rolling history of 2 * window_size losses: the newest window_size
    values form the "recent" window, the rest form the historical baseline.

    Example:
        detector = DriftDetector(window_size=100, threshold=0.3)
        for loss in loss_stream:
            status = detector.update(loss)
            if status["drift_detected"]:
                schedule_retraining()
    """

    def __init__(
        self,
        window_size: int = DRIFT_WINDOW_SIZE,
        threshold: float = DRIFT_THRESHOLD,
    ) -> None:
        """
        Args:
            window_size: Number of losses in the recent comparison window.
            threshold: Normalized recent-vs-historical increase that flags drift.
        """
        self.window_size = window_size
        self.threshold = threshold
        self.losses: deque = deque(maxlen=window_size * 2)

    def update(self, loss: float) -> Dict[str, Any]:
        """
        Record a new loss value and evaluate drift.

        Args:
            loss: Latest reconstruction loss.

        Returns:
            Dict with drift_detected, drift_score, recent_avg, historical_avg
            and action ('retrain_model' or 'continue_learning'). While fewer
            than window_size + 1 losses have been seen (no historical data
            yet), returns drift_detected=False with a warning instead.
        """
        self.losses.append(loss)

        if len(self.losses) <= self.window_size:
            return {
                "drift_detected": False,
                "drift_score": 0.0,
                "warning": (
                    f"Insufficient data ({len(self.losses)}/{self.window_size})"
                ),
            }

        history = list(self.losses)
        recent = float(np.mean(history[-self.window_size:]))
        historical = float(np.mean(history[:-self.window_size]))

        drift = (recent - historical) / (historical + NUMERICAL_EPSILON)
        drift_detected = drift > self.threshold

        if drift_detected:
            logger.warning(
                "Drift detected: score=%.4f (recent=%.6f, historical=%.6f)",
                drift,
                recent,
                historical,
            )

        return {
            "drift_detected": drift_detected,
            "drift_score": float(drift),
            "recent_avg": recent,
            "historical_avg": historical,
            "action": "retrain_model" if drift_detected else "continue_learning",
        }

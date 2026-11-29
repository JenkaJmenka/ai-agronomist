"""ADR-014 step A3: LSTM normalisation, score scale and decision per profile.

The forward pass itself is ``src.models.inference.ModelScorer``. This module
holds the three per-path policies around it, each selected by a profile
field and each a copy of what that path computes today:

* normalisation (``legacy_normalisation``, §1 row 1; since B5 the
  checkpoint's training ranges when ``legacy_ignore_checkpoint_ranges`` is
  False and the checkpoint has them);
* the score scale (vectorised float32 on upload, Python float on live and
  the comprehensive pipeline);
* the threshold (``lstm_decision``, §1 row 5) and, since B9, whether
  crossing it raises an alert (``legacy_lstm_alerts``; False on the
  pipeline profile: the LSTM is a score only, OQ2).

OQ4 is kept as it is today: live compares ``raw / ANOMALY_SCALING_FACTOR``
with ``LIVE_ANOMALY_THRESHOLD`` (``score >= threshold``), although the config
comment says live scores are raw. Do not fix it here.

Pure functions: no I/O, no clock, no module-level state.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import numpy as np

from src.models.cold_run_threshold import calibrate_threshold
from src.models.data_utils import SENSOR_RANGES, normalize_data
from src.models.inference import ModelScores
from src.models.scoring.profile import LegacyNormalisation, LstmDecisionRule, ScoringProfile


def checkpoint_ranges_of(detector: object) -> Optional[List[Tuple[float, float]]]:
    """The training ranges an ``AnomalyDetector`` read from its checkpoint.

    Args:
        detector: A loaded detector, or a test double.

    Returns:
        The ranges, or ``None`` for a legacy checkpoint or a detector that does
        not carry the attribute (test doubles, ``MagicMock`` included: only a
        real list or tuple counts).
    """
    ranges = getattr(detector, "normalisation_ranges", None)
    if isinstance(ranges, (list, tuple)):
        return [(float(low), float(high)) for low, high in ranges]
    return None


def active_checkpoint_ranges(
    profile: ScoringProfile,
    checkpoint_ranges: Optional[Sequence[Tuple[float, float]]],
) -> Optional[List[Tuple[float, float]]]:
    """The checkpoint ranges this path normalises with, or ``None`` for legacy.

    Args:
        profile: The path's profile (``legacy_ignore_checkpoint_ranges``).
        checkpoint_ranges: ``checkpoint_ranges_of(detector)``.

    Returns:
        ``None`` when the profile still ignores checkpoint ranges or the
        checkpoint predates B5; the path then keeps ``legacy_normalisation``.
    """
    if profile.legacy_ignore_checkpoint_ranges or checkpoint_ranges is None:
        return None
    return list(checkpoint_ranges)


def lstm_input_ranges(
    profile: ScoringProfile,
    checkpoint_ranges: Optional[Sequence[Tuple[float, float]]],
    file_ranges: Optional[Sequence[Tuple[float, float]]] = None,
) -> List[Tuple[float, float]]:
    """The ranges a physical-unit path normalises its LSTM input with.

    For the paths that receive physical units (upload, score backfill, the
    live tick). The API's caller-normalised window goes through
    ``normalise_window`` instead.

    Args:
        profile: The path's profile.
        checkpoint_ranges: ``checkpoint_ranges_of(detector)``.
        file_ranges: The file's (or window's) adaptive ranges. Required when
            the legacy rule is ``FILE_ADAPTIVE`` and checkpoint ranges are not
            in use.

    Returns:
        One ``(min, max)`` per channel.

    Raises:
        ValueError: ``FILE_ADAPTIVE`` legacy without ``file_ranges``.
    """
    active = active_checkpoint_ranges(profile, checkpoint_ranges)
    if active is not None:
        return active
    if profile.legacy_normalisation is LegacyNormalisation.FILE_ADAPTIVE:
        if file_ranges is None:
            raise ValueError("file_adaptive normalisation needs the file's ranges")
        return list(file_ranges)
    return list(SENSOR_RANGES)


def rescale_caller_normalised(
    window: np.ndarray, ranges: Sequence[Tuple[float, float]]
) -> np.ndarray:
    """Re-normalise a ``SENSOR_RANGES``-normalised window to other ranges.

    The API and live-enrichment contract is a window normalised with
    ``SENSOR_RANGES``; the pipeline denormalises it for the rules. This turns
    it back into physical units the same way and normalises it with
    ``ranges`` for the forward pass.

    Args:
        window: ``(..., input_dim)`` normalised with ``SENSOR_RANGES``.
        ranges: The checkpoint's training ranges.

    Returns:
        A float32 array of the same shape.
    """
    fixed = np.asarray(SENSOR_RANGES, dtype=np.float32)
    physical = np.asarray(window, dtype=np.float32) * (fixed[:, 1] - fixed[:, 0]) + fixed[:, 0]
    return normalize_data(physical, list(ranges))


def normalise_window(
    window: np.ndarray,
    profile: ScoringProfile,
    ranges: Optional[Sequence[Tuple[float, float]]] = None,
    *,
    checkpoint_ranges: Optional[Sequence[Tuple[float, float]]] = None,
) -> np.ndarray:
    """Turn a path's input window into the model input.

    Args:
        window: ``(..., input_dim)`` array. Physical units for
            ``FILE_ADAPTIVE`` and ``FIXED_SENSOR_RANGES``; already normalised
            with ``SENSOR_RANGES`` for ``CALLER_NORMALISED`` (the API contract).
        profile: Selects the rule through ``legacy_normalisation`` and
            ``legacy_ignore_checkpoint_ranges``.
        ranges: The file's adaptive ``(min, max)`` per channel. Required for
            ``FILE_ADAPTIVE`` when checkpoint ranges are not in use.
        checkpoint_ranges: The model's training ranges
            (``checkpoint_ranges_of``). Used only when the profile's
            ``legacy_ignore_checkpoint_ranges`` is False; ``None`` (a legacy
            checkpoint) keeps the legacy rule.

    Returns:
        A float32 array of the same shape.

    Raises:
        ValueError: ``FILE_ADAPTIVE`` without ``ranges`` on the legacy rule.
    """
    rule = profile.legacy_normalisation
    active = active_checkpoint_ranges(profile, checkpoint_ranges)
    if active is not None:
        if rule is LegacyNormalisation.CALLER_NORMALISED:
            return rescale_caller_normalised(window, active)
        return normalize_data(np.asarray(window, dtype=np.float32), active)
    if rule is LegacyNormalisation.CALLER_NORMALISED:
        # comprehensive_pipeline.run: np.asarray(sequence, dtype=np.float32)
        return np.asarray(window, dtype=np.float32)
    if rule is LegacyNormalisation.FIXED_SENSOR_RANGES:
        # live/scoring.py: np.array(window, float32) then SENSOR_RANGES
        return normalize_data(np.asarray(window, dtype=np.float32), SENSOR_RANGES)
    if ranges is None:
        raise ValueError("file_adaptive normalisation needs the file's ranges")
    # upload_portions.score_portion: to_numpy(float32) then adaptive ranges
    return normalize_data(np.asarray(window, dtype=np.float32), list(ranges))


def scaled_scores(scores: ModelScores, profile: ScoringProfile) -> List[float]:
    """Scaled LSTM scores in the arithmetic the profile's path uses today.

    Upload (``FILE_ADAPTIVE``) clips the float32 array; live and the
    comprehensive pipeline clip one Python float per window.

    Args:
        scores: One forward pass.
        profile: The path's profile.

    Returns:
        One scaled score per window.
    """
    if profile.legacy_normalisation is LegacyNormalisation.FILE_ADAPTIVE:
        return scores.scaled_array().tolist()
    return [scores.scaled_scalar(i) for i in range(len(scores.raw))]


@dataclass(frozen=True)
class LstmThreshold:
    """The LSTM cutoff a path uses and how it was obtained.

    Attributes:
        value: The threshold on the scaled score.
        method: ``fixed``, ``adaptive``, ``fallback`` or the
            ``calibrate_threshold`` method string (``percentile``, ...).
    """

    value: float
    method: str


def lstm_threshold(
    profile: ScoringProfile,
    *,
    file_scores: Optional[Sequence[float]] = None,
    tracker_thresholds: Optional[Tuple[float, float]] = None,
) -> LstmThreshold:
    """Resolve the LSTM threshold for the profile's decision rule.

    Args:
        profile: The path's profile.
        file_scores: Every scaled score of the file
            (``FILE_PERCENTILE_ROBUST`` only; ``finalize_scores``).
        tracker_thresholds: ``(ewma.get_threshold(), pot.get_threshold())``
            (``ADAPTIVE_EWMA_POT`` only). ``None`` when the trackers could
            not be loaded, which keeps the fallback, as the pipeline does.

    Returns:
        The threshold and its method.

    Raises:
        ValueError: ``FILE_PERCENTILE_ROBUST`` without ``file_scores``.
    """
    decision = profile.lstm_decision
    if decision.rule is LstmDecisionRule.FILE_PERCENTILE_ROBUST:
        if file_scores is None:
            raise ValueError("file_percentile_robust needs the file's scores")
        value, method = calibrate_threshold(
            np.asarray(file_scores, dtype=np.float64),
            percentile=decision.percentile,
            robust_gate_z=decision.robust_gate_z,
        )
        return LstmThreshold(value=value, method=method)
    fallback = float(decision.threshold)  # type: ignore[arg-type]
    if decision.rule is LstmDecisionRule.FIXED:
        return LstmThreshold(value=fallback, method="fixed")
    if tracker_thresholds is None:
        return LstmThreshold(value=fallback, method="fallback")
    dynamic = max(tracker_thresholds[0], tracker_thresholds[1])
    if math.isfinite(dynamic):
        return LstmThreshold(value=dynamic, method="adaptive")
    return LstmThreshold(value=fallback, method="fallback")


def lstm_flag(score: float, threshold: float, profile: ScoringProfile) -> bool:
    """Whether a scaled score flags, with the comparison the path uses today.

    Live (``FIXED``) uses ``>=`` (``LiveScorer._handle_episode``); upload
    (``finalize_scores``) and the pipeline (``_run_ensemble_classify``) use
    ``>``.

    Args:
        score: Scaled LSTM score.
        threshold: From ``lstm_threshold``.
        profile: The path's profile.

    Returns:
        ``True`` when the LSTM flags the window.
    """
    if profile.lstm_decision.rule is LstmDecisionRule.FIXED:
        return score >= threshold
    return score > threshold


def lstm_alert(score: float, threshold: float, profile: ScoringProfile) -> bool:
    """Whether the LSTM alone makes the window an anomaly (§1 row 5, B9).

    ``lstm_flag`` says whether the score is above the threshold; this says
    whether that is allowed to raise an alert. With
    ``profile.legacy_lstm_alerts`` False (OQ2, "score only everywhere") it is
    never True, and the caller reports the score and threshold as
    information only.

    Args:
        score: Scaled LSTM score.
        threshold: From ``lstm_threshold``.
        profile: The path's profile.

    Returns:
        ``True`` only when the profile keeps the legacy LSTM alert and the
        score flags.
    """
    return profile.legacy_lstm_alerts and lstm_flag(score, threshold, profile)

"""Training normalisation ranges stored in an LSTM-VAE checkpoint (ADR-014 B5).

A model learns the shape of its input in the ``[0, 1]`` space its training
data was normalised into. Scoring with any other ranges feeds it differently
scaled input (BACKLOG-23, ADR-014 §1 row 1, OQ3). Since B5 every checkpoint
writer that knows its ranges records them under
``CHECKPOINT_NORMALISATION_RANGES_KEY`` and every loader reads them here.

A checkpoint saved before B5 has no such key. ``ranges_from_checkpoint``
returns ``None`` for it and logs one warning per call, so the caller logs it
once per load; the scoring path then keeps its legacy normalisation.

Pure functions: no I/O, no clock, no module-level state.
"""

from __future__ import annotations

import logging
import math
from typing import Any, List, Mapping, Optional, Sequence, Tuple

from src.config import CHECKPOINT_NORMALISATION_RANGES_KEY

logger = logging.getLogger(__name__)

#: One ``(min, max)`` pair per input channel, in physical units.
Ranges = List[Tuple[float, float]]


def validate_ranges(ranges: Sequence[Sequence[float]], input_dim: int) -> Ranges:
    """Check and copy a ranges table.

    Args:
        ranges: One ``(min, max)`` pair per channel.
        input_dim: The model's channel count.

    Returns:
        A new list of ``(float, float)`` tuples.

    Raises:
        ValueError: Wrong channel count, a pair that is not two values, a
            non-finite bound, or ``min >= max``.
    """
    if len(ranges) != input_dim:
        raise ValueError(
            f"normalisation ranges have {len(ranges)} channels, model has {input_dim}"
        )
    result: Ranges = []
    for index, pair in enumerate(ranges):
        if len(pair) != 2:
            raise ValueError(f"normalisation range {index} is not a (min, max) pair: {pair!r}")
        low, high = float(pair[0]), float(pair[1])
        if not (math.isfinite(low) and math.isfinite(high)) or low >= high:
            raise ValueError(f"normalisation range {index} is invalid: ({low}, {high})")
        result.append((low, high))
    return result


def ranges_to_checkpoint(ranges: Sequence[Sequence[float]], input_dim: int) -> List[List[float]]:
    """Serialise ranges for ``torch.save`` as plain nested lists of floats.

    Args:
        ranges: One ``(min, max)`` pair per channel.
        input_dim: The model's channel count.

    Returns:
        ``[[min, max], ...]``.

    Raises:
        ValueError: See ``validate_ranges``.
    """
    return [[low, high] for low, high in validate_ranges(ranges, input_dim)]


def ranges_from_checkpoint(checkpoint: Mapping[str, Any], *, source: str) -> Optional[Ranges]:
    """Read the training ranges from a loaded checkpoint dict.

    Args:
        checkpoint: The dict ``torch.load`` returned.
        source: The checkpoint path, used in the log line.

    Returns:
        The validated ranges, or ``None`` when the checkpoint predates B5
        (a warning is logged; the caller keeps its legacy normalisation).

    Raises:
        ValueError: The key is present but the table is malformed. A corrupt
            table must fail the load, not silently fall back.
    """
    stored = checkpoint.get(CHECKPOINT_NORMALISATION_RANGES_KEY)
    if stored is None:
        logger.warning(
            "Checkpoint %s has no %r (saved before ADR-014 B5); scoring keeps the "
            "path's legacy normalisation for this model",
            source,
            CHECKPOINT_NORMALISATION_RANGES_KEY,
        )
        return None
    config = checkpoint.get("model_config") or checkpoint.get("config") or {}
    input_dim = int(config.get("input_dim", len(stored)))
    return validate_ranges(stored, input_dim)

"""The dark level of a light channel: one definition for every caller (ADR-048 D5, ADR-064 §16.1).

"Dark" is at or below the ``SITE_CONTEXT_DARK_QUANTILE`` quantile of the light
channel's finite clean samples plus the channel's noise floor (the larger of
the robust standard deviation of its first differences and its smallest
non-zero step; the differences are taken inside each clean week and pooled).

``stuck_tolerant`` and ``relation_validation`` both call this module, so there
is one definition of "dark" for a given light channel; neither of them imports
the other. The two callers may still read different light channels of one site:
``stuck_tolerant`` takes the first usable light in inventory order, while
``relation_validation.light_binding_of`` prefers the outdoor sensor (ADR-064
§16.2). Pure functions on arrays: the input is one 1-D float array per clean
week, holding the channel's finite samples in time order.

``noise_floor`` is not specific to light: ``stuck_tolerant`` also uses it for
its indoor air channel and for the bound channel.
"""

from __future__ import annotations

from typing import Optional, Sequence, Tuple

import numpy as np

from src.config import SITE_CONTEXT_DARK_QUANTILE

# Normal-consistency factor: 1.4826 * MAD estimates the standard deviation of
# Gaussian data. A mathematical constant, not a tuned value.
_MAD_TO_STD = 1.4826


def noise_floor(samples: Sequence[np.ndarray]) -> Tuple[float, float]:
    """(robust std of first differences, smallest non-zero step) over the weeks' arrays.

    First differences are taken inside each array (one per clean week) and
    pooled; the robust std is ``_MAD_TO_STD`` times their MAD. ``(0.0, 0.0)``
    when no array holds two samples.
    """
    diffs = []
    for values in samples:
        if values.size > 1:
            diffs.append(np.diff(values))
    if not diffs:
        return 0.0, 0.0
    d = np.concatenate(diffs)
    mad = float(np.median(np.abs(d - np.median(d))))
    robust_std = _MAD_TO_STD * mad
    absd = np.abs(d)
    nonzero = absd[absd > 0.0]
    step = float(nonzero.min()) if nonzero.size else 0.0
    return robust_std, step


def dark_level(samples: Sequence[np.ndarray]) -> Optional[float]:
    """The ADR-048 D5 dark level over the weeks' arrays; None when no array holds a sample.

    The ``SITE_CONTEXT_DARK_QUANTILE`` quantile of the pooled samples plus
    ``max(robust_std, step)`` of ``noise_floor``. Day is above this level,
    night at or below it.
    """
    samples = [v for v in samples if v.size]
    if not samples:
        return None
    robust_std, step = noise_floor(samples)
    return float(np.quantile(np.concatenate(samples), SITE_CONTEXT_DARK_QUANTILE)) + max(robust_std, step)

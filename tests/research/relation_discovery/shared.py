"""Helpers shared by the four method modules of relation discovery (ADR-092 §16.5, review N10).

One definition each of what ``association``, ``direction``, ``conditional`` and ``events`` wrote
several times: an untestable cell, the precheck of a stratum, the day shifts of the surrogates,
the stratum's mask on the coarse index and the coarse layout of a stratum's block. This is a move
of code, not a change of a method: every cell comes out as before.

It imports ``nulls``, ``params`` and ``prep`` only, never a method module. Research code: nothing
under ``src/`` imports it. No LLM, no HTTP client (ADR-092 D9).
"""

from __future__ import annotations

from typing import Any, Optional

import numpy as np

from tests.research.relation_discovery import nulls, params, prep
from tests.research.relation_discovery.nulls import Cell

Site = prep.Site


def untestable(base: dict[str, Any], reason: str, n: int = 0, **extra: Any) -> Cell:
    """An untestable cell with ``reason``, ``n`` and ``extra``."""
    return Cell(**base, status=nulls.UNTESTABLE, reason=reason, n=int(n), extra=dict(extra))


def precheck(site: Site, base: dict[str, Any], stratum: str) -> Optional[Cell]:
    """An untestable cell when the stratum itself cannot be tested, else None."""
    if stratum in site.untestable:
        return untestable(base, nulls.NO_LIGHT_CHANNEL, detail=site.untestable[stratum])
    if stratum not in site.masks:
        raise KeyError(f"unknown stratum {stratum!r}")
    block = nulls.block_of(site, stratum)
    if not site.masks[stratum].any() or block.positions.size == 0:
        return untestable(base, nulls.NO_DATA_IN_PERIOD)
    return None


def shifts(block_days: int, n_surrogates: Optional[int]) -> tuple[int, ...]:
    """The surrogate day shifts of a block; ``params.N_SURROGATES`` (read at call time) when none is given."""
    n = params.N_SURROGATES if n_surrogates is None else int(n_surrogates)
    return nulls.surrogate_shifts(block_days, n=n)


def target_mask(site: Site, stratum: str) -> np.ndarray:
    """The stratum's mask on the coarse index, taken at each coarse sample's start (its first fine sample)."""
    fine = site.levels.index.get_indexer(site.coarse.index)
    mask = np.asarray(site.masks[stratum], dtype=bool)
    out = np.zeros(len(site.coarse.index), dtype=bool)
    ok = fine >= 0
    out[ok] = mask[fine[ok]]
    return out


class CoarseLayout:
    """The coarse slice [lo, hi) of a stratum's block, its block mask and target mask on that slice.

    ``empty`` is True when the block holds no coarse sample; the other attributes are then unset.
    The method modules subclass it with the readers they need.
    """

    def __init__(self, site: Site, stratum: str) -> None:
        block = nulls.block_of(site, stratum)
        self.block_days = block.block_days
        cpos = nulls.coarse_positions(site, block.positions)
        self.empty = cpos.size == 0
        if self.empty:
            return
        self.lo, self.hi = int(cpos[0]), int(cpos[-1]) + 1
        self.positions = cpos - self.lo
        self.block = np.zeros(self.hi - self.lo, dtype=bool)
        self.block[self.positions] = True
        self.target = target_mask(site, stratum)[self.lo:self.hi] & self.block
        self._site = site

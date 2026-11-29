"""Process-wide PyTorch CPU threading configuration.

CPU LSTM matmuls are the dominant cost of both cold-start training and portion
scoring. PyTorch sizes its thread pools from the host's cores, but inside a
container ``os.cpu_count()`` reports the host's cores, not the cgroup CPU
quota: in production 48 threads ran on an 8-CPU quota and a cold-start
training did not finish in 12 minutes (53 s with 2 threads).
``configure_torch_threads`` sets both pools from ``src.config``
(``TORCH_NUM_THREADS``: env override, else the effective CPU quota capped at
``TORCH_MAX_THREADS_DEFAULT``; ``TORCH_NUM_INTEROP_THREADS``) and logs the
choice once. Every process entry point that runs torch calls it at startup:
the API lifespan, the worker, and the training/scoring scripts.
"""

from __future__ import annotations

import logging

from src.config import (
    TORCH_NUM_INTEROP_THREADS,
    TORCH_NUM_THREADS,
    TORCH_NUM_THREADS_SOURCE,
    effective_cpu_count,
)

logger = logging.getLogger(__name__)

_configured = False


def configure_torch_threads() -> int:
    """Pin the PyTorch intra-op and inter-op pools. Idempotent; returns the intra-op count.

    ``torch.set_num_threads`` is process-global and may be called at any time.
    ``torch.set_num_interop_threads`` may only be called before the first
    inter-op parallel work; if that has already happened the inter-op pool is
    left as is and a warning is logged.
    """
    global _configured
    import torch

    if _configured:
        return torch.get_num_threads()

    if TORCH_NUM_THREADS > 0:
        torch.set_num_threads(TORCH_NUM_THREADS)
    if TORCH_NUM_INTEROP_THREADS > 0 and torch.get_num_interop_threads() != TORCH_NUM_INTEROP_THREADS:
        try:
            torch.set_num_interop_threads(TORCH_NUM_INTEROP_THREADS)
        except RuntimeError as exc:
            logger.warning("Could not set torch inter-op threads to %d: %s",
                           TORCH_NUM_INTEROP_THREADS, exc)
    _configured = True
    logger.info(
        "PyTorch CPU threads configured: intra_op=%d interop=%d "
        "(TORCH_NUM_THREADS=%d from %s; effective CPUs=%d)",
        torch.get_num_threads(),
        torch.get_num_interop_threads(),
        TORCH_NUM_THREADS,
        TORCH_NUM_THREADS_SOURCE,
        effective_cpu_count(),
    )
    return torch.get_num_threads()

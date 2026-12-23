"""Process-wide OnlineLearningManager for the API's online-learning hooks.

Two kept paths feed the per-tenant online learner: the comprehensive pipeline
(``_observe_online_learner``) and the incident verdict route
(``feedback_integrated._observe_online_learner_from_feedback``). Both call
``get_online_learning_manager`` and wrap the call in ``try/except``.

This lived in ``src/api/routes/learning.py`` until the ``/api/learning/*``
routes were removed (no caller). Behaviour is unchanged: there is no shared
base model, so the first call raises HTTP 503 (BACKLOG-12).
"""

from __future__ import annotations

from typing import Optional

from fastapi import HTTPException, status

from src.models.lstm_vae import LSTMVAE
from src.models.online_learner import OnlineLearningManager

_manager: Optional[OnlineLearningManager] = None


def _load_base_model() -> LSTMVAE:
    """Load the base LSTM-VAE that online learning adapts from.

    There is no shared base model to load. This once asked
    ``get_cached_detector`` for the filesystem baseline, which resolved to
    ``models/baseline.pt`` — a path excluded from the image by
    ``.dockerignore`` and present in no environment — so every call raised.

    The manager is a process-wide singleton with no tenant in scope, so it
    cannot resolve a per-tenant deployment here; making online learning
    per-tenant is tracked as BACKLOG-12. Until then this fails fast with an
    accurate explanation instead of a missing-file error.
    """
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=(
            "Online learning is unavailable: it requires a shared base model, "
            "and this deployment resolves models per tenant from the database "
            "artifact store with no shared baseline. Tracked as BACKLOG-12."
        ),
    )


def get_online_learning_manager() -> OnlineLearningManager:
    """Return the singleton OnlineLearningManager, creating it on first use."""
    global _manager
    if _manager is None:
        _manager = OnlineLearningManager(base_model=_load_base_model())
    return _manager

"""The LSTM-VAE env switch as the API and workers read it (ADR-055 §3, D-B1).

``src.config.LSTM_VAE_ENABLED`` is parsed once at import (ml-engineer, LV-1).
Consumers call :func:`lstm_enabled`, which reads the module attribute at call
time, so a test can monkeypatch ``src.config.LSTM_VAE_ENABLED``. No state is
cached here.
"""

from __future__ import annotations

import src.config

LSTM_DISABLED_REASON = src.config.LSTM_DISABLED_REASON
LSTM_DISABLED_DETAIL = "LSTM-VAE is disabled (LSTM_VAE_ENABLED=false)"


def lstm_enabled() -> bool:
    """True unless ``LSTM_VAE_ENABLED`` turned the LSTM-VAE off."""
    return bool(src.config.LSTM_VAE_ENABLED)

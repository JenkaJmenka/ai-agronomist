"""Pretrained time-series model, forecast residual, offline spike (ADR-029 §4, task RR-5).

Modules:
    forecast_detector  ForecastResidualDetector on a forecaster interface

The pretrained package is never imported here: it lives in a scratch virtual
environment outside the repository (see ``tests/research/results/foundation_preflight.md``).
Research code only; nothing under ``src/`` imports it.
"""

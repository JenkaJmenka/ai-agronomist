"""Relation-residual layer, offline library (ADR-029 §2, task RR-3).

Modules:
    channels  channel table -> model plan (targets, predictors, covariates)
    features  per-target inputs: predictors and covariates at lags, hour of day
    models    one interface, two families: ridge and boosted trees
    rule      residual, per-hour robust scale, persistent-residual rule, calibrate_k
    response  the response test (stuck / offset / undefined / other)
    detector  RelationResidualDetector, a Detector of the injection harness

Relations are learned per site from clean data. No channel name and no relation
is written into this code: channel names live only in the JSON tables under
``tables/`` and in the tests. Research code only; nothing under ``src/``
imports it.
"""

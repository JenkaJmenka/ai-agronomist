"""Keys of ``RawReading.data`` that annotate a row and are not channels.

``csv_persist.py`` writes the per-row anomaly annotation into the reading's
data dict under these keys (``anomaly_columns``, ``anomaly_detectors``). They
are not sensors: the site inventory never declares them as channels, the
channel readers hide any row stored with one of them before this rule existed,
and the evidence pack drops them (ADR-038 §4).
"""

from __future__ import annotations

ANNOTATION_KEYS: frozenset[str] = frozenset({"anomaly_columns", "anomaly_detectors"})

__all__ = ["ANNOTATION_KEYS"]

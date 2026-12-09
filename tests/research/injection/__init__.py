"""Offline per-week fault-injection harness (ADR-029 §3, continuing ADR-016 A.1).

Modules:
    weeks         the 25 clean weeks and week slicing
    corpus        raw tenant frame in place, and a writer for the source CSV format
    faults        fault families, event schedule, injection, clean hour band
    metrics       alerts, episodes, recall / clean coincidence, Wilson, budget
    detector_api  the Detector protocol and ``evaluate``

Research code only: it changes nothing under ``src/`` and holds no customer data.
"""

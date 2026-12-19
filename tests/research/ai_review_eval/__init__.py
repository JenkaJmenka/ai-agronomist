"""Exploration run of the product's AI review on the KB-13 test episodes (ADR-094, task AG3-1).

Offline research code: the card tool (``cards.py``), the one-arm runner (``run.py``) and the scorer
(``score.py``). EXPLORATION, never a gate reading: no tool here computes a decision word. Nothing under
``src/`` imports this package; the tests use a fake provider and make no paid call.
"""

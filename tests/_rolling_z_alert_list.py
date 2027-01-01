"""The one way a test runs the upload with rolling z alerting on every scored column.

ADR-101 section 11.7.9 (T-ST-3) narrowed ``src.config.ROLLING_Z_ALERT_COLUMNS``
to the air temperature and humidity columns. Many tests use fixture A
(tests/fixtures/native_dec_stuck_fault.csv) as "an upload with rolling-z rows",
and fixture A's statistical rows are all on pipe, deficit and canopy columns.
Those tests test a MECHANISM (chunk invariance, baseline exclusion, recovery
tag, grouping, stuck routing, episode persistence, the explanation offer), not
the allow-list, so they keep their fixture and numbers and pin the path before
T-ST-3 (``None``: every scored column may alert) here.

Mechanism tests pin the path before T-ST-3 here; the product value is pinned by
tests/parity/test_upload_statistical_snapshot.py and by
test_default_allows_the_two_air_columns_only
(tests/models/test_rolling_z_alert_columns.py).

The pin must be active while the upload RUNS (the predicate reads the module
attribute at call time), so enter it around the upload call, not the assertion.
``pytest.MonkeyPatch.context()`` makes it usable from fixtures of any scope.
"""

from __future__ import annotations

import contextlib
from typing import Iterator

import pytest


@contextlib.contextmanager
def every_scored_column_alerts() -> Iterator[None]:
    """Run the enclosed block with ``ROLLING_Z_ALERT_COLUMNS = None``."""
    from src import config

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(config, "ROLLING_Z_ALERT_COLUMNS", None)
        yield

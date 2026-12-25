"""Chunk invariance of the statistical hit set at the product allow-list (T-ST-3).

tests/workers/test_stat_chunk_invariance.py tests the mechanism on fixture A,
whose rolling-z rows are all on pipe, deficit and canopy columns, so it pins
the path before ADR-101 section 11.7.9. This file runs the same comparison at
the product default (rolling z alerts on ``temperature`` and ``humidity``
only) on the generated case ``humidity_step`` (tests/parity/_upload_synthetic_base.py).
It shares no pin and no cache with the mirrored module: only its stateless
helpers are imported, and the sync runs are not cached.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src import config
from src.api.services.cold_run_upload import run_cold_run_upload
from src.vendors.csv_adapter import CSVAdapter
from tests.parity import _upload_synthetic_base as usb
from tests.workers.test_stat_chunk_invariance import (
    CHUNK_SIZES,
    GH_ID,
    TENANT,
    _mock_detector,
    _run_async_pipeline,
    _stat_hit_set,
)

AIR_COLUMNS = ("temperature", "humidity")


async def _run_sync(csv_path: Path, chunk_size: int) -> Any:
    adapter = CSVAdapter({"filepath": str(csv_path)})
    adapter.connect()
    response, _ = await run_cold_run_upload(
        tmp_path=str(csv_path),
        adapter=adapter,
        detector=_mock_detector(),
        tenant_id=TENANT,
        greenhouse_id=GH_ID,
        chunk_size=chunk_size,
    )
    return response


def _hits(response: Any) -> set[tuple[str, str]]:
    return {(ts, column) for ts, column, _z in _stat_hit_set(response)}


@pytest.mark.asyncio
async def test_air_column_hit_set_is_chunk_invariant(tmp_path: Path) -> None:
    assert config.ROLLING_Z_ALERT_COLUMNS == AIR_COLUMNS
    (case,) = [c for c in usb.build_cases() if c.case_id == "humidity_step"]
    assert len(case.rows) == usb.N_ROWS == 864
    csv_path = usb.write_csv(case.rows, tmp_path / "humidity_step.csv")

    reference = _hits(await _run_sync(csv_path, 10**7))
    assert reference, "humidity_step gave no statistical hit at the product default"
    assert {column for _ts, column in reference} <= set(AIR_COLUMNS), sorted(reference)

    for chunk_size in CHUNK_SIZES:
        measured = _hits(await _run_sync(csv_path, chunk_size))
        assert measured == reference, (
            f"sync chunk {chunk_size}: only in reference {sorted(reference - measured)}, "
            f"only in chunk {sorted(measured - reference)}"
        )
        async_result, _ = await _run_async_pipeline(csv_path, chunk_size)
        async_hits = _hits(async_result)
        assert async_hits == reference, (
            f"async chunk {chunk_size}: only in reference {sorted(reference - async_hits)}, "
            f"only in async {sorted(async_hits - reference)}"
        )

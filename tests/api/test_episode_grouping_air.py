"""Statistical alert rows group into episodes at the product allow-list (T-ST-3).

tests/api/test_episode_grouping.py::TestFixtureAEpisodes tests grouping on
fixture A, whose statistical rows are all on pipe, deficit and canopy columns,
so it pins the path before ADR-101 section 11.7.9. This file tests the same
property at the product default (rolling z alerts on ``temperature`` and
``humidity`` only) on the generated case ``humidity_step``
(tests/parity/_upload_synthetic_base.py). Only the mirrored module's upload
helper is imported; it carries no pin and no cache.
"""

from __future__ import annotations

from pathlib import Path

from src import config
from tests.api.test_episode_grouping import _run_fixture_through_upload
from tests.parity import _upload_synthetic_base as usb

AIR_COLUMNS = ("temperature", "humidity")


def _is_statistical(detector: str | None) -> bool:
    return "statistical" in (detector or "").split("+")


def test_humidity_step_rows_group_into_episodes(tmp_path: Path) -> None:
    assert config.ROLLING_Z_ALERT_COLUMNS == AIR_COLUMNS
    (case,) = [c for c in usb.build_cases() if c.case_id == "humidity_step"]
    assert len(case.rows) == usb.N_ROWS == 864
    csv_path = usb.write_csv(case.rows, tmp_path / "humidity_step.csv")

    response, _ = _run_fixture_through_upload(csv_path)

    rows = [
        h for h in response.high_anomalies
        if _is_statistical(h.detector) and h.column == "humidity"
    ]
    episodes = [
        e for e in response.episodes or []
        if _is_statistical(e.detector) and e.channel == "humidity"
    ]
    assert len(rows) >= 2, f"humidity_step gave {len(rows)} statistical humidity rows"
    assert episodes, "humidity_step gave no statistical humidity episode"
    # The property: rows are grouped, not one episode per row.
    assert len(episodes) < len(rows), (
        f"{len(rows)} statistical humidity rows produced {len(episodes)} episodes -- not grouped"
    )
    assert sum(e.sample_count for e in episodes) >= len(rows) > len(episodes)

"""Today's rules as a harness ``Detector``: the real upload path (ADR-029 §3.3).

``RulesUploadDetector.alerts(raw_frame)`` does what an operator's upload does,
and nothing else:

1. the raw frame is written in the source CSV format (``corpus.write_raw_csv``)
   to a temporary file in the system temp directory, outside the repository;
2. ``run_cold_run_upload`` (``src/api/services/cold_run_upload.py:254``) scores
   that file with ``CSVAdapter`` and its default profile, ``BATCH_PROFILE``,
   exactly as ``tests/models/test_detection_accuracy_tenant.py:228-248`` does
   on the tenant file. No ``persist_db``;
3. the LSTM is the constant-score stand-in of
   ``tests/api/test_fixture_a_stuck_contract.py:69-77``. Since ADR-014 B9 the
   LSTM gives a score only, so it cannot change an alert;
4. every rule alert of the response (``high_anomalies``: statistical, stuck,
   MAD spike, OOB, noise) becomes one ``Alert`` with its channel and timestamp.
   The timestamp is the response's ``timestamp`` (for a stuck alert, the
   freeze onset; ``detected_ts`` is later by the gate's 6 h);
5. the temporary file is deleted, also when the upload raises.

Nothing here re-implements a detector.
"""

from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

import pandas as pd

from src.api.services.cold_run_upload import run_cold_run_upload
from src.vendors.csv_adapter import CSVAdapter
from tests.api.test_fixture_a_stuck_contract import _mock_detector, detector_members
from tests.research.injection.corpus import write_raw_csv
from tests.research.injection.metrics import Alert

REPO_ROOT = Path(__file__).resolve().parents[3]

# Detector labels in ``high_anomalies`` that are not rules. A merged row
# ("lstm+statistical") keeps its rule member.
NON_RULE_MEMBERS = frozenset({"lstm", ""})

_TENANT_ID = "research_rr2_baseline"
_GREENHOUSE_ID = "gh_research_rr2_baseline"


def rule_label(detector: str | None) -> str | None:
    """The rule part of a response label; ``None`` for an LSTM-only row."""
    members = sorted(detector_members(detector) - NON_RULE_MEMBERS)
    return "+".join(members) if members else None


def alerts_from_response(response: Any) -> list[Alert]:
    """One ``Alert`` per rule alert of an upload response, in response order."""
    out: list[Alert] = []
    for hit in response.high_anomalies:
        label = rule_label(hit.detector)
        if label is None or not hit.column:
            continue
        out.append(Alert(channel=str(hit.column), timestamp=pd.Timestamp(hit.timestamp), detector=label))
    return out


def _temp_csv_path() -> Path:
    fd, name = tempfile.mkstemp(prefix="rr2_upload_", suffix=".csv")
    os.close(fd)
    path = Path(name).resolve()
    if path.is_relative_to(REPO_ROOT):
        path.unlink()
        raise RuntimeError(f"temporary upload file {path} would lie inside the repository")
    return path


class RulesUploadDetector:
    """The upload path's rule detectors on a raw frame (see the module docstring)."""

    name = "rules_upload"

    def __init__(self, chunk_size: int | None = None) -> None:
        # ``None`` keeps run_cold_run_upload's own default chunk size.
        self.chunk_size = chunk_size
        self.last_response: Any = None

    def upload(self, raw_frame: pd.DataFrame) -> Any:
        """``run_cold_run_upload`` on ``raw_frame`` written to a temporary file."""
        path = _temp_csv_path()
        previous = logging.root.manager.disable
        logging.disable(logging.CRITICAL)
        try:
            write_raw_csv(raw_frame, path)
            adapter = CSVAdapter({"filepath": str(path)})
            adapter.connect()
            try:
                kwargs: dict[str, Any] = {}
                if self.chunk_size is not None:
                    kwargs["chunk_size"] = self.chunk_size
                response, _ = asyncio.run(
                    run_cold_run_upload(
                        tmp_path=str(path),
                        adapter=adapter,
                        detector=_mock_detector(),
                        tenant_id=_TENANT_ID,
                        greenhouse_id=_GREENHOUSE_ID,
                        **kwargs,
                    )
                )
            finally:
                adapter.disconnect()
        finally:
            logging.disable(previous)
            path.unlink(missing_ok=True)
        self.last_response = response
        return response

    def alerts(self, raw_frame: pd.DataFrame) -> list[Alert]:
        return alerts_from_response(self.upload(raw_frame))

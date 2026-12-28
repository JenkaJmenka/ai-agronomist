"""Off-only kill switch for site-detector alerting (ADR-045 §5, RD-1).

``site_detector_alerting_after_force_off`` is tested with literal dicts, so these
tests do not depend on the gate record. The wiring in ``src/config.py`` is tested
in a fresh interpreter per case: reloading ``src.config`` here would rebind the
dict that other modules already imported.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, Optional

import pytest

from src.config import (
    SITE_DETECTOR_ALERTING_FORCE_OFF_ENV,
    site_detector_alerting_after_force_off,
)

ENV_NAME = "SITE_DETECTOR_ALERTING_FORCE_OFF"
REPO_ROOT = Path(__file__).resolve().parents[2]

# Every raw value used by the tests below; test_never_switches_on runs them all.
RAW_VALUES = [None, "", "   ", "all", " ALL ", "a", "a, b", " A ,b,", "a,bb,c", "bb"]


def _abc() -> Dict[str, bool]:
    return {"a": True, "b": True, "c": True}


def _warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.levelno == logging.WARNING]


def test_env_constant_names_the_variable() -> None:
    assert SITE_DETECTOR_ALERTING_FORCE_OFF_ENV == ENV_NAME


def test_unset_empty_and_blank_change_nothing() -> None:
    enabled = {"a": True, "b": False, "c": True}
    for raw in (None, "", "   "):
        result = site_detector_alerting_after_force_off(enabled, raw)
        assert result == enabled
        assert result is not enabled
        assert list(result) == list(enabled)


def test_all_forces_every_id_off() -> None:
    for raw in ("all", " ALL "):
        result = site_detector_alerting_after_force_off(_abc(), raw)
        assert result == {"a": False, "b": False, "c": False}
        assert list(result) == ["a", "b", "c"]


def test_listed_ids_are_forced_off_and_others_kept() -> None:
    assert site_detector_alerting_after_force_off(_abc(), "a") == {"a": False, "b": True, "c": True}
    assert site_detector_alerting_after_force_off(_abc(), "a, b") == {"a": False, "b": False, "c": True}
    assert site_detector_alerting_after_force_off(_abc(), " A ,b,") == {"a": False, "b": False, "c": True}


def test_unknown_id_forces_every_id_off(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        result = site_detector_alerting_after_force_off(_abc(), "a,bb,c")
    assert result == {"a": False, "b": False, "c": False}
    warnings = _warnings(caplog)
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert ENV_NAME in message
    assert "bb" in message
    assert "unknown" in message


@pytest.mark.parametrize(
    "enabled",
    [
        {"a": False, "b": False, "c": False},
        {"a": True, "b": False, "c": True},
    ],
)
def test_never_switches_on(enabled: Dict[str, bool]) -> None:
    false_keys = [k for k, v in enabled.items() if v is not True]
    for raw in RAW_VALUES:
        result = site_detector_alerting_after_force_off(dict(enabled), raw)
        assert set(result) == set(enabled), raw
        for key in false_keys:
            assert result[key] is False, (raw, key)
        for key, value in result.items():
            assert value in (True, False)
            if value:
                assert enabled[key] is True, (raw, key)


def test_input_is_not_mutated() -> None:
    for raw in RAW_VALUES:
        enabled = {"a": True, "b": False, "c": True}
        snapshot = dict(enabled)
        result = site_detector_alerting_after_force_off(enabled, raw)
        assert enabled == snapshot, raw
        assert list(enabled) == list(snapshot), raw
        assert result is not enabled, raw


def test_nonempty_value_logs_one_warning(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        site_detector_alerting_after_force_off(_abc(), None)
    assert _warnings(caplog) == []
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        site_detector_alerting_after_force_off(_abc(), "a")
    warnings = _warnings(caplog)
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert ENV_NAME in message
    assert "'a'" in message


# ---------------------------------------------------------------------------
# Wiring: src/config.py applies the function to the shipped dict at import.
# ---------------------------------------------------------------------------


def _shipped_dict(raw: Optional[str]) -> Dict[str, bool]:
    env = dict(os.environ)
    env.pop(ENV_NAME, None)
    if raw is not None:
        env[ENV_NAME] = raw
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import json, src.config as c; print(json.dumps(c.SITE_DETECTOR_ALERTING_ENABLED))",
        ],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    lines = proc.stdout.strip().splitlines()
    assert lines, proc.stderr
    parsed = json.loads(lines[-1])
    assert isinstance(parsed, dict)
    return parsed


def test_env_unset_keeps_the_merged_values() -> None:
    # The PR-G3 gate record of 2026-12-10, the ADR-107 D8 record, and the
    # ADR-101 section 11.10 record (Eugene, 2026-12-28) for the last two ids.
    assert _shipped_dict(None) == {
        "stuck_tolerant": True,
        "pair_psychrometric": False,
        "pair_air_canopy": True,
        "pair_redundant": False,
        "activity_in_empty_house": True,
        "setpoint_not_reached": True,
        "pinned_at_limit": True,
    }


def test_env_list_of_the_other_five_kinds_leaves_only_the_two_shown_kinds_on() -> None:
    # The exact production string of ADR-101 section 11.10.5.
    forced = _shipped_dict("stuck_tolerant,pair_psychrometric,pair_air_canopy,pair_redundant,activity_in_empty_house")
    assert forced == {
        "stuck_tolerant": False,
        "pair_psychrometric": False,
        "pair_air_canopy": False,
        "pair_redundant": False,
        "activity_in_empty_house": False,
        "setpoint_not_reached": True,
        "pinned_at_limit": True,
    }


def test_env_all_forces_every_shipped_id_off() -> None:
    unset = _shipped_dict(None)
    forced = _shipped_dict("all")
    assert set(forced) == set(unset)
    assert forced and all(value is False for value in forced.values())


def test_env_one_id_forces_only_that_id_off() -> None:
    unset = _shipped_dict(None)
    forced = _shipped_dict("stuck_tolerant")
    assert unset["stuck_tolerant"] is True
    assert forced["stuck_tolerant"] is False
    assert set(forced) == set(unset)
    for key, value in unset.items():
        if key != "stuck_tolerant":
            assert forced[key] == value, key

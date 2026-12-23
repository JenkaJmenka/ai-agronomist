"""scripts/reset_remote_db.py refuses to DROP SCHEMA without explicit consent."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "reset_remote_db.py"
_URL = "postgresql://u:p@db.dev.local:5432/dev"
_OK_ARGS = ["--yes-i-know", "--confirm-host", "db.dev.local"]
_OK_ENV = {"ENVIRONMENT": "development", "DATABASE_URL": _URL}


def _load():
    spec = importlib.util.spec_from_file_location("reset_remote_db_under_test", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def script():
    return _load()


def test_all_guards_pass_returns_asyncpg_url(script) -> None:
    assert script.check_reset_allowed(_OK_ARGS, _OK_ENV) == (
        "postgresql+asyncpg://u:p@db.dev.local:5432/dev"
    )


@pytest.mark.parametrize(
    ("argv", "env_update", "reason"),
    [
        ([], {}, "--yes-i-know"),
        (["--yes-i-know"], {}, "--confirm-host"),
        (["--yes-i-know", "--confirm-host", "other.host"], {}, "--confirm-host"),
        (_OK_ARGS, {"ENVIRONMENT": "production"}, "ENVIRONMENT"),
        (_OK_ARGS, {"ENVIRONMENT": " Production "}, "ENVIRONMENT"),
        (_OK_ARGS, {"ENVIRONMENT": ""}, "ENVIRONMENT"),
        (_OK_ARGS, {"RAILWAY_ENVIRONMENT_NAME": "production"}, "RAILWAY_ENVIRONMENT_NAME"),
        (_OK_ARGS, {"DATABASE_URL": ""}, "DATABASE_URL"),
    ],
)
def test_refuses(script, argv, env_update, reason) -> None:
    env = {**_OK_ENV, **env_update}
    with pytest.raises(SystemExit) as exc:
        script.check_reset_allowed(argv, env)
    assert exc.value.code != 0
    assert reason in str(exc.value.code)


def test_unset_environment_counts_as_production(script) -> None:
    with pytest.raises(SystemExit, match="unset"):
        script.check_reset_allowed(_OK_ARGS, {"DATABASE_URL": _URL})


def test_script_run_without_flags_never_connects() -> None:
    """End to end: the CLI exits non-zero before it opens a connection."""
    proc = subprocess.run(
        [sys.executable, str(_SCRIPT)],
        env={"ENVIRONMENT": "production", "DATABASE_URL": _URL, "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode != 0
    assert "Refused" in proc.stderr
    assert "Connecting" not in proc.stdout

"""ADR-055 D-B1: the LSTM_VAE_ENABLED env switch and its pure parser (LV-1)."""

import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.config import lstm_vae_enabled_from_env

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_LOGGER = "src.config"


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_unset_and_empty_keep_the_lstm_on(raw, caplog):
    with caplog.at_level(logging.WARNING, logger=CONFIG_LOGGER):
        assert lstm_vae_enabled_from_env(raw) is True
    assert caplog.records == []


@pytest.mark.parametrize("raw", ["0", "false", "FALSE", " no ", "Off"])
def test_false_tokens_turn_it_off(raw, caplog):
    with caplog.at_level(logging.WARNING, logger=CONFIG_LOGGER):
        assert lstm_vae_enabled_from_env(raw) is False
    assert caplog.records == []


@pytest.mark.parametrize("raw", ["1", "true", "Yes", "ON"])
def test_true_tokens_keep_it_on(raw, caplog):
    with caplog.at_level(logging.WARNING, logger=CONFIG_LOGGER):
        assert lstm_vae_enabled_from_env(raw) is True
    assert caplog.records == []


@pytest.mark.parametrize("raw", ["flase", "disabled"])
def test_unknown_value_keeps_it_on_and_warns(raw, caplog):
    with caplog.at_level(logging.WARNING, logger=CONFIG_LOGGER):
        assert lstm_vae_enabled_from_env(raw) is True
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert raw in message
    assert "LSTM_VAE_ENABLED" in message
    assert "stays on" in message


def _import_flag(env):
    result = subprocess.run(
        [sys.executable, "-c", "import src.config as c; print(c.LSTM_VAE_ENABLED)"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip().splitlines()[-1]


def test_module_reads_the_variable_at_import():
    unset_env = {k: v for k, v in os.environ.items() if k != "LSTM_VAE_ENABLED"}
    assert _import_flag(unset_env) == "True"

    off_env = dict(unset_env, LSTM_VAE_ENABLED="false")
    assert _import_flag(off_env) == "False"

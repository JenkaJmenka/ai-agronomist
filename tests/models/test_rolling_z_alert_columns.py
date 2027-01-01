"""ROLLING_Z_ALERT_COLUMNS and its predicate (ADR-101 section 11.7.9, T-ST-6).

The allow-list is inert in T-ST-6: nothing in src/ calls the predicate yet.
These tests pin its semantics so that T-ST-3b can rely on them.
"""

from __future__ import annotations

from src import config
from src.models.cold_run_detector import (
    is_cold_run_stat_column,
    is_rolling_z_alert_column,
)


def test_default_allows_the_two_air_columns_only() -> None:
    # The ONE test that pins the default (re-pointed by T-ST-3, ADR-101
    # section 11.7.9): only the canonical air columns may alert.
    assert config.ROLLING_Z_ALERT_COLUMNS == ("temperature", "humidity")
    for name in ("temperature", "humidity"):
        assert is_rolling_z_alert_column(name) is True, name
    for name in (
        "measured_pipe_1_temp",
        "measured_hd",
        "measured_plant_temp",
        "psychrometric",
    ):
        assert is_rolling_z_alert_column(name) is False, name


def test_a_tuple_allows_exact_names_only(monkeypatch) -> None:
    monkeypatch.setattr(config, "ROLLING_Z_ALERT_COLUMNS", ("temperature", "humidity"))
    assert is_rolling_z_alert_column("temperature") is True
    assert is_rolling_z_alert_column("humidity") is True
    for name in (
        "measured_pipe_1_temp",
        "measured_hd",
        "measured_plant_temp",
        "psychrometric",
        "Temperature",
        "temperature_2",
    ):
        assert is_rolling_z_alert_column(name) is False, name


def test_an_empty_tuple_allows_nothing(monkeypatch) -> None:
    monkeypatch.setattr(config, "ROLLING_Z_ALERT_COLUMNS", ())
    assert is_rolling_z_alert_column("temperature") is False
    assert is_rolling_z_alert_column("humidity") is False


def test_the_list_is_read_at_call_time(monkeypatch) -> None:
    from src.models.cold_run_detector import is_rolling_z_alert_column as predicate

    assert predicate("measured_pipe_1_temp") is False  # default: air columns only
    monkeypatch.setattr(config, "ROLLING_Z_ALERT_COLUMNS", ("temperature",))
    assert predicate("measured_pipe_1_temp") is False
    assert predicate("temperature") is True
    monkeypatch.setattr(config, "ROLLING_Z_ALERT_COLUMNS", ("measured_pipe_1_temp",))
    assert predicate("measured_pipe_1_temp") is True
    assert predicate("temperature") is False


def test_the_list_does_not_change_the_scored_columns(monkeypatch) -> None:
    monkeypatch.setattr(config, "ROLLING_Z_ALERT_COLUMNS", ("temperature", "humidity"))
    for name in ("measured_pipe_1_temp", "measured_hd", "measured_plant_temp"):
        assert is_cold_run_stat_column(name) is True, name
        assert is_rolling_z_alert_column(name) is False, name

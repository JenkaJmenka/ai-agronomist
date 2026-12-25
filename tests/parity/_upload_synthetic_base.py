"""The generated base and the nine named uploads of ADR-101 section 11.7.6 (task T-ST-2).

One base for all nine cases. Every column is a closed formula of the row index:
a daily sine plus a small jitter made of two short sines. There is no random
generator and no file is read, so the CSV is the same on every machine. Only
the header names are copied, as string literals, from line 1 of
``tests/fixtures/native_july_clearsky.csv``, so that the CSV adapter maps them
as it maps that fixture.

Each case is the base with ONE injected event. Only the columns named for the
case leave the base; ``measured_hd`` is recomputed from the case's written
temperature and humidity (rule (e) of the T-ST-2 spec) in every case except
``hd_mismatch_pair``, where it stays on its base course.

The base is quieter than a real greenhouse day (the 24 h standard deviations
are written below). So the event sizes here say WHICH channels and rules
report, not how large an event must be on a real day.

The ``situation`` and ``expect`` labels are the architect's proposal (ADR-101
sections 11.7.2 and 11.7.6, task T-ST-2), not Eugene's confirmation. This module
does not choose them.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.models.psychrometric_validator import calculate_humidity_deficit

ROWS_PER_DAY = 288  # 5-minute rows
STEP = timedelta(minutes=5)
START = datetime(2026, 7, 1, 0, 0, tzinfo=timezone.utc)
N_ROWS = 3 * ROWS_PER_DAY  # 2026-07-01 00:00 .. 2026-07-03 23:55
DECIMALS = 2  # the CSV holds two decimals, as the July fixture does

# Event rows. Both leave at least 288 rows (the rolling window,
# COLD_RUN_STAT_ROLLING_WINDOW) of base before the event.
MIDDAY_ROW = 2 * ROWS_PER_DAY + 11 * 12  # 2026-07-03 11:00
DAWN_ROW = 2 * ROWS_PER_DAY + 6 * 12  # 2026-07-03 06:00
# Rows after the last changed row (and before the first one) that still count
# as the event when is_alert is decided: 2 h.
WINDOW_MARGIN_ROWS = 24

# Header literals from line 1 of tests/fixtures/native_july_clearsky.csv.
TIMESTAMP_HEADER = "Timestamp"
HEADER: dict[str, str] = {
    "temperature": "Measured Greenhouse Temp (°C) [connext2:Compartment 1]",
    "humidity": "Measured Relative Humidity (%) [connext2:Compartment 1]",
    "measured_hd": "Measured Humidity Deficit (g/m³) [connext2:Compartment 1]",
    "measured_pipe_1_temp": "Measured Pipe 1 Temp (°C) [connext2:COMPARTMENT 1 PIPE TEMP 1]",
    "measured_plant_temp": "Measured Plant Temp (°C) [connext2:Compartment 1]",
}
COLUMNS: tuple[str, ...] = tuple(HEADER)
FORMULA_COLUMNS: tuple[str, ...] = (
    "temperature", "humidity", "measured_pipe_1_temp", "measured_plant_temp",
)


@dataclass(frozen=True)
class Series:
    """``mean + amplitude * sin(day - pi/2) + jitter * (sin(2 pi j / 7.3) + 0.6 sin(2 pi j / 3.7 + 1))``.

    ``day`` is ``2 pi i / 288``: the daily cycle has its minimum at 00:00 and
    its maximum at 12:00. ``j`` is ``i + jitter_shift``. The jitter keeps every
    column from holding one written value on consecutive rows (a flat series
    fires stuck_fault). Humidity's jitter is shifted so that it does not cancel
    the air temperature's jitter in the computed deficit.
    """

    mean: float
    amplitude: float
    jitter: float
    jitter_shift: float = 0.0

    def at(self, i: int) -> float:
        day = 2.0 * math.pi * i / ROWS_PER_DAY
        j = i + self.jitter_shift
        wiggle = math.sin(2.0 * math.pi * j / 7.3) + 0.6 * math.sin(2.0 * math.pi * j / 3.7 + 1.0)
        return self.mean + self.amplitude * math.sin(day - math.pi / 2.0) + self.jitter * wiggle


# Daily spread (peak to peak = 2 x amplitude) and the 24 h standard deviation
# MEASURED on rows 0..287 of the written base (population std, ddof 0);
# test_base_is_generated_and_clean recomputes it and compares with BASE_24H_STD.
#   temperature           21.0 +- 1.5 C, jitter 0.06 C   -> spread 3 C,      24 h std 1.061 C
#   humidity              70.0 +- 2.0 %, jitter 0.2 % (shifted 1.5 rows) -> spread 4 points, 24 h std 1.423 points
#     (in phase with the air: both peak at noon, so the deficit moves little)
#   measured_hd           computed from the two above    -> spread ~0.4 g/m3, 24 h std 0.086 g/m3
#   measured_pipe_1_temp  40.0 +- 3.0 C, jitter 0.1 C    -> spread 6 C,      24 h std 2.121 C
#   measured_plant_temp   21.5 +- 1.5 C, jitter 0.06 C   -> spread 3 C,      24 h std 1.061 C
BASE_SERIES: dict[str, Series] = {
    "temperature": Series(mean=21.0, amplitude=1.5, jitter=0.06),
    "humidity": Series(mean=70.0, amplitude=2.0, jitter=0.2, jitter_shift=1.5),
    "measured_pipe_1_temp": Series(mean=40.0, amplitude=3.0, jitter=0.1),
    "measured_plant_temp": Series(mean=21.5, amplitude=1.5, jitter=0.06),
}
BASE_24H_STD: dict[str, float] = {
    "temperature": 1.061,
    "humidity": 1.423,
    "measured_hd": 0.086,
    "measured_pipe_1_temp": 2.121,
    "measured_plant_temp": 1.061,
}

# Event sizes (see the report of T-ST-2 for the combinations tried).
PIPE_CYCLE_OFFSET_C = 15.0  # pipe on: base + 15 C; off: base
PIPE_CYCLE_HALF_ROWS = 12  # 1 h on, 1 h off
PIPE_CYCLE_HALVES = 6  # three on/off cycles
DEFICIT_TEMP_RISE_C = 2.0
DEFICIT_HUMIDITY_FALL_PTS = 8.0
DEFICIT_ROWS = 36  # 3 h, entered and left over DEFICIT_RAMP_ROWS rows
DEFICIT_RAMP_ROWS = 3
HUMIDITY_STEP_PTS = -20.0
AIR_STEP_C = 8.0
PAIR_TEMP_FALL_C = 9.0
PAIR_HUMIDITY_RISE_PTS = 25.0
PAIR_PULSE_ROWS = 6  # 30 min, then back on the base
PIPE_STEP_C = -20.0
CANOPY_STEP_C = 8.0

Row = dict[str, float]
Event = Callable[[int, Row], None]


def _written(value: float) -> float:
    return round(value, DECIMALS)


def _deficit(temperature: float, humidity: float) -> float:
    return _written(calculate_humidity_deficit(temperature, humidity))


def _rows(event: Event | None = None, *, deficit_from_base: bool = False) -> list[Row]:
    """The written rows of the base with ``event`` applied (rounded as in the CSV)."""
    rows: list[Row] = []
    for i in range(N_ROWS):
        base = {c: _written(BASE_SERIES[c].at(i)) for c in FORMULA_COLUMNS}
        row = dict(base)
        if event is not None:
            event(i, row)
            row = {c: _written(v) for c, v in row.items()}
        source = base if deficit_from_base else row
        row["measured_hd"] = _deficit(source["temperature"], source["humidity"])
        rows.append({c: row[c] for c in COLUMNS})
    return rows


def build_base() -> list[Row]:
    """The base as written to the CSV: no event."""
    return _rows()


# --------------------------------------------------------------------------
# The events
# --------------------------------------------------------------------------


def _pipe_cycle(i: int, row: Row) -> None:
    k = i - MIDDAY_ROW
    if 0 <= k < PIPE_CYCLE_HALF_ROWS * PIPE_CYCLE_HALVES and (k // PIPE_CYCLE_HALF_ROWS) % 2 == 0:
        row["measured_pipe_1_temp"] += PIPE_CYCLE_OFFSET_C


def _deficit_midday(i: int, row: Row) -> None:
    k = i - MIDDAY_ROW
    if 0 <= k < DEFICIT_ROWS:
        share = min(1.0, (k + 1) / DEFICIT_RAMP_ROWS, (DEFICIT_ROWS - k) / DEFICIT_RAMP_ROWS)
        row["temperature"] += DEFICIT_TEMP_RISE_C * share
        row["humidity"] -= DEFICIT_HUMIDITY_FALL_PTS * share


def _humidity_step(i: int, row: Row) -> None:
    if i >= MIDDAY_ROW:
        row["humidity"] += HUMIDITY_STEP_PTS


def _air_temp_step(i: int, row: Row) -> None:
    if i >= MIDDAY_ROW:
        row["temperature"] += AIR_STEP_C


def _pair_pulse(i: int, row: Row) -> None:
    if 0 <= i - DAWN_ROW < PAIR_PULSE_ROWS:
        row["temperature"] -= PAIR_TEMP_FALL_C
        row["humidity"] += PAIR_HUMIDITY_RISE_PTS


def _pipe_step(i: int, row: Row) -> None:
    if i >= MIDDAY_ROW:
        row["measured_pipe_1_temp"] += PIPE_STEP_C


def _canopy_step(i: int, row: Row) -> None:
    if i >= MIDDAY_ROW:
        row["measured_plant_temp"] += CANOPY_STEP_C


# --------------------------------------------------------------------------
# The cases
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class UploadCase:
    """One named upload: the written rows, the labels and the event window."""

    case_id: str
    situation: str
    expect: str
    channels: tuple[str, ...]
    event_rows: tuple[int, ...]  # rows where the injected event starts or changes level
    window: tuple[int, int]  # inclusive row range that decides is_alert
    changed_columns: tuple[str, ...]  # columns that leave the base (measured_hd aside)
    rows: list[Row]


def _window(first: int, last: int) -> tuple[int, int]:
    return max(0, first - WINDOW_MARGIN_ROWS), min(N_ROWS - 1, last + WINDOW_MARGIN_ROWS)


def build_cases() -> list[UploadCase]:
    """The nine uploads of the T-ST-2 spec, in its order."""
    cycle_switches = tuple(
        MIDDAY_ROW + h * PIPE_CYCLE_HALF_ROWS for h in range(PIPE_CYCLE_HALVES)
    )
    pair_rows = tuple(range(DAWN_ROW, DAWN_ROW + PAIR_PULSE_ROWS))
    deficit_last = MIDDAY_ROW + DEFICIT_ROWS - 1
    step = (MIDDAY_ROW,)
    return [
        UploadCase(
            "clean_day",
            "A quiet generated day with no event on any channel.",
            "quiet", COLUMNS, (), (0, N_ROWS - 1), (), build_base(),
        ),
        UploadCase(
            "pipe_cycle",
            "The pipe temperature switches between two levels a few times, as heating does.",
            "quiet", ("measured_pipe_1_temp",), cycle_switches,
            _window(cycle_switches[0], cycle_switches[-1]), ("measured_pipe_1_temp",),
            _rows(_pipe_cycle),
        ),
        UploadCase(
            "deficit_midday",
            "The humidity deficit rises fast for some hours at midday and returns, "
            "with air temperature and humidity consistent with it.",
            "quiet", ("measured_hd",), (MIDDAY_ROW, deficit_last),
            _window(MIDDAY_ROW, deficit_last), ("temperature", "humidity"),
            _rows(_deficit_midday),
        ),
        UploadCase(
            "humidity_step",
            "Relative humidity drops in one sample by tens of points and stays.",
            "alarm", ("humidity",), step, _window(MIDDAY_ROW, MIDDAY_ROW), ("humidity",),
            _rows(_humidity_step),
        ),
        UploadCase(
            "air_temp_step",
            "Air temperature jumps by several degrees in one sample and stays.",
            "alarm", ("temperature",), step, _window(MIDDAY_ROW, MIDDAY_ROW), ("temperature",),
            _rows(_air_temp_step),
        ),
        UploadCase(
            "hd_mismatch_pair",
            "Air temperature falls and humidity rises at the same rows while the measured "
            "humidity deficit stays on its course and disagrees with them.",
            "alarm", ("temperature", "humidity"), pair_rows,
            _window(pair_rows[0], pair_rows[-1]), ("temperature", "humidity"),
            _rows(_pair_pulse, deficit_from_base=True),
        ),
        UploadCase(
            "hd_agree_pair",
            "The same air temperature fall and humidity rise with a measured humidity "
            "deficit that agrees with them.",
            "quiet", ("temperature", "humidity"), pair_rows,
            _window(pair_rows[0], pair_rows[-1]), ("temperature", "humidity"),
            _rows(_pair_pulse),
        ),
        UploadCase(
            "pipe_step",
            "A pipe temperature falls to a far level in one sample and stays.",
            "undecided", ("measured_pipe_1_temp",), step, _window(MIDDAY_ROW, MIDDAY_ROW),
            ("measured_pipe_1_temp",), _rows(_pipe_step),
        ),
        UploadCase(
            "canopy_step",
            "The canopy temperature jumps by several degrees and stays while the air does not.",
            "undecided", ("measured_plant_temp",), step, _window(MIDDAY_ROW, MIDDAY_ROW),
            ("measured_plant_temp",), _rows(_canopy_step),
        ),
    ]


CASE_IDS: tuple[str, ...] = (
    "clean_day", "pipe_cycle", "deficit_midday", "humidity_step", "air_temp_step",
    "hd_mismatch_pair", "hd_agree_pair", "pipe_step", "canopy_step",
)


# --------------------------------------------------------------------------
# The CSV
# --------------------------------------------------------------------------


def row_timestamp(i: int) -> datetime:
    return START + i * STEP


def row_index(timestamp: str) -> int:
    """Row index of an ISO timestamp of the upload response (naive = UTC)."""
    parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int((parsed - START) // STEP)


def _cell(value: float) -> str:
    return f"{value:.{DECIMALS}f}".replace(".", ",")


def write_csv(rows: list[Row], path: Path) -> Path:
    """Write ``rows`` in the July fixture's format: ``;`` separated, decimal comma."""
    lines = [";".join([TIMESTAMP_HEADER, *(HEADER[c] for c in COLUMNS)])]
    for i, row in enumerate(rows):
        stamp = row_timestamp(i).strftime("%d.%m.%Y %H:%M")
        lines.append(";".join([stamp, *(_cell(row[c]) for c in COLUMNS)]))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path

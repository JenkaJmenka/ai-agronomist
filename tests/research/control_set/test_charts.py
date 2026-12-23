"""Tests of the control set charts (ADR-102 D7, CS-4).

No tenant data: the synthetic frame of the injection harness and in-memory case
dicts in the shape of ADR-102 section 4.1. The two render tests need matplotlib,
which is in no requirements file; they are skipped where it is missing.
"""

from __future__ import annotations

import copy
import shutil
import uuid

import pandas as pd
import pytest

from tests.research.control_set import charts
from tests.research.injection import corpus
from tests.research.injection.conftest import synthetic_frame

UTC = "+00:00"


def ts(text: str) -> pd.Timestamp:
    return pd.Timestamp(text + UTC)


def make_case(
    case_id: str = "R90",
    *,
    start: str = "2026-06-28T00:00:00",
    end: str = "2026-07-04T00:00:00",
    expected_start: str | None = None,
    expected_end: str | None = None,
    episodes: str = "1",
    channels=("temperature",),
    silent=(),
    panels=(("temperature", "outdoor_temp"), ("humidity",)),
    tol_start: float = 6,
    tol_end: float = 12,
    note: str = "",
    label_status: str = "proposed",
    kind: str = "real",
    case_type: str = "statistical",
) -> dict:
    period = {"start": start + UTC, "end": end + UTC}
    expected_period = {"start": (expected_start or start) + UTC, "end": (expected_end or end) + UTC}
    return {
        "id": case_id,
        "kind": kind,
        "type": case_type,
        "title": "A test situation",
        "channels": list(channels) + list(silent),
        "period": period,
        "expected": {
            "episodes": episodes,
            "channels": list(channels),
            "silent_channels": list(silent),
            "count_types": ["*"],
            "period": expected_period,
            "tolerance_start_hours": tol_start,
            "tolerance_end_hours": tol_end,
        },
        "label_status": label_status,
        "confirmed_by": "eugene" if label_status == "confirmed_by_eugene" else None,
        "confirmed_at": "2026-12-24" if label_status == "confirmed_by_eugene" else None,
        "source_ref": "F",
        "note": note,
        "chart_panels": [list(p) for p in panels] if kind == "real" else None,
        "generated": None if kind == "real" else {"family": "spike", "variant": "x", "week": 25, "day": 3},
    }


def episode(channels, start, end, sources, *, table="anomaly_episodes", mode=None) -> dict:
    return {
        "channels": list(channels),
        "start": start + UTC,
        "end": end + UTC,
        "sources": list(sources),
        "table": table,
        "mode": mode,
        "ongoing": False,
    }


@pytest.fixture(scope="module")
def frame() -> pd.DataFrame:
    return synthetic_frame()


@pytest.fixture(scope="module")
def span(frame) -> tuple[pd.Timestamp, pd.Timestamp]:
    stamps = corpus.timestamps(frame)
    return stamps.min(), stamps.max()


def test_window_holds_the_period_with_a_margin_and_stays_inside_the_file(span):
    file_start, file_end = span  # 2026-06-25 00:00 .. 2026-07-08 23:55
    # Six days: margin is a quarter, 36 h, at both ends.
    plan = charts.chart_plan(make_case(), file_start=file_start, file_end=file_end)
    assert plan["window"] == (ts("2026-06-26T12:00:00"), ts("2026-07-05T12:00:00"))

    # Period and expected period differ: the window covers both (R02 shape).
    case = make_case(
        start="2026-06-29T00:00:00", end="2026-07-01T00:00:00",
        expected_start="2026-06-28T00:00:00", expected_end="2026-07-02T00:00:00",
    )
    plan = charts.chart_plan(case, file_start=file_start, file_end=file_end)
    assert plan["window"] == (ts("2026-06-27T00:00:00"), ts("2026-07-03T00:00:00"))

    # Near both file ends: the window is cut to the file.
    case = make_case(start="2026-06-25T06:00:00", end="2026-07-08T12:00:00")
    plan = charts.chart_plan(case, file_start=file_start, file_end=file_end)
    assert plan["window"] == (file_start, file_end)

    # Several weeks (R14 shape, 43 days) in a year-long file: a quarter, 10 days 18 h.
    long_case = make_case(start="2026-11-12T00:00:00", end="2026-12-25T00:00:00", tol_start=48, tol_end=48)
    plan = charts.chart_plan(long_case, file_start=ts("2026-01-01T00:00:00"), file_end=ts("2027-06-30T00:00:00"))
    assert plan["window"] == (ts("2026-11-01T06:00:00"), ts("2027-01-04T18:00:00"))
    # ... and the same case in a file ending at year end is cut there.
    plan = charts.chart_plan(long_case, file_start=ts("2026-01-01T00:00:00"), file_end=ts("2026-12-31T23:55:00"))
    assert plan["window"] == (ts("2026-11-01T06:00:00"), ts("2026-12-31T23:55:00"))


def test_short_case_gets_at_least_a_day_of_margin(span):
    file_start, file_end = span
    # Thirty minutes (R04 shape): a quarter would be 7.5 min; the margin is 24 h.
    case = make_case(start="2026-07-01T09:05:00", end="2026-07-01T09:35:00", tol_start=0.5, tol_end=1)
    plan = charts.chart_plan(case, file_start=file_start, file_end=file_end)
    assert plan["window"] == (ts("2026-06-30T09:05:00"), ts("2026-07-02T09:35:00"))
    # Exactly four days: a quarter equals 24 h.
    case = make_case(start="2026-06-28T00:00:00", end="2026-07-02T00:00:00")
    plan = charts.chart_plan(case, file_start=file_start, file_end=file_end)
    assert plan["window"] == (ts("2026-06-27T00:00:00"), ts("2026-07-03T00:00:00"))


def test_panels_follow_chart_panels_with_one_axis_each(span):
    panels = [["temperature", "calculated_heating_temp", "outdoor_temp"], ["measured_pipe_1_temp"], ["humidity"]]
    case = make_case(panels=panels)
    plan = charts.chart_plan(case, file_start=span[0], file_end=span[1])
    # One panel per inner list, the channels in order, each panel a flat list of
    # channel keys (one y axis per panel: nothing marks a channel for a second axis).
    assert plan["panels"] == panels
    assert all(isinstance(p, list) and all(isinstance(c, str) for c in p) for p in plan["panels"])
    assert plan["x_label"] == "UTC"
    assert plan["file_name"] == "R90.png"
    assert plan["title"] == "R90  A test situation"
    # The plan does not alias the case: editing it leaves the case unchanged.
    plan["panels"][0].append("light")
    assert case["chart_panels"][0] == ["temperature", "calculated_heating_temp", "outdoor_temp"]


def test_shaded_span_is_the_expected_period(span):
    case = make_case(
        start="2026-06-29T18:10:00", end="2026-07-03T00:00:00",
        expected_start="2026-06-29T00:00:00", expected_end="2026-07-04T00:00:00",
        tol_start=48, tol_end=24,
    )
    plan = charts.chart_plan(case, file_start=span[0], file_end=span[1])
    assert plan["shaded"] == (ts("2026-06-29T00:00:00"), ts("2026-07-04T00:00:00"))
    # The tolerance markers are the matching window: expected period widened by each tolerance.
    assert plan["tolerance"] == (ts("2026-06-27T00:00:00"), ts("2026-07-05T00:00:00"))
    assert plan["shaded"] != plan["tolerance"]


def test_only_episodes_of_the_shown_channels_in_the_window_become_bars(span):
    case = make_case(panels=[["temperature", "outdoor_temp"], ["humidity"]])
    # window 2026-06-26 12:00 .. 2026-07-05 12:00
    eps = [
        episode(["humidity"], "2026-06-30T01:00:00", "2026-06-30T03:00:00", ["stuck_fault"]),  # in
        episode(["light", "outdoor_temp"], "2026-06-26T00:00:00", "2026-06-26T13:00:00", ["pair_redundant"]),  # overlaps start
        episode(["light"], "2026-06-30T00:00:00", "2026-06-30T05:00:00", ["statistical"]),  # channel not shown
        episode(["temperature"], "2026-06-20T00:00:00", "2026-06-26T11:00:00", ["noise"]),  # ends before window
        episode(["temperature"], "2026-07-05T13:00:00", "2026-07-06T00:00:00", ["noise"]),  # starts after window
    ]
    plan = charts.chart_plan(case, file_start=span[0], file_end=span[1], episodes=eps)
    assert plan["episode_bars"] == [
        (ts("2026-06-30T01:00:00"), ts("2026-06-30T03:00:00"), "stuck_fault"),
        (ts("2026-06-26T00:00:00"), ts("2026-06-26T13:00:00"), "pair_redundant"),
    ]
    assert charts.chart_plan(case, file_start=span[0], file_end=span[1])["episode_bars"] == []


def test_bar_label_names_the_source_and_the_mode(span):
    case = make_case(panels=[["humidity", "temperature"]])
    eps = [
        episode(["temperature"], "2026-06-30T01:00:00", "2026-06-30T02:00:00", ["stuck_fault", "statistical"]),
        episode(["humidity"], "2026-06-30T04:00:00", "2026-06-30T05:00:00", ["stuck_tolerant"],
                table="site_detector_episodes", mode="shadow"),
        episode(["humidity"], "2026-06-30T06:00:00", "2026-06-30T07:00:00", ["pair_psychrometric"],
                table="site_detector_episodes", mode="alert"),
        episode(["temperature"], "2026-06-30T08:00:00", "2026-06-30T09:00:00", ["drift_watch"],
                table="drift_watch_episodes"),
    ]
    labels = [bar[2] for bar in charts.chart_plan(case, file_start=span[0], file_end=span[1], episodes=eps)["episode_bars"]]
    assert labels == [
        "stuck_fault+statistical",
        "stuck_tolerant (shadow)",
        "pair_psychrometric (alert)",
        "drift_watch",
    ]


def test_subtitle_says_proposed_or_confirmed_and_the_expectation_in_words(span):
    def subtitle(**kw) -> str:
        return charts.chart_plan(make_case(**kw), file_start=span[0], file_end=span[1])["subtitle"]

    s = subtitle(episodes="1", case_type="stuck_fault", channels=("humidity",))
    assert "stuck_fault" in s and "exactly one episode expected" in s and "humidity" in s
    assert "proposed" in s and "confirmed_by_eugene" not in s

    s = subtitle(episodes="0", label_status="confirmed_by_eugene")
    assert "no episode expected" in s and "confirmed_by_eugene" in s and "proposed" not in s

    assert "one or more episodes expected" in subtitle(episodes="1+")

    # A silent channel and the note 'cause open' are named (R14 shape).
    s = subtitle(
        case_type="setpoint_not_reached", silent=("calculated_heating_temp",), note="cause open",
        panels=(("temperature", "calculated_heating_temp", "outdoor_temp"),),
    )
    assert "no episode expected on" in s
    assert "calculated_heating_temp" in s
    assert "cause open" in s

    # silent_channels [] and an empty note show neither.
    s = subtitle(silent=(), note="")
    assert "no episode expected on" not in s
    assert "cause open" not in s

    # A case without the silent_channels key reads it as [].
    case = make_case()
    del case["expected"]["silent_channels"]
    s = charts.chart_plan(case, file_start=span[0], file_end=span[1])["subtitle"]
    assert "no episode expected on" not in s and "exactly one episode expected" in s


def test_generated_case_is_refused(span):
    with pytest.raises(ValueError, match="real"):
        charts.chart_plan(make_case("G01", kind="generated"), file_start=span[0], file_end=span[1])


def test_out_dir_inside_the_repository_is_refused(frame, tmp_path):
    name = f"charts-must-not-exist-{uuid.uuid4().hex}"
    inside = charts.REPO_ROOT / name
    try:
        with pytest.raises(ValueError, match="inside the repository"):
            charts.render_cases([], frame, inside)
        assert not inside.exists()

        # A symlink outside the repository that points into it is refused too.
        link = tmp_path / "link"
        link.symlink_to(charts.REPO_ROOT, target_is_directory=True)
        with pytest.raises(ValueError, match="inside the repository"):
            charts.render_cases([], frame, link / name)
        assert not inside.exists()
    finally:
        if inside.exists():
            shutil.rmtree(inside)

    # A directory outside the repository is accepted and created.
    outside = tmp_path / "out" / "charts"
    assert charts.render_cases([], frame, outside) == []
    assert outside.is_dir()


def test_main_is_blocked_without_the_tenant_file(monkeypatch, capsys, tmp_path):
    monkeypatch.delenv("PASS1_TENANT_CSV", raising=False)
    assert charts.main(["--out-dir", str(tmp_path / "a")]) == 3
    out = capsys.readouterr().out
    assert out.strip() == "blocked: PASS1_TENANT_CSV is unset or names no file"

    monkeypatch.setenv("PASS1_TENANT_CSV", str(tmp_path / "missing.csv"))
    assert charts.main(["--out-dir", str(tmp_path / "b")]) == 3
    assert capsys.readouterr().out.strip() == "blocked: PASS1_TENANT_CSV is unset or names no file"
    assert not (tmp_path / "a").exists() and not (tmp_path / "b").exists()


def test_render_writes_one_png_per_real_case(frame, tmp_path):
    pytest.importorskip("matplotlib")
    cases = [
        make_case("R90"),
        make_case("R91", panels=[["temperature", "calculated_heating_temp"], ["measured_pipe_1_temp"]]),
        make_case("G90", kind="generated"),
    ]
    eps = [episode(["temperature"], "2026-06-30T01:00:00", "2026-06-30T03:00:00", ["stuck_fault"])]
    out_dir = tmp_path / "charts"
    written = charts.render_cases(cases, frame, out_dir, episodes=eps)
    assert [p.name for p in written] == ["R90.png", "R91.png"]
    assert sorted(p.name for p in out_dir.iterdir()) == ["R90.png", "R91.png"]
    for path in written:
        assert path.parent == out_dir.resolve()
        assert path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        assert path.stat().st_size > 1000


def test_render_uses_no_second_y_axis(frame, span):
    pytest.importorskip("matplotlib")
    panels = [["temperature", "outdoor_temp"], ["humidity"], ["light", "measured_hd"]]
    case = make_case(panels=panels)
    eps = [
        episode(["humidity"], "2026-06-30T01:00:00", "2026-06-30T03:00:00", ["stuck_fault"]),
        episode(["humidity"], "2026-06-30T04:00:00", "2026-06-30T06:00:00",
                ["stuck_tolerant", "flatline_window"], table="site_detector_episodes", mode="shadow"),
    ]
    plan = charts.chart_plan(copy.deepcopy(case), file_start=span[0], file_end=span[1], episodes=eps)
    assert len(plan["episode_bars"]) == 2
    fig = charts.build_figure(plan, frame)
    # One axes per panel plus the episode strip: a twinx axes would add one more.
    assert len(fig.axes) == len(panels) + 1
    # Each panel holds every present channel of its panel on its own single axes.
    for ax, panel in zip(fig.axes, panels):
        assert [line.get_label() for line in ax.get_lines() if not line.get_label().startswith("_")] == [
            c for c in panel if c != "measured_hd"
        ]
    title = fig.axes[2].get_title(loc="left")
    assert "measured_hd" in title and "not in the file" in title
    # Title and subtitle must not overlap (verifier FAIL attempt 1): render and
    # compare their bounding boxes.
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    canvas = FigureCanvasAgg(fig)
    canvas.draw()
    renderer = canvas.get_renderer()
    head = fig._suptitle.get_window_extent(renderer)
    sub = next(t for t in fig.texts if t.get_text() == plan["subtitle"]).get_window_extent(renderer)
    assert sub.y1 <= head.y0
    # The episode bar label must lie inside the figure, not clipped at the left edge.
    strip = fig.axes[-1]
    labels = [t for t in strip.get_yticklabels() if t.get_text()]
    assert labels, "the strip must label its bars"
    for label in labels:
        assert label.get_window_extent(renderer).x0 >= 0

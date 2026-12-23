"""Control set charts: one PNG per real case, for Eugene to confirm or correct (ADR-102 D7).

The charts show the tenant's readings, so they are written OUTSIDE the
repository only (``render_cases`` refuses a directory inside it). Nothing this
module prints or returns holds a reading value: ``chart_plan`` returns names,
timestamps of the case and of the episodes, and labels; ``render_cases``
returns paths.

Split in two so the logic is tested without a plotting library:

* ``chart_plan`` is pure: window, panels, spans, labels, file name. No plotting
  import, no file access.
* ``render_png`` draws a plan with matplotlib, imported inside the function
  with the ``Agg`` backend. matplotlib is in no requirements file (ADR-102 D7).

Command::

    python -m tests.research.control_set.charts --out-dir <dir> \
        [--episodes <json file>] [--cases <path>]

reads the tenant file in place from ``PASS1_TENANT_CSV``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Iterable, Sequence

import pandas as pd

from tests.research.injection import corpus

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CASES_PATH = Path(__file__).resolve().with_name("cases.json")
TENANT_ENV_VAR = "PASS1_TENANT_CSV"
BLOCKED_MESSAGE = "blocked: PASS1_TENANT_CSV is unset or names no file"
EXIT_BLOCKED = 3

MIN_MARGIN = pd.Timedelta(hours=24)
MARGIN_FRACTION = 0.25
X_LABEL = "UTC"
NOT_IN_FILE = "not in the file"
SILENT_PREFIX = "no episode expected on"

EPISODE_WORDS = {
    "0": "no episode expected",
    "1": "exactly one episode expected",
    "1+": "one or more episodes expected",
}

# Pixel layout of a rendered chart (dpi 100).
DPI = 100
WIDTH_PX = 1600
PANEL_HEIGHT_PX = 300
STRIP_HEIGHT_PX = 150


def _utc(value: Any) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def _span(period: dict) -> tuple[pd.Timestamp, pd.Timestamp]:
    return _utc(period["start"]), _utc(period["end"])


def _window(case: dict, file_start: pd.Timestamp, file_end: pd.Timestamp) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Case period and expected period together, widened by a margin, cut to the file."""
    p_start, p_end = _span(case["period"])
    e_start, e_end = _span(case["expected"]["period"])
    start, end = min(p_start, e_start), max(p_end, e_end)
    margin = max(MIN_MARGIN, (end - start) * MARGIN_FRACTION)
    return max(start - margin, file_start), min(end + margin, file_end)


def _tolerance(expected: dict) -> tuple[pd.Timestamp, pd.Timestamp]:
    """The matching window of the case: expected.period widened by its tolerances (ADR-102 D4)."""
    start, end = _span(expected["period"])
    return (
        start - pd.Timedelta(hours=float(expected["tolerance_start_hours"])),
        end + pd.Timedelta(hours=float(expected["tolerance_end_hours"])),
    )


def _subtitle(case: dict) -> str:
    expected = case["expected"]
    parts = [
        f"type {case['type']}",
        EPISODE_WORDS[expected["episodes"]],
        "on " + ", ".join(expected["channels"]),
    ]
    silent = list(expected.get("silent_channels", []) or [])
    if silent:
        parts.append(f"{SILENT_PREFIX} " + ", ".join(silent))
    note = case.get("note") or ""
    if note:
        parts.append(note)
    parts.append(str(case["label_status"]))
    return " | ".join(parts)


def _bar_label(episode: dict) -> str:
    label = "+".join(str(s) for s in episode.get("sources") or [])
    mode = episode.get("mode")
    if episode.get("table") == "site_detector_episodes" and mode:
        label = f"{label} ({mode})"
    return label


def _episode_bars(
    episodes: Iterable[dict] | None,
    channels: set[str],
    window: tuple[pd.Timestamp, pd.Timestamp],
) -> list[tuple[pd.Timestamp, pd.Timestamp, str]]:
    bars: list[tuple[pd.Timestamp, pd.Timestamp, str]] = []
    for episode in episodes or []:
        if not channels.intersection(episode.get("channels") or []):
            continue
        start, end = _utc(episode["start"]), _utc(episode["end"])
        if start > window[1] or end < window[0]:
            continue
        bars.append((start, end, _bar_label(episode)))
    return bars


def chart_plan(case: dict, *, file_start: Any, file_end: Any, episodes: Iterable[dict] | None = None) -> dict:
    """What the chart of one real case shows. Pure: no plotting, no file access.

    ``episodes`` are normalised episodes (ADR-102 section 4.3).
    """
    if case.get("kind") != "real":
        raise ValueError(f"case {case.get('id')!r}: only real cases get a chart (kind {case.get('kind')!r})")
    f_start, f_end = _utc(file_start), _utc(file_end)
    window = _window(case, f_start, f_end)
    panels = [list(panel) for panel in case["chart_panels"]]
    shown = {channel for panel in panels for channel in panel}
    return {
        "case_id": case["id"],
        "file_name": f"{case['id']}.png",
        "title": f"{case['id']}  {case['title']}",
        "subtitle": _subtitle(case),
        "window": window,
        "panels": panels,
        "shaded": _span(case["expected"]["period"]),
        "tolerance": _tolerance(case["expected"]),
        "episode_bars": _episode_bars(episodes, shown, window),
        "x_label": X_LABEL,
    }


TEXT_COLOR = "#1a1a1a"


def _light_rc() -> dict:
    """Light mode set explicitly (no style sheet): white backgrounds, dark text."""
    return {
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "savefig.facecolor": "white",
        "text.color": TEXT_COLOR,
        "axes.labelcolor": TEXT_COLOR,
        "axes.titlecolor": TEXT_COLOR,
        "axes.edgecolor": "#444444",
        "xtick.color": TEXT_COLOR,
        "ytick.color": TEXT_COLOR,
        "legend.facecolor": "white",
    }


def _figure_size(n_panels: int) -> tuple[float, float]:
    return WIDTH_PX / DPI, (PANEL_HEIGHT_PX * n_panels + STRIP_HEIGHT_PX) / DPI


def build_figure(plan: dict, frame: pd.DataFrame):
    """A matplotlib Figure for ``plan``: one row per panel, one strip for the episode bars.

    Every channel of a panel is drawn on that panel's one y axis; there is never a
    second y axis (ADR-102 D7).
    """
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    from matplotlib.figure import Figure

    def num(ts: pd.Timestamp) -> float:
        return float(mdates.date2num(_utc(ts).tz_localize(None).to_pydatetime()))

    text_color = TEXT_COLOR
    rc = _light_rc()
    panels = plan["panels"]
    n = len(panels)
    w_start, w_end = plan["window"]
    x0, x1 = num(w_start), num(w_end)
    s0, s1 = (num(t) for t in plan["shaded"])
    tolerance = [num(t) for t in plan["tolerance"]]

    columns = corpus.channel_columns(frame)
    ts = corpus.timestamps(frame)
    in_window = ((ts >= w_start) & (ts <= w_end)).to_numpy()
    x_all = mdates.date2num(ts[in_window].dt.tz_localize(None).to_numpy())

    with matplotlib.rc_context(rc):
        fig = Figure(figsize=_figure_size(n), dpi=DPI, facecolor="white")
        grid = fig.add_gridspec(n + 1, 1, height_ratios=[PANEL_HEIGHT_PX] * n + [STRIP_HEIGHT_PX], hspace=0.35)
        axes = []
        for i, panel in enumerate(panels):
            ax = fig.add_subplot(grid[i, 0], sharex=axes[0] if axes else None)
            ax.set_facecolor("white")
            missing = [channel for channel in panel if channel not in columns]
            drawn = 0
            for channel in panel:
                if channel in missing:
                    continue
                values = frame[columns[channel]].to_numpy(dtype="float64")[in_window]
                ax.plot(x_all, values, linewidth=0.9, label=channel)
                drawn += 1
            title = ", ".join(c for c in panel if c not in missing)
            if missing:
                gone = ", ".join(missing)
                title = f"{title}   ({gone}: {NOT_IN_FILE})" if title else f"{gone}: {NOT_IN_FILE}"
            ax.set_title(title, loc="left", fontsize=9)
            ax.axvspan(s0, s1, color="#f2a900", alpha=0.18, linewidth=0, label="_expected period")
            for x in tolerance:
                ax.axvline(x, color="#555555", linewidth=0.7, linestyle="--")
            if drawn:
                ax.legend(loc="upper left", fontsize=8, frameon=True)
            ax.grid(True, color="#e5e5e5", linewidth=0.6)
            ax.tick_params(labelbottom=False)
            axes.append(ax)

        strip = fig.add_subplot(grid[n, 0], sharex=axes[0] if axes else None)
        strip.set_facecolor("white")
        bars = plan["episode_bars"]
        labels: list[str] = []
        for start, end, label in bars:
            if label not in labels:
                labels.append(label)
            row = labels.index(label)
            b0, b1 = max(num(start), x0), min(num(end), x1)
            strip.hlines(row, b0, max(b1, b0), color="#b0003a", linewidth=5)
        strip.axvspan(s0, s1, color="#f2a900", alpha=0.18, linewidth=0)
        for x in tolerance:
            strip.axvline(x, color="#555555", linewidth=0.7, linestyle="--")
        if labels:
            strip.set_yticks(range(len(labels)))
            strip.set_yticklabels(labels, fontsize=8)
            strip.set_ylim(-0.6, len(labels) - 0.4)
        else:
            strip.set_yticks([])
            strip.text(0.01, 0.5, "no episodes shown", transform=strip.transAxes, fontsize=8, va="center")
        strip.set_title("episodes", loc="left", fontsize=9)
        strip.set_xlim(x0, x1)
        locator = mdates.AutoDateLocator()
        strip.xaxis.set_major_locator(locator)
        strip.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))
        strip.set_xlabel(plan["x_label"])

        height = fig.get_figheight()
        # Title and subtitle are both anchored by their top edge, the subtitle one
        # title line lower, so they never overlap.
        fig.suptitle(plan["title"], x=0.01, y=1.0 - 0.10 / height, ha="left", va="top",
                     fontsize=12, color=text_color)
        fig.text(0.01, 1.0 - 0.40 / height, plan["subtitle"], fontsize=8, ha="left", va="top",
                 color=text_color, wrap=True)
        # The left margin grows with the longest bar label so it is never clipped.
        longest = max((len(label) for label in labels), default=0)
        left = min(0.35, max(0.06, (longest * 5.5 + 24) / (fig.get_figwidth() * DPI)))
        fig.subplots_adjust(left=left, right=0.99, top=1.0 - 0.85 / height,
                            bottom=0.45 / height)
    return fig


def render_png(plan: dict, frame: pd.DataFrame, out_path: str | Path) -> Path:
    """Draw ``plan`` over ``frame`` and save a PNG at ``out_path``."""
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    out = Path(out_path)
    with matplotlib.rc_context(_light_rc()):
        fig = build_figure(plan, frame)
        FigureCanvasAgg(fig)
        fig.savefig(out, format="png", dpi=DPI, facecolor="white")
    return out


def _repository_roots() -> list[Path]:
    """This checkout and, for a git worktree, the main checkout it belongs to."""
    root = REPO_ROOT.resolve()
    roots = [root]
    git = root / ".git"
    if git.is_file():
        text = git.read_text(encoding="utf-8").strip()
        if text.startswith("gitdir:"):
            gitdir = Path(text.split(":", 1)[1].strip())
            if not gitdir.is_absolute():
                gitdir = (root / gitdir).resolve()
            # <main>/.git/worktrees/<name>
            if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name == ".git":
                roots.append(gitdir.parent.parent.parent.resolve())
    return roots


def _refuse_inside_repository(out_dir: Path) -> Path:
    resolved = Path(out_dir).expanduser().resolve()
    for root in _repository_roots():
        if resolved == root or resolved.is_relative_to(root):
            raise ValueError(f"refusing to write charts inside the repository ({root}): {resolved}")
    return resolved


def _file_span(frame: pd.DataFrame) -> tuple[pd.Timestamp, pd.Timestamp]:
    ts = corpus.timestamps(frame)
    return ts.min(), ts.max()


def render_cases(
    cases: Sequence[dict], frame: pd.DataFrame, out_dir: str | Path, *, episodes: Iterable[dict] | None = None
) -> list[Path]:
    """Render every real case into ``out_dir`` (outside the repository); return the written paths."""
    target = _refuse_inside_repository(Path(out_dir))
    target.mkdir(parents=True, exist_ok=True)
    episodes = list(episodes or [])
    file_start, file_end = _file_span(frame)
    written: list[Path] = []
    for case in cases:
        if case.get("kind") != "real":
            continue
        plan = chart_plan(case, file_start=file_start, file_end=file_end, episodes=episodes)
        written.append(render_png(plan, frame, target / plan["file_name"]))
    return written


def _load_cases(path: Path) -> dict:
    try:
        from tests.research.control_set import schema  # written by CS-1
    except ImportError:
        schema = None
    if schema is not None and hasattr(schema, "load_cases"):
        return schema.load_cases(path)
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _load_episodes(path: Path) -> list[dict]:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(doc, dict):
        doc = doc.get("episodes", [])
    return list(doc)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.research.control_set.charts", description=__doc__.split("\n")[0])
    parser.add_argument("--out-dir", required=True, type=Path, help="directory outside the repository")
    parser.add_argument("--episodes", type=Path, default=None, help="JSON file of normalised episodes")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES_PATH, help="cases.json")
    args = parser.parse_args(argv)

    tenant = os.environ.get(TENANT_ENV_VAR, "").strip()
    if not tenant or not Path(tenant).is_file():
        print(BLOCKED_MESSAGE)
        return EXIT_BLOCKED

    # Refuse before reading anything.
    _refuse_inside_repository(args.out_dir)
    doc = _load_cases(args.cases)
    episodes = _load_episodes(args.episodes) if args.episodes else None
    frame = corpus.read_raw_csv(tenant)
    for path in render_cases(doc["cases"], frame, args.out_dir, episodes=episodes):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())

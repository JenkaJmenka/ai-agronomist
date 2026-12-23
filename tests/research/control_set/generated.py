"""The fixed generated faults of the control set (ADR-102 D5, section 4.1).

Each generated case names one event of the existing schedule by
``(family, variant, week, day)``; ``event_for`` picks it from
``faults.schedule_events`` and ``build_generated`` injects all of them into one
copy of a frame with the injection harness, in a single call and with one seed.
Nothing here edits values or draws random numbers itself: the harness does.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

import pandas as pd

from tests.research.injection import faults
from tests.research.injection.weeks import week_start

REPORT_KEYS: tuple[str, ...] = ("samples", "clipped", "weakened", "not_injected")


def _spec_text(spec: Mapping) -> str:
    return repr(dict(spec))


def event_for(spec: Mapping) -> faults.FaultEvent:
    """The one scheduled event of ``spec`` = ``{family, variant, week, day}``.

    The event is the one of ``schedule_events(family, variant)`` in ``week``
    whose onset falls on the date ``week_start(week) + (day - 1)`` days. No such
    event, or more than one, is a ``ValueError`` naming the spec.
    """
    try:
        family, variant = spec["family"], spec["variant"]
        week, day = int(spec["week"]), int(spec["day"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"generated spec {_spec_text(spec)} is not {{family, variant, week, day}}") from exc
    try:
        scheduled = faults.schedule_events(family, variant)
    except KeyError as exc:
        raise ValueError(f"generated spec {_spec_text(spec)}: unknown family or variant") from exc

    date = week_start(week) + pd.Timedelta(days=day - 1)
    matches = [e for e in scheduled if e.week == week and e.onset.floor("D") == date]
    if len(matches) != 1:
        raise ValueError(
            f"generated spec {_spec_text(spec)} matches {len(matches)} scheduled events, expected exactly one"
        )
    return matches[0]


def _utc(value) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def _check_period(case: Mapping, event: faults.FaultEvent) -> None:
    case_id = case.get("id")
    try:
        start, end = _utc(case["period"]["start"]), _utc(case["period"]["end"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"case {case_id!r}: no readable period {{start, end}}") from exc
    if start != event.onset or end != event.end:
        raise ValueError(
            f"case {case_id!r}: period {start.isoformat()} -> {end.isoformat()} differs from its scheduled event "
            f"{event.onset.isoformat()} -> {event.end.isoformat()}"
        )


def build_generated(
    frame: pd.DataFrame, cases: Iterable[Mapping], *, seed: int
) -> tuple[pd.DataFrame, dict[str, dict]]:
    """Inject the events of the generated ``cases`` into a copy of ``frame``.

    Cases of another kind are ignored. Returns the edited copy and a report keyed
    by case id: ``samples``, ``clipped`` (counts), ``weakened`` (flag) and
    ``not_injected`` (``samples == 0`` or ``weakened``). Never writes a file.
    """
    ids: list[str] = []
    events: list[faults.FaultEvent] = []
    week_owner: dict[int, str] = {}
    for case in cases:
        if case.get("kind") != "generated":
            continue
        case_id = case.get("id")
        if case_id in ids:
            raise ValueError(f"case id {case_id!r} appears twice")
        if not isinstance(case.get("generated"), Mapping):
            raise ValueError(f"case {case_id!r}: kind generated without a generated block")
        event = event_for(case["generated"])
        if event.week in week_owner:
            raise ValueError(
                f"cases {week_owner[event.week]!r} and {case_id!r} are both in week {event.week}: one event per week"
            )
        _check_period(case, event)
        week_owner[event.week] = case_id
        ids.append(case_id)
        events.append(event)

    out, injection = faults.inject(frame, events, seed=seed)

    report: dict[str, dict] = {}
    for case_id, ev in zip(ids, injection.events):
        samples, clipped, weakened = int(ev.samples), int(ev.clipped), bool(ev.weakened)
        report[case_id] = {
            "samples": samples,
            "clipped": clipped,
            "weakened": weakened,
            "not_injected": samples == 0 or weakened,
        }
    return out, report

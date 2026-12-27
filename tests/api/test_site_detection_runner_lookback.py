"""Site detection runner: a kind with ``private_lookback = True`` keeps its long history to itself.

ADR-101 section 11.8.9, Decision 4 (finding F10). The runner loads one frame
from ``span_start`` minus the largest lookback of all planned kinds; a kind
whose CLASS attribute ``private_lookback`` is exactly ``True`` gets that whole
frame, every other kind the frame cut at ``span_start`` minus the largest
lookback of the non-private kinds. With no private kind every kind gets the
frame of today.

Fake kinds pass through the ``detectors`` seam of ``run_site_detectors`` and
record the first index, the length and a copy of every run frame they get.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any

import pandas as pd
from sqlalchemy import select

from src.api.services.site_detection_runner import run_site_detectors
from src.db.models import RawReading, SiteChannel, SiteDetectorEpisode
from src.models.site_detection.contracts import Bound, Episode, Inactive

UTC = dt.timezone.utc
TENANT, GH = "t_lookback", "gh_lookback"
W0 = dt.datetime(2026, 3, 2, tzinfo=UTC)  # a Monday
WEEK = dt.timedelta(days=7)
HOUR = dt.timedelta(hours=1)
# Inside week 5: weeks 0..4 are the clean-week candidates, and the stored rows
# reach 5 weeks before span_start (far more than 48 h).
SPAN_START = W0 + 5 * WEEK + dt.timedelta(days=2)
SPAN_END = SPAN_START + dt.timedelta(days=1)
T_EP = SPAN_START + 4 * HOUR


class LookbackKind:
    """A fake kind that records the run frames it is given (not the clean-week frames)."""

    def __init__(self, detector_id: str, *, lookback_hours: float, emit: bool = False) -> None:
        self.detector_id = detector_id
        self.lookback_hours = lookback_hours
        self._emit = emit
        self.frames: list[pd.DataFrame] = []

    def plan(self, bindings):
        out = []
        for b in bindings:
            if b.role == "indoor_sensor" and b.status in ("measured", "suspect"):
                out.append(Bound(b.channel_key, (b.channel_key,)))
            else:
                out.append(Inactive(b.channel_key, f"missing: indoor_sensor/{b.channel_key}"))
        return out

    def calibrate(self, bound, clean_frames_by_week):
        return {"weeks": len(clean_frames_by_week)}

    def detect(self, bound, frame, params):
        if len(frame) == 0 or frame.index.max() < SPAN_START:
            return []  # a clean-week frame of the calibration
        self.frames.append(frame.copy())
        if not self._emit or not (frame.index.min() <= T_EP <= frame.index.max()):
            return []
        return [
            Episode(
                channel=bound.channels[0],
                channels=tuple(bound.channels),
                onset=pd.Timestamp(T_EP),
                detected=pd.Timestamp(T_EP),
                end=pd.Timestamp(T_EP + HOUR),
                ongoing=False,
                evidence={"n": 1},
            )
        ]

    def run_frame(self) -> pd.DataFrame:
        (frame,) = self.frames
        return frame

    def first_and_len(self) -> tuple[Any, int]:
        frame = self.run_frame()
        return frame.index.min(), len(frame)


class PrivateKind(LookbackKind):
    private_lookback = True


class OneKind(LookbackKind):
    private_lookback = 1


class YesKind(LookbackKind):
    private_lookback = "yes"


async def _seed(db) -> None:
    """Hourly rows for 6 weeks from W0 and one measured indoor channel."""
    db.add_all(
        RawReading(
            tenant_id=TENANT,
            greenhouse_id=GH,
            timestamp=W0 + i * HOUR,
            source="csv",
            data={"temperature": 20 + math.sin(i / 10)},
        )
        for i in range(6 * 168)
    )
    db.add(
        SiteChannel(
            tenant_id=TENANT,
            greenhouse_id=GH,
            channel_key="temperature",
            role="indoor_sensor",
            quantity="temperature",
            unit="x",
            status="measured",
        )
    )
    await db.commit()


async def _run(db, detectors) -> int:
    return await run_site_detectors(
        db,
        tenant_id=TENANT,
        greenhouse_id=GH,
        span_start=SPAN_START,
        span_end=SPAN_END,
        trigger="upload",
        detectors=detectors,
    )


def _rows_between(start: dt.datetime) -> int:
    """Hourly stored rows in ``[start, SPAN_END]`` (span_end is inclusive)."""
    return int((SPAN_END - start) / HOUR) + 1


async def test_without_a_private_kind_every_kind_gets_the_frame_of_today(db_session):
    await _seed(db_session)
    six = LookbackKind("six", lookback_hours=6.0)
    twelve = LookbackKind("twelve", lookback_hours=12.0)
    await _run(db_session, [six, twelve])

    start = SPAN_START - 12 * HOUR  # the first stored row at or after span_start - 12 h
    for kind in (six, twelve):
        first, n = kind.first_and_len()
        assert first == pd.Timestamp(start), kind.detector_id
        assert n == _rows_between(start), kind.detector_id
        assert kind.run_frame().index.max() == pd.Timestamp(SPAN_END)
    pd.testing.assert_frame_equal(six.run_frame(), twelve.run_frame())


async def test_a_private_kind_gets_its_own_lookback_and_does_not_widen_the_others(db_session):
    await _seed(db_session)
    # Reference: the ordinary kind alone, as on origin/main.
    alone = LookbackKind("ordinary", lookback_hours=12.0)
    await _run(db_session, [alone])
    reference = alone.run_frame()
    assert reference.index.min() == pd.Timestamp(SPAN_START - 12 * HOUR)

    ordinary = LookbackKind("ordinary", lookback_hours=12.0)
    private = PrivateKind("private", lookback_hours=48.0)
    await _run(db_session, [ordinary, private])

    got = ordinary.run_frame()
    assert got.index.min() >= pd.Timestamp(SPAN_START - 12 * HOUR)
    assert len(got) == _rows_between(SPAN_START - 12 * HOUR)
    pd.testing.assert_frame_equal(got, reference)

    own = private.run_frame()
    assert own.index.min() >= pd.Timestamp(SPAN_START - 48 * HOUR)
    assert own.index.min() == pd.Timestamp(SPAN_START - 48 * HOUR)
    assert len(own) == _rows_between(SPAN_START - 48 * HOUR)
    assert (own.index < pd.Timestamp(SPAN_START - 12 * HOUR)).sum() == 36
    assert own.index.max() == pd.Timestamp(SPAN_END)


async def test_private_lookback_must_be_the_class_attribute_true(db_session):
    await _seed(db_session)
    instance_only = LookbackKind("instance_only", lookback_hours=48.0)
    instance_only.private_lookback = True  # on the instance, not the class
    one = OneKind("one", lookback_hours=36.0)
    yes = YesKind("yes", lookback_hours=24.0)
    ordinary = LookbackKind("ordinary", lookback_hours=12.0)
    await _run(db_session, [instance_only, one, yes, ordinary])

    # All four are ordinary: the largest lookback (48 h) widens the shared frame as today.
    start = SPAN_START - 48 * HOUR
    for kind in (instance_only, one, yes, ordinary):
        first, n = kind.first_and_len()
        assert first == pd.Timestamp(start), kind.detector_id
        assert n == _rows_between(start), kind.detector_id

    # Without the instance-only kind, the class attribute 1 (36 h) still widens it.
    one2 = OneKind("one", lookback_hours=36.0)
    yes2 = YesKind("yes", lookback_hours=24.0)
    ordinary2 = LookbackKind("ordinary", lookback_hours=12.0)
    await _run(db_session, [one2, yes2, ordinary2])
    for kind in (one2, yes2, ordinary2):
        assert kind.first_and_len() == (pd.Timestamp(SPAN_START - 36 * HOUR), _rows_between(SPAN_START - 36 * HOUR))

    # Without it too, the class attribute 'yes' (24 h) still widens it.
    yes3 = YesKind("yes", lookback_hours=24.0)
    ordinary3 = LookbackKind("ordinary", lookback_hours=12.0)
    await _run(db_session, [yes3, ordinary3])
    for kind in (yes3, ordinary3):
        assert kind.first_and_len() == (pd.Timestamp(SPAN_START - 24 * HOUR), _rows_between(SPAN_START - 24 * HOUR))


async def test_only_private_kinds_planned_still_run(db_session):
    await _seed(db_session)
    private = PrivateKind("private_alone", lookback_hours=48.0, emit=True)
    written = await _run(db_session, [private])

    first, n = private.first_and_len()
    assert first == pd.Timestamp(SPAN_START - 48 * HOUR)
    assert n == _rows_between(SPAN_START - 48 * HOUR)

    rows = (
        await db_session.execute(
            select(SiteDetectorEpisode).where(
                SiteDetectorEpisode.tenant_id == TENANT,
                SiteDetectorEpisode.greenhouse_id == GH,
                SiteDetectorEpisode.detector_id == "private_alone",
            )
        )
    ).scalars().all()
    assert written == 1
    assert len(rows) == 1
    onset = rows[0].onset_ts
    onset = onset.replace(tzinfo=UTC) if onset.tzinfo is None else onset.astimezone(UTC)
    assert onset == T_EP

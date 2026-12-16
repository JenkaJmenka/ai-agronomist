"""EV-10 (ADR-080 §3, review note N4): the spans path skips the recovery tags.

``fetch_episode_spans`` never returns ``is_recovery``, so it no longer calls
``_apply_cross_channel_recovery_tags`` and its release-event statement.
``fetch_anomaly_episodes`` (``/episodes``) keeps the tagging.

Data: a released stuck fault on ``FAULT_CHANNEL`` and a flagged run on
``OTHER_CHANNEL`` starting shortly after ``RELEASE`` — a cross-channel
recovery hit, so the tagging code path is reached on ``/episodes``.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from src.api.services import anomaly_episode_service as svc
from src.config import CANONICAL_ANOMALY_THRESHOLD
from tests.api._recovery_tag_fixtures import (
    GH_ID,
    OTHER_CHANNEL,
    RELEASE,
    SAMPLE_SPACING,
    TENANT,
    WINDOW_END,
    WINDOW_START,
    add_flagged_run,
    add_released_fault,
    query_episodes,
    recovery_tag_db,
)

SPAN_FIELDS = (
    "episode_id", "record_id", "channel", "detector", "start_ts", "end_ts", "verdict",
)


async def _seed_recovery_hit(session: Any) -> None:
    await add_released_fault(session)
    await add_flagged_run(
        session, first_ts=RELEASE + timedelta(minutes=30), sample_count=6,
    )


async def _spans(session: Any) -> list[dict[str, Any]]:
    spans, truncated = await svc.fetch_episode_spans(
        session,
        tenant_id=TENANT,
        greenhouse_id=GH_ID,
        start=WINDOW_START,
        end=WINDOW_END,
        threshold=CANONICAL_ANOMALY_THRESHOLD,
    )
    assert truncated is False
    return spans


def _other_channel_episode(episodes: list[dict[str, Any]]) -> dict[str, Any]:
    hits = [ep for ep in episodes if ep["channel"] == OTHER_CHANNEL]
    assert len(hits) == 1, [(ep["channel"], ep["start_ts"]) for ep in episodes]
    return hits[0]


async def test_episodes_still_tag_the_recovery_hit() -> None:
    async with recovery_tag_db() as session:
        await _seed_recovery_hit(session)
        episodes = await query_episodes(session)

    episode = _other_channel_episode(episodes)
    assert episode["is_recovery"] is True
    assert episode["detector"] != svc._STUCK_FAULT_DETECTOR
    # Sanity: the run starts after the release, inside the recovery window.
    assert svc._parse_iso(episode["start_ts"]) >= RELEASE + SAMPLE_SPACING


async def test_spans_skip_the_recovery_release_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    original = svc._fetch_recovery_release_events

    async def _recording(*args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs)
        return await original(*args, **kwargs)

    monkeypatch.setattr(svc, "_fetch_recovery_release_events", _recording)

    async with recovery_tag_db() as session:
        await _seed_recovery_hit(session)

        spans = await _spans(session)
        assert spans, "the spans path must see the seeded episodes"
        spans_calls = len(calls)

        await query_episodes(session)
        episodes_calls = len(calls) - spans_calls

    assert spans_calls == 0
    assert episodes_calls >= 1


async def test_spans_unchanged_with_a_recovery_hit() -> None:
    async with recovery_tag_db() as session:
        await _seed_recovery_hit(session)
        spans = await _spans(session)
        episodes = await query_episodes(session)

    # The fixture must contain the recovery hit, or this compares nothing new.
    assert _other_channel_episode(episodes)["is_recovery"] is True

    expected = [{field: ep[field] for field in SPAN_FIELDS} for ep in episodes]
    expected.sort(key=lambda sp: (svc._parse_iso(sp["start_ts"]), sp["episode_id"]))

    assert spans == expected
    for span in spans:
        assert set(span) == set(SPAN_FIELDS)
        assert "is_recovery" not in span

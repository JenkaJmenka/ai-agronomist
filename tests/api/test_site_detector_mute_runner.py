"""Runner side of the operator mute (site_detector_mutes).

A muted kind runs in shadow exactly as if its alerting switch were off; a mute
never turns alerting on; a mute is scoped to its (tenant, greenhouse).
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from src.api.services.site_detection_runner import REASON_MUTED, calibrate_site_detectors
from src.api.services.site_detector_mutes import muted_detector_ids, set_detector_mute
from src.db.models import AnomalyEpisodeRecord
from tests.api.test_site_detection_runner import (
    GH,
    GH2,
    SPAN_END,
    T_EP,
    TENANT,
    FakeDetector,
    _episodes,
    _run,
    _seed,
    _state,
    at,
    switch,  # noqa: F401  (fixture)
)


async def _mute(db, detector_id: str = "fake", *, gh: str = GH, muted: bool = True,
                tenant_id: str = TENANT) -> None:
    await set_detector_mute(
        db, tenant_id=tenant_id, greenhouse_id=gh, detector_id=detector_id,
        muted=muted, operator_id="op-1",
    )
    await db.commit()


async def _alert_rows(db, gh: str) -> list[str]:
    stmt = select(AnomalyEpisodeRecord.id).where(
        AnomalyEpisodeRecord.tenant_id == TENANT, AnomalyEpisodeRecord.greenhouse_id == gh
    )
    return list((await db.execute(stmt)).scalars())


async def test_muted_kind_is_shadow_and_writes_no_alert(db_session, switch) -> None:
    switch("fake", True)
    await _seed(db_session, gh=GH)
    await _seed(db_session, gh=GH2)
    await _mute(db_session, gh=GH)

    await _run(db_session, [FakeDetector(episodes=at(T_EP))], gh=GH)
    await _run(db_session, [FakeDetector(episodes=at(T_EP))], gh=GH2)
    await db_session.commit()

    muted_row = await _state(db_session, gh=GH)
    assert (muted_row.state, muted_row.state_reason) == ("shadow", REASON_MUTED)
    assert [e.mode for e in await _episodes(db_session, "fake", gh=GH)] == ["shadow"]
    assert await _alert_rows(db_session, GH) == []
    # The same site unmuted alerts: the mute, not the data, made GH shadow.
    other = await _state(db_session, gh=GH2)
    assert (other.state, other.state_reason) == ("alerting", None)
    assert [e.mode for e in await _episodes(db_session, "fake", gh=GH2)] == ["alert"]
    assert len(await _alert_rows(db_session, GH2)) == 1


async def test_mute_never_turns_alerting_on(db_session, switch) -> None:
    switch("fake", False)
    await _seed(db_session)
    await _mute(db_session, muted=True)
    await _run(db_session, [FakeDetector(episodes=at(T_EP))])
    row = await _state(db_session)
    assert (row.state, row.state_reason) == ("shadow", "shadow: alerting not enabled")
    await _mute(db_session, muted=False)
    await _run(db_session, [FakeDetector(episodes=at(T_EP))])
    row = await _state(db_session)
    assert (row.state, row.state_reason) == ("shadow", "shadow: alerting not enabled")
    assert {e.mode for e in await _episodes(db_session)} == {"shadow"}


async def test_stored_alerting_state_writes_shadow_while_muted(db_session, switch) -> None:
    switch("fake", True)
    await _seed(db_session)
    await calibrate_site_detectors(
        db_session, tenant_id=TENANT, greenhouse_id=GH, until=SPAN_END, detectors=[FakeDetector()]
    )
    await db_session.commit()
    assert (await _state(db_session)).state == "alerting"
    await _mute(db_session)

    # No calibration in this run: the stored state stays 'alerting', the mute
    # alone must keep the episode in shadow mode.
    await _run(db_session, [FakeDetector(episodes=at(T_EP))], calibrate=False)
    await db_session.commit()
    assert (await _state(db_session)).state == "alerting"
    assert [e.mode for e in await _episodes(db_session)] == ["shadow"]
    assert await _alert_rows(db_session, GH) == []


async def test_unmute_restores_alerting_on_next_run(db_session, switch) -> None:
    switch("fake", True)
    await _seed(db_session)
    await _mute(db_session)
    await _run(db_session, [FakeDetector()])
    assert (await _state(db_session)).state_reason == REASON_MUTED
    await _mute(db_session, muted=False)
    await _run(db_session, [FakeDetector()])
    row = await _state(db_session)
    assert (row.state, row.state_reason) == ("alerting", None)


async def test_mute_is_scoped_to_tenant_greenhouse_and_kind(db_session) -> None:
    await _mute(db_session, "fake", gh=GH)
    await _mute(db_session, "other", gh=GH2)
    await _mute(db_session, "fake", gh=GH, tenant_id="another_tenant")
    assert await muted_detector_ids(db_session, tenant_id=TENANT, greenhouse_id=GH) == {"fake"}
    assert await muted_detector_ids(db_session, tenant_id=TENANT, greenhouse_id=GH2) == {"other"}
    await _mute(db_session, "fake", gh=GH, muted=False)
    assert await muted_detector_ids(db_session, tenant_id=TENANT, greenhouse_id=GH) == frozenset()
    assert await muted_detector_ids(
        db_session, tenant_id="another_tenant", greenhouse_id=GH
    ) == {"fake"}


async def test_alert_in_progress_at_mute_time_is_kept_and_gets_no_new_rows(
    db_session, switch
) -> None:
    """ADR-076 §2: an open alert is not rewritten or closed; nothing new alerts."""
    switch("fake", True)
    await _seed(db_session)
    first: list[str] = []
    await _run(db_session, [FakeDetector(episodes=at(T_EP))], alert_episode_ids=first)
    await db_session.commit()
    assert len(first) == 1
    (alert_ep,) = await _episodes(db_session)
    assert alert_ep.mode == "alert" and alert_ep.anomaly_episode_id == first[0]

    await _mute(db_session)
    later = T_EP + dt.timedelta(hours=3)
    both = lambda bound, frame, params: at(T_EP)(bound, frame, params) + at(later)(  # noqa: E731
        bound, frame, params
    )
    second: list[str] = []
    await _run(db_session, [FakeDetector(episodes=both)], alert_episode_ids=second)
    await db_session.commit()

    assert second == []
    assert await _alert_rows(db_session, GH) == first
    eps = {e.onset_ts.replace(tzinfo=None): e for e in await _episodes(db_session)}
    kept = eps[T_EP.replace(tzinfo=None)]
    new = eps[later.replace(tzinfo=None)]
    # The open alert keeps its mode and link; the new episode is shadow.
    assert (kept.mode, kept.anomaly_episode_id) == ("alert", first[0])
    assert (new.mode, new.anomaly_episode_id) == ("shadow", None)
    assert (await _state(db_session)).state_reason == REASON_MUTED

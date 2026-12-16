"""PUT /api/greenhouses/{id}/detectors/{detector_id}/mute and the effective
alerting fields of GET /api/greenhouses/{id}/detectors (muted, forced_off,
alerting_enabled)."""

from __future__ import annotations

import logging

import pytest
from sqlalchemy import event, select

from src.db.models import SiteDetectorMute
from tests.api.test_site_detectors_api import (  # noqa: F401  (fixtures)
    GH,
    KEY,
    OTHER_KEY,
    OTHER_TENANT,
    TENANT,
    _state,
    client,
    session,
)

_SWITCHES = {"stuck_tolerant": True, "pair_air_canopy": True, "pair_redundant": False}


@pytest.fixture(autouse=True)
def _switches(monkeypatch):
    monkeypatch.setattr("src.config.SITE_DETECTOR_ALERTING_ENABLED", dict(_SWITCHES))
    monkeypatch.delenv("SITE_DETECTOR_ALERTING_FORCE_OFF", raising=False)


def _mute_url(detector_id: str, gh: str = GH) -> str:
    return f"/api/greenhouses/{gh}/detectors/{detector_id}/mute"


def _put(client, detector_id: str, muted: bool, *, tenant_id: str = TENANT, headers=KEY,
         operator_id: str = "op-7", gh: str = GH):
    return client.put(
        _mute_url(detector_id, gh),
        json={"tenant_id": tenant_id, "muted": muted, "operator_id": operator_id},
        headers=headers,
    )


def _flags(client) -> dict[str, tuple[bool, bool, bool]]:
    r = client.get(f"/api/greenhouses/{GH}/detectors", params={"tenant_id": TENANT}, headers=KEY)
    assert r.status_code == 200
    return {
        d["detector_id"]: (d["alerting_enabled"], d["muted"], d["forced_off"])
        for d in r.json()["detectors"]
    }


async def _seed_states(session) -> None:
    for det in _SWITCHES:
        await _state(session, det, "temp_a")
    await session.commit()


@pytest.mark.asyncio
async def test_mute_and_unmute_change_effective_alerting(session, client) -> None:
    await _seed_states(session)
    assert _flags(client) == {
        "pair_air_canopy": (True, False, False),
        "pair_redundant": (False, False, False),
        "stuck_tolerant": (True, False, False),
    }

    r = _put(client, "stuck_tolerant", True)
    assert r.status_code == 200
    body = r.json()
    assert body["tenant_id"] == TENANT and body["greenhouse_id"] == GH
    assert body["detector_id"] == "stuck_tolerant"
    assert body["muted"] is True and body["muted_by"] == "op-7" and body["muted_at"]
    assert body["alerting_enabled"] is False and body["forced_off"] is False
    assert _flags(client)["stuck_tolerant"] == (False, True, False)
    assert _flags(client)["pair_air_canopy"] == (True, False, False)

    # Muting again keeps the first operator.
    again = _put(client, "stuck_tolerant", True, operator_id="op-8")
    assert again.status_code == 200 and again.json()["muted_by"] == "op-7"

    r = _put(client, "stuck_tolerant", False)
    assert r.status_code == 200
    body = r.json()
    assert body["muted"] is False and body["muted_by"] is None and body["muted_at"] is None
    assert body["alerting_enabled"] is True
    assert _flags(client)["stuck_tolerant"] == (True, False, False)
    rows = (await session.execute(select(SiteDetectorMute))).scalars().all()
    assert rows == []


@pytest.mark.asyncio
async def test_unmute_never_turns_a_switched_off_kind_on(session, client) -> None:
    await _seed_states(session)
    assert _put(client, "pair_redundant", True).json()["alerting_enabled"] is False
    assert _flags(client)["pair_redundant"] == (False, True, False)
    assert _put(client, "pair_redundant", False).json()["alerting_enabled"] is False
    assert _flags(client)["pair_redundant"] == (False, False, False)


@pytest.mark.asyncio
async def test_forced_off_reflects_env_kill_switch(session, client, monkeypatch) -> None:
    await _seed_states(session)
    # The import-time config already ANDs the kill switch in; the test mirrors
    # that with a switch dict where the forced id is off.
    monkeypatch.setattr(
        "src.config.SITE_DETECTOR_ALERTING_ENABLED",
        {**_SWITCHES, "stuck_tolerant": False},
    )
    monkeypatch.setenv("SITE_DETECTOR_ALERTING_FORCE_OFF", "stuck_tolerant")
    assert _flags(client) == {
        "pair_air_canopy": (True, False, False),
        "pair_redundant": (False, False, False),
        "stuck_tolerant": (False, False, True),
    }
    body = _put(client, "stuck_tolerant", False).json()
    assert body["forced_off"] is True and body["alerting_enabled"] is False

    monkeypatch.setenv("SITE_DETECTOR_ALERTING_FORCE_OFF", "all")
    assert {k: v[2] for k, v in _flags(client).items()} == dict.fromkeys(_SWITCHES, True)
    # An unknown token forces every kind off, as config does.
    monkeypatch.setenv("SITE_DETECTOR_ALERTING_FORCE_OFF", "typo")
    assert {k: v[2] for k, v in _flags(client).items()} == dict.fromkeys(_SWITCHES, True)


@pytest.mark.asyncio
async def test_forced_off_alone_turns_effective_alerting_off(session, client, monkeypatch) -> None:
    # Even if the switch dict were not ANDed (it is at import), forced wins.
    await _seed_states(session)
    monkeypatch.setenv("SITE_DETECTOR_ALERTING_FORCE_OFF", "pair_air_canopy")
    assert _flags(client)["pair_air_canopy"] == (False, False, True)
    assert _flags(client)["stuck_tolerant"] == (True, False, False)


def test_unknown_detector_is_404(client) -> None:
    r = _put(client, "no_such_kind", True)
    assert r.status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"tenant_id": TENANT, "muted": True, "operator_id": ""},
        {"tenant_id": TENANT, "muted": True, "operator_id": "x" * 256},
        {"tenant_id": TENANT, "muted": True},
        {"tenant_id": TENANT, "operator_id": "op"},
        {"tenant_id": "", "muted": True, "operator_id": "op"},
    ],
)
def test_invalid_body_is_422(client, body) -> None:
    r = client.put(_mute_url("stuck_tolerant"), json=body, headers=KEY)
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_mute_enforces_tenant(session, client) -> None:
    await _seed_states(session)
    r = _put(client, "stuck_tolerant", True, headers=OTHER_KEY)
    assert r.status_code == 403
    assert (await session.execute(select(SiteDetectorMute))).scalars().all() == []
    assert _flags(client)["stuck_tolerant"] == (True, False, False)


@pytest.mark.asyncio
async def test_mute_is_scoped_to_its_tenant_and_greenhouse(session, client) -> None:
    await _seed_states(session)
    assert _put(client, "stuck_tolerant", True, gh="other_gh").status_code == 200
    r = _put(client, "stuck_tolerant", True, tenant_id=OTHER_TENANT, headers=OTHER_KEY)
    assert r.status_code == 200
    assert _flags(client)["stuck_tolerant"] == (True, False, False)


@pytest.mark.parametrize(
    "raw", [None, "", "  ", "a", "a, b", " A ,b,", "all", "a,typo", ",,", "c,ALL"],
)
def test_forced_off_ids_match_after_force_off(raw) -> None:
    from src.config import (
        site_detector_alerting_after_force_off,
        site_detector_alerting_forced_off_ids,
    )

    enabled = {"a": True, "b": True, "c": True}
    after = site_detector_alerting_after_force_off(enabled, raw)
    forced = site_detector_alerting_forced_off_ids(enabled, raw)
    assert forced == {k for k, v in after.items() if not v}


@pytest.mark.asyncio
async def test_mute_logs_no_operator_id(session, client, caplog) -> None:
    """ADR-076 §2: the operator id (an email) is never logged at INFO."""
    await _seed_states(session)
    email = "anna.grower@example.org"
    with caplog.at_level(logging.INFO, logger="src.api.services.site_detector_mutes"):
        assert _put(client, "stuck_tolerant", True, operator_id=email).status_code == 200
        assert _put(client, "stuck_tolerant", False, operator_id=email).status_code == 200
    messages = [r.getMessage() for r in caplog.records
                if r.name == "src.api.services.site_detector_mutes"]
    assert len(messages) == 2
    assert all(email not in m and "operator" not in m for m in messages)
    assert all("stuck_tolerant" in m and TENANT in m and GH in m for m in messages)
    assert "muted=True" in messages[0] and "muted=False" in messages[1]


@pytest.mark.asyncio
async def test_concurrent_mute_keeps_first_operator_and_is_200(session, client) -> None:
    """L1: another request inserts the mute row right before this one's insert.

    The competing row lands on the same connection just before the INSERT runs,
    which is the interleaving of two simultaneous mutes. ON CONFLICT DO NOTHING
    makes the second insert a no-op: 200, and the first muted_by stays.
    """
    await _seed_states(session)
    fired: list[str] = []

    def _race(conn, cursor, statement, parameters, context, executemany) -> None:
        if fired or not statement.lstrip().upper().startswith("INSERT INTO SITE_DETECTOR_MUTES"):
            return
        fired.append(statement)
        cursor.execute(
            "INSERT INTO site_detector_mutes (tenant_id, greenhouse_id, detector_id, muted_by,"
            " muted_at) VALUES (?, ?, ?, ?, ?)",
            (TENANT, GH, "stuck_tolerant", "op-first", "2026-12-16 09:00:00.000000"),
        )

    sync_engine = session.bind.sync_engine
    event.listen(sync_engine, "before_cursor_execute", _race)
    try:
        r = _put(client, "stuck_tolerant", True, operator_id="op-second")
    finally:
        event.remove(sync_engine, "before_cursor_execute", _race)
    assert fired, "the race hook never ran"
    assert r.status_code == 200
    assert r.json()["muted"] is True and r.json()["muted_by"] == "op-first"
    rows = (await session.execute(
        select(SiteDetectorMute).execution_options(populate_existing=True)
    )).scalars().all()
    assert [(m.detector_id, m.muted_by) for m in rows] == [("stuck_tolerant", "op-first")]


def test_overlong_greenhouse_id_is_422(client) -> None:
    """L2: bounded like site_detector_mutes.greenhouse_id (String(255))."""
    r = _put(client, "stuck_tolerant", True, gh="g" * 256)
    assert r.status_code == 422
    assert _put(client, "stuck_tolerant", True, gh="g" * 255).status_code == 200

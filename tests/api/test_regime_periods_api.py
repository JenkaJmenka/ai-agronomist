"""GET, POST, PUT and DELETE /api/greenhouses/{id}/regime-periods (ADR-107 D2, D10).

Tenant and greenhouse ids are made up (D12).
"""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select

from src.api.routes import regime_periods as regime_routes
from src.db.models import GreenhouseRegimePeriod
from tests.api.test_site_detectors_api import (  # noqa: F401  (fixtures)
    GH,
    KEY,
    OTHER_KEY,
    OTHER_TENANT,
    TENANT,
    client,
    session,
)

OTHER_GH = "gh_sd_other"
UTC = dt.timezone.utc


@pytest.fixture(autouse=True)
def passes(monkeypatch) -> list[tuple]:
    """Replace the background pass (ADR-107 D9) with a recorder of its arguments."""
    calls: list[tuple] = []

    async def record(*args):
        calls.append(args)

    monkeypatch.setattr(regime_routes, "run_regime_change_in_background", record)
    return calls


def _url(gh: str = GH, period_id: str | None = None) -> str:
    base = f"/api/greenhouses/{gh}/regime-periods"
    return base if period_id is None else f"{base}/{period_id}"


def _body(kind: str, start: str, end: str | None, tenant_id: str = TENANT) -> dict:
    return {"tenant_id": tenant_id, "kind": kind, "start_date": start, "end_date": end}


def _post(client, kind: str, start: str, end: str | None, *, gh: str = GH, headers=KEY,
          tenant_id: str = TENANT):
    return client.post(_url(gh), json=_body(kind, start, end, tenant_id), headers=headers)


def _list(client, gh: str = GH) -> list[dict]:
    r = client.get(_url(gh), params={"tenant_id": TENANT}, headers=KEY)
    assert r.status_code == 200
    body = r.json()
    assert body["tenant_id"] == TENANT and body["greenhouse_id"] == gh
    return body["periods"]


def _spans(periods: list[dict]) -> list[tuple[str, str, str | None]]:
    return [(p["kind"], p["start_date"], p["end_date"]) for p in periods]


def test_creates_a_period_and_lists_it(client) -> None:
    r = _post(client, "empty", "2026-07-01", "2026-07-20")
    assert r.status_code == 201
    item = r.json()
    assert item["id"] and item["created_at"] and item["updated_at"]
    assert (item["kind"], item["start_date"], item["end_date"]) == (
        "empty", "2026-07-01", "2026-07-20"
    )
    later = _post(client, "no_crop", "2026-08-01", "2026-08-05")
    assert later.status_code == 201
    periods = _list(client)
    # Newest start first.
    assert _spans(periods) == [
        ("no_crop", "2026-08-01", "2026-08-05"),
        ("empty", "2026-07-01", "2026-07-20"),
    ]
    assert periods[1]["id"] == item["id"]


def test_accepts_a_period_that_lies_wholly_in_the_past(client) -> None:
    r = _post(client, "no_crop", "2003-01-15", "2003-02-28")
    assert r.status_code == 201
    assert _spans(_list(client)) == [("no_crop", "2003-01-15", "2003-02-28")]


def test_accepts_an_open_period(client) -> None:
    r = _post(client, "empty", "2026-11-01", None)
    assert r.status_code == 201
    assert r.json()["end_date"] is None
    assert _spans(_list(client)) == [("empty", "2026-11-01", None)]


def test_edits_kind_and_dates(client) -> None:
    created = _post(client, "empty", "2026-07-01", "2026-07-20").json()
    r = client.put(
        _url(period_id=created["id"]),
        json=_body("no_crop", "2026-06-10", None),
        headers=KEY,
    )
    assert r.status_code == 200
    item = r.json()
    assert item["id"] == created["id"]
    assert (item["kind"], item["start_date"], item["end_date"]) == ("no_crop", "2026-06-10", None)
    assert _spans(_list(client)) == [("no_crop", "2026-06-10", None)]


def test_deletes_a_period(client) -> None:
    keep = _post(client, "no_crop", "2026-01-01", "2026-01-31").json()
    gone = _post(client, "empty", "2026-03-01", "2026-03-31").json()
    r = client.delete(_url(period_id=gone["id"]), params={"tenant_id": TENANT}, headers=KEY)
    assert r.status_code == 204
    assert [p["id"] for p in _list(client)] == [keep["id"]]
    again = client.delete(_url(period_id=gone["id"]), params={"tenant_id": TENANT}, headers=KEY)
    assert again.status_code == 404


def test_refuses_an_end_before_the_start_with_422(client) -> None:
    r = _post(client, "empty", "2026-07-20", "2026-07-19")
    assert r.status_code == 422
    created = _post(client, "empty", "2026-07-01", "2026-07-05").json()
    put = client.put(
        _url(period_id=created["id"]),
        json=_body("empty", "2026-07-05", "2026-07-01"),
        headers=KEY,
    )
    assert put.status_code == 422
    assert _spans(_list(client)) == [("empty", "2026-07-01", "2026-07-05")]


def test_refuses_an_unknown_kind_with_422(client) -> None:
    r = _post(client, "fallow", "2026-07-01", "2026-07-05")
    assert r.status_code == 422
    assert _list(client) == []


def test_refuses_an_overlap_with_409_and_names_the_other_period(client) -> None:
    assert _post(client, "empty", "2026-07-01", "2026-07-20").status_code == 201
    # Another kind, sharing one boundary day (both ends are inclusive).
    r = _post(client, "no_crop", "2026-07-20", "2026-07-25")
    assert r.status_code == 409
    detail = r.json()["message"]
    assert "2026-07-01" in detail and "2026-07-20" in detail
    # The next day does not overlap.
    assert _post(client, "no_crop", "2026-07-21", "2026-07-25").status_code == 201
    assert len(_list(client)) == 2


def test_an_open_period_overlaps_every_later_period(client) -> None:
    assert _post(client, "no_crop", "2026-01-01", None).status_code == 201
    r = _post(client, "empty", "2031-05-01", "2031-05-03")
    assert r.status_code == 409
    assert "2026-01-01" in r.json()["message"]
    # An earlier period that ends before the open one starts is fine.
    assert _post(client, "empty", "2025-12-01", "2025-12-31").status_code == 201
    # A new open period that starts before a stored one meets it.
    assert _post(client, "empty", "2025-01-01", None).status_code == 409


def test_editing_a_period_does_not_collide_with_itself(client) -> None:
    created = _post(client, "empty", "2026-07-01", "2026-07-20").json()
    r = client.put(
        _url(period_id=created["id"]),
        json=_body("empty", "2026-07-05", "2026-07-25"),
        headers=KEY,
    )
    assert r.status_code == 200
    assert _spans(_list(client)) == [("empty", "2026-07-05", "2026-07-25")]


async def test_returns_404_for_a_period_of_another_greenhouse(client, session) -> None:
    created = _post(client, "empty", "2026-07-01", "2026-07-20", gh=OTHER_GH).json()
    put = client.put(
        _url(GH, created["id"]), json=_body("no_crop", "2026-09-01", None), headers=KEY
    )
    assert put.status_code == 404
    delete = client.delete(_url(GH, created["id"]), params={"tenant_id": TENANT}, headers=KEY)
    assert delete.status_code == 404
    row = (await session.execute(select(GreenhouseRegimePeriod))).scalar_one()
    assert (row.greenhouse_id, row.kind, row.start_date.isoformat()) == (
        OTHER_GH, "empty", "2026-07-01"
    )


async def test_refuses_another_tenant(client, session) -> None:
    created = _post(client, "empty", "2026-07-01", "2026-07-20").json()
    # The other tenant's key asking for this tenant's data.
    assert client.get(
        _url(), params={"tenant_id": TENANT}, headers=OTHER_KEY
    ).status_code == 403
    assert _post(client, "no_crop", "2026-09-01", None, headers=OTHER_KEY).status_code == 403
    assert client.put(
        _url(period_id=created["id"]), json=_body("no_crop", "2026-09-01", None),
        headers=OTHER_KEY,
    ).status_code == 403
    assert client.delete(
        _url(period_id=created["id"]), params={"tenant_id": TENANT}, headers=OTHER_KEY
    ).status_code == 403
    # The other tenant naming itself cannot reach this tenant's period.
    assert client.put(
        _url(period_id=created["id"]),
        json=_body("no_crop", "2026-09-01", None, tenant_id=OTHER_TENANT),
        headers=OTHER_KEY,
    ).status_code == 404
    other_list = client.get(_url(), params={"tenant_id": OTHER_TENANT}, headers=OTHER_KEY)
    assert other_list.status_code == 200 and other_list.json()["periods"] == []
    rows = (await session.execute(select(GreenhouseRegimePeriod))).scalars().all()
    assert [(r.tenant_id, r.kind) for r in rows] == [(TENANT, "empty")]


def test_lists_only_the_periods_of_the_asked_greenhouse(client) -> None:
    assert _post(client, "empty", "2026-07-01", "2026-07-20").status_code == 201
    # The same dates at another greenhouse do not overlap.
    assert _post(client, "no_crop", "2026-07-01", "2026-07-20", gh=OTHER_GH).status_code == 201
    assert _spans(_list(client, GH)) == [("empty", "2026-07-01", "2026-07-20")]
    assert _spans(_list(client, OTHER_GH)) == [("no_crop", "2026-07-01", "2026-07-20")]


# --------------------------------------------------------------------------- #
# the background pass after a change (ADR-107 D9)
# --------------------------------------------------------------------------- #


def _day(y: int, m: int, d: int) -> dt.datetime:
    return dt.datetime(y, m, d, tzinfo=UTC)


def test_create_schedules_the_pass_with_the_new_range(client, passes) -> None:
    assert _post(client, "empty", "2026-07-01", "2026-07-20").status_code == 201
    assert _post(client, "no_crop", "2026-08-01", None).status_code == 201
    # A refused create schedules nothing.
    assert _post(client, "empty", "2026-07-10", "2026-07-12").status_code == 409
    assert passes == [
        # Whole UTC days: the end is the day after end_date, 00:00.
        (TENANT, GH, _day(2026, 7, 1), _day(2026, 7, 21)),
        (TENANT, GH, _day(2026, 8, 1), None),
    ]


def test_edit_schedules_the_pass_with_the_union_of_the_old_and_the_new_range(client, passes) -> None:
    created = _post(client, "empty", "2026-07-10", "2026-07-20").json()
    later = _post(client, "empty", "2026-09-10", "2026-09-20").json()
    passes.clear()
    # Moved later: the old start and the new end.
    r = client.put(_url(period_id=created["id"]), json=_body("no_crop", "2026-07-15", "2026-07-25"), headers=KEY)
    assert r.status_code == 200
    # Shrunk inside the old range: the old range.
    r = client.put(_url(period_id=created["id"]), json=_body("no_crop", "2026-07-17", "2026-07-18"), headers=KEY)
    assert r.status_code == 200
    # An open new end makes the union open.
    r = client.put(_url(period_id=later["id"]), json=_body("empty", "2026-09-01", None), headers=KEY)
    assert r.status_code == 200
    # A period of another greenhouse: 404, nothing scheduled.
    assert client.put(
        _url(OTHER_GH, created["id"]), json=_body("empty", "2026-07-01", None), headers=KEY
    ).status_code == 404
    assert passes == [
        (TENANT, GH, _day(2026, 7, 10), _day(2026, 7, 26)),
        (TENANT, GH, _day(2026, 7, 15), _day(2026, 7, 26)),
        (TENANT, GH, _day(2026, 9, 1), None),
    ]


def test_delete_schedules_the_pass_with_the_old_range(client, passes) -> None:
    closed = _post(client, "empty", "2026-03-01", "2026-03-31").json()
    open_ = _post(client, "no_crop", "2026-05-01", None).json()
    passes.clear()
    for item in (closed, open_):
        r = client.delete(_url(period_id=item["id"]), params={"tenant_id": TENANT}, headers=KEY)
        assert r.status_code == 204
    # Deleting again: 404, nothing scheduled.
    assert client.delete(
        _url(period_id=closed["id"]), params={"tenant_id": TENANT}, headers=KEY
    ).status_code == 404
    assert passes == [
        (TENANT, GH, _day(2026, 3, 1), _day(2026, 4, 1)),
        (TENANT, GH, _day(2026, 5, 1), None),
    ]


def test_refuses_a_period_id_longer_than_36_characters_with_422(client, passes) -> None:
    _post(client, "empty", "2026-07-01", "2026-07-20")
    passes.clear()
    too_long, unknown = "x" * 37, "y" * 36
    body = _body("no_crop", "2026-07-01", "2026-07-20")

    assert client.put(_url(period_id=too_long), json=body, headers=KEY).status_code == 422
    assert client.delete(
        _url(period_id=too_long), params={"tenant_id": TENANT}, headers=KEY
    ).status_code == 422
    # 36 characters reach the lookup: an unknown id is a 404.
    assert client.put(_url(period_id=unknown), json=body, headers=KEY).status_code == 404
    assert client.delete(
        _url(period_id=unknown), params={"tenant_id": TENANT}, headers=KEY
    ).status_code == 404
    assert passes == []
    assert _spans(_list(client)) == [("empty", "2026-07-01", "2026-07-20")]


def test_a_listed_period_has_one_of_the_two_kinds_in_the_openapi_schema() -> None:
    from src.api.main import app

    schema = app.openapi()["components"]["schemas"]["RegimePeriodItem"]
    assert schema["properties"]["kind"]["enum"] == ["empty", "no_crop"]
    assert "kind" in schema["required"]

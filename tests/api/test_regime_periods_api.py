"""GET, POST, PUT and DELETE /api/greenhouses/{id}/regime-periods (ADR-102 D2, D10).

Tenant and greenhouse ids are made up (D12).
"""

from __future__ import annotations

from sqlalchemy import select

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

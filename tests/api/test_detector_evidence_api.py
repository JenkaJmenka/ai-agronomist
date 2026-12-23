"""GET /api/anomalies/episodes/{episode_id}/detector-evidence (ADR-099 D3)."""

from __future__ import annotations

import datetime as dt
import itertools
import math
from typing import Any, AsyncIterator, Generator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.api.schemas.anomaly_episodes import AnomalyEpisodeSpansResponse
from src.api.schemas.detector_evidence import DetectorEvidenceResponse
from src.api.schemas.episode_explanations import EpisodeExplanationResponse
from src.db.models import AnomalyEpisodeRecord, Base, EpisodeExplanation, SiteDetectorEpisode
from src.db.session import get_db
from src.models.site_detection.registry import registered_detectors

TENANT = "tenant_dev_api"
OTHER_TENANT = "other_tenant_dev"
GH = "gh_dev_api"
OTHER_GH = "gh_dev_api_other"
KEY = {"X-API-Key": "secret-dev"}
OTHER_KEY = {"X-API-Key": "secret-dev-other"}
T0 = dt.datetime(2026, 9, 1, 12, 0, tzinfo=dt.timezone.utc)
HOUR = dt.timedelta(hours=1)
REC_ID = "rec-dev-1"
PARAMS = {"tenant_id": TENANT, "greenhouse_id": GH}
MADE_UP_ID = "zz_made_up_kind"
_ids = itertools.count(1)

PAIR_EVIDENCE: dict[str, Any] = {
    "verdict": "zz_verdict",
    "residual_mean": 1.75,
    "clean_band": {"median": 0.25, "scale": 0.5},
    "share_beyond_k": 0.8125,
    "k": 3.5,
    "window_minutes": 45.0,
    "duration_hours": 2.75,
    "sample_count": 33,
    "regime": "zz_regime",
    "season": "zz_season",
    "calibration": "zz_calibration",
}


def _rec(rec_id: str = REC_ID, *, gh: str = GH, tenant: str = TENANT) -> AnomalyEpisodeRecord:
    return AnomalyEpisodeRecord(
        # The channel carries the id: (tenant, greenhouse, channel, detector, onset) is unique.
        id=rec_id, tenant_id=tenant, greenhouse_id=gh, channel=f"zz1-{rec_id}", detector=MADE_UP_ID,
        fault_type="zz_fault", onset_ts=T0, end_ts=T0 + 5 * HOUR,
        detected_ts=T0, severity="warning", is_ongoing=False, path="upload",
        channels=["zz1"], detectors=[MADE_UP_ID],
    )


def _site(
    *,
    detector_id: str = MADE_UP_ID,
    evidence: Any = None,
    linked: str | None = REC_ID,
    site_id: str | None = None,
    binding_key: str = "zz_b1",
    gh: str = GH,
    tenant: str = TENANT,
    end_ts: dt.datetime | None = T0 + 3 * HOUR,
    is_ongoing: bool = False,
) -> SiteDetectorEpisode:
    return SiteDetectorEpisode(
        id=site_id or f"sde-dev-{next(_ids):05d}", tenant_id=tenant, greenhouse_id=gh,
        detector_id=detector_id, binding_key=binding_key, channel="zz1",
        channels=["zz1", "zz2"], mode="alert", onset_ts=T0, detected_ts=T0 + HOUR,
        end_ts=end_ts, is_ongoing=is_ongoing,
        evidence=dict(PAIR_EVIDENCE) if evidence is None else evidence,
        trigger="upload", anomaly_episode_id=linked,
    )


@pytest_asyncio.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as s:
        yield s
    await engine.dispose()


@pytest.fixture
def client(session, monkeypatch) -> Generator[TestClient, None, None]:
    async def override_get_db():
        yield session

    monkeypatch.setattr("src.config.AUTH_ENABLED", True)
    monkeypatch.setattr("src.api.auth.AUTH_ENABLED", True)
    clear_test_api_keys()
    register_test_api_key(TENANT, "secret-dev")
    register_test_api_key(OTHER_TENANT, "secret-dev-other")
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    clear_test_api_keys()


def _url(episode_id: str) -> str:
    return f"/api/anomalies/episodes/{episode_id}/detector-evidence"


def _parse(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s)


def _get(client: TestClient, episode_id: str = REC_ID, **params: str) -> dict[str, Any]:
    r = client.get(_url(episode_id), params={**PARAMS, **params}, headers=KEY)
    assert r.status_code == 200, r.text
    body = r.json()
    DetectorEvidenceResponse.model_validate(body)
    return body


def _registered_pair_kind() -> Any:
    """A registered kind that draws a residual view (looked up, not named)."""
    for det in registered_detectors():
        if callable(getattr(det, "residual_view", None)) and getattr(det, "residual_formula", ""):
            return det
    pytest.fail("no registered detector with residual_view and residual_formula")


@pytest.mark.asyncio
async def test_evidence_returns_the_pair_block_of_a_linked_pair_episode(session, client) -> None:
    session.add_all([_rec(), _site()])
    await session.commit()

    statements: list[str] = []

    def _count(conn, cursor, statement, *args) -> None:
        statements.append(statement)

    sync_engine = session.bind.sync_engine
    event.listen(sync_engine, "before_cursor_execute", _count)
    try:
        body = _get(client)
    finally:
        event.remove(sync_engine, "before_cursor_execute", _count)

    assert len(statements) <= 2, statements
    assert body["episode_id"] == REC_ID
    assert body["available"] is True
    assert body["reason"] is None
    assert body["detector_id"] == MADE_UP_ID
    assert body["binding_key"] == "zz_b1"
    assert body["mode"] == "alert"
    assert body["channels"] == ["zz1", "zz2"]
    assert _parse(body["onset_ts"]) == T0
    assert _parse(body["detected_ts"]) == T0 + HOUR
    assert _parse(body["end_ts"]) == T0 + 3 * HOUR
    assert body["is_ongoing"] is False
    assert body["duration_hours"] == 2.75
    assert body["sample_count"] == 33
    assert body["pair"] == {
        "residual_mean": 1.75,
        "clean_band_median": 0.25,
        "clean_band_scale": 0.5,
        "share_beyond_k": 0.8125,
        "k": 3.5,
        "window_minutes": 45.0,
        "regime": "zz_regime",
        "season": "zz_season",
        "calibration": "zz_calibration",
    }
    # Only the entry the pair block and the common fields do not use is a fact.
    assert body["facts"] == {"verdict": "zz_verdict"}


@pytest.mark.asyncio
async def test_evidence_returns_generic_facts_for_an_episode_without_a_pair_shape(
    session, client
) -> None:
    evidence = {
        "frozen_level": 70.5,
        "spread": 0.0,
        "tolerance": 0.25,
        "min_hours": 4,
        "dwell": {"width": 0.5, "count": 3},
        "zz_list": [1, 2, 3],
        "duration_hours": 6.5,
        "sample_count": 78,
    }
    session.add_all([_rec(), _site(evidence=evidence, end_ts=None, is_ongoing=True)])
    await session.commit()
    body = _get(client)
    assert body["available"] is True
    assert body["pair"] is None
    assert body["facts"] == {"frozen_level": 70.5, "spread": 0.0, "tolerance": 0.25, "min_hours": 4}
    assert isinstance(body["facts"]["min_hours"], int)
    assert "dwell" not in body["facts"]
    assert body["duration_hours"] == 6.5
    assert body["sample_count"] == 78
    assert body["has_difference_view"] is False
    assert body["is_ongoing"] is True
    # No end on the site row: the alert row's end is given.
    assert _parse(body["end_ts"]) == T0 + 5 * HOUR


@pytest.mark.asyncio
async def test_pair_block_is_decided_by_shape_not_by_detector_id(session, client) -> None:
    registered = _registered_pair_kind()
    no_band = {k: v for k, v in PAIR_EVIDENCE.items() if k != "clean_band"}
    session.add_all([
        _rec("rec-made-up"),
        _site(detector_id=MADE_UP_ID, linked="rec-made-up"),
        _rec("rec-registered"),
        _site(detector_id=registered.detector_id, evidence=no_band, linked="rec-registered"),
    ])
    await session.commit()

    made_up = _get(client, "rec-made-up")
    assert made_up["detector_id"] == MADE_UP_ID
    assert made_up["pair"] is not None
    assert made_up["pair"]["residual_mean"] == 1.75
    assert made_up["pair"]["clean_band_median"] == 0.25

    reg = _get(client, "rec-registered")
    assert reg["detector_id"] == registered.detector_id
    assert reg["pair"] is None
    assert reg["has_difference_view"] is False
    # Without the shape, the keys the pair block would use stay as facts.
    assert reg["facts"]["residual_mean"] == 1.75
    assert reg["facts"]["k"] == 3.5


@pytest.mark.asyncio
async def test_null_and_non_finite_numbers_come_back_as_null(session, client) -> None:
    evidence = {
        "residual_mean": None,
        "clean_band": {"median": float("nan"), "scale": "zz_text"},
        "share_beyond_k": float("inf"),
        "k": True,
        "window_minutes": "zz_text",
        "duration_hours": float("-inf"),
        "sample_count": float("nan"),
        "regime": 3,
        "zz_bad": float("nan"),
        "zz_none": None,
    }
    session.add_all([_rec(), _site(evidence=evidence)])
    await session.commit()
    body = _get(client)
    pair = body["pair"]
    assert pair is not None
    for key in (
        "residual_mean", "clean_band_median", "clean_band_scale",
        "share_beyond_k", "k", "window_minutes", "regime", "season", "calibration",
    ):
        assert pair[key] is None, key
    assert body["duration_hours"] is None
    assert body["sample_count"] is None
    # A non-finite top-level float is not a fact; a None one is.
    assert "zz_bad" not in body["facts"]
    assert body["facts"]["zz_none"] is None
    for value in body["facts"].values():
        assert not (isinstance(value, float) and not math.isfinite(value))


@pytest.mark.asyncio
async def test_evidence_is_unavailable_for_an_episode_without_a_site_row(session, client) -> None:
    session.add_all([_rec(), _site(linked="rec-someone-else")])
    await session.commit()
    body = _get(client)
    assert body == {
        "episode_id": REC_ID,
        "available": False,
        "reason": "no_site_detector_episode",
        "detector_id": None,
        "binding_key": None,
        "mode": None,
        "channels": [],
        "onset_ts": None,
        "detected_ts": None,
        "end_ts": None,
        "is_ongoing": None,
        "duration_hours": None,
        "sample_count": None,
        "pair": None,
        "facts": {},
        "residual_description": None,
        "has_difference_view": False,
    }


@pytest.mark.asyncio
async def test_evidence_404_for_unknown_id_and_for_another_greenhouse(session, client) -> None:
    session.add_all([
        _rec("rec-other-gh", gh=OTHER_GH),
        _site(linked="rec-other-gh", gh=OTHER_GH),
        _rec(),
        # Same id linked, but the site row lives in another greenhouse.
        _site(linked=REC_ID, gh=OTHER_GH, binding_key="zz_b2"),
    ])
    await session.commit()
    r = client.get(_url("no-such-episode"), params=PARAMS, headers=KEY)
    assert r.status_code == 404
    assert r.json()["message"] == "Episode not found"
    r = client.get(_url("rec-other-gh"), params=PARAMS, headers=KEY)
    assert r.status_code == 404
    assert r.json()["message"] == "Episode not found"
    # Its own greenhouse finds it.
    assert _get(client, "rec-other-gh", greenhouse_id=OTHER_GH)["available"] is True
    # A site row of another greenhouse is not reachable through this greenhouse's record.
    body = _get(client)
    assert body["available"] is False
    assert body["reason"] == "no_site_detector_episode"


@pytest.mark.asyncio
async def test_evidence_requires_api_key_and_tenant_access(session, client) -> None:
    session.add_all([
        _rec(),
        _site(),
        _rec("rec-dev-2"),
        # Same greenhouse name and link, but another tenant's site row.
        _site(linked="rec-dev-2", tenant=OTHER_TENANT),
    ])
    await session.commit()
    no_key_ref = client.get("/api/anomalies/episodes/rec-x/explanation", params=PARAMS)
    no_key = client.get(_url(REC_ID), params=PARAMS)
    assert no_key_ref.status_code in (401, 403)
    assert no_key.status_code == no_key_ref.status_code

    other_ref = client.get(
        "/api/anomalies/episodes/rec-x/explanation", params=PARAMS, headers=OTHER_KEY
    )
    other = client.get(_url(REC_ID), params=PARAMS, headers=OTHER_KEY)
    assert other_ref.status_code in (401, 403)
    assert other.status_code == other_ref.status_code
    assert "residual_mean" not in other.text

    # The other tenant's key on its own tenant does not see this tenant's record.
    own = client.get(
        _url(REC_ID), params={"tenant_id": OTHER_TENANT, "greenhouse_id": GH}, headers=OTHER_KEY
    )
    assert own.status_code == 404

    assert _get(client)["available"] is True
    cross = _get(client, "rec-dev-2")
    assert cross["available"] is False


@pytest.mark.asyncio
async def test_lowest_site_row_wins_when_two_link_to_one_alert(session, client) -> None:
    session.add_all([
        _rec(),
        _site(site_id="sde-zz-b", binding_key="zz_b_second", evidence={"zz_tag": "second"}),
        _site(site_id="sde-zz-a", binding_key="zz_b_first", evidence={"zz_tag": "first"}),
    ])
    await session.commit()
    body = _get(client)
    assert body["binding_key"] == "zz_b_first"
    assert body["facts"] == {"zz_tag": "first"}


class _FakeKind:
    detector_id = "zz_fake_kind"
    residual_formula = "zz1 minus zz2"

    def residual_view(self, *args: Any, **kwargs: Any) -> None:
        return None


@pytest.mark.asyncio
async def test_difference_view_flag_and_description_follow_the_registered_detector(
    session, client, monkeypatch
) -> None:
    monkeypatch.setattr(
        "src.api.services.detector_evidence_service.registered_detectors",
        lambda: (_FakeKind(),),
    )
    session.add_all([
        _rec("rec-fake"),
        _site(detector_id="zz_fake_kind", linked="rec-fake"),
        _rec("rec-unregistered"),
        _site(detector_id="zz_not_registered", linked="rec-unregistered"),
        _rec("rec-fake-no-shape"),
        _site(
            detector_id="zz_fake_kind", linked="rec-fake-no-shape", binding_key="zz_b3",
            evidence={"zz_level": 1.0},
        ),
    ])
    await session.commit()

    fake = _get(client, "rec-fake")
    assert fake["pair"] is not None
    assert fake["has_difference_view"] is True
    assert fake["residual_description"] == "zz1 minus zz2"

    unreg = _get(client, "rec-unregistered")
    assert unreg["pair"] is not None
    assert unreg["has_difference_view"] is False
    assert unreg["residual_description"] is None

    # Registered with a view, but no pair block: no difference view.
    no_shape = _get(client, "rec-fake-no-shape")
    assert no_shape["pair"] is None
    assert no_shape["has_difference_view"] is False
    assert no_shape["residual_description"] == "zz1 minus zz2"


@pytest.mark.asyncio
async def test_evidence_route_does_not_shadow_repeats_spans_or_explanation(session, client) -> None:
    session.add_all([
        _rec(),
        _site(),
        EpisodeExplanation(
            episode_id=REC_ID, tenant_id=TENANT, greenhouse_id=GH, status="explained",
            likely_cause_label="zz cause", confidence="high", result={"summary": "x"},
        ),
    ])
    await session.commit()

    spans = client.get(
        "/api/anomalies/episodes/spans",
        params={**PARAMS, "start": (T0 - HOUR).isoformat(), "end": (T0 + HOUR).isoformat()},
        headers=KEY,
    )
    assert spans.status_code == 200, spans.text
    AnomalyEpisodeSpansResponse.model_validate(spans.json())
    assert "has_difference_view" not in spans.json()

    expl = client.get(f"/api/anomalies/episodes/{REC_ID}/explanation", params=PARAMS, headers=KEY)
    assert expl.status_code == 200, expl.text
    EpisodeExplanationResponse.model_validate(expl.json())
    assert expl.json()["status"] == "explained"
    assert "has_difference_view" not in expl.json()

    rep = client.get(f"/api/anomalies/episodes/{REC_ID}/repeats", params=PARAMS, headers=KEY)
    assert rep.status_code == 200, rep.text
    assert "same_detector" in rep.json()
    assert "has_difference_view" not in rep.json()

    assert _get(client)["available"] is True

    # "spans" as an id is the detector-evidence route of an (unknown) episode.
    spans_as_id = client.get(_url("spans"), params=PARAMS, headers=KEY)
    assert spans_as_id.status_code == 404
    assert spans_as_id.json()["message"] == "Episode not found"

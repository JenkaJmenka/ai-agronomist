"""detector-evidence and detector-series on alerts the production path wrote (ADR-099 D3, D4, D5).

No hand-made alert row and no test double: one greenhouse gets raw readings
and a channel inventory, then ``run_site_detectors`` with its default
detectors (``registered_detectors()``) calibrates on the stored clean weeks,
detects over the faulty week and ``write_alert_rows`` writes and links the
``anomaly_episodes`` rows. The two GET routes are then asked about those rows.

Readings (5-minute cadence, simulated by ``tests/models/test_site_detection_pair_checks.py``):

- clean weeks 0 .. N_CLEAN-1 from ``_week`` (air, canopy and RH channels);
- the held-out week of ``_faulty_canopy``: canopy + 3.0 over day 3, 08:00-20:00
  (the air vs canopy fault), and RH held at one value over day 5,
  06:00-18:00 (a frozen probe for ``stuck_tolerant``).

The inventory binds AIR / CANOPY to ``pair_air_canopy`` (alerting switch on)
and every indoor channel to ``stuck_tolerant`` (alerting switch on); no
humidity-deficit channel, no second probe of one quantity, so
``pair_psychrometric`` and ``pair_redundant`` are inactive.

The site is seeded once per module into a SQLite file; every request reads it
through its own engine without a pool, so no connection crosses event loops.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import math
from typing import Any, Iterator

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.api.auth import clear_test_api_keys, register_test_api_key
from src.api.main import app
from src.api.schemas.detector_evidence import DetectorEvidenceResponse, DetectorSeriesResponse
from src.api.services.site_detection_runner import run_site_detectors
from src.db.models import AnomalyEpisodeRecord, Base, RawReading, SiteChannel, SiteDetector, SiteDetectorEpisode
from src.db.session import get_db
from tests.models.test_site_detection_pair_checks import (
    AIR,
    CANOPY,
    HELD_OUT,
    LOC,
    N_CLEAN,
    RH,
    _fault_window,
    _faulty_canopy,
    _week,
)

UTC = dt.timezone.utc
TENANT = "tenant_dev_e2e"
GH = "gh_dev_e2e"
API_KEY = "secret-dev-e2e"
HEADERS = {"X-API-Key": API_KEY}
SCOPE = {"tenant_id": TENANT, "greenhouse_id": GH}
PAIR_KIND = "pair_air_canopy"
STUCK_KIND = "stuck_tolerant"
READING_EPISODE_ID = "reading-episode-same-upload"
# Mutable pieces of the response the evidence JSON is compared with.
PAIR_KEYS = ("residual_mean", "share_beyond_k", "k", "window_minutes")
TOL = 1e-6


# --------------------------------------------------------------------------- #
# readings and inventory
# --------------------------------------------------------------------------- #


def _faulty_week() -> tuple[pd.DataFrame, tuple[pd.Timestamp, pd.Timestamp], tuple[pd.Timestamp, pd.Timestamp]]:
    """The held-out frame with the canopy fault, plus RH frozen on day 5; and the two fault spans."""
    held_out = [_week(w) for w in HELD_OUT]
    frame = _faulty_canopy(held_out)
    canopy_span = _fault_window(held_out[1])
    freeze = _fault_window(frame, day=5, start_hour=6, hours=12)
    frame = frame.copy()
    frame.loc[freeze[0] : freeze[1], RH] = float(frame.loc[freeze[0], RH])
    return frame, canopy_span, freeze


def _rows(frame: pd.DataFrame) -> list[RawReading]:
    return [
        RawReading(
            tenant_id=TENANT,
            greenhouse_id=GH,
            timestamp=ts.to_pydatetime(),
            source="csv",
            data={AIR: float(a), CANOPY: float(c), RH: float(h)},
        )
        for ts, a, c, h in zip(frame.index, frame[AIR], frame[CANOPY], frame[RH], strict=True)
    ]


def _inventory() -> list[SiteChannel]:
    spec = ((AIR, "air_temperature", "degC"), (CANOPY, "canopy_temperature", "degC"), (RH, "relative_humidity", "%"))
    return [
        SiteChannel(
            tenant_id=TENANT,
            greenhouse_id=GH,
            channel_key=key,
            role="indoor_sensor",
            quantity=quantity,
            unit=unit,
            location=LOC,
            status="measured",
        )
        for key, quantity, unit in spec
    ]


def _utc(ts: Any) -> dt.datetime | None:
    if ts is None:
        return None
    if isinstance(ts, pd.Timestamp):
        ts = ts.to_pydatetime()
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


# --------------------------------------------------------------------------- #
# the module's seeded site
# --------------------------------------------------------------------------- #


async def _seed_and_run(url: str) -> dict[str, Any]:
    engine = create_async_engine(url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    faulty, canopy_span, freeze = _faulty_week()
    async with factory() as db:
        for w in range(N_CLEAN):
            db.add_all(_rows(_week(w)))
        db.add_all(_rows(faulty))
        db.add_all(_inventory())
        await db.commit()

        inserted: list[str] = []
        span_start = faulty.index[0].to_pydatetime()
        span_end = faulty.index[-1].to_pydatetime()
        await run_site_detectors(
            db,
            tenant_id=TENANT,
            greenhouse_id=GH,
            span_start=span_start,
            span_end=span_end,
            trigger="upload",
            raise_on_error=True,
            alert_episode_ids=inserted,
        )
        await db.commit()

        states = [
            (r.detector_id, r.binding_key, r.state, r.state_reason)
            for r in (await db.execute(select(SiteDetector).order_by(SiteDetector.detector_id, SiteDetector.binding_key))).scalars()
        ]
        linked = list(
            (
                await db.execute(
                    select(SiteDetectorEpisode)
                    .where(SiteDetectorEpisode.anomaly_episode_id.is_not(None))
                    .order_by(SiteDetectorEpisode.onset_ts, SiteDetectorEpisode.id)
                )
            ).scalars()
        )
        records = {
            r.id: r
            for r in (await db.execute(select(AnomalyEpisodeRecord))).scalars()
        }
        alerts = [
            {
                "record_id": ep.anomaly_episode_id,
                "record_detector": records[ep.anomaly_episode_id].detector,
                "detector_id": ep.detector_id,
                "binding_key": ep.binding_key,
                "mode": ep.mode,
                "channels": list(ep.channels or []),
                "evidence": dict(ep.evidence or {}),
                "onset": _utc(ep.onset_ts),
                "end": _utc(ep.end_ts) or _utc(records[ep.anomaly_episode_id].end_ts),
                "is_ongoing": bool(ep.is_ongoing),
            }
            for ep in linked
        ]

        # A reading-level episode of the same upload (the upload pipeline's own
        # row, not a site detector's): no site_detector_episodes row links it.
        # Added after the run so it neither blocks a clean week nor touches the alerts.
        reading_onset = canopy_span[0].to_pydatetime()
        db.add(
            AnomalyEpisodeRecord(
                id=READING_EPISODE_ID,
                tenant_id=TENANT,
                greenhouse_id=GH,
                channel=AIR,
                detector="stuck_fault",
                fault_type="stuck_fault",
                onset_ts=reading_onset,
                end_ts=reading_onset + dt.timedelta(hours=2),
                detected_ts=reading_onset,
                duration_seconds=7200,
                severity="warning",
                is_ongoing=False,
                path="upload",
            )
        )
        await db.commit()
    await engine.dispose()
    return {
        "inserted": inserted,
        "states": states,
        "alerts": alerts,
        "canopy_span": tuple(_utc(t) for t in canopy_span),
        "freeze": tuple(_utc(t) for t in freeze),
    }


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    url = f"sqlite+aiosqlite:///{tmp_path_factory.mktemp('dev_e2e') / 'site.db'}"
    facts = asyncio.run(_seed_and_run(url))
    facts["url"] = url
    return facts


@pytest.fixture(scope="module")
def client(site: dict[str, Any]) -> Iterator[TestClient]:
    engine = create_async_engine(site["url"], poolclass=NullPool)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with factory() as s:
            yield s

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("src.config.AUTH_ENABLED", True)
        mp.setattr("src.api.auth.AUTH_ENABLED", True)
        clear_test_api_keys()
        register_test_api_key(TENANT, API_KEY)
        app.dependency_overrides[get_db] = override_get_db
        try:
            with TestClient(app) as c:
                yield c
        finally:
            app.dependency_overrides.clear()
            clear_test_api_keys()


def _overlaps(alert: dict[str, Any], span: tuple[dt.datetime, dt.datetime]) -> bool:
    return alert["onset"] <= span[1] and alert["end"] >= span[0]


def _alert(site: dict[str, Any], kind: str, span_key: str) -> dict[str, Any]:
    """The first linked alert of ``kind`` over the injected fault; it must be a row this run inserted."""
    mine = [a for a in site["alerts"] if a["detector_id"] == kind and _overlaps(a, site[span_key])]
    assert mine, (kind, site["states"], [(a["detector_id"], a["onset"], a["end"]) for a in site["alerts"]])
    alert = mine[0]
    assert alert["mode"] == "alert"
    assert alert["record_detector"] == kind
    assert alert["record_id"] in site["inserted"]
    return alert


def _evidence(client: TestClient, record_id: str) -> dict[str, Any]:
    r = client.get(f"/api/anomalies/episodes/{record_id}/detector-evidence", params=SCOPE, headers=HEADERS)
    assert r.status_code == 200, r.text
    body = r.json()
    DetectorEvidenceResponse.model_validate(body)
    return body


def _series(client: TestClient, record_id: str, **window: str) -> dict[str, Any]:
    r = client.get(
        f"/api/anomalies/episodes/{record_id}/detector-series", params={**SCOPE, **window}, headers=HEADERS
    )
    assert r.status_code == 200, r.text
    body = r.json()
    DetectorSeriesResponse.model_validate(body)
    return body


def _ts(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s).astimezone(UTC)


def _is_number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


# --------------------------------------------------------------------------- #
# tests
# --------------------------------------------------------------------------- #


def test_real_pair_alert_evidence_equals_the_stored_evidence(site, client) -> None:
    alert = _alert(site, PAIR_KIND, "canopy_span")
    stored = alert["evidence"]
    assert stored["verdict"] == "pair"

    body = _evidence(client, alert["record_id"])
    assert body["available"] is True
    assert body["detector_id"] == PAIR_KIND
    assert body["mode"] == "alert"
    pair = body["pair"]
    assert pair is not None
    for key in PAIR_KEYS:
        assert _is_number(stored[key]), (key, stored[key])
        assert pair[key] == stored[key], key
    assert pair["clean_band_median"] == stored["clean_band"]["median"]
    assert pair["clean_band_scale"] == stored["clean_band"]["scale"]
    # The median and the scale are different numbers, so swapping them cannot pass.
    assert stored["clean_band"]["median"] != stored["clean_band"]["scale"]
    assert body["channels"] == alert["channels"] == [AIR, CANOPY]
    assert body["has_difference_view"] is True
    assert isinstance(body["residual_description"], str) and body["residual_description"].strip()


def test_real_pair_alert_series_agrees_with_the_evidence(site, client) -> None:
    alert = _alert(site, PAIR_KIND, "canopy_span")
    pair = _evidence(client, alert["record_id"])["pair"]
    onset, end = alert["onset"], alert["end"]

    body = _series(client, alert["record_id"], start=onset.isoformat(), end=end.isoformat())
    assert body["available"] is True
    assert body["downsampled"] is False
    points = body["points"]
    assert points
    for p in points:
        assert onset <= _ts(p["ts"]) <= end, p["ts"]

    full = [p for p in points if p["residual"] is not None and p["lower"] is not None and p["upper"] is not None]
    assert full
    residuals = np.array([p["residual"] for p in full])
    beyond = np.array([p["residual"] <= p["lower"] or p["residual"] >= p["upper"] for p in full])
    mean = float(residuals.mean())
    share = float(beyond.mean())
    assert abs(mean - pair["residual_mean"]) <= TOL, (mean, pair["residual_mean"])
    assert abs(share - pair["share_beyond_k"]) <= TOL, (share, pair["share_beyond_k"])


def test_real_pair_alert_default_series_window_contains_the_episode(site, client) -> None:
    alert = _alert(site, PAIR_KIND, "canopy_span")
    onset, end = alert["onset"], alert["end"]
    asked = _series(client, alert["record_id"], start=onset.isoformat(), end=end.isoformat())

    body = _series(client, alert["record_id"])
    assert body["available"] is True
    assert _ts(body["window_start"]) <= onset
    assert _ts(body["window_end"]) >= end
    inside = [p for p in body["points"] if onset <= _ts(p["ts"]) <= end]
    assert inside
    assert inside == asked["points"]
    # The default window is wider than the episode: it shows points around it too.
    assert len(body["points"]) > len(inside)


def test_real_stuck_tolerant_alert_gives_facts_and_no_difference_view(site, client) -> None:
    alert = _alert(site, STUCK_KIND, "freeze")
    assert alert["channels"] == [RH]

    body = _evidence(client, alert["record_id"])
    assert body["available"] is True
    assert body["detector_id"] == STUCK_KIND
    assert body["pair"] is None
    facts = body["facts"]
    assert _is_number(facts.get("frozen_level")), facts
    assert _is_number(facts.get("tolerance")), facts
    assert facts["frozen_level"] == alert["evidence"]["frozen_level"]
    assert facts["tolerance"] == alert["evidence"]["tolerance"]
    assert body["has_difference_view"] is False

    series = _series(client, alert["record_id"])
    assert series["available"] is False
    assert series["reason"] == "no_difference_view"
    assert series["points"] == []


def test_reading_episode_of_the_same_upload_has_no_detector_evidence(site, client) -> None:
    assert READING_EPISODE_ID not in {a["record_id"] for a in site["alerts"]}
    # The same scope does hold linked alerts, so the routes do find site rows here.
    assert site["alerts"]

    body = _evidence(client, READING_EPISODE_ID)
    assert body["episode_id"] == READING_EPISODE_ID
    assert body["available"] is False
    assert body["reason"] == "no_site_detector_episode"
    assert body["pair"] is None

    series = _series(client, READING_EPISODE_ID)
    assert series["available"] is False
    assert series["reason"] == "no_site_detector_episode"
    assert series["points"] == []

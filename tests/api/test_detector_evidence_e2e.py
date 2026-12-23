"""detector-evidence and detector-series on alerts the production path wrote (ADR-099 D3-D5, ADR-100).

No hand-made alert row and no test double: two greenhouses of one tenant get
raw readings and a channel inventory, then ``run_site_detectors`` with its
default detectors (``registered_detectors()``) calibrates each site on its
stored clean weeks, detects over the faulty week and ``write_alert_rows``
writes and links the ``anomaly_episodes`` rows. The two GET routes are then
asked about those rows.

Readings (5-minute cadence, simulated by ``tests/models/test_site_detection_pair_checks.py``),
on both sites: clean weeks 0 .. N_CLEAN-1 from ``_week`` and the held-out week
``_week(HELD_OUT[1])``.

- PAIR SITE (air, canopy and RH channels): in the held-out week the canopy
  drifts away from the air along a linear ramp, ``numpy.linspace(0.0, 3.0, n)``
  added over ``_fault_window`` (day 3, 08:00-19:55). A ramp passes through every
  distance from the clean band, so the episode holds samples between the band
  and twice its half-width, and a doubled band changes the share beyond k
  (ADR-100 D2). The inventory binds AIR / CANOPY to ``pair_air_canopy``; there
  is no humidity-deficit channel and no second probe of one quantity, so
  ``pair_psychrometric`` and ``pair_redundant`` are inactive.
- STUCK SITE (air and RH channels only, no canopy in the inventory or the
  readings): in the held-out week RH is held at one value over day 5,
  06:00-17:55 (a frozen probe for ``stuck_tolerant``). Without the noisy
  simulated canopy channel the kind's clean-week budget, summed over its
  bindings at the site, is that of air and RH (ADR-100 D1).

The ``stuck_tolerant`` state of the pair site is not asserted: it is a
property of the simulated canopy noise, not of the feature.

Both sites are seeded once per module into one SQLite file; every request
reads it through its own engine without a pool, so no connection crosses
event loops.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import math
import time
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
    _week,
)

UTC = dt.timezone.utc
TENANT = "tenant_dev_e2e"
PAIR_GH = "gh_dev_e2e_pair"
STUCK_GH = "gh_dev_e2e_stuck"
API_KEY = "secret-dev-e2e"
HEADERS = {"X-API-Key": API_KEY}
PAIR_KIND = "pair_air_canopy"
STUCK_KIND = "stuck_tolerant"
READING_EPISODE_ID = "reading-episode-same-upload"
PAIR_CHANNELS = (AIR, CANOPY, RH)
STUCK_CHANNELS = (AIR, RH)
CHANNEL_SPEC = {
    AIR: ("air_temperature", "degC"),
    CANOPY: ("canopy_temperature", "degC"),
    RH: ("relative_humidity", "%"),
}
# Scalar pieces of the pair block the evidence JSON is compared with.
PAIR_KEYS = ("residual_mean", "share_beyond_k", "k", "window_minutes")
COMMON_KEYS = ("duration_hours", "sample_count")
STUCK_FACT_KEYS = ("frozen_level", "spread", "tolerance", "min_hours")
TOL = 1e-6
SYMMETRY_TOL = 1e-9
RAMP_TOP = 3.0


# --------------------------------------------------------------------------- #
# readings and inventory
# --------------------------------------------------------------------------- #


def _pair_week() -> tuple[pd.DataFrame, tuple[pd.Timestamp, pd.Timestamp]]:
    """The held-out week with the canopy ramp 0 -> +3.0 over ``_fault_window`` (ADR-100 D2)."""
    frame = _week(HELD_OUT[1]).copy()
    span = _fault_window(frame)
    n = len(frame.loc[span[0] : span[1]])
    frame.loc[span[0] : span[1], CANOPY] += np.linspace(0.0, RAMP_TOP, n)
    return frame, span


def _stuck_week() -> tuple[pd.DataFrame, tuple[pd.Timestamp, pd.Timestamp]]:
    """The held-out week with RH held at its value at the start of day 5, 06:00, for 12 hours."""
    frame = _week(HELD_OUT[1]).copy()
    freeze = _fault_window(frame, day=5, start_hour=6, hours=12)
    frame.loc[freeze[0] : freeze[1], RH] = float(frame.loc[freeze[0], RH])
    return frame, freeze


def _rows(frame: pd.DataFrame, gh: str, keys: tuple[str, ...]) -> list[RawReading]:
    values = {k: frame[k].to_numpy() for k in keys}
    return [
        RawReading(
            tenant_id=TENANT,
            greenhouse_id=gh,
            timestamp=ts.to_pydatetime(),
            source="csv",
            data={k: float(values[k][i]) for k in keys},
        )
        for i, ts in enumerate(frame.index)
    ]


def _inventory(gh: str, keys: tuple[str, ...]) -> list[SiteChannel]:
    return [
        SiteChannel(
            tenant_id=TENANT,
            greenhouse_id=gh,
            channel_key=key,
            role="indoor_sensor",
            quantity=CHANNEL_SPEC[key][0],
            unit=CHANNEL_SPEC[key][1],
            location=LOC,
            status="measured",
        )
        for key in keys
    ]


def _utc(ts: Any) -> dt.datetime | None:
    if ts is None:
        return None
    if isinstance(ts, pd.Timestamp):
        ts = ts.to_pydatetime()
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


# --------------------------------------------------------------------------- #
# the module's two seeded sites
# --------------------------------------------------------------------------- #


async def _seed_site(
    factory: async_sessionmaker,
    gh: str,
    keys: tuple[str, ...],
    faulty: pd.DataFrame,
    span: tuple[pd.Timestamp, pd.Timestamp],
) -> dict[str, Any]:
    """Store readings and inventory of one greenhouse, run the site detectors once, read what they wrote."""
    async with factory() as db:
        for w in range(N_CLEAN):
            db.add_all(_rows(_week(w), gh, keys))
        db.add_all(_rows(faulty, gh, keys))
        db.add_all(_inventory(gh, keys))
        await db.commit()

        inserted: list[str] = []
        await run_site_detectors(
            db,
            tenant_id=TENANT,
            greenhouse_id=gh,
            span_start=faulty.index[0].to_pydatetime(),
            span_end=faulty.index[-1].to_pydatetime(),
            trigger="upload",
            raise_on_error=True,
            alert_episode_ids=inserted,
        )
        await db.commit()

        detectors = list(
            (
                await db.execute(
                    select(SiteDetector)
                    .where(SiteDetector.tenant_id == TENANT, SiteDetector.greenhouse_id == gh)
                    .order_by(SiteDetector.detector_id, SiteDetector.binding_key)
                )
            ).scalars()
        )
        states = [(r.detector_id, r.binding_key, r.state, r.state_reason) for r in detectors]
        week_counts = {
            (r.detector_id, r.binding_key): (r.budget or {}).get("week_counts")
            for r in detectors
            if isinstance(r.budget, dict)
        }
        linked = list(
            (
                await db.execute(
                    select(SiteDetectorEpisode)
                    .where(
                        SiteDetectorEpisode.tenant_id == TENANT,
                        SiteDetectorEpisode.greenhouse_id == gh,
                        SiteDetectorEpisode.anomaly_episode_id.is_not(None),
                    )
                    .order_by(SiteDetectorEpisode.onset_ts, SiteDetectorEpisode.id)
                )
            ).scalars()
        )
        records = {
            r.id: r
            for r in (
                await db.execute(
                    select(AnomalyEpisodeRecord).where(
                        AnomalyEpisodeRecord.tenant_id == TENANT, AnomalyEpisodeRecord.greenhouse_id == gh
                    )
                )
            ).scalars()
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
    return {
        "gh": gh,
        "scope": {"tenant_id": TENANT, "greenhouse_id": gh},
        "inserted": inserted,
        "states": states,
        "week_counts": week_counts,
        "alerts": alerts,
        "span": tuple(_utc(t) for t in span),
    }


async def _seed_and_run(url: str) -> dict[str, Any]:
    engine = create_async_engine(url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    pair_frame, ramp = _pair_week()
    pair = await _seed_site(factory, PAIR_GH, PAIR_CHANNELS, pair_frame, ramp)
    stuck_frame, freeze = _stuck_week()
    stuck = await _seed_site(factory, STUCK_GH, STUCK_CHANNELS, stuck_frame, freeze)

    # A reading-level episode of the pair site's upload (the upload pipeline's
    # own row, not a site detector's): no site_detector_episodes row links it.
    # Added after the runs so it neither blocks a clean week nor touches the alerts.
    async with factory() as db:
        reading_onset = ramp[0].to_pydatetime()
        db.add(
            AnomalyEpisodeRecord(
                id=READING_EPISODE_ID,
                tenant_id=TENANT,
                greenhouse_id=PAIR_GH,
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
    return {"pair": pair, "stuck": stuck}


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    url = f"sqlite+aiosqlite:///{tmp_path_factory.mktemp('dev_e2e') / 'sites.db'}"
    t0 = time.perf_counter()
    facts = asyncio.run(_seed_and_run(url))
    facts["seed_seconds"] = time.perf_counter() - t0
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


def _alert(one: dict[str, Any], kind: str) -> dict[str, Any]:
    """The first linked alert of ``kind`` over the site's injected fault; a row this run inserted."""
    mine = [a for a in one["alerts"] if a["detector_id"] == kind and _overlaps(a, one["span"])]
    assert mine, (
        kind,
        one["states"],
        one["week_counts"],
        [(a["detector_id"], a["onset"], a["end"]) for a in one["alerts"]],
    )
    alert = mine[0]
    assert alert["mode"] == "alert"
    assert alert["record_detector"] == kind
    assert alert["record_id"] in one["inserted"]
    return alert


def _evidence(client: TestClient, one: dict[str, Any], record_id: str) -> dict[str, Any]:
    r = client.get(f"/api/anomalies/episodes/{record_id}/detector-evidence", params=one["scope"], headers=HEADERS)
    assert r.status_code == 200, r.text
    body = r.json()
    DetectorEvidenceResponse.model_validate(body)
    return body


def _series(client: TestClient, one: dict[str, Any], record_id: str, **window: str) -> dict[str, Any]:
    r = client.get(
        f"/api/anomalies/episodes/{record_id}/detector-series", params={**one["scope"], **window}, headers=HEADERS
    )
    assert r.status_code == 200, r.text
    body = r.json()
    DetectorSeriesResponse.model_validate(body)
    return body


def _ts(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s).astimezone(UTC)


def _is_number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _episode_series(client: TestClient, one: dict[str, Any], alert: dict[str, Any]) -> dict[str, Any]:
    """detector-series with start = onset and end = the episode end; checked to lie in that window."""
    onset, end = alert["onset"], alert["end"]
    body = _series(client, one, alert["record_id"], start=onset.isoformat(), end=end.isoformat())
    assert body["available"] is True
    assert body["downsampled"] is False
    assert body["points"]
    for p in body["points"]:
        assert onset <= _ts(p["ts"]) <= end, p["ts"]
    return body


def _full(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    full = [p for p in points if p["residual"] is not None and p["lower"] is not None and p["upper"] is not None]
    assert full
    return full


# --------------------------------------------------------------------------- #
# tests
# --------------------------------------------------------------------------- #


def test_real_pair_alert_evidence_equals_the_stored_evidence(site, client) -> None:
    one = site["pair"]
    alert = _alert(one, PAIR_KIND)
    stored = alert["evidence"]
    assert stored["verdict"] == "pair"

    body = _evidence(client, one, alert["record_id"])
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
    one = site["pair"]
    alert = _alert(one, PAIR_KIND)
    pair = _evidence(client, one, alert["record_id"])["pair"]
    full = _full(_episode_series(client, one, alert)["points"])

    residual = np.array([p["residual"] for p in full])
    lower = np.array([p["lower"] for p in full])
    upper = np.array([p["upper"] for p in full])
    centre = np.array([p["centre"] for p in full])
    beyond = (residual <= lower) | (residual >= upper)
    mean = float(residual.mean())
    share = float(beyond.mean())
    assert abs(mean - pair["residual_mean"]) <= TOL, (mean, pair["residual_mean"])
    assert abs(share - pair["share_beyond_k"]) <= TOL, (share, pair["share_beyond_k"])

    # Not blind (ADR-100 D2): some point is on or beyond the served band yet
    # strictly inside the band of twice its half-width, so a band served at
    # twice its width changes the share above.
    half = (upper - lower) / 2.0
    inside_double = (residual > centre - 2.0 * half) & (residual < centre + 2.0 * half)
    between = beyond & inside_double
    assert between.any(), (int(beyond.sum()), int(inside_double.sum()), len(full))


def test_real_pair_alert_series_band_is_the_evidence_band(site, client) -> None:
    one = site["pair"]
    alert = _alert(one, PAIR_KIND)
    pair = _evidence(client, one, alert["record_id"])["pair"]
    body = _episode_series(client, one, alert)
    full = _full(body["points"])

    assert _is_number(body["k"]) and body["k"] > 0
    assert body["k"] == pair["k"], (body["k"], pair["k"])
    lower = np.array([p["lower"] for p in full])
    upper = np.array([p["upper"] for p in full])
    centre = np.array([p["centre"] for p in full])
    assert not np.isnan(centre).any()

    centre_mean = float(centre.mean())
    scale = float(((upper - lower) / 2.0).mean()) / body["k"]
    assert abs(centre_mean - pair["clean_band_median"]) <= TOL, (centre_mean, pair["clean_band_median"])
    assert abs(scale - pair["clean_band_scale"]) <= TOL, (scale, pair["clean_band_scale"])
    asym = np.abs((upper - centre) - (centre - lower))
    assert float(asym.max()) <= SYMMETRY_TOL, float(asym.max())


def test_real_pair_alert_default_series_window_contains_the_episode(site, client) -> None:
    one = site["pair"]
    alert = _alert(one, PAIR_KIND)
    onset, end = alert["onset"], alert["end"]
    asked = _series(client, one, alert["record_id"], start=onset.isoformat(), end=end.isoformat())
    assert asked["points"]

    body = _series(client, one, alert["record_id"])
    assert body["available"] is True
    assert _ts(body["window_start"]) <= onset
    assert _ts(body["window_end"]) >= end
    inside = [p for p in body["points"] if onset <= _ts(p["ts"]) <= end]
    assert inside
    assert inside == asked["points"]
    # The default window is wider than the episode: it shows points around it too.
    assert len(body["points"]) > len(inside)


def test_real_stuck_tolerant_alert_gives_facts_and_no_difference_view(site, client) -> None:
    one = site["stuck"]
    alert = _alert(one, STUCK_KIND)
    assert alert["mode"] == "alert"
    assert alert["channels"] == [RH]
    stored = alert["evidence"]

    body = _evidence(client, one, alert["record_id"])
    assert body["available"] is True
    assert body["detector_id"] == STUCK_KIND
    assert body["has_difference_view"] is False
    assert body["pair"] is None

    expected = {
        key: value
        for key, value in stored.items()
        if key not in COMMON_KEYS and not isinstance(value, (dict, list))
    }
    facts = body["facts"]
    assert facts == expected, (facts, stored)
    for key in STUCK_FACT_KEYS:
        assert _is_number(facts.get(key)), (key, facts)
    assert "clean_spread_quantiles" not in facts
    for key in COMMON_KEYS:
        assert key not in facts
        assert _is_number(stored[key]), (key, stored)
        assert body[key] == stored[key], key

    series = _series(client, one, alert["record_id"])
    assert series["available"] is False
    assert series["reason"] == "no_difference_view"
    assert series["points"] == []


def test_reading_episode_of_the_same_upload_has_no_detector_evidence(site, client) -> None:
    one = site["pair"]
    assert READING_EPISODE_ID not in {a["record_id"] for a in one["alerts"]}
    # The same scope does hold linked alerts, so the routes do find site rows here.
    assert one["alerts"]

    body = _evidence(client, one, READING_EPISODE_ID)
    assert body["episode_id"] == READING_EPISODE_ID
    assert body["available"] is False
    assert body["reason"] == "no_site_detector_episode"
    assert body["pair"] is None

    series = _series(client, one, READING_EPISODE_ID)
    assert series["available"] is False
    assert series["reason"] == "no_site_detector_episode"
    assert series["points"] == []

"""pair_air_canopy with the site context: day/night spread and per-season calibration (CTX-2; ADR-048 D3, D4).

Every series is simulated here: 8 clean UTC weeks at a 5 minute cadence, air
temperature with a daily cycle, canopy = air + an hourly gap shape + white
noise whose standard deviation may differ per UTC hour.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.config import DEFAULT_SEASON_MAP, RESIDUAL_RULE_MAD_TO_SIGMA, RESIDUAL_RULE_SCALE_FLOOR_FRACTION
from src.models.site_detection import Bound, ChannelBinding, assert_json_value
from src.models.site_detection.contracts import SiteContext
from src.models.site_detection.pair_checks import (
    AirCanopyPairCheck,
    PsychrometricPairCheck,
    RedundantPairCheck,
)
from src.models.site_detection.residual_rule import hour_scale, regime_scale

STEP = pd.Timedelta(minutes=5)
SAMPLES_PER_WEEK = 7 * 24 * 12
N_CLEAN = 8
JAN_WEEK0 = pd.Timestamp("2026-01-05", tz="UTC")  # a Monday
JULY_WEEK0 = pd.Timestamp("2026-07-06", tz="UTC")  # a Monday; 8 weeks run to 2026-08-30
DECEMBER_WEEK = pd.Timestamp("2026-12-07", tz="UTC")  # a Monday
LOC = "compartment:1"
AIR, CANOPY, RH, HD = "ch_01", "ch_02", "ch_03", "ch_04"
DAY_WINDOW = {"start_hour": 6, "end_hour": 22}
OTHER_DAY_WINDOW = {"start_hour": 7, "end_hour": 21}
SETPOINTS_ONLY = {"temperature": {"day": {"lo": 18.0, "hi": 26.0}}}
DAY_HOURS = set(range(6, 22))


def _b(key, quantity, *, unit=""):
    return ChannelBinding(channel_key=key, role="indoor_sensor", quantity=quantity, unit=unit, location=LOC, status="measured")


SITE = [
    _b(AIR, "air_temperature", unit="degC"),
    _b(CANOPY, "canopy_temperature", unit="degC"),
    _b(RH, "relative_humidity", unit="%"),
    _b(HD, "humidity_deficit", unit="g/m3"),
]


def _noise_sd(hours_int, sd_by_hour):
    return np.array([sd_by_hour.get(int(h), 0.3) for h in hours_int])


def _week(start, seed, *, sd_by_hour=None, gap_amplitude=0.3):
    """One simulated week from ``start``: canopy = air + hourly gap shape + white noise.

    ``sd_by_hour`` maps a UTC hour to its gap noise standard deviation (0.3 for
    every hour not in it).
    """
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=SAMPLES_PER_WEEK, freq=STEP)
    hour = idx.hour.to_numpy() + idx.minute.to_numpy() / 60.0
    air = 22.0 + 4.0 * np.sin(2 * np.pi * (hour - 9.0) / 24.0) + rng.normal(0.0, 0.1, idx.size)
    gap = 0.5 + gap_amplitude * np.sin(2 * np.pi * (hour - 7.0) / 24.0)
    sd = _noise_sd(idx.hour.to_numpy(), sd_by_hour or {})
    canopy = air + gap + rng.normal(0.0, 1.0, idx.size) * sd
    rh = np.full(idx.size, 70.0)
    hd = np.full(idx.size, 5.0)
    return pd.DataFrame({AIR: air, CANOPY: canopy, RH: rh, HD: hd}, index=idx)


def _clean(week0=JAN_WEEK0, **kw):
    return {week0 + pd.Timedelta(days=7 * w): _week(week0 + pd.Timedelta(days=7 * w), 500 + w, **kw) for w in range(N_CLEAN)}


def _held_out(week0=JAN_WEEK0, **kw):
    start = week0 + pd.Timedelta(days=7 * (N_CLEAN + 2))
    return _week(start, 900, **kw)


def _residuals(frames):
    return {w: f[CANOPY] - f[AIR] for w, f in frames.items()}


def _bound():
    plan = AirCanopyPairCheck().plan(SITE)
    assert len(plan) == 1 and isinstance(plan[0], Bound), plan
    return plan[0]


def _with_offset(frame, day, start_hour, hours, offset):
    out = frame.copy()
    start = frame.index[0] + pd.Timedelta(days=day, hours=start_hour)
    end = start + pd.Timedelta(hours=hours) - STEP
    mask = (out.index >= start) & (out.index <= end)
    out.loc[mask, CANOPY] = out.loc[mask, CANOPY] + offset
    return out, start, end


def _overlapping(episodes, start, end, last_ts):
    out = []
    for e in episodes:
        e_end = last_ts if e.end is None else e.end
        if e.onset <= end and e_end >= start:
            out.append(e)
    return out


def _scales(params):
    return [params["hour_scale"]["scale"][str(h)] for h in range(24)]


def _centres(params):
    return [params["hour_scale"]["centre"][str(h)] for h in range(24)]


# --- no context: today's params and episodes -----------------------------------------------


def test_no_context_params_equal_todays_hourly_band():
    det = AirCanopyPairCheck()
    bound = _bound()
    frames = _clean()
    base = det.calibrate(bound, frames)
    assert base["usable"] is True, base
    assert set(base) == {"usable", "weeks", "residual_robust_std", "window_minutes", "k", "share", "hour_scale", "clean_budget"}
    expected = hour_scale(_residuals(frames))
    assert _centres(base) == [float(expected.at[h, "centre"]) for h in range(24)]
    assert _scales(base) == [float(expected.at[h, "scale"]) for h in range(24)]

    variants = [
        det.calibrate(bound, frames, context=None),
        det.calibrate(bound, frames, context=SiteContext()),
        det.calibrate(bound, frames, context=SiteContext(setpoints=SETPOINTS_ONLY)),
    ]
    for params in variants:
        assert params == base

    faulty, _, _ = _with_offset(_held_out(), day=3, start_hour=8, hours=12, offset=2.0)
    episodes = det.detect(bound, faulty, base)
    assert episodes, "the faulty held-out week must reach the detection path"
    for params in variants:
        assert det.detect(bound, faulty, params) == episodes
    for ep in episodes:
        assert not {"regime", "season", "calibration"} & set(ep.evidence)
        assert ep.shadow_only is False


# --- day window: hourly centre, one spread per regime ---------------------------------------


def test_day_window_gives_one_scale_per_regime_and_keeps_hourly_centres():
    det = AirCanopyPairCheck()
    bound = _bound()
    frames = _clean(sd_by_hour={h: 0.15 for h in range(24) if h not in DAY_HOURS})
    plain = det.calibrate(bound, frames)
    params = det.calibrate(bound, frames, context=SiteContext(day_window=DAY_WINDOW))
    assert params["usable"] is True, params
    scales = _scales(params)
    assert len(set(scales)) == 2
    assert len({scales[h] for h in range(6, 22)}) == 1
    assert len({scales[h] for h in range(24) if h not in DAY_HOURS}) == 1
    assert scales[6] != scales[0]
    assert _centres(params) == _centres(plain)
    assert params["regime"]["day_window"] == DAY_WINDOW
    assert params["regime"]["day"]["scale"] == scales[6]
    assert params["regime"]["night"]["scale"] == scales[0]


def test_regime_scale_is_the_pooled_spread_around_the_hourly_centre():
    idx = pd.date_range(JAN_WEEK0, periods=4 * SAMPLES_PER_WEEK, freq=STEP)
    rng = np.random.default_rng(7)
    hours = idx.hour.to_numpy()
    centre_by_hour = np.linspace(-1.0, 2.0, 24)
    sd_by_hour = np.linspace(0.05, 0.6, 24)
    values = centre_by_hour[hours] + rng.normal(0.0, 1.0, idx.size) * sd_by_hour[hours]
    series = pd.Series(values, index=idx)
    by_week = {w: series.iloc[w * SAMPLES_PER_WEEK : (w + 1) * SAMPLES_PER_WEEK] for w in range(4)}

    scale = regime_scale(by_week, DAY_WINDOW)
    hourly = hour_scale(by_week)
    assert list(scale.index) == list(hourly.index)
    assert list(scale.columns) == list(hourly.columns)
    assert np.array_equal(scale["centre"].to_numpy(), hourly["centre"].to_numpy())

    centres = hourly["centre"].to_numpy()
    night = np.array([h not in DAY_HOURS for h in hours])
    centred = values[night] - centres[hours[night]]
    expected_night = RESIDUAL_RULE_MAD_TO_SIGMA * np.median(np.abs(centred - np.median(centred)))
    for h in range(24):
        if h not in DAY_HOURS:
            assert abs(scale.at[h, "scale"] - expected_night) <= 1e-9

    # A regime of constant residuals gets the floor, not 0.
    const = values.copy()
    const[night] = 1.0
    cseries = pd.Series(const, index=idx)
    cweeks = {w: cseries.iloc[w * SAMPLES_PER_WEEK : (w + 1) * SAMPLES_PER_WEEK] for w in range(4)}
    cscale = regime_scale(cweeks, DAY_WINDOW)
    pooled_scale = RESIDUAL_RULE_MAD_TO_SIGMA * np.median(np.abs(const - np.median(const)))
    floor = max(RESIDUAL_RULE_SCALE_FLOOR_FRACTION * pooled_scale, np.finfo("float64").eps)
    assert floor > 0.0
    for h in range(24):
        if h not in DAY_HOURS:
            assert abs(cscale.at[h, "scale"] - floor) <= 1e-12


def test_quiet_night_hour_no_longer_alerts_on_a_small_offset():
    det = AirCanopyPairCheck()
    bound = _bound()
    sd = {3: 0.01}
    frames = _clean(sd_by_hour=sd)
    plain = det.calibrate(bound, frames)
    windowed = det.calibrate(bound, frames, context=SiteContext(day_window=DAY_WINDOW))
    assert plain["usable"] is True and windowed["usable"] is True

    held = _held_out(sd_by_hour=sd).copy()
    hour3 = held.index.hour == 3
    held.loc[hour3, CANOPY] = held.loc[hour3, CANOPY] + 0.2
    last_ts = held.index[-1]
    hour3_ts = held.index[hour3]

    def covers_hour3(episodes):
        for e in episodes:
            e_end = last_ts if e.end is None else e.end
            if ((hour3_ts >= e.onset) & (hour3_ts <= e_end)).any():
                return True
        return False

    # First: the input reaches the path with today's hourly band.
    assert covers_hour3(det.detect(bound, held, plain))
    # Then: the night spread of the day-window band does not alert on it.
    assert not covers_hour3(det.detect(bound, held, windowed))


def test_real_offset_is_still_flagged_with_a_day_window():
    det = AirCanopyPairCheck()
    bound = _bound()
    frames = _clean()
    plain = det.calibrate(bound, frames)
    windowed = det.calibrate(bound, frames, context=SiteContext(day_window=DAY_WINDOW))
    faulty, start, end = _with_offset(_held_out(), day=3, start_hour=8, hours=12, offset=2.0)
    last_ts = faulty.index[-1]
    assert _overlapping(det.detect(bound, faulty, plain), start, end, last_ts)
    hits = _overlapping(det.detect(bound, faulty, windowed), start, end, last_ts)
    assert hits
    assert all(e.evidence["regime"] == "day" for e in hits)


# --- season map ---------------------------------------------------------------------------


def test_season_map_gives_seasonal_params_and_shadow_only_outside_calibrated_seasons():
    det = AirCanopyPairCheck()
    bound = _bound()
    frames = _clean(week0=JULY_WEEK0)
    params = det.calibrate(bound, frames, context=SiteContext(season_map=DEFAULT_SEASON_MAP))
    seasons = params["seasonal"]["seasons"]
    assert seasons["summer"]["usable"] is True
    assert seasons["winter"]["usable"] is False

    july = _week(JULY_WEEK0 + pd.Timedelta(days=7 * N_CLEAN), 901)
    july_faulty, js, je = _with_offset(july, day=3, start_hour=8, hours=12, offset=2.0)
    hits = _overlapping(det.detect(bound, july_faulty, params), js, je, july_faulty.index[-1])
    assert hits
    for e in hits:
        assert e.shadow_only is False
        assert e.evidence["season"] == "summer"
        assert e.evidence["calibration"] == "season"

    december = _week(DECEMBER_WEEK, 902)
    dec_faulty, ds, de = _with_offset(december, day=3, start_hour=8, hours=12, offset=2.0)
    hits = _overlapping(det.detect(bound, dec_faulty, params), ds, de, dec_faulty.index[-1])
    assert hits
    for e in hits:
        assert e.shadow_only is True
        assert e.evidence["season"] == "winter"
        assert e.evidence["calibration"] == "pooled"


# --- protocol -----------------------------------------------------------------------------


def test_only_air_canopy_accepts_context():
    assert AirCanopyPairCheck.accepts_site_context is True
    assert getattr(PsychrometricPairCheck, "accepts_site_context", None) is not True
    assert getattr(RedundantPairCheck, "accepts_site_context", None) is not True
    assert getattr(PsychrometricPairCheck(), "accepts_site_context", None) is not True
    assert getattr(RedundantPairCheck(), "accepts_site_context", None) is not True
    psy = PsychrometricPairCheck()
    plan = psy.plan(SITE)
    assert len(plan) == 1 and isinstance(plan[0], Bound)
    params = psy.calibrate(plan[0], _clean())
    assert "usable" in params


def test_signature_follows_day_window_and_season_map():
    det = AirCanopyPairCheck()
    bound = _bound()
    assert det.context_signature(bound, None) is None
    assert det.context_signature(bound, SiteContext()) is None
    assert det.context_signature(bound, SiteContext(setpoints=SETPOINTS_ONLY)) is None

    ctx = SiteContext(day_window=DAY_WINDOW)
    sig = det.context_signature(bound, ctx)
    assert isinstance(sig, str) and sig
    assert det.context_signature(bound, SiteContext(day_window=OTHER_DAY_WINDOW)) != sig
    with_season = det.context_signature(bound, SiteContext(day_window=DAY_WINDOW, season_map=DEFAULT_SEASON_MAP))
    assert with_season not in (None, sig)
    assert det.context_signature(bound, SiteContext(season_map=DEFAULT_SEASON_MAP)) is not None

    frames = _clean()
    params = det.calibrate(bound, frames, context=ctx)
    assert params["site_context_signature"] == det.context_signature(bound, ctx)
    assert "site_context_signature" not in det.calibrate(bound, frames, context=SiteContext())


def test_context_params_and_evidence_are_json_values():
    det = AirCanopyPairCheck()
    bound = _bound()
    ctx = SiteContext(day_window=DAY_WINDOW, season_map=DEFAULT_SEASON_MAP)
    params = det.calibrate(bound, _clean(week0=JULY_WEEK0), context=ctx)
    assert_json_value(params)
    assert "regime" in params and "seasonal" in params
    assert "regime" in params["seasonal"]["seasons"]["summer"]

    july = _week(JULY_WEEK0 + pd.Timedelta(days=7 * N_CLEAN), 901)
    december = _week(DECEMBER_WEEK, 902)
    seen = 0
    for frame in (july, december):
        faulty, _, _ = _with_offset(frame, day=3, start_hour=8, hours=12, offset=2.0)
        for ep in det.detect(bound, faulty, params):
            assert_json_value(ep.evidence)
            assert ep.evidence["regime"] in ("day", "night")
            seen += 1
    assert seen >= 2


# --- CTX-6: UTC hours of the regime centres; per-season calibration declared (ADR-048 section 9) ----


def test_regime_centre_uses_utc_hours_for_a_non_utc_index():
    det = AirCanopyPairCheck()
    bound = _bound()
    utc_frames = _clean()
    tokyo_frames = {w: f.set_axis(f.index.tz_convert("Asia/Tokyo")) for w, f in utc_frames.items()}
    for w in utc_frames:
        assert str(tokyo_frames[w].index.tz) == "Asia/Tokyo"
        assert (tokyo_frames[w].index == utc_frames[w].index).all()  # the same instants
    ctx = SiteContext(day_window=DAY_WINDOW)
    utc_params = det.calibrate(bound, utc_frames, context=ctx)
    tokyo_params = det.calibrate(bound, tokyo_frames, context=ctx)
    assert utc_params["usable"] is True, utc_params
    day_centre = utc_params["regime"]["day"]["centre"]
    night_centre = utc_params["regime"]["night"]["centre"]
    assert abs(day_centre - night_centre) > 0.1, (day_centre, night_centre)
    # Expected centres built here from the UTC hours of the clean residuals, independent of the code.
    pooled = pd.concat(_residuals(utc_frames).values())
    utc_day = np.isin(pooled.index.tz_convert("UTC").hour.to_numpy(), sorted(DAY_HOURS))
    values = pooled.to_numpy()
    assert abs(day_centre - float(np.median(values[utc_day]))) <= 1e-12, day_centre
    assert abs(night_centre - float(np.median(values[~utc_day]))) <= 1e-12, night_centre
    assert tokyo_params["regime"]["day"]["centre"] == day_centre
    assert tokyo_params["regime"]["night"]["centre"] == night_centre
    assert tokyo_params == utc_params


def test_only_air_canopy_calibrates_per_season():
    from src.models.site_detection.stuck_tolerant import StuckTolerantDetector

    assert AirCanopyPairCheck.calibrates_per_season is True
    assert AirCanopyPairCheck().calibrates_per_season is True
    for cls in (PsychrometricPairCheck, RedundantPairCheck, StuckTolerantDetector):
        assert getattr(cls, "calibrates_per_season", None) is not True, cls
        assert getattr(cls(), "calibrates_per_season", None) is not True, cls

"""Pydantic v2 response models for GET /api/anomalies/episodes."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class AnomalyEpisodeSample(BaseModel):
    """One raw flagged row inside an episode's sample list."""

    timestamp: str
    anomaly_score: Optional[float] = None
    affected_sensors: list[str]
    reasoning: Optional[str] = None
    values: dict[str, float]
    detected_severity: Optional[str] = None


class AnomalyEpisodeSummary(BaseModel):
    """One contiguous anomaly event, merged from 5-minute flagged rows."""

    episode_id: str
    channel: str
    detector: str
    # Query-side-only, and meaningless for a stuck fault: a freeze has no
    # direction (it is a frozen value, not a drop or a spike), so this is
    # always None on a stuck-fault episode. Deliberately not reconciled
    # with the upload path (src/models/episode_grouper.py), which has no
    # direction concept at all — see anomaly_episode_service.py module doc.
    direction: Optional[Literal["drop", "spike"]] = None
    start_ts: str
    end_ts: str
    # Unknown (None), never a fabricated number, when a stuck fault has no
    # matching `anomaly_episodes` row to source it from (pre-migration-026
    # upload, or a no-DB-write preview) — see
    # anomaly_episode_service._augment_stuck_fault_episode. Every other
    # detector always has a float here (0.0 for a genuinely single-row
    # episode), since it is derived straight from the flagged rows' span.
    duration_seconds: Optional[float] = None
    # Alert count for a stuck-fault episode (always 1 — one alert fires at
    # onset, see WallclockStuckDetector._check_gate), NOT the flagged-row
    # count: the query-time grouper only ever flags that one row per
    # freeze. For every other detector this is the flagged-row count, as
    # before. Two different meanings under one field name — see
    # anomaly_episode_service._augment_stuck_fault_episode.
    sample_count: int
    peak_score: float
    peak_ts: str
    # "urgent"/"critical"/"warning" when a row in the episode carries a real
    # detected_severity; "unclassified" when none does (LSTM-only hits never
    # get one, and neither does the LSTM score-backfill/live-ingestion write
    # paths) — never "normal": no detector persists that value (see
    # episode_grouper._severity_rank). For a stuck-fault episode with a
    # matching `anomaly_episodes` row, this is that row's `severity` instead
    # of the row-derived value (same source value in practice, since the
    # table is written from the same alert).
    severity: str
    first_value: Optional[float] = None
    last_value: Optional[float] = None
    peak_value: Optional[float] = None
    # Band-relative: is this getting worse?  Only meaningful when `direction`
    # says which side of the band was breached, so "flat" whenever it is null.
    trend: Literal["worsening", "easing", "flat"]
    # Factual: which way the value moved.  Available for every channel,
    # including SCADA columns with no configured band.
    movement: Literal["rising", "falling", "steady"] = "steady"
    slope_per_hour: Optional[float] = None
    affected_sensors: list[str]
    headline: str
    is_truncated_start: bool
    is_truncated_end: bool
    samples: list[AnomalyEpisodeSample]
    # Stuck-fault-only, sourced from the `anomaly_episodes` table
    # (migration 026): finite samples the detector counted as frozen over
    # [onset_ts, end_ts]. None for every non-stuck-fault episode, and also
    # None for a stuck fault with no matching table row (see
    # duration_seconds above for why that case stays unknown rather than 0).
    frozen_sample_count: Optional[int] = None
    # Stuck-fault-only, sourced the same way: expected readings at the
    # channel's pinned cadence across the freeze — NOT a row tally (see
    # AnomalyEpisodeRecord.raw_slot_count's docstring in src/db/models.py).
    # None under the same two conditions as frozen_sample_count.
    raw_slot_count: Optional[int] = None
    # Always False for a stuck-fault episode itself (it IS the faulted
    # channel). Computed in anomaly_episode_service.py from every released
    # stuck-fault `anomaly_episodes` row in range, on ANY channel — unlike
    # `raw_slot_count`/`frozen_sample_count` above, this does not require a
    # matching record for THIS episode's own channel, so it is never None.
    is_recovery: bool = Field(
        default=False,
        description=(
            "True when this episode is on a channel other than a "
            "stuck-fault channel and starts no earlier than "
            "EPISODE_GAP_SECONDS before, and within "
            "RECOVERY_KNOCKON_WINDOW_HOURS after, that fault's release. "
            "Informational only; does not suppress or rescore."
        ),
    )

    # Drift-watch-only (ADR-013 §4), populated when detector == "drift_watch"
    # and None for every other detector. Sourced from the persisted
    # `anomaly_episodes` row plus the `drift_watch_episodes` /
    # `drift_watch_inputs` rows sharing its natural key.
    drift_offset: Optional[float] = Field(
        default=None,
        description=(
            "ADR-013 §5 robust offset in the channel's native units, SIGNED: "
            "the alert row's trigger_value, i.e. the median of (residual - mu) "
            "over the episode. Negative for a '-' episode (channel reads low "
            "against its reference), positive for '+'."
        ),
    )
    drift_input_id: Optional[str] = None
    drift_first_detected_ts: Optional[str] = Field(
        default=None,
        description="ISO-8601 UTC first_detected_ts: the ADR-013 §4 natural-key time.",
    )
    drift_input_kind: Optional[Literal["paired_probes", "virtual_sensor", "physics"]] = None
    drift_message: Optional[str] = Field(
        default=None,
        description="ADR-013 §4 operator wording (build_drift_alert_message).",
    )

    # ADR-018 §7.2. Persisted `anomaly_episodes.id` this episode joins to
    # (same tenant/greenhouse, channel match, overlapping span, earliest onset
    # wins) and its explanation, if any. All None without a matching record.
    # The list is cached: the detail endpoint is the fresh source.
    record_id: Optional[str] = None
    explanation_status: Optional[Literal["pending", "explained", "unknown", "failed"]] = None
    likely_cause_label: Optional[str] = None
    explanation_confidence: Optional[Literal["low", "medium", "high"]] = None
    # ADR-077 D2: the verdict of the linked anomaly_episodes row (record_id),
    # from episode_verdicts in the same join; None when there is none (no
    # linked row, or a row without a verdict).
    verdict: Optional[Literal["confirmed_anomaly", "false_positive", "unclear"]] = None


class EpisodeSpan(BaseModel):
    """One episode of the merged list as a compact span (ADR-077 D1).

    The same episodes as ``AnomalyEpisodeSummary`` on ``/episodes``, without
    samples or detail; ``verdict`` as in ADR-077 D2.
    """

    episode_id: str
    record_id: Optional[str] = None
    channel: str
    detector: str
    start_ts: str
    end_ts: str
    verdict: Optional[Literal["confirmed_anomaly", "false_positive", "unclear"]] = None


class AnomalyEpisodeSpansResponse(BaseModel):
    """Response body for GET /api/anomalies/episodes/spans (ADR-077 D1).

    ``spans`` sorted by ``start_ts`` then ``episode_id``; ``truncated`` is True
    when any source (reading, drift-watch, site-detector episodes) had more
    than ``EPISODE_SPAN_MAX`` episodes and was cut.
    """

    spans: list[EpisodeSpan]
    span_count: int
    truncated: bool
    threshold: float


class DriftInfoItem(BaseModel):
    """Informational drift episode for inputs whose alerts are off (ADR-013).

    Appears on the Anomaly Detection page as an informational card, visually
    distinct from alert cards.  Never counts toward ``anomaly_count`` or
    ``episode_count``.  Covers inputs in ``armed`` status whose ADR-013 gate
    has not promoted them to ``enabled`` (armed-but-gated), and inputs in
    ``shadow`` status (calibration constraints not met).

    Exclusions (same as the Drift Watch page):
    - Episodes suppressed by a stuck fault (``suppressed_by`` is not null).
    - In-sample episodes (``first_detected_ts`` <= ``calibration_window_end``).
    """

    kind: Literal["drift_info"] = "drift_info"

    input_id: str
    """Stable identifier for the drift-watch input (e.g. ``"hd_physics"``)."""

    input_name: str
    """Human-readable label derived from kind and target_channel,
    e.g. ``"Temperature (paired probes)"``."""

    target_channel: str
    """Sensor channel being monitored for drift."""

    direction: str
    """Direction of the drift: ``"+"`` (upward) or ``"-"`` (downward)."""

    first_detected_ts: str
    """ISO-8601 UTC timestamp when the CUSUM threshold was first breached."""

    last_confirmed_ts: str
    """ISO-8601 UTC timestamp of the most recent CUSUM alarm within this episode."""

    ongoing: bool
    """True when ``last_confirmed_ts`` is within ``DRIFT_WATCH_QUIET_HOURS`` of
    the input's ``updated_at``, i.e. the drift was confirmed in the most recent
    upload batch."""

    offset_robust: Optional[float] = None
    """ADR-013 §5 estimated drift offset, signed, in native sensor units.
    Negative for a ``-`` episode, positive for ``+``.  None when not yet
    computed (old rows)."""

    input_status: str
    """Calibration status of the input at query time: ``"armed"`` or ``"shadow"``."""

    alert_state: str
    """ADR-013 alert state: ``"off"``, ``"eligible"`` or ``"suspended"`` (never
    ``"enabled"`` — enabled inputs appear as alert cards instead)."""

    alert_state_reason: Optional[str] = None
    """Human-readable explanation of why alerts are off for this input,
    e.g. ``"6 out-of-sample episodes in 13 weeks; alerts need ≤ 3"``.
    Always set by the server since 2026-11-30: the stored reason, or one
    derived from the ADR-013 gate (``describe_alert_state``). Optional only
    so older responses still validate."""

    label: Optional[str] = None
    """Operator label: ``"confirmed_drift"`` or ``"false_alarm"``; None when
    no label has been set."""

    drift_watch_link: str
    """Relative URL that opens this episode on the Drift Watch page, e.g.
    ``"/drift-watch?tenant=t1&gh=default&input_id=hd_physics"
    "&episode=2026-06-01T12%3A00%3A00%2B00%3A00&direction=-"``
    (``build_drift_watch_link``)."""


class AnomalyEpisodesResponse(BaseModel):
    """Response body for GET /api/anomalies/episodes."""

    episodes: list[AnomalyEpisodeSummary]
    episode_count: int
    anomaly_count: int
    threshold: float
    score_scale_version: int
    # Informational drift items for inputs whose alerts are off (ADR-013).
    # Never counted in anomaly_count or episode_count.  Empty when no such
    # inputs have episodes in the requested window.
    drift_info_items: list[DriftInfoItem] = Field(
        default_factory=list,
        description=(
            "Informational drift episodes for inputs where alert_state != 'enabled'. "
            "Not counted in anomaly_count or episode_count."
        ),
    )


class RepeatCountSummary(BaseModel):
    """Counts of other episodes in the repeat window (ADR-085 §3.1)."""

    count: int = Field(
        description="Other episodes (distinct onset times) with onset in the window."
    )
    earlier_count: int = Field(
        description="Of those, the ones with onset before this episode's onset."
    )
    first_onset: Optional[str] = Field(
        default=None,
        description="ISO-8601 UTC earliest counted onset; null when count is 0.",
    )
    last_onset: Optional[str] = Field(
        default=None,
        description="ISO-8601 UTC latest counted onset; null when count is 0.",
    )


class EpisodeRepeatsResponse(BaseModel):
    """Response body for GET /api/anomalies/episodes/{episode_id}/repeats.

    The repeat facts of one persisted episode (ADR-085 §3.1). The list
    endpoint GET /api/anomalies/episodes does not carry these fields: its
    statement count is pinned (ADR-021).
    """

    episode_id: str = Field(
        description="The persisted anomaly_episodes.id the facts are for."
    )
    detector_id: str = Field(description="The episode's detector.")
    channel: str = Field(description="The episode's sensor channel.")
    window_days: int = Field(
        description="Half-width of the window in days, either side of the onset."
    )
    window_start: str = Field(
        description="ISO-8601 UTC start of the window (onset minus window_days)."
    )
    window_end: str = Field(
        description="ISO-8601 UTC end of the window (onset plus window_days)."
    )
    source: Literal["site_detector_episodes", "anomaly_episodes"] = Field(
        description="Table the other episodes are counted in (ADR-085 §3.2)."
    )
    includes_shadow: bool = Field(
        description="True when shadow-mode episodes are counted (site source)."
    )
    same_detector: RepeatCountSummary = Field(
        description="Other episodes of this detector on this channel in the window."
    )
    same_level: Optional[RepeatCountSummary] = Field(
        default=None,
        description="Of those, the ones at this episode's level; null when not comparable.",
    )
    level_rule: Optional[str] = Field(
        default=None,
        description="The sameness rule used when same_level is set, else null.",
    )
    no_level_reason: Optional[
        Literal[
            "detector_gives_no_level",
            "level_missing",
            "width_missing",
            "too_many_episodes",
        ]
    ] = Field(
        default=None,
        description="Why same_level is null; null when same_level is set.",
    )
    others_without_level: Optional[int] = Field(
        default=None,
        description="Counted onsets with no row at this level and at least one row without a finite level; null when same_level is null.",
    )

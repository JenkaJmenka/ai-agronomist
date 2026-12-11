"""Live anomaly scoring — one ``LiveScorer`` per (tenant_id, greenhouse_id).

Maintains a sliding window of sensor readings, normalises with the same
min-max scheme the batch inference path uses, runs the tenant's active
LSTM-VAE detector, and publishes anomaly / enrichment events to the hub.

Two modes, chosen by ``profile.legacy_rules_behind_lstm`` (ADR-014 B4):
True (the legacy mode, no shipped profile uses it) flags a tick when the LSTM
score crosses the threshold and runs the rule detectors in enrichment after an
episode starts; False (every shipped profile, ``STREAM_PROFILE`` included)
runs the rule pipeline on every tick, drives the episode from its verdict, and
publishes the LSTM score as a field only (reading ``anomaly_score``, event
``score``).

Detector resolution and enrichment are delegated to :class:`DetectorResolver`
(:mod:`src.live.detector_resolver`) and :class:`EnrichmentRunner`
(:mod:`src.live.enrichment`) — the DI seam that lets both be unit-tested
without a real database or checkpoint file.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Deque, Dict, List, Optional, Set

import numpy as np

from src.config import (
    LIVE_ANOMALY_REEMIT_SECONDS,
    LIVE_ANOMALY_THRESHOLD,
    LIVE_FORWARD_FILL_MAX_TICKS,
    LSTM_DISABLED_REASON,
    MOCK_SCADA_INTERVAL_SECONDS,
    RULE_EPISODE_QUIET_TICKS,
    SEQ_LEN,
)
from src.live.attribution import (
    CHANNEL_ORDER,
    compute_channel_attribution,
    forward_pass_sync,
)
from src.live.detector_resolver import DETECTOR_STATE_DISABLED, DetectorResolver
from src.live.enrichment import EnrichmentRunner, RuleDecision
from src.live.episode_store import LiveEpisodeSink
from src.live.events import LiveAnomalyEvent, LiveReadingEvent
from src.live.hub import LiveHub
from src.models.data_utils import normalize_data
from src.models.noise_detector import NoiseDetector
from src.models.scoring import STREAM_PROFILE, ScoringProfile
from src.models.scoring.lstm import checkpoint_ranges_of, lstm_input_ranges
from src.models.scoring.lstm import lstm_flag

logger = logging.getLogger(__name__)

# Recent physical windows the scorer did not flag, kept so enrichment can
# calibrate the noise detector. No existing config constant counts clean
# windows: ``SEQ_LEN`` is the window length and ``LIVE_REPLAY_BUFFER_SIZE``
# is Redis stream entries. The cap stays in this module; moving it to
# ``src/config.py`` does not change which windows are admitted.
# Stored windows are one full slide apart (every ``SEQ_LEN`` scored steps)
# so a noise fault under the LSTM threshold cannot fill the ring with
# overlapping copies. A fixed-baseline noise hit on temperature, humidity,
# or CO2 is refused. Light is ignored. The anomalous window is never appended.
CLEAN_WINDOW_HISTORY: int = 32
# Maximum time (seconds) a new anomaly episode waits for the ring-seed task
# to finish before snapshotting the clean-window ring for enrichment.  Set
# to cover a typical DB round-trip plus seeding computation while keeping
# the first-episode delay imperceptible relative to LIVE_ANOMALY_REEMIT_SECONDS.
_SEED_WAIT_TIMEOUT_SECONDS: float = 5.0
_CLIMATE_NOISE_CHANNELS: tuple[str, ...] = ("temperature", "humidity", "co2")


def _fixed_baseline_noise_hit(window_array: np.ndarray) -> bool:
    """True when the cold-start noise detector flags a climate channel.

    The detector is local: no custom ``baseline_variance``, default ratio.
    Light is not a precision fault and is not checked.
    """
    if window_array.ndim != 2:
        return False
    detector = NoiseDetector()
    width = window_array.shape[1]
    for name in _CLIMATE_NOISE_CHANNELS:
        index = CHANNEL_ORDER.index(name)
        if index >= width:
            continue
        series = np.asarray(window_array[:, index], dtype=float)
        if detector.detect(series, name):
            return True
    return False


class LiveScorer:
    """Real-time anomaly scorer for one (tenant_id, greenhouse_id) scope.

    Public API (the runtime wires by this contract):
        ``__init__(tenant_id, greenhouse_id, hub, threshold)``
        ``async score(event) -> LiveReadingEvent``
        ``async close() -> None``

    ``resolver``/``enrichment`` are optional DI seams for tests — production
    callers get real ``DetectorResolver``/``EnrichmentRunner`` instances
    built automatically.
    """

    def __init__(
        self,
        tenant_id: str,
        greenhouse_id: str,
        hub: LiveHub,
        threshold: float = LIVE_ANOMALY_THRESHOLD,
        emit_interval: float = MOCK_SCADA_INTERVAL_SECONDS,
        resolver: Optional[DetectorResolver] = None,
        enrichment: Optional[EnrichmentRunner] = None,
        profile: ScoringProfile = STREAM_PROFILE,
        episodes: Optional[LiveEpisodeSink] = None,
    ) -> None:
        self._profile = profile
        # ADR-014 B4: with ``legacy_rules_behind_lstm`` False the rules run on
        # every tick and the LSTM gives a score only; True keeps the LSTM
        # gate (rules run in enrichment, after an LSTM episode starts).
        self._rules_every_tick = not profile.legacy_rules_behind_lstm
        # ADR-016 §1.1: False runs the rules on the channels the site measures
        # (no wait for four channels or a model). True is the legacy warm-up.
        self._measured_only = (
            self._rules_every_tick and not profile.legacy_live_require_all_channels
        )
        # Why the last scored tick had no LSTM score ("no_model",
        # "missing_channels:co2,light"), or None when the LSTM scored it.
        self._lstm_skip_reason: Optional[str] = None
        self._tenant_id = tenant_id
        self._greenhouse_id = greenhouse_id
        self._hub = hub
        self._threshold = threshold
        self._emit_interval = emit_interval

        self._resolver = resolver or DetectorResolver(tenant_id)
        self._enrichment = enrichment or EnrichmentRunner(
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            hub=hub,
            resolver=self._resolver,
        )
        self._db_lock = asyncio.Lock()
        if episodes is None:
            @contextlib.asynccontextmanager
            async def _episode_write_guard() -> AsyncIterator[None]:
                # SQLite has one writer per file: a sink upsert that overlaps a
                # tick's session or the explain run makes that run fail with
                # "database is locked", which it swallows (ADR-022). Hold the
                # tick lock, and only while no explain run is in flight.
                deadline = time.monotonic() + 10.0  # then write anyway
                while True:
                    await self._db_lock.acquire()
                    tasks = getattr(self._enrichment, "tasks", None)
                    busy = isinstance(tasks, (set, list, tuple)) and bool(tasks)
                    if not busy or time.monotonic() >= deadline:
                        break
                    self._db_lock.release()
                    await asyncio.sleep(0.01)
                try:
                    yield
                finally:
                    self._db_lock.release()

            episodes = LiveEpisodeSink(
                tenant_id=tenant_id, greenhouse_id=greenhouse_id,
                write_guard=_episode_write_guard,
            )
        self._episodes = episodes

        # Sliding window of raw [temp, humidity, co2, light] vectors.
        self._window: Deque[List[float]] = deque(maxlen=SEQ_LEN)
        self._window_timestamps: Deque[datetime] = deque(maxlen=SEQ_LEN)
        # Physical windows with score < threshold. Not the window in flight.
        self._clean_windows: Deque[np.ndarray] = deque(maxlen=CLEAN_WINDOW_HISTORY)
        # Non-anomalous scored windows since construction. Admission keeps
        # one window per full slide so consecutive stores do not overlap.
        self._clean_scored_count: int = 0

        # Forward-fill: last known value per channel.
        self._last_known: Dict[str, float] = {}
        self._channels_seen: Set[str] = set()
        # Per-channel monotonic timestamp of last update (for staleness cutoff).
        self._channel_last_update: Dict[str, float] = {}

        # Anomaly episode state.
        self._in_episode: bool = False
        self._episode_id: str = ""
        self._last_anomaly_emit: float = 0.0
        # Rules-every-tick mode: ticks since the last rule verdict, and
        # whether the first-evaluation seed wait already ran (or timed out).
        self._quiet_ticks: int = 0
        self._seed_wait_done: bool = False

        # Set by notify_seed_done() (called from src.live.ring_seed.seed_scorer,
        # success or failure). A new anomaly episode awaits this with a bounded
        # timeout before snapshotting the clean-window ring for enrichment.
        # Starts set so scorers with no seeding task pending never wait.
        self._seed_ready: asyncio.Event = asyncio.Event()
        self._seed_ready.set()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def detector_state(self) -> str:
        """The scope's detector state, surfaced on ``/api/live/status``.

        Delegates to the resolver so there is one source of truth; see
        ``src/live/detector_resolver.py`` for the vocabulary.
        """
        return self._resolver.state

    @property
    def lstm_skip_reason(self) -> Optional[str]:
        """Why the latest full window got no LSTM score; ``None`` when it did.

        Only set in measured-channels mode (``legacy_live_require_all_channels``
        False): ``"no_model"`` or ``"missing_channels:<names>"``. The rules ran
        on that tick either way.
        """
        return self._lstm_skip_reason

    async def score(self, event: LiveReadingEvent) -> LiveReadingEvent:
        """Score *event*; returns a copy with ``anomaly_score`` set once warm."""
        if self._measured_only:
            return await self._score_measured(event)
        vector = self._extract_vector(event)
        if vector is None:
            return event  # channel(s) never seen — not warm

        self._window.append(vector)
        self._window_timestamps.append(event.timestamp)

        if len(self._window) < SEQ_LEN:
            return event  # window not full

        detector = await self._resolver.resolve()
        if detector is None:
            return event

        window_array = np.array(list(self._window), dtype=np.float32)
        scaled_score, per_channel_errors = await self._lstm_forward(
            detector, window_array,
        )

        scored = (
            event
            if scaled_score is None
            else event.model_copy(update={"anomaly_score": scaled_score})
        )
        if self._rules_every_tick:
            # The rules do not depend on the LSTM: a failed forward pass
            # still gets its rule verdict, and the LSTM score is a field.
            await self._handle_rule_episode(scaled_score, scored, window_array)
        elif scaled_score is not None and per_channel_errors is not None:
            await self._handle_episode(
                scaled_score, per_channel_errors, scored, window_array,
            )
        return scored

    async def _lstm_forward(
        self, detector: Any, window_array: np.ndarray,
    ) -> "tuple[Optional[float], Optional[np.ndarray]]":
        """Normalise *window_array* and run the LSTM; ``(None, None)`` on failure."""
        # ADR-014 B5: the checkpoint's training ranges when the profile uses
        # them and the model has them; SENSOR_RANGES otherwise (legacy).
        normalized = normalize_data(
            window_array,
            lstm_input_ranges(self._profile, checkpoint_ranges_of(detector)),
        )
        scaled_score: Optional[float] = None
        per_channel_errors: Optional[np.ndarray] = None
        try:
            scaled_score, per_channel_errors = await asyncio.to_thread(
                forward_pass_sync, detector, normalized,
            )
        except Exception:
            logger.warning(
                "Forward pass failed for %s/%s",
                self._tenant_id, self._greenhouse_id, exc_info=True,
            )
            scaled_score = None

        if scaled_score is not None and not math.isfinite(scaled_score):
            logger.warning(
                "Non-finite score for %s/%s: %r",
                self._tenant_id, self._greenhouse_id, scaled_score,
            )
            scaled_score = None
        return scaled_score, per_channel_errors

    async def _score_measured(self, event: LiveReadingEvent) -> LiveReadingEvent:
        """ADR-016 §1.1 tick: rules on measured channels, LSTM when it can run.

        The window carries NaN for a channel the site does not measure. That
        NaN stays inside the scorer: it is never written to the event, never
        persisted, and no rule that needs the channel can fire on it. The
        LSTM scores only when a model is deployed and all four channels are
        present across the window; otherwise the tick is rules only and
        ``lstm_skip_reason`` says why (``lstm_disabled`` when
        ``LSTM_VAE_ENABLED=false``).
        """
        vector = self._extract_measured_vector(event)
        if vector is None:
            return event  # no channel has ever reported
        self._window.append(vector)
        self._window_timestamps.append(event.timestamp)
        if len(self._window) < SEQ_LEN:
            return event  # window not full

        window_array = np.array(list(self._window), dtype=np.float32)
        missing = [
            name for idx, name in enumerate(CHANNEL_ORDER)
            if not np.isfinite(window_array[:, idx]).all()
        ]
        detector = await self._resolver.resolve()
        scaled_score: Optional[float] = None
        reason: Optional[str] = None
        if detector is None:
            # ADR-055 D-B4: LSTM_VAE_ENABLED=false says so instead of "no_model".
            reason = (
                LSTM_DISABLED_REASON
                if self._resolver.state == DETECTOR_STATE_DISABLED
                else "no_model"
            )
        elif missing:
            reason = "missing_channels:" + ",".join(missing)
        else:
            scaled_score, _errors = await self._lstm_forward(detector, window_array)
        if reason != self._lstm_skip_reason:
            logger.info(
                "Live %s/%s: LSTM %s",
                self._tenant_id, self._greenhouse_id,
                "scoring" if reason is None else f"skipped ({reason}), rules only",
            )
        self._lstm_skip_reason = reason

        scored = (
            event
            if scaled_score is None
            else event.model_copy(update={"anomaly_score": scaled_score})
        )
        await self._handle_rule_episode(
            scaled_score, scored, window_array,
            measured_only=True, explain=reason is None,
        )
        return scored

    async def close(self) -> None:
        """Cancel and await all in-flight enrichment tasks; flush episodes."""
        await self._enrichment.close()
        if self._in_episode and self._episode_id:
            ts = self._window_timestamps[-1] if self._window_timestamps else datetime.now(timezone.utc)
            self._episodes.closed(self._episode_id, ts)
            self._in_episode = False
        await self._episodes.aclose()

    def seed_clean_windows(self, windows: "List[np.ndarray]") -> None:
        """Populate the clean-window ring from stored history.

        Applies the same admission rule as live admission: each window must
        pass the fixed-baseline noise check (_fixed_baseline_noise_hit).
        Windows that fail the noise check are silently dropped, matching the
        behaviour of _remember_clean_window.

        _clean_scored_count is intentionally NOT updated so the live stride
        logic (store one window per full SEQ_LEN-step slide) is unaffected.
        Call once at scorer start, before any live events arrive.

        Parameters
        ----------
        windows:
            Physical [SEQ_LEN × 4] arrays in ascending time order
            (oldest first).  Produced by
            src.live.ring_seed.load_seed_windows.
        """
        for w in windows:
            if _fixed_baseline_noise_hit(w):
                continue
            self._clean_windows.append(np.array(w, dtype=np.float32, copy=True))

    def mark_seeding_started(self) -> None:
        """Signal that a ring-seed task is about to start.

        Clears _seed_ready so the next new anomaly episode waits for
        seeding to finish before snapshotting the clean-window ring.  Called
        by the runtime before creating the seed_scorer background task.
        Idempotent: each call re-clears the event.
        """
        self._seed_ready.clear()

    def notify_seed_done(self) -> None:
        """Signal that ring seeding has finished (success or failure).

        Sets _seed_ready so any new-episode wait can proceed.  Called
        from src.live.ring_seed.seed_scorer in a finally block so it fires
        even when the seed task fails.  Idempotent: safe to call more than once.
        """
        self._seed_ready.set()

    # ------------------------------------------------------------------
    # Vector extraction
    # ------------------------------------------------------------------

    def _extract_vector(self, event: LiveReadingEvent) -> Optional[List[float]]:
        """Build ``[temp, humidity, co2, light]``, forward-filling gaps.

        Returns ``None`` if any channel has NEVER been seen (not warm), or
        if any channel has exceeded the forward-fill staleness cutoff
        (``LIVE_FORWARD_FILL_MAX_TICKS * emit_interval``).
        """
        now_mono = time.monotonic()
        for ch_name, ch_val in event.channels.items():
            if ch_name in CHANNEL_ORDER:
                self._last_known[ch_name] = ch_val
                self._channels_seen.add(ch_name)
                self._channel_last_update[ch_name] = now_mono

        if not all(ch in self._channels_seen for ch in CHANNEL_ORDER):
            return None

        # Staleness cutoff: if a channel hasn't been updated for too long,
        # treat the window as not-warm rather than fabricating input.
        max_stale = LIVE_FORWARD_FILL_MAX_TICKS * self._emit_interval
        for ch in CHANNEL_ORDER:
            last_update = self._channel_last_update.get(ch)
            if last_update is not None and (now_mono - last_update) > max_stale:
                return None

        return [self._last_known[ch] for ch in CHANNEL_ORDER]

    def _extract_measured_vector(self, event: LiveReadingEvent) -> Optional[List[float]]:
        """Build ``[temp, humidity, co2, light]`` with NaN for an absent channel.

        A channel that has never reported, or whose last value is older than
        the forward-fill cutoff, is NaN: nothing is invented. Returns ``None``
        while no channel has reported. When a channel reports for the first
        time the window restarts, so the rows before it are not read as a
        polling dropout of that channel.
        """
        now_mono = time.monotonic()
        for ch_name, ch_val in event.channels.items():
            if ch_name in CHANNEL_ORDER:
                if ch_name not in self._channels_seen and self._window:
                    self._window.clear()
                    self._window_timestamps.clear()
                self._last_known[ch_name] = ch_val
                self._channels_seen.add(ch_name)
                self._channel_last_update[ch_name] = now_mono
        if not self._channels_seen:
            return None
        max_stale = LIVE_FORWARD_FILL_MAX_TICKS * self._emit_interval
        vector: List[float] = []
        for ch in CHANNEL_ORDER:
            last_update = self._channel_last_update.get(ch)
            if last_update is None or (now_mono - last_update) > max_stale:
                vector.append(math.nan)
            else:
                vector.append(self._last_known[ch])
        return vector

    # ------------------------------------------------------------------
    # Episode management
    # ------------------------------------------------------------------

    async def _handle_episode(
        self,
        score: float,
        per_channel_errors: np.ndarray,
        event: LiveReadingEvent,
        window_array: np.ndarray,
    ) -> None:
        """Start / debounced re-emit / end anomaly episodes."""
        now = time.monotonic()
        # Core decision for the stream profile (``>=``); the threshold is the
        # scorer's own so a caller override still applies. OQ4 unchanged: the
        # score is raw / ANOMALY_SCALING_FACTOR against LIVE_ANOMALY_THRESHOLD.
        is_anomalous = lstm_flag(score, self._threshold, self._profile)

        if is_anomalous and not self._in_episode:
            # New episode — wait briefly for ring seeding so the clean-window
            # snapshot is well-calibrated.  Skip the wait entirely when seeding
            # is already done (the common path once the first episode has
            # occurred or when no seeding task was ever scheduled).
            if not self._seed_ready.is_set():
                try:
                    await asyncio.wait_for(
                        self._seed_ready.wait(),
                        timeout=_SEED_WAIT_TIMEOUT_SECONDS,
                    )
                except asyncio.TimeoutError:
                    logger.warning(
                        "Ring seed timed out after %.1fs for %s/%s — "
                        "first-episode enrichment proceeds with partial ring",
                        _SEED_WAIT_TIMEOUT_SECONDS,
                        self._tenant_id,
                        self._greenhouse_id,
                    )
            # Snapshot after the wait; seeded windows are now in the ring.
            # An empty ring yields None so enrichment keeps the fixed noise map.
            clean_history = tuple(self._clean_windows) or None
            self._in_episode = True
            self._episode_id = uuid.uuid4().hex
            self._last_anomaly_emit = now
            await self._publish_anomaly(event, score, per_channel_errors)
            self._enrichment.spawn(
                window_array,
                self._episode_id,
                noise_clean_windows=clean_history,
                sequence_timestamp=event.timestamp,
            )

        elif is_anomalous and self._in_episode:
            if (now - self._last_anomaly_emit) >= LIVE_ANOMALY_REEMIT_SECONDS:
                self._last_anomaly_emit = now
                await self._publish_anomaly(event, score, per_channel_errors)

        elif not is_anomalous and self._in_episode:
            self._in_episode = False

        if not is_anomalous:
            self._remember_clean_window(window_array)

    async def _wait_for_seed_once(self) -> None:
        """Wait (bounded, once) for ring seeding before the first rule run.

        Rules run on every tick, so the noise baseline must be calibrated
        from the seeded ring from the start; the legacy path only needed it
        when an episode began.
        """
        if self._seed_wait_done or self._seed_ready.is_set():
            self._seed_wait_done = True
            return
        try:
            await asyncio.wait_for(
                self._seed_ready.wait(), timeout=_SEED_WAIT_TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            logger.warning(
                "Ring seed timed out after %.1fs for %s/%s - rules run with a "
                "partial clean-window ring",
                _SEED_WAIT_TIMEOUT_SECONDS, self._tenant_id, self._greenhouse_id,
            )
        self._seed_wait_done = True

    async def _handle_rule_episode(
        self,
        lstm_score: Optional[float],
        event: LiveReadingEvent,
        window_array: np.ndarray,
        *,
        measured_only: bool = False,
        explain: bool = True,
    ) -> None:
        """ADR-014 B4: one rule verdict per tick drives the episode.

        The verdict is the rule pipeline's (votes, physics, bands, OOB gate);
        the LSTM score is only carried on the reading and the anomaly event.
        Episode shape is the legacy one (start, debounced re-emit, end) with
        an end that waits ``RULE_EPISODE_QUIET_TICKS`` clean ticks, so one
        fault is one event. Explain (rule-based root cause, ``Incident``) starts with the
        episode, and only when the LSTM scored the tick (see ``explain``).
        """
        await self._wait_for_seed_once()
        # SQLite only: the episode sink waits on this lock (see __init__), so
        # a tick's sessions and its explain spawn never overlap an upsert.
        async with self._db_lock:
            clean_history = tuple(self._clean_windows) or None
            try:
                decision = await self._enrichment.evaluate_rules(
                    window_array,
                    sequence_timestamp=event.timestamp,
                    noise_clean_windows=clean_history,
                    **({"measured_only": True} if measured_only else {}),
                )
            except Exception:
                logger.warning(
                    "Rule evaluation failed for %s/%s", self._tenant_id,
                    self._greenhouse_id, exc_info=True,
                )
                return
            if decision is None:
                return

            now = time.monotonic()
            if decision.is_anomaly:
                self._quiet_ticks = 0
                if not self._in_episode:
                    self._in_episode = True
                    self._episode_id = uuid.uuid4().hex
                    self._last_anomaly_emit = now
                    self._episodes.opened(self._episode_id, event.timestamp, decision, lstm_score)
                    await self._publish_rule_anomaly(event, lstm_score, decision)
                    # The explain run needs the LSTM, so a rules-only tick (no
                    # model, or a channel missing) opens the episode without it.
                    if explain:
                        self._enrichment.spawn(
                            window_array,
                            self._episode_id,
                            noise_clean_windows=clean_history,
                            sequence_timestamp=event.timestamp,
                        )
                elif (now - self._last_anomaly_emit) >= LIVE_ANOMALY_REEMIT_SECONDS:
                    self._last_anomaly_emit = now
                    self._episodes.extended(self._episode_id, event.timestamp, decision, lstm_score)
                    await self._publish_rule_anomaly(event, lstm_score, decision)
                else:
                    self._episodes.observed(self._episode_id, event.timestamp, decision, lstm_score)
                return

            if self._in_episode:
                self._quiet_ticks += 1
                if self._quiet_ticks >= RULE_EPISODE_QUIET_TICKS:
                    self._episodes.closed(self._episode_id, event.timestamp)
                    self._in_episode = False
                    self._quiet_ticks = 0
                return
            self._remember_clean_window(window_array)

    async def _publish_rule_anomaly(
        self,
        event: LiveReadingEvent,
        lstm_score: Optional[float],
        decision: RuleDecision,
    ) -> None:
        """Publish a rule-driven ``LiveAnomalyEvent``; ``score`` is the LSTM score."""
        channels = [c for c in decision.affected_sensors if c in CHANNEL_ORDER]
        reasoning = decision.reasoning or (
            f"Rule detectors fired: {', '.join(decision.detectors)}"
            if decision.detectors
            else f"Rule verdict: {decision.fault_type}"
        )
        try:
            await self._hub.publish(
                self._tenant_id,
                self._greenhouse_id,
                "anomaly",
                LiveAnomalyEvent(
                    seq=self._episode_id,
                    timestamp=event.timestamp,
                    tenant_id=self._tenant_id,
                    greenhouse_id=self._greenhouse_id,
                    score=0.0 if lstm_score is None else lstm_score,
                    threshold=self._threshold,
                    affected_channels=channels,
                    reasoning=reasoning,
                    window_start=self._window_timestamps[0],
                    window_end=self._window_timestamps[-1],
                ),
            )
        except Exception:
            logger.warning(
                "Anomaly event publish failed for %s/%s",
                self._tenant_id, self._greenhouse_id, exc_info=True,
            )

    def _remember_clean_window(self, window_array: np.ndarray) -> None:
        """Keep a non-overlapping physical window the scorer did not flag.

        "Flagged" depends on the mode. In legacy mode it means the LSTM score
        was at or above the threshold. In rules mode (the shipped default) it
        means the rule verdict was not an anomaly and no episode is running or
        cooling down; the LSTM score plays no part there. The copy is owned
        by the ring, and enrichment snapshots it later, so it must never see
        a window the scorer flagged.
        Stride-1 windows overlap by ``SEQ_LEN - 1`` samples; only the first
        eligible window and one window per full slide are stored. A
        fixed-baseline noise hit on a climate channel is refused so that
        fault cannot become the calibration median.
        """
        scored_index = self._clean_scored_count
        self._clean_scored_count += 1
        if scored_index % SEQ_LEN != 0:
            return
        if _fixed_baseline_noise_hit(window_array):
            return
        self._clean_windows.append(
            np.array(window_array, dtype=np.float32, copy=True),
        )

    async def _publish_anomaly(
        self,
        event: LiveReadingEvent,
        score: float,
        per_channel_errors: np.ndarray,
    ) -> None:
        """Publish a ``LiveAnomalyEvent`` to the hub."""
        affected, reasoning = compute_channel_attribution(per_channel_errors)
        window_start = self._window_timestamps[0]
        window_end = self._window_timestamps[-1]

        try:
            await self._hub.publish(
                self._tenant_id,
                self._greenhouse_id,
                "anomaly",
                LiveAnomalyEvent(
                    seq=self._episode_id,
                    timestamp=event.timestamp,
                    tenant_id=self._tenant_id,
                    greenhouse_id=self._greenhouse_id,
                    score=score,
                    threshold=self._threshold,
                    affected_channels=affected,
                    reasoning=reasoning,
                    window_start=window_start,
                    window_end=window_end,
                ),
            )
        except Exception:
            logger.warning(
                "Anomaly event publish failed for %s/%s",
                self._tenant_id, self._greenhouse_id, exc_info=True,
            )

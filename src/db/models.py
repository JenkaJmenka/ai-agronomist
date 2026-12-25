"""
SQLAlchemy database models for the AI Agronomist platform.
"""

import datetime
import uuid
from typing import Any, ClassVar, Dict, List, Optional
from sqlalchemy import JSON, Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, Text, UniqueConstraint, func, text
from sqlalchemy import ForeignKeyConstraint
from sqlalchemy.sql import expression as sa_expression
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from src.config import LATENT_DIM
from src.db.embedding_type import EmbeddingType


def _generate_uuid() -> str:
    """Portable string UUID primary key (works on SQLite and PostgreSQL)."""
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy database models."""
    pass


class SensorReading(Base):
    """
    Model representing a single sensor telemetry reading.

    This model maps to the 'sensor_readings' table in the database and is
    specifically structured to support high-throughput, multi-tenant greenhouse
    environments with indexing on tenant_id and timestamp.
    """
    __tablename__ = "sensor_readings"

    # ADR-010 (docs/architecture/ADR-010-synthetic-provenance-marker.md):
    # declares that every upsert of this model through bulk_upsert_rows
    # (src/db/upsert.py) automatically gets the "last real writer owns
    # provenance" rule (src/db/provenance.py). ClassVar excludes it from
    # SQLAlchemy's declarative mapping -- a plain class-level flag reads
    # better here than a mixin, since no other model in this file uses one
    # and the rule applies to exactly one model today.
    PROVENANCE_TRACKED: ClassVar[bool] = True

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
        doc="Unique incrementing database identifier"
    )
    tenant_id: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        index=True,
        doc="Identifier for the multi-tenant customer entity"
    )
    greenhouse_id: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        default="default",
        doc="Identifier for the specific greenhouse or sensor zone"
    )
    timestamp: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
        doc="Measurement timestamp with timezone awareness"
    )
    temperature: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        doc="Greenhouse ambient temperature in degrees Celsius"
    )
    humidity: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        doc="Relative humidity percentage"
    )
    co2: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        doc="CO2 levels in parts per million (ppm)"
    )
    light: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        doc="Light intensity in W/m² (solar irradiance — canonical unit, see LIGHT_CANONICAL_UNIT)"
    )
    anomaly_score: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
        doc="Model inference output score — canonical [0,1] scale (ADR-005). "
            "0.5 == the producing detector's own decision point.",
    )
    anomaly_score_raw: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
        doc="Producer's native score before the ADR-005 canonical transform. "
            "Preserved for recalibration without re-inference. NULL until migration 023.",
    )
    score_scale: Mapped[Optional[str]] = mapped_column(
        String(16),
        nullable=True,
        doc="Provenance label for the scale used: live | upload | batch | "
            "synthetic | legacy | unknown. NULL until migration 023.",
    )
    trigger_channel: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        doc="Raw column name with the highest-|z| hit at this timestamp. "
            "Populated by the CSV upload path (statistical detector). NULL until migration 024.",
    )
    trigger_detector: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
        doc="Detector name (statistical, lstm, lstm+statistical) for the trigger_channel hit. "
            "NULL until migration 024.",
    )
    fault_type: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
        doc="Upload-path fault label written with the flag (ADR-014 A8): "
            "legacy_upload_fault_label(trigger_detector). NULL for rows written "
            "before migration 032 and where the detector has no label; readers "
            "then fall through to the trigger_detector map and value inference.",
    )
    detected_severity: Mapped[Optional[str]] = mapped_column(
        String(16),
        nullable=True,
        doc="Severity label (critical, warning) from the triggering detector. "
            "NULL until migration 024.",
    )
    trigger_value: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
        doc="Raw sensor value at trigger_channel that caused the alert. "
            "NULL for LSTM-only rows. NULL until migration 024.",
    )
    anomaly_type: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
        doc="Detection/injection label: lowercase keys (e.g. co2_surge, "
            "synthetic_context) from the inject-test endpoint, or UPPER_CASE "
            "detector fault names once real detection starts persisting it. "
            "Does NOT mark synthetic provenance -- use source for that (ADR-010)."
    )
    source: Mapped[Optional[str]] = mapped_column(
        String(64),
        nullable=True,
        doc="Provenance tag: 'live' for rows persisted by the live SCADA pipeline; "
            "'synthetic:<type>' / 'synthetic:context' for inject-test rows "
            "(ADR-010); None for CSV uploads and legacy un-backfilled rows."
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=func.now(),
        server_default=func.now(),
        doc="Audit field capturing database record instantiation timestamp"
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "greenhouse_id",
            "timestamp",
            name="uq_sensor_readings_tenant_greenhouse_timestamp",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<SensorReading(id={self.id}, tenant_id={self.tenant_id!r}, greenhouse_id={self.greenhouse_id!r}, "
            f"timestamp={self.timestamp.isoformat() if self.timestamp else 'None'}, "
            f"temperature={self.temperature}, humidity={self.humidity}, "
            f"co2={self.co2}, light={self.light}, anomaly_score={self.anomaly_score})>"
        )

class ModelBaseline(Base):
    __tablename__ = "model_baseline"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    customer_id: Mapped[str] = mapped_column(String, nullable=False)
    greenhouse_type: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    baseline_json: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), default=func.now(), server_default=func.now())

class ModelVersion(Base):
    __tablename__ = "model_version"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    customer_id: Mapped[str] = mapped_column(String, nullable=False)
    model_type: Mapped[str] = mapped_column(String, nullable=False)
    checkpoint_path: Mapped[str] = mapped_column(String, nullable=False)
    baseline_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    metrics_json: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), default=func.now(), server_default=func.now())
    status: Mapped[str] = mapped_column(String, default="active")

class ModelDeployment(Base):
    __tablename__ = "model_deployment"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    customer_id: Mapped[str] = mapped_column(String, nullable=False)
    model_id: Mapped[str] = mapped_column(String, nullable=False)
    deployed_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), default=func.now(), server_default=func.now())
    is_current: Mapped[bool] = mapped_column(default=False)

class Incident(Base):
    """
    A detected anomaly stored with its latent-space embedding for semantic
    search ("find similar past incidents"), root-cause analysis and
    resolution tracking. Multi-tenant: every query MUST filter tenant_id.
    """
    __tablename__ = "incidents"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=_generate_uuid,
        doc="Unique incident UUID (string for cross-backend portability)")
    tenant_id: Mapped[str] = mapped_column(
        String(255), nullable=False, index=True,
        doc="Identifier for the multi-tenant customer entity")
    greenhouse_id: Mapped[str] = mapped_column(
        String(255), nullable=False, default="default",
        doc="Identifier for the specific greenhouse or sensor zone")

    detected_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True,
        doc="When the anomaly was first detected")
    resolved_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
        doc="When the incident was resolved (null = still open)")
    reported_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
        doc="When an operator reported the issue")

    sequence: Mapped[List[Any]] = mapped_column(
        JSON, nullable=False,
        doc="Sensor readings that triggered the anomaly [seq_len, input_dim]")
    sequence_length: Mapped[int] = mapped_column(
        Integer, nullable=False,
        doc="Number of timesteps in the stored sequence")
    anomaly_score: Mapped[float] = mapped_column(
        Float, nullable=False,
        doc="Reconstruction error score from the LSTM-VAE")
    embedding: Mapped[List[float]] = mapped_column(
        EmbeddingType(LATENT_DIM), nullable=False,
        doc="Latent-space embedding (encoder mu); pgvector on PostgreSQL, JSON on SQLite")
    embedding_uncertainty: Mapped[float] = mapped_column(
        Float, nullable=False,
        doc="Std dev in latent space (mean of exp(0.5*logvar)); higher = more uncertain")
    fault_type: Mapped[Optional[str]] = mapped_column(
        String(32), nullable=True,
        doc="Research fault taxonomy: calibration_drift, bias_offset, stuck_fault, accuracy_decline, spike_fault")

    root_cause: Mapped[Optional[str]] = mapped_column(
        String(256), nullable=True, index=True,
        doc="Inferred root cause label, e.g. 'boiler_failure'")
    root_cause_confidence: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True, doc="Confidence in root cause diagnosis (0-1)")
    root_cause_details: Mapped[Optional[dict]] = mapped_column(
        JSON, nullable=True, doc="Structured diagnosis details")

    resolved: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False,
        doc="Has this incident been resolved?")
    actions_taken: Mapped[Optional[List[str]]] = mapped_column(
        JSON, nullable=True, doc="Actions performed to fix the incident")
    actions_effective: Mapped[Optional[bool]] = mapped_column(
        Boolean, nullable=True, doc="Did the actions fix the problem?")
    effectiveness_score: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True, doc="How quickly it was resolved (0-1, 1 = instant)")

    time_to_detect: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, doc="Minutes from problem onset to detection")
    time_to_resolve: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, doc="Minutes from detection to resolution")
    crop_damage_estimated: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True, doc="Estimated crop loss percentage (0-100)")

    tags: Mapped[Optional[List[str]]] = mapped_column(
        JSON, nullable=True, default=list, doc="User-assigned tags for filtering")
    notes: Mapped[Optional[str]] = mapped_column(
        String(1024), nullable=True, doc="Operator notes/observations")

    __table_args__ = (
        Index("ix_incidents_tenant_detected", "tenant_id", "detected_at"),
        Index("ix_incidents_resolved_detected", "resolved", "detected_at"),
    )

    def __repr__(self) -> str:
        return (
            f"<Incident(id={self.id!r}, tenant_id={self.tenant_id!r}, "
            f"root_cause={self.root_cause!r}, resolved={self.resolved})>"
        )


class IncidentAction(Base):
    """A single action taken while resolving an incident."""
    __tablename__ = "incident_actions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_generate_uuid)
    incident_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("incidents.id"), nullable=False, index=True)
    action: Mapped[str] = mapped_column(
        String(256), nullable=False, doc="Action performed, e.g. 'restart_heating'")
    action_time: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=func.now(), server_default=func.now())
    effectiveness: Mapped[Optional[bool]] = mapped_column(
        Boolean, nullable=True, doc="True = fixed, False = did not help, None = unknown")
    notes: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)


class OperatorFeedback(Base):
    __tablename__ = "operator_feedback"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    customer_id: Mapped[str] = mapped_column(String, nullable=False)
    sequence_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    is_false_positive: Mapped[Optional[bool]] = mapped_column(nullable=True)
    feedback_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), default=func.now(), server_default=func.now())


class LearningLog(Base):
    """
    Audit trail for the online-learning subsystem (Gap 3).

    Each row records one learning event: a batch of observed sequences, an
    incremental update step, a drift check, a checkpoint save or a retrain
    recommendation. Multi-tenant: every query MUST filter tenant_id.
    """
    __tablename__ = "learning_logs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=_generate_uuid,
        doc="Unique learning-event UUID (string for cross-backend portability)")
    tenant_id: Mapped[str] = mapped_column(
        String(255), nullable=False, index=True,
        doc="Identifier for the multi-tenant customer entity")
    greenhouse_id: Mapped[str] = mapped_column(
        String(255), nullable=False, default="default",
        doc="Identifier for the specific greenhouse or sensor zone")

    event_type: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True,
        doc="Learning event kind: 'observe_batch', 'update_step', "
            "'drift_check', 'checkpoint_saved', 'retrain_recommended'")
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        default=func.now(), server_default=func.now(),
        doc="When the learning event occurred")

    sequences_observed: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0,
        doc="Number of sensor sequences observed in this event")
    updates_performed: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0,
        doc="Number of model update steps performed in this event")

    loss_before: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True, doc="Model loss before the update step")
    loss_after: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True, doc="Model loss after the update step")
    drift_score: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True, doc="Computed distribution drift score")
    drift_detected: Mapped[Optional[bool]] = mapped_column(
        Boolean, nullable=True, doc="Did the drift check flag drift?")

    details: Mapped[Optional[dict]] = mapped_column(
        JSON, nullable=True, doc="Free-form structured payload for the event")
    model_checkpoint_path: Mapped[Optional[str]] = mapped_column(
        String(512), nullable=True,
        doc="Path of the checkpoint written by a 'checkpoint_saved' event")

    __table_args__ = (
        Index("ix_learning_logs_tenant_created", "tenant_id", "created_at"),
    )

    def __repr__(self) -> str:
        return (
            f"<LearningLog(id={self.id!r}, tenant_id={self.tenant_id!r}, "
            f"event_type={self.event_type!r}, created_at={self.created_at})>"
        )


class LearningState(Base):
    """Persisted active-learning orchestrator state per customer."""

    __tablename__ = "learning_states"

    customer_id: Mapped[str] = mapped_column(
        String(255),
        primary_key=True,
        doc="Customer / tenant identifier",
    )
    state_json: Mapped[dict] = mapped_column(
        JSON,
        nullable=False,
        doc="Serialized RetrainingOrchestrator state",
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=func.now(),
        server_default=func.now(),
        onupdate=func.now(),
        doc="Last persistence timestamp (UTC)",
    )


class CustomerModelConfig(Base):
    """Per-customer model tuning overrides (thresholds, ensemble weights)."""

    __tablename__ = "customer_model_config"

    customer_id: Mapped[str] = mapped_column(
        String(255),
        primary_key=True,
        doc="Customer / tenant identifier",
    )
    config_json: Mapped[dict] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        doc="Merged override keys (ANOMALY_THRESHOLD, ENSEMBLE_* etc.)",
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=func.now(),
        server_default=func.now(),
        onupdate=func.now(),
        doc="Last update timestamp (UTC)",
    )


class MetricsSnapshot(Base):
    """Point-in-time aggregate snapshot of AnomalyMetrics for a tenant."""

    __tablename__ = "metrics_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    snapshot_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.datetime.now(datetime.timezone.utc),
    )
    total_detections: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    false_positive_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    mean_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    pattern_distribution: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    confidence_distribution: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class RawReading(Base):
    """Stores every CSV column as JSON for full-fidelity dashboard display."""

    __tablename__ = "raw_readings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    greenhouse_id: Mapped[str] = mapped_column(String(255), nullable=False, default="default")
    timestamp: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    # Provenance marker, NOT a sensor-system identifier: "live" (the bare
    # literal; written by src/live/persistence.py), "live:<...>" (no writer
    # in this codebase -- see below), "synthetic:<...>"
    # (src.config.synthetic_source, ADR-010), or "csv"
    # (src.config.CSV_UPLOAD_RAW_SOURCE) for a plain upload.
    # Until the source-column-collision fix, a CSV upload instead wrote the
    # CSV's own timestamp-column header string here (e.g. "Timestamp"), which
    # could collide with the "live"/"synthetic:" markers above -- see
    # docs/handoff/source_column_collision_backfill.md and
    # CSV_UPLOAD_RAW_SOURCE's docstring in src/config.py.
    source: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    # clean_col_name → float value for all detected numeric sensor columns
    data: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=func.now(),
        server_default=func.now(),
    )

    __table_args__ = (
        Index("ix_raw_readings_tenant_timestamp", "tenant_id", "timestamp"),
        UniqueConstraint(
            "tenant_id",
            "greenhouse_id",
            "timestamp",
            name="uq_raw_readings_tenant_greenhouse_timestamp",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<RawReading(id={self.id}, tenant_id={self.tenant_id!r}, "
            f"greenhouse_id={self.greenhouse_id!r}, timestamp={self.timestamp})>"
        )


class Job(Base):
    """Async job record for queue-processed work (uploads, training).

    RabbitMQ is not queryable, so job status/progress/results live here; the
    dashboard polls GET /api/jobs/{job_id}.
    """

    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_generate_uuid)
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    greenhouse_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # upload_csv | training_online | training_retrain
    job_type: Mapped[str] = mapped_column(String(32), nullable=False)
    # pending | running | finalizing | completed | failed | partially_failed
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    total_portions: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    completed_portions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_portions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    payload: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    result: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(String(2000), nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=func.now(), server_default=func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=func.now(),
        server_default=func.now(),
        onupdate=func.now(),
    )
    finished_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (Index("ix_jobs_tenant_created", "tenant_id", "created_at"),)

    def __repr__(self) -> str:
        return f"<Job(id={self.id!r}, type={self.job_type!r}, status={self.status!r})>"


class JobPortion(Base):
    """Per-portion record: idempotency gate for redeliveries + finalize input."""

    __tablename__ = "job_portions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    portion_idx: Mapped[int] = mapped_column(Integer, nullable=False)
    # completed | failed
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    result: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=func.now(),
        server_default=func.now(),
        onupdate=func.now(),
    )

    __table_args__ = (
        UniqueConstraint("job_id", "portion_idx", name="uq_job_portions_job_idx"),
    )

    def __repr__(self) -> str:
        return f"<JobPortion(job_id={self.job_id!r}, idx={self.portion_idx}, status={self.status!r})>"


class ModelArtifact(Base):
    """Binary model checkpoints shared across services via the DB.

    Railway containers share no filesystem, so checkpoints produced by the
    worker (retraining, online-learner state) travel as bytea rows addressed
    by a stable key ("db://model_artifacts/<key>").
    """

    __tablename__ = "model_artifacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_generate_uuid)
    key: Mapped[str] = mapped_column(String(512), nullable=False, unique=True, index=True)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=func.now(), server_default=func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=func.now(),
        server_default=func.now(),
        onupdate=func.now(),
    )

    def __repr__(self) -> str:
        return f"<ModelArtifact(key={self.key!r}, size={self.size_bytes})>"


class OperationalConfig(Base):
    """Per-tenant/greenhouse operational config (crop setpoints, season map, day window).

    Composite primary key ``(tenant_id, greenhouse_id)`` so each tenant can
    maintain separate configs per greenhouse without a surrogate ID column.
    ``config_json`` holds the full canonical SCADA operational document:
    crop, setpoints, day_window, season_map, seasonal_overrides.
    """

    __tablename__ = "operational_config"

    tenant_id: Mapped[str] = mapped_column(
        String(255),
        primary_key=True,
        doc="Multi-tenant customer identifier",
    )
    greenhouse_id: Mapped[str] = mapped_column(
        String(255),
        primary_key=True,
        default="default",
        doc="Greenhouse zone identifier; defaults to 'default'",
    )
    config_json: Mapped[dict] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        doc=(
            "SCADA operational config: crop, setpoints{channel:{day:[lo,hi],"
            " night:[lo,hi]|null}}, day_window{start_hour,end_hour},"
            " season_map{'1'..'12':'summer'|'winter'},"
            " seasonal_overrides{season:{detector_scale:float|null}}"
        ),
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=func.now(),
        server_default=func.now(),
        onupdate=func.now(),
        doc="Last update timestamp (UTC)",
    )

    def __repr__(self) -> str:
        return (
            f"<OperationalConfig(tenant_id={self.tenant_id!r},"
            f" greenhouse_id={self.greenhouse_id!r},"
            f" crop={self.config_json.get('crop') if self.config_json else None!r})>"
        )


class Greenhouse(Base):
    """Registry of tenant greenhouses — exists independently of sensor readings.

    A greenhouse row is created when a tenant is provisioned for a demo or
    when the operator calls POST /api/readings/greenhouses.  This decouples
    greenhouse existence from data upload: a greenhouse can be registered with
    zero readings so that the FE can render the selector and the live stream
    can report meaningful empty-state status rather than silently showing nothing.
    """

    __tablename__ = "greenhouses"

    tenant_id: Mapped[str] = mapped_column(
        String(255),
        primary_key=True,
        doc="Multi-tenant customer identifier",
    )
    greenhouse_id: Mapped[str] = mapped_column(
        String(255),
        primary_key=True,
        doc="Greenhouse zone identifier",
    )
    registered_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=func.now(),
        server_default=func.now(),
        doc="When this greenhouse was registered",
    )

    def __repr__(self) -> str:
        return (
            f"<Greenhouse(tenant_id={self.tenant_id!r},"
            f" greenhouse_id={self.greenhouse_id!r})>"
        )


class AnomalyEpisodeRecord(Base):
    """Persisted, detection-time record of one fault window on one channel.

    This is the ORM model for the ``anomaly_episodes`` table. NOT the same
    concept as the query-time grouping GET /api/anomalies/episodes builds on
    the fly (``src/api/services/anomaly_episode_service.py``, which groups
    already-flagged ``sensor_readings`` rows by (channel, detector,
    direction) and persists nothing), and NOT the unrelated
    ``AnomalyEpisode`` dataclass used by the upload-grouping path
    (``src/models/episode_grouper.py``) or ``_AnomalyEpisode`` used by the
    live mock source (``src/live/sources/mock_episodes.py``) -- those are
    pre-existing, in-memory-only concepts with no table backing them. This
    model is the opposite of all three: one row is written *by a detector*
    when it declares a fault, and that row is the durable record -- nothing
    re-derives it from raw readings later. The class is named
    ``AnomalyEpisodeRecord`` (rather than ``AnomalyEpisode``) specifically to
    avoid colliding with those pre-existing names at any import site that
    touches both; the TABLE NAME collision with the query-time concept's
    output shape is separately deliberate (reviewed and accepted) and is not
    affected by this class-name choice.

    General by design: every column name is detector-agnostic. The first
    writer is the stuck-fault detector (``src/models/stuck_fault_detector.py``),
    but band-breach and calibration-drift detectors are expected to write the
    same columns — hence e.g. ``trigger_value`` rather than a stuck-specific
    name like ``frozen_value``.

    Timestamp contract (mirrors ``FaultWindow``,
    ``src/models/stuck_fault_detector.py:172`` — read that docstring before
    changing any of these four):
      - ``onset_ts``: first sample inside the fault.
      - ``end_ts``: the LAST FROZEN sample — ``FaultWindow.last_frozen_ts``.
        Known as soon as the fault is declared (updated as the fault
        continues) — not the release.
      - ``release_ts``: the first NON-frozen sample after the freeze ends.
        Two different samples, two different meanings; never collapse them.
      - ``detected_ts``: when the detector actually wrote this row, which
        lags ``onset_ts`` by however many consecutive samples the detector
        requires before calling it a fault. ``detected_ts - onset_ts`` is
        the detection latency; that value is computed at query time and
        deliberately has no column here.

    ``frozen_sample_count`` is counted over ``[onset_ts, end_ts]``: how many
    finite samples the detector actually saw stuck at the frozen value.

    ``raw_slot_count`` is NOT a tally of file rows that span covers. It is
    expected readings at the channel's pinned cadence across the freeze:

      - raw_slot_count = expected readings at the pinned cadence across the
        freeze: (end_ts - onset_ts) / cadence + 1.
      - Cadence is pinned once: branch 1, the pre-onset median when at
        least ``CADENCE_PIN_MIN_INTERVALS`` intervals exist; otherwise
        branch 2, the median of the freeze's own intervals at gate fire.
        Never recomputed.
      - The gap (``raw_slot_count - frozen_sample_count``) counts readings
        missing FOR THIS CHANNEL, whatever the cause. That includes whole
        rows the adapter dropped because a different required sensor was
        null. It is NOT proof this sensor went offline.
      - ``CSVAdapter`` drops rows with a null required sensor before
        detection, which is why the definition is expected slots, not rows
        counted.

    See ``src/models/stuck_fault_detector.py``'s ``ChannelFreezeState`` and
    ``expected_slot_count`` for the full derivation; this docstring mirrors
    that module's wording, not the other way around.

    ``duration_seconds`` is stored-and-derived, not authoritative: it is
    computed from ``end_ts - onset_ts`` (the frozen span observed so far) by
    whatever code writes/updates the row, and must be recomputed whenever
    either timestamp changes rather than written independently. It is not
    ``release_ts - onset_ts`` — that longer stuck-to-recovery span matters
    for alert suppression, not for describing how long the value was frozen.

    ``fault_type`` is deliberately NOT constrained by a DB CHECK here, unlike
    ``incidents.ck_incidents_fault_type``. Mirroring that constraint would
    mean a THIRD place (after migrations 011/016/019's literal tuples) that
    must be edited by hand every time the vocabulary grows, and a migration
    cannot import the app-side list without risking rewriting its own
    history if that list is later renamed (see migration 025's docstring for
    why). Validation is left to the application layer instead; a typo'd
    ``fault_type`` is accepted silently today. See the migration docstring
    for the full trade-off.

    ``source`` mirrors ``SensorReading.source`` (ADR-010): ``None`` for a
    real detection, ``'synthetic:<type>'`` for one produced by the
    inject-test endpoint. Same string, same convention, same column name —
    deliberately not reinvented here.

    Upsert key: ``uq_anomaly_episodes_tenant_gh_channel_detector_onset``
    -- UNIQUE (tenant_id, greenhouse_id, channel, detector, onset_ts) -- is
    the conflict target the Part B writer upserts against: it updates
    ``end_ts`` on an already-open fault instead of inserting a duplicate
    row, and it is what makes a re-upload of the same file idempotent. See
    the migration's "Constraints" section for the full rationale.

    ``release_ts`` / ``is_ongoing`` invariant: enforced by
    ``ck_anomaly_episodes_release_ts_null_while_ongoing`` -- CHECK (NOT
    is_ongoing OR release_ts IS NULL) -- in ONE direction only. An ongoing
    fault cannot have a release timestamp, but a closed (is_ongoing=False)
    fault is NOT required to have one: drift and band-breach episodes can
    close without ever observing a first normal sample to release against,
    unlike a stuck-fault freeze, which always has one.
    Do not tighten this to a two-way constraint.
    """

    __tablename__ = "anomaly_episodes"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=_generate_uuid,
        doc="Unique episode UUID (string for cross-backend portability, "
            "matching Incident's convention)")
    tenant_id: Mapped[str] = mapped_column(
        String(255), nullable=False,
        doc="Identifier for the multi-tenant customer entity")
    greenhouse_id: Mapped[str] = mapped_column(
        String(255), nullable=False, default="default",
        doc="Identifier for the specific greenhouse or sensor zone")
    channel: Mapped[str] = mapped_column(
        String(255), nullable=False,
        doc="Raw column name the fault was detected on, e.g. 'temperature'")
    detector: Mapped[str] = mapped_column(
        String(64), nullable=False,
        doc="Detector name that wrote this episode, e.g. 'stuck_fault', "
            "'band_breach', 'calibration_drift'")
    fault_type: Mapped[str] = mapped_column(
        String(64), nullable=False,
        doc="Fault label, e.g. stuck_fault, calibration_drift, "
            "temp_band_high. Not DB-constrained -- see class docstring")

    onset_ts: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        doc="First sample inside the fault window. Always known once the "
            "detector declares a fault")
    end_ts: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        doc="Last frozen sample (FaultWindow.last_frozen_ts). Updated as "
            "an ongoing fault continues; see class docstring")
    detected_ts: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        doc="When the detector actually wrote this row, lagging onset_ts "
            "by its required consecutive-sample threshold")
    release_ts: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
        doc="First non-frozen sample after the freeze ends. NULL while "
            "is_ongoing is True -- the release has not happened yet. "
            "Enforced one-directionally by "
            "ck_anomaly_episodes_release_ts_null_while_ongoing -- see "
            "class docstring")

    duration_seconds: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True,
        doc="Stored-and-derived: end_ts - onset_ts in seconds. Recomputed "
            "by the writer on every update, not independently authoritative")
    frozen_sample_count: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True,
        doc="Finite samples the detector counted as frozen over "
            "[onset_ts, end_ts]. Computed by WallclockStuckDetector and "
            "persisted by anomaly_episode_writer.py, which rejects a stuck "
            "row whose counts are null -- see class docstring")
    raw_slot_count: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True,
        doc="Expected readings at the pinned cadence across "
            "[onset_ts, end_ts] -- NOT a row tally. Gap vs "
            "frozen_sample_count counts readings missing for this "
            "channel for any cause, including rows the upload adapter "
            "dropped over a different sensor's null; see class docstring")

    severity: Mapped[str] = mapped_column(
        String(16), nullable=False,
        doc="Severity label (e.g. critical, warning) assigned at detection")
    trigger_value: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        doc="Representative raw value for the fault, e.g. the frozen "
            "reading. NULL for detectors with no single representative "
            "value (e.g. reconstruction-error-based)")
    is_ongoing: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False,
        doc="True while the fault has not yet released. release_ts and "
            "duration_seconds are not meaningful while this is True")
    source: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True,
        doc="Provenance tag mirroring SensorReading.source (ADR-010): "
            "None for a real detection, 'synthetic:<type>' for inject-test")
    path: Mapped[str] = mapped_column(
        String(16), nullable=False, default="upload", server_default="upload",
        doc="Pipeline that wrote the row: 'upload' (upload rule detectors, "
            "incl. stuck_fault), 'live' (live scorer, ADR-018 §6) or "
            "'drift_watch' (ADR-013 alerts)")
    channels: Mapped[Optional[list[str]]] = mapped_column(
        JSON, nullable=True,
        doc="Channels the episode spans, e.g. ['temperature']. NULL for rows "
            "written before migration 033")
    detectors: Mapped[Optional[list[str]]] = mapped_column(
        JSON, nullable=True,
        doc="Detectors that contributed, e.g. ['statistical']. NULL for "
            "rows written before migration 033")
    peak_score: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        doc="Peak anomaly score (0-1) over the episode. NULL when the "
            "writer has no score (stuck_fault, drift_watch)")

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "greenhouse_id", "channel", "detector", "onset_ts",
            name="uq_anomaly_episodes_tenant_gh_channel_detector_onset",
        ),
        CheckConstraint(
            "NOT is_ongoing OR release_ts IS NULL",
            name="ck_anomaly_episodes_release_ts_null_while_ongoing",
        ),
        Index(
            "ix_anomaly_episodes_tenant_gh_channel_onset",
            "tenant_id", "greenhouse_id", "channel", "onset_ts",
        ),
        Index(
            "ix_anomaly_episodes_ongoing_tenant_gh",
            "tenant_id", "greenhouse_id",
            postgresql_where=text("is_ongoing"),
            sqlite_where=text("is_ongoing"),
        ),
        Index(
            "ix_anomaly_episodes_fault_type_detector",
            "fault_type", "detector",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<AnomalyEpisodeRecord(id={self.id!r}, tenant_id={self.tenant_id!r}, "
            f"channel={self.channel!r}, fault_type={self.fault_type!r}, "
            f"is_ongoing={self.is_ongoing})>"
        )


class EpisodeExplanation(Base):
    """Current LLM explanation of one persisted ``anomaly_episodes`` row (ADR-018 section 7.1).

    One row per episode; a re-run overwrites it. Deleted with its episode.
    ``raw_output`` is kept for review and is never returned by the API.
    """

    __tablename__ = "episode_explanations"

    episode_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("anomaly_episodes.id", ondelete="CASCADE"), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    greenhouse_id: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, doc="pending | explained | unknown | failed")
    likely_cause_code: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    likely_cause_label: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    confidence: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    result: Mapped[Optional[dict[str, Any]]] = mapped_column(
        JSON, nullable=True, doc="Validated F1Explanation")
    raw_output: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, doc="Raw model output kept when validation failed")
    evidence: Mapped[Optional[dict[str, Any]]] = mapped_column(
        JSON, nullable=True, doc="The exact evidence pack sent (summaries only)")
    evidence_hash: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True,
        doc="Output of llm.types.evidence_hash(), stored as is; skips a duplicate run")
    unknown_reason: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    provider: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    model: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    prompt_version: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    input_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=func.now(),
        onupdate=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'explained', 'unknown', 'failed')",
            name="ck_episode_explanations_status",
        ),
        CheckConstraint(
            "confidence IS NULL OR confidence IN ('low', 'medium', 'high')",
            name="ck_episode_explanations_confidence",
        ),
        Index(
            "ix_episode_explanations_tenant_gh_updated",
            "tenant_id", "greenhouse_id", "updated_at",
        ),
    )

    def __repr__(self) -> str:
        return f"<EpisodeExplanation(episode_id={self.episode_id!r}, status={self.status!r})>"


class EpisodeAiReview(Base):
    """Current AI review verdict of one persisted ``anomaly_episodes`` row (ADR-085 section 5.2).

    One row per episode; a re-run overwrites it, except requested_at. Deleted with its episode.
    ``raw_output`` is kept for review and is never returned by the API.
    ``evidence_hash`` is the hash of the full pack sent, including ``repeats``.
    """

    __tablename__ = "episode_ai_reviews"

    episode_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("anomaly_episodes.id", ondelete="CASCADE"), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    greenhouse_id: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, doc="pending | reviewed | unknown | failed")
    verdict: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    confidence: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    evidence_refs: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)
    evidence: Mapped[Optional[dict[str, Any]]] = mapped_column(
        JSON, nullable=True, doc="The exact evidence pack sent (summaries only)")
    evidence_hash: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True,
        doc="llm.types.evidence_hash(pack.to_json()), repeats included; skips a duplicate run")
    raw_output: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, doc="Raw model output kept when validation failed")
    unknown_reason: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    error: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    provider: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    model: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    prompt_version: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    input_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    requested_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
        doc="When the review was first requested; set when the row is created, never overwritten "
            "(ADR-085 section 6, D8)")
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=func.now(),
        onupdate=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'reviewed', 'unknown', 'failed')",
            name="ck_episode_ai_reviews_status",
        ),
        CheckConstraint(
            "verdict IS NULL OR verdict IN ('plausible_fault', 'likely_false_alarm', 'cannot_tell')",
            name="ck_episode_ai_reviews_verdict",
        ),
        CheckConstraint(
            "confidence IS NULL OR confidence IN ('low', 'medium', 'high')",
            name="ck_episode_ai_reviews_confidence",
        ),
        Index("ix_episode_ai_reviews_tenant_gh", "tenant_id", "greenhouse_id"),
    )

    def __repr__(self) -> str:
        return f"<EpisodeAiReview(episode_id={self.episode_id!r}, status={self.status!r})>"


class EpisodeVerdict(Base):
    """Operator verdict on one persisted upload ``anomaly_episodes`` row (ADR-040 section 2.3).

    One row per episode; a second verdict overwrites the first (``created_at``
    stays). Deleted with its episode. The row stores the label only: it feeds
    no learner and touches no ``Incident`` (ADR-040 section 2.6).

    Migrations: 038_episode_verdicts.py (table), 045_episode_verdicts_unclear.py
    (third value ``unclear``, ADR-077 D3).
    """

    __tablename__ = "episode_verdicts"

    episode_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("anomaly_episodes.id", ondelete="CASCADE"), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    greenhouse_id: Mapped[str] = mapped_column(String(255), nullable=False)
    verdict: Mapped[str] = mapped_column(
        String(32), nullable=False, doc="confirmed_anomaly | false_positive | unclear")
    operator_id: Mapped[str] = mapped_column(String(255), nullable=False)
    operator_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    pattern_type_observed: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    actual_root_cause: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=func.now(),
        onupdate=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "verdict IN ('confirmed_anomaly', 'false_positive', 'unclear')",
            name="ck_episode_verdicts_verdict",
        ),
        Index("ix_episode_verdicts_tenant_gh", "tenant_id", "greenhouse_id"),
    )

    def __repr__(self) -> str:
        return f"<EpisodeVerdict(episode_id={self.episode_id!r}, verdict={self.verdict!r})>"


class LlmDailyUsage(Base):
    """Per-tenant count of LLM provider calls for one day (ADR-031 section 4).

    One row per (tenant_id, day). ``day`` is the UTC date of the call. The
    counter is raised atomically by ``src/api/services/llm/usage.py``
    (``reserve_call``) and only up to the tenant's daily cap.

    Migration: 037_llm_daily_usage.py
    """

    __tablename__ = "llm_daily_usage"

    tenant_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    day: Mapped[datetime.date] = mapped_column(Date, primary_key=True, doc="UTC date")
    calls: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0")

    def __repr__(self) -> str:
        return (
            f"<LlmDailyUsage(tenant_id={self.tenant_id!r}, day={self.day!r}, "
            f"calls={self.calls!r})>"
        )


class DriftWatchFeedback(Base):
    """Operator label on a drift episode (ADR-013 §4).

    Keyed on the episode's natural key, NOT ``episode_id`` or a foreign key to
    ``drift_watch_episodes``: ``backfill_drift_watch`` deletes and recreates
    episode rows, and a label must survive that. Backfill never deletes this table; only the
    operator ``DELETE /api/drift-watch/feedback`` route removes a single label.

    Migration: 031_drift_alert_policy.py
    """

    __tablename__ = "drift_watch_feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    greenhouse_id: Mapped[str] = mapped_column(
        String(255), nullable=False, default="default"
    )
    input_id: Mapped[str] = mapped_column(String(255), nullable=False)
    direction: Mapped[str] = mapped_column(String(4), nullable=False)
    first_detected_ts: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    # "confirmed_drift" | "false_alarm"
    label: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=func.now(),
        server_default=func.now(),
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "greenhouse_id",
            "input_id",
            "direction",
            "first_detected_ts",
            name="uq_drift_watch_feedback_natural_key",
        ),
        CheckConstraint(
            "label IN ('confirmed_drift', 'false_alarm')",
            name="ck_drift_watch_feedback_label",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<DriftWatchFeedback(tenant_id={self.tenant_id!r},"
            f" input_id={self.input_id!r}, direction={self.direction!r},"
            f" first_detected_ts={self.first_detected_ts!r},"
            f" label={self.label!r})>"
        )


class LiveScopeState(Base):
    """Operator-chosen desired state for one live (tenant, greenhouse) scope.

    Why this table exists
    ---------------------
    Before it, the only record that an operator had pressed "Go Live" was
    :class:`~src.live.runtime.LiveRuntime`'s in-process task map plus the
    ``_suppressed_scopes`` set in :mod:`src.live.scope_control`.  Both die with
    the uvicorn process, so every redeploy silently returned every scope to
    idle with no resume and no signal.  Persisting the operator's intent lets
    the API restore it on boot.

    This is **desired** state, not observed state.  ``live`` means "the
    operator wants connectors running for this scope"; it does not mean they
    are running right now, and it says nothing about whether data is actually
    arriving (see the freshness fields on ``GET /api/live/status`` for that).

    ``LIVE_AUTOSTART_ENABLED=false`` semantics are preserved: a scope with no
    row here, or a row saying ``paused``, never starts on its own.  Only an
    explicit ``POST /api/live/resume`` writes ``live``.
    """

    __tablename__ = "live_scope_state"

    # Column values for desired_state. Mirrored by the CheckConstraint below
    # and by src.api.services.live_scope_state_service.
    DESIRED_LIVE: ClassVar[str] = "live"
    DESIRED_PAUSED: ClassVar[str] = "paused"

    tenant_id: Mapped[str] = mapped_column(
        String(255),
        primary_key=True,
        doc="Multi-tenant customer identifier",
    )
    greenhouse_id: Mapped[str] = mapped_column(
        String(255),
        primary_key=True,
        doc="Greenhouse zone identifier",
    )
    desired_state: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        doc="Operator intent: 'live' (resume on boot) or 'paused' (stay idle)",
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=func.now(),
        server_default=func.now(),
        onupdate=func.now(),
        doc="When the operator last changed this scope's desired state",
    )

    __table_args__ = (
        CheckConstraint(
            "desired_state IN ('live', 'paused')",
            name="ck_live_scope_state_desired_state",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<LiveScopeState(tenant_id={self.tenant_id!r},"
            f" greenhouse_id={self.greenhouse_id!r},"
            f" desired_state={self.desired_state!r})>"
        )


class DriftWatchInput(Base):
    """Per-tenant/greenhouse/input row storing drift-watch spec, calibration and state.

    One row per (tenant_id, greenhouse_id, input_id) triple.  Created when the
    drift-watch shadow service first encounters a spec; updated on every upload
    that provides enough history to calibrate or score.

    Migration: 030_add_drift_watch_tables.py
    """

    __tablename__ = "drift_watch_inputs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    greenhouse_id: Mapped[str] = mapped_column(
        String(255), nullable=False, default="default"
    )
    input_id: Mapped[str] = mapped_column(String(255), nullable=False)
    # JSON-serialised DriftInputSpec (via spec.to_dict()-equivalent dict).
    spec_json: Mapped[str] = mapped_column(Text, nullable=False)
    # JSON-serialised CalibrationResult.to_dict().  NULL until calibrated.
    calibration_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # JSON-serialised DriftInputState.to_dict().  NULL until calibrated.
    state_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # "uncalibrated" | "armed" | "shadow" | "derived"
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="uncalibrated"
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=func.now(),
        server_default=func.now(),
    )
    # ADR-013 §3: "off" | "eligible" | "enabled" | "suspended". Separate from
    # ``status`` (calibration meaning). Migration 031.
    alert_state: Mapped[str] = mapped_column(
        String(16), nullable=False, default="off", server_default="off"
    )
    alert_state_reason: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True
    )
    alert_state_changed_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "greenhouse_id",
            "input_id",
            name="uq_drift_watch_inputs_tenant_gh_input",
        ),
        Index("ix_drift_watch_inputs_tenant_gh", "tenant_id", "greenhouse_id"),
    )

    def __repr__(self) -> str:
        return (
            f"<DriftWatchInput(tenant_id={self.tenant_id!r},"
            f" greenhouse_id={self.greenhouse_id!r},"
            f" input_id={self.input_id!r},"
            f" status={self.status!r})>"
        )


class DriftWatchEpisode(Base):
    """One drift episode detected by the shadow drift-watch service.

    Upserted on each update: the same episode_id updates ``last_confirmed_ts``
    and ``peak_statistic`` in place so a re-upload of the same data does not
    create duplicates.  New episodes insert a fresh row.

    Migration: 030_add_drift_watch_tables.py
    """

    __tablename__ = "drift_watch_episodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    greenhouse_id: Mapped[str] = mapped_column(
        String(255), nullable=False, default="default"
    )
    input_id: Mapped[str] = mapped_column(String(255), nullable=False)
    # Stable ID generated by DriftWatch.update (e.g. "temp_paired_3").
    episode_id: Mapped[str] = mapped_column(String(255), nullable=False)
    target_channel: Mapped[str] = mapped_column(String(255), nullable=False)
    # "+" or "-"
    direction: Mapped[str] = mapped_column(String(4), nullable=False)
    first_detected_ts: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    last_confirmed_ts: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    onset_estimate_ts: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Estimated offset in native sensor units (from DriftEpisode.current_offset_native).
    offset_estimate: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    peak_statistic: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # ADR-013 §5 robust offset (signed, native units). NULL for rows stored
    # before migration 031.
    offset_robust: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # ADR-013 §6: detector that withheld the alert (e.g. "stuck_fault").
    suppressed_by: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True
    )
    # Status of the drift input (armed/shadow/derived) at first detection.
    input_status_at_detection: Mapped[str] = mapped_column(
        String(32), nullable=False
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=func.now(),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=func.now(),
        server_default=func.now(),
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "greenhouse_id",
            "input_id",
            "episode_id",
            name="uq_drift_watch_episodes_tenant_gh_input_episode",
        ),
        Index("ix_drift_watch_episodes_tenant_gh", "tenant_id", "greenhouse_id"),
    )

    def __repr__(self) -> str:
        return (
            f"<DriftWatchEpisode(tenant_id={self.tenant_id!r},"
            f" greenhouse_id={self.greenhouse_id!r},"
            f" input_id={self.input_id!r},"
            f" episode_id={self.episode_id!r},"
            f" direction={self.direction!r})>"
        )


# ADR-026 section 1: status vocabulary of a site channel and the triggers that
# write a status-change event. Migration 036 hard-codes the same literals.
SITE_CHANNEL_STATUSES = (
    "measured",
    "placeholder",
    "flatlined",
    "sparse",
    "duplicate",
    "derived",
    "imputed",
    "unclassified",
    "absent",
    "calibrating",
    "suspect",
)
SITE_CHANNEL_EVENT_TRIGGERS = ("upload", "live_connect", "daily", "operator")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class SiteChannel(Base):
    """One channel of one greenhouse site: its role, units and current status.

    Primary key is (tenant_id, greenhouse_id, channel_key). ``declared_by``
    says whether the adapter or an operator set the classification.

    Migration: 036_site_channels.py (ADR-026 section 1, ADR-016 section 2.3)
    """

    __tablename__ = "site_channels"

    tenant_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    greenhouse_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    channel_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    role: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unclassified", server_default="unclassified"
    )
    quantity: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    unit: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    location: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    vendor_field: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    declared_by: Mapped[str] = mapped_column(
        String(16), nullable=False, default="adapter", server_default="adapter"
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    status_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    metrics: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    first_seen: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_seen: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    calibrated_from: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    calibrated_to: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    operator_override: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=func.now(), server_default=func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=func.now(), server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            _in_list("declared_by", ("adapter", "operator")),
            name="ck_site_channels_declared_by",
        ),
        CheckConstraint(
            _in_list("status", SITE_CHANNEL_STATUSES),
            name="ck_site_channels_status",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<SiteChannel(tenant_id={self.tenant_id!r},"
            f" greenhouse_id={self.greenhouse_id!r},"
            f" channel_key={self.channel_key!r},"
            f" status={self.status!r})>"
        )


class SiteChannelEvent(Base):
    """One status change of a site channel. Deleted with its channel (CASCADE).

    Migration: 036_site_channels.py (ADR-026 section 1, ADR-016 section 2.3)
    """

    __tablename__ = "site_channel_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    greenhouse_id: Mapped[str] = mapped_column(String(255), nullable=False)
    channel_key: Mapped[str] = mapped_column(String(255), nullable=False)
    old_status: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    new_status: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    trigger: Mapped[str] = mapped_column(String(16), nullable=False)
    occurred_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=func.now(), server_default=func.now()
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "greenhouse_id", "channel_key"],
            [
                "site_channels.tenant_id",
                "site_channels.greenhouse_id",
                "site_channels.channel_key",
            ],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            _in_list("trigger", SITE_CHANNEL_EVENT_TRIGGERS),
            name="ck_site_channel_events_trigger",
        ),
        Index(
            "ix_site_channel_events_tenant_gh_occurred",
            "tenant_id",
            "greenhouse_id",
            "occurred_at",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<SiteChannelEvent(tenant_id={self.tenant_id!r},"
            f" greenhouse_id={self.greenhouse_id!r},"
            f" channel_key={self.channel_key!r},"
            f" {self.old_status!r}->{self.new_status!r})>"
        )


# ADR-041 section 5.7: status vocabulary of an F2 channel-mapping run and of
# one proposal. Migration 040 hard-codes the same literals.
CHANNEL_MAPPING_RUN_STATUSES = ("pending", "done", "unknown", "failed")
CHANNEL_MAPPING_PROPOSAL_STATUSES = (
    "proposed",
    "unknown",
    "confirmed",
    "rejected",
    "superseded",
)


class ChannelMappingRun(Base):
    """One F2 "suggest roles" run: one provider call for a set of channels.

    ``status`` is one of ``CHANNEL_MAPPING_RUN_STATUSES``; ``done`` means a
    structurally valid answer, which may still contain unknown proposals.
    ``channel_keys`` are the targets at request time, ``evidence`` the exact
    pack sent; ``raw_output`` is kept only when the whole run is ungrounded.
    The row is committed before its ``LlmMapMessage`` is published.

    Migration: 040_channel_mapping.py (ADR-041 sections 5.1 and 5.7)
    Migration: 041_channel_mapping_runs_pending_index.py (partial index for the
    stale-run reaper, ADR-060 D2)
    """

    __tablename__ = "channel_mapping_runs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: uuid.uuid4().hex
    )
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    greenhouse_id: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    requested_by: Mapped[str] = mapped_column(String(255), nullable=False)
    channel_keys: Mapped[Any] = mapped_column(JSON, nullable=False)
    evidence: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    evidence_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    raw_output: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    unknown_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    error: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    provider: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    model: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    prompt_version: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    input_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=func.now(), server_default=func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=func.now(),
        server_default=func.now(),
        onupdate=func.now(),
    )

    __table_args__ = (
        CheckConstraint(
            _in_list("status", CHANNEL_MAPPING_RUN_STATUSES),
            name="ck_channel_mapping_runs_status",
        ),
        Index(
            "ix_channel_mapping_runs_tenant_gh_created",
            "tenant_id",
            "greenhouse_id",
            "created_at",
        ),
        Index(
            "ix_channel_mapping_runs_pending_tenant_created",
            "tenant_id",
            "created_at",
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<ChannelMappingRun(id={self.id!r}, tenant_id={self.tenant_id!r},"
            f" greenhouse_id={self.greenhouse_id!r}, status={self.status!r})>"
        )


class ChannelMappingProposal(Base):
    """One proposed role for one channel in one F2 run. Deleted with its run (CASCADE).

    Unique on (run_id, channel_key). ``status`` is one of
    ``CHANNEL_MAPPING_PROPOSAL_STATUSES``; ``confidence`` is NULL or one of
    low / medium / high. There is no FK to ``site_channels``: a proposal is a
    historical record and must outlive a channel's re-declaration.

    Migration: 040_channel_mapping.py (ADR-041 section 5.7)
    """

    __tablename__ = "channel_mapping_proposals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("channel_mapping_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    greenhouse_id: Mapped[str] = mapped_column(String(255), nullable=False)
    channel_key: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    role: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    quantity: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    unit: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    location: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    confidence: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    evidence_refs: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    unknown_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    decided_by: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    decided_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=func.now(), server_default=func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=func.now(),
        server_default=func.now(),
        onupdate=func.now(),
    )

    __table_args__ = (
        UniqueConstraint(
            "run_id", "channel_key", name="uq_channel_mapping_proposals_run_channel"
        ),
        CheckConstraint(
            _in_list("status", CHANNEL_MAPPING_PROPOSAL_STATUSES),
            name="ck_channel_mapping_proposals_status",
        ),
        CheckConstraint(
            "confidence IS NULL OR " + _in_list("confidence", ("low", "medium", "high")),
            name="ck_channel_mapping_proposals_confidence",
        ),
        Index(
            "ix_channel_mapping_proposals_tenant_gh_key_created",
            "tenant_id",
            "greenhouse_id",
            "channel_key",
            "created_at",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<ChannelMappingProposal(id={self.id!r}, run_id={self.run_id!r},"
            f" channel_key={self.channel_key!r}, status={self.status!r})>"
        )


# ADR-030 section 5: lifecycle states of a site detector, the episode modes and
# the triggers of a detection run. The states equal
# src.models.site_detection.contracts.STATES (pinned by a test); migration 039
# hard-codes the same literals.
SITE_DETECTOR_STATES = ("inactive", "calibrating", "shadow", "alerting", "suspended")
SITE_DETECTOR_EPISODE_MODES = ("shadow", "alert")
SITE_DETECTOR_EPISODE_TRIGGERS = ("upload", "timer")

_SITE_DETECTOR_KEY = ("tenant_id", "greenhouse_id", "detector_id", "binding_key")


class SiteDetector(Base):
    """State of one site detector on one channel binding of one greenhouse.

    Primary key is (tenant_id, greenhouse_id, detector_id, binding_key).
    ``state`` is one of ``SITE_DETECTOR_STATES``; ``params`` (learned at
    calibration), ``channels`` and ``budget`` are JSON values, never pickled
    or binary (ADR-030 section 5). ``evaluated_to`` is the end of the last
    span the detector ran on.

    Migration: 039_site_detectors.py (ADR-030 section 5)
    """

    __tablename__ = "site_detectors"

    tenant_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    greenhouse_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    detector_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    binding_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    channels: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    state_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    params: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    calibrated_from: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    calibrated_to: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    clean_weeks_used: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    budget: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    evaluated_to: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=func.now(), server_default=func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=func.now(), server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            _in_list("state", SITE_DETECTOR_STATES),
            name="ck_site_detectors_state",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<SiteDetector(tenant_id={self.tenant_id!r},"
            f" greenhouse_id={self.greenhouse_id!r},"
            f" detector_id={self.detector_id!r},"
            f" binding_key={self.binding_key!r}, state={self.state!r})>"
        )


class SiteDetectorEvent(Base):
    """One state change of a site detector. Deleted with its detector (CASCADE).

    ``old_state`` is NULL on the first event of a detector.

    Migration: 039_site_detectors.py (ADR-030 section 5)
    """

    __tablename__ = "site_detector_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    greenhouse_id: Mapped[str] = mapped_column(String(255), nullable=False)
    detector_id: Mapped[str] = mapped_column(String(64), nullable=False)
    binding_key: Mapped[str] = mapped_column(String(255), nullable=False)
    old_state: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    new_state: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=func.now(), server_default=func.now()
    )

    __table_args__ = (
        ForeignKeyConstraint(
            list(_SITE_DETECTOR_KEY),
            [f"site_detectors.{c}" for c in _SITE_DETECTOR_KEY],
            ondelete="CASCADE",
        ),
        Index(
            "ix_site_detector_events_tenant_gh_occurred",
            "tenant_id",
            "greenhouse_id",
            "occurred_at",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<SiteDetectorEvent(tenant_id={self.tenant_id!r},"
            f" greenhouse_id={self.greenhouse_id!r},"
            f" detector_id={self.detector_id!r},"
            f" binding_key={self.binding_key!r},"
            f" {self.old_state!r}->{self.new_state!r})>"
        )


class SiteDetectorMute(Base):
    """An operator's mute of one detector kind at one greenhouse.

    Primary key is (tenant_id, greenhouse_id, detector_id). A row exists only
    while the kind is muted; unmuting deletes it. A muted kind runs in shadow
    exactly as if its ``SITE_DETECTOR_ALERTING_ENABLED`` switch were off: a
    mute can only take alerting away, never turn it on. ``muted_by`` is the
    operator id of the request that muted it.

    Migration: 044_site_detector_mutes.py
    """

    __tablename__ = "site_detector_mutes"

    tenant_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    greenhouse_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    detector_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    muted_by: Mapped[str] = mapped_column(String(255), nullable=False)
    muted_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=func.now(), server_default=func.now()
    )

    def __repr__(self) -> str:
        return (
            f"<SiteDetectorMute(tenant_id={self.tenant_id!r},"
            f" greenhouse_id={self.greenhouse_id!r},"
            f" detector_id={self.detector_id!r}, muted_by={self.muted_by!r})>"
        )


# The kinds a greenhouse regime period can have (ADR-107 D1, D4).
GREENHOUSE_REGIME_KINDS = ("empty", "no_crop")


class GreenhouseRegimePeriod(Base):
    """Dates one greenhouse is marked 'empty' or 'no_crop' (ADR-107 D1, D2).

    A period covers whole UTC days from ``start_date`` to ``end_date``, both
    inclusive; a NULL ``end_date`` is an open period with no end. Periods of
    one greenhouse must not overlap: the API refuses an overlap
    (``src/api/services/regime_periods.py``); the database does not.

    Migration: 048_greenhouse_regime_periods.py
    """

    __tablename__ = "greenhouse_regime_periods"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    greenhouse_id: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    start_date: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    end_date: Mapped[Optional[datetime.date]] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.datetime.now(datetime.timezone.utc),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.datetime.now(datetime.timezone.utc),
        server_default=func.now(),
    )

    __table_args__ = (
        CheckConstraint(
            "kind IN ('empty', 'no_crop')", name="ck_greenhouse_regime_periods_kind"
        ),
        CheckConstraint(
            "end_date IS NULL OR end_date >= start_date",
            name="ck_greenhouse_regime_periods_dates",
        ),
        Index(
            "ix_greenhouse_regime_periods_scope", "tenant_id", "greenhouse_id", "start_date"
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<GreenhouseRegimePeriod(id={self.id!r}, tenant_id={self.tenant_id!r},"
            f" greenhouse_id={self.greenhouse_id!r}, kind={self.kind!r},"
            f" start_date={self.start_date!r}, end_date={self.end_date!r})>"
        )


class CalibrationScreenSpan(Base):
    """One span the upload's rolling-z rule flagged, kept as a calibration screen.

    ADR-101 section 11.7.9. The rolling-z rule has two jobs: it alerts, and
    every week it flags is kept out of the clean weeks the site detectors
    calibrate on. The alerts can be narrowed by
    ``src.config.ROLLING_Z_ALERT_COLUMNS``; the weeks must stay. So the upload
    writes the spans of ALL its statistical high rows (every column, after the
    fault-window and pair suppressions) here, and condition (e) of
    ``site_detection_data._blocked_weeks`` reads them. No other reader.

    One row per (scope, source, channel, onset); a re-upload rewrites
    ``end_ts``. ``source`` is ``'rolling_z'`` for the upload writer
    (``src/api/services/calibration_screen.py``).

    Migration: 049_calibration_screen_spans.py
    """

    __tablename__ = "calibration_screen_spans"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=_generate_uuid
    )
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    greenhouse_id: Mapped[str] = mapped_column(String(255), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    channel: Mapped[str] = mapped_column(String(255), nullable=False)
    onset_ts: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    end_ts: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.datetime.now(datetime.timezone.utc),
        server_default=func.now(),
    )

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "greenhouse_id", "source", "channel", "onset_ts",
            name="uq_calibration_screen_spans_scope_source_channel_onset",
        ),
        Index(
            "ix_calibration_screen_spans_scope_onset",
            "tenant_id", "greenhouse_id", "onset_ts",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<CalibrationScreenSpan(id={self.id!r}, tenant_id={self.tenant_id!r},"
            f" greenhouse_id={self.greenhouse_id!r}, channel={self.channel!r},"
            f" onset_ts={self.onset_ts!r}, end_ts={self.end_ts!r})>"
        )


class SiteDetectorEpisode(Base):
    """One episode a site detector found on one binding of one greenhouse.

    Unique on (tenant_id, greenhouse_id, detector_id, binding_key, onset_ts):
    a re-run over the same span updates the row instead of adding one.
    ``mode`` ('shadow' or 'alert') is fixed when the row is first written;
    ``trigger`` says whether an upload or the timer ran the detector.
    ``anomaly_episode_id`` links an alert-mode episode to its
    ``anomaly_episodes`` row once one exists. ``evidence`` is a JSON value of
    aggregates only (ADR-030 section 4).

    Migration: 039_site_detectors.py (ADR-030 section 5)
    Index ix_site_detector_episodes_tenant_gh_episode: migration 046 (ADR-085 section 11).
    """

    __tablename__ = "site_detector_episodes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    tenant_id: Mapped[str] = mapped_column(String(255), nullable=False)
    greenhouse_id: Mapped[str] = mapped_column(String(255), nullable=False)
    detector_id: Mapped[str] = mapped_column(String(64), nullable=False)
    binding_key: Mapped[str] = mapped_column(String(255), nullable=False)
    channel: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    channels: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    mode: Mapped[str] = mapped_column(String(8), nullable=False)
    onset_ts: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    detected_ts: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    end_ts: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_ongoing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    evidence: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    trigger: Mapped[str] = mapped_column(String(8), nullable=False)
    anomaly_episode_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=func.now(), server_default=func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=func.now(), server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            *_SITE_DETECTOR_KEY,
            "onset_ts",
            name="uq_site_detector_episodes_key_onset",
        ),
        CheckConstraint(
            _in_list("mode", SITE_DETECTOR_EPISODE_MODES),
            name="ck_site_detector_episodes_mode",
        ),
        CheckConstraint(
            _in_list("trigger", SITE_DETECTOR_EPISODE_TRIGGERS),
            name="ck_site_detector_episodes_trigger",
        ),
        Index(
            "ix_site_detector_episodes_tenant_gh_onset",
            "tenant_id",
            "greenhouse_id",
            "onset_ts",
        ),
        Index(
            "ix_site_detector_episodes_tenant_gh_episode",
            "tenant_id",
            "greenhouse_id",
            "anomaly_episode_id",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<SiteDetectorEpisode(id={self.id!r}, tenant_id={self.tenant_id!r},"
            f" greenhouse_id={self.greenhouse_id!r},"
            f" detector_id={self.detector_id!r},"
            f" binding_key={self.binding_key!r}, mode={self.mode!r})>"
        )


# Dimension of the knowledge-base embedding (ADR-066 section 7). A module
# constant, not in src/config.py: it describes this table's column, and the
# migration 042_kb_chunks.py hard-codes the same value.
KB_EMBEDDING_DIM = 1024


class KbChunk(Base):
    """One chunk of the agronomist knowledge base (ADR-066 section 6.2).

    Shared chunks have tenant_id and greenhouse_id NULL; per-site chunks carry
    both or the tenant only (no greenhouse without a tenant). ``scope_key`` is
    derived by ingest ('shared', 't:<tenant>' or 't:<tenant>|g:<greenhouse>')
    and is unique together with ``chunk_id``: a unique index over the nullable
    tenant columns would let two shared rows share a chunk_id. ``embedding``
    is pgvector Vector(KB_EMBEDDING_DIM) on PostgreSQL, JSON elsewhere, and
    may be NULL. No vector index: search is exact (ADR-066 section 5.3).

    Migration: 042_kb_chunks.py
    """

    __tablename__ = "kb_chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_generate_uuid)
    scope_key: Mapped[str] = mapped_column(String(520), nullable=False)
    chunk_id: Mapped[str] = mapped_column(String(255), nullable=False)
    tenant_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    greenhouse_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    collection: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    licence: Mapped[str] = mapped_column(String(64), nullable=False)
    licence_status: Mapped[str] = mapped_column(
        String(16), nullable=False, doc="unchecked | checked")
    text_origin: Mapped[str] = mapped_column(String(16), nullable=False)
    language: Mapped[str] = mapped_column(String(8), nullable=False)
    crop: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    stage: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    detector: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    sensor_type: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    review_status: Mapped[str] = mapped_column(
        String(16), nullable=False, doc="unreviewed | reviewed | rejected")
    reviewed_by: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    review_date: Mapped[Optional[datetime.date]] = mapped_column(Date, nullable=True)
    stale_review: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa_expression.false())
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    text_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    reviewed_text_hash: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True,
        doc="text_hash a review-page decision was made on (migration 043_kb_chunk_reviews.py)")
    embedding: Mapped[Optional[List[float]]] = mapped_column(
        EmbeddingType(KB_EMBEDDING_DIM), nullable=True)
    embedding_model: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    source_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    retired_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=func.now(), server_default=func.now())
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=func.now(), server_default=func.now(),
        onupdate=func.now())

    __table_args__ = (
        CheckConstraint(
            "review_status IN ('unreviewed', 'reviewed', 'rejected')",
            name="ck_kb_chunks_review_status",
        ),
        CheckConstraint(
            "review_status <> 'reviewed' OR (reviewed_by IS NOT NULL AND review_date IS NOT NULL)",
            name="ck_kb_chunks_reviewed_has_reviewer",
        ),
        CheckConstraint("length(source) > 0", name="ck_kb_chunks_source_not_empty"),
        CheckConstraint(
            "licence_status IN ('unchecked', 'checked')",
            name="ck_kb_chunks_licence_status",
        ),
        CheckConstraint(
            "greenhouse_id IS NULL OR tenant_id IS NOT NULL",
            name="ck_kb_chunks_greenhouse_needs_tenant",
        ),
        Index("uq_kb_chunks_scope_chunk", "scope_key", "chunk_id", unique=True),
        Index("ix_kb_chunks_collection_detector", "collection", "detector"),
        Index("ix_kb_chunks_tenant_gh", "tenant_id", "greenhouse_id"),
    )

    def __repr__(self) -> str:
        return (
            f"<KbChunk(id={self.id!r}, scope_key={self.scope_key!r},"
            f" chunk_id={self.chunk_id!r}, review_status={self.review_status!r})>"
        )


class KbChunkReview(Base):
    """One review decision on a knowledge-base chunk (ADR-066 section 15.3).

    Append-only: one row per approve or reject made on the review page and per
    ``ingest_reset`` an ingest makes when a decided text changed (section 15.4).
    No code updates or deletes a row of this table. ``chunk_row_id`` points at
    ``kb_chunks.id`` without an ON DELETE action: kb_chunks rows are retired,
    never deleted.

    Migration: 043_kb_chunk_reviews.py
    """

    __tablename__ = "kb_chunk_reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_generate_uuid)
    chunk_row_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("kb_chunks.id"), nullable=False)
    scope_key: Mapped[str] = mapped_column(String(520), nullable=False)
    chunk_id: Mapped[str] = mapped_column(String(255), nullable=False)
    chunk_version: Mapped[int] = mapped_column(Integer, nullable=False)
    text_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(
        String(16), nullable=False, doc="approve | reject | ingest_reset")
    previous_status: Mapped[str] = mapped_column(String(16), nullable=False)
    new_status: Mapped[str] = mapped_column(String(16), nullable=False)
    reviewer_id: Mapped[str] = mapped_column(String(255), nullable=False)
    credential_key_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    credential_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=func.now(), server_default=func.now())

    __table_args__ = (
        CheckConstraint(
            "action IN ('approve', 'reject', 'ingest_reset')",
            name="ck_kb_chunk_reviews_action",
        ),
        Index("ix_kb_chunk_reviews_chunk", "chunk_row_id", "created_at"),
    )

    def __repr__(self) -> str:
        return (
            f"<KbChunkReview(id={self.id!r}, chunk_row_id={self.chunk_row_id!r},"
            f" action={self.action!r}, reviewer_id={self.reviewer_id!r})>"
        )

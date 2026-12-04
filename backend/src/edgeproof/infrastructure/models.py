"""SQLAlchemy persistence models for the isolated SRE simulator."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Base class shared by simulator persistence entities."""


class Service(Base):
    """One of the three simulated microservices."""

    __tablename__ = "services"
    __table_args__ = (
        CheckConstraint("name IN ('Authentication', 'Payment', 'Order')", name="ck_service_name"),
        CheckConstraint("status IN ('healthy', 'degraded', 'down')", name="ck_service_status"),
        CheckConstraint("replicas BETWEEN 0 AND 10", name="ck_service_replicas"),
        CheckConstraint("restart_count >= 0", name="ck_service_restart_count"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="healthy")
    replicas: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    restart_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    current_version: Mapped[str] = mapped_column(String(40), nullable=False)

    deployments: Mapped[list[Deployment]] = relationship(back_populates="service")
    incidents: Mapped[list[Incident]] = relationship(back_populates="service")
    alerts: Mapped[list[Alert]] = relationship(back_populates="service")
    log_events: Mapped[list[LogEvent]] = relationship(back_populates="service")
    metric_snapshots: Mapped[list[MetricSnapshot]] = relationship(back_populates="service")
    runbooks: Mapped[list[Runbook]] = relationship(back_populates="service")
    outgoing_dependencies: Mapped[list[ServiceDependency]] = relationship(
        foreign_keys="ServiceDependency.source_service_id", back_populates="source"
    )
    incoming_dependencies: Mapped[list[ServiceDependency]] = relationship(
        foreign_keys="ServiceDependency.target_service_id", back_populates="target"
    )


class ServiceDependency(Base):
    """A directed dependency between two simulated services."""

    __tablename__ = "service_dependencies"
    __table_args__ = (
        CheckConstraint("source_service_id != target_service_id", name="ck_dependency_not_self"),
        UniqueConstraint("source_service_id", "target_service_id", name="uq_service_dependency"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source_service_id: Mapped[int] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"), nullable=False
    )
    target_service_id: Mapped[int] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"), nullable=False
    )
    critical: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    source: Mapped[Service] = relationship(
        foreign_keys=[source_service_id], back_populates="outgoing_dependencies"
    )
    target: Mapped[Service] = relationship(
        foreign_keys=[target_service_id], back_populates="incoming_dependencies"
    )


class Deployment(Base):
    """A deployment record whose effects exist only inside the simulator."""

    __tablename__ = "deployments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('succeeded', 'failed', 'rolled_back')", name="ck_deployment_status"
        ),
        UniqueConstraint("service_id", "version", name="uq_deployment_service_version"),
        Index(
            "uq_deployment_one_current_per_service",
            "service_id",
            unique=True,
            sqlite_where=text("is_current = 1"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"))
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    deployed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(String(200))

    service: Mapped[Service] = relationship(back_populates="deployments")


class User(Base):
    """Synthetic simulator identity; IPs use documentation-only address ranges."""

    __tablename__ = "simulated_users"
    __table_args__ = (
        CheckConstraint("role IN ('operator', 'customer', 'suspicious')", name="ck_user_role"),
        CheckConstraint("failed_login_count >= 0", name="ck_user_failed_login_count"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    ip_address: Mapped[str] = mapped_column(String(45), unique=True, nullable=False)
    is_suspicious: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_blocked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    failed_login_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Incident(Base):
    """Simulated incident and its constrained lifecycle."""

    __tablename__ = "incidents"
    __table_args__ = (
        CheckConstraint(
            "scenario_type IN ('high_5xx_rate', 'increased_latency', "
            "'database_connection_exhaustion', 'failed_deployment', 'memory_pressure', "
            "'authentication_failures', 'suspicious_access_attempts', 'rate_limit_spikes')",
            name="ck_incident_scenario_type",
        ),
        CheckConstraint(
            "severity IN ('low', 'medium', 'high', 'critical')", name="ck_incident_severity"
        ),
        CheckConstraint(
            "status IN ('open', 'investigating', 'resolved')", name="ck_incident_status"
        ),
        CheckConstraint("seed >= 0", name="ck_incident_seed"),
        UniqueConstraint("idempotency_key", name="uq_incident_idempotency"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    scenario_type: Mapped[str] = mapped_column(String(48), nullable=False)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(12), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="RESTRICT"))
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    service: Mapped[Service] = relationship(back_populates="incidents")
    alerts: Mapped[list[Alert]] = relationship(back_populates="incident")
    log_events: Mapped[list[LogEvent]] = relationship(back_populates="incident")
    metric_snapshots: Mapped[list[MetricSnapshot]] = relationship(back_populates="incident")
    actions: Mapped[list[SimulatedAction]] = relationship(back_populates="incident")


class Alert(Base):
    """Synthetic alert associated with a service and incident."""

    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint(
            "severity IN ('low', 'medium', 'high', 'critical')", name="ck_alert_severity"
        ),
        CheckConstraint("status IN ('active', 'resolved')", name="ck_alert_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"))
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    severity: Mapped[str | None] = mapped_column(String(12), nullable=True)
    status: Mapped[str | None] = mapped_column(String(12), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    incident: Mapped[Incident] = relationship(back_populates="alerts")
    service: Mapped[Service] = relationship(back_populates="alerts")


class LogEvent(Base):
    """Synthetic service log entry; it never reads host or application logs."""

    __tablename__ = "log_events"
    __table_args__ = (
        CheckConstraint("level IN ('info', 'warning', 'error')", name="ck_log_event_level"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"))
    incident_id: Mapped[int | None] = mapped_column(ForeignKey("incidents.id", ondelete="SET NULL"))
    level: Mapped[str] = mapped_column(String(12), nullable=False)
    source: Mapped[str] = mapped_column(String(80), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    service: Mapped[Service] = relationship(back_populates="log_events")
    incident: Mapped[Incident | None] = relationship(back_populates="log_events")


class MetricSnapshot(Base):
    """Synthetic point-in-time service measurements."""

    __tablename__ = "metric_snapshots"
    __table_args__ = (
        CheckConstraint("error_rate BETWEEN 0 AND 1", name="ck_metric_error_rate"),
        CheckConstraint("p95_latency_ms >= 0", name="ck_metric_p95_latency"),
        CheckConstraint("db_connections >= 0", name="ck_metric_db_connections"),
        CheckConstraint("db_connection_limit > 0", name="ck_metric_db_connection_limit"),
        CheckConstraint("memory_pct BETWEEN 0 AND 100", name="ck_metric_memory_pct"),
        CheckConstraint("auth_failures_per_minute >= 0", name="ck_metric_auth_failures"),
        CheckConstraint("suspicious_accesses >= 0", name="ck_metric_suspicious_accesses"),
        CheckConstraint("rate_limit_events_per_minute >= 0", name="ck_metric_rate_limit_events"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"))
    incident_id: Mapped[int | None] = mapped_column(ForeignKey("incidents.id", ondelete="SET NULL"))
    error_rate: Mapped[float | None] = mapped_column(nullable=True, default=0.01)
    p95_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True, default=250)
    db_connections: Mapped[int | None] = mapped_column(Integer, nullable=True, default=12)
    db_connection_limit: Mapped[int | None] = mapped_column(Integer, nullable=True, default=100)
    memory_pct: Mapped[float | None] = mapped_column(nullable=True, default=48.0)
    auth_failures_per_minute: Mapped[int | None] = mapped_column(Integer, nullable=True, default=0)
    suspicious_accesses: Mapped[int | None] = mapped_column(Integer, nullable=True, default=0)
    rate_limit_events_per_minute: Mapped[int | None] = mapped_column(
        Integer, nullable=True, default=0
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    service: Mapped[Service] = relationship(back_populates="metric_snapshots")
    incident: Mapped[Incident | None] = relationship(back_populates="metric_snapshots")


class SimulatedAction(Base):
    """Append-only record of a simulated action attempt and its result."""

    __tablename__ = "simulated_actions"
    __table_args__ = (
        CheckConstraint(
            "action_type IN ('restart_service', 'rollback_deployment', "
            "'scale_simulated_replicas', 'block_simulated_ip', 'resolve_incident')",
            name="ck_simulated_action_type",
        ),
        CheckConstraint("status IN ('succeeded', 'failed')", name="ck_simulated_action_status"),
        UniqueConstraint("idempotency_key", name="uq_simulated_action_idempotency"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"))
    action_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    expected_result: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    actual_result: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    failure_reason: Mapped[str | None] = mapped_column(String(240))
    idempotency_key: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    incident: Mapped[Incident] = relationship(back_populates="actions")


class SimulatorMaintenanceEvent(Base):
    """Idempotency marker for authenticated simulator maintenance operations."""

    __tablename__ = "simulator_maintenance_events"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_maintenance_idempotency"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    operation: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(100), nullable=False)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Runbook(Base):
    """Seeded simulator-only procedure for one deterministic scenario."""

    __tablename__ = "runbooks"
    __table_args__ = (
        CheckConstraint(
            "scenario_type IN ('high_5xx_rate', 'increased_latency', "
            "'database_connection_exhaustion', 'failed_deployment', 'memory_pressure', "
            "'authentication_failures', 'suspicious_access_attempts', 'rate_limit_spikes')",
            name="ck_runbook_scenario_type",
        ),
        UniqueConstraint("scenario_type", name="uq_runbook_scenario_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"))
    scenario_type: Mapped[str] = mapped_column(String(48), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    allowed_actions: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    expected_params: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    verification: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    steps: Mapped[list[str]] = mapped_column(JSON, nullable=False)

    service: Mapped[Service] = relationship(back_populates="runbooks")


class AgentRun(Base):
    """Persistent agent investigation state, including approval pauses."""

    __tablename__ = "agent_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'awaiting_approval', 'completed', 'abstained', 'failed')",
            name="ck_agent_run_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    model_identifier: Mapped[str] = mapped_column(String(100), nullable=False)
    conversation: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    report: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    pending_tool_call: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(String(240))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    steps: Mapped[list[AgentStep]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="AgentStep.sequence"
    )


class AgentStep(Base):
    """One persisted model/tool/approval event in a complete run trajectory."""

    __tablename__ = "agent_steps"
    __table_args__ = (
        UniqueConstraint("run_id", "sequence", name="uq_agent_step_sequence"),
        CheckConstraint(
            "status IN ('succeeded', 'failed', 'rejected', 'awaiting_approval')",
            name="ck_agent_step_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"))
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    tool_name: Mapped[str] = mapped_column(String(80), nullable=False)
    arguments: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)

    run: Mapped[AgentRun] = relationship(back_populates="steps")

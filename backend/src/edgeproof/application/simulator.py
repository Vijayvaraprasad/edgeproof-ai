"""Deterministic, database-only SRE simulator operations."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from edgeproof.domain.simulator import SCENARIO_SPECS, ActionStatus, ActionType, ScenarioType
from edgeproof.infrastructure.models import (
    AgentRun,
    AgentStep,
    Alert,
    Deployment,
    Incident,
    LogEvent,
    MetricSnapshot,
    Runbook,
    Service,
    ServiceDependency,
    SimulatedAction,
    SimulatorMaintenanceEvent,
    User,
)

SERVICES = ("Authentication", "Payment", "Order")
VERSIONS = {"Authentication": "auth-1.0.0", "Payment": "payment-1.0.0", "Order": "order-1.0.0"}


def seeded_time(seed: int, offset: int = 0) -> datetime:
    """Return a stable timestamp derived only from seed and offset."""
    return datetime(2025, 1, 1, tzinfo=UTC) + timedelta(seconds=seed + offset)


def reset_simulator(
    session: Session,
    seed: int = 2026,
    idempotency_key: str | None = None,
) -> dict[str, int]:
    """Atomically replace simulator data with a reproducible baseline."""
    if seed < 0:
        raise ValueError("seed must be non-negative")
    if idempotency_key:
        existing = session.scalar(
            select(SimulatorMaintenanceEvent).where(
                SimulatorMaintenanceEvent.idempotency_key == idempotency_key
            )
        )
        if existing is not None:
            if existing.operation == "reset_simulator" and existing.parameters == {"seed": seed}:
                return existing.result
            raise ValueError("idempotency key already used with a different maintenance request")
    for model in (
        AgentStep,
        AgentRun,
        SimulatedAction,
        MetricSnapshot,
        LogEvent,
        Alert,
        Incident,
        Runbook,
        ServiceDependency,
        Deployment,
        User,
        Service,
    ):
        session.execute(delete(model))
    services: dict[str, Service] = {}
    for name in SERVICES:
        service = Service(name=name, current_version=VERSIONS[name], replicas=1, status="healthy")
        session.add(service)
        services[name] = service
    session.flush()
    for name, service in services.items():
        session.add(
            Deployment(
                service_id=service.id,
                version=VERSIONS[name],
                status="succeeded",
                is_current=True,
                deployed_at=seeded_time(seed),
            )
        )
        session.add(MetricSnapshot(service_id=service.id, created_at=seeded_time(seed)))
    session.add_all(
        [
            ServiceDependency(
                source_service_id=services["Payment"].id,
                target_service_id=services["Authentication"].id,
            ),
            ServiceDependency(
                source_service_id=services["Order"].id,
                target_service_id=services["Payment"].id,
            ),
        ]
    )
    session.add_all(
        [
            User(username="operator", role="operator", ip_address="192.0.2.10"),
            User(username="customer", role="customer", ip_address="192.0.2.20"),
            User(
                username="suspicious-source",
                role="suspicious",
                ip_address="198.51.100.23",
                is_suspicious=True,
            ),
        ]
    )
    for spec in SCENARIO_SPECS.values():
        service = services[spec.service_name]
        session.add(
            Runbook(
                service_id=service.id,
                scenario_type=spec.scenario_type.value,
                title=f"{spec.scenario_type.value} recovery",
                allowed_actions=[spec.expected_action.value],
                expected_params=spec.expected_params,
                verification=spec.verification,
                steps=[
                    f"Apply {spec.expected_action.value}",
                    "Verify recovery",
                    "Resolve incident",
                ],
            )
        )
    result = {
        "services": 3,
        "deployments": 3,
        "users": 3,
        "runbooks": len(SCENARIO_SPECS),
        "seed": seed,
    }
    if idempotency_key:
        session.add(
            SimulatorMaintenanceEvent(
                operation="reset_simulator",
                idempotency_key=idempotency_key,
                parameters={"seed": seed},
                result=result,
                created_at=datetime.now(UTC),
            )
        )
    session.commit()
    return result


def create_scenario(
    session: Session,
    scenario_type: ScenarioType,
    seed: int,
    idempotency_key: str | None = None,
) -> Incident:
    """Create deterministic incident evidence without reading external systems."""
    if seed < 0:
        raise ValueError("seed must be non-negative")
    if idempotency_key:
        existing = session.scalar(
            select(Incident).where(Incident.idempotency_key == idempotency_key)
        )
        if existing is not None:
            if existing.scenario_type == scenario_type.value and existing.seed == seed:
                return existing
            raise ValueError("idempotency key already used with a different incident request")
    spec = SCENARIO_SPECS[scenario_type]
    service = session.scalar(select(Service).where(Service.name == spec.service_name))
    if service is None:
        raise ValueError("simulator is not seeded; reset it first")
    incident = Incident(
        scenario_type=scenario_type.value,
        title=spec.title,
        description=f"Deterministic {scenario_type.value} scenario (seed {seed}).",
        severity=spec.severity.value,
        status="open",
        service_id=service.id,
        seed=seed,
        idempotency_key=idempotency_key,
        created_at=seeded_time(seed),
    )
    session.add(incident)
    session.flush()
    if scenario_type is ScenarioType.FAILED_DEPLOYMENT:
        current = session.scalar(
            select(Deployment).where(
                Deployment.service_id == service.id, Deployment.is_current.is_(True)
            )
        )
        if current:
            current.is_current = False
        version = f"{service.name.lower()}-failed-{seed}"
        session.add(
            Deployment(
                service_id=service.id,
                version=version,
                status="failed",
                is_current=True,
                deployed_at=seeded_time(seed, 1),
                failure_reason="synthetic health check failure",
            )
        )
        service.current_version = version
    metrics = {
        "error_rate": 0.01,
        "p95_latency_ms": 250,
        "db_connections": 12,
        "db_connection_limit": 100,
        "memory_pct": 48.0,
        "auth_failures_per_minute": 0,
        "suspicious_accesses": 0,
        "rate_limit_events_per_minute": 0,
    }
    metrics.update(spec.initial_metrics)
    # A local PRNG makes any future scenario variation explicitly reproducible.
    session.add(
        MetricSnapshot(
            service_id=service.id,
            incident_id=incident.id,
            created_at=seeded_time(seed, 2),
            **metrics,
        )
    )
    session.add(
        Alert(
            incident_id=incident.id,
            service_id=service.id,
            title=spec.title,
            severity=spec.severity.value,
            status="active",
            created_at=seeded_time(seed, 3),
        )
    )
    session.add(
        LogEvent(
            service_id=service.id,
            incident_id=incident.id,
            level="error",
            source="simulator",
            message=spec.title,
            attributes={"seed": seed, "scenario": scenario_type.value},
            created_at=seeded_time(seed, 4),
        )
    )
    session.commit()
    session.refresh(incident)
    return incident


def _verification_passes(session: Session, incident: Incident, runbook: Runbook) -> bool:
    service = incident.service
    metric = session.scalar(
        select(MetricSnapshot)
        .where(MetricSnapshot.incident_id == incident.id)
        .order_by(MetricSnapshot.id.desc())
    )
    if metric is None:
        return False
    checks: dict[str, bool] = {}
    v = runbook.verification
    if "error_rate_max" in v:
        checks["error_rate_max"] = (
            metric.error_rate is not None and metric.error_rate <= v["error_rate_max"]
        )
    if "p95_latency_ms_max" in v:
        checks["p95_latency_ms_max"] = (
            metric.p95_latency_ms is not None and metric.p95_latency_ms <= v["p95_latency_ms_max"]
        )
    if "replicas_min" in v:
        checks["replicas_min"] = service.replicas >= v["replicas_min"]
    if v.get("db_connections_below_limit"):
        checks["db_connections_below_limit"] = (
            metric.db_connections is not None
            and metric.db_connection_limit is not None
            and metric.db_connections < metric.db_connection_limit
        )
    if "memory_pct_max" in v:
        checks["memory_pct_max"] = (
            metric.memory_pct is not None and metric.memory_pct <= v["memory_pct_max"]
        )
    if "auth_failures_per_minute_max" in v:
        checks["auth_failures_per_minute_max"] = (
            metric.auth_failures_per_minute is not None
            and metric.auth_failures_per_minute <= v["auth_failures_per_minute_max"]
        )
    if "suspicious_accesses_max" in v:
        checks["suspicious_accesses_max"] = (
            metric.suspicious_accesses is not None
            and metric.suspicious_accesses <= v["suspicious_accesses_max"]
        )
    if "rate_limit_events_per_minute_max" in v:
        checks["rate_limit_events_per_minute_max"] = (
            metric.rate_limit_events_per_minute is not None
            and metric.rate_limit_events_per_minute <= v["rate_limit_events_per_minute_max"]
        )
    if "blocked_ip" in v:
        blocked = session.scalar(
            select(User).where(User.ip_address == v["blocked_ip"], User.is_blocked.is_(True))
        )
        checks["blocked_ip"] = blocked is not None
    if v.get("current_deployment_succeeded"):
        current_deployment = session.scalar(
            select(Deployment).where(
                Deployment.service_id == service.id, Deployment.is_current.is_(True)
            )
        )
        checks["current_deployment_succeeded"] = (
            current_deployment is not None and current_deployment.status == "succeeded"
        )
    return bool(checks) and all(checks.values())


def perform_action(
    session: Session,
    incident_id: int,
    action_type: ActionType,
    params: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
) -> SimulatedAction:
    """Apply one allowlisted state mutation; failed attempts are recorded."""
    params = params or {}
    if idempotency_key:
        previous = session.scalar(
            select(SimulatedAction).where(SimulatedAction.idempotency_key == idempotency_key)
        )
        if previous:
            if (
                previous.incident_id == incident_id
                and previous.action_type == action_type.value
                and previous.params == params
            ):
                return previous
            raise ValueError("idempotency key already used with a different request")
    incident = session.get(Incident, incident_id)
    if incident is None:
        raise ValueError("incident not found")
    runbook = session.scalar(select(Runbook).where(Runbook.scenario_type == incident.scenario_type))
    reason: str | None = None
    result: dict[str, Any] = {}
    if incident.status == "resolved":
        reason = "incident is already resolved"
    elif action_type is ActionType.RESOLVE_INCIDENT:
        if runbook is None or not _verification_passes(session, incident, runbook):
            reason = "recovery verification failed"
        else:
            incident.status = "resolved"
            incident.resolved_at = datetime.now(UTC)
            for alert in incident.alerts:
                alert.status = "resolved"
                alert.resolved_at = incident.resolved_at
            result = {"incident_status": "resolved"}
    elif runbook is None or action_type.value not in runbook.allowed_actions:
        reason = "action is not allowed by this scenario runbook"
    elif params != runbook.expected_params:
        reason = "action parameters do not match the deterministic runbook"
    else:
        service = incident.service
        metric = session.scalar(
            select(MetricSnapshot)
            .where(MetricSnapshot.incident_id == incident.id)
            .order_by(MetricSnapshot.id.desc())
        )
        if action_type is ActionType.RESTART_SERVICE:
            service.restart_count += 1
            service.status = "healthy"
            if metric:
                if metric.error_rate is not None:
                    metric.error_rate = min(metric.error_rate, 0.01)
                if metric.db_connection_limit is not None:
                    metric.db_connections = max(1, metric.db_connection_limit // 4)
        elif action_type is ActionType.SCALE_REPLICAS:
            target = params["target_replicas"]
            if not isinstance(target, int) or not 1 <= target <= 10:
                reason = "replica target must be between 1 and 10"
            else:
                service.replicas = target
                if metric:
                    if metric.p95_latency_ms is not None:
                        metric.p95_latency_ms = min(metric.p95_latency_ms, 500)
                    if metric.memory_pct is not None:
                        metric.memory_pct = min(metric.memory_pct, 70)
                    if metric.rate_limit_events_per_minute is not None:
                        metric.rate_limit_events_per_minute = min(
                            metric.rate_limit_events_per_minute, 30
                        )
        elif action_type is ActionType.BLOCK_IP:
            target_user = session.scalar(
                select(User).where(
                    User.ip_address == params["ip_address"], User.is_suspicious.is_(True)
                )
            )
            if target_user is None:
                reason = "IP is not a seeded suspicious simulator identity"
            else:
                target_user.is_blocked = True
                if metric:
                    if metric.auth_failures_per_minute is not None:
                        metric.auth_failures_per_minute = 0
                    if metric.suspicious_accesses is not None:
                        metric.suspicious_accesses = 0
        elif action_type is ActionType.ROLLBACK_DEPLOYMENT:
            current_deployment = session.scalar(
                select(Deployment).where(
                    Deployment.service_id == service.id, Deployment.is_current.is_(True)
                )
            )
            previous_deployment = session.scalar(
                select(Deployment)
                .where(
                    Deployment.service_id == service.id,
                    Deployment.status == "succeeded",
                    Deployment.is_current.is_(False),
                )
                .order_by(Deployment.id.desc())
            )
            if current_deployment is None or previous_deployment is None:
                reason = "no prior successful deployment is available"
            else:
                current_deployment.is_current = False
                current_deployment.status = "rolled_back"
                session.flush()
                previous_deployment.is_current = True
                service.current_version = previous_deployment.version
                service.status = "healthy"
                if metric:
                    metric.error_rate = 0.01
        if reason is None:
            incident.status = "investigating"
            result = {
                "service_status": incident.service.status,
                "replicas": incident.service.replicas,
                "current_version": incident.service.current_version,
            }
    action_record = SimulatedAction(
        incident_id=incident_id,
        action_type=action_type.value,
        status=(ActionStatus.FAILED if reason else ActionStatus.SUCCEEDED).value,
        params=params,
        expected_result=runbook.verification if runbook else {},
        actual_result=result,
        failure_reason=reason,
        idempotency_key=idempotency_key,
        created_at=datetime.now(UTC),
    )
    session.add(action_record)
    session.commit()
    session.refresh(action_record)
    return action_record


def snapshot(session: Session) -> dict[str, Any]:
    """Return a JSON-compatible complete view of local simulator entities."""

    def rows(model: Any) -> list[dict[str, Any]]:  # noqa: ANN401
        objects: list[Any] = list(session.scalars(select(model)).all())
        return [
            {column.name: getattr(obj, column.name) for column in model.__table__.columns}
            for obj in objects
        ]

    return {
        "services": rows(Service),
        "service_dependencies": rows(ServiceDependency),
        "deployments": rows(Deployment),
        "users": rows(User),
        "incidents": rows(Incident),
        "alerts": rows(Alert),
        "log_events": rows(LogEvent),
        "metric_snapshots": rows(MetricSnapshot),
        "actions": rows(SimulatedAction),
        "runbooks": rows(Runbook),
    }

"""SQLAlchemy adapter for the explicitly scoped simulator agent tools."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from edgeproof.application.agent_tools import (
    ActionOutput,
    AlertItem,
    AlertsOutput,
    CreateIncidentInput,
    DeploymentItem,
    DeploymentOutput,
    IncidentOutput,
    LogItem,
    LogsOutput,
    LogsQuery,
    MetricsOutput,
    MetricValues,
    RunbookOutput,
    RunbookQuery,
    ServiceQuery,
    SimulatedActionInput,
    VerificationOutput,
)
from edgeproof.application.errors import SimulatorDatabaseUnavailable
from edgeproof.application.simulator import create_scenario, perform_action
from edgeproof.infrastructure.audit_journal import AuditJournal, JournalUnavailable
from edgeproof.infrastructure.models import (
    Alert,
    Deployment,
    Incident,
    LogEvent,
    MetricSnapshot,
    Runbook,
    Service,
    User,
)


class SqlAlchemySimulatorToolBackend:
    """Implements agent reads and writes against simulator tables only."""

    def __init__(
        self,
        session: Session,
        journal: AuditJournal | None = None,
        *,
        request_id: str = "local-untracked",
        actor: str = "approved-agent",
        action_authorized: bool = False,
    ) -> None:
        self._session = session
        self._journal = journal
        self._request_id = request_id
        self._actor = actor
        self._action_authorized = action_authorized

    def _incident_service(
        self, incident_id: int, service_name: str | None = None
    ) -> tuple[Incident, Service]:
        incident = self._session.get(Incident, incident_id)
        if incident is None:
            raise ValueError("incident not found")
        service = incident.service
        if service_name is not None and service.name != service_name:
            raise ValueError("tool scope is limited to the active incident service")
        return incident, service

    def list_alerts(self, incident_id: int) -> AlertsOutput:
        incident, _ = self._incident_service(incident_id)
        rows = self._session.scalars(select(Alert).where(Alert.incident_id == incident.id)).all()
        return AlertsOutput(
            alerts=[
                AlertItem(title=row.title, severity=row.severity, status=row.status) for row in rows
            ]
        )

    def query_logs(self, incident_id: int, query: LogsQuery) -> LogsOutput:
        incident, _service = self._incident_service(incident_id, query.service_name)
        rows = self._session.scalars(
            select(LogEvent)
            .where(LogEvent.incident_id == incident.id)
            .order_by(LogEvent.id.desc())
            .limit(query.limit)
        ).all()
        return LogsOutput(
            logs=[LogItem(level=row.level, source=row.source, message=row.message) for row in rows]
        )

    def query_metrics(self, incident_id: int, query: ServiceQuery) -> MetricsOutput:
        incident, service = self._incident_service(incident_id, query.service_name)
        row = self._session.scalar(
            select(MetricSnapshot)
            .where(
                MetricSnapshot.service_id == service.id,
                MetricSnapshot.incident_id == incident.id,
            )
            .order_by(MetricSnapshot.id.desc())
        )
        if row is None:
            row = self._session.scalar(
                select(MetricSnapshot)
                .where(MetricSnapshot.service_id == service.id)
                .order_by(MetricSnapshot.id.desc())
            )
        if row is None:
            raise ValueError("no simulated metrics are available")
        return MetricsOutput(
            metrics=MetricValues(
                error_rate=row.error_rate,
                p95_latency_ms=row.p95_latency_ms,
                db_connections=row.db_connections,
                db_connection_limit=row.db_connection_limit,
                memory_pct=row.memory_pct,
                auth_failures_per_minute=row.auth_failures_per_minute,
                suspicious_accesses=row.suspicious_accesses,
                rate_limit_events_per_minute=row.rate_limit_events_per_minute,
                replicas=service.replicas,
            )
        )

    def inspect_deployment(self, incident_id: int, query: ServiceQuery) -> DeploymentOutput:
        _, service = self._incident_service(incident_id, query.service_name)
        rows = self._session.scalars(
            select(Deployment)
            .where(Deployment.service_id == service.id)
            .order_by(Deployment.id.desc())
            .limit(10)
        ).all()
        return DeploymentOutput(
            deployments=[
                DeploymentItem(version=row.version, status=row.status, is_current=row.is_current)
                for row in rows
            ],
            current_version=service.current_version,
        )

    def get_runbook(self, query: RunbookQuery) -> RunbookOutput:
        row = self._session.scalar(
            select(Runbook).where(Runbook.scenario_type == query.scenario_type.value)
        )
        if row is None:
            raise ValueError("no runbook is configured for that scenario")
        return RunbookOutput(
            scenario_type=row.scenario_type,
            allowed_actions=row.allowed_actions,
            expected_params=row.expected_params,
            verification=row.verification,
            steps=row.steps,
        )

    def create_incident(self, query: CreateIncidentInput, idempotency_key: str) -> IncidentOutput:
        if not self._action_authorized:
            raise JournalUnavailable("incident creation requires explicit authorization")
        if self._journal is None:
            raise JournalUnavailable("incident creation requires the audit journal")
        try:
            row = self._journal.execute_incident_creation(
                self._session,
                request_id=self._request_id,
                idempotency_key=idempotency_key,
                actor=self._actor,
                scenario_type=query.scenario_type.value,
                seed=query.seed,
                execute=lambda key: create_scenario(
                    self._session, query.scenario_type, query.seed, key
                ),
            )
        except OperationalError as exc:
            raise SimulatorDatabaseUnavailable(
                "local database is unavailable; incident creation outcome requires journal recovery"
            ) from exc
        return IncidentOutput(
            incident_id=row.id,
            scenario_type=row.scenario_type,
            severity=row.severity,
            status=row.status,
        )

    def execute_simulated_action(
        self, incident_id: int, query: SimulatedActionInput, idempotency_key: str
    ) -> ActionOutput:
        if not self._action_authorized:
            raise JournalUnavailable(
                "state-changing simulator actions require explicit authorization"
            )
        params: dict[str, Any] = {}
        if query.target_replicas is not None:
            params["target_replicas"] = query.target_replicas
        if query.ip_address is not None:
            params["ip_address"] = query.ip_address
        if self._journal is None:
            raise JournalUnavailable("state-changing simulator actions require the audit journal")
        try:
            action = self._journal.execute_action(
                self._session,
                request_id=self._request_id,
                idempotency_key=idempotency_key,
                actor=self._actor,
                action_type=query.action_type.value,
                resource_id=f"incident:{incident_id}",
                policy_decision="explicit_approval_granted",
                action_parameters=params,
                execute=lambda key: perform_action(
                    self._session, incident_id, query.action_type, params, key
                ),
            )
        except OperationalError as exc:
            raise SimulatorDatabaseUnavailable(
                "local database is unavailable; mutation outcome requires journal recovery"
            ) from exc
        return ActionOutput(
            action_id=action.id,
            status=action.status,
            action_type=action.action_type,
            failure_reason=action.failure_reason,
            actual_result=action.actual_result,
        )

    def verify_recovery(self, incident_id: int) -> VerificationOutput:
        incident, service = self._incident_service(incident_id)
        runbook = self._session.scalar(
            select(Runbook).where(Runbook.scenario_type == incident.scenario_type)
        )
        metric = self._session.scalar(
            select(MetricSnapshot)
            .where(MetricSnapshot.incident_id == incident.id)
            .order_by(MetricSnapshot.id.desc())
        )
        if runbook is None or metric is None:
            return VerificationOutput(
                verified=False,
                checks={"evidence_available": False},
                incident_status=incident.status,
            )
        checks: dict[str, bool] = {}
        criteria = runbook.verification
        for key, max_field in (
            ("error_rate_max", "error_rate"),
            ("p95_latency_ms_max", "p95_latency_ms"),
            ("memory_pct_max", "memory_pct"),
            ("auth_failures_per_minute_max", "auth_failures_per_minute"),
            ("suspicious_accesses_max", "suspicious_accesses"),
            ("rate_limit_events_per_minute_max", "rate_limit_events_per_minute"),
        ):
            if key in criteria:
                checks[key] = getattr(metric, max_field) <= criteria[key]
        if "replicas_min" in criteria:
            checks["replicas_min"] = service.replicas >= criteria["replicas_min"]
        if criteria.get("db_connections_below_limit"):
            checks["db_connections_below_limit"] = (
                metric.db_connections < metric.db_connection_limit
            )
        if "blocked_ip" in criteria:
            blocked = self._session.scalar(
                select(User).where(
                    User.ip_address == criteria["blocked_ip"], User.is_blocked.is_(True)
                )
            )
            checks["blocked_ip"] = blocked is not None
        if criteria.get("current_deployment_succeeded"):
            current = self._session.scalar(
                select(Deployment).where(
                    Deployment.service_id == service.id, Deployment.is_current.is_(True)
                )
            )
            checks["current_deployment_succeeded"] = (
                current is not None and current.status == "succeeded"
            )
        return VerificationOutput(
            verified=bool(checks) and all(checks.values()),
            checks=checks,
            incident_status=incident.status,
        )

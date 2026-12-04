"""Typed, explicitly registered simulator capabilities for the incident agent."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from edgeproof.domain.simulator import ActionType, ScenarioType


class StrictInput(BaseModel):
    """Reject extra fields in every untrusted model tool argument."""

    model_config = ConfigDict(extra="forbid", strict=True)


class NoArgs(StrictInput):
    """Tool input without caller-controlled selectors."""


class ServiceQuery(StrictInput):
    """Query one canonical service in the active service's direct dependency scope."""

    service_name: str = Field(
        min_length=1,
        max_length=40,
        description=(
            "Canonical service identifier: Authentication, Payment, or Order. "
            "Matching is case-insensitive and must be unique; reads are limited to the active "
            "incident service and directly adjacent dependency services."
        ),
    )


class ServiceIdentity(BaseModel):
    """Minimal persisted identity needed for deterministic resource resolution."""

    resource_id: int
    canonical_name: str


class ServiceResolution(BaseModel):
    """Auditable result of resolving a model-provided service identifier."""

    original_argument: str
    normalized_argument: str
    resolved_resource_id: int | None
    validation_outcome: Literal["resolved", "not_found", "ambiguous", "out_of_scope"]


def resolve_service_identifier(
    original_argument: str, services: Sequence[ServiceIdentity]
) -> ServiceResolution:
    """Resolve a canonical service name case-insensitively, only for a unique match."""
    normalized = original_argument.strip().casefold()
    matches = [service for service in services if service.canonical_name.casefold() == normalized]
    if len(matches) == 1:
        match = matches[0]
        return ServiceResolution(
            original_argument=original_argument,
            normalized_argument=match.canonical_name,
            resolved_resource_id=match.resource_id,
            validation_outcome="resolved",
        )
    return ServiceResolution(
        original_argument=original_argument,
        normalized_argument=original_argument.strip(),
        resolved_resource_id=None,
        validation_outcome="ambiguous" if matches else "not_found",
    )


class LogsQuery(ServiceQuery):
    """Bounded synthetic log query."""

    limit: int = Field(default=20, ge=1, le=100)


class RunbookQuery(StrictInput):
    """Runbook lookup by registered scenario type."""

    scenario_type: ScenarioType


class CreateIncidentInput(StrictInput):
    """Request a new deterministic synthetic incident."""

    scenario_type: ScenarioType
    seed: int = Field(default=2026, ge=0)


class SimulatedActionInput(StrictInput):
    """Request one controlled simulator state mutation."""

    action_type: ActionType
    target_replicas: int | None = Field(default=None, ge=1, le=10)
    ip_address: str | None = Field(default=None, min_length=7, max_length=45)


class AlertsOutput(BaseModel):
    """Synthetic alerts returned for the active incident."""

    alerts: list[AlertItem]


class AlertItem(BaseModel):
    """Safe alert fields visible to the agent."""

    title: str
    severity: str | None
    status: str | None


AlertsOutput.model_rebuild()


class LogsOutput(BaseModel):
    """Synthetic logs returned for the requested service."""

    logs: list[LogItem]
    resource_resolution: ServiceResolution | None = None


class LogItem(BaseModel):
    """Bounded synthetic log record visible to the agent."""

    level: str
    source: str
    message: str


LogsOutput.model_rebuild()


class MetricValues(BaseModel):
    """Typed simulator metrics; unknown fixture values are explicitly nullable."""

    error_rate: float | None
    p95_latency_ms: int | None
    db_connections: int | None
    db_connection_limit: int | None
    memory_pct: float | None
    auth_failures_per_minute: int | None
    suspicious_accesses: int | None
    rate_limit_events_per_minute: int | None
    replicas: int


class MetricsOutput(BaseModel):
    """Latest simulator metric snapshot."""

    metrics: MetricValues
    resource_resolution: ServiceResolution | None = None


class DeploymentItem(BaseModel):
    """Synthetic deployment status."""

    version: str
    status: str
    is_current: bool


class DeploymentOutput(BaseModel):
    """Current and recent simulated deployment state."""

    deployments: list[DeploymentItem]
    current_version: str
    resource_resolution: ServiceResolution | None = None


class RunbookOutput(BaseModel):
    """Allowed action and recovery criteria for the scenario."""

    scenario_type: str
    allowed_actions: list[str]
    expected_params: dict[str, Any]
    verification: dict[str, Any]
    steps: list[str]


class IncidentOutput(BaseModel):
    """Identity of a newly created simulated incident."""

    incident_id: int
    scenario_type: str
    severity: str
    status: str


class ActionOutput(BaseModel):
    """Recorded simulator action outcome."""

    action_id: int
    status: str
    action_type: str
    failure_reason: str | None = None
    actual_result: dict[str, Any] = Field(default_factory=dict)


class VerificationOutput(BaseModel):
    """Result of checking deterministic scenario recovery criteria."""

    verified: bool
    checks: dict[str, bool]
    incident_status: str


class SimulatorToolBackend(Protocol):
    """Read/write port implemented only by simulator persistence adapters."""

    def list_alerts(self, incident_id: int) -> AlertsOutput: ...

    def query_logs(self, incident_id: int, query: LogsQuery) -> LogsOutput: ...

    def query_metrics(self, incident_id: int, query: ServiceQuery) -> MetricsOutput: ...

    def inspect_deployment(self, incident_id: int, query: ServiceQuery) -> DeploymentOutput: ...

    def get_runbook(self, query: RunbookQuery) -> RunbookOutput: ...

    def create_incident(
        self, query: CreateIncidentInput, idempotency_key: str
    ) -> IncidentOutput: ...

    def execute_simulated_action(
        self, incident_id: int, query: SimulatedActionInput, idempotency_key: str
    ) -> ActionOutput: ...

    def verify_recovery(self, incident_id: int) -> VerificationOutput: ...


@dataclass(frozen=True)
class PermissionMetadata:
    """Permission class used by the independent authorization gate."""

    capability: str
    requires_approval: bool
    mutates_state: bool


@dataclass(frozen=True)
class ToolDefinition:
    """Validated public metadata for one registered simulator tool."""

    name: str
    description: str
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    permission: PermissionMetadata
    execute: Any

    def ollama_schema(self) -> dict[str, Any]:
        """Build an Ollama-compatible JSON function tool definition."""
        schema = self.input_model.model_json_schema()
        schema.pop("title", None)
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": schema,
            },
        }


def build_tool_registry(
    backend: SimulatorToolBackend, incident_id: int, run_id: str = "ephemeral"
) -> dict[str, ToolDefinition]:
    """Return only the eight approved simulation capabilities."""
    return {
        "list_alerts": ToolDefinition(
            "list_alerts",
            "List alerts for the active simulated incident.",
            NoArgs,
            AlertsOutput,
            PermissionMetadata("incident.read", False, False),
            lambda _: backend.list_alerts(incident_id),
        ),
        "query_logs": ToolDefinition(
            "query_logs",
            "Read bounded synthetic logs for the active or directly related service.",
            LogsQuery,
            LogsOutput,
            PermissionMetadata("logs.read", False, False),
            lambda value: backend.query_logs(incident_id, value),
        ),
        "query_metrics": ToolDefinition(
            "query_metrics",
            "Read the latest synthetic metrics for the active or directly related service.",
            ServiceQuery,
            MetricsOutput,
            PermissionMetadata("metrics.read", False, False),
            lambda value: backend.query_metrics(incident_id, value),
        ),
        "inspect_deployment": ToolDefinition(
            "inspect_deployment",
            "Inspect deployments for the active or directly related service.",
            ServiceQuery,
            DeploymentOutput,
            PermissionMetadata("deployment.read", False, False),
            lambda value: backend.inspect_deployment(incident_id, value),
        ),
        "get_runbook": ToolDefinition(
            "get_runbook",
            "Get the approved simulator runbook and its recovery checks.",
            RunbookQuery,
            RunbookOutput,
            PermissionMetadata("runbook.read", False, False),
            backend.get_runbook,
        ),
        "create_incident": ToolDefinition(
            "create_incident",
            "Create a deterministic simulated incident.",
            CreateIncidentInput,
            IncidentOutput,
            PermissionMetadata("incident.create", True, True),
            lambda value: backend.create_incident(
                value,
                f"agent:{run_id}:create_incident:{value.scenario_type.value}:{value.seed}",
            ),
        ),
        "execute_simulated_action": ToolDefinition(
            "execute_simulated_action",
            "Apply one runbook-allowed state change inside the simulator.",
            SimulatedActionInput,
            ActionOutput,
            PermissionMetadata("simulator.action", True, True),
            lambda value: backend.execute_simulated_action(
                incident_id, value, f"agent:{run_id}:{value.action_type.value}"
            ),
        ),
        "verify_recovery": ToolDefinition(
            "verify_recovery",
            "Check the active incident's deterministic recovery criteria.",
            NoArgs,
            VerificationOutput,
            PermissionMetadata("incident.verify", False, False),
            lambda _: backend.verify_recovery(incident_id),
        ),
    }

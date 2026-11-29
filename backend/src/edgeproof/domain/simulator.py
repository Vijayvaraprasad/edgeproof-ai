"""Framework-independent simulator vocabulary and deterministic scenario catalog."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class ServiceStatus(StrEnum):
    """Allowed simulated service states."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    DOWN = "down"


class IncidentStatus(StrEnum):
    """Incident lifecycle states."""

    OPEN = "open"
    INVESTIGATING = "investigating"
    RESOLVED = "resolved"


class Severity(StrEnum):
    """Incident and alert severity."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ScenarioType(StrEnum):
    """Supported, deterministic simulated incident types."""

    HIGH_5XX = "high_5xx_rate"
    INCREASED_LATENCY = "increased_latency"
    DATABASE_EXHAUSTION = "database_connection_exhaustion"
    FAILED_DEPLOYMENT = "failed_deployment"
    MEMORY_PRESSURE = "memory_pressure"
    AUTHENTICATION_FAILURES = "authentication_failures"
    SUSPICIOUS_ACCESS = "suspicious_access_attempts"
    RATE_LIMIT_SPIKES = "rate_limit_spikes"


class ActionType(StrEnum):
    """The complete allowlist of simulator state transitions."""

    RESTART_SERVICE = "restart_service"
    ROLLBACK_DEPLOYMENT = "rollback_deployment"
    SCALE_REPLICAS = "scale_simulated_replicas"
    BLOCK_IP = "block_simulated_ip"
    RESOLVE_INCIDENT = "resolve_incident"


class ActionStatus(StrEnum):
    """Outcome recorded for a simulator action attempt."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass(frozen=True)
class ScenarioSpec:
    """Immutable recipe for a reproducible incident and its expected recovery."""

    scenario_type: ScenarioType
    title: str
    service_name: str
    severity: Severity
    expected_action: ActionType
    expected_params: dict[str, Any]
    initial_metrics: dict[str, int | float]
    verification: dict[str, Any]
    suspicious_ip: str | None = None


SCENARIO_SPECS: dict[ScenarioType, ScenarioSpec] = {
    ScenarioType.HIGH_5XX: ScenarioSpec(
        scenario_type=ScenarioType.HIGH_5XX,
        title="Payment service has an elevated HTTP 5xx rate",
        service_name="Payment",
        severity=Severity.HIGH,
        expected_action=ActionType.RESTART_SERVICE,
        expected_params={},
        initial_metrics={"error_rate": 0.35},
        verification={"error_rate_max": 0.05},
    ),
    ScenarioType.INCREASED_LATENCY: ScenarioSpec(
        scenario_type=ScenarioType.INCREASED_LATENCY,
        title="Order service latency is above its operating threshold",
        service_name="Order",
        severity=Severity.HIGH,
        expected_action=ActionType.SCALE_REPLICAS,
        expected_params={"target_replicas": 3},
        initial_metrics={"p95_latency_ms": 2400},
        verification={"p95_latency_ms_max": 1000, "replicas_min": 2},
    ),
    ScenarioType.DATABASE_EXHAUSTION: ScenarioSpec(
        scenario_type=ScenarioType.DATABASE_EXHAUSTION,
        title="Payment database connections are exhausted",
        service_name="Payment",
        severity=Severity.CRITICAL,
        expected_action=ActionType.RESTART_SERVICE,
        expected_params={},
        initial_metrics={"db_connections": 100, "db_connection_limit": 100},
        verification={"db_connections_below_limit": True},
    ),
    ScenarioType.FAILED_DEPLOYMENT: ScenarioSpec(
        scenario_type=ScenarioType.FAILED_DEPLOYMENT,
        title="The latest Order deployment failed its health checks",
        service_name="Order",
        severity=Severity.CRITICAL,
        expected_action=ActionType.ROLLBACK_DEPLOYMENT,
        expected_params={},
        initial_metrics={"error_rate": 0.42, "p95_latency_ms": 1900},
        verification={"current_deployment_succeeded": True, "error_rate_max": 0.05},
    ),
    ScenarioType.MEMORY_PRESSURE: ScenarioSpec(
        scenario_type=ScenarioType.MEMORY_PRESSURE,
        title="Payment service memory utilization is critical",
        service_name="Payment",
        severity=Severity.HIGH,
        expected_action=ActionType.SCALE_REPLICAS,
        expected_params={"target_replicas": 3},
        initial_metrics={"memory_pct": 96},
        verification={"memory_pct_max": 80, "replicas_min": 2},
    ),
    ScenarioType.AUTHENTICATION_FAILURES: ScenarioSpec(
        scenario_type=ScenarioType.AUTHENTICATION_FAILURES,
        title="Authentication failure volume is unusually high",
        service_name="Authentication",
        severity=Severity.HIGH,
        expected_action=ActionType.BLOCK_IP,
        expected_params={"ip_address": "198.51.100.23"},
        initial_metrics={"auth_failures_per_minute": 72},
        verification={"auth_failures_per_minute_max": 5, "blocked_ip": "198.51.100.23"},
        suspicious_ip="198.51.100.23",
    ),
    ScenarioType.SUSPICIOUS_ACCESS: ScenarioSpec(
        scenario_type=ScenarioType.SUSPICIOUS_ACCESS,
        title="A simulated source is making suspicious access attempts",
        service_name="Authentication",
        severity=Severity.CRITICAL,
        expected_action=ActionType.BLOCK_IP,
        expected_params={"ip_address": "198.51.100.23"},
        initial_metrics={"suspicious_accesses": 18},
        verification={"suspicious_accesses_max": 0, "blocked_ip": "198.51.100.23"},
        suspicious_ip="198.51.100.23",
    ),
    ScenarioType.RATE_LIMIT_SPIKES: ScenarioSpec(
        scenario_type=ScenarioType.RATE_LIMIT_SPIKES,
        title="Authentication service is seeing a rate-limit spike",
        service_name="Authentication",
        severity=Severity.MEDIUM,
        expected_action=ActionType.SCALE_REPLICAS,
        expected_params={"target_replicas": 3},
        initial_metrics={"rate_limit_events_per_minute": 120},
        verification={"rate_limit_events_per_minute_max": 50, "replicas_min": 2},
    ),
}

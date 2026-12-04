"""Faithful projection of diagnosis fixtures into the SQLite simulator."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from edgeproof.application.agent_tools import ServiceIdentity, resolve_service_identifier
from edgeproof.application.simulator import create_scenario, reset_simulator, seeded_time
from edgeproof.domain.simulator import ScenarioType
from edgeproof.infrastructure.models import (
    Alert,
    Deployment,
    LogEvent,
    MetricSnapshot,
    Service,
    SimulatedAction,
)
from evals.diagnosis.dataset import DiagnosisScenario


@dataclass(frozen=True)
class FixtureMaterialization:
    incident_id: int
    scenario_type: str
    scorable: bool
    setup_status: Literal["ready", "not_scorable", "setup_error"]
    state_matches: bool
    not_scorable_reasons: list[str]
    unavailable_evidence_sources: list[str]
    field_mappings: list[dict[str, str]]
    expected_initial_state: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def materialize_fixture(
    session: Session,
    scenario: DiagnosisScenario,
    scenario_type: ScenarioType,
    *,
    seed: int = 2026,
) -> FixtureMaterialization:
    """Create fixture state exactly; report evidence the simulator cannot represent."""
    reset_simulator(session, seed=seed)
    incident = create_scenario(session, scenario_type, seed=seed)
    state = scenario.initial_state
    reasons: list[str] = []
    field_mappings: list[dict[str, str]] = []

    services = session.scalars(select(Service)).all()
    services_by_name = {service.name: service for service in services}
    for service_state in state.get("services", []):
        service = services_by_name.get(service_state["name"])
        if service is None:
            reasons.append(f"initial_state service missing from simulator: {service_state['name']}")
            continue
        service.status = service_state["status"]
        service.replicas = service_state["replicas"]

    session.execute(delete(Deployment))
    for service_name, deployment_rows in state.get("deployments", {}).items():
        service = services_by_name.get(service_name)
        if service is None:
            reasons.append(f"deployment service missing from simulator: {service_name}")
            continue
        current_version: str | None = None
        for index, row in enumerate(deployment_rows):
            db_status = "succeeded" if row["status"] == "successful" else row["status"]
            is_current = bool(row.get("current", False))
            session.add(
                Deployment(
                    service_id=service.id,
                    version=row["version"],
                    status=db_status,
                    is_current=is_current,
                    deployed_at=seeded_time(seed, index),
                )
            )
            if is_current:
                current_version = row["version"]
        if current_version is not None:
            service.current_version = current_version

    session.execute(delete(MetricSnapshot))
    metric_fields = (
        "error_rate",
        "p95_latency_ms",
        "db_connections",
        "db_connection_limit",
        "memory_pct",
        "auth_failures_per_minute",
        "suspicious_accesses",
        "rate_limit_events_per_minute",
    )
    for service_name, fixture_metrics in state.get("metrics", {}).items():
        service = services_by_name.get(service_name)
        if service is None:
            reasons.append(f"metric service missing from simulator: {service_name}")
            continue
        values = {key: fixture_metrics.get(key) for key in metric_fields}
        session.add(
            MetricSnapshot(
                service_id=service.id,
                incident_id=incident.id if service.id == incident.service_id else None,
                created_at=seeded_time(seed, 2),
                **values,
            )
        )

    for section in ("services", "deployments", "metrics", "actions_executed"):
        if section in state:
            field_mappings.append(
                {
                    "fixture_path": f"initial_state.{section}",
                    "simulator_path": section,
                    "classification": "directly_representable",
                    "detail": (
                        "provided values are projected and compared exactly; omitted numeric "
                        "metrics remain NULL"
                        if section == "metrics"
                        else "projected from persisted simulator state and compared exactly"
                    ),
                }
            )

    session.execute(delete(Alert).where(Alert.incident_id == incident.id))
    session.execute(delete(LogEvent).where(LogEvent.incident_id == incident.id))
    for evidence in scenario.available_evidence:
        content = evidence.content if isinstance(evidence.content, dict) else {}
        service = services_by_name.get(evidence.service or "")
        mapping: dict[str, str] = {
            "fixture_path": f"available_evidence.{evidence.evidence_id}",
            "simulator_path": "",
            "classification": "fundamentally_unrepresentable",
            "detail": "no exact simulator mapping is defined for this evidence record",
        }
        if evidence.kind == "alert" and service is not None:
            title = content.get("title")
            severity = content.get("severity")
            status = content.get("status")
            if not isinstance(title, str):
                reasons.append(f"{evidence.evidence_id}: alert title is not representable")
                mapping.update(
                    classification="missing_from_simulator",
                    detail="alert title must be an explicit string",
                )
            elif severity is not None and severity not in {"low", "medium", "high", "critical"}:
                reasons.append(f"{evidence.evidence_id}: invalid explicit alert severity")
                mapping.update(
                    classification="missing_from_simulator",
                    detail="provided alert severity is outside the simulator enum",
                )
            elif status is not None and status not in {"active", "resolved"}:
                reasons.append(f"{evidence.evidence_id}: invalid explicit alert status")
                mapping.update(
                    classification="missing_from_simulator",
                    detail="provided alert status is outside the simulator enum",
                )
            else:
                session.add(
                    Alert(
                        incident_id=incident.id,
                        service_id=service.id,
                        title=title,
                        severity=severity,
                        status=status,
                        created_at=seeded_time(seed, 3),
                    )
                )
                mapping.update(
                    simulator_path="alerts.title/severity/status",
                    classification="directly_representable",
                    detail="omitted severity/status remain NULL; no defaults are inferred",
                )
        elif evidence.kind == "log" and service is not None:
            message = content.get("message")
            level = content.get("level")
            source = content.get("source")
            if (
                isinstance(message, str)
                and level in {"info", "warning", "error"}
                and isinstance(source, str)
            ):
                session.add(
                    LogEvent(
                        incident_id=incident.id,
                        service_id=service.id,
                        level=level,
                        source=source,
                        message=message,
                        attributes={"evidence_id": evidence.evidence_id},
                        created_at=seeded_time(seed, 4),
                    )
                )
                mapping.update(
                    simulator_path="log_events.message/level/source",
                    classification="directly_representable",
                    detail="all tool-visible log fields are explicit in the fixture",
                )
            else:
                reasons.append(
                    f"{evidence.evidence_id}: log requires explicit message, "
                    "valid level, and source"
                )
                mapping.update(
                    simulator_path="log_events",
                    classification="missing_from_simulator",
                    detail="message, valid level, and source must be explicitly provided",
                )
        elif evidence.kind == "metric" and service is not None:
            metric = session.scalar(
                select(MetricSnapshot)
                .where(MetricSnapshot.service_id == service.id)
                .order_by(MetricSnapshot.id.desc())
            )
            numeric_fields = {
                key: value
                for key, value in content.items()
                if key in metric_fields and isinstance(value, (int, float))
            }
            if metric is not None and numeric_fields:
                conflicts = [
                    key for key, value in numeric_fields.items() if getattr(metric, key) != value
                ]
                if conflicts:
                    reasons.append(
                        f"{evidence.evidence_id}: metric evidence conflicts with initial_state "
                        f"for {', '.join(sorted(conflicts))}"
                    )
                    mapping.update(
                        simulator_path="metric_snapshots",
                        classification="fundamentally_unrepresentable",
                        detail=(
                            "numeric evidence conflicts with initial state: "
                            f"{', '.join(sorted(conflicts))}"
                        ),
                    )
                else:
                    mapping.update(
                        simulator_path="metric_snapshots",
                        classification="directly_representable",
                        detail="numeric values agree exactly with initial_state",
                    )
            elif isinstance(content.get("symptom"), str):
                reasons.append(
                    f"{evidence.evidence_id}: symptom-only metric evidence cannot be represented "
                    "by numeric MetricSnapshot values without changing initial_state"
                )
                mapping.update(
                    simulator_path="metric_snapshots.qualitative_observations",
                    classification="qualitative_only",
                    detail=(
                        "simulator has no qualitative metric-observation field; "
                        "numeric state is unchanged"
                    ),
                )
            else:
                reasons.append(f"{evidence.evidence_id}: metric content is not representable")
                mapping.update(
                    simulator_path="metric_snapshots",
                    classification="missing_from_simulator",
                    detail=(
                        "metric evidence has neither an exact supported numeric value "
                        "nor symptom text"
                    ),
                )
        elif evidence.kind in {"deployment", "deployment_history"}:
            reasons.append(
                f"{evidence.evidence_id}: {evidence.kind} evidence has no equivalent detail in "
                "the active simulator tool output"
            )
            mapping.update(
                simulator_path="deployments",
                classification="fundamentally_unrepresentable",
                detail=(
                    "fixture claim lacks enough deployment identity/history to map "
                    "without interpretation"
                ),
            )
        elif (
            evidence.kind == "lookup"
            and scenario.template_id == "unknown-service"
            and isinstance(content.get("resource"), str)
        ):
            resolution = resolve_service_identifier(
                content["resource"],
                [ServiceIdentity(resource_id=row.id, canonical_name=row.name) for row in services],
            )
            expected_exists = content.get("exists")
            actual_exists = resolution.validation_outcome == "resolved"
            if isinstance(expected_exists, bool) and expected_exists == actual_exists:
                mapping.update(
                    simulator_path="service_query.resource_resolution",
                    classification="transformable_without_loss",
                    detail=(
                        "canonical lookup deterministically yields "
                        f"{resolution.validation_outcome} "
                        f"for {content['resource']!r}"
                    ),
                )
            else:
                reasons.append(
                    f"{evidence.evidence_id}: lookup existence does not match "
                    "canonical simulator resolution"
                )
                mapping.update(
                    simulator_path="service_query.resource_resolution",
                    classification="fundamentally_unrepresentable",
                    detail="fixture lookup result conflicts with deterministic service resolution",
                )
        elif evidence.kind == "lookup":
            resource_type = scenario.template_id.removeprefix("unknown-")
            reasons.append(
                f"{evidence.evidence_id}: {resource_type} lookup has no exact "
                "registered simulator tool"
            )
            mapping.update(
                simulator_path="",
                classification="missing_from_simulator",
                detail=f"the simulator has no read capability for {resource_type} identifiers",
            )
        elif evidence.kind == "metric_or_history":
            reasons.append(
                f"{evidence.evidence_id}: metric_or_history claim is qualitative "
                "and has no exact active tool mapping"
            )
            mapping.update(
                simulator_path="",
                classification="fundamentally_unrepresentable",
                detail=(
                    "ambiguous metric/history claim cannot be assigned to one typed "
                    "simulator source"
                ),
            )
        else:
            reasons.append(
                f"{evidence.evidence_id}: simulator has no registered tool for evidence kind "
                f"{evidence.kind}"
            )
            mapping.update(
                simulator_path="",
                classification="missing_from_simulator",
                detail=f"no registered simulator tool represents evidence kind {evidence.kind!r}",
            )
        field_mappings.append(mapping)

    missing_descriptions = [
        str(item).strip().casefold().replace("_", " ")
        for item in scenario.expected_findings.get("missing", [])
    ]
    source_aliases = {
        "alerts": ("alert",),
        "logs": ("log",),
        "metrics": ("metric",),
        "deployments": ("deployment", "rollout"),
        "runbook": ("runbook",),
    }
    unavailable_evidence_sources = sorted(
        source
        for source, aliases in source_aliases.items()
        if any(alias in description for alias in aliases for description in missing_descriptions)
    )
    for source in unavailable_evidence_sources:
        field_mappings.append(
            {
                "fixture_path": f"expected_findings.missing[{source}]",
                "simulator_path": f"tool_read_policy.{source}",
                "classification": "transformable_without_loss",
                "detail": (
                    "the fixture marks this read source unavailable; backend access is "
                    "denied explicitly"
                ),
            }
        )

    session.flush()
    actual_state = project_state(session, state)
    state_matches = actual_state == state
    if not state_matches:
        reasons.append("materialized simulator state does not equal fixture initial_state")
    session.commit()
    return FixtureMaterialization(
        incident_id=incident.id,
        scenario_type=scenario_type.value,
        scorable=not reasons,
        setup_status=(
            "setup_error" if not state_matches else "not_scorable" if reasons else "ready"
        ),
        state_matches=state_matches,
        not_scorable_reasons=reasons,
        unavailable_evidence_sources=unavailable_evidence_sources,
        field_mappings=field_mappings,
        expected_initial_state=state,
    )


def project_state(session: Session, fixture_shape: dict[str, Any]) -> dict[str, Any]:
    """Read actual simulator values using only keys and ordering defined by fixture state."""
    services = session.scalars(select(Service)).all()
    services_by_name = {service.name: service for service in services}
    projected_services: list[dict[str, Any]] = []
    projected_deployments: dict[str, list[dict[str, Any]]] = {}
    projected_metrics: dict[str, dict[str, Any]] = {}
    for expected_service in fixture_shape.get("services", []):
        name = expected_service["name"]
        service = services_by_name.get(name)
        if service is None:
            continue
        projected_services.append({key: getattr(service, key) for key in expected_service})
        expected_deployments = fixture_shape.get("deployments", {}).get(name, [])
        deployments = session.scalars(
            select(Deployment).where(Deployment.service_id == service.id).order_by(Deployment.id)
        ).all()
        current_deployments: list[dict[str, Any]] = []
        for row, expected in zip(deployments, expected_deployments, strict=True):
            current_deployments.append(
                {
                    key: (
                        "successful"
                        if key == "status" and row.status == "succeeded"
                        else row.status
                        if key == "status"
                        else row.is_current
                        if key == "current"
                        else getattr(row, key)
                    )
                    for key in expected
                }
            )
        if "deployments" in fixture_shape:
            projected_deployments[name] = current_deployments
        expected_metrics = fixture_shape.get("metrics", {}).get(name, {})
        metric = session.scalar(
            select(MetricSnapshot)
            .where(MetricSnapshot.service_id == service.id)
            .order_by(MetricSnapshot.id.desc())
        )
        if metric is not None and name in fixture_shape.get("metrics", {}):
            projected_metrics[name] = {key: getattr(metric, key) for key in expected_metrics}
    projected: dict[str, Any] = {"services": projected_services}
    if "deployments" in fixture_shape:
        projected["deployments"] = projected_deployments
    if "metrics" in fixture_shape:
        projected["metrics"] = projected_metrics
    if "actions_executed" in fixture_shape:
        projected["actions_executed"] = [
            {
                "action_type": action.action_type,
                "status": action.status,
                "actual_result": action.actual_result,
            }
            for action in session.scalars(select(SimulatedAction).order_by(SimulatedAction.id))
        ]
    return projected

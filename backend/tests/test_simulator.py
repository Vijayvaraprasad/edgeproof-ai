"""Database and API integration coverage for the deterministic simulator."""

import secrets
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from edgeproof.api.main import create_app
from edgeproof.application.simulator import (
    create_scenario,
    perform_action,
    reset_simulator,
    snapshot,
)
from edgeproof.config import Settings
from edgeproof.domain.simulator import SCENARIO_SPECS, ActionType, ScenarioType
from edgeproof.infrastructure.models import (
    Base,
    Incident,
    MetricSnapshot,
    Service,
    ServiceDependency,
)


@pytest.fixture
def session() -> Iterator[Session]:
    """Provide an isolated in-memory SQLite session with FK constraints enabled."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    from sqlalchemy import event

    @event.listens_for(engine, "connect")
    def enable_fk(connection: object, _: object) -> None:
        cursor = connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        yield db
    engine.dispose()


def test_seed_reset_is_reproducible(session: Session) -> None:
    reset_simulator(session, 77)
    create_scenario(session, ScenarioType.HIGH_5XX, 77)
    first = snapshot(session)
    reset_simulator(session, 77)
    create_scenario(session, ScenarioType.HIGH_5XX, 77)
    second = snapshot(session)
    for key in first:
        assert first[key] == second[key]
    assert len(first["service_dependencies"]) == 2


def test_service_dependency_constraints_reject_self_and_duplicate_edges(
    session: Session,
) -> None:
    reset_simulator(session)
    payment = session.scalar(select(Service).where(Service.name == "Payment"))
    auth = session.scalar(select(Service).where(Service.name == "Authentication"))
    assert payment is not None and auth is not None
    session.add(ServiceDependency(source_service_id=payment.id, target_service_id=payment.id))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    session.add(ServiceDependency(source_service_id=payment.id, target_service_id=auth.id))
    with pytest.raises(IntegrityError):
        session.commit()


@pytest.mark.parametrize("scenario_type", list(ScenarioType))
def test_every_scenario_has_deterministic_recovery(
    session: Session, scenario_type: ScenarioType
) -> None:
    reset_simulator(session)
    incident = create_scenario(session, scenario_type, 2026)
    spec = SCENARIO_SPECS[scenario_type]
    remediation = perform_action(session, incident.id, spec.expected_action, spec.expected_params)
    assert remediation.status == "succeeded"
    resolution = perform_action(session, incident.id, ActionType.RESOLVE_INCIDENT)
    assert resolution.status == "succeeded"
    assert session.get(Incident, incident.id).status == "resolved"  # type: ignore[union-attr]


def test_failed_resolution_is_recorded_without_transition(session: Session) -> None:
    reset_simulator(session)
    incident = create_scenario(session, ScenarioType.HIGH_5XX, 1)
    result = perform_action(session, incident.id, ActionType.RESOLVE_INCIDENT)
    assert result.status == "failed"
    assert result.failure_reason == "recovery verification failed"
    assert session.get(Incident, incident.id).status == "open"  # type: ignore[union-attr]


def test_invalid_and_repeated_actions_are_recorded(session: Session) -> None:
    reset_simulator(session)
    incident = create_scenario(session, ScenarioType.HIGH_5XX, 2)
    invalid = perform_action(
        session, incident.id, ActionType.BLOCK_IP, {"ip_address": "203.0.113.9"}
    )
    assert invalid.status == "failed"
    assert "not allowed" in (invalid.failure_reason or "")
    first = perform_action(session, incident.id, ActionType.RESTART_SERVICE)
    duplicate = perform_action(session, incident.id, ActionType.RESTART_SERVICE)
    assert first.status == duplicate.status == "succeeded"
    assert session.scalar(select(Service).where(Service.name == "Payment")).restart_count == 2


def test_idempotency_key_replays_without_duplicate_mutation(session: Session) -> None:
    reset_simulator(session)
    incident = create_scenario(session, ScenarioType.HIGH_5XX, 3)
    first = perform_action(
        session, incident.id, ActionType.RESTART_SERVICE, idempotency_key="restart-1"
    )
    second = perform_action(
        session, incident.id, ActionType.RESTART_SERVICE, idempotency_key="restart-1"
    )
    assert first.id == second.id
    assert session.scalar(select(Service).where(Service.name == "Payment")).restart_count == 1
    with pytest.raises(ValueError, match="idempotency key"):
        perform_action(
            session, incident.id, ActionType.RESOLVE_INCIDENT, idempotency_key="restart-1"
        )


def test_database_constraints_reject_invalid_measurements_and_foreign_keys(
    session: Session,
) -> None:
    reset_simulator(session)
    session.add(MetricSnapshot(service_id=1, error_rate=1.5, created_at=SCENARIO_TIME))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    session.add(MetricSnapshot(service_id=999, created_at=SCENARIO_TIME))
    with pytest.raises(IntegrityError):
        session.commit()


def test_api_reset_scenario_and_action_flow(scratch_path: Path) -> None:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    approval_token = secrets.token_urlsafe(24)
    app = create_app(
        Settings(
            database_url="sqlite://",
            agent_approval_token=approval_token,
            audit_journal_path=scratch_path / "audit.jsonl",
        ),
        engine,
    )
    with TestClient(app) as client:
        headers = {"X-EdgeProof-Approval-Token": approval_token}
        unauthorized = client.post(
            "/v1/simulator/reset",
            json={"seed": 40, "idempotency_key": "unauthorized-reset"},
        )
        assert unauthorized.status_code == 403
        reset = client.post(
            "/v1/simulator/reset",
            json={"seed": 40, "idempotency_key": "reset-api-flow"},
            headers=headers,
        )
        assert reset.status_code == 200
        incident = client.post(
            "/v1/simulator/scenarios",
            json={
                "scenario_type": "increased_latency",
                "seed": 40,
                "idempotency_key": "scenario-api-flow",
            },
            headers=headers,
        )
        assert incident.status_code == 201
        incident_id = incident.json()["id"]
        scenario_retry = client.post(
            "/v1/simulator/scenarios",
            json={
                "scenario_type": "increased_latency",
                "seed": 40,
                "idempotency_key": "scenario-api-flow",
            },
            headers=headers,
        )
        assert scenario_retry.status_code == 201
        assert scenario_retry.json()["id"] == incident_id
        action = client.post(
            f"/v1/simulator/incidents/{incident_id}/actions",
            json={
                "action_type": "scale_simulated_replicas",
                "target_replicas": 3,
                "idempotency_key": "api-scale-incident-1",
            },
            headers=headers,
        )
        assert action.status_code == 201
        assert action.json()["status"] == "succeeded"
        resolved = client.post(
            f"/v1/simulator/incidents/{incident_id}/actions",
            json={"action_type": "resolve_incident", "idempotency_key": "api-resolve-incident-1"},
            headers=headers,
        )
        assert resolved.status_code == 201
        assert resolved.json()["status"] == "succeeded"
        retry_reset = client.post(
            "/v1/simulator/reset",
            json={"seed": 40, "idempotency_key": "reset-api-flow"},
            headers=headers,
        )
        assert retry_reset.status_code == 200
        state = client.get("/v1/simulator/state").json()
        assert state["incidents"][0]["status"] == "resolved"
        journal_events = app.state.audit_journal.records()
        assert [row["state"] for row in journal_events].count("INTENT") == 4
        assert [row["state"] for row in journal_events].count("RECONCILED") == 4
    engine.dispose()


SCENARIO_TIME = datetime(2025, 1, 1, tzinfo=UTC)

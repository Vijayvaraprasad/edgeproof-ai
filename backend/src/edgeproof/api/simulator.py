"""HTTP API for local simulator setup, scenarios, and controlled actions."""

import secrets
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session, sessionmaker

from edgeproof.application.simulator import (
    create_scenario,
    perform_action,
    reset_simulator,
    snapshot,
)
from edgeproof.domain.simulator import ActionType, ScenarioType
from edgeproof.infrastructure.audit_journal import AuditJournal
from edgeproof.infrastructure.models import Incident

router = APIRouter(prefix="/v1/simulator", tags=["simulator"])


class ResetRequest(BaseModel):
    """Reproducible simulator reset input."""

    seed: int = Field(default=2026, ge=0)
    idempotency_key: str = Field(min_length=1, max_length=100)


class ScenarioRequest(BaseModel):
    """Deterministic synthetic incident input."""

    scenario_type: ScenarioType
    seed: int = Field(default=2026, ge=0)
    idempotency_key: str = Field(min_length=1, max_length=100)


class ActionRequest(BaseModel):
    """Strictly scoped simulator-only operation."""

    model_config = ConfigDict(extra="forbid")

    action_type: ActionType
    target_replicas: int | None = Field(default=None, ge=1, le=10)
    ip_address: str | None = None
    idempotency_key: str = Field(min_length=1, max_length=100)

    def action_params(self) -> dict[str, Any]:
        """Return only parameters relevant to the selected action."""
        if self.action_type is ActionType.SCALE_REPLICAS:
            if self.target_replicas is None:
                raise ValueError("target_replicas is required")
            return {"target_replicas": self.target_replicas}
        if self.action_type is ActionType.BLOCK_IP:
            if self.ip_address is None:
                raise ValueError("ip_address is required")
            return {"ip_address": self.ip_address}
        if self.target_replicas is not None or self.ip_address is not None:
            raise ValueError("unexpected action parameter")
        return {}


class ActionResponse(BaseModel):
    """Persisted action outcome."""

    model_config = ConfigDict(from_attributes=True)
    id: int
    incident_id: int
    action_type: str
    status: str
    params: dict[str, Any]
    expected_result: dict[str, Any]
    actual_result: dict[str, Any]
    failure_reason: str | None
    idempotency_key: str | None


def _session(request: Request) -> Session:
    """Create a synchronous DB session for one request."""
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        factory = sessionmaker(bind=request.app.state.database_engine, expire_on_commit=False)
    return factory()


def _require_operator(request: Request) -> None:
    configured = request.app.state.settings.agent_approval_token
    supplied = request.headers.get("x-edgeproof-approval-token", "")
    if (
        configured is None
        or not configured.get_secret_value()
        or not secrets.compare_digest(supplied, configured.get_secret_value())
    ):
        raise HTTPException(
            status_code=403, detail="operator approval credential is missing or invalid"
        )


@router.post("/reset")
def reset(request: Request, payload: ResetRequest) -> dict[str, int]:
    """Reset all simulator tables to a deterministic baseline."""
    _require_operator(request)
    with _session(request) as session:
        try:
            journal: AuditJournal = request.app.state.audit_journal
            return journal.execute_reset(
                session,
                request_id=getattr(request.state, "request_id", "unknown-request"),
                idempotency_key=payload.idempotency_key,
                actor="operator",
                seed=payload.seed,
                execute=lambda key: reset_simulator(session, payload.seed, key),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/state")
def state(request: Request) -> dict[str, Any]:
    """Read the complete local simulated environment."""
    with _session(request) as session:
        return snapshot(session)


@router.post("/scenarios", status_code=201)
def scenario(request: Request, payload: ScenarioRequest) -> dict[str, Any]:
    """Create one deterministic incident and its evidence records."""
    _require_operator(request)
    with _session(request) as session:
        try:
            journal: AuditJournal = request.app.state.audit_journal
            incident = journal.execute_incident_creation(
                session,
                request_id=getattr(request.state, "request_id", "unknown-request"),
                idempotency_key=payload.idempotency_key,
                actor="operator",
                scenario_type=payload.scenario_type.value,
                seed=payload.seed,
                execute=lambda key: create_scenario(
                    session, payload.scenario_type, payload.seed, key
                ),
            )
            return {
                "id": incident.id,
                "scenario_type": incident.scenario_type,
                "title": incident.title,
                "status": incident.status,
                "seed": incident.seed,
                "service_id": incident.service_id,
                "idempotency_key": incident.idempotency_key,
            }
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/incidents/{incident_id}/actions", response_model=ActionResponse, status_code=201)
def action(request: Request, incident_id: int, payload: ActionRequest) -> ActionResponse:
    """Record and execute an allowlisted simulator state change."""
    _require_operator(request)
    try:
        params = payload.action_params()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with _session(request) as session:
        if session.get(Incident, incident_id) is None:
            raise HTTPException(status_code=404, detail="incident not found")
        try:
            journal: AuditJournal = request.app.state.audit_journal
            key = payload.idempotency_key
            result = journal.execute_action(
                session,
                request_id=getattr(request.state, "request_id", "unknown-request"),
                idempotency_key=key,
                actor="operator",
                action_type=payload.action_type.value,
                resource_id=f"incident:{incident_id}",
                policy_decision="operator_token_accepted",
                action_parameters=params,
                execute=lambda idem: perform_action(
                    session, incident_id, payload.action_type, params, idem
                ),
            )
            return ActionResponse.model_validate(result)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/audit/recover")
def recover_audit(request: Request) -> dict[str, int]:
    """Reconcile journal records against SQLite action rows without replay."""
    _require_operator(request)
    with _session(request) as session:
        journal: AuditJournal = request.app.state.audit_journal
        return journal.reconcile(session)

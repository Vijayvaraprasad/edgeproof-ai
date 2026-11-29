"""HTTP endpoints for bounded incident-agent runs and explicit approval."""

import secrets
from typing import Any, cast
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from edgeproof.application.agent_tools import build_tool_registry
from edgeproof.application.incident_agent import (
    ChatModel,
    ExplicitApproval,
    IncidentAgent,
)
from edgeproof.infrastructure.agent_runs import save_execution
from edgeproof.infrastructure.agent_tools import SqlAlchemySimulatorToolBackend
from edgeproof.infrastructure.models import AgentRun, Incident
from edgeproof.infrastructure.ollama import OllamaChatModel

router = APIRouter(prefix="/v1/agent", tags=["incident-agent"])


class InvestigationRequest(BaseModel):
    """Start a bounded investigation of one existing simulator incident."""

    incident_id: int = Field(gt=0)
    max_tool_steps: int = Field(default=8, ge=1, le=8)


class ApprovalRequest(BaseModel):
    """Explicit operator approval for the pending exact tool intent."""

    approved: bool


def _session(request: Request) -> Session:
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        factory = sessionmaker(bind=request.app.state.database_engine, expire_on_commit=False)
    return factory()


def _model(request: Request) -> ChatModel:
    configured = getattr(request.app.state, "agent_model", None)
    if configured is not None:
        return cast(ChatModel, configured)
    settings = request.app.state.settings
    return OllamaChatModel(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        context_window=settings.ollama_context_window,
        timeout_seconds=settings.ollama_timeout_seconds,
    )


def _serialize(run: AgentRun) -> dict[str, Any]:
    return {
        "run_id": run.id,
        "incident_id": run.incident_id,
        "status": run.status,
        "model": run.model_identifier,
        "report": run.report,
        "pending_tool_call": run.pending_tool_call,
        "error": run.error,
        "trajectory": [
            {
                "sequence": step.sequence,
                "tool": step.tool_name,
                "arguments": step.arguments,
                "result": step.result,
                "status": step.status,
            }
            for step in run.steps
        ],
    }


@router.post("/investigations", status_code=201)
def investigate(request: Request, payload: InvestigationRequest) -> dict[str, Any]:
    """Start an investigation; mutating calls pause until separately approved."""
    run_id = str(uuid4())
    with _session(request) as session:
        if session.get(Incident, payload.incident_id) is None:
            raise HTTPException(status_code=404, detail="incident not found")
        backend = SqlAlchemySimulatorToolBackend(
            session,
            request.app.state.audit_journal,
            request_id=getattr(request.state, "request_id", run_id),
            actor="agent-investigation",
        )
        settings = request.app.state.settings
        model = _model(request)
        agent = IncidentAgent(
            model,
            max_tool_steps=payload.max_tool_steps,
            model_identifier=settings.ollama_model,
        )
        execution = agent.investigate(payload.incident_id, backend, run_id=run_id)
        return _serialize(save_execution(session, run_id, execution))


@router.post("/runs/{run_id}/approve")
def approve(request: Request, run_id: str, payload: ApprovalRequest) -> dict[str, Any]:
    """Approve and resume one persisted action after exact-argument review."""
    configured_token = request.app.state.settings.agent_approval_token
    supplied_token = request.headers.get("x-edgeproof-approval-token", "")
    if (
        configured_token is None
        or not configured_token.get_secret_value()
        or not secrets.compare_digest(supplied_token, configured_token.get_secret_value())
    ):
        raise HTTPException(
            status_code=403, detail="operator approval credential is missing or invalid"
        )
    with _session(request) as session:
        run = session.get(AgentRun, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="agent run not found")
        if run.status != "awaiting_approval" or run.pending_tool_call is None:
            raise HTTPException(status_code=409, detail="run has no pending approval")
        if not payload.approved:
            run.status = "abstained"
            run.pending_tool_call = None
            for step in reversed(run.steps):
                if step.status == "awaiting_approval":
                    step.status = "rejected"
                    step.result = {"approval_denied": True}
                    break
            session.commit()
            session.refresh(run)
            return _serialize(run)
        backend = SqlAlchemySimulatorToolBackend(
            session,
            request.app.state.audit_journal,
            request_id=getattr(request.state, "request_id", run_id),
            actor="operator-approved-agent-action",
            action_authorized=True,
        )
        model = _model(request)
        settings = request.app.state.settings
        grant = ExplicitApproval()
        call = run.pending_tool_call
        registry = build_tool_registry(backend, run.incident_id, run_id)
        definition = registry.get(call["name"])
        if definition is None or not definition.permission.requires_approval:
            raise HTTPException(
                status_code=403, detail="pending capability is not approval-eligible"
            )
        grant.grant(definition.permission.capability, call["arguments"])
        agent = IncidentAgent(
            model,
            authorizer=grant,
            max_tool_steps=8,
            model_identifier=settings.ollama_model,
        )
        execution = agent.resume_after_approval(
            run.incident_id,
            backend,
            call,
            run.conversation,
            [
                {
                    "sequence": step.sequence,
                    "tool": step.tool_name,
                    "arguments": step.arguments,
                    "result": step.result,
                    "status": step.status,
                }
                for step in run.steps
            ],
            run_id,
        )
        return _serialize(save_execution(session, run_id, execution))


@router.get("/runs/{run_id}")
def get_run(request: Request, run_id: str) -> dict[str, Any]:
    """Retrieve a persisted report and the complete ordered trajectory."""
    with _session(request) as session:
        run = session.get(AgentRun, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="agent run not found")
        return _serialize(run)

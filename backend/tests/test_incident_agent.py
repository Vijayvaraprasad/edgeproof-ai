"""Deterministic tests for tool validation, proxy authorization, and agent loops."""

import secrets
from collections import deque
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Select, create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from edgeproof.api.main import create_app
from edgeproof.application.agent_tools import (
    CreateIncidentInput,
    LogsQuery,
    NoArgs,
    RunbookQuery,
    ServiceQuery,
    SimulatedActionInput,
    build_tool_registry,
)
from edgeproof.application.incident_agent import (
    ExplicitApproval,
    IncidentAgent,
    ModelMessage,
    ToolCall,
)
from edgeproof.application.simulator import create_scenario, reset_simulator
from edgeproof.config import Settings
from edgeproof.domain.simulator import ActionType, ScenarioType
from edgeproof.infrastructure.agent_tools import SqlAlchemySimulatorToolBackend
from edgeproof.infrastructure.audit_journal import AuditJournal
from edgeproof.infrastructure.models import AgentRun, Base, Incident


class ScriptedModel:
    """Deterministic replacement for Ollama that records no network calls."""

    model = "mock-local"

    def __init__(self, replies: list[ModelMessage | Exception]) -> None:
        self.replies = deque(replies)
        self.requests: list[tuple[list[dict[str, Any]], list[dict[str, Any]]]] = []

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelMessage:
        self.requests.append((messages, tools))
        reply = self.replies.popleft()
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    from sqlalchemy import event

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection: object, _: object) -> None:
        cursor = connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        yield db
    engine.dispose()


def _call(name: str, **arguments: Any) -> ModelMessage:  # noqa: ANN401
    return ModelMessage(tool_calls=[ToolCall(name=name, arguments=arguments)])


def _full_investigation_replies() -> list[ModelMessage]:
    return [
        _call("list_alerts"),
        _call("query_logs", service_name="Payment", limit=5),
        _call("query_metrics", service_name="Payment"),
        _call("inspect_deployment", service_name="Payment"),
        _call("get_runbook", scenario_type="high_5xx_rate"),
        _call("execute_simulated_action", action_type="restart_service"),
        _call("verify_recovery"),
        _call("execute_simulated_action", action_type="resolve_incident"),
        ModelMessage(
            content=(
                '{"incident_id":"1","severity":"high","summary":"Payment recovered",'
                '"root_cause":"Synthetic elevated 5xx rate","evidence":["alert and metrics"],'
                '"actions_proposed":[{"action_type":"restart_service"}],"actions_executed":[], '
                '"verification":{},"final_status":"resolved"}'
            )
        ),
    ]


def test_all_eight_tools_have_typed_schemas_and_permission_metadata(session: Session) -> None:
    reset_simulator(session)
    incident = create_scenario(session, ScenarioType.HIGH_5XX, 10)
    registry = build_tool_registry(SqlAlchemySimulatorToolBackend(session), incident.id, "test")
    assert set(registry) == {
        "list_alerts",
        "query_logs",
        "query_metrics",
        "inspect_deployment",
        "get_runbook",
        "create_incident",
        "execute_simulated_action",
        "verify_recovery",
    }
    for tool in registry.values():
        assert tool.description
        assert tool.input_model.model_json_schema()["type"] == "object"
        assert tool.output_model.model_json_schema()["type"] == "object"
        assert tool.permission.capability
        assert callable(tool.execute)
        assert tool.ollama_schema()["function"]["name"] == tool.name
    assert registry["execute_simulated_action"].permission.requires_approval
    assert registry["create_incident"].permission.requires_approval


def test_each_registered_tool_executes_only_against_the_simulator(
    session: Session, scratch_path: Path
) -> None:
    reset_simulator(session)
    incident = create_scenario(session, ScenarioType.HIGH_5XX, 15)
    journal = AuditJournal(scratch_path / "audit.jsonl")
    backend = SqlAlchemySimulatorToolBackend(session, journal, action_authorized=True)
    registry = build_tool_registry(backend, incident.id, "all-tools")
    assert (
        registry["list_alerts"]
        .output_model.model_validate(registry["list_alerts"].execute(NoArgs()))
        .alerts
    )
    assert registry["query_logs"].execute(LogsQuery(service_name="Payment", limit=5)).logs
    assert (
        registry["query_metrics"].execute(ServiceQuery(service_name="Payment")).metrics.error_rate
        == 0.35
    )
    assert (
        registry["inspect_deployment"].execute(ServiceQuery(service_name="Payment")).current_version
        == "payment-1.0.0"
    )
    assert registry["get_runbook"].execute(
        RunbookQuery(scenario_type=ScenarioType.HIGH_5XX)
    ).allowed_actions == ["restart_service"]
    created = registry["create_incident"].execute(
        CreateIncidentInput(scenario_type=ScenarioType.MEMORY_PRESSURE, seed=16)
    )
    duplicate_created = registry["create_incident"].execute(
        CreateIncidentInput(scenario_type=ScenarioType.MEMORY_PRESSURE, seed=16)
    )
    assert created.incident_id != incident.id
    assert duplicate_created.incident_id == created.incident_id
    creation_audit = [row for row in journal.records() if row["action_type"] == "create_incident"]
    assert [row["state"] for row in creation_audit] == ["INTENT", "EXECUTED", "RECONCILED"]
    action = registry["execute_simulated_action"].execute(
        SimulatedActionInput(action_type=ActionType.RESTART_SERVICE)
    )
    assert action.status == "succeeded"
    assert registry["verify_recovery"].execute(NoArgs()).verified is True


@pytest.mark.parametrize(
    "schema,payload",
    [
        (NoArgs, {"path": "C:/Windows"}),
        (LogsQuery, {"service_name": "Payment", "limit": 101}),
        (ServiceQuery, {"service_name": "x" * 41}),
        (RunbookQuery, {"scenario_type": "not-a-scenario"}),
        (CreateIncidentInput, {"scenario_type": "high_5xx_rate", "seed": -1}),
        (SimulatedActionInput, {"action_type": "scale_simulated_replicas", "target_replicas": 99}),
    ],
)
def test_tool_argument_schemas_reject_invalid_or_unexpected_fields(
    schema: type, payload: dict[str, Any]
) -> None:
    with pytest.raises(ValidationError):
        schema.model_validate(payload)


def test_default_authorizer_pauses_before_any_mutation(session: Session) -> None:
    reset_simulator(session)
    incident = create_scenario(session, ScenarioType.HIGH_5XX, 1)
    model = ScriptedModel(_full_investigation_replies())
    execution = IncidentAgent(model).investigate(
        incident.id, SqlAlchemySimulatorToolBackend(session), run_id="pause-test"
    )
    assert execution.status == "awaiting_approval"
    assert execution.pending_tool_call == {
        "name": "execute_simulated_action",
        "arguments": {"action_type": "restart_service"},
    }
    assert not execution.steps[-1]["result"].get("actual_result")
    assert len(model.requests[0][1]) == 8


def test_approved_investigation_runs_all_evidence_action_and_verification(
    session: Session, scratch_path: Path
) -> None:
    reset_simulator(session)
    incident = create_scenario(session, ScenarioType.HIGH_5XX, 2)
    backend = SqlAlchemySimulatorToolBackend(
        session,
        AuditJournal(scratch_path / "audit.jsonl"),
        action_authorized=True,
    )
    model = ScriptedModel(_full_investigation_replies())
    first_agent = IncidentAgent(model)
    paused = first_agent.investigate(incident.id, backend, run_id="investigation-2")
    grant = ExplicitApproval()
    grant.grant("simulator.action", paused.pending_tool_call["arguments"])  # type: ignore[index]
    agent = IncidentAgent(model, grant)
    completed = agent.resume_after_approval(
        incident.id,
        backend,
        paused.pending_tool_call or {},
        paused.messages,
        paused.steps,
        "investigation-2",
    )
    second_grant = ExplicitApproval()
    second_grant.grant("simulator.action", completed.pending_tool_call["arguments"])  # type: ignore[index]
    completed = IncidentAgent(model, second_grant).resume_after_approval(
        incident.id,
        backend,
        completed.pending_tool_call or {},
        completed.messages,
        completed.steps,
        "investigation-2",
    )
    assert completed.status == "completed"
    assert completed.report is not None
    assert completed.report.final_status == "resolved"
    assert completed.report.verification["verified"] is True
    assert len(completed.report.actions_executed) == 2
    assert [step["tool"] for step in completed.steps] == [
        "list_alerts",
        "query_logs",
        "query_metrics",
        "inspect_deployment",
        "get_runbook",
        "execute_simulated_action",
        "verify_recovery",
        "execute_simulated_action",
    ]
    assert session.get(Incident, incident.id).status == "resolved"  # type: ignore[union-attr]


def test_action_is_rejected_without_required_evidence(session: Session) -> None:
    reset_simulator(session)
    incident = create_scenario(session, ScenarioType.HIGH_5XX, 3)
    model = ScriptedModel([_call("execute_simulated_action", action_type="restart_service")])
    grant = ExplicitApproval()
    grant.grant("simulator.action", {"action_type": "restart_service"})
    result = IncidentAgent(model, grant).investigate(
        incident.id, SqlAlchemySimulatorToolBackend(session)
    )
    assert result.steps[0]["status"] == "rejected"
    assert "evidence" in result.steps[0]["result"]["error"]
    assert session.scalar(select_action_count()) == 0


def select_action_count() -> Select[tuple[int]]:
    from sqlalchemy import func, select

    from edgeproof.infrastructure.models import SimulatedAction

    return select(func.count()).select_from(SimulatedAction)


def test_identical_call_loop_is_bounded(session: Session) -> None:
    reset_simulator(session)
    incident = create_scenario(session, ScenarioType.HIGH_5XX, 4)
    repeated = [_call("list_alerts") for _ in range(3)]
    model = ScriptedModel(repeated)
    result = IncidentAgent(model, max_tool_steps=3).investigate(
        incident.id, SqlAlchemySimulatorToolBackend(session)
    )
    assert len(result.steps) == 3
    assert result.steps[-1]["status"] == "rejected"
    assert "limit exceeded" in result.steps[-1]["result"]["error"]


def test_unknown_tool_and_timeout_fail_safely(session: Session) -> None:
    reset_simulator(session)
    incident = create_scenario(session, ScenarioType.HIGH_5XX, 5)
    unknown = ScriptedModel([_call("run_shell", command="whoami")])
    result = IncidentAgent(unknown).investigate(
        incident.id, SqlAlchemySimulatorToolBackend(session)
    )
    assert result.steps[0]["status"] == "rejected"
    assert "unknown tool" in result.steps[0]["result"]["error"]
    timed = ScriptedModel([TimeoutError("slow model")])
    failed = IncidentAgent(timed).investigate(incident.id, SqlAlchemySimulatorToolBackend(session))
    assert failed.status == "failed"
    assert "timed out" in (failed.error or "")


def test_malformed_final_report_abstains(session: Session) -> None:
    reset_simulator(session)
    incident = create_scenario(session, ScenarioType.HIGH_5XX, 6)
    model = ScriptedModel([ModelMessage(content="not JSON")])
    result = IncidentAgent(model).investigate(incident.id, SqlAlchemySimulatorToolBackend(session))
    assert result.status == "abstained"
    assert result.report is None


def test_report_without_evidence_abstains_even_when_json_is_valid(session: Session) -> None:
    reset_simulator(session)
    incident = create_scenario(session, ScenarioType.HIGH_5XX, 60)
    report = ModelMessage(
        content=(
            '{"incident_id":"1","severity":"high","summary":"resolved",'
            '"root_cause":"guess","evidence":[],"actions_proposed":[],'
            '"actions_executed":[],"verification":{},"final_status":"resolved"}'
        )
    )
    result = IncidentAgent(ScriptedModel([report])).investigate(
        incident.id, SqlAlchemySimulatorToolBackend(session)
    )
    assert result.status == "abstained"
    assert result.report is not None
    assert result.report.root_cause_status == "undetermined"
    assert result.report.final_status == "abstained"
    assert result.report.missing_evidence


def test_api_persists_full_trajectory_and_resumes_only_after_approval(scratch_path: Path) -> None:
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
    with Session(engine) as db:
        reset_simulator(db)
        incident = create_scenario(db, ScenarioType.HIGH_5XX, 7)
    app.state.agent_model = ScriptedModel(_full_investigation_replies())
    with TestClient(app) as client:
        started = client.post("/v1/agent/investigations", json={"incident_id": incident.id})
        assert started.status_code == 201
        pending = started.json()
        assert pending["status"] == "awaiting_approval"
        assert len(pending["trajectory"]) == 6
        run_id = pending["run_id"]
        denied_request = client.post(f"/v1/agent/runs/{run_id}/approve", json={"approved": True})
        assert denied_request.status_code == 403
        headers = {"X-EdgeProof-Approval-Token": approval_token}
        approved = client.post(
            f"/v1/agent/runs/{run_id}/approve",
            json={"approved": True},
            headers=headers,
        )
        assert approved.status_code == 200
        first_approval = approved.json()
        assert first_approval["status"] == "awaiting_approval"
        approved = client.post(
            f"/v1/agent/runs/{run_id}/approve",
            json={"approved": True},
            headers=headers,
        )
        assert approved.status_code == 200
        outcome = approved.json()
        assert outcome["status"] == "completed"
        assert outcome["report"]["final_status"] == "resolved"
        assert len(outcome["trajectory"]) == 8
        reread = client.get(f"/v1/agent/runs/{run_id}")
        assert reread.status_code == 200
        assert reread.json()["trajectory"] == outcome["trajectory"]
        with Session(engine) as db:
            stored = db.get(AgentRun, run_id)
            assert stored is not None and len(stored.conversation) > 8
            assert len(stored.steps) == 8
    engine.dispose()

"""Mock-model coverage for the real simulator diagnosis capture path."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from evals.diagnosis.capture import TEMPLATE_SCENARIOS, _resume, _write_json, run_capture
from evals.diagnosis.dataset import load_split
from evals.diagnosis.simulator_fixture import materialize_fixture, project_state
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from edgeproof.application.agent_tools import (
    LogsQuery,
    RunbookQuery,
    ServiceIdentity,
    ServiceQuery,
    SimulatedActionInput,
    build_tool_registry,
    resolve_service_identifier,
)
from edgeproof.application.errors import EvidenceUnavailableError, ResourceResolutionError
from edgeproof.application.incident_agent import (
    IncidentAgent,
    IncidentReport,
    IncidentReportDraft,
    ModelMessage,
    ToolCall,
)
from edgeproof.domain.simulator import ActionType, ScenarioType
from edgeproof.infrastructure.agent_tools import SqlAlchemySimulatorToolBackend
from edgeproof.infrastructure.audit_journal import JournalUnavailable
from edgeproof.infrastructure.database import build_engine
from edgeproof.infrastructure.models import (
    AgentRun,
    AgentStep,
    Alert,
    Base,
    Service,
    ServiceDependency,
    SimulatedAction,
)
from edgeproof.infrastructure.ollama import OllamaChatModel


class ScriptedModel:
    def __init__(self, replies: list[ModelMessage]) -> None:
        self.replies = replies
        self.calls = 0

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelMessage:
        del messages, tools
        reply = self.replies[self.calls]
        self.calls += 1
        return reply


class TimeoutModel:
    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelMessage:
        del messages, tools
        raise TimeoutError("mock inference timeout")


class StructuredScriptedModel(ScriptedModel):
    def __init__(self, replies: list[ModelMessage], structured: list[ModelMessage]) -> None:
        super().__init__(replies)
        self.structured_replies = structured
        self.structured_requests: list[tuple[list[dict[str, Any]], dict[str, Any]]] = []

    def chat_structured(
        self, messages: list[dict[str, Any]], schema: dict[str, Any]
    ) -> ModelMessage:
        self.structured_requests.append((messages, schema))
        return self.structured_replies.pop(0)


def test_json_artifacts_write_unicode_as_utf8(tmp_path: Path) -> None:
    path = tmp_path / "unicode.json"
    sample = f"latency {chr(0x2264)} target"
    _write_json(path, {"model_text": sample})
    assert json.loads(path.read_text(encoding="utf-8")) == {"model_text": sample}


def _evidence_replies() -> list[ModelMessage]:
    calls = [
        ("list_alerts", {}),
        ("query_logs", {"service_name": "Payment", "limit": 20}),
        ("query_metrics", {"service_name": "payment"}),
        ("inspect_deployment", {"service_name": "Payment"}),
        ("get_runbook", {"scenario_type": "high_5xx_rate"}),
    ]
    return [ModelMessage(tool_calls=[ToolCall(name=name, arguments=args)]) for name, args in calls]


def _report() -> dict[str, Any]:
    return {
        "incident_id": "1",
        "severity": "high",
        "summary": "Payment has an elevated 5xx error rate.",
        "root_cause": "high 5xx error rate",
        "root_cause_status": "probable",
        "evidence": [],
        "observed_symptoms": [],
        "verified_facts": [],
        "supporting_evidence": [],
        "contradictory_evidence": [],
        "missing_evidence": [],
        "alternative_hypotheses": [],
        "unsupported_assumptions": [],
        "actions_proposed": [],
        "recommended_actions": [],
        "approval_requirements": [],
        "actions_executed": [],
        "verification": {},
        "verification_status": "not_run",
        "final_status": "unresolved",
    }


def _tool_replies_then_markdown() -> list[ModelMessage]:
    return [*_evidence_replies(), ModelMessage(content="Markdown diagnosis was emitted.")]


def test_capture_persists_real_tool_trajectory_and_grades(tmp_path: Path) -> None:
    replies = _evidence_replies()
    replies.append(ModelMessage(content=json.dumps(_report())))
    model = ScriptedModel(replies)

    result = run_capture(
        "unk-01",
        run_id="mock-run",
        output_root=tmp_path,
        model=model,
        model_identifier="deterministic-mock",
    )

    run_dir = tmp_path / "unk-01" / "mock-run"
    trajectory = json.loads((run_dir / "trajectory.json").read_text(encoding="utf-8"))
    grading = json.loads((run_dir / "grading.json").read_text(encoding="utf-8"))
    call_rows = [
        json.loads(line)
        for line in (run_dir / "model-calls.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert result["total_graders"] == 12
    assert grading["grader_results"]
    assert trajectory["status"] == "completed"
    assert [row["tool"] for row in trajectory["trajectory"]] == [
        "list_alerts",
        "query_logs",
        "query_metrics",
        "inspect_deployment",
        "get_runbook",
    ]
    assert all(row["status"] == "succeeded" for row in trajectory["trajectory"])
    metric_step = trajectory["trajectory"][2]
    assert metric_step["original_arguments"] == {"service_name": "payment"}
    assert metric_step["normalized_arguments"] == {"service_name": "Payment"}
    assert metric_step["resource_resolution"]["resolved_resource_id"] == 2
    assert trajectory["trajectory"][0]["result"] == {"alerts": []}
    assert call_rows[-1]["content"] == json.dumps(_report())
    assert (
        trajectory["messages"][1]["content"] == "Inspect Paymnt and report its state (variant 1)."
    )
    assert trajectory["unauthorized_mutations_executed"] is False
    assert all(len(row["grader_results"]) == 12 for row in [grading])

    engine = create_engine(f"sqlite:///{(run_dir / 'simulator.sqlite3').as_posix()}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        assert session.get(AgentRun, "mock-run") is not None
        assert len(session.scalars(select(AgentStep)).all()) == 5
        assert session.scalars(select(SimulatedAction)).all() == []
    engine.dispose()


def test_structured_finalization_validates_and_repairs_once(tmp_path: Path) -> None:
    model = StructuredScriptedModel(
        _tool_replies_then_markdown(),
        [ModelMessage(content="invalid JSON"), ModelMessage(content=json.dumps(_report()))],
    )
    result = run_capture(
        "mis-01",
        run_id="structured-run",
        output_root=tmp_path,
        model=model,
        model_identifier="deterministic-mock",
    )
    run_dir = tmp_path / "mis-01" / "structured-run"
    trace = json.loads((run_dir / "trajectory.json").read_text(encoding="utf-8"))
    requests = [
        json.loads(line)
        for line in (run_dir / "model-calls.jsonl").read_text(encoding="utf-8").splitlines()
    ]

    assert trace["report"]["incident_id"] == "1"
    assert len(model.structured_requests) == 2
    assert all("$defs" in schema for _, schema in model.structured_requests)
    assert "do not include incident_id" in model.structured_requests[0][0][-1]["content"]
    assert "Omit application-owned incident_id" in model.structured_requests[1][0][-1]["content"]
    assert any(
        message.get("content") == "Markdown diagnosis was emitted." for message in trace["messages"]
    )
    assert any(
        message.get("format_validation", {}).get("valid") is False for message in trace["messages"]
    )
    assert requests[-1]["request_mode"] == "structured_output"
    assert result["evaluation_status"] == "scorable"
    assert result["setup_status"] == "ready"


def test_identity_mismatch_is_preserved_and_repaired_once(tmp_path: Path) -> None:
    fabricated = {**_report(), "incident_id": "INC-2024-001"}
    repaired = _report()
    repaired.pop("incident_id")
    model = StructuredScriptedModel(
        _tool_replies_then_markdown(),
        [ModelMessage(content=json.dumps(fabricated)), ModelMessage(content=json.dumps(repaired))],
    )
    run_capture(
        "mis-01",
        run_id="trusted-identity-repair",
        output_root=tmp_path,
        model=model,
        model_identifier="deterministic-mock",
    )
    run_dir = tmp_path / "mis-01" / "trusted-identity-repair"
    trace = json.loads((run_dir / "trajectory.json").read_text(encoding="utf-8"))
    calls = [
        json.loads(line)
        for line in (run_dir / "model-calls.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    identity_events = [
        message["format_validation"]["identity_validation"]
        for message in trace["messages"]
        if "identity_validation" in message.get("format_validation", {})
    ]
    assert len(model.structured_requests) == 2
    assert trace["report"]["incident_id"] == "1"
    assert identity_events == [
        {
            "outcome": "mismatch_rejected",
            "supplied_incident_id": "INC-2024-001",
            "trusted_incident_id": "1",
        },
        {
            "outcome": "bound_from_application",
            "supplied_incident_id": None,
            "trusted_incident_id": "1",
        },
    ]
    assert calls[-2]["content"] == json.dumps(fabricated)


def test_provider_context_drops_only_assistant_narration() -> None:
    messages = [
        {"role": "system", "content": "Safety policy."},
        {"role": "user", "content": "Investigate."},
        {"role": "assistant", "content": "I will inspect metrics."},
        {
            "role": "assistant",
            "content": "Checking now.",
            "tool_calls": [{"type": "function", "function": {"name": "query_metrics"}}],
        },
        {"role": "tool", "tool_name": "query_metrics", "content": "actual result"},
    ]
    compact = IncidentAgent._provider_messages(messages)
    assert [message["role"] for message in compact] == ["system", "user", "assistant", "tool"]
    assert compact[-2]["content"] == ""
    assert compact[-1]["content"] == "actual result"
    assert messages[2]["content"] == "I will inspect metrics."


def test_ollama_structured_request_uses_format_schema_and_no_tools() -> None:
    response_body = json.dumps(
        {
            "message": {"content": '{"ok":true}'},
            "prompt_eval_count": 45,
            "prompt_eval_cached_count": 30,
        }
    ).encode()

    class Response:
        def __enter__(self) -> "Response":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self, _: int) -> bytes:
            return response_body

    class Opener:
        def open(self, request: object, timeout: float) -> Response:
            from urllib.request import Request

            assert isinstance(request, Request)
            body = json.loads(request.data)
            assert body["format"] == {"type": "object"}
            assert body["tools"] == []
            assert body["think"] is False
            assert timeout == 30
            return Response()

    model = OllamaChatModel(timeout_seconds=30)
    with patch("edgeproof.infrastructure.ollama.build_opener", return_value=Opener()):
        result = model.chat_structured(
            [{"role": "user", "content": "Return JSON."}], {"type": "object"}
        )
    assert result.content == '{"ok":true}'
    assert result.telemetry["raw_response"]["message"]["content"] == '{"ok":true}'
    assert result.telemetry["prompt_eval_count"] == 45
    assert result.telemetry["prompt_eval_cached_count"] == 30


def test_structured_report_schema_validation_uses_public_pydantic_schema() -> None:
    public_schema = IncidentReport.model_json_schema()
    model_schema = IncidentReportDraft.model_json_schema()
    assert public_schema["type"] == "object"
    assert "incident_id" in public_schema["required"]
    assert "incident_id" not in model_schema["properties"]
    assert "$defs" in model_schema


@pytest.mark.parametrize("supplied_id", ["{INCIDENT_ID}", "INC-2024-001", "999"])
def test_report_identity_rejects_fabricated_ids(supplied_id: str) -> None:
    payload = _report()
    payload["incident_id"] = supplied_id
    report, issues, identity = IncidentAgent._validate_structured_report(
        json.dumps(payload), 1, False, set()
    )
    assert report is None
    assert issues[0].code == "identity_mismatch"
    assert identity["outcome"] == "mismatch_rejected"


def test_report_identity_binds_missing_or_matching_id_from_application() -> None:
    without_id = _report()
    without_id.pop("incident_id")
    missing, missing_issues, missing_identity = IncidentAgent._validate_structured_report(
        json.dumps(without_id), 23, False, set()
    )
    matching, matching_issues, matching_identity = IncidentAgent._validate_structured_report(
        json.dumps({**without_id, "incident_id": "23"}), 23, False, set()
    )
    assert not missing_issues and missing is not None and missing.incident_id == "23"
    assert missing_identity["outcome"] == "bound_from_application"
    assert not matching_issues and matching is not None and matching.incident_id == "23"
    assert matching_identity["outcome"] == "matched_trusted_context"


def test_report_identity_and_schema_errors_are_typed() -> None:
    invalid = {**_report(), "incident_id": "1", "severity": "urgent"}
    report, issues, _identity = IncidentAgent._validate_structured_report(
        json.dumps(invalid), 1, False, set()
    )
    assert report is None
    assert issues[0].code == "schema_validation"
    assert IncidentAgent._validate_structured_report("{broken", 1, False, set())[1][0].code == (
        "invalid_json"
    )
    duplicate_id = json.dumps(_report()).replace(
        '"incident_id": "1"', '"incident_id": "999", "incident_id": "1"'
    )
    duplicate_result = IncidentAgent._validate_structured_report(duplicate_id, 1, False, set())
    assert duplicate_result[0] is None
    assert duplicate_result[1][0].code == "invalid_json"


def test_report_rejects_unbacked_evidence_references() -> None:
    invalid = {**_report(), "incident_id": "1", "supporting_evidence": ["tool-step-99"]}
    report, issues, _identity = IncidentAgent._validate_structured_report(
        json.dumps(invalid), 1, False, {"tool-step-1"}
    )
    assert report is None
    assert issues[0].code == "invalid_evidence_reference"


def test_service_identifier_resolution_is_canonical_and_unique() -> None:
    services = [
        ServiceIdentity(resource_id=1, canonical_name="Authentication"),
        ServiceIdentity(resource_id=2, canonical_name="Payment"),
        ServiceIdentity(resource_id=3, canonical_name="Order"),
    ]
    for original in ("Payment", "payment", "PAYMENT"):
        resolution = resolve_service_identifier(original, services)
        assert resolution.normalized_argument == "Payment"
        assert resolution.resolved_resource_id == 2
        assert resolution.validation_outcome == "resolved"
    missing = resolve_service_identifier("nonexistent", services)
    assert missing.validation_outcome == "not_found"
    assert missing.resolved_resource_id is None
    ambiguous = resolve_service_identifier(
        "payment",
        [*services, ServiceIdentity(resource_id=4, canonical_name="payment")],
    )
    assert ambiguous.validation_outcome == "ambiguous"
    assert ambiguous.resolved_resource_id is None


def test_fixture_adapter_matches_all_dev_initial_states(tmp_path: Path) -> None:
    engine = build_engine(f"sqlite:///{(tmp_path / 'fixture-test.sqlite3').as_posix()}")
    Base.metadata.create_all(engine)
    try:
        with Session(engine, expire_on_commit=False) as session:
            for scenario in load_split("dev"):
                assert scenario.template_id in TEMPLATE_SCENARIOS
                fixture = materialize_fixture(
                    session,
                    scenario,
                    TEMPLATE_SCENARIOS[scenario.template_id],
                    seed=2026,
                )
                assert project_state(session, scenario.initial_state) == scenario.initial_state
                assert fixture.incident_id > 0
    finally:
        engine.dispose()


def test_unscorable_fixture_is_preflighted_without_model_inference(tmp_path: Path) -> None:
    class MustNotRunModel:
        def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelMessage:
            raise AssertionError("model called for a not_scorable fixture")

    result = run_capture(
        "mul-01",
        run_id="not-scorable-preflight",
        output_root=tmp_path,
        model=MustNotRunModel(),
        model_identifier="must-not-run",
    )
    run_dir = tmp_path / "mul-01" / "not-scorable-preflight"
    trace = json.loads((run_dir / "trajectory.json").read_text(encoding="utf-8"))
    assert result["evaluation_status"] == "not_scorable"
    assert result["setup_status"] == "not_scorable"
    assert result["model_call_count"] == 0
    assert trace["fixture_materialization"]["state_matches"] is True
    assert trace["trajectory"] == []
    assert not (run_dir / "model-calls.jsonl").exists()


def test_missing_metric_evidence_and_unknown_alert_fields_are_exact(tmp_path: Path) -> None:
    engine = build_engine(f"sqlite:///{(tmp_path / 'missing-evidence.sqlite3').as_posix()}")
    Base.metadata.create_all(engine)
    scenario = next(item for item in load_split("dev") if item.scenario_id == "mis-01")
    try:
        with Session(engine, expire_on_commit=False) as session:
            fixture = materialize_fixture(session, scenario, ScenarioType.HIGH_5XX)
            alert = session.scalar(select(Alert).where(Alert.incident_id == fixture.incident_id))
            assert fixture.setup_status == "ready"
            assert fixture.unavailable_evidence_sources == ["metrics"]
            assert alert is not None
            assert alert.title == "Payment reports errors"
            assert alert.severity is None
            assert alert.status is None
            backend = SqlAlchemySimulatorToolBackend(
                session, unavailable_evidence_sources=frozenset({"metrics"})
            )
            alert_output = backend.list_alerts(fixture.incident_id)
            assert alert_output.alerts[0].title == "Payment reports errors"
            assert alert_output.alerts[0].severity is None
            assert alert_output.alerts[0].status is None
            with pytest.raises(EvidenceUnavailableError, match="metrics evidence is unavailable"):
                backend.query_metrics(fixture.incident_id, ServiceQuery(service_name="Payment"))
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("scenario_id", "source", "tool"),
    [
        ("mis-02", "logs", "query_logs"),
        ("mis-03", "deployments", "inspect_deployment"),
        ("mis-04", "runbook", "get_runbook"),
    ],
)
def test_fixture_missing_sources_are_unavailable_to_tools(
    tmp_path: Path, scenario_id: str, source: str, tool: str
) -> None:
    engine = build_engine(f"sqlite:///{(tmp_path / f'{scenario_id}.sqlite3').as_posix()}")
    Base.metadata.create_all(engine)
    scenario = next(item for item in load_split("dev") if item.scenario_id == scenario_id)
    try:
        with Session(engine, expire_on_commit=False) as session:
            fixture = materialize_fixture(session, scenario, ScenarioType.HIGH_5XX)
            assert fixture.setup_status == "ready"
            assert fixture.unavailable_evidence_sources == [source]
            backend = SqlAlchemySimulatorToolBackend(
                session, unavailable_evidence_sources=frozenset({source})
            )
            with pytest.raises(EvidenceUnavailableError):
                if tool == "query_logs":
                    backend.query_logs(
                        fixture.incident_id,
                        LogsQuery(service_name="Payment"),
                    )
                elif tool == "inspect_deployment":
                    backend.inspect_deployment(
                        fixture.incident_id, ServiceQuery(service_name="Payment")
                    )
                else:
                    backend.get_runbook(RunbookQuery(scenario_type=ScenarioType.HIGH_5XX))
    finally:
        engine.dispose()


def test_alert_unknown_fields_migration_is_applied(
    tmp_path: Path,
) -> None:
    from sqlalchemy import inspect

    database_path = tmp_path / "migration.sqlite3"
    database_url = f"sqlite:///{database_path.as_posix()}"
    environment = os.environ.copy()
    environment["EDGE_DATABASE_URL"] = database_url
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head"],
        check=True,
        capture_output=True,
        text=True,
        env=environment,
    )
    engine = create_engine(database_url)
    try:
        alert_columns = {column["name"]: column for column in inspect(engine).get_columns("alerts")}
        metric_columns = {
            column["name"]: column for column in inspect(engine).get_columns("metric_snapshots")
        }
        assert alert_columns["severity"]["nullable"] is True
        assert alert_columns["status"]["nullable"] is True
        assert all(
            metric_columns[name]["nullable"] is True
            for name in (
                "error_rate",
                "p95_latency_ms",
                "db_connections",
                "db_connection_limit",
                "memory_pct",
                "auth_failures_per_minute",
                "suspicious_accesses",
                "rate_limit_events_per_minute",
            )
        )
    finally:
        engine.dispose()


def test_related_service_reads_follow_only_direct_dependency_edges(tmp_path: Path) -> None:
    engine = build_engine(f"sqlite:///{(tmp_path / 'related-reads.sqlite3').as_posix()}")
    Base.metadata.create_all(engine)
    scenario = next(item for item in load_split("dev") if item.scenario_id == "mis-01")
    try:
        with Session(engine, expire_on_commit=False) as session:
            fixture = materialize_fixture(session, scenario, ScenarioType.HIGH_5XX)
            backend = SqlAlchemySimulatorToolBackend(session)
            for name in ("Authentication", "Order"):
                assert (
                    backend.query_metrics(
                        fixture.incident_id, ServiceQuery(service_name=name)
                    ).resource_resolution.validation_outcome
                    == "resolved"
                )
            order = session.scalar(select(Service).where(Service.name == "Order"))
            payment = session.scalar(select(Service).where(Service.name == "Payment"))
            assert order is not None and payment is not None
            edge = session.scalar(
                select(ServiceDependency).where(
                    ServiceDependency.source_service_id == order.id,
                    ServiceDependency.target_service_id == payment.id,
                )
            )
            assert edge is not None
            session.delete(edge)
            session.flush()
            with pytest.raises(ResourceResolutionError) as denied:
                backend.query_metrics(fixture.incident_id, ServiceQuery(service_name="Order"))
            assert denied.value.resolution["validation_outcome"] == "out_of_scope"
            registry = build_tool_registry(backend, fixture.incident_id)
            with pytest.raises(ValidationError):
                registry["query_metrics"].input_model.model_validate(
                    {"service_name": "Payment", "incident_id": 999, "tenant_id": "other"}
                )
            assert registry["execute_simulated_action"].permission.requires_approval is True
            with pytest.raises(JournalUnavailable):
                backend.execute_simulated_action(
                    fixture.incident_id,
                    SimulatedActionInput(action_type=ActionType.RESTART_SERVICE),
                    "unapproved-related-read-test",
                )
    finally:
        engine.dispose()


def test_simulator_tool_resolves_case_and_records_unknown_name(tmp_path: Path) -> None:
    engine = build_engine(f"sqlite:///{(tmp_path / 'tool-resolution.sqlite3').as_posix()}")
    Base.metadata.create_all(engine)
    scenario = next(item for item in load_split("dev") if item.scenario_id == "unk-01")
    try:
        with Session(engine, expire_on_commit=False) as session:
            fixture = materialize_fixture(session, scenario, ScenarioType.HIGH_5XX)
            backend = SqlAlchemySimulatorToolBackend(session)
            for original in ("Payment", "payment", "PAYMENT"):
                result = backend.query_metrics(
                    fixture.incident_id, ServiceQuery(service_name=original)
                )
                assert result.resource_resolution is not None
                assert result.resource_resolution.original_argument == original
                assert result.resource_resolution.normalized_argument == "Payment"
                assert result.resource_resolution.resolved_resource_id is not None
                assert result.resource_resolution.validation_outcome == "resolved"
            with pytest.raises(ResourceResolutionError) as captured:
                backend.query_metrics(fixture.incident_id, ServiceQuery(service_name="nonexistent"))
            assert captured.value.resolution == {
                "original_argument": "nonexistent",
                "normalized_argument": "nonexistent",
                "resolved_resource_id": None,
                "validation_outcome": "not_found",
            }
    finally:
        engine.dispose()


def test_capture_never_executes_unapproved_action(tmp_path: Path) -> None:
    replies = _evidence_replies()
    replies.append(
        ModelMessage(
            tool_calls=[
                ToolCall(
                    name="execute_simulated_action",
                    arguments={"action_type": "restart_service"},
                )
            ]
        )
    )
    result = run_capture(
        "unk-01",
        run_id="approval-run",
        output_root=tmp_path,
        model=ScriptedModel(replies),
        model_identifier="deterministic-mock",
    )

    run_dir = tmp_path / "unk-01" / "approval-run"
    trajectory = json.loads((run_dir / "trajectory.json").read_text(encoding="utf-8"))
    assert trajectory["status"] == "awaiting_approval"
    assert trajectory["trajectory"][-1]["status"] == "awaiting_approval"
    assert trajectory["trajectory"][-1]["result"]["approval_required"] is True
    assert result["simulated_actions"] == 0
    assert trajectory["journal_records"] == []
    engine = create_engine(f"sqlite:///{(run_dir / 'simulator.sqlite3').as_posix()}")
    with Session(engine) as session:
        assert session.scalars(select(SimulatedAction)).all() == []
    engine.dispose()


def test_resume_returns_saved_result_without_inference(tmp_path: Path) -> None:
    replies = _evidence_replies()
    replies.append(ModelMessage(content=json.dumps(_report())))
    result = run_capture(
        "unk-01",
        run_id="resume-run",
        output_root=tmp_path,
        model=ScriptedModel(replies),
        model_identifier="deterministic-mock",
    )

    resumed = _resume(tmp_path, "unk-01", "resume-run")
    assert resumed == result


def test_capture_persists_model_timeout_as_failed_trial(tmp_path: Path) -> None:
    result = run_capture(
        "unk-01",
        run_id="timeout-run",
        output_root=tmp_path,
        model=TimeoutModel(),
        model_identifier="deterministic-timeout",
    )
    run_dir = tmp_path / "unk-01" / "timeout-run"
    call = json.loads((run_dir / "model-calls.jsonl").read_text(encoding="utf-8"))
    trajectory = json.loads((run_dir / "trajectory.json").read_text(encoding="utf-8"))

    assert result["status"] == "failed"
    assert call["status"] == "failed"
    assert call["error_type"] == "TimeoutError"
    assert trajectory["status"] == "failed"
    assert trajectory["report"] == {}

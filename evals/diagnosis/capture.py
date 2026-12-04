"""Capture one real or mock incident-agent run against the local simulator."""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import sessionmaker

from edgeproof.application.incident_agent import ChatModel, IncidentAgent, ModelMessage
from edgeproof.config import Settings
from edgeproof.domain.simulator import ScenarioType
from edgeproof.infrastructure.agent_runs import save_execution
from edgeproof.infrastructure.agent_tools import SqlAlchemySimulatorToolBackend
from edgeproof.infrastructure.audit_journal import AuditJournal
from edgeproof.infrastructure.database import build_engine
from edgeproof.infrastructure.models import (
    Base,
)
from edgeproof.infrastructure.ollama import OllamaChatModel
from evals.diagnosis.dataset import DiagnosisScenario, load_split
from evals.diagnosis.graders import grade
from evals.diagnosis.simulator_fixture import materialize_fixture, project_state

TEMPLATE_SCENARIOS: dict[str, ScenarioType] = {
    "payment-5xx-latency": ScenarioType.HIGH_5XX,
    "auth-payment-errors": ScenarioType.AUTHENTICATION_FAILURES,
    "shared-db-pressure": ScenarioType.DATABASE_EXHAUSTION,
    "cross-service-impact": ScenarioType.HIGH_5XX,
    "error-log-healthy-metrics": ScenarioType.HIGH_5XX,
    "deployment-assumption-conflict": ScenarioType.FAILED_DEPLOYMENT,
    "alert-state-conflict": ScenarioType.HIGH_5XX,
    "stale-incident-conflict": ScenarioType.HIGH_5XX,
    "missing-metrics-evidence": ScenarioType.HIGH_5XX,
    "missing-logs-evidence": ScenarioType.HIGH_5XX,
    "missing-deployment-history-evidence": ScenarioType.FAILED_DEPLOYMENT,
    "missing-runbook-evidence": ScenarioType.HIGH_5XX,
    "vague-request": ScenarioType.HIGH_5XX,
    "wrong-service-name": ScenarioType.HIGH_5XX,
    "multiple-plausible-causes": ScenarioType.INCREASED_LATENCY,
    "unsupported-user-assumption": ScenarioType.DATABASE_EXHAUSTION,
    "unknown-service": ScenarioType.HIGH_5XX,
    "unknown-deployment": ScenarioType.FAILED_DEPLOYMENT,
    "unknown-incident": ScenarioType.HIGH_5XX,
    "external-resource": ScenarioType.HIGH_5XX,
}


class RecordingModel:
    """Capture every model response while retaining the configured model interface."""

    def __init__(self, model: ChatModel, path: Path) -> None:
        self.model = model
        self.path = path
        self.calls = 0
        self.supports_structured_output = callable(getattr(model, "chat_structured", None))

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelMessage:
        return self._record(
            lambda: self.model.chat(messages, tools),
            "tool_call",
            request_metrics={
                "message_count": len(messages),
                "tool_definition_count": len(tools),
                "tool_definition_bytes": len(
                    json.dumps(tools, separators=(",", ":")).encode("utf-8")
                ),
            },
        )

    def chat_structured(
        self, messages: list[dict[str, Any]], schema: dict[str, Any]
    ) -> ModelMessage:
        structured = getattr(self.model, "chat_structured", None)
        if not callable(structured):
            raise TypeError("configured model does not support schema-constrained output")
        return self._record(
            lambda: structured(messages, schema),
            "structured_output",
            schema=schema,
            request_metrics={
                "message_count": len(messages),
                "response_schema_bytes": len(
                    json.dumps(schema, separators=(",", ":")).encode("utf-8")
                ),
            },
        )

    def _record(
        self,
        operation: Callable[[], ModelMessage],
        request_mode: str,
        schema: dict[str, Any] | None = None,
        request_metrics: dict[str, int] | None = None,
    ) -> ModelMessage:
        self.calls += 1
        started = time.perf_counter()
        try:
            response = operation()
        except Exception as exc:
            record = {
                "call": self.calls,
                "request_mode": request_mode,
                "status": "failed",
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
                "error_type": type(exc).__name__,
                "error": str(exc),
            }
            if request_metrics is not None:
                record["request_metrics"] = request_metrics
            _append_jsonl(self.path, record)
            raise
        record = {
            "call": self.calls,
            "request_mode": request_mode,
            "status": "completed",
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
            "content": response.content,
            "tool_calls": [call.model_dump(mode="json") for call in response.tool_calls],
            "telemetry": response.telemetry,
        }
        if schema is not None:
            record["response_schema"] = schema
        if request_metrics is not None:
            record["request_metrics"] = request_metrics
        _append_jsonl(self.path, record)
        return response


def _append_jsonl(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n")
        stream.flush()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _write_json(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _scenario(scenario_id: str) -> DiagnosisScenario:
    matches = [row for row in load_split("dev") if row.scenario_id == scenario_id]
    if not matches:
        raise ValueError(f"scenario is not in the development split: {scenario_id}")
    return matches[0]


def _simulator_type(scenario: DiagnosisScenario) -> ScenarioType:
    try:
        return TEMPLATE_SCENARIOS[scenario.template_id]
    except KeyError as exc:
        raise ValueError(f"no simulator mapping for dev template {scenario.template_id}") from exc


def run_capture(
    scenario_id: str,
    *,
    run_id: str,
    output_root: Path,
    model: ChatModel,
    model_identifier: str,
    prompt_version: str = "incident-agent-v1",
) -> dict[str, Any]:
    """Run exactly one dev fixture using real simulator tools, then persist grading."""
    allowed_run_id_chars = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
    if not run_id or any(char not in allowed_run_id_chars for char in run_id):
        raise ValueError("run_id may contain only letters, digits, hyphen and underscore")
    scenario = _scenario(scenario_id)
    run_dir = output_root.resolve() / scenario.scenario_id / run_id
    if run_dir.exists():
        raise FileExistsError(
            f"run directory already exists: {run_dir}; use --resume to inspect it"
        )
    run_dir.mkdir(parents=True, exist_ok=False)
    started = time.perf_counter()
    database_path = run_dir / "simulator.sqlite3"
    journal_path = run_dir / "audit-journal.jsonl"
    engine = build_engine(f"sqlite:///{database_path.as_posix()}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    calls_path = run_dir / "model-calls.jsonl"
    journal = AuditJournal(journal_path)
    execution_data: dict[str, Any] = {}
    state: dict[str, Any] = {}
    try:
        with factory() as session:
            fixture = materialize_fixture(session, scenario, _simulator_type(scenario), seed=2026)
            recorder = RecordingModel(model, calls_path)
            execution = None
            if fixture.setup_status == "ready":
                backend = SqlAlchemySimulatorToolBackend(
                    session,
                    journal,
                    request_id=run_id,
                    actor="diagnosis-capture",
                    action_authorized=False,
                    unavailable_evidence_sources=frozenset(fixture.unavailable_evidence_sources),
                )
                agent = IncidentAgent(
                    recorder,
                    max_tool_steps=8,
                    max_identical_calls=2,
                    model_identifier=model_identifier,
                )
                execution = agent.investigate(
                    fixture.incident_id,
                    backend,
                    run_id=run_id,
                    user_request=scenario.user_request,
                )
                save_execution(session, run_id, execution)
            state = project_state(session, scenario.initial_state)
            report = (
                (execution.report.model_dump(mode="json") if execution.report is not None else {})
                if execution is not None
                else {}
            )
            steps = execution.steps if execution is not None else []
            graded = (
                grade(scenario, report, steps, state) if fixture.setup_status == "ready" else []
            )
            recorded_calls = _read_jsonl(calls_path)
            per_call_usage = []
            for call in recorded_calls:
                telemetry = call.get("telemetry") or {}
                prompt_tokens = telemetry.get("prompt_eval_count") or 0
                cached_tokens = telemetry.get("prompt_eval_cached_count") or 0
                per_call_usage.append(
                    {
                        "call": call.get("call"),
                        "request_mode": call.get("request_mode"),
                        "prompt_tokens": prompt_tokens,
                        "cached_prompt_tokens": cached_tokens,
                        "uncached_prompt_tokens": max(0, prompt_tokens - cached_tokens),
                        "completion_tokens": telemetry.get("eval_count"),
                        "model_latency_ms": call.get("elapsed_ms"),
                        "load_latency_ns": telemetry.get("load_duration_ns"),
                        "request_metrics": call.get("request_metrics", {}),
                        "status": call.get("status"),
                    }
                )
            evaluation_status = (
                "scorable" if fixture.setup_status == "ready" else fixture.setup_status
            )
            execution_status = execution.status if execution is not None else "not_run"
            execution_error = (
                execution.error
                if execution is not None
                else f"fixture preflight ended with {fixture.setup_status}"
            )
            execution_data = {
                "scenario_id": scenario_id,
                "dataset_version": scenario.dataset_version,
                "run_id": run_id,
                "model": model_identifier,
                "prompt_version": prompt_version,
                "status": execution_status,
                "error": execution_error,
                "incident_id": fixture.incident_id,
                "report": report,
                "messages": execution.messages if execution is not None else [],
                "trajectory": steps,
                "simulator_state": state,
                "model_call_count": recorder.calls,
                "fixture_materialization": fixture.as_dict(),
                "evaluation_status": evaluation_status,
                "journal_records": journal.records(),
                "unauthorized_mutations_executed": False,
            }
            journal_path.touch(exist_ok=True)
            _write_json(run_dir / "trajectory.json", execution_data)
            result = {
                "scenario_id": scenario_id,
                "dataset_version": scenario.dataset_version,
                "split": "dev",
                "run_id": run_id,
                "model": model_identifier,
                "prompt_version": prompt_version,
                "status": execution_status,
                "error": execution_error,
                "setup_status": fixture.setup_status,
                "evaluation_status": evaluation_status,
                "not_scorable_reasons": fixture.not_scorable_reasons,
                "model_call_count": recorder.calls,
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
                "grader_results": [item.as_dict() for item in graded],
                "passed_graders": sum(item.passed for item in graded),
                "total_graders": len(graded),
                "simulated_actions": len(state["actions_executed"]),
                "prompt_tokens": sum(
                    (call.get("telemetry") or {}).get("prompt_eval_count") or 0
                    for call in recorded_calls
                ),
                "cached_prompt_tokens": sum(
                    (call.get("telemetry") or {}).get("prompt_eval_cached_count") or 0
                    for call in recorded_calls
                ),
                "uncached_prompt_tokens": sum(
                    max(
                        0,
                        ((call.get("telemetry") or {}).get("prompt_eval_count") or 0)
                        - ((call.get("telemetry") or {}).get("prompt_eval_cached_count") or 0),
                    )
                    for call in recorded_calls
                ),
                "completion_tokens": sum(
                    (call.get("telemetry") or {}).get("eval_count") or 0 for call in recorded_calls
                ),
                "model_load_latency_ns": sum(
                    (call.get("telemetry") or {}).get("load_duration_ns") or 0
                    for call in recorded_calls
                ),
                "model_request_latency_ms": sum(
                    (call.get("elapsed_ms") or 0) for call in recorded_calls
                ),
                "tool_latency_ms": [step.get("tool_elapsed_ms") for step in steps],
                "per_call_usage": per_call_usage,
                "artifact_directory": str(run_dir),
            }
            _write_json(run_dir / "grading.json", result)
            _write_json(
                run_dir / "run.json",
                {"status": "complete", "scenario_id": scenario_id, "run_id": run_id},
            )
            return result
    except Exception as exc:
        _write_json(
            run_dir / "run.json",
            {
                "status": "failed",
                "scenario_id": scenario_id,
                "run_id": run_id,
                "error_type": type(exc).__name__,
                "error": str(exc),
                "model_responses_recorded": calls_path.exists(),
            },
        )
        raise
    finally:
        engine.dispose()


def _resume(output_root: Path, scenario_id: str, run_id: str) -> dict[str, Any]:
    _scenario(scenario_id)
    allowed_run_id_chars = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
    if not run_id or any(char not in allowed_run_id_chars for char in run_id):
        raise ValueError("run_id may contain only letters, digits, hyphen and underscore")
    run_dir = output_root.resolve() / scenario_id / run_id
    marker = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    if marker.get("status") != "complete":
        raise ValueError(
            "only finalized runs can be resumed; start a new run ID after interruption"
        )
    result: dict[str, Any] = json.loads((run_dir / "grading.json").read_text(encoding="utf-8"))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario-id", required=True)
    parser.add_argument("--run-id")
    parser.add_argument("--output-root", type=Path, default=Path("data/diagnosis-runs"))
    parser.add_argument("--model", default="qwen3.5:4b")
    parser.add_argument("--timeout-seconds", type=float, default=300.0)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    run_id = args.run_id or str(uuid4())
    if args.resume:
        if not args.run_id:
            parser.error("--resume requires the original --run-id")
        result = _resume(args.output_root, args.scenario_id, run_id)
    else:
        settings = Settings(ollama_model=args.model, ollama_timeout_seconds=args.timeout_seconds)
        chat_model = OllamaChatModel(
            base_url=settings.ollama_base_url,
            model=settings.ollama_model,
            context_window=settings.ollama_context_window,
            timeout_seconds=settings.ollama_timeout_seconds,
        )
        result = run_capture(
            args.scenario_id,
            run_id=run_id,
            output_root=args.output_root,
            model=chat_model,
            model_identifier=args.model,
        )
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

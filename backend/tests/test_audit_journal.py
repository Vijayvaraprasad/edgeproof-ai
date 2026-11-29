"""Crash, outage, integrity, and fail-closed tests for the write-ahead journal."""

# Test callbacks mirror SQLAlchemy's dynamically typed event signatures.
# ruff: noqa: ANN401, S105

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from edgeproof.application.incident_agent import AgentExecution
from edgeproof.application.simulator import create_scenario, perform_action, reset_simulator
from edgeproof.config import Settings
from edgeproof.domain.simulator import ActionType, ScenarioType
from edgeproof.infrastructure.agent_runs import save_execution
from edgeproof.infrastructure.audit_journal import AuditJournal, JournalConflict, JournalUnavailable
from edgeproof.infrastructure.models import (
    AgentRun,
    AgentStep,
    Base,
    Incident,
    Service,
    SimulatedAction,
)


@pytest.fixture
def database(scratch_path: Path) -> Any:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        reset_simulator(session, seed=51)
        incident = create_scenario(session, ScenarioType.HIGH_5XX, seed=51)
        yield session, incident.id, AuditJournal(scratch_path / "journal.jsonl")
    engine.dispose()


def _execute(
    session: Session,
    journal: AuditJournal,
    incident_id: int,
    *,
    key: str = "test-action-key",
    action_type: ActionType = ActionType.RESTART_SERVICE,
    params: dict[str, Any] | None = None,
    execute: Callable[[str], SimulatedAction] | None = None,
) -> SimulatedAction:
    values = params or {}
    return journal.execute_action(
        session,
        request_id="request-test-01",
        idempotency_key=key,
        actor="operator-test",
        action_type=action_type.value,
        resource_id=f"incident:{incident_id}",
        policy_decision="explicit_approval_granted",
        action_parameters=values,
        execute=execute
        or (lambda idem: perform_action(session, incident_id, action_type, values, idem)),
    )


def _latest(records: list[dict[str, Any]], key: str) -> dict[str, Any]:
    return [row for row in records if row["idempotency_key"] == key][-1]


def test_successful_action_has_durable_intent_and_terminal_audit(database: Any) -> None:
    session, incident_id, journal = database
    action = _execute(session, journal, incident_id)
    records = journal.records()
    event_records = [row for row in records if row["event_id"] == records[0]["event_id"]]
    assert [row["state"] for row in event_records] == ["INTENT", "EXECUTED", "RECONCILED"]
    assert event_records[-1]["action_id"] == action.id
    assert event_records[-1]["action_result"]["status"] == action.status
    assert event_records[0]["request_id"] == "request-test-01"
    assert event_records[0]["actor"] == "operator-test"
    assert event_records[0]["policy_decision"] == "explicit_approval_granted"
    assert session.scalar(select(func.count()).select_from(SimulatedAction)) == 1
    assert session.scalar(select(Service).where(Service.name == "Payment")).restart_count == 1  # type: ignore[union-attr]


def test_database_unavailable_before_action_fails_closed(database: Any) -> None:
    session, incident_id, journal = database
    called = False

    def unavailable(*_: Any, **__: Any) -> None:
        raise OperationalError("SELECT", {}, OSError("database unavailable"))

    def fail_query(
        _conn: Any, _cursor: Any, _statement: str, _parameters: Any, _context: Any, _many: bool
    ) -> None:
        unavailable()

    event.listen(session.bind, "before_cursor_execute", fail_query)
    try:

        def execute(_: str) -> SimulatedAction:
            nonlocal called
            called = True
            raise AssertionError("mutation callback must not run")

        with pytest.raises(OperationalError):
            _execute(session, journal, incident_id, execute=execute)
    finally:
        event.remove(session.bind, "before_cursor_execute", fail_query)
    assert not called
    assert journal.records() == []
    service = session.scalar(select(Service).where(Service.name == "Payment"))
    assert service is not None and service.restart_count == 0
    assert session.scalar(select(func.count()).select_from(SimulatedAction)) == 0


def test_database_failure_during_action_leaves_intent_and_recovery_marks_failed(
    database: Any,
) -> None:
    session, incident_id, journal = database

    def fail_action_insert(
        _conn: Any,
        _cursor: Any,
        statement: str,
        _parameters: Any,
        _context: Any,
        _many: bool,
    ) -> None:
        if statement.startswith("INSERT INTO simulated_actions"):
            raise OperationalError(statement, {}, OSError("injected action write failure"))

    event.listen(session.bind, "before_cursor_execute", fail_action_insert)
    with pytest.raises(OperationalError):
        _execute(session, journal, incident_id)
    event.remove(session.bind, "before_cursor_execute", fail_action_insert)
    session.rollback()
    assert _latest(journal.records(), "test-action-key")["state"] == "INTENT"
    assert journal.reconcile(session) == {"reconciled": 0, "failed": 1, "unresolved": 0}
    assert _latest(journal.records(), "test-action-key")["state"] == "FAILED"
    assert session.scalar(select(func.count()).select_from(SimulatedAction)) == 0
    service = session.scalar(select(Service).where(Service.name == "Payment"))
    assert service is not None and service.restart_count == 0


def test_database_failure_after_commit_recovers_without_duplicate_execution(
    database: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, incident_id, journal = database
    original = journal._append_unlocked
    writes = 0

    def fail_executed(entry: dict[str, Any], records: list[dict[str, Any]]) -> dict[str, Any]:
        nonlocal writes
        writes += 1
        if writes == 2:
            raise JournalUnavailable("injected failure after SQLite commit")
        return original(entry, records)

    monkeypatch.setattr(journal, "_append_unlocked", fail_executed)
    with pytest.raises(JournalUnavailable):
        _execute(session, journal, incident_id)
    monkeypatch.setattr(journal, "_append_unlocked", original)
    service = session.scalar(select(Service).where(Service.name == "Payment"))
    assert service is not None and service.restart_count == 1
    assert session.scalar(select(func.count()).select_from(SimulatedAction)) == 1
    assert _latest(journal.records(), "test-action-key")["state"] == "INTENT"
    assert journal.reconcile(session) == {"reconciled": 1, "failed": 0, "unresolved": 0}
    assert _latest(journal.records(), "test-action-key")["state"] == "RECONCILED"
    assert _execute(session, journal, incident_id).id == 1
    assert service.restart_count == 1
    assert session.scalar(select(func.count()).select_from(SimulatedAction)) == 1


@pytest.mark.parametrize("failure", ["journal-unavailable", "directory-unwritable", "full"])
def test_journal_persistence_failures_never_start_mutation(
    database: Any, scratch_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    session, incident_id, journal = database
    if failure == "journal-unavailable":
        blocked = scratch_path / "file-not-directory"
        blocked.write_text("block", encoding="utf-8")
        journal = AuditJournal(blocked / "journal.jsonl")
    elif failure == "full":
        journal = AuditJournal(scratch_path / "full.jsonl", max_bytes=1024)
    else:

        def no_lock() -> Any:
            raise JournalUnavailable("directory unwritable")

        monkeypatch.setattr(journal, "_exclusive", no_lock)
    called = False

    def execute(_: str) -> SimulatedAction:
        nonlocal called
        called = True
        raise AssertionError("action must fail closed")

    with pytest.raises(JournalUnavailable):
        _execute(session, journal, incident_id, execute=execute)
    assert not called
    service = session.scalar(select(Service).where(Service.name == "Payment"))
    assert service is not None and service.restart_count == 0
    assert session.scalar(select(func.count()).select_from(SimulatedAction)) == 0


def test_duplicate_key_replays_result_without_second_mutation(database: Any) -> None:
    session, incident_id, journal = database
    first = _execute(session, journal, incident_id)
    second = _execute(session, journal, incident_id)
    assert second.id == first.id
    service = session.scalar(select(Service).where(Service.name == "Payment"))
    assert service is not None and service.restart_count == 1
    assert session.scalar(select(func.count()).select_from(SimulatedAction)) == 1
    with pytest.raises(JournalConflict):
        _execute(
            session,
            journal,
            incident_id,
            action_type=ActionType.SCALE_REPLICAS,
            params={"target_replicas": 2},
        )


def test_recovery_imports_legacy_action_rows_without_reexecution(database: Any) -> None:
    session, incident_id, journal = database
    perform_action(
        session,
        incident_id,
        ActionType.RESTART_SERVICE,
        {},
        "pre-journal-action-key",
    )
    service = session.scalar(select(Service).where(Service.name == "Payment"))
    assert service is not None and service.restart_count == 1
    counts = journal.reconcile(session)
    assert counts == {"reconciled": 0, "failed": 0, "unresolved": 0}
    event_rows = [
        row for row in journal.records() if row["idempotency_key"] == "pre-journal-action-key"
    ]
    assert [row["state"] for row in event_rows] == ["INTENT", "EXECUTED", "RECONCILED"]
    assert "approval evidence unavailable" in event_rows[0]["policy_decision"]
    _execute(session, journal, incident_id, key="fresh-action-after-import")
    assert service.restart_count == 2
    assert session.scalar(select(func.count()).select_from(SimulatedAction)) == 2


@pytest.mark.parametrize("damage", ["partial-tail", "checksum", "sequence-gap"])
def test_interrupted_or_corrupted_journal_fails_closed(database: Any, damage: str) -> None:
    session, incident_id, journal = database
    _execute(session, journal, incident_id)
    raw = journal.path.read_bytes()
    if damage == "partial-tail":
        journal.path.write_bytes(raw + b'{"sequence":')
    else:
        rows = [json.loads(line) for line in raw.splitlines()]
        if damage == "checksum":
            rows[0]["actor"] = "tampered"
        else:
            rows[1]["sequence"] += 1
        journal.path.write_bytes(b"".join((json.dumps(row) + "\n").encode() for row in rows))
    with pytest.raises(JournalUnavailable):
        journal.records()
    called = False

    def no_execution(_: str) -> SimulatedAction:
        nonlocal called
        called = True
        raise AssertionError("corrupt journal must block state changes")

    with pytest.raises(JournalUnavailable):
        _execute(session, journal, incident_id, key="after-corruption", execute=no_execution)
    service = session.scalar(select(Service).where(Service.name == "Payment"))
    assert not called
    assert service is not None and service.restart_count == 1
    assert session.scalar(select(func.count()).select_from(SimulatedAction)) == 1


def test_interrupted_recovery_is_idempotent(database: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    session, incident_id, journal = database
    original = journal._append_unlocked
    writes = 0

    def fail_reconcile(entry: dict[str, Any], records: list[dict[str, Any]]) -> dict[str, Any]:
        nonlocal writes
        writes += 1
        if writes == 2:
            raise JournalUnavailable("simulated crash after EXECUTED")
        return original(entry, records)

    monkeypatch.setattr(journal, "_append_unlocked", fail_reconcile)
    with pytest.raises(JournalUnavailable):
        _execute(session, journal, incident_id)
    monkeypatch.setattr(journal, "_append_unlocked", original)
    # Simulate a crash after the DB commit and before the journal EXECUTED record.
    # First recovery creates EXECUTED, then injected failure interrupts reconciliation.
    interrupted = False

    def fail_second_recovery_append(
        entry: dict[str, Any], records: list[dict[str, Any]]
    ) -> dict[str, Any]:
        nonlocal interrupted
        if entry["state"] == "RECONCILED" and not interrupted:
            interrupted = True
            raise JournalUnavailable("simulated process interruption")
        return original(entry, records)

    monkeypatch.setattr(journal, "_append_unlocked", fail_second_recovery_append)
    with pytest.raises(JournalUnavailable):
        journal.reconcile(session)
    monkeypatch.setattr(journal, "_append_unlocked", original)
    assert _latest(journal.records(), "test-action-key")["state"] == "EXECUTED"
    assert journal.reconcile(session) == {"reconciled": 1, "failed": 0, "unresolved": 0}
    assert journal.reconcile(session) == {"reconciled": 0, "failed": 0, "unresolved": 0}
    assert session.scalar(select(func.count()).select_from(SimulatedAction)) == 1
    service = session.scalar(select(Service).where(Service.name == "Payment"))
    assert service is not None and service.restart_count == 1


def test_partial_agent_trajectory_failure_leaves_complete_action_audit(
    database: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, incident_id, journal = database
    _execute(session, journal, incident_id)
    execution = AgentExecution(
        incident_id=incident_id,
        status="completed",
        report=None,
        pending_tool_call=None,
        messages=[],
        steps=[
            {
                "sequence": 1,
                "tool": "execute_simulated_action",
                "arguments": {"action_type": "restart_service"},
                "result": {"status": "succeeded"},
                "status": "succeeded",
            }
        ],
        model="test",
    )

    def fail_agent_run(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        if statement.startswith("INSERT INTO agent_steps"):
            raise OperationalError(
                statement, {}, OSError("injected trajectory persistence failure")
            )

    event.listen(session.bind, "before_cursor_execute", fail_agent_run)
    try:
        with pytest.raises(OperationalError):
            save_execution(session, "run-with-action", execution)
    finally:
        event.remove(session.bind, "before_cursor_execute", fail_agent_run)
        session.rollback()
    # AgentRun/AgentStep are persisted by a later transaction. Their failure
    # cannot erase the independent durable action event or SQLite action row.
    assert _latest(journal.records(), "test-action-key")["state"] == "RECONCILED"
    assert session.scalar(select(func.count()).select_from(SimulatedAction)) == 1
    assert session.scalar(select(func.count()).select_from(Incident)) == 1
    assert session.scalar(select(func.count()).select_from(AgentRun)) == 0
    assert session.scalar(select(func.count()).select_from(AgentStep)) == 0


def test_api_rejects_unapproved_direct_action_and_journals_authorized_action(
    scratch_path: Path,
) -> None:
    from edgeproof.api.main import create_app

    engine = create_engine(f"sqlite:///{(scratch_path / 'api.db').as_posix()}")
    Base.metadata.create_all(engine)
    with Session(engine) as seed_session:
        reset_simulator(seed_session, seed=54)
        incident = create_scenario(seed_session, ScenarioType.HIGH_5XX, seed=54)
        incident_id = incident.id
    token = "test-operator-token"
    app = create_app(
        Settings(
            database_url=f"sqlite:///{(scratch_path / 'api.db').as_posix()}",
            agent_approval_token=token,
            audit_journal_path=scratch_path / "api-journal.jsonl",
        ),
        engine,
    )
    with TestClient(app) as client:
        url = f"/v1/simulator/incidents/{incident_id}/actions"
        payload = {
            "action_type": "restart_service",
            "idempotency_key": "authorized-http-action",
        }
        rejected = client.post(url, json=payload)
        assert rejected.status_code == 403
        accepted = client.post(
            url,
            json=payload,
            headers={"X-EdgeProof-Approval-Token": token},
        )
        assert accepted.status_code == 201
        assert accepted.json()["idempotency_key"] == "authorized-http-action"
        event_rows = app.state.audit_journal.records()
        assert [row["state"] for row in event_rows] == ["INTENT", "EXECUTED", "RECONCILED"]
        assert event_rows[0]["policy_decision"] == "operator_token_accepted"
        recovered = client.post(
            "/v1/simulator/audit/recover",
            headers={"X-EdgeProof-Approval-Token": token},
        )
        assert recovered.status_code == 200
        assert recovered.json() == {"reconciled": 0, "failed": 0, "unresolved": 0}
    with Session(engine) as check_session:
        assert check_session.scalar(select(func.count()).select_from(SimulatedAction)) == 1
        service = check_session.scalar(select(Service).where(Service.name == "Payment"))
        assert service is not None and service.restart_count == 1
    engine.dispose()


def test_api_database_outage_returns_correlated_503_without_action(app: Any) -> None:
    engine = app.state.database_engine
    Base.metadata.create_all(engine)
    token = "test-operator-token"
    app.state.settings = Settings(
        database_url=app.state.settings.database_url,
        agent_approval_token=token,
        audit_journal_path=app.state.audit_journal.path,
    )
    with Session(engine) as session:
        reset_simulator(session, seed=52)
        incident = create_scenario(session, ScenarioType.HIGH_5XX, seed=52)

    def fail_query(
        _conn: Any, _cursor: Any, _statement: str, _parameters: Any, _context: Any, _many: bool
    ) -> None:
        raise OperationalError("SELECT", {}, OSError("database unavailable"))

    event.listen(engine, "before_cursor_execute", fail_query)
    try:
        with TestClient(app) as client:
            response = client.post(
                f"/v1/simulator/incidents/{incident.id}/actions",
                json={"action_type": "restart_service", "idempotency_key": "db-down-action"},
                headers={"X-EdgeProof-Approval-Token": token},
            )
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "database_unavailable"
        assert response.headers["x-request-id"] == response.json()["error"]["request_id"]
    finally:
        event.remove(engine, "before_cursor_execute", fail_query)
    with Session(engine) as session:
        service = session.scalar(select(Service).where(Service.name == "Payment"))
        assert service is not None and service.restart_count == 0
        assert session.scalar(select(func.count()).select_from(SimulatedAction)) == 0
    assert app.state.audit_journal.records() == []


def test_api_journal_unavailable_returns_typed_correlated_error_without_action(
    app: Any, scratch_path: Path
) -> None:
    engine = app.state.database_engine
    Base.metadata.create_all(engine)
    token = "test-operator-token"
    app.state.settings = Settings(
        database_url=app.state.settings.database_url,
        agent_approval_token=token,
        audit_journal_path=scratch_path / "unused.jsonl",
    )
    blocked = scratch_path / "not-a-directory"
    blocked.write_text("prevents creation below this path", encoding="utf-8")
    app.state.audit_journal = AuditJournal(blocked / "audit.jsonl")
    with Session(engine) as session:
        reset_simulator(session, seed=53)
        incident = create_scenario(session, ScenarioType.HIGH_5XX, seed=53)
    with TestClient(app) as client:
        response = client.post(
            f"/v1/simulator/incidents/{incident.id}/actions",
            json={"action_type": "restart_service", "idempotency_key": "journal-down-action"},
            headers={"X-EdgeProof-Approval-Token": token},
        )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "audit_journal_unavailable"
    assert response.headers["x-request-id"] == response.json()["error"]["request_id"]
    with Session(engine) as session:
        service = session.scalar(select(Service).where(Service.name == "Payment"))
        assert service is not None and service.restart_count == 0
        assert session.scalar(select(func.count()).select_from(SimulatedAction)) == 0

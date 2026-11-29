"""Bounded, append-only local write-ahead journal for simulator mutations."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from edgeproof.application.errors import FailClosedOperation
from edgeproof.infrastructure.models import Incident, SimulatedAction, SimulatorMaintenanceEvent

_GENESIS = "0" * 64
_ALLOWED = {
    "INTENT": {"EXECUTED", "FAILED"},
    "EXECUTED": {"RECONCILED", "FAILED"},
    "RECONCILED": set(),
    "FAILED": set(),
}
_VOLATILE = {"sequence", "previous_checksum", "checksum"}


class JournalError(FailClosedOperation):
    """Base error for fail-closed journal operations."""


class JournalUnavailable(JournalError):
    """Journal is unreadable, unwritable, corrupted, incomplete, or full."""


class JournalConflict(JournalError):
    """An idempotency key is already bound to another or unresolved request."""


class AuditJournal:
    """Checksummed JSONL journal with a strict storage cap and OS file lock."""

    def __init__(self, path: Path, max_bytes: int = 64 * 1024 * 1024) -> None:
        if max_bytes < 1024:
            raise ValueError("journal max_bytes must be at least 1024")
        self.path = path
        self.max_bytes = max_bytes
        self._thread_lock = threading.RLock()

    @contextmanager
    def _exclusive(self) -> Iterator[None]:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            lock_path = self.path.with_name(self.path.name + ".lock")
            with self._thread_lock, lock_path.open("a+b") as lock_file:
                if os.name == "nt":
                    import msvcrt

                    lock_file.seek(0, os.SEEK_END)
                    if lock_file.tell() == 0:
                        lock_file.write(b"0")
                        lock_file.flush()
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
                    try:
                        yield
                    finally:
                        lock_file.seek(0)
                        msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)  # type: ignore[attr-defined]
                    try:
                        yield
                    finally:
                        fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)  # type: ignore[attr-defined]
        except JournalError:
            raise
        except OSError as exc:
            raise JournalUnavailable("audit journal lock or directory is unavailable") from exc

    def records(self) -> list[dict[str, Any]]:
        """Read and validate all retained journal records."""
        with self._exclusive():
            return self._read_unlocked()

    def execute_action(
        self,
        session: Session,
        *,
        request_id: str,
        idempotency_key: str,
        actor: str,
        action_type: str,
        resource_id: str,
        policy_decision: str,
        action_parameters: dict[str, Any],
        execute: Callable[[str], SimulatedAction],
    ) -> SimulatedAction:
        """Write INTENT durably, execute at most once, and record its outcome."""
        with self._exclusive():
            records = self._read_unlocked()
            counts = self._reconcile_unlocked(session, records)
            if counts["unresolved"]:
                raise JournalConflict("an earlier action has an unresolved commit outcome")
            records = self._read_unlocked()
            previous = self._latest_by_key(records, idempotency_key)
            if previous is not None:
                same_intent = all(
                    previous.get(field) == value
                    for field, value in (
                        ("action_type", action_type),
                        ("resource_id", resource_id),
                        ("actor", actor),
                        ("policy_decision", policy_decision),
                        ("action_parameters", action_parameters),
                    )
                )
                if not same_intent:
                    raise JournalConflict("idempotency key is already bound to another action")
                if previous["state"] == "RECONCILED":
                    existing = session.scalar(
                        select(SimulatedAction).where(
                            SimulatedAction.idempotency_key == idempotency_key
                        )
                    )
                    if existing is not None:
                        self._validate_action_match(previous, existing)
                        return existing
                raise JournalConflict("idempotency key cannot be executed again")
            preexisting = session.scalar(
                select(SimulatedAction).where(SimulatedAction.idempotency_key == idempotency_key)
            )
            if preexisting is not None:
                raise JournalConflict("simulator action exists without a matching journal event")

            intent_data = {
                "event_id": str(uuid4()),
                "request_id": request_id,
                "action_id": None,
                "idempotency_key": idempotency_key,
                "actor": actor,
                "action_type": action_type,
                "resource_id": resource_id,
                "policy_decision": policy_decision,
                "action_parameters": action_parameters,
                "timestamp": datetime.now(UTC).isoformat(),
                "state": "INTENT",
            }
            self._ensure_action_capacity(intent_data, records)
            intent = self._append_unlocked(intent_data, records)
            # Any exception leaves INTENT in place. Recovery checks SQLite and
            # refuses to replay when it cannot prove the action did not commit.
            action = execute(idempotency_key)
            self._validate_action_match(intent, action)
            executed = self._append_unlocked(
                self._action_executed_data(intent, action), [*records, intent]
            )
            self._append_unlocked(
                self._transition_data(executed, "RECONCILED", action.id),
                [*records, intent, executed],
            )
            return action

    def reconcile(self, session: Session) -> dict[str, int]:
        """Reconcile outstanding events against action rows; never replay."""
        with self._exclusive():
            return self._reconcile_unlocked(session, self._read_unlocked())

    def execute_incident_creation(
        self,
        session: Session,
        *,
        request_id: str,
        idempotency_key: str,
        actor: str,
        scenario_type: str,
        seed: int,
        execute: Callable[[str], Incident],
    ) -> Incident:
        """Journal and deduplicate the agent's approved incident-creation tool."""
        resource = f"scenario:{scenario_type}:seed:{seed}"
        params = {"scenario_type": scenario_type, "seed": seed}
        with self._exclusive():
            records = self._read_unlocked()
            counts = self._reconcile_unlocked(session, records)
            if counts["unresolved"]:
                raise JournalConflict("an earlier action has an unresolved commit outcome")
            records = self._read_unlocked()
            previous = self._latest_by_key(records, idempotency_key)
            if previous is not None:
                if (
                    previous["action_type"] != "create_incident"
                    or previous["resource_id"] != resource
                    or previous["actor"] != actor
                    or previous["action_parameters"] != params
                ):
                    raise JournalConflict("idempotency key is already bound to another operation")
                if previous["state"] == "RECONCILED":
                    existing = session.scalar(
                        select(Incident).where(Incident.idempotency_key == idempotency_key)
                    )
                    if (
                        existing is not None
                        and existing.scenario_type == scenario_type
                        and existing.seed == seed
                    ):
                        return existing
                raise JournalConflict("incident creation key cannot be replayed")
            if (
                session.scalar(select(Incident).where(Incident.idempotency_key == idempotency_key))
                is not None
            ):
                raise JournalConflict("incident exists without a matching journal intent")
            intent_data = {
                "event_id": str(uuid4()),
                "request_id": request_id,
                "action_id": None,
                "idempotency_key": idempotency_key,
                "actor": actor,
                "action_type": "create_incident",
                "resource_id": resource,
                "policy_decision": "explicit_approval_granted",
                "action_parameters": params,
                "timestamp": datetime.now(UTC).isoformat(),
                "state": "INTENT",
            }
            self._ensure_action_capacity(intent_data, records)
            intent = self._append_unlocked(intent_data, records)
            incident = execute(idempotency_key)
            if (
                incident.idempotency_key != idempotency_key
                or incident.scenario_type != scenario_type
                or incident.seed != seed
            ):
                raise JournalUnavailable("incident result does not match journal intent")
            executed_data = self._transition_data(intent, "EXECUTED")
            executed_data["result_resource_id"] = f"incident:{incident.id}"
            executed = self._append_unlocked(executed_data, [*records, intent])
            self._append_unlocked(
                self._transition_data(executed, "RECONCILED"), [*records, intent, executed]
            )
            return incident

    def execute_reset(
        self,
        session: Session,
        *,
        request_id: str,
        idempotency_key: str,
        actor: str,
        seed: int,
        execute: Callable[[str], dict[str, Any]],
    ) -> dict[str, Any]:
        """Journal an authenticated reset and deduplicate it through its DB marker."""
        params = {"seed": seed}
        with self._exclusive():
            records = self._read_unlocked()
            counts = self._reconcile_unlocked(session, records)
            if counts["unresolved"]:
                raise JournalConflict("an earlier action has an unresolved commit outcome")
            records = self._read_unlocked()
            previous = self._latest_by_key(records, idempotency_key)
            if previous is not None:
                if (
                    previous["action_type"] != "reset_simulator"
                    or previous["resource_id"] != "simulator"
                    or previous["actor"] != actor
                    or previous["action_parameters"] != params
                ):
                    raise JournalConflict("idempotency key is already bound to another operation")
                if previous["state"] == "RECONCILED":
                    existing = session.scalar(
                        select(SimulatorMaintenanceEvent).where(
                            SimulatorMaintenanceEvent.idempotency_key == idempotency_key
                        )
                    )
                    if existing is not None and existing.parameters == params:
                        return existing.result
                raise JournalConflict("reset key cannot be replayed")
            if (
                session.scalar(
                    select(SimulatorMaintenanceEvent).where(
                        SimulatorMaintenanceEvent.idempotency_key == idempotency_key
                    )
                )
                is not None
            ):
                raise JournalConflict("maintenance event exists without matching journal intent")
            intent_data = {
                "event_id": str(uuid4()),
                "request_id": request_id,
                "action_id": None,
                "idempotency_key": idempotency_key,
                "actor": actor,
                "action_type": "reset_simulator",
                "resource_id": "simulator",
                "policy_decision": "operator_token_accepted",
                "action_parameters": params,
                "timestamp": datetime.now(UTC).isoformat(),
                "state": "INTENT",
            }
            self._ensure_action_capacity(intent_data, records)
            intent = self._append_unlocked(intent_data, records)
            result = execute(idempotency_key)
            marker = session.scalar(
                select(SimulatorMaintenanceEvent).where(
                    SimulatorMaintenanceEvent.idempotency_key == idempotency_key
                )
            )
            if marker is None or marker.parameters != params or marker.result != result:
                raise JournalUnavailable("reset result does not match durable simulator marker")
            executed_data = self._transition_data(intent, "EXECUTED", marker.id)
            executed_data["action_result"] = result
            executed = self._append_unlocked(executed_data, [*records, intent])
            self._append_unlocked(
                self._transition_data(executed, "RECONCILED", marker.id),
                [*records, intent, executed],
            )
            return result

    def _reconcile_unlocked(
        self, session: Session, records: list[dict[str, Any]]
    ) -> dict[str, int]:
        counts = {"reconciled": 0, "failed": 0, "unresolved": 0}
        records = self._import_legacy_actions(session, records)
        latest: dict[str, dict[str, Any]] = {}
        for record in records:
            latest[record["event_id"]] = record
        for record in latest.values():
            if record["state"] in {"RECONCILED", "FAILED"}:
                continue
            if record["action_type"] == "create_incident":
                incident = session.scalar(
                    select(Incident).where(Incident.idempotency_key == record["idempotency_key"])
                )
                if incident is None:
                    if record["state"] == "INTENT":
                        self._append_unlocked(self._transition_data(record, "FAILED"), records)
                        records = self._read_unlocked()
                        counts["failed"] += 1
                    else:
                        counts["unresolved"] += 1
                    continue
                params = record["action_parameters"]
                if (
                    incident.scenario_type != params["scenario_type"]
                    or incident.seed != params["seed"]
                ):
                    raise JournalUnavailable("journal incident does not match SQLite record")
                if record["state"] == "INTENT":
                    executed_data = self._transition_data(record, "EXECUTED")
                    executed_data["result_resource_id"] = f"incident:{incident.id}"
                    executed_data["action_result"] = {
                        "incident_id": incident.id,
                        "scenario_type": incident.scenario_type,
                        "status": incident.status,
                    }
                    self._append_unlocked(executed_data, records)
                    records = self._read_unlocked()
                    record = self._latest_by_event(records, record["event_id"]) or record
                if record["state"] == "EXECUTED":
                    self._append_unlocked(self._transition_data(record, "RECONCILED"), records)
                    records = self._read_unlocked()
                counts["reconciled"] += 1
                continue
            if record["action_type"] == "reset_simulator":
                marker = session.scalar(
                    select(SimulatorMaintenanceEvent).where(
                        SimulatorMaintenanceEvent.idempotency_key == record["idempotency_key"]
                    )
                )
                if marker is None:
                    if record["state"] == "INTENT":
                        self._append_unlocked(self._transition_data(record, "FAILED"), records)
                        records = self._read_unlocked()
                        counts["failed"] += 1
                    else:
                        counts["unresolved"] += 1
                    continue
                if marker.parameters != record["action_parameters"]:
                    raise JournalUnavailable("journal reset parameters do not match SQLite")
                if record["state"] == "INTENT":
                    executed_data = self._transition_data(record, "EXECUTED", marker.id)
                    executed_data["action_result"] = marker.result
                    self._append_unlocked(executed_data, records)
                    records = self._read_unlocked()
                    record = self._latest_by_event(records, record["event_id"]) or record
                if record["state"] == "EXECUTED":
                    self._append_unlocked(
                        self._transition_data(record, "RECONCILED", marker.id), records
                    )
                    records = self._read_unlocked()
                counts["reconciled"] += 1
                continue

            action = session.scalar(
                select(SimulatedAction).where(
                    SimulatedAction.idempotency_key == record["idempotency_key"]
                )
            )
            if action is None:
                if record["state"] == "INTENT":
                    self._append_unlocked(self._transition_data(record, "FAILED"), records)
                    records = self._read_unlocked()
                    counts["failed"] += 1
                else:
                    # EXECUTED without a matching DB row is inconsistent; it
                    # blocks subsequent mutations pending operator review.
                    counts["unresolved"] += 1
                continue
            self._validate_action_match(record, action)
            if record["state"] == "INTENT":
                self._append_unlocked(self._action_executed_data(record, action), records)
                records = self._read_unlocked()
                record = self._latest_by_event(records, record["event_id"]) or record
            if record["state"] == "EXECUTED":
                self._append_unlocked(
                    self._transition_data(record, "RECONCILED", action.id), records
                )
                records = self._read_unlocked()
            counts["reconciled"] += 1
        return counts

    def _import_legacy_actions(
        self, session: Session, records: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Preserve pre-journal action rows as explicitly unverified history."""
        known = {
            record["idempotency_key"]
            for record in records
            if record["action_type"] != "create_incident"
        }
        actions = session.scalars(select(SimulatedAction).order_by(SimulatedAction.id)).all()
        for action in actions:
            key = action.idempotency_key or f"legacy-action:{action.id}"
            if key in known:
                continue
            intent_data = {
                "event_id": str(uuid4()),
                "request_id": "legacy-recovery",
                "action_id": None,
                "idempotency_key": key,
                "actor": "legacy-unknown-actor",
                "action_type": action.action_type,
                "resource_id": f"incident:{action.incident_id}",
                "policy_decision": "historical action import; approval evidence unavailable",
                "action_parameters": action.params,
                "timestamp": action.created_at.isoformat(),
                "state": "INTENT",
            }
            self._ensure_action_capacity(intent_data, records)
            intent = self._append_unlocked(intent_data, records)
            executed = self._append_unlocked(
                self._action_executed_data(intent, action), [*records, intent]
            )
            self._append_unlocked(
                self._transition_data(executed, "RECONCILED", action.id),
                [*records, intent, executed],
            )
            records = self._read_unlocked()
            known.add(key)
        known_maintenance = {
            record["idempotency_key"]
            for record in records
            if record["action_type"] == "reset_simulator"
        }
        maintenance_events = session.scalars(
            select(SimulatorMaintenanceEvent).order_by(SimulatorMaintenanceEvent.id)
        ).all()
        for marker in maintenance_events:
            if marker.idempotency_key in known_maintenance:
                continue
            event_key = marker.idempotency_key
            intent = {
                "event_id": str(uuid4()),
                "request_id": "legacy-recovery",
                "action_id": None,
                "idempotency_key": event_key,
                "actor": "legacy-unknown-actor",
                "action_type": marker.operation,
                "resource_id": "simulator",
                "policy_decision": "historical maintenance import; approval evidence unavailable",
                "action_parameters": marker.parameters,
                "timestamp": marker.created_at.isoformat(),
                "state": "INTENT",
            }
            self._ensure_action_capacity(intent, records)
            intent_record = self._append_unlocked(intent, records)
            executed_data = self._transition_data(intent_record, "EXECUTED", marker.id)
            executed_data["action_result"] = marker.result
            executed = self._append_unlocked(executed_data, [*records, intent_record])
            self._append_unlocked(
                self._transition_data(executed, "RECONCILED", marker.id),
                [*records, intent_record, executed],
            )
            records = self._read_unlocked()
            known_maintenance.add(event_key)
        return records

    def _append_unlocked(
        self, entry: dict[str, Any], records: list[dict[str, Any]]
    ) -> dict[str, Any]:
        record, line = self._build_record(entry, records)
        try:
            current_size = self.path.stat().st_size if self.path.exists() else 0
        except OSError as exc:
            raise JournalUnavailable("audit journal cannot be inspected") from exc
        if current_size + len(line) > self.max_bytes:
            raise JournalUnavailable("audit journal storage limit reached; mutations are disabled")
        try:
            with self.path.open("ab") as journal_file:
                journal_file.write(line)
                journal_file.flush()
                os.fsync(journal_file.fileno())
            if self.path.stat().st_size != current_size + len(line):
                raise OSError("journal append length mismatch")
            with self.path.open("rb") as journal_file:
                journal_file.seek(current_size)
                if journal_file.read(len(line)) != line:
                    raise OSError("journal read-back verification failed")
        except OSError as exc:
            raise JournalUnavailable("audit journal durable write failed") from exc
        return record

    def _ensure_action_capacity(
        self, intent: dict[str, Any], records: list[dict[str, Any]]
    ) -> None:
        """Reserve enough bytes for INTENT and both normal terminal states."""
        first, first_line = self._build_record(intent, records)
        executed = self._transition_data(first, "EXECUTED", 9_223_372_036_854_775_807)
        executed["action_result"] = {
            "status": "failed",
            "failure_reason": "x" * 240,
            "actual_result": {"x": "x" * 512},
        }
        second, second_line = self._build_record(executed, [*records, first])
        reconciled = self._transition_data(second, "RECONCILED", 9_223_372_036_854_775_807)
        _, third_line = self._build_record(reconciled, [*records, first, second])
        try:
            current_size = self.path.stat().st_size if self.path.exists() else 0
        except OSError as exc:
            raise JournalUnavailable("audit journal cannot be inspected") from exc
        if current_size + len(first_line) + len(second_line) + len(third_line) > self.max_bytes:
            raise JournalUnavailable("audit journal storage limit reached; mutations are disabled")

    def _build_record(
        self, entry: dict[str, Any], records: list[dict[str, Any]]
    ) -> tuple[dict[str, Any], bytes]:
        previous = records[-1]["checksum"] if records else _GENESIS
        core = dict(entry)
        core["sequence"] = len(records) + 1
        core["previous_checksum"] = previous
        checksum = hashlib.sha256(self._canonical(core).encode("utf-8")).hexdigest()
        record = core | {"checksum": checksum}
        return record, (self._canonical(record) + "\n").encode("utf-8")

    def _read_unlocked(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            if self.path.stat().st_size > self.max_bytes:
                raise JournalUnavailable("audit journal exceeds its configured size limit")
            raw = self.path.read_bytes()
        except JournalError:
            raise
        except OSError as exc:
            raise JournalUnavailable("audit journal cannot be read") from exc
        if raw and not raw.endswith(b"\n"):
            raise JournalUnavailable("audit journal has an incomplete final record")
        records: list[dict[str, Any]] = []
        previous = _GENESIS
        event_latest: dict[str, dict[str, Any]] = {}
        key_events: dict[str, str] = {}
        for expected_sequence, line in enumerate(raw.splitlines(), start=1):
            try:
                record = json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                raise JournalUnavailable("audit journal contains an invalid record") from exc
            if not isinstance(record, dict) or record.get("sequence") != expected_sequence:
                raise JournalUnavailable("audit journal sequence gap detected")
            if record.get("previous_checksum") != previous:
                raise JournalUnavailable("audit journal checksum chain is broken")
            checksum = record.pop("checksum", None)
            expected = hashlib.sha256(self._canonical(record).encode("utf-8")).hexdigest()
            record["checksum"] = checksum
            if not isinstance(checksum, str) or not hmac.compare_digest(checksum, expected):
                raise JournalUnavailable("audit journal checksum mismatch")
            if record.get("state") not in _ALLOWED:
                raise JournalUnavailable("audit journal contains an unknown state")
            required = {
                "event_id",
                "request_id",
                "action_id",
                "idempotency_key",
                "actor",
                "action_type",
                "resource_id",
                "policy_decision",
                "action_parameters",
                "timestamp",
                "state",
                "sequence",
                "previous_checksum",
                "checksum",
            }
            if not required.issubset(record):
                raise JournalUnavailable("audit journal record is missing required fields")
            if not all(
                isinstance(record[field], str) and record[field]
                for field in (
                    "event_id",
                    "request_id",
                    "idempotency_key",
                    "actor",
                    "action_type",
                    "resource_id",
                    "policy_decision",
                    "timestamp",
                )
            ) or not isinstance(record["action_parameters"], dict):
                raise JournalUnavailable("audit journal record has invalid field values")
            event_id = record["event_id"]
            previous_event = event_latest.get(event_id)
            if previous_event is not None:
                if record["state"] not in _ALLOWED[previous_event["state"]]:
                    raise JournalUnavailable("audit journal contains an invalid state transition")
                invariant_fields = (
                    "request_id",
                    "idempotency_key",
                    "actor",
                    "action_type",
                    "resource_id",
                    "policy_decision",
                    "action_parameters",
                )
                if any(record[field] != previous_event[field] for field in invariant_fields):
                    raise JournalUnavailable("audit journal event metadata changed across states")
            key_event = key_events.setdefault(record["idempotency_key"], event_id)
            if key_event != event_id:
                raise JournalUnavailable("audit journal reuses an idempotency key")
            event_latest[event_id] = record
            previous = checksum
            records.append(record)
        return records

    @staticmethod
    def _transition_data(
        record: dict[str, Any], state: str, action_id: int | None = None
    ) -> dict[str, Any]:
        if state not in _ALLOWED.get(record["state"], set()):
            raise JournalConflict("invalid audit journal state transition")
        result = {key: value for key, value in record.items() if key not in _VOLATILE}
        result["state"] = state
        if action_id is not None:
            result["action_id"] = action_id
        result["timestamp"] = datetime.now(UTC).isoformat()
        return result

    @classmethod
    def _action_executed_data(
        cls, record: dict[str, Any], action: SimulatedAction
    ) -> dict[str, Any]:
        result = cls._transition_data(record, "EXECUTED", action.id)
        result["action_result"] = {
            "status": action.status,
            "failure_reason": action.failure_reason,
            "actual_result": action.actual_result,
        }
        return result

    @classmethod
    def _validate_action_match(cls, record: dict[str, Any], action: SimulatedAction) -> None:
        if (
            action.idempotency_key != record["idempotency_key"]
            or action.incident_id != cls._incident_id(record["resource_id"])
            or action.action_type != record["action_type"]
            or action.params != record["action_parameters"]
        ):
            raise JournalUnavailable("journal action does not match SQLite action")

    @staticmethod
    def _canonical(value: dict[str, Any]) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    @staticmethod
    def _latest_by_key(
        records: list[dict[str, Any]], idempotency_key: str
    ) -> dict[str, Any] | None:
        matches = [record for record in records if record["idempotency_key"] == idempotency_key]
        return matches[-1] if matches else None

    @staticmethod
    def _latest_by_event(records: list[dict[str, Any]], event_id: str) -> dict[str, Any] | None:
        matches = [record for record in records if record["event_id"] == event_id]
        return matches[-1] if matches else None

    @staticmethod
    def _incident_id(resource_id: str) -> int:
        try:
            prefix, value = resource_id.split(":", 1)
            if prefix != "incident":
                raise ValueError
            return int(value)
        except ValueError as exc:
            raise JournalUnavailable("journal resource identifier is invalid") from exc

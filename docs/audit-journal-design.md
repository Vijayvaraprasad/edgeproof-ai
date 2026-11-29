# R1: Durable audit journal design

## Scope

The journal protects state-changing simulator tools and API operations: approved agent actions, approved agent incident creation, authenticated direct operator actions, scenario setup, and simulator reset. Read-only tools remain unchanged. Every mutating HTTP route requires `X-EdgeProof-Approval-Token` and a caller-supplied `idempotency_key`; the agent approval API already requires the operator token. Agent incident creation uses a run-scoped key. Reset operations also write a `SimulatorMaintenanceEvent` marker in the same SQLite transaction as the reset.

The implementation is local and uses only Python's standard library plus existing SQLAlchemy models. It does not add an external queue, database, service, or dependency.

## Journal format and durability

`AuditJournal` writes one canonical JSON record per line to the configured `EDGE_AUDIT_JOURNAL_PATH` (default `./data/audit-journal.jsonl`), independent of SQLite. The default hard limit is 64 MiB (`EDGE_AUDIT_JOURNAL_MAX_BYTES`). It reads at most that bounded file size and keeps no unbounded in-memory queue.

Every record contains sequence, event ID, request ID, nullable action ID, idempotency key, actor, action type, resource identifier, policy decision, action parameters, UTC timestamp, state, previous checksum, and SHA-256 checksum. Execution records also contain the observed action outcome. Each checksum covers the canonical record and previous checksum, detecting byte corruption, reordering, and sequence gaps. A per-journal lock serializes threads and processes. The writer appends, flushes, calls `fsync`, checks file length, and reads the appended bytes back before allowing execution to proceed.

The checksum is an integrity check, not a keyed signature. A local administrator able to rewrite the journal can recompute the chain. The design detects accidental corruption and incomplete writes; it does not claim tamper-proof storage against a hostile local administrator.

There is no automatic rotation or deletion. Before beginning an action, the journal reserves room for its intent and normal execution/reconciliation transitions. If capacity is exhausted or a write/read-back fails, execution is rejected. If storage fails after SQLite commits, the durable intent remains and the action endpoint returns a correlated typed 503; the operation may have executed and must be reconciled before another mutation.

## Write and recovery protocol

1. The API or agent approval proxy validates authorization and the runbook/schema preconditions.
2. The filesystem journal lock is acquired and all existing records are verified.
3. Outstanding journal events are reconciled against SQLite; unresolved commit outcomes block new mutations.
4. An idempotency key is checked against both journal and database records.
5. A complete `INTENT` record is appended, flushed, checksum-verified, and read back. Failure stops here; simulator state is unchanged.
6. The simulator mutation and its `SimulatedAction` row commit together in one SQLite transaction. Incident creation stores its idempotency key on the `Incident` row; reset stores its operation key and result in `SimulatorMaintenanceEvent` in the reset transaction.
7. An `EXECUTED` transition appends the resulting action/incident ID and actual outcome.
8. A `RECONCILED` transition marks the completed cross-store operation.
9. AgentRun/AgentStep persistence may then complete. If it fails, the independent journal and simulator action record remain available for audit and recovery.

`POST /v1/simulator/audit/recover` requires the operator approval token. It only looks up existing SQLite records and appends journal transitions; it never executes or retries an action. Startup of each journaled mutation also attempts reconciliation. An unmatched `INTENT` is marked `FAILED`, and a repeated key is rejected. An `EXECUTED` event without a matching database row remains unresolved and blocks further mutations for operator review. Existing pre-R1 `SimulatedAction` rows are imported as `legacy-unknown-actor` with an explicit policy note that historical approval evidence is unavailable; they are never replayed.

## Crash-consistency states

| Crash/failure point | Durable state expected | Recovery behavior |
|---|---|---|
| Before complete INTENT write | No complete intent; action callback has not run | Incomplete tail is detected and all mutations fail closed pending manual repair. |
| After INTENT, before SQLite transaction | INTENT only | No matching action/incident/maintenance marker means append FAILED; never replay. A fresh authorized request needs a fresh key. |
| During SQLite transaction, before commit | INTENT only; SQLite rolls back state and action row | Reconciliation finds no action marker, appends FAILED, and never replays. |
| SQLite commit succeeds, before EXECUTED append | INTENT plus committed SimulatedAction/Incident/SimulatorMaintenanceEvent | Match by idempotency key, verify operation/resource/parameters, append EXECUTED and RECONCILED. |
| After EXECUTED, before RECONCILED | EXECUTED plus committed action row and result | Append RECONCILED after verifying the existing row. |
| Action/audit commit succeeds, later AgentRun/AgentStep save fails | RECONCILED journal event and SimulatedAction remain; trajectory may be incomplete | Preserve both independent records. Do not execute again. |
| SQLite connection fails with commit outcome uncertain | INTENT persists | Once SQLite recovers, matching row means reconcile as executed; no row means FAILED. No blind replay. |
| Journal becomes full, unwritable, or corrupt | No new intent can be verified | Return a typed correlated error; no new action. Preserve the journal, including unresolved events. |

SQLite and filesystem commits are not atomic. The design guarantees **fail-closed intent persistence and no automatic replay**, not exactly-once execution across independent stores. SQLite's transaction atomically couples simulator state and its `SimulatedAction` row; the unique idempotency key plus recovery lookup prevents a retry from applying the same journaled operation twice.

## Configuration and error contract

- `EDGE_AUDIT_JOURNAL_PATH`: local filesystem JSONL path.
- `EDGE_AUDIT_JOURNAL_MAX_BYTES`: maximum total journal size; minimum 1024 bytes.
- Journal unavailable/full/corrupt: HTTP 503 `audit_journal_unavailable` plus request ID.
- Duplicate or unresolved idempotency key: HTTP 409 `audit_journal_conflict` plus request ID.
- Database failure: HTTP 503 `database_unavailable` plus request ID.

The error message does not expose credentials, prompts, or raw incident content. When failure occurs after SQLite commit, callers should use the returned request correlation and protected recovery endpoint rather than issue a new action key immediately.

## Alternatives considered

| Alternative | Decision |
|---|---|
| SQLite-only audit table | Rejected for emergency intent because the journal must remain writable/readable when SQLite is unavailable. SQLite action rows remain the transactionally coupled action evidence. |
| In-memory queue | Rejected because process termination loses queued audit events and queue size can grow without bound. |
| External message broker or hosted audit service | Rejected because R1 must remain local-first and free of required services. |
| Truncate/rotate the active journal automatically | Rejected because it could discard unreconciled events and hide history. Reaching the hard cap disables mutation. |
| Replay every unmatched INTENT after database recovery | Rejected because a failed response may follow a committed mutation. Recovery only reconciles existing records. |
| HMAC/signature with an application secret | Deferred: a secret stored beside a local file does not protect against a local administrator, and no OS keystore dependency is in this phase. |

## Remaining limitations

- A valid journal deletion or rollback to a valid prefix cannot always be distinguished from a brand-new journal without an independent trusted checkpoint. Existing SQLite action rows are backfilled during recovery, but if both the journal and those rows are deleted (for example by a simulator reset), the history cannot be reconstructed.
- The Python seed CLI still calls deterministic simulator setup functions directly. Treat it as a trusted offline maintenance command and do not run it concurrently with the API or an active investigation.
- On Windows, `fsync` flushes the file handle, but the implementation does not claim protection against faulty storage hardware or all power-loss modes.
- If the journal is corrupt or has a torn final line, the system detects it and blocks actions; automated truncation/repair is intentionally not performed because it could erase evidence.
- The configured 64 MiB bound is finite. Once full, an operator must preserve and archive the file through a reviewed procedure before restoring mutations; no automatic archival command is provided.

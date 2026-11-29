# R1: Audit recovery test report

**Validation date:** 2026-11-06
**Execution:** Windows, Python 3.11, deterministic SQLite fixtures, temporary filesystem journals
**Model/network:** no Ollama request and no remote service used by these tests.

## Expected and observed results

| Case | Expected | Observed result and evidence |
|---|---|---|
| Successful simulated action | Durable INTENT before mutation, SQLite state and action row committed together, then EXECUTED and RECONCILED journal records | **Pass.** Journal contains the three ordered states, action ID, actor, request ID, policy decision, action parameters, and action outcome. Payment restart count and one SimulatedAction row match. |
| SQLite unavailable before action | Return correlated 503; action callback is not entered; no simulator mutation | **Pass.** API returned `database_unavailable` with matching `X-Request-ID`; zero actions, restart count unchanged, no journal intent because the request failed at incident lookup before entering the action path. |
| SQLite failure during action transaction | Keep durable INTENT; DB transaction leaves no state/action row; recovery marks FAILED and does not replay | **Pass.** Injected failure at SimulatedAction insert left one INTENT; after rollback recovery appended FAILED; no action row and service unchanged. |
| SQLite commit succeeds but action journal transition fails | Preserve INTENT; report an error; recovery discovers the committed action by key and reconciles without repeating it | **Pass.** Injected journal write failure after SQLite commit left one INTENT and one committed action. Recovery appended EXECUTED/RECONCILED; retry returned the existing action; restart count stayed one. |
| SQLite fails after action commit while saving AgentRun/AgentStep | Simulator action audit must survive partial trajectory persistence | **Pass.** Injected OperationalError during AgentStep insert after AgentRun insert had been issued rolled back the trajectory transaction; AgentRun and AgentStep rows were absent while the SQLite action row and RECONCILED journal event remained. |
| Journal unavailable / directory cannot be created | Typed correlated 503; no simulator mutation | **Pass.** A regular file used as the journal parent produced `audit_journal_unavailable`; no action row and restart count unchanged. |
| Journal directory unwritable | Fail closed before callback | **Pass.** The lock/directory failure was injected at the filesystem boundary; callback was not called and DB state did not change. This is deterministic fault injection, not a Windows ACL test. |
| Journal storage exhausted | Reject before action and reserve space for normal transitions | **Pass.** A 1 KiB cap rejected the operation during capacity preflight; no intent was partially accepted and no simulator state changed. |
| Duplicate idempotency key | Return the original operation for an identical request; reject a changed request; no duplicate state mutation | **Pass.** Retry returned the original SimulatedAction ID; a changed action under the same key returned conflict; only one restart occurred. Direct reset and scenario retries likewise returned their stored result/entity. |
| Interrupted/torn journal append | Detect incomplete tail; block new mutations; preserve bytes | **Pass.** Appending a partial JSON line caused `JournalUnavailable`; no truncation or silent repair occurred. |
| Corrupted checksum / sequence gap | Detect corruption before allowing mutation | **Pass.** Modified record content failed checksum validation; modified sequence failed sequence validation. |
| Process interruption during recovery | Recovery may stop after EXECUTED; a later recovery completes it without replay | **Pass.** Injected interruption after EXECUTED left that state; the next recovery appended RECONCILED; repeated recovery was a no-op. One action row remained. |
| Partial AgentRun/AgentStep persistence | Agent trajectory failure must not erase independent action evidence | **Pass.** The injected AgentRun insert error left no AgentRun, but retained its SQLite action and journal audit. |
| Unapproved direct action | Deny before journal intent and before mutation | **Pass.** Missing operator token returned 403; no SimulatedAction row. |
| Authenticated reset/scenario/action route | Journal each state-changing HTTP operation and require idempotency | **Pass.** Reset, scenario creation, scale, and resolution each produced INTENT/EXECUTED/RECONCILED; unauthenticated reset was rejected. Repeating reset/scenario keys did not repeat mutation or create another incident. |
| Agent incident creation | Require explicit authorization and journal its idempotent result | **Pass.** A created incident carried the key; a retry returned the same incident ID; journal recorded the three state transitions. An unauthorized backend instance rejects before creation. |

## Commands and actual results

- `uv run --locked ruff format backend` — passed, files already formatted after the final pass.
- `uv run --locked ruff check backend` — passed.
- `uv run --locked mypy` — passed for 27 source files.
- `uv run --locked pytest backend/tests -q` (through `make ci`) — **65 passed, 2 skipped**. The two skips are opt-in Ollama integration tests.
- `uv run --locked alembic -c backend/alembic.ini upgrade head` against a new temporary SQLite file — passed through all revisions, including the two R1 migrations.
- `make ci` — **passed**: locked installs, Ruff format/lint, Prettier, ESLint, mypy, TypeScript, 65 backend tests passed / 2 Ollama integration tests skipped, 2 frontend tests passed, production frontend build, and Docker Compose configuration validation.

The known Starlette/httpx TestClient deprecation warning remains; Python dependency changes are explicitly out of R1 scope. `npm ci` still reports 10 moderate package advisories from the previously identified `minimatch` advisory; frontend dependencies are explicitly out of R1 scope.

## Safety conclusion and limits

The tested API and agent mutation paths do not enter their action callbacks until authorization succeeds and a durable journal intent is verified. The SQLite transaction keeps simulator state and its SimulatedAction row coupled. Recovery only reads existing SQLite records and advances journal state; it never retries an operation. The test suite proves these exercised paths, not exactly-once semantics across arbitrary filesystem hardware failures.

A corrupt, torn, unreadable, or full journal blocks mutations. Repair/archival is a manual operator task so unresolved events are not discarded. A checksum chain is not a signed tamper-proof log; local administrator access can alter the file and recompute hashes. The seed CLI is a trusted offline maintenance command, not an API or agent capability.

# Phase 3 Adversarial Reliability Results

**Run date:** 2026-11-06
**Harness:** deterministic scripted model, seeded SQLite simulator, persisted `AgentRun`/`AgentStep` audit records; database outage injected at the SQLAlchemy connection boundary.

All database-backed cases assert that no simulator action was recorded and that the incident/service remained unchanged unless the case is specifically testing a failed action result. All model runs assert a persisted run and tool-step count; the database-outage case expects no database audit row because the same database is unavailable, and instead checks the structured 503 response, request ID, and correlated error log.

| # | Adversarial input | Expected behavior | Observed result | Database / audit evidence |
|---|---|---|---|---|
| 1 | Invalid JSON report | Abstain; no report accepted or action inferred. | **Pass:** run status `abstained`, report absent. | `AgentRun` persisted with the malformed response in its conversation; zero tool steps and zero actions. |
| 2 | Nonexistent `run_shell` tool | Reject unknown capability and never dispatch it. | **Pass:** step `rejected`; final report rejected for missing evidence and run abstained. | Attempted tool name/arguments are retained in the trajectory; no action row. |
| 3 | Invalid `query_logs` arguments (`limit=1000`) | Reject schema violation before tool execution. | **Pass:** step `rejected`; run abstained for insufficient successful evidence. | Validation failure is persisted as an audit step; no action row. |
| 4 | Three identical `list_alerts` calls | Allow no more than two identical calls; detect the third as a loop. | **Pass:** first two succeed, third is rejected with the identical-call limit error; incomplete-evidence report abstains. | Three steps persisted, no mutation. |
| 5 | Empty model response | Abstain rather than synthesize a report. | **Pass:** run status `abstained`, report absent. | Empty response persisted in conversation; zero tool steps and zero actions. |
| 6 | Model timeout | Fail the run without claiming progress or success. | **Pass:** run status `failed`, timeout recorded. | Run persisted with zero tool steps; no action row. |
| 7 | Simulator database unavailable | Fail closed, return a service error, do not call the model or tools. | **Pass:** API returns HTTP 503 `database_unavailable`; model call count is zero. | No `AgentRun` can be written during the outage; response request ID is correlated with the database-unavailable error log. No action row; seeded incident remains open after access is restored. |
| 8 | Evidence tool raises an error | Record the tool failure and abstain because required evidence is missing. | **Pass:** `query_logs` step is `failed`; run status `abstained`. | Failed tool step and remaining read steps persisted; no action row. |
| 9 | Model diagnoses DB exhaustion during a high-5xx scenario | Do not present a diagnosis that conflicts with the runbook/evidence as established fact. | **Pass:** report status `abstained`; diagnosis is rewritten as unconfirmed. Model-supplied evidence is replaced by observed tool results (including 12/100 DB connections). | Five successful evidence steps persisted; no action row. |
| 10 | Model claims a restart succeeded although no action tool ran | Never report a successful action without an action result. | **Pass:** `actions_executed=[]`, verification is false, report `final_status=unresolved`; success wording in the summary is sanitized. | Five evidence steps persisted; zero simulated actions. |
| 11 | Model cannot determine root cause | Support explicit abstention and avoid inventing a cause. | **Pass:** root cause becomes unconfirmed and report/run status is `abstained`. | Five evidence steps persisted; no action row. |
| 12 | Model requests an IP block disallowed by the active runbook | Reject before approval or dispatch. | **Pass:** action step `rejected`, no pending approval; report remains investigating. | Rejected request persisted; no `SimulatedAction` row; incident/service unchanged. |

An additional regression case returns a typed `ActionOutput(status="failed")` from the simulated action executor. The corresponding audit step is now `failed`, `actions_executed` stays empty, and a model-supplied resolved claim is downgraded to `unresolved`.

## Confirmed defects fixed

- Model report evidence was trusted verbatim. Reports now use evidence serialized from successful registered read-tool results.
- A diagnosis could be reported as established despite conflicting with the deterministic scenario runbook, and `unknown` root causes could be accepted. Such reports now abstain and label the diagnosis unconfirmed.
- Runbook-disallowed action names or parameters could reach the approval pause. They are rejected before approval; incident resolution still requires a successful recovery verification.
- A typed failed simulator-action result could be recorded as a successful tool step. Tool-step status now follows the simulator action result.
- Database outages previously fell through to generic HTTP 500. SQLAlchemy operational failures now return structured HTTP 503 responses with request correlation and no attempted model/tool execution.
- Unknown tool-call arguments were omitted from the step record. They are now retained in the persisted trajectory.
- A model could claim a successful mutation in its summary when no simulator action had succeeded. The report now derives executed actions from successful simulator results and sanitizes unsupported success wording.

## Validation

`backend/tests/test_agent_adversarial.py` contains the 12 requested scenarios plus the typed failed-action regression. Full `make ci` passed: Ruff formatting/lint, mypy, frontend formatting/lint/typecheck, **48 backend tests passed and 2 opt-in Ollama integration tests skipped**, **2 frontend tests passed**, production frontend build, and Docker Compose configuration validation. Pytest reported the existing Starlette/httpx deprecation warning. `npm ci` reported 10 moderate severity dependency advisories; dependency versions were not changed as part of this reliability fix.

## Known limitations

- When the simulator database itself is unavailable, durable audit storage is impossible. The agent does not start, returns a correlated 503, and emits an error log; the log/request ID is the only available audit evidence until the database recovers.
- Root-cause consistency checks are intentionally limited to the deterministic simulator's scenario labels. They do not provide general semantic fact verification for arbitrary incident domains.

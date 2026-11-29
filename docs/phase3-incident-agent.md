# Phase 3: Incident Response Agent

## Runtime boundary

The model implements a `ChatModel` interface. The configured Ollama adapter is the only production model transport and sends non-streaming requests to the local `/api/chat` endpoint. The model receives eight function schemas, never a database connection or Python callable. The orchestration loop validates each proposed call, checks step/repetition/evidence limits, checks permission metadata, and only then invokes the simulator adapter.

```mermaid
sequenceDiagram
  participant Operator
  participant API
  participant Agent as Bounded agent loop
  participant Ollama as Local Ollama
  participant Proxy as Typed tool/approval proxy
  participant Simulator as SQLite simulator
  Operator->>API: Start investigation for incident ID
  API->>Agent: incident ID + 8-step budget
  Agent->>Ollama: messages + 8 validated tool schemas
  Ollama-->>Agent: proposed tool call (untrusted)
  Agent->>Proxy: validate schema, scope, order, repetition
  Proxy->>Simulator: read-only evidence tools
  Simulator-->>Proxy: typed synthetic results
  Proxy-->>Agent: tool results appended to trajectory
  Agent->>Ollama: evidence and prior messages
  Ollama-->>Agent: proposed mutation
  Agent-->>API: pause with exact action and args for approval
  Operator->>API: explicit approval/denial
  API->>Proxy: one-time grant bound to saved arguments
  Proxy->>Simulator: controlled simulator action
  Simulator-->>Proxy: persisted action result
  Agent->>Ollama: continue and verify
  Agent-->>API: structured report + complete transcript/trajectory
```

## Registered tool permissions

| Tool | Scope | Permission | Approval |
|---|---|---|---|
| `list_alerts` | Current incident | `incident.read` | No |
| `query_logs` | Current incident service, max 100 rows | `logs.read` | No |
| `query_metrics` | Current incident service | `metrics.read` | No |
| `inspect_deployment` | Current incident service, max 10 rows | `deployment.read` | No |
| `get_runbook` | Registered scenario type | `runbook.read` | No |
| `create_incident` | Deterministic simulator scenario | `incident.create` | Yes |
| `execute_simulated_action` | Runbook-allowed action for current incident | `simulator.action` | Yes, each action |
| `verify_recovery` | Current incident | `incident.verify` | No |

The authorization grant is independent of the model and is generated only by the explicit approval endpoint. That endpoint requires an operator token in `X-EdgeProof-Approval-Token`, configured with `EDGE_AGENT_APPROVAL_TOKEN` in the ignored local `.env`; there is no default token, so mutations remain paused until configured. The grant is one-use and bound to the persisted tool name and canonical arguments. Denials do not dispatch a mutation. The Compose API remains loopback-bound.

## Limits and persisted audit

- At most 8 tool calls per investigation; each is validated before dispatch.
- At most 2 calls with identical canonical tool name and arguments.
- Mutations are rejected until all five evidence tools have succeeded.
- Model timeout, malformed arguments, unknown tools, tool errors, malformed reports, and missing verification remain explicit failed/rejected/abstained outcomes.
- A report's `actions_executed` and `verification` fields are replaced with simulator tool results. The agent cannot make those claims based only on generated text.
- `agent_runs` stores model identifier, conversation, report, status, and pending approval. `agent_steps` stores ordered arguments, result, and status for each tool call.
- The Ollama adapter restricts endpoint hosts, refuses redirects, caps response size, uses `num_ctx`, and applies a configurable 300-second default timeout for cold local model startup.

## Run locally

1. Start Ollama and ensure `qwen3.5:4b` is present (`ollama list`).
2. Apply migrations and seed the simulator with `make db-upgrade` and `make db-seed`.
3. Configure a private `EDGE_AGENT_APPROVAL_TOKEN` in `.env` before approving simulated mutations. Generate one locally with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
4. Create a test incident using `POST /v1/simulator/scenarios`, for example `{"scenario_type":"high_5xx_rate","seed":2026,"idempotency_key":"scenario-2026-01"}`, with `X-EdgeProof-Approval-Token` set to the configured operator token.
5. Submit its returned ID to `POST /v1/agent/investigations`.
6. Review the exact `pending_tool_call` in the response. Approve it via `POST /v1/agent/runs/{run_id}/approve` with `{"approved":true}` and the `X-EdgeProof-Approval-Token` header, or deny it with `false`. Each additional state-changing action pauses again.
7. Read the structured `report` and ordered `trajectory` from the response.

All state-changing simulator HTTP operations require the configured operator token and an idempotency key. Before action or incident creation, the API writes a durable local audit-journal intent. Use `POST /v1/simulator/audit/recover` with the operator token to reconcile interrupted journal states; recovery never replays an action.

Use `GET /v1/agent/runs/{run_id}` to retrieve the persisted trajectory later.

The deterministic full-flow demonstration is `test_approved_investigation_runs_all_evidence_action_and_verification` plus the API persistence/approval test in `backend/tests/test_incident_agent.py`. It uses a scripted mock model, so the acceptance path does not depend on inference nondeterminism.

## Ollama integration checks

The live checks call the configured local Ollama endpoint and model. Run them with `EDGE_RUN_OLLAMA_INTEGRATION=1 uv run --locked pytest backend/tests/test_ollama_integration.py -q`. They are opt-in in `make ci` to keep CI deterministic and avoid implicitly loading several gigabytes of model weights.

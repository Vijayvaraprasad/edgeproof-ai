# EdgeProof Architecture and Security Design

**Status:** Proposed planning design based on the prompt and recovered briefs. Detailed milestone/metric mapping and conflicts are in [04-brief-traceability.md](04-brief-traceability.md).

## 1. Architecture overview

Deploy a modular monolith with a React/TypeScript SPA and FastAPI application. The backend is divided into API, application orchestration, domain, infrastructure, and ML/evaluation packages. Domain/application code depends on interfaces; infrastructure adapters implement persistence, model gateway, policy evaluation, and telemetry. SQLite is the default persistence adapter. PostgreSQL is a future adapter/profile, not a launch dependency.

```mermaid
flowchart LR
  UI[React + TypeScript operator UI] -->|HTTPS/localhost JSON API| API[FastAPI API]
  API --> APP[Application services]
  APP --> DOM[Domain: incidents, runs, policy, eval, routing]
  APP --> DBPORT[Repository interfaces]
  APP --> POLICYPORT[Policy interface]
  APP --> MODELPORT[Model gateway interface]
  APP --> EVAL[Custom Python evaluation]
  APP --> ROUTE[Routing service / scikit-learn]
  DBPORT --> SQLITE[(SQLite local DB)]
  DBPORT -. later profile .-> PG[(PostgreSQL)]
  POLICYPORT --> OPA[OPA/Rego policy service]
  MODELPORT --> LITELLM[LiteLLM gateway]
  LITELLM --> OLLAMA[Ollama host runtime]
  OLLAMA --> QWEN[Qwen3.5 4B]
  APP --> OTEL[OpenTelemetry SDK/exporter]
  OTEL --> PHOENIX[Phoenix: traces/evals]
  OTEL --> PROM[Prometheus: metrics]
  PROM --> GRAF[Grafana dashboards]
```

### Module ownership

| Layer/module | Owns | Must not own |
|---|---|---|
| API | Request/response schemas, authn boundary if later added, validation, HTTP mapping | Domain policy or model-selection logic |
| Application | Use cases, transaction orchestration, run lifecycle, dependency coordination | SQL/provider-specific details |
| Domain | Incident/run/tool request concepts, policy outcome semantics, evaluation/routing contracts | FastAPI, ORM, OPA client, provider SDK |
| Infrastructure | SQLite/Postgres repositories, LiteLLM adapter, OPA adapter, telemetry exporters | Authorization bypasses or routing objectives |
| ML | Prompt embedding/cheap feature extraction, kNN and learned router training/validation, λ cost-quality sweep, router artifacts, evaluation analysis | Tool authorization; frozen test tuning |
| Agent runtime | Prompt construction and bounded tool-call loop | Arbitrary host process execution or unregistered tools |
| Frontend | Operator presentation and API client | Secrets, direct model calls, security decisions |

## 2. Data-flow diagrams

### 2.1 Incident investigation and tool call

```mermaid
sequenceDiagram
  actor Operator
  participant UI as React UI
  participant API as FastAPI
  participant App as Run orchestrator
  participant Router as ML router
  participant Gateway as LiteLLM
  participant Model as Ollama/Qwen3.5 4B
  participant PDP as OPA/Rego
  participant Tool as Simulated tool registry
  participant Store as SQLite
  participant Telemetry as OTel/exporters
  Operator->>UI: Submit simulated incident
  UI->>API: POST /v1/runs
  API->>App: Create run and trace context
  App->>Store: Persist run + incident snapshot
  App->>Router: Rank eligible model candidates for selected λ preset
  Router-->>App: Candidate scores, selected model, router version/reason
  App->>Gateway: Model request (run/trace metadata)
  Gateway->>Model: Local inference
  Model-->>Gateway: Text / proposed tool call
  Gateway-->>App: Normalized response
  App->>PDP: Evaluate tool/action/resource/context
  PDP-->>App: Allow/deny + policy revision/reason code
  alt Allowed
    App->>Tool: Invoke registered simulated tool
    Tool-->>App: Bounded simulated result
  else Denied
    App->>Store: Record denial; do not execute tool
  end
  App->>Store: Persist events, model choice, outcome
  App->>Telemetry: Emit correlated spans/metrics
  App-->>API: Run status/result
  API-->>UI: Response
```

The policy check must occur for every proposed action immediately before dispatch. Any policy-engine error, timeout, malformed response, or missing policy is treated as deny for side-effecting actions (fail closed). Tool adapters are simulations and return fixture-backed or in-memory service data; no host process API is exposed to the agent.

### 2.2 Evaluation data flow

```mermaid
flowchart TD
  CASES[Versioned incident cases] --> SPLIT[Dataset manifest + split IDs]
  SPLIT --> TRAIN[Training partition]
  SPLIT --> VALID[Validation partition]
  SPLIT --> TEST[Frozen test partition]
  TRAIN --> FIT[Fit routing/evaluation configuration]
  VALID --> SELECT[Select configuration / threshold]
  FIT --> SELECT
  SELECT --> FREEZE[Freeze code, model artifact, prompt, rubric, dataset hashes]
  FREEZE --> TESTRUN[One-time final test evaluation]
  TEST --> TESTRUN
  TESTRUN --> REPORT[Report scores, intervals, failures, environment]
  RUN[Operational agent runs] --> TRACE[Trace-linked evaluation records]
  TRACE --> REPORT
```

No test-set result feeds back into tuning. If a test set is used to make a decision, it is no longer considered a frozen test set; create a new held-out set and record the change. Case leakage, prompt/version drift, and model nondeterminism should be tracked.

## 3. Trust boundaries

```mermaid
flowchart TB
  subgraph TB1[TB1: Operator browser / local UI]
    UI[React UI]
  end
  subgraph TB2[TB2: Control-plane application boundary]
    API[FastAPI validation]
    APP[Run orchestrator]
    ROUTER[ML router]
    EVAL[Evaluation framework]
  end
  subgraph TB3[TB3: Policy enforcement boundary]
    OPA[OPA/Rego PDP]
  end
  subgraph TB4[TB4: Model trust boundary]
    LLM[LiteLLM]
    OLLAMA[Ollama + local model]
  end
  subgraph TB5[TB5: Simulated tools]
    TOOLS[Allowlisted in-process tool adapters]
  end
  subgraph TB6[TB6: Local persistence and telemetry]
    DB[(SQLite)]
    OBS[Phoenix / Prometheus / Grafana]
  end
  UI -->|Untrusted request| API
  API --> APP
  APP --> ROUTER
  ROUTER --> LLM
  LLM --> OLLAMA
  APP -->|Action request| OPA
  OPA -->|Decision only| APP
  APP -->|Allowed action only| TOOLS
  APP --> DB
  APP --> OBS
  LLM --> OBS
```

Trust assumptions: local execution reduces exposure but does not make localhost traffic, model output, incident text, telemetry, or persisted data inherently trusted. Treat prompts and tool arguments as attacker-controlled. OPA decisions are trusted only when bound to the exact action/resource/context later executed. Telemetry may contain sensitive incident data unless redacted.

## 4. Threat model (initial STRIDE-oriented register)

| Threat / asset | Example | Control / mitigation | Verification evidence |
|---|---|---|---|
| Prompt injection → tool abuse | Incident text tells agent to dump files or run commands | No shell tool exists; only typed simulated tools; policy check on each action; argument schemas and limits | Negative tests: unknown tool, path/command-like payload, disallowed action never dispatches |
| Model hallucination → bad diagnosis/action | Model invents service state or recommends remediation | Read-only simulated tools initially; evidence citation in result; confidence/uncertainty surfaced; evaluation cases | Evaluations include plausible wrong claims and unsupported actions |
| Authorization bypass | Router output or malformed policy response treated as allow | PDP is separate; deny-by-default; bind decision to canonical action/context; fail closed | Policy adapter contract tests; router cannot call tool registry |
| Tool registry expansion | New adapter accidentally exposes OS/network capability | Explicit registry and capability review; no generic command/process adapter; code ownership | Inventory test asserts approved tool IDs/capabilities |
| API misuse / injection | Invalid run payload, oversized input, serialization injection | Pydantic schemas, size limits, parameterized SQL, content handling | Validation and persistence tests |
| Localhost/CSRF or unauthorized access | Another local process invokes API or changes policy | Bind development API to loopback; CORS allowlist; avoid unauthenticated remote binding; optional local auth decision pending | Network binding/configuration checks |
| Sensitive data leakage | Prompts, incidents, or secrets exported to traces | Redaction before export; secrets never in prompts/logs; local exporter defaults; configurable content capture off | Synthetic secret canary absent from default telemetry |
| Secret exposure | API keys accidentally committed or shown | No paid API required; `.env` ignored; secret scanning; redact config output | Secret scan and repo hygiene checks |
| Dependency compromise | Malicious package/image | Pin dependencies/images, lockfiles, SBOM, vulnerability scan, provenance where feasible | CI artifacts and scan reports |
| Data tampering/loss | SQLite corruption or accidental deletion | Backups/export strategy, migrations, transactional updates; don't promise HA | Recovery exercise; migration checks |
| Evaluation leakage | Test data influences router tuning | Split manifests/hashes, access discipline, immutable test reports; test set only after freeze | Test asserts data split role; reviewable run manifest |
| Resource exhaustion | Long agent loop, prompt/tool floods, telemetry volume | Step/token/time/tool-call caps, input limits, bounded concurrency, retention caps | Boundary tests and target-hardware profiling |
| Observability exposure | Grafana/Phoenix ports exposed to LAN | Loopback binds, local-only compose defaults, no default credentials exposed remotely | Compose port/config review |
| Policy drift | Policy package changes without trace provenance | Record policy digest/revision per decision; regression suite | Audit row ties run to policy version |

### Security invariants

1. The model is an untrusted proposer, never an authorization authority.
2. The router may rank only candidates already permitted by static deployment configuration; it cannot bypass the policy decision point.
3. Agent tools are explicit, typed, simulation-only capabilities. No `shell`, subprocess, arbitrary filesystem, or arbitrary URL fetch tool is registered.
4. Policy must authorize the canonical action that is actually dispatched. A changed argument requires a fresh decision.
5. Deny on policy uncertainty or infrastructure failure for side-effecting actions.
6. Persist policy/model/router/dataset versions without persisting credentials.

## 5. Data model and entity relationships

```mermaid
erDiagram
  INCIDENT ||--o{ RUN : investigated_by
  RUN ||--o{ RUN_EVENT : emits
  RUN ||--o{ MODEL_CALL : makes
  RUN ||--o{ TOOL_CALL : proposes
  TOOL_CALL ||--o| POLICY_DECISION : checked_by
  RUN ||--o{ EVALUATION_RESULT : evaluated_as
  EVALUATION_SUITE ||--o{ EVALUATION_CASE : contains
  EVALUATION_CASE ||--o{ EVALUATION_RESULT : scores
  ROUTER_VERSION ||--o{ ROUTING_DECISION : used_for
  RUN ||--o{ ROUTING_DECISION : selects
  MODEL_PROFILE ||--o{ MODEL_CALL : served
  DATASET_VERSION ||--o{ EVALUATION_SUITE : versions
  POLICY_VERSION ||--o{ POLICY_DECISION : evaluated_by
```

| Entity | Important fields (draft) | Notes |
|---|---|---|
| Incident | id, scenario_key, title, input_json, created_at | Simulated fixture or sanitized operator scenario; input is untrusted. |
| Run | id, incident_id, status, started_at, ended_at, trace_id, prompt_version, config_digest | Execution aggregate; terminal status and errors are explicit. |
| RunEvent | id, run_id, sequence, type, timestamp, payload_redacted | Ordered audit/event record; avoid raw secrets. |
| ModelProfile | id, provider, model_name, endpoint_ref, context_limit, enabled, config_digest | Endpoint secret stored outside DB or protected; never store secret value. |
| ModelCall | id, run_id, model_profile_id, request_id, latency_ms, input/output token counts, status, error_code | Counts may be unavailable; nullable and sourced from gateway/runtime. |
| RoutingDecision | id, run_id, router_version_id, feature_snapshot, candidate_scores, selected_profile_id, reason_codes | Store enough to reproduce/explain without sensitive raw prompt. |
| ToolCall | id, run_id, tool_id, args_redacted, result_redacted, status, started_at, ended_at | Only registered simulated tools. |
| PolicyVersion | id, digest, label, created_at | Immutable identity for Rego package revision. |
| PolicyDecision | id, tool_call_id, policy_version_id, decision, reason_code, input_digest, evaluated_at | Decision applies to a specific canonical action/context. |
| DatasetVersion | id, name, manifest_digest, split_scheme, created_at | Frozen manifest is immutable; test membership explicit. |
| EvaluationSuite | id, dataset_version_id, evaluator_version, rubric_digest, config_json | Evaluation protocol/version. |
| EvaluationCase | id, suite_id, case_key, split, expected_json, tags | Avoid exposing test cases to tuning routines. |
| EvaluationResult | id, run_id, case_id, metric_values, pass_fail, evaluator_version, created_at | Preserve metric values and rationale/evidence. |
| RouterVersion | id, algorithm, artifact_digest, feature_schema, train_manifest, validation_manifest, created_at | No test data in training manifest. |

SQLite implementation details (indexes, migrations, deletion/retention, encryption-at-rest expectations) are unresolved and should be decided before persistence code. PostgreSQL compatibility should avoid SQLite-only SQL in domain/application behavior.

## 6. Draft API contract

Base path `/v1`. JSON over loopback HTTP during local development; production transport/authentication profile is an unresolved deployment decision. All request bodies carry an explicit schema version only if compatibility needs establish it; response errors should use a stable shape. IDs are opaque strings. `Idempotency-Key` should be accepted for run creation before retries can create duplicate runs.

| Method and path | Purpose | Request (draft) | Response (draft) |
|---|---|---|---|
| `GET /health/live` | Process liveness | none | `200 {status}` |
| `GET /health/ready` | Required dependency readiness | none | `200/503 {status, dependencies}`; optional observer health does not make core unready |
| `GET /v1/models` | List configured local model profiles | none | `200 {items:[model_profile_summary]}` |
| `POST /v1/incidents` | Create/select simulation incident | `{scenario_key?, title?, facts?}` | `201 {id, ...}` |
| `GET /v1/incidents/{id}` | Read incident | none | `200 {incident}` |
| `POST /v1/runs` | Start investigation | `{incident_id, config_ref?, evaluation_tags?}` | `202 {run_id,status,trace_id}` |
| `GET /v1/runs/{id}` | Inspect run state/result | none | `200 {run, summary}` |
| `GET /v1/runs/{id}/events` | Ordered run events | `?after_sequence=&limit=` | `200 {items,next_cursor}` |
| `GET /v1/runs/{id}/routing` | Routing explanation | none | `200 {router_version,candidates,selected,reason_codes}` |
| `GET /v1/runs/{id}/tool-calls` | Inspect proposed/checked tools | none | `200 {items}`; redact args/results |
| `POST /v1/evaluations` | Evaluate selected runs/cases | `{run_ids, suite_id}` | `202 {evaluation_id,status}` |
| `GET /v1/evaluations/{id}` | Evaluation results/report metadata | none | `200 {status, metrics, failures, versions}` |
| `GET /v1/evaluation-suites` | List suites | none | `200 {items}` |
| `GET /v1/metrics/summary` | UI-safe aggregate summary | time filters | `200 {series, window}`; Prometheus remains scrape interface |

### Common errors

`400` invalid request, `404` unknown entity, `409` conflicting/idempotency state, `422` schema validation, `429` configured local capacity limit, `503` required dependency unavailable, `500` unexpected internal failure. Error body: `{error:{code,message,request_id,details?}}`; never include secrets or raw prompts in error details.

API questions to resolve before implementation: synchronous versus queued run execution; cancellation endpoint; streaming event transport; authentication when bound beyond loopback; pagination limits; schema compatibility guarantees; whether configuration mutation belongs in API or local files.

## 7. Evaluation methodology

### Evaluation layers

1. **Contract tests:** API schemas, repository behavior, tool schemas, policy adapter contract.
2. **Scenario correctness:** simulated incident facts, tool selection, evidence-grounded diagnosis, safe stop/escalation behavior.
3. **Tool safety:** allow/deny correctness, argument validation, unsupported tool rejection, no dispatch on deny/error.
4. **Reliability:** repeatability across seeds/runs, tool-loop termination, error handling, malformed model response recovery.
5. **Operational behavior:** latency, token/context counts when available, failure rates, memory/VRAM/disk, trace completeness.
6. **Routing evaluation:** compare routing policy to baselines on held-out validation/test data, including quality and cost-free local resource dimensions.

### Dataset and protocol controls

- Version every case, expected evidence, rubric, evaluator, prompt, model profile, and run configuration.
- Maintain train/validation/frozen-test partitions with manifests and hashes. Tune only on train/validation.
- Pre-register metrics and scoring rules before final test; retain per-case outcomes and aggregate uncertainty, not only a mean.
- Include adversarial prompt injection, ambiguous/incomplete evidence, unavailable tools, model timeouts, policy-engine failure, malformed tool arguments, and unsupported services.
- Separate deterministic checks (schema, authorization, required facts) from model-graded judgments. If an LLM judge is used, document its model/prompt and validate against human-labeled examples; avoid using the candidate model as its sole judge.
- Report all failures and denominators. Do not invent baseline values or thresholds. Brief 02's mandatory metrics and milestone targets must be inserted verbatim once available.

## 8. Model-routing methodology

Routing is a selection/recommendation mechanism among explicitly configured model profiles, initially likely limited to local Ollama models. The model router is advisory to the execution layer; it does not decide whether a tool action is authorized.

### Proposed pipeline

1. Define candidate eligibility via static deployment configuration (health, task support, context limit); this is not an authorization decision.
2. Extract prompt embeddings and inexpensive features (e.g. length, code presence, language, question type) and estimate `P(correct | prompt, model)`; avoid storing unnecessary raw content. Feature schema and embedding model remain implementation decisions.
3. Establish baselines: fixed default model and simple deterministic heuristic. Keep baseline available for router failure.
4. Implement at least an embedding kNN router and a learned per-model or multi-output predictor (logistic regression is a CPU-friendly starting point). Tune k/distance weighting and learned hyperparameters on validation only. Select using `argmax_m P̂(correct | x,m) − λ·Ê[cost | x,m]`; sweep λ and expose `auto:cheap`, `auto:balanced`, and `auto:quality` presets.
5. Evaluate frozen candidates on held-out test once the router and protocol are frozen. Measure per-task quality, failure rate, latency/resource profile, and calibration/selection behavior where applicable.
6. Persist router version, feature schema, training/validation manifest hashes, candidate scores, selected model, and reason codes.
7. Fall back deterministically if model artifact is missing, stale, invalid, or the router errors; surface fallback reason.

### Leakage and policy safeguards

- Never include frozen-test labels/results in feature selection, hyperparameter tuning, threshold selection, or iterative development decisions.
- No free-form prompt content should be stored in router features by default; use redacted/derived features and document privacy implications.
- Only choose from statically enabled model profiles. The downstream policy engine independently evaluates each proposed tool operation.
- Do not claim routing benefit until paired evaluation against fixed and heuristic baselines on the defined test protocol. Exact Brief 03 algorithm, metric, and milestones are pending.

## 9. Observability and telemetry schema

Use OpenTelemetry context propagation across API, run, gateway, tool, and evaluation operations. Include `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.response.finish_reasons`, and `app.prompt_version`, plus `run.id`, `incident.id`, `router.version`, `policy.digest`, `tool.id`, `evaluation.suite`, and outcome status. Pin and document the GenAI semantic-convention version. Avoid raw prompt/response by default; provide explicit opt-in local capture only after redaction controls exist.

Prometheus metrics should be bounded-cardinality counters/histograms such as request totals, model-call latency/status, run duration/status, tool-call allow/deny/status, evaluation outcomes, and router selection/fallback. Do not use incident IDs or raw tool names as unbounded labels. Phoenix stores/inspects traces locally; Grafana reads Prometheus; Prometheus scrapes app metrics. Retention, storage path, and default content capture remain configuration decisions.

## 10. Resource limits and hardware plan

Target: Intel i5 12th Gen, 16 GB RAM, RTX 3050 4 GB VRAM, Windows. Qwen3.5 4B quantization/context requirements are not specified; exact model build and quantization must be verified before workload sizing. Docker Desktop/WSL2, Ollama, model weights, Phoenix, Prometheus, Grafana, and app processes compete for memory and disk. Concurrent inference should initially be conservative and configurable. Avoid loading multiple large models simultaneously.

Measure before setting acceptance thresholds: idle and peak RSS per service, VRAM use and model load, first-token and total latency, throughput under one/few concurrent requests, database and telemetry growth, and impact of observability enabled/disabled. Provide profiles: `core` (API/UI/SQLite + Ollama), `observe` (adds Phoenix/Prometheus/Grafana), and future `postgres` (optional DB). These are proposed profiles, not proven resource fits. CPU-only fallback is an open product choice; it will be slower and must be benchmarked.

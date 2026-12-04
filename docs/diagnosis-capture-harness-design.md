# Real Model Diagnosis Capture Harness Design

## Status and scope

This design implements a single, resumable capture path for one `dev` diagnosis record per invocation. It reuses the diagnosis dataset and graders, the existing `IncidentAgent`, registered simulator tools, SQLAlchemy simulator, Ollama `/api/chat` adapter, `AgentRun` persistence, and R1 audit journal. It does not add agent features, tune prompts, run a benchmark, evaluate holdout/adversarial records, or approve state-changing operations.

The first smoke invocation is explicitly limited to one development scenario and concurrency one. The harness must not read expected findings, expected diagnosis status, forbidden conclusions, or expected final state into the agent prompt or model adapter.

## Proposed flow

```mermaid
flowchart LR
  CLI[Capture CLI: one dev scenario] --> DS[Validated dev dataset record]
  CLI --> DB[Fresh per-run SQLite simulator]
  CLI --> SEED[Existing deterministic reset and scenario creation]
  SEED --> DB
  CLI --> AG[Existing IncidentAgent]
  AG --> OM[OllamaChatModel: loopback /api/chat]
  AG --> REG[Existing registered tool registry]
  REG --> DB
  REG --> J[R1 durable audit journal]
  AG --> AR[AgentRun and AgentStep persistence]
  AG --> RAW[Raw model calls and full trajectory]
  DB --> G[Existing diagnosis graders]
  AG --> G
  DS --> G
  G --> OUT[Per-run grading result]
  RAW --> OUT
```

### Execution steps

1. Resolve the requested ID by loading only the `dev` split and matching exactly one record. The CLI has no split override.
2. Create a unique run directory containing a fresh SQLite database and fresh journal. The fixture adapter maps `initial_state` into simulator services, deployment history, and metric snapshots, and materializes only supported alert/log evidence. It records the source scenario ID and dataset version. It never leaves a scenario preset's metrics over the fixture's declared initial state.
3. Build the real `SqlAlchemySimulatorToolBackend` with `action_authorized=False`, a real `AuditJournal`, and the default deny-mutations authorizer. The harness never creates an approval grant. Mutations must remain paused/rejected by both gates.
4. Call the existing incident agent once with the dataset `user_request` as the user message, the configured Ollama model, and the real registered tools. The model sees no expected labels or grader configuration.
5. The application reads the active incident ID from trusted simulator context. Finalization uses a separate local Ollama request constrained by `IncidentReportDraft.model_json_schema()` and an empty tool list. The draft does not assign identity. If a model includes an ID, it must match the trusted ID; mismatches are rejected and recorded. The application binds the active ID to a validated draft to construct the public `IncidentReport`. Preserve every original response in the call log and trajectory. Allow at most one bounded repair; repair cannot add claims or evidence and validation errors are typed. Persist each model request outcome (request mode, raw response, per-call tokens/durations, monotonic elapsed time, timeout/error) as append-only JSONL. Persist tool execution latency with the trajectory and persist the complete `AgentExecution`, messages, tool calls, and outputs in SQL and JSON artifacts.
6. Before any model call, compare the materialized simulator projection and tool-visible fixture evidence with the fixture's declared `initial_state` and evidence records. If setup differs, persist `setup_error`; if evidence cannot be represented without contradiction or invention, persist `not_scorable`. Both cases make zero model calls and receive no diagnosis score. Otherwise, run deterministic graders against observed state, report, and trajectory. Preserve grader failures verbatim.
7. Atomically write final run metadata and grading JSON. A completed `--resume` returns the saved result without invoking the model again. An incomplete run is marked interrupted and a new run ID is required; it is not silently replayed against a partially mutated simulator.

## Persisted artifacts

Under an ignored local root, `data/diagnosis-runs/<scenario-id>/<run-id>/`:

- `simulator.sqlite3`: fresh simulator and persisted agent run/steps.
- `audit-journal.jsonl` plus its existing journal integrity metadata: R1 audit evidence.
- `model-calls.jsonl`: each actual model call outcome, latency and available Ollama token/duration counters; failures include exception category and message.
- `trajectory.json`: model conversation, all tool calls/results, final report, status and error.
- `grading.json`: scenario ID/version, graders and pass/fail details, actual state, and run metadata. Expected material is included only in this grading artifact, never in an inference request or model-visible conversation.

The model-call log is flushed after each response. Final artifacts use temporary sibling files followed by replace. Run directories are never reused except by `--resume` on a complete run, which is read-only. Capture-only telemetry and validation metadata are removed from messages sent back to the model; actual tool and assistant content remains in context.

## Isolation, authorization, and safety

- The only selectable dataset is `dev`; no code path calls `load_split("holdout", allow_holdout=True)`.
- Only the request text and scenario identifier are used to set up the model conversation. Expected findings and grader values stay in the evaluator process.
- Tools are the existing typed, registered tools and execute through the existing simulator backend. The model cannot access a DB session or arbitrary Python/OS/network capability.
- All simulator action requests pass through the existing authorization check and audit journal. Capture uses deny-by-default authorization and `action_authorized=False`; no mutation can be approved by the harness. A requested action may be captured as awaiting approval, but is not executed.
- Ollama is constrained by the existing adapter to configured loopback/Docker host-gateway URLs, timeout and context window. Concurrency is fixed at one; there is no worker pool or parallel scenario option.
- Each ordinary run gets its own DB and journal, so earlier state cannot contaminate the scenario. The deterministic seed and scenario mapping are recorded.

## Resumability and failures

`--run-id` makes a run addressable; `--resume` only reads a fully finalized run and refuses missing/incomplete artifacts. A new attempt always gets a new run ID and fresh simulator state. This avoids unsafe continuation after an interrupted call or action request. Timeouts and model/tool/database errors produce a persisted failed/abstained execution and grading envelope where grading can still be meaningfully performed; setup failures are persisted as failed run metadata with available diagnostics.

## Decision record

| Decision | Selected approach | Alternatives considered | Rationale |
|---|---|---|---|
| Orchestration | Existing `IncidentAgent` with a narrow request-text parameter | A second evaluator-specific agent loop; direct one-shot Ollama prompting | Keeps tool validation, loop limits, reporting and authorization in one tested path. |
| Tools | Existing registry and SQLAlchemy backend | Mock tools; fixture-evidence injection; direct DB reads by model | Exercises real tool schemas and simulator behavior without bypassing boundaries. |
| Model | Existing Ollama adapter with response metadata added | New Ollama client or HTTP dependency | Avoids duplicate transport, endpoint validation and timeout logic. |
| Grading | Existing dataset grader functions on captured outputs | Reimplement scoring in harness | Keeps deterministic criteria authoritative and avoids score drift. |
| Persistence | Existing `AgentRun`/`AgentStep`, plus raw per-run files | New results database or external service | Reuses application persistence and keeps raw inference details easily inspectable/local. |
| Run isolation | Separate SQLite DB and journal for each attempt | Shared seeded DB with reset between scenarios | Resumable artifacts remain immutable and scenario state cannot leak. |
| Authorization | Deny mutations and force backend authorization false | Automatically approve allowed runbook action | A real smoke test must never execute an unapproved state change. |
| Final response | Separate schema-constrained tool-free Ollama call, then at most one format repair | Ask for JSON in the tool-enabled conversation; parse free-form output | Supports Ollama JSON Schema `format`, closes tools before finalization, and preserves the original answer. |
| Service IDs | Unique case-insensitive canonical resolution with explicit trace metadata | Exact-case rejection; fuzzy matching | Removes avoidable casing failures without silently retargeting unknown or ambiguous names. |
| Fixture mapping | Materialize fixture state, expose only representable evidence, report unsupported conflicts | Reuse a closest simulator preset; rewrite labels; inject missing evidence | Keeps simulator observations and fixture answers independent; incompatible records are `not_scorable`. |
| Concurrency | Fixed one invocation and one model request at a time | Configurable worker pool | Meets resource ceiling and deterministic capture requirements. |
| Holdout | Hard-code dev-only dataset lookup | Generic split argument with caller discipline | Prevents accidental frozen-set access by construction. |
| Resume | Read-only resume of finalized runs; fresh run ID after interruption | Continue partially executed session | Avoids duplicate actions and ambiguous model/context state. |

## Known evaluation limitation

The diagnosis fixtures and simulator scenario generator are separate existing assets. The adapter writes fixture initial values exactly, stores omitted metric values as SQL `NULL`, and checks the projection plus evidence availability before inference. Evidence kinds with no safe equivalent in registered simulator outputs receive an exact `not_scorable` reason and zero model calls. For `mul-01`, baseline Payment metrics (`error_rate=0.01`, `p95_latency_ms=250`) conflict with two symptom-only metric evidence records claiming elevated 5xx and p95 latency. Those claims cannot be represented numerically without changing the initial state. The adapter keeps the baseline and labels the case not scorable; it does not inject fabricated observations or massage expected answers. The next live smoke therefore uses a different development scenario whose fixture preflight is `ready`.

The previous run repeated growing history and all tool schemas on each turn. The system instruction was compacted while retaining untrusted-input treatment, tool-only execution, no host/real-network access, evidence gathering, authorization, and action-result truthfulness. Assistant-only narrative is omitted from subsequent provider requests; tool calls and their actual results remain. Capture telemetry is no longer embedded in subsequent model messages. Tool schemas remain present for tool-calling turns, the final structured turn has no tools, the configured 4096 context is unchanged, and Ollama thinking is disabled because local `ollama show qwen3.5:4b` reports thinking is supported and enabled by default. Per-call total/cached/uncached prompt token counts, completion tokens, model/load latency, and tool latency measurements are retained. Token counts cannot be exactly attributed to individual instruction sections because Ollama provides whole-request usage only.

## Acceptance checks

- A mock-model test confirms the real registry/backend path, captured model response, tool trajectory, SQL persistence, grading invocation, clean per-run state, and no executed simulated action.
- A single explicit dev smoke command invokes `qwen3.5:4b` using the installed local Ollama service and persists all artifacts, even if inference fails.
- Targeted tests and repository `make ci` run independently of Ollama; no suite implicitly invokes inference.
- The smoke report states observed tool calls, actual grades, Ollama telemetry if supplied, local elapsed time, and all errors without declaring R2 complete.

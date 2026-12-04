# ADR-006: Diagnosis Capture Remediation

## Status

Accepted for the bounded R2 `mul-01` remediation and one development smoke run.

## Context

The first real capture retained six Ollama responses and six tool steps. The final model answer was Markdown and failed `IncidentReport` validation. Three service-scoped read calls failed because the model emitted `payment` while the simulator accepts canonical `Payment`. The verification tool returned `verified: false`, but an invalid report caused the report grader to see `not_run`. The seeded high-5xx simulator state also disagreed with the fixture initial/final state, whose Payment metrics are baseline despite available-evidence claims of elevated 5xx and latency.

The installed runtime reports Ollama `0.40.19`. The official Ollama API documents JSON Schema via `/api/chat` `format`, and documents tool definitions separately via `tools`; capture will preserve the existing tool-call interaction and make a final schema-constrained request with tools disabled. Compatibility is verified by the final local-model smoke request and the opt-in integration test. The installed model metadata reports Qwen tool calling and thinking support.

## Decisions

### D1. Constrain final response separately from the investigation tool loop

After the model stops issuing tools, the agent sends the complete conversation and actual tool results to an Ollama structured-output request using `IncidentReport.model_json_schema()`, with no tools exposed. The original unstructured response remains in the conversation and raw response log. The returned body is validated with `IncidentReport.model_validate_json` and incident ID checks. On format failure, append the failure details and allow exactly one bounded repair request. The repair may only cite successful tool-step IDs, and system derivation remains authoritative for executed actions and verification. A timeout or second validation failure abstains; it does not synthesize a successful report.

Alternatives: rely on free-form JSON in the existing tool loop (already failed); switch to a framework (unnecessary); execute another tool-enabled call (would reopen mutations and violate the finalization boundary). Separate finalization is selected because it keeps tool calling unchanged and removes mutation tools from the report-generation request.

### D2. Resolve service names by a unique case-insensitive canonical match

Service query input describes the three valid canonical identifiers. After schema validation, the simulator adapter resolves case-insensitively against persisted service rows and then checks active-incident scope. The execution record contains the original model arguments, normalized canonical value, resolved service row ID, and validation outcome. Unknown and ambiguous names fail closed. A query is never redirected to another service.

Alternatives: exact-case rejection (caused the previous avoidable tool failures); fuzzy matching (can silently retarget an incident); unrestricted case folding without ambiguity checks (unsafe on future names). Unique case-insensitive matching is deterministic and safe for the currently constrained service catalog.

### D3. Materialize only fixture state and evidence that can be represented faithfully

The adapter constructs SQLite simulator rows from the fixture's `initial_state` (including listed services, deployment history and metrics), and materializes evidence only when a source can be represented without contradicting that state. It does not seed one of the incident presets over fixture state. It validates state projection before inference and stores a `scorable`/`not_scorable` result with exact mismatches. `mul-01` is internally inconsistent: baseline Payment metrics in `initial_state` conflict with available-evidence metric claims of elevated 5xx and p95 latency. This evidence cannot be made equivalent without altering either the initial state or evidence. The new run will therefore be captured, but scored `not_scorable` if that contradiction remains; deterministic grader failures remain visible.

Alternatives: change fixture answers (prohibited); overwrite its initial metrics with incident metrics (breaks initial-state contract); fabricate alert/log/metric observations (prohibited); silently compare only selected fields (conceals mismatch). The adapter reports the precise capability/data conflict instead.

### D4. Keep request context and telemetry auditable while trimming avoidable repetition

Keep the security system message and all successful tool results. Use concise canonical-ID tool descriptions and omit tool schemas from the final structured request. Keep the current context window because the captured prompt is below the configured 4096-token context and the complete evidence history is required. Record per-call Ollama prompt/completion counts and load/model durations, plus local elapsed and each tool execution elapsed time. No prompt truncation or evidence removal is permitted.

Alternatives: truncate messages or lower context (would remove required evidence); omit security policy text (unsafe); use a second model or paid service (outside project constraints). Concise metadata and a tool-free final call reduce avoidable overhead without discarding evidence.

## Consequences

- A final schema validation failure remains a failed/abstained trial with raw candidates and validation diagnostics.
- Verification status is derived from the actual verification tool result even when model output is invalid; false remains failed.
- Tool trace stores both original and normalized resource identifiers.
- Fixture/model quality metrics are withheld as not-scorable when fixture state and evidence conflict; raw model output and tool results remain reportable.
- This ADR does not mark R2 complete, authorize mutations, change frozen labels, or start R3.

## References

- Installed `ollama --version`: `0.40.19`.
- Ollama structured outputs documentation: <https://docs.ollama.com/capabilities/structured-outputs>.
- Ollama chat API documentation: <https://docs.ollama.com/api/chat>.

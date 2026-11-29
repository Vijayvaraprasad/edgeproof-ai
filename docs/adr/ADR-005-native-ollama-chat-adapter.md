# ADR-005: Native Ollama adapter for the incident agent

**Status:** Accepted for Phase 3

## Context

The approved architecture describes LiteLLM as a future model gateway. Phase 3 requires local Ollama inference, native Ollama tool calling, and a small testable orchestration loop. It does not require a multi-provider gateway in this phase.

## Decision

Implement the agent against a narrow `ChatModel` protocol and use a small native Ollama `/api/chat` adapter for this phase. The adapter sends non-streaming requests with typed tool schemas and `options.num_ctx`, applies a configured timeout, validates response envelopes, and accepts only explicitly configured local endpoints (`localhost`, `127.0.0.1`, `::1`, or Docker Desktop's `host.docker.internal`). The default model is `qwen3.5:4b`; model name, context window, and timeout are environment-configurable.

Authorization and tool execution remain in the application tool proxy. The model adapter cannot access repositories, simulator services, shell commands, arbitrary URLs, or infrastructure controls.

## Alternatives considered

| Alternative | Reason not selected for this phase |
|---|---|
| LiteLLM from the first agent iteration | Adds another local process/configuration layer before a second provider is needed and does not remove the need to validate the native tool-call envelope. A LiteLLM-backed `ChatModel` adapter can be added later without changing the orchestrator. |
| Ollama Python SDK | Adds a runtime package and abstracts request details needed for explicit timeout, context, and response validation. The documented REST API is sufficient. |
| General-purpose agent framework | Adds orchestration behavior and tool access abstractions beyond the requested simple bounded loop. |

## Consequences

- The application remains local-first and has no paid inference dependency.
- The agent can be tested with a deterministic `ChatModel` mock without Ollama.
- Native Ollama request/response behavior is covered by opt-in integration tests.
- Multi-provider routing and LiteLLM gateway integration remain future work and require an adapter plus their own tests.
- In Docker on Windows, access to host Ollama may require the configured `host.docker.internal` endpoint and a host Ollama bind configuration; native Windows API development uses `127.0.0.1`.

## Security controls

- Endpoint host validation is allowlisted; model tool arguments cannot affect the URL.
- Tool definitions sent to the model contain only the eight simulator tool schemas.
- All model tool calls pass strict Pydantic validation, step/repetition limits, evidence-order checks, and an independent approval gate for mutations.
- Sensitive simulator mutations pause until the API receives an explicit approval request bound to the exact pending arguments.

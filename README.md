# EdgeProof

EdgeProof is a local-first AI control plane. The repository contains the FastAPI/React foundation, a deterministic three-service simulator, a bounded simulated incident-response agent, and the R1 durable audit journal. R2 adds diagnosis-report grounding and local evaluation scaffolding. **R2 model-quality/generalization evaluation is incomplete:** no diagnosis dev/holdout model trials have been scored. The ML router, OPA/Rego integration, and full LLM Ops/observability pipeline remain future work.

## Prerequisites

- Python 3.11 (the `py` launcher is supported on Windows)
- `uv` 0.13.7 or newer, with `uv.lock` kept committed
- Node.js 22 and npm
- GNU Make for the authoritative `make ci` command
- Docker Desktop with Docker Compose v2 for `make dev`

The local Python lock and npm lock make dependency installation reproducible. Initial dependency installation requires network access; running the application and checks does not call a paid API or external service.

## Quick start

```powershell
Copy-Item .env.example .env
make install
make dev
```

Open <http://127.0.0.1:5173>. The page reads API readiness through the Vite `/api` proxy. The API is also available at <http://127.0.0.1:8000/health/ready> and its OpenAPI schema at <http://127.0.0.1:8000/docs>.

The Compose stack binds only to loopback. SQLite is stored in the named `edgeproof-data` volume. Compose does not start Ollama, and this health-only slice does not call Ollama or LiteLLM; gateway connectivity remains a Phase 1 follow-up.

## Local development without Docker

In one terminal:

```powershell
uv sync --locked
uv run uvicorn edgeproof.api.main:app --app-dir backend/src --host 127.0.0.1 --port 8000 --reload
```

In another terminal:

```powershell
npm ci
npm run dev
```

The Vite proxy forwards `/api/health/*` to the API. Environment-based settings use the `EDGE_` prefix; `.env.example` has non-secret defaults. Do not put credentials in source control.

## Authoritative local CI

`make ci` is the zero-cost local acceptance command. It installs locked dependencies, checks formatting, runs Ruff/ESLint and mypy/TypeScript, runs pytest/Vitest, builds the frontend, and validates Compose configuration. CI does not download models, call hosted inference, or require paid services.

Individual commands:

| Command | Action |
|---|---|
| `make install` | Sync Python lock and install npm workspace lock |
| `make lint` | Ruff and ESLint |
| `make typecheck` | mypy and TypeScript |
| `make test` | pytest and Vitest |
| `make format` | Format Python and frontend source/config |
| `make format-check` | Verify formatting without modifying files |
| `make build` | Production frontend build and TypeScript build check |
| `make dev` | Build and start the local Compose stack |
| `make db-upgrade` | Apply configured Alembic migrations |
| `make db-seed` | Reset SQLite to the reproducible simulator baseline (seed 2026) |
| `make ci` | Full local checks plus Compose config validation |

GitHub Actions runs the same `make ci` checks on pushes and pull requests. The local command remains authoritative and needs no CI subscription.

## Repository layout

```text
backend/src/edgeproof/
  api/             FastAPI routes, application factory, error mapping
  application/     Simulator use cases, typed agent tools, and bounded orchestration
  domain/          Framework-independent simulator vocabulary
  infrastructure/ SQLAlchemy models, simulator adapters, Ollama, and structured logging
  ml/              Future routing/evaluation algorithms
backend/alembic/   Migration environment
backend/tests/     pytest API tests
frontend/src/      React health UI, API client, Vitest tests
docs/              Approved requirements, architecture, R1/R2 design and test reports
evals/diagnosis/   Versioned diagnosis scenarios, split checks, graders and runner
```

Diagnosis fixtures and methodology are described in `docs/diagnosis-generalization.md` and
`docs/diagnosis-evaluation-methodology.md`. Dataset validation is part of `make test` and is
available as `make eval-diagnosis-validate`. Frozen holdout loading/scoring requires an explicit
evaluation opt-in; see the not-run status in `docs/diagnosis-holdout-report.md`.

## Configuration and API

- `EDGE_ENVIRONMENT`, `EDGE_LOG_LEVEL`, `EDGE_DATABASE_URL`, and `EDGE_LOG_JSON` configure the API.
- `EDGE_OLLAMA_BASE_URL`, `EDGE_OLLAMA_MODEL`, `EDGE_OLLAMA_CONTEXT_WINDOW`, and `EDGE_OLLAMA_TIMEOUT_SECONDS` configure local inference.
- `GET /health/live` (alias `/healthz`) reports process liveness.
- `GET /health/ready` (alias `/readyz`) checks SQLite with `SELECT 1` and reports 503 if the required database is unavailable.
- Errors use `{ "error": { "code", "message", "request_id", "details?" } }`; request IDs are server-generated and returned in `X-Request-ID`.
- Structured JSON logs are written to stdout. Sensitive request bodies and credentials are not logged.

Simulator API routes:

- `POST /v1/simulator/reset` with `{"seed":2026,"idempotency_key":"reset-2026"}` resets local simulator state. Reset, scenario creation, and action mutations require `X-EdgeProof-Approval-Token` and a unique idempotency key.
- `GET /v1/simulator/state` returns the seeded entities and state.
- `POST /v1/simulator/scenarios` with a scenario type, seed, and idempotency key creates deterministic evidence.
- `POST /v1/simulator/incidents/{id}/actions` applies one runbook-allowed action or attempts resolution.
- `POST /v1/agent/investigations` investigates a simulator incident and persists its full trajectory.
- `POST /v1/agent/runs/{run_id}/approve` explicitly approves or denies the exact pending mutation.
- `GET /v1/agent/runs/{run_id}` retrieves a stored report and trajectory.
- `POST /v1/simulator/audit/recover` reconciles the local audit journal against SQLite without replaying operations; it requires the operator token.

Operational actions mutate SQLite simulator records only and write their audit trail to the separate local journal file. The simulated suspicious source uses documentation-only IP `198.51.100.23`; there are no shell, network, or firewall operations. Run `make db-upgrade` followed by `make db-seed` to prepare a fresh local database. Configure `EDGE_AGENT_APPROVAL_TOKEN` in your ignored `.env` before using state-changing HTTP routes.

## Architecture and scope

See `docs/01-product-requirements.md`, `docs/02-architecture-and-security.md`, `docs/03-traceability-and-delivery.md`, and `docs/04-brief-traceability.md`. The incident agent workflow is documented in [docs/phase3-incident-agent.md](docs/phase3-incident-agent.md), and its provider choice in [ADR-005](docs/adr/ADR-005-native-ollama-chat-adapter.md). The modular monolith retains separate API, application, domain, infrastructure, and future ML code.

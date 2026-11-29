# Repository guidance for coding agents

## Approved architecture

Read `docs/01-product-requirements.md` through `docs/04-brief-traceability.md` before making architectural changes. Treat the three files under `docs/source-briefs/` as requirements sources. The user's local-first, no-paid-API/GPU, Windows/hardware, simulated-workload, and safety constraints take precedence over incompatible optional tracks in a brief. Record any architecture change in a numbered ADR under `docs/adr/` before implementing it.

## Boundaries

- Keep the backend a modular monolith with `api`, `application`, `domain`, `infrastructure`, and `ml` packages.
- Domain and application code must not import FastAPI, SQLAlchemy, provider SDKs, or UI code.
- Keep HTTP mapping in `api`; database/provider-specific behavior in `infrastructure`.
- Keep authorization independent of ML routing. Never let router output authorize a tool action.
- The simulated incident agent may access only explicitly registered simulated tools. Never add shell, subprocess, arbitrary filesystem, or arbitrary network access for an agent.
- Do not implement an agent, inference, evaluation, policy, or router feature without the corresponding phase and tests.

## Engineering rules

- Add type annotations to public functions, methods, and components/interfaces.
- Avoid circular imports and hidden global mutable state; use explicit application dependencies.
- Read configuration from environment settings. Never commit credentials or real `.env` files.
- Keep structured logging and the common HTTP error envelope; do not log secrets, prompts, or raw incident payloads by default.
- Keep `uv.lock` and `package-lock.json` committed and use locked/synchronized installs.
- Add tests for behavior changes. Do not claim checks passed unless their commands actually completed successfully.
- Keep the frontend independent of backend internals; use the documented API contract and Vite proxy.

## Validation commands

- `make format` formats source.
- `make format-check` checks formatting.
- `make lint` runs Ruff and ESLint.
- `make typecheck` runs mypy and TypeScript.
- `make test` runs pytest and Vitest.
- `make build` builds the frontend.
- `make ci` is the authoritative zero-cost local acceptance command; run it before reporting completion.

# EdgeProof Project Status

**Updated:** 2026-11-29

## Completed and validated areas

- Repository foundation, deterministic three-service simulator, bounded incident-response agent, adversarial reliability fixes, and R1 durable audit journal are present in the repository.
- R2 diagnosis report fields, deterministic scenario dataset, split/integrity checks, and twelve code graders have been added.
- Diagnosis dataset currently validates as 64 records: 40 dev, 16 holdout (28.57% of the non-adversarial set), and 8 adversarial. The holdout is disjoint by scenario family.
- Final local `make ci` passed using a temporary uv environment: Ruff/Prettier/ESLint, mypy/TypeScript, 86 backend tests passed, 2 opt-in Ollama tests skipped, dataset validation, 2 frontend tests passed, production build, and Docker Compose config.

## R2 status: partially complete

Implementation and acceptance tests are in progress. No model trials were run on the diagnosis dataset, so dev/holdout diagnosis metrics and model generalization remain unmeasured. Do not treat the holdout report's N/A values as zero scores or as acceptance passes. R2 must not be marked complete until actual trials, scoring, and all applicable regression/CI results are documented.

The local Ollama installation lists `qwen3.5:4b`, but R2 did not run it against the new dataset. The score runner currently consumes recorded agent trajectories; a fixture-to-agent model capture harness is still needed to generate comparable dev/holdout trials.

## Current phase boundary

R1 audit and fail-closed behavior is preserved. R3 has not started. No dependency versions were intentionally changed as part of R2.

## Source documents

The approved planning equivalents are `docs/01-product-requirements.md`, `docs/02-architecture-and-security.md`, `docs/03-traceability-and-delivery.md`, and `docs/04-brief-traceability.md`. The R2 investigation and implementation plan is `docs/diagnosis-r2-investigation-and-plan.md`.

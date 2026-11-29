# R2 Read-only Investigation and Implementation Plan

**Status:** Investigation complete; implementation plan recorded before R2 code changes.
**Scope:** Diagnosis generalization and evidence-based evaluation only. R1 journal/authorization behavior is preserved.

## Sources inspected and unavailable names

Inspected the approved equivalents available in this repository:

- `docs/01-product-requirements.md` (PRD)
- `docs/02-architecture-and-security.md` (architecture, security, evaluation methodology)
- `docs/03-traceability-and-delivery.md` (traceability)
- `docs/04-brief-traceability.md`
- `docs/phase3-incident-agent.md`
- `docs/phase3-adversarial-reliability.md`
- `docs/audit-journal-design.md` and `docs/audit-recovery-test-report.md`
- source brief `docs/source-briefs/brief-02-agent-evals.md`
- simulator, agent orchestration, tool schemas/backends, and current agent/adversarial/simulator tests under `backend/`.

The requested exact paths `docs/PRD.md`, `docs/architecture.md`, `docs/evaluation-strategy.md`, `docs/requirements-traceability.md`, `docs/KNOWN_LIMITATIONS.md`, and root `PROJECT_STATUS.md` do not exist. The equivalent approved material above was used where present. There is no separately approved evaluation strategy; its baseline is section 7 of `docs/02-architecture-and-security.md` and Brief 02. There is no existing diagnosis evaluation dataset, frozen holdout, evaluation runner, or grader implementation to inspect.

## Current implementation findings

1. `IncidentAgent` accepts a model-produced `IncidentReport` with one free-text root cause and evidence strings. It checks the incident ID and requires successful results from five evidence tools.
2. The final report's evidence list is overwritten with serialized successful read-tool results, so arbitrary model evidence strings do not survive. However, evidence is not assigned stable IDs, and the output cannot separate facts, hypotheses, contradictions, or missing evidence.
3. Root-cause validation is a string-cue check against the runbook scenario type (`SCENARIO_CAUSE_CUES`). It can reject some unsupported causes, but it does not establish that cited observations logically support a cause, distinguish confirmed/probable/undetermined, or handle multiple/contradictory causes with a reusable rubric.
4. Missing any one of the five evidence tools prevents a report; the loop does not produce a structured explanation of which evidence is missing. Unknown service/deployment references are handled by tool schemas/backend lookups, not represented in a diagnosis contract.
5. The simulator's deterministic catalog has eight single-cause scenario types. Each `ScenarioSpec` has one service, one expected action, initial metrics, and verification thresholds. It does not model multi-failure, contradictory, selectively missing, ambiguous, or tool-failure fixtures as first-class scenarios.
6. The agent tools are typed Pydantic contracts around allowlisted simulator operations. Mutations remain behind authorization, preconditions, simulator transaction/journal, and R1 audit controls. Agent receives no direct DB or OS capability.
7. There is no general evaluation dataset or deterministic grader code. Existing tests verify selected behavior, including seeded repetitions of the same simple scenario; those seed changes are not independent scenario families and are not a generalization benchmark.
8. No holdout protection mechanism exists because no diagnosis dataset exists. The current test suite is not split into development and frozen holdout, and no dataset integrity, duplicate, leakage, or version checks exist.
9. No measured diagnosis accuracy, abstention, false-attribution, evidence coverage, or holdout performance exists. It would be invalid to claim those results before executing an evaluator over actual scenarios/model runs.

## R2 implementation plan

1. Add an isolated `evals/diagnosis/` data package, JSON Schema, deterministic scenario records, documented version/hash manifest, duplicate detection, split validation, leakage checks, and a validator CLI. Keep dev/adversarial input available to optimization and make holdout loading opt-in through an explicit evaluation command with frozen artifact metadata; do not use holdout labels in prompt or grader development.
2. Add at least 40 semantically distinct deterministic fixture records across the requested families, grouping holdout by family/template where feasible. Preserve the existing simulator catalog and add only fixture data/adapter logic needed for diagnosis evaluation.
3. Extend the response schema compatibly with explicit `root_cause_status` and evidence-grounded fields. Derive evidence IDs from successful read-tool trajectory steps and validate references against those IDs. Derive execution/verification truth from tool results, never from the model. Make report abstention explain missing/contradictory/unknown evidence.
4. Add independent, deterministic code graders with a common pass/fail, actual, expected, reason, and evidence-reference result. Add exact simulator-state assertions and adversarial regression tests. Do not add an LLM judge because these properties are code-checkable.
5. Add reproducible evaluator/report commands for development and separately frozen holdout runs. Record model/prompt/dataset/evaluator/config versions and actual execution metadata. If a model is unavailable, clearly report not-run rather than inventing a quality score.
6. Update traceability, known limitations, project status, methodology, holdout, and failure-analysis docs with actual results only. Re-run R2 tests, existing Phase 3 adversarial tests, R1 audit/API tests, full backend/frontend suite, and `make ci`; explicitly report failures/skips.

## Intended acceptance evidence

- At least 40 additional schema-valid records; at least 25% assigned to a separate holdout.
- Automated duplicate, split-leakage, schema, and integrity checks tested with negative fixtures.
- Twelve deterministic diagnosis graders with auditable outcomes and evidence references.
- Regression coverage for each of the ten requested adversarial behaviors.
- Dev and holdout results reported separately. A holdout report is marked not-run if the required frozen evaluation was not actually executed; no simulated/mock result is labeled model quality.
- R1 journal, approval, idempotency, fail-closed, and no-replay tests remain intact and pass.

## Changes explicitly excluded

No dependency changes, routing changes, frontend work, R1 redesign, real infrastructure access, unrestricted capabilities, or automatic transition to R3.

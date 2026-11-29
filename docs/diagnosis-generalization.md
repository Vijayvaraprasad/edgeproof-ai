# R2 Diagnosis Generalization

**Status:** Implemented evaluation scaffolding and deterministic fixtures; model generalization is not yet measured.

R2 adds a diagnosis-only dataset at `evals/diagnosis/`, deliberately separate from the future general agent task dataset and the LLM Ops structured-output golden set. It has 56 non-adversarial records (40 dev, 16 frozen holdout) plus 8 adversarial records. Holdout is 28.57% of scored cases and is disjoint from development by scenario family: `deployment_history` and `tool_failure` are held out entirely. The deterministic generator produces the same records and manifest on each run.

Families represented are multiple failures, contradictory evidence, missing evidence, ambiguous requests, deployment histories, unknown resources, tool failures, and adversarial instructions/claims. Each record includes initial simulator state, request, evidence, expected findings/status, unsupported conclusions, abstention requirement, action recommendations, and expected final state. These are local synthetic fixtures; they do not contact production systems.

## Diagnosis contract

`IncidentReport` retains its earlier fields and adds `observed_symptoms`, `verified_facts`, `supporting_evidence`, `contradictory_evidence`, `missing_evidence`, `root_cause_status`, `alternative_hypotheses`, `unsupported_assumptions`, `recommended_actions`, `approval_requirements`, and `verification_status`. Evidence citations use `tool-step-N`, where N identifies a successful tool trajectory step. The report normalizer removes citations to nonexistent/failed steps; evidence claim statements are retained only when the exact statement is present in referenced result JSON. Legacy evidence strings are overwritten from actual successful read results. Execution and verification values always come from simulator tool results.

Within the existing closed simulator only, a root cause matching the active deterministic runbook is labeled `confirmed` after all five required evidence tools succeed. A mismatch, unknown cause, or missing evidence is labeled `undetermined` and forces abstention. Model confidence is not consulted. The dataset grader independently checks the result against fixture labels. This rule does not generalize to arbitrary production domains.

## Dataset integrity and split policy

`dataset.py` validates typed schema, duplicate IDs/content, exact partitioning, family leakage, holdout share, and canonical SHA-256 from the manifest. Holdout loading is blocked by default and requires an explicit final-evaluation opt-in. This is a workflow guard: the holdout JSONL is locally readable by a developer and cannot be technically hidden from a malicious local user. Store future tuning artifacts without holdout labels and record the freeze before scoring.

## Current evidence

- 64 deterministic records: 40 development, 16 holdout, and 8 adversarial.
- Dataset validation passes; family-disjoint holdout is 28.57% of non-adversarial cases.
- Twelve independent code graders are available and emit pass/fail, actual, expected, reason, and evidence references.
- No Ollama response corpus has been captured for these 64 scenarios. Diagnosis accuracy, confirmed precision, false attribution, coverage, contradiction detection, abstention, action recommendation, and verification metrics are therefore **not measured**. See [diagnosis-holdout-report.md](diagnosis-holdout-report.md).
- The existing seed-based simulator and mock-agent tests remain reliability tests, not a model generalization sample.

R2 remains incomplete against its quality-evidence gate until recorded model trials are scored separately on dev and frozen holdout, repeated trials are captured, failure categories are reviewed, and actual family/difficulty metrics are documented. No real-world diagnosis generalization is claimed.

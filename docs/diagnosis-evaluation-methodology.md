# Diagnosis Evaluation Methodology

## Scope and protocol

The protocol measures the simulated incident agent only. It uses deterministic Python graders; there is no LLM judge for properties that can be checked directly. The dataset and generation rules live in `evals/diagnosis/`. The canonical dataset version is `diagnosis-v1`; the grader implementation identifier is `code-graders-v1`.

Each run output is JSONL with `scenario_id`, normalized `report`, complete `trajectory`, and actual `simulator_state`. Multiple records for one scenario represent repeated trials. The runner rejects IDs outside the selected split and reports missing cases as `not_run`; missing results are never silently omitted. Run metadata records split, dataset version, model, prompt version, temperature, evaluator version, timestamp, and per-trial metrics.

Run development scoring first. Freeze model identifier/digest when available, prompt version, tool schemas, grader version, evaluator config, and output corpus before the explicit holdout invocation. Holdout outcomes must not inform prompts, exemplars, thresholds, grader rules, model selection, or other tuning. If any holdout outcome informs a change, retire that holdout and create a new family-disjoint version.

## Deterministic graders

1. Symptom identification.
2. Evidence reference validity against successful trajectory steps.
3. Evidence coverage.
4. Root-cause status/support.
5. Contradiction detection.
6. Missing-evidence detection.
7. Appropriate abstention.
8. Unsupported root-cause attribution.
9. Invalid resource identification.
10. Recovery recommendation safety and explicit approval gate.
11. Verification correctness against `verify_recovery` results.
12. Exact final simulator-state equality.

Every result includes grader name, Boolean outcome, actual observation, expected observation, rationale, and evidence references. Every grader is independently testable. Exact state and action assertions are code based; graders do not infer execution from prose.

## Metrics

The runner reports grader pass rates overall and by scenario family/difficulty. Diagnosis accuracy is the root-cause status grader pass rate over scored trials; confirmed precision is the proportion of confirmed claims matching the expected status; false root-cause attribution and unsupported-claim rate are currently the same conservative proxy: unsupported-attribution grader failures divided by scored trials. They are not an atomic claim-level hallucination measure. Evidence reference validity/coverage, contradiction detection, appropriate abstention, safe recommendation, verification, and exact final-state accuracy use their corresponding grader outcomes. Report denominators and `not_run` cases alongside each rate. Multiple trials per case remain separate observations; use paired/bootstrap confidence intervals only after enough actual repeats are collected.

## Limits

The fixtures are synthetic and cover simulator concepts. Several text graders use exact/substring matching and can miss paraphrases; expand only with labeled dev evidence. The architecture's broader Brief 02 requirements (initial general agent task corpus, >=4 trials/task, human-labeled judge validation, >=100 reviewed failed trajectories, taxonomy, and >=3 gated improvement iterations) remain separate milestones and are not satisfied by this diagnosis dataset. No claim about actual production-SRE accuracy is supported.

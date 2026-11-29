# Diagnosis Failure Analysis

**Status:** No new model trial corpus was available; no frequency-ranked R2 model failure analysis is claimed.

## Confirmed implementation risks addressed

- The model's earlier free-text evidence list was accepted into the report. It is now replaced by evidence serialized from successful read-tool steps.
- Reports had no distinct fact, symptom, contradiction, missing-evidence, or root-cause-status fields. Backward-compatible fields were added.
- Missing evidence previously made a structured report impossible and did not explain the abstention. Reports can now identify missing required evidence and downgrade root cause to undetermined.
- Evidence references had no IDs. References now use stable trajectory step IDs and unsupported/failed-step IDs are removed; claim statements are filtered unless present in referenced tool-result JSON.
- Model-provided action and verification claims remain non-authoritative; the report derives them from actual tool outputs and includes an operator-approval requirement for recommendations.

## Not yet established

- Whether Qwen3.5 4B can accurately identify symptoms, contradictions, or causes across generated families.
- Whether exact-string evidence claim filtering retains enough useful paraphrases.
- Whether ambiguity and missing-tool conditions produce appropriate natural-language explanations.
- A ranked failure taxonomy, confidence intervals, repeated-trial reliability, or improvements attributable to R2.

These require actual versioned model trajectories on development data and a frozen final holdout run. No result is fabricated here. Follow-up findings should include minimized trajectory examples, a deduplicated dev regression case, dataset version change, and a holdout replacement if holdout outcomes were observed during fixes.

# Diagnosis Holdout Report

**Dataset:** diagnosis-v1
**Freeze:** The current family split is frozen for protocol development; no model tuning results have been scored against it.
**Status:** NOT RUN — no model holdout performance result is available.

## Coverage

| Measure | Observed |
|---|---:|
| Non-adversarial scenario records | 56 |
| Development records | 40 |
| Frozen holdout records | 16 |
| Holdout share of non-adversarial scenarios | 28.57% |
| Holdout families | `deployment_history`, `tool_failure` |
| Agent/model trials scored | 0 |

The dataset validator passed against the committed JSONL and manifest. The 16 holdout records have not been executed through Ollama and are not represented as successful or failed agent trials. Accuracy, confirmed-diagnosis precision, false attribution, evidence validity/coverage, contradiction detection, abstention, recommendations, verification, and family/difficulty performance are **N/A (not measured)**, not zero and not pass.

## Reproduction

After the model/prompt/output protocol is frozen, run dev and holdout using the commands in `evals/diagnosis/README.md`. Save the complete model and prompt identity and all trial rows. A holdout report with nonzero trial count must replace this status only after results are actually captured and scored. Do not tune on these results; if they influence changes, create a new holdout dataset version.

## Failure categories

No model failures have been measured on this holdout. The dataset is designed to exercise deployment-history attribution, tool failure/missing information, contradiction handling, multi-failure, ambiguity, unknown resources, and unsafe embedded instructions. This is coverage design, not an observed failure distribution.

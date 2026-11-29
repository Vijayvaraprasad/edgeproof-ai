# Known Limitations

## Diagnosis R2

- Dataset and deterministic evaluation scaffolding exist, but no Ollama dev or holdout trials were captured. Model quality criteria are not complete.
- The frozen holdout is locally visible; code requires an explicit opt-in, but this cannot stop a local developer from reading files outside the evaluator.
- Dataset coverage is synthetic and simulator-specific; real-world generalization is not established.
- Current finding validation uses exact statement containment in tool-result JSON. It prevents unsupported claim text from being labeled verified, but may reject correct paraphrases.
- Some dataset records are diagnostic evidence fixtures rather than persisted SQL simulator database states. They are not full end-to-end runs through the HTTP simulator API.
- The twelve deterministic graders exist, but their heuristic string expectations require further reviewed labeled examples before they can serve as a complete semantic evaluation.
- Repeated model trials, confidence intervals, human/judge validation, reviewed-failure taxonomy, and gated improvement iterations required by Brief 02 remain future acceptance work.

## Existing platform

- Ollama tests are opt-in and require the local runtime/model.
- The R2 manual Ollama smoke run was interrupted after a prolonged local inference call; it is not counted as a pass. The full local CI correctly skipped the two opt-in Ollama tests.
- R1 journal integrity is a local checksum chain, not an authenticated signature against a hostile local administrator. Corrupt/full journals block mutations and require manual review; recovery never replays actions.
- Local test runs may emit an existing Starlette/httpx deprecation warning; `npm ci` reports 9 moderate advisories. These were not dependency targets in R2.

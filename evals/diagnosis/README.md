# Diagnosis generalization dataset

Version `diagnosis-v1` is separate from the future general agent task dataset and the LLM Ops structured-output golden set. It contains 64 deterministic records: 40 development, 16 frozen holdout, and 8 adversarial records. The holdout is 28.57% of the 56 non-adversarial scenarios and is grouped by entire scenario families (`deployment_history`, `tool_failure`) so no generator family is shared with development.

Each record includes its family/template, difficulty, initial state, request, available evidence, expected findings/status, prohibited conclusions, abstention requirement, permitted action recommendations, and expected final simulator state. No production data or real infrastructure is used.

## Validation and integrity

Run from repository root:

```powershell
.venv\Scripts\python.exe evals\diagnosis\generate_scenarios.py
.venv\Scripts\python.exe -m evals.diagnosis.dataset
```

Generation is deterministic and rewrites split JSONL plus `manifest.json`. Validation checks Pydantic schema, unique IDs/content, exact split partitioning, family leakage, >=25% holdout, and canonical SHA-256. Compare the manifest in code review before accepting a dataset version change. `load_split("holdout")` raises unless explicitly called with `allow_holdout=True`; the CLI also requires `--allow-holdout`. The holdout file is versioned and locally visible, so this is a workflow guard, not cryptographic access control. Prompt authors must not use holdout labels/results for tuning.

## Evaluation protocol

Record one JSONL output per trial with `scenario_id`, normalized `report`, tool `trajectory`, and actual `simulator_state`. Score separately:

```powershell
.venv\Scripts\python.exe -m evals.diagnosis.runner --split dev --outputs run.jsonl --output docs/results/diagnosis-dev.json --model ollama/qwen3.5:4b --prompt-version agent-report-v2 --temperature 0
.venv\Scripts\python.exe -m evals.diagnosis.runner --split holdout --allow-holdout --outputs holdout-run.jsonl --output docs/results/diagnosis-holdout.json --model ollama/qwen3.5:4b --prompt-version agent-report-v2 --temperature 0
```

The runner reports trial counts, not-run cases, per-grader results, overall metrics, and family/difficulty breakdowns. It never silently drops missing outputs. The runner does not invoke the model itself; capture model trials through the approved agent/simulator harness. Repeated trials are represented as multiple rows for one scenario. Do not inspect holdout output until model, prompt, grader, and run protocol are frozen. No real-world-generalization claim is supported by this synthetic dataset.

## Local agent capture

The one-scenario capture harness uses the existing incident agent, Ollama adapter, registered simulator tools, isolated SQLite database, R1 journal, and deterministic graders. It only selects from the `dev` split. It never approves a state-changing tool request. Each new attempt uses a fresh run ID and simulator state:

```powershell
uv run --locked python -m evals.diagnosis.capture --scenario-id mul-01 --run-id qwen-smoke-001 --model qwen3.5:4b --timeout-seconds 300
```

Artifacts are written below `data/diagnosis-runs/<scenario-id>/<run-id>/`. The capture includes Ollama responses and available token/duration counters, tool trajectory, simulator state, journal records, and grader results. Reopen a completed capture without invoking the model using `--resume` and the same scenario/run IDs. If a run is interrupted, use a new run ID; the harness does not continue an uncertain partial execution. The fixture grader compares expected state to the actual simulator state, so incompatibilities remain visible as failures rather than being normalized away. Architecture and safety details are in [`docs/diagnosis-capture-harness-design.md`](../../docs/diagnosis-capture-harness-design.md).

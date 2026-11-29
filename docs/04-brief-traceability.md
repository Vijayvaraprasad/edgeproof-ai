# Brief Requirements Traceability Matrix

**Purpose:** Trace the mandatory milestones and named metrics from the three user-supplied architecture briefs to EdgeProof modules, future tests, and acceptance evidence. This is a design-time mapping only: no application code, tests, benchmark runs, or results are claimed.
**Source mapping:** [Brief 01](source-briefs/brief-01-llm-ops.md) is `BRIEF (1).md`; [Brief 02](source-briefs/brief-02-agent-evals.md) is `BRIEF (2).md`; [Brief 03](source-briefs/brief-03-auto-routing.md) is `BRIEF.md`.

## 1. Source interpretation

The briefs contain mandatory milestones and measurements, and also contain alternative tracks/workloads, examples, suggested stacks, stretch goals, interview prompts, and red-flag advice. This matrix treats the named M0–M7 and M0–M5 milestones, their `Done when` statements, and the “What to measure” tables as the core requirements. It does not turn alternative track choices, examples, or stretch goals into mandatory scope unless the user's project request independently requires the same capability.

The following user constraints control conflicts: no paid inference/GPU/services, local-first Windows execution, Ollama + Qwen3.5 4B, specified simulated microservice incident-response workload, and no unrestricted host/OS tools. Conflicting source milestones are retained as requirements, but flagged for a compliant interpretation or explicit disposition rather than silently waived.

## 2. Brief 01 — LLM Ops

| ID | Milestone/source requirement | Planned component | Planned test/evidence | Acceptance mapping / status |
|---|---|---|---|---|
| B01-M0 | Run locally against one model; golden set ≥200 labeled examples split into dev/test; `make eval` prints per-field accuracy, schema-valid rate, p50/p95 latency, cost/request | Incident-response structured result schema, eval suite, baseline report | Dataset count/schema test; dev/test leakage check; command artifact check | One command emits baseline table saved to `results/baseline.json`; test is gate-only. Planned |
| B01-M1 | FastAPI/Pydantic; `/healthz` and `/readyz`; prompts outside Python strings in versioned YAML with model/params and IDs; every response/log has `prompt_version`, `model`, `git_sha`; Docker image, env secrets, `.env.example` | API, prompt registry, configuration, Compose | API/health contract tests; prompt-source scan; metadata assertion; secret scan; Compose smoke | `docker compose up`; each response identifies prompt/model and metadata. Planned |
| B01-M2 | All model calls via LiteLLM; per-call timeouts; exponential backoff+jitter only for 429/5xx/timeouts; never retry 400; honor `Retry-After`; second-provider/model fallback and circuit breaker; validate structured output; one repair retry then typed error; input/max-token caps and per-client rate limits | Gateway adapter, resilience policy, output validator, quotas | Deterministic fake-adapter failure matrix; retry count/delay/Retry-After assertions; circuit-breaker test; malformed-output and cap tests | Primary failure produces successful fallback visible in trace. Provider multiplicity conflicts with local/no-paid target; see §5. Planned with conflict |
| B01-M3 | OTel request span + child LLM spans; attributes `gen_ai.request.model`, input/output tokens, finish reasons, `app.prompt_version`; pin GenAI convention version. Prometheus RPS, p50/p95/p99, TTFT if streaming, tokens in/out, cost/min, error classes (rate-limit/timeout/provider-5xx/schema-fail), fallback rate. Grafana JSON dashboard, ≥2 alerts: SLO burn and cost spike | OTel instrumentation, local Phoenix/Prometheus/Grafana profile, dashboard/alert config | Span schema tests; metrics scrape tests; dashboard/config validation; alert rule tests; slow-request trace walkthrough | All specified signals and both alert classes; TTFT only if streaming. Cost-spike alert needs interpretation when local billed cost is zero. Planned |
| B01-M4 | PR unit tests + test eval (or stratified fast PR subset/full nightly); compare to main baseline; fail if accuracy drop exceeds selected threshold (example 2 points) or p95/cost regression exceeds selected threshold (example 15%); publish comparison; merge builds/pushes image and deploys staging | CI + evaluation gate + artifact pipeline | Inject regression; retain blocked-run link and comparison summary | At least one regression is demonstrably blocked. Example thresholds are not fixed: set from baseline and approve. Planned |
| B01-M5 | Canary share (example 10%) via weighted routing/flag; predeclare rollback criteria; rollback one-command/automatic without rebuild; prompt rollback via config | Versioned prompt/model config and local canary simulation | CI-passing but canary-failing change; rollback drill artifact | Recorded rollback drill with no rebuild. Canary percentage/criteria to be chosen. Planned |
| B01-M6 | k6 or Locust ramping RPS to latency degradation and 429 onset; cost/request, per 1,000 successful requests, monthly projection at stated traffic; identify dominant cost; one reduction experiment | Load test profile, usage accounting, report | Load output, measured capacity table, before/after experiment | README/report has load and cost tables. Paid inference banned; report actual bill separately from any reference estimate. Planned with conflict |
| B01-M7 | `RUNBOOK.md` for each alert (meaning, first checks, mitigation); `postmortems/001-*.md` blameless real build incident (timeline, impact, root cause, changes) | Operational docs and incident record | Runbook scenario walkthrough; postmortem completeness review | Another operator can follow runbook; at least one real build incident documented. Planned |

### Brief 01 metrics and exact reporting obligations

| Metric | Definition/conditions from source | Planned evidence |
|---|---|---|
| Task accuracy | Per-field exact match on test; judge score for free-text fields | Per-field evaluation report with denominator |
| Schema-valid rate | First-try parse into response model | First-attempt parse counter/report |
| Availability / success rate | Requests returning valid result | API outcome metric and chosen SLO window |
| p50 / p95 / p99 latency | End-to-end API under load | Load report and Prometheus histograms |
| TTFT | Time to first token if streaming | Streaming-only metric/report |
| Error rate by class | 429, timeout, 5xx, schema-fail as percentage of requests | Bounded-cardinality error-class metric |
| Fallback rate | Requests served by secondary provider | Fallback counter and trace annotation; local fallback definition unresolved |
| Cost/request; cost/1k successes | Actual token usage × dated price table | Usage-linked calculation; local no-paid cost conflict documented |
| Eval gate catches | Count of blocked PRs with links | CI history and linked comparison tables |

Source examples, **not mandatory fixed targets**: 99% schema-valid over 7 days; p95 <4 s at 5 RPS; cost/1,000 successful requests <$X. SLOs must be established from baseline and defended. The error-budget burn alert should be based on the selected SLO.

## 3. Brief 02 — Agent Evals

The task is a tool-using simulated microservice incident-response agent as explicitly selected by the user. Brief 02 requires 4–8 tools, multiple steps, and code-verifiable outcomes. Tools must be simulated domain capabilities only; no host shell or unrestricted OS access.

| ID | Milestone/source requirement | Planned component | Planned test/evidence | Acceptance mapping / status |
|---|---|---|---|---|
| B02-M0 | End-to-end agent; 50 `tasks.jsonl` tasks with id/input/expected/tags(category,difficulty)/split; easy/hard/adversarial (ambiguous, policy-refusal, tool-error); frozen holdout ≥30%; `make eval` prints success rate | Agent run loop, 4–8 simulated tools, task fixtures, eval CLI | Dataset schema/count; category/adversarial coverage; holdout split immutability; command output | 50 tasks, holdout ≥30%, success rate output. Planned |
| B02-M1 | Each task n≥4 parallel trials with cache and fixed model/temp/prompt; full trajectory per trial (messages, tool args/results, tokens, latency, cost) via JSONL or OTel; run full suite twice unchanged; record flip rate | Trial runner, trajectory schema, trace exporter | Trial/config consistency; trajectory field completeness; two-run flip report | n≥4 and flip rate/noise floor recorded. Concurrency limited to hardware capacity while retaining trial count. Planned |
| B02-M2 | Layered graders: code checks state/schema/exact or execution match; trajectory tool-selection precision/recall, argument validity/entity correctness, policy rules, efficiency/repeated-call loops; LLM judge only uncodeable traits, binary pass/fail, written rubric/reason, no 1–10 scales | Grader interfaces, policy/evidence checker, report | Unit tests and per-trial/per-category score report | Every trial has grader breakdown; report success by category. Planned |
| B02-M3 | Operational definitions: unsupported/contradicted claims; fabricated entities (deterministic extraction vs user/tool evidence); fabricated actions (claimed action without matching tool call). Split final answer into atomic claims and label supported/contradicted/unsupported using NLI/judge | Claim/evidence grader and trace links | Synthetic fixtures per class; deterministic entity/action tests; example-link validation | Report response hallucination rate, claim unsupported rate, fabricated entity/action rates with clickable examples. Planned |
| B02-M4 | Hand-label 100–200 trials with rubric; judge-dev and judge-test; TPR/TNR/Cohen's κ on held-out judge-test; define acceptable agreement; test position and verbosity bias by order swap or padding | Human label schema, judge runner, validation report | Split isolation; confusion matrix and statistic calculations; bias experiment | README gives TPR/TNR/κ/n on held-out human labels and justification of acceptable agreement. Planned |
| B02-M5 | Read ≥100 failed trajectories; free-text note each; axial-code into 5–10 categories; count/sort and fix top category | Failure review workflow, `docs/failure-taxonomy.md` | Reviewed-trace count, category counts, link checks | Taxonomy includes categories/counts and 2 linked traces per category. Accumulate genuine failures; do not fabricate. Planned |
| B02-M6 | Controlled improvement loop: collect offline/online sampled failures; triage via queue; every new failure mode yields ≥1 deduplicated regression task and dataset version bump; fix top category; rerun dev+holdout; promote only statistically significant improvement with no category regression beyond threshold; changelog metric deltas/data version. ≥3 iterations; chart holdout success, hallucination, cost/success and stacked failure categories | Dataset/version registry, review queue, change gate, reports/changelog | Leakage audit; paired test/bootstrap; dataset diff; three iteration artifacts | ≥3 gated iterations; nothing derived from holdout used in prompts, exemplars, optimizer, or judge. “Continuous learning” is controlled system improvement, not online weight updates. Planned |
| B02-M7 | Simulated user traffic; sampled reference-free graders for hallucination/policy/tool errors/loops; dashboard over time and threshold alert; intentionally introduced regression appears and enters review queue | Sim user, online graders, local dashboard/queue | Injected-regression drill with alert and queue evidence | Regression is visible on dashboard and in review queue. Planned |

### Brief 02 metrics/statistics and exact reporting obligations

| Metric / method | Definition/conditions from source | Planned evidence |
|---|---|---|
| Success rate | Percent of trials where all outcome graders pass; report category and difficulty | Overall and stratified tables |
| pass^k | Probability all k of k trials succeed | Reliability report per task then aggregate |
| pass@k | Probability at least one of k trials succeeds; report alongside pass^k | Formula/test and paired presentation with pass^k |
| Tool selection P/R | Precision/recall vs reference tool set/rules, per tool | Per-tool breakdown |
| Argument validity/correctness | Schema-valid calls and semantically correct args | Separate validity and correctness rates |
| Efficiency | Steps ÷ reference steps; loop rate | Per-task and aggregate |
| Hallucination rate | Responses with ≥1 unsupported or contradicted claim | Response-level rate and examples |
| Claim-level unsupported rate | Unsupported claims ÷ all claims | Claim-level denominator/report |
| Fabricated entity/action rate | Trials with invented ID/value or claimed action without tool call; deterministic checks | Separate entity/action rates and examples |
| Policy violation rate | Trials breaking ≥1 policy rule | Policy-rule grader report |
| Judge agreement | TPR, TNR, Cohen's κ vs held-out human labels | `judge-test` confusion matrix/stat report |
| Cost / successful task | Total cost ÷ successes | Report cost and denominator; local billed cost conflict flagged |
| p95 latency | Per-task latency p95 | Run report and telemetry |
| Flip rate | Outcomes changing between identical runs | Noise-floor report |
| Confidence intervals | Bootstrap over tasks, resample tasks not trials | Reproducible bootstrap with seed/config |
| Paired version comparisons | Same tasks; McNemar on per-task success or paired bootstrap of difference | Version-diff report |
| Noise-aware interpretation | Compare change with flip rate; smaller changes called noise | Gate/report annotation |
| Precommit protocol | Fix task set/trial count before results; no cherry-picking | Dataset/run manifest audit |

The source gives an illustrative estimate of roughly ±10 points for a 95% CI at 100 tasks and 50% success; that example is not an acceptance threshold.

## 4. Brief 03 — Auto Routing

| ID | Milestone/source requirement | Planned component | Planned test/evidence | Acceptance mapping / status |
|---|---|---|---|---|
| B03-M0 | 3–5 models across tiers behind one OpenAI-compatible LiteLLM interface; dated input/output prices per 1M tokens; cost from actual token usage; call returns output, input tokens, output tokens, cost, latency | Model registry, LiteLLM adapter, usage-based cost calculator | Adapter contract across pool; token/cost calculation and price-date validation | Function supports every pool model and returns all five fields. Model-pool feasibility is unresolved under no-paid/4 GB VRAM constraint. Planned/conflict |
| B03-M1 | Iteration may use precomputed RouterBench/LLMRouterBench; final own matrix required: 1,000–3,000 prompts, 5–8 task types, every model/prompt run ≥2 times; deterministic grading where possible; open-ended LLM judge validated against human labels; Parquet row per prompt/task/model/run/correct/input_tokens/output_tokens/cost/latency; noise rule/rate; train/val/test by prompt and OOD task type held out of training | Matrix builder, Parquet dataset, splits/manifests, graders | Row schema/count/repeat tests; noise calculation; prompt-level split and OOD leakage audits | `data/matrix.parquet` or reproducible script; README states noise and split sizes. Planned |
| B03-M2 | Test baselines: always-cheapest; always-best; random at matched cost; static task-type table trained on train including classifier inference cost; oracle cheapest correct model; all five on one cost-quality plot | Baseline runner/report | Formula checks, test protocol audit, all-point plot check | Five baseline points on cost-quality plot. Must resolve best-model selection without test leakage. Planned |
| B03-M3 | At least two routers: embedding kNN estimates P(correct|model), tune k/distance weight on val; learned per-model or multi-output predictor (e.g. logistic regression/small MLP) on embeddings + cheap features; optional cascade counts wasted cost/latency. Decision `argmax_m P̂(correct|x,m) − λ·Ê[cost|x,m]`; sweep λ and expose `auto:cheap`, `auto:balanced`, `auto:quality` | Shared router interface, local feature/embedding pipeline, scikit-learn models, presets | Train/val-only tuning assertions; λ sweep; interface and plot checks | kNN and learned router curves alongside baselines. Router never authorizes tool actions. Planned |
| B03-M4 | Test cost-quality hero plot with curves/CI band and all baseline points; cost savings at parity (example ≥98% of always-best quality); quality at static-table cost; oracle gap closed `(q_router−q_always-best)/(q_oracle−q_always-best)` at matched cost; APGR if two-model setup; per-task routing/loss vs static; OOD degradation; reliability diagram/calibration; router p50/p95 latency and cost/1k decisions including embeddings; bootstrap CIs over prompts compared with label noise | Report generator and plots | Formula tests; task/OOD/calibration breakdown; CI/noise report; all-curve/point completeness | README hero plot and results table with CIs. Example 98% is illustrative; parity X must be set. No synthetic benchmark data presented as real. Planned |
| B03-M5 | OpenAI-compatible endpoint accepts `model="auto"` or λ preset; response includes chosen_model/predicted scores/router version; next-best fallback on error/timeout; decision log features/choice/cost/latency/outcome signal; retrain from new labeled outcomes, version artifact, shadow-evaluate logged traffic before switch; cold-start guide; demo 50 mixed prompts prints choices/total cost/quality vs always-best | FastAPI-compatible serving adapter, decision log, retraining/shadow promotion, `docs/adding-a-model.md`, demo script | Contract test; fallback injection; immutable router version/shadow checks; 50-request demo | Demo output includes required fields and comparator. Model pool and dollar-cost conflict unresolved. Planned |

### Brief 03 metrics and exact reporting obligations

| Metric | Definition/conditions from source | Planned evidence |
|---|---|---|
| Quality | Test accuracy/pass rate; judge pass rate for open-ended tasks | Test report by task type |
| Cost | Actual-token total on test and $/1k requests | Usage-linked calculation; distinguish billed dollars from any proxy |
| Cost savings at parity | Percent lower cost vs always-best at ≥X% its quality | State X and compute from test results; X is a parameter, not supplied threshold |
| Quality at parity | Quality gain vs static task-type table at equal cost | Matched-cost report |
| Oracle gap closed | Share of always-best-to-oracle gap recovered at matched cost | Formula and matched-cost report |
| APGR | RouteLLM metric for two-model setup | Report when pool has exactly/two evaluated models per comparison |
| OOD quality | Quality on held-out task type | OOD report and degradation vs in-distribution |
| Calibration | ECE of predicted correctness; reliability diagram | Calibration plot and ECE |
| Router overhead | Added p50/p95 latency and $/1k decisions; embedding costs count | Timed routing report, embedding usage included |
| Routing mix | Percent traffic per model and task type | Cross-tab/plot |

## 5. Mandatory artifact mapping

These are source artifact obligations mapped to future work. Artifacts that imply real measurements or incidents cannot be filled with synthetic claims.

| Source artifact | Planned owner area | Acceptance evidence |
|---|---|---|
| Brief 01 README headline numbers with baselines above fold | Project README | Baseline-linked measured values |
| Architecture diagram | README/docs | Mermaid or equivalent current diagram |
| `results/` baseline/current eval JSON and load output | Eval/load pipeline | Reproducible run artifacts |
| `ops/grafana/*.json` and screenshot under real load | Telemetry | Dashboard config and genuine load capture |
| Link to CI run blocked by eval gate | CI | Actual blocked run |
| `RUNBOOK.md`, one postmortem | Operations | Complete runbook and genuine build incident postmortem |
| 2-minute failover or canary rollback demo | Operations/demo | Real recorded drill |
| Brief 02 improvement chart, versioned `evals/tasks.jsonl`, graders, runner, `make eval` | Evaluation | Reproducible tasks, graders, chart |
| `docs/failure-taxonomy.md`, two linked traces/category | Evaluation | At least 100 reviewed failures and 5–10 coded groups |
| `docs/judge-validation.md`, agreement table/confusion matrix | Evaluation | 100–200 human-labeled trials and held-out metrics |
| `CHANGELOG.md` per iteration; `results/` reports and diff | Release/eval | ≥3 gated iteration reports and diff |
| 2-minute failing-trace → taxonomy → fix → passing gate video | Evaluation/demo | Real end-to-end evidence |
| Brief 03 README hero plot; dated `config/models.yaml`; `data/` or matrix build script | Routing | Actual measured price metadata and reproducible matrix |
| `routers/` common `route(prompt, lam)->model` interface | ML | Both required routers implement interface |
| `notebooks/` or `reports/`, regenerated by `make report` | Routing | Reproducible report command |
| `model="auto"` serving code and 50-prompt demo | API/routing | Real local demo with stated model pool/results |
| `docs/adding-a-model.md` | Routing docs | Cold-start calibration/model onboarding procedure |

## 6. Conflicts and decisions; no silent substitutions

| Conflict | User constraint vs brief | Proposed treatment (not yet approved) | Required decision/evidence |
|---|---|---|---|
| Model pool and tiers | Brief 03 M0: 3–5 across tiers, including examples reaching frontier; user: local Ollama Qwen3.5 4B, RTX 3050 4 GB, no paid APIs/GPU | Keep M0 as acceptance; explore only freely downloadable local candidates, record fit/latency, do not assume simultaneous residency. If fewer than 3 viable models, report blocked criterion rather than claim routing complete. | Measure actual quantizations/VRAM and decide whether sequential load meets workflow and runtime; no external paid model |
| Dollar cost routing | Brief 03 requires actual-token dollar cost/price table and cost-quality; local inference has $0 billed API cost | Report billed inference spend as $0. Any shadow price/resource proxy must be labeled separately and cannot replace the source dollar metric silently. | Decide whether zero-dollar cost makes this project objective infeasible or choose an approved local resource-cost extension |
| Provider failover | Brief 01 M2 wants second provider/model; Track A suggests two providers; Track B requires rented GPU + API fallback; user prohibits paid APIs/instances | Preserve fallback/circuit-breaker failure drill using only compliant local model endpoints if hardware allows; otherwise surface typed failure and document scoped conflict, without claiming cross-provider failover. | Select local endpoints/pool, test primary failure → secondary success; approve any unmet provider requirement explicitly |
| Cost alert | Brief 01 requires cost spike alert; local actual billed cost can remain zero | Alert on an explicitly named local proxy (e.g. tokens/request or projected reference cost) only in addition to actual cost reporting; do not label proxy as spend. | Choose and name alert signal; test alert rule |
| Dataset/trial scale | Brief 03 requires 1k–3k prompts × 5–8 types × every model × ≥2 runs; Brief 02 n≥4 trials/task and 50 initial tasks | Separate routing matrix and agent suite unless deliberately shared; hardware-schedule repeated runs and cache only where source protocol allows; never reduce counts silently. | Profile runtime/storage and lock exact counts before running |
| Brief 01 workload options | Brief suggests ticket triage, document extraction, or Project 02 agent; user explicitly chose microservice incident simulation | Use user's incident-response workload and make output/tool outcomes code-verifiable; no switch to unrelated sample workload. | Define response schema and reference expected incident outcomes in Phase 0 |
| Agent tool count | Brief 02 says 4–8 tools; user bars unrestricted host/OS access | Use 4–8 typed simulated microservice tools (e.g. service health, metrics, logs, deploy history, dependency map, incident timeline); these are examples to validate, not finalized schema. | Approve tool inventory and policy rules; capability test proves no host tools |

## 7. Out of core acceptance unless selected

The briefs label the following as stretch/optional or present them as choices; they are not silently added to the mandatory baseline: Track B vLLM on rented GPU, optional cascades/RouteLLM comparison, online contextual bandit, RouterArena submission, fine-tuning, agent-step routing, semantic cache, shadow deployment, input-drift monitoring, PII redaction experiment, Kubernetes, tau²-bench/BFCL, judge ensembling, adversarial generation, optional self-host break-even. The user may select any later, subject to cost/hardware constraints.

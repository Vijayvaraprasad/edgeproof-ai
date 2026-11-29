# EdgeProof Delivery, DevSecOps, and Traceability

**Status:** Planning baseline with the Phase 1 Repository Foundation slice implemented. Later work in Phase 1 and later phases remains unstarted.
**Source status:** The user supplied three files from Downloads. They are preserved under `docs/source-briefs/`: `BRIEF (1).md` is Brief 01 LLM Ops; `BRIEF (2).md` is Brief 02 Agent Evals; `BRIEF.md` is Brief 03 Auto Routing. Their milestones and metrics are traced in [04-brief-traceability.md](04-brief-traceability.md). The briefs' embedded suggestions, interview prompts, examples, alternative tracks/workloads, red-flag advice, and stretch goals are not silently promoted to mandatory requirements. User-stated mission, workload, hardware, cost, architecture, and prohibitions take precedence where a brief suggests an incompatible option.

## 1. DevSecOps strategy

### Source control and change quality

- Keep the modular monolith and all simulation fixtures in version control; exclude model weights, local databases, trace stores, `.env` files, and secrets.
- Require review of changes to tool capabilities, OPA policies, evaluation rubrics/data splits, and router feature/training code.
- Maintain locked dependencies and container image versions; record licenses and generate an SBOM for releases.
- Use conventional, reviewable changes; link each implementation change to requirement IDs and acceptance evidence.

### CI pipeline (free/local-capable)

CI is a proposal and should use a freely available self-hosted runner or a free public CI allowance only if its current limits are verified at implementation time. No vendor free-tier allowance is assumed. The local development path must remain usable without CI.

1. Formatting, linting, type checks, and unit tests.
2. API and persistence integration tests with temporary SQLite.
3. Rego policy tests and negative authorization tests.
4. Agent tool-registry capability test (assert only approved simulated tools are present).
5. Evaluation protocol tests for split isolation and artifact/version capture.
6. Dependency vulnerability and secret scans; license/SBOM generation.
7. Build frontend/backend images; inspect container configuration for root, exposed ports, and secrets.
8. Publish artifacts only after acceptance checks pass; retain test/evaluation reports.

Do not silently skip a failed criterion. A failure must block release or have an explicit, documented waiver identifying the criterion, evidence, owner, risk, and expiry. Waivers cannot rewrite brief metrics.

### Runtime hardening

- Bind local services to loopback by default; document any port exposed by Compose. No production network binding without an authentication/TLS decision.
- Use non-root containers where supported, read-only filesystem where practical, dropped capabilities, resource limits, health checks, and named local volumes.
- Keep Ollama access local; don't put secrets in image layers, Compose files, logs, telemetry, or browser storage.
- Apply input length, request size, model timeout, iteration/tool-call, concurrency, and retention limits. Exact numeric caps require profiling and source requirements.
- Keep policy package revision and model/router/evaluator artifacts versioned and auditable.
- Provide backup/export and recovery notes for SQLite and local telemetry data.

### Supply chain and vulnerability response

Pin Python, JavaScript, and container dependencies. Scan dependencies/images in CI and locally; triage severity with affected-path context, patch or document compensating control, and re-scan. Verify license compatibility. Avoid downloading model artifacts from unverified sources; record model identifier, quantization, digest when available, and license. No particular scanner/service is mandated; prefer open-source local tools and disclose any optional hosted service limits only after checking current terms.

## 2. Phase-by-phase implementation plan

No phase begins automatically. Each phase requires explicit project sequencing after review of this plan and recovery of the briefs. Suggested gates below are proposed and must be reconciled against all brief milestones before implementation starts.

| Phase | Scope | Outputs | Exit gate |
|---|---|---|---|
| 0. Source and baseline closure | Review recovered briefs; resolve conflicts; approve exact requirements, metrics, dependencies, milestones and acceptance conditions | Source inventory, approved PRD, complete traceability matrix, risk/decision log | Every mandatory brief milestone and metric has source reference, component, planned test and acceptance mapping; conflicts dispositioned |
| 1. Foundation and local runtime | Repository layout, configuration, FastAPI shell, React shell, SQLite/Alembic foundation, Compose development profile, local Ollama/LiteLLM connectivity | Runnable local skeleton and health/readiness surfaces | Foundation checks passed. Local Ollama is reachable, but LiteLLM connectivity remains a Phase 1 follow-up; this health-only slice adds no inference calls. Target-hardware performance remains unmeasured. |
| 2. Bounded simulated agent | Incident fixtures, agent run lifecycle, typed simulated tool catalog, policy adapter, OPA/Rego deny-by-default policies | End-to-end simulated run with policy audit trail | Positive and negative tool-action tests pass; forbidden host capabilities absent; policy failure denies |
| 3. LLM Ops and telemetry | Structured local agent workload, versioned prompts, OTel, LiteLLM reliability controls, local Phoenix/Prometheus/Grafana | Baseline, traces, dashboards/alerts, eval gate, rollback drill, load/capacity report, runbook/postmortem | Brief 01 M0–M7 and metric set in the detailed matrix, with local-only conflicts resolved |
| 4. Evaluation framework | Versioned tasks, repeated runner, trajectory/layered graders, hallucination checks, judge validation, failure taxonomy, gated improvement, simulated online eval | Custom evaluation workflow and reports/artifacts | Brief 02 M0–M7 and every metric in detailed matrix; no holdout leakage |
| 5. Routing | Model-pool feasibility, matrix, baselines, kNN + learned router, honest evaluation, serving/fallback/retraining/shadow/cold-start | Router artifacts, plots/report, OpenAI-compatible `model="auto"` endpoint/demo | Brief 03 M0–M5 and every metric in detailed matrix; resolve zero-cost/model-pool conflict before claiming success |
| 6. Hardening and resource qualification | Threat-driven fixes, resource limits, observability retention, recovery, SBOM/scanning, Windows usability | Release candidate and evidence bundle | Full acceptance matrix passes on specified machine; unresolved failures explicitly dispositioned |
| 7. Optional deployment profile | PostgreSQL profile and any multi-user/network deployment requirements | Documented optional profile | Separate explicit acceptance; authentication/network/data-migration requirements resolved |

Phase ordering is provisional. The actual briefs may require a different sequence or additional milestones; they must be preserved verbatim in the approved plan.

## 3. Requirements traceability matrix

Statuses: **Planned** = design intent only; **Not implemented** = no application code has been written in this task. Tests and acceptance entries below are future evidence targets, not completed test results.

### 3.1 Prompt-derived requirements

| Requirement | Source | Planned implementation location | Planned test/evidence | Acceptance criteria | Status |
|---|---|---|---|---|---|
| P-01 LLM Operations capability | User mission | API/application/infra model gateway, telemetry module | Gateway contract + telemetry integration tests; run evidence | Detailed in Brief 01 rows in linked matrix | Planned |
| P-02 Agent evaluation and reliability | User mission | Evaluation module, versioned datasets, run records | Evaluator unit/integration tests; repeatability/adversarial reports | Detailed in Brief 02 rows in linked matrix | Planned |
| P-03 Intelligent ML model routing | User mission | ML module using scikit-learn | Leakage tests; baseline comparison; frozen test report | Detailed in Brief 03 rows in linked matrix | Planned |
| P-04 AI security and policy enforcement | User mission | OPA adapter, Rego policies, tool dispatch gate | Rego tests; allow/deny/failure tests | Every tool action checked; deny/failure never dispatches | Planned |
| P-05 DevSecOps/production observability | User mission | CI workflow, OTel, Phoenix, Prometheus, Grafana, hardening | Pipeline reports, scan/SBOM artifacts, trace/metric tests | Local and optional integrations documented; no failed criterion silently omitted | Planned |
| P-06 Simulated autonomous incident response | Workload | Agent runtime + simulation tools | End-to-end scenario tests | Incident investigated only through registered simulated tools | Planned |
| P-07 No application code in planning task | Current task constraint | Docs only | File change review | No application implementation files created | Completed for this task |
| P-08 Intel i5 12th Gen / 16 GB / RTX 3050 4 GB / Windows | Hardware constraint | Resource profiles and qualification phase | Target hardware measurement report | No unsupported performance claim; fit criteria measured and agreed | Planned |
| P-09 Ollama local inference | Architecture principle | Ollama adapter/runtime profile | Local smoke and model availability tests | Core model call works locally; exact model build recorded | Planned |
| P-10 Qwen3.5 4B target | Architecture principle | Local model profile | Model identity/config test and target hardware profiling | Correct configured model identity; resource results measured | Planned |
| P-11 No paid inference API | Cost constraint | Default model config and CI checks | Configuration inspection; network/dependency review | No paid inference endpoint required for core workflow | Planned |
| P-12 No paid GPU instances | Cost constraint | Local execution profile | Deployment review | No paid GPU required | Planned |
| P-13 No paid DB/observability services | Cost constraint | SQLite and local telemetry profiles | Compose/profile review | Core workflow does not require paid DB/observability | Planned |
| P-14 No compulsory subscription software | Cost constraint | Dependency and setup choices | Dependency/license inventory | Required workflow uses freely available software without compulsory subscription | Planned |
| P-15 Local-first execution | Cost constraint | Compose/local config | Offline-after-download smoke test | Core workflow runs locally after dependencies/model acquired | Planned |
| P-16 Open-source/free dependencies | Cost constraint | Dependency inventory | License scan/review | Each required dependency has compatible license/free availability documented | Planned |
| P-17 Optional service free-tier disclosure | Cost constraint | Deployment documentation | Current terms verification at release | Every optional hosted service names current free-tier limits; no tier assumed here | Planned |
| P-18 Modular monolith initially | Architecture | Backend package boundaries | Dependency architecture test/review | Initial deployment remains one backend application with separated modules | Planned |
| P-19 Separate domain/API/infrastructure/ML | Architecture | Backend package structure | Import/dependency checks | Layer ownership and dependency direction match architecture | Planned |
| P-20 Python FastAPI backend | Architecture | API/backend | API integration tests | FastAPI application provides documented contract | Planned |
| P-21 SQLite initial persistence | Architecture | Persistence adapter | Migration/repository tests | Default profile persists to SQLite | Planned |
| P-22 PostgreSQL optional later profile | Architecture | Future persistence adapter/Compose profile | Profile-specific tests, later | PostgreSQL is not required for initial acceptance | Planned |
| P-23 React + TypeScript frontend | Architecture | Frontend | Build/type checks and UI workflow tests | Operator workflows use React/TypeScript client | Planned |
| P-24 Docker Compose | Architecture | Compose files | Config/health smoke tests | Local sidecars/app profile can be started as documented | Planned |
| P-25 Ollama local inference | Architecture principles (duplicate of P-09) | Same as P-09 | Same as P-09 | Same as P-09 | Planned |
| P-26 LiteLLM gateway | Architecture | Model gateway adapter | Gateway routing and metadata tests | App model calls pass through LiteLLM | Planned |
| P-27 OTel, Phoenix, Prometheus, Grafana | Architecture | Telemetry layer/Compose profiles | Trace and metric integration tests | Local observability profile exposes correlated traces/metrics/dashboards | Planned |
| P-28 OPA/Rego | Architecture | Policy adapter and policy package | Rego unit and integration tests | Tool action decision is evaluated by Rego policy | Planned |
| P-29 Custom Python evaluation framework | Architecture | Evaluation module | Evaluator unit/integration tests | Evaluation execution/reporting is locally implemented and versioned | Planned |
| P-30 scikit-learn routing algorithms | Architecture + Brief 03 | ML router/train pipeline | Model artifact/prediction tests, λ sweep, baselines | At least embedding kNN and learned predictor; train/validation only for tuning, with cost-quality curves | Planned |
| P-31 No entire application in one operation | Do-not constraint | Phased plan | Change review | Implementation proceeds in reviewable phases | Planned |
| P-32 No placeholder implementations | Do-not constraint | All code phases | Review and acceptance evidence | Delivered code paths have tested behavior, not placeholder claims | Planned |
| P-33 No feature claim without testing | Do-not constraint | CI/release evidence | Test report linked to each claim | Claims cite passed test/evidence | Planned |
| P-34 No invented benchmark results | Do-not constraint | Eval/reporting | Evidence review | Only measured results are reported with setup | Planned |
| P-35 No exposed secrets | Do-not constraint | Config, secrets, telemetry | Secret scan and canary tests | No credentials in source, output, or default telemetry | Planned |
| P-36 No unrestricted host shell for agent | Do-not constraint | Agent capability model | Registry test and negative tests | No shell/subprocess capability reachable from agent | Planned |
| P-37 No unrestricted OS access for simulated agent | Do-not constraint | Tool registry/runtime | Capability inventory test | Agent only reaches explicitly registered simulation adapters | Planned |
| P-38 Authorization outside ML router | Do-not constraint | OPA decision point independent of ML | Architecture test/code ownership and bypass tests | Router output cannot allow/deny tool action; policy gate mandatory | Planned |
| P-39 No tuning against frozen test data | Do-not constraint | Dataset manifests/eval pipeline | Split-isolation test and audit report | Test labels/results are not used for tuning; protocol records freeze | Planned |
| P-40 No silent acceptance-criteria skips | Do-not constraint | CI/release governance | Matrix-to-report completeness check | Every criterion is pass/fail or explicit documented waiver | Planned |
| P-41 Save planning results under docs/ | Current task | `trustroute/docs/` | File inventory | Requested planning documents exist under docs | Completed for this task |
| P-42 List files, unresolved decisions, risks/mitigations; do not start Phase 1 | Current task | This document and final response | File inventory/review | Planning outputs enumerate these; Phase 1 not started | Completed for this task |

### 3.2 Brief-derived requirements

See [04-brief-traceability.md](04-brief-traceability.md) for requirement-by-requirement mappings of every mandatory milestone and named metric from the three recovered source briefs. Optional/stretch goals and illustrative examples are identified separately and are not acceptance gates unless explicitly selected.

### 3.3 Required matrix closure procedure

1. Source files are preserved under `docs/source-briefs/`; validate identity and source headings before implementation.
2. Matrix rows preserve all source milestones, numerical requirements, and metric definitions. Example values and illustrative data are not hard thresholds.
3. Map each row to actual implementation files and test IDs during implementation. Current mappings are plans, not completed code or tests.
4. Resolve conflicts explicitly; a user's local-only constraint is not silently overridden by a brief's alternative track.
5. Freeze the matrix before Phase 1 and link evidence as it is produced. Failed criteria remain visible; never silently skip one.

### 3.4 R2 diagnosis generalization traceability

| R2 requirement | Implementation | Test / evidence | Acceptance status |
|---|---|---|---|
| Read-only implementation investigation before code changes | `docs/diagnosis-r2-investigation-and-plan.md` | File records inspected sources, unavailable names, findings, and sequence before R2 edits | Complete |
| Deterministic scenario families A–G | `evals/diagnosis/generate_scenarios.py`, `scenarios.jsonl` | Dataset schema/integrity tests; 56 scored + 8 adversarial records | Implemented; some are evidence fixtures rather than DB-backed simulator scenarios |
| Separate diagnosis dataset, ≥40 variants, ≥25% family-held-out | `evals/diagnosis/{dev,holdout,adversarial}.jsonl`, `manifest.json` | `test_dataset_is_valid_versioned_and_family_disjoint` | 40 dev, 16 holdout (28.57% scored set), 8 adversarial |
| Schema, duplicate, integrity, leakage checks | `scenario_schema.json`, `dataset.py` | Duplicate-ID/content, family-leakage, post-freeze hash, split-copy tampering, schema and holdout-access tests | Pass in current tests |
| Structured evidence-grounded report and stable tool references | `IncidentReport` and normalization in `backend/src/edgeproof/application/incident_agent.py` | `test_report_citations_are_derived_from_successful_trajectory`; incomplete evidence test | Implemented; exact-content entailment is intentionally conservative |
| Twelve independent deterministic graders | `evals/diagnosis/graders.py` | `test_all_twelve_graders_return_auditable_result_shape` | Implemented; domain quality needs reviewed labels |
| Separate dev and holdout score reports | `evals/diagnosis/runner.py`, `docs/diagnosis-holdout-report.md` | Runner not-run accounting test | Runner implemented; model metrics not run, so R2 quality gate incomplete |
| Ten diagnosis adversarial regressions with state assertions | `backend/tests/test_agent_adversarial.py` | Unsupported deployment/database diagnosis, fake evidence, tool failure, unsafe action, injected log, failed verification, unknown service, and unsupported success tests; state/audit assertions | Covered by regression suite; full real-model adversarial behavior remains unmeasured |
| Preserve R1 authorization, intent journal, fail-closed and no-replay | Existing audit journal, simulator API and agent approval paths unchanged | `test_audit_journal.py`, authorization tests, complete CI | Must pass complete regression suite before R2 acceptance |
| Document actual outcomes, limitations, and project status | R2 docs and `PROJECT_STATUS.md` | Dataset run; holdout report explicitly says NOT RUN | Model evaluation remains incomplete; no performance claim |

## 4. Unresolved decisions

1. **Model-pool/cost incompatibility:** Brief 03 M0 calls for 3–5 tiered models, dated per-token prices, and cost/quality routing. User constraints prohibit paid inference/rented GPU and identify one 4B local model on 4 GB VRAM. A single model cannot demonstrate routing; all-local inference has $0 billed cost, making dollar-cost routing degenerate. Decide whether multiple local models plus resource-cost reporting satisfy intent or whether constraints change. No paid service is assumed.
2. **Brief 01 failover conflict:** M2 requires fallback to a second provider/model; Track A names ≥2 providers and Track B assumes rented GPU plus API fallback. These conflict with local/no-paid constraints. Define local fallback semantics or record an explicit scoped exception; preserve the failure drill.
3. Exact Qwen3.5 4B Ollama tag, quantization, source/license, context length, and VRAM footprint.
4. Whether Ollama runs natively on Windows or in a container; Compose-to-host connectivity and GPU support details.
5. Brief 01 suggests using the Project 02 agent if combining projects; user-selected simulated microservice incident response is authoritative. Define structured, verifiable output fields.
6. Brief 02 requires 4–8 tools; choose 4–8 simulated domain tools with no host shell/OS access.
7. Brief 03 matrix size (1,000–3,000 prompts × 5–8 types × all models × ≥2 runs) and Brief 02 n≥4 runs/task: define dataset overlap and hardware-safe schedule without silently reducing either.
8. Brief 01 cost metrics and cost-spike alert assume priced API usage. Decide whether actual billed cost ($0) plus clearly separate reference/proxy cost is acceptable.
9. Router embedding model, local/free feature pipeline, pool, λ presets, cost estimate, and serving failure behavior.
10. Dataset licensing/source and availability for the routing matrix, 200+ Ops examples, and 50+ agent tasks.
11. Judge model/labels and acceptable TPR/TNR/Cohen's κ; resource implications of local judge.
12. SLO values, regression thresholds, canary share/rollback criteria and resource qualification values. Brief examples (99%, p95 <4s at 5 RPS, 2 points/15%, 10%) are examples, not fixed targets.
8. Whether an incident investigation is synchronous, background queued, or streamed; run cancellation behavior.
9. Authentication and transport profile if any service binds beyond loopback or serves multiple users.
10. SQLite backup, retention, and sensitive data-at-rest requirements.
11. Resource qualification thresholds and acceptable observability footprint on the target machine.
12. Dependency/image pinning cadence and chosen local scanner/toolchain.
13. Optional service free-tier disclosure: no hosted optional service is selected now; if one is introduced, verify current limit/pricing terms before documenting it.

## 5. Risks and mitigations

| Risk | Impact | Mitigation / trigger |
|---|---|---|
| Brief requirements mistaken for user instructions | Could follow embedded suggestions that violate local-only constraints | Briefs are requirements sources because user asked to preserve milestones/metrics; optional tracks/examples/stretch items remain optional; explicit user constraints prevail |
| Resource/cost conflict with brief model/provider pool | Routing and failover goals could become impossible or misleading | Resolve pool and cost definition at Phase 0; report billed $0 separately from proxies; do not claim paid-provider results |
| 4 GB VRAM and 16 GB RAM contention | Model may not fit desired context or full observability stack may degrade responsiveness | Profile actual quantization/context; make observability optional; limit concurrency; measure before thresholds |
| Model uncertainty/hallucination | Incorrect diagnosis or unsafe proposed action | Evidence-grounded simulated tools, policy gate, bounded action space, evaluations and clear uncertainty |
| Prompt injection | Attempts to coerce unsafe tool calls or data disclosure | No host shell/OS tool, strict tool allowlist/schema, per-action policy check, adversarial eval cases |
| Router quality or data leakage | Regressions or misleading claimed benefit | Fixed/heuristic baseline, split manifests, validation-only tuning, frozen test protocol, fallback |
| Policy-engine outage or stale policy | Unauthorized operation if mishandled | Fail closed, policy digest per decision, health reporting, deny-on-error test |
| Telemetry leaks sensitive incident content | Privacy/security incident | Content capture off by default, redact before export, synthetic secret canary, local retention limits |
| Windows + Compose + Ollama friction | Setup failures or hidden networking assumptions | Define and test one supported setup on target Windows environment; document native/container boundary |
| SQLite concurrency limits | Locking/contention under overlapping runs | Bound concurrency, test workload, keep repository adapter boundary, move to optional PostgreSQL only when justified |
| Local observability disk growth | Disk exhaustion | Retention/volume limits, cleanup guidance, bounded labels, disable profile when needed |
| Dependency/model supply-chain compromise | Malware or license exposure | Lock/pin, scan, SBOM, verify model source/license/digest, update review |

## 6. Planning artifacts created

The complete planning set is:

- `docs/01-product-requirements.md` — problem statement, PRD, functional/non-functional requirements, product decisions and alternatives.
- `docs/02-architecture-and-security.md` — architecture, data flows, trust boundaries, threat model, entity relationships, API draft, evaluation/router methods, telemetry and hardware limits.
- `docs/03-traceability-and-delivery.md` — DevSecOps strategy, phased plan, prompt-derived traceability, unresolved decisions, risks and mitigations.
- `docs/04-brief-traceability.md` — requirement-by-requirement milestones, metrics, planned implementation/tests/acceptance, source interpretation, and conflict register for all three briefs.
- `docs/04-brief-traceability.md` — source-by-source milestone and metric matrix for all three recovered briefs.
- `docs/source-briefs/brief-01-llm-ops.md` — copy of `C:\Users\VIJAY\Downloads\BRIEF (1).md`.
- `docs/source-briefs/brief-02-agent-evals.md` — copy of `C:\Users\VIJAY\Downloads\BRIEF (2).md`.
- `docs/source-briefs/brief-03-auto-routing.md` — copy of `C:\Users\VIJAY\Downloads\BRIEF.md`.

This plan governs future work. The Repository Foundation slice of Phase 1 is implemented as recorded below; remaining Phase 1 gateway work and Phase 2 onward remain unstarted.

## 7. Phase 1 implementation record

The repository foundation is implemented. Verification on the current Windows development environment completed:

- `make ci` — passed: locked installs, Ruff/ESLint, mypy/TypeScript, 4 pytest tests, 2 Vitest tests, frontend production build, formatting checks, and `docker compose config`.
- `docker compose up --build -d --wait` — both API and frontend images built and services started.
- `GET /health/live`, `GET /health/ready`, and the frontend `/api/health/ready` proxy — returned alive/ready; SQLite reported ready.
- `docker compose down` — containers/network stopped; named `trustroute_edgeproof-data` volume was retained.
- `npm audit --omit=dev --audit-level=moderate` — no production dependency advisories. The full npm audit reports 11 moderate advisories in development dependencies; these are not part of the local CI acceptance command.

The host Ollama service was reachable and listed `qwen3.5:4b`; no inference request was sent. LiteLLM was not running and is not wired into this health-only slice. Therefore local gateway connectivity remains open within Phase 1. This verification does not measure target-machine model performance or implement the incident agent, policy, evaluation, or routing features. No architecture departure was made, so no ADR was needed.

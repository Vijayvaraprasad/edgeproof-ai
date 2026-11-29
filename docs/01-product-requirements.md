# EdgeProof Product Requirements

**Status:** Planning baseline; not implementation authorization
**Source status:** The user subsequently supplied Brief 01 (`BRIEF (1).md`), Brief 02 (`BRIEF (2).md`), and Brief 03 (`BRIEF.md`). Source copies and detailed traceability are in [docs/source-briefs/](source-briefs/) and [04-brief-traceability.md](04-brief-traceability.md). The initial workspace scan did not find them; the planning baseline has now been updated from the actual contents.

## 1. Problem statement

Teams building tool-using AI agents need to operate local models safely and reliably: select an appropriate model for a task, observe model and agent behavior, measure quality and regressions, and enforce security policy at tool boundaries. Existing products often depend on paid hosted inference, managed data services, or broad agent permissions. EdgeProof is intended to provide a local-first control plane for those operational needs on a constrained Windows workstation.

The application workload is a simulated autonomous incident-response agent. It investigates microservice incidents through a deliberately bounded set of simulated tools. It must not receive unrestricted host shell or operating-system access. EdgeProof combines LLM operations, agent evaluation, ML-assisted model routing, policy enforcement, and local observability while keeping authorization independent from routing.

The initial product is a modular monolith with a Python FastAPI backend, React/TypeScript UI, SQLite persistence, and a local Ollama inference endpoint running Qwen3.5 4B. LiteLLM provides a model gateway. OpenTelemetry, Phoenix, Prometheus, and Grafana provide instrumentation and inspection. OPA/Rego evaluates security policy. A custom Python evaluation framework and scikit-learn routing algorithms provide the evaluation and routing capabilities. PostgreSQL is a later optional deployment profile.

## 2. Product goals and boundaries

### Goals

- Run the complete core development workflow locally without a paid inference, GPU, database, or observability service.
- Provide an auditable incident-agent execution path with bounded tools, policy checks, traces, and persisted evaluation outcomes.
- Measure model/agent quality and operational behavior before changing a routing policy.
- Recommend/select models based on ML routing features while keeping policy authorization in a separate deterministic security layer.
- Make resource use and degraded behavior visible on the specified 4 GB VRAM / 16 GB RAM machine.

### Out of scope for the initial product

- Real production incident response or access to real infrastructure.
- Arbitrary shell, filesystem, network, cloud, or operating-system tools for the agent.
- Hosted paid inference or paid GPU execution.
- Mandatory cloud SaaS, subscription, or managed database/observability dependencies.
- Microservice decomposition of the control plane at the outset.
- Claims of quality, latency, throughput, or resource fit before measurement on the target hardware.

## 3. Users and primary workflow

**Primary operator:** a developer/evaluator running the control plane on Windows and inspecting simulated incident investigations.

**Primary workflow:** configure local model endpoints and model metadata; submit a simulated incident; let the agent request bounded tools; authorize each proposed tool action through policy; route eligible model calls; record traces and outcomes; evaluate runs against versioned datasets/rubrics; inspect regressions and operational metrics; update routing only from training/validation evidence.

## 4. Functional requirements (prompt-derived)

IDs below are provisional identifiers for prompt-derived traceability. Brief-derived milestones and metrics have separate source IDs in [04-brief-traceability.md](04-brief-traceability.md).

| ID | Requirement | Acceptance intent |
|---|---|---|
| FR-01 | Expose a FastAPI control-plane API in a modular monolith. | API contract and module ownership are defined; endpoints validate inputs and return stable errors. |
| FR-02 | Provide a React + TypeScript operator interface. | Operator can initiate/inspect the simulated workflow and review runs, evaluations, traces, and routing decisions. |
| FR-03 | Use Ollama for local inference with Qwen3.5 4B as the target model. | Local profile requires no paid inference API and clearly surfaces unavailable model/runtime states. |
| FR-04 | Put LiteLLM between application model callers and model providers. | Inference calls pass through a gateway abstraction and are correlated to a run/trace. |
| FR-05 | Support LLM operations: model/provider configuration, versioned prompts, request metadata, usage/latency/error capture, reliability controls, and operational inspection. | Brief 01 metrics include accuracy, first-try schema-valid rate, availability, p50/p95/p99, optional TTFT, error classes, fallback, usage-priced cost, and eval-gate catches; milestone mappings are in doc 04. |
| FR-06 | Run an incident-response agent against simulated microservice incidents using bounded tools. | Agent can only invoke explicitly registered simulated tools through the tool boundary. |
| FR-07 | Provide agent evaluation with a custom Python framework, repeated trials, trajectory logging, layered graders, judge validation, hallucination checks, and gated failure learning. | Brief 02 requires 50 initial tasks, ≥30% frozen holdout, n≥4 trials/task, 100–200 human-labeled judge trials, ≥100 failed trajectories reviewed, 5–10 failure categories, and ≥3 gated improvement iterations; full metrics in doc 04. |
| FR-08 | Provide intelligent model routing using at least two router algorithms and honest baselines. | Brief 03 requires kNN and a learned router, train/val/test by prompt plus OOD task type, 1,000–3,000 prompts across 5–8 task types, ≥2 runs/model/prompt, five baselines, λ sweep/presets, and complete cost/quality/overhead analysis. Local model-pool feasibility is unresolved. |
| FR-09 | Keep authorization decisions outside the ML router. | A policy decision point independently allows/denies tool actions; router output cannot grant authorization. |
| FR-10 | Enforce AI security policies using OPA/Rego. | Tool actions are checked with policy before execution; decision and policy version are auditable. |
| FR-11 | Instrument application and inference with OpenTelemetry and provide local Phoenix, Prometheus, and Grafana integrations. | Core app remains usable when optional observability components are stopped; no telemetry secrets or sensitive prompt content by default. |
| FR-12 | Persist initial application records in SQLite. | Local profile persists operational records with migration/version strategy. |
| FR-13 | Offer PostgreSQL only as a later optional deployment profile. | Initial acceptance does not require PostgreSQL. |
| FR-14 | Package the local stack with Docker Compose. | Compose describes local app/dependencies and health/readiness behavior; native Windows/Ollama integration is documented. |
| FR-15 | Maintain requirements traceability through implementation, tests, and acceptance criteria. | Every source requirement is linked to code component, test, and measurable acceptance evidence. Brief-specific mapping is blocked pending briefs. |

## 5. Non-functional requirements (prompt-derived)

| ID | Requirement | Initial interpretation / acceptance direction |
|---|---|---|
| NFR-01 Local-first | Core development workflow runs on the developer workstation. | Network egress is unnecessary for ordinary inference/evaluation after dependencies and model are acquired. |
| NFR-02 Cost | No paid inference, GPU instances, database, or observability service; no compulsory subscription software. | Default configuration contains no paid endpoint. Optional services and free-tier limits must be disclosed. |
| NFR-03 Hardware | Target Intel i5 12th Gen, 16 GB RAM, RTX 3050 4 GB VRAM, Windows. | Resource profile and degraded modes measured on target; no invented performance targets. |
| NFR-04 Safety | No unrestricted host shell/OS access for the incident agent. | Tool catalog is allowlisted and simulated; negative tests prove forbidden capability is not exposed. |
| NFR-05 Security separation | ML routing cannot make authorization decisions. | Architecture and tests demonstrate policy check is mandatory and independent. |
| NFR-06 Evaluation integrity | Do not tune against frozen test data. | Dataset splits are immutable/versioned; router/model tuning only sees training and validation data. |
| NFR-07 Modularity | Modular monolith with domain, API, infrastructure, and ML separation. | Dependencies flow inward through explicit interfaces; no initial service mesh/distributed deployment. |
| NFR-08 Observability | Provide correlated traces, metrics, and logs with privacy-aware capture. | Run ID/trace ID correlation; sensitive-data controls and retention are documented. |
| NFR-09 Reliability | Fail visibly when model, policy engine, or optional observer is unavailable. | Health/readiness and typed errors distinguish required from optional dependencies. |
| NFR-10 Auditability | Preserve policy, routing, model, evaluation, and dataset version context. | A run can be reconstructed from persisted metadata without storing secrets. |
| NFR-11 Portability | Support Windows development and Compose-based local dependencies. | Explicit host/container connectivity and volume behavior documented. |
| NFR-12 Maintainability | Open-source or freely available dependencies. | Dependency inventory/license review and pinned versions in implementation phase. |

## 6. Product decisions and alternatives

| Decision | Selected approach | Alternatives considered | Rationale / consequence |
|---|---|---|---|
| Application shape | Modular monolith | Microservices; serverless | Keeps deployment and resource overhead low while retaining module boundaries. Separate services can be reconsidered with measured scaling or isolation needs. |
| Backend | Python + FastAPI | Node backend; Django | Fits Python ML/evaluation libraries and offers typed HTTP APIs. |
| Frontend | React + TypeScript | Server-rendered UI; Vue | Matches stated requirement and supports a distinct operator UI. |
| Initial database | SQLite | PostgreSQL from day one; document files | Zero-service local setup and low resource use. SQLite concurrency/migration behavior must be validated. |
| Later database | Optional PostgreSQL profile | Mandatory managed database | Supports later multi-user/concurrent deployment without imposing a paid service now. |
| Inference | Ollama local runtime + Qwen3.5 4B | Cloud model API; direct runtime coupling | Meets local/no-paid constraint; model quality and VRAM fit must be measured. |
| Gateway | LiteLLM | Provider SDK per model; custom gateway | Centralizes provider adaptation and telemetry hooks; adds a local dependency and must be kept resource-aware. |
| Policy | OPA/Rego outside router | Inline application conditionals; router-integrated authorization | Makes policy explicit/testable and preserves authorization independence; policy engine failure behavior must be defined. |
| Evaluation | Custom Python framework | Hosted evaluation platform; general-purpose test runner only | Keeps evaluation local and domain-specific; requires explicit reproducibility and dataset governance. |
| Routing | Embedding kNN + learned correctness predictor (e.g. scikit-learn logistic regression), with `argmax P̂(correct|x,m) − λ·Ê[cost|x,m]` and λ presets | Static task-type table; neural router/MLP; optional cascade | Brief 03 requires at least kNN and learned router; scikit-learn is explicitly required by user's architecture principles. Embedding model and 3–5-model pool must be reconciled with local hardware/cost constraints. |
| Telemetry | OpenTelemetry + Phoenix + Prometheus + Grafana | Hosted observability; logs only | Satisfies requested stack locally; memory/disk costs require profiling and optional profiles. |
| Packaging | Docker Compose for app-side services | Kubernetes; all-native installation | Appropriate for a single developer workstation. Ollama may remain a host service on Windows; container-to-host address must be configured. |

## 7. Acceptance gates

No measured quality, latency, or resource values are asserted because no benchmark has been run. All named brief metrics, sample sizes, milestone counts, and example-versus-hard-threshold distinctions are mapped in doc 04. Numeric SLOs and regression thresholds that the briefs explicitly leave for the project to choose must be set from measured baselines before acceptance is frozen. The implementation must not silently waive a failed criterion.

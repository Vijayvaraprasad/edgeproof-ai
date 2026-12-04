# ADR-007: Trusted Diagnosis Context and Scenario Fidelity

## Status

Accepted for R2.3 remediation.

## Context

The latest real run failed to construct a report because a model-authored incident ID
did not equal the active simulator incident ID. It also exposed three read requests for
valid services outside the active incident's single-service scope. The fixture adapter
currently reports evidence mismatches after inference, so an invalid fixture can consume
a model trial. The simulator's dependency graph is already seeded and read tools already
accept canonical service identifiers.

## Decisions

### D1. Application-owned report identity

Constrain model finalization to an `IncidentReportDraft` without an identity field. If a
provider still returns an `incident_id`, validate it against the active application
context; a missing ID is recorded as application-bound, while a mismatched ID is rejected.
Construct the public, backward-compatible `IncidentReport` with the trusted ID after
draft validation. Preserve every raw model response and store typed identity and schema
validation outcomes in the trajectory.

Alternatives: trust the model-provided ID (already failed); silently overwrite a supplied
mismatch (hides a fabricated identity); or change the public report contract (unneeded
API break). A separate draft/output boundary makes the application authoritative while
retaining compatibility.

### D2. Fixture preflight and exact evidence representation

Materialize simulator initial state first, project it back, and classify evidence fields
before any model request. Evidence values are persisted only when their source fields can
be represented without inventing values. Nullable alert severity/status and nullable
numeric snapshot fields represent omitted source values as unknown. A fixture-declared
unavailable source is passed as a read restriction to the simulator backend. Qualitative
metric claims that the simulator cannot represent remain `not_scorable`; expected answers
are not rewritten. A state mismatch is `setup_error`. Non-scorable/setup-error fixtures
make zero model calls.

Alternatives: coerce qualitative metrics or omitted numeric fields to arbitrary numbers
(fabricates evidence); ignore missing-source declarations (leaks fixture-ineligible
observations); or rewrite expected labels (invalidates the benchmark). Exact
representation plus preflight is selected even when it reduces the eligible scenario
count.

### D3. Bounded related-service reads

Read-only log, metric, and deployment tools may inspect the active incident's service
and its directly adjacent services in the persisted service-dependency graph. The graph
is read from trusted simulator state, not model text. No transitive expansion is used.
Mutations remain bound to the active incident and retain the independent approval and
R1 journal gates. The tool schema exposes no incident or tenant selector.

Alternatives: keep strict incident-service-only reads (unnecessarily rejects direct
dependencies); allow all services (violates least privilege); or trust model-provided
related-service lists (lets untrusted output expand scope). Direct graph adjacency is the
smallest justified read-only expansion. The current simulator is single-tenant, so
cross-tenant isolation is not claimed; incident binding and rejection of caller-supplied
scope selectors are tested instead.

### D4. Context reduction based on measured request data

Do not remove evidence, safety instructions, or required tool schemas based only on the
summed prompt-token count. Record Ollama cached and uncached prompt counts per request.
Provider requests retain investigation evidence; the tool-free finalization remains
separate. Safe context compaction may remove assistant narration only if trajectory
evidence and exact tool call/results remain intact and regression tests prove equivalence.

Alternatives: truncate old messages, omit security text, or remove tool schemas from
tool-enabled calls (risk correctness/security); these are rejected. The new run's latency
profile will distinguish cached input work from output-generation time before further
optimization is accepted.

## Consequences

- Public `IncidentReport.incident_id` remains a string supplied by application context.
- Invalid model IDs and evidence citations remain visible in raw capture and validation
  diagnostics; they are never silently replaced.
- Incomplete setup is visible before inference and does not count as a model trial.
- Direct dependencies can be read; unrelated resources and all unapproved mutations
  remain denied.
- Some diagnosis scenarios, including `mul-01`, remain not scorable until their fixture
  evidence and expected state are made consistent by an approved dataset change.
- The existing single-tenant architecture does not support a tenant-isolation guarantee.


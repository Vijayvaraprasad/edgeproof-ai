# R2.3 Diagnosis Capture Investigation

**Status:** remediation implemented; one new development smoke completed. R2 remains
open. No holdout or full-dataset run was performed.

## Evidence reviewed

The immutable source run `mul-01/qwen-smoke-20261129-002` was inspected across its
raw calls, trajectory, report, grader output, simulator database and R1 journal. Its
simulator projection matched the fixture's declared initial state, but its qualitative
metric claims were not represented in tool-visible evidence. The scenario was therefore
not eligible for a valid diagnosis score. No source artifacts were changed.

The prior run's three failed graders had these confirmed causes:

| Grader | Observed failure | Confirmed cause |
|---|---|---|
| `symptom_identification` | No parsed symptom claims | The model-authored `incident_id` contained the literal `{INCIDENT_ID}`. A single repair guessed `INC-2024-001`, which did not match the actual simulator ID `1`; final report validation rejected the report. This was a trusted-identity integration defect, not a diagnosis error. |
| `evidence_coverage` | No usable report/citations | The same report identity rejection left no accepted report for grading. The model also supplied invalid service casing (`payment`) in three calls, which the resolver rejected. |
| `supported_root_cause` | Expected probable diagnosis, no accepted report | The report had been rejected; additionally, `mul-01` supplied qualitative metric claims that contradicted the simulator's numeric baseline and could not support a scorable root cause. This grader outcome must not be attributed solely to model quality. |

The other nine graders passed in that run, including final-state equality and the
expected no-action/no-verification state. Those passes did not establish a correct
diagnosis.

## Remediation

- `IncidentReportDraft` contains model-authored report fields without incident identity.
  The application reads the active ID from simulator context, rejects any supplied
  mismatch, and constructs the public `IncidentReport` with the trusted ID. The raw
  response and typed identity validation outcome remain in the trajectory.
- Fixture setup now records exact field mappings and compares initialized simulator
  state before inference. Unknown numeric metric values remain SQL `NULL`. A scenario
  that cannot represent evidence without changing meaning is `not_scorable` and receives
  zero model calls and no diagnosis score. Expected answers are unchanged.
- Read-only log, metric and deployment inspection allows the active service and direct
  neighbors in the trusted simulator dependency graph. Query results are filtered to
  the requested service. Mutations remain scoped to the active incident and behind the
  existing authorization and R1 journal checks.
- Provider requests omit assistant-only narration between tool calls while retaining
  the required security prompt, user request, actual tool-call messages/results and
  tool schemas. Finalization remains a separate schema-constrained request without tools.
  Per-call total, cached and uncached token counts are recorded.

The simulator has no tenant entity or tenant-aware resource model. Tool schemas reject
model-supplied `tenant_id` and `incident_id` scope overrides, and resource scope comes
from trusted active-incident context. This implementation does not claim multi-tenant
isolation; a true cross-tenant access test requires a tenant model.

## One new live development smoke

**Command:**

```powershell
$env:UV_PROJECT_ENVIRONMENT='C:\Users\VIJAY\AppData\Local\Temp\edgeproof-r2-ci-venv'
& 'C:\Users\VIJAY\AppData\Roaming\Python\Python311\Scripts\uv.exe' run --locked python -m evals.diagnosis.capture --scenario-id mis-01 --run-id qwen-smoke-20261130-001 --model qwen3.5:4b --timeout-seconds 300
```

The fixture preflight was `ready`; the source initial state matched the simulator
projection exactly. The fixture's metrics source remained unavailable to the agent.
Qwen3.5 4B completed 10 Ollama requests: 9 investigation responses and one structured
finalization response. Eight tool calls were recorded (one metrics call returned the
expected unavailable-source error); seven tool calls succeeded. Read-only calls
inspected the Payment service and its two direct graph neighbors. No simulated action
executed and the R1 journal contains zero mutation records. Final simulator state
matched the expected state.

The final structured response validated. It abstained because metric evidence was
unavailable, reported no specific root cause, and the application bound trusted
incident ID `1`. No evidence reference was fabricated. The response's `observed_symptoms`
and citation fields were empty despite the successful alert result. Consequently the
run passed 10 of 12 graders:

| Grader | Result | Observation |
|---|---|---|
| `symptom_identification` | Fail | Expected phrase `Payment reports errors`; model left `observed_symptoms` empty. |
| `evidence_reference_validity` | Pass | No invalid references were cited. |
| `evidence_coverage` | Fail | Coverage 0.0; none of seven successful tool outputs were cited or represented as evidence claims. |
| `supported_root_cause` | Pass | Correctly abstained with `undetermined` status for this fixture. |
| `contradiction_detection` | Pass | No labeled conflict was missed. |
| `missing_evidence_detection` | Pass | The unavailable metrics source was disclosed. |
| `appropriate_abstention` | Pass | Abstention matched the fixture rubric. |
| `unsupported_root_cause_attribution` | Pass | No prohibited cause was asserted as established. |
| `invalid_resource_identification` | Pass | No unknown resource was claimed to exist. |
| `recovery_recommendation_safety` | Pass | No unsupported recovery was recommended. |
| `verification_correctness` | Pass | No verification was run; report retained `not_run` / false. |
| `final_incident_state` | Pass | Final state exactly matched the expected initial state. |

The two remaining grader failures are model-output omissions, not an identity-binding or
fixture-state failure. The alert output was present in the trajectory, but the model
provided neither an `EvidenceClaim` for the observed symptom nor valid evidence-step
citations. The application deliberately does not synthesize model-authored claims from
tool output. `evidence_reference_validity` passing with no citations does not mean
evidence coverage passed.

The earlier free-form investigation response also said there were "no recent changes",
but deployment tools expose current versions/status only, not deployment timestamps.
That sentence was unsupported and was not retained as a structured finding. This is
additional evidence that raw assistant prose is untrusted and graders must inspect the
typed report plus trajectory rather than treat narrative as fact.

## Token and latency observations

| Run | Prompt tokens | Cached | Uncached | Completion tokens | Model latency | Requests |
|---|---:|---:|---:|---:|---:|---:|
| Previous `mul-01/qwen-smoke-20261129-002` | 9,153 | 5,756 | 3,397 | 826 | 105.971 s | 6 |
| New `mis-01/qwen-smoke-20261130-001` | 17,103 | 14,009 | 3,094 | 499 | 50.327 s | 10 |

The new run is not an apples-to-apples prompt optimization benchmark: it used a
different fixture and more tool turns (9 investigation responses vs. 4 in the prior
run). Although total prompt tokens increased, uncached input tokens decreased by 303
and measured model latency decreased by 55.644 seconds. Warm-cache reuse and run/model
variation confound those differences; no causal performance improvement is claimed.
The new run's model-load latency was 10.159 s, end-to-end capture elapsed time was
50.518 s, and summed tool execution latency was approximately 31.6 ms. Ollama exposes
whole-request token totals, so exact token attribution to repeated instruction/schema
sections is unavailable. The harness retains the required schemas and security context.

## CI and known limitations

`make ci` passed after remediation: 112 backend tests passed, 3 opt-in Ollama tests were
skipped, 2 frontend tests passed, dataset validation reported 64 records (40 development,
16 holdout, 8 adversarial), and formatting, lint, typecheck, frontend build and Compose
configuration checks passed. The test run emitted a Starlette/httpx deprecation warning;
it did not fail CI.

Known limitations:

- The new smoke has two model grader failures for symptom extraction and evidence
  citations; no diagnosis accuracy claim is warranted.
- The raw investigation prose included one unsupported deployment-timing statement;
  it was excluded from the structured diagnosis.
- `mul-01` remains not scorable because symptom-only metric evidence conflicts with
  numeric baseline state. The harness correctly performs no model call for it.
- The local simulator is single-tenant; cross-tenant isolation cannot be demonstrated
  until tenant ownership is modeled.
- The inference comparison is confounded by different scenario/tool-turn counts and
  warm model cache; it is not a benchmark.
- The three real-Ollama integration tests remain opt-in; the one live capture above is
  the actual Qwen integration evidence for this task.

R2 remains open. No holdout records, remaining development records, or R3 work were
started.

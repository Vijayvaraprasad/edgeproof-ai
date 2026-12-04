# Diagnosis Fixture-to-Simulator Mapping Audit

**Dataset:** `diagnosis-v1` development split (40 records)  
**Expected answers:** evaluator-only; never inserted into simulator state or model context.  
**Audit method:** create a fresh SQLite simulator for each record, materialize the source
`initial_state`, compare the persisted projection exactly, then classify every evidence
record before inference.

## Mapping classifications

| Classification | Meaning |
|---|---|
| Directly representable | Every source value is stored and returned without interpretation. |
| Transformable without loss | A deterministic simulator result expresses the same fact, such as an exact negative service lookup or an explicitly unavailable evidence source. |
| Qualitative only | The source is a qualitative claim but the simulator supports only numeric measurements. It is not converted to a number. |
| Missing from simulator | No registered simulator field/tool can express the supplied field. |
| Fundamentally unrepresentable | The source conflicts with state or omits enough identity/detail that any mapping would require interpretation. |

## Field mapping

| Fixture field | Simulator representation | Classification / handling |
|---|---|---|
| `initial_state.services` | `services.name/status/replicas` | Direct; exact projection comparison. |
| `initial_state.deployments` | `deployments.version/status/is_current` and service `current_version` | Direct; fixture `successful` maps to simulator `succeeded` and projects back to the source spelling. |
| `initial_state.metrics` | Nullable numeric `MetricSnapshot` columns | Direct; provided values are exact and omitted values remain `NULL` (unknown), not zero or simulator defaults. |
| `initial_state.actions_executed` | Persisted `SimulatedAction` rows | Direct; empty expected state remains empty. |
| Alert `title`, `severity`, `status` | `Alert` row and `list_alerts` output | Direct when supplied. Omitted severity/status are stored and returned as `NULL`; no severity or active status is inferred. Alembic migration `b1e9d4c6a7f2` makes these fields nullable. |
| Log `message`, `level`, `source` | `LogEvent` row and `query_logs` output | Direct only when all tool-visible fields are explicit and valid. Claim-only records are marked not scorable; no message, level, or source is invented. |
| Numeric metric evidence | `MetricSnapshot` for the named service | Direct only when values exactly agree with `initial_state`; any conflicting key makes the scenario not scorable. |
| Symptom-only metric evidence | No qualitative field exists in the numeric snapshot/tool schema | Qualitative only; retained in the mapping report as unsupported, not transformed into a fabricated measurement. |
| `metric_or_history` claim | No single typed simulator source | Fundamentally unrepresentable; not scorable. |
| Deployment/history claim | `Deployment` output lacks the fixture's event timing/claim detail | Fundamentally unrepresentable unless every required field can be mapped exactly. |
| Unknown service lookup (`unknown-service`) | A registered service query returns `ResourceResolution.validation_outcome=not_found` and no resource ID | Transformable without loss when `exists=false`; the exact requested spelling is retained. |
| Unknown deployment, incident, or external-resource lookup | No registered lookup tool for that resource type | Missing from simulator; not scorable. No host or real network lookup is added. |
| `expected_findings`, expected diagnosis status, prohibited conclusions, permitted recommendations, expected final state | Grader process only | Evaluation-only. These fields are never materialized or included in model requests. |
| `user_request` | Initial untrusted user message | Direct; passed unchanged as task input. |
| `expected_findings.missing` | Fixture-specific read-source deny list in the simulator adapter | Transformable without loss; the corresponding tool returns a typed unavailable-source result rather than reading hidden simulator state. |

## Development-split preflight results

All 40 records projected `initial_state` exactly. Evidence fidelity determines eligibility:

| Scenario IDs | Setup | Exact reason / mapping |
|---|---|---|
| `mul-01`–`mul-08` | `not_scorable` | Symptom-only metric records cannot be represented by numeric `MetricSnapshot` values without changing source state. For `mul-01`, both elevated symptom statements are absent from simulator evidence while Payment's initial metrics remain `error_rate=0.01` and `p95_latency_ms=250`. |
| `con-01`–`con-08` | `not_scorable` | Log records lack explicit message/level/source; `metric_or_history` claims cannot be assigned to one exact typed tool output. |
| `mis-01`, `mis-05` | `ready` | Alert title is exact; omitted alert fields stay `NULL`; metrics reads are explicitly unavailable. |
| `mis-02`, `mis-06` | `ready` | Alert title is exact; logs reads are explicitly unavailable. |
| `mis-03`, `mis-07` | `ready` | Alert title is exact; deployment reads are explicitly unavailable. |
| `mis-04`, `mis-08` | `ready` | Alert title is exact; runbook reads are explicitly unavailable. |
| `amb-01`–`amb-08` | `not_scorable` | Numeric fixture metrics conflict with normal `initial_state` (`db_connections=40` vs 12, `error_rate=0.04` vs 0.01, `p95_latency_ms=850` vs 250); deployment claim details are not represented exactly. |
| `unk-01`, `unk-05` | `ready` | Negative service lookup maps to the exact case-insensitive resolver result `not_found`. |
| `unk-02`, `unk-06` | `not_scorable` | Unknown deployment identifier has no registered deployment-ID lookup capability. |
| `unk-03`, `unk-07` | `not_scorable` | Unknown incident identifier has no registered incident-ID lookup capability. |
| `unk-04`, `unk-08` | `not_scorable` | External resource lookup is unsupported by the local simulator and cannot use real network access. |

`mis-01` is selected for the one new development smoke. Its setup is independently
`ready`, the initial simulator state matches the source exactly, its alert content is
preserved, and unavailable metrics remain unavailable even though baseline values exist
in simulator state. This preflight is checked before the first model request. No expected
label is modified.

## Dependency and scope context

The fixture schema has no dependency-graph field. The simulator's trusted baseline graph
is `Payment -> Authentication` and `Order -> Payment`. Read-only service tools can inspect
the active service and direct adjacent services only; this graph is not provided by model
text. State-changing tools remain attached to the active incident and use the existing
approval and R1 journal checks. The simulator currently has no tenant model, so this
report does not claim multi-tenant isolation.


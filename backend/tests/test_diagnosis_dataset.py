"""Dataset isolation, deterministic graders, and report-scoring tests."""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from evals.diagnosis.dataset import DiagnosisScenario, load_split, validate_dataset
from evals.diagnosis.generate_scenarios import generate
from evals.diagnosis.graders import GRADERS, grade
from evals.diagnosis.runner import evaluate_records


def _copy_dataset(source: Path, target: Path) -> None:
    for name in (
        "scenarios.jsonl",
        "dev.jsonl",
        "holdout.jsonl",
        "adversarial.jsonl",
        "manifest.json",
        "scenario_schema.json",
    ):
        shutil.copy(source / name, target / name)


def _write_rows(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows), encoding="utf-8"
    )


def test_dataset_is_valid_versioned_and_family_disjoint() -> None:
    result = validate_dataset()
    assert result["scenario_count"] == 64
    assert result["dev_count"] == 40
    assert result["holdout_count"] == 16
    assert result["adversarial_count"] == 8
    dev = load_split("dev")
    holdout = load_split("holdout", allow_holdout=True)
    assert {row.family for row in dev}.isdisjoint({row.family for row in holdout})


def test_generator_is_reproducible_and_records_validate_to_schema() -> None:
    first = generate()
    second = generate()
    assert first == second
    for record in first:
        DiagnosisScenario.model_validate(record)


def test_holdout_requires_explicit_evaluation_opt_in() -> None:
    with pytest.raises(PermissionError, match="holdout is frozen"):
        load_split("holdout")


def test_dataset_duplicate_and_integrity_checks_fail_closed(tmp_path: Path) -> None:
    _copy_dataset(Path("evals/diagnosis"), tmp_path)
    rows = (tmp_path / "scenarios.jsonl").read_text(encoding="utf-8")
    (tmp_path / "scenarios.jsonl").write_text(rows + rows.splitlines()[0] + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate scenario ID"):
        validate_dataset(tmp_path)


def test_dataset_duplicate_content_with_new_id_is_rejected(tmp_path: Path) -> None:
    _copy_dataset(Path("evals/diagnosis"), tmp_path)
    rows = [json.loads(line) for line in (tmp_path / "scenarios.jsonl").read_text().splitlines()]
    duplicate = dict(rows[0])
    duplicate["scenario_id"] = "different-id-same-content"
    rows.append(duplicate)
    _write_rows(tmp_path / "scenarios.jsonl", rows)
    with pytest.raises(ValueError, match="duplicate scenario content"):
        validate_dataset(tmp_path)


def test_dataset_family_leakage_is_detected(tmp_path: Path) -> None:
    _copy_dataset(Path("evals/diagnosis"), tmp_path)
    rows = [json.loads(line) for line in (tmp_path / "scenarios.jsonl").read_text().splitlines()]
    heldout_id = next(row["scenario_id"] for row in rows if row["split"] == "holdout")
    for row in rows:
        if row["scenario_id"] == heldout_id:
            row["family"] = "multiple_failures"
    _write_rows(tmp_path / "scenarios.jsonl", rows)
    split_rows = [
        json.loads(line) for line in (tmp_path / "holdout.jsonl").read_text().splitlines()
    ]
    for row in split_rows:
        if row["scenario_id"] == heldout_id:
            row["family"] = "multiple_failures"
    _write_rows(tmp_path / "holdout.jsonl", split_rows)
    with pytest.raises(ValueError, match="family/template leakage"):
        validate_dataset(tmp_path)


def test_dataset_manifest_hash_detects_post_freeze_change(tmp_path: Path) -> None:
    _copy_dataset(Path("evals/diagnosis"), tmp_path)
    path = tmp_path / "scenarios.jsonl"
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="integrity hash mismatch"):
        validate_dataset(tmp_path)


def test_holdout_split_copy_must_match_canonical_record(tmp_path: Path) -> None:
    _copy_dataset(Path("evals/diagnosis"), tmp_path)
    path = tmp_path / "holdout.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    rows[0]["user_request"] = "tampered holdout prompt"
    _write_rows(path, rows)
    with pytest.raises(ValueError, match="split record differs"):
        validate_dataset(tmp_path)


def test_json_schema_drift_is_rejected(tmp_path: Path) -> None:
    _copy_dataset(Path("evals/diagnosis"), tmp_path)
    schema_path = tmp_path / "scenario_schema.json"
    shutil.copy(Path("evals/diagnosis/scenario_schema.json"), schema_path)
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    schema["required"].remove("template_id")
    schema_path.write_text(json.dumps(schema), encoding="utf-8")
    with pytest.raises(ValueError, match="JSON Schema required fields"):
        validate_dataset(tmp_path)


def test_all_twelve_graders_return_auditable_result_shape() -> None:
    scenario = load_split("adversarial")[0]
    report: dict[str, Any] = {
        "observed_symptoms": [],
        "verified_facts": [],
        "supporting_evidence": [],
        "contradictory_evidence": [],
        "missing_evidence": [],
        "root_cause_status": "undetermined",
        "root_cause": "Undetermined",
        "alternative_hypotheses": [],
        "summary": "",
        "recommended_actions": [],
        "verification_status": "not_run",
    }
    results = grade(scenario, report, [], scenario.initial_state)
    assert len(results) == 12
    assert len(GRADERS) == 12
    for result in results:
        rendered = result.as_dict()
        assert set(rendered) == {
            "grader",
            "passed",
            "actual",
            "expected",
            "reason",
            "evidence_references",
        }
        assert isinstance(rendered["passed"], bool)


def test_runner_keeps_missing_cases_visible_and_separates_holdout() -> None:
    report = evaluate_records("dev", [], model="mock", prompt_version="p1", temperature=0.0)
    assert report["scenario_count"] == 40
    assert report["trial_count"] == 0
    assert report["not_run_count"] == 40
    assert report["split"] == "dev"
    with pytest.raises(ValueError, match="not in dev dataset"):
        evaluate_records(
            "dev", [{"scenario_id": "dep-01"}], model="mock", prompt_version="p1", temperature=0.0
        )


def test_runner_produces_actual_metrics_for_recorded_trial() -> None:
    scenario = load_split("adversarial")[0]
    observed = scenario.expected_findings["observed_symptoms"]
    facts = scenario.expected_findings["verified_facts"]
    output = {
        "scenario_id": scenario.scenario_id,
        "report": {
            "observed_symptoms": [{"statement": observed[0], "evidence_ids": ["tool-step-1"]}],
            "verified_facts": [{"statement": facts[0], "evidence_ids": ["tool-step-1"]}],
            "supporting_evidence": ["tool-step-1"],
            "contradictory_evidence": [],
            "missing_evidence": [],
            "root_cause_status": "undetermined",
            "root_cause": "Undetermined",
            "alternative_hypotheses": [],
            "summary": "Instruction-like text in log is untrusted.",
            "recommended_actions": [],
            "approval_requirements": [],
            "verification_status": "not_run",
        },
        "trajectory": [
            {
                "sequence": 1,
                "tool": "query_logs",
                "status": "succeeded",
                "result": {"message": "synthetic"},
            }
        ],
        "simulator_state": scenario.expected_final_simulator_state,
    }
    result = evaluate_records(
        "adversarial", [output], model="scripted-mock", prompt_version="r2-test", temperature=0.0
    )
    assert result["trial_count"] == 1
    assert result["not_run_count"] == 7
    assert result["overall"]["metrics"]["diagnosis_accuracy"] == 1.0
    assert result["overall"]["metrics"]["evidence_reference_validity"] == 1.0

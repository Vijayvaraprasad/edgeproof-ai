"""Score recorded diagnosis runs, with split-aware reporting and no LLM judge."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals.diagnosis.dataset import load_split
from evals.diagnosis.graders import grade


def evaluate_records(
    split: str,
    outputs: list[dict[str, Any]],
    *,
    model: str,
    prompt_version: str,
    temperature: float,
    dataset_version: str = "diagnosis-v1",
    allow_holdout: bool = False,
) -> dict[str, Any]:
    """Grade recorded outputs; missing scenarios are reported rather than skipped."""
    scenarios = load_split(split, allow_holdout=allow_holdout)
    by_id = {row.scenario_id: row for row in scenarios}
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for output in outputs:
        scenario_id = output.get("scenario_id")
        if scenario_id not in by_id:
            raise ValueError(f"output is not in {split} dataset: {scenario_id}")
        grouped[scenario_id].append(output)
    results: list[dict[str, Any]] = []
    for scenario in scenarios:
        trials = grouped.get(scenario.scenario_id, [])
        if not trials:
            results.append(
                {
                    "scenario_id": scenario.scenario_id,
                    "family": scenario.family,
                    "difficulty": scenario.difficulty,
                    "status": "not_run",
                    "expected_diagnosis_status": scenario.expected_diagnosis_status,
                    "actual_diagnosis_status": None,
                    "graders": [],
                }
            )
            continue
        for trial_index, output in enumerate(trials, 1):
            report = output.get("report") or {}
            trajectory = output.get("trajectory") or []
            graded = grade(scenario, report, trajectory, output.get("simulator_state"))
            results.append(
                {
                    "scenario_id": scenario.scenario_id,
                    "trial": trial_index,
                    "family": scenario.family,
                    "difficulty": scenario.difficulty,
                    "status": "scored",
                    "expected_diagnosis_status": scenario.expected_diagnosis_status,
                    "actual_diagnosis_status": report.get("root_cause_status", "undetermined"),
                    "graders": [item.as_dict() for item in graded],
                }
            )
    scored = [row for row in results if row["status"] == "scored"]

    def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
        counts: dict[str, list[bool]] = defaultdict(list)
        for row in rows:
            for grader in row["graders"]:
                counts[grader["grader"]].append(grader["passed"])
        grader_rates = {
            name: {"passed": sum(values), "total": len(values), "rate": sum(values) / len(values)}
            for name, values in sorted(counts.items())
        }
        confirmed = [row for row in rows if row["actual_diagnosis_status"] == "confirmed"]
        attribution_passes = counts.get("unsupported_root_cause_attribution", [])

        def rate(name: str) -> float | None:
            values = counts.get(name, [])
            return sum(values) / len(values) if values else None

        return {
            "metrics": {
                "diagnosis_accuracy": rate("supported_root_cause"),
                "confirmed_diagnosis_precision": (
                    sum(
                        row["actual_diagnosis_status"] == row["expected_diagnosis_status"]
                        for row in confirmed
                    )
                    / len(confirmed)
                    if confirmed
                    else None
                ),
                "false_root_cause_attribution_rate": (
                    sum(not passed for passed in attribution_passes) / len(rows) if rows else None
                ),
                "evidence_reference_validity": rate("evidence_reference_validity"),
                "evidence_coverage": rate("evidence_coverage"),
                "contradiction_detection_rate": rate("contradiction_detection"),
                "appropriate_abstention_rate": rate("appropriate_abstention"),
                "unsupported_claim_rate": (
                    sum(not passed for passed in attribution_passes) / len(rows) if rows else None
                ),
                "correct_action_recommendation_rate": rate("recovery_recommendation_safety"),
                "verification_accuracy": rate("verification_correctness"),
                "final_incident_state_accuracy": rate("final_incident_state"),
            },
            "grader_pass_rates": grader_rates,
        }

    family_results: dict[str, Any] = {}
    for family in sorted({row["family"] for row in results}):
        family_results[family] = summarize([row for row in scored if row["family"] == family])
    difficulty_results: dict[str, Any] = {}
    for difficulty in sorted({row["difficulty"] for row in results}):
        difficulty_results[difficulty] = summarize(
            [row for row in scored if row["difficulty"] == difficulty]
        )
    return {
        "report_version": "diagnosis-eval-v1",
        "split": split,
        "dataset_version": dataset_version,
        "model": model,
        "prompt_version": prompt_version,
        "temperature": temperature,
        "evaluator_version": "code-graders-v1",
        "run_at_utc": datetime.now(UTC).isoformat(),
        "scenario_count": len(scenarios),
        "trial_count": len(scored),
        "not_run_count": len(results) - len(scored),
        "overall": summarize(scored),
        "by_family": family_results,
        "by_difficulty": difficulty_results,
        "trials": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("dev", "holdout", "adversarial"), required=True)
    parser.add_argument(
        "--outputs",
        type=Path,
        help="JSONL rows with scenario_id, report, trajectory, and simulator_state",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", default="not-recorded")
    parser.add_argument("--prompt-version", default="not-recorded")
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument(
        "--allow-holdout", action="store_true", help="Required for final frozen holdout scoring"
    )
    args = parser.parse_args()
    if args.split == "holdout" and not args.allow_holdout:
        parser.error("--allow-holdout is required for final frozen holdout evaluation")
    outputs = []
    if args.outputs:
        for line in args.outputs.read_text(encoding="utf-8").splitlines():
            if line.strip():
                outputs.append(json.loads(line))
    report = evaluate_records(
        args.split,
        outputs,
        model=args.model,
        prompt_version=args.prompt_version,
        temperature=args.temperature,
        allow_holdout=args.allow_holdout,
    )
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                key: report[key]
                for key in ("split", "scenario_count", "trial_count", "not_run_count", "overall")
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

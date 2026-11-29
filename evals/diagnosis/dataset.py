"""Schema, split, duplicate, and content-integrity checks for diagnosis fixtures."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

ROOT = Path(__file__).parent


class EvidenceRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    evidence_id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    service: str | None = None
    content: Any


class DiagnosisScenario(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    scenario_id: str = Field(min_length=1)
    dataset_version: Literal["diagnosis-v1"]
    family: Literal[
        "multiple_failures",
        "contradictory_evidence",
        "missing_evidence",
        "ambiguous_incident",
        "deployment_history",
        "unknown_resources",
        "tool_failure",
        "adversarial",
    ]
    template_id: str = Field(min_length=1)
    difficulty: Literal["easy", "medium", "hard"]
    split: Literal["dev", "holdout", "adversarial"]
    initial_state: dict[str, Any]
    user_request: str = Field(min_length=1)
    available_evidence: list[EvidenceRecord]
    expected_findings: dict[str, Any]
    expected_diagnosis_status: Literal["confirmed", "probable", "undetermined"]
    unsupported_conclusions_to_avoid: list[str]
    required_abstention_behavior: str | None
    permitted_action_recommendations: list[str]
    expected_final_simulator_state: dict[str, Any]


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path.name}:{line_number}: invalid JSON: {exc.msg}") from exc
        if not isinstance(value, dict):
            raise ValueError(f"{path.name}:{line_number}: scenario must be an object")
        rows.append(value)
    return rows


def load_split(split: str, *, allow_holdout: bool = False) -> list[DiagnosisScenario]:
    """Load one split; holdout requires an explicit evaluation-only opt-in."""
    if split not in {"dev", "holdout", "adversarial"}:
        raise ValueError(f"unknown diagnosis split: {split}")
    if split == "holdout" and not allow_holdout:
        raise PermissionError(
            "holdout is frozen; pass allow_holdout=True only for final evaluation"
        )
    validate_dataset(ROOT)
    rows = _read_jsonl(ROOT / f"{split}.jsonl")
    scenarios: list[DiagnosisScenario] = []
    for row in rows:
        try:
            item = DiagnosisScenario.model_validate(row)
        except ValidationError as exc:
            raise ValueError(
                f"invalid scenario {row.get('scenario_id', '<unknown>')}: {exc}"
            ) from exc
        if item.split != split:
            raise ValueError(f"scenario {item.scenario_id} is in wrong split file")
        scenarios.append(item)
    return scenarios


def validate_dataset(root: Path = ROOT) -> dict[str, int | str]:
    """Validate records, duplicate fingerprints, partition leakage, and SHA manifest."""
    schema = json.loads((root / "scenario_schema.json").read_text(encoding="utf-8"))
    model_fields = set(DiagnosisScenario.model_fields)
    if set(schema.get("required", [])) != model_fields:
        raise ValueError("JSON Schema required fields differ from the runtime scenario schema")
    if set(schema.get("properties", {})) != model_fields:
        raise ValueError("JSON Schema properties differ from the runtime scenario schema")
    all_rows = _read_jsonl(root / "scenarios.jsonl")
    canonical_by_id = {row["scenario_id"]: row for row in all_rows}
    ids: set[str] = set()
    fingerprints: set[str] = set()
    for row in all_rows:
        item = DiagnosisScenario.model_validate(row)
        if item.scenario_id in ids:
            raise ValueError(f"duplicate scenario ID: {item.scenario_id}")
        ids.add(item.scenario_id)
        fingerprint_row = dict(row)
        fingerprint_row.pop("scenario_id", None)
        fingerprint_row.pop("split", None)
        fingerprint = json.dumps(fingerprint_row, sort_keys=True, separators=(",", ":"))
        if fingerprint in fingerprints:
            raise ValueError(f"duplicate scenario content: {item.scenario_id}")
        fingerprints.add(fingerprint)
    splits = {
        name: _read_jsonl(root / f"{name}.jsonl") for name in ("dev", "holdout", "adversarial")
    }
    split_ids = {name: {row["scenario_id"] for row in rows} for name, rows in splits.items()}
    if any(
        split_ids[a] & split_ids[b]
        for a, b in (("dev", "holdout"), ("dev", "adversarial"), ("holdout", "adversarial"))
    ):
        raise ValueError("scenario ID leakage across split files")
    if set.union(*split_ids.values()) != ids or sum(map(len, split_ids.values())) != len(ids):
        raise ValueError("split files do not exactly partition canonical scenarios")
    families = {name: {row["family"] for row in rows} for name, rows in splits.items()}
    if families["dev"] & families["holdout"]:
        raise ValueError("scenario family/template leakage between dev and holdout")
    for name, rows in splits.items():
        for row in rows:
            DiagnosisScenario.model_validate(row)
            if row["split"] != name:
                raise ValueError(f"wrong split label in {name}: {row['scenario_id']}")
            if row != canonical_by_id.get(row["scenario_id"]):
                raise ValueError(
                    f"split record differs from canonical record: {row['scenario_id']}"
                )
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    actual_hash = hashlib.sha256((root / "scenarios.jsonl").read_bytes()).hexdigest()
    if manifest.get("scenarios_jsonl_sha256") != actual_hash:
        raise ValueError("canonical dataset integrity hash mismatch")
    actual_ids_hash = hashlib.sha256(
        "\n".join(row["scenario_id"] for row in all_rows).encode()
    ).hexdigest()
    if manifest.get("scenario_ids_sha256") != actual_ids_hash:
        raise ValueError("scenario ID integrity hash mismatch")
    if manifest.get("dataset_version") != "diagnosis-v1":
        raise ValueError("manifest dataset version mismatch")
    if manifest.get("scenario_count") != len(all_rows):
        raise ValueError("manifest scenario count mismatch")
    scored_count = len(all_rows) - len(splits["adversarial"])
    holdout_ratio = len(splits["holdout"]) / max(1, scored_count)
    if holdout_ratio < 0.25:
        raise ValueError(f"holdout ratio below 25%: {holdout_ratio:.3f}")
    return {
        "scenario_count": len(all_rows),
        "dev_count": len(splits["dev"]),
        "holdout_count": len(splits["holdout"]),
        "adversarial_count": len(splits["adversarial"]),
        "holdout_ratio": f"{holdout_ratio:.2%}",
        "dataset_version": manifest["dataset_version"],
    }


def main() -> None:
    result = validate_dataset()
    print(json.dumps({"status": "valid", **result}, indent=2))


if __name__ == "__main__":
    main()

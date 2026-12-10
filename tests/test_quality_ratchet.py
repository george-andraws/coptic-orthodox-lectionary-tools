"""Quality ratchet test ensuring non-confirmed counts never rise and baseline stays current."""
from __future__ import annotations

import copy
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DATA_DIR = ROOT / "packages" / "lectionary-data" / "data"
BASELINE_PATH = ROOT / "tests" / "quality_baseline.json"


def compute_package_status_counts(package_data_dir: Path = PACKAGE_DATA_DIR) -> dict[str, Any]:
    """Count rows per current_status in reverse_lectionary_index.jsonl and daily files."""
    rev_path = package_data_dir / "reverse_lectionary_index.jsonl"
    rev_rows = [json.loads(line) for line in rev_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    rev_counts = dict(sorted(Counter(str(r.get("current_status") or "") for r in rev_rows).items()))

    daily_dir = package_data_dir / "daily"
    daily_counts: dict[str, dict[str, Any]] = {}
    for daily_file in sorted(daily_dir.glob("lectionary-*.json")):
        match = re.search(r"(\d{4})", daily_file.name)
        year = match.group(1) if match else daily_file.stem
        year_data = json.loads(daily_file.read_text(encoding="utf-8"))
        rows = [row for readings in year_data.values() for row in readings]
        daily_counts[year] = {
            "total": len(rows),
            "by_status": dict(sorted(Counter(str(r.get("current_status") or "") for r in rows).items())),
        }

    return {
        "reverse_index": {
            "total": len(rev_rows),
            "by_status": rev_counts,
        },
        "daily": daily_counts,
    }


def validate_quality_ratchet(actual: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """Return failure messages if status counts regress or diverge from baseline."""
    errors: list[str] = []
    reason = baseline.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        errors.append("tests/quality_baseline.json must include a non-empty 'reason' string.")

    confirmed_statuses = set(baseline.get("confirmed_statuses") or ["current_confirmed_coptic_reader"])

    def _compare_bucket(label: str, actual_bucket: dict[str, Any], base_bucket: dict[str, Any]) -> None:
        actual_map = actual_bucket.get("by_status", {})
        base_map = base_bucket.get("by_status", {})
        for status in sorted(set(actual_map) | set(base_map)):
            actual_val = int(actual_map.get(status, 0))
            base_val = int(base_map.get(status, 0))
            if actual_val == base_val:
                continue
            if status in confirmed_statuses and actual_val < base_val:
                errors.append(
                    f"{label} regression: confirmed status {status!r} fell from {base_val} to {actual_val}."
                )
            elif status not in confirmed_statuses and actual_val > base_val:
                errors.append(
                    f"{label} regression: non-confirmed status {status!r} rose from {base_val} to {actual_val}."
                )
            else:
                errors.append(
                    f"{label} drift: {status!r} changed from {base_val} to {actual_val}; "
                    "update tests/quality_baseline.json with a written 'reason'."
                )
        if actual_bucket.get("total") != base_bucket.get("total"):
            errors.append(
                f"{label} total changed from {base_bucket.get('total')} to {actual_bucket.get('total')}."
            )

    _compare_bucket("reverse_index", actual["reverse_index"], baseline["reverse_index"])

    actual_years = set(actual["daily"])
    base_years = set(baseline["daily"])
    if actual_years != base_years:
        errors.append(f"daily year set changed: baseline={sorted(base_years)} actual={sorted(actual_years)}")
    for year in sorted(actual_years & base_years):
        _compare_bucket(f"daily/{year}", actual["daily"][year], baseline["daily"][year])

    return errors


def test_committed_package_matches_quality_baseline() -> None:
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    actual = compute_package_status_counts(PACKAGE_DATA_DIR)
    errors = validate_quality_ratchet(actual, baseline)
    assert not errors, "\n".join(errors)


def test_quality_ratchet_rejects_regressions_drift_and_missing_reason() -> None:
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    actual = compute_package_status_counts(PACKAGE_DATA_DIR)

    # Blank reason rejected
    no_reason = copy.deepcopy(baseline)
    no_reason["reason"] = "   "
    assert any("reason" in err for err in validate_quality_ratchet(actual, no_reason))

    # Confirmed drop rejected as regression
    dropped_confirmed = copy.deepcopy(actual)
    dropped_confirmed["daily"]["2026"]["by_status"]["current_confirmed_coptic_reader"] -= 1
    dropped_confirmed["daily"]["2026"]["total"] -= 1
    errs = validate_quality_ratchet(dropped_confirmed, baseline)
    assert any("regression: confirmed status" in err for err in errs)

    # Non-confirmed rise rejected as regression
    risen_unconfirmed = copy.deepcopy(actual)
    risen_unconfirmed["reverse_index"]["by_status"]["pending_coptic_reader_review"] += 1
    risen_unconfirmed["reverse_index"]["total"] += 1
    errs = validate_quality_ratchet(risen_unconfirmed, baseline)
    assert any("regression: non-confirmed status" in err for err in errs)

    # Un-ratcheted improvement also fails until baseline is updated
    improved = copy.deepcopy(actual)
    improved["daily"]["2026"]["by_status"]["current_confirmed_coptic_reader"] += 2
    improved["daily"]["2026"]["by_status"]["current_public_or_local_reference"] -= 2
    errs = validate_quality_ratchet(improved, baseline)
    assert any("update tests/quality_baseline.json" in err for err in errs)

    # Updating baseline with a written reason passes
    updated_baseline = copy.deepcopy(baseline)
    updated_baseline["daily"]["2026"] = copy.deepcopy(improved["daily"]["2026"])
    updated_baseline["reason"] = "Promoted 2 Kiahk rows from Coptic Reader captures."
    assert validate_quality_ratchet(improved, updated_baseline) == []

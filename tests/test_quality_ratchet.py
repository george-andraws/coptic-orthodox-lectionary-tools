"""Quality ratchet test ensuring non-confirmed counts never rise and baseline stays current."""
from __future__ import annotations

import copy
import json
from pathlib import Path

from scripts.update_data_confidence import (
    compute_counts as compute_package_status_counts,
    validate_quality_ratchet,
)

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DATA_DIR = ROOT / "packages" / "lectionary-data" / "data"
BASELINE_PATH = ROOT / "tests" / "quality_baseline.json"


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

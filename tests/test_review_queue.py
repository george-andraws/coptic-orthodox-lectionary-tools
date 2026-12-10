"""Tests for scripts/build_review_queue.py and docs/review-queue outputs."""
from __future__ import annotations

import csv
import json
import re
import subprocess
from pathlib import Path

from scripts.build_review_queue import (
    ACTION_ORDER,
    CSV_COLUMNS,
    OPEN_QUESTIONS_RECONCILIATION,
    build_queue_rows,
    write_review_queue,
)

ROOT = Path(__file__).resolve().parents[1]
COMMITTED_QUEUE_DIR = ROOT / "docs" / "review-queue"


def _write_synthetic_package(tmp_path: Path) -> Path:
    data_dir = tmp_path / "data"
    daily_dir = data_dir / "daily"
    daily_dir.mkdir(parents=True)

    daily_2026 = {
        "2026-01-01": [
            {
                "identity_key": "rid_past_confirmed",
                "occasion": "Kiahk 23",
                "service_section": "Liturgy",
                "service_hour": "",
                "slot": "Gospel",
                "display_ref": "Matt 1:1",
                "canonical_mt_ref": "Matt 1:1",
                "canonical_lxx_ref": "",
                "current_status": "current_confirmed_coptic_reader",
                "source_family": "ordinary_date_resolved",
                "source_locator": "loc1",
            },
            {
                "identity_key": "rid_repeat",
                "occasion": "Kiahk 23",
                "service_section": "Matins",
                "service_hour": "",
                "slot": "Psalm",
                "display_ref": "Ps 88:13",
                "canonical_mt_ref": "",
                "canonical_lxx_ref": "",
                "current_status": "pending_psalm_equivalence_unresolved",
                "source_family": "coptic_reader_qualified_kiahk23_review",
                "source_locator": "out/sources/St_Mary_Ottawa_Katameros_Holy_Pascha_EN.txt:line 1",
            },
        ],
        "2026-12-20": [
            {
                "identity_key": "rid_upcoming",
                "occasion": "Kiahk 11",
                "service_section": "Liturgy",
                "service_hour": "",
                "slot": "Gospel",
                "display_ref": "Lk 1:1-10",
                "canonical_mt_ref": "Lk 1:1-10",
                "canonical_lxx_ref": "",
                "current_status": "current_public_or_local_reference",
                "source_family": "ordinary_date_resolved",
                "source_locator": "loc2",
            },
        ],
    }
    daily_2027 = {
        "2027-01-01": [
            {
                "identity_key": "rid_repeat",
                "occasion": "Kiahk 23",
                "service_section": "Matins",
                "service_hour": "",
                "slot": "Psalm",
                "display_ref": "Ps 88:13",
                "canonical_mt_ref": "",
                "canonical_lxx_ref": "",
                "current_status": "pending_psalm_equivalence_unresolved",
                "source_family": "coptic_reader_qualified_kiahk23_review",
                "source_locator": "out/sources/St_Mary_Ottawa_Katameros_Holy_Pascha_EN.txt:line 1",
            },
        ],
        "2027-08-02": [
            {
                "identity_key": "rid_conflict",
                "occasion": "Abib 26",
                "service_section": "Liturgy",
                "service_hour": "",
                "slot": "Gospel",
                "display_ref": "Matt 2:13-23",
                "canonical_mt_ref": "Matt 2:13-23",
                "canonical_lxx_ref": "",
                "current_status": "current_public_or_local_reference",
                "source_family": "ordinary_date_resolved",
                "source_locator": "loc3",
                "metadata_review_flags": ["LK1_abib_26_conflicting_gospel_sets"],
            },
        ],
    }
    (daily_dir / "lectionary-2026.json").write_text(json.dumps(daily_2026), encoding="utf-8")
    (daily_dir / "lectionary-2027.json").write_text(json.dumps(daily_2027), encoding="utf-8")

    rev_rows = [
        {
            "identity_key": "rid_held_tue",
            "occasion": "Tuesday",
            "service_section": "Pascha",
            "service_hour": "Third Hour",
            "slot": "Gospel",
            "display_ref": "Mark 11:11-19",
            "canonical_mt_ref": "Mark 11:11-19",
            "canonical_lxx_ref": "",
            "current_status": "pending_coptic_reader_review",
            "active": False,
            "source_family": "holy_pascha_curated_day_hour",
            "source_locator": "out/data/pascha_day_hour_index.csv:row 1",
        },
        {
            "identity_key": "rid_hist",
            "occasion": "Tuesday",
            "service_section": "Pascha",
            "service_hour": "Third Hour",
            "slot": "Gospel",
            "display_ref": "Matt 23:37",
            "current_status": "historical_witness",
            "source_family": "holy_pascha",
        },
    ]
    (data_dir / "reverse_lectionary_index.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rev_rows) + "\n",
        encoding="utf-8",
    )
    return data_dir


def test_synthetic_collapse_ordering_and_grouping(tmp_path: Path) -> None:
    data_dir = _write_synthetic_package(tmp_path)
    out_dir = tmp_path / "queue"
    summary = write_review_queue(out_dir=out_dir, package_data_dir=data_dir, as_of="2026-12-10", repo_root=ROOT)

    assert summary["total_queue_rows"] == 4
    assert summary["dated_collapsed_rows"] == 3
    assert summary["undated_reverse_only_rows"] == 1

    with (out_dir / "review_queue.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))

    assert list(rows[0].keys()) == CSV_COLUMNS
    # Ordered by next_civil_date >= 2026-12-10 first: 2026-12-20, 2027-01-01, 2027-08-02, then undated
    assert [r["next_civil_date"] for r in rows] == ["2026-12-20", "2027-01-01", "2027-08-02", ""]
    assert rows[0]["action_type"] == "check_in_coptic_reader"
    assert rows[1]["action_type"] == "resolve_psalm_equivalence"
    assert rows[1]["all_civil_dates"] == "2026-01-01; 2027-01-01"
    assert rows[1]["coptic_date"] == "Kiahk 23"
    assert rows[1]["evidence_paths"] == "sources/pdfs/St_Mary_Ottawa_Katameros_Holy_Pascha_EN.txt"
    assert rows[2]["action_type"] == "settle_source_conflict"
    assert rows[3]["action_type"] == "answer_open_question"
    assert "Q-L3" in rows[3]["open_question_ref"]


def test_committed_review_queue_matches_package_and_open_questions() -> None:
    csv_path = COMMITTED_QUEUE_DIR / "review_queue.csv"
    readme_path = COMMITTED_QUEUE_DIR / "README.md"
    assert csv_path.is_file()
    assert readme_path.is_file()

    readme_text = readme_path.read_text(encoding="utf-8")
    as_of_match = re.search(r"as of \*\*(\d{4}-\d{2}-\d{2})\*\*", readme_text)
    assert as_of_match, "Expected 'as of **YYYY-MM-DD**' header in docs/review-queue/README.md"
    as_of_date = as_of_match.group(1)

    with csv_path.open(encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == CSV_COLUMNS
        rows = list(reader)

    expected_rows, stats = build_queue_rows(as_of=as_of_date)
    assert len(rows) == len(expected_rows)
    assert stats["unconfirmed_daily_occurrences"] == 11855

    # Every row is non-confirmed and has a valid action_type and question
    daily_date_count = 0
    for row in rows:
        assert row["action_type"] in ACTION_ORDER
        assert row["current_status"] != "current_confirmed_coptic_reader"
        assert row["question_for_owner"].strip()
        if row["all_civil_dates"]:
            daily_date_count += len(row["all_civil_dates"].split("; "))
        if row["evidence_paths"]:
            for rel in row["evidence_paths"].split("; "):
                assert (ROOT / rel).is_file(), f"Missing evidence path: {rel}"

    assert daily_date_count == 11855

    for item in OPEN_QUESTIONS_RECONCILIATION:
        assert item["item"] in readme_text

    open_q_text = (ROOT / "open_questions_for_george.md").read_text(encoding="utf-8")
    root_q_labels = re.findall(r"^\-\s+\*\*(Q[A-Z0-9-]+)", open_q_text, flags=re.MULTILINE)
    reconciled_items = {entry["item"] for entry in OPEN_QUESTIONS_RECONCILIATION}
    assert root_q_labels
    assert set(root_q_labels) <= reconciled_items


def test_cli_runs_against_tmp_out_dir(tmp_path: Path) -> None:
    out_dir = tmp_path / "cli_queue"
    proc = subprocess.run(
        ["npm", "run", "--silent", "report:review-queue", "--", "--as-of", "2026-12-10", "--out-dir", str(out_dir)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["total_queue_rows"] > 0
    assert (out_dir / "README.md").is_file()
    assert (out_dir / "review_queue.csv").is_file()

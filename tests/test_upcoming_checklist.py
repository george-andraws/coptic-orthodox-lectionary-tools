"""Tests for scripts/report_upcoming.py."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from scripts.report_upcoming import collect_upcoming_readings, format_checklist

ROOT = Path(__file__).resolve().parents[1]


def test_upcoming_window_excludes_confirmed_and_renders_tick_boxes(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    daily_dir = data_dir / "daily"
    daily_dir.mkdir(parents=True)
    daily_2026 = {
        "2026-12-09": [
            {
                "occasion": "Before window",
                "service_section": "Matins",
                "service_hour": "",
                "reading_order": 1,
                "slot": "Gospel",
                "display_ref": "Lk 1:1",
                "canonical_mt_ref": "Lk 1:1",
                "canonical_lxx_ref": "",
                "current_status": "current_public_or_local_reference",
                "source_family": "ordinary_date_resolved",
                "identity_key": "rid_before",
            }
        ],
        "2026-12-10": [
            {
                "occasion": "Kiahk 1",
                "service_section": "Liturgy",
                "service_hour": "",
                "reading_order": 1,
                "slot": "Gospel",
                "display_ref": "Jn 10:1-16",
                "canonical_mt_ref": "Jn 10:1-16",
                "canonical_lxx_ref": "",
                "current_status": "current_public_or_local_reference",
                "source_family": "ordinary_date_resolved",
                "identity_key": "rid_unconfirmed",
            },
            {
                "occasion": "Kiahk 1",
                "service_section": "Liturgy",
                "service_hour": "",
                "reading_order": 2,
                "slot": "Psalm",
                "display_ref": "Ps 73:23",
                "canonical_mt_ref": "Ps 73:23",
                "canonical_lxx_ref": "Ps 72:23",
                "current_status": "current_confirmed_coptic_reader",
                "source_family": "coptic_reader_qualified",
                "identity_key": "rid_confirmed",
            },
        ],
        "2026-12-20": [
            {
                "occasion": "Kiahk 11",
                "service_section": "Vespers",
                "service_hour": "",
                "reading_order": 1,
                "slot": "Gospel",
                "display_ref": "Matt 1:1",
                "canonical_mt_ref": "Matt 1:1",
                "canonical_lxx_ref": "",
                "current_status": "current_public_or_local_reference",
                "source_family": "ordinary_date_resolved",
                "identity_key": "rid_end",
            }
        ],
    }
    (daily_dir / "lectionary-2026.json").write_text(json.dumps(daily_2026), encoding="utf-8")

    report = collect_upcoming_readings(days=10, as_of="2026-12-10", package_data_dir=data_dir)
    assert report["total_items"] == 1
    assert report["total_dates"] == 1
    assert report["items"][0]["identity_key"] == "rid_unconfirmed"

    md = format_checklist(report)
    assert "## 2026-12-10 (Kiahk 1)" in md
    assert "### Liturgy" in md
    assert "[ ] matches" in md
    assert "[ ] differs: correct reading is ___" in md
    assert "[ ] not in Reader" in md
    assert "rid_confirmed" not in md
    assert "rid_before" not in md
    assert "rid_end" not in md


def test_upcoming_60_days_cli_on_committed_package() -> None:
    proc = subprocess.run(
        ["npm", "run", "--silent", "report:upcoming", "--", "--days", "60", "--as-of", "2026-12-10", "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["days"] == 60
    assert payload["total_dates"] == 60
    assert payload["total_items"] > 0
    assert all(item["current_status"] != "current_confirmed_coptic_reader" for item in payload["items"])

    md_proc = subprocess.run(
        ["npm", "run", "--silent", "report:upcoming", "--", "--days", "60", "--as-of", "2026-12-10"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert md_proc.returncode == 0, md_proc.stderr
    assert "[ ] matches" in md_proc.stdout
    assert "[ ] differs: correct reading is ___" in md_proc.stdout
    assert "[ ] not in Reader" in md_proc.stdout

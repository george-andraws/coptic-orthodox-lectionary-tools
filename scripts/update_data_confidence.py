#!/usr/bin/env python3
"""Generate and verify the Data confidence section in README.md from committed package data."""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PACKAGE_DATA_DIR = ROOT / "packages" / "lectionary-data" / "data"
DEFAULT_README_PATH = ROOT / "README.md"

START_MARKER = "<!-- DATA_CONFIDENCE_START -->"
END_MARKER = "<!-- DATA_CONFIDENCE_END -->"
CONFIRMED_STATUS = "current_confirmed_coptic_reader"


def compute_counts(package_data_dir: Path = DEFAULT_PACKAGE_DATA_DIR) -> dict[str, Any]:
    rev_path = package_data_dir / "reverse_lectionary_index.jsonl"
    rev_rows = [json.loads(line) for line in rev_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    rev_counts = dict(sorted(Counter(str(r.get("current_status") or "") for r in rev_rows).items()))

    daily_dir = package_data_dir / "daily"
    daily_years: dict[str, dict[str, Any]] = {}
    for daily_file in sorted(daily_dir.glob("lectionary-*.json")):
        match = re.search(r"(\d{4})", daily_file.name)
        year = match.group(1) if match else daily_file.stem
        year_data = json.loads(daily_file.read_text(encoding="utf-8"))
        rows = [row for readings in year_data.values() for row in readings]
        daily_years[year] = {
            "total": len(rows),
            "by_status": dict(sorted(Counter(str(r.get("current_status") or "") for r in rows).items())),
        }

    return {
        "reverse_index": {"total": len(rev_rows), "by_status": rev_counts},
        "daily": daily_years,
    }


def render_section(counts: dict[str, Any]) -> str:
    rev = counts["reverse_index"]
    daily = counts["daily"]
    years = sorted(daily)

    all_statuses = sorted(
        set(rev["by_status"]) | {s for y in years for s in daily[y]["by_status"]},
        key=lambda s: (-rev["by_status"].get(s, 0), s),
    )

    lines = [
        START_MARKER,
        "## Data confidence",
        "",
        "Counts below are generated directly from `packages/lectionary-data/data/` and verified in CI (`npm run report:confidence -- --check`). See the [prioritized review queue](docs/review-queue/README.md) to work through unconfirmed items.",
        "",
        "### Daily Reader-confirmed coverage",
        "",
        "| Year | Total daily rows | Reader-confirmed (`current_confirmed_coptic_reader`) | Confirmed % |",
        "| --- | ---: | ---: | ---: |",
    ]
    total_daily = 0
    total_conf = 0
    for year in years:
        y_total = daily[year]["total"]
        y_conf = daily[year]["by_status"].get(CONFIRMED_STATUS, 0)
        total_daily += y_total
        total_conf += y_conf
        pct = (100.0 * y_conf / y_total) if y_total else 0.0
        lines.append(f"| {year} | {y_total:,} | {y_conf:,} | {pct:.2f}% |")
    all_pct = (100.0 * total_conf / total_daily) if total_daily else 0.0
    lines.append(f"| **2026–2028 total** | **{total_daily:,}** | **{total_conf:,}** | **{all_pct:.2f}%** |")

    lines.extend([
        "",
        "### Counts by `current_status`",
        "",
        "| `current_status` | Reverse index | " + " | ".join(f"Daily {y}" for y in years) + " |",
        "| --- | ---: | " + " | ".join("---:" for _ in years) + " |",
    ])
    for status in all_statuses:
        rev_val = rev["by_status"].get(status, 0)
        daily_vals = " | ".join(f"{daily[y]['by_status'].get(status, 0):,}" for y in years)
        lines.append(f"| `{status}` | {rev_val:,} | {daily_vals} |")
    daily_totals = " | ".join(f"**{daily[y]['total']:,}**" for y in years)
    lines.append(f"| **Total** | **{rev['total']:,}** | {daily_totals} |")
    lines.append(END_MARKER)
    return "\n".join(lines)


def update_readme_text(readme_text: str, rendered_block: str) -> str:
    pattern = re.compile(
        re.escape(START_MARKER) + r".*?" + re.escape(END_MARKER),
        re.DOTALL,
    )
    if pattern.search(readme_text):
        return pattern.sub(lambda _match: rendered_block, readme_text, count=1)

    anchor = "\n## Tests\n"
    if anchor in readme_text:
        return readme_text.replace(anchor, f"\n{rendered_block}\n{anchor}", 1)

    return readme_text.rstrip() + "\n\n" + rendered_block + "\n"


def check_readme(
    readme_path: Path = DEFAULT_README_PATH,
    package_data_dir: Path = DEFAULT_PACKAGE_DATA_DIR,
) -> tuple[bool, str]:
    readme_text = readme_path.read_text(encoding="utf-8")
    expected_block = render_section(compute_counts(package_data_dir))
    match = re.search(
        re.escape(START_MARKER) + r".*?" + re.escape(END_MARKER),
        readme_text,
        re.DOTALL,
    )
    if not match:
        return False, f"{readme_path} is missing {START_MARKER} ... {END_MARKER}; run `npm run report:confidence -- --write`."
    if match.group(0) != expected_block:
        return False, f"{readme_path} Data confidence section is out of date; run `npm run report:confidence -- --write`."
    return True, "README.md Data confidence section matches committed package data."


def validate_quality_ratchet(actual: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """Return failure messages if status counts regress or diverge from baseline."""
    errors: list[str] = []
    reason = baseline.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        errors.append("tests/quality_baseline.json must include a non-empty 'reason' string.")

    confirmed_statuses = set(baseline.get("confirmed_statuses") or [CONFIRMED_STATUS])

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Update or verify README.md Data confidence section.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="Update README.md in place.")
    group.add_argument("--check", action="store_true", help="Verify README.md matches committed package data.")
    parser.add_argument("--readme", type=Path, default=DEFAULT_README_PATH)
    parser.add_argument("--package-data-dir", type=Path, default=DEFAULT_PACKAGE_DATA_DIR)
    args = parser.parse_args(argv)

    if args.write:
        rendered = render_section(compute_counts(args.package_data_dir))
        current = args.readme.read_text(encoding="utf-8")
        updated = update_readme_text(current, rendered)
        args.readme.write_text(updated, encoding="utf-8")
        print(f"Updated {args.readme}")
        return 0

    ok, message = check_readme(args.readme, args.package_data_dir)
    if ok:
        print(message)
        return 0
    print(f"ERROR: {message}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

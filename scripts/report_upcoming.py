#!/usr/bin/env python3
"""Print a side-by-side Coptic Reader checklist of non-confirmed readings in the next N days."""
from __future__ import annotations

import argparse
import datetime
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_review_queue import (
    DEFAULT_PACKAGE_DATA_DIR,
    format_service_and_hour,
    gregorian_to_coptic_label,
)


def collect_upcoming_readings(
    *,
    days: int = 60,
    as_of: str | None = None,
    package_data_dir: Path = DEFAULT_PACKAGE_DATA_DIR,
) -> dict[str, Any]:
    """Return non-confirmed readings scheduled in [as_of, as_of + days)."""
    if days < 1:
        raise ValueError("--days must be at least 1")
    start_date = datetime.date.fromisoformat(as_of) if as_of else datetime.date.today()
    end_date = start_date + datetime.timedelta(days=days)
    start_iso = start_date.isoformat()
    end_iso = end_date.isoformat()

    daily_dir = package_data_dir / "daily"
    daily_files = sorted(daily_dir.glob("lectionary-*.json"))
    if not daily_files:
        raise FileNotFoundError(f"No daily files found in {daily_dir}")

    items: list[dict[str, Any]] = []
    dates_with_items: set[str] = set()
    years_needed = set(range(start_date.year, end_date.year + 1))

    for daily_file in daily_files:
        year_data = json.loads(daily_file.read_text(encoding="utf-8"))
        for civil_date, readings in sorted(year_data.items()):
            year_int = int(civil_date[:4])
            if year_int not in years_needed:
                continue
            if not (start_iso <= civil_date < end_iso):
                continue
            for row in readings:
                status = str(row.get("current_status") or "")
                if status == "current_confirmed_coptic_reader":
                    continue
                dates_with_items.add(civil_date)
                items.append({
                    "civil_date": civil_date,
                    "coptic_date": gregorian_to_coptic_label(civil_date),
                    "occasion": str(row.get("occasion") or row.get("display_label") or ""),
                    "service_and_hour": format_service_and_hour(row),
                    "reading_order": row.get("reading_order"),
                    "slot": str(row.get("slot") or ""),
                    "display_ref": str(row.get("display_ref") or ""),
                    "canonical_mt_ref": str(row.get("canonical_mt_ref") or ""),
                    "canonical_lxx_ref": str(row.get("canonical_lxx_ref") or ""),
                    "current_status": status,
                    "source_family": str(row.get("source_family") or ""),
                    "identity_key": str(row.get("identity_key") or ""),
                })

    items.sort(
        key=lambda item: (
            item["civil_date"],
            item["reading_order"] if isinstance(item["reading_order"], int) else 9999,
            item["service_and_hour"],
            item["slot"],
        )
    )
    return {
        "as_of": start_iso,
        "end_exclusive": end_iso,
        "days": days,
        "total_items": len(items),
        "total_dates": len(dates_with_items),
        "items": items,
    }


def format_checklist(report: dict[str, Any]) -> str:
    """Render a printable Markdown checklist grouped by civil date and service."""
    lines: list[str] = [
        f"# Upcoming Unconfirmed Readings Checklist ({report['as_of']} to < {report['end_exclusive']}, {report['days']} days)",
        "",
        f"Total non-confirmed readings: **{report['total_items']}** across **{report['total_dates']}** day(s).",
        "Check each reading side by side against the Coptic Reader app.",
        "",
    ]
    if not report["items"]:
        lines.append("_No non-confirmed readings in this window._")
        return "\n".join(lines) + "\n"

    by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in report["items"]:
        by_date[item["civil_date"]].append(item)

    for civil_date in sorted(by_date):
        day_items = by_date[civil_date]
        coptic_label = day_items[0]["coptic_date"]
        occasions = "; ".join(dict.fromkeys(i["occasion"] for i in day_items if i["occasion"]))
        lines.append(f"## {civil_date} ({coptic_label}) — {occasions}")
        lines.append("")

        by_service: dict[str, list[dict[str, Any]]] = defaultdict(list)
        service_order: list[str] = []
        for item in day_items:
            svc = item["service_and_hour"] or "(unspecified service)"
            if svc not in by_service:
                service_order.append(svc)
            by_service[svc].append(item)

        for svc in service_order:
            lines.append(f"### {svc}")
            lines.append("")
            for item in by_service[svc]:
                ref = item["display_ref"] or item["canonical_mt_ref"]
                coord_parts = []
                if item["canonical_mt_ref"] and item["canonical_mt_ref"] not in ref:
                    coord_parts.append(f"MT `{item['canonical_mt_ref']}`")
                if (
                    item["canonical_lxx_ref"]
                    and item["canonical_lxx_ref"] != item["canonical_mt_ref"]
                    and item["canonical_lxx_ref"] not in ref
                ):
                    coord_parts.append(f"LXX `{item['canonical_lxx_ref']}`")
                coord_suffix = f" ({', '.join(coord_parts)})" if coord_parts else ""
                lines.append(
                    f"- **{item['slot']}**: {ref}{coord_suffix}  "
                    f"[`{item['current_status']}` | `{item['source_family']}` | `{item['identity_key']}`]"
                )
                lines.append("  - [ ] matches  |  [ ] differs: correct reading is ___  |  [ ] not in Reader")
            lines.append("")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print a side-by-side Coptic Reader checklist for the next N days.")
    parser.add_argument("--days", type=int, default=60, help="Number of days starting from --as-of (default: 60).")
    parser.add_argument("--as-of", default=None, help="Anchor ISO date YYYY-MM-DD (default: today).")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of printable Markdown.")
    args = parser.parse_args(argv)

    try:
        report = collect_upcoming_readings(days=args.days, as_of=args.as_of)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    try:
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(format_checklist(report), end="")
    except BrokenPipeError:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

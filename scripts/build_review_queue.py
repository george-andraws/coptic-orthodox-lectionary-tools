#!/usr/bin/env python3
"""Build a date-ordered, action-grouped review queue from the committed 1.3.13 package."""
from __future__ import annotations

import argparse
import csv
import datetime
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from convertdate import coptic

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import source_paths
from scripts.verify_package_integrity import is_removed_projection_row

DEFAULT_PACKAGE_DATA_DIR = ROOT / "packages" / "lectionary-data" / "data"
DEFAULT_OUT_DIR = ROOT / "docs" / "review-queue"
DEFAULT_OPEN_QUESTIONS_PATH = ROOT / "open_questions_for_george.md"

COPTIC_MONTHS = (
    "Tout",
    "Baba",
    "Hatour",
    "Kiahk",
    "Toba",
    "Amshir",
    "Baramhat",
    "Baramouda",
    "Bashans",
    "Paona",
    "Abib",
    "Mesra",
    "Nasie",
)

ACTION_ORDER = (
    "resolve_psalm_equivalence",
    "settle_source_conflict",
    "answer_open_question",
    "check_in_coptic_reader",
)

ACTION_LABELS = {
    "resolve_psalm_equivalence": "Resolve Psalm numbering equivalence",
    "settle_source_conflict": "Settle a source conflict",
    "answer_open_question": "Answer an open question",
    "check_in_coptic_reader": "Check in Coptic Reader",
}

CSV_COLUMNS = [
    "action_type",
    "next_civil_date",
    "all_civil_dates",
    "coptic_date",
    "occasion",
    "service_and_hour",
    "slot",
    "reference_mt",
    "reference_lxx",
    "display_ref",
    "current_status",
    "source_family",
    "source_locator",
    "evidence_paths",
    "open_question_ref",
    "question_for_owner",
]

EVIDENCE_PATH_RE = re.compile(r"(?:sources|out/sources|out/data|docs|repairs)/[^\s;,'\"\)\(\[\]\\]+")

EXCLUDED_REVERSE_STATUSES = frozenset({
    "current_confirmed_coptic_reader",
    "current_confirmed_by_fixture_equivalence",
    "historical_witness",
    "historical_candidate_removed",
})

# Reconciled status of every top-level item in root open_questions_for_george.md (plus audit_artifacts note).
OPEN_QUESTIONS_RECONCILIATION: list[dict[str, str]] = [
    {
        "item": "Q1",
        "topic": "Pascha eve display names (Coptic 'Eve of Tuesday' vs civil 'Monday night')",
        "state": "Implemented default (open for override)",
        "citation": "1.3.7 H3 / 1.3.8 L4 (`docs/history/LECTIONARY_1_3_7_RELEASE.md`, `docs/LECTIONARY_1_3_8_RELEASE.md`)",
        "notes": "Uses Coptic eve labels while retaining civil-evening identifiers.",
    },
    {
        "item": "Q2",
        "topic": "Normalize 'Epiphany' and 'Christmas Fast' in display labels vs raw",
        "state": "Implemented default (open for override)",
        "citation": "1.3.7 K6 (`docs/history/LECTIONARY_1_3_7_RELEASE.md`)",
        "notes": "Normalized display labels (`Theophany`, `Nativity Fast`) added; raw labels preserved.",
    },
    {
        "item": "Q3",
        "topic": "Kiahk 23 Matins Gospel: Matt 12:1-8 or Matt 17:1-9",
        "state": "Answered in 1.3.7",
        "citation": "1.3.7 R2 (`docs/history/LECTIONARY_1_3_7_RELEASE.md`, `CHANGELOG.md`)",
        "notes": "Coptic Reader weekday table confirmed Matt 12:1-8 (and Sunday Jan 2, 2028 Mark 3:28-35).",
    },
    {
        "item": "Q4",
        "topic": "Displaced feasts (R3): drop from authoring or show as 'assigned in annual Katameros'",
        "state": "Open",
        "citation": "1.3.7 R3 (`open_questions_for_george.md`)",
        "notes": "Descriptive seasonal-overlap metadata retained without deleting annual assignments.",
    },
    {
        "item": "Q5",
        "topic": "Promote on printed Pascha-book evidence alone (Gal 3:1-6, Gal 6:14-18, Isa 19:19-25) or Reader only",
        "state": "Partially resolved (Isa 19:19-25 still open)",
        "citation": "1.3.7 H7 (`docs/history/LECTIONARY_1_3_7_RELEASE.md`, `open_questions_for_george.md`)",
        "notes": "Gal 6:14-18 confirmed in Reader; Gal 3:1-6 held historical; Isa 19:19-25 remains open.",
    },
    {
        "item": "Q-L1",
        "topic": "Hator 11 Vespers Gospel: Matt 10:24-33 or Mark 14:3-9",
        "state": "Open",
        "citation": "1.3.8 L6 (`coptic-reader-check-sheet.md`, `open_questions_for_george.md`)",
        "notes": "Both witnesses carry conflict metadata; awaiting Coptic Reader check.",
    },
    {
        "item": "Q-L2",
        "topic": "Tout 23 Marian day set intended or copy of Tout 21",
        "state": "Open",
        "citation": "1.3.8 L8 (`coptic-reader-check-sheet.md`, `open_questions_for_george.md`)",
        "notes": "Preserved as-is without reading or Synaxarium change.",
    },
    {
        "item": "Q-L3",
        "topic": "Keep Tuesday of Pascha day hours out of Daily Readings until Coptic Reader confirms",
        "state": "Open",
        "citation": "1.3.8 L2 (`coptic-reader-check-sheet.md`, `open_questions_for_george.md`)",
        "notes": "6 suspect appointments held (`pending_coptic_reader_review`); broader Tuesday policy unanswered.",
    },
    {
        "item": "Q-T2",
        "topic": "Keep superseded provenance rows in consumer reverse index or move to separate file",
        "state": "Open",
        "citation": "1.3.8 T-L1 (`open_questions_for_george.md`)",
        "notes": "Superseded rows retained with `active: false, status: \"removed\"`.",
    },
    {
        "item": "Q-LK1",
        "topic": "Abib 26: St. Joseph's Gospels (Matt 2:13-23) or prophets' set (Matt 23:13-26)",
        "state": "Open",
        "citation": "1.3.8 LK1 (`open_questions_for_george.md`)",
        "notes": "All 6 rows carry `LK1_abib_26_conflicting_gospel_sets`; neither promoted.",
    },
    {
        "item": "Q-LK2",
        "topic": "Single month spelling convention in display labels",
        "state": "Implemented default (open for override)",
        "citation": "1.3.8 LK2 (`open_questions_for_george.md`)",
        "notes": "Follows Synaxarium catalog spellings (`Tout, Baba, Hatour, ...`).",
    },
    {
        "item": "T-L7 limitation",
        "topic": "Great Thursday Water Liturgy uses retained Reader locator (no copticchurch witness)",
        "state": "Retained source limitation",
        "citation": "1.3.8 T-L7 (`open_questions_for_george.md`)",
        "notes": "All 7 T-L7 appointments kept with source difference disclosed.",
    },
    {
        "item": "LK3 week 49",
        "topic": "Two inactive Exodus witnesses carry unresolved source week 49",
        "state": "Retained source limitation",
        "citation": "1.3.8 LK3 (`open_questions_for_george.md`)",
        "notes": "Inactive witnesses preserved with unresolved week-49 disclosure.",
    },
    {
        "item": "LK4 Tout 8",
        "topic": "Inactive Tout 8 Katameros Matt 23:13-36 endpoint difference",
        "state": "Retained source limitation",
        "citation": "1.3.8 LK4 (`open_questions_for_george.md`)",
        "notes": "Inactive witness endpoint difference retained on check sheet.",
    },
    {
        "item": "Q-LK3",
        "topic": "Do Coptic Reader Special captures count as Coptic Reader evidence for rite rows",
        "state": "Open",
        "citation": "1.3.8 L7 / LK7 (`open_questions_for_george.md`)",
        "notes": "Retained Special captures attached while preserving `current_public_or_local_reference`.",
    },
    {
        "item": "Q-TL6-EDITION",
        "topic": "Precise print editions for Saint Bishoy Agpeya and Palm Sunday PDF witnesses (11 rows)",
        "state": "Open",
        "citation": "1.3.8 LK7 (`open_questions_for_george.md`)",
        "notes": "11 rows await fresh Reader checks and exact print-edition identification.",
    },
    {
        "item": "Psalm 41:9 note",
        "topic": "Qualified retained Brenton locus vs generic chapter-only MT Psalm 41:9 proposal",
        "state": "Retained limitation (open)",
        "citation": "1.3.8 LK9 (`open_questions_for_george.md`)",
        "notes": "Qualified Brenton mapping preserved pending wider Psalm equivalence confirmation.",
    },
    {
        "item": "Audit P2 #1 (audit_artifacts)",
        "topic": "Great Thursday Eve Ninth Hour: Jer 9:6-10 vs Jer 9:7-11",
        "state": "Answered in 1.3.13",
        "citation": "1.3.13 PK-3 (`docs/releases/lectionary-data-1.3.13.md`, commit `077a477` / `ea34b90`)",
        "notes": "Reader confirmed Jer 9:7-11 (Brenton 9:6-10); API `24.9:6-10` retained as inactive witness.",
    },
]


def gregorian_to_coptic_label(iso_date: str) -> str:
    if not iso_date:
        return ""
    year, month, day = (int(part) for part in iso_date.split("-"))
    _, c_month, c_day = coptic.from_gregorian(year, month, day)
    return f"{COPTIC_MONTHS[c_month - 1]} {c_day}"


def format_service_and_hour(row: dict[str, Any]) -> str:
    section = str(row.get("service_section") or "").strip()
    hour = str(row.get("service_hour") or "").strip()
    if section and hour and hour.casefold() != section.casefold():
        return f"{section} / {hour}"
    return hour or section


def extract_evidence_paths(row: dict[str, Any], *, repo_root: Path = ROOT) -> list[str]:
    fields = (
        "source_locator",
        "source_disclosure",
        "source_file",
        "holy_week_review_evidence",
        "mark_followup_evidence",
        "kiahk23_review_evidence",
        "jeremiah_followup_json",
        "holy_week_continuation_json",
        "site_review_supplement_json",
        "final_site_review_json",
    )
    blob = " ".join(str(row.get(f) or "") for f in fields)
    found: list[str] = []
    seen: set[str] = set()
    for match in EVIDENCE_PATH_RE.findall(blob):
        raw_path = match.split(":", 1)[0].rstrip(".")
        canon = source_paths.canonical_relative(raw_path)
        if canon in seen:
            continue
        candidate = repo_root / canon
        if candidate.is_file():
            seen.add(canon)
            found.append(canon)
    return found


def classify_row(row: dict[str, Any]) -> tuple[str, str, str]:
    """Return (action_type, open_question_ref, question_for_owner) without deciding anything."""
    status = str(row.get("current_status") or "")
    occasion = str(row.get("occasion") or row.get("display_label") or "")
    service_hour = format_service_and_hour(row)
    slot = str(row.get("slot") or "")
    ref = str(row.get("display_ref") or row.get("canonical_mt_ref") or "")
    flags = json.dumps(row.get("metadata_review_flags") or "", ensure_ascii=False)
    mark_note = str(row.get("mark_followup_note") or "")
    holy_note = str(row.get("holy_week_review_note") or "")
    combined_notes = f"{flags} {mark_note} {holy_note}".casefold()

    if status == "pending_psalm_equivalence_unresolved":
        return (
            "resolve_psalm_equivalence",
            "Psalm numbering equivalence",
            f"Confirm exact Coptic Reader Psalm text and MT/LXX numbering equivalence for {occasion} ({service_hour}, {ref}).",
        )

    if "lk1_abib_26_conflicting_gospel_sets" in combined_notes:
        return (
            "settle_source_conflict",
            "Q-LK1 (open_questions_for_george.md)",
            f"Abib 26 Gospel conflict (St. Joseph's vs prophets' set): which set does Coptic Reader read for {service_hour} ({ref})?",
        )

    if "l6:" in combined_notes or ("hator 11" in occasion.casefold() and "vespers" in service_hour.casefold() and "gospel" in slot.casefold()):
        return (
            "settle_source_conflict",
            "Q-L1 (open_questions_for_george.md)",
            f"Hator 11 Vespers Gospel conflict (Matt 10:24-33 vs Mark 14:3-9): confirm Coptic Reader reading (currently {ref}).",
        )

    if "conflict" in combined_notes or "lk4_range_variant_no_endpoint_change" in combined_notes:
        return (
            "settle_source_conflict",
            "Source comparison conflict",
            f"Settle competing source witnesses for {occasion} {service_hour} {slot} ({ref}) in Coptic Reader.",
        )

    # Open questions not already captured as Psalm equivalence or source conflict
    if "tout 23" in occasion.casefold() and "gospel" in slot.casefold():
        return (
            "answer_open_question",
            "Q-L2 (open_questions_for_george.md)",
            f"Confirm in Coptic Reader whether Tout 23 {service_hour} {slot} ({ref}) is the intended reading set rather than a copy of Tout 21.",
        )

    if status == "pending_coptic_reader_review" and "tuesday" in occasion.casefold() and "eve" not in occasion.casefold():
        return (
            "answer_open_question",
            "Q-L3 (open_questions_for_george.md)",
            f"Check Tuesday of Pascha {service_hour} {slot} (held {ref}) in Coptic Reader and decide whether Tuesday day hours remain held or are replaced.",
        )

    if "l1:" in combined_notes or ("mesra 7" in occasion.casefold() and "mark 14:39" in ref.casefold()):
        return (
            "answer_open_question",
            "L1 (coptic-reader-check-sheet.md)",
            f"Confirm Coptic Reader Gospel for Mesra 7 Vespers (held malformed {ref} vs cycle Mark 14:3-9).",
        )

    if "isa 19:19-25" in ref.casefold():
        return (
            "answer_open_question",
            "Q5 (open_questions_for_george.md)",
            f"Confirm {occasion} {service_hour} {ref} in Coptic Reader (Q5 printed-evidence rule).",
        )

    if row.get("occasion_kind") == "special_service" or str(row.get("source_family") or "") in {
        "baptism",
        "church_consecration",
        "consecration",
        "daily_hours",
        "funeral",
        "liturgy_of_the_waters",
        "midnight_prayer",
        "myron_consecration",
        "optional_prayers",
        "palm_sunday",
        "unction_of_the_sick",
        "wedding_crowning",
    }:
        q_ref = "Q-LK3 / Q-TL6-EDITION (open_questions_for_george.md)"
        if "unverified_service_book" in mark_note.casefold():
            q_ref = "Q-TL6-EDITION (open_questions_for_george.md)"
        return (
            "answer_open_question",
            q_ref,
            f"Verify {occasion} ({service_hour}, {slot}: {ref}) in Coptic Reader / identify exact print edition and confirm rite policy.",
        )

    if status == "pending_coptic_reader_review":
        return (
            "check_in_coptic_reader",
            "Held pending Reader check",
            f"Verify {occasion} {service_hour} {slot} (currently held {ref}) against Coptic Reader.",
        )

    if status == "current_working_source_not_coptic_reader_checked":
        return (
            "check_in_coptic_reader",
            "",
            f"Check {occasion} {service_hour} {slot} ({ref}) in Coptic Reader (currently working source only).",
        )

    return (
        "check_in_coptic_reader",
        "",
        f"Verify {occasion} {service_hour} {slot} ({ref}) in Coptic Reader.",
    )


def _daily_collapse_key(row: dict[str, Any]) -> tuple[str, ...]:
    return (
        str(row.get("identity_key") or ""),
        str(row.get("occasion") or row.get("display_label") or ""),
        str(row.get("service_section") or ""),
        str(row.get("service_hour") or ""),
        str(row.get("slot") or ""),
        str(row.get("current_status") or ""),
        str(row.get("source_family") or ""),
    )


def _reverse_dedupe_key(row: dict[str, Any]) -> tuple[str, ...]:
    return (
        str(row.get("identity_key") or ""),
        str(row.get("source_family") or ""),
        str(row.get("service_section") or ""),
        str(row.get("service_hour") or ""),
        str(row.get("slot") or ""),
        str(row.get("current_status") or ""),
    )


def build_queue_rows(
    package_data_dir: Path = DEFAULT_PACKAGE_DATA_DIR,
    *,
    as_of: str | None = None,
    repo_root: Path = ROOT,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Build collapsed, date-ordered unconfirmed queue rows from committed package data."""
    as_of_date = as_of or datetime.date.today().isoformat()
    datetime.date.fromisoformat(as_of_date)

    daily_dir = package_data_dir / "daily"
    daily_files = sorted(daily_dir.glob("lectionary-*.json"))
    if not daily_files:
        raise FileNotFoundError(f"No daily files found in {daily_dir}")

    grouped_daily: dict[tuple[str, ...], dict[str, Any]] = {}
    represented_reverse_keys: set[tuple[str, ...]] = set()
    daily_counts_by_year: dict[str, dict[str, int]] = {}
    total_daily_occurrences = 0
    unconfirmed_daily_occurrences = 0

    for daily_file in daily_files:
        year_match = re.search(r"(\d{4})", daily_file.name)
        year_label = year_match.group(1) if year_match else daily_file.stem
        year_data = json.loads(daily_file.read_text(encoding="utf-8"))
        year_total = 0
        year_confirmed = 0
        for civil_date, readings in sorted(year_data.items()):
            for row in readings:
                year_total += 1
                total_daily_occurrences += 1
                status = str(row.get("current_status") or "")
                if status == "current_confirmed_coptic_reader":
                    year_confirmed += 1
                    continue
                unconfirmed_daily_occurrences += 1
                represented_reverse_keys.add(_reverse_dedupe_key(row))
                key = _daily_collapse_key(row)
                bucket = grouped_daily.get(key)
                if bucket is None:
                    bucket = {"row": row, "dates": []}
                    grouped_daily[key] = bucket
                bucket["dates"].append(civil_date)
        daily_counts_by_year[year_label] = {
            "total": year_total,
            "confirmed": year_confirmed,
            "unconfirmed": year_total - year_confirmed,
        }

    # Add unconfirmed active/pending reverse-only rows not represented in 2026-2028 daily output
    rev_path = package_data_dir / "reverse_lectionary_index.jsonl"
    rev_rows = [json.loads(line) for line in rev_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    reverse_only_rows: list[dict[str, Any]] = []
    for row in rev_rows:
        status = str(row.get("current_status") or "")
        if status in EXCLUDED_REVERSE_STATUSES or status.startswith("superseded"):
            continue
        if is_removed_projection_row(row) and status != "pending_coptic_reader_review":
            continue
        if _reverse_dedupe_key(row) in represented_reverse_keys:
            continue
        reverse_only_rows.append(row)

    dated_entries: list[tuple[tuple[int, str, str, str, str], dict[str, str]]] = []
    for bucket in grouped_daily.values():
        row = bucket["row"]
        dates = sorted(set(bucket["dates"]))
        upcoming = [d for d in dates if d >= as_of_date]
        next_date = upcoming[0] if upcoming else dates[0]
        bucket_rank = 0 if upcoming else 1
        action_type, q_ref, question = classify_row(row)
        evidence = extract_evidence_paths(row, repo_root=repo_root)
        occasion = str(row.get("occasion") or row.get("display_label") or "")
        service_hour = format_service_and_hour(row)
        slot = str(row.get("slot") or "")
        record = {
            "action_type": action_type,
            "next_civil_date": next_date,
            "all_civil_dates": "; ".join(dates),
            "coptic_date": gregorian_to_coptic_label(next_date),
            "occasion": occasion,
            "service_and_hour": service_hour,
            "slot": slot,
            "reference_mt": str(row.get("canonical_mt_ref") or ""),
            "reference_lxx": str(row.get("canonical_lxx_ref") or ""),
            "display_ref": str(row.get("display_ref") or ""),
            "current_status": str(row.get("current_status") or ""),
            "source_family": str(row.get("source_family") or ""),
            "source_locator": str(row.get("source_locator") or ""),
            "evidence_paths": "; ".join(evidence),
            "open_question_ref": q_ref,
            "question_for_owner": question,
        }
        sort_key = (bucket_rank, next_date, occasion, service_hour, slot)
        dated_entries.append((sort_key, record))

    dated_entries.sort(key=lambda item: item[0])

    undated_entries: list[tuple[tuple[str, str, str, str], dict[str, str]]] = []
    for row in reverse_only_rows:
        action_type, q_ref, question = classify_row(row)
        evidence = extract_evidence_paths(row, repo_root=repo_root)
        occasion = str(row.get("occasion") or row.get("display_label") or "")
        service_hour = format_service_and_hour(row)
        slot = str(row.get("slot") or "")
        coptic_label = str(row.get("coptic_date_key") or row.get("calendar_keys") or "")
        record = {
            "action_type": action_type,
            "next_civil_date": "",
            "all_civil_dates": "",
            "coptic_date": coptic_label,
            "occasion": occasion,
            "service_and_hour": service_hour,
            "slot": slot,
            "reference_mt": str(row.get("canonical_mt_ref") or ""),
            "reference_lxx": str(row.get("canonical_lxx_ref") or ""),
            "display_ref": str(row.get("display_ref") or ""),
            "current_status": str(row.get("current_status") or ""),
            "source_family": str(row.get("source_family") or ""),
            "source_locator": str(row.get("source_locator") or ""),
            "evidence_paths": "; ".join(evidence),
            "open_question_ref": q_ref,
            "question_for_owner": question,
        }
        sort_key = (action_type, occasion, service_hour, slot)
        undated_entries.append((sort_key, record))

    undated_entries.sort(key=lambda item: item[0])

    queue_rows = [item[1] for item in dated_entries] + [item[1] for item in undated_entries]
    stats = {
        "as_of": as_of_date,
        "total_queue_rows": len(queue_rows),
        "dated_collapsed_rows": len(dated_entries),
        "undated_reverse_only_rows": len(undated_entries),
        "total_daily_occurrences": total_daily_occurrences,
        "unconfirmed_daily_occurrences": unconfirmed_daily_occurrences,
        "daily_counts_by_year": daily_counts_by_year,
        "action_counts": dict(Counter(r["action_type"] for r in queue_rows)),
        "dated_action_counts": dict(Counter(item[1]["action_type"] for item in dated_entries)),
        "status_counts": dict(Counter(r["current_status"] for r in queue_rows)),
    }
    return queue_rows, stats


def render_markdown(queue_rows: list[dict[str, str]], stats: dict[str, Any]) -> str:
    lines: list[str] = [
        "# Lectionary Review Queue",
        "",
        f"Generated from the committed package data (`packages/lectionary-data/data/`) as of **{stats['as_of']}**. "
        "Repeated daily occurrences across 2026–2028 are collapsed into one row carrying `next_civil_date` and `all_civil_dates`, "
        "followed by active/held reverse-index entries without 2026–2028 daily occurrences.",
        "",
        "Full machine-readable queue: [review_queue.csv](review_queue.csv)",
        "",
        "## Queue Sizes by Action Type",
        "",
        "| Action | Queue rows (total) | Dated 2026–2028 (collapsed) | Reverse-only / held |",
        "| --- | ---: | ---: | ---: |",
    ]
    for action in ACTION_ORDER:
        total = stats["action_counts"].get(action, 0)
        dated = stats["dated_action_counts"].get(action, 0)
        undated = total - dated
        lines.append(f"| `{action}` ({ACTION_LABELS[action]}) | {total} | {dated} | {undated} |")
    lines.append(
        f"| **Total** | **{stats['total_queue_rows']}** | **{stats['dated_collapsed_rows']}** | **{stats['undated_reverse_only_rows']}** |"
    )

    lines.extend([
        "",
        "## Queue Rows by Current Status",
        "",
        "| `current_status` | Queue rows |",
        "| --- | ---: |",
    ])
    for status, count in sorted(stats["status_counts"].items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append(f"| `{status}` | {count} |")

    lines.extend([
        "",
        "## Near-Term Priority Preview by Action Group",
        "",
    ])
    for action in ACTION_ORDER:
        group = [r for r in queue_rows if r["action_type"] == action]
        lines.append(f"### {ACTION_LABELS[action]} (`{action}`, {len(group)} rows)")
        lines.append("")
        if not group:
            lines.append("_No items._")
            lines.append("")
            continue
        preview = group[:15]
        lines.append("| Next date | Coptic date | Occasion | Service / Hour | Slot | Reference | Status | Question |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
        for r in preview:
            ref = r["display_ref"] or r["reference_mt"]
            lines.append(
                f"| {r['next_civil_date'] or '(undated)'} | {r['coptic_date']} | {r['occasion']} | "
                f"{r['service_and_hour']} | {r['slot']} | {ref} | `{r['current_status']}` | {r['question_for_owner']} |"
            )
        if len(group) > len(preview):
            lines.append("")
            lines.append(f"_Showing first {len(preview)} of {len(group)} rows; see [review_queue.csv](review_queue.csv) for all rows._")
        lines.append("")

    lines.extend([
        "## Open Questions Reconciliation (`open_questions_for_george.md`)",
        "",
        "Root `open_questions_for_george.md` retains 16 top-level items (13 `Q*` items and 3 retained source-limitation bullets) plus a closing Psalm 41:9 note. "
        "The separate immutable design-layer log `audit_artifacts/open_questions_for_george.md` includes older June 2026 design-layer residue (its P2 #1 `Jer 9:6-10` vs `9:7-11` item was subsequently answered in 1.3.13). "
        "Nothing below alters historical files.",
        "",
        "| Item | Topic | Reconciliation state | Citation | Notes |",
        "| --- | --- | --- | --- | --- |",
    ])
    for entry in OPEN_QUESTIONS_RECONCILIATION:
        lines.append(
            f"| **{entry['item']}** | {entry['topic']} | {entry['state']} | {entry['citation']} | {entry['notes']} |"
        )
    lines.append("")
    return "\n".join(lines)


def write_review_queue(
    out_dir: Path = DEFAULT_OUT_DIR,
    *,
    package_data_dir: Path = DEFAULT_PACKAGE_DATA_DIR,
    as_of: str | None = None,
    repo_root: Path = ROOT,
) -> dict[str, Any]:
    queue_rows, stats = build_queue_rows(package_data_dir=package_data_dir, as_of=as_of, repo_root=repo_root)
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "review_queue.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(queue_rows)
    readme_path = out_dir / "README.md"
    readme_path.write_text(render_markdown(queue_rows, stats), encoding="utf-8")
    return {
        "readme_path": str(readme_path),
        "csv_path": str(csv_path),
        **stats,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate docs/review-queue/README.md and review_queue.csv from committed package data.")
    parser.add_argument("--as-of", default=None, help="Anchor ISO date YYYY-MM-DD for next_civil_date ordering (defaults to today).")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Output directory (default: docs/review-queue).")
    args = parser.parse_args(argv)

    summary = write_review_queue(out_dir=args.out_dir, as_of=args.as_of)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

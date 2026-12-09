#!/usr/bin/env python3
from __future__ import annotations

import csv
import json
import os
import re
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable, List, Optional

from convertdate import coptic

from passage_normalization import BOOK_ABBREV, canonicalize_text_ref, extract_text_ref_tokens, parse_passage, passage_reading_slot

WORK = Path(__file__).resolve().parent


def env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser() if value else default


def env_flag(name: str) -> bool:
    return os.environ.get(name, '').strip().lower() in {'1', 'true', 'yes', 'on'}


VAULT = Path.home() / 'Library/CloudStorage/GoogleDrive-georgeandraws@gmail.com/My Drive/HermesAI/obsidian-vault'
REF = VAULT / 'Hermes/04-Reference/Coptic Orthodox Lessons/References/Lectionary'
LOCAL = REF / 'Coptic Orthodox Lectionary Reference'
DISABLE_VAULT_PUBLISH = env_flag('LECTIONARY_DISABLE_VAULT_PUBLISH')
VAULT_DATA = env_path('LECTIONARY_VAULT_DATA', LOCAL / 'data')
WORK_OUT_DATA = env_path('LECTIONARY_WORK_OUT_DATA', WORK / 'out' / 'data')
# Primary outputs go straight to out/data; the former out4/ copy was a byte-for-byte duplicate.
OUT = env_path('LECTIONARY_CROSSWALK_OUT', WORK_OUT_DATA)
PASCHA_CSV = WORK_OUT_DATA / 'pascha_day_hour_index.csv'
PASCHA_JSONL = WORK_OUT_DATA / 'pascha_day_hour_index.jsonl'
PASCHA_SOURCE_TEXT_CSV = WORK_OUT_DATA / 'pascha_source_text_index.csv'
PASCHA_SOURCE_TEXT_JSONL = WORK_OUT_DATA / 'pascha_source_text_index.jsonl'
BRIGHT_CSV = WORK_OUT_DATA / 'bright_saturday_service_order.csv'
BRIGHT_JSONL = WORK_OUT_DATA / 'bright_saturday_service_order.jsonl'
PASCHA_FALLBACK_CSV = WORK / 'out2' / 'pascha_day_hour_index.csv'
PASCHA_FALLBACK_JSONL = WORK / 'out2' / 'pascha_day_hour_index.jsonl'
BRIGHT_FALLBACK_CSV = WORK / 'out_bright' / 'bright_saturday_service_order.csv'
BRIGHT_FALLBACK_JSONL = WORK / 'out_bright' / 'bright_saturday_service_order.jsonl'
OUT.mkdir(parents=True, exist_ok=True)
WORK_OUT_DATA.mkdir(parents=True, exist_ok=True)
if not DISABLE_VAULT_PUBLISH:
    VAULT_DATA.mkdir(parents=True, exist_ok=True)

BOOK_NAME_BY_ABBREV = {}
for name, abbrev in BOOK_ABBREV.items():
    BOOK_NAME_BY_ABBREV.setdefault(abbrev, name)
BOOK_NAME_BY_ABBREV['Ps'] = 'Psalms'
BOOK_NAME_BY_ABBREV['Wis'] = 'Wisdom of Solomon'

GOSPEL_BOOKS = {'Matt', 'Mark', 'Lk', 'Jn'}
COMPOSITE_PSALM_GOSPEL_SLOTS = {'psalmgospel', 'psalmandgospel'}


def compact_slot(value: str) -> str:
    return re.sub(r'[^a-z0-9]+', '', (value or '').casefold())


def slot_for_passage(original_slot: str, passage: str) -> str:
    parsed = parse_passage(passage)
    if compact_slot(original_slot) not in COMPOSITE_PSALM_GOSPEL_SLOTS:
        return passage_reading_slot(original_slot or '', parsed.book_abbrev if parsed else '')
    if parsed and parsed.book_abbrev == 'Ps':
        return 'Psalm'
    if parsed and parsed.book_abbrev in GOSPEL_BOOKS:
        return 'Gospel'
    return 'source_label_preserved'


LAQAN_PUBLIC_DAY_TITLES = {
    'epiphany_laqan': 'Theophany Liturgy of the Waters',
    'lakkan_covenant_thursday': 'Covenant Thursday Liturgy of the Waters',
    'apostles_feast_laqan': 'Apostles Feast Liturgy of the Waters',
}


def expand_bright_psalm_shorthand(reference: str) -> str:
    """Expand omitted Psalm book names only in the leading printed Psalm list.

    This is syntax preservation, not an MT/LXX conversion. The complete literal
    source reference remains untouched in the raw/source_ref cells.
    """
    psalms, separator, rest = reference.partition('+')
    if not re.match(r'^\s*(?:Ps\.?|Psalms?)\s+\d+:', psalms, re.I):
        return reference
    expanded = re.sub(r';\s*(?=\d+:\d+)', '; Psalms ', psalms)
    return expanded + separator + rest


def public_special_day_title(row: dict) -> str:
    """Keep the service family as the occasion, and name the feast in day_title.

    The site finder prefers day_title when it differs from the occasion. A
    machine key such as epiphany_laqan stays in calendar_key and is not a
    public feast name. Write Theophany, never Epiphany.
    """
    variant = row.get('service_variant') or ''
    return LAQAN_PUBLIC_DAY_TITLES.get(variant) or row.get('service_family') or ''


FIELDS = [
    'passage',
    'source_kind',
    'source_family',
    'source_table',
    'source_file',
    'source_row_id',
    'source_order',
    'source_token_order',
    'superseded_by_ref',
    'superseded_reason',
    'liturgical_place',
    'calendar_key',
    'gregorian_date',
    'coptic_date',
    'day_title',
    'service_day',
    'service_hour',
    'service_section',
    'reading_slot',
    'reading_type',
    'source_ref',
    'raw_ref',
    'normalized_ref',
    'normalized_segment',
    'book',
    'book_abbrev',
    'chapter_start',
    'verse_start',
    'chapter_end',
    'verse_end',
    'significance_note',
    'synaxarium_note',
    'url',
    'provenance',
]

SUMMARY_FIELDS = [
    'passage',
    'cycle_occurrences',
    'date_occurrences',
    'special_service_occurrences',
    'agpeya_occurrences',
    'pascha_occurrences',
    'pascha_source_text_occurrences',
    'bright_saturday_occurrences',
    'total_occurrences',
]


def read_csv(path: Path) -> List[dict]:
    if not path.exists():
        return []
    with path.open(newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, rows: Iterable[dict], fields: List[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore', lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def write_jsonl(path: Path, rows: Iterable[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8') as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')


def norm_passage(row: dict) -> str:
    p = row.get('normalized_segment') or row.get('matched_ref') or row.get('normalized_ref') or row.get('canonical_ref') or row.get('raw_ref') or ''
    p = re.sub(r'\s+', ' ', p).strip()
    return canonicalize_text_ref(p)


def norm_key(value: str) -> str:
    return re.sub(r'\s+', ' ', (value or '').strip()).casefold()


def pascha_day_passage_key(day: str, passage: str) -> tuple[str, str]:
    return (norm_key(day), canonicalize_text_ref(passage))


# Known Pascha source-text mis-extractions confirmed absent from the official
# Wednesday Pascha hours after checking the St. Mary Ottawa Pascha book. This
# exclusion list can grow as more source-text extraction errors are confirmed.
KNOWN_PASCHA_SOURCE_TEXT_MISEXTRACTIONS = {
    pascha_day_passage_key('Wednesday', 'Isa 48:1-6'),
}


def pascha_ref_correction_key(day: str, hour: str, slot: str, refs: str) -> tuple[str, str, str, str]:
    return (
        norm_key(day),
        norm_key(hour),
        norm_key(slot),
        re.sub(r'\s+', ' ', (refs or '').replace('—', '-').replace('–', '-').strip()).casefold(),
    )


def overlay_pascha_ref_corrections() -> dict:
    overlay = json.loads((WORK / 'sources' / 'lectionary_corrections.json').read_text(encoding='utf-8'))
    result = {}
    for correction in overlay['pascha_day_hour']:
        result[pascha_ref_correction_key(
            correction['day'], correction['hour'], correction['slot'], correction['expected_raw_ref']
        )] = {
            'refs': correction['corrected_ref'],
            'superseded_refs': [part.strip() for part in correction['expected_raw_ref'].split(';')
                                if part.strip() not in correction['corrected_ref']],
            'note': f"source_corrected_from_{correction['source_path']}:{correction['source_line']}",
        }
    return result


PASCHA_CURATED_REF_CORRECTIONS = {
    **overlay_pascha_ref_corrections(),
    pascha_ref_correction_key('Monday', 'First Hour', 'OT1', 'Gen 1:1-31; Gen 2:1-3'): {
        'refs': 'Gen 1:1-2:3',
        'superseded_refs': ['Gen 1:1-31', 'Gen 2:1-3'],
        'note': 'source_corrected_from_katameros_api_2026_06_18; live API returned Genesis ref 1:1-2:3 for Monday First Hour OT1',
    },
    pascha_ref_correction_key('Monday', 'Ninth Hour', 'OT1', 'Gen 2:15-25; Gen 3:1-24'): {
        'refs': 'Gen 2:15-3:24',
        'superseded_refs': ['Gen 2:15-25', 'Gen 3:1-24'],
        'note': 'source_corrected_from_katameros_api_2026_06_18; live API returned Genesis ref 2:15-3:24 for Monday Ninth Hour OT1',
    },
    pascha_ref_correction_key('Tuesday', 'First Hour', 'OT2', 'Job 23:2-17; Job 24:1-25'): {
        'refs': 'Job 23:2-24:25',
        'superseded_refs': ['Job 23:2-17', 'Job 24:1-25'],
        'note': 'source_corrected_from_katameros_api_2026_06_18; live API returned Job ref 23:2-24:25 for Tuesday First Hour OT2',
    },
    pascha_ref_correction_key('Tuesday Eve', 'Sixth Hour', 'OT1', 'Hos 4:15-19; Hos 5:1-7'): {
        'refs': 'Hos 4:15-5:7',
        'superseded_refs': ['Hos 4:15-19', 'Hos 5:1-7'],
        'note': 'source_corrected_from_katameros_api_2026_06_18; live API returned Hosea ref 4:15-5:7 for Eve of Pascha Tuesday Sixth Hour OT1',
    },
    pascha_ref_correction_key('Tuesday Eve', 'Ninth Hour', 'OT1', 'Hos 10:12-15; Hos 11:1-2'): {
        'refs': 'Hos 10:12-11:2',
        'superseded_refs': ['Hos 10:12-15', 'Hos 11:1-2'],
        'note': 'source_corrected_from_katameros_api_2026_06_18; live API returned Hosea ref 10:12-11:2 for Eve of Pascha Tuesday Ninth Hour OT1',
    },
    pascha_ref_correction_key('Tuesday Eve', 'Eleventh Hour', 'Psalm+Gospel', 'Ps 122:4; Mark 13:32-37; Mark 14:1-2'): {
        'refs': 'Ps 122:4; Mark 13:32-14:2',
        'superseded_refs': ['Mark 13:32-37', 'Mark 14:1-2'],
        'note': 'source_corrected_from_katameros_api_2026_06_18; live API returned Mark ref 13:32-14:2 for Eve of Pascha Tuesday Eleventh Hour Gospel',
    },
    pascha_ref_correction_key('Great Thursday', 'Third Hour', 'OT2', 'Wis 24:1-11'): {
        'refs': 'Sir 24:1-11',
        'note': 'source_corrected_from_katameros_api_2026_06_18; live API returned Sir 24:1-11',
    },
}


def apply_pascha_curated_ref_correction(row: dict) -> dict:
    key = pascha_ref_correction_key(
        row.get('day', ''),
        row.get('hour', ''),
        row.get('slot', ''),
        row.get('refs', ''),
    )
    correction = PASCHA_CURATED_REF_CORRECTIONS.get(key)
    if not correction:
        return row
    corrected = dict(row)
    corrected['_raw_refs'] = row.get('refs', '')
    corrected['_ref_correction_note'] = correction['note']
    corrected['refs'] = correction['refs']
    corrected['_superseded_refs'] = correction.get('superseded_refs', [])
    return corrected


def display_path(path: Path) -> str:
    try:
        return str(path.relative_to(WORK))
    except ValueError:
        return str(path)


def sample_pascha_row(row: dict, passage: str, **extra: object) -> dict:
    sample = {
        'day': row.get('day', ''),
        'hour': row.get('hour', ''),
        'reading_type': row.get('reading_type', ''),
        'raw_ref': row.get('raw_ref', ''),
        'normalized_ref': row.get('normalized_ref', ''),
        'passage': passage,
        'source_line': row.get('source_line', ''),
        'source_page': row.get('source_page', ''),
    }
    sample.update(extra)
    return sample


def coptic_date_for(gregorian_date: str) -> str:
    if not gregorian_date:
        return ''
    try:
        y, m, d = map(int, gregorian_date.split('-'))
        cy, cm, cd = coptic.from_gregorian(y, m, d)
        return f'{cy}-{cm:02d}-{cd:02d}'
    except Exception:
        return ''


def passage_fields(passage: str) -> dict:
    parsed = parse_passage(passage)
    if not parsed or not parsed.parts:
        return {
            'book': '',
            'book_abbrev': '',
            'chapter_start': '',
            'verse_start': '',
            'chapter_end': '',
            'verse_end': '',
        }
    first = parsed.parts[0]
    last = parsed.parts[-1]
    return {
        'book': BOOK_NAME_BY_ABBREV.get(parsed.book_abbrev, ''),
        'book_abbrev': parsed.book_abbrev,
        'chapter_start': first.chapter_start,
        'verse_start': first.verse_start if first.verse_start is not None else '',
        'chapter_end': last.chapter_end,
        'verse_end': last.verse_end if last.verse_end is not None else '',
    }


def passages_overlap(left: str, right: str) -> bool:
    left_parsed = parse_passage(canonicalize_text_ref(left))
    right_parsed = parse_passage(canonicalize_text_ref(right))
    if not left_parsed or not right_parsed:
        return False
    if left_parsed.book_abbrev != right_parsed.book_abbrev:
        return False
    for left_part in left_parsed.parts:
        left_start = (left_part.chapter_start, left_part.verse_start or 0)
        left_end = (left_part.chapter_end, left_part.verse_end or 10**6)
        for right_part in right_parsed.parts:
            right_start = (right_part.chapter_start, right_part.verse_start or 0)
            right_end = (right_part.chapter_end, right_part.verse_end or 10**6)
            if left_start <= right_end and right_start <= left_end:
                return True
    return False


def add_row(rows: List[dict], summary_counts: dict[str, Counter], passage: str, source_kind: str, **kwargs) -> None:
    passage = canonicalize_text_ref(passage)
    if not passage:
        return
    base = {field: '' for field in FIELDS}
    base.update({
        'passage': passage,
        'source_kind': source_kind,
        'normalized_segment': passage,
    })
    base.update(passage_fields(passage))
    base.update({k: '' if v is None else v for k, v in kwargs.items()})
    base['reading_slot'] = slot_for_passage(base['reading_slot'], passage)
    rows.append(base)
    summary_counts[passage][source_kind] += 1


def project_no_service_history(raw_rows: list[dict]) -> list[dict]:
    """Separate archive lane; never feed these witnesses to the current index."""
    import no_service_history
    return no_service_history.project_rows(raw_rows, FIELDS, coptic_date_for)


def displaced_date_history(raw_rows: list[dict], current_rows: list[dict]) -> list[dict]:
    """Retain displaced dated Annunciation evidence, never as an undated rule."""
    dates = {r['gregorian_date'] for r in current_rows if r.get('source') in {
        'Coptic Reader verified calendar boundary', 'generated current-date overlay from local Holy Week source'}}
    return [dict(r, historical_source_row_id=i, superseded_reason='calendar_context_displaced')
            for i, r in enumerate(raw_rows, 1) if r['gregorian_date'] in dates and r.get('day_title') == 'Annunciation']


from sunday_consumer_contracts import STATE_FIELDS as CONSUMER_STATE_FIELDS, bind_context


def date_source_transport(row: dict, sunday_oracle: dict | None = None) -> dict:
    """Existing provenance CSV cell is the lossless transport, not a new schema."""
    import jonah_fast_source_supplements as jonah
    jonah_transport = jonah.transport_for(row)
    if 'jonah_source' in jonah_transport:
        jonah.expected_source(jonah_transport['jonah_source'])
        return jonah_transport
    state = {k: row[k] for k in CONSUMER_STATE_FIELDS if k in row and row[k] not in (None, '')}
    result: dict = {'state': state} if state else {}
    import ordinary_correction_transport as ordinary_disclosure
    result.update(ordinary_disclosure.transport_for_index(row))
    if row.get('source') != 'Coptic Reader source-qualified Sunday policy':
        return result
    warning = row.get('normalization_warning', '')
    match = re.search(r'Sunday selection (\w+):(\d+);', warning)
    if not match or row.get('correction_source') != 'sources/coptic-reader/sunday-qualified-2026-10-07/accepted-oracle.json':
        raise RuntimeError('Unqualified Sunday consumer provenance')
    if sunday_oracle is None:
        from calendar_resolution import load_sunday_evidence
        sunday_oracle = load_sunday_evidence()
    table_id = match[1] + '-' + match[2]
    table = next((t for t in sunday_oracle['tables'] if t['id'] == table_id), None)
    result.update(source=row['source'], correction_source=row['correction_source'],
                  normalization_warning=warning, table_id=table_id,
                  existing_numeric_source_ref=row.get('source_raw_refs') or row.get('raw_ref', ''),
                  evidenceLocator=row.get('evidenceLocator') or row['correction_source'],
                  source_capture_date=table['date'] if table else '',
                  normalization_state='HELD' if row.get('reading_type') == 'Psalm' else 'source_qualified')
    if table:
        matches = [(doc, block) for doc in table['documents']
                   if doc['label'].split('-')[0] == row.get('service_section')
                   for block in doc['assigned_blocks']
                   if (block['printed_ref'].startswith('Psalms ') if row.get('reading_type') == 'Psalm'
                       else canonicalize_text_ref(block['printed_ref']) == norm_passage(row))]
        if len(matches) != 1:
            raise RuntimeError('Sunday source slot/context does not qualify a literal block')
        doc, block = matches[0]
        result.update(source_block=block, source_document_sha256=doc['textSha256'],
                      source_document_path=str(Path(row['correction_source']).parent / doc['textPath']),
                      evidenceLocator=f"{Path(row['correction_source']).parent / doc['textPath']}:lines {block['line_start']}-{block['line_end']}")
    return result


def project_date_rows(date_rows: list[dict]) -> list[dict]:
    """Project source-qualified date rows without renumbering legacy source IDs."""
    policy = json.loads((WORK / "sources/lectionary_corrections.json").read_text())
    rules = policy.get("recurring_date_supplements", [])
    rows = []
    summary_counts = defaultdict(Counter)
    idx = 0
    sunday_oracle = None
    if any(r.get('source') == 'Coptic Reader source-qualified Sunday policy' for r in date_rows):
        from calendar_resolution import load_sunday_evidence
        sunday_oracle = load_sunday_evidence()
    for row in date_rows:
        transport = date_source_transport(row, sunday_oracle)
        jonah_source = transport.get('jonah_source')
        sunday = row.get('source') == 'Coptic Reader source-qualified Sunday policy'
        passage = norm_passage(row)
        g = row.get('gregorian_date') or ''
        resolved_pascha = bool(row.get('source_occasion'))
        reader_supplement = row.get('source') == 'Coptic Reader verified recurring supplement'
        boundary = row.get('source') == 'Coptic Reader verified calendar boundary'
        if not reader_supplement and not boundary and not row.get('superseded_reason'):
            idx += 1
        rule = next((r for r in rules if r['evidence'] == row.get('correction_source')), {})
        if reader_supplement and not rule:
            raise RuntimeError('Unqualified Reader crosswalk source')
        source_id = rule.get('source_id', '')
        source_row_id = (f"jonah:{g}:{jonah_source['source_order']}" if jonah_source else
                         f"{source_id}:{g}:{row['source_slot']}" if reader_supplement else
                         f"boundary:{row['correction_source']}:{g}:{row['source_order']}" if boundary else
                         row.get('historical_source_row_id') or idx)
        previous_count = len(rows)
        add_row(
            rows,
            summary_counts,
            passage,
            jonah_source['source_kind'] if jonah_source else ('pascha_day_hour' if resolved_pascha else 'copticchurch_date'),
            source_family=jonah_source['source_family'] if jonah_source else ('coptic_reader_verified_sunday_policy' if sunday else ('coptic_reader_verified_calendar_boundary' if boundary else ('coptic_reader_verified_supplement' if reader_supplement else ('holy_pascha_curated_day_hour' if resolved_pascha else 'ordinary_date_resolved')))),
            source_table='copticchurch_date_readings_2020_2035',
            source_file=jonah_source['source_evidence'] if jonah_source else (row['correction_source'] if reader_supplement or boundary or sunday else ('out/data/pascha_day_hour_index.csv' if resolved_pascha else 'cache/copticchurch_html')),
            source_row_id=source_row_id,
            source_order=row.get('source_order') or idx,
            source_token_order=transport['token_order'] if jonah_source else 1,
            liturgical_place=(f"{row['day_title']} (superseded date {g})" if row.get('superseded_reason') == 'calendar_context_displaced' else row.get('day_title') or ''),
            calendar_key=row.get('day_title') or '',
            gregorian_date=g,
            coptic_date=coptic_date_for(g),
            day_title=row.get('day_title') or '',
            service_day=row.get('day_title') or '',
            service_hour=row.get('service_section') if row.get('source_occasion') else '',
            service_section=row.get('service_section') or '',
            reading_slot=row.get('source_slot') or (row['reading_type'] if jonah_source else ''),
            reading_type=row.get('reading_type') or '',
            source_ref=jonah_source['printed_ref'] if jonah_source else ((row.get('raw_ref') if (reader_supplement and not rule.get('legacy_projection_compatible')) or boundary else row.get('matched_ref')) or row.get('raw_ref') or ''),
            raw_ref=row.get('raw_ref') or '',
            normalized_ref=row.get('matched_ref') or '',
            superseded_reason=row.get('superseded_reason') or '',
            significance_note=row.get('service_section') or row.get('reading_type') or '',
            url=row.get('url') or '',
            provenance='; '.join(filter(None, [row.get('source') or 'copticchurch.net daily scrape', row.get('normalization_warning') if (reader_supplement and not rule.get('legacy_projection_compatible')) or boundary else '', row.get('canonicalization_note') if boundary else ''])),
        )
        if transport and len(rows) > previous_count:
            if sunday:
                bind_context(rows[-1], transport)
            rows[-1]['provenance'] = json.dumps({'consumer_source_transport': transport,
                'legacy_provenance': rows[-1]['provenance']}, ensure_ascii=False, sort_keys=True)

    return rows


def project_bright_rows(bright_rows: list[dict], bright_source: Path) -> list[dict]:
    """Real raw crosswalk creation, with four evidence-bound coordinate holds."""
    from bright_saturday_composite_supplements import reconcile_bright_composite_rows
    rows = []
    counts = defaultdict(Counter)
    for idx, row in enumerate(bright_rows, 1):
        for order, token in enumerate(extract_text_ref_tokens(expand_bright_psalm_shorthand(row.get('reference', ''))), 1):
            passage = canonicalize_text_ref(token)
            slot = slot_for_passage(row.get('reading_name') or '', passage)
            add_row(rows, counts, passage, 'bright_saturday_service_order',
                    source_family='bright_saturday', source_table='bright_saturday_service_order',
                    source_file=display_path(bright_source) if bright_source.exists() else '',
                    source_row_id=idx, source_order=idx, source_token_order=order,
                    liturgical_place=row.get('section') or row.get('subsection') or 'Bright Saturday',
                    calendar_key=f"Bright Saturday | {row.get('subsection','') or row.get('section','')}",
                    day_title='Bright Saturday', service_day='Bright Saturday',
                    service_section=row.get('subsection') or row.get('section') or '',
                    reading_slot=slot, reading_type=slot,
                    source_ref=row.get('reference') or token, raw_ref=row.get('reference') or '',
                    normalized_ref=passage, significance_note=row.get('notes') or '',
                    provenance='bright_saturday_service_order')
    return reconcile_bright_composite_rows(rows, bright_rows)


def load_covenant_thursday_source_rows() -> list[dict]:
    """Exact retained-source fragments, including deliberately unversed excerpts."""
    from covenant_thursday_source_supplements import load_covenant_thursday_rows
    return load_covenant_thursday_rows()


def main() -> None:
    cycle_rows = read_csv(WORK_OUT_DATA / 'katameros_cycle_passage_index.csv')
    current_date_index = WORK_OUT_DATA / 'copticchurch_passage_index_current_2020_2035.csv'
    date_rows = read_csv(current_date_index if current_date_index.exists() else WORK_OUT_DATA / 'copticchurch_passage_index_2020_2035.csv')
    special_rows = read_csv(WORK_OUT_DATA / 'special_service_passage_index.csv')
    agpeya_rows = read_csv(WORK_OUT_DATA / 'agpeya_passage_index.csv')
    pascha_source = PASCHA_CSV if PASCHA_CSV.exists() else PASCHA_FALLBACK_CSV
    pascha_jsonl_source = PASCHA_JSONL if PASCHA_JSONL.exists() else PASCHA_FALLBACK_JSONL
    # out_bright retains the pre-reconciliation historical table. It is not an
    # interchangeable current source if the canonical artifacts go missing.
    bright_source = BRIGHT_CSV
    bright_jsonl_source = BRIGHT_JSONL
    if not bright_source.is_file() or not bright_jsonl_source.is_file():
        raise FileNotFoundError('Current Bright Saturday CSV/JSONL required; rebuild paired exports before crosswalk')
    pascha_rows = read_csv(pascha_source)
    pascha_source_text_rows = read_csv(PASCHA_SOURCE_TEXT_CSV)
    bright_rows = read_csv(bright_source)

    rows: List[dict] = []
    summary_counts: dict[str, Counter] = defaultdict(Counter)

    for idx, row in enumerate(cycle_rows, 1):
        passage = norm_passage(row)
        source_type = row.get('source_type') or row.get('cycle') or ''
        service_day = row.get('day_name') or row.get('day_key') or ''
        liturgical_place = service_day if source_type == 'annual fixed Coptic day' and service_day else source_type
        add_row(
            rows,
            summary_counts,
            passage,
            'katameros_cycle',
            source_family='katameros_cycle',
            source_table=row.get('source_table') or '',
            source_file='sources/katameros-api/Core/KatamerosDatabase.db',
            source_row_id=idx,
            source_order=row.get('source_order') or idx,
            source_token_order=1,
            liturgical_place=liturgical_place,
            calendar_key=row.get('day_key') or '',
            coptic_date=f"{row.get('month_name','')} {row.get('day','')}",
            day_title=row.get('day_name') or '',
            service_day=service_day,
            service_section=row.get('service_section') or row.get('reading_slot') or '',
            reading_slot=row.get('reading_slot') or '',
            reading_type=row.get('source_table') or '',
            source_ref=row.get('normalized_segment') or row.get('canonical_segment') or row.get('normalized_ref') or row.get('raw_ref') or '',
            raw_ref=row.get('raw_ref') or '',
            normalized_ref=row.get('normalized_ref') or row.get('normalized_segment') or '',
            significance_note=row.get('season') or row.get('other') or row.get('day_name') or '',
            provenance=row.get('source') or 'katameros-api sqlite',
        )

    date_rows += displaced_date_history(read_csv(WORK_OUT_DATA / "copticchurch_passage_index_2020_2035.csv"), date_rows)
    projected_dates = project_date_rows(date_rows)
    # The current passage index intentionally omits these raw inactive witnesses.
    projected_dates.extend(project_no_service_history([
        row for row in read_csv(WORK_OUT_DATA / 'copticchurch_date_readings_2020_2035.csv')
        if row.get('superseded_reason') == 'coptic_reader_no_service']))
    rows.extend(projected_dates)
    for row in projected_dates:
        summary_counts[row["passage"]][row["source_kind"]] += 1

    for idx, row in enumerate(special_rows, 1):
        passage = norm_passage(row)
        add_row(
            rows,
            summary_counts,
            passage,
            'special_service',
            source_family=row.get('service_family') or 'special_service',
            source_table='special_service_passage_index',
            source_file='build_special_service_reference.py curated rows',
            source_row_id=idx,
            source_order=idx,
            source_token_order=1,
            liturgical_place=row.get('service_family') or 'special_service',
            calendar_key=row.get('service_variant') or '',
            day_title=public_special_day_title(row),
            service_day=row.get('service_family') or '',
            service_section=row.get('section') or '',
            reading_slot=row.get('section') or '',
            reading_type=row.get('reading_type') or '',
            source_ref=row.get('matched_ref') or row.get('canonical_ref') or row.get('raw_ref') or '',
            raw_ref=row.get('raw_ref') or '',
            normalized_ref=row.get('canonical_ref') or row.get('matched_ref') or '',
            significance_note=row.get('notes') or '',
            url=row.get('source_url') or row.get('source_page') or '',
            provenance=row.get('source_title') or 'curated special-service data',
        )

    for idx, row in enumerate(agpeya_rows, 1):
        passage = norm_passage(row)
        add_row(
            rows,
            summary_counts,
            passage,
            'agpeya',
            source_family=row.get('prayer_group') or 'agpeya',
            source_table='agpeya_passage_index',
            source_file='build_agpeya_reference.py curated rows',
            source_row_id=idx,
            source_order=idx,
            source_token_order=1,
            liturgical_place=row.get('prayer_group') or 'agpeya',
            calendar_key=row.get('prayer_key') or '',
            day_title=row.get('prayer_name') or row.get('prayer_key') or 'Agpeya',
            service_day=row.get('prayer_group') or 'Agpeya',
            service_hour=row.get('prayer_name') or row.get('prayer_key') or '',
            service_section=row.get('prayer_name') or row.get('prayer_key') or '',
            reading_slot=row.get('reading_type') or '',
            reading_type=row.get('reading_type') or '',
            source_ref=row.get('matched_ref') or row.get('canonical_ref') or row.get('raw_ref') or '',
            raw_ref=row.get('raw_ref') or '',
            normalized_ref=row.get('canonical_ref') or row.get('matched_ref') or '',
            significance_note=row.get('notes') or '',
            url=row.get('source_url') or row.get('source_page') or '',
            provenance=row.get('source_title') or 'curated Agpeya data',
        )

    pascha_day_hour_keys: set[tuple[str, str]] = set()
    pascha_day_hour_order_by_hour: dict[tuple[str, str], list[dict[str, object]]] = defaultdict(list)

    for idx, row in enumerate(pascha_rows, 1):
        corrected_row = apply_pascha_curated_ref_correction(row)
        source_refs = corrected_row.get('refs', '')
        raw_refs = corrected_row.get('_raw_refs') or row.get('raw_refs') or row.get('refs', '')
        correction_note = corrected_row.get('_ref_correction_note', '') or row.get('correction_source', '')
        significance_note = f"Pascha source={row.get('source','')}"
        if correction_note:
            significance_note = f"{significance_note}; {correction_note}"
        for token_order, token in enumerate(extract_text_ref_tokens(source_refs), 1):
            passage = canonicalize_text_ref(token)
            token_slot = slot_for_passage(row.get('slot') or '', passage)
            pascha_day_hour_keys.add(pascha_day_passage_key(row.get('day', ''), passage))
            pascha_day_hour_order_by_hour[(norm_key(row.get('day', '')), norm_key(row.get('hour', '')))].append({
                'passage': passage,
                'order': int(row.get('order') or idx),
                'slot': token_slot,
            })
            add_row(
                rows,
                summary_counts,
                passage,
                'pascha_day_hour',
                source_family='holy_pascha_curated_day_hour',
                source_table='pascha_day_hour_index',
                source_file=display_path(pascha_source) if pascha_source.exists() else '',
                source_row_id=idx,
                source_order=corrected_row.get('order') or idx,
                source_token_order=token_order,
                liturgical_place=row.get('day') or '',
                calendar_key=f"{row.get('day','')} | {row.get('hour','')}",
                day_title=row.get('day') or '',
                service_day=row.get('day') or '',
                service_hour=row.get('hour') or '',
                service_section=row.get('hour') or '',
                reading_slot=token_slot,
                reading_type=token_slot,
                source_ref=source_refs or token,
                raw_ref=raw_refs,
                normalized_ref=passage,
                significance_note=significance_note,
                provenance=row.get('source') or 'pascha_day_hour_index',
            )
        for superseded_order, superseded_ref in enumerate(corrected_row.get('_superseded_refs') or [], 1):
            passage = canonicalize_text_ref(superseded_ref)
            if not passage:
                continue
            token_slot = slot_for_passage(row.get('slot') or '', passage)
            add_row(
                rows,
                summary_counts,
                passage,
                'pascha_day_hour',
                source_family='holy_pascha_curated_day_hour',
                source_table='pascha_day_hour_index',
                source_file=display_path(pascha_source) if pascha_source.exists() else '',
                source_row_id=idx,
                source_order=corrected_row.get('order') or idx,
                source_token_order=superseded_order,
                superseded_by_ref=source_refs,
                superseded_reason=correction_note,
                liturgical_place=row.get('day') or '',
                calendar_key=f"{row.get('day','')} | {row.get('hour','')}",
                day_title=row.get('day') or '',
                service_day=row.get('day') or '',
                service_hour=row.get('hour') or '',
                service_section=row.get('hour') or '',
                reading_slot=token_slot,
                reading_type=token_slot,
                source_ref=superseded_ref,
                raw_ref=raw_refs,
                normalized_ref=passage,
                significance_note=f"{significance_note}; superseded_split_span_preserved_for_overlap_audit",
                provenance=row.get('source') or 'pascha_day_hour_index',
            )

    pascha_source_text_input_rows = len(pascha_source_text_rows)
    pascha_source_text_comparable_rows = 0
    pascha_source_text_dropped_count = 0
    pascha_source_text_quarantined_count = 0
    pascha_source_text_kept_count = 0
    pascha_source_text_dropped_samples = []
    pascha_source_text_quarantined_samples = []
    pascha_source_text_kept_samples = []

    for idx, row in enumerate(pascha_source_text_rows, 1):
        token = row.get('normalized_ref') or ''
        if not token:
            continue
        passage = canonicalize_text_ref(token)
        pascha_source_text_comparable_rows += 1
        dedupe_key = pascha_day_passage_key(row.get('day', ''), passage)
        if dedupe_key in KNOWN_PASCHA_SOURCE_TEXT_MISEXTRACTIONS:
            pascha_source_text_quarantined_count += 1
            if len(pascha_source_text_quarantined_samples) < 50:
                pascha_source_text_quarantined_samples.append(sample_pascha_row(row, passage))
            continue
        if dedupe_key in pascha_day_hour_keys:
            pascha_source_text_dropped_count += 1
            if len(pascha_source_text_dropped_samples) < 50:
                pascha_source_text_dropped_samples.append(sample_pascha_row(row, passage))
            continue
        pascha_source_text_kept_count += 1
        if len(pascha_source_text_kept_samples) < 50:
            pascha_source_text_kept_samples.append(sample_pascha_row(row, passage))
        source_order = row.get('order') or idx
        for candidate in pascha_day_hour_order_by_hour.get((norm_key(row.get('day', '')), norm_key(row.get('hour', ''))), []):
            if passages_overlap(str(candidate.get('passage') or ''), passage):
                source_order = candidate.get('order') or source_order
                break
        add_row(
            rows,
            summary_counts,
            passage,
            'pascha_source_text',
            source_family=row.get('source_family') or 'holy_pascha',
            source_table='pascha_source_text_index',
            source_file=row.get('source_file') or display_path(PASCHA_SOURCE_TEXT_CSV),
            source_row_id=row.get('source_line') or idx,
            source_order=source_order,
            source_token_order=1,
            liturgical_place=row.get('day') or '',
            calendar_key=f"{row.get('day','')} | {row.get('hour','')}",
            day_title=row.get('day') or '',
            service_day=row.get('day') or '',
            service_hour=row.get('hour') or '',
            service_section=row.get('hour') or '',
            reading_slot=row.get('reading_type') or '',
            reading_type=row.get('reading_type') or '',
            source_ref=row.get('normalized_ref') or row.get('raw_ref') or '',
            raw_ref=row.get('raw_ref') or '',
            normalized_ref=passage,
            significance_note=row.get('provenance_note') or '',
            provenance=f"{row.get('source_file','')}:{row.get('source_line','')}",
        )

    for row in project_bright_rows(bright_rows, bright_source):
        rows.append(row)
        summary_counts[row['passage']][row['source_kind']] += 1

    from psalmody_source_supplements import load_psalmody_source_rows
    for row in load_psalmody_source_rows() + load_covenant_thursday_source_rows():
        rows.append(row)
        summary_counts[row['passage']][row['source_kind']] += 1

    rows.sort(key=lambda r: (r['passage'], r['source_kind'], str(r['calendar_key']), str(r['service_section']), str(r['source_row_id'])))

    csv_path = OUT / 'reverse_lookup_crosswalk.csv'
    jsonl_path = OUT / 'reverse_lookup_crosswalk.jsonl'
    write_csv(csv_path, rows, FIELDS)
    write_jsonl(jsonl_path, rows)

    summary = []
    for passage in sorted(summary_counts):
        counts = summary_counts[passage]
        cycle = counts['katameros_cycle']
        date = counts['copticchurch_date']
        special = counts['special_service']
        agpeya = counts['agpeya']
        pascha = counts['pascha_day_hour']
        pascha_text = counts['pascha_source_text']
        bright = counts['bright_saturday_service_order'] + counts['bright_saturday_qualified_composite']
        psalmody = counts['psalmody_source_supplement']
        covenant = counts['coptic_reader_qualified_pascha_hour']
        summary.append({
            'passage': passage,
            'cycle_occurrences': cycle,
            'date_occurrences': date,
            'special_service_occurrences': special,
            'agpeya_occurrences': agpeya,
            'pascha_occurrences': pascha,
            'pascha_source_text_occurrences': pascha_text,
            'bright_saturday_occurrences': bright,
            'total_occurrences': cycle + date + special + agpeya + pascha + pascha_text + bright + psalmody + covenant,
        })

    summary_path = OUT / 'reverse_lookup_summary.csv'
    write_csv(summary_path, summary, SUMMARY_FIELDS)

    dedupe_report = {
        'pascha_source_text_input_rows': pascha_source_text_input_rows,
        'pascha_source_text_comparable_rows': pascha_source_text_comparable_rows,
        'dropped_duplicate_count': pascha_source_text_dropped_count,
        'quarantined_misextraction_count': pascha_source_text_quarantined_count,
        'total_dropped_count': pascha_source_text_dropped_count + pascha_source_text_quarantined_count,
        'kept_unique_count': pascha_source_text_kept_count,
        'match_key': 'same normalized day + same canonical normalized passage segment',
        'dropped_duplicate_samples': pascha_source_text_dropped_samples,
        'quarantined_misextraction_samples': pascha_source_text_quarantined_samples,
        'kept_unique_samples': pascha_source_text_kept_samples,
    }
    for src in [
        pascha_source,
        pascha_jsonl_source,
        PASCHA_SOURCE_TEXT_CSV,
        PASCHA_SOURCE_TEXT_JSONL,
        bright_source,
        bright_jsonl_source,
        csv_path,
        jsonl_path,
        summary_path,
    ]:
        if src.exists():
            target_dirs = [WORK_OUT_DATA]
            if not DISABLE_VAULT_PUBLISH:
                target_dirs.append(VAULT_DATA)
            for target_dir in target_dirs:
                dst = target_dir / src.name
                if src.resolve() == dst.resolve():
                    continue
                shutil.copy2(src, dst)

    published_to = [str(WORK_OUT_DATA)]
    if not DISABLE_VAULT_PUBLISH:
        published_to.append(str(VAULT_DATA))

    print(json.dumps({
        'crosswalk_rows': len(rows),
        'passages': len(summary_counts),
        'source_kind_counts': dict(Counter(r['source_kind'] for r in rows)),
        'pascha_rows': len(pascha_rows),
        'pascha_source_text_input_rows': pascha_source_text_input_rows,
        'pascha_source_text_comparable_rows': pascha_source_text_comparable_rows,
        'pascha_source_text_dropped_duplicates': dedupe_report['dropped_duplicate_count'],
        'pascha_source_text_quarantined_misextractions': dedupe_report['quarantined_misextraction_count'],
        'pascha_source_text_total_dropped': dedupe_report['total_dropped_count'],
        'pascha_source_text_kept_unique': dedupe_report['kept_unique_count'],
        'bright_rows': len(bright_rows),
        'csv': str(csv_path),
        'jsonl': str(jsonl_path),
        'summary': str(summary_path),
        'dedupe': dedupe_report,
        'published_to': published_to,
    }, indent=2))


if __name__ == '__main__':
    main()

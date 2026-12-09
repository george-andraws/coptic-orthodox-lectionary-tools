#!/usr/bin/env python3
"""Build local Coptic Orthodox lectionary reference data from source materials.

Sources used:
- pierresaid/katameros-api SQLite database for annual, Sunday, Great Lent, and Pentecost cycle tables.
- copticchurch.net daily readings pages for date-resolved Gregorian examples.
- Downloaded Katameros PDFs and extracted text are copied beside outputs for Pascha/Holy Week and cross-checking.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup

from passage_normalization import (
    canonicalize_text_ref,
    extract_text_ref_tokens,
    iter_numeric_ref_segments,
    normalize_numeric_ref,
    parse_passage,
    passage_reading_slot,
    validate_reading_slot,
    repair_source_ref,
    is_numeric_query,
    passage_matches,
    source_ref_status,
)
from calendar_resolution import resolve_current_date_rows, julian_pascha_gregorian, apply_sunday_cycle_overlays, SUNDAY_CYCLE_CONTEXTS
from reading_context_overlays import is_current_source_row, load_fixture, apply_annual_cycle_hardening, apply_annual_dated_hardening
import source_paths
from matins_source_projection import (
    candidate_matins_index,
    is_dated_matins_candidate,
    project_dated_matins_source,
)

WORK = Path(__file__).resolve().parent
SRC = WORK / 'sources'
DB = SRC / 'katameros-api' / 'Core' / 'KatamerosDatabase.db'
PDFS = SRC / 'pdfs'
OUT = WORK / 'out'
DATA = OUT / 'data'
SOURCES_OUT = OUT / 'sources'
SCRIPTS = OUT / 'scripts'
VAULT_PACKAGE = Path.home() / 'Library/CloudStorage/GoogleDrive-georgeandraws@gmail.com/My Drive/HermesAI/obsidian-vault/Hermes/04-Reference/Coptic Orthodox Lessons/References/Lectionary/Coptic Orthodox Lectionary Reference'


def env_flag(name: str) -> bool:
    return os.environ.get(name, '').strip().lower() in {'1', 'true', 'yes', 'on'}


DISABLE_VAULT_PUBLISH = env_flag('LECTIONARY_DISABLE_VAULT_PUBLISH')


def normalize_copticchurch_title(value: str) -> str:
    return (value or '').replace('Fast of Ninevah', 'Fast of Nineveh')


READING_COLUMNS = [
    ('vespers_psalm', 'V_Psalm_Ref'),
    ('vespers_gospel', 'V_Gospel_Ref'),
    ('matins_psalm', 'M_Psalm_Ref'),
    ('matins_gospel', 'M_Gospel_Ref'),
    ('liturgy_pauline', 'P_Gospel_Ref'),
    ('liturgy_catholic', 'C_Gospel_Ref'),
    ('liturgy_acts', 'X_Gospel_Ref'),
    ('liturgy_psalm', 'L_Psalm_Ref'),
    ('liturgy_gospel', 'L_Gospel_Ref'),
]


def correction_key(day_title: str, service_section: str, reading_type: str, raw_ref: str) -> tuple[str, str, str, str]:
    cleaned_ref = repair_source_ref(raw_ref)
    cleaned_ref = re.sub(r'\s+', ' ', cleaned_ref).strip()
    return (
        re.sub(r'\s+', ' ', (day_title or '').strip()).casefold(),
        re.sub(r'\s+', ' ', (service_section or '').strip()).casefold(),
        re.sub(r'\s+', ' ', (reading_type or '').strip()).casefold(),
        cleaned_ref.casefold(),
    )


COPTICCHURCH_SOURCE_CORRECTIONS: dict = {
    **{correction_key(f'Tout {day}', 'Liturgy', 'Catholic Epistle', 'Jn 2:7-11'): {
        'normalized_ref': '1Jn 2:7-11',
        'normalization_warning': 'source_corrected; verified 1 John 2:7-11 at https://api.katameros.app/readings/gregorian/01-10-2026?languageId=2',
    } for day in (21, 23)},
    correction_key('Saturday of the fourth week of Great Lent', 'Liturgy', 'Psalm', 'Psalm 61:1  &  Psalm 610:5'): {
        'normalized_ref': 'Psalm 61:1,5',
        'normalization_warning': 'source_corrected_from_katameros_api_2026_06_18; live API returned Ps 61:1,5',
    },
    correction_key('Abib 21', 'Matins', 'Gospel', 'Mk 19:9-13'): {
        'normalized_ref': 'Mark 13:9-13',
        'normalization_warning': 'source_corrected_from_katameros_api_2026_06_18; live API returned Mark 13:9-13',
    },
    correction_key('Mesra 23', 'Liturgy', 'Pauline Epistle', 'Rom 8:28:39'): {
        'normalized_ref': 'Rom 8:28-39',
        'normalization_warning': 'source_corrected_from_katameros_api_2026_06_18; live API returned Rom 8:28-39',
    },
    correction_key('Mesra 27', 'Liturgy', 'Pauline Epistle', 'Rom 8:28:39'): {
        'normalized_ref': 'Rom 8:28-39',
        'normalization_warning': 'source_corrected_from_katameros_api_2026_06_18; live API returned Rom 8:28-39',
    },
    correction_key('Mesra 25', 'Liturgy', 'Acts of the Apostles', 'Acts 18:24-  &  Acts 9:1-6'): {
        'normalized_ref': 'Acts 18:24-28; Acts 19:1-6',
        'normalization_warning': 'source_corrected_from_katameros_api_2026_06_18; live API returned Acts 18:24-28 and Acts 19:1-6',
    },
    correction_key('Mesra 29', 'Liturgy', 'Acts of the Apostles', 'Acts 5:34:42'): {
        'normalized_ref': 'Acts 5:34-42',
        'normalization_warning': 'source_corrected_from_katameros_api_2026_06_18; live API returned Acts 5:34-42',
    },
}


def load_coptic_reader_corrections() -> dict:
    overlay_path = SRC / 'lectionary_corrections.json'
    if not overlay_path.exists():
        return {}
    overlay = json.loads(overlay_path.read_text(encoding='utf-8'))
    corrections = {}
    for item in overlay.get('copticchurch_date', []):
        key = correction_key(item['day_title'], item['service_section'], item['reading_type'], item['expected_raw_ref'])
        value = {
            'normalized_ref': item['corrected_ref'],
            'normalization_warning': f"source_corrected_from_{item['authority'].replace(' ', '_').lower()}; evidence={item['evidence']}",
        }
        if item['authority'] == 'George user-supplied correction':
            path = WORK / item['evidence']
            if (Path(item['evidence']).is_absolute() or not path.resolve().is_relative_to(WORK)
                    or hashlib.sha256(path.read_bytes()).hexdigest() != overlay['source_fingerprints'][item['evidence']]):
                raise RuntimeError('User correction evidence drift or invalid path')
            fixture = json.loads(path.read_text(encoding='utf-8'))
            context = fixture['context']
            if (fixture['authority'] != item['authority'] or fixture['literal_user_instruction'] != item['user_instruction']
                    or any(context[field] != item[field] for field in
                           ('day_title', 'service_section', 'reading_type', 'expected_raw_ref', 'corrected_ref',
                            'expected_source', 'expected_url_prefix'))):
                raise RuntimeError('User correction policy/fixture context disagreement')
            value['source_qualification'] = context
            value['correction_source'] = item['evidence']
        else:
            value['normalization_warning'] += f"; verified_date={item['verified_date']}"
        if key in corrections and corrections[key] != value:
            raise RuntimeError(f'Conflicting Coptic Reader corrections for {key}')
        corrections[key] = value
    return corrections


COPTICCHURCH_SOURCE_CORRECTIONS.update(load_coptic_reader_corrections())

SUPPRESSED_DATE_CONTEXTS = {
    (item.get('gregorian_date', ''), item['day_title'], item['service_section']): item
    for item in json.loads((SRC / 'lectionary_corrections.json').read_text(encoding='utf-8')).get('suppressed_date_contexts', [])
}

KATAMEROS_CYCLE_CORRECTIONS = {
    ("SundayReadings", "Bashans 3", "liturgy_catholic", "62.43.4:15-21*@+62.5:1-4"): {
        "normalized_ref": "1Jn 4:15-21; 1Jn 5:1-4",
        "numeric_ref": "62.4:15-21*@+62.5:1-4",
        "normalization_warning": "source_corrected; verified 1 John 4:15-21 and 5:1-4 in https://ukmidcopts.org/pdf/Katameros_Sundays.pdf printed p227; malformed raw prefix retained",
    },
}

for item in json.loads((SRC / 'lectionary_corrections.json').read_text(encoding='utf-8')).get('katameros_cycle', []):
    key = (item['source_table'], item['day_key'], item['reading_slot'], item['expected_raw_ref'])
    value = {
        'normalized_ref': item['corrected_ref'],
        'numeric_ref': item['corrected_numeric_ref'],
        'normalization_warning': f"source_corrected_from_{item['authority'].replace(' ', '_').lower()}; evidence={item['evidence']}; verified_date={item['verified_date']}",
    }
    if key in KATAMEROS_CYCLE_CORRECTIONS and KATAMEROS_CYCLE_CORRECTIONS[key] != value:
        raise RuntimeError(f'Conflicting Coptic Reader cycle correction for {key}')
    KATAMEROS_CYCLE_CORRECTIONS[key] = value

def apply_copticchurch_source_correction(row: dict) -> dict:
    from ordinary_appointment_repairs import apply_ordinary_appointment_repair
    row = apply_ordinary_appointment_repair(row)
    key = correction_key(
        row.get('day_title', ''),
        row.get('service_section', ''),
        row.get('reading_type', ''),
        row.get('raw_ref', ''),
    )
    correction = COPTICCHURCH_SOURCE_CORRECTIONS.get(key)
    if correction and correction.get('source_qualification'):
        qualified = correction['source_qualification']
        if (not is_current_source_row(row)
                or any(row.get(field, '') != qualified[field] for field in
                       ('day_title', 'service_section', 'reading_type'))
                or row.get('raw_ref') != qualified['expected_raw_ref']
                or row.get('source') != qualified['expected_source']
                or not row.get('url', '').startswith(qualified['expected_url_prefix'])):
            correction = None
    suppression = (
        SUPPRESSED_DATE_CONTEXTS.get((row.get('gregorian_date', ''), row.get('day_title', ''), row.get('service_section', '')))
        or SUPPRESSED_DATE_CONTEXTS.get(('', row.get('day_title', ''), row.get('service_section', '')))
    )
    if not correction and not suppression:
        return row
    row = dict(row)
    if correction:
        row['normalized_ref'] = correction['normalized_ref']
        row['parse_status'] = 'source_corrected'
        row['normalization_warning'] = correction['normalization_warning']
        if correction.get('correction_source'):
            row['correction_source'] = correction['correction_source']
    if suppression:
        row['superseded_reason'] = suppression['reason']
        row['correction_source'] = suppression['evidence']
    return row


def ensure_dirs():
    for p in [OUT, DATA, SOURCES_OUT, SCRIPTS]:
        p.mkdir(parents=True, exist_ok=True)

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()

def load_books() -> Dict[int, str]:
    con = sqlite3.connect(DB)
    rows = con.execute('select Id, Name from Books').fetchall()
    con.close()
    return {int(i): n for i, n in rows}



def export_cycle_tables(books: Dict[int, str]) -> List[dict]:
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    rows_out = []
    table_specs = [
        ('AnnualReadings', 'annual fixed Coptic day'),
        ('SundayReadings', 'annual Sundays by Coptic month/week'),
        ('GreatLentReadings', 'Great Lent/Jonah/Nineveh cycle'),
        ('PentecostReadings', 'Holy Fifty Days/Pentecost cycle'),
    ]
    for table, source_type in table_specs:
        for row in con.execute(f'select * from {table}'):
            base = dict(row)
            if table in ('AnnualReadings','SundayReadings'):
                day_key = f"{base.get('Month_Name')} {base.get('Day')}"
                cycle = table.replace('Readings','')
            else:
                day_key = f"week {base.get('Week')} day_of_week {base.get('DayOfWeek')}"
                cycle = table.replace('Readings','')
            for slot, col in READING_COLUMNS:
                raw = (base.get(col) or '').strip()
                if not raw:
                    continue
                correction = KATAMEROS_CYCLE_CORRECTIONS.get((table, day_key, slot, raw), {})
                rows_out.append({
                    'source': 'katameros-api sqlite',
                    'source_table': table,
                    'source_type': source_type,
                    'cycle': cycle,
                    'day_key': day_key,
                    'month_number': base.get('Month_Number',''),
                    'month_name': base.get('Month_Name',''),
                    'day': base.get('Day',''),
                    'week': base.get('Week',''),
                    'day_of_week': base.get('DayOfWeek',''),
                    'day_name': base.get('DayName') or '',
                    'season': base.get('Season') or base.get('Seasonal_Tune') or '',
                    'other': base.get('Other') or '',
                    'reading_slot': slot,
                    'raw_ref': raw,
                    'normalized_ref': correction.get('normalized_ref') or normalize_numeric_ref(raw, books),
                    'normalization_warning': correction.get('normalization_warning', ''),
                })
            if table == 'GreatLentReadings' and (base.get('Prophecy') or '').strip():
                raw = base.get('Prophecy').strip()
                correction = KATAMEROS_CYCLE_CORRECTIONS.get((table, day_key, 'prophecy', raw), {})
                rows_out.append({
                    'source': 'katameros-api sqlite',
                    'source_table': table,
                    'source_type': source_type,
                    'cycle': cycle,
                    'day_key': day_key,
                    'month_number': '', 'month_name': '', 'day': '',
                    'week': base.get('Week',''), 'day_of_week': base.get('DayOfWeek',''),
                    'day_name': base.get('DayName') or '',
                    'season': base.get('Seasonal_Tune') or '', 'other': '',
                    'reading_slot': 'prophecy',
                    'raw_ref': raw,
                    'normalized_ref': correction.get('normalized_ref') or normalize_numeric_ref(raw, books),
                    'normalization_warning': correction.get('normalization_warning', ''),
                })
    con.close()
    return annual_cycle_rows(apply_sunday_cycle_overlays(rows_out))


def annual_cycle_rows(rows: List[dict]) -> List[dict]:
    if not any(r.get('source_table') == 'AnnualReadings' and r.get('day_key') == 'Tut 16'
               and is_current_source_row(r) for r in rows):
        return rows
    fixture = load_fixture(SRC / 'coptic-reader/annual-reconciled-2026-10-07')
    return apply_annual_cycle_hardening(rows, fixture)


def write_csv(path: Path, rows: List[dict], fieldnames: Optional[List[str]]=None):
    if not fieldnames:
        keys=[]
        for r in rows:
            for k in r.keys():
                if k not in keys: keys.append(k)
        fieldnames=keys
    with path.open('w', newline='', encoding='utf-8') as f:
        w=csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore', lineterminator='\n')
        w.writeheader(); w.writerows(rows)

def write_jsonl(path: Path, rows: List[dict]):
    with path.open('w', encoding='utf-8') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True)+'\n')

def build_passage_index(cycle_rows: List[dict], books: Dict[int, str], *, include_inactive: bool = False) -> List[dict]:
    out=[]
    cycle_rows = annual_cycle_rows(apply_sunday_cycle_overlays(cycle_rows))
    for r in cycle_rows:
        if not include_inactive and not is_current_source_row(r):
            continue
        correction = KATAMEROS_CYCLE_CORRECTIONS.get((r.get('source_table'), r.get('day_key'), r.get('reading_slot'), r.get('raw_ref')), {})
        rule = SUNDAY_CYCLE_CONTEXTS.get(r.get('day_key', ''))
        qualified_sunday = (rule and r.get('source') == 'katameros-api sqlite'
                            and r.get('source_table') == 'SundayReadings'
                            and str(r.get('month_number')) == str(rule[0])
                            and str(r.get('day')) == '5' and r.get('reading_slot') == 'liturgy_acts'
                            and r.get('raw_ref') == rule[1] and is_current_source_row(r))
        numeric_ref = ((r.get('numeric_ref') if qualified_sunday or (
            r.get('source_table') == 'AnnualReadings' and r.get('day_key') == 'Tut 16'
            and r.get('reading_slot') == 'liturgy_catholic' and is_current_source_row(r)) else None)
            or correction.get('numeric_ref', r.get('raw_ref', '')))
        for seg in iter_numeric_ref_segments(numeric_ref, books) or []:
            item = {**seg, **{k:r.get(k,'') for k in ['source','source_table','source_type','cycle','day_key','month_number','month_name','day','week','day_of_week','day_name','season','other','reading_slot','raw_ref','normalized_ref','normalization_warning']}}
            if qualified_sunday:
                item.update({key: r[key] for key in ('numeric_ref', 'correction_source') if key in r})
            if not is_current_source_row(r):
                item.update({key: r[key] for key in ('active', 'state', 'status', 'current_status',
                             'include_in_current_index', 'superseded_reason',
                             'removal_reason', 'removed_reason', 'removal_effective_version') if key in r})
            item['service_section'] = r.get('reading_slot', '')
            item['reading_slot'] = passage_reading_slot(item['reading_slot'], seg['book_abbrev'])
            validate_reading_slot(item['reading_slot'], seg['book_abbrev'])
            if item['reading_slot'] != item['service_section']:
                item['normalization_warning'] = f"passage_type_corrected; Psalm within {item['service_section']} service group"
            out.append(item)
    return out

def authenticate_recurring_supplement(supplement: dict, overlay: dict) -> None:
    """Authenticate an exact, complete seasonal source table before projection."""
    def authenticate(relative, expected=None):
        path = source_paths.resolve(WORK, relative)
        if Path(relative).is_absolute() or not path.resolve().is_relative_to(WORK.resolve()):
            raise RuntimeError('Recurring supplement evidence path escapes repository')
        declared = overlay['source_fingerprints'].get(relative)
        if not declared or (expected and expected != declared) or sha256(path) != declared:
            raise RuntimeError(f'Recurring supplement source drift: {relative}')
        return path
    evidence = authenticate(supplement['evidence'])
    for relative, expected in supplement.get('evidence_fingerprints', {}).items():
        authenticate(relative, expected)
    printed = [line.strip() for line in evidence.read_text(encoding='utf-8').splitlines() if line.startswith('\t')]
    readings = supplement['readings']
    if printed != [r['printed_ref'] for r in readings] or len(printed) != len(set(printed)):
        raise RuntimeError('Recurring supplement printed references/order disagree with primary evidence')
    for order, reading in enumerate(readings, 1):
        canonical = canonicalize_text_ref(reading['printed_ref'])
        parsed = parse_passage(canonical)
        if not parsed or canonical != reading['normalized_ref']:
            raise RuntimeError('Recurring supplement normalized reference is unresolved or truncated')
        if (reading['source_order'], reading['source_slot']) != (order, f'OT{order}'):
            raise RuntimeError('Recurring supplement source slot/order disagrees')
    date = dt.date.fromisoformat(supplement['verified_date'])
    if (date - julian_pascha_gregorian(date.year)).days != supplement['pascha_offset_days']:
        raise RuntimeError('Recurring supplement verified date/offset disagrees')
    if supplement.get('oracle_evidence'):
        oracle = json.loads(authenticate(supplement['oracle_evidence']).read_text())
        if (oracle['civil_date'] != supplement['verified_date'] or oracle['service'] != supplement['service_section']
                or not oracle['source_qualified'] or oracle['raw_reference_lines'] != ['\t' + p for p in printed]):
            raise RuntimeError('Recurring supplement capture context disagrees')
        context = (evidence.parent / 'context.txt').read_text()
        if context != oracle['context'] or context != supplement['source_verified_context']:
            raise RuntimeError('Recurring supplement selected context disagrees')
        week_names = {'first': 1, 'second': 2, 'third': 3, 'fourth': 4, 'fifth': 5}
        match = re.fullmatch(r'(Monday|Tuesday|Wednesday|Thursday|Friday) of the (first|second|third|fourth|fifth) week of Great Lent', supplement['day_title'])
        if not match or match[1] != date.strftime('%A') or f'{week_names[match[2]]}' not in context.split('Week of Great Fast', 1)[0]:
            raise RuntimeError('Recurring supplement selected occasion disagrees')


def parse_copticchurch_html(html: str, date: dt.date, *, candidate_matins_context: Optional[dict] = None) -> Tuple[dict, List[dict]]:
    soup = BeautifulSoup(html, 'html.parser')
    title = normalize_copticchurch_title(soup.title.get_text(' ', strip=True) if soup.title else '')
    content = soup.select_one('.col-lg-9') or soup.body
    headings = content.find_all(['h1','h2','h3','h4','h5']) if content else []
    day_title = ''
    if len(headings) >= 2 and headings[1].name == 'h2':
        day_title = normalize_copticchurch_title(headings[1].get_text(' ', strip=True))
    section = ''
    reading_type = ''
    out=[]
    for h in headings:
        text = normalize_copticchurch_title(h.get_text(' ', strip=True))
        if h.name == 'h2':
            # Ignore day title if first h2, otherwise this is service section/hour.
            if text != day_title:
                section = text
        elif h.name == 'h4':
            reading_type = text
        elif h.name == 'h5' and reading_type:
            ref = text
            if not ref or ref.lower().startswith('readings for'):
                continue
            parse_status, normalization_warning, repaired_ref = source_ref_status(ref)
            row = {
                'source':'copticchurch.net daily scrape',
                'gregorian_date': date.isoformat(),
                'weekday': date.strftime('%A'),
                'day_title': day_title,
                'service_section': section,
                'reading_type': reading_type,
                'raw_ref': ref,
                'normalized_ref': repaired_ref,
                'parse_status': parse_status,
                'normalization_warning': normalization_warning,
                'url': f'https://copticchurch.net/readings?g_year={date.year}&g_month={date.month:02d}&g_day={date.day:02d}'
            }
            out.append(apply_copticchurch_source_correction(row))
    # Supplement only an independently verified recurring movable context.
    # The upstream HTML and its existing references remain untouched.
    overlay = json.loads((SRC / 'lectionary_corrections.json').read_text(encoding='utf-8'))
    for supplement in overlay.get('recurring_date_supplements', []):
        target = julian_pascha_gregorian(date.year) + dt.timedelta(days=supplement['pascha_offset_days'])
        if date != target or day_title != supplement['day_title']:
            continue
        authenticate_recurring_supplement(supplement, overlay)
        existing = [row for row in out if row['service_section'] == supplement['service_section'] and row['reading_type'] == supplement['reading_type']]
        if existing:
            # Do not silently duplicate or override newly recovered upstream rows.
            raise RuntimeError(f'Recurring supplement overlaps upstream readings on {date}')
        insertion_index = next((i for i, row in enumerate(out) if row['service_section'] == supplement['service_section']), len(out))
        for offset, reading in enumerate(supplement['readings']):
            out.insert(insertion_index + offset, {
                'source': 'Coptic Reader verified recurring supplement',
                'gregorian_date': date.isoformat(), 'weekday': date.strftime('%A'),
                'day_title': day_title, 'service_section': supplement['service_section'],
                'reading_type': supplement['reading_type'],
                'raw_ref': reading['printed_ref'], 'normalized_ref': reading['normalized_ref'],
                'parse_status': 'source_supplement',
                'normalization_warning': f"verified recurring context; evidence={supplement['evidence']}; verified_date={supplement['verified_date']}; captured_at={supplement['captured_at']}",
                'source_order': reading['source_order'], 'source_slot': reading['source_slot'],
                'correction_source': supplement['evidence'], 'url': 'https://copticreader.org/app/',
            })
    from jonah_fast_source_supplements import apply_jonah_fast_supplements
    out = apply_jonah_fast_supplements(date, day_title, out)
    meta={'date':date.isoformat(),'title':title,'day_title':day_title,'reading_count':len(out)}
    if candidate_matins_context is not None:
        if candidate_matins_context.get('civil_date') != date.isoformat():
            raise ValueError('Candidate Matins context disagrees with parsed civil date')
        projection = project_dated_matins_source(out, candidate_matins_context)
        out = projection['active']
        meta['reading_count'] = len(out)
        meta['matins_source_projection'] = {key: value for key, value in projection.items() if key != 'active'}
    return meta,out

def fetch_date(date: dt.date, cache: Path, *, candidate_matins_context: Optional[dict] = None) -> Tuple[dict,List[dict]]:
    fp = cache / f'{date.isoformat()}.html'
    if fp.exists() and fp.stat().st_size > 1000:
        html = fp.read_text(encoding='utf-8', errors='ignore')
    else:
        url=f'https://copticchurch.net/readings?g_year={date.year}&g_month={date.month:02d}&g_day={date.day:02d}'
        r=requests.get(url,headers={'User-Agent':'Mozilla/5.0 (Hermes local lectionary cache)'},timeout=20)
        r.raise_for_status()
        html=r.text
        fp.write_text(html,encoding='utf-8')
        time.sleep(0.05)
    return parse_copticchurch_html(html,date,candidate_matins_context=candidate_matins_context)

def scrape_copticchurch(start_year=2020, end_year=2035):
    cache = WORK / 'cache' / 'copticchurch_html'
    cache.mkdir(parents=True, exist_ok=True)
    dates=[]
    d=dt.date(start_year,1,1)
    end=dt.date(end_year,12,31)
    while d<=end:
        dates.append(d); d += dt.timedelta(days=1)
    metas=[]; rows=[]; errors=[]
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs={ex.submit(fetch_date,d,cache):d for d in dates}
        for i,fut in enumerate(as_completed(futs),1):
            d=futs[fut]
            try:
                m,r=fut.result()
                metas.append(m); rows.extend(r)
            except Exception as e:
                errors.append({'date':d.isoformat(),'error':repr(e)})
            if i % 500 == 0:
                print(f'fetched/parsed {i}/{len(dates)}')
    metas.sort(key=lambda x:x['date'])
    rows.sort(key=lambda x:(x['gregorian_date'], x['service_section'],
                            0 if x['source'] == 'Coptic Reader verified recurring supplement' else 1,
                            int(x.get('source_order') or 0), x['reading_type'], x['raw_ref']))
    return metas, rows, errors

def build_date_passage_index(rows: List[dict], *, include_inactive: bool = False,
                             include_candidate_matins: bool = False,
                             repair_report_root: Optional[Path] = None) -> List[dict]:
    if type(include_inactive) is not bool or type(include_candidate_matins) is not bool:
        raise ValueError('Date-index lane controls require literal booleans')
    out=[]
    repaired_report=[]
    # Authenticate held candidates even in the excluding lane: exclusion is
    # not authentication, and erased markers must never permit raw MT fallback.
    candidate_positions = {i for i, r in enumerate(rows) if is_dated_matins_candidate(r)}
    candidate_index = iter(candidate_matins_index(rows) if candidate_positions else [])
    for i, r in enumerate(rows):
        if i in candidate_positions:
            candidate = next(candidate_index)
            if include_candidate_matins:
                out.append(candidate)
            continue
        if not include_inactive and not is_current_source_row(r):
            continue
        import jonah_fast_source_supplements as jonah
        jonah_transport = None
        if r.get('source_kind') == jonah.KIND or r.get('source_family') == jonah.FAMILY:
            jonah_transport = jonah.source_transport(r)
            jonah.expected_source(jonah_transport)
        ref_for_extract = r.get('normalized_ref') or r.get('raw_ref','')
        for token_order, token in enumerate(extract_text_ref_tokens(ref_for_extract), 1):
            parsed = parse_passage(token)
            reading_type = passage_reading_slot(r['reading_type'], parsed.book_abbrev if parsed else '')
            validate_reading_slot(reading_type, parsed.book_abbrev if parsed else '')
            warning = r.get('normalization_warning', '')
            if reading_type != r['reading_type']:
                warning = '; '.join(filter(None, [warning, f"passage_type_corrected; Psalm within {r['reading_type']} service group"]))
            out.append({
                'source': r['source'],
                'gregorian_date': r['gregorian_date'],
                'weekday': r['weekday'],
                'day_title': r['day_title'],
                'service_section': r['service_section'],
                'reading_type': reading_type,
                'matched_ref': canonicalize_text_ref(token),
                'raw_ref': r['raw_ref'],
                'source_ref_status': r.get('parse_status','ok'),
                'normalization_warning': warning,
                'url': r['url'],
                'source_occasion': r.get('source_occasion', ''),
                'source_order': r.get('source_order', ''),
                'source_slot': r.get('source_slot', ''),
                'source_raw_refs': r.get('source_raw_refs', ''),
                'correction_source': r.get('correction_source', ''),
                'superseded_reason': r.get('superseded_reason', ''),
                **({'provenance': json.dumps({'jonah_source': jonah_transport,
                     'token_order': token_order}, ensure_ascii=False, sort_keys=True)}
                   if jonah_transport is not None else {}),
                **({key: r[key] for key in ('active', 'state', 'status',
                     'include_in_current_index', 'removal_reason', 'removed_reason',
                     'removal_effective_version') if key in r} if not is_current_source_row(r) else {}),
                **({key: r.get(key, '') for key in ('source_convention', 'canonicalization_confidence', 'canonicalization_note')} if r.get('parse_status') == 'source_boundary_overlay' else {}),
            })
        if r.get('parse_status') and r.get('parse_status') != 'ok':
            repaired_report.append({
                'gregorian_date': r.get('gregorian_date',''),
                'day_title': r.get('day_title',''),
                'service_section': r.get('service_section',''),
                'reading_type': r.get('reading_type',''),
                'raw_ref': r.get('raw_ref',''),
                'repaired_ref': r.get('normalized_ref',''),
                'source_ref_status': r.get('parse_status',''),
                'normalization_warning': r.get('normalization_warning',''),
                'url': r.get('url',''),
            })
    # Partial helper/test queries must never overwrite a complete build receipt.
    if repaired_report and repair_report_root is not None:
        target = Path(repair_report_root)
        write_csv(target/'source_ref_repair_report.csv', repaired_report)
        write_jsonl(target/'source_ref_repair_report.jsonl', repaired_report)
    return out

def packaged_source_files() -> dict[str, Path]:
    """Map each packaged source name to its single canonical file under sources/.

    The names are the historical out/sources basenames that generated rows cite
    as provenance; the bytes are read in place rather than duplicated.
    """
    files = {'KatamerosDatabase.sqlite': DB}
    for p in sorted(PDFS.glob('*')):
        if p.is_file() and p.suffix.lower() in ['.pdf', '.txt']:
            files[p.name] = p
    correction_overlay = WORK / 'sources' / 'lectionary_corrections.json'
    if correction_overlay.exists():
        files[correction_overlay.name] = correction_overlay
    return files


def copy_sources():
    # Record the packaged sources by hash without copying them into out/sources.
    files = []
    for name, path in sorted(packaged_source_files().items()):
        stale_copy = SOURCES_OUT / name
        if stale_copy.is_file() and not stale_copy.is_symlink():
            stale_copy.unlink()
        files.append({'file': name, 'path': path.relative_to(WORK).as_posix(),
                      'bytes': path.stat().st_size, 'sha256': sha256(path)})
    (SOURCES_OUT/'SOURCE_MANIFEST.json').write_text(json.dumps(files,indent=2),encoding='utf-8')
    return files

def copy_support_modules():
    shutil.copy2(WORK / 'passage_normalization.py', SCRIPTS / 'passage_normalization.py')

def synchronize_bright_service_order():
    """Derive the paired export from current CSV, never the historical fallback."""
    with (DATA / 'bright_saturday_service_order.csv').open(newline='', encoding='utf-8') as handle:
        rows = list(csv.DictReader(handle))
    write_jsonl(DATA / 'bright_saturday_service_order.jsonl', rows)


def copy_special_datasets():
    required_sources = {
        'pascha_day_hour_index.csv': [DATA / 'pascha_day_hour_index.csv', WORK / 'out2' / 'pascha_day_hour_index.csv'],
        'pascha_day_hour_index.jsonl': [DATA / 'pascha_day_hour_index.jsonl', WORK / 'out2' / 'pascha_day_hour_index.jsonl'],
        'bright_saturday_service_order.csv': [DATA / 'bright_saturday_service_order.csv'],
    }
    missing = []
    for name, candidates in required_sources.items():
        existing = next((src for src in candidates if src.exists()), None)
        if existing is None:
            missing.append(name)
            continue
        if existing != DATA / name:
            shutil.copy2(existing, DATA / name)
    if missing:
        raise FileNotFoundError('Missing required Pascha/Bright Saturday artifacts: ' + ', '.join(missing))
    synchronize_bright_service_order()
    apply_lectionary_corrections()


def apply_lectionary_corrections():
    overlay_path = WORK / 'sources' / 'lectionary_corrections.json'
    overlay = json.loads(overlay_path.read_text(encoding='utf-8'))
    for source_path, expected_hash in overlay['source_fingerprints'].items():
        import source_paths  # local: this function is also run standalone by contract tests
        actual_hash = sha256(source_paths.resolve(WORK, source_path))
        if actual_hash != expected_hash:
            raise RuntimeError(f'Lectionary correction source drift: {source_path} expected {expected_hash}, got {actual_hash}')

    corrections = overlay['pascha_day_hour']
    csv_path = DATA / 'pascha_day_hour_index.csv'
    with csv_path.open(newline='', encoding='utf-8') as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        fieldnames = list(reader.fieldnames or [])
    for correction in corrections:
        context = [row for row in rows if all(row.get(key) == correction[key] for key in ('day', 'hour', 'slot'))]
        expected_source = f"{correction['source_path']}:{correction['source_line']}"
        if any(row.get('source') != correction.get('expected_source', 'api') for row in context):
            raise RuntimeError(f'Lectionary correction drift or ambiguous source: wrong source cell: {correction}')
        raw_matches = [row for row in context if row.get('refs') == correction['expected_raw_ref']]
        corrected_matches = [row for row in context if (
            row.get('refs') == correction['corrected_ref']
            and row.get('raw_refs') == correction['expected_raw_ref']
            and row.get('correction_source') == expected_source
        )]
        previous_matches = [row for row in context if (
            row.get('refs') in correction.get('previous_corrected_refs', [])
            and row.get('raw_refs') == correction['expected_raw_ref']
            and row.get('correction_source') == expected_source
        )]
        if len(context) != 1 or len(raw_matches) + len(corrected_matches) + len(previous_matches) != 1:
            raise RuntimeError(
                f"Lectionary correction drift or ambiguous source: context={len(context)}, "
                f"raw={len(raw_matches)}, corrected={len(corrected_matches)}, previous={len(previous_matches)}: {correction}"
            )
        if corrected_matches:
            continue
        if previous_matches:
            previous_matches[0]['refs'] = correction['corrected_ref']
            continue
        raw_matches[0]['raw_refs'] = raw_matches[0]['refs']
        raw_matches[0]['refs'] = correction['corrected_ref']
        raw_matches[0]['correction_source'] = expected_source
    for name in ('raw_refs', 'correction_source'):
        if name not in fieldnames:
            fieldnames.append(name)
    write_csv(csv_path, rows, fieldnames)
    write_jsonl(DATA / 'pascha_day_hour_index.jsonl', rows)


def build_current_date_sidecars():
    raw_path = DATA / 'copticchurch_date_readings_2020_2035.csv'
    pascha_path = DATA / 'pascha_day_hour_index.csv'
    with raw_path.open(newline='', encoding='utf-8') as handle:
        raw_rows = list(csv.DictReader(handle))
    with pascha_path.open(newline='', encoding='utf-8') as handle:
        pascha_rows = list(csv.DictReader(handle))
    # Use the same source-approved continuous references as the reverse pipeline.
    # Otherwise a calendar override can resurrect superseded split fragments.
    from build_lectionary_crosswalk import apply_pascha_curated_ref_correction
    corrected_pascha = []
    for row in pascha_rows:
        corrected = apply_pascha_curated_ref_correction(row)
        if corrected.get('_raw_refs'):
            corrected['raw_refs'] = corrected.get('raw_refs') or corrected['_raw_refs']
            corrected['correction_source'] = corrected.get('correction_source') or corrected.get('_ref_correction_note', '')
        corrected_pascha.append(corrected)
    current_rows = resolve_current_date_rows(raw_rows, corrected_pascha)
    annual = apply_annual_dated_hardening(current_rows, load_fixture(SRC / 'coptic-reader/annual-reconciled-2026-10-07'))
    current_rows = annual['active']
    write_csv(DATA / 'annual_dated_readings_history.csv', annual['history'])
    write_jsonl(DATA / 'annual_dated_readings_history.jsonl', annual['history'])
    write_jsonl(DATA / 'annual_dated_repair_events.jsonl', annual['events'])
    write_csv(DATA / 'copticchurch_date_readings_current_2020_2035.csv', current_rows)
    write_jsonl(DATA / 'copticchurch_date_readings_current_2020_2035.jsonl', current_rows)
    passage_rows = build_date_passage_index(current_rows, repair_report_root=DATA)
    write_csv(DATA / 'copticchurch_passage_index_current_2020_2035.csv', passage_rows)
    write_jsonl(DATA / 'copticchurch_passage_index_current_2020_2035.jsonl', passage_rows)
    return current_rows, passage_rows


def run_special_service_build():
    script = WORK / 'build_special_service_reference.py'
    if script.exists():
        subprocess.run([sys.executable, str(script)], check=True, cwd=str(WORK))


def run_agpeya_build():
    script = WORK / 'build_agpeya_reference.py'
    if script.exists():
        subprocess.run([sys.executable, str(script)], check=True, cwd=str(WORK))


def run_pascha_source_text_build():
    script = WORK / 'build_pascha_source_text_index.py'
    if script.exists():
        subprocess.run([sys.executable, str(script)], check=True, cwd=str(WORK))


def run_crosswalk_build():
    subprocess.run([sys.executable, str(WORK / 'build_lectionary_crosswalk.py')], cwd=WORK, check=True)


def run_chapter_index_build():
    subprocess.run([sys.executable, str(WORK / 'build_bible_chapter_lectionary_index.py')], cwd=WORK, check=True)


def run_verification_examples():
    subprocess.run([sys.executable, str(WORK / 'verify_lectionary_queries.py')], cwd=WORK, check=True)

def write_query_script():
    source = WORK / 'query_lectionary.py'
    if not source.exists():
        raise FileNotFoundError(f'Missing query helper source: {source}')
    target = SCRIPTS / 'query_lectionary.py'
    shutil.copy2(source, target)
    os.chmod(target, 0o755)


def publish_verified_package() -> int:
    """Publish the verified local out/ package to the Obsidian reference package."""
    if DISABLE_VAULT_PUBLISH:
        return 0
    published = 0
    for src_dir_name in ['data', 'scripts', 'sources']:
        src_dir = OUT / src_dir_name
        dst_dir = VAULT_PACKAGE / src_dir_name
        dst_dir.mkdir(parents=True, exist_ok=True)
        if not src_dir.exists():
            continue
        for src in src_dir.iterdir():
            if src.is_file():
                shutil.copy2(src, dst_dir / src.name)
                published += 1
        if src_dir_name == 'sources':
            # The standalone downstream package still carries full copies under
            # their packaged names; the repository keeps one canonical copy.
            for name, src in packaged_source_files().items():
                shutil.copy2(src, dst_dir / name)
                published += 1
    summary = OUT / 'BUILD_SUMMARY.json'
    if summary.exists():
        VAULT_PACKAGE.mkdir(parents=True, exist_ok=True)
        shutil.copy2(summary, VAULT_PACKAGE / summary.name)
        published += 1
    return published


def main(preserve_legacy_passage_snapshot=False):
    ensure_dirs()
    books=load_books()
    cycle_rows=export_cycle_tables(books)
    write_csv(DATA/'katameros_cycle_readings.csv', cycle_rows)
    write_jsonl(DATA/'katameros_cycle_readings.jsonl', cycle_rows)
    pidx=build_passage_index(cycle_rows, books)
    write_csv(DATA/'katameros_cycle_passage_index.csv', pidx)
    write_jsonl(DATA/'katameros_cycle_passage_index.jsonl', pidx)
    metas, date_rows, errors = scrape_copticchurch(2020, 2035)
    write_csv(DATA/'copticchurch_date_meta_2020_2035.csv', metas)
    write_csv(DATA/'copticchurch_date_readings_2020_2035.csv', date_rows)
    write_jsonl(DATA/'copticchurch_date_readings_2020_2035.jsonl', date_rows)
    if preserve_legacy_passage_snapshot:
        # Current helpers use the current-date sidecars below. The unqualified
        # raw passage snapshot predates unrelated corrections and is historical.
        with (DATA/'copticchurch_passage_index_2020_2035.csv').open(newline='', encoding='utf-8') as handle:
            didx = list(csv.DictReader(handle))
    else:
        didx=build_date_passage_index(date_rows, repair_report_root=DATA)
        write_csv(DATA/'copticchurch_passage_index_2020_2035.csv', didx)
        write_jsonl(DATA/'copticchurch_passage_index_2020_2035.jsonl', didx)
    (DATA/'copticchurch_scrape_errors.json').write_text(json.dumps(errors,indent=2),encoding='utf-8')
    copy_special_datasets()
    current_date_rows, current_date_index = build_current_date_sidecars()
    run_pascha_source_text_build()
    run_special_service_build()
    run_agpeya_build()
    run_crosswalk_build()
    run_chapter_index_build()
    source_files=copy_sources()
    copy_support_modules()
    write_query_script()
    run_verification_examples()
    summary={
        'built_at': dt.datetime.now().isoformat(timespec='seconds'),
        'cycle_reading_rows': len(cycle_rows),
        'cycle_passage_segments': len(pidx),
        'date_resolved_years': '2020-2035',
        'date_resolved_days': len(metas),
        'date_resolved_reading_rows': len(date_rows),
        'date_resolved_passage_index_rows': len(didx),
        'legacy_passage_snapshot_preserved': preserve_legacy_passage_snapshot,
        'current_date_resolved_reading_rows': len(current_date_rows),
        'current_date_resolved_passage_index_rows': len(current_date_index),
        'date_scrape_errors': len(errors),
        'source_file_count': len(source_files),
    }
    (OUT/'BUILD_SUMMARY.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    published_file_count = publish_verified_package()
    summary['published_file_count'] = published_file_count
    summary['published_to'] = str(VAULT_PACKAGE) if not DISABLE_VAULT_PUBLISH else str(OUT)
    (OUT/'BUILD_SUMMARY.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    if not DISABLE_VAULT_PUBLISH:
        shutil.copy2(OUT/'BUILD_SUMMARY.json', VAULT_PACKAGE / 'BUILD_SUMMARY.json')
    print(json.dumps(summary,indent=2))

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preserve-legacy-passage-snapshot', action='store_true', help='Rebuild all current-date surfaces without promoting unrelated corrections into the historical unqualified raw passage snapshot.')
    main(preserve_legacy_passage_snapshot=parser.parse_args().preserve_legacy_passage_snapshot)

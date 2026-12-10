"""1.3.12 outer Holy Week successor; historical contracts remain immutable.

Only the independently reviewed recurring proper is changed. Wrong-night working
witnesses stay in reverse history. No Jeremiah/Psalm coordinates are approved.
The exact inverse authenticates owned cells before older production guards run.
"""
from __future__ import annotations

from pathlib import Path

import repair_engine

ROOT = Path(__file__).resolve().parent
SPEC = 'repairs/holy_week_continuation.json'
_LAYER = repair_engine.load_layer(SPEC, root=ROOT)

SOURCE = _LAYER.spec['source_dir']
MARKER = _LAYER.spec['marker']
EVE_DATES = tuple(_LAYER.spec['exact_snapshot']['daily']['groups'][0]['dates'])
FRIDAY_DATES = tuple(_LAYER.spec['exact_snapshot']['daily']['groups'][1]['dates'])
DATES = EVE_DATES + FRIDAY_DATES
NEW_ID = _LAYER.spec['new_id']
HOLD = _LAYER.spec['hold_marker']
PINS = {a['path']: a['sha256'] for a in _LAYER.spec['assertions']}
REVERSE_FIXTURE = _LAYER.spec['secondary_fixtures']['published_reverse']['path']
REVERSE_SHA256 = _LAYER.spec['secondary_fixtures']['published_reverse']['sha256']
_LOOKUP = _LAYER.spec['exact_snapshot']['proof_variants']['qualify']['lookup']
TWELFTH = {ref: (entry['source_ordinal'], entry['heading_line']) for ref, entry in _LOOKUP.items()}
KEY = tuple(_LAYER.spec['exact_snapshot']['reverse']['key_fields'])


def _key(row):
    return tuple(row.get(f, '') for f in KEY)


def predecessor():
    return _LAYER.baseline(root=ROOT)


def published_reverse():
    return _LAYER.read_fixture('published_reverse', root=ROOT)


def authenticate():
    return _LAYER.authenticate(root=ROOT)


def project_reverse(rows):
    return _LAYER.project_rows(rows, root=ROOT, authenticate_fn=authenticate)


def restore_reverse(rows):
    return _LAYER.restore_rows(rows, root=ROOT, authenticate_fn=authenticate)


def verify_membership(rows):
    return _LAYER.verify_membership(rows, root=ROOT, authenticate_fn=authenticate)


def project_daily(rows, date):
    return _LAYER.project_rows(rows, date=date, root=ROOT, authenticate_fn=authenticate)


def restore_daily(rows, date):
    return _LAYER.restore_rows(rows, date=date, root=ROOT, authenticate_fn=authenticate)

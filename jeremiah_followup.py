"""Reader-priority 1.3.13 outer projection with an exact authenticated inverse.

The unchanged 1.3.12 witness corpus is the predecessor, not a new authority.
Factual receipts preserve private-capture identities without distributing bodies.
Current appointments, inactive transcriptions and edition annotations are distinct.
"""
from __future__ import annotations

from pathlib import Path

import repair_engine

ROOT = Path(__file__).resolve().parent
SPEC = 'repairs/jeremiah_followup.json'
_LAYER = repair_engine.load_layer(SPEC, root=ROOT)

SOURCE = _LAYER.proof_cfg['path']
FIXTURE = _LAYER.fixture_cfg['path']
MARKER = _LAYER.spec['marker']
PINS = {a['path']: a['sha256'] for a in _LAYER.spec['assertions']}
RULES = {
    ident: (
        rule['api_ref'],
        rule['api_literal'],
        rule['line'],
        rule['reader_ref'],
        rule['capture'],
    )
    for ident, rule in _LAYER.spec['exact_snapshot']['witness_rules']['rules'].items()
}
_ANNOTATION_IDS = {
    note['constant_name']: note['match']['identity_key']
    for note in _LAYER.spec['exact_snapshot']['witness_rules']['annotations']
}
OTTAWA_JER = _ANNOTATION_IDS['OTTAWA_JER']
OTTAWA_SIR = _ANNOTATION_IDS['OTTAWA_SIR']
PSALM = _ANNOTATION_IDS['PSALM']


def authenticate():
    return _LAYER.authenticate(root=ROOT)


def predecessor():
    return _LAYER.baseline(root=ROOT)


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

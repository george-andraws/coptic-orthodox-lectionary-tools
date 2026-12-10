"""Bounded 1.3.10 outer projection; historical source contracts stay immutable.

Runs after the existing public follow-up/occurrence layers. Its authenticated
inverse runs BEFORE those layers' inverses, preserving foreign fields for their
own guards. No source table, historical membership oracle or recurrence changes.
"""
import hashlib
from pathlib import Path

import repair_engine

ROOT = Path(__file__).resolve().parent
SPEC = 'repairs/revelation_release.json'
_LAYER = repair_engine.load_layer(SPEC)

FIXTURE = _LAYER.fixture_cfg['path']
FIXTURE_SHA256 = _LAYER.fixture_cfg['sha256']
OLD_ID = 'rid_8ae616e6b96572e37bd9'
NEW_REF = 'Deut 32:1-43'
NEW_ID = 'rid_' + hashlib.sha256(('scripture|' + NEW_REF + '|' + NEW_REF).encode()).hexdigest()[:20]
CAPTURE = _LAYER.proof_cfg['literal']['source_path']
CAPTURE_SHA256 = _LAYER.proof_cfg['literal']['source_sha256']
CONTEXT = tuple(_LAYER.spec['variant_groups']['context_fields'])
LIFECYCLE = _LAYER.lifecycle_fields


def _json(value):
    return repair_engine._json(value)


def _read(relative, digest):
    return repair_engine._read_authenticated(relative, digest, root=ROOT, prefix='PK')


def _check(row, expected):
    repair_engine._check(row, expected, LIFECYCLE, 'PK')


def _rewrite(row, before, after):
    return repair_engine._rewrite(row, before, after)


def baseline():
    return _LAYER.baseline()


def authenticate_endpoint():
    return _LAYER.authenticate()


def project_rows(rows, *, date=None):
    return _LAYER.project_rows(rows, date=date, authenticate_fn=authenticate_endpoint)


def restore_rows(rows, *, date=None):
    return _LAYER.restore_rows(rows, date=date, authenticate_fn=authenticate_endpoint)

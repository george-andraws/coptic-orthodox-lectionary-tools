"""Authenticated inverse for the bounded, daily-only Good Friday order repair.

The published predecessor remains the historical oracle. This module does not
rewrite source ordinals or approve reading membership, coordinates or lifecycle.
Only the two complete reviewed permutations may enter older positional inverses.
"""
from __future__ import annotations

from pathlib import Path

import repair_engine

ROOT = Path(__file__).resolve().parent
SPEC = 'repairs/good_friday_order.json'
_LAYER = repair_engine.load_layer(SPEC)

FIXTURE = _LAYER.fixture_cfg['path']
FIXTURE_SHA256 = _LAYER.fixture_cfg['sha256']
TABLES = {k: tuple(v) for k, v in _LAYER.spec['daily_reorder']['tables'].items()}
SOURCES = tuple((a['path'], a['sha256']) for a in _LAYER.spec['assertions'])
DATES = tuple(_LAYER.spec['daily_reorder']['dates'])


def restore_daily_order(rows, date):
    return _LAYER.restore_daily_order(rows, date, root=ROOT)

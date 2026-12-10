"""Old-vs-new parity tests for good_friday_order_review on the real fixture."""
from __future__ import annotations

import copy
import gzip
import hashlib
import json
from pathlib import Path

import pytest

import good_friday_order_review as ordering

ROOT = Path(__file__).resolve().parents[1]


def _legacy_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _legacy_pinned(relative, expected):
    path = ROOT / relative
    data = path.read_bytes()
    if path.is_symlink() or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('Good Friday ordering source authentication failed: ' + relative)
    return data


def _legacy_restore_daily_order(rows, date):
    if date not in ordering.DATES:
        return rows
    has_successor = any(
        tuple(
            r.get('canonical_mt_ref') for r in rows
            if r.get('occasion') == 'Good Friday'
            and r.get('service_section') == hour
            and r.get('slot') == 'Gospel'
        ) == refs
        for hour, refs in ordering.TABLES.items()
    )
    if not has_successor:
        return rows
    for relative, digest in ordering.SOURCES:
        _legacy_pinned(relative, digest)
    frozen = json.loads(gzip.decompress(_legacy_pinned(ordering.FIXTURE, ordering.FIXTURE_SHA256)))
    before = frozen['daily'][date]
    expected = copy.deepcopy(before)
    for hour, refs in ordering.TABLES.items():
        positions = [
            i for i, row in enumerate(before)
            if row['service_section'] == hour and row['slot'] == 'Gospel'
        ]
        if len(positions) != 4:
            raise ValueError('Good Friday predecessor quartet incomplete')
        for i, ref in zip(positions, refs):
            matches = [r for r in before if r['service_section'] == hour and r['canonical_mt_ref'] == ref]
            if len(matches) != 1:
                raise ValueError('Good Friday predecessor source selection ambiguous')
            expected[i] = copy.deepcopy(matches[0])
    for i, row in enumerate(expected):
        row['reading_order'] = i + 1
    if _legacy_json(rows) != _legacy_json(expected):
        raise ValueError('Good Friday ordering full-day source/context/cell drift')
    return copy.deepcopy(before)


def _successor(rows):
    output = copy.deepcopy(rows)
    for hour, refs in ordering.TABLES.items():
        positions = [i for i, r in enumerate(rows) if r['service_section'] == hour and r['slot'] == 'Gospel']
        for i, ref in zip(positions, refs):
            output[i] = copy.deepcopy(next(r for r in rows if r['service_section'] == hour and r['canonical_mt_ref'] == ref))
    for i, r in enumerate(output, 1):
        r['reading_order'] = i
    return output


@pytest.mark.parametrize('date', ordering.DATES)
def test_good_friday_order_matches_legacy_for_all_dates(date):
    frozen = json.loads(gzip.decompress((ROOT / ordering.FIXTURE).read_bytes()))['daily'][date]
    reordered = _successor(frozen)

    # Unchanged baseline rows pass through identically
    assert ordering.restore_daily_order(frozen, date) == _legacy_restore_daily_order(frozen, date)

    # Reordered rows restore identically to baseline
    old_restored = _legacy_restore_daily_order(reordered, date)
    new_restored = ordering.restore_daily_order(reordered, date)
    assert new_restored == old_restored == frozen

    # Non-target date passthrough
    assert ordering.restore_daily_order(reordered, '2026-04-11') == _legacy_restore_daily_order(reordered, '2026-04-11')

    # Drift fails identically
    tampered = copy.deepcopy(reordered)
    tampered[0]['unexpected'] = 'drift'
    with pytest.raises(ValueError, match='Good Friday ordering full-day'):
        _legacy_restore_daily_order(tampered, date)
    with pytest.raises(ValueError, match='Good Friday ordering full-day'):
        ordering.restore_daily_order(tampered, date)

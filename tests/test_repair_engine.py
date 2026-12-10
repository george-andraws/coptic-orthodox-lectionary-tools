"""Tests for declarative repair_engine and PK6 old-vs-new parity."""
from __future__ import annotations

import copy
import gzip
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

import pk6_release_repairs as pk6
import repair_engine
import revelation_release_repairs as shared


# ---------------------------------------------------------------------------
# Reference pre-port PK6 implementation (for exact old-vs-new comparison)
# ---------------------------------------------------------------------------

def _legacy_authenticate():
    proof = json.loads(shared._read(pk6.PROOF, pk6.PROOF_SHA256))
    for path, digest in proof['files'].items():
        shared._read(path, digest)
    constructor = (shared.ROOT / 'sources/katameros-api/Core/Factories/Feasts/PaschaFriday.cs').read_text()
    reader = (shared.ROOT / proof['reader_omission']['source_path']).read_text().splitlines()
    if ('MakeOldTestament("29.2:1-3*@+29.2:10-11")' not in constructor
            or 'Jeremiah' not in reader[12] or 'Zechariah' not in reader[80]
            or reader[117].strip() != 'Introduction to the Paschal Praise'):
        raise ValueError('PK6 retained source context drift')
    db = shared.ROOT / 'sources/katameros-api/Core/KatamerosDatabase.db'
    with sqlite3.connect(db.as_uri() + '?mode=ro&immutable=1', uri=True) as connection:
        if connection.execute('select Id,Name from Books where Id in (28,29) order by Id').fetchall() != [(28, 'Hosea'), (29, 'Joel')]:
            raise ValueError('PK6 upstream book identity mismatch')
    return proof


def _legacy_expected(original, proof):
    result = copy.deepcopy(original)
    disposition = (
        'local_transcription_error_inactive_audit_witness'
        if original['identity_key'] == pk6.ERROR_ID
        else 'historical_printed_joel_not_current_reader_appointment'
    )
    disclosure = json.loads(original['source_disclosure'])
    for source in disclosure:
        source['historical_reference_review'] = {
            **proof,
            'disposition': disposition,
            'source_review_path': pk6.PROOF,
            'source_review_sha256': pk6.PROOF_SHA256,
        }
    result['source_disclosure'] = shared._json(disclosure)
    if original['identity_key'] == pk6.ERROR_ID:
        result.update(
            active=False,
            status='removed',
            current_status='historical_witness',
            removed_marker='removed_by_PK6_local_transcription_error_review',
            removal_effective_version='1.3.10',
        )
    return result


def _legacy_reverse(rows, inverse):
    originals = pk6.baseline()['reverse_rows']
    proof = _legacy_authenticate()
    seen = set()
    output = []
    for row in rows:
        matches = [
            old for old in originals
            if row.get('identity_key') == old['identity_key']
            or row.get('source_locator') == old['source_locator']
        ]
        if not matches:
            if 'historical_reference_review' in row.get('source_disclosure', ''):
                raise ValueError('PK6 source note attached to an unqualified context')
            output.append(copy.deepcopy(row))
            continue
        if len(matches) != 1 or matches[0]['identity_key'] in seen:
            raise ValueError('PK6 reverse membership duplicated or ambiguous')
        old = matches[0]
        seen.add(old['identity_key'])
        expected = _legacy_expected(old, proof)
        before, after = (expected, old) if inverse else (old, expected)
        if not inverse and row.get('source_disclosure') == expected['source_disclosure']:
            shared._check(row, expected)
            output.append(copy.deepcopy(row))
        else:
            shared._check(row, before)
            output.append(shared._rewrite(row, before, after))
    if seen != {pk6.ERROR_ID, pk6.JOEL_ID}:
        raise ValueError('PK6 reverse membership incomplete')
    return output


def _legacy_daily(rows, date, inverse):
    frozen = pk6.baseline()['daily']
    if date not in frozen:
        if any(
            r.get('identity_key') in (pk6.ERROR_ID, pk6.JOEL_ID)
            or 'historical_reference_review' in r.get('source_disclosure', '')
            for r in rows
        ):
            raise ValueError('PK6 appointment/note rebound to wrong daily date')
        return copy.deepcopy(rows)
    _legacy_authenticate()
    originals = frozen[date]
    kept = [r for r in originals if r['identity_key'] != pk6.ERROR_ID]
    expected = [dict(r, reading_order=i) for i, r in enumerate(kept, 1)]
    if not inverse and len(rows) == len(expected):
        restored = _legacy_daily(rows, date, True)
        return _legacy_daily(restored, date, False)
    before = expected if inverse else originals
    if len(rows) != len(before):
        raise ValueError('PK6 complete daily membership drift')
    for row, original in zip(rows, before):
        shared._check(row, original)
    if inverse:
        result = []
        supplied = iter(rows)
        for old in originals:
            if old['identity_key'] == pk6.ERROR_ID:
                result.append(copy.deepcopy(old))
            else:
                row = copy.deepcopy(next(supplied))
                row['reading_order'] = old['reading_order']
                result.append(row)
        return result
    return [
        dict(row, reading_order=i)
        for i, row in enumerate((r for r in rows if r['identity_key'] != pk6.ERROR_ID), 1)
    ]


@pytest.fixture(scope='module')
def frozen():
    return pk6.baseline()


# ---------------------------------------------------------------------------
# PK6 old-vs-new equivalence tests on the real fixture
# ---------------------------------------------------------------------------

def test_pk6_reverse_projection_and_inverse_match_legacy_exactly(frozen):
    unrelated = {'identity_key': 'rid_unrelated', 'source_locator': 'other:1', 'source_disclosure': '[]'}
    input_rows = [copy.deepcopy(frozen['reverse_rows'][0]), unrelated, copy.deepcopy(frozen['reverse_rows'][1])]

    old_proj = _legacy_reverse(input_rows, False)
    new_proj = pk6.project_reverse(input_rows)
    assert new_proj == old_proj
    assert json.dumps(new_proj, sort_keys=True) == json.dumps(old_proj, sort_keys=True)

    # Idempotent replay
    assert pk6.project_reverse(new_proj) == _legacy_reverse(old_proj, False)

    # Exact inverse including foreign fields
    tagged = copy.deepcopy(new_proj)
    tagged[0]['foreign_tag'] = 'keep-me'
    assert pk6.restore_reverse(tagged) == _legacy_reverse(tagged, True)


def test_pk6_reverse_locator_matching_and_error_parity(frozen):
    # Match by source_locator even when identity_key is swapped, then fail field check
    swapped = copy.deepcopy(frozen['reverse_rows'])
    swapped[0]['identity_key'] = 'rid_wrong'
    with pytest.raises(ValueError, match='PK'):
        _legacy_reverse(swapped, False)
    with pytest.raises(ValueError, match='PK6'):
        pk6.project_reverse(swapped)

    # Unqualified row carrying PK6 disclosure note
    forged = [{'identity_key': 'rid_other', 'source_locator': 'other:2', 'source_disclosure': '[{"historical_reference_review":{}}]'}]
    with pytest.raises(ValueError, match='PK6'):
        pk6.project_reverse(forged)

    # Missing second target row
    with pytest.raises(ValueError, match='PK6'):
        pk6.project_reverse([copy.deepcopy(frozen['reverse_rows'][0])])

    # Duplicate target row
    with pytest.raises(ValueError, match='PK6'):
        pk6.project_reverse([copy.deepcopy(frozen['reverse_rows'][0]), copy.deepcopy(frozen['reverse_rows'][0])])


def test_pk6_daily_projection_and_inverse_match_legacy_for_all_dates(frozen):
    for date, before in frozen['daily'].items():
        with_foreign = copy.deepcopy(before)
        with_foreign[0]['foreign_daily_tag'] = 'preserved'

        old_proj = _legacy_daily(with_foreign, date, False)
        new_proj = pk6.project_daily(with_foreign, date)
        assert new_proj == old_proj

        # Replay of post-edit rows
        assert pk6.project_daily(new_proj, date) == _legacy_daily(old_proj, date, False)

        # Inverse restores reading_order and foreign tag
        old_rest = _legacy_daily(old_proj, date, True)
        new_rest = pk6.restore_daily(new_proj, date)
        assert new_rest == old_rest
        assert new_rest[0]['foreign_daily_tag'] == 'preserved'

    # Non-target date passthrough and rebind guard
    other_rows = [{'identity_key': 'rid_safe', 'source_disclosure': '[]'}]
    assert pk6.project_daily(other_rows, '2026-04-11') == other_rows
    rebound = [{'identity_key': pk6.ERROR_ID, 'source_disclosure': '[]'}]
    with pytest.raises(ValueError, match='PK6'):
        pk6.project_daily(rebound, '2026-04-11')


def test_pk6_authenticate_checks_real_sources():
    proof = pk6.authenticate()
    assert proof['request'] == 'PK6'
    assert proof['version'] == '1.3.10'


# ---------------------------------------------------------------------------
# Engine unit tests across all declarative edit ops and source assertions
# ---------------------------------------------------------------------------

def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_engine_assertions_and_path_safety(tmp_path):
    text_file = tmp_path / 'sources' / 'capture.txt'
    text_file.parent.mkdir(parents=True)
    text_bytes = b'Header Line\nSecond Line\n  Target Line  \n'
    text_file.write_bytes(text_bytes)

    db_file = tmp_path / 'sources' / 'books.db'
    with sqlite3.connect(db_file) as conn:
        conn.execute('CREATE TABLE Books (Id INTEGER, Name TEXT)')
        conn.executemany('INSERT INTO Books VALUES (?, ?)', [(1, 'Genesis'), (2, 'Exodus')])
        conn.commit()

    proof_file = tmp_path / 'sources' / 'proof.json'
    proof_bytes = json.dumps({
        'capture': 'sources/capture.txt',
        'files': {'sources/capture.txt': _sha(text_bytes)},
    }).encode('utf-8')
    proof_file.write_bytes(proof_bytes)

    fixture_file = tmp_path / 'sources' / 'fixture.json.gz'
    fixture_bytes = gzip.compress(json.dumps({
        'reverse_rows': [
            {'identity_key': 'rid_1', 'source_locator': 'loc:1', 'source_disclosure': '[{"source_family":"f"}]'},
        ],
        'daily': {'2026-01-01': [{'identity_key': 'rid_1', 'reading_order': 1, 'source_disclosure': '[]'}]},
    }).encode('utf-8'))
    fixture_file.write_bytes(fixture_bytes)

    spec = {
        'schema': 'lectionary-repair-spec-v1',
        'name': 'UNIT',
        'error_prefix': 'UNIT',
        'fixture': {'path': 'sources/fixture.json.gz', 'sha256': _sha(fixture_bytes)},
        'proof': {'path': 'sources/proof.json', 'sha256': _sha(proof_bytes), 'pinned_files_field': 'files'},
        'assertions': [
            {'type': 'pinned_sha256', 'path': 'sources/capture.txt', 'sha256': _sha(text_bytes)},
            {'type': 'file_contains', 'path': 'sources/capture.txt', 'substring': 'Second Line'},
            {'type': 'file_line_contains', 'path_from_proof': ['capture'], 'line': 2, 'substring': 'Second'},
            {'type': 'file_line_equals', 'path': 'sources/capture.txt', 'line': 3, 'strip': True, 'expected': 'Target Line'},
            {'type': 'sqlite_query', 'path': 'sources/books.db', 'query': 'SELECT Id, Name FROM Books ORDER BY Id', 'expected': [[1, 'Genesis'], [2, 'Exodus']]},
        ],
        'reverse': {'edits': []},
        'daily': {'edits': []},
    }
    layer = repair_engine.RepairLayer(spec, root=tmp_path)
    assert layer.authenticate()['capture'] == 'sources/capture.txt'

    # Fail closed on line drift
    bad_line = copy.deepcopy(spec)
    bad_line['assertions'][3]['expected'] = 'Wrong'
    with pytest.raises(ValueError, match='UNIT'):
        repair_engine.RepairLayer(bad_line, root=tmp_path).authenticate()

    # Fail closed on SQLite drift
    bad_sql = copy.deepcopy(spec)
    bad_sql['assertions'][4]['expected'] = [[1, 'Genesis']]
    with pytest.raises(ValueError, match='UNIT'):
        repair_engine.RepairLayer(bad_sql, root=tmp_path).authenticate()

    # Reject path escapes and symlinks
    with pytest.raises(ValueError, match='escape'):
        repair_engine._read_authenticated('../etc/passwd', root=tmp_path, prefix='UNIT')
    link = tmp_path / 'sources' / 'link.txt'
    link.symlink_to(text_file)
    with pytest.raises(ValueError, match='escape'):
        repair_engine._read_authenticated('sources/link.txt', root=tmp_path, prefix='UNIT')


def test_engine_retire_add_append_disclosure_and_daily_ops(tmp_path):
    fixture_data = {
        'reverse_rows': [
            {
                'identity_key': 'rid_old',
                'source_locator': 'loc:old',
                'canonical_mt_ref': 'Deut 32:1-42',
                'source_disclosure': '[{"source_family":"orig"}]',
                'source_disclosure_count': '1',
            },
            {
                'identity_key': 'rid_retire_only',
                'source_locator': 'loc:ret',
                'canonical_mt_ref': 'Hos 1:1',
                'source_disclosure': '[{"source_family":"orig"}]',
            },
        ],
        'daily': {
            '2026-04-11': [
                {'identity_key': 'rid_keep_1', 'reading_order': 1, 'source_disclosure': '[]'},
                {'identity_key': 'rid_old', 'reading_order': 2, 'source_disclosure': '[]'},
                {'identity_key': 'rid_keep_2', 'reading_order': 3, 'source_disclosure': '[]'},
            ]
        },
    }
    fixture_bytes = json.dumps(fixture_data).encode('utf-8')
    (tmp_path / 'fix.json').write_bytes(fixture_bytes)

    spec = {
        'schema': 'lectionary-repair-spec-v1',
        'name': 'OPS',
        'error_prefix': 'OPS',
        'fixture': {'path': 'fix.json', 'sha256': _sha(fixture_bytes)},
        'reverse': {
            'forbidden_disclosure_keys': ['audit_note'],
            'edits': [
                {
                    'op': 'attach_disclosure_note',
                    'target_identity_key': 'rid_old',
                    'mode': 'append',
                    'disclosure_key': 'audit_note',
                    'extra': {'source_family': 'audit_note', 'reason': 'endpoint_update'},
                },
                {
                    'op': 'retire_row',
                    'target_identity_key': 'rid_old',
                    'removed_marker': 'removed_by_OPS',
                    'removal_effective_version': '1.9.0',
                    'extra_fields': {'superseded_by_identity_key': 'rid_new'},
                },
                {
                    'op': 'retire_row',
                    'target_identity_key': 'rid_retire_only',
                    'removed_marker': 'removed_only',
                    'removal_effective_version': '1.9.0',
                },
                {
                    'op': 'add_row',
                    'position': {'after_identity_key': 'rid_old'},
                    'row': {
                        'identity_key': 'rid_new',
                        'source_locator': 'loc:new',
                        'canonical_mt_ref': 'Deut 32:1-43',
                        'source_disclosure': '[]',
                    },
                },
            ],
        },
        'daily': {
            'edits': [
                {'op': 'remove_from_daily', 'target_identity_key': 'rid_old', 'renumber_reading_order': True},
                {
                    'op': 'add_row',
                    'position': {'after_identity_key': 'rid_keep_1'},
                    'renumber_reading_order': True,
                    'row': {'identity_key': 'rid_new', 'reading_order': 99, 'source_disclosure': '[]'},
                },
            ],
        },
    }
    layer = repair_engine.RepairLayer(spec, root=tmp_path)

    # Reverse forward -> idempotent -> inverse
    rev_before = copy.deepcopy(fixture_data['reverse_rows'])
    rev_after = layer.project_reverse(rev_before)
    assert [r['identity_key'] for r in rev_after] == ['rid_old', 'rid_new', 'rid_retire_only']
    assert rev_after[0]['active'] is False
    assert rev_after[0]['source_disclosure_count'] == '2'
    assert rev_after[2]['removed_marker'] == 'removed_only'
    # Idempotency (both disclosure-modified and retire-only rows)
    assert layer.project_reverse(rev_after) == rev_after
    # Exact inverse
    assert layer.restore_reverse(rev_after) == rev_before

    # Forged added row is rejected on inverse
    tampered_rev = copy.deepcopy(rev_after)
    tampered_rev[1]['canonical_mt_ref'] = 'Deut 32:1-99'
    with pytest.raises(ValueError, match='OPS'):
        layer.restore_reverse(tampered_rev)

    # Missing added row is rejected on inverse
    with pytest.raises(ValueError, match='OPS'):
        layer.restore_reverse([rev_after[0], rev_after[2]])

    # Daily remove + add + renumber -> idempotent -> inverse
    day_before = copy.deepcopy(fixture_data['daily']['2026-04-11'])
    day_before[0]['foreign'] = 'x'
    day_after = layer.project_daily(day_before, '2026-04-11')
    assert [r['identity_key'] for r in day_after] == ['rid_keep_1', 'rid_new', 'rid_keep_2']
    assert [r['reading_order'] for r in day_after] == [1, 2, 3]
    assert layer.project_daily(day_after, '2026-04-11') == day_after
    day_restored = layer.restore_daily(day_after, '2026-04-11')
    assert day_restored == day_before
    assert day_restored[0]['foreign'] == 'x'

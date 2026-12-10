"""Proof that a typical multi-edit release correction needs zero new Python."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

import repair_engine

ROOT = Path(__file__).resolve().parents[1]
RETIRED_ID = 'rid_51b705f0fe56936ed731'
COMPANION_ID = 'rid_4bd7efb34bc72cf518de'
SUCCESSOR_ID = 'rid_demo_successor_1_99'
DISCLOSURE_KEY = 'demo_release_correction_note'


def _demo_correction_spec() -> dict:
    """In-memory-only spec combining retire, add successor, disclosure, daily remove + renumber."""
    return {
        'schema': 'lectionary-repair-spec-v1',
        'name': 'DEMO_RELEASE_CORRECTION',
        'error_prefix': 'Demo correction',
        'mode': 'row_edits',
        'fixture': {
            'path': 'sources/revelation-review-1.3.10/published-1.3.9-PK6-targets.json.gz',
            'sha256': '92dfe0ff360c8a10b7771ec089d76a734b1585f0979202f83a8829354c48857a',
        },
        'proof': {
            'path': 'sources/revelation-review-1.3.10/PK6-source-review.json',
            'sha256': '337e30219dd476a21d7cc98734589efe1cb766acbc896d02866ec432555f35eb',
            'pinned_files_field': 'files',
        },
        'assertions': [
            {
                'type': 'pinned_sha256',
                'path': 'sources/katameros-api/Core/Factories/Feasts/PaschaFriday.cs',
                'sha256': '8d0b0ebe09ea8b4fbcc4fbb0d395bead0b1468c44d2ffc8876d3800c76dbf164',
            },
            {
                'type': 'file_contains',
                'path': 'sources/katameros-api/Core/Factories/Feasts/PaschaFriday.cs',
                'substring': 'MakeOldTestament("29.2:1-3*@+29.2:10-11")',
                'error': 'Demo correction source context drift',
            },
        ],
        'reverse': {
            'fixture_key': 'reverse_rows',
            'match_mode': 'identity_or_locator',
            'require_all_targets': True,
            'forbidden_disclosure_keys': [DISCLOSURE_KEY],
            'edits': [
                {
                    'op': 'attach_disclosure_note',
                    'target_identity_key': COMPANION_ID,
                    'disclosure_key': DISCLOSURE_KEY,
                    'mode': 'merge_into_sources',
                    'include_proof': True,
                    'extra': {
                        'disposition': 'retained_companion_verified',
                        'proof_path': '$proof.path',
                        'proof_sha256': '$proof.sha256',
                    },
                },
                {
                    'op': 'retire_row',
                    'target_identity_key': RETIRED_ID,
                    'active': False,
                    'status': 'removed',
                    'current_status': 'historical_witness',
                    'removed_marker': 'removed_by_demo_correction',
                    'removal_effective_version': '1.99.0',
                },
                {
                    'op': 'add_row',
                    'from_identity_key': RETIRED_ID,
                    'position': {'after_identity_key': RETIRED_ID},
                    'fields': {
                        'identity_key': SUCCESSOR_ID,
                        'source_locator': 'sources/katameros-api/Core/Factories/Feasts/PaschaFriday.cs:line 10',
                        'canonical_mt_ref': 'Joel 2:1-3',
                        'canonical_lxx_ref': 'Joel 2:1-3',
                        'display_ref': 'Joel 2:1-3',
                        'current_status': 'current_confirmed_coptic_reader',
                        'removed_marker': '',
                    },
                    'post_edits': [
                        {
                            'op': 'attach_disclosure_note',
                            'disclosure_key': DISCLOSURE_KEY,
                            'mode': 'merge_into_sources',
                            'include_proof': True,
                            'extra': {'disposition': 'source_qualified_successor'},
                        }
                    ],
                },
            ],
        },
        'daily': {
            'fixture_key': 'daily',
            'forbidden_disclosure_keys': [DISCLOSURE_KEY],
            'edits': [
                {
                    'op': 'remove_from_daily',
                    'target_identity_key': RETIRED_ID,
                    'dates': ['2026-04-10'],
                    'renumber_reading_order': True,
                }
            ],
        },
    }


def test_test_only_spec_is_never_registered_or_published():
    registry = json.loads((ROOT / 'repairs' / 'registry.json').read_text(encoding='utf-8'))
    assert all(entry['id'] != 'demo_release_correction' for entry in registry['layers'])
    assert not (ROOT / 'repairs' / 'demo_release_correction.json').exists()


def test_typical_correction_round_trip_on_in_memory_real_fixture():
    layer = repair_engine.RepairLayer(_demo_correction_spec(), root=ROOT)
    baseline = layer.baseline()

    # Reverse projection with unrelated context row + preserved foreign field
    unrelated = {
        'identity_key': 'rid_unrelated_context',
        'source_locator': 'out/data/unrelated:1',
        'source_disclosure': '[]',
        'foreign_tag': 'keep_me',
    }
    rev_input = copy.deepcopy(baseline['reverse_rows']) + [unrelated]
    rev_input[0]['foreign_reverse_cell'] = 'preserve_across_retire'

    rev_after = layer.project_rows(rev_input)
    assert [r['identity_key'] for r in rev_after] == [
        RETIRED_ID,
        SUCCESSOR_ID,
        COMPANION_ID,
        'rid_unrelated_context',
    ]
    assert rev_after[0]['removed_marker'] == 'removed_by_demo_correction'
    assert rev_after[0]['removal_effective_version'] == '1.99.0'
    assert rev_after[0]['active'] is False
    assert rev_after[0]['foreign_reverse_cell'] == 'preserve_across_retire'

    successor_sources = json.loads(rev_after[1]['source_disclosure'])
    assert successor_sources[0][DISCLOSURE_KEY]['disposition'] == 'source_qualified_successor'
    companion_sources = json.loads(rev_after[2]['source_disclosure'])
    assert companion_sources[0][DISCLOSURE_KEY]['proof_sha256'] == layer.proof_cfg['sha256']

    # Idempotent reverse replay & exact inverse restoration
    assert layer.project_rows(rev_after) == rev_after
    assert layer.restore_rows(rev_after) == rev_input

    # Date-scoped daily removal + renumbering on 2026-04-10, exact inverse, and other dates untouched
    day_input = copy.deepcopy(baseline['daily']['2026-04-10'])
    day_input[0]['foreign_daily_cell'] = 'preserved'
    day_after = layer.project_rows(day_input, date='2026-04-10')
    assert len(day_after) == len(day_input) - 1
    assert all(r['identity_key'] != RETIRED_ID for r in day_after)
    assert [r['reading_order'] for r in day_after] == list(range(1, len(day_after) + 1))
    assert day_after[0]['foreign_daily_cell'] == 'preserved'

    assert layer.project_rows(day_after, date='2026-04-10') == day_after
    assert layer.restore_rows(day_after, date='2026-04-10') == day_input

    untouched_day = copy.deepcopy(baseline['daily']['2027-04-30'])
    assert layer.project_rows(untouched_day, date='2027-04-30') == untouched_day
    assert layer.restore_rows(untouched_day, date='2027-04-30') == untouched_day


def test_typical_correction_negative_fail_closed_cases():
    # 1. Wrong source hash
    bad_hash_spec = _demo_correction_spec()
    bad_hash_spec['assertions'][0]['sha256'] = '0' * 64
    bad_hash_layer = repair_engine.RepairLayer(bad_hash_spec, root=ROOT)
    baseline = repair_engine.RepairLayer(_demo_correction_spec(), root=ROOT).baseline()
    with pytest.raises(ValueError, match='source authentication failed'):
        bad_hash_layer.project_rows(copy.deepcopy(baseline['reverse_rows']))

    layer = repair_engine.RepairLayer(_demo_correction_spec(), root=ROOT)

    # 2. Ambiguous / duplicated target in reverse
    duplicated_rev = copy.deepcopy(baseline['reverse_rows']) + [copy.deepcopy(baseline['reverse_rows'][0])]
    with pytest.raises(ValueError, match='duplicated or ambiguous'):
        layer.project_rows(duplicated_rev)

    # 3. Wrong date (protected target or disclosure on non-target date)
    wrong_date_rows = [{'identity_key': RETIRED_ID, 'source_disclosure': '[]'}]
    with pytest.raises(ValueError, match='wrong daily date'):
        layer.project_rows(wrong_date_rows, date='2026-04-11')

    # 4. Disclosure note attached to an unqualified row
    forged_unrelated = [{
        'identity_key': 'rid_not_a_target',
        'source_locator': 'out/data/other:99',
        'source_disclosure': json.dumps([{'source_family': 'other', DISCLOSURE_KEY: {'forged': True}}]),
    }]
    forged_rev = copy.deepcopy(baseline['reverse_rows']) + forged_unrelated
    with pytest.raises(ValueError, match='unqualified context'):
        layer.project_rows(forged_rev)

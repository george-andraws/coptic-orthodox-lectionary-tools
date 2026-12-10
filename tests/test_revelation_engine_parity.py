"""Old-vs-new parity tests for revelation_release_repairs on the real fixture."""
from __future__ import annotations

import copy
import json

import pytest

import revelation_release_repairs as repair


def _legacy_authenticate_endpoint():
    lines = repair._read(repair.CAPTURE, repair.CAPTURE_SHA256).decode().splitlines()
    if (
        lines[0] != 'Midnight Praises'
        or lines[198] != '\tSecond Praise of Moses the Prophet (Deuteronomy 32:1-43)'
        or lines[286] != '43 “Rejoice, O Gentiles, with His people; For He will avenge the blood of His servants, And render vengeance to His adversaries; He will provide atonement for His land and His people.”'
        or not lines[290].startswith('\tThe Prayer of Hannah, Mother of Samuel')
    ):
        raise ValueError('PK2 retained heading/body boundary mismatch')
    return {
        'request': 'PK2',
        'version': '1.3.10',
        'source_path': repair.CAPTURE,
        'source_sha256': repair.CAPTURE_SHA256,
        'heading_line': 199,
        'last_verse_line': 287,
        'printed_ref': 'Deuteronomy 32:1-43',
        'prior_ref': 'Deut 32:1-42',
        'fresh_app_verification': False,
        'recurrence': 'unchanged predecessor Bright Saturday 2026..2028',
        'qualification': 'retained English service endpoint; not exact cross-edition text equivalence',
    }


def _legacy_variants(original, date, proof):
    if original['identity_key'] != repair.OLD_ID:
        new = copy.deepcopy(original)
        new['display_ref'] = original['display_ref'].split(' (Reader')[0]
        if new['display_ref'] == original['display_ref']:
            raise ValueError('PK11 unexpected retained display format')
        disclosures = json.loads(original['source_disclosure'])
        for source in disclosures:
            source['display_reference_review'] = {
                'request': 'PK11',
                'version': '1.3.10',
                'raw_display_ref': original['display_ref'],
                'display_ref': new['display_ref'],
                'canonical_alignment': 'unchanged_hold',
            }
        new['source_disclosure'] = repair._json(disclosures)
        return [new]
    new = copy.deepcopy(original)
    new.update(
        identity_key=repair.NEW_ID,
        display_ref=repair.NEW_REF,
        canonical_mt_ref=repair.NEW_REF,
        canonical_lxx_ref=repair.NEW_REF,
        current_status='current_confirmed_coptic_reader',
        source_locator=(
            original['source_locator']
            + '; corrected_endpoint_source='
            + repair.CAPTURE
            + ':199-290; sha256='
            + repair.CAPTURE_SHA256
        ),
    )
    spans = json.loads(original['spans_json'])
    for span in spans:
        span.update(
            source_ref=repair.NEW_REF,
            canonical_mt_ref=repair.NEW_REF,
            canonical_lxx_ref=repair.NEW_REF,
            verse_end=43,
        )
    new['spans_json'] = json.dumps(spans, ensure_ascii=False, sort_keys=True)
    disclosures = json.loads(original['source_disclosure'])
    for source in disclosures:
        source['endpoint_review'] = proof
    new['source_disclosure'] = repair._json(disclosures)
    if date is not None:
        return [new]
    retired = copy.deepcopy(original)
    retired.update(
        active=False,
        status='removed',
        removed_marker='removed_by_PK2_endpoint_review',
        removal_effective_version='1.3.10',
        superseded_by_ref=repair.NEW_REF,
        superseded_by_identity_key=repair.NEW_ID,
    )
    new.update(
        provenance='Source-derived Bright Saturday endpoint correction from retained Coptic Reader',
        source_title='Bright Saturday source-derived endpoint correction (retained Coptic Reader)',
        source_edition='Retained English service endpoint; not fresh app verification or exact cross-edition text equivalence',
    )
    return [retired, new]


def _legacy_related(row, known):
    same_context = all(row.get(f, '') == known.get(f, '') for f in repair.CONTEXT)
    same_id = row.get('identity_key') == known.get('identity_key')
    same_locator = row.get('source_locator') == known.get('source_locator')
    return same_id and (same_context or same_locator) or same_locator and same_context


def _legacy_transform(rows, date, inverse):
    frozen = repair.baseline()
    proof = _legacy_authenticate_endpoint()
    originals = frozen['reverse_rows'] if date is None else frozen['daily'].get(date, [])
    pairs = [(original, _legacy_variants(original, date, proof)) for original in originals]
    all_known = list(frozen['reverse_rows']) + [r for values in frozen['daily'].values() for r in values]
    all_known += [
        v for original in frozen['reverse_rows']
        if original['identity_key'] == repair.OLD_ID
        for v in _legacy_variants(original, None, proof)
    ]
    matches = [[] for _ in pairs]
    output = []
    for row in rows:
        candidates = [
            i for i, (old, variants) in enumerate(pairs)
            if any(_legacy_related(row, known) for known in [old] + variants)
        ]
        if len(candidates) > 1:
            raise ValueError('PK ambiguous source context')
        if not candidates:
            if (
                any(_legacy_related(row, known) for known in all_known)
                or 'display_reference_review' in row.get('source_disclosure', '')
                or 'endpoint_review' in row.get('source_disclosure', '')
            ):
                raise ValueError('PK source/context rebound or wrong daily date')
            output.append(copy.deepcopy(row))
            continue
        i = candidates[0]
        old, variants = pairs[i]
        matches[i].append((len(output), row))
        if inverse:
            output.append(None)
        else:
            if row.get('display_ref') != old['display_ref'] or row.get('removed_marker') != old.get('removed_marker'):
                restored = _legacy_transform(rows, date, True)
                return _legacy_transform(restored, date, False)
            repair._check(row, old)
            output.extend(repair._rewrite(row, old, v) for v in variants)
    for (old, variants), group in zip(pairs, matches):
        expected_count = len(variants) if inverse else 1
        if len(group) != expected_count:
            raise ValueError('PK target membership missing or duplicated')
        if inverse:
            for (_, row), expected in zip(group, variants):
                repair._check(row, expected)
            restored = repair._rewrite(group[0][1], variants[0], old)
            for (_, row), expected in zip(group[1:], variants[1:]):
                for key in row.keys() - expected.keys():
                    if key in restored and repair._json(restored[key]) != repair._json(row[key]):
                        raise ValueError('PK conflicting foreign fields')
                    restored[key] = copy.deepcopy(row[key])
            output[group[0][0]] = restored
    return [row for row in output if row is not None]


@pytest.fixture(scope='module')
def frozen():
    return repair.baseline()


def test_revelation_reverse_projection_replay_and_inverse_match_legacy(frozen):
    unrelated = {
        'identity_key': 'rid_unrelated',
        'source_locator': 'other:1',
        'occasion': 'Other',
        'service_section': 'Liturgy',
        'service_hour': '',
        'slot': 'Psalm',
        'calendar_keys': 'Other',
        'source_disclosure': '[]',
    }
    before = [copy.deepcopy(frozen['reverse_rows'][0]), unrelated] + copy.deepcopy(frozen['reverse_rows'][1:])
    old_proj = _legacy_transform(before, None, False)
    new_proj = repair.project_rows(before)
    assert new_proj == old_proj
    assert json.dumps(new_proj, sort_keys=True) == json.dumps(old_proj, sort_keys=True)

    # Idempotent replay
    assert repair.project_rows(new_proj) == _legacy_transform(old_proj, None, False)

    # Exact inverse including foreign field preservation
    tagged = copy.deepcopy(new_proj)
    tagged[0]['foreign_tag'] = 'keep-me'
    assert repair.restore_rows(tagged) == _legacy_transform(tagged, None, True)

    # Conflicting foreign fields between split PK2 variants rejected identically
    retired = next(r for r in tagged if r['identity_key'] == repair.OLD_ID)
    successor = next(r for r in tagged if r['identity_key'] == repair.NEW_ID)
    retired['foreign_conflict'] = 'a'
    successor['foreign_conflict'] = 'b'
    with pytest.raises(ValueError, match='PK conflicting foreign fields'):
        _legacy_transform(tagged, None, True)
    with pytest.raises(ValueError, match='PK conflicting foreign fields'):
        repair.restore_rows(tagged)


def test_revelation_daily_all_dates_match_legacy(frozen):
    for date, before in frozen['daily'].items():
        tagged = copy.deepcopy(before)
        tagged[0]['foreign_day_tag'] = 'keep'

        old_proj = _legacy_transform(tagged, date, False)
        new_proj = repair.project_rows(tagged, date=date)
        assert new_proj == old_proj
        assert json.dumps(new_proj, sort_keys=True) == json.dumps(old_proj, sort_keys=True)

        assert repair.project_rows(new_proj, date=date) == _legacy_transform(old_proj, date, False)
        assert repair.restore_rows(new_proj, date=date) == _legacy_transform(old_proj, date, True)

    # Non-target date passthrough and rebound guard
    assert repair.project_rows([], date='2026-04-12') == []
    rebound = [copy.deepcopy(frozen['daily']['2026-04-11'][0])]
    with pytest.raises(ValueError, match='PK source/context rebound'):
        _legacy_transform(rebound, '2026-04-12', False)
    with pytest.raises(ValueError, match='PK source/context rebound'):
        repair.project_rows(rebound, date='2026-04-12')

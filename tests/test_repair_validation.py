"""Strict schema and registry validation tests for declarative repair specs."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

import repair_engine
import repair_schema
from tests.test_declarative_correction_workflow import _demo_correction_spec

ROOT = Path(__file__).resolve().parents[1]
VALID_HEX = 'a' * 64


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _make_minimal_workspace(tmp_path: Path) -> tuple[Path, dict]:
    """Create minimal valid source files, proof, and row_edits spec inside tmp_path."""
    sources = tmp_path / 'sources'
    sources.mkdir(parents=True)
    fix_bytes = b'{"reverse_rows": [], "daily": {}}\n'
    (sources / 'fix.json').write_bytes(fix_bytes)
    proof_bytes = json.dumps({'capture': 'sources/sample.txt'}).encode('utf-8')
    (sources / 'proof.json').write_bytes(proof_bytes)
    sample_bytes = b'Line one\nLine two\n'
    (sources / 'sample.txt').write_bytes(sample_bytes)

    spec = {
        'schema': repair_schema.SPEC_SCHEMA,
        'name': 'VAL_TEST',
        'error_prefix': 'ValTest',
        'mode': 'row_edits',
        'fixture': {'path': 'sources/fix.json', 'sha256': _sha(fix_bytes)},
        'proof': {'path': 'sources/proof.json', 'sha256': _sha(proof_bytes)},
        'assertions': [
            {'type': 'pinned_sha256', 'path': 'sources/sample.txt', 'sha256': _sha(sample_bytes)},
        ],
        'reverse': {
            'edits': [
                {
                    'op': 'attach_disclosure_note',
                    'target_identity_key': 'rid_1',
                    'disclosure_key': 'review_note',
                    'mode': 'merge_into_sources',
                    'include_proof': True,
                    'extra': {'proof_sha256': '$proof.sha256'},
                },
                {
                    'op': 'add_row',
                    'from_identity_key': 'rid_1',
                    'position': {'after_identity_key': 'rid_1'},
                    'fields': {'identity_key': 'rid_2'},
                },
            ],
        },
        'daily': {
            'edits': [
                {'op': 'remove_from_daily', 'target_identity_key': 'rid_1', 'renumber_reading_order': True},
            ],
        },
    }
    return tmp_path, spec


def test_real_repairs_registry_template_and_demo_spec_validate_strictly():
    registry = repair_schema.validate_registry('repairs/registry.json', root=ROOT, check_paths_exist=True)
    for entry in registry['layers']:
        loaded = repair_engine.load_spec(entry['spec'], root=ROOT)
        assert loaded['name'] == entry['spec_name']

    template_spec = json.loads((ROOT / 'docs' / 'templates' / 'correction-template.json').read_text(encoding='utf-8'))
    repair_schema.validate_spec(template_spec, root=ROOT, check_paths_exist=True)
    repair_engine.RepairLayer(template_spec, root=ROOT).authenticate()

    demo_spec = _demo_correction_spec()
    repair_schema.validate_spec(demo_spec, root=ROOT, check_paths_exist=True)
    repair_engine.RepairLayer(demo_spec, root=ROOT).authenticate()


def test_rejects_unknown_keys_at_every_level(tmp_path):
    root, base = _make_minimal_workspace(tmp_path)

    # Top-level unknown key & cross-mode key
    bad = copy.deepcopy(base)
    bad['typo_key'] = True
    with pytest.raises(ValueError, match='unknown key.*spec'):
        repair_schema.validate_spec(bad, root=root)

    cross = copy.deepcopy(base)
    cross['daily_reorder'] = {}
    with pytest.raises(ValueError, match='unknown key.*spec'):
        repair_schema.validate_spec(cross, root=root)

    # Fixture & secondary_fixtures
    bad_fix = copy.deepcopy(base)
    bad_fix['fixture']['unexpected'] = 1
    with pytest.raises(ValueError, match='unknown key.*fixture'):
        repair_schema.validate_spec(bad_fix, root=root)

    bad_sec = copy.deepcopy(base)
    bad_sec['secondary_fixtures'] = {'extra': {'path': 'sources/fix.json', 'sha256': VALID_HEX, 'bad': 1}}
    with pytest.raises(ValueError, match='unknown key.*secondary_fixtures\\.extra'):
        repair_schema.validate_spec(bad_sec, root=root)

    # Proof & assertions
    bad_proof = copy.deepcopy(base)
    bad_proof['proof']['bogus'] = 'x'
    with pytest.raises(ValueError, match='unknown key.*proof'):
        repair_schema.validate_spec(bad_proof, root=root)

    bad_lit_proof = copy.deepcopy(base)
    bad_lit_proof['proof'] = {'literal': {'ok': 1}, 'extra_top': 2}
    with pytest.raises(ValueError, match='unknown key.*proof'):
        repair_schema.validate_spec(bad_lit_proof, root=root)

    bad_assert = copy.deepcopy(base)
    bad_assert['assertions'][0]['unexpected_flag'] = True
    with pytest.raises(ValueError, match='unknown key.*assertions\\[0\\]'):
        repair_schema.validate_spec(bad_assert, root=root)

    # reverse / daily sections & edits & position
    bad_rev = copy.deepcopy(base)
    bad_rev['reverse']['typo'] = 1
    with pytest.raises(ValueError, match='unknown key.*reverse'):
        repair_schema.validate_spec(bad_rev, root=root)

    bad_rev_edit = copy.deepcopy(base)
    bad_rev_edit['reverse']['edits'][0]['extra_typo'] = 1
    with pytest.raises(ValueError, match='unknown key.*reverse\\.edits\\[0\\]'):
        repair_schema.validate_spec(bad_rev_edit, root=root)

    bad_pos = copy.deepcopy(base)
    bad_pos['reverse']['edits'][1]['position'] = {'after_identity_key': 'rid_1', 'index': 0}
    with pytest.raises(ValueError, match='unsupported add_row position'):
        repair_schema.validate_spec(bad_pos, root=root)

    bad_day = copy.deepcopy(base)
    bad_day['daily']['typo'] = 1
    with pytest.raises(ValueError, match='unknown key.*daily'):
        repair_schema.validate_spec(bad_day, root=root)

    bad_day_edit = copy.deepcopy(base)
    bad_day_edit['daily']['edits'][0]['typo'] = 1
    with pytest.raises(ValueError, match='unknown key.*daily\\.edits\\[0\\]'):
        repair_schema.validate_spec(bad_day_edit, root=root)


def test_rejects_unknown_keys_in_specialized_modes():
    rev_spec = copy.deepcopy(repair_engine.load_spec('repairs/revelation_release.json', root=ROOT))
    bad = copy.deepcopy(rev_spec)
    bad['variant_groups']['bogus'] = 1
    with pytest.raises(ValueError, match='unknown key.*variant_groups'):
        repair_schema.validate_spec(bad, root=ROOT)

    bad = copy.deepcopy(rev_spec)
    bad['variant_rules'][0]['bogus'] = 1
    with pytest.raises(ValueError, match='unknown key.*variant_rules\\[0\\]'):
        repair_schema.validate_spec(bad, root=ROOT)

    gf_spec = copy.deepcopy(repair_engine.load_spec('repairs/good_friday_order.json', root=ROOT))
    gf_spec['daily_reorder']['bogus'] = 1
    with pytest.raises(ValueError, match='unknown key.*daily_reorder'):
        repair_schema.validate_spec(gf_spec, root=ROOT)

    hw_spec = copy.deepcopy(repair_engine.load_spec('repairs/holy_week_continuation.json', root=ROOT))
    for mutator, pattern in [
        (lambda s: s['exact_snapshot'].__setitem__('bogus', 1), 'unknown key.*exact_snapshot'),
        (lambda s: s['exact_snapshot']['reverse'].__setitem__('bogus', 1), 'unknown key.*exact_snapshot\\.reverse'),
        (lambda s: s['exact_snapshot']['daily'].__setitem__('bogus', 1), 'unknown key.*exact_snapshot\\.daily'),
        (lambda s: s['exact_snapshot']['daily']['groups'][0].__setitem__('bogus', 1), 'unknown key.*groups\\[0\\]'),
    ]:
        bad = copy.deepcopy(hw_spec)
        mutator(bad)
        with pytest.raises(ValueError, match=pattern):
            repair_schema.validate_spec(bad, root=ROOT)

    jf_spec = copy.deepcopy(repair_engine.load_spec('repairs/jeremiah_followup.json', root=ROOT))
    for mutator, pattern in [
        (lambda s: s['exact_snapshot']['witness_rules'].__setitem__('bogus', 1), 'unknown key.*witness_rules'),
        (lambda s: s['exact_snapshot']['witness_rules']['proof_base'].__setitem__('bogus', 1), 'unknown key.*proof_base'),
        (lambda s: s['exact_snapshot']['witness_rules']['default_source'].__setitem__('bogus', 1), 'unknown key.*default_source'),
    ]:
        bad = copy.deepcopy(jf_spec)
        mutator(bad)
        with pytest.raises(ValueError, match=pattern):
            repair_schema.validate_spec(bad, root=ROOT)


@pytest.mark.parametrize(
    ('mutator', 'pattern'),
    [
        (lambda s: s['fixture'].pop('sha256'), 'missing required key.*fixture'),
        (lambda s: s['proof'].pop('path'), 'missing required key.*proof'),
        (lambda s: s['assertions'].__setitem__(0, {'type': 'file_line_equals', 'path': 'sources/sample.txt', 'line': 1}), 'missing required key.*assertions\\[0\\]'),
        (lambda s: s['assertions'].__setitem__(0, {'type': 'pinned_sha256', 'sha256': VALID_HEX}), 'exactly one of path or path_from_proof'),
        (lambda s: (s.pop('proof'), s['assertions'].__setitem__(0, {'type': 'file_contains', 'path_from_proof': ['capture'], 'substring': 'x'})), 'requires a top-level proof'),
        (lambda s: s['reverse']['edits'].__setitem__(0, {'op': 'retire_row', 'removed_marker': 'x', 'removal_effective_version': '1.0.0'}), 'requires a target selector'),
        (lambda s: s['reverse']['edits'].__setitem__(0, {'op': 'retire_row', 'target_identity_key': 'rid_1'}), 'missing required key.*reverse\\.edits\\[0\\]'),
        (lambda s: (s.pop('proof'), s['reverse']['edits'][0].__setitem__('target_identity_key', 'rid_1')), 'include_proof requires a top-level proof'),
        (lambda s: s['reverse']['edits'].__setitem__(1, {'op': 'add_row', 'position': {'index': 0}}), 'exactly one of row or from_identity_key'),
        (lambda s: s['reverse']['edits'].__setitem__(1, {'op': 'add_row', 'position': {'index': 0}, 'row': {'identity_key': 'x'}, 'from_identity_key': 'rid_1'}), 'exactly one of row or from_identity_key'),
        (lambda s: s['reverse']['edits'].append({'op': 'remove_from_daily', 'target_identity_key': 'rid_1'}), 'only allowed in daily\\.edits'),
        (lambda s: s['reverse'].pop('edits'), 'missing required key.*reverse'),
    ],
)
def test_rejects_missing_or_invalid_building_block_fields(tmp_path, mutator, pattern):
    root, base = _make_minimal_workspace(tmp_path)
    mutator(base)
    with pytest.raises(ValueError, match=pattern):
        repair_schema.validate_spec(base, root=root)


@pytest.mark.parametrize(
    'bad_sha',
    [
        'A' * 64,
        'a' * 63,
        'a' * 65,
        'g' + '0' * 63,
        '',
        12345,
    ],
)
def test_rejects_malformed_sha256(tmp_path, bad_sha):
    root, base = _make_minimal_workspace(tmp_path)
    bad = copy.deepcopy(base)
    bad['assertions'][0]['sha256'] = bad_sha
    with pytest.raises(ValueError, match='invalid sha256'):
        repair_schema.validate_spec(bad, root=root)

    # Literal *_sha256 inside proof.literal or extra is also checked (non-$ template)
    bad_lit = copy.deepcopy(base)
    bad_lit['proof'] = {'literal': {'source_sha256': bad_sha}}
    bad_lit['assertions'] = []
    with pytest.raises(ValueError, match='invalid sha256'):
        repair_schema.validate_spec(bad_lit, root=root)


@pytest.mark.parametrize(
    'bad_path',
    [
        'sources/does_not_exist.txt',
        '../outside.txt',
        '/abs/path.txt',
        'sources\\sample.txt',
        'sources/sample.txt/',
        'sources//sample.txt',
        '',
    ],
)
def test_rejects_invalid_or_missing_paths(tmp_path, bad_path):
    root, base = _make_minimal_workspace(tmp_path)
    bad = copy.deepcopy(base)
    bad['assertions'][0]['path'] = bad_path
    with pytest.raises(ValueError, match='ValTest'):
        repair_schema.validate_spec(bad, root=root)


def test_rejects_symlink_paths(tmp_path):
    root, base = _make_minimal_workspace(tmp_path)
    link = root / 'sources' / 'symlinked.txt'
    link.symlink_to(root / 'sources' / 'sample.txt')
    bad = copy.deepcopy(base)
    bad['assertions'][0]['path'] = 'sources/symlinked.txt'
    with pytest.raises(ValueError, match='symlink'):
        repair_schema.validate_spec(bad, root=root)


def test_registry_and_spec_membership_validation(tmp_path):
    root, base = _make_minimal_workspace(tmp_path)
    repairs_dir = root / 'repairs'
    repairs_dir.mkdir()
    spec_path = repairs_dir / 'alpha.json'
    spec_path.write_text(json.dumps(base), encoding='utf-8')
    registry = {
        'schema': repair_schema.REGISTRY_SCHEMA,
        'layers': [
            {
                'id': 'alpha',
                'spec': 'repairs/alpha.json',
                'spec_name': 'VAL_TEST',
                'module': 'alpha_mod',
                'release_version': '1.0.0',
                'scope': ['reverse', 'daily'],
                'apply_stage': 'release',
            }
        ],
    }
    reg_path = repairs_dir / 'registry.json'
    reg_path.write_text(json.dumps(registry), encoding='utf-8')

    # Valid 1-to-1 registry succeeds on load_spec
    loaded = repair_engine.load_spec('repairs/alpha.json', root=root)
    assert loaded['name'] == 'VAL_TEST'

    # Unregistered repairs/*.json fails both validate_registry and load_spec
    (repairs_dir / 'beta.json').write_text(json.dumps(base), encoding='utf-8')
    with pytest.raises(ValueError, match='unregistered=.*repairs/beta.json'):
        repair_schema.validate_registry(root=root)
    with pytest.raises(ValueError, match='unregistered=.*repairs/beta.json'):
        repair_engine.load_spec('repairs/alpha.json', root=root)
    (repairs_dir / 'beta.json').unlink()

    # Duplicate entry in registry
    dup_reg = copy.deepcopy(registry)
    dup_reg['layers'].append(dict(registry['layers'][0], id='alpha_dup', spec_name='OTHER'))
    reg_path.write_text(json.dumps(dup_reg), encoding='utf-8')
    with pytest.raises(ValueError, match='more than once'):
        repair_schema.validate_registry(root=root)

    # Unknown key in registry entry
    bad_reg = copy.deepcopy(registry)
    bad_reg['layers'][0]['extra'] = 1
    reg_path.write_text(json.dumps(bad_reg), encoding='utf-8')
    with pytest.raises(ValueError, match='unknown key.*layers\\[0\\]'):
        repair_schema.validate_registry(root=root)

    # spec_name mismatch
    mismatch_reg = copy.deepcopy(registry)
    mismatch_reg['layers'][0]['spec_name'] = 'WRONG_NAME'
    reg_path.write_text(json.dumps(mismatch_reg), encoding='utf-8')
    with pytest.raises(ValueError, match='spec_name mismatch'):
        repair_schema.validate_registry(root=root)

    # Invalid apply_stage
    stage_reg = copy.deepcopy(registry)
    stage_reg['layers'][0]['apply_stage'] = 'bogus_stage'
    reg_path.write_text(json.dumps(stage_reg), encoding='utf-8')
    with pytest.raises(ValueError, match='invalid apply_stage'):
        repair_schema.validate_registry(root=root)

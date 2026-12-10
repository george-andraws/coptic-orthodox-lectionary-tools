"""Strict schema validation for declarative repair specs and registry manifests.

All `repairs/*.json` files and `repairs/registry.json` are validated on load using
standard-library checks only (no third-party schema runtime dependency). Unknown keys
are rejected at every structural level so hand-edited typos fail closed.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import source_paths

ROOT = Path(__file__).resolve().parent
SPEC_SCHEMA = 'lectionary-repair-spec-v1'
REGISTRY_SCHEMA = 'lectionary-repair-registry-v1'

_SHA256_RE = re.compile(r'^[0-9a-f]{64}$')
_VALID_MODES = frozenset({'row_edits', 'variant_groups', 'daily_reorder', 'exact_snapshot'})
_VALID_FIXTURE_FORMATS = frozenset({'json', 'json.gz', 'jsonl.gz'})
_VALID_MATCH_MODES = frozenset({'identity_key', 'identity_or_locator'})
_VALID_DAILY_LAYOUTS = frozenset({'flat', 'by_year'})
_VALID_DISCLOSURE_MODES = frozenset({'merge_into_sources', 'append'})
_VALID_POSITIONS = frozenset({'index', 'before_identity_key', 'after_identity_key'})
_VALID_SCOPES = frozenset({'reverse', 'daily'})
_VALID_APPLY_STAGES = frozenset({
    'reverse',
    'daily',
    'occurrence',
    'release',
    'release_boundary',
    'jeremiah',
})

_COMMON_TOP_KEYS = frozenset({
    'schema',
    'name',
    'error_prefix',
    'mode',
    'fixture',
    'secondary_fixtures',
    'proof',
    'assertions',
    'lifecycle_fields',
})
_MODE_TOP_KEYS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    'row_edits': (frozenset(), frozenset({'reverse', 'daily'})),
    'variant_groups': (frozenset({'variant_groups', 'variant_rules'}), frozenset()),
    'daily_reorder': (frozenset({'daily_reorder'}), frozenset()),
    'exact_snapshot': (
        frozenset({'exact_snapshot'}),
        frozenset({'marker', 'source_dir', 'hold_marker', 'new_id'}),
    ),
}
_SELECTOR_KEYS = frozenset({
    'target_identity_key',
    'target_identity_keys',
    'source_locator_prefix',
    'match',
    'dates',
})


def _prefix(spec: dict[str, Any] | None) -> str:
    if isinstance(spec, dict):
        return str(spec.get('error_prefix') or spec.get('name') or 'Repair')
    return 'Repair'


def _require_dict(value: Any, label: str, prefix: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f'{prefix} expected object at {label}, got {type(value).__name__}')
    return value


def _require_list(value: Any, label: str, prefix: str, *, min_len: int = 0) -> list[Any]:
    if not isinstance(value, list) or len(value) < min_len:
        raise ValueError(f'{prefix} expected list (len >= {min_len}) at {label}')
    return value


def _require_nonempty_str(value: Any, label: str, prefix: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{prefix} expected non-empty string at {label}')
    return value


def _require_str_list(value: Any, label: str, prefix: str, *, min_len: int = 0) -> list[str]:
    items = _require_list(value, label, prefix, min_len=min_len)
    for idx, item in enumerate(items):
        _require_nonempty_str(item, f'{label}[{idx}]', prefix)
    return items


def _check_keys(
    obj: Any,
    label: str,
    prefix: str,
    *,
    required: frozenset[str] = frozenset(),
    allowed: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    mapping = _require_dict(obj, label, prefix)
    unknown = sorted(set(mapping) - allowed)
    if unknown:
        raise ValueError(f'{prefix} unknown key(s) at {label}: {unknown}')
    missing = sorted(required - set(mapping))
    if missing:
        raise ValueError(f'{prefix} missing required key(s) at {label}: {missing}')
    return mapping


def _validate_sha256(value: Any, label: str, prefix: str) -> str:
    if not isinstance(value, str) or not _SHA256_RE.match(value):
        raise ValueError(
            f'{prefix} invalid sha256 at {label}: expected 64 lowercase hex characters, got {value!r}'
        )
    return value


def _scan_embedded_sha256(value: Any, label: str, prefix: str) -> None:
    """Validate any literal sha256 / *_sha256 values inside free-form payloads."""
    if isinstance(value, dict):
        for key, item in value.items():
            sub_label = f'{label}.{key}'
            if key == 'sha256' or key.endswith('_sha256'):
                if isinstance(item, str) and (item.startswith('$') or '{' in item):
                    continue
                _validate_sha256(item, sub_label, prefix)
            elif isinstance(item, (dict, list)):
                _scan_embedded_sha256(item, sub_label, prefix)
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            if isinstance(item, (dict, list)):
                _scan_embedded_sha256(item, f'{label}[{idx}]', prefix)


def _validate_repo_path(
    value: Any,
    label: str,
    prefix: str,
    *,
    root: Path,
    check_exists: bool = True,
    expect_dir: bool = False,
) -> Path | None:
    rel = _require_nonempty_str(value, label, prefix)
    clean = rel[:-1] if expect_dir and rel.endswith('/') else rel
    if '\\' in clean or clean.startswith('/') or clean.endswith('/'):
        raise ValueError(f'{prefix} path at {label} must be normalized repository-relative: {rel!r}')
    parts = clean.split('/')
    if any(part in ('', '.', '..') for part in parts):
        raise ValueError(f'{prefix} path at {label} contains invalid segment: {rel!r}')
    raw = root / clean
    if raw.is_symlink():
        raise ValueError(f'{prefix} path at {label} must not be a symlink: {rel!r}')
    mapped = source_paths.resolve(root, clean)
    for target in (raw, mapped):
        cur = target
        while cur != root and root in cur.parents:
            if cur.is_symlink():
                raise ValueError(f'{prefix} path at {label} must not traverse a symlink: {rel!r}')
            cur = cur.parent
    resolved = mapped.resolve()
    root_resolved = root.resolve()
    if resolved != root_resolved and root_resolved not in resolved.parents:
        raise ValueError(f'{prefix} path at {label} escapes repository root: {rel!r}')
    if check_exists:
        exists_ok = resolved.is_dir() if expect_dir else resolved.is_file()
        kind = 'directory' if expect_dir else 'file'
        if not exists_ok:
            raise ValueError(f'{prefix} path at {label} does not exist as a {kind}: {rel!r}')
    return resolved


def _validate_fixture_ref(
    obj: Any,
    label: str,
    prefix: str,
    *,
    root: Path,
    check_paths_exist: bool,
) -> None:
    cfg = _check_keys(
        obj,
        label,
        prefix,
        required=frozenset({'path', 'sha256'}),
        allowed=frozenset({'path', 'sha256', 'format'}),
    )
    _validate_repo_path(cfg['path'], f'{label}.path', prefix, root=root, check_exists=check_paths_exist)
    _validate_sha256(cfg['sha256'], f'{label}.sha256', prefix)
    if 'format' in cfg and cfg['format'] not in _VALID_FIXTURE_FORMATS:
        raise ValueError(f"{prefix} unsupported fixture format at {label}.format: {cfg['format']!r}")


def _validate_proof(
    obj: Any,
    label: str,
    prefix: str,
    *,
    root: Path,
    check_paths_exist: bool,
) -> None:
    cfg = _require_dict(obj, label, prefix)
    if 'literal' in cfg:
        _check_keys(cfg, label, prefix, required=frozenset({'literal'}), allowed=frozenset({'literal'}))
        _require_dict(cfg['literal'], f'{label}.literal', prefix)
        _scan_embedded_sha256(cfg['literal'], f'{label}.literal', prefix)
        return
    _check_keys(
        cfg,
        label,
        prefix,
        required=frozenset({'path', 'sha256'}),
        allowed=frozenset({'path', 'sha256', 'pinned_files_field'}),
    )
    _validate_repo_path(cfg['path'], f'{label}.path', prefix, root=root, check_exists=check_paths_exist)
    _validate_sha256(cfg['sha256'], f'{label}.sha256', prefix)
    if 'pinned_files_field' in cfg:
        _require_nonempty_str(cfg['pinned_files_field'], f'{label}.pinned_files_field', prefix)


def _validate_assertions(
    items: Any,
    prefix: str,
    *,
    has_proof: bool,
    root: Path,
    check_paths_exist: bool,
) -> None:
    assertions = _require_list(items, 'assertions', prefix)
    common = {'type', 'path', 'path_from_proof', 'error'}
    per_type: dict[str, tuple[set[str], set[str]]] = {
        'pinned_sha256': ({'sha256'}, set()),
        'file_contains': ({'substring'}, set()),
        'file_line_equals': ({'line', 'expected'}, {'strip'}),
        'file_line_contains': ({'line', 'substring'}, set()),
        'file_line_startswith': ({'line', 'prefix'}, set()),
        'sqlite_query': ({'query', 'expected'}, set()),
    }
    for idx, raw in enumerate(assertions):
        label = f'assertions[{idx}]'
        item = _require_dict(raw, label, prefix)
        kind = item.get('type')
        if kind not in per_type:
            raise ValueError(f'{prefix} unsupported assertion type at {label}: {kind!r}')
        req, opt = per_type[kind]
        _check_keys(item, label, prefix, required=frozenset({'type'} | req), allowed=frozenset(common | req | opt))
        has_path = 'path' in item
        has_proof_path = 'path_from_proof' in item
        if has_path == has_proof_path:
            raise ValueError(f'{prefix} {label} requires exactly one of path or path_from_proof')
        if has_path:
            _validate_repo_path(item['path'], f'{label}.path', prefix, root=root, check_exists=check_paths_exist)
        else:
            if not has_proof:
                raise ValueError(f'{prefix} {label}.path_from_proof requires a top-level proof block')
            _require_str_list(item['path_from_proof'], f'{label}.path_from_proof', prefix, min_len=1)
        if 'error' in item:
            _require_nonempty_str(item['error'], f'{label}.error', prefix)
        if kind == 'pinned_sha256':
            _validate_sha256(item['sha256'], f'{label}.sha256', prefix)
        elif kind in ('file_contains', 'file_line_contains'):
            _require_nonempty_str(item['substring'], f'{label}.substring', prefix)
        elif kind == 'file_line_startswith':
            _require_nonempty_str(item['prefix'], f'{label}.prefix', prefix)
        if 'line' in item and (not isinstance(item['line'], int) or isinstance(item['line'], bool) or item['line'] < 1):
            raise ValueError(f'{prefix} invalid line number at {label}.line: {item["line"]!r}')
        if 'strip' in item and not isinstance(item['strip'], bool):
            raise ValueError(f'{prefix} expected bool at {label}.strip')
        if kind == 'sqlite_query':
            _require_nonempty_str(item['query'], f'{label}.query', prefix)
            _require_list(item['expected'], f'{label}.expected', prefix)


def _validate_edit_selector(edit: dict[str, Any], label: str, prefix: str, *, require_selector: bool) -> None:
    present = [
        k for k in ('target_identity_key', 'target_identity_keys', 'source_locator_prefix', 'match') if k in edit
    ]
    if require_selector and not present:
        raise ValueError(f'{prefix} edit at {label} requires a target selector')
    if 'target_identity_key' in edit:
        _require_nonempty_str(edit['target_identity_key'], f'{label}.target_identity_key', prefix)
    if 'target_identity_keys' in edit:
        _require_str_list(edit['target_identity_keys'], f'{label}.target_identity_keys', prefix, min_len=1)
    if 'source_locator_prefix' in edit:
        _require_nonempty_str(edit['source_locator_prefix'], f'{label}.source_locator_prefix', prefix)
    if 'match' in edit:
        match_map = _require_dict(edit['match'], f'{label}.match', prefix)
        if not match_map:
            raise ValueError(f'{prefix} {label}.match must not be empty')
    if 'dates' in edit:
        _require_str_list(edit['dates'], f'{label}.dates', prefix, min_len=1)


def _validate_row_edit(
    raw: Any,
    label: str,
    prefix: str,
    *,
    has_proof: bool,
    allow_daily_remove: bool,
    allow_add_row: bool,
    require_selector: bool,
) -> None:
    edit = _require_dict(raw, label, prefix)
    op = edit.get('op')
    selector = _SELECTOR_KEYS if require_selector else frozenset()
    if op == 'attach_disclosure_note':
        _check_keys(
            edit,
            label,
            prefix,
            required=frozenset({'op', 'disclosure_key'}),
            allowed=selector | frozenset({'op', 'disclosure_key', 'mode', 'include_proof', 'extra'}),
        )
        _validate_edit_selector(edit, label, prefix, require_selector=require_selector)
        _require_nonempty_str(edit['disclosure_key'], f'{label}.disclosure_key', prefix)
        if 'mode' in edit and edit['mode'] not in _VALID_DISCLOSURE_MODES:
            raise ValueError(f"{prefix} unsupported disclosure mode at {label}.mode: {edit['mode']!r}")
        if 'include_proof' in edit:
            if not isinstance(edit['include_proof'], bool):
                raise ValueError(f'{prefix} expected bool at {label}.include_proof')
            if edit['include_proof'] and not has_proof:
                raise ValueError(f'{prefix} {label}.include_proof requires a top-level proof block')
        if 'extra' in edit:
            _require_dict(edit['extra'], f'{label}.extra', prefix)
            _scan_embedded_sha256(edit['extra'], f'{label}.extra', prefix)
        return
    if op == 'retire_row':
        _check_keys(
            edit,
            label,
            prefix,
            required=frozenset({'op', 'removed_marker', 'removal_effective_version'}),
            allowed=selector
            | frozenset({
                'op',
                'removed_marker',
                'removal_effective_version',
                'active',
                'status',
                'current_status',
                'extra_fields',
            }),
        )
        _validate_edit_selector(edit, label, prefix, require_selector=require_selector)
        _require_nonempty_str(edit['removed_marker'], f'{label}.removed_marker', prefix)
        _require_nonempty_str(edit['removal_effective_version'], f'{label}.removal_effective_version', prefix)
        if 'active' in edit and not isinstance(edit['active'], bool):
            raise ValueError(f'{prefix} expected bool at {label}.active')
        for str_key in ('status', 'current_status'):
            if str_key in edit:
                _require_nonempty_str(edit[str_key], f'{label}.{str_key}', prefix)
        if 'extra_fields' in edit:
            _require_dict(edit['extra_fields'], f'{label}.extra_fields', prefix)
        return
    if op == 'set_fields':
        _check_keys(
            edit,
            label,
            prefix,
            required=frozenset({'op', 'fields'}),
            allowed=selector | frozenset({'op', 'fields'}),
        )
        _validate_edit_selector(edit, label, prefix, require_selector=require_selector)
        fields = _require_dict(edit['fields'], f'{label}.fields', prefix)
        if not fields:
            raise ValueError(f'{prefix} {label}.fields must not be empty')
        _scan_embedded_sha256(fields, f'{label}.fields', prefix)
        return
    if op == 'remove_from_daily':
        if not allow_daily_remove:
            raise ValueError(f'{prefix} remove_from_daily is only allowed in daily.edits at {label}')
        daily_sel = frozenset({'target_identity_key', 'target_identity_keys', 'match', 'dates'})
        _check_keys(
            edit,
            label,
            prefix,
            required=frozenset({'op'}),
            allowed=daily_sel | frozenset({'op', 'renumber_reading_order'}),
        )
        _validate_edit_selector(edit, label, prefix, require_selector=True)
        if 'renumber_reading_order' in edit and not isinstance(edit['renumber_reading_order'], bool):
            raise ValueError(f'{prefix} expected bool at {label}.renumber_reading_order')
        return
    if op == 'add_row':
        if not allow_add_row:
            raise ValueError(f'{prefix} add_row is not allowed at {label}')
        _check_keys(
            edit,
            label,
            prefix,
            required=frozenset({'op', 'position'}),
            allowed=frozenset({
                'op',
                'position',
                'row',
                'from_identity_key',
                'fields',
                'post_edits',
                'dates',
                'renumber_reading_order',
            }),
        )
        has_row = 'row' in edit
        has_from = 'from_identity_key' in edit
        if has_row == has_from:
            raise ValueError(f'{prefix} add_row at {label} requires exactly one of row or from_identity_key')
        if has_row:
            row = _require_dict(edit['row'], f'{label}.row', prefix)
            _require_nonempty_str(row.get('identity_key'), f'{label}.row.identity_key', prefix)
            _scan_embedded_sha256(row, f'{label}.row', prefix)
        if has_from:
            _require_nonempty_str(edit['from_identity_key'], f'{label}.from_identity_key', prefix)
        if 'fields' in edit:
            _require_dict(edit['fields'], f'{label}.fields', prefix)
            _scan_embedded_sha256(edit['fields'], f'{label}.fields', prefix)
        if 'dates' in edit:
            _require_str_list(edit['dates'], f'{label}.dates', prefix, min_len=1)
        if 'renumber_reading_order' in edit and not isinstance(edit['renumber_reading_order'], bool):
            raise ValueError(f'{prefix} expected bool at {label}.renumber_reading_order')
        pos = _require_dict(edit['position'], f'{label}.position', prefix)
        if len(pos) != 1 or not set(pos).issubset(_VALID_POSITIONS):
            raise ValueError(f'{prefix} unsupported add_row position at {label}.position: {pos!r}')
        if 'index' in pos:
            idx_val = pos['index']
            if not isinstance(idx_val, int) or isinstance(idx_val, bool) or idx_val < 0:
                raise ValueError(f'{prefix} position.index must be a non-negative int at {label}')
        else:
            only_key = next(iter(pos))
            _require_nonempty_str(pos[only_key], f'{label}.position.{only_key}', prefix)
        if 'post_edits' in edit:
            for p_idx, p_edit in enumerate(_require_list(edit['post_edits'], f'{label}.post_edits', prefix)):
                _validate_row_edit(
                    p_edit,
                    f'{label}.post_edits[{p_idx}]',
                    prefix,
                    has_proof=has_proof,
                    allow_daily_remove=False,
                    allow_add_row=False,
                    require_selector=False,
                )
        return
    raise ValueError(f'{prefix} unsupported row edit op at {label}: {op!r}')


def _validate_row_edits_mode(spec: dict[str, Any], prefix: str, *, has_proof: bool) -> None:
    if 'reverse' in spec:
        rev = _check_keys(
            spec['reverse'],
            'reverse',
            prefix,
            required=frozenset({'edits'}),
            allowed=frozenset({
                'fixture_key',
                'match_mode',
                'require_all_targets',
                'forbidden_disclosure_keys',
                'edits',
            }),
        )
        if 'fixture_key' in rev:
            _require_nonempty_str(rev['fixture_key'], 'reverse.fixture_key', prefix)
        if 'match_mode' in rev and rev['match_mode'] not in _VALID_MATCH_MODES:
            raise ValueError(f"{prefix} unsupported match_mode: {rev['match_mode']!r}")
        if 'require_all_targets' in rev and not isinstance(rev['require_all_targets'], bool):
            raise ValueError(f'{prefix} expected bool at reverse.require_all_targets')
        if 'forbidden_disclosure_keys' in rev:
            _require_str_list(rev['forbidden_disclosure_keys'], 'reverse.forbidden_disclosure_keys', prefix)
        for idx, edit in enumerate(_require_list(rev['edits'], 'reverse.edits', prefix)):
            _validate_row_edit(
                edit,
                f'reverse.edits[{idx}]',
                prefix,
                has_proof=has_proof,
                allow_daily_remove=False,
                allow_add_row=True,
                require_selector=True,
            )

    if 'daily' in spec:
        daily = _check_keys(
            spec['daily'],
            'daily',
            prefix,
            required=frozenset({'edits'}),
            allowed=frozenset({
                'fixture_key',
                'daily_layout',
                'dates',
                'match_mode',
                'require_all_targets',
                'forbidden_disclosure_keys',
                'edits',
            }),
        )
        if 'fixture_key' in daily:
            _require_nonempty_str(daily['fixture_key'], 'daily.fixture_key', prefix)
        if 'daily_layout' in daily and daily['daily_layout'] not in _VALID_DAILY_LAYOUTS:
            raise ValueError(f"{prefix} unsupported daily_layout: {daily['daily_layout']!r}")
        if 'dates' in daily:
            _require_str_list(daily['dates'], 'daily.dates', prefix)
        if 'match_mode' in daily and daily['match_mode'] not in _VALID_MATCH_MODES:
            raise ValueError(f"{prefix} unsupported match_mode: {daily['match_mode']!r}")
        if 'require_all_targets' in daily and not isinstance(daily['require_all_targets'], bool):
            raise ValueError(f'{prefix} expected bool at daily.require_all_targets')
        if 'forbidden_disclosure_keys' in daily:
            _require_str_list(daily['forbidden_disclosure_keys'], 'daily.forbidden_disclosure_keys', prefix)
        for idx, edit in enumerate(_require_list(daily['edits'], 'daily.edits', prefix)):
            _validate_row_edit(
                edit,
                f'daily.edits[{idx}]',
                prefix,
                has_proof=has_proof,
                allow_daily_remove=True,
                allow_add_row=True,
                require_selector=True,
            )


def _validate_variant_groups_mode(spec: dict[str, Any], prefix: str, *, has_proof: bool) -> None:
    vg = _check_keys(
        spec['variant_groups'],
        'variant_groups',
        prefix,
        required=frozenset({'context_fields'}),
        allowed=frozenset({'context_fields', 'reverse_key', 'daily_key', 'forbidden_disclosure_keys'}),
    )
    _require_str_list(vg['context_fields'], 'variant_groups.context_fields', prefix, min_len=1)
    if 'reverse_key' in vg:
        _require_nonempty_str(vg['reverse_key'], 'variant_groups.reverse_key', prefix)
    if 'daily_key' in vg:
        _require_nonempty_str(vg['daily_key'], 'variant_groups.daily_key', prefix)
    if 'forbidden_disclosure_keys' in vg:
        _require_str_list(vg['forbidden_disclosure_keys'], 'variant_groups.forbidden_disclosure_keys', prefix)

    rules = _require_list(spec['variant_rules'], 'variant_rules', prefix, min_len=1)
    for idx, raw in enumerate(rules):
        label = f'variant_rules[{idx}]'
        rule = _require_dict(raw, label, prefix)
        kind = rule.get('kind')
        if kind == 'strip_display_ref_suffix':
            _check_keys(
                rule,
                label,
                prefix,
                required=frozenset({'kind', 'split_before'}),
                allowed=frozenset({'kind', 'split_before', 'match', 'unchanged_error', 'edits'}),
            )
            _require_nonempty_str(rule['split_before'], f'{label}.split_before', prefix)
            if 'match' in rule:
                _require_dict(rule['match'], f'{label}.match', prefix)
            if 'unchanged_error' in rule:
                _require_nonempty_str(rule['unchanged_error'], f'{label}.unchanged_error', prefix)
        elif kind == 'endpoint_supersede':
            _check_keys(
                rule,
                label,
                prefix,
                required=frozenset({'kind', 'match', 'fields', 'source_locator_suffix'}),
                allowed=frozenset({
                    'kind',
                    'match',
                    'fields',
                    'retired_fields',
                    'reverse_only_fields',
                    'source_locator_suffix',
                    'span_updates',
                    'edits',
                }),
            )
            _require_dict(rule['match'], f'{label}.match', prefix)
            _require_dict(rule['fields'], f'{label}.fields', prefix)
            _require_nonempty_str(rule['source_locator_suffix'], f'{label}.source_locator_suffix', prefix)
            for opt_dict in ('retired_fields', 'reverse_only_fields', 'span_updates'):
                if opt_dict in rule:
                    _require_dict(rule[opt_dict], f'{label}.{opt_dict}', prefix)
        else:
            raise ValueError(f'{prefix} unsupported variant rule kind at {label}: {kind!r}')

        if 'edits' in rule:
            for e_idx, edit in enumerate(_require_list(rule['edits'], f'{label}.edits', prefix)):
                _validate_row_edit(
                    edit,
                    f'{label}.edits[{e_idx}]',
                    prefix,
                    has_proof=has_proof,
                    allow_daily_remove=False,
                    allow_add_row=False,
                    require_selector=False,
                )


def _validate_daily_reorder_mode(spec: dict[str, Any], prefix: str) -> None:
    cfg = _check_keys(
        spec['daily_reorder'],
        'daily_reorder',
        prefix,
        required=frozenset({'dates', 'occasion', 'slot_field', 'slot_value', 'ref_field', 'tables'}),
        allowed=frozenset({
            'daily_key',
            'dates',
            'occasion',
            'section_field',
            'slot_field',
            'slot_value',
            'ref_field',
            'incomplete_error',
            'ambiguous_error',
            'drift_error',
            'tables',
        }),
    )
    _require_str_list(cfg['dates'], 'daily_reorder.dates', prefix, min_len=1)
    for field in ('occasion', 'slot_field', 'slot_value', 'ref_field'):
        _require_nonempty_str(cfg[field], f'daily_reorder.{field}', prefix)
    for opt_field in ('daily_key', 'section_field', 'incomplete_error', 'ambiguous_error', 'drift_error'):
        if opt_field in cfg:
            _require_nonempty_str(cfg[opt_field], f'daily_reorder.{opt_field}', prefix)
    tables = _require_dict(cfg['tables'], 'daily_reorder.tables', prefix)
    if not tables:
        raise ValueError(f'{prefix} daily_reorder.tables must not be empty')
    for sec_name, refs in tables.items():
        _require_str_list(refs, f'daily_reorder.tables[{sec_name!r}]', prefix, min_len=1)


def _validate_exact_snapshot_witness_rules(
    raw: Any,
    prefix: str,
    *,
    root: Path,
    check_paths_exist: bool,
) -> None:
    wr = _check_keys(
        raw,
        'exact_snapshot.witness_rules',
        prefix,
        required=frozenset({
            'proof_base',
            'default_source',
            'hold_spec',
            'witness_variants',
            'rules',
            'annotations',
            'original_context_targets',
        }),
        allowed=frozenset({
            'proof_base',
            'default_source',
            'hold_spec',
            'witness_variants',
            'rules',
            'annotations',
            'original_context_targets',
        }),
    )
    pb = _check_keys(
        wr['proof_base'],
        'exact_snapshot.witness_rules.proof_base',
        prefix,
        required=frozenset({'version', 'source_path', 'source_sha256'}),
        allowed=frozenset({'version', 'source_path', 'source_sha256', 'evidence_kind', 'fresh_app_verification'}),
    )
    _require_nonempty_str(pb['version'], 'exact_snapshot.witness_rules.proof_base.version', prefix)
    _validate_repo_path(
        pb['source_path'],
        'exact_snapshot.witness_rules.proof_base.source_path',
        prefix,
        root=root,
        check_exists=check_paths_exist,
    )
    _validate_sha256(pb['source_sha256'], 'exact_snapshot.witness_rules.proof_base.source_sha256', prefix)

    default_src = _check_keys(
        wr['default_source'],
        'exact_snapshot.witness_rules.default_source',
        prefix,
        required=frozenset({'source_family', 'source_kind', 'source_title', 'source_edition', 'source_locator'}),
        allowed=frozenset({'proof_key', 'source_family', 'source_kind', 'source_title', 'source_edition', 'source_locator'}),
    )
    for k, v in default_src.items():
        _require_nonempty_str(v, f'exact_snapshot.witness_rules.default_source.{k}', prefix)
    _check_keys(
        wr['hold_spec'],
        'exact_snapshot.witness_rules.hold_spec',
        prefix,
        required=frozenset({'kind', 'set_fields'}),
        allowed=frozenset({'kind', 'set_fields', 'extra_proof_fields'}),
    )
    _require_dict(wr['hold_spec']['set_fields'], 'exact_snapshot.witness_rules.hold_spec.set_fields', prefix)

    variants = _require_dict(wr['witness_variants'], 'exact_snapshot.witness_rules.witness_variants', prefix)
    if not variants:
        raise ValueError(f'{prefix} exact_snapshot.witness_rules.witness_variants must not be empty')
    req_var = frozenset({
        'kind',
        'ref_field',
        'source_family',
        'source_kind',
        'source_title',
        'source_edition',
        'source_locator_template',
        'span_convention',
        'span_validation_basis',
    })
    allow_var = req_var | frozenset({
        'active',
        'current_status',
        'removed_marker',
        'default_source_path',
        'occasion_source_paths',
        'if_present_fields',
        'extra_proof_fields',
        'append_brenton_when_different_lxx',
        'capture_fields',
        'lxx_override_field',
    })
    for name, var_raw in variants.items():
        var = _check_keys(
            var_raw,
            f'exact_snapshot.witness_rules.witness_variants.{name}',
            prefix,
            required=req_var,
            allowed=allow_var,
        )
        if 'default_source_path' in var:
            _validate_repo_path(
                var['default_source_path'],
                f'exact_snapshot.witness_rules.witness_variants.{name}.default_source_path',
                prefix,
                root=root,
                check_exists=check_paths_exist,
            )
        if 'occasion_source_paths' in var:
            occ_paths = _require_dict(
                var['occasion_source_paths'],
                f'exact_snapshot.witness_rules.witness_variants.{name}.occasion_source_paths',
                prefix,
            )
            for occ, path_val in occ_paths.items():
                _validate_repo_path(
                    path_val,
                    f'exact_snapshot.witness_rules.witness_variants.{name}.occasion_source_paths[{occ!r}]',
                    prefix,
                    root=root,
                    check_exists=check_paths_exist,
                )

    rules = _require_dict(wr['rules'], 'exact_snapshot.witness_rules.rules', prefix)
    if not rules:
        raise ValueError(f'{prefix} exact_snapshot.witness_rules.rules must not be empty')
    for rid, rule_raw in rules.items():
        rule_obj = _check_keys(
            rule_raw,
            f'exact_snapshot.witness_rules.rules.{rid}',
            prefix,
            required=frozenset({'api_literal', 'api_ref', 'capture', 'line', 'reader_ref'}),
            allowed=frozenset({'api_literal', 'api_ref', 'capture', 'line', 'lxx_ref', 'reader_ref'}),
        )
        if not isinstance(rule_obj['line'], int) or isinstance(rule_obj['line'], bool) or rule_obj['line'] < 1:
            raise ValueError(f'{prefix} invalid line at exact_snapshot.witness_rules.rules.{rid}.line')
        for skey in ('api_literal', 'capture'):
            _require_nonempty_str(rule_obj[skey], f'exact_snapshot.witness_rules.rules.{rid}.{skey}', prefix)
        for opt_ref in ('api_ref', 'reader_ref', 'lxx_ref'):
            if opt_ref in rule_obj and rule_obj[opt_ref] is not None:
                _require_nonempty_str(
                    rule_obj[opt_ref],
                    f'exact_snapshot.witness_rules.rules.{rid}.{opt_ref}',
                    prefix,
                )

    for idx, ann in enumerate(
        _require_list(wr['annotations'], 'exact_snapshot.witness_rules.annotations', prefix)
    ):
        ann_cfg = _check_keys(
            ann,
            f'exact_snapshot.witness_rules.annotations[{idx}]',
            prefix,
            required=frozenset({'name', 'kind', 'constant_name', 'match'}),
            allowed=frozenset({
                'name',
                'kind',
                'constant_name',
                'match',
                'proof_fields',
                'proof_copy_field',
                'set_fields',
                'span_updates',
            }),
        )
        _require_dict(ann_cfg['match'], f'exact_snapshot.witness_rules.annotations[{idx}].match', prefix)

    for idx, tgt in enumerate(
        _require_list(
            wr['original_context_targets'],
            'exact_snapshot.witness_rules.original_context_targets',
            prefix,
        )
    ):
        _check_keys(
            tgt,
            f'exact_snapshot.witness_rules.original_context_targets[{idx}]',
            prefix,
            required=frozenset({'identity_key', 'predecessor_match'}),
            allowed=frozenset({'identity_key', 'predecessor_match'}),
        )


def _validate_exact_snapshot_mode(
    spec: dict[str, Any],
    prefix: str,
    *,
    root: Path,
    check_paths_exist: bool,
) -> None:
    if 'source_dir' in spec:
        _validate_repo_path(
            spec['source_dir'],
            'source_dir',
            prefix,
            root=root,
            check_exists=check_paths_exist,
            expect_dir=True,
        )
    cfg = _check_keys(
        spec['exact_snapshot'],
        'exact_snapshot',
        prefix,
        required=frozenset({'recognize_any', 'reverse', 'daily'}),
        allowed=frozenset({'recognize_any', 'proof_variants', 'actions', 'witness_rules', 'reverse', 'daily'}),
    )
    has_actions = 'proof_variants' in cfg or 'actions' in cfg
    has_witness = 'witness_rules' in cfg
    if has_actions == has_witness:
        raise ValueError(
            f'{prefix} exact_snapshot requires either (proof_variants + actions) or witness_rules'
        )
    if has_actions and ('proof_variants' not in cfg or 'actions' not in cfg):
        raise ValueError(f'{prefix} exact_snapshot requires both proof_variants and actions')

    for idx, clause in enumerate(_require_list(cfg['recognize_any'], 'exact_snapshot.recognize_any', prefix, min_len=1)):
        c = _check_keys(
            clause,
            f'exact_snapshot.recognize_any[{idx}]',
            prefix,
            allowed=frozenset({'has_key', 'field_contains', 'match'}),
        )
        if not c:
            raise ValueError(f'{prefix} empty clause at exact_snapshot.recognize_any[{idx}]')

    action_names: set[str] = set()
    if has_actions:
        pvars = _require_dict(cfg['proof_variants'], 'exact_snapshot.proof_variants', prefix)
        for vname, pv_raw in pvars.items():
            pv = _check_keys(
                pv_raw,
                f'exact_snapshot.proof_variants.{vname}',
                prefix,
                required=frozenset({'template'}),
                allowed=frozenset({'add_source', 'source', 'lookup_field', 'lookup', 'template'}),
            )
            if 'add_source' in pv and not isinstance(pv['add_source'], bool):
                raise ValueError(f'{prefix} expected bool at exact_snapshot.proof_variants.{vname}.add_source')
            if 'source' in pv:
                _check_keys(
                    pv['source'],
                    f'exact_snapshot.proof_variants.{vname}.source',
                    prefix,
                    allowed=frozenset({'source_family', 'source_kind', 'source_title', 'source_edition', 'source_locator'}),
                )
            if 'lookup_field' in pv:
                _require_nonempty_str(pv['lookup_field'], f'exact_snapshot.proof_variants.{vname}.lookup_field', prefix)
            if 'lookup' in pv:
                lookup_map = _require_dict(pv['lookup'], f'exact_snapshot.proof_variants.{vname}.lookup', prefix)
                if not lookup_map:
                    raise ValueError(f'{prefix} exact_snapshot.proof_variants.{vname}.lookup must not be empty')
                for lkey, lval in lookup_map.items():
                    _require_dict(lval, f'exact_snapshot.proof_variants.{vname}.lookup[{lkey!r}]', prefix)
            _require_dict(pv['template'], f'exact_snapshot.proof_variants.{vname}.template', prefix)
            _scan_embedded_sha256(pv, f'exact_snapshot.proof_variants.{vname}', prefix)
        actions = _require_dict(cfg['actions'], 'exact_snapshot.actions', prefix)
        action_names = set(actions)
        for aname, act_raw in actions.items():
            act = _check_keys(
                act_raw,
                f'exact_snapshot.actions.{aname}',
                prefix,
                required=frozenset({'proof_variant'}),
                allowed=frozenset({
                    'proof_variant',
                    'set_fields',
                    'copy_source_fields',
                    'if_present_fields',
                    'replace_fields',
                    'source_proof_key',
                }),
            )
            if 'copy_source_fields' in act and not isinstance(act['copy_source_fields'], bool):
                raise ValueError(f'{prefix} expected bool at exact_snapshot.actions.{aname}.copy_source_fields')
            if 'source_proof_key' in act:
                _require_nonempty_str(act['source_proof_key'], f'exact_snapshot.actions.{aname}.source_proof_key', prefix)
            for dkey in ('set_fields', 'if_present_fields', 'replace_fields'):
                if dkey in act:
                    _require_dict(act[dkey], f'exact_snapshot.actions.{aname}.{dkey}', prefix)
            if act['proof_variant'] not in pvars:
                raise ValueError(
                    f"{prefix} unknown proof_variant {act['proof_variant']!r} in exact_snapshot.actions.{aname}"
                )
    else:
        _validate_exact_snapshot_witness_rules(
            cfg['witness_rules'],
            prefix,
            root=root,
            check_paths_exist=check_paths_exist,
        )

    rev = _check_keys(
        cfg['reverse'],
        'exact_snapshot.reverse',
        prefix,
        required=frozenset({'fixture_key', 'scope', 'membership'}),
        allowed=frozenset({'fixture_key', 'scope', 'key_fields', 'rules', 'append', 'membership', 'drift_error'}),
    )
    _require_nonempty_str(rev['fixture_key'], 'exact_snapshot.reverse.fixture_key', prefix)
    if rev['scope'] not in ('subset', 'full'):
        raise ValueError(f"{prefix} unsupported exact_snapshot.reverse.scope: {rev['scope']!r}")
    if 'key_fields' in rev:
        _require_str_list(rev['key_fields'], 'exact_snapshot.reverse.key_fields', prefix, min_len=1)
    mem = _check_keys(
        rev['membership'],
        'exact_snapshot.reverse.membership',
        prefix,
        allowed=frozenset({'module', 'function', 'additions', 'removals', 'predecessor_rows', 'row_count'}),
    )
    has_dyn_mem = 'module' in mem or 'function' in mem
    has_static_mem = any(k in mem for k in ('additions', 'removals', 'predecessor_rows', 'row_count'))
    if not (has_dyn_mem or has_static_mem):
        raise ValueError(f'{prefix} exact_snapshot.reverse.membership must declare module/function or static bounds')
    if has_dyn_mem:
        _require_nonempty_str(mem.get('module'), 'exact_snapshot.reverse.membership.module', prefix)
        _require_nonempty_str(mem.get('function'), 'exact_snapshot.reverse.membership.function', prefix)
    for int_key in ('predecessor_rows', 'row_count', 'additions', 'removals'):
        if int_key in mem and (
            not isinstance(mem[int_key], int) or isinstance(mem[int_key], bool) or mem[int_key] < 0
        ):
            raise ValueError(f'{prefix} invalid int at exact_snapshot.reverse.membership.{int_key}')
    if 'rules' in rev:
        for idx, rule in enumerate(_require_list(rev['rules'], 'exact_snapshot.reverse.rules', prefix)):
            r = _check_keys(
                rule,
                f'exact_snapshot.reverse.rules[{idx}]',
                prefix,
                required=frozenset({'match', 'action'}),
                allowed=frozenset({'match', 'action'}),
            )
            _require_dict(r['match'], f'exact_snapshot.reverse.rules[{idx}].match', prefix)
            if action_names and r['action'] not in action_names:
                raise ValueError(f"{prefix} unknown action {r['action']!r} in exact_snapshot.reverse.rules[{idx}]")
    if 'append' in rev:
        app = _check_keys(
            rev['append'],
            'exact_snapshot.reverse.append',
            prefix,
            required=frozenset({'action', 'template_match'}),
            allowed=frozenset({'action', 'template_match'}),
        )
        _require_dict(app['template_match'], 'exact_snapshot.reverse.append.template_match', prefix)
        if action_names and app['action'] not in action_names:
            raise ValueError(f"{prefix} unknown action {app['action']!r} in exact_snapshot.reverse.append")

    daily = _check_keys(
        cfg['daily'],
        'exact_snapshot.daily',
        prefix,
        required=frozenset({'fixture_key'}),
        allowed=frozenset({
            'fixture_key',
            'daily_layout',
            'groups',
            'renumber_reading_order',
            'drift_error',
            'wrong_date_error',
        }),
    )
    _require_nonempty_str(daily['fixture_key'], 'exact_snapshot.daily.fixture_key', prefix)
    if 'renumber_reading_order' in daily and not isinstance(daily['renumber_reading_order'], bool):
        raise ValueError(f'{prefix} expected bool at exact_snapshot.daily.renumber_reading_order')
    if 'daily_layout' in daily and daily['daily_layout'] not in _VALID_DAILY_LAYOUTS:
        raise ValueError(f"{prefix} unsupported exact_snapshot.daily.daily_layout: {daily['daily_layout']!r}")
    if 'groups' in daily:
        for g_idx, grp_raw in enumerate(_require_list(daily['groups'], 'exact_snapshot.daily.groups', prefix)):
            grp = _check_keys(
                grp_raw,
                f'exact_snapshot.daily.groups[{g_idx}]',
                prefix,
                required=frozenset({'name', 'dates', 'rules'}),
                allowed=frozenset({
                    'name',
                    'dates',
                    'rules',
                    'pre_normalize_module',
                    'pre_normalize_function',
                    'post_reorder_spec',
                }),
            )
            _require_str_list(grp['dates'], f'exact_snapshot.daily.groups[{g_idx}].dates', prefix, min_len=1)
            if ('pre_normalize_module' in grp) != ('pre_normalize_function' in grp):
                raise ValueError(
                    f'{prefix} exact_snapshot.daily.groups[{g_idx}] requires pre_normalize_module and pre_normalize_function together'
                )
            if 'pre_normalize_module' in grp:
                _require_nonempty_str(grp['pre_normalize_module'], f'exact_snapshot.daily.groups[{g_idx}].pre_normalize_module', prefix)
                _require_nonempty_str(grp['pre_normalize_function'], f'exact_snapshot.daily.groups[{g_idx}].pre_normalize_function', prefix)
            if 'post_reorder_spec' in grp:
                _validate_repo_path(
                    grp['post_reorder_spec'],
                    f'exact_snapshot.daily.groups[{g_idx}].post_reorder_spec',
                    prefix,
                    root=root,
                    check_exists=check_paths_exist,
                )
            for r_idx, dr_raw in enumerate(
                _require_list(grp['rules'], f'exact_snapshot.daily.groups[{g_idx}].rules', prefix)
            ):
                dr = _check_keys(
                    dr_raw,
                    f'exact_snapshot.daily.groups[{g_idx}].rules[{r_idx}]',
                    prefix,
                    required=frozenset({'match'}),
                    allowed=frozenset({'match', 'action', 'drop'}),
                )
                _require_dict(dr['match'], f'exact_snapshot.daily.groups[{g_idx}].rules[{r_idx}].match', prefix)
                if ('action' in dr) == ('drop' in dr):
                    raise ValueError(
                        f'{prefix} exact_snapshot.daily.groups[{g_idx}].rules[{r_idx}] requires action XOR drop'
                    )
                if 'drop' in dr and not isinstance(dr['drop'], bool):
                    raise ValueError(
                        f'{prefix} expected bool at exact_snapshot.daily.groups[{g_idx}].rules[{r_idx}].drop'
                    )
                if 'action' in dr and action_names and dr['action'] not in action_names:
                    raise ValueError(
                        f"{prefix} unknown action {dr['action']!r} in exact_snapshot.daily.groups[{g_idx}].rules[{r_idx}]"
                    )


def validate_spec(
    spec: Any,
    *,
    root: Path = ROOT,
    check_paths_exist: bool = True,
) -> dict[str, Any]:
    """Strictly validate one repair specification dict and return it if valid."""
    prefix = _prefix(spec if isinstance(spec, dict) else None)
    spec_dict = _require_dict(spec, 'spec', prefix)
    if spec_dict.get('schema') != SPEC_SCHEMA:
        raise ValueError(f"{prefix} unsupported repair spec schema: {spec_dict.get('schema')!r}")
    mode = spec_dict.get('mode', 'row_edits')
    if mode not in _VALID_MODES:
        raise ValueError(f'{prefix} unsupported repair mode: {mode!r}')

    mode_req, mode_opt = _MODE_TOP_KEYS[mode]
    _check_keys(
        spec_dict,
        'spec',
        prefix,
        required=frozenset({'schema', 'name', 'fixture'}) | mode_req,
        allowed=_COMMON_TOP_KEYS | mode_req | mode_opt,
    )
    _require_nonempty_str(spec_dict['name'], 'spec.name', prefix)
    if 'error_prefix' in spec_dict:
        _require_nonempty_str(spec_dict['error_prefix'], 'spec.error_prefix', prefix)
    if 'lifecycle_fields' in spec_dict:
        _require_str_list(spec_dict['lifecycle_fields'], 'spec.lifecycle_fields', prefix, min_len=1)

    _validate_fixture_ref(
        spec_dict['fixture'],
        'fixture',
        prefix,
        root=root,
        check_paths_exist=check_paths_exist,
    )
    if 'secondary_fixtures' in spec_dict:
        sec = _require_dict(spec_dict['secondary_fixtures'], 'secondary_fixtures', prefix)
        for key, val in sec.items():
            _validate_fixture_ref(
                val,
                f'secondary_fixtures.{key}',
                prefix,
                root=root,
                check_paths_exist=check_paths_exist,
            )

    if 'proof' in spec_dict:
        _validate_proof(
            spec_dict['proof'],
            'proof',
            prefix,
            root=root,
            check_paths_exist=check_paths_exist,
        )

    if 'assertions' in spec_dict:
        _validate_assertions(
            spec_dict['assertions'],
            prefix,
            has_proof='proof' in spec_dict,
            root=root,
            check_paths_exist=check_paths_exist,
        )

    has_proof = 'proof' in spec_dict
    if mode == 'row_edits':
        _validate_row_edits_mode(spec_dict, prefix, has_proof=has_proof)
    elif mode == 'variant_groups':
        _validate_variant_groups_mode(spec_dict, prefix, has_proof=has_proof)
    elif mode == 'daily_reorder':
        _validate_daily_reorder_mode(spec_dict, prefix)
    else:
        _validate_exact_snapshot_mode(
            spec_dict,
            prefix,
            root=root,
            check_paths_exist=check_paths_exist,
        )
    return spec_dict


def validate_registry(
    relative_path: str = 'repairs/registry.json',
    *,
    root: Path = ROOT,
    check_paths_exist: bool = True,
) -> dict[str, Any]:
    """Validate `repairs/registry.json` and 1-to-1 coverage of every `repairs/*.json` spec."""
    reg_path = _validate_repo_path(
        relative_path,
        relative_path,
        'Registry',
        root=root,
        check_exists=True,
    )
    assert reg_path is not None
    raw = json.loads(reg_path.read_text(encoding='utf-8'))
    registry = _check_keys(
        raw,
        relative_path,
        'Registry',
        required=frozenset({'schema', 'layers'}),
        allowed=frozenset({'schema', 'layers'}),
    )
    if registry['schema'] != REGISTRY_SCHEMA:
        raise ValueError(f"Registry unsupported schema: {registry['schema']!r}")

    layers = _require_list(registry['layers'], f'{relative_path}.layers', 'Registry', min_len=1)
    req_entry = frozenset({'id', 'spec', 'spec_name', 'module', 'release_version', 'scope', 'apply_stage'})
    seen_ids: set[str] = set()
    seen_specs: dict[str, int] = {}
    seen_spec_names: set[str] = set()

    for idx, item in enumerate(layers):
        label = f'{relative_path}.layers[{idx}]'
        entry = _check_keys(item, label, 'Registry', required=req_entry, allowed=req_entry)
        for key in ('id', 'spec', 'spec_name', 'module', 'release_version'):
            _require_nonempty_str(entry[key], f'{label}.{key}', 'Registry')
        if entry['id'] in seen_ids:
            raise ValueError(f"Registry duplicate layer id at {label}: {entry['id']!r}")
        seen_ids.add(entry['id'])
        if entry['spec_name'] in seen_spec_names:
            raise ValueError(f"Registry duplicate spec_name at {label}: {entry['spec_name']!r}")
        seen_spec_names.add(entry['spec_name'])
        scope = _require_str_list(entry['scope'], f'{label}.scope', 'Registry', min_len=1)
        if not set(scope).issubset(_VALID_SCOPES):
            raise ValueError(f'Registry invalid scope at {label}.scope: {scope!r}')
        if entry['apply_stage'] not in _VALID_APPLY_STAGES:
            raise ValueError(f"Registry invalid apply_stage at {label}: {entry['apply_stage']!r}")

        spec_rel = entry['spec']
        _validate_repo_path(spec_rel, f'{label}.spec', 'Registry', root=root, check_exists=True)
        if spec_rel.count('/') != 1 or not spec_rel.startswith('repairs/') or not spec_rel.endswith('.json') or spec_rel == relative_path:
            raise ValueError(f'Registry spec must live directly under repairs/*.json at {label}: {spec_rel!r}')
        seen_specs[spec_rel] = seen_specs.get(spec_rel, 0) + 1
        if seen_specs[spec_rel] > 1:
            raise ValueError(f'Registry lists spec more than once: {spec_rel!r}')

        spec_path = source_paths.resolve(root, spec_rel)
        spec_obj = json.loads(spec_path.read_text(encoding='utf-8'))
        validate_spec(spec_obj, root=root, check_paths_exist=check_paths_exist)
        if spec_obj.get('name') != entry['spec_name']:
            raise ValueError(
                f"Registry spec_name mismatch for {spec_rel}: expected {entry['spec_name']!r}, got {spec_obj.get('name')!r}"
            )

    repairs_dir = root / 'repairs'
    if repairs_dir.is_dir():
        disk_specs = sorted(
            f'repairs/{p.name}'
            for p in repairs_dir.glob('*.json')
            if p.name != 'registry.json'
        )
        registered = sorted(seen_specs)
        if registered != disk_specs:
            unregistered = sorted(set(disk_specs) - set(registered))
            missing = sorted(set(registered) - set(disk_specs))
            raise ValueError(
                f'Registry mismatch with repairs/*.json (unregistered={unregistered}, missing={missing})'
            )

    return registry


def validate_spec_membership(
    relative_path: str,
    *,
    root: Path = ROOT,
    check_paths_exist: bool = True,
) -> None:
    """When loading a spec inside `repairs/` alongside `repairs/registry.json`, verify 1-to-1 registration."""
    registry_path = root / 'repairs' / 'registry.json'
    if not registry_path.is_file():
        return
    normalized = relative_path.replace('\\', '/')
    if normalized.startswith('repairs/') and normalized != 'repairs/registry.json':
        registry = validate_registry('repairs/registry.json', root=root, check_paths_exist=check_paths_exist)
        registered = {entry['spec'] for entry in registry['layers']}
        if normalized not in registered:
            raise ValueError(f'Repair spec is not listed in repairs/registry.json: {normalized!r}')

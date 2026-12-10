"""Declarative repair layer engine with source authentication and exact inverses.

Reads a JSON repair declaration (schema ``lectionary-repair-spec-v1``),
authenticates pinned source files, line assertions, and read-only SQLite
queries fresh on every call, projects forward edits onto reverse/daily views,
and derives exact inverses from the declaration and frozen predecessor fixture.
"""
from __future__ import annotations

import copy
import gzip
import hashlib
import importlib
import json
import re
import sqlite3
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any, Callable

import repair_schema
import source_paths

ROOT = Path(__file__).resolve().parent
SCHEMA = 'lectionary-repair-spec-v1'
DEFAULT_LIFECYCLE_FIELDS = (
    'active',
    'status',
    'state',
    'include_in_current_index',
    'removal_effective_version',
)
_SIMPLE_SPAN_RE = re.compile(r'(\w+) (\d+):(\d+)-(?:([0-9]+):)?([0-9]+)')


# ---------------------------------------------------------------------------
# Shared building blocks: I/O, templating, disclosures, spans, matching, diffs
# ---------------------------------------------------------------------------

def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _read_authenticated(
    relative: str, digest: str | None = None, *, root: Path = ROOT, prefix: str = 'Repair',
) -> bytes:
    """Resolve and read a repo-relative file without path escape or symlink drift."""
    if not isinstance(relative, str) or not relative or '\\' in relative:
        raise ValueError(f'{prefix} source path escape')
    pure = PurePosixPath(relative)
    if pure.is_absolute() or '..' in pure.parts:
        raise ValueError(f'{prefix} source path escape')
    path = source_paths.resolve(root, relative)
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f'{prefix} source path escape')
    data = path.read_bytes()
    if digest is not None and hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f'{prefix} source authentication failed: {relative}')
    return data


@lru_cache(maxsize=16)
def _decode_json_gz(data: bytes) -> Any:
    return json.loads(gzip.decompress(data))


def _decode_fixture(raw: bytes, path: str, fmt: str = 'json') -> Any:
    if fmt == 'jsonl.gz':
        return [json.loads(line) for line in gzip.decompress(raw).splitlines()]
    if fmt == 'json.gz' or path.endswith('.gz'):
        return _decode_json_gz(raw)
    return json.loads(raw.decode('utf-8'))


def _resolve_proof_path(spec: dict[str, Any], proof: dict[str, Any] | None) -> str:
    if 'path' in spec:
        return spec['path']
    if 'path_from_proof' in spec:
        if proof is None:
            raise ValueError('Assertion requires proof document')
        cursor: Any = proof
        for key in spec['path_from_proof']:
            cursor = cursor[key]
        if not isinstance(cursor, str):
            raise ValueError('Proof path reference must resolve to a string')
        return cursor
    raise ValueError('Assertion requires path or path_from_proof')


def _render_template(value: Any, **ctx: Any) -> Any:
    """Recursively substitute $date, $proof.*, $original.*, $new.*, $row.*, and $lookup.*."""
    if isinstance(value, str):
        if value == '$date':
            return ctx.get('date')
        if value == '$proof.path' and ctx.get('proof_cfg') and 'path' in ctx['proof_cfg']:
            return ctx['proof_cfg']['path']
        if value == '$proof.sha256' and ctx.get('proof_cfg') and 'sha256' in ctx['proof_cfg']:
            return ctx['proof_cfg']['sha256']
        for tag, obj in (('original', ctx.get('original')), ('new', ctx.get('new'))):
            prefix = f'${tag}.'
            if value.startswith(prefix) and obj is not None:
                return obj[value[len(prefix):]]
        if value.startswith('$row.') and ctx.get('row') is not None:
            return ctx['row'].get(value[len('$row.'):])
        if value.startswith('$lookup.'):
            if ctx.get('lookup') is None:
                raise ValueError('Template placeholder requires lookup entry')
            return ctx['lookup'][value[len('$lookup.'):]]
        return value
    if isinstance(value, list):
        return [_render_template(item, **ctx) for item in value]
    if isinstance(value, dict):
        return {k: _render_template(v, **ctx) for k, v in value.items()}
    return copy.deepcopy(value)


def _attach_disclosure(
    row: dict[str, Any],
    *,
    proof: dict[str, Any] | None = None,
    marker: str | None = None,
    proof_copy_field: str | None = None,
    disclosure_key: str | None = None,
    mode: str = 'append',
    note: dict[str, Any] | None = None,
    source: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Attach optional proof marker/copy fields and update ``source_disclosure``."""
    updated = copy.deepcopy(row)
    if marker and proof is not None:
        updated[marker] = _json(proof)
    if proof_copy_field and proof is not None:
        updated[proof_copy_field] = _json(proof)
    if 'source_disclosure' not in updated:
        return updated

    disclosures = json.loads(updated['source_disclosure'])
    if mode == 'merge_into_sources':
        for item in disclosures:
            item[disclosure_key] = copy.deepcopy(note)
    elif mode == 'append':
        entry = source if source is not None else note
        if entry is not None:
            disclosures.append(copy.deepcopy(entry))
            if 'source_disclosure_count' in updated:
                updated['source_disclosure_count'] = str(len(disclosures))
    else:
        raise ValueError(f'Unsupported disclosure mode: {mode}')
    updated['source_disclosure'] = _json(disclosures)
    return updated


def _update_spans(spans_json: str, updates: dict[str, Any], *, compact: bool = True) -> str:
    spans = json.loads(spans_json)
    for span in spans:
        span.update(copy.deepcopy(updates))
    return _json(spans) if compact else json.dumps(spans, ensure_ascii=False, sort_keys=True)


def _renumber_reading_order(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [dict(r, reading_order=i) for i, r in enumerate(rows, 1)]


def _parse_single_span(ref: str, lxx: str, convention: str, validation_basis: str) -> dict[str, Any]:
    match = _SIMPLE_SPAN_RE.fullmatch(ref)
    if match is None:
        raise ValueError(f'Unsupported literal appointment reference: {ref}')
    book, ch, start, endch, end = match.groups()
    return {
        'book': book, 'chapter_start': int(ch), 'chapter_end': int(endch or ch),
        'verse_start': int(start), 'verse_end': int(end),
        'source_ref': ref, 'source_convention': convention,
        'canonical_mt_ref': ref, 'canonical_lxx_ref': lxx,
        'confidence': 'source_qualified', 'validation_basis': validation_basis,
    }


def _matches_fields(row: dict[str, Any], match: dict[str, Any]) -> bool:
    return all(row.get(k) == v for k, v in match.items())


def _matches_any_clause(row: dict[str, Any], clauses: list[dict[str, Any]] | tuple[dict[str, Any], ...]) -> bool:
    for clause in clauses:
        if 'has_key' in clause and clause['has_key'] in row:
            return True
        if 'field_contains' in clause and all(
            sub in str(row.get(k, '')) for k, sub in clause['field_contains'].items()
        ):
            return True
        if 'match' in clause and _matches_fields(row, clause['match']):
            return True
    return False


def _apply_row_edit(
    row: dict[str, Any], edit: dict[str, Any], proof: dict[str, Any] | None,
    proof_cfg: dict[str, Any] | None, *, original: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Apply `attach_disclosure_note`, `retire_row`, or `set_fields` to one row."""
    op = edit['op']
    result = copy.deepcopy(row)
    if op == 'attach_disclosure_note':
        note: dict[str, Any] = {}
        if edit.get('include_proof'):
            if proof is None:
                raise ValueError('attach_disclosure_note with include_proof requires proof')
            note.update(copy.deepcopy(proof))
        note.update(_render_template(edit.get('extra', {}), proof=proof, proof_cfg=proof_cfg, original=original, new=result))
        return _attach_disclosure(
            result, disclosure_key=edit.get('disclosure_key'), mode=edit.get('mode', 'merge_into_sources'), note=note,
        )
    if op == 'retire_row':
        updates: dict[str, Any] = {
            'active': edit.get('active', False),
            'status': edit.get('status', 'removed'),
            'removed_marker': edit['removed_marker'],
            'removal_effective_version': edit['removal_effective_version'],
        }
        if 'current_status' in edit:
            updates['current_status'] = edit['current_status']
        if 'extra_fields' in edit:
            updates.update(copy.deepcopy(edit['extra_fields']))
        result.update(updates)
        return result
    if op == 'set_fields':
        result.update(copy.deepcopy(edit['fields']))
        return result
    raise ValueError(f'Unsupported row edit op: {op}')


def _check(row: dict[str, Any], expected: dict[str, Any], lifecycle_fields: tuple[str, ...], prefix: str) -> None:
    """Enforce exact field equality and disallow unexpected lifecycle fields."""
    for field, value in expected.items():
        if field not in row or _json(row[field]) != _json(value):
            raise ValueError(f'{prefix} source/context/coordinate drift: {field}')
    for field in lifecycle_fields:
        if field not in expected and field in row:
            raise ValueError(f'{prefix} unexpected lifecycle field: {field}')


def _rewrite(row: dict[str, Any], before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Minimal field diff rewrite between ``before`` and ``after``, keeping unrelated foreign fields."""
    result = copy.deepcopy(row)
    for field in set(before) | set(after):
        if field not in after:
            result.pop(field, None)
        elif field not in before or _json(before[field]) != _json(after[field]):
            result[field] = copy.deepcopy(after[field])
    return result


def _row_matches(row: dict[str, Any], target: dict[str, Any], mode: str) -> bool:
    if mode == 'identity_or_locator':
        return row.get('identity_key') == target.get('identity_key') or row.get('source_locator') == target.get('source_locator')
    if mode == 'identity_key':
        return row.get('identity_key') == target.get('identity_key')
    raise ValueError(f'Unsupported match_mode: {mode}')


def _target_ids_for_edit(edit: dict[str, Any]) -> set[str]:
    ids = {edit['target_identity_key']} if 'target_identity_key' in edit else set()
    ids.update(edit.get('target_identity_keys', ()))
    return ids


def _materialize_added_row(
    edit: dict[str, Any], pool: list[dict[str, Any]], proof: dict[str, Any] | None, proof_cfg: dict[str, Any] | None,
) -> dict[str, Any]:
    if 'row' in edit:
        base = copy.deepcopy(edit['row'])
    elif 'from_identity_key' in edit:
        matches = [r for r in pool if r.get('identity_key') == edit['from_identity_key']]
        if len(matches) != 1:
            raise ValueError(f"add_row template not unique: {edit['from_identity_key']}")
        base = copy.deepcopy(matches[0])
        base.update(copy.deepcopy(edit.get('fields', {})))
    else:
        raise ValueError('add_row requires row or from_identity_key')
    for sub in edit.get('post_edits', ()):
        base = _apply_row_edit(base, sub, proof, proof_cfg)
    return base


def _insert_at_position(rows: list[dict[str, Any]], new_row: dict[str, Any], position: Any) -> list[dict[str, Any]]:
    output = list(rows)
    if position is None or position == 'append':
        output.append(copy.deepcopy(new_row))
        return output
    if isinstance(position, dict) and 'index' in position:
        output.insert(int(position['index']), copy.deepcopy(new_row))
        return output
    for edge, offset in (('after_identity_key', 1), ('before_identity_key', 0)):
        if isinstance(position, dict) and edge in position:
            anchor = position[edge]
            for i, row in enumerate(output):
                if row.get('identity_key') == anchor:
                    output.insert(i + offset, copy.deepcopy(new_row))
                    return output
            raise ValueError(f'add_row anchor not found: {anchor}')
    raise ValueError(f'Unsupported add_row position: {position}')


def _apply_daily_edits(
    rows: list[dict[str, Any]], originals: list[dict[str, Any]], date: str, proof: dict[str, Any] | None,
    edits: list[dict[str, Any]] | tuple[dict[str, Any], ...], proof_cfg: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], list[tuple[int, dict[str, Any]]], bool]:
    working = [copy.deepcopy(r) for r in rows]
    renumber = False
    added_identities: list[str] = []
    for edit in edits:
        dates_filter = edit.get('dates')
        if dates_filter is not None and date not in dates_filter:
            continue
        op = edit['op']
        if op == 'remove_from_daily':
            targets = _target_ids_for_edit(edit)
            working = [r for r in working if r.get('identity_key') not in targets]
            renumber = renumber or edit.get('renumber_reading_order', True)
        elif op == 'add_row':
            new_row = _materialize_added_row(edit, originals, proof, proof_cfg)
            working = _insert_at_position(working, new_row, edit.get('position'))
            added_identities.append(new_row['identity_key'])
            renumber = renumber or edit.get('renumber_reading_order', True)
        else:
            targets = _target_ids_for_edit(edit)
            working = [
                _apply_row_edit(r, edit, proof, proof_cfg) if (not targets or r.get('identity_key') in targets) else r
                for r in working
            ]
    if renumber:
        working = _renumber_reading_order(working)
    added_positions = [(i, r) for i, r in enumerate(working) if r.get('identity_key') in added_identities]
    return working, added_positions, renumber


def _exact_transition(
    rows: list[dict[str, Any]], before: list[dict[str, Any]], after: list[dict[str, Any]],
    *, inverse: bool, drift_error: str, recognized: bool | None = None,
    normalize_fn: Callable[[list[dict[str, Any]]], list[dict[str, Any]]] | None = None,
    restore_before_fn: Callable[[list[dict[str, Any]]], list[dict[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    """Verify full-array exactness for forward projection, replay, and inverse restoration."""
    if inverse:
        if _json(rows) != _json(after):
            raise ValueError(drift_error)
        return restore_before_fn(before) if restore_before_fn else copy.deepcopy(before)
    if recognized is True:
        if _json(rows) != _json(after):
            raise ValueError(drift_error)
        return copy.deepcopy(after)
    normalized = normalize_fn(rows) if normalize_fn else rows
    if _json(normalized) != _json(before):
        if recognized is None and _json(rows) == _json(after):
            return copy.deepcopy(after)
        raise ValueError(drift_error)
    return copy.deepcopy(after)


# ---------------------------------------------------------------------------
# Snapshot helpers (shared by consolidated exact_snapshot mode)
# ---------------------------------------------------------------------------

def _snapshot_default_source(default_source: dict[str, Any], proof: dict[str, Any]) -> dict[str, Any]:
    proof_key = default_source.get('proof_key')
    source = {k: copy.deepcopy(v) for k, v in default_source.items() if k != 'proof_key'}
    if proof_key:
        source[proof_key] = proof
    return source


def _apply_snapshot_action(
    row: dict[str, Any], action_name: str, actions: dict[str, Any], variants: dict[str, Any],
    *, marker: str | None, date: str | None = None,
) -> dict[str, Any]:
    action = actions[action_name]
    variant = variants[action['proof_variant']]
    lookup_entry = variant['lookup'][row[variant['lookup_field']]] if 'lookup' in variant else None
    proof = _render_template(variant['template'], row=row, lookup=lookup_entry, date=date)

    source_entry = None
    if variant.get('add_source'):
        source_entry = copy.deepcopy(variant['source'])
        if 'source_locator' in source_entry:
            source_entry['source_locator'] = source_entry['source_locator'].format(**proof)
        if action.get('source_proof_key'):
            source_entry[action['source_proof_key']] = proof

    updated = copy.deepcopy(row)
    for k, v in action.get('replace_fields', {}).items():
        updated[k] = _json(v) if k == 'spans_json' and isinstance(v, list) else copy.deepcopy(v)
    if action.get('copy_source_fields') and source_entry is not None:
        proof_key = action.get('source_proof_key')
        for k, v in source_entry.items():
            if k != proof_key:
                updated[k] = copy.deepcopy(v)
    for k, v in action.get('if_present_fields', {}).items():
        if k in updated:
            updated[k] = copy.deepcopy(v)

    updated = _attach_disclosure(updated, proof=proof, marker=marker, mode='append', source=source_entry)
    updated.update(copy.deepcopy(action.get('set_fields', {})))
    return updated


def _render_witness_row(
    original: dict[str, Any], rule: dict[str, Any], variant: dict[str, Any], proof_base: dict[str, Any],
    default_source: dict[str, Any], proof_doc: dict[str, Any] | None, *, marker: str,
) -> dict[str, Any]:
    ref = rule[variant['ref_field']]
    lxx = rule.get(variant.get('lxx_override_field', ''), ref) if variant.get('lxx_override_field') else ref
    proof = {
        **copy.deepcopy(proof_base), 'kind': variant['kind'], 'predecessor_identity': original['identity_key'],
        'source_ref': ref, 'api_literal': rule['api_literal'], 'reader_printed': rule['reader_ref'],
        'active': variant['active'], **copy.deepcopy(variant.get('extra_proof_fields', {})),
    }
    src_path = variant.get('occasion_source_paths', {}).get(original.get('occasion', ''), variant.get('default_source_path', ''))
    capture_name = rule.get('capture')
    archived_sha256 = ''
    if variant.get('capture_fields') and capture_name is not None:
        archived_sha256 = (proof_doc or {}).get('captures', {})[capture_name]['archived_sha256']
        proof['capture'] = capture_name
        proof['archived_sha256'] = archived_sha256
        proof.update(copy.deepcopy(variant['capture_fields']))

    locator = variant['source_locator_template'].format(
        path=src_path, line=rule['line'], literal=rule['api_literal'],
        source_path=proof_base.get('source_path', ''), capture=capture_name or '', archived_sha256=archived_sha256,
    )
    identity = 'rid_' + hashlib.sha256(f"{variant['kind']}|{original['identity_key']}|{ref}".encode()).hexdigest()[:20]
    proof_key = default_source.get('proof_key')
    source = {
        'source_family': variant['source_family'], 'source_kind': variant.get('source_kind', 'pascha_day_hour'),
        'source_title': variant['source_title'], 'source_edition': variant['source_edition'], 'source_locator': locator,
    }
    if proof_key:
        source[proof_key] = proof

    row = copy.deepcopy(original)
    row.update(
        identity_key=identity, canonical_mt_ref=ref, canonical_lxx_ref=lxx,
        display_ref=f'{ref} (Brenton {lxx})' if variant.get('append_brenton_when_different_lxx') and lxx != ref else ref,
        current_status=variant['current_status'], active=variant['active'], removed_marker=variant.get('removed_marker', ''),
        source_disclosure='[]', source_disclosure_count='0', **{k: v for k, v in source.items() if k != proof_key},
    )
    for field, value in variant.get('if_present_fields', {}).items():
        if field in row:
            row[field] = copy.deepcopy(value)
    row['spans_json'] = _json([_parse_single_span(ref, lxx, variant['span_convention'], variant['span_validation_basis'])])
    return _attach_disclosure(row, proof=proof, marker=marker, mode='append', source=source)


def _transform_witness_corpus(
    before: list[dict[str, Any]], wcfg: dict[str, Any], proof_doc: dict[str, Any] | None, *, marker: str, is_daily: bool,
) -> list[dict[str, Any]]:
    rules = wcfg['rules']
    proof_base = wcfg['proof_base']
    default_source = wcfg['default_source']
    hold_cfg = wcfg['hold_spec']
    variants = wcfg['witness_variants']
    annotations = wcfg.get('annotations', [])
    variant_order = ('reader',) if is_daily else ('api', 'reader')

    after: list[dict[str, Any]] = []
    for row in before:
        ident = row['identity_key']
        if ident in rules:
            rule = rules[ident]
            if not is_daily:
                hold_proof = {
                    **copy.deepcopy(proof_base), 'kind': hold_cfg['kind'], 'original_ref': row['canonical_mt_ref'],
                    'api_literal': rule['api_literal'], 'corrected_api_ref': rule['api_ref'], 'reader_ref': rule['reader_ref'],
                    **copy.deepcopy(hold_cfg.get('extra_proof_fields', {})),
                }
                held = _attach_disclosure(
                    row, proof=hold_proof, marker=marker, mode='append',
                    source=_snapshot_default_source(default_source, hold_proof),
                )
                held.update(copy.deepcopy(hold_cfg['set_fields']))
                after.append(held)
            for vname in variant_order:
                if rule.get(variants[vname]['ref_field']) is not None:
                    after.append(_render_witness_row(row, rule, variants[vname], proof_base, default_source, proof_doc, marker=marker))
            continue
        for note in annotations:
            if _matches_fields(row, note['match']):
                proof = {**copy.deepcopy(proof_base), 'kind': note['kind'], **copy.deepcopy(note['proof_fields'])}
                out = _attach_disclosure(
                    row, proof=proof, marker=marker, proof_copy_field=note.get('proof_copy_field'),
                    mode='append', source=_snapshot_default_source(default_source, proof),
                )
                out.update(copy.deepcopy(note.get('set_fields', {})))
                if 'span_updates' in note:
                    out['spans_json'] = _update_spans(out['spans_json'], note['span_updates'], compact=True)
                after.append(out)
                break
        else:
            after.append(copy.deepcopy(row))
    return after


# ---------------------------------------------------------------------------
# Runtime RepairLayer engine (4 modes: row_edits, variant_groups, daily_reorder, exact_snapshot)
# ---------------------------------------------------------------------------

class RepairLayer:
    """Compiled runtime handle for a declarative repair specification."""

    def __init__(self, spec: dict[str, Any], *, root: Path = ROOT) -> None:
        repair_schema.validate_spec(spec, root=root)
        self.spec = spec
        self.root = root
        self.mode = spec.get('mode') or 'row_edits'
        self.prefix = spec.get('error_prefix') or spec.get('name') or 'Repair'
        self.fixture_cfg = spec['fixture']
        self.proof_cfg = spec.get('proof')
        self.lifecycle_fields = tuple(spec.get('lifecycle_fields', DEFAULT_LIFECYCLE_FIELDS))

    def _effective_root(self, root: Path | None) -> Path:
        return self.root if root is None else root

    def baseline(self, *, root: Path | None = None) -> dict[str, Any]:
        """Read and authenticate the frozen predecessor fixture fresh on every call."""
        raw = _read_authenticated(self.fixture_cfg['path'], self.fixture_cfg['sha256'], root=self._effective_root(root), prefix=self.prefix)
        return _decode_fixture(raw, self.fixture_cfg['path'])

    def read_fixture(self, name: str, *, root: Path | None = None) -> Any:
        """Read and authenticate a named secondary fixture declared in the spec."""
        cfg = self.spec['secondary_fixtures'][name]
        raw = _read_authenticated(cfg['path'], cfg['sha256'], root=self._effective_root(root), prefix=self.prefix)
        return _decode_fixture(raw, cfg['path'], cfg.get('format', 'json'))

    def _daily_baseline(self, date: str, *, key: str = 'daily', layout: str = 'flat', root: Path | None = None) -> list[dict[str, Any]] | None:
        frozen = self.baseline(root=root)[key]
        return frozen.get(date[:4], {}).get(date) if layout == 'by_year' else frozen.get(date)

    def _run_auth(self, root: Path | None = None, authenticate_fn: Callable[[], dict[str, Any] | None] | None = None, *, need_proof_fallback: bool = False) -> dict[str, Any] | None:
        effective_root = self._effective_root(root)
        if authenticate_fn is None:
            return self.authenticate(root=effective_root)
        proof = authenticate_fn()
        if proof is not None or not need_proof_fallback or self.proof_cfg is None or 'path' not in self.proof_cfg:
            return proof
        return json.loads(_read_authenticated(self.proof_cfg['path'], self.proof_cfg['sha256'], root=effective_root, prefix=self.prefix).decode('utf-8'))

    def authenticate(self, *, root: Path | None = None) -> dict[str, Any] | None:
        """Authenticate pinned sources, file assertions, and read-only SQLite checks."""
        effective_root = self._effective_root(root)
        proof: dict[str, Any] | None = None
        if self.proof_cfg is not None:
            if 'path' in self.proof_cfg:
                proof = json.loads(_read_authenticated(self.proof_cfg['path'], self.proof_cfg['sha256'], root=effective_root, prefix=self.prefix).decode('utf-8'))
                pinned_field = self.proof_cfg.get('pinned_files_field')
                if pinned_field:
                    for rel_path, digest in proof[pinned_field].items():
                        _read_authenticated(rel_path, digest, root=effective_root, prefix=self.prefix)
            elif 'literal' in self.proof_cfg:
                proof = copy.deepcopy(self.proof_cfg['literal'])
        for assertion in self.spec.get('assertions', ()):
            self._check_assertion(assertion, proof, root=effective_root)
        return proof

    def _check_assertion(self, assertion: dict[str, Any], proof: dict[str, Any] | None, *, root: Path | None = None) -> None:
        effective_root = self._effective_root(root)
        kind = assertion['type']
        if kind == 'pinned_sha256':
            _read_authenticated(assertion['path'], assertion['sha256'], root=effective_root, prefix=self.prefix)
            return
        if kind in ('file_contains', 'file_line_equals', 'file_line_contains', 'file_line_startswith'):
            rel = _resolve_proof_path(assertion, proof)
            text = _read_authenticated(rel, root=effective_root, prefix=self.prefix).decode('utf-8')
            err = assertion.get('error') or f'{self.prefix} retained source context drift'
            if kind == 'file_contains':
                if assertion['substring'] not in text:
                    raise ValueError(err)
                return
            lines = text.splitlines()
            line_no = int(assertion['line'])
            if line_no < 1 or line_no > len(lines):
                raise ValueError(err)
            line_val = lines[line_no - 1]
            if kind == 'file_line_equals':
                actual = line_val.strip() if assertion.get('strip') else line_val
                if actual != assertion['expected']:
                    raise ValueError(err)
                return
            if kind == 'file_line_startswith':
                if not line_val.startswith(assertion['prefix']):
                    raise ValueError(err)
                return
            if assertion['substring'] not in line_val:
                raise ValueError(err)
            return
        if kind == 'sqlite_query':
            rel = assertion['path']
            _read_authenticated(rel, root=effective_root, prefix=self.prefix)
            db_path = source_paths.resolve(effective_root, rel)
            err = assertion.get('error') or f'{self.prefix} upstream SQLite assertion failed'
            with sqlite3.connect(db_path.as_uri() + '?mode=ro&immutable=1', uri=True) as conn:
                rows = [list(r) for r in conn.execute(assertion['query']).fetchall()]
            if rows != assertion['expected']:
                raise ValueError(err)
            return
        raise ValueError(f'{self.prefix} unsupported assertion type: {kind}')

    # --- Mode: row_edits (default) ---

    def _reverse_expected(self, originals: list[dict[str, Any]], proof: dict[str, Any] | None) -> tuple[dict[str, dict[str, Any]], list[tuple[dict[str, Any], dict[str, Any]]]]:
        expected_by_id = {old['identity_key']: copy.deepcopy(old) for old in originals}
        added_rows: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for edit in self.spec.get('reverse', {}).get('edits', ()):
            if edit['op'] == 'add_row':
                added_rows.append((_materialize_added_row(edit, originals, proof, self.proof_cfg), edit))
                continue
            targets = _target_ids_for_edit(edit)
            for ident, current in list(expected_by_id.items()):
                if not targets or ident in targets:
                    expected_by_id[ident] = _apply_row_edit(current, edit, proof, self.proof_cfg)
        return expected_by_id, added_rows

    def _reverse(self, rows: list[dict[str, Any]], *, inverse: bool, root: Path | None = None, authenticate_fn: Callable[[], dict[str, Any] | None] | None = None) -> list[dict[str, Any]]:
        rev_cfg = self.spec.get('reverse', {})
        originals = self.baseline(root=root)[rev_cfg.get('fixture_key', 'reverse_rows')]
        proof = self._run_auth(root, authenticate_fn)
        match_mode = rev_cfg.get('match_mode', 'identity_or_locator')
        forbidden = tuple(rev_cfg.get('forbidden_disclosure_keys', ()))
        require_all = rev_cfg.get('require_all_targets', True)

        expected_by_id, added_rows = self._reverse_expected(originals, proof)
        added_by_id = {row['identity_key']: row for row, _ in added_rows}
        seen_originals: set[str] = set()
        seen_added: set[str] = set()
        output: list[dict[str, Any]] = []

        for row in rows:
            added_matches = [a for a in added_by_id.values() if _row_matches(row, a, match_mode)]
            orig_matches = [o for o in originals if _row_matches(row, o, match_mode)]
            if added_matches and orig_matches:
                raise ValueError(f'{self.prefix} reverse membership duplicated or ambiguous')
            if added_matches:
                if len(added_matches) != 1 or added_matches[0]['identity_key'] in seen_added:
                    raise ValueError(f'{self.prefix} reverse membership duplicated or ambiguous')
                _check(row, added_matches[0], self.lifecycle_fields, self.prefix)
                seen_added.add(added_matches[0]['identity_key'])
                if not inverse:
                    output.append(copy.deepcopy(row))
                continue
            if not orig_matches:
                if any(marker in row.get('source_disclosure', '') for marker in forbidden):
                    raise ValueError(f'{self.prefix} source note attached to an unqualified context')
                output.append(copy.deepcopy(row))
                continue
            if len(orig_matches) != 1 or orig_matches[0]['identity_key'] in seen_originals:
                raise ValueError(f'{self.prefix} reverse membership duplicated or ambiguous')
            old = orig_matches[0]
            ident = old['identity_key']
            seen_originals.add(ident)
            expected = expected_by_id[ident]
            before, after = (expected, old) if inverse else (old, expected)
            changed_fields = [k for k in set(old) | set(expected) if k not in old or k not in expected or _json(old[k]) != _json(expected[k])]
            already_projected = not inverse and expected != old and (
                ('source_disclosure' in changed_fields and row.get('source_disclosure') == expected.get('source_disclosure'))
                or all((k in row and k in expected and _json(row[k]) == _json(expected[k])) or (k not in row and k not in expected) for k in changed_fields)
            )
            if already_projected:
                _check(row, expected, self.lifecycle_fields, self.prefix)
                output.append(copy.deepcopy(row))
            else:
                _check(row, before, self.lifecycle_fields, self.prefix)
                output.append(_rewrite(row, before, after))

        if require_all and seen_originals != {old['identity_key'] for old in originals}:
            raise ValueError(f'{self.prefix} reverse membership incomplete')
        if inverse and seen_added != set(added_by_id):
            raise ValueError(f'{self.prefix} reverse added membership incomplete')
        if not inverse:
            for new_row, edit in added_rows:
                if new_row['identity_key'] not in seen_added:
                    output = _insert_at_position(output, new_row, edit.get('position'))
        return output

    def _daily(self, rows: list[dict[str, Any]], date: str, *, inverse: bool, root: Path | None = None, authenticate_fn: Callable[[], dict[str, Any] | None] | None = None) -> list[dict[str, Any]]:
        baseline_data = self.baseline(root=root)
        daily_cfg = self.spec.get('daily', {})
        edits = daily_cfg.get('edits', ())
        forbidden = tuple(daily_cfg.get('forbidden_disclosure_keys', ()))
        originals = self._daily_baseline(date, key=daily_cfg.get('fixture_key', 'daily'), layout=daily_cfg.get('daily_layout', 'flat'), root=root)

        protected_ids = {r['identity_key'] for r in baseline_data.get(self.spec.get('reverse', {}).get('fixture_key', 'reverse_rows'), ())}
        for edit in edits:
            protected_ids.update(_target_ids_for_edit(edit))

        if originals is None:
            if any(r.get('identity_key') in protected_ids or any(m in r.get('source_disclosure', '') for m in forbidden) for r in rows):
                raise ValueError(f'{self.prefix} appointment/note rebound to wrong daily date')
            return copy.deepcopy(rows)

        proof = self._run_auth(root, authenticate_fn)
        expected, added_positions, renumber = _apply_daily_edits(originals, originals, date, proof, edits, self.proof_cfg)

        if not inverse and len(rows) == len(expected) and expected != originals:
            try:
                for r, exp in zip(rows, expected):
                    _check(r, exp, self.lifecycle_fields, self.prefix)
                restored = self._daily(rows, date, inverse=True, root=root, authenticate_fn=authenticate_fn)
                return self._daily(restored, date, inverse=False, root=root, authenticate_fn=authenticate_fn)
            except ValueError:
                pass

        before = expected if inverse else originals
        if len(rows) != len(before):
            raise ValueError(f'{self.prefix} complete daily membership drift')
        for row, ref in zip(rows, before):
            _check(row, ref, self.lifecycle_fields, self.prefix)

        if inverse:
            removed_ids: set[str] = set()
            for edit in edits:
                dates_filter = edit.get('dates')
                if edit['op'] == 'remove_from_daily' and (dates_filter is None or date in dates_filter):
                    removed_ids.update(_target_ids_for_edit(edit))
            added_indices = {idx for idx, _ in added_positions}
            kept_supplied = [copy.deepcopy(r) for i, r in enumerate(rows) if i not in added_indices]
            kept_expected = [copy.deepcopy(r) for i, r in enumerate(expected) if i not in added_indices]
            kept_originals = [r for r in originals if r.get('identity_key') not in removed_ids]
            restored_iter = iter(
                dict(_rewrite(sup, exp, orig), **({'reading_order': orig['reading_order']} if renumber and 'reading_order' in orig else {}))
                for sup, exp, orig in zip(kept_supplied, kept_expected, kept_originals)
            )
            return [copy.deepcopy(orig) if orig.get('identity_key') in removed_ids else next(restored_iter) for orig in originals]

        forward, _, _ = _apply_daily_edits(rows, originals, date, proof, edits, self.proof_cfg)
        return forward

    def project_reverse(self, rows: list[dict[str, Any]], *, authenticate_fn: Callable[[], dict[str, Any] | None] | None = None) -> list[dict[str, Any]]:
        return self._reverse(rows, inverse=False, authenticate_fn=authenticate_fn)

    def restore_reverse(self, rows: list[dict[str, Any]], *, authenticate_fn: Callable[[], dict[str, Any] | None] | None = None) -> list[dict[str, Any]]:
        return self._reverse(rows, inverse=True, authenticate_fn=authenticate_fn)

    def project_daily(self, rows: list[dict[str, Any]], date: str, *, authenticate_fn: Callable[[], dict[str, Any] | None] | None = None) -> list[dict[str, Any]]:
        return self._daily(rows, date, inverse=False, authenticate_fn=authenticate_fn)

    def restore_daily(self, rows: list[dict[str, Any]], date: str, *, authenticate_fn: Callable[[], dict[str, Any] | None] | None = None) -> list[dict[str, Any]]:
        return self._daily(rows, date, inverse=True, authenticate_fn=authenticate_fn)

    # --- Mode: variant_groups ---

    def _select_variant_rule(self, original: dict[str, Any]) -> dict[str, Any]:
        for rule in self.spec.get('variant_rules', ()):
            match = rule.get('match')
            if match is None or _matches_fields(original, match):
                return rule
        raise ValueError(f'{self.prefix} no matching variant rule')

    def _expand_variants(self, original: dict[str, Any], date: str | None, proof: dict[str, Any] | None) -> list[dict[str, Any]]:
        rule = self._select_variant_rule(original)
        kind = rule['kind']
        new = copy.deepcopy(original)
        if kind == 'strip_display_ref_suffix':
            new['display_ref'] = original['display_ref'].split(rule['split_before'])[0]
            if new['display_ref'] == original['display_ref']:
                raise ValueError(rule.get('unchanged_error') or f'{self.prefix} unexpected retained display format')
            for edit in rule.get('edits', ()):
                new = _apply_row_edit(new, edit, proof, self.proof_cfg, original=original)
            return [new]
        if kind == 'endpoint_supersede':
            new.update(copy.deepcopy(rule['fields']))
            if 'source_locator_suffix' in rule:
                new['source_locator'] = original['source_locator'] + rule['source_locator_suffix']
            if 'span_updates' in rule:
                new['spans_json'] = _update_spans(original['spans_json'], rule['span_updates'], compact=False)
            for edit in rule.get('edits', ()):
                new = _apply_row_edit(new, edit, proof, self.proof_cfg, original=original)
            if date is not None:
                return [new]
            retired = copy.deepcopy(original)
            retired.update(copy.deepcopy(rule['retired_fields']))
            new.update(copy.deepcopy(rule.get('reverse_only_fields', {})))
            return [retired, new]
        raise ValueError(f'{self.prefix} unsupported variant rule kind: {kind}')

    def _related_context(self, row: dict[str, Any], known: dict[str, Any], context_fields: tuple[str, ...]) -> bool:
        same_context = all(row.get(f, '') == known.get(f, '') for f in context_fields)
        same_id = row.get('identity_key') == known.get('identity_key')
        same_locator = row.get('source_locator') == known.get('source_locator')
        return same_id and (same_context or same_locator) or same_locator and same_context

    def _transform_variant_groups(
        self, rows: list[dict[str, Any]], date: str | None, *, inverse: bool,
        root: Path | None = None, authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        frozen = self.baseline(root=root)
        proof = self._run_auth(root, authenticate_fn)
        cfg = self.spec.get('variant_groups', {})
        reverse_key, daily_key = cfg.get('reverse_key', 'reverse_rows'), cfg.get('daily_key', 'daily')
        context_fields = tuple(cfg['context_fields'])
        forbidden = tuple(cfg.get('forbidden_disclosure_keys', ()))
        originals = frozen[reverse_key] if date is None else frozen[daily_key].get(date, [])
        pairs = [(original, self._expand_variants(original, date, proof)) for original in originals]
        all_known = list(frozen[reverse_key]) + [r for values in frozen[daily_key].values() for r in values] + [
            v for original in frozen[reverse_key]
            if self._select_variant_rule(original)['kind'] == 'endpoint_supersede'
            for v in self._expand_variants(original, None, proof)
        ]
        matches: list[list[tuple[int, dict[str, Any]]]] = [[] for _ in pairs]
        output: list[dict[str, Any] | None] = []
        for row in rows:
            candidates = [i for i, (old, vs) in enumerate(pairs) if any(self._related_context(row, k, context_fields) for k in [old] + vs)]
            if len(candidates) > 1:
                raise ValueError(f'{self.prefix} ambiguous source context')
            if not candidates:
                if any(self._related_context(row, k, context_fields) for k in all_known) or any(m in row.get('source_disclosure', '') for m in forbidden):
                    raise ValueError(f'{self.prefix} source/context rebound or wrong daily date')
                output.append(copy.deepcopy(row))
                continue
            i = candidates[0]
            old, variants = pairs[i]
            matches[i].append((len(output), row))
            if inverse:
                output.append(None)
            else:
                if row.get('display_ref') != old['display_ref'] or row.get('removed_marker') != old.get('removed_marker'):
                    restored = self._transform_variant_groups(rows, date, inverse=True, root=root, authenticate_fn=authenticate_fn)
                    return self._transform_variant_groups(restored, date, inverse=False, root=root, authenticate_fn=authenticate_fn)
                _check(row, old, self.lifecycle_fields, self.prefix)
                output.extend(_rewrite(row, old, v) for v in variants)
        for (old, variants), group in zip(pairs, matches):
            if len(group) != (len(variants) if inverse else 1):
                raise ValueError(f'{self.prefix} target membership missing or duplicated')
            if inverse:
                for (_, row), expected in zip(group, variants):
                    _check(row, expected, self.lifecycle_fields, self.prefix)
                restored = _rewrite(group[0][1], variants[0], old)
                for (_, row), expected in zip(group[1:], variants[1:]):
                    for key in row.keys() - expected.keys():
                        if key in restored and _json(restored[key]) != _json(row[key]):
                            raise ValueError(f'{self.prefix} conflicting foreign fields')
                        restored[key] = copy.deepcopy(row[key])
                output[group[0][0]] = restored
        return [row for row in output if row is not None]

    # --- Mode: exact_snapshot (subset or full corpus exact snapshots) ---

    def _snapshot_reverse_pair(self, proof_doc: dict[str, Any] | None, *, root: Path | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        cfg = self.spec['exact_snapshot']
        rev_cfg = cfg['reverse']
        before = self.baseline(root=root)[rev_cfg.get('fixture_key', 'reverse')]
        marker = self.spec.get('marker') or ''
        if 'witness_rules' in cfg:
            return before, _transform_witness_corpus(before, cfg['witness_rules'], proof_doc, marker=marker, is_daily=False)
        variants, actions = cfg.get('proof_variants', {}), cfg.get('actions', {})
        after: list[dict[str, Any]] = []
        for row in before:
            for rule in rev_cfg['rules']:
                if _matches_fields(row, rule.get('match', {})):
                    after.append(_apply_snapshot_action(row, rule['action'], actions, variants, marker=marker))
                    break
        if 'append' in rev_cfg:
            template = next(r for r in before if _matches_fields(r, rev_cfg['append']['template_match']))
            after.append(_apply_snapshot_action(template, rev_cfg['append']['action'], actions, variants, marker=marker))
        return before, after

    def _snapshot_daily_pair(self, date: str, proof_doc: dict[str, Any] | None, *, root: Path | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any] | None]:
        cfg = self.spec['exact_snapshot']
        daily_cfg = cfg['daily']
        marker = self.spec.get('marker') or ''
        before = self._daily_baseline(date, key=daily_cfg.get('fixture_key', 'daily'), layout=daily_cfg.get('daily_layout', 'flat'), root=root)
        assert before is not None
        if 'groups' in daily_cfg:
            group = next(g for g in daily_cfg['groups'] if date in g['dates'])
            variants, actions = cfg.get('proof_variants', {}), cfg.get('actions', {})
            after: list[dict[str, Any]] = []
            for row in before:
                for rule in group.get('rules', ()):
                    if _matches_fields(row, rule.get('match', {})):
                        if not rule.get('drop'):
                            after.append(_apply_snapshot_action(row, rule['action'], actions, variants, marker=marker, date=date))
                        break
                else:
                    after.append(copy.deepcopy(row))
            if 'post_reorder_spec' in group:
                after = load_layer(group['post_reorder_spec'], root=self.root).apply_daily_reorder(after)
        else:
            group = None
            after = _transform_witness_corpus(before, cfg['witness_rules'], proof_doc, marker=marker, is_daily=True)
        if daily_cfg.get('renumber_reading_order', True):
            after = _renumber_reading_order(after)
        return before, after, group

    def _snapshot_recognized(self, rows: list[dict[str, Any]], *, root: Path | None = None) -> bool:
        cfg = self.spec['exact_snapshot']
        recognize = cfg.get('recognize_any', ())
        wcfg = cfg.get('witness_rules')
        if wcfg is None:
            return any(_matches_any_clause(r, recognize) for r in rows)
        rules, variants = wcfg['rules'], wcfg['witness_variants']
        added_ids = {
            'rid_' + hashlib.sha256(f"{vc['kind']}|{ident}|{rule[vc['ref_field']]}".encode()).hexdigest()[:20]
            for ident, rule in rules.items() for vc in variants.values() if rule.get(vc['ref_field']) is not None
        }
        targets = wcfg.get('original_context_targets', [])
        target_ids = set(rules) | {t['identity_key'] for t in targets}
        contexts: set[tuple[str, str, str]] = set()
        if any(r.get('identity_key') in target_ids for r in rows):
            filter_by_id = {t['identity_key']: t.get('predecessor_match', {}) for t in targets}
            for r in self.baseline(root=root)[cfg['reverse'].get('fixture_key', 'reverse')]:
                rid = r['identity_key']
                if rid in rules or (rid in filter_by_id and _matches_fields(r, filter_by_id[rid])):
                    contexts.add((rid, r.get('occasion', ''), r.get('service_hour', '')))
        return any(
            row.get('identity_key', '') in added_ids
            or _matches_any_clause(row, recognize)
            or (row.get('identity_key', ''), row.get('occasion', ''), row.get('service_hour', '')) in contexts
            for row in rows
        )

    def _reverse_exact_snapshot(
        self, rows: list[dict[str, Any]], *, inverse: bool, root: Path | None = None,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        effective_root = self._effective_root(root)
        cfg = self.spec['exact_snapshot']
        rev_cfg = cfg['reverse']
        proof_doc = self._run_auth(effective_root, authenticate_fn, need_proof_fallback='witness_rules' in cfg)
        before, after = self._snapshot_reverse_pair(proof_doc, root=effective_root)
        drift_error = rev_cfg.get('drift_error') or f'{self.prefix} complete reverse drift'

        if rev_cfg.get('scope', 'full') == 'full':
            return _exact_transition(rows, before, after, inverse=inverse, drift_error=drift_error)

        key_fields = tuple(rev_cfg['key_fields'])
        recognize = cfg.get('recognize_any', ())
        key_of = lambda r: tuple(r.get(f, '') for f in key_fields)
        has_append = 'append' in rev_cfg
        paired_after = after[:-1] if has_append else after

        if inverse:
            keys = {key_of(r) for r in before + after}
            owned = [r for r in rows if key_of(r) in keys or _matches_any_clause(r, recognize)]
            if _json(owned) != _json(after):
                raise ValueError(drift_error)
            replacements = {key_of(b): a for a, b in zip(before, paired_after)}
            appended_key = key_of(after[-1]) if has_append else None
            return [copy.deepcopy(replacements.get(key_of(r), r)) for r in rows if appended_key is None or key_of(r) != appended_key]

        if any(_matches_any_clause(r, recognize) for r in rows):
            restored = self._reverse_exact_snapshot(rows, inverse=True, root=effective_root, authenticate_fn=authenticate_fn)
            return self._reverse_exact_snapshot(restored, inverse=False, root=effective_root, authenticate_fn=authenticate_fn)

        keys = {key_of(r) for r in before}
        owned = [r for r in rows if key_of(r) in keys]
        if _json(owned) != _json(before):
            raise ValueError(drift_error)
        replacements = {key_of(a): b for a, b in zip(before, paired_after)}
        result = [copy.deepcopy(replacements.get(key_of(r), r)) for r in rows] + ([copy.deepcopy(after[-1])] if has_append else [])
        if 'membership' in rev_cfg:
            self._verify_exact_snapshot_membership(result, root=effective_root, authenticate_fn=authenticate_fn)
        return result

    def _daily_exact_snapshot(
        self, rows: list[dict[str, Any]], date: str, *, inverse: bool, root: Path | None = None,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        effective_root = self._effective_root(root)
        cfg = self.spec['exact_snapshot']
        daily_cfg = cfg['daily']
        in_scope = (
            any(date in g['dates'] for g in daily_cfg['groups']) if 'groups' in daily_cfg
            else self._daily_baseline(date, key=daily_cfg.get('fixture_key', 'daily'), layout=daily_cfg.get('daily_layout', 'flat'), root=effective_root) is not None
        )
        if not in_scope:
            if self._snapshot_recognized(rows, root=effective_root):
                raise ValueError(daily_cfg.get('wrong_date_error') or f'{self.prefix} wrong daily date')
            return copy.deepcopy(rows)

        proof_doc = self._run_auth(effective_root, authenticate_fn, need_proof_fallback='witness_rules' in cfg)
        before, after, group = self._snapshot_daily_pair(date, proof_doc, root=effective_root)
        drift_error = daily_cfg.get('drift_error') or f'{self.prefix} complete daily drift'
        normalize_fn = restore_before_fn = recognized = None
        if group is not None:
            recognized = self._snapshot_recognized(rows, root=effective_root)
            if 'pre_normalize_module' in group:
                fn = getattr(importlib.import_module(group['pre_normalize_module']), group.get('pre_normalize_function', 'restore_daily_order'))
                normalize_fn = lambda rs: fn(rs, date)
            if 'post_reorder_spec' in group:
                restore_before_fn = load_layer(group['post_reorder_spec'], root=self.root).apply_daily_reorder
        return _exact_transition(rows, before, after, inverse=inverse, drift_error=drift_error, recognized=recognized, normalize_fn=normalize_fn, restore_before_fn=restore_before_fn)

    def _verify_exact_snapshot_membership(
        self, rows: list[dict[str, Any]], *, root: Path | None = None,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> dict[str, Any]:
        mem = self.spec['exact_snapshot']['reverse']['membership']
        restored = self._reverse_exact_snapshot(rows, inverse=True, root=root, authenticate_fn=authenticate_fn)
        if 'module' in mem:
            result = getattr(importlib.import_module(mem['module']), mem['function'])(restored)
            additions, removals = int(mem.get('additions', 0)), int(mem.get('removals', 0))
            return {'row_count': result['row_count'] + additions - removals, 'predecessor_rows': result['row_count'], 'additions': additions, 'removals': removals}
        return copy.deepcopy(mem)

    # --- Mode: daily_reorder + shared dispatch ---

    def apply_daily_reorder(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Apply declared subset reordering and reading_order renumbering to a day's rows."""
        cfg = self.spec['daily_reorder']
        section_field, slot_field = cfg.get('section_field', 'service_section'), cfg.get('slot_field', 'slot')
        slot_value, ref_field = cfg.get('slot_value', 'Gospel'), cfg.get('ref_field', 'canonical_mt_ref')
        expected = copy.deepcopy(rows)
        for section, refs in cfg['tables'].items():
            positions = [i for i, row in enumerate(rows) if row.get(section_field) == section and row.get(slot_field) == slot_value]
            if len(positions) != len(refs):
                raise ValueError(cfg.get('incomplete_error') or f'{self.prefix} predecessor quartet incomplete')
            for i, ref in zip(positions, refs):
                matches = [r for r in rows if r.get(section_field) == section and r.get(ref_field) == ref]
                if len(matches) != 1:
                    raise ValueError(cfg.get('ambiguous_error') or f'{self.prefix} predecessor source selection ambiguous')
                expected[i] = copy.deepcopy(matches[0])
        return _renumber_reading_order(expected)

    def restore_daily_order(
        self, rows: list[dict[str, Any]], date: str, *, root: Path | None = None,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        """Restore predecessor daily order when successor permutation is detected."""
        cfg = self.spec['daily_reorder']
        if date not in cfg['dates']:
            return rows
        occasion, section_field = cfg['occasion'], cfg.get('section_field', 'service_section')
        slot_field, slot_value = cfg.get('slot_field', 'slot'), cfg.get('slot_value', 'Gospel')
        ref_field = cfg.get('ref_field', 'canonical_mt_ref')
        has_successor = any(
            tuple(r.get(ref_field) for r in rows if r.get('occasion') == occasion and r.get(section_field) == sec and r.get(slot_field) == slot_value) == tuple(refs)
            for sec, refs in cfg['tables'].items()
        )
        if not has_successor:
            return rows
        effective_root = self._effective_root(root)
        self._run_auth(effective_root, authenticate_fn)
        before = self._daily_baseline(date, key=cfg.get('daily_key', 'daily'), root=effective_root)
        assert before is not None
        expected = self.apply_daily_reorder(before)
        return _exact_transition(rows, before, expected, inverse=True, drift_error=cfg.get('drift_error') or f'{self.prefix} full-day source/context/cell drift')

    def verify_membership(
        self, rows: list[dict[str, Any]], *, root: Path | None = None,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> dict[str, Any]:
        """Verify reverse row-count / predecessor membership contract for modes declaring one."""
        if self.mode == 'exact_snapshot' and 'membership' in self.spec['exact_snapshot'].get('reverse', {}):
            return self._verify_exact_snapshot_membership(rows, root=root, authenticate_fn=authenticate_fn)
        raise ValueError(f'{self.prefix} does not declare membership verification')

    def _dispatch_rows(
        self, rows: list[dict[str, Any]], *, inverse: bool, date: str | None = None,
        root: Path | None = None, authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        if self.mode == 'variant_groups':
            return self._transform_variant_groups(rows, date, inverse=inverse, root=root, authenticate_fn=authenticate_fn)
        if self.mode == 'exact_snapshot':
            if date is None:
                return self._reverse_exact_snapshot(rows, inverse=inverse, root=root, authenticate_fn=authenticate_fn)
            return self._daily_exact_snapshot(rows, date, inverse=inverse, root=root, authenticate_fn=authenticate_fn)
        return self._reverse(rows, inverse=inverse, root=root, authenticate_fn=authenticate_fn) if date is None else self._daily(rows, date, inverse=inverse, root=root, authenticate_fn=authenticate_fn)

    def project_rows(self, rows: list[dict[str, Any]], *, date: str | None = None, root: Path | None = None, authenticate_fn: Callable[[], dict[str, Any] | None] | None = None) -> list[dict[str, Any]]:
        """Project reverse (`date=None`) or daily (`date=YYYY-MM-DD`) rows forward."""
        return self._dispatch_rows(rows, inverse=False, date=date, root=root, authenticate_fn=authenticate_fn)

    def restore_rows(self, rows: list[dict[str, Any]], *, date: str | None = None, root: Path | None = None, authenticate_fn: Callable[[], dict[str, Any] | None] | None = None) -> list[dict[str, Any]]:
        """Restore reverse (`date=None`) or daily (`date=YYYY-MM-DD`) rows to predecessor state."""
        return self._dispatch_rows(rows, inverse=True, date=date, root=root, authenticate_fn=authenticate_fn)


def load_spec(relative_path: str, *, root: Path = ROOT) -> dict[str, Any]:
    spec = json.loads(_read_authenticated(relative_path, root=root, prefix='Repair').decode('utf-8'))
    repair_schema.validate_spec(spec, root=root)
    repair_schema.validate_spec_membership(relative_path, root=root)
    return spec


def load_layer(relative_path: str, *, root: Path = ROOT) -> RepairLayer:
    return RepairLayer(load_spec(relative_path, root=root), root=root)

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


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _read_authenticated(
    relative: str,
    digest: str | None = None,
    *,
    root: Path = ROOT,
    prefix: str = 'Repair',
) -> bytes:
    """Resolve and read a repo-relative file without path escape or symlink drift."""
    if not isinstance(relative, str) or not relative or '\\' in relative:
        raise ValueError(f'{prefix} source path escape')
    pure = PurePosixPath(relative)
    if pure.is_absolute() or '..' in pure.parts:
        raise ValueError(f'{prefix} source path escape')
    path = source_paths.resolve(root, relative)
    root_resolved = root.resolve()
    if path.is_symlink() or not path.resolve().is_relative_to(root_resolved):
        raise ValueError(f'{prefix} source path escape')
    data = path.read_bytes()
    if digest is not None and hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f'{prefix} source authentication failed: {relative}')
    return data


@lru_cache(maxsize=16)
def _decode_json_gz(data: bytes) -> Any:
    return json.loads(gzip.decompress(data))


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


def _substitute_placeholders(
    value: Any,
    proof: dict[str, Any] | None,
    proof_cfg: dict[str, Any] | None,
    *,
    original: dict[str, Any] | None = None,
    new: dict[str, Any] | None = None,
) -> Any:
    if isinstance(value, str):
        if value == '$proof.path' and proof_cfg and 'path' in proof_cfg:
            return proof_cfg['path']
        if value == '$proof.sha256' and proof_cfg and 'sha256' in proof_cfg:
            return proof_cfg['sha256']
        if value.startswith('$original.') and original is not None:
            return original[value[len('$original.'):]]
        if value.startswith('$new.') and new is not None:
            return new[value[len('$new.'):]]
        return value
    if isinstance(value, list):
        return [
            _substitute_placeholders(item, proof, proof_cfg, original=original, new=new)
            for item in value
        ]
    if isinstance(value, dict):
        return {
            k: _substitute_placeholders(v, proof, proof_cfg, original=original, new=new)
            for k, v in value.items()
        }
    return value


def _apply_row_edit(
    row: dict[str, Any],
    edit: dict[str, Any],
    proof: dict[str, Any] | None,
    proof_cfg: dict[str, Any] | None,
    *,
    original: dict[str, Any] | None = None,
) -> dict[str, Any]:
    op = edit['op']
    result = copy.deepcopy(row)
    if op == 'attach_disclosure_note':
        key = edit['disclosure_key']
        note: dict[str, Any] = {}
        if edit.get('include_proof'):
            if proof is None:
                raise ValueError('attach_disclosure_note with include_proof requires proof')
            note.update(copy.deepcopy(proof))
        extra = _substitute_placeholders(
            edit.get('extra', {}),
            proof,
            proof_cfg,
            original=original,
            new=result,
        )
        note.update(extra)
        disclosures = json.loads(result['source_disclosure'])
        mode = edit.get('mode', 'merge_into_sources')
        if mode == 'merge_into_sources':
            for source in disclosures:
                source[key] = copy.deepcopy(note)
        elif mode == 'append':
            disclosures.append(copy.deepcopy(note))
            if 'source_disclosure_count' in result:
                result['source_disclosure_count'] = str(len(disclosures))
        else:
            raise ValueError(f'Unsupported disclosure mode: {mode}')
        result['source_disclosure'] = _json(disclosures)
        return result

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
    for field, value in expected.items():
        if field not in row or _json(row[field]) != _json(value):
            raise ValueError(f'{prefix} source/context/coordinate drift: {field}')
    for field in lifecycle_fields:
        if field not in expected and field in row:
            raise ValueError(f'{prefix} unexpected lifecycle field: {field}')


def _rewrite(row: dict[str, Any], before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(row)
    for field in set(before) | set(after):
        if field not in after:
            result.pop(field, None)
        elif field not in before or _json(before[field]) != _json(after[field]):
            result[field] = copy.deepcopy(after[field])
    return result


def _row_matches(row: dict[str, Any], target: dict[str, Any], mode: str) -> bool:
    if mode == 'identity_or_locator':
        return (
            row.get('identity_key') == target.get('identity_key')
            or row.get('source_locator') == target.get('source_locator')
        )
    if mode == 'identity_key':
        return row.get('identity_key') == target.get('identity_key')
    raise ValueError(f'Unsupported match_mode: {mode}')


def _target_ids_for_edit(edit: dict[str, Any]) -> set[str]:
    ids: set[str] = set()
    if 'target_identity_key' in edit:
        ids.add(edit['target_identity_key'])
    for item in edit.get('target_identity_keys', ()):
        ids.add(item)
    return ids


def _materialize_added_row(
    edit: dict[str, Any],
    pool: list[dict[str, Any]],
    proof: dict[str, Any] | None,
    proof_cfg: dict[str, Any] | None,
) -> dict[str, Any]:
    if 'row' in edit:
        base = copy.deepcopy(edit['row'])
    elif 'from_identity_key' in edit:
        matches = [r for r in pool if r.get('identity_key') == edit['from_identity_key']]
        if len(matches) != 1:
            raise ValueError(f"add_row template not unique: {edit['from_identity_key']}")
        base = copy.deepcopy(matches[0])
        if 'fields' in edit:
            base.update(copy.deepcopy(edit['fields']))
    else:
        raise ValueError('add_row requires row or from_identity_key')
    for sub in edit.get('post_edits', ()):
        base = _apply_row_edit(base, sub, proof, proof_cfg)
    return base


def _insert_at_position(
    rows: list[dict[str, Any]],
    new_row: dict[str, Any],
    position: Any,
) -> list[dict[str, Any]]:
    output = list(rows)
    if position is None or position == 'append':
        output.append(copy.deepcopy(new_row))
        return output
    if isinstance(position, dict) and 'index' in position:
        idx = int(position['index'])
        output.insert(idx, copy.deepcopy(new_row))
        return output
    if isinstance(position, dict) and 'after_identity_key' in position:
        anchor = position['after_identity_key']
        for i, row in enumerate(output):
            if row.get('identity_key') == anchor:
                output.insert(i + 1, copy.deepcopy(new_row))
                return output
        raise ValueError(f'add_row anchor not found: {anchor}')
    if isinstance(position, dict) and 'before_identity_key' in position:
        anchor = position['before_identity_key']
        for i, row in enumerate(output):
            if row.get('identity_key') == anchor:
                output.insert(i, copy.deepcopy(new_row))
                return output
        raise ValueError(f'add_row anchor not found: {anchor}')
    raise ValueError(f'Unsupported add_row position: {position}')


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


def _render_proof_template(
    value: Any,
    row: dict[str, Any],
    lookup_entry: dict[str, Any] | None,
    date: str | None,
) -> Any:
    if isinstance(value, str):
        if value == '$date':
            return date
        if value.startswith('$row.'):
            return row.get(value[len('$row.'):])
        if value.startswith('$lookup.'):
            if lookup_entry is None:
                raise ValueError('Proof template requires lookup entry')
            return lookup_entry[value[len('$lookup.'):]]
        return value
    if isinstance(value, list):
        return [_render_proof_template(item, row, lookup_entry, date) for item in value]
    if isinstance(value, dict):
        return {k: _render_proof_template(v, row, lookup_entry, date) for k, v in value.items()}
    return copy.deepcopy(value)


def _apply_subset_action(
    row: dict[str, Any],
    action_name: str,
    actions: dict[str, Any],
    variants: dict[str, Any],
    *,
    marker: str | None,
    date: str | None = None,
) -> dict[str, Any]:
    action = actions[action_name]
    variant = variants[action['proof_variant']]
    lookup_entry = None
    if 'lookup' in variant:
        lookup_entry = variant['lookup'][row[variant['lookup_field']]]
    proof = _render_proof_template(variant['template'], row, lookup_entry, date)

    source_entry = None
    if variant.get('add_source'):
        source_entry = copy.deepcopy(variant['source'])
        if 'source_locator' in source_entry:
            source_entry['source_locator'] = source_entry['source_locator'].format(**proof)
        proof_key = action.get('source_proof_key')
        if proof_key:
            source_entry[proof_key] = proof

    updated = copy.deepcopy(row)
    for k, v in action.get('replace_fields', {}).items():
        if k == 'spans_json' and isinstance(v, list):
            updated[k] = _json(v)
        else:
            updated[k] = copy.deepcopy(v)
    if action.get('copy_source_fields') and source_entry is not None:
        proof_key = action.get('source_proof_key')
        for k, v in source_entry.items():
            if k != proof_key:
                updated[k] = copy.deepcopy(v)
    for k, v in action.get('if_present_fields', {}).items():
        if k in updated:
            updated[k] = copy.deepcopy(v)

    if marker:
        updated[marker] = _json(proof)
    if 'source_disclosure' in updated:
        sources = json.loads(updated['source_disclosure'])
        if source_entry is not None:
            sources.append(source_entry)
        updated['source_disclosure'] = _json(sources)
        updated['source_disclosure_count'] = str(len(sources))

    for k, v in action.get('set_fields', {}).items():
        updated[k] = copy.deepcopy(v)
    return updated


_SIMPLE_SPAN_RE = re.compile(r'(\w+) (\d+):(\d+)-(?:([0-9]+):)?([0-9]+)')


def _parse_single_span(ref: str, lxx: str, convention: str, validation_basis: str) -> dict[str, Any]:
    match = _SIMPLE_SPAN_RE.fullmatch(ref)
    if match is None:
        raise ValueError(f'Unsupported literal appointment reference: {ref}')
    book, ch, start, endch, end = match.groups()
    return {
        'book': book,
        'chapter_start': int(ch),
        'chapter_end': int(endch or ch),
        'verse_start': int(start),
        'verse_end': int(end),
        'source_ref': ref,
        'source_convention': convention,
        'canonical_mt_ref': ref,
        'canonical_lxx_ref': lxx,
        'confidence': 'source_qualified',
        'validation_basis': validation_basis,
    }


def _attach_corpus_disclosure(
    original: dict[str, Any],
    proof: dict[str, Any],
    *,
    marker: str,
    default_source: dict[str, Any],
    source: dict[str, Any] | None = None,
) -> dict[str, Any]:
    row = copy.deepcopy(original)
    row[marker] = _json(proof)
    disclosures = json.loads(row['source_disclosure'])
    if source is None:
        proof_key = default_source.get('proof_key')
        source = {k: copy.deepcopy(v) for k, v in default_source.items() if k != 'proof_key'}
        if proof_key:
            source[proof_key] = proof
    disclosures.append(source)
    row['source_disclosure'] = _json(disclosures)
    row['source_disclosure_count'] = str(len(disclosures))
    return row


def _build_corpus_proof(proof_base: dict[str, Any], kind: str, **fields: Any) -> dict[str, Any]:
    proof = copy.deepcopy(proof_base)
    proof['kind'] = kind
    proof.update(fields)
    return proof


def _render_corpus_witness(
    original: dict[str, Any],
    rule: dict[str, Any],
    variant: dict[str, Any],
    proof_base: dict[str, Any],
    default_source: dict[str, Any],
    proof_doc: dict[str, Any] | None,
    *,
    marker: str,
) -> dict[str, Any]:
    ref = rule[variant['ref_field']]
    if ref is None:
        raise ValueError('No authorized appointment for this source')
    row = copy.deepcopy(original)
    kind = variant['kind']
    lxx = rule.get(variant.get('lxx_override_field', ''), ref) if variant.get('lxx_override_field') else ref
    proof = _build_corpus_proof(
        proof_base,
        kind,
        predecessor_identity=original['identity_key'],
        source_ref=ref,
        api_literal=rule['api_literal'],
        reader_printed=rule['reader_ref'],
        active=variant['active'],
        **copy.deepcopy(variant.get('extra_proof_fields', {})),
    )
    occasion_paths = variant.get('occasion_source_paths', {})
    src_path = occasion_paths.get(original.get('occasion', ''), variant.get('default_source_path', ''))
    capture_name = rule.get('capture')
    archived_sha256 = ''
    if variant.get('capture_fields') and capture_name is not None:
        captures = (proof_doc or {}).get('captures', {})
        archived_sha256 = captures[capture_name]['archived_sha256']
        proof['capture'] = capture_name
        proof['archived_sha256'] = archived_sha256
        proof.update(copy.deepcopy(variant['capture_fields']))

    locator = variant['source_locator_template'].format(
        path=src_path,
        line=rule['line'],
        literal=rule['api_literal'],
        source_path=proof_base.get('source_path', ''),
        capture=capture_name or '',
        archived_sha256=archived_sha256,
    )
    identity = 'rid_' + hashlib.sha256(f"{kind}|{original['identity_key']}|{ref}".encode()).hexdigest()[:20]
    proof_key = default_source.get('proof_key')
    source = {
        'source_family': variant['source_family'],
        'source_kind': variant.get('source_kind', 'pascha_day_hour'),
        'source_title': variant['source_title'],
        'source_edition': variant['source_edition'],
        'source_locator': locator,
    }
    if proof_key:
        source[proof_key] = proof
    row.update(
        identity_key=identity,
        canonical_mt_ref=ref,
        canonical_lxx_ref=lxx,
        display_ref=ref,
        current_status=variant['current_status'],
        active=variant['active'],
        removed_marker=variant.get('removed_marker', ''),
        source_disclosure='[]',
        source_disclosure_count='0',
        **{k: v for k, v in source.items() if k != proof_key},
    )
    for field, value in variant.get('if_present_fields', {}).items():
        if field in row:
            row[field] = copy.deepcopy(value)
    if variant.get('append_brenton_when_different_lxx') and lxx != ref:
        row['display_ref'] = f'{ref} (Brenton {lxx})'
    row['spans_json'] = _json([
        _parse_single_span(ref, lxx, variant['span_convention'], variant['span_validation_basis'])
    ])
    return _attach_corpus_disclosure(
        row, proof, marker=marker, default_source=default_source, source=source,
    )


def _apply_corpus_annotations(
    row: dict[str, Any],
    annotations: list[dict[str, Any]],
    proof_base: dict[str, Any],
    default_source: dict[str, Any],
    *,
    marker: str,
) -> dict[str, Any]:
    for note in annotations:
        if not _matches_fields(row, note['match']):
            continue
        proof = _build_corpus_proof(proof_base, note['kind'], **copy.deepcopy(note['proof_fields']))
        out = _attach_corpus_disclosure(row, proof, marker=marker, default_source=default_source)
        for k, v in note.get('set_fields', {}).items():
            out[k] = copy.deepcopy(v)
        if 'proof_copy_field' in note:
            out[note['proof_copy_field']] = _json(proof)
        if 'span_updates' in note:
            spans = json.loads(out['spans_json'])
            for span in spans:
                span.update(copy.deepcopy(note['span_updates']))
            out['spans_json'] = _json(spans)
        return out
    return copy.deepcopy(row)


class RepairLayer:
    """Compiled runtime handle for a declarative repair specification."""

    def __init__(self, spec: dict[str, Any], *, root: Path = ROOT) -> None:
        if spec.get('schema') != SCHEMA:
            raise ValueError(f"Unsupported repair spec schema: {spec.get('schema')!r}")
        self.spec = spec
        self.root = root
        self.prefix = spec.get('error_prefix') or spec.get('name') or 'Repair'
        self.fixture_cfg = spec['fixture']
        self.proof_cfg = spec.get('proof')
        self.lifecycle_fields = tuple(spec.get('lifecycle_fields', DEFAULT_LIFECYCLE_FIELDS))

    def baseline(self, *, root: Path | None = None) -> dict[str, Any]:
        """Read and authenticate the frozen predecessor fixture fresh on every call."""
        raw = _read_authenticated(
            self.fixture_cfg['path'],
            self.fixture_cfg['sha256'],
            root=self.root if root is None else root,
            prefix=self.prefix,
        )
        if self.fixture_cfg['path'].endswith('.gz'):
            return _decode_json_gz(raw)
        return json.loads(raw.decode('utf-8'))

    def read_fixture(self, name: str, *, root: Path | None = None) -> Any:
        """Read and authenticate a named secondary fixture declared in the spec."""
        cfg = self.spec['secondary_fixtures'][name]
        raw = _read_authenticated(
            cfg['path'],
            cfg['sha256'],
            root=self.root if root is None else root,
            prefix=self.prefix,
        )
        fmt = cfg.get('format', 'json')
        if fmt == 'jsonl.gz':
            return [json.loads(line) for line in gzip.decompress(raw).splitlines()]
        if fmt == 'json.gz' or cfg['path'].endswith('.gz'):
            return _decode_json_gz(raw)
        return json.loads(raw.decode('utf-8'))

    def authenticate(self, *, root: Path | None = None) -> dict[str, Any] | None:
        """Authenticate pinned sources, file assertions, and read-only SQLite checks."""
        effective_root = self.root if root is None else root
        proof: dict[str, Any] | None = None
        if self.proof_cfg is not None:
            if 'path' in self.proof_cfg:
                proof = json.loads(
                    _read_authenticated(
                        self.proof_cfg['path'],
                        self.proof_cfg['sha256'],
                        root=effective_root,
                        prefix=self.prefix,
                    ).decode('utf-8')
                )
                pinned_field = self.proof_cfg.get('pinned_files_field')
                if pinned_field:
                    for rel_path, digest in proof[pinned_field].items():
                        _read_authenticated(rel_path, digest, root=effective_root, prefix=self.prefix)
            elif 'literal' in self.proof_cfg:
                proof = copy.deepcopy(self.proof_cfg['literal'])

        for assertion in self.spec.get('assertions', ()):
            self._check_assertion(assertion, proof, root=effective_root)
        return proof

    def _check_assertion(
        self,
        assertion: dict[str, Any],
        proof: dict[str, Any] | None,
        *,
        root: Path | None = None,
    ) -> None:
        effective_root = self.root if root is None else root
        kind = assertion['type']
        if kind == 'pinned_sha256':
            _read_authenticated(
                assertion['path'],
                assertion['sha256'],
                root=effective_root,
                prefix=self.prefix,
            )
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

    def _reverse_expected(
        self,
        originals: list[dict[str, Any]],
        proof: dict[str, Any] | None,
    ) -> tuple[dict[str, dict[str, Any]], list[tuple[dict[str, Any], dict[str, Any]]]]:
        rev_cfg = self.spec.get('reverse', {})
        edits = rev_cfg.get('edits', ())
        expected_by_id: dict[str, dict[str, Any]] = {
            old['identity_key']: copy.deepcopy(old) for old in originals
        }
        added_rows: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for edit in edits:
            if edit['op'] == 'add_row':
                new_row = _materialize_added_row(edit, originals, proof, self.proof_cfg)
                added_rows.append((new_row, edit))
                continue
            targets = _target_ids_for_edit(edit)
            for ident, current in list(expected_by_id.items()):
                if not targets or ident in targets:
                    expected_by_id[ident] = _apply_row_edit(current, edit, proof, self.proof_cfg)
        return expected_by_id, added_rows

    def _reverse(
        self,
        rows: list[dict[str, Any]],
        *,
        inverse: bool,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        rev_cfg = self.spec.get('reverse', {})
        fixture_key = rev_cfg.get('fixture_key', 'reverse_rows')
        originals = self.baseline()[fixture_key]
        proof = (authenticate_fn or self.authenticate)()
        match_mode = rev_cfg.get('match_mode', 'identity_or_locator')
        forbidden = tuple(rev_cfg.get('forbidden_disclosure_keys', ()))
        require_all = rev_cfg.get('require_all_targets', True)

        expected_by_id, added_rows = self._reverse_expected(originals, proof)
        added_by_id = {row['identity_key']: row for row, _ in added_rows}

        seen_originals: set[str] = set()
        seen_added: set[str] = set()
        output: list[dict[str, Any]] = []

        for row in rows:
            added_matches = [
                added for added in added_by_id.values() if _row_matches(row, added, match_mode)
            ]
            orig_matches = [
                old for old in originals if _row_matches(row, old, match_mode)
            ]
            if added_matches and orig_matches:
                raise ValueError(f'{self.prefix} reverse membership duplicated or ambiguous')
            if added_matches:
                if len(added_matches) != 1 or added_matches[0]['identity_key'] in seen_added:
                    raise ValueError(f'{self.prefix} reverse membership duplicated or ambiguous')
                added_expected = added_matches[0]
                _check(row, added_expected, self.lifecycle_fields, self.prefix)
                seen_added.add(added_expected['identity_key'])
                if not inverse:
                    output.append(copy.deepcopy(row))
                continue

            if not orig_matches:
                disclosure_text = row.get('source_disclosure', '')
                if any(marker in disclosure_text for marker in forbidden):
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
            changed_fields = [
                k for k in set(old) | set(expected)
                if k not in old or k not in expected or _json(old[k]) != _json(expected[k])
            ]
            already_projected = False
            if not inverse and expected != old:
                if 'source_disclosure' in changed_fields and row.get('source_disclosure') == expected.get('source_disclosure'):
                    already_projected = True
                elif all(
                    (k in row and k in expected and _json(row[k]) == _json(expected[k]))
                    or (k not in row and k not in expected)
                    for k in changed_fields
                ):
                    already_projected = True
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

    def project_reverse(
        self,
        rows: list[dict[str, Any]],
        *,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        return self._reverse(rows, inverse=False, authenticate_fn=authenticate_fn)

    def restore_reverse(
        self,
        rows: list[dict[str, Any]],
        *,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        return self._reverse(rows, inverse=True, authenticate_fn=authenticate_fn)

    def _expected_daily(
        self,
        originals: list[dict[str, Any]],
        date: str,
        proof: dict[str, Any] | None,
    ) -> tuple[list[dict[str, Any]], list[tuple[int, dict[str, Any]]], bool]:
        daily_cfg = self.spec.get('daily', {})
        edits = daily_cfg.get('edits', ())
        working = [copy.deepcopy(r) for r in originals]
        renumber = False
        added_identities: list[str] = []

        for edit in edits:
            op = edit['op']
            dates_filter = edit.get('dates')
            if dates_filter is not None and date not in dates_filter:
                continue
            if op == 'remove_from_daily':
                targets = _target_ids_for_edit(edit)
                working = [r for r in working if r.get('identity_key') not in targets]
                if edit.get('renumber_reading_order', True):
                    renumber = True
            elif op == 'add_row':
                new_row = _materialize_added_row(edit, originals, proof, self.proof_cfg)
                working = _insert_at_position(working, new_row, edit.get('position'))
                added_identities.append(new_row['identity_key'])
                if edit.get('renumber_reading_order', True):
                    renumber = True
            else:
                targets = _target_ids_for_edit(edit)
                working = [
                    _apply_row_edit(r, edit, proof, self.proof_cfg)
                    if (not targets or r.get('identity_key') in targets)
                    else r
                    for r in working
                ]

        if renumber:
            working = [dict(r, reading_order=i) for i, r in enumerate(working, 1)]
        added_positions = [
            (i, r) for i, r in enumerate(working) if r.get('identity_key') in added_identities
        ]
        return working, added_positions, renumber

    def _daily(
        self,
        rows: list[dict[str, Any]],
        date: str,
        *,
        inverse: bool,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        baseline_data = self.baseline()
        daily_cfg = self.spec.get('daily', {})
        fixture_key = daily_cfg.get('fixture_key', 'daily')
        frozen = baseline_data[fixture_key]
        forbidden = tuple(daily_cfg.get('forbidden_disclosure_keys', ()))

        protected_ids: set[str] = set()
        for r in baseline_data.get(self.spec.get('reverse', {}).get('fixture_key', 'reverse_rows'), ()):
            protected_ids.add(r['identity_key'])
        for edit in daily_cfg.get('edits', ()):
            protected_ids.update(_target_ids_for_edit(edit))

        if date not in frozen:
            if any(
                r.get('identity_key') in protected_ids
                or any(marker in r.get('source_disclosure', '') for marker in forbidden)
                for r in rows
            ):
                raise ValueError(f'{self.prefix} appointment/note rebound to wrong daily date')
            return copy.deepcopy(rows)

        proof = (authenticate_fn or self.authenticate)()
        originals = frozen[date]
        expected, added_positions, renumber = self._expected_daily(originals, date, proof)

        is_post_edit_replay = False
        if not inverse and len(rows) == len(expected) and expected != originals:
            if len(expected) != len(originals):
                is_post_edit_replay = True
            else:
                try:
                    for r, exp in zip(rows, expected):
                        _check(r, exp, self.lifecycle_fields, self.prefix)
                    is_post_edit_replay = True
                except ValueError:
                    is_post_edit_replay = False
        if is_post_edit_replay:
            # Explicit replay control, not an authenticity oracle for new data.
            restored = self._daily(rows, date, inverse=True, authenticate_fn=authenticate_fn)
            return self._daily(restored, date, inverse=False, authenticate_fn=authenticate_fn)

        before = expected if inverse else originals
        if len(rows) != len(before):
            raise ValueError(f'{self.prefix} complete daily membership drift')
        for row, ref in zip(rows, before):
            _check(row, ref, self.lifecycle_fields, self.prefix)

        if inverse:
            removed_ids: set[str] = set()
            for edit in daily_cfg.get('edits', ()):
                if edit['op'] == 'remove_from_daily':
                    removed_ids.update(_target_ids_for_edit(edit))
            added_indices = {idx for idx, _ in added_positions}
            kept_supplied = [copy.deepcopy(r) for i, r in enumerate(rows) if i not in added_indices]
            kept_expected = [copy.deepcopy(r) for i, r in enumerate(expected) if i not in added_indices]
            kept_originals = [r for r in originals if r.get('identity_key') not in removed_ids]
            if len(kept_supplied) != len(kept_originals):
                raise ValueError(f'{self.prefix} complete daily membership drift')

            restored_kept: list[dict[str, Any]] = []
            for sup, exp, orig in zip(kept_supplied, kept_expected, kept_originals):
                restored = _rewrite(sup, exp, orig)
                if renumber and 'reading_order' in orig:
                    restored['reading_order'] = orig['reading_order']
                restored_kept.append(restored)

            supplied_iter = iter(restored_kept)
            result: list[dict[str, Any]] = []
            for orig in originals:
                if orig.get('identity_key') in removed_ids:
                    result.append(copy.deepcopy(orig))
                else:
                    result.append(next(supplied_iter))
            return result

        # Forward projection preserving foreign fields on kept rows.
        working = [copy.deepcopy(r) for r in rows]
        for edit in daily_cfg.get('edits', ()):
            dates_filter = edit.get('dates')
            if dates_filter is not None and date not in dates_filter:
                continue
            op = edit['op']
            if op == 'remove_from_daily':
                targets = _target_ids_for_edit(edit)
                working = [r for r in working if r.get('identity_key') not in targets]
            elif op == 'add_row':
                new_row = _materialize_added_row(edit, originals, proof, self.proof_cfg)
                working = _insert_at_position(working, new_row, edit.get('position'))
            else:
                targets = _target_ids_for_edit(edit)
                working = [
                    _apply_row_edit(r, edit, proof, self.proof_cfg)
                    if (not targets or r.get('identity_key') in targets)
                    else r
                    for r in working
                ]
        if renumber:
            working = [dict(r, reading_order=i) for i, r in enumerate(working, 1)]
        return working

    def project_daily(
        self,
        rows: list[dict[str, Any]],
        date: str,
        *,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        return self._daily(rows, date, inverse=False, authenticate_fn=authenticate_fn)

    def restore_daily(
        self,
        rows: list[dict[str, Any]],
        date: str,
        *,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        return self._daily(rows, date, inverse=True, authenticate_fn=authenticate_fn)

    def _select_variant_rule(self, original: dict[str, Any]) -> dict[str, Any]:
        for rule in self.spec.get('variant_rules', ()):
            match = rule.get('match')
            if match is None or all(original.get(k) == v for k, v in match.items()):
                return rule
        raise ValueError(f'{self.prefix} no matching variant rule')

    def _expand_variants(
        self,
        original: dict[str, Any],
        date: str | None,
        proof: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        rule = self._select_variant_rule(original)
        kind = rule['kind']
        if kind == 'strip_display_ref_suffix':
            new = copy.deepcopy(original)
            new['display_ref'] = original['display_ref'].split(rule['split_before'])[0]
            if new['display_ref'] == original['display_ref']:
                raise ValueError(rule.get('unchanged_error') or f'{self.prefix} unexpected retained display format')
            for edit in rule.get('edits', ()):
                new = _apply_row_edit(new, edit, proof, self.proof_cfg, original=original)
            return [new]

        if kind == 'endpoint_supersede':
            new = copy.deepcopy(original)
            new.update(copy.deepcopy(rule['fields']))
            if 'source_locator_suffix' in rule:
                new['source_locator'] = original['source_locator'] + rule['source_locator_suffix']
            if 'span_updates' in rule:
                spans = json.loads(original['spans_json'])
                for span in spans:
                    span.update(copy.deepcopy(rule['span_updates']))
                new['spans_json'] = json.dumps(spans, ensure_ascii=False, sort_keys=True)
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
        self,
        rows: list[dict[str, Any]],
        date: str | None,
        *,
        inverse: bool,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        frozen = self.baseline()
        proof = (authenticate_fn or self.authenticate)()
        cfg = self.spec.get('variant_groups', {})
        reverse_key = cfg.get('reverse_key', 'reverse_rows')
        daily_key = cfg.get('daily_key', 'daily')
        context_fields = tuple(cfg['context_fields'])
        forbidden = tuple(cfg.get('forbidden_disclosure_keys', ()))
        originals = frozen[reverse_key] if date is None else frozen[daily_key].get(date, [])
        pairs = [(original, self._expand_variants(original, date, proof)) for original in originals]
        all_known = list(frozen[reverse_key]) + [r for values in frozen[daily_key].values() for r in values]
        all_known += [
            v for original in frozen[reverse_key]
            if self._select_variant_rule(original)['kind'] == 'endpoint_supersede'
            for v in self._expand_variants(original, None, proof)
        ]
        matches: list[list[tuple[int, dict[str, Any]]]] = [[] for _ in pairs]
        output: list[dict[str, Any] | None] = []
        for row in rows:
            candidates = [
                i for i, (old, variants) in enumerate(pairs)
                if any(self._related_context(row, known, context_fields) for known in [old] + variants)
            ]
            if len(candidates) > 1:
                raise ValueError(f'{self.prefix} ambiguous source context')
            if not candidates:
                disclosure = row.get('source_disclosure', '')
                if (
                    any(self._related_context(row, known, context_fields) for known in all_known)
                    or any(marker in disclosure for marker in forbidden)
                ):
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
                    restored = self._transform_variant_groups(
                        rows, date, inverse=True, authenticate_fn=authenticate_fn,
                    )
                    return self._transform_variant_groups(
                        restored, date, inverse=False, authenticate_fn=authenticate_fn,
                    )
                _check(row, old, self.lifecycle_fields, self.prefix)
                output.extend(_rewrite(row, old, v) for v in variants)
        for (old, variants), group in zip(pairs, matches):
            expected_count = len(variants) if inverse else 1
            if len(group) != expected_count:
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

    def _exact_subset_reverse_pair(self, *, root: Path | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        cfg = self.spec['exact_subset']
        rev_cfg = cfg['reverse']
        frozen = self.baseline(root=root)
        before = frozen[rev_cfg.get('fixture_key', 'reverse')]
        variants = cfg.get('proof_variants', {})
        actions = cfg.get('actions', {})
        marker = self.spec.get('marker')
        after: list[dict[str, Any]] = []
        for row in before:
            for rule in rev_cfg['rules']:
                if _matches_fields(row, rule.get('match', {})):
                    after.append(
                        _apply_subset_action(
                            row, rule['action'], actions, variants, marker=marker,
                        )
                    )
                    break
        append_cfg = rev_cfg.get('append')
        if append_cfg is not None:
            template = next(r for r in before if _matches_fields(r, append_cfg['template_match']))
            after.append(
                _apply_subset_action(
                    template, append_cfg['action'], actions, variants, marker=marker,
                )
            )
        return before, after

    def _verify_exact_subset_membership(
        self,
        rows: list[dict[str, Any]],
        *,
        root: Path | None = None,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> dict[str, Any]:
        cfg = self.spec['exact_subset']['reverse']
        mem = cfg['membership']
        restored = self._restore_exact_subset_reverse(
            rows, root=root, authenticate_fn=authenticate_fn,
        )
        earlier = importlib.import_module(mem['module'])
        result = getattr(earlier, mem['function'])(restored)
        additions = int(mem.get('additions', 0))
        removals = int(mem.get('removals', 0))
        return {
            'row_count': result['row_count'] + additions - removals,
            'predecessor_rows': result['row_count'],
            'additions': additions,
            'removals': removals,
        }

    def _project_exact_subset_reverse(
        self,
        rows: list[dict[str, Any]],
        *,
        root: Path | None = None,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        effective_root = self.root if root is None else root
        if authenticate_fn is not None:
            authenticate_fn()
        else:
            self.authenticate(root=effective_root)
        cfg = self.spec['exact_subset']
        rev_cfg = cfg['reverse']
        recognize = cfg.get('recognize_any', ())
        if any(_matches_any_clause(r, recognize) for r in rows):
            restored = self._restore_exact_subset_reverse(
                rows, root=effective_root, authenticate_fn=authenticate_fn,
            )
            return self._project_exact_subset_reverse(
                restored, root=effective_root, authenticate_fn=authenticate_fn,
            )
        key_fields = tuple(rev_cfg['key_fields'])
        before, after = self._exact_subset_reverse_pair(root=effective_root)
        key_of = lambda r: tuple(r.get(f, '') for f in key_fields)
        keys = {key_of(r) for r in before}
        owned = [r for r in rows if key_of(r) in keys]
        drift_error = rev_cfg.get('drift_error') or f'{self.prefix} complete reverse drift'
        if _json(owned) != _json(before):
            raise ValueError(drift_error)
        has_append = 'append' in rev_cfg
        paired_after = after[:-1] if has_append else after
        replacements = {key_of(a): b for a, b in zip(before, paired_after)}
        result = [copy.deepcopy(replacements.get(key_of(r), r)) for r in rows]
        if has_append:
            result.append(copy.deepcopy(after[-1]))
        if 'membership' in rev_cfg:
            self._verify_exact_subset_membership(
                result, root=effective_root, authenticate_fn=authenticate_fn,
            )
        return result

    def _restore_exact_subset_reverse(
        self,
        rows: list[dict[str, Any]],
        *,
        root: Path | None = None,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        effective_root = self.root if root is None else root
        if authenticate_fn is not None:
            authenticate_fn()
        else:
            self.authenticate(root=effective_root)
        cfg = self.spec['exact_subset']
        rev_cfg = cfg['reverse']
        key_fields = tuple(rev_cfg['key_fields'])
        before, after = self._exact_subset_reverse_pair(root=effective_root)
        key_of = lambda r: tuple(r.get(f, '') for f in key_fields)
        keys = {key_of(r) for r in before + after}
        recognize = cfg.get('recognize_any', ())
        owned = [r for r in rows if key_of(r) in keys or _matches_any_clause(r, recognize)]
        drift_error = rev_cfg.get('drift_error') or f'{self.prefix} complete reverse drift'
        if _json(owned) != _json(after):
            raise ValueError(drift_error)
        has_append = 'append' in rev_cfg
        paired_after = after[:-1] if has_append else after
        replacements = {key_of(b): a for a, b in zip(before, paired_after)}
        appended_key = key_of(after[-1]) if has_append else None
        return [
            copy.deepcopy(replacements.get(key_of(r), r))
            for r in rows
            if appended_key is None or key_of(r) != appended_key
        ]

    def _exact_subset_daily_pair(
        self,
        date: str,
        *,
        root: Path | None = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
        cfg = self.spec['exact_subset']
        daily_cfg = cfg['daily']
        group = next(g for g in daily_cfg['groups'] if date in g['dates'])
        frozen = self.baseline(root=root)
        before = frozen[daily_cfg.get('fixture_key', 'daily')][date]
        variants = cfg.get('proof_variants', {})
        actions = cfg.get('actions', {})
        marker = self.spec.get('marker')
        after: list[dict[str, Any]] = []
        for row in before:
            matched = False
            for rule in group.get('rules', ()):
                if _matches_fields(row, rule.get('match', {})):
                    matched = True
                    if not rule.get('drop'):
                        after.append(
                            _apply_subset_action(
                                row, rule['action'], actions, variants, marker=marker, date=date,
                            )
                        )
                    break
            if not matched:
                after.append(copy.deepcopy(row))
        if 'post_reorder_spec' in group:
            reorder_layer = load_layer(group['post_reorder_spec'], root=self.root)
            after = reorder_layer.apply_daily_reorder(after)
        if daily_cfg.get('renumber_reading_order', True):
            for i, row in enumerate(after, 1):
                row['reading_order'] = i
        return before, after, group

    def _daily_exact_subset(
        self,
        rows: list[dict[str, Any]],
        date: str,
        *,
        inverse: bool,
        root: Path | None = None,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        cfg = self.spec['exact_subset']
        daily_cfg = cfg['daily']
        recognize = cfg.get('recognize_any', ())
        all_dates = [d for g in daily_cfg['groups'] for d in g['dates']]
        if date not in all_dates:
            if any(_matches_any_clause(r, recognize) for r in rows):
                raise ValueError(daily_cfg.get('wrong_date_error') or f'{self.prefix} wrong daily date')
            return copy.deepcopy(rows)
        effective_root = self.root if root is None else root
        if authenticate_fn is not None:
            authenticate_fn()
        else:
            self.authenticate(root=effective_root)
        before, after, group = self._exact_subset_daily_pair(date, root=effective_root)
        drift_error = daily_cfg.get('drift_error') or f'{self.prefix} complete daily drift'
        if inverse:
            if _json(rows) != _json(after):
                raise ValueError(drift_error)
            if 'post_reorder_spec' in group:
                reorder_layer = load_layer(group['post_reorder_spec'], root=self.root)
                return reorder_layer.apply_daily_reorder(before)
            return copy.deepcopy(before)
        if any(_matches_any_clause(r, recognize) for r in rows):
            if _json(rows) != _json(after):
                raise ValueError(drift_error)
            return copy.deepcopy(after)
        normalized = rows
        if 'pre_normalize_module' in group:
            mod = importlib.import_module(group['pre_normalize_module'])
            normalized = getattr(mod, group.get('pre_normalize_function', 'restore_daily_order'))(rows, date)
        if _json(normalized) != _json(before):
            raise ValueError(drift_error)
        return copy.deepcopy(after)

    def _corpus_proof_doc(
        self,
        *,
        root: Path,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None,
    ) -> dict[str, Any] | None:
        if authenticate_fn is not None:
            proof = authenticate_fn()
            if proof is not None or self.proof_cfg is None:
                return proof
        else:
            return self.authenticate(root=root)
        if 'path' in self.proof_cfg:
            return json.loads(
                _read_authenticated(
                    self.proof_cfg['path'],
                    self.proof_cfg['sha256'],
                    root=root,
                    prefix=self.prefix,
                ).decode('utf-8')
            )
        return None

    def _exact_corpus_before_day(self, date: str, *, root: Path | None = None) -> list[dict[str, Any]] | None:
        cfg = self.spec['exact_corpus']
        frozen = self.baseline(root=root)
        daily_data = frozen[cfg.get('fixture_daily_key', 'daily')]
        if cfg.get('daily_layout') == 'by_year':
            return daily_data.get(date[:4], {}).get(date)
        return daily_data.get(date)

    def _exact_corpus_expected_reverse(self, proof_doc: dict[str, Any] | None, *, root: Path | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        cfg = self.spec['exact_corpus']
        frozen = self.baseline(root=root)
        before = frozen[cfg.get('fixture_reverse_key', 'reverse')]
        marker = self.spec['marker']
        proof_base = cfg['proof_base']
        default_source = cfg['default_source']
        rules = cfg['rules']
        hold_cfg = cfg['hold_spec']
        variants = cfg['witness_variants']
        annotations = cfg.get('annotations', [])
        after: list[dict[str, Any]] = []
        for row in before:
            identity = row['identity_key']
            if identity in rules:
                rule = rules[identity]
                hold_proof = _build_corpus_proof(
                    proof_base,
                    hold_cfg['kind'],
                    original_ref=row['canonical_mt_ref'],
                    api_literal=rule['api_literal'],
                    corrected_api_ref=rule['api_ref'],
                    reader_ref=rule['reader_ref'],
                    **copy.deepcopy(hold_cfg.get('extra_proof_fields', {})),
                )
                held = _attach_corpus_disclosure(
                    row, hold_proof, marker=marker, default_source=default_source,
                )
                held.update(copy.deepcopy(hold_cfg['set_fields']))
                after.append(held)
                for variant_name in ('api', 'reader'):
                    vcfg = variants[variant_name]
                    if rule.get(vcfg['ref_field']) is not None:
                        after.append(
                            _render_corpus_witness(
                                row, rule, vcfg, proof_base, default_source, proof_doc, marker=marker,
                            )
                        )
            else:
                after.append(
                    _apply_corpus_annotations(row, annotations, proof_base, default_source, marker=marker)
                )
        return before, after

    def _exact_corpus_expected_daily(self, date: str, proof_doc: dict[str, Any] | None, *, root: Path | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        cfg = self.spec['exact_corpus']
        before = self._exact_corpus_before_day(date, root=root)
        assert before is not None
        marker = self.spec['marker']
        proof_base = cfg['proof_base']
        default_source = cfg['default_source']
        rules = cfg['rules']
        reader_cfg = variants = cfg['witness_variants']['reader']
        del variants
        annotations = cfg.get('annotations', [])
        after: list[dict[str, Any]] = []
        for row in before:
            identity = row['identity_key']
            if identity in rules:
                rule = rules[identity]
                if rule.get(reader_cfg['ref_field']) is not None:
                    after.append(
                        _render_corpus_witness(
                            row, rule, reader_cfg, proof_base, default_source, proof_doc, marker=marker,
                        )
                    )
            else:
                after.append(
                    _apply_corpus_annotations(row, annotations, proof_base, default_source, marker=marker)
                )
        for ordinal, row in enumerate(after, 1):
            row['reading_order'] = ordinal
        return before, after

    def _recognize_exact_corpus(self, rows: list[dict[str, Any]], *, root: Path | None = None) -> bool:
        cfg = self.spec['exact_corpus']
        rules = cfg['rules']
        variants = cfg['witness_variants']
        added_ids = {
            'rid_' + hashlib.sha256(f"{vcfg['kind']}|{ident}|{rule[vcfg['ref_field']]}".encode()).hexdigest()[:20]
            for ident, rule in rules.items()
            for vcfg in variants.values()
            if rule.get(vcfg['ref_field']) is not None
        }
        recognize = cfg.get('recognize_any', ())
        targets = cfg.get('original_context_targets', [])
        target_ids = set(rules) | {t['identity_key'] for t in targets}
        candidate_rows = [r for r in rows if r.get('identity_key') in target_ids]
        contexts: set[tuple[str, str, str]] = set()
        if candidate_rows:
            filter_by_id = {t['identity_key']: t.get('predecessor_match', {}) for t in targets}
            for r in self.baseline(root=root)[cfg.get('fixture_reverse_key', 'reverse')]:
                rid = r['identity_key']
                if rid in rules or (rid in filter_by_id and _matches_fields(r, filter_by_id[rid])):
                    contexts.add((rid, r.get('occasion', ''), r.get('service_hour', '')))
        for row in rows:
            ident = row.get('identity_key', '')
            if ident in added_ids or _matches_any_clause(row, recognize):
                return True
            if (ident, row.get('occasion', ''), row.get('service_hour', '')) in contexts:
                return True
        return False

    def _reverse_exact_corpus(
        self,
        rows: list[dict[str, Any]],
        *,
        inverse: bool,
        root: Path | None = None,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        effective_root = self.root if root is None else root
        proof_doc = self._corpus_proof_doc(root=effective_root, authenticate_fn=authenticate_fn)
        before, after = self._exact_corpus_expected_reverse(proof_doc, root=effective_root)
        drift_error = self.spec['exact_corpus'].get('drift_error') or f'{self.prefix} complete reverse drift'
        if inverse:
            if _json(rows) != _json(after):
                raise ValueError(drift_error)
            return copy.deepcopy(before)
        if _json(rows) != _json(before) and _json(rows) != _json(after):
            raise ValueError(drift_error)
        return copy.deepcopy(after)

    def _daily_exact_corpus(
        self,
        rows: list[dict[str, Any]],
        date: str,
        *,
        inverse: bool,
        root: Path | None = None,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        effective_root = self.root if root is None else root
        cfg = self.spec['exact_corpus']
        before = self._exact_corpus_before_day(date, root=effective_root)
        if before is None:
            if self._recognize_exact_corpus(rows, root=effective_root):
                raise ValueError(cfg.get('wrong_date_error') or f'{self.prefix} wrong daily date')
            return rows
        proof_doc = self._corpus_proof_doc(root=effective_root, authenticate_fn=authenticate_fn)
        before, after = self._exact_corpus_expected_daily(date, proof_doc, root=effective_root)
        drift_error = cfg.get('drift_error') or f'{self.prefix} complete daily drift'
        if inverse:
            if _json(rows) != _json(after):
                raise ValueError(drift_error)
            return copy.deepcopy(before)
        if _json(rows) != _json(before) and _json(rows) != _json(after):
            raise ValueError(drift_error)
        return copy.deepcopy(after)

    def _verify_exact_corpus_membership(
        self,
        rows: list[dict[str, Any]],
        *,
        root: Path | None = None,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> dict[str, Any]:
        self._reverse_exact_corpus(rows, inverse=True, root=root, authenticate_fn=authenticate_fn)
        return copy.deepcopy(self.spec['exact_corpus']['membership'])

    def verify_membership(
        self,
        rows: list[dict[str, Any]],
        *,
        root: Path | None = None,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> dict[str, Any]:
        mode = self.spec.get('mode')
        if mode == 'exact_subset':
            return self._verify_exact_subset_membership(
                rows, root=root, authenticate_fn=authenticate_fn,
            )
        if mode == 'exact_corpus':
            return self._verify_exact_corpus_membership(
                rows, root=root, authenticate_fn=authenticate_fn,
            )
        raise ValueError(f'{self.prefix} does not declare membership verification')

    def project_rows(
        self,
        rows: list[dict[str, Any]],
        *,
        date: str | None = None,
        root: Path | None = None,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        mode = self.spec.get('mode')
        if mode == 'variant_groups':
            return self._transform_variant_groups(rows, date, inverse=False, authenticate_fn=authenticate_fn)
        if mode == 'exact_subset':
            if date is None:
                return self._project_exact_subset_reverse(rows, root=root, authenticate_fn=authenticate_fn)
            return self._daily_exact_subset(rows, date, inverse=False, root=root, authenticate_fn=authenticate_fn)
        if mode == 'exact_corpus':
            if date is None:
                return self._reverse_exact_corpus(rows, inverse=False, root=root, authenticate_fn=authenticate_fn)
            return self._daily_exact_corpus(rows, date, inverse=False, root=root, authenticate_fn=authenticate_fn)
        return self.project_reverse(rows, authenticate_fn=authenticate_fn) if date is None else self.project_daily(rows, date, authenticate_fn=authenticate_fn)

    def restore_rows(
        self,
        rows: list[dict[str, Any]],
        *,
        date: str | None = None,
        root: Path | None = None,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        mode = self.spec.get('mode')
        if mode == 'variant_groups':
            return self._transform_variant_groups(rows, date, inverse=True, authenticate_fn=authenticate_fn)
        if mode == 'exact_subset':
            if date is None:
                return self._restore_exact_subset_reverse(rows, root=root, authenticate_fn=authenticate_fn)
            return self._daily_exact_subset(rows, date, inverse=True, root=root, authenticate_fn=authenticate_fn)
        if mode == 'exact_corpus':
            if date is None:
                return self._reverse_exact_corpus(rows, inverse=True, root=root, authenticate_fn=authenticate_fn)
            return self._daily_exact_corpus(rows, date, inverse=True, root=root, authenticate_fn=authenticate_fn)
        return self.restore_reverse(rows, authenticate_fn=authenticate_fn) if date is None else self.restore_daily(rows, date, authenticate_fn=authenticate_fn)

    def apply_daily_reorder(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Apply declared subset reordering and reading_order renumbering to a day's rows."""
        cfg = self.spec['daily_reorder']
        section_field = cfg.get('section_field', 'service_section')
        slot_field = cfg.get('slot_field', 'slot')
        slot_value = cfg.get('slot_value', 'Gospel')
        ref_field = cfg.get('ref_field', 'canonical_mt_ref')
        expected = copy.deepcopy(rows)
        for section, refs in cfg['tables'].items():
            positions = [
                i for i, row in enumerate(rows)
                if row.get(section_field) == section and row.get(slot_field) == slot_value
            ]
            if len(positions) != len(refs):
                raise ValueError(cfg.get('incomplete_error') or f'{self.prefix} predecessor quartet incomplete')
            for i, ref in zip(positions, refs):
                matches = [
                    r for r in rows
                    if r.get(section_field) == section and r.get(ref_field) == ref
                ]
                if len(matches) != 1:
                    raise ValueError(cfg.get('ambiguous_error') or f'{self.prefix} predecessor source selection ambiguous')
                expected[i] = copy.deepcopy(matches[0])
        for i, row in enumerate(expected, 1):
            row['reading_order'] = i
        return expected

    def restore_daily_order(
        self,
        rows: list[dict[str, Any]],
        date: str,
        *,
        root: Path | None = None,
        authenticate_fn: Callable[[], dict[str, Any] | None] | None = None,
    ) -> list[dict[str, Any]]:
        cfg = self.spec['daily_reorder']
        if date not in cfg['dates']:
            return rows
        occasion = cfg['occasion']
        section_field = cfg.get('section_field', 'service_section')
        slot_field = cfg.get('slot_field', 'slot')
        slot_value = cfg.get('slot_value', 'Gospel')
        ref_field = cfg.get('ref_field', 'canonical_mt_ref')
        has_successor = any(
            tuple(
                r.get(ref_field) for r in rows
                if r.get('occasion') == occasion
                and r.get(section_field) == section
                and r.get(slot_field) == slot_value
            ) == tuple(refs)
            for section, refs in cfg['tables'].items()
        )
        if not has_successor:
            return rows
        effective_root = self.root if root is None else root
        if authenticate_fn is not None:
            authenticate_fn()
        else:
            self.authenticate(root=effective_root)
        frozen = self.baseline(root=effective_root)
        before = frozen[cfg.get('daily_key', 'daily')][date]
        expected = self.apply_daily_reorder(before)
        if _json(rows) != _json(expected):
            raise ValueError(cfg.get('drift_error') or f'{self.prefix} full-day source/context/cell drift')
        return copy.deepcopy(before)


def load_spec(relative_path: str, *, root: Path = ROOT) -> dict[str, Any]:
    raw = _read_authenticated(relative_path, root=root, prefix='Repair')
    return json.loads(raw.decode('utf-8'))


def load_layer(relative_path: str, *, root: Path = ROOT) -> RepairLayer:
    return RepairLayer(load_spec(relative_path, root=root), root=root)

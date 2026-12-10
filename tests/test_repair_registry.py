"""Registry completeness and execution-order contract for declarative repair specs."""
from __future__ import annotations

import importlib
import json
from pathlib import Path

import repair_engine
import final_site_review_repairs as final_site
import holy_week_continuation as hw
import pk6_release_repairs as pk6
import revelation_release_repairs as revelation
import site_review_repairs as site
from scripts.apply_review_repairs import project
from scripts.review_release_contract import followup_daily_view, followup_reverse_view

ROOT = Path(__file__).resolve().parents[1]
REPAIRS_DIR = ROOT / 'repairs'
REGISTRY_PATH = REPAIRS_DIR / 'registry.json'


def _load_registry() -> list[dict]:
    registry = json.loads(REGISTRY_PATH.read_text(encoding='utf-8'))
    assert registry.get('schema') == 'lectionary-repair-registry-v1'
    layers = registry.get('layers')
    assert isinstance(layers, list) and len(layers) >= 1
    return layers


def _dedupe_in_order(names: list[str]) -> list[str]:
    seen: list[str] = []
    for name in names:
        if name not in seen:
            seen.append(name)
    return seen


def _before_release(rows, date=None):
    if date is None:
        return revelation.restore_rows(pk6.restore_reverse(site.restore_rows(final_site.restore_rows(rows))))
    return revelation.restore_rows(
        pk6.restore_daily(site.restore_rows(final_site.restore_rows(rows, date=date), date=date), date),
        date=date,
    )


def test_all_declarative_specs_registered_and_valid():
    entries = _load_registry()
    registered_specs = [entry['spec'] for entry in entries]
    disk_specs = sorted(
        f'repairs/{path.name}'
        for path in REPAIRS_DIR.glob('*.json')
        if path.name != 'registry.json'
    )
    assert len(registered_specs) == len(set(registered_specs)), 'Duplicate spec in repairs/registry.json'
    assert sorted(registered_specs) == disk_specs, (
        f'Registry specs {sorted(registered_specs)} do not match repairs/*.json {disk_specs}'
    )

    for entry in entries:
        layer = repair_engine.load_layer(entry['spec'], root=ROOT)
        assert layer.spec.get('name') == entry['spec_name']
        mod = importlib.import_module(entry['module'])
        assert getattr(mod, 'SPEC', None) == entry['spec']
        assert getattr(mod, '_LAYER').spec == layer.spec


def test_runtime_pipeline_applies_and_inverts_declared_layers_in_registry_order(monkeypatch):
    entries = _load_registry()
    expected_reverse_forward = [e['spec_name'] for e in entries if 'reverse' in e['scope']]
    expected_daily_forward = [e['spec_name'] for e in entries if 'daily' in e['scope']]

    rev_before = _before_release(hw.published_reverse())
    friday = '2026-04-10'
    day_before = _before_release(hw.predecessor()['daily'][friday], friday)

    orig_project_rows = repair_engine.RepairLayer.project_rows
    orig_restore_rows = repair_engine.RepairLayer.restore_rows
    orig_project_rev = repair_engine.RepairLayer.project_reverse
    orig_restore_rev = repair_engine.RepairLayer.restore_reverse
    orig_project_day = repair_engine.RepairLayer.project_daily
    orig_restore_day = repair_engine.RepairLayer.restore_daily
    orig_restore_order = repair_engine.RepairLayer.restore_daily_order

    events: list[tuple[str, str, bool]] = []
    # When one RepairLayer method enters another internally (e.g. project_rows ->
    # project_reverse, idempotency replay, or Good Friday normalization inside
    # Holy Week continuation), only outermost calls define the layer boundary
    # sequence; record Good Friday normalization inside Holy Week right before
    # Holy Week completes so the daily ordering matches the registry cleanly.
    active_stack: list[str] = []

    def _trace(kind: str, is_daily: bool, fn, self, *args, **kwargs):
        name = self.spec.get('name')
        top = not active_stack
        active_stack.append(name)
        try:
            res = fn(self, *args, **kwargs)
        finally:
            active_stack.pop()
        if top:
            events.append((kind, name, is_daily))
        return res

    monkeypatch.setattr(
        repair_engine.RepairLayer, 'project_rows',
        lambda self, rows, *, date=None, root=None, authenticate_fn=None: _trace(
            'forward', date is not None, orig_project_rows, self, rows,
            date=date, root=root, authenticate_fn=authenticate_fn,
        ),
    )
    monkeypatch.setattr(
        repair_engine.RepairLayer, 'restore_rows',
        lambda self, rows, *, date=None, root=None, authenticate_fn=None: _trace(
            'inverse', date is not None, orig_restore_rows, self, rows,
            date=date, root=root, authenticate_fn=authenticate_fn,
        ),
    )
    monkeypatch.setattr(
        repair_engine.RepairLayer, 'project_reverse',
        lambda self, rows, *, authenticate_fn=None: _trace(
            'forward', False, orig_project_rev, self, rows, authenticate_fn=authenticate_fn,
        ),
    )
    monkeypatch.setattr(
        repair_engine.RepairLayer, 'restore_reverse',
        lambda self, rows, *, authenticate_fn=None: _trace(
            'inverse', False, orig_restore_rev, self, rows, authenticate_fn=authenticate_fn,
        ),
    )
    monkeypatch.setattr(
        repair_engine.RepairLayer, 'project_daily',
        lambda self, rows, date, *, authenticate_fn=None: _trace(
            'forward', True, orig_project_day, self, rows, date, authenticate_fn=authenticate_fn,
        ),
    )
    monkeypatch.setattr(
        repair_engine.RepairLayer, 'restore_daily',
        lambda self, rows, date, *, authenticate_fn=None: _trace(
            'inverse', True, orig_restore_day, self, rows, date, authenticate_fn=authenticate_fn,
        ),
    )
    monkeypatch.setattr(
        repair_engine.RepairLayer, 'restore_daily_order',
        lambda self, rows, date, *, root=None, authenticate_fn=None: (
            events.append(('forward' if active_stack else 'inverse', self.spec.get('name'), True))
            or orig_restore_order(self, rows, date, root=root, authenticate_fn=authenticate_fn)
        ),
    )

    release_out = project('release', {'rows': rev_before, 'daily_by_year': {'2026': {friday: day_before}}})
    jeremiah_out = project('jeremiah', release_out)

    forward_reverse = _dedupe_in_order(
        [name for kind, name, is_daily in events if kind == 'forward' and not is_daily]
    )
    forward_daily = _dedupe_in_order(
        [name for kind, name, is_daily in events if kind == 'forward' and is_daily]
    )
    assert forward_reverse == expected_reverse_forward
    assert forward_daily == expected_daily_forward

    events.clear()
    followup_reverse_view(jeremiah_out['rows'], version='1.3.13')
    followup_daily_view(jeremiah_out['daily_by_year']['2026'], version='1.3.13')

    inverse_reverse = _dedupe_in_order(
        [name for kind, name, is_daily in events if kind == 'inverse' and not is_daily]
    )
    inverse_daily = _dedupe_in_order(
        [name for kind, name, is_daily in events if kind == 'inverse' and is_daily]
    )
    assert inverse_reverse == list(reversed(expected_reverse_forward))
    assert inverse_daily == list(reversed(expected_daily_forward))

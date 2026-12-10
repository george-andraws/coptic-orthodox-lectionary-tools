"""Old-vs-new equivalence tests for declarative Jeremiah follow-up migration."""
from __future__ import annotations

import copy
import pytest

import jeremiah_followup as jf
import repair_engine


def test_jeremiah_followup_reverse_parity_with_engine():
    layer = repair_engine.load_layer('repairs/jeremiah_followup.json')
    baseline = jf.predecessor()

    via_module = jf.project_reverse(baseline['reverse'])
    via_engine = layer.project_rows(baseline['reverse'])

    assert via_module == via_engine
    assert jf.project_reverse(via_module) == via_engine
    assert layer.project_rows(via_engine) == via_engine
    assert jf.restore_reverse(via_module) == layer.restore_rows(via_engine) == baseline['reverse']
    assert jf.verify_membership(via_module) == layer.verify_membership(via_engine) == {
        'row_count': 12308,
        'predecessor_rows': 12300,
        'additions': 8,
        'removals': 0,
    }


def test_jeremiah_followup_daily_parity_across_all_fixture_dates():
    layer = repair_engine.load_layer('repairs/jeremiah_followup.json')
    baseline = jf.predecessor()

    for year, days in baseline['daily'].items():
        assert len(days) > 0, f'Expected shipped daily dates for {year}'
        for date, orig_rows in days.items():
            via_module = jf.project_daily(orig_rows, date)
            via_engine = layer.project_rows(orig_rows, date=date)
            assert via_module == via_engine
            assert jf.project_daily(via_module, date) == via_engine
            assert jf.restore_daily(via_module, date) == layer.restore_rows(via_engine, date=date) == orig_rows


def test_jeremiah_followup_non_target_date_rejects_recognized_rows():
    layer = repair_engine.load_layer('repairs/jeremiah_followup.json')
    projected_day = jf.project_daily(jf.predecessor()['daily']['2026']['2026-04-09'], '2026-04-09')
    reader_row = next(r for r in projected_day if r.get('source_family') == 'coptic_reader_jeremiah_followup')
    for fn in (
        lambda r: jf.project_daily([copy.deepcopy(r)], '2026-04-08'),
        lambda r: layer.project_rows([copy.deepcopy(r)], date='2026-04-08'),
        lambda r: jf.restore_daily([copy.deepcopy(r)], '2026-04-08'),
        lambda r: layer.restore_rows([copy.deepcopy(r)], date='2026-04-08'),
    ):
        with pytest.raises(ValueError, match='Jeremiah follow-up wrong daily date'):
            fn(reader_row)

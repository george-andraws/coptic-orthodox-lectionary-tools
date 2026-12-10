"""Old-vs-new equivalence tests for declarative Holy Week continuation migration."""
from __future__ import annotations

import copy
import pytest

import good_friday_order_review as gf
import holy_week_continuation as hw
import repair_engine


def test_holy_week_continuation_reverse_parity_with_engine():
    layer = repair_engine.load_layer('repairs/holy_week_continuation.json')
    pub_rev = hw.published_reverse()

    via_module = hw.project_reverse(pub_rev)
    via_engine = layer.project_rows(pub_rev)

    assert via_module == via_engine
    assert hw.project_reverse(via_module) == via_engine
    assert layer.project_rows(via_engine) == via_engine
    assert hw.restore_reverse(via_module) == layer.restore_rows(via_engine) == pub_rev
    assert hw.verify_membership(via_module) == layer.verify_membership(via_engine) == {
        'row_count': len(pub_rev) + 1,
        'predecessor_rows': len(pub_rev),
        'additions': 1,
        'removals': 0,
    }
    assert len(pub_rev) == 12299


@pytest.mark.parametrize('date', hw.DATES)
def test_holy_week_continuation_daily_parity_across_all_dates(date):
    layer = repair_engine.load_layer('repairs/holy_week_continuation.json')
    baseline_rows = hw.predecessor()['daily'][date]

    via_module = hw.project_daily(baseline_rows, date)
    via_engine = layer.project_rows(baseline_rows, date=date)

    assert via_module == via_engine
    assert hw.project_daily(via_module, date) == via_engine
    assert hw.restore_daily(via_module, date) == layer.restore_rows(via_engine, date=date)

    if date in hw.FRIDAY_DATES:
        pre_ordered = gf._LAYER.apply_daily_reorder(baseline_rows)
        assert hw.project_daily(pre_ordered, date) == via_engine
        assert hw.restore_daily(via_module, date) == pre_ordered
    else:
        assert hw.restore_daily(via_module, date) == baseline_rows


def test_holy_week_continuation_non_target_date_rejects_recognized_rows():
    layer = repair_engine.load_layer('repairs/holy_week_continuation.json')
    projected = hw.project_daily(hw.predecessor()['daily']['2026-04-08'], '2026-04-08')
    new_row = next(r for r in projected if r.get('identity_key') == hw.NEW_ID)
    for fn in (
        lambda r: hw.project_daily([copy.deepcopy(r)], '2026-04-09'),
        lambda r: layer.project_rows([copy.deepcopy(r)], date='2026-04-09'),
        lambda r: hw.restore_daily([copy.deepcopy(r)], '2026-04-09'),
        lambda r: layer.restore_rows([copy.deepcopy(r)], date='2026-04-09'),
    ):
        with pytest.raises(ValueError, match='Holy Week continuation wrong daily date'):
            fn(new_row)

"""tools/qa/dsp_costs.py: the measured costs out of sweep folders, rule D, and the CSV."""
import csv
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools', 'qa'))
import dsp_costs as dc  # noqa: E402


def row(model, k, per_copy, knobs=None, load=None, run=1):
    r = {'id': f'{model}x{k}', 'model': model, 'k': k, 'per_copy': per_copy, 'run': run}
    if knobs:
        r['knobs'] = knobs
    if load is not None:
        r['load_per_copy'] = load
    return r


def test_a_cost_is_the_worst_phase_or_the_every_task_load_in_table_units_a_half():
    assert dc.cost_of(row(1, 2, 7.5)) == 750
    assert dc.cost_of(row(1, 2, 7.5, load=8.0)) == 800
    assert dc.cost_of(row(1, 2, 7.5, load=7.0)) == 750
    assert dc.cost_of(row(1, 1, 12.0), halves=2) == 600


def test_measured_takes_each_folder_s_most_copies_then_the_heaviest_folder(monkeypatch):
    folders = {'a': [row(5, 1, 9.0), row(5, 4, 8.0), row(6, 3, 2.0), row(5, 4, 10.0, knobs='max'), row(5, 4, 7.0, knobs='min')],
               'b': [row(5, 4, 8.5), row(6, 3, 1.5), row(5, 4, 9.0, knobs='max')]}
    monkeypatch.setattr(dc.sw, 'read_jsonl', lambda path: folders[os.path.basename(os.path.dirname(path))])
    monkeypatch.setattr(dc.sw, 'costs', lambda points: points)
    monkeypatch.setattr(dc.sw, 'made_as_now', lambda p, models: True)
    ours, ends = dc.measured(['x/a', 'x/b'], {6: {'halves': 2}})
    assert ours == {5: 850, 6: 100}, '5: 8.0 of a (k 4, not k 1\'s 9.0), 8.5 of b; 6: a dual cab, a half'
    assert ends == {5: {'max': 1000, 'min': 700}}


def test_measured_leaves_out_a_plain_point_written_with_values_the_table_no_longer_gives(monkeypatch):
    pts = [row(5, 4, 8.0), dict(row(5, 4, 9.0), old=True), dict(row(5, 4, 11.0, knobs='max'), old=True)]
    monkeypatch.setattr(dc.sw, 'read_jsonl', lambda path: pts)
    monkeypatch.setattr(dc.sw, 'costs', lambda points: points)
    monkeypatch.setattr(dc.sw, 'made_as_now', lambda p, models: not p.get('old'))
    assert dc.measured(['f'], {}) == ({5: 800}, {5: {'max': 1100}})


STOCK = {1: 1000, 2: 1000, 3: 1000, 4: 1000, 5: 1000}


def test_rule_d_takes_the_heavier_measure_where_the_other_is_trusted_else_stock_and_ours():
    his = {1: 800, 2: 650, 3: 1200}
    ours = {1: 750, 2: 900, 4: 1100}
    t = dc.rule_d(STOCK, his, ours, {})
    assert {m: (r['d'], r['how'], r['trusted']) for m, r in t.items()} == {
        1: (800, 'his and ours', True),               # 800 >= 0.7 x 1000: the heavier of 800 and 750
        2: (1000, 'stock and ours', False),           # 650 < 700: not trusted, so the heavier of stock and ours
        3: (1200, 'his', True),
        4: (1100, 'stock and ours', False),
        5: (1000, 'stock', False)}
    assert all(r['cost'] == r['d'] for r in t.values())


def test_rule_d_raises_a_model_to_its_heavier_knob_end():
    t = dc.rule_d(STOCK, {1: 800}, {1: 750}, {1: {'min': 760.4, 'max': 905.6}, 2: {'min': 300.0}})
    assert (t[1]['d'], t[1]['cost'], t[1]['how']) == (800, 906, 'knob ends')
    assert (t[2]['cost'], t[2]['how']) == (1000, 'stock'), 'an end below the cost leaves it'


def test_the_csv_hides_stock_costs_unless_asked(tmp_path):
    t = dc.rule_d(STOCK, {1: 800}, {1: 750.4, 2: 1200.6}, {1: {'min': 700.2, 'max': 760.0}})
    names = {m: f'HD2_M{m}' for m in STOCK}
    dc.write(tmp_path / 'a.csv', t, names)
    dc.write(tmp_path / 'b.csv', t, names, with_stock=True)
    a = list(csv.DictReader(open(tmp_path / 'a.csv')))
    b = list(csv.DictReader(open(tmp_path / 'b.csv')))
    assert list(a[0]) == list(dc.COLUMNS) and 'stock' not in a[0]
    assert a[0] == {'model_id': '1', 'name': 'HD2_M1', 'his': '800', 'ours': '750', 'knobs_min': '700', 'knobs_max': '760',
                    'cost': '800'}
    assert a[1]['cost'] == '1201' and a[4] == {'model_id': '5', 'name': 'HD2_M5', 'his': '', 'ours': '', 'knobs_min': '',
                                               'knobs_max': '', 'cost': ''}
    assert list(b[0])[:3] == ['model_id', 'name', 'stock'] and b[4]['stock'] == b[4]['cost'] == '1000'


def test_his_table_reads_preset_id_and_measured(tmp_path):
    (tmp_path / 'h.csv').write_text('preset_id,name,declared,measured\n0,HD2_A,100,120\n1,HD2_B,100,\n')
    assert dc.read_his(tmp_path / 'h.csv') == {0: 120}


def test_main_needs_the_stock_firmware_and_sweep_folders(tmp_path, monkeypatch):
    monkeypatch.delenv('HX_STOMP_HXF', raising=False)
    with pytest.raises(SystemExit, match='HX_STOMP_HXF'):
        dc.main([str(tmp_path / 'o.csv'), str(tmp_path)])
    monkeypatch.setenv('HX_STOMP_HXF', __file__)
    with pytest.raises(SystemExit, match='no points.jsonl'):
        dc.main([str(tmp_path / 'o.csv'), str(tmp_path)])

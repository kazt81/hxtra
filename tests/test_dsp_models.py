"""tools/qa/dsp_models.py: every model's block from the stock firmware's tables, checked against the factory presets' blocks."""
import collections
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools', 'qa'))
import dsp_models as dm  # noqa: E402

HXF = os.environ.get('HX_STOMP_HXF')
firmware = pytest.mark.skipif(not HXF, reason='HX_STOMP_HXF is not set')


def test_values_take_each_knob_at_its_default_or_end():
    rs = [('Drive', 'float', 0.0, 1.0, 0.5), ('Bright', 'bool', 0, 1, 1), ('Mode', 'int', 0, 3, 2)]
    assert dm.values_from(rs) == [0.5, True, 2]
    assert dm.values_from(rs, 'min') == [0.0, False, 0]
    assert dm.values_from(rs, 'max') == [1.0, True, 3]
    assert [type(v) for v in dm.values_from(rs)] == [float, bool, int]


def test_without_a_firmware_it_says_what_to_set(monkeypatch):
    monkeypatch.delenv('HX_STOMP_HXF', raising=False)
    with pytest.raises(SystemExit, match='HX_STOMP_HXF'):
        dm.main([])


@pytest.fixture(scope='module')
def written(tmp_path_factory):
    """(FW, {file name: rows as read back from OUT})."""
    out = tmp_path_factory.mktemp('dsp-models')
    F, files = dm.write(str(out), HXF)
    return F, {name: json.load(open(out / name)) for name in files}


@pytest.mark.firmware
@firmware
def test_the_tables_make_the_factory_blocks_again(written):
    agree = collections.Counter(dm.check_factory(written[0]))
    assert agree[True] > 700 and agree[False] <= 2, agree


@pytest.mark.firmware
@firmware
def test_every_model_has_a_route_and_a_placed_one_a_block_of_its_own_layout(written):
    F, files = written
    rows = files['records.json']
    assert [r['pid'] for r in rows] == sorted(F.t1)
    assert {r['route'] for r in rows} <= {
        'browser-single', 'browser-dual-only', 'hidden-helix-port', 'not-a-slot-block', 'no-browser-item'}
    for r in rows:
        if r['route'] == 'browser-single':
            v = r['record']['20']['11'] if r['record']['19'] == 6 else r['record']['20']['7']
            assert v['2'] == len(v['4']) == len(r['ranges']), r['pid']
            assert set(r['counts_against']) == {'amps', 'legacy_cab_units', 'cab_ir_units', 'looper'}


@pytest.mark.firmware
@firmware
def test_the_hidden_models_are_the_browser_less_ones_but_the_loopers(written):
    rows = written[1]['hidden.json']
    assert [r['pid'] for r in rows] == [325, 326, 327, 568, 569, 577, 578, 579, 586, 587, 606]
    kinds = {r['pid']: r['kind'] for r in rows}
    assert kinds[568] == kinds[569] == 8, 'delays with trails'


@pytest.mark.firmware
@firmware
def test_models_say_how_set_model_builds_each_model(written):
    F, files = written
    rows = files['models.json']
    assert [r['pid'] for r in rows] == sorted(F.t1)
    for r in rows:
        assert r['cost'] == F.t1[r['pid']]['cost'] and r['name'] == F.t1[r['pid']]['name']
        for key in ('nokind', 'withkind'):
            if r.get(key):
                assert set(r[key]) >= {'kind', 'ok', 'two_model', 'why'}, (r['pid'], key)
                assert r[key]['ok'] == (r[key]['why'] == []), (r['pid'], key)

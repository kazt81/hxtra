"""dsp_hold's step keeps when a write began, failed, and when the unit answered after it; the base it writes on."""
import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools', 'qa'))
import dsp_hold as st  # noqa: E402


class Soak:
    def __init__(self, *_a, **_k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def mark(self, _text):
        pass

    def alive(self):
        return True

    def wait(self, seconds):
        import time
        time.sleep(seconds)
        return True


@pytest.fixture
def bench(tmp_path, monkeypatch):
    state = {'answers': True, 'asked': 0}

    class Ctl:
        def __enter__(self):
            state['asked'] += 1
            if not state['answers']:
                raise OSError('no answer')
            return self

        def __exit__(self, *_a):
            return False

        def current(self):
            return {'preset': st.SLOT}

        def get_preset_blob(self):
            return b''

        def set_preset_blob(self, _blob):
            if state.get('freeze'):
                state['answers'] = False
                raise OSError('timed out')

        def get_preset(self):
            return 0, None

    monkeypatch.setattr(st.hx_ctl, 'HxCtl', Ctl)
    monkeypatch.setattr(st.hx_ctl, 'blocks', lambda _sec: [{20: {24: {25: 262}}}])
    monkeypatch.setattr(st.hx_ctl, 'encode_preset', lambda *_a, **_k: b'')
    monkeypatch.setattr(st, 'preset_of', lambda _models: (0, None))
    monkeypatch.setattr(st.soak_run, 'Soak', Soak)
    monkeypatch.setattr(st.soak_analyze, 'report', lambda _folder: {})
    monkeypatch.setattr(st, 'answers', lambda tries=20: {} if state['answers'] else None)
    monkeypatch.setattr(st, 'PROBE_S', 0.05)
    sleep = st.time.sleep
    monkeypatch.setattr(st.time, 'sleep', lambda s: sleep(min(s, 0.05)))
    (tmp_path / 'x').mkdir()
    return tmp_path, state


def test_a_write_the_unit_takes_keeps_its_times_and_is_not_probed(bench):
    out, _state = bench
    r = st.step(str(out), 'x', (238,), 0.2, None)
    assert r['blocks_read_back'] == [262] and r['answers_after'] and r['probes'] == []
    assert set(r['times']) == {'write_start', 'write_returned', 'read_back', 'asked_after', 'answered_after'}
    assert json.loads((out / 'x' / 'summary.json').read_text())['times'] == r['times']


def test_a_write_the_unit_stops_in_is_followed_by_timed_questions(bench):
    out, state = bench
    state['freeze'] = True
    r = st.step(str(out), 'x', (238,), 0.3, None)
    assert r['blocks_read_back'].startswith('write failed: OSError') and not r['answers_after']
    assert {'write_start', 'failed', 'gave_up_after'} <= set(r['times']) and 'write_returned' not in r['times']
    assert len(r['probes']) >= 3 and not any(ok for _a, _b, ok in r['probes'])


def test_the_base_is_the_unit_s_preset_read_once_with_its_input_on_usb_5_6(monkeypatch):
    asked = []
    grid = [{19: 6, 20: {5: 0, 9: 0}}, {19: 6, 20: {24: {25: 238}}}]

    class Ctl:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def select(self, slot):
            asked.append(('select', slot))

        def get_preset(self):
            asked.append('get')
            return 'magic', {0: {22: copy.deepcopy(grid)}}

    monkeypatch.setattr(st.hx_ctl, 'HxCtl', Ctl)
    monkeypatch.setattr(st.time, 'sleep', lambda _s: None)
    monkeypatch.setattr(st, '_BASE', [])
    magic, sec = st.use_unit_base()
    assert asked == [('select', st.SLOT), 'get'], 'selected first: the stored preset, not an edit left in the buffer'
    assert magic == 'magic' and sec[0][22][0][20][5] == st.USB_56
    a, b = st.base(), st.base()
    assert a == (magic, sec) and a[1] is not b[1] and a[1] is not sec, 'each write gets a copy'
    assert asked == [('select', st.SLOT), 'get']


@pytest.mark.firmware
@pytest.mark.skipif(not os.environ.get('HX_STOMP_HXF'), reason='HX_STOMP_HXF is not set')
def test_without_a_unit_the_base_is_a_factory_grid_emptied_with_its_input_on_usb_5_6(monkeypatch):
    monkeypatch.setattr(st, '_BASE', [])
    magic, sec = st.base()
    grid = sec[0][22]
    assert magic == st.MAGIC and grid[0][20][5] == st.USB_56
    assert all(grid[i] == {19: st.hx_ctl.EMPTY_TYPE, 20: None} for i in st.hx_ctl.PATH_A_SLOTS + st.hx_ctl.PATH_B_SLOTS)
    st.hx_ctl.encode_preset(*st.preset_of((238, 129)))

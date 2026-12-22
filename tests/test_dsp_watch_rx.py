"""tools/qa/dsp_watch_rx.py: DSP Watch's reports read back from MIDI: the fields by name, the count and sum checks, the bad
reports counted, the running counts' differences modulo their widths, other MIDI left alone, and the very CCs the assembled
reporter sends in unicorn."""
import os
import sys
from types import SimpleNamespace

import pytest

from features import dsp_watch as dw

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools', 'qa'))
import dsp_watch_rx as rx  # noqa: E402


def cc(control, value, channel=15):
    return SimpleNamespace(type='control_change', channel=channel, control=control, value=value)


def items(*reports, t0=1_000_000_000, step=10_000_000):
    """(time_ns, message) of each CC of these reports, a list of (control, value) each, one after the other."""
    out = []
    for r in reports:
        for c, v in r:
            out.append((t0 + len(out) * step, c if isinstance(c, SimpleNamespace) else cc(c, v)))
    return out


def fields(**values):
    out = {name: 0 for name, _, _ in dw.FIELDS}
    out.update({"version": dw.VERSION, **values})
    return out


def test_a_report_comes_back_field_by_field():
    f = fields(dtick=100_003, seq=12_000, frames=999, lost=3, rel=2_000_001, gmax=9_000, sdmax=16_000, link_maxmsg=12,
               idle=190_000_000, clean=500_000, gaps=100_100, cmin=350, cmax=420, dcyc=204_000_000, skipped=2)
    reports, bad = rx.decode(items(rx.encode(f, number=5)))
    assert bad == 0
    r, = reports
    assert {k: r[k] for k in f} == f
    assert r['number'] == 5 and r['time_ns'] == 1_000_000_000 and r['end_ns'] == 1_000_000_000 + 108 * 10_000_000
    assert r['delta'] is None, 'the first report has nothing to take a difference from'


def test_a_version_1_report_keeps_sdsum_where_version_2_sends_sidle():
    reports, bad = rx.decode(items(rx.encode(fields(version=1, sidle=777), number=1),
                                   rx.encode(fields(sidle=74_812), number=2)))
    assert bad == 0
    old, new = reports
    assert old['sdsum'] == 777 and 'sidle' not in old
    assert new['sidle'] == 74_812 and 'sdsum' not in new
    reports, bad = rx.decode(items(rx.encode(fields(version=3), number=1)))
    assert (reports, bad) == ([], 1)


def test_a_report_is_109_ccs():
    assert len(rx.encode(fields())) == dw.REPORT_CCS == 109 and rx.DATA_CCS == 107


def test_running_counts_give_differences_modulo_their_width():
    first = fields(lost=(1 << 21) - 3, seq=(1 << 14) - 1, link_rx=50, skipped=(1 << 14) - 1, g100=7, link_maxmsg=30)
    second = fields(lost=4, seq=10, link_rx=150, skipped=1, g100=7, link_maxmsg=20)
    reports, bad = rx.decode(items(rx.encode(first, 127), rx.encode(second, 1)))
    assert bad == 0
    d = reports[1]['delta']
    assert (d['lost'], d['seq'], d['link_rx'], d['skipped'], d['g100'], d['number']) == (7, 11, 100, 2, 0, 2)
    assert set(d) == {n for n, _, kind in dw.FIELDS if kind == dw.TOTAL} | {'number'}, 'running counts only'
    assert 'link_maxmsg' not in d and 'gmax' not in d


def test_saturated_fields_are_held_at_their_top_and_the_rest_keep_their_low_bits():
    f = fields(gmax=1 << 30, frames=1 << 20, dcyc=1 << 40, lost=(1 << 21) + 9, dtick=(1 << 21) + 5)
    r, = rx.decode(items(rx.encode(f)))[0]
    assert (r['gmax'], r['frames'], r['dcyc']) == ((1 << 21) - 1, (1 << 14) - 1, (1 << 28) - 1)
    assert (r['lost'], r['dtick']) == (9, 5)


@pytest.mark.parametrize('break_it', ['short', 'long', 'sum', 'version'])
def test_a_wrong_count_sum_or_version_is_dropped_and_counted(break_it):
    good = rx.encode(fields(lost=5), 1)
    bad = list(good)
    if break_it == 'short':
        del bad[40]
    elif break_it == 'long':
        bad.insert(40, (dw.CC_DATA, 0))
    elif break_it == 'sum':
        bad[-1] = (dw.CC_END, (bad[-1][1] + 1) & 0x7f)
    else:
        bad[1] = (dw.CC_DATA, 2)
        bad[-1] = (dw.CC_END, (bad[-1][1] + 1) & 0x7f)
    reports, n = rx.decode(items(bad, good))
    assert n == 1 and [r['number'] for r in reports] == [1]
    assert reports[0]['delta'] is None, 'a dropped report is not the last good one'


def test_lost_starts_and_ends_are_counted_once_each():
    a, b, c = (rx.encode(fields(lost=i), i) for i in (1, 2, 3))
    stream = a[:-1] + b + c[1:] + c     # a's end lost; c's start lost, then c whole
    reports, bad = rx.decode(items(stream))
    assert [r['number'] for r in reports] == [2, 3] and bad == 2
    assert rx.decode(items([(dw.CC_END, 0)]))[1] == 1, 'an end alone'


def test_other_midi_is_left_alone():
    report = rx.encode(fields(lost=5), 4)
    noise = [(cc(102, 1, channel=0), None), (cc(103, 9, channel=14), None), (cc(7, 100), None),
             (SimpleNamespace(type='note_on', channel=15, note=60, velocity=1), None), (SimpleNamespace(type='clock'), None)]
    stream = report[:30] + noise + report[30:]
    reports, bad = rx.decode(items(stream))
    assert bad == 0 and reports[0]['lost'] == 5


def test_a_report_s_ccs_are_102_to_104_on_channel_16():
    assert [c for c in range(128) if rx.is_report_cc(cc(c, 0))] == [102, 103, 104]
    assert not rx.is_report_cc(cc(103, 0, channel=14)) and not rx.is_report_cc(SimpleNamespace(type='clock'))
    assert not rx.is_report_cc(SimpleNamespace(type='note_on', channel=15, note=103, velocity=1))


def test_the_cc_stream_the_assembled_reporter_sends(m4emu):
    """The reporter in unicorn (tests/dsp_watch_emu.py): its CCs, as they came, decode to what it was given, twice over."""
    from dsp_watch_emu import Watch, messages
    w = Watch(m4emu)
    w.window({225: 17, 226: 6000, 227: 6001, 228: 5990, 231: 140_000, 232: 160_000, 238: 900, 239: 12_000}, window=300)
    w.link(link_rx=1000, link_tx=1001, link_maxmsg=3)
    w.kernel_tick(100_123)
    w.cyccnt = 205_000_000
    w.idle(cycles=180_000_000, clean=490_000, gaps=100_001, min=340, max=415)
    first = w.report()
    w.window({225: 18, 226: 9000, 227: 9001, 228: 8990, 231: 150_000}, window=311)
    w.link(link_rx=2000, link_tx=2001)
    w.kernel_tick(200_250)
    w.cyccnt = 409_000_000
    w.idle(cycles=360_000_000, clean=980_000, gaps=200_003, taken=1, min=335, max=416)
    second = w.report()
    reports, bad = rx.decode(messages(first + second))
    assert bad == 0 and [r['number'] for r in reports] == [0, 1]
    r0, r1 = reports
    assert (r0['lost'], r0['rel'], r0['gmax'], r0['lmax'], r0['sdmax'], r0['sidle'], r0['seq'], r0['frames']) == \
        (17, 6000, 140_000 // 16, 10_000, 900, 12_000, 300, 2)
    assert (r0['link_rx'], r0['link_tx'], r0['link_maxmsg'], r0['dtick'], r0['dcyc']) == (1000, 1001, 3, 100_123, 205_000_000)
    assert (r0['idle'], r0['clean'], r0['gaps'], r0['cmin'], r0['cmax']) == (180_000_000, 490_000, 100_001, 340, 415)
    assert (r1['dtick'], r1['dcyc'], r1['idle'], r1['clean'], r1['gaps'], r1['cmin'], r1['cmax']) == \
        (100_127, 204_000_000, 180_000_000, 490_000, 100_002, 335, 416)
    d = r1['delta']
    assert (d['lost'], d['rel'], d['takes'], d['runs'], d['seq'], d['link_rx'], d['link_tx'], d['number']) == \
        (1, 3000, 3000, 3000, 11, 1000, 1000, 1)

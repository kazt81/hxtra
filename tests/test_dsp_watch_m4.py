"""tools/features/dsp_watch.py and src/m4/dsp_watch.s: in unicorn, the frame reader (whole marked frames whose messages stop
before the tail only, each window read once from its second frame, the totals as received, the window maxima since the last
report), the reporter (every 100th tick a snapshot, then at most 3 CCs a tick on channel 16, only with the sender's lock free:
CC 102, the fields in the report's order and widths as CCs 103, CC 104 with their sum; saturation and low bits; skipped
snapshots; the idle task's fields, or zeros without it) and the idle task (min(Δ, C) over a scripted CYCCNT, registers on the
clean path, one store a gap and a read after it, no stack, no call, no FP); and the firmware it builds (both chains, the idle
task's entry, the GR meter's frame handler beside it, the MIDI block on the same post)."""
import os
import struct
import sys

import pytest

import dsp_watch_emu as dwe
import patch_amp as pa
import patch_menu as pm
from dsp_watch_emu import CODE, DEMCR, DWT, FRAME, LINK_ARG, RX_WORDS, TRCENA, TRYLOCK, UNLOCK, Watch, messages
from features import dsp_watch as dw
from firmware import branch_target, built, built_e0, reader, stock_e0

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools', 'qa'))
import dsp_watch_rx as rx  # noqa: E402

C = dw.IDLE_C_DEFAULT


def words(**fields):
    """Frame words 224..238 by field name (lost .. sidle)."""
    names = [f[0] for f in dw.FIELDS[dw.index('lost'):dw.index('sidle') + 1]]
    return {224 + names.index(k): v for k, v in fields.items()}


def decoded(w):
    """The next report of w, read back by tools/qa/dsp_watch_rx.py."""
    reports, bad = rx.decode(messages(w.report()))
    assert bad == 0 and len(reports) == 1
    return reports[0]


# ---- the report's layout

def test_the_report_is_the_spec_table():
    assert [(n, k) for n, k, _ in dw.FIELDS] == [
        ('version', 1), ('dtick', 3), ('seq', 2), ('frames', 2), ('lost', 3), ('rel', 3), ('takes', 3), ('runs', 3),
        ('behind_in', 3), ('behind_out', 3), ('gmax', 3), ('lmax', 3), ('gloss', 3), ('g80', 3), ('g90', 3), ('g95', 3),
        ('g100', 3), ('sdmax', 2), ('sidle', 3), ('link_rx', 3), ('link_rx_data', 3), ('link_rx_words', 3), ('link_tx', 3),
        ('link_tx_data', 3), ('link_tx_words', 3), ('link_msgs', 3), ('link_closed', 3), ('link_behind', 3), ('link_gaps', 3),
        ('link_nobuf', 3), ('link_maxmsg', 2), ('idle', 4), ('clean', 3), ('gaps', 3), ('cmin', 2), ('cmax', 2), ('dcyc', 4),
        ('skipped', 2)]
    assert dw.LINK_OFFSETS == (0x64, 0x84, 0x8c, 0x68, 0x88, 0x90, 0x7c, 0x70, 0x74, 0x78, 0x6c, 0x80)
    saturated = {n for n, _, kind in dw.FIELDS if kind == dw.SATURATED}
    assert saturated == {'frames', 'gmax', 'lmax', 'gloss', 'sdmax', 'sidle', 'idle', 'clean', 'gaps', 'cmin', 'cmax', 'dcyc'}
    assert dw.REPORT_CCS == 2 + 107


def test_the_feature_switch_and_inputs():
    assert dw.FLAG == 'HX_DSP_WATCH' and dw.WEB is False and dw.XL_PORTED is False
    assert [(i.var, i.default) for i in dw.INPUTS] == [('HX_DSP_WATCH_IDLE', '1'), ('HX_DSP_WATCH_IDLE_C', str(C))]
    assert dw.idle_c('1') == 1 and dw.idle_c(str(dw.IDLE_C_MAX)) == dw.IDLE_C_MAX
    for raw in ('0', '-5', 'x', '1.5', str(dw.IDLE_C_MAX + 1)):
        with pytest.raises(SystemExit, match='HX_DSP_WATCH_IDLE_C'):
            dw.idle_c(raw)


# ---- the frame reader

def test_a_marked_frame_is_taken(m4emu):
    w = Watch(m4emu)
    w.window({224 + i: 1000 + i for i in range(15)}, window=7)
    assert w.word('dw_rx', 0) == 0x0d5a0007, 'word 239, swapped back'
    assert w.word('dw_rx', 1) == 2, 'two marked frames'
    assert [w.word('dw_rx', 2 + i) for i in range(15)] == [1000 + i for i in range(15)]


@pytest.mark.parametrize('mark', [0, 0x0d5b, 0x5a0d])
def test_a_frame_without_the_mark_is_left_alone(m4emu, mark):
    w = Watch(m4emu)
    before = w.m.read(w.at('dw_rx'), 4 * len(RX_WORDS))
    for _ in range(2):
        w.frame({**{224 + i: 1000 + i for i in range(15)}, 200: 0x600df00d}, window=3, mark=mark)
    assert w.m.read(w.at('dw_rx'), 4 * len(RX_WORDS)) == before


@pytest.mark.parametrize('payload, read', [(0, True), (221, True), (222, True), (223, False), (226, False), (231, False),
                                           (237, False), (238, False), (253, False)])
def test_a_frame_whose_messages_reach_the_tail_is_not_read(m4emu, payload, read):
    """The SHARC's send callback writes a batch of messages from word 2 and leaves the rest of the buffer: a batch of 223 words
    or more overwrites words 224.. with messages while word 239 keeps the window's mark (238 and more overwrite it too)."""
    w = Watch(m4emu)
    w.window(words(lost=5, rel=3000, gmax=16 * 1000), window=10)
    before = w.m.read(w.at('dw_rx'), 4 * len(RX_WORDS))
    tail = words(lost=6, rel=3255, gmax=16 * 1000)
    w.frame(tail, window=11, payload=payload)
    w.frame(tail, window=11, payload=payload)
    if read:
        assert (w.rx('lost'), w.rx('rel'), w.rx('frames'), w.rx('seq')) == (6, 3255, 4, 0x0d5a000b)
    else:
        assert w.m.read(w.at('dw_rx'), 4 * len(RX_WORDS)) == before, 'nothing in dw_rx changes'
        w.window(tail, window=11)
        assert (w.rx('lost'), w.rx('rel'), w.rx('frames')) == (6, 3255, 4), 'the next frames of the window are read'


def test_a_long_batch_whose_last_word_looks_like_a_mark_changes_nothing(m4emu):
    w = Watch(m4emu)
    w.window(words(lost=1, rel=1000), window=10)
    f = dwe.frame(words(lost=1, rel=1000), 110, payload=253)
    f[239] = dwe.rot16(0x0d5a0000 | 110)            # a message word that happens to read as window 110's mark
    before = w.m.read(w.at('dw_rx'), 4 * len(RX_WORDS))
    for _ in range(2):
        w.m.write(FRAME, struct.pack('<256I', *f))
        w.m.call(CODE + w.sym['dsp_watch_frame'], LINK_ARG, FRAME)
    assert w.m.read(w.at('dw_rx'), 4 * len(RX_WORDS)) == before
    for window in range(11, 60):
        w.window(words(lost=2, rel=1000 + 256 * (window - 10)), window=window)
    assert (w.rx('lost'), w.rx('rel'), w.rx('seq') & 0xffff) == (2, 1000 + 256 * 49, 59), 'the real windows after it are read'


@pytest.mark.parametrize('magic', [0, 0xdeadbeef, 0xfacef00e])
def test_a_frame_without_the_magic_is_not_read(m4emu, magic):
    """The stock callback drops a frame whose word 0 is not 0xFACEF00D (a frame out of step); the SHARC always writes it."""
    w = Watch(m4emu)
    before = w.m.read(w.at('dw_rx'), 4 * len(RX_WORDS))
    for _ in range(2):
        w.frame(words(lost=5), window=3, magic=magic)
    assert w.m.read(w.at('dw_rx'), 4 * len(RX_WORDS)) == before


def test_a_window_s_first_frame_is_noted_and_the_next_gives_every_word(m4emu):
    w = Watch(m4emu)
    w.frame(words(lost=5, gmax=100, sidle=7), window=40)    # maybe torn: the SHARC wrote the window while it went out
    assert (w.rx('lost'), w.rx('gmax'), w.rx('sidle'), w.rx('seq'), w.rx('frames')) == (0, 0, 0, 0, 1), 'noted only'
    w.frame(words(lost=6, gmax=90, sidle=8), window=40)
    assert (w.rx('lost'), w.rx('gmax'), w.rx('sidle'), w.rx('seq')) == (6, 90, 8, 0x0d5a0028), 'whole'
    w.frame(words(lost=7, gmax=900, sidle=9), window=40)
    assert (w.rx('lost'), w.rx('gmax'), w.rx('frames')) == (6, 90, 3), 'not read again; every marked frame counts'
    w.frame(words(lost=5, gmax=120), window=41)              # torn: last window's totals and maxima
    assert (w.rx('lost'), w.rx('gmax'), w.rx('seq') & 0xffff) == (6, 90, 40), 'noted only'
    w.frame(words(lost=9, gmax=80), window=41)
    w.frame(words(lost=10), window=41)
    assert (w.rx('lost'), w.rx('gmax'), w.rx('seq') & 0xffff) == (9, 90, 41), 'the larger of the two windows\' maxima'
    w.window(words(lost=11), window=5000)
    assert w.rx('lost') == 11


def test_a_window_s_maxima_count_once_across_a_snapshot(m4emu):
    """A snapshot between a window's first and second frames, and a torn first frame that carries the last window's maxima
    after a snapshot: each window's maxima go into one report, with the totals of the window seq names."""
    w = Watch(m4emu)
    w.window(words(lost=1, gmax=16 * 10, sdmax=3), window=1)
    r = decoded(w)
    assert (r['gmax'], r['sdmax'], r['lost'], r['seq']) == (10, 3, 1, 1)
    w.frame(words(lost=2, gmax=16 * 999, sdmax=40), window=2)
    a = decoded(w)
    w.frame(words(lost=2, gmax=16 * 999, sdmax=40), window=2)
    b = decoded(w)
    assert (a['gmax'], a['sdmax'], a['lost'], a['seq'], a['frames']) == (0, 0, 1, 1, 1), 'window 2 noted, not read'
    assert (b['gmax'], b['sdmax'], b['lost'], b['seq'], b['frames']) == (999, 40, 2, 2, 1), 'read once, after the snapshot'
    w.frame(words(lost=2, gmax=16 * 999, sdmax=40), window=3)   # torn: window 2's words, already reported
    w.frame(words(lost=3, gmax=16 * 7, sdmax=5), window=3)
    c = decoded(w)
    assert (c['gmax'], c['sdmax'], c['lost'], c['seq']) == (7, 5, 3, 3)


@pytest.mark.parametrize('first', [0, 1, 0x7f00, 0x8000, 0xff00, 0xffff])
def test_the_first_window_is_read_whatever_its_number(m4emu, first):
    w = Watch(m4emu)
    w.window(words(lost=3, gmax=4), window=first)
    assert (w.word('dw_rx', 0), w.word('dw_rx', 2), w.word('dw_rx', 2 + 6)) == (0x0d5a0000 | first, 3, 4)


def test_a_send_buffer_the_sharc_left_behind_is_not_read(m4emu):
    """Frames from both send buffers, one of them a window behind (the SHARC's guard for a long batch left it): the totals never
    step back; a jump back further than STALE windows (the SHARC started again) is a new count."""
    w = Watch(m4emu)
    for window, lost, seen, seq in ((60, 10, 0, 0), (59, 9, 0, 0), (60, 10, 10, 60), (59, 9, 10, 60), (61, 11, 10, 60),
                                    (60, 10, 10, 60), (61, 11, 11, 61), (60, 10, 11, 61)):
        w.frame(words(lost=lost, gmax=lost * 100), window=window)
        assert (w.rx('lost'), w.rx('seq') & 0xffff) == (seen, seq)
    assert w.rx('gmax') == 1100 and w.rx('frames') == 8, 'every marked frame counts'
    w.window(words(lost=1, gmax=5000), window=61 - 256)
    assert (w.rx('lost'), w.rx('gmax')) == (11, 1100), 'up to 256 windows behind: left'
    w.window(words(lost=2), window=61 - 257)
    assert w.rx('lost') == 2, 'further: a new count'


def test_totals_are_the_last_and_window_maxima_the_most_since_the_last_report(m4emu):
    w = Watch(m4emu)
    for lost, gmax, lmax, gloss, sdmax, sidle in ((5, 3200, 160, 0, 40, 900), (6, 1600, 4800, 16, 70, 800),
                                                  (7, 800, 320, 32, 50, 700)):
        w.window(words(lost=lost, gmax=gmax, lmax=lmax, gloss=gloss, sdmax=sdmax, sidle=sidle))
    r = decoded(w)
    assert (r['lost'], r['gmax'], r['lmax'], r['gloss'], r['sdmax'], r['sidle'], r['frames']) == \
        (7, 3200 // 16, 4800 // 16, 32 // 16, 70, 700, 6)
    w.window(words(lost=8, gmax=160, lmax=32, gloss=0, sdmax=5, sidle=600))
    r = decoded(w)
    assert (r['lost'], r['gmax'], r['lmax'], r['gloss'], r['sdmax'], r['sidle'], r['frames']) == (8, 10, 2, 0, 5, 600, 2)
    r = decoded(w)
    assert (r['lost'], r['gmax'], r['lmax'], r['sdmax'], r['sidle'], r['frames']) == (8, 0, 0, 0, 600, 0), \
        'no frame since: the maxima are 0, the totals stay'


# ---- the reporter

def test_a_report_s_framing_order_and_sum(m4emu):
    w = Watch(m4emu)
    w.window(words(lost=1, rel=2, takes=3, runs=4, behind_in=5, behind_out=6, gmax=7 * 16, lmax=8 * 16, gloss=9 * 16, g80=10,
                   g90=11, g95=12, g100=13, sdmax=14, sidle=15), window=0x1234)
    w.link(**{name: 100 + i for i, name in enumerate(dw.FIELDS[i][0] for i in range(dw.index('link_rx'),
                                                                                  dw.index('link_maxmsg') + 1))})
    w.kernel_tick(100_000)
    w.cyccnt = 204_000_000
    w.idle(cycles=150_000_000, clean=400_000, gaps=100_000, min=330, max=410)
    sent = w.report()
    assert len(sent) == dw.REPORT_CCS
    assert {ch for ch, _, _ in sent} == {16}
    assert [cc for _, cc, _ in sent] == [102] + [103] * (dw.REPORT_CCS - 2) + [104]
    assert sent[0][2] == 0, 'the first report'
    assert sent[-1][2] == sum(v for _, _, v in sent[1:-1]) & 0x7f
    expected = {'version': dw.VERSION, 'dtick': 100_000, 'seq': 0x1234, 'frames': 2, 'lost': 1, 'rel': 2, 'takes': 3, 'runs': 4,
                'behind_in': 5, 'behind_out': 6, 'gmax': 7, 'lmax': 8, 'gloss': 9, 'g80': 10, 'g90': 11, 'g95': 12, 'g100': 13,
                'sdmax': 14, 'sidle': 15, **{dw.FIELDS[i][0]: 100 + i - dw.index('link_rx')
                                              for i in range(dw.index('link_rx'), dw.index('link_maxmsg') + 1)},
                'idle': 150_000_000, 'clean': 400_000, 'gaps': 100_000, 'cmin': 330, 'cmax': 410, 'dcyc': 204_000_000,
                'skipped': 0}
    assert [v for _, _, v in sent[1:-1]] == rx.pack(expected), 'each field in order, k CCs, the lowest 7 bits first'
    report, = rx.decode(messages(sent))[0]
    assert {k: report[k] for k in expected} == expected


def test_three_ccs_a_tick_after_the_snapshot_s_tick(m4emu):
    w = Watch(m4emu)
    assert w.tick(dw.TICKS - 1) == [], 'nothing before the 100th tick'
    assert w.tick() == [] and w.rep('next') == 0, 'the 100th takes the snapshot and sends nothing'
    counts = []
    while w.rep('next') < dw.REPORT_CCS:
        counts.append(len(w.tick()))
    assert counts == [3] * (dw.REPORT_CCS // 3) + [dw.REPORT_CCS % 3]
    assert w.tick(dw.TICKS - 1 - len(counts)) == [], 'then nothing until the next snapshot'
    assert w.tick() == [] and w.rep('next') == 0
    assert w.tick()[0] == (16, 102, 1), 'the next report, numbered 1'


def test_a_tick_never_waits_for_the_sender_s_lock(m4emu):
    """The sender takes its mutex with a blocking lock: a tick takes it with the try-lock first, and while another task holds
    it the CCs wait for a later tick (the key task's queue holds 8 events, and a full one stops the unit)."""
    w = Watch(m4emu)
    w.snapshot()
    assert w.m.calls(TRYLOCK) == [], 'no lock taken with nothing to send'
    w.lock_free = False
    assert w.tick(5) == [] and w.rep('next') == 0 and len(w.m.calls(TRYLOCK)) == 5 and w.m.calls(UNLOCK) == []
    w.lock_free = True
    assert [cc for _, cc, _ in w.tick()] == [102, 103, 103] and w.held == 0
    assert len(w.m.calls(TRYLOCK)) == 6 and len(w.m.calls(UNLOCK)) == 1, 'one try-lock and one unlock a sending tick'
    while w.rep('next') < dw.REPORT_CCS:
        w.tick()
    calls = len(w.m.calls(TRYLOCK))
    w.tick(10)
    assert len(w.m.calls(TRYLOCK)) == calls and w.held == 0


@pytest.mark.parametrize('cls', [1, 2, 4, 0])
def test_other_events_are_not_ticks(m4emu, cls):
    w = Watch(m4emu)
    w.tick(dw.TICKS * 2, cls=cls)
    assert w.rep('ticks') == 0 and w.sent == [] and w.rep('next') == dw.REPORT_CCS


def test_a_snapshot_due_while_a_report_goes_out_is_skipped_and_counted(m4emu):
    w = Watch(m4emu)
    first = w.report()
    w.tick(dw.TICKS - 1 - (dw.REPORT_CCS + 2) // 3)
    w.rep('next', 50)                           # as if the last report were still going out
    sent = w.tick()
    assert w.rep('skipped') == 1 and [cc for _, cc, _ in sent] == [103] * 3, 'no snapshot: the report goes on'
    assert w.rep('ticks') == 0
    w.report()
    report = decoded(w)
    assert report['skipped'] == 1 and report['number'] == 2
    assert len(first) == dw.REPORT_CCS


def test_running_counts_send_their_low_bits_and_the_rest_saturate(m4emu):
    w = Watch(m4emu)
    big = 0xfedcba98
    w.window(words(lost=big, rel=big, g80=big, gmax=big, lmax=16 << 21, gloss=(16 << 21) - 16, sdmax=1 << 14, sidle=1 << 21))
    w.word('dw_rx', 1, 1 << 20)                 # frames
    w.link(link_rx=big, link_maxmsg=0x4005)
    w.kernel_tick((1 << 21) + 5)
    w.cyccnt = 1 << 28
    w.idle(cycles=(1 << 28) - 1, clean=1 << 21, gaps=(1 << 21) - 1, min=1 << 14, max=(1 << 14) - 1)
    r = decoded(w)
    low21 = big & ((1 << 21) - 1)
    assert (r['lost'], r['rel'], r['g80'], r['link_rx']) == (low21,) * 4, 'running counts: their low 21 bits'
    assert r['dtick'] == 5 and r['link_maxmsg'] == 5, 'values without saturation: their low bits'
    assert (r['gmax'], r['lmax'], r['gloss'], r['sdmax'], r['sidle'], r['frames']) == \
        ((1 << 21) - 1, (1 << 21) - 1, (1 << 21) - 1, (1 << 14) - 1, (1 << 21) - 1, (1 << 14) - 1)
    assert (r['idle'], r['clean'], r['gaps'], r['cmin'], r['cmax'], r['dcyc']) == \
        ((1 << 28) - 1, (1 << 21) - 1, (1 << 21) - 1, (1 << 14) - 1, (1 << 14) - 1, (1 << 28) - 1)


def test_the_m4_fields_are_differences_since_the_last_report(m4emu):
    w = Watch(m4emu)
    w.kernel_tick(0xfffff000)
    w.cyccnt = 0xffffff00
    w.idle(cycles=0xfffffff0, clean=10, gaps=20, min=300, max=400)
    decoded(w)
    w.kernel_tick(100_000 - 0x1000)
    w.cyccnt = 204_000_000 - 0x100
    w.idle(cycles=150_000_000 - 0x10, clean=410, gaps=100_020, taken=1, min=320, max=420)
    r = decoded(w)
    assert (r['dtick'], r['dcyc'], r['idle'], r['clean'], r['gaps'], r['cmin'], r['cmax']) == \
        (100_000, 204_000_000, 150_000_000, 400, 100_000, 320, 420), 'across the counters\' wraps'
    assert w.idle()['asked'] == 2, 'a new least and most asked at each report'


def test_no_gap_since_the_last_report_sends_no_least_and_most(m4emu):
    w = Watch(m4emu)
    decoded(w)
    w.idle(min=300, max=400)                    # stored before the last report: the idle task has not taken its request
    r = decoded(w)
    assert (r['cmin'], r['cmax']) == ((1 << 14) - 1, 0)
    w.idle(taken=2, min=0xffffffff, max=0)      # taken, but no clean read since
    r = decoded(w)
    assert (r['cmin'], r['cmax']) == ((1 << 14) - 1, 0)


def test_the_reporter_starts_cyccnt_too(m4emu):
    w = Watch(m4emu)
    w.report()
    assert w.demcr & TRCENA and w.dwt_ctrl & 1
    assert w.dwt_ctrl & 0x40000000, 'DWT_CTRL\'s other bits kept'


def test_without_the_idle_task_fields_31_to_36_are_zero_and_the_dwt_untouched(m4emu):
    w = Watch(m4emu, idle=False)
    assert 'dsp_watch_idle' not in w.sym
    w.cyccnt = 12345
    w.idle(cycles=1000, clean=10, gaps=20, taken=0, asked=0, min=300, max=400)
    w.kernel_tick(777)
    r = decoded(w)
    assert [r[n] for n in dw.IDLE_FIELDS] == [0] * 6
    assert r['dtick'] == 777
    assert w.io == [] and w.demcr == 0


# ---- the idle task

def model(deltas, c=C, cycles=0, clean=0, gaps=0, lo=0xffffffff, hi=0):
    """What the idle task holds after deltas (as run_idle takes them): a gap's next delta is its store's pass, min(Δ, C) idle and
    neither clean nor a gap."""
    store = False
    for d in deltas:
        cycles += min(d, c)
        if store:
            store = False
        elif d > c:
            gaps += 1
            store = True
        else:
            clean += 1
            lo, hi = min(lo, d), max(hi, d)
    return {'cycles': cycles & 0xffffffff, 'clean': clean, 'gaps': gaps, 'min': lo, 'max': hi}


def test_the_idle_loop_counts_min_of_each_time_and_c(m4emu):
    w = Watch(m4emu)
    deltas = [300, 350, C + 1, 150, 360, 400, 2000, 120, C - 6, C, C + 1, 40, 280]
    regs, writes, _ = w.run_idle(deltas)
    assert regs['c'] == C
    assert {k: regs[k] for k in ('cycles', 'clean', 'gaps', 'min', 'max')} == model(deltas)
    assert (regs['min'], regs['max'], regs['gaps']) == (280, C, 3), 'the store passes (150, 120, 40) are not clean times'
    assert w.demcr & TRCENA and w.dwt_ctrl & 1, 'CYCCNT on'
    stored = w.idle()
    last_gap = len(deltas) - 3
    assert {k: stored[k] for k in ('cycles', 'clean', 'gaps')} == \
        {k: v for k, v in model(deltas[:last_gap + 1]).items() if k in ('cycles', 'clean', 'gaps')}, 'memory as at the last gap'


def test_a_store_s_pass_is_never_a_gap(m4emu):
    """Each gap's store makes the pass it ends in longer: however long that pass, the next one is timed from a read after the
    store, so a clean time stays clean and gaps never follow one another on their own."""
    w = Watch(m4emu)
    t0 = 300
    deltas = [t0, C + 1] + [C + 200, t0, t0 + 1, C + 1] * 5 + [C * 3, t0 - 1]
    regs, _, _ = w.run_idle(deltas)
    assert {k: regs[k] for k in ('cycles', 'clean', 'gaps', 'min', 'max')} == model(deltas)
    assert (regs['gaps'], regs['clean'], regs['min'], regs['max']) == (6, 12, t0 - 1, t0 + 1), 'the clean times are T0\'s'


def test_the_idle_loop_continues_from_its_stored_counts(m4emu):
    w = Watch(m4emu)
    w.idle(cycles=0xffffff00, clean=7, gaps=8, min=200, max=250)
    regs, _, _ = w.run_idle([300, C + 50, 90])
    assert (regs['cycles'], regs['clean'], regs['gaps'], regs['min'], regs['max']) == \
        ((0xffffff00 + 300 + C + 90) & 0xffffffff, 8, 9, 200, 300)


def test_a_gap_takes_the_reporter_s_request_for_a_new_least_and_most(m4emu):
    w = Watch(m4emu)
    w.idle(asked=5)
    regs, _, _ = w.run_idle([300, 250, C + 1, 100, 330, 340, C + 2, 100, 320])
    assert regs['taken'] == 5
    assert (regs['min'], regs['max']) == (320, 340), 'from the first gap on'
    stored = w.idle()
    assert (stored['taken'], stored['min'], stored['max']) == (5, 330, 340)


def test_the_idle_loop_writes_only_at_a_gap_and_never_touches_the_stack(m4emu):
    w = Watch(m4emu)
    stack = 0x28f00000
    deltas = [300, 350, C + 1, 90, 360, 5000, 95, 410, C + 1, 80]
    regs, writes, loads = w.run_idle(deltas, stack=stack)
    assert regs['sp'] == stack
    idle = w.at('dw_idle')
    gaps = [4, 7, 10]                           # n of each gap's read: its delta's index + 2 (the entry's read is 1)
    in_loop = [(n, a, s) for n, a, s, _ in writes if n > 1]
    assert in_loop == [(n, idle + 4 * k, 4) for n in gaps for k in range(6)], 'one 6-word store a gap, nothing else'
    assert {a for n, a, _, _ in writes if n <= 1} == {DEMCR, DWT}, 'before the loop: DEMCR and DWT_CTRL'
    assert all(a == DWT + 4 or (n in gaps and a == idle + 24) for n, a in loads if n > 1), \
        'the loop reads CYCCNT, and the request at a gap'
    touched = [a for _, a in loads] + [a for _, a, _, _ in writes]
    assert not [a for a in touched if stack - 0x1000 <= a < stack + 0x100], 'the stack'


def thumb(code):
    """(offset, first halfword, second halfword or None) of each instruction of Thumb code."""
    out, at = [], 0
    while at < len(code):
        h = struct.unpack_from('<H', code, at)[0]
        if h >> 11 in (0b11101, 0b11110, 0b11111):
            out.append((at, h, struct.unpack_from('<H', code, at + 2)[0]))
            at += 4
        else:
            out.append((at, h, None))
            at += 2
    return out


def test_the_idle_task_pushes_calls_and_floats_nothing(m4emu):
    w = Watch(m4emu)
    code = w.code[w.sym['dsp_watch_idle']:w.sym['dw_idle_end']]
    for at, h, h2 in thumb(code):
        where = f'dsp_watch_idle + {at:#x}: {h:04x} {"" if h2 is None else f"{h2:04x}"}'
        assert h & 0xfe00 != 0xb400, f'{where}: push'
        assert h & 0xff80 != 0x4780 and h != 0x4770, f'{where}: blx or bx'
        assert not (h2 is not None and h & 0xf800 == 0xf000 and h2 & 0xd000 in (0xd000, 0xc000)), f'{where}: bl or blx'
        assert not (h2 is not None and h & 0xec00 == 0xec00), f'{where}: a coprocessor (FP) instruction'
        assert not (h2 is not None and h & 0xffd0 == 0xe900 and (h & 0xf) == 13), f'{where}: stmdb sp'
        assert not (h2 is not None and (h & 0xf) == 13 and h & 0xfe00 in (0xe800, 0xe900, 0xf800)), f'{where}: an SP access'


def test_c_s_default_is_counted_from_the_clean_path(m4emu):
    w = Watch(m4emu)
    loop, gap = w.sym['dw_loop'], w.sym['dw_gap']
    assert [h2 for _, _, h2 in thumb(w.code[loop:gap])] == [None] * dw.CLEAN_INSTRUCTIONS, \
        'CLEAN_INSTRUCTIONS 16-bit instructions'
    assert (CODE + loop) % 4 == 0, 'the loop starts on a word'
    assert C == dw.CYCLES_PER_INSTRUCTION * (dw.CLEAN_INSTRUCTIONS + 2) == 416


def test_the_pass_after_a_store_has_the_clean_path_s_shape(m4emu):
    """From dw_restart's read to dw_loop's, the code is fetched and run as the clean path is: as many 16-bit instructions, on a
    word, the same read first, no other memory access, and only the last a taken branch (to dw_loop)."""
    w = Watch(m4emu)
    loop, gap, restart, new = (w.sym[k] for k in ('dw_loop', 'dw_gap', 'dw_restart', 'dw_new'))
    clean, after = thumb(w.code[loop:gap]), thumb(w.code[restart:new])
    assert [h2 for _, _, h2 in after] == [None] * dw.CLEAN_INSTRUCTIONS and (CODE + restart) % 4 == 0
    assert after[0][1] == clean[0][1], 'the same CYCCNT read'
    assert after[-1][1] == 0xe000 | ((loop - (restart + 2 * (len(after) - 1)) - 4) >> 1 & 0x7ff), 'then b dw_loop'
    assert not [h for _, h, _ in after[1:-1] if memory_or_branch(h)], 'no load, store or branch between'
    assert sum(memory_or_branch(h) for _, h, _ in clean) == 3, 'the clean path: its read, bhi dw_gap (not taken), b dw_loop'


def memory_or_branch(h):
    """A 16-bit Thumb instruction that loads, stores, pushes, pops or branches."""
    return (h >> 12 in (0x5, 0x6, 0x7, 0x8, 0x9, 0xc, 0xd, 0xe) or h >> 11 == 0x9 or h & 0xf600 == 0xb400
            or h & 0xf500 == 0xb100 or h & 0xff00 == 0x4700)


# ---- the firmware

def module_at(read, site, sym, handler, entry=False):
    """The module's address in a build: the chain stub at site (a pointer, or a b.w at a function's start) calls handler first."""
    stub = branch_target(site, read(site, 4)) if entry else struct.unpack('<I', read(site, 4))[0] & ~1
    return stub, branch_target(stub + 6, read(stub + 6, 4)) - sym[handler]


def assembled(m4emu, idle=True):
    return m4emu.assemble(dw.MODULE, [], {}, inc=dw.inc(idle))


@pytest.mark.firmware
@pytest.mark.parametrize('idle', [True, False])
def test_the_build_chains_the_frames_and_the_post_and_sets_the_idle_task(m4emu, idle):
    env = {'HX_DSP_WATCH': '1'} | ({} if idle else {'HX_DSP_WATCH_IDLE': '0'})
    read, on = built(env)
    stock = reader(stock_e0())
    assert 'dsp_watch' in on
    code, sym = assembled(m4emu, idle)
    stub, at = module_at(read, dw.RX_CB_LIT, sym, 'dsp_watch_frame')
    assert read(at, len(code)) == code
    assert struct.unpack('<I', stock(dw.RX_CB_LIT, 4))[0] == dw.RX_CB
    cave = pm.chain_cave(stub, dw.RX_CB & ~1, [at + sym['dsp_watch_frame']], [])
    assert read(stub, len(cave)) == cave
    post, post_at = module_at(read, dw.POST, sym, 'dsp_watch_post', entry=True)
    assert stock(dw.POST, 4) == dw.POST_STOCK and post_at == at
    tramp = post - 8                            # the post's first instructions, moved, then a b.w back to the rest
    assert read(tramp, 8) == dw.POST_STOCK + pm.thumb_bw(tramp + 4, dw.POST + 4)
    cave = pm.chain_cave(post, tramp, [at + sym['dsp_watch_post']], [])
    assert read(post, len(cave)) == cave
    idle_lit = struct.unpack('<I', read(dw.IDLE_LIT, 4))[0]
    assert struct.unpack('<I', stock(dw.IDLE_LIT, 4))[0] == dw.IDLE_STOCK
    assert idle_lit == ((at + sym['dsp_watch_idle']) | 1 if idle else dw.IDLE_STOCK)


@pytest.mark.firmware
def test_the_gr_meter_and_dsp_watch_both_read_the_frames(m4emu):
    """HX_GR=1 HX_DSP_WATCH=1: the receive callback's chain runs GR's handler, then DSP Watch's, then the stock callback, each
    on the frame; a frame with GR's marker and DSP Watch's reaches both, one with DSP Watch's alone leaves GR's state unheard."""
    import features
    import numbox
    import setting_ids
    from features import gr
    from firmware import stock_entry
    e0 = built_e0({'HX_GR': '1', 'HX_DSP_WATCH': '1'})
    read = reader(e0)
    stock_end = pa._parse_e0_segments(stock_e0())[6]
    _, _, slen, dst, _ = pa._parse_e0_segments(e0)[6]
    cave = stock_end[3] + stock_end[2]
    m = m4emu.M4(read(cave, dst + slen - cave), cave)
    box_code, box_sym = m4emu.assemble(numbox.MODULE, [], {}, inc=numbox.module_inc())
    box_at = cave + read(cave, dst + slen - cave).index(box_code)
    stub = struct.unpack('<I', read(dw.RX_CB_LIT, 4))[0] & ~1
    assert cave <= stub < dst + slen
    gr_at, dw_at = branch_target(stub + 6, read(stub + 6, 4)), branch_target(stub + 14, read(stub + 14, 4))
    gr_code, gr_sym = m4emu.assemble(gr.MODULE, features.load(), setting_ids.by_name(),
                                     inc={**gr.inc(gr.comp_names(stock_entry(3))), 'gr_profile.inc': gr.profile_inc(gr.STOMP),
                                          **numbox.inc({k: box_at + v for k, v in box_sym.items()})})
    code, sym = assembled(m4emu)
    gr_at -= gr_sym['frame']
    dw_at -= sym['dsp_watch_frame']
    assert read(gr_at, len(gr_code)) == gr_code and read(dw_at, len(code)) == code
    cave = pm.chain_cave(stub, dw.RX_CB & ~1, [gr_at + gr_sym['frame'], dw_at + sym['dsp_watch_frame']], [])
    assert read(stub, len(cave)) == cave, 'GR\'s handler, then DSP Watch\'s, then the stock callback'
    m.stub(dw.RX_CB)
    gr_data, rx = gr_at + gr_sym['data'], dw_at + sym['dw_rx']

    def frame(words, window, mark=0x0d5a):
        from dsp_watch_emu import frame as make
        m.write(FRAME, struct.pack('<256I', *make(words, window, mark)))
        m.log.clear()
        m.call(stub, LINK_ARG, FRAME)
        assert [regs[:2] for regs in m.calls(dw.RX_CB)] == [(LINK_ARG, FRAME)], 'the stock callback, once, on the frame'
        return m.u32(gr_data + 8), m.u32(gr_data + 12), m.u32(rx + 4), m.u32(rx + 8)

    assert frame({200: 0x600df00d, 224: 41}, 9) == (0, 1, 1, 0), 'GR heard its marker; DSP Watch counted the frame'
    assert frame({200: 0x600df00d, 224: 41}, 9) == (0, 1, 2, 41), 'and took word 224 from the next of its window'
    assert frame({224: 42}, 10)[0] != 0, 'no GR marker in this one'
    assert frame({224: 42}, 10)[2:] == (4, 42)
    assert frame({200: 0x600df00d, 224: 43}, 11, mark=0)[:2] == (0, 1) and m.u32(rx + 4) == 4, 'no DSP Watch mark: GR alone'


@pytest.mark.firmware
def test_the_midi_block_and_dsp_watch_share_the_post():
    from features import midi_block as mb
    read, on = built({'HX_DSP_WATCH': '1', 'HX_MIDI_BLOCK': '1'})
    assert {'dsp_watch', 'midi_block'} <= set(on)
    stub = branch_target(dw.POST, read(dw.POST, 4))
    assert mb.POST == dw.POST and mb.POST_STOCK == dw.POST_STOCK
    assert read(stub, 2) == b'\x7f\xb5' and read(stub + 2, 4) == read(stub + 10, 4) == bytes.fromhex('9de80f00'), \
        'push {r0-r6,lr}, then two before-handlers, each after ldm sp,{r0-r3}'


def test_not_built_with_the_io_meters():
    import features
    mods = [m for m in features.load() if features.name(m) in ('dsp_watch', 'io_meter')]
    assert len(mods) == 2
    with pytest.raises(SystemExit, match='dsp_watch cannot be built with io_meter'):
        features.enabled(mods, {'HX_DSP_WATCH': '1', 'HX_IO_METER': '1'})
    assert features.enabled(mods, {'HX_DSP_WATCH': '1'}) == [m for m in mods if features.name(m) == 'dsp_watch']

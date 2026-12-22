"""DSP Watch's SHARC side (tools/patch_dspwatch.py, src/sharc/dsp_watch.asm): its counters in ssim, at a place of its own with
stand-ins for the stock code around it, and with the stock file the hooks in the patched image, run beside the stock code."""
import os
import struct

import pytest

import block3
import kit_patch_amp as kpa
import nam_multi
import patch_amp as pa
import patch_comp
import patch_dspwatch as dw
import sasm
import ssim
import visa_dis
from test_block3 import build

DM_AT, PM_AT = 0xe7000, 0xe5000         # a place in Block 3's room
EMU, MODE1, ASTATX = sasm.UREG_CODE['EMUCLK'], sasm.UREG_CODE['MODE1'], sasm.UREG_CODE['ASTATX']
I4, I6, I7, I12, M7, M14 = 0x14, 0x16, 0x17, 0x1c, 0x27, 0x2e
IRPTEN = 0x1000
SEM, TAKES, FRAME0, FRAME_STEP = 0xc5b3c, 0xc5b52, 0xc4cc5, 0xc4cc7
GATHER, GATHER_FN, SAVE, ENT_NEXT = 0x8ea57, 0x1760d1, 0x8c6f9, 0x8cb21
P, G80, G90, G95 = 150000, 120000, 135000, 142500
FP, RET = 0xc8000, 0x176469             # the executor's frame and its caller's return (as the audio task's CJUMP leaves them)
F0, STEP = 0xc3eb6, 0x100               # the outgoing frames
TCB = 0xc40b6                           # a task's TCB, right after the second frame
HEAP4 = 0x328000                        # Heap 4's start in DDR2
KIT_DMA = (0x324800, 0x326800)          # the kit's DMA test window (docs/research/KIT_EP_DMA.md)
TAIL = dw.TAIL
# frame words TAIL.. in order: the counters' symbols, TAKES, the stock idle % x 1000 and the marker in their places
OUT = ['DW_LOST', 'DW_REL_N', 'TAKES', 'DW_RUNS', 'DW_BEHIND_IN', 'DW_BEHIND_OUT', 'DW_GMAX', 'DW_LMAX', 'DW_GLOSS',
       'DW_G80', 'DW_G80+1', 'DW_G80+2', 'DW_G80+3', 'DW_SDMAX', 'IDLE', 'MARK']
IDLE_PCT = 0xc2fd5                      # the stock idle task's idle %, a float
STOCK_ONLY = ('TAKES', 'IDLE', 'MARK')
WINDOW = ['DW_GMAX', 'DW_LMAX', 'DW_GLOSS', 'DW_SDMAX', 'DW_SDSUM']
STOCK = os.environ.get('HX_STOMP_HXF')


class Clock(ssim.Sim):
    """ssim with EMUCLK one up an instruction, and a log of each DM read and write: (address, value or None, MODE1)."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.log = []

    def step(self):
        r = super().step()
        self.u[EMU] = (self.u[EMU] + 1) & 0xFFFFFFFF
        return r

    def rd(self, a):
        self.log.append((a, None, self.u[MODE1]))
        return super().rd(a)

    def wr(self, a, v):
        self.log.append((a, v, self.u[MODE1]))
        super().wr(a, v)


def stop(s):
    return False


def ret(s):
    s.pc = s.pcstk.pop()
    return True


@pytest.fixture(scope='module')
def asm():
    return pa.sasm.assemble(dw.dsp_asm(DM_AT, PM_AT), 'dsp_watch.asm')


@pytest.fixture
def sim(asm):
    """(sim, symbols): dsp_watch.asm alone, the stock code it goes to stood in for."""
    secs, syms = asm
    s = Clock(hle={GATHER: stop, SAVE: ret, ENT_NEXT: stop, RET + 1: stop})
    s.load(secs)
    return s, syms


def at(syms, name):
    base, _, k = name.partition('+')
    return syms[base] + int(k or 0)


def run(s, entry, limit=10_000):
    s.pc, s.pcstk, s.loops, s.pending_branch = entry, [], [], None
    for _ in range(limit):
        if not s.step():
            return
    raise AssertionError(f'no stop after {limit} instructions (pc {s.pc:#x})')


def release(s, syms, count, clock=0):
    """A SPORT handler's tail with the semaphore's count `count`: dw_rel to its jump to the dispatcher."""
    s.wr(SEM, count)
    s.u[EMU] = clock
    run(s, syms['DW_REL'])
    assert s.pc == GATHER and s.u[I12] == GATHER_FN


def graph(s, syms, g, clock=None, count=0, mode=IRPTEN):
    """One graph run taking g cycles (dw_ent at clock, dw_exit at clock + g), the semaphore's count `count` at both; returns the
    sim's DM log of dw_exit."""
    clock = s.u[EMU] if clock is None else clock
    s.wr(SEM, count)
    s.u[EMU] = clock
    run(s, syms['DW_ENT'])
    assert s.pc == ENT_NEXT
    s.u[EMU] = (clock + g) & 0xFFFFFFFF
    s.u[I6], s.u[M7], s.u[M14], s.u[MODE1] = FP, 0xFFFFFFFF, 1, mode
    s.wr(FP - 1, RET)
    s.wr(FP, FP + 0x40)
    s.log = []
    run(s, syms['DW_EXIT'])
    assert s.pc == RET + 1 and s.u[I7] == FP and s.u[I6] == FP + 0x40 and s.u[MODE1] == mode
    return s.log


def regs(s, base):
    """R0-R15, I, M and B registers set to values of their own, the L ones to 0 as C keeps them."""
    s.u[:16] = list(range(0x100, 0x110))
    for k in range(0x10, 0x50):
        s.u[k] = 0 if 0x30 <= k < 0x40 else base + k


def words(s, syms, names):
    return [s.rd(at(syms, n)) for n in names]


# ---- dw_rel: lost posts and releases

def test_a_post_is_lost_only_when_the_count_is_already_one(sim):
    s, syms = sim
    release(s, syms, 0, clock=100)
    assert words(s, syms, ['DW_LOST', 'DW_REL_N', 'DW_REL_T']) == [0, 1, 108]     # EMUCLK read 8 instructions in
    release(s, syms, 1, clock=200)
    assert words(s, syms, ['DW_LOST', 'DW_REL_N', 'DW_REL_T']) == [1, 2, 208]
    release(s, syms, 0)
    release(s, syms, 1)
    release(s, syms, 1)
    assert words(s, syms, ['DW_LOST', 'DW_REL_N']) == [3, 5]


def test_release_uses_only_r2_and_r4(sim):
    s, syms = sim
    s.u[:16] = list(range(0x100, 0x110))
    before = list(s.u)
    release(s, syms, 1, clock=5)
    changed = {k for k in range(len(before)) if s.u[k] != before[k]} - {EMU, ASTATX}
    assert changed == {2, 4, I12}
    assert s.stsstk == [] and s.pcstk == []


# ---- dw_ent and dw_exit: g, L and their window maxima

def test_g_and_l_and_their_maxima(sim):
    s, syms = sim
    release(s, syms, 0, clock=1000)                     # DW_REL_T 1008
    graph(s, syms, 5000, clock=3000)
    assert words(s, syms, ['DW_RUNS', 'DW_GMAX', 'DW_LMAX']) == [1, 5000, 8000 - 1008]
    graph(s, syms, 4000, clock=20000)                   # smaller g, larger L: the same release
    assert words(s, syms, ['DW_RUNS', 'DW_GMAX', 'DW_LMAX']) == [2, 5000, 24000 - 1008]
    release(s, syms, 0, clock=30000)
    graph(s, syms, 7000, clock=30100)
    assert words(s, syms, ['DW_GMAX', 'DW_LMAX']) == [7000, 24000 - 1008]       # the window's largest L stays
    assert words(s, syms, ['DW_ENT_T', 'DW_ENT_REL']) == [30100, 30008]


def test_behind_counts_a_release_waiting_at_entry_and_at_exit(sim):
    s, syms = sim
    graph(s, syms, 100, count=0)
    graph(s, syms, 100, count=1)
    graph(s, syms, 100, count=1)
    assert words(s, syms, ['DW_BEHIND_IN', 'DW_BEHIND_OUT']) == [2, 2]
    s.wr(SEM, 1)
    run(s, syms['DW_ENT'])
    s.wr(SEM, 0)
    s.u[I6], s.u[M7], s.u[M14] = FP, 0xFFFFFFFF, 1
    s.wr(FP - 1, RET)
    run(s, syms['DW_EXIT'])
    assert words(s, syms, ['DW_BEHIND_IN', 'DW_BEHIND_OUT']) == [3, 2]


def test_gloss_takes_the_g_of_the_first_exit_after_a_lost_post(sim):
    s, syms = sim
    graph(s, syms, 9000)
    assert words(s, syms, ['DW_GLOSS', 'DW_SEEN']) == [0, 0]
    release(s, syms, 1)
    graph(s, syms, 3000)
    assert words(s, syms, ['DW_GLOSS', 'DW_SEEN', 'DW_GMAX']) == [3000, 1, 9000]
    graph(s, syms, 8000)                                # no post lost since: not this one
    assert words(s, syms, ['DW_GLOSS', 'DW_SEEN']) == [3000, 1]
    release(s, syms, 1)
    release(s, syms, 1)
    graph(s, syms, 5000)
    assert words(s, syms, ['DW_GLOSS', 'DW_SEEN']) == [5000, 3]
    release(s, syms, 1)
    graph(s, syms, 4000)                                # the window's largest stays
    assert words(s, syms, ['DW_GLOSS', 'DW_SEEN']) == [5000, 4]


@pytest.mark.parametrize('g, counts', [(G80 - 1, [0, 0, 0, 0]), (G80, [1, 0, 0, 0]), (G90 - 1, [1, 0, 0, 0]),
                                       (G90, [1, 1, 0, 0]), (G95 - 1, [1, 1, 0, 0]), (G95, [1, 1, 1, 0]),
                                       (P - 1, [1, 1, 1, 0]), (P, [1, 1, 1, 1]), (3 * P, [1, 1, 1, 1]),
                                       (0x80000000, [1, 1, 1, 1]), (0xFFFFFFFF, [1, 1, 1, 1])])
def test_thresholds(sim, g, counts):
    s, syms = sim
    graph(s, syms, g, clock=0x12345678)
    assert words(s, syms, ['DW_G80', 'DW_G80+1', 'DW_G80+2', 'DW_G80+3']) == counts
    assert words(s, syms, ['DW_GMAX']) == [g]           # unsigned: 2^31 and up are the largest, not below 0


def test_thresholds_add_up(sim):
    s, syms = sim
    for g in (G80, P, 100, G95, G90, 2 * P):
        graph(s, syms, g)
    assert words(s, syms, ['DW_G80', 'DW_G80+1', 'DW_G80+2', 'DW_G80+3']) == [5, 4, 3, 2]


def test_emuclk_wraps_unsigned(sim):
    s, syms = sim
    release(s, syms, 0, clock=0xFFFFF000)               # DW_REL_T 0xfffff008
    graph(s, syms, 0x300, clock=0xFFFFFF00)             # the exit at 0x200, past the wrap
    assert words(s, syms, ['DW_GMAX', 'DW_LMAX']) == [0x300, 0x200 + 0x1000 - 8]
    assert words(s, syms, ['DW_G80']) == [0]


# ---- every 16th exit: the DDR2 read probe

def test_the_ddr2_probe_runs_every_16th_exit_with_interrupts_off_and_only_reads(sim):
    s, syms = sim
    win = syms['SD_WIN']
    for n in range(1, 33):
        log = graph(s, syms, 100)
        reads = [(a, m) for a, v, m in log if win <= a < win + 8 and v is None]
        assert not [a for a, v, _ in log if a >= 0x200000 and v is not None], 'a DDR2 write'
        if n % 16:
            assert not reads
            continue
        assert [a for a, _ in reads] == list(range(win, win + 8))
        assert all(not m & IRPTEN for _, m in reads)
        assert s.u[MODE1] == IRPTEN
        assert words(s, syms, ['DW_SDMAX', 'DW_SDSUM']) == [10, 10 * (n // 16)]   # 8 reads, PASS: EMUCLK 10 instructions on


def test_the_probe_window_is_ddr2_nothing_uses(asm):
    """DDR2 bank 0, below Heap 4, clear of the moved Heap 6, NAM's tone-stack table in every slot count, and the kit's DMA
    test window."""
    win = asm[1]['SD_WIN']
    nam_to = max(nam_multi.Layout(n).ddr2_to for n in block3.SLOTS if n)
    users = [(pa.HEAP6_MOVED[0], pa.HEAP6_MOVED[1] + 1), (kpa.HEAP6_MOVED[0], kpa.HEAP6_MOVED[1] + 1),
             (nam_multi.DDR2, nam_to), KIT_DMA]
    assert 0x200000 <= win and win + 8 <= HEAP4
    assert [u for u in users if win < u[1] and u[0] < win + 8] == []


# ---- every 256th exit: the frames, then a new window

def frames(s, len0=10, len1=20, hi=0x01020000):
    s.wr(FRAME0, F0)
    s.wr(FRAME_STEP, STEP)
    s.wr(F0 + 1, hi | len0)
    s.wr(F0 + STEP + 1, hi | len1)
    for f in (F0, F0 + STEP):
        for k in range(TAIL, TAIL + 16):
            s.wr(f + k, 0xEEEEEEEE)


def to_window_end(s, syms, runs=255):
    s.wr(syms['DW_RUNS'], runs)
    s.wr(TAKES, 0x777)
    s.wr(IDLE_PCT, struct.unpack('<I', struct.pack('<f', 63.25))[0])
    for k, n in enumerate(OUT):
        if n not in STOCK_ONLY + ('DW_RUNS',):
            s.wr(at(syms, n), 0x100 + k)


def test_publish_writes_both_frames_tails_marker_last(sim):
    s, syms = sim
    frames(s)
    to_window_end(s, syms, runs=0x3ff)                  # the 4th window ends
    expect = {n: s.rd(at(syms, n)) for n in OUT if n not in STOCK_ONLY}
    expect.update(TAKES=0x777, IDLE=63_250, MARK=0x0D5A0004)
    log = graph(s, syms, 50, clock=0)
    expect['DW_RUNS'] = 0x400
    want = [expect[n] for n in OUT]
    for f in (F0, F0 + STEP):
        assert [s.rd(f + k) for k in range(TAIL, TAIL + 16)] == want
        writes = [(a, m) for a, v, m in log if v is not None and f <= a < f + 256]
        assert [a for a, _ in writes] == [f + k for k in range(TAIL, TAIL + 16)], 'in order, 239 last'
        assert all(not m & IRPTEN for _, m in writes)
    assert words(s, syms, WINDOW) == [0] * 5
    assert words(s, syms, ['DW_LOST', 'DW_REL_N', 'DW_RUNS', 'DW_G80']) == [expect[n] for n in ('DW_LOST', 'DW_REL_N', 'DW_RUNS',
                                                                                                'DW_G80')]
    assert s.u[MODE1] == IRPTEN


def test_publish_marker_is_the_window_number(sim):
    s, syms = sim
    frames(s)
    to_window_end(s, syms, runs=0xffffffff)            # runs wrap: window 0 again
    graph(s, syms, 1)
    assert s.rd(F0 + TAIL + 15) == 0x0D5A0000
    to_window_end(s, syms, runs=0x12345ff)
    graph(s, syms, 1)
    assert s.rd(F0 + TAIL + 15) == 0x0D5A2346


def test_no_publish_between_windows(sim):
    s, syms = sim
    frames(s)
    to_window_end(s, syms, runs=0xfe)
    log = graph(s, syms, 50)
    assert not [a for a, v, _ in log if v is not None and F0 <= a < F0 + 2 * STEP]
    assert words(s, syms, ['DW_GMAX']) != [0]


def test_no_link_yet_writes_no_frame_but_starts_a_new_window(sim):
    s, syms = sim
    frames(s)
    s.wr(FRAME0, 0)
    to_window_end(s, syms)
    log = graph(s, syms, 50)
    ours = range(syms['DW_LOST'], syms['DW_SEEN'] + 1)
    assert [a for a, v, _ in log if v is not None and a not in ours] == []
    assert words(s, syms, WINDOW) == [0] * 5
    assert all(m & IRPTEN for _, v, m in log if v is not None)


@pytest.mark.parametrize('len0, len1, written', [(TAIL - 2, 0, [True, True]), (TAIL - 1, 5, [False, True]),
                                                 (5, 0xFFFF, [True, False]), (300, TAIL - 1, [False, False])])
def test_a_frame_whose_payload_reaches_the_tail_is_left_alone(sim, len0, len1, written):
    s, syms = sim
    frames(s, len0, len1, hi=0xFFFF0000)
    to_window_end(s, syms)
    graph(s, syms, 50)
    for f, w in zip((F0, F0 + STEP), written):
        assert (s.rd(f + TAIL + 15) == 0x0D5A0001) == w
        if not w:
            assert [s.rd(f + k) for k in range(TAIL, TAIL + 16)] == [0xEEEEEEEE] * 16
    assert words(s, syms, WINDOW) == [0] * 5


def test_frame_words_stay_under_the_trailer(asm):
    assert dw.TAIL + dw.TAIL_WORDS - 1 <= dw.FRAME_LAST < 255 and asm[1]['TAIL'] == dw.TAIL


def test_dw_exit_keeps_the_c_convention(sim):
    s, syms = sim
    regs(s, 0x2000)
    s.u[MODE1] = IRPTEN
    frames(s)
    to_window_end(s, syms)
    before = list(s.u)
    s.u[I6], s.u[M7], s.u[M14] = FP, 0xFFFFFFFF, 1
    s.wr(FP - 1, RET)
    s.wr(FP, FP + 0x40)
    s.u[EMU] = 7
    before[I6], before[M7], before[M14], before[EMU] = FP, 0xFFFFFFFF, 1, 7
    run(s, syms['DW_EXIT'])
    changed = {k for k in range(len(before)) if s.u[k] != before[k]} - {EMU, ASTATX}
    assert changed <= {0, 1, 2, 4, 8, 12, I4, I12, I6, I7}
    assert s.u[I6] == FP + 0x40 and s.u[I7] == FP and s.pc == RET + 1


def test_dsp_size_is_its_assembly(asm):
    secs, _ = asm
    assert dw.dsp_size() == (sum(len(x.words) for x in secs if x.kind == 'dm'), sum(len(x.words) for x in secs if x.kind == 'pm'))
    assert all(w == 0 for x in secs if x.kind == 'dm' for w in x.words), 'zeros at boot: a tag 1 fill'


# ---- the patched stock firmware

@pytest.fixture(scope='module')
def images():
    """(stock Entry 2 image, patched one, patched Entry 2's raw payload, symbols)."""
    if not STOCK:
        pytest.skip('HX_STOMP_HXF is not set')
    l6, _ = pa.load_l6ia_from_any(STOCK)
    e = pa.l6ia.parse(l6)[2]
    raw = l6[e['payload_off']: e['payload_off'] + e['payload_len']]
    new = dw.patch_dsp(l6, log=lambda *_: None)
    e2 = pa.l6ia.parse(new)[2]
    praw = new[e2['payload_off']: e2['payload_off'] + e2['payload_len']]
    dm, pm = dw.dsp_place()
    _, syms = pa.sasm.assemble(dw.dsp_asm(dm, pm), 'dsp_watch.asm')
    return visa_dis.parse_entry2(raw), visa_dis.parse_entry2(praw), praw, syms


def ldr_heads(raw):
    """(tag, count, address) of each LDR block of Entry 2's raw payload."""
    w = struct.unpack('<%dI' % (len(raw) // 4), raw[:len(raw) // 4 * 4])
    out, i = [], 384
    while i + 3 <= len(w) and w[i]:
        tag, cnt, addr = w[i:i + 3]
        out.append((tag, cnt, addr))
        i += 3 + visa_dis._WORDS.get(tag, lambda c: 0)(cnt)
    return out


@pytest.mark.firmware
def test_patched_hooks_and_code(images):
    stock, img, raw, syms = images
    for a, (sym, words) in dw.HOOKS.items():
        assert stock.pm[a] == words[0] and stock.pm[a + 1] == words[1]
        assert img.pm[a] == dw.JUMP | syms[sym] and img.pm[a + 1] == words[1]
        assert visa_dis.isa_text(img.pm[a], a) == f'JUMP {syms[sym]:#x}'
    hooked = {a + k for a in dw.HOOKS for k in (0, 1)}
    for at_, n, _ in dw.STOCK:
        assert all(img.pm[a] == stock.pm[a] for a in range(at_, at_ + n) if a not in hooked)
    dm, pm = dw.dsp_place()
    secs, _ = pa.sasm.assemble(dw.dsp_asm(dm, pm), 'dsp_watch.asm')
    code = next(x for x in secs if x.kind == 'pm')
    assert [img.pm[pm + k] for k in range(len(code.words))] == code.words
    assert (1, dw.dsp_size()[0], dm) in ldr_heads(raw)


@pytest.mark.firmware
def test_patching_twice_is_refused(images):
    l6, _ = pa.load_l6ia_from_any(STOCK)
    once = dw.patch_dsp(l6, log=lambda *_: None)
    with pytest.raises(SystemExit, match='not the stock code'):
        dw.patch_dsp(once, log=lambda *_: None)


@pytest.mark.firmware
def test_a_changed_hook_word_is_refused(images, monkeypatch):
    pm, sw = dict(images[0].pm), dict(images[0].sw)
    dw.check_stock(pm, sw)
    monkeypatch.setattr(dw, 'STOCK', ())
    pm[0x8cb34] ^= 1
    with pytest.raises(SystemExit, match='not the stock'):
        dw.check_stock(pm, sw)


@pytest.mark.firmware
@pytest.mark.parametrize('parcel, refused', [(0x176409, '0x176408..0x176412'),      # DM(TAKES) elsewhere
                                             (0x608464, '0x608460..0x60846f')])     # frames 0x101 words apart
def test_changed_visa_code_is_refused(images, parcel, refused):
    pm, sw = dict(images[0].pm), dict(images[0].sw)
    sw[parcel] ^= 1
    with pytest.raises(SystemExit, match=f'VISA {refused} is not the stock code'):
        dw.check_stock(pm, sw)


def refs(sw, value):
    """VISA instructions with the 32-bit immediate or address `value` in their last two parcels."""
    return [a - 1 for a in sorted(sw) if sw[a] == value >> 16 and sw.get(a + 1) == value & 0xFFFF]


@pytest.mark.firmware
def test_the_frames_are_where_the_hashed_call_puts_them(images):
    """Only 0x175e91 stores FRAME0 and FRAME_STEP, and only the call VISA hashes runs it, with F0 and STEP: the second frame's
    words up to FRAME_LAST stay below the TCB after it."""
    stock = images[0]
    at, n, _ = next(r for r in dw.VISA if r[0] == 0x608460)
    assert [i.text for i in visa_dis.disasm(stock.sw, at, at + n)][:4] == [f'R8 = {F0:#x}', f'R12 = {STEP:#x}', 'R4 = 0xe0f6a',
                                                                          'CJUMP 0x175e91 (DB)']
    assert refs(stock.sw, 0x175e91) == [0x608468]
    setter = next(r for r in dw.VISA if r[0] == 0x175e91)
    for word in (FRAME0, FRAME_STEP):
        stores = [a for a in refs(stock.sw, word) if visa_dis.decode(stock.sw, a).text.startswith(f'DM({word:#x}) =')]
        assert len(stores) == 1 and setter[0] <= stores[0] < setter[0] + setter[1]
    assert not [a for a, w in stock.pm.items() if w & 0xFFFFFFFF in (FRAME0, FRAME_STEP)]
    assert F0 + STEP + dw.FRAME_LAST < TCB


@pytest.mark.firmware
def test_the_probe_window_is_past_the_stock_loads_and_below_heap_4(images, asm):
    """Heap 4 (entry 7 of the heap table at DM 0x9d5cc: start, end, current) starts at HEAP4, and Entry 2 loads nothing at
    the window."""
    stock, win = images[0], asm[1]['SD_WIN']
    assert visa_dis.decode(stock.sw, 0x17884b).text == f'M0 = {HEAP4:#x}'
    assert visa_dis.decode(stock.sw, 0x178863).text == 'DM(0x9d5e1) = M0'
    ddr = [a for a in stock.sw if a >= visa_dis.DDR_VISA]
    assert 0x300000 + (max(ddr) - visa_dis.DDR_VISA) // 2 < win
    assert not [a for a in stock.dm if win <= a < win + 8]


def stock_sim(pm, dm, hle):
    s = ssim.Sim(hle=hle)
    s.pm = dict(pm)
    s.dm = dict(dm)
    return s


def state(s):
    return list(s.u), list(s.alt), list(s.stsstk), list(s.pcstk)


@pytest.mark.firmware
@pytest.mark.parametrize('n', range(8))
@pytest.mark.parametrize('count', (0, 1))
def test_sport_handler_tail_reaches_the_dispatcher_as_stock(images, n, count):
    """Each SPORT handler, its gather complete, reaches 0x8ea57 with the stock's registers but the secondary R2 and R4 (and
    flags, which the dispatcher sets before it reads them), the interrupted code's registers and the STS stack untouched."""
    stock, img, _, syms = images
    got = []
    for pm in (stock.pm, img.pm):
        s = stock_sim(pm, img.dm, {GATHER: stop})
        regs(s, 0x3000)
        s.wr(0xc4ccf, 0xff)
        s.wr(0xc4cce, 0xff ^ (1 << n))
        s.wr(SEM, count)
        run(s, 0x8ca98 + 17 * n)
        assert s.pc == GATHER and s.u[I12] == GATHER_FN and len(s.stsstk) == 1
        got.append((state(s), s))
    (su, salt, ssts, spc), _ = got[0]
    (pu, palt, psts, ppc), p = got[1]
    assert {k for k in range(len(su)) if su[k] != pu[k]} <= {2, 4, ASTATX}
    assert salt == palt and ssts == psts and spc == ppc
    assert p.rd(syms['DW_LOST']) == count and p.rd(syms['DW_REL_N']) == 1


@pytest.mark.firmware
def test_executor_entry_saves_as_stock(images):
    """0x8cb20 through the stock context save to 0x8cb21: the same registers and stack as the stock's but R0, R1 and flags."""
    stock, img, _, syms = images
    got = []
    for pm in (stock.pm, img.pm):
        s = stock_sim(pm, img.dm, {ENT_NEXT: stop})
        regs(s, 0x4000)
        s.u[I7], s.u[I6], s.u[M7] = 0xc9000, 0xc9000, 0xFFFFFFFF
        s.wr(SEM, 1)
        run(s, 0x8cb20)
        assert s.pc == ENT_NEXT and s.pcstk == []
        got.append(s)
    a, b = got
    assert {k for k in range(len(a.u)) if a.u[k] != b.u[k]} <= {0, 1, ASTATX}
    ours = set(range(syms['DW_LOST'], syms['DW_SEEN'] + 1))
    assert {k: v for k, v in a.dm.items() if k not in ours} == {k: v for k, v in b.dm.items() if k not in ours}
    assert b.rd(syms['DW_BEHIND_IN']) == 1


@pytest.mark.firmware
def test_executor_exit_returns_as_stock(images):
    """0x8cb33 to the caller: the same frame, return and registers as the stock's but C scratch ones."""
    stock, img, _, syms = images
    got = []
    for pm in (stock.pm, img.pm):
        s = stock_sim(pm, img.dm, {RET + 1: stop})
        regs(s, 0x5000)
        s.u[I6], s.u[M7], s.u[M14] = FP, 0xFFFFFFFF, 1
        s.wr(FP - 1, RET)
        s.wr(FP, FP + 0x40)
        s.wr(syms['DW_RUNS'], 0xf)                     # the probe this time
        run(s, 0x8cb33)
        assert s.pc == RET + 1 and s.u[I7] == FP and s.u[I6] == FP + 0x40
        got.append(s)
    a, b = got
    assert {k for k in range(len(a.u)) if a.u[k] != b.u[k]} <= {0, 1, 2, 4, 8, 12, I4, ASTATX}
    assert b.rd(syms['DW_RUNS']) == 0x10


@pytest.mark.firmware
def test_build_py_runs_it_last(tmp_path):
    flags = 'HX_NAM_SLOTS=0 HX_GR HX_DI_BLEND HX_DSP_WATCH'
    stdout, out = build(tmp_path, flags)
    steps = [line for line in stdout.splitlines() if line.startswith('$ tools/patch_')]
    assert steps[-1].startswith('$ tools/patch_dspwatch.py') and steps[-2].startswith('$ tools/patch_comp.py')
    l6, _ = pa.load_l6ia_from_any(str(out))
    e = pa.l6ia.parse(l6)[2]
    img = visa_dis.parse_entry2(l6[e['payload_off']: e['payload_off'] + e['payload_len']])
    env = {f: '1' for f in flags.split()[1:]} | {'HX_NAM_SLOTS': '0'}
    dm, pm = block3.place(dw.FLAG, env)
    _, syms = pa.sasm.assemble(dw.dsp_asm(dm, pm), 'dsp_watch.asm')
    assert all(img.pm[a] == dw.JUMP | syms[sym] for a, (sym, _) in dw.HOOKS.items())
    gdm, gpm = block3.place('HX_GR', env)
    gsecs, _ = pa.sasm.assemble(patch_comp.dsp_asm(gdm, gpm), 'gr.asm')
    code = next(x for x in gsecs if x.kind == 'pm')
    assert [img.pm[gpm + k] for k in range(len(code.words))] == code.words

"""USB In 3/4 Trim's DSP side: src/sharc/usb_monitor.asm and main_send.asm in ssim. CTRL_80 takes the trim from field K 30 of
usbInGain0_1 (30000 + dB) and keeps gain - 1 in T_TGT; main_send.asm's ENTRY_2AAA adds (gain - 1) * USB 3/4 into the Send writer's
input in place, smoothed as the stock Level gain smooths, before USB Only's silence and Main+Snd's add. With the stock file: the
stock powf, Level gain process and Send writer it relies on, run from the firmware; the stock powf's 0 for a Level past 764 dB;
the stock control function's immediate flag; the root list facts that put USB 3 and 4 at the writer's I1 + 16. In a build with
the Phones block, src/sharc/phones.asm's CTRL_80 takes 0x80's control function and hands K 30 to usb_monitor.asm's CTRL_T34: the
two control wrappers read every word USB monitoring sends alike."""
import functools
import math
import os
import re
import struct

import pytest

import block3
import patch_amp as pa
import patch_phones as pp
import patch_usbmon as pu
import sasm
import ssim

f2u, u2f = ssim.f2b, ssim.b2f
CTRL, POWF = 0x90300, 0x8c5fd               # a stand-in for the gain's stock control function (VISA, not in ssim); the stock powf
IMMEDIATE = 0xc4cf5                         # the stock flag that has the stock control function set a Level's gain at once
WRITER = 0x90100                            # a stand-in for the Send writer's stock process code
TR, VALUE, STACK = 0x90400, 0x5000, 0x3f00  # the framework's C call of a control function, the value it points R8 at, the C stack
X, CTX, OUT = 0x7000, 0x6100, 0x7400        # the writer's input (USB 3/4 at X + 16), its instance (the channel), the Send words
SEND_BUF = 0xc5b50                          # DM word holding the Send words' buffer this block (the stock writer reads it)
DM_BASE, PM_BASE = 0xe7a00, 0xe5200
BOTH = {pu.FLAG: '1', pp.FLAG: '1'}         # USB monitoring and the Phones block, placed as tools/block3.py places them
A = u2f(0x3f7f62b7)                         # the stock Level gain's coefficient
SAVED = [*range(16), *range(0x10, 0x50)]    # R0..R15, I0..I15, M0..M15, L0..L15, B0..B15


def f32(x):
    return u2f(f2u(x))


T34_K = 30                                  # USB In 3/4 Trim's field


def word(db):
    """What the M4 sends for USB In 3/4 Trim at db: the float32 1000 * 30 + db."""
    return f2u(f32(30000.0 + f32(db)))


def decode(v):
    """CTRL_80's reading of the pid-1 value v (float32 bits) in float32: ('stock', v) handed on as it came, ('mode', mode, the
    trim's bits) handed on as the trim, ('t34', dB) for USB In 3/4 Trim, or None, nothing at all."""
    x = u2f(v)
    if not x > 500.0:
        return ('stock', v)
    k = f32(f32(x * u2f(0x3A83126F)) + 0.5)
    k = math.trunc(k) if math.isfinite(k) and k < 2 ** 31 else None
    if k == T34_K:
        return ('t34', min(max(f32(x - 30000.0), -60.0), 18.0))
    if k is not None and 1 <= k <= 4:
        return ('mode', k - 1, f2u(f32(x - f32(1000.0 * k))))
    return None


def law(v):
    """T_TGT for the K 30 word v as the stock function makes a Level's gain: powf(10, dB * 0.05) - 1, with Python's pow."""
    return f32(f32(10.0 ** f32(decode(v)[1] * u2f(0x3D4CCCCD))) - 1.0)


def c_return(s):
    """A compiled C function's return, as ssim cannot run VISA: I12 = DM(M7, I6); JUMP (M14, I12) (DB); NOP; RFRAME."""
    ret = s.rd(s.u[0x16] + ssim.s32(s.u[0x27]))
    s.u[0x17], s.u[0x16] = s.u[0x16], s.rd(s.u[0x16])
    s.pc = ret + ssim.s32(s.u[0x2e])
    return True


def stand_ins(src, subs):
    for k, v in subs.items():
        src, n = re.subn(r'(\.equ %s,\s*)0x[0-9a-fA-F]+' % k, r'\g<1>%#x' % v, src)
        assert n == 1, k
    return src


TRAMPOLINE = f"""
.section pm {TR:#x}
    CJUMP CTRL_80 (DB);
    DM(I7, M7) = R2;
    DM(I7, M7) = PC;
    RTS;
"""


@functools.lru_cache(maxsize=None)
def assembled(stock_writer, phones):
    """(sections, usb_monitor.asm's symbols, phones.asm's or {}): with `phones`, both where a build with both places them, the
    trampoline calling phones.asm's CTRL_80."""
    subs = {'ORIG_CTRL_80': CTRL} | ({} if stock_writer else {'ORIG_2AAA': WRITER})
    if not phones:
        return (*sasm.assemble(stand_ins(pu.dsp_asm(DM_BASE, PM_BASE), subs) + TRAMPOLINE, 'usb34_trim_test'), {})
    usecs, syms = sasm.assemble(stand_ins(pu.dsp_asm(*block3.place(pu.FLAG, BOTH)), subs), 'usb34_trim_test')
    psrc = stand_ins(pp.wrap_asm(*block3.place(pp.FLAG, BOTH), BOTH), {'ORIG_CTRL_80': CTRL})
    psecs, ph = sasm.assemble(psrc + TRAMPOLINE, 'phones_test')
    assert pp.usb_syms(BOTH)['CTRL_T34'] == syms['CTRL_T34'], 'phones.asm jumps where this usb_monitor.asm has CTRL_T34'
    return usecs + psecs, syms, ph


class Rig:
    """usb_monitor.asm (and main_send.asm after it) in ssim, the stock control function and, without `image`, powf and the Send
    writer stood in for by Python; with `image` (visa_dis.load of the stock file) the stock powf and writer run from it. With
    `phones`, phones.asm beside it as a build with both has them, and ctrl() calls phones.asm's CTRL_80."""

    def __init__(self, image=None, phones=False):
        secs, self.syms, self.ph = assembled(bool(image), phones)
        self.ctrl_seen, self.pow_seen, self.writer_seen = [], [], []
        hle = {CTRL: self._ctrl}
        if not image:
            hle |= {POWF: self._powf, WRITER: self._writer}
        s = self.s = ssim.Sim(hle=hle)
        if image:
            s.pm.update(image.pm)
            s.dm.update(image.dm)
            s.wr(SEND_BUF, OUT)
        s.load(secs)

    def _ctrl(self, s):
        self.ctrl_seen.append((s.u[4], s.u[8], s.rd(s.u[8])))
        return c_return(s)

    def _powf(self, s):
        self.pow_seen.append((s.F(4), s.F(8)))
        s.setF(0, s.F(4) ** s.F(8))
        return c_return(s)

    def _writer(self, s):
        self.writer_seen.append((list(s.u), [s.rd(s.u[0x11] + k) for k in range(16)]))
        s.pc = s.pcstk.pop()
        return True

    def sym(self, name):
        return self.syms[name]

    def rd(self, name, k=0):
        return self.s.rd(self.syms[name] + k)

    def ctrl(self, value, pid=1):
        """The control function as the framework calls it (a C call: pid R4, a pointer to the value R8, the gain's state R12):
        (pid, pointer, value) the stock function got, None when it was not called."""
        s = self.s
        s.wr(VALUE, value)
        for m in (0x25, 0x2d):                                  # M5..M7, M13..M15 as the C runtime keeps them
            s.u[m], s.u[m + 1], s.u[m + 2] = 0, 1, 0xffffffff
        s.u[0x16] = s.u[0x17] = STACK
        s.u[4], s.u[8], s.u[12] = pid, VALUE, 0x6000
        callee = {r: 0x300 + r for r in (3, 5, 6, 7, 9, 10, 11, 13, 14, 15, 0x10, 0x11, 0x12, 0x13, 0x15)}
        for r, v in callee.items():
            s.u[r] = v
        n = len(self.ctrl_seen)
        s.call(TR)
        assert (s.u[0x16], s.u[0x17]) == (STACK, STACK), 'the C frame back'
        assert {r: s.u[r] for r in callee} == callee, 'what a C function keeps'
        return self.ctrl_seen[n] if len(self.ctrl_seen) > n else None

    def block(self, ch, x, u):
        """One call of the wrapped Send writer for channel ch, its input x and USB 3 or 4 u at I1 + 16: the input after."""
        s = self.s
        s.wr(CTX, ch)
        for k in range(16):
            s.wr(X + k, x[k] if isinstance(x[k], int) else f2u(x[k]))
            s.wr(X + 16 + k, f2u(u[k]))
        s.u[0x10], s.u[0x11] = CTX, X
        s.call(self.syms['ENTRY_2AAA'])
        assert s.u[0x11] == X, 'I1 back as it came'
        return [u2f(s.rd(X + k)) for k in range(16)]


@functools.lru_cache(maxsize=None)
def image():
    stock = os.environ.get('HX_STOMP_HXF')
    if not stock:
        pytest.skip('HX_STOMP_HXF is not set')
    import visa_dis
    return visa_dis.load(stock)


def model(d, t, x, u):
    """The trim's block in float32, as 0x8d7f5 runs its recursion: (the input after, d after). d steps every other sample."""
    c = f32(t - f32(A * t))
    h, y = f32(A * d), []
    for k in range(16):
        y.append(f32(x[k] + f32(u[k] * d)))
        h, d = f32(A * d), f32(h + c)
    return y, (t if abs(f32(d - t)) < 2 ** -14 else d)


def stock_gain(g, target, n):
    """The stock Level gain's recursion in float32 over n blocks of 16, as 0x8d7f5 runs it: the gain on each sample."""
    c, out = f32(target - f32(A * target)), []
    for _ in range(n):
        h = f32(A * g)
        for _ in range(16):
            out.append(g)
            h, g = f32(A * g), f32(h + c)
    return out


def to_1_over_e(gains, g0, g1):
    th = g1 + (g0 - g1) / math.e
    return next(k for k, g in enumerate(gains) if (g <= th if g1 < g0 else g >= th))


RND = [f32(((k * 7919) % 200 - 100) / 160) for k in range(16)]
USB = [f32(((k * 104729) % 180 - 90) / 150) for k in range(16)]


# ---- CTRL_80

@pytest.mark.parametrize('db', [-60.0, -20.0, -6.0, -0.0667, 0.0667, 6.0, 17.999996, 18.0])
def test_a_k_30_word_is_usb_in_3_4_trim(db):
    r = Rig()
    assert r.ctrl(word(db)) is None, 'not handed to the stock function'
    kind, got = decode(word(db))
    assert kind == 't34' and got == pytest.approx(db, abs=2 ** -10), 'the dB to 1/512 dB, the float32 step near 30000'
    assert r.pow_seen == [(10.0, f32(got * u2f(0x3D4CCCCD)))]
    assert r.rd('T_TGT') == f2u(law(word(db)))
    assert 20 * math.log10(1 + u2f(r.rd('T_TGT'))) == pytest.approx(got, abs=6e-4), 'gain - 1 in float32: 6e-8 of 0.001 at -60 dB'
    assert r.rd('USB_MODE') == 0 and [r.rd('T_D', k) for k in (0, 1)] == [0, 0], 'the mode and the smoothing as they were'


def test_30000_is_0_db_exactly():
    r = Rig()
    r.ctrl(word(-20.0))
    r.ctrl(word(0.0))
    assert u2f(word(0.0)) == 30000.0 and r.pow_seen[-1] == (10.0, 0.0) and r.rd('T_TGT') == 0


NEXT = lambda v, k: u2f(f2u(v) + k)        # the float32 k steps further from 0


@pytest.mark.parametrize('v, db', [(29939.0, -60.0), (NEXT(29940.0, -1), -60.0), (29500.0, -60.0), (30018.5, 18.0),
                                   (NEXT(30018.0, 1), 18.0), (30499.0, 18.0)])
def test_k_30_holds_its_db_to_minus_60_to_plus_18(v, db):
    r = Rig()
    assert decode(f2u(v)) == ('t34', db)
    assert r.ctrl(f2u(v)) is None
    assert r.pow_seen == [(10.0, f32(db * u2f(0x3D4CCCCD)))] and r.rd('T_TGT') == f2u(law(word(db)))


@pytest.mark.parametrize('v', [-260.0, -250.0, -210.0, -190.0, -172.0, -160.0, -165.6, -300.0, -120.0, -119.0, -60.0, -12.5, 0.0,
                               18.0, 180.0, 500.0, -1000.0, -math.inf])
def test_every_value_up_to_500_reaches_the_stock_function_as_it_came(v):
    """Up to 500 every value is a Level, between -260 and -160 too, where the Hum knob of the stock amps and preamps reaches a
    Level gain: it goes to the stock function as it came and leaves USB In 3/4 Trim as it was."""
    r = Rig()
    r.ctrl(word(-20.0))
    tgt = r.rd('T_TGT')
    assert r.ctrl(f2u(v)) == (1, VALUE, f2u(v))
    assert r.rd('T_TGT') == tgt and r.rd('USB_MODE') == 0 and len(r.pow_seen) == 1


@pytest.mark.parametrize('v', [4501.0, 5000.0, 14000.0, 15000.0, 19000.0, 20000.0, 24000.0, 25000.0, 29000.0, 29499.0, 30500.0,
                               31000.0, 1e30])
def test_a_value_above_500_in_no_field_of_ours_reaches_nothing(v):
    """The stock function would make it a Level of thousands of dB, whose gain the stock powf gives as 0
    (test_a_word_the_stock_function_gets_past_764_db_is_a_level_of_0): that block's Level would go silent. It returns the way
    the stock function returns, and the mode and USB In 3/4 Trim stay. 20000 is K 20, where builds before K 30 put the trim."""
    r = Rig()
    r.ctrl(word(-20.0))
    r.ctrl(f2u(2000.0))
    tgt = r.rd('T_TGT')
    assert decode(f2u(v)) is None and r.ctrl(f2u(v)) is None
    assert r.rd('T_TGT') == tgt and r.rd('USB_MODE') == 1 and len(r.pow_seen) == 1


SWEEP = sorted({*(f32(k * 250.0 + d) for k in range(-4, 130) for d in (-0.5, 0.0, 0.5)),
                *(NEXT(v, k) for v in (500.0, 1500.0, 4500.0, 29500.0, 30500.0) for k in (-1, 1)),
                *map(u2f, map(word, (-60.0, 18.0)))})


def test_every_value_is_read_as_the_contract_says():
    """The whole pid-1 line in float32 against decode(): up to 500 the stock function's; above, K = the thousands rounded, 1..4 a
    mode with USB In 1/2 Trim, 30 USB In 3/4 Trim, any other nothing; the edges of each field included."""
    seen = set()
    for v in SWEEP:
        r = Rig()
        r.ctrl(word(-20.0))
        r.ctrl(f2u(2000.0))
        tgt = r.rd('T_TGT')
        got, want = r.ctrl(f2u(v)), decode(f2u(v))
        seen.add(want and want[0])
        if want is None:
            assert got is None and (r.rd('T_TGT'), r.rd('USB_MODE')) == (tgt, 1), v
        elif want[0] == 'stock':
            assert got == (1, VALUE, f2u(v)) and (r.rd('T_TGT'), r.rd('USB_MODE')) == (tgt, 1), v
        elif want[0] == 'mode':
            assert got == (1, VALUE, want[2]) and (r.rd('T_TGT'), r.rd('USB_MODE')) == (tgt, want[1]), v
        else:
            assert got is None and (r.rd('T_TGT'), r.rd('USB_MODE')) == (f2u(law(f2u(v))), 1), v
    assert seen == {None, 'stock', 'mode', 't34'}


@pytest.mark.parametrize('pid', [0, 2, 3, 100])
def test_other_pids_reach_the_stock_function_with_k_30_words_too(pid):
    r = Rig()
    assert r.ctrl(word(-20.0), pid) == (pid, VALUE, word(-20.0))
    assert r.rd('T_TGT') == 0 and r.pow_seen == []


@pytest.mark.parametrize('mode', range(pu.MODE_MAX + 1))
def test_today_s_mode_words_leave_the_trim(mode):
    r = Rig()
    r.ctrl(word(-20.0))
    tgt = r.rd('T_TGT')
    assert r.ctrl(f2u(-6.0 + 1000 * (mode + 1))) == (1, VALUE, f2u(-6.0))
    assert r.rd('USB_MODE') == mode and r.rd('T_TGT') == tgt


# ---- with the Phones block: phones.asm's CTRL_80 in usb_monitor.asm's

def decode_phones(v):
    """phones.asm's CTRL_80 in a build with USB monitoring: decode()'s reading, but K 5..24 (U + 5 * H, H 1..4) is ('phones',
    U - 1 or None when U is 0, H - 1, the trim's bits), handed on as the trim."""
    x = u2f(v)
    k = f32(f32(x * u2f(0x3A83126F)) + 0.5) if x > 500.0 else None
    if k is not None and math.isfinite(k) and 5 <= k < 25:
        k = math.trunc(k)
        h, u = divmod(k, 5)
        return ('phones', u - 1 if u else None, h - 1, f2u(f32(x - f32(1000.0 * k))))
    return decode(v)


PH_SWEEP = sorted({*(v for v in SWEEP if abs(v) < 1e12),     # ssim's TRUNC wraps past 2^31 where the DSP's saturates
                   *(f32(1000.0 * k + d) for k in range(1, 33) for d in (-12.5, 0.0, 18.0)),
                   *(NEXT(v, k) for v in (4500.0, 24500.0) for k in (-1, 1))})


def ctrl_after_setup(r, v):
    """r with USB In 3/4 Trim at -20 dB, USB monitoring's mode 1 and, with the Phones block, its mode 1 too (K 2, or 12), then v
    -> (the value the stock function got or None, T_TGT, USB_MODE, PH_MODE or None, powf's calls)."""
    r.ctrl(word(-20.0))
    r.ctrl(f2u(2000.0 + (10000.0 if r.ph else 0.0)))
    got = r.ctrl(f2u(v))
    return got and got[2], r.rd('T_TGT'), r.rd('USB_MODE'), r.s.rd(r.ph['PH_MODE']) if r.ph else None, r.pow_seen


def test_with_the_phones_block_every_word_of_usb_monitoring_is_read_as_without_it():
    """Every value but the Phones block's own K 5..24 does through phones.asm's CTRL_80 what it does through usb_monitor.asm's:
    the same value to the stock function or none, the same powf call and T_TGT, the same mode, and the Phones block's mode stays."""
    n = 0
    for v in PH_SWEEP:
        if (decode_phones(f2u(v)) or ('',))[0] == 'phones':
            continue
        alone, both = ctrl_after_setup(Rig(), v), ctrl_after_setup(Rig(phones=True), v)
        assert both[:3] == alone[:3] and both[4] == alone[4] and both[3] == 1, v
        n += 1
    assert n > 150


def test_with_the_phones_block_every_value_is_read_as_the_contract_says():
    seen = set()
    t30 = f2u(law(word(-20.0)))
    for v in PH_SWEEP:
        got, tgt, mode, ph, _ = ctrl_after_setup(Rig(phones=True), v)
        want = decode_phones(f2u(v))
        seen.add(want and want[0])
        if want is None:
            assert (got, tgt, mode, ph) == (None, t30, 1, 1), v
        elif want[0] == 'stock':
            assert (got, tgt, mode, ph) == (f2u(v), t30, 1, 1), v
        elif want[0] == 'mode':
            assert (got, tgt, mode, ph) == (want[2], t30, want[1], 1), v
        elif want[0] == 'phones':
            assert (got, tgt, mode, ph) == (want[3], t30, 1 if want[1] is None else want[1], want[2]), v
        else:
            assert (got, tgt, mode, ph) == (None, f2u(law(f2u(v))), 1, 1), v
    assert seen == {None, 'stock', 'mode', 'phones', 't34'}


def test_with_the_phones_block_the_immediate_flag_lands_usb_in_3_4_trim_at_once():
    r = Rig(phones=True)
    r.s.wr(IMMEDIATE, 1)
    assert r.ctrl(word(-20.0)) is None
    assert [r.rd('T_D', k) for k in (0, 1)] == [r.rd('T_TGT')] * 2 == [f2u(law(word(-20.0)))] * 2


# ---- ENTRY_2AAA

def test_at_the_default_the_input_is_untouched():
    """Block 3's data starts at 0: T_TGT and both sides' d are 0, so the writer gets its input as it came, bit for bit."""
    r = Rig()
    x = [0x80000000, 0x7f7fffff, 0x00000001, f2u(-0.0), *map(f2u, RND[4:])]
    for ch in (0, 1):
        r.block(ch, x, USB)
        regs, got = r.writer_seen[-1]
        assert [r.s.rd(X + k) for k in range(16)] == x and got == x and regs[0x11] == X


@pytest.mark.parametrize('db', [0.0, -20.0])
def test_the_trim_reads_only_the_input_and_usb_3_4(db):
    """Send R's input is buffer 10 and its USB 4 buffer 11, the root's last: nothing past I1 + 31 is read, and only the input
    and the feature's own data are written."""
    r = Rig()
    r.ctrl(word(db))
    s, seen, writes = r.s, [], []
    s.wr(CTX, 1)
    for k in range(16):
        s.wr(X + k, f2u(RND[k]))
        s.wr(X + 16 + k, f2u(USB[k]))
    s.u[0x10], s.u[0x11] = CTX, X
    rd, wr = s.rd, s.wr
    s.rd = lambda a: (seen.append(a), rd(a))[1]
    s.wr = lambda a, v: (writes.append(a), wr(a, v))[1]
    s.call(r.sym('ENTRY_2AAA'))
    s.rd, s.wr = rd, wr
    near = lambda got: sorted({a - X for a in got if X - 64 <= a < X + 64})
    assert near(seen) == list(range(32 if db else 16)), 'the stand-in writer reads 0..15'
    assert near(writes) == ([*range(16)] if db else [])
    assert {a for a in writes if not X <= a < X + 16} <= set(range(DM_BASE, r.sym('S_IN'))), 'its own data and saves'


@pytest.mark.parametrize('db', [-20.0, -60.0, 18.0])
@pytest.mark.parametrize('ch', [0, 1])
def test_a_settled_trim_scales_usb_3_4_alone(db, ch):
    r = Rig()
    r.ctrl(word(db))
    t = r.rd('T_TGT')
    r.s.wr(r.sym('T_D') + ch, t)
    y = r.block(ch, RND, USB)
    assert [f2u(v) for v in y] == [f2u(f32(x + f32(u * u2f(t)))) for x, u in zip(RND, USB)]
    assert r.writer_seen[-1][1] == [f2u(v) for v in y], 'the writer gets the trimmed input'
    usb = r.block(ch, [0.0] * 16, USB)
    assert [20 * math.log10(1 + a / u) for a, u in zip(usb, USB)] == pytest.approx([db] * 16, abs=6e-4), 'USB 3/4 at db'
    assert r.block(ch, RND, [0.0] * 16) == RND, 'the path\'s own signal untouched'
    assert r.rd('T_D', ch) == t and r.rd('T_D', 1 - ch) == 0


def test_left_and_right_keep_their_own_state():
    r = Rig()
    r.ctrl(word(-20.0))
    t = u2f(r.rd('T_TGT'))
    for _ in range(5):
        r.block(0, RND, USB)
    d0 = r.rd('T_D', 0)
    assert d0 != 0 and r.rd('T_D', 1) == 0
    y1 = r.block(1, RND, USB)
    assert y1 == model(0.0, t, RND, USB)[0], 'R starts from its own d, 0'
    assert r.rd('T_D', 0) == d0 and r.rd('T_D', 1) == f2u(model(0.0, t, RND, USB)[1])


@pytest.mark.parametrize('db', [-20.0, 18.0])
def test_the_step_has_the_stock_level_gain_s_cadence_and_time_constant(db):
    """0x8d7f5 steps its gain every other sample (g0, g1, g1, g2, g2, ...: the multiply and the add of its loop's last instruction
    run side by side), so its time constant is 2 / (1 - a) samples, about 833 (17.4 ms at 48 kHz). d = g - 1 takes the same
    steps."""
    r = Rig()
    r.ctrl(word(db))
    t = u2f(r.rd('T_TGT'))
    d, mine = 0.0, []
    for _ in range(150):
        y = r.block(0, [0.0] * 16, [1.0] * 16)
        want, d = model(d, t, [0.0] * 16, [1.0] * 16)
        assert y == want
        mine += y
    stock = stock_gain(1.0, f32(t + 1), 150)
    assert [1 + v for v in mine] == pytest.approx(stock, abs=2 ** -14 * max(1.0, abs(t))), 'float32 rounds d and g apart'
    steps = [k for k in range(1, len(mine)) if mine[k] != mine[k - 1]]
    assert steps[:40] == [k for k in range(1, len(stock)) if stock[k] != stock[k - 1]][:40] == list(range(1, 80, 2))
    n = to_1_over_e([1 + v for v in mine], 1.0, t + 1)
    assert n == to_1_over_e(stock, 1.0, t + 1) and 832 <= n <= 834


@pytest.mark.parametrize('db, snaps', [(-20.0, True), (-60.0, True), (18.0, False)])
def test_it_settles_on_the_target_and_back_at_0_db_the_input_is_untouched_again(db, snaps):
    """In float32 the recursion stops short of its target, as the stock Level gain's does: within 2^-14 of it d snaps onto it
    (below 0 dB it always gets there); at +18 dB d stops 1.8e-4 short, 0.0002 dB."""
    r = Rig()
    r.ctrl(word(db))
    t = r.rd('T_TGT')
    for _ in range(750):
        r.block(0, RND, USB)
    d = r.rd('T_D', 0)
    r.block(0, RND, USB)
    assert r.rd('T_D', 0) == d and (d == t) == snaps
    assert 20 * math.log10(1 + u2f(d)) == pytest.approx(db, abs=3e-4)
    r.ctrl(word(0.0))
    blocks = 0
    while r.rd('T_D', 0) != 0:
        r.block(0, RND, USB)
        blocks += 1
        assert blocks < 800
    x = [*map(f2u, RND)]
    before = r.s.cycles
    r.block(0, x, USB)
    assert [r.s.rd(X + k) for k in range(16)] == x
    fresh = Rig()
    start = fresh.s.cycles
    fresh.block(0, x, USB)
    assert r.s.cycles - before == fresh.s.cycles - start, 'the same path as the default'


@pytest.mark.parametrize('mode', range(pu.MODE_MAX + 1))
def test_the_modes_go_on_after_the_trim(mode):
    """The trim comes first, in place: USB Only then hands the stock writer silence, Main+Snd the trimmed input with USB 1 added
    (main_send.asm's S_SUM; the trim scales USB 3/4 alone, not USB 1/2), the others the trimmed input itself. I1 comes back."""
    r = Rig()
    r.ctrl(f2u(1000.0 * (mode + 1)))
    r.ctrl(word(-20.0))
    usb1 = [f32(0.25 - k / 64) for k in range(16)]
    for k in range(16):
        r.s.wr(r.sym('S_USB12') + k, f2u(usb1[k]))
    r.s.wr(r.sym('T_D'), r.rd('T_TGT'))
    y = r.block(0, RND, USB)
    regs, got = r.writer_seen[-1]
    assert y == model(u2f(r.rd('T_TGT')), u2f(r.rd('T_TGT')), RND, USB)[0] != RND, 'trimmed in place: the phones on Send read it'
    if mode == 2:
        assert regs[0x11] == r.sym('U_ZERO') and got == [0] * 16
    elif mode == 3:
        assert regs[0x11] == r.sym('S_SUM') and got == [f2u(f32(a + b)) for a, b in zip(y, usb1)]
    else:
        assert regs[0x11] == X and got == [f2u(v) for v in y]


@pytest.mark.parametrize('db', [0.0, -20.0])
@pytest.mark.parametrize('mode', [0, 2])
def test_registers_come_back_and_reach_the_writer_as_they_came(db, mode):
    """The stock writer starts with every register as the graph left it (I1 swapped in USB Only), and every register comes back
    as it came but L1, which the stock writer sets to 0 itself. Nothing touches I7, L7, B7 or M15, which the executor keeps. The
    graph's L registers need not be 0: the trim post-modifies only I1, and reads its d through I4 pre-modified, which the chip does
    not wrap."""
    r = Rig()
    r.ctrl(f2u(1000.0 * (mode + 1)))
    r.ctrl(word(db))
    s = r.s
    s.strict_cbufen = True
    mode1 = ssim.CBUFEN | 0x1000
    sent = {c: 0x1000 + c for c in SAVED} | {0x10: CTX, 0x11: X, 0x17: 0x1234, 0x47: 0x1234, 0x37: 0x40, 0x2f: 0xffffffff}
    s.wr(CTX, 1)
    for k in range(16):
        s.wr(X + k, f2u(RND[k]))
        s.wr(X + 16 + k, f2u(USB[k]))
    for c, v in sent.items():
        s.u[c] = v
    s.u[ssim.U_MODE1] = mode1
    s.call(r.sym('ENTRY_2AAA'))
    assert {c: s.u[c] for c in sent if c != 0x31} == {c: v for c, v in sent.items() if c != 0x31}
    assert s.u[ssim.U_MODE1] == mode1
    regs, got = r.writer_seen[-1]
    assert {c: regs[c] for c in sent if c != 0x31 and (c != 0x11 or mode != 2)} == \
        {c: v for c, v in sent.items() if c != 0x31 and (c != 0x11 or mode != 2)}
    assert regs[ssim.U_MODE1] == mode1
    assert [s.rd(X + k) for k in range(16)] == [f2u(v) for v in model(0.0, u2f(r.rd('T_TGT')), RND, USB)[0]]
    assert got == ([0] * 16 if mode == 2 else [s.rd(X + k) for k in range(16)])


# ---- the stock immediate flag

@pytest.mark.parametrize('flag', [1, 0x80000000])
def test_with_the_immediate_flag_set_the_trim_lands_at_once(flag):
    """The stock control function sets a Level's gain to its target as well when DM IMMEDIATE is not 0: so does CTRL_80, on both
    sides, and the next blocks scale USB 3/4 by the new gain from their first sample."""
    r = Rig()
    r.s.wr(IMMEDIATE, flag)
    r.ctrl(word(-20.0))
    t = r.rd('T_TGT')
    assert [r.rd('T_D', k) for k in (0, 1)] == [t, t]
    for ch in (0, 1):
        assert r.block(ch, RND, USB) == model(u2f(t), u2f(t), RND, USB)[0]
    usb = r.block(0, [0.0] * 16, USB)
    assert [20 * math.log10(1 + a / u) for a, u in zip(usb, USB)] == pytest.approx([-20.0] * 16, abs=6e-4)
    r.ctrl(word(-6.0))
    assert [r.rd('T_D', k) for k in (0, 1)] == [r.rd('T_TGT')] * 2 != [t, t], 'from one trim straight to the next'


def test_with_the_immediate_flag_clear_the_trim_glides():
    r = Rig()
    r.ctrl(word(-20.0))
    t = u2f(r.rd('T_TGT'))
    assert [r.rd('T_D', k) for k in (0, 1)] == [0, 0]
    y = r.block(0, RND, USB)
    assert y == model(0.0, t, RND, USB)[0] != model(t, t, RND, USB)[0], 'from 0 dB, as the stock Level gain glides'


def test_with_the_immediate_flag_set_0_db_is_the_untouched_input_at_once():
    r = Rig()
    r.ctrl(word(-20.0))
    for _ in range(3):
        r.block(1, RND, USB)
    r.s.wr(IMMEDIATE, 1)
    r.ctrl(word(0.0))
    assert [r.rd('T_D', k) for k in (0, 1)] == [0, 0] and r.rd('T_TGT') == 0
    x = [*map(f2u, RND)]
    before = r.s.cycles
    r.block(1, x, USB)
    assert [r.s.rd(X + k) for k in range(16)] == x
    fresh = Rig()
    start = fresh.s.cycles
    fresh.block(1, x, USB)
    assert r.s.cycles - before == fresh.s.cycles - start, 'the same path as the default'


@pytest.mark.parametrize('v', [f2u(-6.0 + 1000 * 2), f2u(-12.5), f2u(5000.0)])
def test_the_immediate_flag_moves_nothing_but_usb_in_3_4_trim(v):
    r = Rig()
    r.ctrl(word(-20.0))
    r.s.wr(IMMEDIATE, 1)
    r.ctrl(v)
    assert [r.rd('T_D', k) for k in (0, 1)] == [0, 0]


# ---- the stock code it calls, and the root list it relies on (the stock file)

def stock_c_call(s, fn, r4, r8, r12=0):
    """A C function called as the framework calls one: R0 back."""
    src = f'.section pm {TR + 0x10:#x}\n    CJUMP {fn:#x} (DB);\n    DM(I7, M7) = R2;\n    DM(I7, M7) = PC;\n    RTS;\n'
    s.load(sasm.assemble(src, 'tr')[0])
    for m in (0x25, 0x2d):
        s.u[m], s.u[m + 1], s.u[m + 2] = 0, 1, 0xffffffff
    s.u[0x16] = s.u[0x17] = STACK
    s.u[4], s.u[8], s.u[12] = r4, r8, r12
    s.call(TR + 0x10)
    return s.u[0]


@pytest.mark.firmware
def test_stock_powf_makes_the_target_as_the_stock_function_makes_a_level():
    """CTRL_80 runs the stock powf 0x8c5fd with 10.0 and dB * 0.05, as 0x60f3e2 does at 0x60f486: T_TGT is that, less 1."""
    r = Rig(image())
    s = r.s
    worst = 0.0
    for k in range(-600, 181, 7):
        db = decode(word(f32(k / 10)))[1]
        assert r.ctrl(word(db)) is None
        pw = stock_c_call(s, POWF, f2u(10.0), f2u(f32(db * u2f(0x3D4CCCCD))))
        assert r.rd('T_TGT') == f2u(f32(u2f(pw) - 1.0))
        assert 20 * math.log10(1 + u2f(r.rd('T_TGT'))) == pytest.approx(db, abs=6e-4)
        worst = max(worst, abs(u2f(pw) / 10 ** (db / 20) - 1))
    assert worst < 1e-6, 'the stock law: 10^(dB / 20) of the dB the word carries'
    r.ctrl(word(0.0))
    assert r.rd('T_TGT') == 0, 'powf(10, 0) is 1.0 exactly'


ERRNO, ERANGE = 0xc3c16, 0x22               # the stock C library's errno (0x8c2de puts its address in I4), and its ERANGE


@pytest.mark.firmware
def test_a_word_the_stock_function_gets_past_764_db_is_a_level_of_0():
    """A reader of usbInGain0_1 that does not know a field (an older CTRL_80, or one another Block 3 feature registers for 0x80)
    hands the word to the stock function as a Level of that many dB. 0x60f3e2 runs the stock powf with 10.0 and dB * 0.05 and
    makes its result the Level's target, unbounded. Past 764.428 dB (an exponent of 2^127), the stock powf jumps to 0x8c69b,
    writes ERANGE into errno and returns 0: that Level's target is 0, silence, not a huge gain. Every word the M4 sends
    above CODE_MIN lands there: the lowest is 940, mode 0 at -60 dB."""
    import visa_dis
    pm = lambda a, b: [i.text for i in visa_dis.disasm_pm(image().pm, a, b)]
    assert visa_dis.disasm(image().sw, 0x60f486, 0x60f495)[-1].text == 'JUMP (PC, 0x60f461)', 'the target is powf\'s F0'
    assert pm(0x8c654, 0x8c656) == ['COMP(R10, R9), R9 = DM(9,I4)', 'IF GE JUMP (PC, 0x8c69b)']
    assert pm(0x8c69b, 0x8c69f) == ['CALL (PC, 0x8c2de)', 'JUMP (PC, 0x8c676) (DB)', 'DM(I4,M5) = 0x22',
                                    'R0 = R0 - R0, I12 = DM(M7,I6)']
    assert pm(0x8c2de, 0x8c2e0) == [f'I4 = {ERRNO:#x}', 'RTS']
    s = ssim.Sim()
    s.pm.update(image().pm)
    s.dm.update(image().dm)

    def powf(db):
        s.wr(ERRNO, 0)
        return u2f(stock_c_call(s, POWF, f2u(10.0), f2u(f32(f32(db) * u2f(0x3D4CCCCD))))), s.rd(ERRNO)
    assert powf(764.428) == (pytest.approx(8.3e37, rel=1e-2), 0), 'the last before the range\'s end'
    words = [f32(1000.0 * k + db) for k in (*range(1, 25), T34_K) for db in (-60.0, 0.0, 18.0)]
    for v in (764.4281, 770.0, *words, 4500.0, 29500.0, 30500.0, 1e30):
        assert powf(v) == (0.0, ERANGE), v
    assert min(words) == 940.0


@pytest.mark.firmware
@pytest.mark.parametrize('db', [-20.0, 6.0])
def test_the_step_matches_the_stock_level_gain_process(db):
    """0x8d7f5 from the stock file, its target the trim's gain and its gain 1.0, on an input of 1.0: the gain on each sample,
    against 1 + d from ENTRY_2AAA on a USB 3/4 of 1.0."""
    r = Rig(image())
    r.ctrl(word(db))
    t = u2f(r.rd('T_TGT'))
    s = ssim.Sim()
    s.pm.update(image().pm)
    s.dm.update(image().dm)
    st, ps, inp, out = 0x5000, 0x5800, 0x6000, 0x6100
    s.wr(st, f2u(f32(t + 1)))
    s.wr(ps, f2u(1.0))
    for k in range(16):
        s.wr(inp + k, f2u(1.0))
    stock, mine = [], []
    for _ in range(120):
        s.u[0x10], s.u[0x18], s.u[0x11], s.u[0x12] = st, ps, inp, out
        for c in (0x31, 0x32, 0x38):
            s.u[c] = 0
        s.call(0x8d7f5)
        stock += [u2f(s.rd(out + k)) for k in range(16)]
        for k in range(32):
            r.s.wr(X + k, f2u(0.0 if k < 16 else 1.0))
        r.s.wr(CTX, 0)
        r.s.u[0x10], r.s.u[0x11] = CTX, X
        r.s.call(r.sym('ENTRY_2AAA'))
        mine += [1 + u2f(r.s.rd(X + k)) for k in range(16)]
    assert mine == pytest.approx(stock, abs=2 ** -14 * max(1.0, abs(t))), 'float32 rounds d and g apart'
    same = lambda g: [k for k in range(1, len(g)) if g[k] == g[k - 1]]
    assert same(mine) == same(stock), 'the gain held on the same samples'
    assert to_1_over_e(mine, 1.0, t + 1) == to_1_over_e(stock, 1.0, t + 1)


@pytest.mark.firmware
@pytest.mark.parametrize('mode', [0, 2])
def test_the_stock_writer_writes_the_trimmed_send_words(mode):
    """The stock Send writer 0x8ce36 from the stock file after ENTRY_2AAA: the Send words of the trimmed input (silence in USB
    Only), and every register as the stock writer alone leaves it but I1, which comes back as it came."""
    r = Rig(image())
    r.ctrl(f2u(1000.0 * (mode + 1)))
    r.ctrl(word(-20.0))
    t = r.rd('T_TGT')
    alone = ssim.Sim()
    alone.pm.update(image().pm)
    alone.dm.update(image().dm)
    alone.wr(SEND_BUF, OUT)
    for ch in (0, 1):
        r.s.wr(r.sym('T_D') + ch, t)
        sent = {c: 0x1000 + c for c in SAVED} | {c: 0 for c in range(0x30, 0x40)} | {0x10: CTX, 0x11: X, 0x17: 0x1234}
        x = [f32(v * 0.5) for v in RND]
        y = model(u2f(t), u2f(t), x, USB)[0]
        for s, inp in ((r.s, x), (alone, y)):
            s.wr(CTX, ch)
            for k in range(16):
                s.wr(X + k, f2u(inp[k]))
                s.wr(X + 16 + k, f2u(USB[k]))
            for c, v in sent.items():
                s.u[c] = v
            s.u[ssim.U_MODE1] = 0
        if mode == 2:                                       # the silence ENTRY_2AAA hands it, and the words after it
            for k in range(18):
                alone.wr(r.sym('U_ZERO') + k, r.s.rd(r.sym('U_ZERO') + k))
            alone.u[0x11] = r.sym('U_ZERO')
        r.s.call(r.sym('ENTRY_2AAA'))
        got = [r.s.rd(OUT + ch + 2 * k) for k in range(16)]
        alone.call(0x8ce36)
        assert got == [alone.rd(OUT + ch + 2 * k) for k in range(16)]
        assert got == [0] * 16 if mode == 2 else got != [0] * 16
        assert {c: r.s.u[c] for c in sent if c != 0x11} == {c: alone.u[c] for c in sent if c != 0x11}
        assert r.s.u[0x11] == X


def root_members():
    """Blob 0's root members: (type, kind (1 a copy), input buffers, output buffers, condition word or None, init pairs)."""
    stock = os.environ.get('HX_STOMP_HXF')
    if not stock:
        pytest.skip('HX_STOMP_HXF is not set')
    e4 = pa.get_entry_swapped(pa.load_l6ia_from_any(stock)[0], 4)
    b0 = pa.entry4_blob.blob(struct.unpack('<%dI' % (len(e4) // 4), e4), 0)
    n, at = b0[0xa], b0[0xb]
    out = []
    for k in range(n):
        r = b0[at + 20 * k: at + 20 * k + 20]
        assert r[0] == k
        cond = None
        if r[1] == 3 and b0[r[2]] == 2 and b0[r[2] + 2] == 0:      # one switch: its word, 2 x switch + the polarity bit
            cond = b0[b0[r[2] + 1]]
        elif r[1]:
            cond = ('other', r[1])
        out.append((r[6], r[4], b0[r[8]: r[8] + r[7]], b0[r[10]: r[10] + r[9]], cond,
                    [(b0[r[12] + 2 * j], b0[r[12] + 2 * j + 1]) for j in range(r[11])]))
    return out


SEND_PATH = {      # member: (type, kind, inputs, outputs, condition word, init), in the order the graph runs them
    108: (0x2a9b, 0, [], [6], None, [(1, 2)]),               # USB 3's playback into buffer 6
    109: (0, 1, [3], [7], None, []),                         # Send L's bus into 7
    110: (0, 1, [6], [8], None, []),                         # USB 3 into 8: the trim reads it at the writer's I1 + 16
    111: (0x2391, 0, [7, 8], [7], None, []),                 # 7 += 8
    112: (0x2390, 0, [7], [], None, [(1, 0), (2, 0x447a0000)]),
    113: (0x2a9b, 0, [], [3], None, [(1, 3)]),               # USB 4
    114: (0, 1, [4], [10], None, []),                        # Send R's bus into 10
    115: (0, 1, [3], [11], None, []),                        # USB 4 into 11
    116: (0x2391, 0, [10, 11], [10], None, []),
    117: (0x2390, 0, [10], [], None, [(1, 0), (2, 0x447a0000)]),
    118: (0x80, 0, [9], [3], 86, [(1, 0), (2, 0)]),          # 118..126: Main, writing only buffers 3..6
    119: (0, 1, [3], [4], 86, []),
    120: (0, 1, [9], [3], 87, []),
    121: (0, 1, [9], [4], 87, []),
    122: (0x80, 0, [5], [5], 86, [(1, 0), (2, 0)]),
    123: (0, 1, [3], [6], 89, []),
    124: (0x84, 0, [5, 6], [5], 89, [(1, 0xc0c00000), (2, 0xc0c00000)]),
    125: (0x2aa8, 0, [5], [], None, [(1, 0)]),
    126: (0x2aa8, 0, [4], [], None, [(1, 1)]),
    127: (0x2aaa, 0, [7], [], None, [(1, 0)]),               # the Send writer, channel 0: Send L, with USB 3 at 8
    128: (0x2aaa, 0, [10], [], None, [(1, 1)]),              # channel 1: Send R, with USB 4 at 11
    129: (0, 1, [10], [8], 90, []),                          # the phones on Send read the trimmed 7 and 10
    130: (0x25e8, 0, [7, 8], [], 90, [(1, 1)]),
}


@pytest.mark.firmware
def test_the_root_list_puts_usb_3_4_after_the_send_bus():
    """The trim relies on the stock root list: at the Send writer's call for channel c its input is the Send bus with USB 3 or 4
    added (buffer 7 or 10), and the next buffer (8 or 11, at I1 + 16: buffer k is 16 words at the pool's base + 16k) still holds
    that USB playback alone; the phones on Send read 7 and 10 after it."""
    members = root_members()
    assert {k: members[k] for k in SEND_PATH} == {k: (t, kind, list(i), list(o), c, list(p))
                                                  for k, (t, kind, i, o, c, p) in SEND_PATH.items()}
    assert [k for k, m in enumerate(members) if m[0] == 0x2aaa] == [127, 128], 'the Send writer only there'
    writes = lambda lo, hi: {b for k in range(lo, hi) for b in members[k][3]}
    assert not writes(111, 127) & {8} and not writes(112, 127) & {7}, 'L: USB 3 and the sum left for m127'
    assert not writes(116, 128) & {11} and not writes(117, 128) & {10}, 'R: USB 4 and the sum left for m128'


@pytest.mark.firmware
def test_the_graph_builder_puts_buffer_k_16_words_at_the_pool_s_base_plus_16_k():
    """The root list's builder (VISA) points a member's I1 at the pool's base (PM(2, I14)) + 16 x its first input buffer, and its
    I2 at the same base + 16 x its first output buffer, each after checking the last buffer ends within the pool: buffer k + 1 is
    at buffer k + 16."""
    import visa_dis
    text = lambda a, b: [i.text for i in visa_dis.disasm(image().sw, a, b)]
    assert text(0x17822f, 0x17824d) == ['I4 = DM(8,I1)', 'R1 = PM(2,I14)', 'R0 = PM(M14,I14)', 'R12 = DM(I4,M5)', 'R2 = R2 + R12',
                                        'R2 = LSHIFT R2 BY 4', 'R2 = R1 + R2', 'COMPU(R0, R2)', 'IF LT JUMP (PC, 0x1781e6) (DB)',
                                        'R0 = -0x792b', 'R2 = LSHIFT R12 BY 4', 'JUMP (PC, 0x1781c1) (DB)', 'R2 = R1 + R2',
                                        'DM(-4,I2) = R2']
    assert text(0x1781c9, 0x1781e6) == ['I4 = DM(10,I1)', 'R8 = PM(2,I14)', 'R1 = PM(M14,I14)', 'R12 = DM(I4,M5)', 'R2 = R2 + R12',
                                        'R2 = LSHIFT R2 BY 4', 'R2 = R8 + R2', 'COMPU(R1, R2)', 'IF LT JUMP (PC, 0x1781e6) (DB)',
                                        'R0 = -0x7941', 'R2 = 4', 'R2 = LSHIFT R12 BY R2, R0 = R14', 'R2 = R8 + R2',
                                        'DM(-3,I2) = R2']



@pytest.mark.firmware
def test_the_immediate_flag_is_the_word_the_stock_function_reads():
    """0x60f3e2, on pid 1, writes a Level's target into its process's state (I3, the state's word 0), calls 0x17637c and, when
    that returns other than 0, copies the target into the gain the process runs (I5, the state's word 3). 0x17637c returns DM
    IMMEDIATE and nothing else, so CTRL_80 reads that word itself: 0x17637c is VISA, which ssim does not run."""
    import visa_dis
    text = lambda a, b: [i.text for i in visa_dis.disasm(image().sw, a, b)]
    assert text(0x17637c, 0x176384) == ['I12 = DM(M7,I6)', 'JUMP (M14,I12) (DB)', f'R0 = DM({IMMEDIATE:#x})', 'RFRAME']
    assert text(0x60f3eb, 0x60f400)[-4:] == ['I3 = DM(M5,I4)', 'IF SZ JUMP (PC, 0x60f454) (DB)',
                                             'R1 = BTGL R4 BY 0, R2 = DM(I5,M5)', 'R15 = DM(3,I4)']
    assert text(0x60f461, 0x60f47d) == ['R2 = DM(M6,I3)', 'R2 = LEFTZ R2, DM(I3,M5) = R0', 'F2 = ABS F0, I5 = R15',
                                        'IF SV JUMP (PC, 0x60f46f)', 'F2 = -F2', 'DM(I3,M5) = R2', 'CJUMP 0x17637c (DB)',
                                        'DM(I7,M7) = R2', 'DM(I7,M7) = 0x60f475', 'R2 = LEFTZ R0, I12 = DM(M7,I6)',
                                        'IF NOT SV R2 = DM(M5,I3)', 'IF NOT SV DM(M5,I5) = R2']
    assert int(re.search(r'\.equ IMMEDIATE,\s*(0x[0-9a-fA-F]+)', open(pu.ASM).read()).group(1), 16) == IMMEDIATE
    assert IMMEDIATE not in image().dm, 'no boot value: 0, so a Level glides, until the app sets it'

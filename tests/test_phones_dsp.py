"""The Phones block's DSP side (src/sharc/phones_block.asm, phones_send.asm) in ssim: the phones' gains get the Phones bus while the
mode is on, the writer learns its gain and clears the bus, the code word both the Phones block and USB monitoring ride in USB
Input Trim (K = U + 5 * H) split by the Level gain's control wrapper, which hands nothing else above 500 to the stock function
(USB In 3/4 Trim's K 30 with USB monitoring: tests/test_usb34_trim.py), the Phones kernel sends at Level (in HP Block only) and
passes at Dry Thru, and in Dry and Input USB out's writer (USB 5/6) and the ramped gain after the Input block fill the bus."""
import os
import random
import struct

import pytest

import patch_phones as pp
import patch_amp as pa
import ssim
from test_usb34_trim import asm_equ, c_return

G132, G133, GPATH = 0xb1000, 0xb1100, 0xb1200     # the phones' two gains' instances, and a block's in the path
W134, W135, KI = 0xb2000, 0xb2100, 0xb3000         # the phones' writers' instances (channel 0, 1), the kernel's
B3, B4, IO, T = 0xb8000, 0xb8100, 0xb9000, 0xb4000
UI, RI, JL, JR = 0xb5000, 0xb5100, 0xb6000, 0xb6100    # USB out's and a ramped gain's instances, the jacks' or Input's buffers
HP, DRY, INPUT = 2, 3, 4                                # H: Phones Monitor's HP Block, Dry and Input
DM, PM = 0xe7a00, 0xe5000
TR, STACK = 0xe4f00, 0xbff00                           # the framework's C call of the control function, the C stack
USB_ENV = {'HX_PHONES_BLOCK': '1', 'HX_USB_MONITOR': '1'}


class Dsp:
    def __init__(self, env=None):
        env = {} if env is None else env
        secs, self.S, kpm, kernel = pp.layout(DM, PM, env)
        ksecs, self.K = pa.sasm.assemble(kernel, 'phones_send.asm')
        tsecs, _ = pa.sasm.assemble(f'.section pm {TR:#x}\n    CJUMP {self.S["CTRL_80"]:#x} (DB);\n    DM(I7, M7) = R2;\n'
                                    '    DM(I7, M7) = PC;\n    RTS;\n', 'trampoline')
        self.log, self.rnd = [], random.Random(7)
        usb = pp.usb_monitoring(env)
        self.usb_mode = usb if usb else self.S['C_SINK']
        self.next_2aac = pp.usb_syms(env)['ENTRY_2AAC'] if usb else pp.USB_OUT_PROC
        self.sim = ssim.Sim(hle={self.S['ORIG_80']: self.stub('gain'), pp.PHONES_W_PROC: self.stub('writer'),
                                 self.S['ORIG_CTRL_80']: self.ctrl_stub, self.next_2aac: self.stub('usb'),
                                 pp.RAMP_PROC: self.stub('ramp')})
        self.sim.load(secs)
        self.sim.load(ksecs)
        self.sim.load(tsecs)
        self.sim.wr(W134, 0)
        self.sim.wr(W135, 1)

    def stub(self, tag):
        def f(sim):
            self.log.append((tag, [ssim.b2f(sim.rd(sim.get(0x11) + k)) for k in range(16)]))
            if sim.pcstk:
                sim.pc = sim.pcstk.pop()
                return True
            return False
        return f

    def ctrl_stub(self, sim):
        self.log.append(('ctrl', ssim.b2f(sim.rd(sim.R(8)))))
        return c_return(sim)

    def regs(self):
        return [self.sim.R(r) for r in range(16)], [self.sim.get(c) for c in range(0x13, 0x30)]

    def call(self, entry, R=None, **kw):
        sim = self.sim
        for c, v in kw.items():
            sim.set({'I0': 0x10, 'I1': 0x11, 'I2': 0x12}[c], v)
        for r in range(16):
            sim.setR(r, self.rnd.getrandbits(32))
        for r, v in (R or {}).items():
            sim.setR(r, v)
        sim.u[ssim.U_MODE1] |= 0x1000000
        before = self.regs()
        sim.call(entry, limit=100000)
        assert not sim.loops and not sim.pcstk
        if entry != self.S['CTRL_80']:
            assert self.regs() == before, 'a process wrapper keeps every register'

    def fill(self, buf, v):
        for k in range(16):
            self.sim.wr(buf + k, ssim.f2b(v + k / 100))

    def block(self, path_gain=False):
        """One block of the root graph as the unit runs it: (a path gain,) the phones' gains 132/133, then the writers 134/135."""
        self.log.clear()
        if path_gain:
            self.fill(B3, 0.75)
            self.call(self.S['ENTRY_80'], I0=GPATH, I1=B3, I2=B3)
        self.fill(B4, 0.5)
        self.call(self.S['ENTRY_80'], I0=G132, I1=B4, I2=B4)
        self.fill(B3, 0.25)
        self.call(self.S['ENTRY_80'], I0=G133, I1=B3, I2=B3)
        self.call(self.S['ENTRY_2AAB'], I0=W134, I1=B3)
        self.call(self.S['ENTRY_2AAB'], I0=W135, I1=B4)
        return [v for t, v in self.log if t == 'gain']

    def usb(self, ch, buf):
        self.sim.wr(UI, ch)
        self.call(self.S['ENTRY_2AAC'], I0=UI, I1=buf)

    def ramp(self, buf):
        self.call(self.S['ENTRY_2338'], I0=RI, I1=buf, I2=buf)

    def inputs(self, jacks, path_b, path_a):
        """The Input blocks as the root graph runs them, ahead of the phones' gains: path B's (member 0: USB 5, USB 6, then its
        ramped gains, right then left), two more ramped gains elsewhere (members 19, 24), then path A's (members 26, 27)."""
        for inp in (path_b, None, path_a):
            if inp is None:
                self.fill(JL, 9.0)
                self.ramp(JL)
                self.ramp(JL)
                continue
            self.fill(JL, jacks[0])
            self.usb(4, JL)
            self.fill(JR, jacks[1])
            self.usb(5, JR)
            self.fill(JR, inp[1])
            self.ramp(JR)
            self.fill(JL, inp[0])
            self.ramp(JL)

    def bus(self):
        return [round(ssim.b2f(self.sim.rd(self.S['PH_BUS'] + k)), 4) for k in (0, 16)]

    def ctrl(self, value, pid=1):
        """The control function on value, called as the framework calls it (a C call) -> (the value at R8 after it, PH_MODE, USB
        monitoring's mode word); self.log has ('ctrl', the value) when the stock function got it."""
        sim = self.sim
        sim.wr(T, ssim.f2b(value))
        for r in range(16):
            sim.setR(r, self.rnd.getrandbits(32))
        for m in (0x25, 0x2d):                                  # M5..M7, M13..M15 as the C runtime keeps them
            sim.u[m], sim.u[m + 1], sim.u[m + 2] = 0, 1, 0xffffffff
        sim.u[0x16] = sim.u[0x17] = STACK
        sim.setR(4, pid)
        sim.setR(8, T)
        sim.call(TR, limit=100000)
        assert not sim.loops and not sim.pcstk and (sim.u[0x16], sim.u[0x17]) == (STACK, STACK), 'the C frame back'
        return ssim.b2f(sim.rd(T)), sim.rd(self.S['PH_MODE']), sim.rd(self.usb_mode)

    def send(self, x, level, dry):
        self.sim.wr(KI + 5, ssim.f2b(level))
        self.sim.wr(KI + 6, ssim.f2b(dry))
        for k in range(16):
            self.sim.wr(IO + k, ssim.f2b(x[k]))
        self.call(self.K['CUSTOM_AMP_ENTRY'], I0=KI, I1=IO, I2=IO)
        return [ssim.b2f(self.sim.rd(IO + k)) for k in range(16)]


def close(a, b, tol=2e-4):
    return all(abs(p - q) < tol for p, q in zip(a, b))


def test_mode_off_the_gains_see_their_own_buffers_and_the_writer_learns_them():
    d = Dsp()
    assert [round(g[0], 4) for g in d.block()] == [0.5, 0.25]
    assert (d.sim.rd(d.S['PH_GAIN']), d.sim.rd(d.S['PH_GAIN'] + 1)) == (G133, G132)


@pytest.mark.parametrize('k, hp', ((5, 0), (10, 1)))
def test_the_phones_blocks_code_alone(k, hp):
    d = Dsp()
    assert d.ctrl(-3.0 + 1000 * k) == (pytest.approx(-3.0, abs=0.01), hp, 0)
    assert d.ctrl(-3.0)[:2] == (-3.0, hp), 'a plain trim keeps the mode'
    assert d.ctrl(2.5, pid=2)[0] == 2.5, 'another pid as it came'


@pytest.mark.parametrize('usb', range(4))
@pytest.mark.parametrize('hp', (0, 1))
def test_with_usb_monitoring_one_word_carries_both(usb, hp):
    d = Dsp(USB_ENV)
    trim, ph, um = d.ctrl(-12.5 + 1000 * (usb + 1 + 5 * (hp + 1)))
    assert (trim, ph, um) == (pytest.approx(-12.5, abs=0.01), hp, usb)


@pytest.mark.parametrize('usb', range(4))
def test_usb_monitorings_word_alone_leaves_the_phones_mode(usb):
    """A build with both before the Phones block's setting is read: K = U only sets USB monitoring's mode."""
    d = Dsp(USB_ENV)
    d.sim.wr(d.S['PH_MODE'], 1)
    assert d.ctrl(4.0 + 1000 * (usb + 1)) == (pytest.approx(4.0, abs=0.01), 1, usb)


@pytest.mark.parametrize('env', ({}, USB_ENV))
def test_above_500_beyond_the_codes_reaches_nothing(env):
    """K 25 on (K 30 only without USB monitoring, which alone sends it) is no code a build sends: the stock function would take
    it for a Level of thousands of dB, which its powf makes a gain of 0. Up to 500 every value is a Level, as it came."""
    d = Dsp(env)
    d.ctrl(-3.0 + 1000 * 12)            # U 2, H 2: both modes 1 (without USB monitoring, U in C_SINK)
    d.log.clear()
    for v in (25000.0, 29000.0, 31000.0, 1e9) + (() if env else (30000.0,)):
        assert d.ctrl(v) == (v, 1, 1)
    assert d.log == []
    assert d.ctrl(400.0) == (400.0, 1, 1) and d.log == [('ctrl', 400.0)]


def test_without_usb_monitoring_every_k_is_read_as_the_contract_says():
    """The Phones block alone (K 30 goes to c_ret, USB monitoring's mode to C_SINK): K 1..24 splits as U + 5 * H, U into C_SINK
    and H into PH_MODE when not 0, and the stock function gets the dB alone; every K above 24, K 30 among them, reaches nothing."""
    d = Dsp()
    k_max = asm_equ(pp.WRAP_ASM, 'K_MAX')
    assert k_max == 24
    n = 0
    for k in range(1, 41):
        for db in (-60.0, -12.5, 0.0, 18.0):
            v = ssim.b2f(ssim.f2b(1000.0 * k + db))
            d.ctrl(-3.0 + 1000 * 12)            # U 2, H 2: both modes 1
            d.log.clear()
            got, ph, um = d.ctrl(v)
            if k <= k_max:
                h, u = divmod(k, 5)
                assert (got, ph, um) == (pytest.approx(db, abs=0.01), h - 1 if h else 1, u - 1 if u else 1), (k, db)
                assert d.log == [('ctrl', got)], (k, db)
            else:
                assert (got, ph, um) == (v, 1, 1) and d.log == [], (k, db)
            n += 1
    assert n == 160


@pytest.mark.parametrize('usb', range(5))
@pytest.mark.parametrize('h', (1, HP, DRY, INPUT))
def test_every_phones_mode_beside_every_usb_mode(usb, h):
    d = Dsp(USB_ENV)
    assert d.ctrl(-1.5 + 1000 * (usb + 5 * h)) == (pytest.approx(-1.5, abs=0.01), h - 1, usb - 1 if usb else 0)


@pytest.mark.parametrize('level, dry', ((-6.0, 0.0), (0.0, -60.0)))
def test_the_kernel_sends_at_level_and_the_phones_gains_take_it(level, dry):
    d = Dsp()
    d.block()                       # the writers learn the phones' gains
    d.ctrl(1000 * 10)
    x = [d.rnd.uniform(-1, 1) for _ in range(16)]
    y = d.send(x, level, dry)
    g, dr = 10 ** (level / 20), (10 ** (dry / 20) if dry > -59.9 else 0)
    assert close(y, [dr * v for v in x])
    bus = [ssim.b2f(d.sim.rd(d.S['PH_BUS'] + k)) for k in range(32)]
    assert close(bus[:16], [g * v for v in x]) and close(bus[16:], [g * v for v in x])
    gains = d.block(path_gain=True)
    assert round(gains[0][0], 4) == 0.75, 'a path gain on the same buffer keeps its own audio'
    assert close(gains[1], [g * v for v in x]) and close(gains[2], [g * v for v in x])
    assert all(d.sim.rd(d.S['PH_BUS'] + k) == 0 for k in range(32)), 'the bus taken, and emptied'


def test_the_units_order_the_blocks_run_after_the_writers():
    """[verified on unit, test14/15]: the blocks run after the writers, so the next block's phones gains get what they sent, once."""
    d = Dsp()
    d.ctrl(1000 * 10)
    d.block()
    x = [d.rnd.uniform(-1, 1) for _ in range(16)]
    d.send(x, 0.0, 0.0)
    gains = d.block()
    assert close(gains[0], x) and close(gains[1], x)
    assert all(abs(a) < 2e-4 for a in d.block()[0]), 'taken once'


def test_mode_off_again_the_phones_get_their_stock_input():
    d = Dsp()
    d.ctrl(1000 * 10)
    d.ctrl(1.0 + 1000 * 5)
    assert d.sim.rd(d.S['PH_MODE']) == 0
    assert [round(g[0], 4) for g in d.block()] == [0.5, 0.25]


@pytest.mark.parametrize('env', [{}, USB_ENV])
def test_the_writer_calls_the_stock_writer_with_or_without_usb_monitoring(env):
    assert pp.layout(DM, PM, env)[1]['ORIG_2AAB'] == pp.PHONES_W_PROC


@pytest.mark.parametrize('env', [{}, USB_ENV])
def test_dry_the_phones_get_the_jacks_as_usb_5_and_6_have_them(env):
    d = Dsp(env)
    d.block()
    d.ctrl(1000 * 5 * DRY)
    d.inputs((0.125, 0.375), (0.5, 0.625), (0.25, 0.875))
    assert d.bus() == [0.125, 0.375]
    gains = d.block()
    assert [round(g[0], 4) for g in gains] == [0.375, 0.125], 'gain 132 is the right channel, 133 the left'


@pytest.mark.parametrize('env', [{}, USB_ENV])
def test_input_the_phones_get_path_as_input_block_after_its_gate(env):
    d = Dsp(env)
    d.block()
    d.ctrl(1000 * 5 * INPUT)
    d.inputs((0.125, 0.375), (0.5, 0.625), (0.25, 0.875))
    assert d.bus() == [0.25, 0.875], 'path A\'s Input runs last'
    assert [round(g[0], 4) for g in d.block()] == [0.875, 0.25]


@pytest.mark.parametrize('h', (1, HP))
def test_other_modes_take_neither(h):
    d = Dsp()
    d.ctrl(1000 * 5 * h)
    d.inputs((0.125, 0.375), (0.5, 0.625), (0.25, 0.875))
    assert d.bus() == [0.0, 0.0]


@pytest.mark.parametrize('env', [{}, USB_ENV])
@pytest.mark.parametrize('h, sends', ((1, False), (HP, True), (DRY, False), (INPUT, False)))
def test_the_kernel_sends_to_the_bus_in_hp_block_only(env, h, sends):
    """Dry and Input fill the bus in the Input blocks, before the path's blocks run: a Phones block in the path (after a drive) added
    its send on top of the dry guitar [verified on unit, 2026-12-07]. Now it sends nowhere but in HP Block; Dry Thru passes in every
    mode."""
    d = Dsp(env)
    d.block()
    d.ctrl(1000 * 5 * h)
    d.inputs((0.125, 0.375), (0.5, 0.625), (0.25, 0.875))
    before = [ssim.b2f(d.sim.rd(d.S['PH_BUS'] + k)) for k in range(32)]
    x = [d.rnd.uniform(-1, 1) for _ in range(16)]
    assert close(d.send(x, -6.0, 0.0), x)
    g = 10 ** (-6.0 / 20) if sends else 0.0
    assert close([ssim.b2f(d.sim.rd(d.S['PH_BUS'] + k)) for k in range(32)], [b + g * x[k % 16] for k, b in enumerate(before)])


@pytest.mark.parametrize('env', [{}, USB_ENV])
@pytest.mark.parametrize('h, want', ((DRY, [0.375, 0.125]), (INPUT, [0.875, 0.25])))
def test_dry_and_input_a_phones_block_in_the_path_leaves_the_phones_alone(env, h, want):
    d = Dsp(env)
    d.block()
    d.ctrl(1000 * 5 * h)
    d.inputs((0.125, 0.375), (0.5, 0.625), (0.25, 0.875))
    d.send([0.5] * 16, 0.0, 0.0)
    assert [round(g[0], 4) for g in d.block()] == want


def test_only_usb_5_and_6_are_the_jacks():
    d = Dsp()
    d.ctrl(1000 * 5 * DRY)
    for ch in (0, 1, 2, 3, 6, 7):
        d.fill(JL, 0.5)
        d.usb(ch, JL)
    assert d.bus() == [0.0, 0.0] and d.sim.rd(d.S['P_ARM']) == 0


def test_the_ramped_gain_takes_two_calls_after_usb_6_only():
    d = Dsp()
    d.ctrl(1000 * 5 * INPUT)
    d.fill(JL, 0.5)
    d.ramp(JL)
    assert d.bus() == [0.0, 0.0], 'unarmed: stock'
    d.fill(JL, 0.25)
    d.usb(4, JL)
    assert d.sim.rd(d.S['P_ARM']) == 0, 'USB 5 does not arm'
    d.usb(5, JL)
    for v in (0.375, 0.625, 0.875):
        d.fill(JR, v)
        d.ramp(JR)
    assert d.bus() == [0.625, 0.375] and d.sim.rd(d.S['P_ARM']) == 0


@pytest.mark.parametrize('env', [{}, USB_ENV])
def test_the_wrappers_go_on_with_what_they_got(env):
    """USB out's to main_send.asm's wrapper with USB monitoring, else to the stock writer; the ramped gain to its stock code; each
    with its own input."""
    d = Dsp(env)
    d.ctrl(1000 * 5 * INPUT)
    d.log.clear()
    d.fill(JL, 0.5)
    for ch in (5, 4, 2):
        d.usb(ch, JL)
    for _ in range(3):
        d.ramp(JL)
    assert [(t, round(v[0], 4)) for t, v in d.log] == [('usb', 0.5)] * 3 + [('ramp', 0.5)] * 3
    asm = pp.wrap_asm(DM, PM, env)
    assert ('JUMP ORIG_2AAC;' in asm) == (not env)


# ---- the stock app graph Dry and Input rely on

@pytest.mark.firmware
def test_the_input_blocks_taps_in_the_stock_app():
    """Path A's and path B's Input blocks run first in the root graph, each followed by a 0x600008 (two ramped gains on its
    output, the right buffer first); USB out's channels 4 and 5 run only inside them; no ramped gain runs inside them."""
    stock = os.environ.get('HX_STOMP_HXF')
    if not stock:
        pytest.skip('HX_STOMP_HXF is not set')
    data = pa.load_l6ia_from_any(stock)[0]
    e4 = pa.get_entry_swapped(data, 4)
    w4 = struct.unpack('<%dI' % (len(e4) // 4), e4)
    b0 = pa.entry4_blob.blob(w4, 0)
    n, at = b0[0xa], b0[0xb]
    root = [b0[at + 20 * k: at + 20 * k + 20] for k in range(n)]
    kind = [m[6] for m in root]
    inputs = [k for k, t in enumerate(kind) if t == 0x600000]
    assert inputs == [0, 26] and all(kind[k + 1] == 0x600008 for k in inputs)
    assert max(inputs) < kind.index(pp.GAIN) and kind.index(0x2aab) > kind.index(pp.GAIN)
    info = pa.parse_entry3_full(pa.get_entry_swapped(data, 3))
    app = info['models'][0]
    b = pa.entry4_blob.blob(w4, app['blob_index'])
    pm = b[b[6]: b[6] + b[7]]
    nodes = [pm[pm[0] + 10 * k: pm[0] + 10 * k + 10] for k in range(pm[18])]
    ct = [pm[pm[4] + 4 * k: pm[4] + 4 * k + 4] for k in range(pm[20])]
    dt = [pm[pm[6] + 4 * k: pm[6] + 4 * k + 4] for k in range(pm[21])]

    def writes(name):
        slot, = [p['slot'] for p in app['params'] if p['name'] == name]
        node, = [r[0] for r in dt if r[2] == slot]
        out = set()
        for to in [r[1] for r in ct if r[0] == node]:
            p, pid = pm[nodes[to][0]: nodes[to][0] + 2]
            out.add((tuple(b[p + 1: p + 1 + b[p]]), pid))
        return out
    assert writes('inputSelect.0') == {((27,), 4)} and writes('inputSelect.1') == {((1,), 4)}, 'slot k is member k - 1: A is 26'
    mute = pa.entry4_blob.parse_composite(b0, 0x600008)['members']
    assert [(m['type_id'], b0[m['in_off']]) for m in mute if m['flags'] == 0] == [(pp.RAMP, 1), (pp.RAMP, 0)]
    inp = pa.entry4_blob.parse_composite(b0, 0x600000)['members']
    usb = [(k, m['init_params']) for k, m in enumerate(inp) if m['type_id'] == pp.USB_OUT]
    assert usb == [(12, [(1, 4)]), (18, [(1, 5)])] and not [m for m in inp if m['type_id'] == pp.RAMP]
    elsewhere = [c for c in range(0x600001, 0x600000 + b0[0xf])
                 if any(m['type_id'] == pp.USB_OUT for m in pa.entry4_blob.parse_composite(b0, c)['members'])]
    root_usb = [b0[m[12] + 1] for m in root if m[6] == pp.USB_OUT]
    assert not elsewhere and sorted(root_usb) == [0, 1, 2, 3, 6, 7], 'channels 4 and 5 only in the Input block'

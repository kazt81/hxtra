"""The Adaptive Gate block (tools/patch_adaptive_gate.py, src/sharc/adaptive_gate.asm): the kernel in ssim against the stock Noise
Gate's law and the level law, the capture it reads (Input Sidechain's or its own copy), the model, the registry and its place among
build.py's steps."""
import math
import os
import random
import re
import struct
from pathlib import Path

import numpy as np
import pytest

import block3
import kit_patch_amp as kit
import l6ia
import patch_adaptive_gate as ag
import patch_diblend
import patch_sidechain as sc
import sasm
import ssim
from features import adaptive_gate
from test_gate import stock_l6ia, table1

ROOT = Path(__file__).resolve().parent.parent
FS, BLOCK = 48000, 16
SEQ, ARM, CAP = 0x6000, 0x6001, 0x6010          # a stand-in for Input Sidechain's capture
INST, PMI, IN, OUT = 0x8000, 0x8800, 0x7000, 0x7100
JACK, METER, SEEN = 0x90400, 0x90500, 0x6f00     # stand-ins for the stock jack reader and meter, and what they note
ATT = np.float32(struct.unpack('<f', struct.pack('<I', 0x3f7f62b7))[0])
K20 = math.log2(10) / 20
S_SEEN, S_ENV, S_EJ, S_L, S_R, S_MEAS, S_WARM = 17, 18, 19, 23, 24, 25, 26


def f2u(x):
    return struct.unpack('<I', struct.pack('<f', float(x)))[0]


def u2f(u):
    return struct.unpack('<f', struct.pack('<I', u & 0xffffffff))[0]


@pytest.fixture(autouse=True)
def recips_hw(monkeypatch):
    monkeypatch.setattr(ssim, 'RECIPS_HW', True)


class Kernel:
    """adaptive_gate.asm in ssim, one instance; shared: it reads the stand-in capture, else its own copy of the capture routines
    with stand-ins for what they hand on to."""

    def __init__(self, shared=True, **knobs):
        self.shared = shared
        if shared:
            src = ag.dsp_asm(0, 0x90000, {'SC_SEQ': SEQ, 'SC_CAP': CAP, 'SC_ARM': ARM})
        else:
            src = ag.dsp_asm(0x6100, 0x90000, nxt={sc.JACK: JACK, sc.METER: METER})
            src += f"""
.section pm {JACK:#x}
    R0 = 0x555;
    DM({SEEN:#x}) = R0;
    RTS;
.section pm {METER:#x}
    R0 = I1;
    DM({SEEN + 1:#x}) = R0;
    RTS;
"""
        secs, self.S = sasm.assemble(src, 'adaptive_gate_test')
        self.seq_at = self.S['SC_SEQ'] if not shared else SEQ
        self.cap_at = self.S['SC_CAP'] if not shared else CAP
        self.sim = ssim.Sim()
        self.sim.load(secs)
        self.rnd = random.Random(5)
        self.n = []
        self.knobs(**knobs)

    def knobs(self, ts=-48., tw=-72., follow=1., decay=0.1, level=0., input_sc=1):
        for pid, v in ((5, ts), (6, tw), (7, follow), (8, decay), (9, level)):
            self.sim.wr(INST + pid, f2u(v))
        self.sim.wr(INST + 10, input_sc)

    def regs(self):
        s = self.sim
        return ([s.R(r) for r in range(16)], [s.get(c) for c in range(0x13, 0x30)], [s.get(c) for c in (0x34, 0x35, 0x36)],
                s.u[ssim.U_MODE1])

    def call(self, entry, **kw):
        s = self.sim
        for c, v in kw.items():
            s.set({'I0': 0x10, 'I1': 0x11, 'I2': 0x12, 'I8': 0x18}[c], v)
        for r in range(16):
            s.setR(r, self.rnd.getrandbits(32))
        for c in (0x34, 0x35, 0x36):
            s.set(c, self.rnd.getrandbits(16))
        s.u[ssim.U_MODE1] |= 0x1000000
        before = self.regs()
        self.n.append(s.call(entry, limit=100000))
        assert not s.loops and not s.pcstk
        assert self.regs() == before, 'the kernel keeps every register and MODE1'

    def block(self, sig, cap=None):
        """One call on 16 samples sig; cap: a new capture of the Input jack (16 samples) before it, else the capture stays."""
        s = self.sim
        if cap is not None:
            s.wr(self.seq_at, s.rd(self.seq_at) + 1)
            for k in range(BLOCK):
                s.wr(self.cap_at + k, f2u(cap[k]))
        for k in range(BLOCK):
            s.wr(IN + k, f2u(sig[k]))
        self.call(self.S['CUSTOM_AMP_ENTRY'], I0=INST, I1=IN, I2=OUT, I8=PMI)
        return np.array([u2f(s.rd(OUT + k)) for k in range(BLOCK)], np.float32)

    def run(self, sig, cap, fresh=None):
        out = np.zeros(len(sig) // BLOCK * BLOCK, np.float32)
        for b in range(len(out) // BLOCK):
            c = cap[b * BLOCK:(b + 1) * BLOCK] if cap is not None and (fresh is None or fresh[b]) else None
            out[b * BLOCK:(b + 1) * BLOCK] = self.block(sig[b * BLOCK:(b + 1) * BLOCK], c)
        return out

    def f(self, word):
        return u2f(self.sim.rd(INST + word))

    def i(self, word):
        return self.sim.rd(INST + word)


def zz(x):
    x = np.float32(x)
    return np.float32(0) if abs(x) < np.float32(1.1754944e-38) else x


def stock_gate(sig, key, thr, decay, level=0.):
    """The stock Noise Gate in float32, its core 0x2720 then its Level 0x80, with the stock control functions' words (1/T as powf,
    r as expf, the Level's target): the models ssim runs the stock code to exactly."""
    invt = np.float32(10 ** (-thr / 20))
    r = np.float32(math.exp(-2 * math.pi / FS / decay))
    tgt = np.float32(10 ** (level / 20))
    c = np.float32(tgt - ATT * tgt)
    env, g = np.float32(0), np.float32(0)
    out = np.zeros(len(sig), np.float32)
    for b in range(len(sig) // BLOCK):
        f9 = np.float32(ATT * g)
        for n in range(b * BLOCK, (b + 1) * BLOCK):
            x = min(zz(env * invt), np.float32(1))
            gate = zz(zz(np.float32(2) * x) - zz(x * x))
            out[n] = zz(zz(zz(np.float32(sig[n]) * gate)) * g)
            f9n = np.float32(ATT * g)
            g = np.float32(f9 + c)
            f9 = f9n
            a = zz(abs(np.float32(key[n])))
            d = zz(env - a)
            p = zz(d * r)
            if np.signbit(p):
                p = zz(d * ATT)
            env = zz(p + a)
    return out


def notes(seconds, amps, f0=110., seed=3):
    """A plucked note every 0.5 s at the amplitudes amps (one a second), and noise 70 dB under 1.0 between; silent for the first
    block, which the kernel's first call keys from its input whatever the capture."""
    t = np.arange(int(seconds * FS)) / FS
    a = np.asarray(amps, float)[np.minimum((t // 1).astype(int), len(amps) - 1)]
    rng = np.random.default_rng(seed)
    x = (a * np.sin(2 * np.pi * f0 * t) * np.exp(-(t % 0.5) * 6) + 3e-4 * rng.standard_normal(len(t))).astype(np.float32)
    x[:BLOCK] = 0
    return x


def desk_level(jack, decay=0.1, ts=-48., tw=-72.):
    """Per block from the second (the kernel's first call reads no capture): the level, the reference and the threshold of the level
    law (local/adaptive-gate/desk/level.py with tau 1 s, target 'onset', gate 'weak', ref 'ac' at -30 dBFS, warm_s 1), in double."""
    r = math.exp(-2 * math.pi / FS / decay)
    env, e = np.empty(len(jack)), 0.
    for n, k in enumerate(np.abs(jack).tolist()):
        env[n] = e
        e = k + (float(ATT) if e < k else r) * (e - k)
    a = 1 - math.exp(-BLOCK / FS)
    D, N, since, L, R, warm = -200., -200., 10 ** 9, None, -30., 0
    out = []
    for b in range(1, len(jack) // BLOCK):
        P = 20 * math.log10(max(float(np.abs(jack[b * BLOCK:(b + 1) * BLOCK]).max()), 1e-12))
        if P >= D + 3:
            N, since = P, 0
        elif since < 90:
            N = max(N, P)
        since += 1
        D = max(D - 0.01, P)
        if 20 * math.log10(max(env[b * BLOCK], 1e-12)) >= tw:
            if L is None:
                L, warm = N, 3000
            elif warm > 0:
                warm -= 1
                L = N if N > L else L + a * (N - L)
            else:
                L += a * (N - L)
            R = max(R, L)
        if L is None:
            teff = ts
        else:
            u = min(max(R - L, 0.) / (ts - tw), 1.)
            teff = tw + (ts - tw) * (1 - (3 * u * u - 2 * u ** 3))
        out.append((L, R, teff))
    return out


# ---- the kernel, in ssim

def test_follow_0_is_the_stock_noise_gate():
    sig = notes(0.25, [0.3], seed=1)
    key = notes(0.25, [0.02], seed=2)
    k = Kernel(follow=0., decay=0.25, level=-6.)
    got = k.run(sig, key)
    want = stock_gate(sig, key, -48., 0.25, -6.)
    assert np.abs(got - want).max() < 1e-6 and np.abs(want).max() > 0.1
    assert max(k.n) < 800


def test_input_sc_off_keys_from_the_block_input():
    sig = notes(0.2, [0.3], seed=1)
    key = notes(0.2, [0.02], seed=2)
    k = Kernel(follow=0., input_sc=0)
    assert np.abs(k.run(sig, key) - stock_gate(sig, sig, -48., 0.1)).max() < 1e-6


def test_a_stale_capture_keys_from_the_input_and_holds_the_level():
    sig = notes(0.2, [0.3], seed=1)
    key = notes(0.2, [0.02], seed=2)
    k = Kernel(follow=0.)
    k.run(sig, None)
    assert np.abs(k.run(sig, None) - stock_gate(np.tile(sig, 2), np.tile(sig, 2), -48., 0.1)[len(sig):]).max() < 1e-6
    assert k.i(S_MEAS) == 0 and k.f(S_EJ) == 0.0
    k.run(sig[:BLOCK * 200], key)
    level = k.f(S_L)
    assert k.i(S_MEAS) == 1
    k.run(sig, None)
    assert k.f(S_L) == level


def test_the_first_call_reads_no_capture_from_before_the_block():
    k = Kernel()
    k.sim.wr(SEQ, 41)
    for i in range(BLOCK):
        k.sim.wr(CAP + i, f2u(0.5))
    k.block(np.zeros(BLOCK, np.float32))
    assert k.i(S_SEEN) == 41 and k.f(S_EJ) == 0.0
    assert k.f(20) == -200.0 and k.f(S_R) == -30.0


def test_it_disarms_a_leftover_arm():
    k = Kernel()
    k.sim.wr(ARM, 1)
    k.block(np.zeros(BLOCK, np.float32), np.zeros(BLOCK, np.float32))
    assert k.sim.rd(ARM) == 0


def test_the_level_and_threshold_follow_the_level_law():
    """Full volume for 1 s, then the volume down 20 dB: the level, the reference and the threshold, against the law in double."""
    jack = notes(2.5, [0.05, 0.005, 0.005], seed=4)
    sig = (jack * 20).astype(np.float32)
    k = Kernel()
    want = desk_level(jack)
    worst = 0.
    for b in range(len(jack) // BLOCK):
        k.block(sig[b * BLOCK:(b + 1) * BLOCK], jack[b * BLOCK:(b + 1) * BLOCK])
        if b and want[b - 1][0] is not None:
            worst = max(worst, abs(k.f(S_L) - want[b - 1][0]), abs(k.f(S_R) - want[b - 1][1]))
    L, R, teff = want[-1]
    assert worst < 0.005
    assert R == pytest.approx(-26.0, abs=0.3) and L < R - 10
    assert -72 < teff < -55, 'the volume down 20 dB moves the threshold toward Low Thresh'


def test_its_gain_is_the_stock_law_at_the_laws_threshold():
    """The output over 1.5 s against the stock core in double at the level law's threshold, block by block."""
    jack = notes(1.5, [0.05, 0.005], seed=6)
    sig = (jack * 20).astype(np.float32)
    k = Kernel(level=0.)
    got = k.run(sig, jack)
    teff = [-48.] + [t for _, _, t in desk_level(jack)]
    r = math.exp(-2 * math.pi / FS / 0.1)
    env, g, f9 = 0., 0., 0.
    want = np.zeros(len(got))
    for b in range(len(got) // BLOCK):
        invt = 10 ** (-teff[b] / 20)
        f9 = float(ATT) * g
        for n in range(b * BLOCK, (b + 1) * BLOCK):
            x = min(env * invt, 1.)
            want[n] = sig[n] * (2 * x - x * x) * g
            f9n = float(ATT) * g
            g = f9 + (1 - float(ATT))
            f9 = f9n
            a = abs(float(jack[n]))
            env = a + (float(ATT) if env < a else r) * (env - a)
    late = slice(FS // 5, len(got))
    assert np.abs(got[late] - want[late]).max() < 1e-4


def test_low_thresh_at_or_over_threshold_leaves_threshold():
    jack = notes(1.2, [0.05, 0.005], seed=7)
    sig = (jack * 20).astype(np.float32)
    k = Kernel(ts=-60., tw=-50.)
    got = k.run(sig, jack)
    want = stock_gate(sig, jack, -60., 0.1)
    assert k.i(S_MEAS) == 1
    assert np.abs(got[BLOCK:] - want[BLOCK:]).max() < 1e-5


def test_a_bad_decay_word_is_held_to_its_bottom():
    jack = notes(0.1, [0.05], seed=8)
    k = Kernel(follow=0., decay=0.)
    assert np.abs(k.run(jack, jack)[BLOCK:] - stock_gate(jack, jack, -48., 0.01)[BLOCK:]).max() < 1e-5


def test_its_own_capture_is_input_sidechains():
    """Without HX_GATE_SC: the jack reader arms, the next two meters leave (L + R) / 2 and count it, and each hands on."""
    k = Kernel(shared=False)
    left = np.linspace(-0.5, 0.5, BLOCK).astype(np.float32)
    right = np.linspace(0.25, -0.25, BLOCK).astype(np.float32)
    mbuf = 0x7200
    k.sim.wr(SEEN, 0)
    k.sim.call(k.S['ENTRY_2A94'])
    assert k.sim.rd(SEEN) == 0x555 and k.sim.rd(k.S['SC_ARM']) == 2
    for side in (left, right):
        for i in range(BLOCK):
            k.sim.wr(mbuf + i, f2u(side[i]))
        k.sim.u[0x11] = mbuf
        k.sim.call(k.S['ENTRY_2390'])
        assert k.sim.rd(SEEN + 1) == mbuf
    cap = [u2f(k.sim.rd(k.S['SC_CAP'] + i)) for i in range(BLOCK)]
    assert cap == pytest.approx(((left + right) / 2).tolist(), abs=1e-7)
    assert k.sim.rd(k.S['SC_SEQ']) == 1 and k.sim.rd(k.S['SC_ARM']) == 0
    k.block(np.zeros(BLOCK, np.float32))
    k.sim.call(k.S['ENTRY_2A94'])
    for side in (left, right):
        k.sim.u[0x11] = mbuf
        k.sim.call(k.S['ENTRY_2390'])
    k.block(np.full(BLOCK, 0.1, np.float32))
    assert k.f(S_EJ) > 0


def test_the_params_are_the_noise_gates_and_its_own():
    p = {x['name']: x for x in ag.gate_params()}
    assert [x['name'] for x in ag.gate_params()] == ['Threshold', 'LowThresh', 'Follow', 'Decay', 'Level', 'InputSidechain']
    assert [x['pid'] for x in ag.gate_params()] == [5, 6, 7, 8, 9, 10]
    assert [x['slot'] for x in ag.gate_params()] == [1, 2, 3, 4, 5, 6]
    assert p['InputSidechain']['default_word'] == 1 and p['InputSidechain']['type'] == 1
    assert u2f(p['LowThresh']['default_word']) == -72.0 and u2f(p['Follow']['default_word']) == 0.0


def test_block3_counts_it_smaller_beside_input_sidechain():
    own, beside = ag.dsp_size(), ag.dsp_size(True)
    assert beside[0] == 0 and own[0] == 27 and own[1] > beside[1]
    assert block3.BESIDE[ag.FLAG] == sc.FLAG
    assert block3.FEATURES[-1] == (ag.FLAG, 'patch_adaptive_gate')


# ---- the model and the registry, on the stock image

@pytest.mark.firmware
@pytest.mark.parametrize('env', [{}, {'HX_GATE_SC': '1'}], ids=['own capture', 'input sidechain'])
def test_the_model_and_its_kernel(env):
    l6 = stock_l6ia()
    out, info = ag.add_adaptive_gate(l6, env=env, log=lambda *a: None)
    e3 = kit.get_entry_swapped(out, 3)
    full = kit.parse_entry3_full(e3)
    m = kit.find_model(full, ag.NAME)
    ng = kit.find_model(full, ag.CLONE)
    assert [p['name'] for p in m['params']] == [p['name'] for p in ag.gate_params()]
    mine = {p['name']: p for p in m['params']}
    for p in ng['params']:
        assert {k: mine[p['name']][k] for k in ('type', 'min', 'max', 'default', 'meta')} == \
               {k: p[k] for k in ('type', 'min', 'max', 'default', 'meta')}, p['name']
    assert mine['InputSidechain']['meta'] == sc.META and f2u(mine['InputSidechain']['default']) == 1, 'On, as stock bools'
    stock = kit.parse_entry3_full(kit.get_entry_swapped(l6, 3))
    drop = lambda ps: [{k: v for k, v in p.items() if k != 'off'} for p in ps]
    assert drop(kit.find_model(stock, ag.CLONE)['params']) == drop(ng['params']), 'the stock Noise Gate keeps its knobs'
    assert table1(out)[m['words'][2]] == (768, ag.DSP_COST)

    e = l6ia.parse(out)[2]
    e2 = bytes(out[e['payload_off']:e['payload_off'] + e['payload_len']])
    addr, row = patch_diblend.registry_row(e2, ag.PRIM[0])
    assert addr == ag.PRIM[1] and row == [ag.PRIM[0], *ag.REGISTRY, info['entry'], 0x91, 0x0d]
    dm, pm = block3.place(ag.FLAG, env)
    assert info['entry'] == pm
    for p, stock_proc in ((sc.JACK, sc.JACK_ORIG), (sc.METER, sc.METER_ORIG)):
        _, row = patch_diblend.registry_row(e2, p)
        if env:
            assert row[5] == stock_proc, 'beside Input Sidechain, patch_sidechain wraps the stock rows'
        else:
            assert row[5] != stock_proc
    if env:
        _, syms = sasm.assemble(sc.dsp_asm(*block3.place(sc.FLAG, env)), 'gate_sidechain.asm')
        assert ag.shared_capture(env) == {k: syms[k] for k in ag.SHARED}


@pytest.mark.firmware
def test_di_blend_and_the_io_meters_hand_the_meter_on_to_its_own_capture(monkeypatch):
    import patch_iometer
    for k in (ag.FLAG, patch_diblend.FLAG, patch_iometer.FLAG):
        monkeypatch.setenv(k, '1')
    monkeypatch.setenv(block3.VAR, '0')
    monkeypatch.delenv(sc.FLAG, raising=False)

    def proc(img, p):
        e = l6ia.parse(img)[2]
        return patch_diblend.registry_row(bytes(img[e['payload_off']:e['payload_off'] + e['payload_len']]), p)[1][5]

    out, _ = ag.add_adaptive_gate(stock_l6ia(), env=os.environ, log=lambda *a: None)
    mine = {p: proc(out, p) for p in ag.CAPTURE}
    said = []
    out = patch_iometer.patch_dsp(patch_diblend.patch_dsp(out, log=said.append), log=said.append)
    hands = [re.search(r'0x2390 now enters (0x[0-9a-f]+), which hands on to (0x[0-9a-f]+)', s) for s in said]
    (di, di_next), (io, io_next) = [(int(m[1], 16), int(m[2], 16)) for m in hands if m]
    assert di_next == mine[sc.METER] and io_next == di and proc(out, sc.METER) == io
    assert proc(out, sc.JACK) == mine[sc.JACK]


@pytest.mark.firmware
def test_it_will_not_go_in_twice():
    out, _ = ag.add_adaptive_gate(stock_l6ia(), env={}, log=lambda *a: None)
    with pytest.raises(SystemExit):
        ag.add_adaptive_gate(out, env={}, log=lambda *a: None)


# ---- the build

def test_build_runs_it_after_hold_sustain_and_before_the_midi_block():
    src = (ROOT / 'build.py').read_text()
    at = {k: src.index(f'os.environ.get("{k}")') for k in ('HX_HOLD_SUSTAIN', ag.FLAG, 'HX_MIDI_BLOCK')}
    assert at['HX_HOLD_SUSTAIN'] < at[ag.FLAG] < at['HX_MIDI_BLOCK']
    js = (ROOT / 'web' / 'firmware-worker.js').read_text()
    at = {k: js.index(f'flags.indexOf("{k}")') for k in ('HX_HOLD_SUSTAIN', ag.FLAG, 'HX_MIDI_BLOCK')}
    assert at['HX_HOLD_SUSTAIN'] < at[ag.FLAG] < at['HX_MIDI_BLOCK']


def test_the_feature():
    assert adaptive_gate.FLAG == ag.FLAG and adaptive_gate.WEB == 'dsp' and ag.PRESET_ID == 768
    assert not getattr(adaptive_gate, 'XL_PORTED', False)

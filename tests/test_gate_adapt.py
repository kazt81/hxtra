"""Adapt on the Noise Gate block: src/sharc/gate_adapt.asm in ssim around a stand-in gate core (the unit's RECIPS) and around the
stock core, both knobs and their writers (tools/patch_gate_adapt.py), its place in Block 3 and the registry, its place among
build.py's steps, and its feature (tools/features/gate_adapt.py)."""
import hashlib
import math
import os
import re
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

import block3
import features
import m4cache
import patch_amp as pa
import patch_gate_adapt as ga
import patch_sidechain as sc
import sasm
import ssim
from features import gate_adapt, gate_sidechain
from test_gate import DEFAULT_E3, QUIET, build_steps, entries, ldr_blocks, stock_l6ia, table1, ui_counts
from test_gate_sc import pmap, writes

ROOT = Path(__file__).resolve().parent.parent
f32 = np.float32
f2u = lambda x: struct.unpack('<I', struct.pack('<f', x))[0]
u2f = lambda u: struct.unpack('<f', struct.pack('<I', u & 0xffffffff))[0]
FALL = f32(u2f(0x3F7F6945))


@pytest.fixture(autouse=True)
def unit_recips(monkeypatch):
    monkeypatch.setattr(ssim, 'RECIPS_HW', True)


# ---- the DSP code, in ssim

CORE, CTRL, JACK, METER = 0x90100, 0x90300, 0x90400, 0x90500    # stand-ins: core, control function, jack reader, meter
MBUF = 0x7200                           # a meter's input at I1
SIG, OUT, SEEN = 0x7000, 0x7100, 0x6f10  # a core's [signal, key] at I1, its I2, what the stand-in saw
STATE = 0x6800                          # a core's DM state at I0; PM(0, I8), its envelope, at STATE + 0x80
U_KNOB = f32(10 ** (54 / 20))           # the Threshold knob's -54 dB, as the stock control function writes it (1 / threshold)


def dsp(asm=None):
    """(sim, symbols) of gate_adapt.asm with a stand-in core that notes what it got (I1, DM(0, I0), env) and writes the key to I2,
    and writes DM(0, I0) when SEEN + 3 holds a value (the control function during the block)."""
    src = asm or ga.dsp_asm(0xe7a00, 0xe5200)
    for k, v in (('ORIG', CORE), ('ORIG_CTRL_2720', CTRL), ('ORIG_2A94', JACK), ('ORIG_2390', METER)):
        src, n = re.subn(r'(\.equ %s,\s*)0x[0-9a-fA-F]+' % k, r'\g<1>%#x' % v, src)
        assert n == 1, k
    ret = '    I12 = DM(M7, I6);\n    JUMP (M14, I12) (DB);\n    NOP;\n    RFRAME;'
    assert ret in src
    src = src.replace(ret, '    RTS;')
    src += f"""
.section dm 0x6f00
FAKE_CTRL: .space 3
.section pm {CORE:#x}
    R3 = I1;
    DM({SEEN:#x}) = R3;
    R3 = DM(0, I0);
    DM({SEEN + 1:#x}) = R3;
    R3 = PM(0, I8);
    DM({SEEN + 2:#x}) = R3;
    R3 = DM({SEEN + 3:#x});
    R3 = PASS R3;
    IF NE DM(0, I0) = R3;
    DM({SEEN + 4:#x}) = I4;
    DM({SEEN + 5:#x}) = I5;
    DM({SEEN + 6:#x}) = M4;
    DM({SEEN + 7:#x}) = L4;
    DM({SEEN + 8:#x}) = L5;
    L4 = 0;
    L5 = 0;
    I4 = I1;
    MODIFY(I4, 16);
    I5 = I2;
    LCNTR = 16, DO fr UNTIL LCE;
      F3 = DM(I4, 1);
fr:   DM(I5, 1) = F3;
    RTS (LR);
.section pm {CTRL:#x}
    R0 = 0x777;
    DM(FAKE_CTRL) = R0;
    RTS;
.section pm {JACK:#x}
    R0 = 0x555;
    DM(FAKE_CTRL + 1) = R0;
    RTS;
.section pm {METER:#x}
    R0 = I1;
    DM(FAKE_CTRL + 2) = R0;
    RTS;
"""
    secs, syms = sasm.assemble(src, 'gate_adapt_test')
    s = ssim.Sim()
    s.load(secs)
    return s, syms


def ctrl(s, syms, state, pid, value):
    """The control function as the framework calls it: pid R4, a pointer to the value R8, the state R12 (its first word the core's I0)."""
    s.wr(0x5000, value)
    s.wr(0x6000, state)
    s.u[4], s.u[8], s.u[12], s.u[3] = pid, 0x5000, 0x6000, 0x1234
    s.call(syms['CTRL_2720'])
    assert s.u[3] == 0x1234


def gate(s, syms, state=STATE, sidechain=False, adapt=0.0):
    """A Noise Gate core at state: the Threshold knob's 1 / threshold, envelope 0, both knobs."""
    s.wr(state, f2u(U_KNOB))
    s.wr(state + 0x80, 0)
    ctrl(s, syms, state, sc.SC_PID, f2u(1.0) if sidechain else 0)
    ctrl(s, syms, state, ga.AD_PID, f2u(adapt))


def block(s, syms, key, state=STATE, env=None, write=0):
    """One 16-sample call of the wrapped core with its own key `key`; env: the envelope to start from; write: a value the control
    function writes into DM(0, I0) during the block. Returns (key the core used, the 1 / threshold and envelope it started with)."""
    for k in range(16):
        s.wr(SIG + k, f2u(0.5))
        s.wr(SIG + 16 + k, f2u(key[k]))
    if env is not None:
        s.wr(state + 0x80, f2u(env))
    s.wr(SEEN + 3, write)
    s.u[0x10], s.u[0x11], s.u[0x12], s.u[0x18] = state, SIG, OUT, state + 0x80     # I0, I1, I2, I8
    s.u[0x14], s.u[0x15], s.u[0x24], s.u[0x34], s.u[0x35] = 0x1111, 0x2222, 0x33, 0x44, 0x55     # I4, I5, M4, L4, L5
    s.call(syms['ENTRY_2720'])
    assert [s.rd(SEEN + k) for k in range(4, 9)] == [0x1111, 0x2222, 0x33, 0x44, 0x55], 'I4, I5, M4, L4, L5 as called, for the core'
    assert s.u[0x24] == 0x33
    s.u[0x34] = s.u[0x35] = 0           # as the C code of the control function takes them
    assert s.rd(SEEN) == SIG, 'the core gets its own I1'
    assert [s.rd(SIG + k) for k in range(16)] == [f2u(0.5)] * 16, 'the signal is left alone'
    return [u2f(s.rd(OUT + k)) for k in range(16)], u2f(s.rd(SEEN + 1)), u2f(s.rd(SEEN + 2))


def law(env, lev, pk, adapt, u=U_KNOB):
    """gate_adapt.asm's law for one block, in its float order with the unit's RECIPS: (1 / threshold for the core, env it starts
    from, the level)."""
    rec = lambda x: f32(u2f(ssim.recips_hw(f2u(x))))
    a, env, one = f32(adapt), f32(env), f32(1)
    pk = min(f32(pk), f32(3))
    lev = max(f32(lev) * FALL, pk)
    it = rec(max(lev * (f32(0.25) * a) * u, one)) * u
    k = env * it
    if pk * it >= f32(3):
        k = one
    if k >= one:
        k, env = one, rec(it)
    c = (one - a) * (one - a)
    return (min(k * k * f32(3), one) * (one - c) + c) * it, env, lev


def peak(level):
    return [level * (1 if k == 7 else 0.1) for k in range(16)]


def test_an_untracked_core_is_as_stock():
    s, syms = dsp()
    s.wr(STATE, f2u(U_KNOB))
    key, u, env = block(s, syms, peak(0.3), env=0.01)
    assert key == pytest.approx(peak(0.3)) and u == U_KNOB and env == f32(0.01)
    assert s.rd(STATE) == f2u(U_KNOB) and s.rd(syms['SC_TICK']) == 0


def test_adapt_0_leaves_the_core_as_stock():
    s, syms = dsp()
    gate(s, syms)
    for level in (0.5, 0.001, 0.2):
        key, u, env = block(s, syms, peak(level), env=0.05)
        assert key == pytest.approx(peak(level)) and u == U_KNOB and env == f32(0.05)
    assert s.rd(STATE) == f2u(U_KNOB)


def test_adapt_0_with_input_sidechain_takes_the_inputs_key():
    s, syms = dsp()
    gate(s, syms, sidechain=True)
    s.call(syms['ENTRY_2A94'])
    for x in (0.2, 0.4):                # the Input block's meters on L and R
        for k in range(16):
            s.wr(MBUF + k, f2u(x))
        s.u[0x11] = MBUF
        s.call(syms['ENTRY_2390'])
    key, u, _ = block(s, syms, peak(0.7))
    assert key == pytest.approx([0.3] * 16) and u == U_KNOB


@pytest.mark.parametrize('adapt', [0.3, 0.7, 1.0])
def test_the_core_gets_the_laws_threshold(adapt):
    s, syms = dsp()
    gate(s, syms, adapt=adapt)
    lev, env = f32(0), f32(0)
    blocks = [(0.002, 0.0), (0.4, 0.0), (0.3, 0.05), (0.05, 0.2), (0.05, 0.01), (0.01, 0.004), (0.001, 0.0005), (4.0, 0.0)]
    blocks += [(0.0003, 0.0003)] * 40
    for level, start in blocks:
        _, u, got_env = block(s, syms, peak(level), env=start)
        want_u, want_env, lev = law(start, lev, level, adapt)
        assert (u, got_env) == (want_u, want_env), (level, start)
        assert u2f(s.rd(syms['SC_TAB'] + 5)) == lev
        assert s.rd(STATE) == f2u(U_KNOB), 'the knob\'s 1 / threshold is back after the block'


def test_after_a_loud_note_the_envelope_starts_at_the_threshold():
    s, syms = dsp()
    gate(s, syms, adapt=0.7)
    block(s, syms, peak(0.5))
    _, u, env = block(s, syms, peak(0.002), env=0.4)       # stock would wait for 0.4 to fall to the threshold
    teff = 0.5 * 0.7 / 4 * FALL
    assert env == pytest.approx(teff, rel=0.01) and u == pytest.approx(1 / teff, rel=0.01)


def test_a_clear_pick_opens_at_once():
    s, syms = dsp()
    gate(s, syms, adapt=0.7)
    _, u, env = block(s, syms, peak(0.05), env=0.0)         # 0.05 >= 3 x its own 0.05 x 0.7 / 4
    assert env * u == pytest.approx(1, rel=0.01)


def test_quiet_playing_keeps_the_knobs_threshold_with_a_steeper_curve():
    s, syms = dsp()
    gate(s, syms, adapt=0.7)
    _, u, env = block(s, syms, peak(0.003), env=0.0005)     # the level x 0.7 / 4 under -54 dB
    k = 0.0005 * float(U_KNOB)
    assert env == f32(0.0005) and u == pytest.approx(float(U_KNOB) * (0.09 + 0.91 * 3 * k * k), rel=0.01)


def test_the_level_rises_at_once_and_falls_60_db_a_second():
    s, syms = dsp()
    gate(s, syms, adapt=0.7)
    block(s, syms, peak(0.5))
    assert u2f(s.rd(syms['SC_TAB'] + 5)) == f32(0.5)
    for _ in range(300):                # 0.1 s
        block(s, syms, peak(0.0))
    assert 20 * math.log10(u2f(s.rd(syms['SC_TAB'] + 5)) / 0.5) == pytest.approx(-6.0, abs=0.01)


def test_adapt_0_starts_the_level_again_from_silence():
    s, syms = dsp()
    gate(s, syms, adapt=0.7)
    block(s, syms, peak(0.5))
    ctrl(s, syms, STATE, ga.AD_PID, 0)
    block(s, syms, peak(0.5))
    assert s.rd(syms['SC_TAB'] + 5) == 0


def test_a_threshold_written_during_the_block_stays():
    s, syms = dsp()
    gate(s, syms, adapt=0.7)
    new = f2u(10 ** (40 / 20))
    _, u, _ = block(s, syms, peak(0.4), write=new)
    assert u != U_KNOB and s.rd(STATE) == new, 'the control function\'s write is kept, not the knob\'s old one'
    _, u, _ = block(s, syms, peak(0.0001), env=0.0)
    assert u == law(0.0, f32(0.4), 0.0001, 0.7, u=f32(u2f(new)))[0] and s.rd(STATE) == new, 'the next block from it'


def test_knob_pids_take_their_words_and_others_go_to_the_stock_control_function():
    s, syms = dsp()
    ctrl(s, syms, STATE, sc.SC_PID, f2u(1.0))
    ctrl(s, syms, STATE, ga.AD_PID, f2u(0.7))
    tab = syms['SC_TAB']
    assert [s.rd(tab + k) for k in (0, 1, 2)] == [STATE, f2u(1.0), f2u(0.7)]
    for pid in (0, 1, 3, sc.SC_PID - 1, ga.AD_PID + 1, 0xffffffff):
        s.wr(0x6f00, 0)
        ctrl(s, syms, 7, pid, 5)
        assert s.rd(0x6f00) == 0x777
    assert s.rd(tab + ga_ent(syms)) == 0, 'no entry for them'


def ga_ent(syms):
    return (syms['SC_END'] - syms['SC_TAB']) // 16


def test_a_reused_entry_starts_clear():
    s, syms = dsp()
    n, ent = 16, ga_ent(syms)
    assert ent == 6
    for k in range(n):
        gate(s, syms, state=0x3000 + 0x100 * k, sidechain=True, adapt=0.7)
    for rnd in range(2):
        for k in range(n):
            if k != 5 or rnd == 0:      # 5 then stops: a block of a preset no longer loaded
                block(s, syms, peak(0.3), state=0x3000 + 0x100 * k)
    e = syms['SC_TAB'] + 5 * ent
    assert [s.rd(e + w) for w in (0, 1, 2)] == [0x3500, f2u(1.0), f2u(0.7)] and s.rd(e + 5) == f2u(0.3)
    ctrl(s, syms, 0x2800, ga.AD_PID, f2u(0.5))              # a new core takes 5's entry
    assert [s.rd(e + w) for w in (0, 1, 2, 5)] == [0x2800, 0, f2u(0.5), 0]


INIT, SEEN_INIT = 0x90600, 0x6f80     # a stand-in for the stock init function, and what it saw


def dsp_init():
    """dsp() with a stand-in stock init function that notes R4, L4, MODE1, R8 and R12 as it got them."""
    src, n = re.subn(r'(\.equ ORIG_INIT_2720,\s*)0x[0-9a-fA-F]+', r'\g<1>%#x' % INIT, ga.dsp_asm(0xe7a00, 0xe5200))
    assert n == 1
    return dsp(src + f"""
.section pm {INIT:#x}
    DM({SEEN_INIT:#x}) = R4;
    DM({SEEN_INIT + 1:#x}) = L4;
    DM({SEEN_INIT + 2:#x}) = MODE1;
    DM({SEEN_INIT + 3:#x}) = R8;
    DM({SEEN_INIT + 4:#x}) = R12;
    R0 = 0x999;
    DM({SEEN_INIT + 5:#x}) = R0;
    RTS;
""")


def tracked(s, syms):
    """(state, Adapt) of each entry in the table."""
    tab, ent = syms['SC_TAB'], ga_ent(syms)
    return [(s.rd(tab + ent * k), s.rd(tab + ent * k + 2)) for k in range(16) if s.rd(tab + ent * k)]


def init(s, syms, state, wrapped=True):
    """The core's init function as the framework calls it, a pointer to the state in R4 (its first word the core's I0): INIT_2720,
    or with wrapped False the stock one alone."""
    s.wr(0x6100, state)
    s.u[4], s.u[8], s.u[12], s.u[0x34] = 0x6100, 0x8888, 0x9999, 7
    s.u[ssim.U_MODE1] = ssim.PEYEN | ssim.BDCST9
    s.call(syms['INIT_2720'] if wrapped else INIT)
    assert s.rd(SEEN_INIT + 5) == 0x999, 'the stock init ran'
    assert [s.rd(SEEN_INIT + k) for k in range(5)] == [0x6100, 7, ssim.PEYEN | ssim.BDCST9, 0x8888, 0x9999], 'as called'
    assert (s.u[4], s.u[8], s.u[12], s.u[0x34], s.u[ssim.U_MODE1]) == (0x6100, 0x8888, 0x9999, 7, ssim.PEYEN | ssim.BDCST9)
    s.u[0x34], s.u[ssim.U_MODE1] = 0, 0           # as C code calls the control function and the framework the core


@pytest.mark.parametrize('wrapped', [True, False])
def test_a_core_made_at_a_gone_noise_gates_state_runs_as_stock(wrapped):
    """A Noise Gate at 0x3000 had Adapt 100 %; then a core the knobs never reach (the Input block's gate) is made at its state.
    With INIT_2720 it runs as stock; with the stock init alone, with the gone Noise Gate's Adapt."""
    s, syms = dsp_init()
    gate(s, syms, state=0x3000, adapt=1.0)
    gate(s, syms, state=0x3100, adapt=0.7)
    block(s, syms, peak(0.3), state=0x3000)
    assert tracked(s, syms) == [(0x3000, f2u(1.0)), (0x3100, f2u(0.7))]
    init(s, syms, 0x3000, wrapped)
    s.wr(0x3000, f2u(U_KNOB))
    tick = s.rd(syms['SC_TICK'])
    _, u, _ = block(s, syms, peak(0.3), state=0x3000, env=0.01)
    if wrapped:
        assert tracked(s, syms) == [(0x3100, f2u(0.7))]
        assert u == U_KNOB and s.rd(0x3000) == f2u(U_KNOB) and s.rd(syms['SC_TICK']) == tick
    else:
        assert tracked(s, syms) == [(0x3000, f2u(1.0)), (0x3100, f2u(0.7))]
        assert u != pytest.approx(U_KNOB, rel=0.5) and s.rd(syms['SC_TICK']) == tick + 1


def test_a_noise_gate_made_again_takes_its_own_knobs():
    s, syms = dsp_init()
    gate(s, syms, state=0x3000, adapt=1.0)
    init(s, syms, 0x3000)
    gate(s, syms, state=0x3000, adapt=0.5)
    assert tracked(s, syms) == [(0x3000, f2u(0.5))]
    _, u, _ = block(s, syms, peak(0.3), state=0x3000, env=0.01)
    assert u != pytest.approx(U_KNOB, rel=0.5)


def test_init_of_an_untracked_state_leaves_the_table():
    s, syms = dsp_init()
    gate(s, syms, state=0x3000, adapt=1.0)
    before = [s.rd(syms['SC_TAB'] + k) for k in range(16 * ga_ent(syms))]
    init(s, syms, 0x3200)
    assert [s.rd(syms['SC_TAB'] + k) for k in range(16 * ga_ent(syms))] == before


def test_init_enters_the_stock_init_the_patcher_checks():
    assert re.search(r'\.equ ORIG_INIT_2720,\s*(0x[0-9a-fA-F]+)', open(ga.ASM).read()).group(1) == f'{ga.ORIG_INIT:#x}'


def test_mode1_is_back_before_and_after_the_core():
    s, syms = dsp()
    gate(s, syms, adapt=0.7)
    s.u[ssim.U_MODE1] = 0x400000                            # BDCST9, which the wrapper clears while it runs
    block(s, syms, peak(0.3))
    assert s.u[ssim.U_MODE1] == 0x400000


def test_it_takes_gate_sidechain_asms_capture_as_it_is():
    src, own = ga.dsp_asm(0xe7a00, 0xe5200), open(sc.ASM).read()
    for name in ga.CAPTURE:
        body = ga.routine(own, name)
        assert body in src and body.count('\n') > 2 and '.section' not in body
    assert 'JUMP ORIG_2390;' in ga.routine(own, 'ENTRY_2390') and 'CTRL_2720' not in ga.routine(own, 'ENTRY_2390')


def test_its_control_function_fits_where_gate_sidechain_asms_goes():
    secs, syms = sasm.assemble(ga.dsp_asm(0xe7a00, 0xe5200), 'gate_adapt.asm')
    at, n, _ = block3.STOCK_PM[sc.FLAG]
    ctrl_sec = next(x for x in secs if x.kind == 'pm' and x.addr == at)
    assert syms['CTRL_2720'] == at and len(ctrl_sec.words) + (len(ctrl_sec.words) & 1) <= n


# ---- with the stock core

class StockSim(ssim.Sim):
    def _cond_flags(self, c, *a):       # 0x2720 tests MS, the sign of its F8 = F0 * F5 one instruction before; ssim reads the ALU's
        return bool(self.u[8] >> 31) != (c >= 16) if c & 15 == 6 else super()._cond_flags(c, *a)


def stock_law(key, thr, decay, adapt):
    """The gain the stock core gives with gate_adapt.asm's law in exact arithmetic."""
    t, r, att = 10 ** (thr / 20), math.exp(-2 * math.pi / 48000 / decay), u2f(0x3f7f62b7)
    env = lev = 0.0
    out = []
    for b in range(0, len(key), 16):
        u = 1 / t
        if adapt:
            pk = min(max(abs(x) for x in key[b:b + 16]), 3.0)
            lev = max(lev * float(FALL), pk)
            teff = max(t, lev * adapt / 4)
            k = 1.0 if pk >= 3 * teff else min(env / teff, 1.0)
            env = k * teff if k >= 1 else env
            c = (1 - adapt) ** 2
            u = (c + (1 - c) * min(3 * k * k, 1)) / teff
        for s in map(abs, key[b:b + 16]):
            x = min(env * u, 1.0)
            out.append(x * (2 - x))
            env = s + (att if env < s else r) * (env - s)
    return np.array(out)


@pytest.mark.firmware
@pytest.mark.parametrize('thr, decay, adapt', [(-60, 0.1, 0.0), (-54, 0.1, 0.7), (-54, 0.5, 0.7), (-48, 0.3, 1.0)])
def test_with_the_stock_core_it_gives_its_law(thr, decay, adapt):
    import visa_dis
    stock = os.environ.get('HX_STOMP_HXF')
    if not stock:
        pytest.skip('HX_STOMP_HXF is not set')
    src = ga.dsp_asm(0xe7a00, 0xe5200).replace('    I12 = DM(M7, I6);\n    JUMP (M14, I12) (DB);\n    NOP;\n    RFRAME;', '    RTS;')
    src += '\n.section pm 0x8cbb8\n    RTS;\n'     # the core's report to the M4
    s = StockSim()
    for a, w in visa_dis.load(stock).pm.items():
        s.pm[a] = w
    secs, syms = sasm.assemble(src, 'gate_adapt.asm')
    s.load(secs)
    for r, v in ((0x25, 0), (0x26, 1), (0x27, 0xffffffff), (0x2d, 0), (0x2e, 1)):     # M5 M6 M7 M13 M14
        s.u[r] = v
    s.wr(STATE, f2u(10 ** (-thr / 20)))
    s.wr(STATE + 1, f2u(math.exp(-2 * math.pi / 48000 / decay)))
    s.wr(STATE + 2, 150)
    s.wr(STATE + 3, 0)
    for k in range(8):
        s.wr(STATE + 0x80 + k, 0)
    ctrl(s, syms, STATE, sc.SC_PID, 0)
    ctrl(s, syms, STATE, ga.AD_PID, f2u(adapt))
    n = np.arange(9600)
    rng = np.random.default_rng(3)
    key = (0.25 * np.sin(2 * np.pi * 110 * n / 48000) * ((n > 1600) & (n < 6400)) * np.exp(-np.maximum(n - 3200, 0) / 1500)
           + 3e-4 * rng.standard_normal(len(n))).tolist()
    got, calls = [], []
    for b in range(0, len(key), 16):
        for k in range(16):
            s.wr(SIG + k, f2u(1.0))
            s.wr(SIG + 16 + k, f2u(key[b + k]))
        s.u[0x10], s.u[0x11], s.u[0x12], s.u[0x18] = STATE, SIG, OUT, STATE + 0x80
        calls.append(s.call(syms['ENTRY_2720']))
        got += [u2f(s.rd(OUT + k)) for k in range(16)]
        assert s.rd(STATE) == f2u(10 ** (-thr / 20))
    want = stock_law(key, thr, decay, adapt)
    if adapt:
        live = want > 1e-3
        assert np.abs(20 * np.log10(np.maximum(got, 1e-9) / want))[live].max() < 0.3, 'within RECIPS\'s seed of the law'
        assert max(calls) <= 270
    else:
        assert np.abs(np.array(got) - want).max() < 1e-5
        assert max(calls) <= 195


# ---- its place in Block 3

def test_input_sidechain_takes_nothing_beside_it():
    both = [sc.FLAG, ga.FLAG]
    assert block3.BESIDE[sc.FLAG] == ga.FLAG and block3.size(sc.FLAG, True) == (0, 0)
    assert block3.cost(sc.FLAG, both) == 0 and block3.cost(ga.FLAG, both) == block3.cost(ga.FLAG) > block3.cost(sc.FLAG)
    env = {sc.FLAG: '1', ga.FLAG: '1', block3.VAR: '0'}
    assert block3.place(ga.FLAG, env) == block3.place(ga.FLAG, {ga.FLAG: '1', block3.VAR: '0'})
    assert block3.entry2(0, both) == block3.entry2(0, [ga.FLAG])


def test_dsp_is_after_every_other_in_block3():
    # last, so every other DSP feature keeps its place in a build with Adapt
    assert block3.FEATURES[-1] == (ga.FLAG, 'patch_gate_adapt')
    env = {f: '1' for f, _ in block3.FEATURES if f != 'HX_HOLD_SUSTAIN'} | {block3.VAR: '0'}
    dm, pm = block3.place(ga.FLAG, env)
    n_dm, n_pm = ga.dsp_size()
    assert dm + n_dm == block3.nw(pm) and pm % 2 == 0 and dm >= block3.room(0)[0]
    without = {k: v for k, v in env.items() if k not in (ga.FLAG, sc.FLAG)}
    for f in without:
        if f != block3.VAR:
            assert block3.place(f, env) == block3.place(f, without), f'{f} moved'


# ---- the firmware tools/patch_gate_adapt.py builds

@pytest.fixture(scope='module')
def adapted():
    data = stock_l6ia()
    return data, ga.patch_adapt(ga.patch_dsp(data, **QUIET), **QUIET)


@pytest.mark.firmware
def test_the_core_jack_reader_and_meter_enter_the_wrapper(adapted):
    _, new = adapted
    dm, pm = ga.dsp_place()
    _, syms = pa.sasm.assemble(ga.dsp_asm(dm, pm), 'gate_adapt.asm')
    rec = [b for t, a, b in ldr_blocks(new) if t == 4 and len(b) == 8 and b[0] == sc.CORE]
    assert rec[-1][4:6] == (syms['CTRL_2720'], syms['ENTRY_2720']) and rec[-1][1] == syms['INIT_2720']
    jack = [b for t, a, b in ldr_blocks(new) if t == 4 and len(b) == 8 and b[0] == sc.JACK]
    assert jack[-1][5] == syms['ENTRY_2A94'] and jack[-1][4] == 0x60a5b9
    meter = [b for t, a, b in ldr_blocks(new) if t == 4 and len(b) == 8 and b[0] == sc.METER]
    assert meter[-1][5] == syms['ENTRY_2390'] and meter[-1][4] == 0x610441


@pytest.mark.firmware
@pytest.mark.parametrize('var', ['HX_STOMP_HXF', 'HX_STOMP_XL_HXF'])
def test_the_stock_init_reads_the_cores_i0_where_init_2720_does(var):
    import visa_dis
    path = os.environ.get(var)
    if not path:
        pytest.skip(f'{var} is not set')
    text = [visa_dis.fmt(i) for i in visa_dis.disasm(visa_dis.load(path).sw, ga.ORIG_INIT, ga.ORIG_INIT + 0xa)]
    assert any('I4 = R4;' in t for t in text) and any('I5 = DM(M5,I4);' in t for t in text), text


@pytest.mark.firmware
@pytest.mark.parametrize('model', sc.MODELS)
def test_noise_gates_get_input_sidechain_and_adapt(adapted, model):
    data, new = adapted
    old_m = pa.find_model(entries(data)[0], model)
    m = pa.find_model(entries(new)[0], model)
    n = len(old_m['params'])
    assert [p['slot'] for p in m['params']] == list(range(1, n + 3))
    assert [p['name'] for p in m['params'][:n]] == [p['name'] for p in old_m['params']]
    s, a = m['params'][n], m['params'][n + 1]
    assert (s['name'], s['type'], s['default']) == ('InputSidechain', 1, 0)
    assert s['meta'] == {'false': 'Off', 'true': 'On', 'displayName': 'Input Sidechain', 'displayNameShort': 'Input SC'}
    assert (a['name'], a['type'], a['min'], a['max'], a['default']) == ('Adapt', 3, 0.0, 1.0, 0.0)
    assert a['meta'] == {'taper': 'linear', 'displayType': 'percent'}
    assert m['words'][6] == m['words'][7] == n + 2


@pytest.mark.firmware
@pytest.mark.parametrize('model', sc.MODELS)
def test_both_knobs_reach_each_core(adapted, model):
    _, new = adapted
    info, w4, b0 = entries(new)
    m = pa.find_model(info, model)
    b = pa.entry4_blob.blob(w4, m['blob_index'])
    _, nodes, _, slots = pmap(b)
    n = len(m['params'])
    node = {s[2]: s[0] for s in slots}
    assert nodes[node[n - 1]][3] == 0x0d and nodes[node[n]][3] == 0x0a
    cores = sc.core_slots(b0, pa.entry4_blob.top_type(b))
    assert writes(b, sc.SC_PID) == {((c,), pid, node[slot]) for c in cores for pid, slot in ((sc.SC_PID, n - 1), (ga.AD_PID, n))}
    pins = [b[b[10] + 4 * k: b[10] + 4 * k + 4] for k in range(b[11])]
    roots = {r[1]: b[r[2] + 1] for r in pins if b[r[0]: r[0] + 2] == [1, 0]}
    assert roots[n - 1] == 0 and roots[n] == 0
    assert not pa.pmap_slots_without_param(pa.get_entry_swapped(new, 4), m['blob_index'], m['params'])


@pytest.mark.firmware
def test_entry0_counts_and_costs(adapted):
    data, new = adapted
    t0, t1 = table1(data), table1(new)
    info = entries(data)[0]
    rise = {pa.find_model(info, name)['words'][2]: ga.AD_COST * (2 if 'Stereo' in name else 1) for name in sc.MODELS}
    assert t1 == {k: (pid, cost + rise.get(k, 0)) for k, (pid, cost) in t0.items()}
    for name in sc.MODELS:
        m = pa.find_model(info, name)
        assert ui_counts(new, m['words'][2]) == (len(m['params']) + 2,) * 3


@pytest.mark.firmware
def test_refuses_input_sidechain_after_it(adapted):
    _, new = adapted
    with pytest.raises(AssertionError, match='has these knobs already'):
        sc.patch_sidechain(new, **QUIET)


ADAPT_BUILT_MD5 = {
    'HX_GATE_ADAPT': '6ac9aaf80cbee5f284a2263ed1f95262',
}


@pytest.mark.firmware
@pytest.mark.parametrize('flags', ['HX_GATE_ADAPT', 'HX_GATE_SC HX_GATE_ADAPT'])
def test_adapt_build(tmp_path, flags):
    stock = os.environ.get('HX_STOMP_HXF')
    if not stock:
        pytest.skip('HX_STOMP_HXF is not set')
    out = tmp_path / 'adapt.hxf'
    env = {k: v for k, v in os.environ.items() if not k.startswith('HX_') or k == 'HX_STOMP_HXF'} | {f: '1' for f in flags.split()}
    env[block3.VAR] = '0'
    r = subprocess.run([sys.executable, str(ROOT / 'build.py'), stock, '-o', str(out), '--no-check', '--work', str(tmp_path / 'work')],
                       capture_output=True, text=True, cwd=ROOT, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert 'ALL OK' in r.stdout and 'tools/patch_sidechain.py' not in r.stdout
    assert r.stdout.count(': Input Sidechain and Adapt on slots') == len(sc.MODELS)
    assert hashlib.md5(out.read_bytes()).hexdigest() == ADAPT_BUILT_MD5['HX_GATE_ADAPT'], 'with or without HX_GATE_SC'
    data = pa.load_l6ia_from_any(str(out))[0]
    assert len(pa.get_entry_swapped(data, 3)) <= DEFAULT_E3
    assert pa.l6ia.parse(data)[2]['payload_len'] == block3.entry2(0, flags.split())


def test_build_runs_it_in_input_sidechains_place(tmp_path, monkeypatch):
    for k in ('HX_GATE_SC', 'HX_GATE_ADAPT'):
        monkeypatch.delenv(k, raising=False)
    ran = build_steps(tmp_path, monkeypatch, 'HX_Stomp', {'HX_FX_GATE': '1', 'HX_GATE_SC': '1', 'HX_GATE_ADAPT': '1', 'HX_GR': '1'})
    assert ran.index('tools/patch_gate.py') < ran.index('tools/patch_gate_adapt.py') < ran.index('tools/patch_comp.py')
    assert 'tools/patch_sidechain.py' not in ran


def test_build_without_the_flag_has_no_adapt(tmp_path, monkeypatch):
    for k in ('HX_GATE_SC', 'HX_GATE_ADAPT'):
        monkeypatch.delenv(k, raising=False)
    assert 'tools/patch_gate_adapt.py' not in build_steps(tmp_path, monkeypatch, 'HX_Stomp', {'HX_GATE_SC': '1'})


def test_web_worker_runs_it_in_input_sidechains_place():
    js = (ROOT / 'web/firmware-worker.js').read_text()
    at = lambda s: js.index(s, js.index('step(5,'))
    assert at('"tools/patch_gate.py", "build/') < at('"tools/patch_gate_adapt.py", "build/') < at('"tools/patch_comp.py", "build/')
    assert 'flags.indexOf("HX_GATE_ADAPT")' in js
    for f in ('tools/patch_gate_adapt.py', 'tools/features/gate_adapt.py', 'src/sharc/gate_adapt.asm', 'src/sharc/gate_sidechain.asm'):
        assert f'"{f}"' in js


# ---- the feature

def test_off_unless_asked_for():
    mods = features.load()
    assert gate_adapt.FLAG not in m4cache.web_flags() + m4cache.web_options() and gate_adapt.FLAG in m4cache.web_dsp()
    assert gate_adapt not in features.enabled(mods, {})
    assert gate_adapt in features.enabled(mods, {'HX_GATE_ADAPT': '1'})
    assert gate_sidechain not in features.enabled(mods, {'HX_GATE_ADAPT': '1'})
    assert not hasattr(gate_adapt, 'apply') and not hasattr(gate_adapt, 'SETTINGS')

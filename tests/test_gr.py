"""The gain-reduction meter: the DSP wrapper (src/sharc/gr.asm) in ssim, the compressor knobs (tools/patch_comp.py),
its place beside the NAM and Metronome kernels, --wrap-prim (tools/patch_amp.py), the M4 meter (src/m4/gr.s) in unicorn and its feature (tools/features/gr.py)."""
import math
import os
import re
import struct
from pathlib import Path

import pytest

import block3
import features
from features import dsp_meter
from firmware import reader
import nam_multi
import patch_amp as pa
import patch_click
import patch_comp as pc
import patch_menu as pm
import setting_ids
import sasm
import setting_ids
import ssim

ROOT = Path(__file__).resolve().parent.parent
f2u = ssim.f2b


def u2f(u):
    return struct.unpack('<f', struct.pack('<I', u))[0]


# ---- the DSP wrapper, in ssim

CORE, CTRL, FRAME = 0x90100, 0x90300, 0xa0000           # the stand-in core and control function; one frame, the whole scan
IN1, OUT, IN3, PMW = 0x7000, 0x7100, 0x7200, 0x7300     # the core's buffers (I1, I2, I3) and pm words (I8)
SCALE = 0.25                                            # the stand-in core: I2 = I1 * SCALE * its state word 10, as 0x8d342 scales


def probe(span=256, image=None):
    """(sim, symbol lookup) of gr.asm, with a stand-in core and control function and the scan over `span` words from FRAME;
    with the stock Entry 2 `image` (visa_dis.Image), the stock cores' own code instead of the stand-in core."""
    src = pc.dsp_asm(0xe4850, 0xc4ef8)
    cores = (('ORIG', CORE), ('ORIG_2719', CORE)) if image is None else ()
    for k, v in cores + (('ORIG_CTRL_271A', CTRL), ('ORIG_CTRL_2719', CTRL),
                         ('ORIG_CTRL_2710', CTRL), ('SCAN_A', FRAME), ('SCAN_B', FRAME + span), ('SCAN_C', FRAME + span),
                         ('SCAN_D', FRAME + span)):
        src, n = re.subn(r'(\.equ %s,\s*)0x[0-9a-fA-F]+' % k, r'\g<1>%#x' % v, src)
        assert n == 1, k
    ret = 'fc_ret:\n    I12 = DM(M7, I6);\n    JUMP (M14, I12) (DB);\n    NOP;\n    RFRAME;'
    assert ret in src
    src = src.replace(ret, 'fc_ret:\n    RTS;')     # the C return needs the caller's frame
    src += f"""
.section dm 0x6f00
FAKE_CTRL: .space 1
.section pm {CORE:#x}
FAKE_CORE:
    I4 = I1;
    I5 = I2;
    R2 = {f2u(SCALE):#x};
    F3 = DM(10, I0);
    F2 = F2 * F3;
    LCNTR = 16, DO fk UNTIL LCE;
      F0 = DM(I4, 1);
      F0 = F0 * F2;
fk:   DM(I5, 1) = F0;
    RTS;
.section pm {CTRL:#x}
    R0 = 0x777;
    DM(FAKE_CTRL) = R0;
    RTS;
"""
    secs, syms = sasm.assemble(src, 'frame_probe_test')
    s = ssim.Sim()
    if image is not None:
        s.pm.update(image.pm)
        s.dm.update(image.dm)
    s.load(secs)
    s.wr(FRAME, 0xFACEF00D)
    s.wr(FRAME + 255, 0xD00FECAF)
    return s, lambda n: syms.get(n, syms.get(n.lower()))


def ctrl(s, sym, entry, state, pid, value):
    """The control function as the framework calls it: pid R4, a pointer to the value R8, the state R12 (its first word the core's I0)."""
    s.wr(0x5000, value)
    s.wr(0x6000, state)
    s.u[4], s.u[8], s.u[12], s.u[3] = pid, 0x5000, 0x6000, 0x1234
    s.call(sym(entry))
    assert s.u[3] == 0x1234


def block(s, sym, entry, state, peak, gain=1.0, out_gain=1.0):
    """One block of 16 samples peaking at `peak` through the wrapped core; out_gain is its state word 10 (pid 6 as a gain)."""
    s.wr(state + 10, f2u(out_gain))
    for k in range(16):
        s.wr(IN1 + k, f2u(peak * (-1) ** k * (1 - k / 32)))
        s.wr(IN3 + k, f2u(peak))
        s.wr(OUT + k, 0)
    s.wr(PMW + 1, f2u(gain))
    s.u[0x10], s.u[0x11], s.u[0x12], s.u[0x13], s.u[0x18] = state, IN1, OUT, IN3, PMW
    s.call(sym(entry))


def knobs(s, sym, entry, state, pos, dir_, thk):
    for pid, v in ((100, pos), (101, dir_), (102, thk)):
        ctrl(s, sym, entry, state, pid, v)


def test_probe_keeps_the_core_output_and_registers():
    """The wrapped core's output and the registers it returns are those of the core called alone."""
    alone, sym = probe()
    for r in range(8):
        alone.u[r] = 0x100 + r
    block(alone, sym, 'FAKE_CORE', 0x96000, 0.5)
    wrapped, sym = probe()
    knobs(wrapped, sym, 'CTRL_2719', 0x96000, 0, 0, 20)
    for r in range(8):
        wrapped.u[r] = 0x100 + r
    block(wrapped, sym, 'ENTRY_2719', 0x96000, 0.5)
    assert [wrapped.rd(OUT + k) for k in range(16)] == [alone.rd(OUT + k) for k in range(16)]
    assert [wrapped.rd(IN1 + k) for k in range(16)] == [alone.rd(IN1 + k) for k in range(16)]
    assert [wrapped.u[r] for r in range(8)] == [alone.u[r] for r in range(8)]


@pytest.mark.parametrize('entry', ['ENTRY_271A', 'ENTRY_2719', 'ENTRY_2710'])
@pytest.mark.parametrize('metered', [False, True])
def test_probe_other_cores_go_straight_to_the_stock_code(entry, metered):
    """Issue #84: two 3-Band Comps (nine 0x271a cores) in a preset near the DSP limit froze the unit, so a core the meter does
    not show costs a few instructions over the stock core alone, during the frame scan too, and leaves its output and registers as the core's."""
    alone, sym = probe(span=4096)
    for r in range(8):
        alone.u[r] = 0x100 + r
    c0 = alone.cycles
    block(alone, sym, 'FAKE_CORE', 0x97000, 0.5)
    stock = alone.cycles - c0
    s, sym = probe(span=4096)
    if metered:
        knobs(s, sym, 'CTRL_271A', 0x96000, 0, 0, 20)
    for r in range(8):
        s.u[r] = 0x100 + r
    c0 = s.cycles
    block(s, sym, entry, 0x97000, 0.5)
    assert s.cycles - c0 - stock <= 16
    assert [s.rd(OUT + k) for k in range(16)] == [alone.rd(OUT + k) for k in range(16)]
    assert [s.u[r] for r in range(8)] == [alone.u[r] for r in range(8)]


def test_probe_window_peaks_and_frame_tail():
    """After 64 blocks the frame carries the window peaks of input (216) and output (217), the knobs (218) and the window count (250)."""
    s, sym = probe()
    knobs(s, sym, 'CTRL_2719', 0x96000, 2, 1, 20)
    for k in range(64):
        block(s, sym, 'ENTRY_2719', 0x96000, 0.5 if k != 40 else 0.8)
    assert s.rd(FRAME + 200) == 0x600DF00D
    assert u2f(s.rd(FRAME + 216)) == pytest.approx(0.8)
    assert u2f(s.rd(FRAME + 217)) == pytest.approx(0.8 * SCALE)
    assert s.rd(FRAME + 218) == 0x6B020114
    assert s.rd(FRAME + 250) == 1
    assert s.rd(FRAME + 255) == 0xD00FECAF


def test_probe_measures_only_the_metered_core():
    """Another core's blocks (another compressor, an amp sharing the core) neither scan nor write a frame; the M4 times the meter out."""
    s, sym = probe(span=4096)
    knobs(s, sym, 'CTRL_2719', 0x96000, 0, 0, 20)
    for _ in range(65):
        block(s, sym, 'ENTRY_2719', 0x97000, 0.5)
    assert s.rd(sym('FP_CUR')) == 0
    assert [s.rd(FRAME + w) for w in (200, 216, 217, 218, 250, 251)] == [0] * 6
    block(s, sym, 'ENTRY_2719', 0x96000, 0.5)
    assert s.rd(FRAME + 218) == 0x6B000014


def test_probe_meter_follows_the_last_core_switched_on():
    s, sym = probe()
    knobs(s, sym, 'CTRL_271A', 0x96000, 1, 0, 10)
    knobs(s, sym, 'CTRL_271A', 0x97000, 3, 0, 5)
    assert s.rd(sym('GR_CORE')) == 0x97000
    ctrl(s, sym, 'CTRL_271A', 0x97000, 102, 0)
    assert s.rd(sym('GR_CORE')) == 0x96000
    assert s.rd(sym('FAKE_CTRL')) == 0, 'the GR pids reach the stock control function'
    ctrl(s, sym, 'CTRL_271A', 0x97000, 5, 0)
    assert s.rd(sym('FAKE_CTRL')) == 0x777, 'a stock pid does not reach the stock control function'


def test_probe_deluxe_reads_the_core_gain():
    """For the Deluxe Comp the window is A = 1 / the core's gain (its pm word 1), B = 1."""
    s, sym = probe()
    knobs(s, sym, 'CTRL_271A', 0x96000, 0, 0, 20)
    for _ in range(64):
        block(s, sym, 'ENTRY_271A', 0x96000, 0.5, gain=0.25)
    assert u2f(s.rd(FRAME + 216)) == pytest.approx(4.0, rel=1 / 64)
    assert u2f(s.rd(FRAME + 217)) == 1.0


def test_probe_kinky_meter_uses_its_release():
    """Kinky Comp Release (pid 3) in ms becomes the window's coefficient, word 251; Attack (pid 2) only reaches the core."""
    s, sym = probe()
    knobs(s, sym, 'CTRL_2710', 0x96000, 0, 0, 20)
    ctrl(s, sym, 'CTRL_2710', 0x96000, 2, f2u(10.0))
    assert s.rd(sym('FAKE_CTRL')) == 0x777, 'Attack reaches the stock control function'
    s.wr(sym('FAKE_CTRL'), 0)
    ctrl(s, sym, 'CTRL_2710', 0x96000, 3, f2u(100.0))
    assert s.rd(sym('FAKE_CTRL')) == 0x777, 'Release reaches the stock control function'
    for _ in range(64):
        block(s, sym, 'ENTRY_2710', 0x96000, 0.5)
    rel = 1 - 2 * math.pi / 48 / 100
    assert u2f(s.rd(FRAME + 251)) == pytest.approx(rel ** 1024, rel=1e-3)
    assert s.rd(FRAME + 252) == 0, 'word 252 is no longer written'


def test_probe_opto_meter_takes_its_release():
    """The Ampeg Opto Comp's knobs send its core Release (pid 3): the meter's coefficient follows it."""
    s, sym = probe()
    knobs(s, sym, 'CTRL_2710', 0x96000, 0, 0, 20)
    ctrl(s, sym, 'CTRL_2710', 0x96000, 3, f2u(100.0))
    for _ in range(64):
        block(s, sym, 'ENTRY_2710', 0x96000, 0.5)
    rel = 1 - 2 * math.pi / 48 / 100
    assert u2f(s.rd(FRAME + 251)) == pytest.approx(rel ** 1024, rel=1e-3)


def test_probe_red_squeeze_meter_takes_la_release_without_any():
    """No Red Squeeze knob reaches its core: Release stays the LA Studio Comp's 500 ms."""
    s, sym = probe()
    knobs(s, sym, 'CTRL_2710', 0x96000, 0, 0, 20)
    for _ in range(64):
        block(s, sym, 'ENTRY_2710', 0x96000, 0.5)
    rel = u2f(s.rd(sym('LA_REL')))
    assert u2f(s.rd(FRAME + 251)) == pytest.approx(rel ** 1024, rel=1e-3)


@pytest.mark.parametrize('entry', ['ENTRY_2710', 'ENTRY_2719'])
def test_probe_core_output_gain_is_no_reduction(entry):
    """Issue #184: the shared code scales its output by state word 10, pid 6 in dB (Red Squeeze -10 dB); the meter showed it as
    10 dB of reduction at any level. The window's input peak takes the same gain, so only the core's own reduction is left."""
    s, sym = probe()
    knobs(s, sym, entry.replace('ENTRY', 'CTRL'), 0x96000, 0, 0, 20)
    for _ in range(64):
        block(s, sym, entry, 0x96000, 0.5, out_gain=10 ** (-10 / 20))
    assert u2f(s.rd(FRAME + 217)) / u2f(s.rd(FRAME + 216)) == pytest.approx(SCALE)


def test_probe_deluxe_ignores_state_word_10():
    """The Deluxe core's reading is its gain alone, whatever its state word 10 holds."""
    s, sym = probe()
    knobs(s, sym, 'CTRL_271A', 0x96000, 0, 0, 20)
    for _ in range(64):
        block(s, sym, 'ENTRY_271A', 0x96000, 0.5, gain=0.25, out_gain=10 ** (-10 / 20))
    assert u2f(s.rd(FRAME + 216)) == pytest.approx(4.0, rel=1 / 64)
    assert u2f(s.rd(FRAME + 217)) == 1.0


def test_probe_writes_only_the_words_the_m4_reads():
    """Frame words 200, 216..218, 250 and 251 (src/m4/gr.s's); the rest of the tail is left as it was."""
    s, sym = probe()
    for k in range(1, 255):
        s.wr(FRAME + k, 0x5A5A0000 + k)
    knobs(s, sym, 'CTRL_2719', 0x96000, 2, 1, 20)
    for _ in range(64):
        block(s, sym, 'ENTRY_2719', 0x96000, 0.5)
    written = {200, 216, 217, 218, 250, 251}
    assert all(s.rd(FRAME + k) == 0x5A5A0000 + k for k in range(1, 255) if k not in written)
    assert s.rd(FRAME + 200) == 0x600DF00D and s.rd(FRAME + 250) == 1


def test_probe_keeps_only_whole_frames():
    """A first word without its last word 255 on is no frame: neither listed nor written."""
    s, sym = probe(span=1024)
    s.wr(FRAME + 512, 0xFACEF00D)                         # no D00FECAF at +255
    s.wr(FRAME + 600, 0xF00DFACE)                         # the halfword-swapped frame, closed
    s.wr(FRAME + 600 + 255, 0xECAFD00F)
    knobs(s, sym, 'CTRL_2719', 0x96000, 0, 0, 20)
    for _ in range(64):
        block(s, sym, 'ENTRY_2719', 0x96000, 0.5)
    assert s.rd(sym('FP_N')) == 2
    assert s.rd(FRAME + 200) == 0x600DF00D and s.rd(FRAME + 600 + 200) == 0xF00D600D
    assert s.rd(FRAME + 512 + 200) == 0


def test_probe_full_core_table_replaces_entries_in_turn():
    s, sym = probe()
    for k in range(18):
        ctrl(s, sym, 'CTRL_271A', 0x90000 + k, 100, 1)
    states = [s.rd(sym('CORES') + 6 * e) for e in range(16)]
    assert states == [0x90010, 0x90011] + [0x90000 + k for k in range(2, 16)]


def test_probe_output_in_i1_for_a_core_that_says_so():
    """pid 103 = 1: the core's output overwrites its first input, so B is I1 after the call."""
    s, sym = probe()
    knobs(s, sym, 'CTRL_2719', 0x96000, 0, 0, 20)
    ctrl(s, sym, 'CTRL_2719', 0x96000, 103, 1)
    for _ in range(64):
        block(s, sym, 'ENTRY_2719', 0x96000, 0.5)
    assert u2f(s.rd(FRAME + 217)) == pytest.approx(0.5)  # the stand-in core leaves I1 as it was


def test_dsp_stays_small():
    """The GR meter's room in Block 3 (normal words), fc_slot in stock code (tools/block3.py STOCK_PM): other DSP features need
    what is left."""
    n_dm, n_pm = pc.dsp_size()
    assert n_dm + (n_pm + (n_pm & 1)) * 3 // 2 <= 740


# ---- --wrap-prim

def registry(entries):
    """An Entry 2 with an LDR block of tag 4 at 0x200000 holding 8-word primitive records."""
    words = [0] * 384 + [4, 8 * len(entries), 0x200000] + [w for e in entries for w in e] + [0, 0, 0]
    return struct.pack(f'<{len(words)}I', *words)


def test_wrap_prim_points_the_entry_at_ours():
    e2 = registry([[0x2700, 0, 0, 0, 0x600000, 0x8d000, 0, 0], [0x271a, 0, 0, 0, 0x6100bd, 0x8d9c9, 0, 0]])
    out = pa.wrap_primitive(e2, '0x271a:0x8d9c9', 0xc4ef8, ctrl=(0x6100bd, 0xc5000))
    assert out == pa.pack_init_l32(0x200008, [0x271a, 0, 0, 0, 0xc5000, 0xc4ef8, 0, 0])


def test_wrap_prim_refuses_a_stock_address_that_differs():
    e2 = registry([[0x271a, 0, 0, 0, 0x6100bd, 0x8d9c9, 0, 0]])
    with pytest.raises(SystemExit, match='process address'):
        pa.wrap_primitive(e2, '0x271a:0x8d342', 0xc4ef8)
    with pytest.raises(SystemExit, match='control function'):
        pa.wrap_primitive(e2, '0x271a:0x8d9c9', 0xc4ef8, ctrl=(0x60cc71, 0xc5000))
    with pytest.raises(SystemExit, match='not in the registry'):
        pa.wrap_primitive(e2, '0x2719:0x8d342', 0xc4ef8)


# ---- the DSP wrapper's place, beside NAM A2 Lite's kernel and the Metronome's

def dsp_ranges():
    """[start, end) normal-word ranges of the wrapper's data and code, beside two NAM slots."""
    dm, pm = block3.place('HX_GR', {})
    secs, _ = sasm.assemble(pc.dsp_asm(dm, pm), 'gr.asm')
    (n_dm,), (n_pm,) = ([len(s.words) for s in secs if s.kind == k and s.addr in (dm, pm)] for k in ('dm', 'pm'))
    return (dm, dm + n_dm), (pc.nw(pm), pc.nw(pm + n_pm + (n_pm & 1)))


def overlap(a, b):
    return a[0] < b[1] and b[0] < a[1]


def test_dsp_sits_in_the_room_nam_leaves():
    lo, hi = block3.room(2)
    (data, code) = dsp_ranges()
    assert lo <= data[0] and data[1] <= code[0] and code[1] <= hi
    assert not any(overlap(r, c) for r in (data, code) for c in block3.layout(2).claims())


def test_dsp_sits_under_the_metronome():
    env = {'HX_CLICK': '1', 'HX_GR': '1'}
    click = block3.place('HX_CLICK', env)[1]
    dm, pm = block3.place('HX_GR', env)
    n_pm = pc.dsp_size()[1]
    assert pc.nw(pm + n_pm + (n_pm & 1)) <= pc.nw(click) and 0x0e302c <= pm


def test_dsp_does_not_fit_beside_three_slots():
    assert block3.cost('HX_GR') > block3.words(3)
    assert block3.slots({'HX_GR': '1'}) == 2
    with pytest.raises(SystemExit, match='3 NAM slots leave 512'):
        block3.slots({'HX_GR': '1', 'HX_NAM_SLOTS': '3'})


def test_wraps_call_the_stock_code_the_wrapper_calls():
    _, syms = sasm.assemble(pc.dsp_asm(*pc.dsp_place()), 'gr.asm')
    assert dict(pc.WRAPS) == {0x271a: syms['ORIG'], 0x2719: syms['ORIG_2719'], 0x2710: syms['ORIG_2719']}
    assert {prim for _, prim in pc.COMP_MODELS} == set(dict(pc.WRAPS))


# ---- the stock 0x2710 core behind the wrapper, on the stock firmware

STATE, STACK = 0x7400, 0x7800                           # the core's state (I0), free of stock data; the C stack (I7)


def core_state(init):
    """State words 0..16 of a 0x2710 core as the stock init and control functions (0x60cf8e, VISA, which ssim does not run) leave
    them after the blob's init values: the control function takes pids 1..9 only."""
    lin = lambda v: 10 ** (v / 20) if v > -119 else 0.0     # noqa: E731
    coef = lambda ms: math.exp(-1 / (96 * ms))               # noqa: E731
    w = {0: -18.0, 1: 0.001, 5: coef(5), 6: coef(5), 7: coef(1000), 8: coef(1000), 9: coef(10), 10: 1.0, 12: 1.0, 13: 1.0,
         15: coef(20)}
    for pid, v in init.items():
        if pid == 1:
            w[0] = v
        elif pid in (2, 3, 7):
            w[{2: 5, 3: 7, 7: 9}[pid]] = coef(v)
        elif pid == 4:
            w[1] = max(0.001, lin(v))
        elif pid == 5:
            w[11] = lin(v)
        elif pid == 6:
            w[10] = lin(v)
        elif pid == 8:
            w[2] = 1 - v
        elif pid == 9:
            w[3], w[4] = v / 2, 1 / (2 * v) if v > 0 else 2 * v
    return [f2u(w.get(k, 0.0)) for k in range(16)] + [300]


@pytest.fixture(scope='module')
def stock_code():
    """(the stock Entry 2 as visa_dis.Image, the stock models as pmap.Firmware)."""
    import pmap
    import visa_dis
    stock_l6ia()
    return visa_dis.load(), pmap.Firmware(os.environ['HX_STOMP_HXF'])


@pytest.mark.firmware
@pytest.mark.parametrize('model', [m for m, prim in pc.COMP_MODELS if prim == 0x2710])
def test_stock_0x2710_core_reads_no_reduction_below_threshold(model, stock_code):
    """Issue #184: the Red Squeeze's core has init pid 6 = -10 dB, its output gain, and the meter read it as 10 dB of reduction
    from -75 dBFS up. The stock core with each model's init values, a -60 dBFS 220 Hz sine on both inputs: no reduction."""
    import pmap
    image, fw = stock_code
    init = next(c['init'] for c in pmap.model_report(fw, pa.find_model(fw.e3, model))['chain'] if c['type'] == '0x2710')
    s, sym = probe(image=image)
    for k, v in enumerate(core_state(init)):
        s.wr(STATE + k, v)
    s.wr(PMW, f2u(1.0))
    s.wr(PMW + 1, f2u(1.0))
    knobs(s, sym, 'CTRL_2710', STATE, 0, 0, 20)
    ctrl(s, sym, 'CTRL_2710', STATE, 103, 1)
    for b in range(128):
        for k in range(16):
            x = f2u(10 ** (-60 / 20) * math.sin(2 * math.pi * 220 * (16 * b + k) / 48000))
            s.wr(IN1 + k, x)
            s.wr(IN1 + 16 + k, x)                         # the core reads its second input 16 words on, from B1
        s.u[0x10], s.u[0x11], s.u[0x12], s.u[0x18], s.u[0x41], s.u[0x17] = STATE, IN1, IN1, PMW, IN1, STACK
        s.call(sym('ENTRY_2710'))
    assert u2f(s.rd(FRAME + 217)) / u2f(s.rd(FRAME + 216)) == pytest.approx(1.0, abs=0.012)   # within 0.1 dB

# ---- the compressor knobs, on the stock firmware

def stock_l6ia():
    stock = os.environ.get('HX_STOMP_HXF')
    if not stock:
        pytest.skip('HX_STOMP_HXF is not set')
    return pa.load_l6ia_from_any(stock)[0]


def test_gr_knob_names_and_values_fit_the_screen():
    # stock short names run to 8 characters ("Hi Shelf"); the 9-character "Meter Thk" did not display
    for _, _, short, labels, _ in pc.GR_KNOBS:
        assert len(short) <= 8 and all(len(v) <= 8 for v in labels)
    assert pc.GR_KNOBS[2][2:4] == ('Mtr Size', ('Off', 'S', 'M', 'L', 'XL'))


@pytest.fixture(scope='module')
def comp_patched():
    data = stock_l6ia()
    return data, pc.patch_comp(data, log=lambda *_: None)


@pytest.mark.firmware
@pytest.mark.parametrize('model, prim', pc.COMP_MODELS)
def test_comp_models_get_the_three_knobs(comp_patched, model, prim):
    data, new = comp_patched
    old_m = pa.find_model(pa.parse_entry3_full(pa.get_entry_swapped(data, 3)), model)
    m = pa.find_model(pa.parse_entry3_full(pa.get_entry_swapped(new, 3)), model)
    n = len(old_m['params'])
    assert [p['slot'] for p in m['params']] == list(range(1, n + 4))
    assert [p['name'] for p in m['params'][n:]] == [k[0] for k in pc.GR_KNOBS]
    # integer lists: their raw words, which the parser reads as floats
    assert [tuple(f2u(p[k]) for k in ('min', 'max', 'default')) for p in m['params'][n:]] == [(0, len(k[3]) - 1, k[4]) for k in pc.GR_KNOBS]
    assert [p['name'] for p in m['params'][:n]] == [p['name'] for p in old_m['params']]
    size = m['params'][n + 2]['meta']
    assert (size['displayNameShort'], size['0'], size['4'], size.get('5')) == ('Mtr Size', 'Off', 'XL', None)

    e4 = pa.get_entry_swapped(new, 4)
    w4 = struct.unpack(f'<{len(e4) // 4}I', e4)
    b = pa.entry4_blob.blob(w4, m['blob_index'])
    po, pl, pin, npin = b[6], b[7], b[10], b[11]
    pmw = b[po:po + pl]
    cores = pc.core_paths(b, pmw, [pmw[pmw[0] + 10 * k:pmw[0] + 10 * k + 10] for k in range(pmw[18])],
                          pa.entry4_blob.blob(w4, 0), prim)
    for pid in (100, 101, 102):     # a writer {the first core's path, pid, 1} for each knob
        assert any(tuple(pmw[k:k + 3]) == (cores[0][0], pid, 1) for k in range(len(pmw) - 2)), pid
    oris = [b[pin + 4 * k:pin + 4 * k + 4] for k in range(npin) if b[pin + 4 * k + 1] == pc.GR_PID + 3]
    assert len(oris) == len(cores) >= 1, 'one output record (pid 103) per compressor core'
    assert not pa.pmap_slots_without_param(e4, m['blob_index'], m['params'])


@pytest.mark.firmware
def test_kinky_core_is_0x2710_in_the_node_tree():
    """The Kinky Comp's composite says 0x2719, its node tree 0x2710: patch_comp finds its core only as 0x2710."""
    data = stock_l6ia()
    e3, e4 = pa.get_entry_swapped(data, 3), pa.get_entry_swapped(data, 4)
    m = pa.find_model(pa.parse_entry3_full(e3), 'HD2_CompressorKinkyCompMono')
    w4 = struct.unpack(f'<{len(e4) // 4}I', e4)
    b, b0 = pa.entry4_blob.blob(w4, m['blob_index']), pa.entry4_blob.blob(w4, 0)
    pmw = b[b[6]:b[6] + b[7]]
    nodes = [pmw[pmw[0] + 10 * k:pmw[0] + 10 * k + 10] for k in range(pmw[18])]
    assert pc.core_paths(b, pmw, nodes, b0, 0x2710)
    assert pc.core_paths(b, pmw, nodes, b0, 0x2719) == []



@pytest.mark.firmware
@pytest.mark.parametrize('model, n', (('HD2_CompressorOptoCompMono', 1), ('HD2_CompressorOptoCompStereo', 2),
                                      ('HD2_CompressorRedSqueezeMono', 1), ('HD2_CompressorRedSqueezeStereo', 2)))
def test_0x2710_cores_write_over_their_first_input(model, n):
    """The Opto's and Red Squeeze's node trees run 0x2710 on (audio, sidechain), its output over the audio, before the dry mix."""
    data = stock_l6ia()
    e3, e4 = pa.get_entry_swapped(data, 3), pa.get_entry_swapped(data, 4)
    m = pa.find_model(pa.parse_entry3_full(e3), model)
    w4 = struct.unpack(f'<{len(e4) // 4}I', e4)
    b, b0 = pa.entry4_blob.blob(w4, m['blob_index']), pa.entry4_blob.blob(w4, 0)
    pmw = b[b[6]:b[6] + b[7]]
    nodes = [pmw[pmw[0] + 10 * k:pmw[0] + 10 * k + 10] for k in range(pmw[18])]
    assert [(first, path is None) for path, first, _ in pc.core_paths(b, pmw, nodes, b0, 0x2710)] == [(1, 'RedSqueeze' in model)] * n


@pytest.mark.firmware
@pytest.mark.parametrize('model, slots', (('HD2_CompressorRochesterCompMono', [12]),
                                          ('HD2_CompressorRochesterCompStereo', [29, 22])))
def test_rochester_cores_are_the_deluxe_core_its_knobs_drive(model, slots):
    """The Rochester Comp runs 0x271a with no node-tree override, and Threshold, Ratio, Attack, Release and Knee reach each
    core as pids 1, 2, 3, 4 and 8, as on the Deluxe Comp, whose state the meter reads."""
    data = stock_l6ia()
    e3, e4 = pa.get_entry_swapped(data, 3), pa.get_entry_swapped(data, 4)
    m = pa.find_model(pa.parse_entry3_full(e3), model)
    w4 = struct.unpack(f'<{len(e4) // 4}I', e4)
    b, b0 = pa.entry4_blob.blob(w4, m['blob_index']), pa.entry4_blob.blob(w4, 0)
    assert all(t == 0xffffffff for _, t, _, _ in list(pa.entry4_blob.nodes(b))[1:])
    pmw = b[b[6]:b[6] + b[7]]
    nodes = [pmw[pmw[0] + 10 * k:pmw[0] + 10 * k + 10] for k in range(pmw[18])]
    cores = pc.core_paths(b, pmw, nodes, b0, 0x271a)
    assert [b[path + 1] for path, _, _ in cores] == slots
    for path, _, _ in cores:
        pids = {pmw[nd[0] + 1] for nd in nodes if nd[3] == 1 and pmw[nd[0]] == path}
        assert pids == {1, 2, 3, 4, 8}


def e2_words(data):
    e = pa.l6ia.parse(data)[2]
    raw = data[e['payload_off']: e['payload_off'] + e['payload_len']]
    return raw, list(struct.unpack(f'<{len(raw) // 4}I', raw))


@pytest.mark.firmware
def test_dsp_patch_points_each_core_and_its_control_function_at_the_wrapper():
    data = stock_l6ia()
    stock, _ = e2_words(data)
    _, words = e2_words(pc.patch_dsp(data, log=lambda *_: None))
    _, syms = sasm.assemble(pc.dsp_asm(*pc.dsp_place()), 'gr.asm')
    joined = f",{','.join(map(str, words))},"
    for prim, orig in pc.WRAPS:
        block = pa.wrap_primitive(stock, f'{prim:#x}:{orig:#x}', syms[f'ENTRY_{prim:X}'],
                                  (syms[f'ORIG_CTRL_{prim:X}'], syms[f'CTRL_{prim:X}']))
        assert f",{','.join(map(str, block))}," in joined, f'{prim:#x}'


DEFAULT_E3 = 0xf0d00            # the default build's Entry 3: amps load [verified on unit]; 0xf3888 drops every amp and preamp


@pytest.fixture(scope='module')
def added_then_comp():
    """(Entry 3 after add-model, after patch_comp too): add-model has moved the string section and model table to the tail."""
    added, _ = patch_click.add_click(stock_l6ia(), log=lambda *_: None)
    return pa.get_entry_swapped(added, 3), pa.get_entry_swapped(pc.patch_comp(added, log=lambda *_: None), 3)


@pytest.mark.firmware
def test_comp_patch_puts_the_strings_back_in_the_stock_tables_place(added_then_comp):
    before, after = added_then_comp
    h0, h1 = struct.unpack_from('<10I', before, 0), struct.unpack_from('<10I', after, 0)
    assert h0[3] > pc.STOCK_E3_END and h1[3] == pc.STR_HOME and h1[6] == h0[3]
    assert len(after) < len(before) - 0x10000


@pytest.fixture(scope='module')
def gated_then_comp():
    """(Entry 3 after patch_gate, after patch_comp too), with no add-model first: a NAM-off build with no Metronome."""
    import patch_gate
    gated = patch_gate.patch_gate(stock_l6ia(), log=lambda *_: None)
    return pa.get_entry_swapped(gated, 3), pa.get_entry_swapped(pc.patch_comp(gated, log=lambda *_: None), 3)


@pytest.mark.firmware
def test_comp_patch_grows_a_tail_string_section_in_place(gated_then_comp):
    # The v1.2.0 release's HX_NAM_SLOTS=0 HX_GR HX_FX_GATE build failed here: the section was at the tail, the model table home
    before, after = gated_then_comp
    h0, h1 = struct.unpack_from('<10I', before, 0), struct.unpack_from('<10I', after, 0)
    assert h0[3] > pc.STOCK_E3_END and h0[6] < h0[3] and (h1[3], h1[6]) == (h0[3], h0[6]) and h1[5] > h0[5]
    assert len(after) < DEFAULT_E3
    comps = {m for m, _ in pc.COMP_MODELS}
    view = lambda e3: [pc.models_view({'models': [m]}) for m in pa.parse_entry3_full(e3)['models'] if m['name'] not in comps]
    assert view(before) == view(after)
    assert pc.slot_lists(before) == pc.slot_lists(after)


@pytest.mark.firmware
def test_comp_patch_keeps_every_other_model_and_slot_list(added_then_comp):
    before, after = added_then_comp
    comps = {m for m, _ in pc.COMP_MODELS}
    view = lambda e3: [pc.models_view({'models': [m]}) for m in pa.parse_entry3_full(e3)['models'] if m['name'] not in comps]
    assert view(before) == view(after)
    assert pc.slot_lists(before) == pc.slot_lists(after)


@pytest.mark.firmware
def test_comp_patch_refuses_a_second_run(comp_patched):
    _, new = comp_patched
    with pytest.raises(AssertionError, match='has the knobs already'):
        pc.patch_comp(new, log=lambda *_: None)


# ---- the whole GR build, pinned as tests/test_firmware.py pins the default one

GR_BUILT_MD5 = {
    'HX_GR': '7e643beee19ebff65431d15331cd9240',
    'HX_GR HX_CLICK': '88347a0576a7ae37ad41a3fbd6a072bb',    # patch_click.py adds a model, which would drop knobs written before it
}


@pytest.mark.firmware
@pytest.mark.parametrize('flags', GR_BUILT_MD5)
def test_gr_build(tmp_path, flags):
    import hashlib
    import subprocess
    import sys
    stock = os.environ.get('HX_STOMP_HXF')
    if not stock:
        pytest.skip('HX_STOMP_HXF is not set')
    out = tmp_path / 'gr.hxf'
    env = {k: v for k, v in os.environ.items() if k not in ('HX_GR', 'HX_CLICK')} | {f: '1' for f in flags.split()}
    r = subprocess.run([sys.executable, str(ROOT / 'build.py'), stock, '-o', str(out), '--no-check', '--work', str(tmp_path / 'work')],
                       capture_output=True, text=True, cwd=ROOT, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    shown = 'gr, blocks_off, edit_keep, fs_xl_ids, hang_guard, led_resend, metronome, save_fix, splash; Entry 7; Entry 8' if 'HX_CLICK' in flags else 'gr, edit_keep, fs_xl_ids, hang_guard, led_resend, save_fix, splash; Entry 7; Entry 8'    # GR Meter's strip icons; the boot picture
    assert 'ALL OK' in r.stdout and f'Entry 0: features {shown}\n' in r.stdout
    assert r.stdout.count(': Mtr Position, Mtr Direction, Mtr Size on slots') == len(pc.COMP_MODELS)
    assert hashlib.md5(out.read_bytes()).hexdigest() == GR_BUILT_MD5[flags]
    assert len(pa.get_entry_swapped(pa.load_l6ia_from_any(str(out))[0], 3)) <= DEFAULT_E3


def build_steps(tmp_path, monkeypatch, unit, env):
    """The commands build.py's main() runs for `unit` with `env`, each step stubbed out."""
    import hashlib
    import importlib.util
    import sys
    spec = importlib.util.spec_from_file_location('customos_build', ROOT / 'build.py')
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    stock = tmp_path / 'stock.hxf'
    stock.write_bytes(b'not firmware')
    monkeypatch.setattr(build, 'STOCK_MD5', {hashlib.md5(stock.read_bytes()).hexdigest(): unit})
    for k in ('HX_GR', 'HX_CLICK'):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(build.os, 'replace', lambda *a: None)
    monkeypatch.setattr(build.os, 'remove', lambda *a: None)
    monkeypatch.setattr(sys, 'argv', ['build.py', str(stock), '-o', str(tmp_path / 'out.hxf'), '--no-check'])
    ran = []
    monkeypatch.setattr(build, 'run', lambda *a: ran.append(a[1:]) or 'ALL OK')
    build.main()
    return ran


@pytest.mark.parametrize('env', [{}, {'HX_CLICK': '1'}])
def test_gr_keeps_nam_on_two_slots_and_patches_last(tmp_path, monkeypatch, env):
    ran = build_steps(tmp_path, monkeypatch, 'HX_Stomp', {'HX_GR': '1'} | env)
    kernel = next(a for a in ran if a[0] == 'tools/sharc/nam_multi.py')
    assert kernel[kernel.index('--slots') + 1] == '2'
    patch = next(a for a in ran if a[:2] == ('tools/patch_amp.py', 'patch'))
    assert '--wrap-prim' not in patch and patch[patch.index('--asm') + 1].endswith('nam_lite.asm')
    assert [a[0] for a in ran][-3:] == ['tools/patch_comp.py', 'tools/l6ia_verify.py', 'tools/hxf.py']


def test_without_gr_nam_keeps_three_slots(tmp_path, monkeypatch):
    ran = build_steps(tmp_path, monkeypatch, 'HX_Stomp', {})
    assert '--slots' not in next(a for a in ran if a[0] == 'tools/sharc/nam_multi.py')


# ---- the feature: its hooks on the stock firmware

@pytest.mark.firmware
def test_gr_feature_chains_its_five_hooks():
    import features.gr as gr
    e0 = pa.get_entry_swapped(stock_l6ia(), 0)
    mods = features.load()
    others = lambda n: pa.get_entry_swapped(stock_l6ia(), n)     # the boot picture reads Entry 8
    plain, _ = pm.menu_entry0(e0, mods, {}, others=others)
    new, on = pm.menu_entry0(e0, mods, {'HX_GR': '1'}, others=others)
    assert 'gr' in [features.name(m) for m in on]
    segs, psegs = pa._parse_e0_segments(new), pa._parse_e0_segments(plain)

    def u32(e, s, va):
        o = pa._e0_vaddr_to_foff(s, va, 4)
        return struct.unpack('<I', e[o:o + 4])[0]

    for lit, stock in ((gr.RX_CB_LIT, gr.RX_CB), (gr.HOME_PAINT_LIT, gr.HOME_PAINT), (gr.EDIT_PAINT_LIT, gr.EDIT_PAINT),
                       (gr.VIEW_PAINT_LIT, gr.VIEW_PAINT)):
        assert u32(plain, psegs, lit) == stock
        stub = u32(new, segs, lit)
        assert stub != stock and stub & 1
    o = pa._e0_vaddr_to_foff(segs, gr.HOME_CTOR_CALL, 4)
    assert new[o:o + 4] != pm.bl(gr.HOME_CTOR_CALL, gr.HOME_CTOR)


@pytest.mark.firmware
def test_xl_gr_build_chains_receive_play_and_edit_painters():
    import features.gr as gr
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    load = lambda n: pa.get_entry_swapped(archive, n)
    entries, enabled = pm.menu_entries(load, features.load(), {'HX_GR': '1'}, setting_ids.by_name(), layout=pm.XL_MENU)
    assert 'gr' in [features.name(feature) for feature in enabled]
    patched, stock = reader(entries[0]), reader(load(0))
    for site in (gr.XL.rx_cb_lit, gr.XL.play_paint_lit, gr.XL.edit_paint_lit, gr.PEDAL_PAINT_LIT):
        assert patched(site, 4) != stock(site, 4), hex(site)
    assert struct.unpack('<I', stock(gr.PEDAL_PAINT_LIT, 4))[0] == gr.PEDAL_PAINT, 'Pedal Edit, the view MODE held opens'
    for site, original in [*((s, gr.WIDGET_LOCK) for s in gr.PEDAL_LOCKS), *((s, gr.VIEW_SYNC) for s in gr.PEDAL_SYNCS)]:
        assert stock(site, 4) == pm.bl(site, original) and patched(site, 4) != stock(site, 4), hex(site)


@pytest.mark.firmware
def test_comp_names_are_the_models_in_the_model_table():
    """The names the Edit view looks for are the stock Entry 3's, and each is a model the cost table prices by it."""
    import features.gr as gr
    names = gr.comp_names(pa.get_entry_swapped(stock_l6ia(), 3))
    assert tuple(names) == COMP_NAMES
    e0 = pa.get_entry_swapped(stock_l6ia(), 0)
    segs = pa._parse_e0_segments(e0)
    base = struct.unpack_from('<I', e0, pa._e0_vaddr_to_foff(segs, 0x28e01c08, 4))[0]     # the Static Model Table
    o = pa._e0_vaddr_to_foff(segs, base, 12 * 823)
    keys = {struct.unpack_from('<I', e0, o + 12 * i)[0] for i in range(823)}
    assert set(names) <= keys


# ---- the M4 meter, in unicorn

MODULE, FRAME_VA = 0x28e60000, 0x28e80000                # where the module and a frame sit in the emulator's SDRAM
NUMBOX = 0x28e88000                                     # where numbox.s sits
COMP_NAMES = (671, 2699, 656, 2700, 1317, 2985, 1981, 3085, 1508, 3010, 669, 2701)     # gr.comp_names() of the stock Entry 3
SET_COLOR, SET_POS, SET_SIZE, GET_VALUE, REDRAW = 0x28e24b98, 0x28e24af0, 0x28e24b28, 0x28e1f844, 0x28db8508
LOCK, UNLOCK = 0x28e24970, 0x28e24ae8
SETTERS = (SET_COLOR, SET_POS, SET_SIZE)
DIVIDER = 0x2812a594
OCT = 256 / (20 * math.log10(2))                         # 1/256 octaves per dB


def rot16(u):
    """A word as the M4 reads it from a frame: halfwords swapped."""
    return ((u << 16) | (u >> 16)) & 0xffffffff


def swapped(x):
    return rot16(f2u(x))


def with_numbox(m4emu):
    """numbox.s assembled for NUMBOX -> (its code, the numbox.inc that names it to gr.s), as tools/numbox.py builds them."""
    import numbox
    code, sym = m4emu.assemble(numbox.MODULE, [], {}, inc=numbox.module_inc())
    return code, numbox.inc({k: NUMBOX + v for k, v in sym.items()})


class Meter:
    """gr.s in tests/m4emu.py, numbox.s beside it: the stock widget setters write the widget as the firmware's do."""

    def __init__(self, m4emu):
        import features.gr as gr
        box_code, box_inc = with_numbox(m4emu)
        code, self.sym = m4emu.assemble('src/m4/gr.s', [gr], setting_ids.by_name(),
                        inc={**gr.inc(COMP_NAMES), 'gr_profile.inc': gr.profile_inc(gr.STOMP), **box_inc})
        m = self.m = m4emu.M4(code, MODULE)
        m.load(NUMBOX, box_code)
        self.values = {}                                # setting ID -> the value GET_VALUE gives, 0 for any other
        m.stub(SET_COLOR, lambda m: m.u32(m.reg('r0'), m.reg('r1')))
        m.stub(SET_POS, lambda m: m.write(m.reg('r0') + 4, struct.pack('<2I', m.reg('r1'), m.reg('r2'))))
        m.stub(SET_SIZE, lambda m: m.write(m.reg('r0') + 12, struct.pack('<2I', m.reg('r1'), m.reg('r2'))))
        m.stub(GET_VALUE, lambda m: (m.u32(m.reg('r1') + 4, self.values.get(m.reg('r0'), 0)), m.reg('r0', 0)))
        m.stub(REDRAW)
        m.stub(LOCK)
        m.stub(UNLOCK)

    def call(self, sym, *args):
        """(r0, r2) after the module's function sym."""
        r0 = self.m.call(MODULE + self.sym[sym], *args)
        return r0, self.m.reg('r2')

    def word(self, sym, k=0):
        return self.m.u32(MODULE + self.sym[sym] + 4 * k)

    def setters(self):
        """The widget setters the last frame called."""
        return [at for at, _ in self.m.log if at in SETTERS]

    def frame(self, a_peak, b_peak, window, pos=0, dir_=0, thk=4, release=0.5, knobs=True):
        w = [0] * 256
        w[200] = 0xf00d600d
        w[218] = rot16(0x6B000000 | pos << 16 | dir_ << 8 | thk) if knobs else 0
        w[216], w[217], w[250], w[251] = swapped(a_peak), swapped(b_peak), window, swapped(release)
        self.m.write(FRAME_VA, struct.pack('<256I', *w))
        self.m.log.clear()
        self.call('frame', 0, FRAME_VA)
        self.call('layout')                             # the paint that the frame's redraw request brings

    def colours(self, pos):
        """The colours of the ten lights, left to right, of Top (1) or Middle (0, the divider's four segments then ours)."""
        if pos == 0:
            segs = [DIVIDER + 0x1c * k for k in range(4)] + [MODULE + self.sym['widgets'] + 0x1c * (40 + k) for k in range(6)]
        else:
            segs = [MODULE + self.sym['widgets'] + 0x1c * (10 * (pos - 1) + k) for k in range(10)]
        return [self.m.u32(s) for s in segs]


def lit(m, pos=1):
    """The lights the meter shows: at Middle the Home widgets lit; at an edge, where Home draws them into the framebuffer after its
    paint (home_fb), the count the frame laid out."""
    if pos == 0:
        return sum(1 for c in m.colours(0) if c)
    layout = m.word('data', 10)
    return layout & 15 if layout >> 31 else 0


def test_m4_log_maths(m4emu):
    m = Meter(m4emu)
    for x in (1.0, 0.5, 0.3, 1e-3, 1.7):
        got, _ = m.call('lg', swapped(x))
        assert got == pytest.approx(256 * math.log2(x) + 32512, abs=0.14 * OCT)


@pytest.mark.parametrize('db', [0.0, 3.0, 6.0, 12.0, 30.0])
def test_m4_grdb(db, m4emu):
    m = Meter(m4emu)
    _, r2 = m.call('grdb', swapped(0.5), swapped(0.5 * 10 ** (-db / 20)))
    assert r2 == pytest.approx(min(db * OCT, 1500), abs=0.3 * OCT)


def test_m4_grdb_gate_at_minus_72_db(m4emu):
    m = Meter(m4emu)
    _, r2 = m.call('grdb', swapped(10 ** (-75 / 20)), swapped(10 ** (-80 / 20)))
    assert r2 == 0xffffffff
    _, r2 = m.call('grdb', swapped(10 ** (-70 / 20)), swapped(10 ** (-75 / 20)))
    assert r2 == pytest.approx(5 * OCT, abs=0.3 * OCT)


def test_xl_gr_frame_uses_xl_window_order_and_redraw_profile(m4emu):
    import features.gr as gr
    code, symbols = m4emu.assemble('src/m4/gr.s', [], {},
                                   inc={**gr.inc(COMP_NAMES), 'gr_profile.inc': gr.profile_inc(gr.XL)},
                                   layout=pm.XL_MENU)
    m = m4emu.M4(code, MODULE)
    m.stub(gr.XL.redraw)
    words = [0] * 256
    words[200] = 0xf00d600d
    words[218] = rot16(0x6b000000 | 20)
    words[216], words[217], words[250], words[251] = swapped(1.0), swapped(10 ** (-6 / 20)), rot16(1), swapped(0.5)
    m.write(FRAME_VA, struct.pack('<256I', *words))
    for _ in range(64):
        m.call(MODULE + symbols['frame'], 0, FRAME_VA)
    data = MODULE + symbols['data']
    assert m.u32(data + 20) == 1
    assert m.u32(data + 40) & 0x80000000
    redraws = m.calls(gr.XL.redraw)
    assert redraws and redraws[0][:2] == (1, 1), 'XL requests both display lists'


def test_xl_gr_pedal_edit_transitions_take_the_view_mutex_first(m4emu):
    """Pedal Edit's transitions lock the widget lock and then the view-list mutex, the paint task the other way round: with the
    meter repainting that view too, the chain stubs take the mutex first and release it after the sync."""
    import features.gr as gr
    code, symbols = m4emu.assemble('src/m4/gr.s', [], {},
                                   inc={**gr.inc(COMP_NAMES), 'gr_profile.inc': gr.profile_inc(gr.XL)},
                                   layout=pm.XL_MENU)
    m = m4emu.M4(code, MODULE)
    lock_cave, sync_cave = MODULE + 0x40000, MODULE + 0x40100
    m.load(lock_cave, pm.chain_cave(lock_cave, gr.WIDGET_LOCK, [MODULE + symbols['gr_view_lock']], []))
    m.load(sync_cave, pm.chain_cave(sync_cave, gr.VIEW_SYNC, [], [MODULE + symbols['gr_view_unlock']]))
    for fn in (gr.MUTEX_LOCK, gr.WIDGET_LOCK, gr.VIEW_SYNC, gr.MUTEX_UNLOCK):
        m.stub(fn)
    m.call(lock_cave)
    m.call(sync_cave)
    assert [(fn, regs[0]) for fn, regs in m.log] == [
        (gr.MUTEX_LOCK & ~1, gr.VIEW_MUTEX), (gr.WIDGET_LOCK, 0), (gr.VIEW_SYNC, 0), (gr.MUTEX_UNLOCK & ~1, gr.VIEW_MUTEX)]


def test_xl_gr_play_overlay_draws_lights_into_the_framebuffer(m4emu):
    import features.gr as gr
    code, symbols = m4emu.assemble('src/m4/gr.s', [], {},
                                   inc={**gr.inc(COMP_NAMES), 'gr_profile.inc': gr.profile_inc(gr.XL)},
                                   layout=pm.XL_MENU)
    m = m4emu.M4(code, MODULE)
    m.write(FB, bytes(320 * 240 * 2))
    data = MODULE + symbols['data']
    layout = 0x80000000 | (1 << 8) | (20 << 24) | 3
    m.u32(data + 40, layout)
    m.call(MODULE + symbols['gr_play'], FB, 0)
    pixel = lambda x, y: struct.unpack('<H', m.read(FB + 2 * (240 * x + y), 2))[0]
    assert m.u32(data + 48) == layout
    assert pixel(0, 220) == rgb565(0x00ff00)
    assert pixel(32, 220) == rgb565(0x66ff00)
    assert pixel(96, 220) == 0
    assert m.u32(MODULE + symbols['gr_line_middle']) == 0

    middle = 0x80000000 | (20 << 24) | 3
    m.u32(data + 40, middle)
    m.call(MODULE + symbols['gr_play'], FB, 0)
    assert m.u32(MODULE + symbols['gr_line_middle']) == 1

    selected_id = [3]
    m.stub(gr.XL.selected, lambda machine: machine.reg('r0', selected_id[0]))
    m.stub(gr.XL.dsp_lock)
    m.stub(gr.XL.dsp_unlock)
    m.u32(gr.XL.dsp_ptr, DSP)
    m.u32(DSP + 0x4400, BLOCKS)
    m.u32(DSP + 0x14 + 0x54 * 2, 7)
    block_object = BLOCKS + 0x100 * 2
    m.u32(BLOCKS + 0x24 + 4 * 7, block_object)
    m.u8(block_object + 5, 1)
    m.u32(block_object + 0x54, COMP_NAMES[0])
    top = 0x80000000 | (1 << 8) | (20 << 24) | 3
    m.u32(data + 40, top)
    m.u8(gr.XL_PANEL, gr.XL_EDIT_PANEL)
    m.call(MODULE + symbols['gr_edit'], FB, 0x2812a0a0)
    assert pixel(0, 220) == rgb565(0x00ff00)

    selected_id[0] = 4
    m.u32(BLOCKS + 0x14 + 0x54 * 3, 8)
    other = BLOCKS + 0x100 * 3
    m.u32(BLOCKS + 0x24 + 4 * 8, other)
    m.u8(other + 5, 1)
    m.u32(other + 0x54, 1234)
    m.call(MODULE + symbols['gr_edit'], FB, 0x2812a0a0)
    assert pixel(0, 220) == 0


class XlMeter:
    """The XL module in unicorn over a framebuffer of one colour, with a compressor selected in the Edit view."""
    GROUND = 0x1234

    def __init__(self, m4emu, gr):
        code, self.sym = m4emu.assemble('src/m4/gr.s', [], {},
                                        inc={**gr.inc(COMP_NAMES), 'gr_profile.inc': gr.profile_inc(gr.XL)},
                                        layout=pm.XL_MENU)
        self.gr, self.m = gr, m4emu.M4(code, MODULE)
        self.m.write(FB, struct.pack('<H', self.GROUND) * (320 * 240))
        self.selected = [3]
        self.m.stub(gr.XL.selected, lambda machine: machine.reg('r0', self.selected[0]))
        self.m.stub(gr.XL.dsp_lock)
        self.m.stub(gr.XL.dsp_unlock)
        self.m.u32(gr.XL.dsp_ptr, DSP)
        self.m.u32(DSP + 0x4400, BLOCKS)
        self.m.u32(DSP + 0x14 + 0x54 * 2, 7)
        block = BLOCKS + 0x100 * 2
        self.m.u32(BLOCKS + 0x24 + 4 * 7, block)
        self.m.u8(block + 5, 1)
        self.m.u32(block + 0x54, COMP_NAMES[0])
        self.panel(0)

    def panel(self, panel):
        self.m.u8(self.gr.XL_PANEL, panel)

    def show(self, t, pos=0):
        """Every light lit at Position pos (Middle 0), t px."""
        self.m.u32(MODULE + self.sym['data'] + 40, 0x80000000 | (pos << 8) | (t << 24) | 10)

    def paint(self, view):
        self.m.call(MODULE + self.sym['gr_' + view], FB, 0x2812a0a0)
        return self

    def rows(self, x=0):
        """The bottom-up rows of column x that are not the ground."""
        col = struct.unpack('<240H', self.m.read(FB + 2 * 240 * x, 480))
        return [y for y, c in enumerate(col) if c != self.GROUND]

    def line_middle(self):
        return self.m.u32(MODULE + self.sym['gr_line_middle'])


def bottom_up(rows):
    first, last = rows
    return list(range(239 - last, 240 - first))


@pytest.mark.parametrize('t', [5, 10, 15, 20])
def test_xl_gr_middle_sits_on_the_play_line(m4emu, t):
    """XL Play's middle line (the Breathing Line's, rows 84..85) is 36 rows above Edit's: Middle centres on it there, inside the
    13 rows (77..89) between the preset name and the tiles, at most M's 10 px; Edit keeps its place and every size."""
    import features.gr as gr
    meter = XlMeter(m4emu, gr)
    meter.show(t)
    play = meter.paint('play').rows()
    assert play == bottom_up(gr.xl_play_middle_rows(t))
    assert 77 <= gr.xl_play_middle_rows(t)[0] and gr.xl_play_middle_rows(t)[1] <= 89
    first, last = gr.xl_play_middle_rows(t)
    assert first + last in (84 + 85, 84 + 85 - 1), 'centred on the line'
    assert meter.line_middle() == 1
    meter.panel(gr.XL_EDIT_PANEL)
    lo, hi = gr.middle_rows(t)
    assert meter.paint('edit').rows() == list(range(lo, hi + 1)), 'Edit at its old place, its whole size'


def test_xl_gr_play_lift_keeps_top_bottom_left_right(m4emu):
    """Only Middle moves in Play: the edges stay where they were."""
    import features.gr as gr
    meter = XlMeter(m4emu, gr)
    meter.show(20, pos=1)
    assert meter.paint('play').rows() == list(range(220, 240))
    meter.show(20, pos=3)
    assert meter.paint('play').rows() == list(range(0, 20))


def test_xl_gr_erases_where_it_drew_across_views(m4emu):
    """Lights drawn in Play come off at Play's rows when the next paint is Edit's, and the other way round."""
    import features.gr as gr
    meter = XlMeter(m4emu, gr)
    meter.show(10)
    assert meter.paint('play').rows()
    meter.selected[0] = 4                   # Edit on a block the meter doesn't measure: nothing to draw, only the erase
    meter.panel(gr.XL_EDIT_PANEL)
    assert meter.paint('edit').rows() == []
    meter.selected[0] = 3
    assert meter.paint('edit').rows()
    meter.panel(0)
    meter.m.u32(MODULE + meter.sym['data'] + 40, 0)
    assert meter.paint('play').rows() == []


@pytest.mark.parametrize('panel', [2, 10])
def test_xl_gr_draws_nothing_under_another_panel(m4emu, panel):
    """The Menu (panel 2) or another panel over Play or Edit: their paints run on under it, and the lights stay off it; Pedal
    Edit's panel over Play is Play's."""
    import features.gr as gr
    meter = XlMeter(m4emu, gr)
    meter.show(10)
    assert meter.paint('play').rows()
    meter.panel(panel)
    assert meter.paint('play').rows() == [] and meter.line_middle() == 0
    meter.panel(gr.XL_PEDAL_PANEL)
    assert meter.paint('play').rows() == bottom_up(gr.xl_play_middle_rows(10))
    meter.panel(gr.XL_EDIT_PANEL)
    assert meter.paint('edit').rows()
    meter.panel(panel)
    assert meter.paint('edit').rows() == [] and meter.line_middle() == 0


@pytest.mark.firmware
def test_xl_gr_composes_with_bpm_dsp_and_breathing_line():
    import features.gr as gr
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    entries, enabled = pm.menu_entries(lambda n: pa.get_entry_swapped(archive, n), features.load(),
                                       {'HX_GR': '1', 'HX_BPM': '1', 'HX_DSP_METER': '1',
                                        'HX_BREATHING_LINE': '1', 'HX_REAL_NAMES': '1'},
                                       setting_ids.by_name(), layout=pm.XL_MENU)
    names = {features.name(feature) for feature in enabled}
    assert {'gr', 'bpm', 'dsp_meter', 'breathing_line', 'real_names'} <= names
    read, stock = reader(entries[0]), reader(pa.get_entry_swapped(archive, 0))
    for site in (gr.XL.rx_cb_lit, gr.XL.play_paint_lit, gr.XL.edit_paint_lit, gr.PEDAL_PAINT_LIT, *gr.PEDAL_LOCKS,
                 *gr.PEDAL_SYNCS):
        assert read(site, 4) != stock(site, 4), hex(site)


LIGHTS_DB = (1, 2, 3, 4, 6, 8, 10, 14, 19, 25)


def test_m4_light_table(m4emu):
    m = Meter(m4emu)
    table = struct.unpack('<10H', m.m.read(MODULE + m.sym['lights'], 20))
    assert table == tuple(round(db * OCT) for db in LIGHTS_DB)


@pytest.mark.parametrize('n', range(10))
def test_m4_light_thresholds(n, m4emu):
    """Light n + 1 comes on between 0.25 dB below its step and 0.25 dB above it, in its colour."""
    for db, lights in ((LIGHTS_DB[n] - 0.25, n), (LIGHTS_DB[n] + 0.25, n + 1)):
        m = Meter(m4emu)
        m.frame(1.0, 10 ** (-db / 20), window=1, pos=0)
        assert lit(m, 0) == lights, db
        assert m.colours(0)[:lights] == [m.word('colours', k) for k in range(lights)]


def test_m4_reverse_fills_from_the_other_end(m4emu):
    m = Meter(m4emu)
    m.frame(1.0, 10 ** (-4.5 / 20), window=1, pos=0, dir_=1)
    assert [bool(c) for c in m.colours(0)] == [False] * 6 + [True] * 4


def test_m4_rise_is_instant_and_silence_decays_at_release(m4emu):
    m = Meter(m4emu)
    m.frame(1.0, 10 ** (-12 / 20), window=1)
    assert (m.word('data') >> 16) == pytest.approx(12 * OCT, abs=0.3 * OCT)
    m.frame(1e-5, 1e-5, window=2, release=0.5)            # below -72 dB: the reduction recovers at the Release coefficient
    assert (m.word('data') >> 16) == pytest.approx(6 * OCT, abs=0.3 * OCT)
    m.frame(1e-5, 1e-5, window=2, release=0.5)            # a repeated window changes nothing
    assert (m.word('data') >> 16) == pytest.approx(6 * OCT, abs=0.3 * OCT)


def test_m4_setters_only_on_a_change(m4emu):
    m = Meter(m4emu)
    m.frame(1.0, 10 ** (-6.5 / 20), window=1, pos=0)
    assert m.setters()
    m.frame(1.0, 10 ** (-6.5 / 20), window=2, pos=0)
    assert m.setters() == []
    m.frame(1.0, 10 ** (-8.5 / 20), window=3, pos=0)
    assert m.setters() == [SET_COLOR]


@pytest.mark.parametrize('pos', range(5))
def test_m4_widgets_change_only_in_the_paint_under_the_widget_lock(m4emu, pos):
    """The frame runs on the DSP stream's thread: it only records the layout, and the paint applies it inside one lock and unlock."""
    m = Meter(m4emu)
    widget_calls = (LOCK, UNLOCK) + SETTERS
    for window, b in ((1, 10 ** (-8.5 / 20)), (2, 10 ** (-20 / 20)), (3, 1.0)):
        m.frame(1.0, b, window=window, pos=pos)
        seq = [at for at, _ in m.m.log if at in widget_calls]
        assert seq[0] == LOCK and seq[-1] == UNLOCK and seq.count(LOCK) == seq.count(UNLOCK) == 1
        assert [at for at, _ in m.m.log if at in (GET_VALUE, LOCK)] == [GET_VALUE] * 3 + [LOCK], 'the settings are read outside the lock'
    m.m.log.clear()
    w = [0] * 256
    w[200], w[218], w[216], w[217], w[250] = 0xf00d600d, rot16(0x6B000000 | pos << 16 | 20), swapped(1.0), swapped(0.1), 9
    m.m.write(FRAME_VA, struct.pack('<256I', *w))
    m.call('frame', 0, FRAME_VA)
    assert not [at for at, _ in m.m.log if at in widget_calls], 'the frame calls no setter and takes no lock'
    assert m.word('data', 4) == 1 or m.m.calls(REDRAW), 'a changed layout asks for a repaint'


def test_m4_repaints_wait_while_footswitch_view_holds_the_meter(m4emu):
    """Footswitch View sets data + gr.HELD after each paint under its screen (footswitch_view.py HOLDS): the frames go on, but no
    repaint is asked for; the next Home paint's layout lets it go, and the waiting repaint is asked for."""
    import features.gr as gr
    m = Meter(m4emu)

    def frames(n):
        asked = 0
        for k in range(n):
            w = [0] * 256
            w[200], w[218] = 0xf00d600d, rot16(0x6B000000 | 1 << 16 | 4)
            w[216], w[217], w[250], w[251] = swapped(1.0), swapped(10 ** (-(k % 20) / 20)), k + 2, swapped(0.5)
            m.m.write(FRAME_VA, struct.pack('<256I', *w))
            m.m.log.clear()
            m.call('frame', 0, FRAME_VA)
            asked += len(m.m.calls(REDRAW))
        return asked

    m.frame(1.0, 0.5, window=1, pos=1)
    assert frames(64) > 0
    m.m.u32(MODULE + m.sym['data'] + gr.HELD, 1)
    assert frames(64) == 0
    m.call('layout')
    assert m.word('data', gr.HELD // 4) == 0
    assert frames(64) > 0


def test_an_edit_paint_lets_footswitch_views_hold_go(m4emu):
    """Footswitch View holds the meter only while its screen shows, and an Edit view's paint means it doesn't: edit clears data +
    gr.HELD, so leaving the screen straight into Edit leaves no frozen meter there. Another list A view's paint leaves it."""
    import features.gr as gr
    e = Edit(m4emu)
    held = MODULE + e.sym['data'] + gr.HELD
    for half in (EDIT_B, EDIT_A):
        e.m.u32(held, 1)
        e.paint(half)
        assert e.m.u32(held) == 0
    e.m.u32(held, 1)
    e.call('edit_params', FB, BROWSER)
    assert e.m.u32(held) == 1


def test_m4_shown_word_says_whether_the_meter_shows(m4emu):
    """The breathing line reads data + gr.SHOWN (tools/features/breathing_line.py): nonzero while the meter shows."""
    import features.gr as gr
    m = Meter(m4emu)
    m.frame(1.0, 0.5, window=1, pos=1)
    assert m.word('data', gr.SHOWN // 4) == 1
    m.frame(1.0, 0.5, window=2, pos=1, thk=0)
    assert m.word('data', gr.SHOWN // 4) == 0
    m.frame(1.0, 0.5, window=3, pos=0)
    assert m.word('data', gr.SHOWN // 4) == 1
    m.frame(1.0, 0.5, window=4, knobs=False)
    assert m.word('data', gr.SHOWN // 4) == 0


def test_m4_layout_word_says_where_the_meter_shows_and_how_thick(m4emu):
    """The EXP display reads data + gr.LAYOUT while data + gr.SHOWN is set (tools/features/exp_display.py): Position, as
    gr.POSITIONS names it, in bits 8..15 and Mtr Size in px in bits 24..30."""
    import features.gr as gr
    assert gr.POSITIONS == ('Middle', 'Top', 'Left', 'Bottom', 'Right')
    m = Meter(m4emu)
    window = 0
    for pos, want in ((0, 0), (1, 1), (2, 2), (3, 3), (4, 4), (6, 4)):
        for thk, px in ((1, 5), (2, 10), (3, 15), (4, 20), (7, 20)):
            window += 1
            m.frame(1.0, 0.5, window=window, pos=pos, thk=thk)
            layout = m.word('data', gr.LAYOUT // 4)
            assert m.word('data', gr.SHOWN // 4) == 1 and layout >> 31 == 1
            assert (layout >> 8 & 0xff, layout >> 24 & 0x7f) == (want, px), (pos, thk)
    m.frame(1.0, 0.5, window=window + 1, pos=2, thk=0)
    assert m.word('data', gr.SHOWN // 4) == 0 and m.word('data', gr.LAYOUT // 4) == 0
    m.frame(1.0, 0.5, window=window + 2, pos=2, thk=4)
    m.frame(1.0, 0.5, window=window + 3, knobs=False)
    assert m.word('data', gr.SHOWN // 4) == 0 and m.word('data', gr.LAYOUT // 4) == 0


def test_m4_middle_rows_are_the_rows_the_middle_lights_fill(m4emu):
    """gr.middle_rows(t), which the EXP display keeps its value clear of: each Middle light's widget, as layout places it, at y and
    t px high, which the rectangle widgets' layer 6 (the ROM fill's anchor 6) fills over rows [y - t, y)."""
    import features.gr as gr
    m = Meter(m4emu)
    for window, (thk, t) in enumerate(zip((1, 2, 3, 4), gr.SIZES), 1):
        m.frame(1.0, 0.5, window=window, pos=0, thk=thk)
        widgets = [DIVIDER + 0x1c * k for k in range(4)] + [MODULE + m.sym['widgets'] + 0x1c * (40 + k) for k in range(6)]
        for w in widgets:
            y, _, h = struct.unpack('<3I', m.m.read(w + 8, 12))
            assert (h, y - h, y - 1) == (t, *gr.middle_rows(t)), (t, hex(w))


def test_m4_off_without_knobs_or_at_thickness_0(m4emu):
    m = Meter(m4emu)
    m.frame(1.0, 0.1, window=1, pos=1, thk=0)
    assert lit(m) == 0
    m.frame(1.0, 0.1, window=2, pos=1, knobs=False)
    assert lit(m) == 0


@pytest.mark.parametrize('thk, px', [(1, 5), (2, 10), (3, 15), (4, 20), (7, 20)])
def test_m4_mtr_size_steps_are_5_px(m4emu, thk, px):
    # 7: a preset saved when the knob was Mtr Thk 0..20
    m = Meter(m4emu)
    m.frame(1.0, 0.1, window=1, pos=0, thk=thk)
    assert m.m.u32(DIVIDER + 16) == px


def test_m4_handlers_through_the_chain_stubs(m4emu):
    """On their shared hooks the stock callback and paint still run, once, with the hook's arguments: every erase before the
    stock paint, every draw after it, as the stock paint does."""
    import features.gr as gr
    mt = Meter(m4emu)
    m, cave, home = mt.m, 0x28e70000, 0x28e90000
    erase, draw, lock, unlock = 0x28e24b40, 0x28e24b58, 0x28e24970, 0x28e24ae8
    for fn in (gr.RX_CB, gr.HOME_PAINT, erase, draw, lock, unlock, 0x28e24b00, 0x28dc87cc):
        m.stub(fn)
    m.load(cave, pm.chain_cave(cave, gr.RX_CB & ~1, [MODULE + mt.sym['frame']], []))
    m.write(FRAME_VA, bytes(1024))
    m.call(cave, 7, FRAME_VA, 8, 9)
    assert m.calls(gr.RX_CB) == [(7, FRAME_VA, 8, 9)]

    m.log.clear()
    paint = cave + 0x100
    m.load(paint, pm.chain_cave(paint, gr.HOME_PAINT & ~1, [MODULE + mt.sym['erase']], [MODULE + mt.sym['draw']]))
    m.call(paint, 0x1234, home, 5, 6)
    order = [at for at, _ in m.log if at in (erase, draw, gr.HOME_PAINT & ~1)]
    assert order == [erase] * 46 + [gr.HOME_PAINT & ~1] + [draw] * 46
    assert m.calls(gr.HOME_PAINT) == [(0x1234, home, 5, 6)]


# ---- the Edit view's lights, straight into the framebuffer

FB = 0x28a00000                                         # a framebuffer: 320 columns of 240 pixels, bottom-up
LIST_A, LIST_B = 0x281f35b8, 0x281f3d2c
EDIT_A, EDIT_B, BROWSER = 0x28128270, 0x281282f8, 0x281299d0
NODES, DSP, BLOCKS, SELECTED = 0x28b00000, 0x28b10000, 0x28b20000, 0x28df0280
DSP_LOCK, DSP_UNLOCK = 0x28e07844, 0x28e0785c


def rgb565(c):
    return (c >> 3 & 31) << 11 | (c >> 10 & 63) << 5 | (c >> 19 & 31)


def rects(pos, t):
    """Each slot's (x, bottom row, w, h), as layout places the Home widgets."""
    out = []
    for j in range(10):
        if pos == 0:
            out.append((32 * j, 0x76 + (t + 1) // 2 - t, 30, t))
        elif pos in (1, 3):
            out.append((32 * j, 240 - t if pos == 1 else 0, 30, t))
        else:
            out.append((0 if pos == 2 else 320 - t, 216 - 24 * j, t, 21))
    return out


class Edit(Meter):
    """The meter with an Edit view on screen: list A shows its bottom half, list B its top half, and block record 2 (ID 3) is selected."""

    def __init__(self, m4emu):
        super().__init__(m4emu)
        m = self.m
        self.id, self.name = 3, COMP_NAMES[0]
        m.stub(SELECTED, lambda m: m.reg('r0', self.id))
        m.stub(DSP_LOCK)
        m.stub(DSP_UNLOCK)
        self.views(EDIT_A, EDIT_B)
        m.u32(0x28449e78, DSP)
        m.u32(DSP + 0x4400, BLOCKS)
        self.pattern = bytes((x * 7 + y * 3) & 0xff for x in range(320) for y in range(480))
        m.write(FB, self.pattern)

    def views(self, a, b):
        """List A's first active node paints a, list B's b; an inactive node goes first in each."""
        for k, (head, view) in enumerate(((LIST_A, a), (LIST_B, b))):
            node, off = NODES + 0x40 * 2 * k, NODES + 0x40 * (2 * k + 1)
            self.m.write(off, struct.pack('<6I', 0, 0x1234, 0, 0x99, 0, node))
            self.m.write(node, struct.pack('<6I', 1, 0x1235, 0, view, 0, 0))
            self.m.u32(head, off)

    def block(self, record, name, handle=7):
        self.m.u32(DSP + 0x14 + 0x54 * record, handle)
        obj = 0x28b30000 + 0x100 * record
        self.m.u32(BLOCKS + 0x24 + 4 * handle, obj)
        self.m.write(obj + 5, b'\x01')
        self.m.u32(obj + 0x54, name)

    def paint(self, half=EDIT_B):
        rows = {i: i - 1 for i in range(1, 9)} | {i: i - 3 for i in range(11, 19)}
        self.block(rows.get(self.id, 2), self.name)         # a compressor in record 2 for an ID that is no block
        self.m.log.clear()
        self.call('edit_top' if half == EDIT_B else 'edit_params', FB, half)

    def px(self, x, y):
        return struct.unpack('<H', self.m.read(FB + 2 * (240 * x + y), 2))[0]

    def stock(self, x, y):
        return struct.unpack_from('<H', self.pattern, 2 * (240 * x + y))[0]

    def screen(self):
        return self.m.read(FB, 320 * 480)


def lights(e, pos, t, n, dir_=0):
    """n Edit-view lights are lit, each in its colour over every pixel of its rectangle but those under Show dB's box; the unlit ones
    leave the screen as it was."""
    for j, (x, y, w, h) in enumerate(rects(pos, t)):
        i = 9 - j if dir_ else j
        px = [(x + dx, y + dy) for dx in range(w) for dy in range(h) if not under_box(e, dir_, x + dx, y + dy)]
        want = [rgb565(e.word('colours', i)) if i < n else e.stock(*p) for p in px]
        assert [e.px(*p) for p in px] == want, (j, x, y)


@pytest.mark.parametrize('pos', range(5))
def test_edit_lights_follow_mtr_pos(m4emu, pos):
    e = Edit(m4emu)
    e.frame(1.0, 10 ** (-4.5 / 20), window=1, pos=pos, thk=3)
    e.paint()
    lights(e, pos, 15, 4)
    inside = {(x + dx, y + dy) for x, y, w, h in rects(pos, 15) for dx in range(w) for dy in range(h)}
    assert all(e.px(x, y) == e.stock(x, y) for x in range(0, 320, 3) for y in range(0, 240, 3) if (x, y) not in inside)


def test_edit_lights_follow_mtr_dir_and_size(m4emu):
    e = Edit(m4emu)
    e.frame(1.0, 10 ** (-4.5 / 20), window=1, pos=2, dir_=1, thk=4)
    e.paint()
    lights(e, 2, 20, 4, dir_=1)


def test_edit_lights_go_and_leave_the_screen_as_it_was(m4emu):
    e = Edit(m4emu)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=4)
    e.paint()
    assert e.screen() != e.pattern
    e.frame(1.0, 10 ** (-12 / 20), window=2, pos=1, thk=0)          # Mtr Size Off
    e.paint()
    assert e.screen() == e.pattern


def test_edit_lights_keep_what_a_stock_paint_drew_under_them(m4emu):
    """A knob value redrawn under a lit light shows when the light dims, and the dimmed light leaves the text alone after that."""
    e = Edit(m4emu)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=3, thk=4)
    e.paint()
    x, y = rects(3, 20)[2][:2]
    e.m.write(FB + 2 * (240 * x + y), b'\x34\x12')                   # a stock paint draws over light 3
    e.m.write(FB + 2 * (240 * (x + 1) + y), b'\x00\x00')             # and a stock erase leaves black
    e.paint()
    lights(e, 3, 20, 7)
    e.frame(1.0, 10 ** (-1.5 / 20), window=2, pos=3, thk=4)         # fewer lights lit
    e.paint()
    assert e.px(x, y) == 0x1234 and e.px(x + 1, y) == 0 and e.px(x + 2, y) == e.stock(x + 2, y)
    e.m.write(FB + 2 * (240 * (x + 3) + y), b'\x78\x56')             # text redrawn under the unlit light
    e.paint()
    assert e.px(x + 3, y) == 0x5678


def test_edit_lights_leave_what_a_stock_paint_drew_since(m4emu):
    """The paint that selects another block may draw under a lit light before the lights go: those pixels stay."""
    e = Edit(m4emu)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=4)
    e.paint()
    x, y = rects(1, 20)[0][:2]
    e.m.write(FB + 2 * (240 * x + y), b'\xbc\x9a')
    e.id, e.name = 5, 1234
    e.paint()
    assert e.px(x, y) == 0x9abc and e.px(x + 1, y) == e.stock(x + 1, y)


def test_edit_unlit_lights_never_touch_the_screen(m4emu):
    """Text under an unlit light is never covered, though it changes while the meter shows."""
    e = Edit(m4emu)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=4)
    e.paint()
    e.frame(1.0, 10 ** (-1.5 / 20), window=2, pos=1, thk=4)        # one light lit: light 6 has saved pixels to give back
    e.paint()
    x, y, w, h = rects(1, 20)[5]
    text = struct.pack(f'<{h}H', *[0 if k % 2 else 0x4321 for k in range(h)])    # black between strokes
    e.m.write(FB + 2 * (240 * x + y), text)
    e.paint()
    assert e.m.read(FB + 2 * (240 * x + y), 2 * h) == text


def test_edit_lights_move_with_mtr_pos(m4emu):
    e = Edit(m4emu)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=4)
    e.paint()
    e.frame(1.0, 10 ** (-12 / 20), window=2, pos=4, thk=4)
    e.paint()
    lights(e, 4, 20, 7)
    for x, y, w, h in rects(1, 20):
        assert all(e.px(x + dx, y + dy) == e.stock(x + dx, y + dy) for dx in range(w) for dy in range(h) if x + dx < 300)


@pytest.mark.parametrize('block_id, record', [(1, 0), (8, 7), (11, 8), (18, 15)])
def test_edit_lights_for_a_compressor_on_either_row(m4emu, block_id, record):
    e = Edit(m4emu)
    e.id, e.name = block_id, COMP_NAMES[-1]
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=4)
    e.paint()
    lights(e, 1, 20, 7)
    assert e.m.calls(DSP_LOCK) and len(e.m.calls(DSP_LOCK)) == len(e.m.calls(DSP_UNLOCK))


@pytest.mark.parametrize('block_id, name', [(3, 1234), (0, COMP_NAMES[0]), (9, COMP_NAMES[0]), (10, COMP_NAMES[0]),
                                            (19, COMP_NAMES[0])])
def test_edit_no_lights_for_another_block(m4emu, block_id, name):
    # IDs 0, 9, 10 and 19 are the input, output, split and merge: no block record
    e = Edit(m4emu)
    e.id, e.name = block_id, name
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=4)
    e.paint()
    assert e.screen() == e.pattern


@pytest.mark.parametrize('a, b', [(EDIT_A, BROWSER), (0x2812a05c, 0x2812aae0)])
def test_edit_no_lights_unless_both_halves_are_the_edit_view(m4emu, a, b):
    e = Edit(m4emu)
    e.views(a, b)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=4)
    e.paint(EDIT_A)
    assert e.screen() == e.pattern


def test_edit_params_skips_every_other_view(m4emu):
    e = Edit(m4emu)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=4)
    e.m.log.clear()
    e.call('edit_params', FB, 0x2812a05c)
    assert e.screen() == e.pattern and not e.m.log
    e.paint(EDIT_A)
    lights(e, 1, 20, 7)


def test_edit_handlers_through_the_chain_stubs(m4emu):
    """The stock paints still run once with their arguments, and the lights go on after them."""
    import features.gr as gr
    e = Edit(m4emu)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=4)
    e.block(2, COMP_NAMES[0])
    m, cave = e.m, 0x28e70000
    for k, (stock, sym, view) in enumerate(((gr.EDIT_PAINT, 'edit_top', EDIT_B), (gr.VIEW_PAINT, 'edit_params', EDIT_A))):
        m.stub(stock)
        at = cave + 0x100 * k
        m.load(at, pm.chain_cave(at, stock & ~1, [], [MODULE + e.sym[sym]]))
        m.write(FB, e.pattern)
        m.log.clear()
        m.call(at, FB, view, 5, 6)
        assert m.calls(stock) == [(FB, view, 5, 6)]
        lights(e, 1, 20, 7)


# ---- Global Settings > GR Meter: Segment Size (Large: the ten lights; Small: 24 segments of 1 dB; Number: the reduction alone in
# tenths) and Show dB (the whole dB, -24dB, as Number's text at the middle line's end), drawn into the framebuffer after the Edit
# view's paints and, for Small and the number, after the Home paint

SEG, SHOW = (setting_ids.by_name()[f'gr.{k}'] for k in ('seg_size', 'show_db'))
DB = 20 * math.log10(2) / 256                           # dB per 1/256 octave


def across(pos, t):
    """The bottom row of a Middle, Top or Bottom band t px high, as the lights'."""
    return {0: 0x76 + (t + 1) // 2 - t, 1: 240 - t, 3: 0}[pos]


def segment_rects(pos, t, dir_):
    """Small's 24 segments, 1 dB first: (x, bottom row, w, h)."""
    out = []
    for j in range(24):
        gaps = 0                                        # every gap 2 px, none wider
        if pos in (2, 4):
            a = 2 + 9 * j + gaps
            out.append((0 if pos == 2 else 320 - t, a if dir_ else 233 - a, t, 7))
        else:
            x = 8 + 10 * j + gaps
            out.append((312 - x if dir_ else x, across(pos, t), 8, t))
    return out


def readout_box(dir_):
    """Show dB's box at the middle line's end, whatever Segment Size, Position and Mtr Size: 65 x 22, -63dB (the widest whole dB) 65
    px with its trailing spacing."""
    return (1 if dir_ else 255, 106, 65, 22)


def readout_rects(pos, t, dir_, small):
    return [readout_box(dir_)]


def readout(db):
    return f'-{db}dB' if db else '0dB'


def under_box(e, dir_, x, y):
    """A pixel Show dB's box keeps: no light or segment is drawn there while it shows."""
    bx, by, bw, bh = readout_box(dir_)
    return bool(e.values.get(SHOW)) and bx <= x < bx + bw and by <= y < by + bh


def tenths(e):
    """The reduction in tenths of a dB, as the frame packed it for Number."""
    w = e.word('data', 10)
    return (w >> 18 & 63) * 10 + (w & 15)


def segments(e, pos, t, db, dir_=0):
    """db segments lit in their colours, the rest leaving the screen as it was."""
    colours = struct.unpack_from('<24H', e.m.read(MODULE + e.sym['segcolours'], 48))
    for j, (x, y, w, h) in enumerate(segment_rects(pos, t, dir_)):
        px = [(x + dx, y + dy) for dx in range(w) for dy in range(h) if not under_box(e, dir_, x + dx, y + dy)]
        assert [e.px(*p) for p in px] == [colours[j] if j < db else e.stock(*p) for p in px], (j, x, y)


def shows(e, rects, db, text=None):
    """Show dB's number, -24dB (or text), as Number's: the knob values' font, off-white, in its box at the middle line's end, the
    rest of the box the box's black."""
    (bx, by, bw, bh), = rects
    text = text or readout(db)
    x, top, anchor = text_at(0, bx == 1)
    w = e.widget
    assert (w['text'], w['pos'], w['anchor'], w['font'], w['color'], w['visible']) == (text, (x, top), anchor, 1, TEXT_COLOR, 1)
    tx, ty, tw, th = text_rect(x, top, anchor, text)
    for px in range(bx, bx + bw):
        for py in range(by, by + bh):
            assert e.px(px, py) == (INK if tx <= px < tx + tw and ty <= py < ty + th else BOX_BLACK), (px, py)


def untouched(e, *areas, step=3):
    """Every pixel outside the rectangles is as the stock paint left it."""
    inside = {(x + dx, y + dy) for rects in areas for x, y, w, h in rects for dx in range(w) for dy in range(h)}
    assert all(e.px(x, y) == e.stock(x, y) for x in range(0, 320, step) for y in range(0, 240, step) if (x, y) not in inside)


def meter(m4emu, small=0, show=0):
    """An Edit view with GR Meter's settings read by a first paint, before the frames come."""
    e = with_text(Edit(m4emu))
    e.values[SEG], e.values[SHOW] = small, show
    e.paint()
    return e


def home(e):
    """The Home paint's after-handler, with the stock divider shown."""
    e.m.u32(MODULE + e.sym['data'] + 60, 1)
    e.m.log.clear()
    e.call('home_fb', FB, 0)


def test_gr_meter_settings():
    import features.gr as gr
    assert [(s.key, s.values, s.default) for s in gr.SETTINGS] == [('seg_size', (b'Large', b'Small', b'Number'), 0), ('show_db', (b'Off', b'On'), 0)]
    assert (setting_ids.packing()[SEG], setting_ids.packing()[SHOW]) == ((115, 4, 4), (115, 8, 2))
    assert gr.TITLE == 'GR Meter' and gr.XL_SETTINGS == ()


def test_segments_colours(m4emu):
    e = Edit(m4emu)
    colours = struct.unpack_from('<24H', e.m.read(MODULE + e.sym['segcolours'], 48))
    red, green = [c & 31 for c in colours], [c >> 5 & 63 for c in colours]     # 5-6-5, red low
    assert len(set(colours)) == 24 and all(colours)
    assert red == sorted(red) and green == sorted(green, reverse=True) and red[0] < 8 and green[-1] < 8


@pytest.mark.parametrize('pos', range(5))
@pytest.mark.parametrize('dir_', [0, 1])
@pytest.mark.parametrize('t', [5, 10, 15, 20])
@pytest.mark.parametrize('small', [0, 1])
def test_meter_and_readout_fit_the_screen(pos, dir_, t, small):
    """Every light, segment and Show dB's box on the screen; Small's segments along the width end before the box, both ways."""
    bars = segment_rects(pos, t, dir_) if small else rects(pos, t)
    for x, y, w, h in bars + readout_rects(pos, t, dir_, small):
        assert 0 <= x < x + w <= 320 and 0 <= y < y + h <= 240
    bx, by, bw, bh = readout_box(dir_)
    if small and pos in (0, 1, 3):
        assert all(x + w <= bx or bx + bw <= x for x, y, w, h in bars)


@pytest.mark.parametrize('pos', range(5))
@pytest.mark.parametrize('dir_', [0, 1])
def test_edit_small_with_readout_follows_mtr_pos_and_dir(m4emu, pos, dir_):
    e = meter(m4emu, small=1, show=1)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=pos, dir_=dir_, thk=3)
    e.paint()
    segments(e, pos, 15, 12, dir_)
    shows(e, readout_rects(pos, 15, dir_, 1), 12)
    untouched(e, segment_rects(pos, 15, dir_), readout_rects(pos, 15, dir_, 1))


@pytest.mark.parametrize('pos', range(5))
@pytest.mark.parametrize('dir_', [0, 1])
def test_edit_large_readout_sits_at_the_middle_lines_end_over_the_lights(m4emu, pos, dir_):
    e = meter(m4emu, small=0, show=1)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=pos, dir_=dir_, thk=3)
    e.paint()
    lights(e, pos, 15, 7, dir_)
    shows(e, readout_rects(pos, 15, dir_, 0), 12)
    untouched(e, rects(pos, 15), readout_rects(pos, 15, dir_, 0))


@pytest.mark.parametrize('small', [0, 1])
def test_edit_without_show_db_draws_no_readout(m4emu, small):
    e = meter(m4emu, small=small, show=0)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=3)
    e.paint()
    if small:
        segments(e, 1, 15, 12)
    else:
        lights(e, 1, 15, 7)
    untouched(e, segment_rects(1, 15, 0) if small else rects(1, 15), step=1)


@pytest.mark.parametrize('thk, t', [(1, 5), (2, 10), (4, 20)])
def test_edit_small_follows_mtr_size(m4emu, thk, t):
    e = meter(m4emu, small=1, show=1)
    e.frame(1.0, 10 ** (-7 / 20), window=1, pos=0, thk=thk)
    e.paint()
    segments(e, 0, t, 7)
    shows(e, readout_rects(0, t, 0, 1), 7)


@pytest.mark.parametrize('db, lit', [(0.0, 0), (0.3, 0), (0.8, 1), (5.0, 5), (23.7, 24), (30.0, 24)])
def test_small_lights_one_segment_a_db_to_24(m4emu, db, lit):
    e = meter(m4emu, small=1, show=1)
    e.frame(1.0, 10 ** (-db / 20), window=1, pos=1, thk=2)
    e.paint()
    shown = (e.word('data', 10) >> 18) & 63
    assert shown == round(db)
    segments(e, 1, 10, shown)
    shows(e, readout_rects(1, 10, 0, 1), shown)
    assert sum(e.px(x, y) != e.stock(x, y) for x, y, _, _ in segment_rects(1, 10, 0)) == lit


def test_db_is_the_reduction_rounded(m4emu):
    """The readout is the measured reduction (1/256 octaves) in dB, rounded; within 0.01 dB of a half it may go either way."""
    e = meter(m4emu, show=1)
    for k, db in enumerate((0.49, 0.51, 1.0, 9.6, 14.5, 25.0, 35.0)):
        e.frame(1.0, 10 ** (-db / 20), window=k + 1, pos=1, thk=2)
        g = e.word('data') >> 16
        shown = (e.word('data', 10) >> 18) & 63
        assert shown == round(g * DB) or abs(g * DB % 1 - 0.5) < 0.01


def test_default_settings_leave_the_layout_word_as_before(m4emu):
    """Large and Show dB Off: lights, Position, Direction, Mtr Size and shown, as before these settings."""
    m = Meter(m4emu)
    for window in (1, 2):
        m.frame(1.0, 10 ** (-12 / 20), window=window, pos=2, dir_=1, thk=3)
        assert m.word('data', 10) == 0x80000000 | 15 << 24 | 1 << 16 | 2 << 8 | 7


def test_settings_reach_the_frame_through_a_paint(m4emu):
    """The frame packs Small, Show dB and the dB once a paint (here the Home layout) has read the settings, and stops once it reads
    them back at their defaults."""
    m = Meter(m4emu)
    m.values[SEG], m.values[SHOW] = 1, 1
    m.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=4)
    assert not m.word('data', 10) & 0xfe0010
    m.frame(1.0, 10 ** (-12 / 20), window=2, pos=1, thk=4)
    assert m.word('data', 10) & 0xfe0030 == 0x20000 | 0x10 | 12 << 18
    m.values[SEG], m.values[SHOW] = 0, 0
    m.frame(1.0, 10 ** (-12 / 20), window=3, pos=1, thk=4)
    m.frame(1.0, 10 ** (-12 / 20), window=4, pos=1, thk=4)
    assert not m.word('data', 10) & 0xfe0030


@pytest.mark.parametrize('dir_', [0, 1])
def test_home_middle_lights_with_show_db(m4emu, dir_):
    """The dB packed beside Direction leaves the Home widgets at Middle as they are, Normal and Reverse."""
    e = meter(m4emu, show=1)
    for window in (1, 2):
        e.frame(1.0, 10 ** (-12 / 20), window=window, pos=0, dir_=dir_, thk=4)
    assert [bool(c) for c in e.colours(0)] == ([True] * 7 + [False] * 3)[::-1 if dir_ else 1]


@pytest.mark.parametrize('pos', range(1, 5))
@pytest.mark.parametrize('dir_', [0, 1])
@pytest.mark.parametrize('show', [0, 1])
def test_home_large_at_an_edge_draws_its_lights_into_the_framebuffer(m4emu, pos, dir_, show):
    """Off Middle the widgets stay parked (a widget's erase would black out what an unlit light covered, the preset number and the
    snapshot icons at Top); the after-handler draws the lights, and the readout with Show dB."""
    e = meter(m4emu, small=0, show=show)
    for window in (1, 2):
        e.frame(1.0, 10 ** (-12 / 20), window=window, pos=pos, dir_=dir_, thk=3)
    assert not any(e.colours(pos)), 'the edge widgets stay parked'
    home(e)
    lights(e, pos, 15, 7, dir_)
    if show:
        shows(e, readout_rects(pos, 15, dir_, 0), 12)
    untouched(e, rects(pos, 15), readout_rects(pos, 15, dir_, 0) if show else [])


def test_home_large_at_an_edge_gives_back_what_an_unlit_light_covered(m4emu):
    """The preset number under the Top band shows whole again when its lights go out."""
    e = meter(m4emu)
    e.frame(1.0, 10 ** (-26 / 20), window=1, pos=1, thk=4)
    e.frame(1.0, 10 ** (-26 / 20), window=2, pos=1, thk=4)
    home(e)
    assert e.screen() != e.pattern
    e.frame(1e-5, 1e-5, window=3, pos=1, thk=4)
    e.m.u32(MODULE + e.sym['data'], 0)                              # the reduction gone: every light out
    e.frame(1e-5, 1e-5, window=3, pos=1, thk=4)
    home(e)
    assert e.screen() == e.pattern


@pytest.mark.parametrize('pos', range(5))
@pytest.mark.parametrize('dir_', [0, 1])
def test_home_small_draws_segments_and_readout_into_the_framebuffer(m4emu, pos, dir_):
    e = meter(m4emu, small=1, show=1)
    for window in (1, 2):
        e.frame(1.0, 10 ** (-12 / 20), window=window, pos=pos, dir_=dir_, thk=3)
    if pos:
        assert not any(e.colours(pos)), 'Small leaves the Home widgets parked'
    else:
        divider = e.colours(0)
        assert set(divider[:4]) <= {0x666666, 0xffffff} and not any(divider[4:]), 'at Middle the divider stays stock'
    home(e)
    segments(e, pos, 15, 12, dir_)
    shows(e, readout_rects(pos, 15, dir_, 1), 12)
    untouched(e, segment_rects(pos, 15, dir_), readout_rects(pos, 15, dir_, 1))


@pytest.mark.parametrize('dir_', [0, 1])
def test_home_large_at_middle_with_show_db_draws_the_readout_alone(m4emu, dir_):
    """At Middle the Home widgets light the lights in the divider's place; the after-handler adds only Show dB's number at the line's
    end, over the last two lights."""
    e = meter(m4emu, small=0, show=1)
    for window in (1, 2):
        e.frame(1.0, 10 ** (-12 / 20), window=window, pos=0, dir_=dir_, thk=3)
    assert lit(e, 0) == 7
    home(e)
    shows(e, readout_rects(0, 15, dir_, 0), 12)
    untouched(e, readout_rects(0, 15, dir_, 0), step=1)


@pytest.mark.parametrize('pos, show, shown', [(0, 0, 1), (0, 1, 0), (1, 0, 0)])
def test_home_draws_nothing_for_large_at_middle_or_while_hidden(m4emu, pos, show, shown):
    e = meter(m4emu, small=0, show=show)
    for window in (1, 2):
        e.frame(1.0, 10 ** (-12 / 20), window=window, pos=pos, thk=3)
    e.m.u32(MODULE + e.sym['data'] + 60, shown)
    e.call('home_fb', FB, 0)
    assert e.screen() == e.pattern


def test_a_view_change_forgets_the_other_views_drawing(m4emu):
    """Home's paint after the Edit view drew Small repaints the whole screen: what the Edit view saved is not this screen's, so
    Home never writes it back, even where Home's own pixels happen to be in the segments' colours."""
    e = meter(m4emu, small=1, show=1)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=0, thk=3)
    e.paint()
    home_screen = e.screen()                    # Home's paint, drawn where the segments were, in their colours
    e.values[SEG], e.values[SHOW] = 0, 0
    e.call('layout')
    e.frame(1.0, 10 ** (-12 / 20), window=2, pos=0, thk=3)
    home(e)                                     # Large at Middle: the widgets, nothing into the framebuffer
    assert e.screen() == home_screen


def test_edit_switches_sizes_and_readout_whole(m4emu):
    """A change of Segment Size or Show dB takes the old drawing off whole before the new one draws."""
    e = meter(m4emu)
    steps = ((0, 0), (1, 1), (0, 1), (1, 0), (0, 0))
    for window, (small, show) in enumerate(steps, 1):
        e.values[SEG], e.values[SHOW] = small, show
        e.paint()
        e.frame(1.0, 10 ** (-12 / 20), window=window, pos=3, thk=4)
        e.paint()
        bars = segment_rects(3, 20, 0) if small else rects(3, 20)
        segments(e, 3, 20, 12) if small else lights(e, 3, 20, 7)
        if show:
            shows(e, readout_rects(3, 20, 0, small), 12)
        untouched(e, bars, readout_rects(3, 20, 0, small) if show else [])
    e.frame(1.0, 10 ** (-12 / 20), window=9, pos=3, thk=0)
    e.paint()
    assert e.screen() == e.pattern


def test_edit_small_goes_and_leaves_the_screen_as_it_was(m4emu):
    e = meter(m4emu, small=1, show=1)
    e.frame(1.0, 10 ** (-20 / 20), window=1, pos=4, dir_=1, thk=2)
    e.paint()
    e.frame(1.0, 10 ** (-3 / 20), window=2, pos=4, dir_=1, thk=2)      # fewer lit, another readout
    e.paint()
    segments(e, 4, 10, 3, dir_=1)
    shows(e, readout_rects(4, 10, 1, 1), 3)
    e.id, e.name = 5, 1234                                          # another block selected
    e.paint()
    assert e.screen() == e.pattern


def test_edit_small_keeps_what_a_stock_paint_drew_under_it(m4emu):
    e = meter(m4emu, small=1, show=1)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=4)
    e.paint()
    x, y = segment_rects(1, 20, 0)[3][:2]
    gx, gy = readout_box(0)[:2]                                     # a corner of Show dB's box, clear of its text
    e.m.write(FB + 2 * (240 * x + y), b'\x34\x12')                   # a stock paint draws over segment 4
    e.m.write(FB + 2 * (240 * gx + gy), b'\x78\x56')                 # and over the readout
    e.paint()
    segments(e, 1, 20, 12)
    e.frame(1.0, 10 ** (-2 / 20), window=2, pos=1, thk=4)           # segment 4 goes out
    e.paint()
    assert e.px(x, y) == 0x1234 and e.px(x + 1, y) == e.stock(x + 1, y)
    e.frame(1.0, 10 ** (-2 / 20), window=3, pos=1, thk=0)
    e.paint()
    assert e.px(gx, gy) == 0x5678 and e.px(gx + 1, gy) == e.stock(gx + 1, gy)



@pytest.mark.parametrize('n, text', [(24, '-24dB'), (7, '-7dB'), (0, '0dB'), (63, '-63dB')])
def test_show_db_text(m4emu, n, text):
    """Whole dB without a leading zero, then dB as Number's; none reads 0dB."""
    assert readout(n) == text
    e = meter(m4emu, small=1, show=1)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=3)
    e.m.u32(MODULE + e.sym['data'] + 40, 0x80000000 | 15 << 24 | 1 << 8 | 0x20000 | 0x10 | n << 18)
    e.paint()
    shows(e, readout_rects(1, 15, 0, 1), n)


@pytest.mark.parametrize('seg', [0, 1])
@pytest.mark.parametrize('pos', [1, 3])
def test_show_db_takes_the_middle_line_off_at_any_position(m4emu, seg, pos):
    """Show dB's number sits on the middle line, so the line goes while it shows, as for Number, and comes back with Show dB Off."""
    e = meter(m4emu, small=seg, show=1)
    px = middle_line(e)
    stock = e.pattern
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=pos, thk=3)
    e.paint()
    cover = (segment_rects(pos, 15, 0) if seg else rects(pos, 15)) + readout_rects(pos, 15, 0, seg)
    assert set(on_screen(e, outside(px, cover)).values()) == {0}
    e.values[SHOW] = 0
    e.paint()
    e.frame(1.0, 10 ** (-12 / 20), window=2, pos=pos, thk=3)
    e.paint()
    assert on_screen(e, outside(px, cover)) == outside(px, cover)
    e.frame(1.0, 10 ** (-12 / 20), window=3, pos=pos, thk=0)
    e.paint()
    assert e.screen() == stock

# ---- Segment Size Number: the readout alone, -NN.Ndb, where Small's readout goes

NUMBER = 0x20000 | 0x40 | 0x20 | 0x10                   # Small's places, Number, the readout alone, the readout shown
TEXT_CALLS = {getattr(dsp_meter.STOMP, 'text_' + k) & ~1: k for k in ('init', 'pos', 'anchor', 'font', 'color', 'set', 'visible',
                                                                       'erase', 'draw')}
TEXT_COLOR = 0xf0f8f8                                   # off-white: never what the stock paints, as the box's black
INK = 0xffde                                            # the font's white ANDed with it, as the fake draw writes
BOX_BLACK = 0x0020                                      # the box's black: 1/63 green, never what the stock paints


def number(tenths):
    """Number's text: -18.1dB, -5.3dB, 0.0dB."""
    return f'-{tenths // 10}.{tenths % 10}dB' if tenths else '0.0dB'


def text_at(pos, dir_):
    """Where Number's text goes: (x, top row, anchor), at every Position the middle line's end, the digits centred on it: anchor 8
    at the right edge, or 6 at the left in Reverse."""
    return (2, 127, 6) if dir_ else (320, 127, 8)


def box_rect(pos, dir_):
    """The box the text draws into: 86 x 22, the widest text (-88.8dB, 83 px) and either reading of the font's 21 px cell."""
    x, top, anchor = text_at(pos, dir_)
    return [(234 if anchor == 8 else 1, top - 21, 86, 22)]


def text_rect(x, top, anchor, text):
    """The fake draw's ink: 11 px a character and 3 px of spacing, rows 1..16 of the cell, as anchored."""
    w = 11 * len(text) + 3
    left = x - w if anchor == 8 else x
    return left, top - 16, w - 3, 16


def with_text(e):
    """Stub the stock text widget as the firmware's: the setters store; draw writes the text's ink (never black). Once: a second
    call only starts the record afresh."""
    e.widget, e.calls = {}, []
    if getattr(e, 'text_stubbed', False):
        return e
    e.text_stubbed = True

    def call(name):
        def run(m):
            e.calls.append(name)
            w = e.widget
            if name in ('draw', 'erase'):
                assert m.reg('r0') == m.reg('r1') == FB and m.reg('r2') == w['at']
            else:
                assert w.setdefault('at', m.reg('r0')) == m.reg('r0')
            if name == 'init':
                w.update(node=m.reg('r1'), visible=1)
            elif name == 'pos':
                w['pos'] = (m.reg('r1'), m.reg('r2'))
            elif name == 'set':
                raw = m.read(m.reg('r1'), m.reg('r2') + 1)
                assert raw[-1:] == b'\0', 'ended as the DSP total\'s text is'
                w['text'] = raw[:-1].decode()
            elif name in ('anchor', 'font', 'color', 'visible'):
                w[name] = m.reg('r1')
            elif name == 'draw':
                x, y, wd, h = text_rect(*w['pos'], w['anchor'], w['text'])
                for dx in range(wd):
                    m.write(FB + 2 * (240 * (x + dx) + y), struct.pack('<H', rgb565(w['color'])) * h)
        return run

    for at, name in TEXT_CALLS.items():
        e.m.stub(at, call(name))
    return e


def numbered(m4emu):
    return with_text(meter(m4emu, small=2))


def shows_text(e, pos, dir_, text):
    """The text in the knob values' font, off-white, anchored at its place; the rest of the box the box's black."""
    x, top, anchor = text_at(pos, dir_)
    w = e.widget
    assert (w['text'], w['pos'], w['anchor'], w['font'], w['color'], w['visible']) == (text, (x, top), anchor, 1, TEXT_COLOR, 1)
    tx, ty, tw, th = text_rect(x, top, anchor, text)
    (bx, by, bw, bh), = box_rect(pos, dir_)
    for px in range(bx, bx + bw):
        for py in range(by, by + bh):
            assert e.px(px, py) == (INK if tx <= px < tx + tw and ty <= py < ty + th else BOX_BLACK), (px, py)


def test_number_draws_through_numbox_s():
    """Number and Show dB call numbox.s's entries, which take the stock text widget's calls from dsp_meter's table; the XL build
    has neither."""
    import numbox
    calls = numbox.module_inc()['numbox_calls.inc']
    for k in ('init', 'pos', 'anchor', 'font', 'color', 'set', 'visible', 'draw'):
        assert f'.equ NB_CALL_TEXT_{k.upper()}, {getattr(dsp_meter.STOMP, "text_" + k):#x}\n' in calls
    src = (ROOT / 'src/m4/gr.s').read_text()
    assert 'GR_TEXT' not in src and 'NB_CALL' not in src, 'gr.s draws text only through numbox.s'
    assert re.search(r'\.if !GR_XL\n\.include "numbox\.inc"', src)


@pytest.mark.parametrize('pos', range(5))
@pytest.mark.parametrize('dir_', [0, 1])
def test_number_box_fits_the_screen_and_holds_the_widest_text(pos, dir_):
    (x, y, w, h), = box_rect(pos, dir_)
    assert 0 < x and x + w <= 320 and 0 < y and y + h <= 240
    tx, ty, tw, th = text_rect(*text_at(pos, dir_), '-88.8dB')
    assert x <= tx and tx + tw + 3 <= x + w + 1 and y <= ty and ty + th <= y + h
    assert ty + th // 2 in (118, 119), 'the digits centred on the middle line, rows 118..119'


@pytest.mark.parametrize('show', [0, 1])
def test_number_packs_the_reduction_in_tenths(m4emu, show):
    """Number packs whole dB in bits 18..23 and the tenths in place of the lights lit, the reduction rounded to 0.1 dB; within
    0.001 dB of a half it may go either way. Show dB makes no difference."""
    e = meter(m4emu, small=2, show=show)
    for k, db in enumerate((0.04, 0.26, 1.0, 5.3, 9.96, 18.1, 25.0, 35.0)):
        e.frame(1.0, 10 ** (-db / 20), window=k + 1, pos=1, thk=2)
        w, g = e.word('data', 10), e.word('data') >> 16
        assert w & 0x300f0 == NUMBER and w & 15 < 10 and not w & 0xff00
        assert tenths(e) == round(g * DB * 10) or abs(g * DB * 10 % 1 - 0.5) < 0.01


def test_number_leaves_large_and_small_as_they_were(m4emu):
    """Only Number sets bit 6; Large and Small with Show dB keep the lights lit and whole dB."""
    e = meter(m4emu, small=1, show=1)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=2)
    assert not e.word('data', 10) & 0x40
    e.values[SEG] = 0
    e.paint()
    e.frame(1.0, 10 ** (-12 / 20), window=2, pos=1, thk=2)
    assert not e.word('data', 10) & 0x40 and e.word('data', 10) & 15 == 7


@pytest.mark.parametrize('n, text', [(181, '-18.1dB'), (100, '-10.0dB'), (53, '-5.3dB'), (3, '-0.3dB'), (0, '0.0dB'),
                                     (352, '-35.2dB')])
def test_number_text(m4emu, n, text):
    """Whole dB without a leading zero, the tenths after a point, then dB; no reduction reads 0.0dB."""
    assert number(n) == text
    e = numbered(m4emu)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=3)
    e.m.u32(MODULE + e.sym['data'] + 40, 0x80000000 | 15 << 24 | NUMBER | n // 10 << 18 | n % 10)
    e.paint()
    shows_text(e, 0, 0, text)


@pytest.mark.parametrize('pos', range(5))
@pytest.mark.parametrize('dir_', [0, 1])
def test_edit_number_draws_the_text_alone_in_its_box(m4emu, pos, dir_):
    """The text widget is the module's own, in the knob values' font, made once; its stock erase, which would black what was under
    it for good, is never called; only the box's pixels change."""
    e = numbered(m4emu)
    for window in (1, 2):
        e.frame(1.0, 10 ** (-12 / 20), window=window, pos=pos, dir_=dir_, thk=3)
        e.paint()
    assert 115 <= tenths(e) <= 125
    shows_text(e, pos, dir_, number(tenths(e)))
    untouched(e, box_rect(pos, dir_), step=1)
    assert e.calls.count('init') == 1 and 'erase' not in e.calls and e.calls.count('draw') == 2


@pytest.mark.parametrize('pos', range(5))
@pytest.mark.parametrize('dir_', [0, 1])
def test_home_number_draws_the_text_into_the_framebuffer(m4emu, pos, dir_):
    e = numbered(m4emu)
    for window in (1, 2):
        e.frame(1.0, 10 ** (-12 / 20), window=window, pos=pos, dir_=dir_, thk=3)
    divider = e.colours(0)
    assert set(divider[:4]) <= {0x666666, 0xffffff} and not any(divider[4:]), 'the divider widgets stay stock at every Position'
    home(e)
    shows_text(e, pos, dir_, number(tenths(e)))
    untouched(e, box_rect(pos, dir_), step=1)


def test_number_follows_the_reduction_live(m4emu):
    e = numbered(m4emu)
    for window, db in enumerate((20.0, 3.4, 12.7), 1):
        e.frame(1.0, 10 ** (-db / 20), window=window, pos=3, thk=4)
        e.paint()
        shows_text(e, 3, 0, number(tenths(e)))
        untouched(e, box_rect(3, 0), step=1)


def test_number_box_gives_back_the_screen(m4emu):
    """Mtr Size Off, another Segment Size or a move gives back what the box covered, and the box draws whole where it goes."""
    e = numbered(m4emu)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=3)
    e.paint()
    e.frame(1.0, 10 ** (-12 / 20), window=2, pos=3, dir_=1, thk=3)
    e.paint()
    shows_text(e, 3, 1, number(tenths(e)))
    untouched(e, box_rect(3, 1), step=1)
    e.frame(1.0, 10 ** (-12 / 20), window=3, pos=3, dir_=1, thk=0)
    e.paint()
    assert e.screen() == e.pattern


def test_number_box_keeps_what_a_stock_paint_drew_under_it(m4emu):
    """A stock paint that redraws under the box (the preset number at Top) is what the box gives back, not the older pixels."""
    e = numbered(m4emu)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=3)
    e.paint()
    (x, y, w, h), = box_rect(1, 0)
    stock = bytearray(e.pattern)
    for dx in range(4):
        at = 2 * (240 * (x + dx) + y)
        e.m.write(FB + at, b'\x34\x12')
        stock[at:at + 2] = b'\x34\x12'
    e.pattern = bytes(stock)
    e.paint()
    shows_text(e, 1, 0, number(tenths(e)))
    e.frame(1.0, 10 ** (-12 / 20), window=2, pos=1, thk=0)
    e.paint()
    assert e.screen() == e.pattern


@pytest.mark.parametrize('under', [0, 0xffff])
def test_number_box_forgets_what_covered_it_for_a_while(m4emu, under):
    """Something that covers the box for a paint (a passing screen) and goes, the stock painting black or white under the box
    again, is not given back on a move: the box's black and its text's white are not the stock's, so that repaint reads as a
    change."""
    assert rgb565(TEXT_COLOR) == INK and INK != 0xffff
    e = numbered(m4emu)
    (x, y, w, h), = box_rect(1, 0)
    plain = bytearray(e.pattern)
    for dx in range(w):
        at = 2 * (240 * (x + dx) + y)
        plain[at:at + 2 * h] = struct.pack('<H', under) * h
    e.pattern = bytes(plain)
    e.m.write(FB, e.pattern)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=3)
    e.paint()
    for fill in (0x2925, under):
        for dx in range(w):
            e.m.write(FB + 2 * (240 * (x + dx) + y), struct.pack('<H', fill) * h)
        e.paint()
    shows_text(e, 1, 0, number(tenths(e)))
    e.frame(1.0, 10 ** (-12 / 20), window=2, pos=3, dir_=1, thk=3)
    e.paint()
    assert all(e.px(x + dx, y + dy) == under for dx in range(w) for dy in range(h)), 'no ghost of the cover'


def test_a_view_change_forgets_the_number_box(m4emu):
    """Home after the Edit view repaints the whole screen, so the box gives nothing of the Edit view's back to it."""
    e = numbered(m4emu)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=1, thk=3)
    e.paint()
    home_screen = e.screen()
    e.values[SEG] = 0
    e.call('layout')
    e.frame(1.0, 10 ** (-12 / 20), window=2, pos=0, thk=3)
    home(e)                                     # Large at Middle: the widgets, nothing into the framebuffer
    assert e.screen() == home_screen


def test_edit_switches_to_and_from_number_whole(m4emu):
    """A change to or from Number takes the old drawing off whole before the new one draws, and Mtr Size Off leaves the screen as
    it was."""
    e = with_text(meter(m4emu))
    steps = ((2, 0), (1, 1), (2, 1), (0, 1), (2, 0), (0, 0))
    for window, (seg, show) in enumerate(steps, 1):
        e.values[SEG], e.values[SHOW] = seg, show
        e.paint()
        e.frame(1.0, 10 ** (-12 / 20), window=window, pos=3, thk=4)
        e.paint()
        if seg == 2:
            shows_text(e, 3, 0, number(tenths(e)))
            untouched(e, box_rect(3, 0), step=1)
            continue
        small = seg == 1
        bars = segment_rects(3, 20, 0) if small else rects(3, 20)
        segments(e, 3, 20, 12) if small else lights(e, 3, 20, 7)
        if show:
            shows(e, readout_rects(3, 20, 0, small), 12)
        untouched(e, bars, readout_rects(3, 20, 0, small) if show else [])
    e.values[SEG] = 2
    e.paint()
    e.frame(1.0, 10 ** (-12 / 20), window=9, pos=3, thk=4)
    e.paint()
    e.frame(1.0, 10 ** (-12 / 20), window=9, pos=3, thk=0)
    e.paint()
    assert e.screen() == e.pattern

EDIT_LINE = 0x281f7204                                  # the Edit view's middle line: the page's part, then the rest


def middle_line(e, home_view=False):
    """Show the view's middle line as the stock paint leaves it, its widgets visible and their rows y - h .. y - 1 filled in their
    colours, the rows from y - 6 to y around it black as on the unit (the breathing line's strips go there); the screen with it
    becomes the stock screen. -> {(x, y): pixel} of the line."""
    if home_view:
        widgets = [DIVIDER + 0x1c * k for k in range(4)]
    else:
        widgets = [EDIT_LINE, EDIT_LINE + 0x1c]
        e.m.write(EDIT_LINE, struct.pack('<5I', 0xe6d632, 0, 120, 80, 2))     # rows 118..119, as on the unit
        e.m.write(EDIT_LINE + 0x1c, struct.pack('<5I', 0x625910, 80, 120, 240, 1))
    px, dark = {}, set()
    for w in widgets:
        e.m.write(w + 0x15, b'\x01')
        c, x, y, wd, h = struct.unpack('<5I', e.m.read(w, 20))
        px |= {(x + dx, y - 1 - dy): rgb565(c) for dx in range(wd) for dy in range(h)}
        dark |= {(x + dx, row) for dx in range(wd) for row in range(y - 6, y + 1)}
    e.pattern = paint_px(paint_px(e.screen(), dict.fromkeys(dark - px.keys(), 0)), px)
    e.m.write(FB, e.pattern)
    return px


def paint_px(screen, px):
    out = bytearray(screen)
    for (x, y), c in px.items():
        struct.pack_into('<H', out, 2 * (240 * x + y), c)
    return bytes(out)


def outside(px, cover):
    inside = {(x + dx, y + dy) for x, y, w, h in cover for dx in range(w) for dy in range(h)}
    return {xy: c for xy, c in px.items() if xy not in inside}


def on_screen(e, px):
    return {xy: e.px(*xy) for xy in px}


@pytest.mark.parametrize('seg, show', [(1, 0), (1, 1), (2, 0)])
def test_edit_small_and_number_at_middle_take_the_middle_line_off(m4emu, seg, show):
    """While Small or Number shows at Middle the Edit view's middle line goes, as Large's lights take the divider's place; once the
    meter leaves Middle the line comes back as the stock paint drew it, and the rest of the screen was never touched."""
    e = with_text(meter(m4emu, small=seg, show=show))
    px = middle_line(e)
    stock = e.pattern
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=0, thk=3)
    e.paint()
    cover = box_rect(0, 0) if seg == 2 else segment_rects(0, 15, 0) + (readout_rects(0, 15, 0, 1) if show else [])
    e.pattern = paint_px(stock, dict.fromkeys(px, 0))
    if seg == 2:
        shows_text(e, 0, 0, number(tenths(e)))
    else:
        segments(e, 0, 15, 12)
    untouched(e, cover, step=1)
    e.pattern = stock
    e.frame(1.0, 10 ** (-12 / 20), window=2, pos=3, thk=3)
    e.paint()
    if seg == 2 or show:
        assert set(on_screen(e, outside(px, cover + readout_rects(3, 15, 0, 1))).values()) == {0}, 'its number stays: the line too'
    else:
        assert on_screen(e, px) == px
    e.frame(1.0, 10 ** (-12 / 20), window=3, pos=3, thk=0)
    e.paint()
    assert e.screen() == stock


def test_edit_middle_line_comes_back_when_the_meter_hides(m4emu):
    e = numbered(m4emu)
    middle_line(e)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=0, thk=3)
    e.paint()
    e.frame(1.0, 10 ** (-12 / 20), window=2, pos=0, thk=0)
    e.paint()
    assert e.screen() == e.pattern


@pytest.mark.parametrize('seg, pos', [(0, 0), (1, 1), (1, 3), (1, 4)])
def test_middle_line_stays_for_large_and_off_middle(m4emu, seg, pos):
    """Without Show dB, Large anywhere and Small off Middle leave the line as stock outside what they cover."""
    e = meter(m4emu, small=seg)
    px = middle_line(e)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=pos, thk=3)
    e.paint()
    cover = rects(pos, 15) if seg == 0 else segment_rects(pos, 15, 0)
    assert on_screen(e, outside(px, cover)) == outside(px, cover)


def test_a_hidden_middle_line_is_left_alone(m4emu):
    e = meter(m4emu, small=1)
    px = middle_line(e)
    for w in (EDIT_LINE, EDIT_LINE + 0x1c):
        e.m.write(w + 0x15, b'\x00')
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=0, thk=3)
    e.paint()
    assert on_screen(e, outside(px, segment_rects(0, 15, 0))) == outside(px, segment_rects(0, 15, 0))


@pytest.mark.parametrize('pos', range(5))
@pytest.mark.parametrize('dir_', [0, 1])
def test_number_packs_middle_at_every_position(m4emu, pos, dir_):
    """Number goes to the middle line whatever Mtr Pos says, so its layout reads Middle: the breathing line hides and the EXP
    bars stay put for it as for any meter at Middle; Reverse still puts it at the left end."""
    e = meter(m4emu, small=2)
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=pos, dir_=dir_, thk=3)
    w = e.word('data', 10)
    assert w & 0x40 and not w & 0xff00 and bool(w & 0x10000) == bool(dir_)


def thick_strips(e, rows, colour=0x1234):
    """The breathing line's strips at Size S..XL, rows under the line the stock never paints: in the framebuffer only."""
    for x in range(320):
        for y in rows:
            e.m.write(FB + 2 * (240 * x + y), struct.pack('<H', colour))


@pytest.mark.parametrize('seg', [1, 2])
@pytest.mark.parametrize('hide', ['off', 'seg'])
def test_breathing_lines_thick_strips_go_with_the_line_and_never_come_back(m4emu, seg, hide):
    """Strips the breathing line drew under the middle line before the meter showed are taken off with it, so the box never keeps
    them; once the meter goes (Mtr Size Off, or another Segment Size off Middle) the line comes back as stock and the strips' rows
    black, for the breathing line to draw again."""
    e = with_text(meter(m4emu, small=seg))
    px = middle_line(e)
    stock = e.pattern
    thick_strips(e, range(114, 118))
    e.frame(1.0, 10 ** (-12 / 20), window=1, pos=0, thk=3)
    e.paint()
    cover = box_rect(0, 0) if seg == 2 else segment_rects(0, 15, 0)
    for x in range(320):
        for y in range(114, 118):
            if not any(cx <= x < cx + cw and cy <= y < cy + ch for cx, cy, cw, ch in cover):
                assert e.px(x, y) == 0, (x, y)
    assert set(on_screen(e, outside(px, cover)).values()) == {0}
    if hide == 'off':
        e.frame(1.0, 10 ** (-12 / 20), window=2, pos=0, thk=0)
    else:
        e.values[SEG] = 1 if seg == 2 else 0
        e.paint()
        e.frame(1.0, 10 ** (-12 / 20), window=2, pos=3, thk=3)
    e.paint()
    assert on_screen(e, px) == px
    assert all(e.px(x, y) == 0 for x in range(320) for y in range(114, 118)
               if not (hide == 'seg' and any(cx <= x < cx + cw and cy <= y < cy + ch for cx, cy, cw, ch in
                                             (segment_rects(3, 15, 0) if seg == 2 else rects(3, 15)))))


@pytest.mark.parametrize('seg', [1, 2])
def test_home_small_and_number_at_middle_take_the_divider_off(m4emu, seg):
    """On Home the four divider segments stay stock widgets; their pixels go while Small or Number shows at Middle, and come back
    when it moves off."""
    e = with_text(meter(m4emu, small=seg))
    for window in (1, 2):
        e.frame(1.0, 10 ** (-12 / 20), window=window, pos=0, thk=3)
    px = middle_line(e, home_view=True)
    assert len(px) == 5 * 80, 'the selected segment 2 px, the others 1 px'
    stock = e.pattern
    home(e)
    cover = box_rect(0, 0) if seg == 2 else segment_rects(0, 15, 0)
    e.pattern = paint_px(stock, dict.fromkeys(px, 0))
    untouched(e, cover, step=1)
    e.pattern = stock
    for window in (3, 4):
        e.frame(1.0, 10 ** (-12 / 20), window=window, pos=3, thk=0 if seg == 2 else 3)
    home(e)
    assert on_screen(e, px) == px

"""DI Blend: src/sharc/di_blend.asm in ssim, with stand-ins for what it hands on to. USB out's writer with channel 5 arms the
Input block's two meters, which capture (L + R) / 2; the stereo bus reader on the Main bus (2) adds DB_GAIN times the capture
into both halves of its 32 output words, once a capture, while Path A Out keeps path A on Main; every other instance runs as it
came."""
import itertools
import os
import re
import struct

import pytest

import block3
import patch_diblend as pd
import sasm
import ssim

NEXT_A, NEXT_M, BUS_RD = 0x90100, 0x90200, 0x90300       # stand-ins: what 0x2aac / 0x2390 hand on to, the stock bus reader
HITS = 0x6f00                       # the stand-ins count their calls at HITS + 0 (0x2aac), + 1 (0x2390), + 2 (the bus reader)
CTX, IN_L, IN_R, OUT = 0x6100, 0x6200, 0x6220, 0x6300
BUS = [0.01 * k for k in range(32)]                       # what the stock reader leaves at I2: L 0..15, R 16..31
X_L = [0.5 * ((-1) ** k) * (k + 1) / 16 for k in range(16)]
X_R = [0.25 * (k % 4) for k in range(16)]
SAVED = (0, 1, 2, 3, 0x11, 0x14, 0x15)                    # R0..R3, I1, I4, I5


def f2u(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


def u2f(u):
    return struct.unpack('<f', struct.pack('<I', u))[0]


def counter(addr, k, body=''):
    return f"""
.section pm {addr:#x}
    R9 = DM({HITS + k:#x});
    R9 = R9 + 1;
    DM({HITS + k:#x}) = R9;{body}
    RTS;
"""


MODE = 0x6f20                       # stands in for USB monitoring's mode word


def build(db, mode=None):
    src = pd.dsp_asm(0xe7a00, 0xe5000, NEXT_A, NEXT_M, db, mode=mode)
    src, n = re.subn(r'(\.equ ORIG_261A,\s*)0x[0-9a-fA-F]+', r'\g<1>%#x' % BUS_RD, src)
    assert n == 1
    fill = ''.join(f'\n    R10 = {f2u(v):#x};\n    DM({k}, I2) = R10;' for k, v in enumerate(BUS))
    src += counter(NEXT_A, 0) + counter(NEXT_M, 1) + counter(BUS_RD, 2, fill)
    secs, syms = sasm.assemble(src, 'di_blend_test')
    s = ssim.Sim()
    s.load(secs)
    for k in range(16):
        s.wr(IN_L + k, f2u(X_L[k]))
        s.wr(IN_R + k, f2u(X_R[k]))
    return s, syms


@pytest.fixture
def dsp():
    return build(-6.0)


def call(s, syms, entry, i0=None, i1=None, i2=None):
    """One instance as the graph calls it; checks that the registers it uses come back."""
    if i0 is not None:
        s.u[0x10] = i0
    if i1 is not None:
        s.u[0x11] = i1
    if i2 is not None:
        s.u[0x12] = i2
    for r in SAVED:
        if r != 0x11:
            s.u[r] = 0x200 + r
    before = s.u[0x11]
    s.call(syms[entry])
    assert [s.u[r] for r in SAVED if r != 0x11] == [0x200 + r for r in SAVED if r != 0x11], 'registers come back'
    assert s.u[0x11] == before, 'I1 back as it came'


def usb_out(s, syms, ch):
    s.wr(CTX + ch, ch)
    call(s, syms, 'ENTRY_2AAC', i0=CTX + ch, i1=0x6400)


def meters(s, syms):
    call(s, syms, 'ENTRY_2390', i0=CTX + 20, i1=IN_L)
    call(s, syms, 'ENTRY_2390', i0=CTX + 21, i1=IN_R)


def bus(s, syms, idx):
    s.wr(CTX + 30 + idx, idx)
    call(s, syms, 'ENTRY_261A', i0=CTX + 30 + idx, i2=OUT)
    return [u2f(s.rd(OUT + k)) for k in range(32)]


def di(g):
    return [g * 0.5 * (a + b) for a, b in zip(X_L, X_R)]


def test_main_bus_gets_the_input_on_both_sides(dsp):
    s, syms = dsp
    usb_out(s, syms, 5)
    meters(s, syms)
    got = bus(s, syms, 2)
    d = di(10 ** (-6 / 20))
    assert got[:16] == pytest.approx([b + x for b, x in zip(BUS[:16], d)], abs=1e-6), 'L: bus + g (L + R) / 2'
    assert got[16:] == pytest.approx([b + x for b, x in zip(BUS[16:], d)], abs=1e-6), 'R: the same DI'


def test_every_call_is_handed_on(dsp):
    s, syms = dsp
    usb_out(s, syms, 5)
    usb_out(s, syms, 0)
    meters(s, syms)
    bus(s, syms, 2)
    bus(s, syms, 1)
    assert [s.rd(HITS + k) for k in range(3)] == [2, 2, 2]


def test_other_usb_channels_arm_nothing(dsp):
    s, syms = dsp
    for ch in (0, 1, 2, 3, 4, 6, 7):
        usb_out(s, syms, ch)
    meters(s, syms)
    assert bus(s, syms, 2) == pytest.approx(BUS, abs=1e-7)


def test_the_phones_bus_is_left_alone(dsp):
    s, syms = dsp
    usb_out(s, syms, 5)
    meters(s, syms)
    assert bus(s, syms, 1) == pytest.approx(BUS, abs=1e-7)
    assert bus(s, syms, 2)[:16] != pytest.approx(BUS[:16], abs=1e-7), 'the capture still waits for the Main bus'


def test_one_add_a_capture(dsp):
    s, syms = dsp
    usb_out(s, syms, 5)
    meters(s, syms)
    bus(s, syms, 2)
    assert bus(s, syms, 2) == pytest.approx(BUS, abs=1e-7), 'no new capture: nothing added'


def test_a_stale_arm_is_dropped_at_the_main_bus(dsp):
    s, syms = dsp
    usb_out(s, syms, 5)
    bus(s, syms, 2)                 # the meters didn't run
    meters(s, syms)                 # later meters (another block's) must not be taken for the input
    assert bus(s, syms, 2) == pytest.approx(BUS, abs=1e-7)


def test_each_block_its_own_capture(dsp):
    s, syms = dsp
    for _ in range(3):
        usb_out(s, syms, 5)
        meters(s, syms)
        got = bus(s, syms, 2)
    d = di(10 ** (-6 / 20))
    assert got[:16] == pytest.approx([b + x for b, x in zip(BUS[:16], d)], abs=1e-6)


def test_off_adds_nothing():
    s, syms = build(None)
    usb_out(s, syms, 5)
    meters(s, syms)
    assert bus(s, syms, 2) == pytest.approx(BUS, abs=1e-7)


@pytest.mark.parametrize('db', [0.0, -12.0, -30.0])
def test_gain_word(db):
    assert u2f(pd.gain_word(db)) == pytest.approx(10 ** (db / 20), rel=1e-6)


@pytest.mark.parametrize('mode, added', [(0, True), (1, False), (2, False), (3, True)])
def test_path_a_out_mode(mode, added):
    # Send/USB (1) and USB Only (2) take path A off Main; Main L/R (0) and Main+Snd (3) keep it there
    s, syms = build(-6.0, MODE)
    s.wr(MODE, mode)
    usb_out(s, syms, 5)
    meters(s, syms)
    got = bus(s, syms, 2)
    d = di(10 ** (-6 / 20)) if added else [0.0] * 16
    assert got[:16] == pytest.approx([b + x for b, x in zip(BUS[:16], d)], abs=1e-6)
    assert got[16:] == pytest.approx([b + x for b, x in zip(BUS[16:], d)], abs=1e-6)


def test_without_usb_monitoring_its_own_mode_word_is_main():
    s, syms = build(-6.0)
    assert s.rd(syms['DB_NOMODE']) == 0
    assert '@MODE_WORD@' not in pd.dsp_asm(0xe7a00, 0xe5000) and 'DM(DB_NOMODE)' in pd.dsp_asm(0xe7a00, 0xe5000)
    assert f'DM({MODE:#x})' in pd.dsp_asm(0xe7a00, 0xe5000, mode=MODE)


def test_dsp_comes_after_every_older_feature_in_block3():
    # after them, so each keeps its place in a build with DI Blend; only the Adaptive Gate, added later, comes after it
    names = [f for f, _ in block3.FEATURES]
    assert block3.FEATURES[names.index(pd.FLAG)] == (pd.FLAG, 'patch_diblend')
    assert names[names.index(pd.FLAG) + 1:] == ['HX_ADAPTIVE_GATE']
    env = {f: '1' for f in names[:names.index(pd.FLAG) + 1] if f != 'HX_HOLD_SUSTAIN'}
    env['HX_NAM_SLOTS'] = '0'
    dm, pm = block3.place(pd.FLAG, env)
    n_dm, n_pm = pd.dsp_size()
    assert dm + n_dm == block3.nw(pm) and pm % 2 == 0 and dm >= block3.room(0)[0]
    without = {k: v for k, v in env.items() if k != pd.FLAG}
    for f in without:
        if f.startswith('HX_') and f != 'HX_NAM_SLOTS':
            assert block3.place(f, env) == block3.place(f, without), f'{f} moved'


def test_mode_word_follows_usb_monitoring():
    import patch_usbmon
    env = {'HX_USB_MONITOR': '1', pd.FLAG: '1', 'HX_NAM_SLOTS': '2'}
    assert pd.mode_word(env) == patch_usbmon.mode_word(env)
    assert pd.mode_word({pd.FLAG: '1', 'HX_NAM_SLOTS': '2'}) is None


def knob_view(l6ia_bytes):
    """(the Output model's parameters as (slot, name, min, max, default), its meta, its Entry 0 counts)."""
    import firmware
    import kit_patch_amp as kp
    e0, e3 = kp.get_entry_swapped(l6ia_bytes, 0), kp.get_entry_swapped(l6ia_bytes, 3)
    m = kp.find_model(kp.parse_entry3_full(e3), pd.MODEL)
    read = firmware.reader(e0)
    segs = pd.pa._parse_e0_segments(e0)
    A = pd.pa.e0_device(segs)
    tab = struct.unpack('<I', read(A.TAB2_BASE_PTR, 4))[0]
    row = next(tab + 44 * i for i in range(4096) if struct.unpack('<I', read(tab + 44 * i, 4))[0] == m['words'][2])
    params = [(p['slot'], p['name'], p['min'], p['max'], p['default']) for p in m['params']]
    return params, m['meta'], struct.unpack('<3I', read(row + 24, 12))


# The Level gain's control function: the DI level from USB Input Trim (CTRL_80, a C function).
NEXT_C, VALUE, STATE, STACK = 0x90400, 0x5000, 0x6000, 0x6800
SEEN = 0x6f10                       # the next control function's calls, pid, pointer, state, value word
RET = '    I12 = DM(M7, I6);\n    JUMP (M14, I12) (DB);\n    NOP;\n    RFRAME;'


def ctrl_dsp(db=-6.0):
    src = pd.dsp_asm(0xe7a00, 0xe5000, NEXT_A, NEXT_M, db, NEXT_C)
    src += f"""
.section pm 0x90000
H_CTRL:
    CJUMP CTRL_80 (DB);
    DM(I7, M7) = R2;
    DM(I7, M7) = h1 - 1;
h1: RTS;
.section pm {NEXT_C:#x}
    R0 = DM({SEEN:#x});
    R0 = R0 + 1;
    DM({SEEN:#x}) = R0;
    DM({SEEN + 1:#x}) = R4;
    DM({SEEN + 2:#x}) = R8;
    DM({SEEN + 3:#x}) = R12;
    I4 = R8;
    R0 = DM(0, I4);
    DM({SEEN + 4:#x}) = R0;
    R0 = 0;
{RET}
"""
    secs, syms = sasm.assemble(src, 'di_blend_ctrl_test')
    s = ssim.Sim()
    s.load(secs)
    return s, syms


def ctrl(s, syms, pid, value):
    """CTRL_80 as the framework calls it -> (calls of the next one, its pid, the value word it got), DB_GAIN as a float."""
    for k, v in ((0x25, 0), (0x26, 1), (0x27, 0xffffffff), (0x2d, 1), (0x2e, 1), (0x16, STACK), (0x17, STACK), (3, 0x1234),
                 (0x15, 0x4321), (5, 0x55), (6, 0x66), (7, 0x77)):
        s.u[k] = v
    for k in range(5):
        s.wr(SEEN + k, 0)
    s.wr(VALUE, f2u(value))
    s.u[4], s.u[8], s.u[12] = pid, VALUE, STATE
    s.call(syms['H_CTRL'])
    assert (s.u[0x16], s.u[0x17]) == (STACK, STACK), 'I6 and I7 as they came'
    assert [s.u[k] for k in (3, 0x15, 5, 6, 7)] == [0x1234, 0x4321, 0x55, 0x66, 0x77], 'a callee keeps R3, R5-R7, I5'
    assert s.u[0] == 0, 'returns 0'
    return (s.rd(SEEN), s.rd(SEEN + 1), u2f(s.rd(SEEN + 4))), u2f(s.rd(syms['DB_GAIN']))


def code(db):
    """What src/m4/di_blend.s sends for a DI level of db (None: Off)."""
    return 100000.0 if db is None else 100000.0 + 100.0 * (max(-300.0, min(40.0, db)) + 300.0)


@pytest.mark.parametrize('db', [-299.0, -120.0, -60.0, -40.5, -30.0, -12.0, -6.0, -0.01, 0.0, 0.01, 3.3, 6.0, 26.0, 40.0])
def test_the_code_sets_the_gain_and_goes_no_further(db):
    s, syms = ctrl_dsp(None)
    (calls, _, _), g = ctrl(s, syms, 1, code(db))
    assert calls == 0, 'the stock function must not see the code: it would set the gains to it'
    assert g == pytest.approx(10 ** (db / 20), rel=5e-6), f'{db} dB'


def test_off_is_zero():
    s, syms = ctrl_dsp(-6.0)
    (calls, _, _), g = ctrl(s, syms, 1, code(None))
    assert calls == 0 and s.rd(syms['DB_GAIN']) == 0


@pytest.mark.parametrize('value', [-120.0, -12.0, 0.0, 20.0, 1000 * 2 + 3.5, 1000 * 4 + 20.0, 10000 * 2 - 60.0,
                                   10000 * 2 + 20.0, 24999.0, 40000.0, 41000.0, 99999.0, 134001.0, 1e9])
def test_other_values_go_on_as_they_came(value):
    s, syms = ctrl_dsp(-6.0)
    (calls, pid, got), g = ctrl(s, syms, 1, value)
    assert (calls, pid, got) == (1, 1, value)
    assert g == pytest.approx(10 ** (-6 / 20), rel=1e-6), 'DB_GAIN as it was'


@pytest.mark.parametrize('pid', [0, 2, 3])
def test_other_pids_go_on(pid):
    s, syms = ctrl_dsp(-6.0)
    (calls, got_pid, got), g = ctrl(s, syms, pid, code(-12.0))
    assert (calls, got_pid, got) == (1, pid, code(-12.0))
    assert g == pytest.approx(10 ** (-6 / 20), rel=1e-6)


def test_the_set_gain_reaches_the_main_bus():
    s, syms = build(None)
    ctrl_s, ctrl_syms = ctrl_dsp(None)
    assert ctrl_syms['DB_GAIN'] == syms['DB_GAIN'], 'one layout'
    ctrl(ctrl_s, ctrl_syms, 1, code(-12.0))
    s.wr(syms['DB_GAIN'], ctrl_s.rd(ctrl_syms['DB_GAIN']))
    usb_out(s, syms, 5)
    meters(s, syms)
    got = bus(s, syms, 2)
    d = di(10 ** (-12 / 20))
    assert got[:16] == pytest.approx([b + x for b, x in zip(BUS[:16], d)], abs=1e-6)


def _e2(data):
    e = pd.pa.l6ia.parse(data)[2]
    return data[e['payload_off']: e['payload_off'] + e['payload_len']]


@pytest.mark.firmware
@pytest.mark.parametrize('wrappers', [w for n in range(4) for w in itertools.combinations(
    ('HX_PHONES_BLOCK', 'HX_GATE_SC', 'HX_USB_MONITOR'), n)])
def test_the_feature_after_the_other_wrappers(monkeypatch, wrappers):
    """patch_diblend.patch after whichever of patch_phones, patch_sidechain and patch_usbmon are on, as build.py runs them: 0x80's
    control function ours, handing on to what was there; the process entries of 0x2aac, 0x2390 and 0x261a ours, handing on to
    what was there; the add reads USB monitoring's mode word; the knob named DI Blend, shown and saved; only Entries 0, 2 and 3
    change."""
    import firmware
    import patch_phones
    import patch_sidechain
    import patch_usbmon
    for k in (*wrappers, pd.FLAG):
        monkeypatch.setenv(k, '1')
    monkeypatch.setenv('HX_NAM_SLOTS', '1')
    quiet = dict(log=lambda *_: None)
    before = firmware.stock()
    if 'HX_PHONES_BLOCK' in wrappers:
        before = patch_phones.add_phones(before, **quiet)[0]
    if 'HX_GATE_SC' in wrappers:
        before = patch_sidechain.patch_dsp(before, **quiet)
    if 'HX_USB_MONITOR' in wrappers:
        before = patch_usbmon.patch_dsp(before, **quiet)
    rows = {rid: pd.registry_row(_e2(before), rid)[1] for rid in (pd.USB_OUT, pd.METER, pd.BUS, pd.GAIN)}
    out = 'HX_PHONES_BLOCK' in wrappers or 'HX_USB_MONITOR' in wrappers
    assert (rows[pd.GAIN][4] != pd.GAIN_CTRL, rows[pd.USB_OUT][5] != pd.USB_OUT_PROC) == (out, out)
    assert (rows[pd.METER][5] != pd.METER_PROC) == ('HX_GATE_SC' in wrappers) and rows[pd.BUS][5] == pd.BUS_PROC
    new = pd.patch(before, **quiet)
    dm, pm = pd.dsp_place()
    mode = pd.mode_word(os.environ)
    _, syms = pd.pa.sasm.assemble(pd.dsp_asm(dm, pm, rows[pd.USB_OUT][5], rows[pd.METER][5], None, rows[pd.GAIN][4], mode), 'x')
    after = {rid: pd.registry_row(_e2(new), rid)[1] for rid in rows}
    assert after[pd.GAIN] == rows[pd.GAIN][:4] + [syms['CTRL_80']] + rows[pd.GAIN][5:], 'ours outermost'
    for rid, entry in ((pd.USB_OUT, 'ENTRY_2AAC'), (pd.METER, 'ENTRY_2390'), (pd.BUS, 'ENTRY_261A')):
        assert after[rid] == rows[rid][:5] + [syms[entry]] + rows[rid][6:]
    params, meta, row = knob_view(new)
    assert params[3] == (4, pd.KNOB_NAME, -120.0, 12.0, -120.0) and row == (4, 4, 4)
    assert (meta['displayParamCount'], meta['presetParamCount']) == ('4', '4')
    old, now = pd.pa.l6ia.parse(before), pd.pa.l6ia.parse(new)
    for k, (a, b) in enumerate(zip(old, now)):
        if k not in (0, 2, 3):
            assert before[a['payload_off']: a['payload_off'] + a['payload_len']] == \
                new[b['payload_off']: b['payload_off'] + b['payload_len']], f'entry {k}'


@pytest.mark.firmware
def test_the_knob_on_stock():
    import firmware
    stock = firmware.stock()
    params, meta, row = knob_view(stock)
    assert row == (2, 2, 3) and [p[1] for p in params] == ['pan', 'gain', 'select']
    new = pd.patch_knob(stock, log=lambda *_: None)
    params, meta, row = knob_view(new)
    assert params[:3] == knob_view(stock)[0], 'Pan, Level, select stay at slots 1..3 (blob 1 maps them there)'
    assert params[3] == (4, pd.KNOB_NAME, -120.0, 12.0, -120.0) and row == (4, 4, 4)
    for e in (1, 2, 4):
        assert pd.pa.get_entry_swapped(new, e) == pd.pa.get_entry_swapped(stock, e)

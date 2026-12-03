"""Path A Out's Main+Snd (issues #93, #133): src/sharc/main_send.asm in ssim, after usb_monitor.asm as tools/patch_usbmon.py builds it:
USB out's writer keeping its USB 1/2 input (Main before Global EQ and the Volume knob) and adding it into USB 3/4, and the Send jacks'
writer, later in the same block, getting it added to its input, side for side, while the mode word is Main+Snd."""
import re
import struct

import pytest

import patch_usbmon as pu
import sasm
import ssim

CTX, IN_SEND, IN_USB = 0x6100, 0x6000, 0x6200     # instances; each writer's 16-sample inputs, ch 0 first
SEND, USB = 0x7000, 0x7300                         # what reached the stock Send and USB out writers, 16 floats a channel
SEND_W, CTRL, USB_OUT = 0x90100, 0x90300, 0x90400  # stand-ins for the stock Send writer, control function and USB out's writer
TR, STACK = 0x90500, 0x3f00                        # the framework's C call of the gain's control function, and the C stack
SAVED = (0, 1, 2, 3, 4, 0x14, 0x15)                # R0..R4, I4, I5


def f2u(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


def u2f(u):
    return struct.unpack('<f', struct.pack('<I', u))[0]


def copier(addr, out):
    """A stand-in writer: its 16-sample input, as it got it, at out + 16 * its channel."""
    return f"""
.section pm {addr:#x}
    R5 = DM(0, I0);
    R5 = LSHIFT R5 BY 4;
    R6 = {out:#x};
    R6 = R6 + R5;
    I6 = R6;
    LCNTR = 16, DO w{addr:x} UNTIL LCE;
      R8 = DM(I1, 1);
w{addr:x}: DM(I6, 1) = R8;
    RTS;
"""


@pytest.fixture
def dsp():
    src = pu.dsp_asm(0xe7a00, 0xe5000)
    for k, v in (('ORIG_2AAA', SEND_W), ('ORIG_2AAC', USB_OUT), ('ORIG_CTRL_80', CTRL)):
        src, n = re.subn(r'(\.equ %s,\s*)0x[0-9a-fA-F]+' % k, r'\g<1>%#x' % v, src)
        assert n == 1, k
    src += f"""
.section pm {CTRL:#x}
    I12 = DM(M7, I6);
    JUMP (M14, I12) (DB);
    NOP;
    RFRAME;
.section pm {TR:#x}
    CJUMP CTRL_80 (DB);
    DM(I7, M7) = R2;
    DM(I7, M7) = PC;
    RTS;
""" + copier(SEND_W, SEND) + copier(USB_OUT, USB)
    secs, syms = sasm.assemble(src, 'main_send_test')
    s = ssim.Sim()
    s.load(secs)
    return s, syms


def set_mode(s, syms, mode):
    """The mode as the M4 sends it: inside USB Input Trim (trim + 1000 * (mode + 1)), through the gain's control function."""
    s.wr(0x5000, f2u(-6.0 + 1000 * (mode + 1)))
    for m in (0x25, 0x2d):                    # M5..M7, M13..M15 as the C runtime keeps them
        s.u[m], s.u[m + 1], s.u[m + 2] = 0, 1, 0xffffffff
    s.u[0x16] = s.u[0x17] = STACK
    s.u[4], s.u[8], s.u[12] = 1, 0x5000, 0x6000
    s.call(TR)


def call(s, syms, entry, ch, inp):
    """One writer instance as the graph calls it: I0 its instance (channel ch), I1 its input."""
    s.wr(CTX + ch, ch)
    s.u[0x10], s.u[0x11] = CTX + ch, inp
    for r in SAVED:
        s.u[r] = 0x200 + r
    s.call(syms[entry])
    assert s.u[0x11] == inp, 'I1 back as it came'
    assert [s.u[r] for r in SAVED] == [0x200 + r for r in SAVED], 'the registers it uses come back'


def got(s, base, ch):
    return [u2f(s.rd(base + 16 * ch + k)) for k in range(16)]


def usb_out(dsp, usb):
    """USB out's writer on USB 1..8 with inputs `usb`, first in a block as the graph runs it: what reached the stock USB writer."""
    s, syms = dsp
    for ch in range(8):
        for k in range(16):
            s.wr(IN_USB + 16 * ch + k, f2u(usb[ch][k]))
        call(s, syms, 'ENTRY_2AAC', ch, IN_USB + 16 * ch)
    return [got(s, USB, ch) for ch in range(8)]


def send(dsp, inp):
    """The Send jacks' writer (ch 0 Send L, ch 1 Send R) with inputs `inp`, after USB out in the block: what reached the stock one."""
    s, syms = dsp
    for ch in (0, 1):
        for k in range(16):
            s.wr(IN_SEND + 16 * ch + k, f2u(inp[ch][k]))
        call(s, syms, 'ENTRY_2AAA', ch, IN_SEND + 16 * ch)
    return [got(s, SEND, ch) for ch in (0, 1)]


def block(dsp, mode, usb, inp):
    set_mode(*dsp, mode)
    return usb_out(dsp, usb), send(dsp, inp)


USB_IN = [[0.01 * (ch + 1) + k / 256 for k in range(16)] for ch in range(8)]
SEND_IN = ([0.1] * 16, [-0.2] * 16)
SILENT = [[0.0] * 16 for _ in range(8)]


def test_main_send_adds_usb_1_2_into_the_send_jacks_side_for_side(dsp):
    _, sent = block(dsp, 3, USB_IN, SEND_IN)
    assert sent[0] == pytest.approx([a + b for a, b in zip(SEND_IN[0], USB_IN[0])], abs=1e-6), 'USB 1 into Send L'
    assert sent[1] == pytest.approx([a + b for a, b in zip(SEND_IN[1], USB_IN[1])], abs=1e-6), 'USB 2 into Send R'


def test_the_sum_goes_to_the_stock_writer_unclipped(dsp):
    """The stock writer clips and fixes it, as it does a stock input."""
    _, sent = block(dsp, 3, [[0.9] * 16] * 2 + SILENT[2:], ([0.5] * 16, [-0.5] * 16))
    assert sent == [pytest.approx([1.4] * 16), pytest.approx([0.4] * 16)]


@pytest.mark.parametrize('mode', [0, 1, 4])
def test_other_modes_leave_the_send_jacks(dsp, mode):
    _, sent = block(dsp, mode, USB_IN, SEND_IN)
    assert sent == [pytest.approx(c, abs=1e-6) for c in SEND_IN]


def test_usb_only_still_silences_the_send_jacks(dsp):
    _, sent = block(dsp, 2, USB_IN, SEND_IN)
    assert sent == [[0.0] * 16, [0.0] * 16]


def test_each_block_adds_that_block_s_usb(dsp):
    block(dsp, 3, USB_IN, SEND_IN)
    _, sent = block(dsp, 3, SILENT, SEND_IN)
    assert sent == [pytest.approx(c, abs=1e-6) for c in SEND_IN], 'no lag: the block before\'s copy is not added'


def test_a_switch_to_main_send_adds_the_block_s_own_usb(dsp):
    """USB 1/2 are kept in every mode: a switch between USB out and the Send writer adds this block's, not a stale copy."""
    s, syms = dsp
    block(dsp, 3, SILENT, SEND_IN)
    set_mode(s, syms, 0)
    usb_out(dsp, USB_IN)
    set_mode(s, syms, 3)
    sent = send(dsp, SEND_IN)
    assert sent[0] == pytest.approx([a + b for a, b in zip(SEND_IN[0], USB_IN[0])], abs=1e-6)


def test_usb_3_4_carry_usb_1_2_in_the_same_block(dsp):
    out, _ = block(dsp, 3, USB_IN, SEND_IN)
    assert out[2] == pytest.approx([a + b for a, b in zip(USB_IN[2], USB_IN[0])], abs=1e-6), 'USB 3: USB 1 added'
    assert out[3] == pytest.approx([a + b for a, b in zip(USB_IN[3], USB_IN[1])], abs=1e-6), 'USB 4: USB 2 added'
    for ch in (0, 1, 4, 5, 6, 7):
        assert out[ch] == pytest.approx(USB_IN[ch], abs=1e-6), f'USB {ch + 1} as it came'


@pytest.mark.parametrize('mode', [0, 1, 2, 4])
def test_other_modes_leave_usb_out(dsp, mode):
    out, _ = block(dsp, mode, USB_IN, SEND_IN)
    assert out == [pytest.approx(c, abs=1e-6) for c in USB_IN]


def test_main_send_follows_usb_monitor():
    dm, pm = 0xe7a00, 0xe5000
    secs, syms = sasm.assemble(pu.dsp_asm(dm, pm), 'usb_monitor.asm')
    um, ms = [s for s in secs if s.kind == 'pm']
    alone, _ = sasm.assemble(open(pu.ASM).read().replace('UM_DM_BASE', f'{dm:#x}').replace('UM_PM_BASE', f'{pm:#x}'), 'um')
    n_dm = sum(len(s.words) for s in alone if s.kind == 'dm')
    assert syms['USB_MODE'] == dm and syms['S_I1'] == dm + n_dm, 'its data right after usb_monitor.asm\'s, the mode word first'
    assert ms.addr % 2 == 0 and 0 <= ms.addr - (pm + len(um.words)) <= 1, 'its code from the next even one'
    assert pu.dsp_size() == (sum(len(s.words) for s in secs if s.kind == 'dm'), ms.addr + len(ms.words) - pm)

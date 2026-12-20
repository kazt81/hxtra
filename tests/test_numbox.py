"""src/m4/numbox.s and tools/numbox.py: the box GR Meter's Number and Show dB and the I/O meters' numbers draw their text into."""
import struct

import pytest

import numbox
from features import dsp_meter

AT, BOX, TEXT, FB = 0x28e60000, 0x28e70000, 0x28e7f000, 0x28d1ce98
CALLS = {getattr(dsp_meter.STOMP, k) & ~1: k for k in numbox.CALLS}
W, H = 20, 6


def test_the_header_is_the_agreed_interface():
    """The offsets GR and the I/O meters were built against: a 0x84-byte header, the widget at +0x2c, its node at +0x5c."""
    assert numbox.FIELDS == {'DRAWN': 0, 'X': 4, 'ROW': 8, 'W': 12, 'H': 16, 'TX': 20, 'TOP': 24, 'ANCHOR': 28, 'FONT': 32,
                             'COLOUR': 36, 'MADE': 40, 'WIDGET': 0x2c, 'NODE': 0x5c, 'SAVE': 0x84}
    assert numbox.FIELDS['NODE'] - numbox.FIELDS['WIDGET'] == 0x30 and numbox.HEAD - numbox.FIELDS['NODE'] == 0x28
    assert numbox.size(86, 22) == 0x84 + 4 * 86 * 22


def test_inc_names_the_entries_or_none():
    inc = numbox.inc({'numbox_give': 0x28f00010, 'numbox_draw': 0x28f00020})['numbox.inc']
    assert '.equ NUMBOX_GIVE, 0x28f00011\n' in inc and '.equ NUMBOX_DRAW, 0x28f00021\n' in inc
    assert '.equ NUMBOX_GIVE, 0x0\n' in numbox.inc()['numbox.inc']
    assert '.equ NB_HEAD, 0x84\n' in inc and '.macro NUMBOX w, h\n' in inc


class Box:
    """numbox.s in tests/m4emu.py with one W x H box at (100, 50), its stock text calls stubbed: draw fills the text's place."""

    def __init__(self, m4emu):
        code, self.sym = m4emu.assemble(numbox.MODULE, [], {}, inc=numbox.module_inc())
        m = self.m = m4emu.M4(code, AT)
        self.calls, self.widget = [], {}
        for at, name in CALLS.items():
            m.stub(at, self.stub(name))
        m.write(BOX, struct.pack('<11I', 0, 100, 50, W, H, 100, 50 + H - 1, 6, numbox.FONT, numbox.TEXT, 0))
        self.screen = bytes(range(256)) * 600
        m.write(FB, self.screen)

    def stub(self, name):
        def run(m):
            self.calls.append(name)
            if name == 'text_font':
                self.widget['font'] = m.reg('r1')
            elif name == 'text_color':
                self.widget['colour'] = m.reg('r1')
            elif name == 'text_set':
                self.widget['text'] = m.read(m.reg('r1'), m.reg('r2')).decode()
            elif name == 'text_draw':
                assert m.reg('r0') == m.reg('r1') == FB and m.reg('r2') == BOX + numbox.FIELDS['WIDGET']
                self.px(102, 52, 0xf7bd)
        return run

    def px(self, x, y, value=None):
        if value is not None:
            self.m.write(FB + 2 * (240 * x + y), struct.pack('<H', value))
        return struct.unpack('<H', self.m.read(FB + 2 * (240 * x + y), 2))[0]

    def draw(self, text):
        self.m.write(TEXT, text.encode())
        self.m.call(AT + self.sym['numbox_draw'], BOX, FB, TEXT, len(text))

    def give(self):
        self.m.call(AT + self.sym['numbox_give'], BOX, FB)

    def shown(self):
        return self.m.read(FB, len(self.screen))


def test_draw_fills_the_box_and_give_puts_the_screen_back(m4emu):
    b = Box(m4emu)
    b.draw('-7dB')
    assert b.widget == {'font': numbox.FONT, 'colour': numbox.TEXT, 'text': '-7dB'}
    assert b.m.u32(BOX) == 1
    assert b.px(102, 52) == 0xf7bd
    assert {b.px(100 + x, 50 + y) for x in range(W) for y in range(H) if (x, y) != (2, 2)} == {numbox.BLACK}
    assert b.px(99, 50) == b.screen[2 * (240 * 99 + 50)] | b.screen[2 * (240 * 99 + 50) + 1] << 8, 'nothing outside the box'
    b.give()
    assert b.shown() == b.screen and b.m.u32(BOX) == 0


def test_the_widget_is_made_once(m4emu):
    b = Box(m4emu)
    b.draw('-7dB')
    b.calls.clear()
    b.draw('-8dB')
    assert 'text_init' not in b.calls and b.widget['text'] == '-8dB'
    assert b.calls.index('widget_lock') < b.calls.index('text_draw') < b.calls.index('widget_unlock')


@pytest.mark.parametrize('under', [0x0000, 0xffff, 0x1234])
def test_a_stock_repaint_under_the_box_is_kept_and_given_back(m4emu, under):
    """What a stock paint drew under the box since the last draw, even in black or white, is what the box gives back."""
    b = Box(m4emu)
    b.draw('-7dB')
    b.px(110, 53, under)
    b.draw('-7dB')
    b.give()
    want = bytearray(b.screen)
    struct.pack_into('<H', want, 2 * (240 * 110 + 53), under)
    assert b.shown() == bytes(want)


def test_give_leaves_what_a_stock_paint_drew_over_the_box(m4emu):
    b = Box(m4emu)
    b.draw('-7dB')
    b.px(104, 51, 0x4321)
    b.give()
    assert b.px(104, 51) == 0x4321
    assert b.px(105, 51) == b.screen[2 * (240 * 105 + 51)] | b.screen[2 * (240 * 105 + 51) + 1] << 8


def test_give_without_a_draw_changes_nothing(m4emu):
    b = Box(m4emu)
    b.give()
    assert b.shown() == b.screen and not b.calls

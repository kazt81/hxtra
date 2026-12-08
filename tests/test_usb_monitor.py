"""tools/features/usb_monitor.py and src/m4/usb_monitor.s: the handlers in unicorn (path A's Main sent as Send while the setting says
Send/USB or USB Only, everything else untouched; the setting sent after path A's destination inside USB Input Trim; a turn
or a reset sending path A again only when the destination or the mode changes), the firmware it builds (its setting in
Ins/Outs, the virtual setting, the hooks), and the stock facts the trim rests on (USB In 1/2 Trim is I/O setting 0x99, read from
the I/O store as the stock setters send it). USB In 3/4 Trim (I/O setting 0xa2): its handlers with stubs, and the built firmware's
stock settings code running them (the init, the knob's steps, the text and label, the setters, the boot's re-apply, the Global
Settings reset, the Globals file)."""
import os
import struct

import pytest

import features
import patch_amp as pa
import setting_ids
from features import usb_monitor as um
from features import splash
import patch_menu as pm
from firmware import assert_virtual, branch_target, built, built_e0, reader, stock_e0, stock_entry
from test_hxtra import IO_ENGINE, IO_KEYED, page_table
from test_virtual_settings import MEMCPY, MUTEX_LOCK, MUTEX_UNLOCK, stock_m4

MODS = features.load()
IDS = setting_ids.by_name()
ID = IDS['usb_monitor.path_a']
MOD = 0x28e60000
GET_VALUE = 0x28e1f844
STOCK = 0x28e70000                          # stands in for the moved prologue of 0x28df5760
ENGINE, SET_OUTPUT = 0x28d92a98, 0x28e03c68
PARAM_FIND, PARAM_SEND = 0x28df35a0, 0x28df35e8
TRIM_NAME, TRIM_ID, TRIM_TYPE = 4209, 0x99, 1       # usbInGain0_1, USB In 1/2 Trim, a stand-in for its store's type
IO_FIRST, IO_LAST = 0x96, 0xa4              # the I/O settings, which GET_VALUE reads from the I/O store
IO_STORE, IO_RECORD = 0x2845e98c, 0x2c      # their records: the type byte at +4, the value at +8, the app parameter's handle at +0x1c
IO_LABELS, IO_KEYS = 0x28e252f4, 0x28e3ec68     # by ID - IO_FIRST: their labels (char[27]) and app parameters (i32 string indices)
DATA = 0x30000000                           # a context and an app for um_send to read
CTX, APP, PCTX, INST, HANDLE = DATA, DATA + 0x100, DATA + 0x2000, 0x7777, 0x5150
MAIN, SEND = 1, 6
SEND_USB, USB_ONLY, MAIN_SEND = 1, 2, 3
T34_CODE = 30                               # USB In 3/4 Trim's word in USB Input Trim: its dB + 1000 * 30, above the modes' K
_code = {}


def io_record(pid):
    return IO_STORE + IO_RECORD * (pid - IO_FIRST)


class Monitor:
    """usb_monitor.s in tests/m4emu.py's M4: GET_VALUE answers self.value (None: unset) for the setting, and an I/O setting from its
    record in the I/O store, as the stock getter does; self.trim is USB In 1/2 Trim's record (None: GET_VALUE fails); the stock
    send, ENGINE and SET_OUTPUT logged."""

    def __init__(self, m4emu, profile=um.STOMP, layout=pm.STOMP_MENU, phones=False):
        self.profile = profile
        key = (profile.send, phones)
        if key not in _code:
            inc = um.monitor_inc(profile) + ('.equ UM_PHONES, 1\n' if phones else '@ no Phones block\n')
            _code[key] = m4emu.assemble('src/m4/usb_monitor.s', MODS, IDS,
                                       inc={'usb_monitor.inc': inc}, layout=layout)
        code, self.sym = _code[key]
        self.m = m4emu.M4(code, MOD)
        self.value, self.trim = None, -12.5
        self.m.stub(profile.get, self.get_value)
        self.m.stub(STOCK, lambda m: m.reg('r0', 0x55))
        self.m.stub(profile.engine, lambda m: m.reg('r0', 0x2844adcc))
        self.m.stub(profile.output)
        self.has_param, self.modes, self.words, self.result = True, [], [], 0
        self.m.stub(profile.find, self.find)
        self.m.stub(profile.param_send, self.param)
        self.m.map(DATA, 0x4000)
        self.m.u32(CTX + 0xc, PCTX - 4)
        self.m.u32(APP + 0xac8, INST)

    def find(self, m):
        assert (m.reg('r0'), m.reg('r1'), m.reg('r2')) == (PCTX, INST, TRIM_NAME), 'USB Input Trim, usbInGain0_1'
        if self.has_param:
            m.u32(m.reg('r3'), HANDLE)
        m.reg('r0', 0 if self.has_param else -3)

    def param(self, m):
        assert (m.reg('r0'), m.reg('r1'), m.reg('r2')) == (PCTX, INST, HANDLE)
        kind, value = struct.unpack('<Bxxxf', m.read(m.reg('r3'), 8))
        self.words.append((kind, value))
        code = round(value / 1000)
        if code != T34_CODE:                                # not a USB In 3/4 Trim word
            self.modes.append((kind, code - 1, value - 1000 * code))
        m.reg('r0', self.result)

    @property
    def trim(self):
        return self._trim

    @trim.setter
    def trim(self, value):
        self._trim = value
        self.m.write(io_record(TRIM_ID) + 4, struct.pack('<B3xf', TRIM_TYPE, value or 0.0))

    def get_value(self, m):
        pid, out = m.reg('r0'), m.reg('r1')
        if pid != ID:
            assert IO_FIRST <= pid <= IO_LAST, f'GET_VALUE({pid:#x}): not an I/O setting'
            if self.trim is None:
                m.reg('r0', -3)
                return
            m.u8(out, m.read(io_record(pid) + 4, 1)[0])     # the type byte alone, as the stock getter stores it
            m.write(out + 4, m.read(io_record(pid) + 8, 4))
            m.reg('r0', 0)
            return
        if self.value is None:
            m.reg('r0', -1)
        else:
            m.write(m.reg('r1'), struct.pack('<II', 2, self.value))
            m.reg('r0', 0)

    def send(self, ctx, app, path, value):
        """um_send as the owned 0x28df5760 -> (ctx, app, path, value) that reached the stock function."""
        before = len(self.m.calls(STOCK))
        self.m.reg('r12', STOCK | 1)
        assert self.m.call(MOD + self.sym['um_send'], ctx, app, path, value) == 0x55, 'the stock send\'s result'
        got = self.m.calls(STOCK)[before:]
        assert len(got) == 1
        return tuple(got[0])

    def apply(self, sym, *args):
        """The SET_OUTPUT calls (engine, position, value) a handler made."""
        before = len(self.m.calls(self.profile.output))
        self.m.call(MOD + self.sym[sym], *args)
        return [tuple(r[:3]) for r in self.m.calls(self.profile.output)[before:]]


@pytest.fixture
def mon(m4emu):
    return Monitor(m4emu)


def test_feature_setting():
    s, = um.SETTINGS
    assert um.FLAG == 'HX_USB_MONITOR' and um.MENU == 'Ins/Outs'
    assert pm.STOCK_CATEGORIES['Ins/Outs'] == (0, 0x28e3b55c)
    assert s.values == (b'Main L/R', b'Send/USB', b'USB Only', b'Main+Snd') and s.default == 0 and um.WEB == 'dsp'
    assert all(len(v) <= 8 for v in s.values)
    assert (ID, 112, 0, 2) in [(v, c, b, n) for v, c, b, n, who, _ in setting_ids.VIRTUAL if who == 'usb_monitor.path_a']


@pytest.mark.parametrize('value, sent', [(None, MAIN), (0, MAIN), (SEND_USB, SEND), (USB_ONLY, SEND), (MAIN_SEND, MAIN)])
def test_path_a_main_follows_the_setting(mon, value, sent):
    mon.value = value
    assert mon.send(CTX, APP, 0, MAIN) == (CTX, APP, 0, sent)


@pytest.mark.parametrize('path, dest', [(0, 0), (0, SEND), (1, 0), (1, MAIN), (1, SEND)])
def test_everything_else_goes_through(mon, path, dest):
    mon.value = 1
    assert mon.send(CTX, APP, path, dest) == (CTX, APP, path, dest)


@pytest.mark.parametrize('value', [None, 0, SEND_USB, USB_ONLY, MAIN_SEND])
def test_the_mode_follows_path_a(mon, value):
    mon.value = value
    mon.send(CTX, APP, 0, MAIN)
    assert mon.modes == [(TRIM_TYPE, value or 0, -12.5)], 'the setting inside the trim, after the destination'


def test_an_unset_trim_goes_as_0_db(mon):
    mon.value, mon.trim = USB_ONLY, None
    mon.send(CTX, APP, 0, MAIN)
    assert mon.modes == [(0, USB_ONLY, 0.0)]


@pytest.mark.parametrize('trim', [-60.0, 0.0, 18.0])
def test_the_trim_rides_along(mon, trim):
    mon.value, mon.trim = SEND_USB, trim
    mon.send(CTX, APP, 0, MAIN)
    assert mon.modes == [(TRIM_TYPE, SEND_USB, trim)], 'the trim the DSP hands on after taking the mode out'


@pytest.mark.parametrize('path, dest', [(1, 0), (1, SEND)])
def test_path_b_sends_no_mode(mon, path, dest):
    mon.value = USB_ONLY
    mon.send(CTX, APP, path, dest)
    assert mon.modes == []


def test_no_mode_when_the_stock_send_fails(mon):
    mon.value = USB_ONLY
    mon.m.stub(STOCK, lambda m: m.reg('r0', -3))
    mon.m.reg('r12', STOCK | 1)
    assert mon.m.call(MOD + mon.sym['um_send'], CTX, APP, 0, MAIN) == (-3) & 0xffffffff
    assert mon.modes == [] and not mon.m.calls(PARAM_FIND), 'the app is not read when the stock send gave up'


def test_no_mode_without_the_trim_parameter(mon):
    mon.value = USB_ONLY
    mon.has_param = False
    assert mon.send(CTX, APP, 0, MAIN)[3] == SEND
    assert mon.modes == []


def test_xl_monitor_uses_the_same_signal_routing(m4emu):
    mon = Monitor(m4emu, um.XL, pm.XL_MENU)
    for mode, destination in ((0, MAIN), (SEND_USB, SEND), (USB_ONLY, SEND), (MAIN_SEND, MAIN)):
        mon.value = mode
        assert mon.send(CTX, APP, 0, MAIN)[3] == destination
        assert mon.modes[-1] == (TRIM_TYPE, mode, -12.5)
    mon.value = SEND_USB
    assert mon.apply('um_changed', 0x3333, ID) == [(0x2844adcc, 9, MAIN)]


def test_xl_leaves_usb34_trim_out(m4emu):
    """The XL has no USB In 3/4 Trim row (no XL_STOCK_ROWS), so its hxtra.inc has no SETTING_USB_MONITOR_USB34_TRIM: its M4 code
    has none of the trim's handlers or state, and a send of path A puts the mode word alone on usbInGain0_1, no code 30 word
    before it."""
    assert pm.feature_rows(um, pm.XL_MENU) == () and pm.feature_rows(um) == um.STOCK_ROWS
    mon = Monitor(m4emu, um.XL, pm.XL_MENU)
    assert not [s for s in mon.sym if s.startswith(('um_io', 'um_t34', 'um_trim'))]
    assert {'um_io_init', 'um_io_send_r4', 'um_io_send_r5', 'um_io_reset', 'um_t34_send', 'um_trim_saved'} <= set(Monitor(m4emu).sym)
    mon.value = SEND_USB
    mon.send(CTX, APP, 0, MAIN)
    assert [round(value / 1000) for _, value in mon.words] == [SEND_USB + 1]


@pytest.mark.firmware
def test_xl_firmware_routes_monitor_and_settings():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    load = lambda n: pa.get_entry_swapped(archive, n)
    stock = reader(load(0))
    profile = um.XL
    assert stock(profile.send, 4) == um.SEND_FN_STOCK
    assert stock(profile.send + 0x4a, 4) == bytes.fromhex('d6f8c81a')
    assert branch_target(profile.send + 0x5a, stock(profile.send + 0x5a, 4)) == profile.param_send
    assert stock(profile.find, 6) == bytes.fromhex('084611461a46')
    entries, on = pm.menu_entries(load, [splash, um], {'HX_USB_MONITOR': '1'}, IDS, layout=pm.XL_MENU)
    assert um in on
    read = reader(entries[0])
    for fn in (profile.send, profile.changed, profile.page):
        assert branch_target(fn, read(fn, 4)) >= pm.XL_MENU.base
    stock_ids = (0x1f, 0x5e, 2, 3, 0x9a, 0x99, 0x9e, 0x9c)
    for site in pm.XL_MENU.sites:
        table = page_table(read, 0, site, pm.XL_MENU)
        assert struct.unpack('<9H', read(table, 18)) == (*stock_ids, ID)


def test_send_usb_to_usb_only_sends_again(mon):
    mon.value = SEND_USB
    mon.send(CTX, APP, 0, MAIN)
    mon.value = USB_ONLY
    assert mon.apply('um_changed', 0x3333, ID) == [(0x2844adcc, 9, MAIN)], 'same destination, another mode'
    mon.send(CTX, APP, 0, MAIN)
    assert mon.modes[-1][1] == USB_ONLY
    assert mon.apply('um_page', 0x3333) == []


def test_main_to_main_send_sends_again(mon):
    mon.value = 0
    mon.send(CTX, APP, 0, MAIN)
    mon.value = MAIN_SEND
    assert mon.apply('um_changed', 0x3333, ID) == [(0x2844adcc, 9, MAIN)], 'same destination, another mode'
    assert mon.send(CTX, APP, 0, MAIN)[3] == MAIN
    assert mon.modes[-1][1] == MAIN_SEND


def test_a_turn_sends_path_a_again(mon):
    mon.value = 0
    mon.send(CTX, APP, 0, MAIN)
    mon.value = 1
    assert mon.apply('um_changed', 0x3333, ID) == [(0x2844adcc, 9, MAIN)]
    assert mon.send(CTX, APP, 0, MAIN)[3] == SEND


def test_other_settings_are_ignored(mon):
    mon.send(CTX, APP, 0, MAIN)
    mon.value = 1
    assert mon.apply('um_changed', 0x3333, ID + 1) == []
    assert mon.apply('um_changed', 0x3333, 0x10) == []


def test_a_reset_comes_through_the_page_repaint(mon):
    mon.value = 1
    mon.send(CTX, APP, 0, MAIN)
    mon.value = 0
    assert mon.apply('um_page', 0x3333) == [(0x2844adcc, 9, MAIN)]
    mon.send(CTX, APP, 0, MAIN)                                # where the stock API's call ends on the unit
    assert mon.apply('um_page', 0x3333) == []


def test_nothing_is_sent_when_it_already_matches(mon):
    mon.value = 1
    mon.send(CTX, APP, 0, MAIN)
    assert mon.apply('um_page', 0x3333) == []
    assert mon.apply('um_changed', 0x3333, ID) == []


@pytest.mark.parametrize('first', [None, 0])
def test_nothing_is_sent_while_path_a_is_off_or_unsent(mon, first):
    if first is not None:
        mon.send(CTX, APP, 0, first)
    mon.value = 1
    assert mon.apply('um_changed', 0x3333, ID) == []
    assert mon.apply('um_page', 0x3333) == []


class WithPhones(Monitor):
    """usb_monitor.s built with the Phones block: its Phones Monitor (self.phones) rides in the same code word."""

    def __init__(self, m4emu):
        super().__init__(m4emu, phones=True)
        self.phones = 0

    def get_value(self, m):
        if m.reg('r0') == PHONES_ID:
            m.write(m.reg('r1'), struct.pack('<II', 2, self.phones))
            m.reg('r0', 0)
            return
        super().get_value(m)

    def param(self, m):
        kind, value = struct.unpack('<Bxxxf', m.read(m.reg('r3'), 8))
        self.words.append((kind, value))
        k = round(value / 1000)
        if k != T34_CODE:                                   # not a USB In 3/4 Trim word
            self.modes.append((kind, k % 5 - 1, k // 5 - 1, round(value - 1000 * k, 3)))
        m.reg('r0', self.result)


PHONES_ID = setting_ids.by_name()['phones_block.monitor']


@pytest.mark.parametrize('value, phones', [(0, 0), (SEND_USB, 0), (USB_ONLY, 2), (MAIN_SEND, 1), (0, 2), (SEND_USB, 3), (MAIN_SEND, 4),
                                           (USB_ONLY, 3), (0, 4)])
def test_with_the_phones_block_one_word_carries_both_modes(m4emu, value, phones):
    """K = U + 5 * H (src/sharc/phones_block.asm): U = Path A Out + 1, H = 1 for Phones Monitor's Main L/R and Send, else its value
    (2 HP Block, 3 Dry, 4 Input)."""
    mon = WithPhones(m4emu)
    mon.value, mon.phones = value, phones
    mon.send(CTX, APP, 0, MAIN)
    assert mon.modes == [(TRIM_TYPE, value, max(phones, 1) - 1, -12.5)]
    assert mon.words[0] == (3, 30000.0) and len(mon.words) == 2, 'USB In 3/4 Trim\'s word (code 30, 0 dB) before the mode word'


@pytest.mark.parametrize('value, dest', [(0, SEND), (0, MAIN), (SEND_USB, MAIN)])
def test_um_resend_sends_the_word_and_leaves_path_a_alone(m4emu, value, dest):
    """Phones Monitor's turn (src/m4/phones_block.s) sends the word again with the last path A send's context and app; path A's
    destination isn't sent again, so a preset whose path A goes to Send L/R keeps it."""
    mon = WithPhones(m4emu)
    mon.value = value
    mon.send(CTX, APP, 0, dest)
    mon.modes.clear()
    mon.phones = 2
    mon.m.write(io_record(IDS['usb_monitor.usb34_trim']) + 4, struct.pack('<B3xf', 3, -6.0))
    mon.words.clear()
    assert mon.apply('um_resend') == []
    assert mon.modes == [(TRIM_TYPE, value, 1, -12.5)]
    assert mon.words == [(3, 29994.0), (TRIM_TYPE, 1000.0 * (value + 1 + 10) - 12.5)], 'USB In 3/4 Trim\'s word again, first'


def test_um_resend_sends_nothing_before_a_send(m4emu):
    mon = WithPhones(m4emu)
    assert mon.apply('um_resend') == [] and mon.modes == [] and mon.words == []


def test_without_the_phones_block_no_resend(mon):
    """um_resend and its context are the Phones block's alone: other builds keep next's bytes."""
    assert 'um_resend' not in mon.sym and 'um_ctx' not in mon.sym


class Stop(Exception):
    pass


@pytest.mark.parametrize('phones', (False, True))
def test_um_phones_only_with_the_phones_block_built(phones):
    """UM_PHONES (the Phones block's word) only when the Phones block is built, not whenever its module exists: alone, USB
    monitoring's own control wrapper takes K = U + 5 * H as no mode of its own and hands trim + 6000 dB to the stock trim."""
    class P:
        mods = features.load()
        values = {'usb_monitor': {}} | ({'phones_block': {}} if phones else {})

        def own_entry(self, *a):
            return None

        def module(self, path, inc):
            self.inc = inc
            raise Stop
    p = P()
    with pytest.raises(Stop):
        um.apply(p)
    assert ('.equ UM_PHONES, 1' in p.inc['usb_monitor.inc']) == phones


def test_off_unless_asked_for():
    assert um not in features.enabled(MODS, {})
    assert um in features.enabled(MODS, {'HX_USB_MONITOR': '1'})


# USB In 3/4 Trim: the stock I/O setting 0xa2, its value sent inside USB Input Trim as the trim + 1000 * 30

T34 = IDS['usb_monitor.usb34_trim']
T34_HANDLE = 56                             # usbInGain0_1's slot in the app, which the init copies into 0x99's record
FLOAT, NAN, INF = 3, float('nan'), float('inf')
STORE_LOCK, SETTER_AT, ID_CELL, VAL = 0x2845ee88, MOD + 0x8000, DATA + 0x3000, DATA + 0x3010
LIMITS = bytes(range(0x40, 0x50)) + struct.pack('<I', HANDLE) + bytes(range(0x54, 0x60))   # a record's +0xc..+0x2b: a stand-in


def f32(x):
    return struct.unpack('<f', struct.pack('<f', x))[0]


def word(db):
    """The USB In 3/4 Trim word the DSP gets for a trim, as the M4 works it out in float32."""
    return f32(f32(db) + 1000.0 * T34_CODE)


def test_usb_3_4_trim_s_words_are_code_30():
    """29940..30018 for -60..+18 dB, 0 dB 30000.0 exactly: above 500, where usb_monitor.asm's CTRL_80 reads a code, code 30, and
    the dB back within half of float32's 1/512 there."""
    assert (word(-60.0), word(0.0), word(-0.0), word(18.0)) == (29940.0, 30000.0, 30000.0, 30018.0)
    assert struct.pack('<f', word(0.0)) == struct.pack('<I', 0x46ea6000)
    for db in (-60.0, -19.9333, -0.0667, 0.0, 17.999996, 18.0):
        assert round(word(db) / 1000) == T34_CODE and word(db) - 1000 * T34_CODE == pytest.approx(f32(db), abs=2 ** -10)


@pytest.fixture
def io(mon):
    """The Monitor with the store's mutex as stubs and USB In 1/2 Trim's record as the init leaves it."""
    for fn in (MUTEX_LOCK, MUTEX_UNLOCK):
        mon.m.stub(fn)
    mon.m.write(io_record(TRIM_ID), struct.pack('<iB3xf', TRIM_NAME, TRIM_TYPE, -12.5) + LIMITS)
    mon.m.write(io_record(T34), struct.pack('<i', -1) + b'\0' * (IO_RECORD - 4))
    return mon


def setter_send(mon, handler, pid, kind, value, handle=HANDLE):
    """A stock setter's bl PARAM_SEND(ctx, instance, handle, &{kind, value}) taken by handler, with the ID in r4 and r5 as the
    setters keep it -> (r0, the {type, value} the setter then stores)."""
    a = pm.Asm(SETTER_AT)
    a.h(0xb570)                                 # push {r4-r6, lr}
    a.movw_movt(4, ID_CELL)
    a.h(0x6824, 0x4625)                         # ldr r4,[r4]; mov r5,r4
    a.bl(MOD + mon.sym[handler])
    a.h(0xbd70)                                 # pop {r4-r6, pc}
    mon.m.load(SETTER_AT, a.bytes())
    mon.m.u32(ID_CELL, pid)
    raw = struct.pack('<B3xf', kind, value) if isinstance(value, float) else struct.pack('<B3xI', kind, value)
    mon.m.write(VAL, raw)
    r0 = mon.m.call(SETTER_AT, PCTX, INST, handle, VAL)
    kind, value = struct.unpack('<B3xf', mon.m.read(VAL, 8))
    return r0 - (1 << 32) if r0 >> 31 else r0, (kind, value)


@pytest.mark.parametrize('handler', ['um_io_send_r4', 'um_io_send_r5'])
@pytest.mark.parametrize('kind, value, db', [
    (FLOAT, -6.0, -6.0), (FLOAT, 0.0, 0.0), (FLOAT, f32(17.999996), f32(17.999996)), (FLOAT, -60.0, -60.0), (FLOAT, 18.0, 18.0),
    (FLOAT, 18.5, 18.0), (FLOAT, -60.5, -60.0), (FLOAT, INF, 18.0), (FLOAT, -INF, -60.0), (FLOAT, NAN, 0.0),
    (0, 0, 0.0), (0, 0x40c00000, 0.0), (2, 5, 0.0),   # a stock Globals file's nil, or anything but a float: 0 dB
])
def test_usb_3_4_trim_is_stored_within_its_limits_and_sent_as_its_word(io, handler, kind, value, db):
    assert setter_send(io, handler, T34, kind, value) == (0, (FLOAT, db))
    assert io.words == [(FLOAT, word(db))], 'to USB In 1/2 Trim\'s handle, the same context and instance'


def test_usb_3_4_trim_s_send_never_fails_its_setter(io):
    io.result = -4
    assert setter_send(io, 'um_io_send_r5', T34, FLOAT, -6.0) == (0, (FLOAT, -6.0))
    assert io.words == [(FLOAT, word(-6.0))]


def test_usb_3_4_trim_is_stored_but_not_sent_without_usb_in_1_2_trim_s_handle(io):
    io.m.u32(io_record(TRIM_ID) + 0x1c, 0)
    assert setter_send(io, 'um_io_send_r4', T34, FLOAT, -6.0, handle=0) == (0, (FLOAT, -6.0))
    assert io.words == []


@pytest.mark.parametrize('handler', ['um_io_send_r4', 'um_io_send_r5'])
@pytest.mark.parametrize('pid', [TRIM_ID, IO_FIRST, 0x97, 0xa3, IO_LAST])
@pytest.mark.parametrize('result', [0, -3])
def test_other_io_settings_are_sent_as_they_came(io, handler, pid, result):
    io.result = result
    assert setter_send(io, handler, pid, FLOAT, 25.0) == (result, (FLOAT, 25.0))
    assert io.words == [(FLOAT, 25.0)]


def test_init_gives_usb_3_4_trim_usb_in_1_2_trim_s_limits(io):
    trim = io.m.read(io_record(TRIM_ID), IO_RECORD)
    io.m.call(MOD + io.sym['um_io_init'], 0x3333)
    assert io.m.read(io_record(T34), IO_RECORD) == struct.pack('<iB3xf', -1, FLOAT, 0.0) + LIMITS[:0x10] + b'\0' * 4 + LIMITS[0x14:]
    assert io.m.read(io_record(TRIM_ID), IO_RECORD) == trim
    assert [r[0] for r in io.m.calls(MUTEX_LOCK)] == [STORE_LOCK] and [r[0] for r in io.m.calls(MUTEX_UNLOCK)] == [STORE_LOCK]


def test_init_keeps_a_stored_usb_3_4_trim(io):
    io.m.write(io_record(T34) + 4, struct.pack('<B3xf', FLOAT, -6.0))
    io.m.call(MOD + io.sym['um_io_init'], 0x3333)
    assert io.m.read(io_record(T34) + 4, 8) == struct.pack('<B3xf', FLOAT, -6.0)
    assert io.m.read(io_record(T34) + 0xc, 0x20) == LIMITS[:0x10] + b'\0' * 4 + LIMITS[0x14:]


def test_init_leaves_usb_3_4_trim_when_usb_in_1_2_trim_has_no_key(io):
    io.m.u32(io_record(TRIM_ID), -1)
    before = io.m.read(io_record(T34), IO_RECORD)
    io.m.call(MOD + io.sym['um_io_init'], 0x3333)
    assert io.m.read(io_record(T34), IO_RECORD) == before
    assert len(io.m.calls(MUTEX_LOCK)) == len(io.m.calls(MUTEX_UNLOCK)) == 1


def init_over(io, before, copied):
    """um_io_init_save with USB In 1/2 Trim's record holding before, the init's copy of the app's value (copied), then
    um_io_init -> USB In 1/2 Trim's {type, value}; each {type, value} as the record's 8 bytes from +4."""
    io.m.write(io_record(TRIM_ID) + 4, before)
    io.m.call(MOD + io.sym['um_io_init_save'], 0x3333, 0x4444, 0x5555, 0x6666)
    io.m.write(io_record(TRIM_ID) + 4, copied)
    io.m.call(MOD + io.sym['um_io_init'], 0x3333, 0x4444, 0x5555, 0x6666)
    return io.m.read(io_record(TRIM_ID) + 4, 8)


@pytest.mark.parametrize('code', [word(-20.0), word(0.0), word(-60.0), word(18.0), 1000.0 * (USB_ONLY + 1) - 6.0, 940.0,
                                  4018.0, 24018.0, f32(500.0001), INF])     # 24018: the Phones block's Input beside Main+Snd
def test_init_gives_usb_in_1_2_trim_back_its_value_over_a_code_word(io, code):
    own = struct.pack('<B3xf', FLOAT, -6.0)
    assert init_over(io, own, struct.pack('<B3xf', FLOAT, code)) == own
    assert [r[0] for r in io.m.calls(MUTEX_LOCK)] == [r[0] for r in io.m.calls(MUTEX_UNLOCK)] == [STORE_LOCK] * 2


@pytest.mark.parametrize('copied', [
    struct.pack('<B3xf', FLOAT, -12.5), struct.pack('<B3xf', FLOAT, 500.0), struct.pack('<B3xf', FLOAT, 18.0),
    struct.pack('<B3xf', FLOAT, -250.0), struct.pack('<B3xf', FLOAT, -INF), struct.pack('<B3xf', FLOAT, NAN),
    struct.pack('<B3xf', 2, 30000.0), struct.pack('<B3xI', 0, 0),
])
def test_init_keeps_usb_in_1_2_trim_s_copy_unless_a_code_word(io, copied):
    assert init_over(io, struct.pack('<B3xf', FLOAT, -6.0), copied) == copied


@pytest.mark.parametrize('before, back', [
    ((FLOAT, word(-20.0)), (FLOAT, 0.0)), ((FLOAT, 1000.0 * (USB_ONLY + 1) - 6.0), (FLOAT, 0.0)),
    ((FLOAT, f32(500.0001)), (FLOAT, 0.0)), ((FLOAT, INF), (FLOAT, 0.0)),
    ((FLOAT, 500.0), (FLOAT, 500.0)), ((FLOAT, -INF), (FLOAT, -INF)), ((FLOAT, NAN), (FLOAT, NAN)), ((2, 30000.0), (2, 30000.0)),
])
def test_init_gives_usb_in_1_2_trim_0_db_over_a_code_word_it_held_before_the_init_too(io, before, back):
    """A code word in USB In 1/2 Trim's record before the init too (a Globals file saved while a build left one there) is not
    given back: 0 dB is. Anything else it held comes back as it was."""
    assert init_over(io, struct.pack('<B3xf', *before), struct.pack('<B3xf', FLOAT, word(-6.0))) == struct.pack('<B3xf', *back)


def test_init_gives_usb_in_1_2_trim_back_its_type_too(io):
    own = struct.pack('<B3xI', 0, 0)                # the boot's record: all 0
    assert init_over(io, own, struct.pack('<B3xf', FLOAT, word(-20.0))) == own
    own = struct.pack('<B3xf', FLOAT, -7.5)
    assert init_over(io, own, struct.pack('<B3xf', FLOAT, 1000.0 * (SEND_USB + 1))) == own, 'the save is of each init'


def test_global_settings_reset_sets_usb_3_4_trim_to_0_db_through_the_step_setter(io):
    got = []
    io.m.stub(setting_ids.SETTERS[0], lambda m: got.append((m.reg('r0'), m.reg('r1'), m.read(m.reg('r2'), 8), m.reg('r3'))))
    io.m.call(MOD + io.sym['um_io_reset'], 0x3333, 0x4444, 0x5555, 0x6666)
    assert got == [(0x3333, T34, struct.pack('<If', FLOAT, 0.0), 0)], 'the I/O reset\'s context, how 0 as it passes'


@pytest.mark.parametrize('kind, value, sent', [
    (FLOAT, 0.0, 30000.0), (FLOAT, -0.0, 30000.0), (FLOAT, NAN, 30000.0), (0, 0, 30000.0), (2, 7, 30000.0),
    (FLOAT, -6.0, 29994.0), (FLOAT, 18.0, 30018.0), (FLOAT, -60.0, 29940.0), (FLOAT, 30.0, 30018.0),
    (FLOAT, -0.0667, word(-0.0667)),
])
@pytest.mark.parametrize('mode', [0, SEND_USB, USB_ONLY, MAIN_SEND])
def test_the_mode_brings_usb_3_4_trim_along_even_at_0_db(io, mode, kind, value, sent):
    """USB In 3/4 Trim's word goes first and the mode word last, so the last value usbInGain0_1 gets from a preset's load is the
    mode word."""
    io.value = mode
    raw = struct.pack('<B3xf', kind, value) if isinstance(value, float) else struct.pack('<B3xI', kind, value)
    io.m.write(io_record(T34) + 4, raw)
    io.send(CTX, APP, 0, MAIN)
    assert io.modes == [(TRIM_TYPE, mode, -12.5)]
    assert io.words == [(FLOAT, sent), (TRIM_TYPE, 1000.0 * (mode + 1) - 12.5)], 'before the mode word, under its handle'


@pytest.mark.parametrize('handler', ['um_io_send_r4', 'um_io_send_r5'])
@pytest.mark.parametrize('value, sent', [(0.0, 30000.0), (-0.0, 30000.0), (-60.0, 29940.0), (18.0, 30018.0), (-6.0, 29994.0)])
def test_usb_3_4_trim_s_setter_sends_its_db_plus_30000(io, handler, value, sent):
    assert setter_send(io, handler, T34, FLOAT, value) == (0, (FLOAT, value))
    assert io.words == [(FLOAT, sent)]
    assert io.modes == [], 'no mode word: code 30'


def test_no_usb_3_4_trim_word_when_its_get_fails(io):
    io.value, io.trim = USB_ONLY, None              # GET_VALUE fails for every I/O setting
    io.m.write(io_record(T34) + 4, struct.pack('<B3xf', FLOAT, -6.0))
    io.send(CTX, APP, 0, MAIN)
    assert io.words == [(0, 1000 * (USB_ONLY + 1))]


@pytest.mark.firmware
def test_firmware():
    read, on = built({'HX_USB_MONITOR': '1'}, MODS)
    assert 'usb_monitor' in on
    assert read(um.SEND_FN, 4) != um.SEND_FN_STOCK, 'the send goes to the handler'
    for fn, stock in ((um.CHANGED, um.CHANGED_STOCK), (um.PAGE, um.PAGE_STOCK)):
        assert read(fn, 4) != stock, f'{fn:#x} is chained'
        assert branch_target(fn, read(fn, 4)) > fn, f'{fn:#x} branches to its chain'
    assert_virtual(built_e0({'HX_USB_MONITOR': '1'}, MODS), um, um.SETTINGS[0])
    assert read(um.IO_INIT, 4) != um.IO_INIT_STOCK and branch_target(um.IO_INIT, read(um.IO_INIT, 4)) > um.IO_INIT
    assert all(branch_target(site, read(site, 4)) > site for site, _ in um.IO_SENDS), 'each I/O send goes to a handler'
    assert branch_target(um.IO_RESET_CALL, read(um.IO_RESET_CALL, 4)) > um.IO_RESET_CALL
    assert read(um.IO_LABELS + pm.NAME_LEN * (T34 - IO_FIRST), pm.NAME_LEN) == um.T34_LABEL.ljust(pm.NAME_LEN, b'\0')


@pytest.mark.firmware
def test_ins_outs_last_empty_slot_holds_the_setting_and_page_4_usb_3_4_trim():
    read, _ = built({'HX_USB_MONITOR': '1'}, MODS)
    stock_ids = (0x1f, 0x5e, 2, 3, 0x9a, 0x99, 0x9e, 0x9c)
    for site in pm.SITES:
        table = page_table(read, 0, site)
        assert struct.unpack('<12H', read(table, 24)) == (*stock_ids, ID, T34, pm.EMPTY_SLOT, pm.EMPTY_SLOT), site
    pages = struct.unpack('<I', read(pm.ARRAYS['pages'][1][0], 4))[0]
    assert read(pages, 4) == struct.pack('<I', 4), 'Ins/Outs has a fourth page'


@pytest.mark.firmware
@pytest.mark.parametrize('flags', [('HX_PHONES_BLOCK',), ('HX_VOLUME_OFF',), ('HX_PHONES_BLOCK', 'HX_VOLUME_OFF')])
def test_beside_a_replaced_stock_row_usb_3_4_trim_follows_path_a_out_on_page_4(flags):
    """The Phones block's Phones Monitor and Volume Off's Volume Controls take the stock ones' slots (REPLACES), which leaves
    page 3's third slot empty and puts Path A Out on page 4: USB In 3/4 Trim follows it there."""
    read, _ = built({'HX_USB_MONITOR': '1', **{f: '1' for f in flags}}, MODS)
    stock_ids = (0x1f, 0x5e, 2, 3, 0x9a, 0x99, IDS['phones_block.monitor'] if 'HX_PHONES_BLOCK' in flags else 0x9e,
                 IDS['volume_off.controls'] if 'HX_VOLUME_OFF' in flags else 0x9c, pm.EMPTY_SLOT)
    for site in pm.SITES:
        table = page_table(read, 0, site)
        assert struct.unpack('<12H', read(table, 24)) == (*stock_ids, ID, T34, pm.EMPTY_SLOT), site
    pages = struct.unpack('<I', read(pm.ARRAYS['pages'][1][0], 4))[0]
    assert read(pages, 4) == struct.pack('<I', 4)


@pytest.mark.firmware
def test_the_default_build_leaves_the_io_settings_alone():
    read, stock = built({}, MODS)[0], reader(stock_e0())
    for at, n in ((um.IO_INIT, 4), (um.IO_RESET_CALL, 4), (um.IO_LABELS, pm.NAME_LEN * (IO_LAST + 1 - IO_FIRST)),
                  *((site, 4) for site, _ in um.IO_SENDS)):
        assert read(at, n) == stock(at, n), hex(at)


# the stock facts the trim rests on

LABEL, STEP = 0x28d97634, 0x28e20158       # (ID, dst, n): a setting's label; (ID, delta, how): a Global Settings knob's turn
STEP_SET, SET, RESET = setting_ids.SETTERS  # (ctx, ID, &{type, value}, how): the step's, other code's; (ctx, ID, how): a click's
MEMSET, APP_INSTANCE, CHANGE_MESSAGE = 0x28e24b78, 0x28df3550, 0x28e04ea8   # stubs: (dst, byte, n); (ctx, 0); (0, ID, &value)
OUT, DST, SCTX = 0x28f10000, 0x28f10100, 0x28f10200


def stock_code(m4emu):
    """The stock Entry 0's code in unicorn, the mutex and memcpy as stubs."""
    m = stock_m4(m4emu)
    for fn in (MUTEX_LOCK, MUTEX_UNLOCK):
        m.stub(fn)
    m.stub(MEMCPY, lambda m: m.write(m.reg('r0'), m.read(m.reg('r1'), m.reg('r2'))))
    return m


@pytest.mark.firmware
def test_trim_id_is_usb_in_1_2_trim(m4emu):
    """TRIM_ID is USB In 1/2 Trim, and its app parameter is the one um_mode sends: the long-label function takes an I/O setting's
    label from IO_LABELS (shown 'USB In 1/2' over 'Trim'), and IO_KEYS gives usbInGain0_1 (string 4209, tests/test_usbmon.py) for
    it. ID 3, which um_mode read before, is Send/Return R in the main store."""
    read = reader(stock_e0())
    assert read(IO_LABELS + pm.NAME_LEN * (TRIM_ID - IO_FIRST), pm.NAME_LEN).split(b'\0')[0] == b'Trim\nUSB In 1/2'
    assert struct.unpack('<i', read(IO_KEYS + 4 * (TRIM_ID - IO_FIRST), 4)) == (TRIM_NAME,)
    m = stock_code(m4emu)
    for pid, label in ((TRIM_ID, b'Trim\nUSB In 1/2'), (3, b'Return R\nSend/')):
        m.write(DST, b'\0' * pm.NAME_LEN)
        assert m.call(LABEL, pid, DST, pm.NAME_LEN) == 0
        assert m.read(DST, pm.NAME_LEN).split(b'\0')[0] == label, hex(pid)


@pytest.mark.firmware
def test_get_value_reads_the_io_settings_from_the_io_store(m4emu):
    """The stock GET_VALUE takes IDs IO_FIRST..IO_LAST from their records in the I/O store, as Monitor's stub does: the type byte at
    +4 into out (that byte alone) and the value at +8 into out + 4. The IDs either side of the range have no value."""
    m = stock_code(m4emu)
    for pid in range(IO_FIRST, IO_LAST + 1):
        m.write(io_record(pid) + 4, struct.pack('<B3xI', pid - IO_FIRST + 1, 0x5a5a0000 + pid))
    for pid in range(IO_FIRST - 1, IO_LAST + 2):
        m.write(OUT, b'\xee' * 8)
        r0 = m.call(GET_VALUE, pid, OUT)
        if IO_FIRST <= pid <= IO_LAST:
            assert (r0, m.read(OUT, 8)) == (0, struct.pack('<B3sI', pid - IO_FIRST + 1, b'\xee' * 3, 0x5a5a0000 + pid)), hex(pid)
        else:
            assert (r0, m.read(OUT, 8)) == ((-3) & 0xffffffff, b'\xee' * 8), hex(pid)


@pytest.mark.firmware
def test_the_io_ids_no_stock_row_may_take_are_the_stock_s(m4emu):
    """tests/test_hxtra.py keeps stock rows off the I/O IDs whose stock key names an app parameter (IO_KEYED, from IO_KEYS: a
    row's setters would send to that parameter) and off those whose stock setters call the engine around the send
    (IO_ENGINE): each of the three setters calls ENGINE_CALL with 1, then 0, for exactly those."""
    read = reader(stock_e0())
    ids = range(IO_FIRST, IO_LAST + 1)
    keys = struct.unpack('<%di' % len(ids), read(IO_KEYS, 4 * len(ids)))
    assert {pid for pid, key in zip(ids, keys) if key != -1} == IO_KEYED
    m = stock_code(m4emu)
    m.stub(MEMSET, lambda m: m.write(m.reg('r0'), bytes([m.reg('r1') & 0xff]) * m.reg('r2')))
    m.stub(APP_INSTANCE, lambda m: m.reg('r0', INST))
    for fn in (CHANGE_MESSAGE, PARAM_SEND, NOTIFY, ENGINE_CALL):
        m.stub(fn, lambda m: m.reg('r0', 0))
    m.u32(SCTX + 0xc, PCTX - 4)
    for setter in setting_ids.SETTERS:
        engine = set()
        for pid in ids:
            m.write(io_record(pid) + 4, struct.pack('<B3xf', FLOAT, -6.0))
            m.u8(io_record(pid) + 0x18, FLOAT)
            m.write(io_record(pid) + 0x28, struct.pack('<f', 0.0))
            m.write(OUT, struct.pack('<B3xf', FLOAT, -19.4))
            before = len(m.calls(ENGINE_CALL))
            assert (m.call(RESET, SCTX, pid, 1) if setter == RESET else m.call(setter, SCTX, pid, OUT, 1)) == 0
            calls = [tuple(c[:2]) for c in m.calls(ENGINE_CALL)[before:]]
            assert calls in ([], [(0, 1), (0, 0)]), hex(pid)
            engine |= {pid} if calls else set()
        assert engine == IO_ENGINE, hex(setter)


CALLER = {STEP_SET: STEP + 0xde, SET: 0x28d93dac, RESET: 0x28dceea6}  # a bl to each: the step's, 0x28d93d8c's (masterVolume), a click's


@pytest.mark.firmware
@pytest.mark.parametrize('setter', setting_ids.SETTERS, ids=('step', 'set', 'reset'))
def test_each_stock_setter_sends_the_trim_as_it_stores_it(m4emu, setter):
    """A turn of USB In 1/2 Trim goes through the step (the turn's b.w at 0x28dcefc0) to STEP_SET, and a click to RESET, which takes
    the record's default ({type +0x18, value +0x28}); other code, 0x28d93d8c for one, sets I/O settings with SET. Each sends the
    {type, value} to the app parameter with PARAM_SEND, under the handle in the record (+0x1c), then stores that type and value in
    the record: so GET_VALUE hands um_mode the number the stock last sent, and the DSP gets the trim as it would without the
    feature."""
    read = reader(stock_e0())
    assert branch_target(0x28dcefc0, read(0x28dcefc0, 4)) == STEP
    assert branch_target(CALLER[setter], read(CALLER[setter], 4)) == setter
    m = stock_code(m4emu)
    m.stub(MEMSET, lambda m: m.write(m.reg('r0'), bytes([m.reg('r1') & 0xff]) * m.reg('r2')))
    m.stub(APP_INSTANCE, lambda m: m.reg('r0', INST))
    m.stub(CHANGE_MESSAGE, lambda m: m.reg('r0', 0))
    sent = []

    def param_send(m):
        sent.append((m.reg('r0'), m.reg('r1'), m.reg('r2'), m.read(m.reg('r3'), 8)))
        m.reg('r0', 0)
    m.stub(PARAM_SEND, param_send)
    m.u32(io_record(TRIM_ID) + 0x1c, HANDLE)
    m.u32(SCTX + 0xc, PCTX - 4)
    m.write(io_record(TRIM_ID) + 4, struct.pack('<B3xf', TRIM_TYPE + 1, -6.0))
    m.u8(io_record(TRIM_ID) + 0x18, TRIM_TYPE)
    m.write(io_record(TRIM_ID) + 0x28, struct.pack('<f', 0.0))
    if setter == RESET:
        trim = 0.0
        assert m.call(RESET, SCTX, TRIM_ID, 1) == 0
    else:
        trim = -19.4
        m.write(OUT, struct.pack('<B3xf', TRIM_TYPE, trim))
        assert m.call(setter, SCTX, TRIM_ID, OUT, 1) == 0
    value = struct.pack('<B3xf', TRIM_TYPE, trim)
    assert [(ctx, inst, handle, v[0], v[4:]) for ctx, inst, handle, v in sent] == [(PCTX, INST, HANDLE, TRIM_TYPE, value[4:])]
    assert m.read(io_record(TRIM_ID) + 4, 8) == value
    m.write(DST, b'\xee' * 8)
    assert m.call(GET_VALUE, TRIM_ID, DST) == 0 and m.read(DST, 8) == struct.pack('<B3sf', TRIM_TYPE, b'\xee' * 3, trim)


# USB In 3/4 Trim in the built firmware: the stock settings code and usb_monitor's handlers in unicorn

PCOUNT, PDESC, PGET, PMETA = 0x28df356c, 0x28df3574, 0x28df35fc, 0x28df35b8     # the app's parameters: count, record, value, meta
NOTIFY, ENGINE_CALL, SETTINGS_CTX = 0x28d96844, 0x28e02344, 0x28e007ec          # stubs: () -> 0; (0, 0 or 1) -> 0; () -> SCTX
TEXT, REAPPLY = pm.TEXT_FN, 0x28de9ec4      # (ID, &{type, value}, dst, n): a value's text; (): the boot's re-apply of the I/O settings
ENCODE_PAIR, DECODE = 0x28de9474, 0x28de99a4    # the Globals file's {ID: value} of a record, and its read of the file's keys
STREAM, WRITE, HEAP = 0x28f20000, 0x28f20100, 0x28f30000
_built = {}


class Built:
    """The built Entry 0 with HX_USB_MONITOR in unicorn: the stock settings code and usb_monitor's handlers run for real. The app's
    parameters are Entry 3's (usbInGain0_1 holds -12.5 dB); PARAM_SEND logs (handle, type, value) in sent, the change message
    (ID, type, value) in changes. The app's value of a parameter (PGET, which the I/O init copies into a record) is the last
    value sent on its handle, kept in last: whether the app on the unit keeps it so is not known, and this is the case where the
    init copies a code word into USB In 1/2 Trim."""

    def __init__(self, m4emu):
        if 'e0' not in _built:
            _built['e0'] = built_e0({'HX_USB_MONITOR': '1'}, MODS)
        e0 = _built['e0']
        segs = pa._parse_e0_segments(e0)
        _, poff, slen, va, _ = segs[6]
        self.m = m = m4emu.M4(e0[poff:poff + slen], va)
        for _, off, n, at, _ in segs[4:6]:
            m.load(at, e0[off:off + n])
        e3 = self.e3 = stock_entry(3)
        app = pa.parse_entry3_full(e3)['models'][0]
        assert app['name'] == 'HelixStomp_App'
        count, table = app['words'][7], app['words'][11]
        self.params = [e3[table + 32 * i:table + 32 * i + 32] for i in range(count)]
        self.sent, self.changes, self.last, self.got = [], [], {}, []
        for fn in (MUTEX_LOCK, MUTEX_UNLOCK):
            m.stub(fn)
        m.stub(MEMCPY, lambda m: m.write(m.reg('r0'), m.read(m.reg('r1'), m.reg('r2'))))
        m.stub(MEMSET, lambda m: m.write(m.reg('r0'), bytes([m.reg('r1') & 0xff]) * m.reg('r2')))
        m.stub(APP_INSTANCE, lambda m: m.reg('r0', INST))
        m.stub(PCOUNT, lambda m: m.reg('r0', count))
        m.stub(PDESC, self.desc)
        m.stub(PGET, self.get)
        m.stub(PMETA, self.meta)
        m.stub(PARAM_SEND, self.send)
        m.stub(CHANGE_MESSAGE, self.change)
        for fn in (NOTIFY, ENGINE_CALL):
            m.stub(fn, lambda m: m.reg('r0', 0))
        m.stub(SETTINGS_CTX, lambda m: m.reg('r0', SCTX))
        m.u32(SCTX + 0xc, PCTX - 4)

    def desc(self, m):                  # (ctx, instance, out, index): the app parameter's 32-byte record
        index = m.reg('r3')
        if index >= len(self.params):
            m.reg('r0', -3)
            return
        m.write(m.reg('r2'), self.params[index])
        m.reg('r0', 0)

    def get(self, m):                   # (ctx, instance, handle, out): the last value sent, else the default (usbInGain0_1: -12.5)
        handle = m.reg('r2')
        rec = next(p for p in self.params if struct.unpack_from('<I', p, 0x10)[0] == handle)
        kind, value = struct.unpack_from('<I', rec, 0xc)[0], rec[0x1c:0x20]
        if struct.unpack_from('<I', rec, 8)[0] == TRIM_NAME:
            value = struct.pack('<f', -12.5)
        value = self.last.get(handle, value)
        self.got.append((handle, kind, struct.unpack('<f', value)[0]))
        m.write(m.reg('r3'), struct.pack('<B3x', kind) + value)
        m.reg('r0', 0)

    def meta(self, m):                  # (ctx, record, key, out): 1 and {7, value} when the record's meta has the key as a string
        count, at = struct.unpack('<II', m.read(m.reg('r1'), 8))
        for k in range(count):
            key, kind, value = struct.unpack_from('<3I', self.e3, at + 12 * k)
            if key == m.reg('r2') and kind == 7:
                m.write(m.reg('r3'), struct.pack('<B3xI', 7, value))
                m.reg('r0', 1)
                return
        m.reg('r0', 0)

    def send(self, m):
        assert (m.reg('r0'), m.reg('r1')) == (PCTX, INST)
        kind, value = struct.unpack('<B3xf', m.read(m.reg('r3'), 8))
        self.sent.append((m.reg('r2'), kind, value))
        self.last[m.reg('r2')] = m.read(m.reg('r3') + 4, 4)
        m.reg('r0', 0)

    def change(self, m):
        self.changes.append((m.reg('r1'), *struct.unpack('<B3xf', m.read(m.reg('r2'), 8))))
        m.reg('r0', 0)

    def init(self):
        """The boot's: the store zeroed, then the I/O init (0x28e20368, chained)."""
        self.m.write(IO_STORE, b'\0' * IO_RECORD * (IO_LAST + 1 - IO_FIRST))
        return self.m.call(um.IO_INIT, SCTX)

    def record(self, pid):
        """(key, type, value, the 32 bytes of limits) of an I/O setting's record."""
        data = self.m.read(io_record(pid), IO_RECORD)
        return (*struct.unpack_from('<iB3xf', data), data[0xc:])

    def value(self, pid):
        return self.record(pid)[1:3]

    def put(self, pid, kind, value):
        self.m.write(io_record(pid) + 4, struct.pack('<B3xf', kind, value))

    def set(self, setter, pid, kind=None, value=None):
        """A stock setter (or the click's reset, without a value) on pid -> its r0."""
        self.m.write(OUT, struct.pack('<B3xf', kind or 0, value or 0.0))
        r0 = self.m.call(setter, SCTX, pid, 1) if setter == RESET else self.m.call(setter, SCTX, pid, OUT, 1)
        return r0 - (1 << 32) if r0 >> 31 else r0


@pytest.fixture
def b(m4emu):
    b = Built(m4emu)
    assert b.init() == 0
    return b


@pytest.mark.firmware
def test_built_init_gives_usb_3_4_trim_the_limits_of_usb_in_1_2_trim(b):
    """0x99's key (4209) finds usbInGain0_1, slot 56, whose record and value the init copies in; 0xa2 keeps the key -1 the stock
    gives it, takes those limits without the handle, and 0 dB."""
    key, kind, value, limits = b.record(TRIM_ID)
    assert (key, kind, value, struct.unpack_from('<I', limits, 0x10)[0]) == (TRIM_NAME, FLOAT, -12.5, T34_HANDLE)
    assert b.record(T34) == (-1, FLOAT, 0.0, limits[:0x10] + b'\0' * 4 + limits[0x14:])
    assert b.record(0xa3)[:3] == (-1, 0, 0.0) and not any(b.record(0xa3)[3]), 'the other keyless IDs stay stock'


@pytest.mark.firmware
def test_built_step_moves_usb_3_4_trim_as_usb_in_1_2_trim(m4emu):
    """The stock step (a knob's turn) gives 0xa2 the values it gives 0x99 for the same counts, and sends each to usbInGain0_1:
    0x99 as it is, 0xa2 as its word. From 0 dB one count is 0.0967 dB and each next 0.0667; it stops at 17.999996 and -60."""
    deltas = [1] * 20 + [-1] * 5 + [4, 40, 400, -2000, 3000, -1]
    walks = {}
    for pid in (TRIM_ID, T34):
        b = Built(m4emu)
        b.init()
        b.put(pid, FLOAT, 0.0)
        walks[pid] = []
        for d in deltas:
            b.sent.clear()
            b.m.call(STEP, pid, d, 1)
            walks[pid].append((b.value(pid)[1], list(b.sent)))
    values = [v for v, _ in walks[TRIM_ID]]
    assert [v for v, _ in walks[T34]] == values
    assert values[0] == pytest.approx(0.0967, abs=1e-4) and values[1] - values[0] == pytest.approx(0.0667, abs=1e-4)
    assert max(values) == f32(17.999996) and min(values) == -60.0 and values[-1] < values[-2]
    for (v, sent), (v34, sent34) in zip(walks[TRIM_ID], walks[T34]):
        assert sent == [(T34_HANDLE, FLOAT, v)] or sent == [] and v in (f32(17.999996), -60.0)
        assert sent34 == [(T34_HANDLE, FLOAT, word(v34))] if sent else sent34 == []


@pytest.mark.firmware
def test_built_value_text_and_label_are_usb_in_1_2_trim_s(b):
    for value, text in ((0.0, b'0.0dB'), (-6.0, b'-6.0dB'), (18.0, b'+18.0dB'), (f32(17.999996), b'+18.0dB'), (-60.0, b'-60.0dB'),
                        (-0.0667, b'-0.1dB')):
        for pid in (T34, TRIM_ID):
            b.m.write(OUT, struct.pack('<B3xf', FLOAT, value))
            b.m.write(DST, b'\0' * 0x20)
            assert b.m.call(TEXT, pid, OUT, DST, 0x14) == 0
            assert b.m.read(DST, 0x14).split(b'\0')[0] == text, (hex(pid), value)
    b.m.write(DST, b'\0' * 0x40)
    assert b.m.call(LABEL, T34, DST, 0x21) == 0 and b.m.read(DST, 0x21).split(b'\0')[0] == b'Trim\nUSB In 3/4'


@pytest.mark.firmware
@pytest.mark.parametrize('setter', [STEP_SET, SET], ids=('step', 'set'))
@pytest.mark.parametrize('value, db', [(-6.0, -6.0), (25.0, 18.0), (-61.0, -60.0), (NAN, 0.0)])
def test_built_setters_store_usb_3_4_trim_within_its_limits_and_send_its_word(b, setter, value, db):
    assert b.set(setter, T34, FLOAT, value) == 0
    assert b.value(T34) == (FLOAT, db)
    assert b.sent == [(T34_HANDLE, FLOAT, word(db))], 'to usbInGain0_1, where 0x99 goes'
    assert b.changes == [(T34, FLOAT, db)], 'the menu and HX Edit hear the value stored'


@pytest.mark.firmware
@pytest.mark.parametrize('setter', [STEP_SET, SET, RESET], ids=('step', 'set', 'reset'))
def test_built_setters_send_0_db_as_30000(b, setter):
    """The three sends usb_monitor owns (0x28e1f634 in the step's setter, 0x28e1fad8 in other code's, 0x28e1fe64 in the click's
    reset) at 0 dB: 30000.0, not nothing."""
    b.put(T34, FLOAT, -6.0)
    assert b.set(setter, T34, FLOAT, 0.0) == 0
    assert b.value(T34) == (FLOAT, 0.0) and b.sent == [(T34_HANDLE, FLOAT, 30000.0)]


@pytest.mark.firmware
def test_built_click_resets_usb_3_4_trim_to_0_db(b):
    b.put(T34, FLOAT, -6.0)
    assert b.set(RESET, T34) == 0
    assert b.value(T34) == (FLOAT, 0.0) and b.sent == [(T34_HANDLE, FLOAT, word(0.0))]


@pytest.mark.firmware
def test_built_setters_send_the_other_io_settings_as_stock(b):
    assert b.set(SET, TRIM_ID, FLOAT, -6.0) == 0 and b.set(SET, 0xa3, FLOAT, 30.0) == 0
    assert b.sent == [(T34_HANDLE, FLOAT, -6.0), (0, FLOAT, 30.0)], '0xa3 has no handle: the stock sends to 0'
    assert b.value(TRIM_ID) == (FLOAT, -6.0) and b.value(0xa3) == (FLOAT, 30.0)


@pytest.mark.firmware
def test_built_boot_reapply_turns_a_stock_nil_into_0_db(b):
    """A stock Globals file's 0xa2 is nil, read back as type 0: the boot's re-apply stores 0 dB and sends its word, after 0x99's."""
    b.put(T34, 0, 0.0)
    assert b.m.call(REAPPLY) == 0
    assert b.value(T34) == (FLOAT, 0.0)
    ours = [s for s in b.sent if s[0] == T34_HANDLE]
    assert ours == [(T34_HANDLE, FLOAT, -12.5), (T34_HANDLE, FLOAT, word(0.0))]


@pytest.mark.firmware
def test_built_global_settings_reset_puts_usb_3_4_trim_back_to_0_db(b):
    """The reset's call of the I/O reset (0x28e1fe98, which leaves 0xa2) goes through usb_monitor's chain, which then steps 0xa2
    to 0 dB through the stock step setter: stored, sent and told."""
    b.set(SET, TRIM_ID, FLOAT, -6.0)
    b.set(SET, T34, FLOAT, -20.0)
    b.sent.clear()
    b.changes.clear()
    stub = branch_target(um.IO_RESET_CALL, reader(_built['e0'])(um.IO_RESET_CALL, 4))
    assert b.m.call(stub, SCTX) == 0
    assert b.value(TRIM_ID) == (FLOAT, 0.0) and b.value(T34) == (FLOAT, 0.0)
    assert [s for s in b.sent if s[0] == T34_HANDLE] == [(T34_HANDLE, FLOAT, 0.0), (T34_HANDLE, FLOAT, word(0.0))]
    assert b.changes[-1] == (T34, FLOAT, 0.0)


GS_RESET = ((0x28dcf322, SETTINGS_CTX), (0x28dcf326, um.IO_INIT), (0x28dcf334, REAPPLY), (0x28dcf342, SETTINGS_CTX),
            (0x28dcf346, um.IO_RESET))      # the Global Settings reset's calls from the I/O init to the I/O reset, in order


@pytest.mark.firmware
@pytest.mark.parametrize('last', ['usb_3_4_trim', 'mode'])
def test_built_global_settings_reset_keeps_usb_in_1_2_trim_s_own_value(b, last):
    """The Global Settings reset runs the I/O init, the boot's re-apply and the I/O reset (through usb_monitor's chain). After a
    USB In 3/4 Trim send, or a mode word, the app's usbInGain0_1 is a code word, which the init copies into 0x99's record;
    usb_monitor gives 0x99 its value back, so the re-apply sends and stores 0x99's own value, the reset takes it to 0 dB, and no
    change message tells a code word for 0x99."""
    read, stock = reader(_built['e0']), reader(stock_e0())
    assert all(stock(at, 4) == pm.bl(at, fn) for at, fn in GS_RESET)
    assert branch_target(GS_RESET[1][0], read(GS_RESET[1][0], 4)) == um.IO_INIT, 'chained at its entry'
    reset = branch_target(um.IO_RESET_CALL, read(um.IO_RESET_CALL, 4))
    b.set(SET, TRIM_ID, FLOAT, -6.0)
    b.set(SET, T34, FLOAT, -20.0)
    code = word(-20.0)
    if last == 'mode':
        code = 1000.0 * (USB_ONLY + 1) - 6.0        # a mode word as the last value: USB Only, trim -6 dB
        b.last[T34_HANDLE] = struct.pack('<f', code)
    assert struct.unpack('<f', b.last[T34_HANDLE]) == (code,)
    b.sent.clear()
    b.changes.clear()
    assert b.m.call(um.IO_INIT, SCTX) == 0
    assert (T34_HANDLE, FLOAT, code) in b.got, 'the init read the code word'
    assert b.value(TRIM_ID) == (FLOAT, -6.0) and b.value(T34) == (FLOAT, -20.0)
    assert b.m.call(REAPPLY) == 0
    assert b.value(TRIM_ID) == (FLOAT, -6.0) and b.value(T34) == (FLOAT, -20.0)
    assert b.m.call(reset, SCTX) == 0
    assert b.value(TRIM_ID) == (FLOAT, 0.0) and b.value(T34) == (FLOAT, 0.0)
    assert [s for s in b.sent if s[0] == T34_HANDLE] == [(T34_HANDLE, FLOAT, -6.0), (T34_HANDLE, FLOAT, word(-20.0)),
                                                         (T34_HANDLE, FLOAT, 0.0), (T34_HANDLE, FLOAT, word(0.0))]
    assert [c for c in b.changes if c[0] == TRIM_ID] == [(TRIM_ID, FLOAT, -6.0), (TRIM_ID, FLOAT, 0.0)]
    assert [c for c in b.changes if c[0] == T34] == [(T34, FLOAT, -20.0), (T34, FLOAT, 0.0)]


@pytest.mark.firmware
def test_built_init_puts_0_db_over_a_code_word_usb_in_1_2_trim_held_before_it(b):
    """0x99's record holds a mode word before the init (as a Globals file may, saved while a build left one there), and the app's
    usbInGain0_1 a USB In 3/4 Trim word: after the init 0x99 is 0 dB, which the boot's re-apply sends, not either code word."""
    b.set(SET, T34, FLOAT, -20.0)
    b.put(TRIM_ID, FLOAT, 1000.0 * (USB_ONLY + 1) - 6.0)
    b.sent.clear()
    assert b.m.call(um.IO_INIT, SCTX) == 0
    assert (T34_HANDLE, FLOAT, word(-20.0)) in b.got, 'the init read the code word'
    assert b.value(TRIM_ID) == (FLOAT, 0.0) and b.value(T34) == (FLOAT, -20.0)
    assert b.m.call(REAPPLY) == 0
    assert [s for s in b.sent if s[0] == T34_HANDLE] == [(T34_HANDLE, FLOAT, 0.0), (T34_HANDLE, FLOAT, word(-20.0))]


def unpack(data, i=0):
    """(value, next offset) of the msgpack at data[i], for the kinds a Globals file's I/O key holds."""
    t = data[i]
    if t <= 0x7f:
        return t, i + 1
    if t & 0xf0 in (0x80, 0x90):
        out, i = [], i + 1
        for _ in range((t & 0xf) * (2 if t < 0x90 else 1)):
            v, i = unpack(data, i)
            out.append(v)
        return (dict(zip(out[::2], out[1::2])) if t < 0x90 else out), i
    fixed = {0xc0: (0, None), 0xc2: (0, False), 0xc3: (0, True), 0xcc: (1, '>B'), 0xcd: (2, '>H'), 0xce: (4, '>I'),
             0xca: (4, '>f'), 0xcb: (8, '>d'), 0xd0: (1, '>b'), 0xd1: (2, '>h'), 0xd2: (4, '>i')}
    n, fmt = fixed[t]
    return (struct.unpack_from(fmt, data, i + 1)[0] if isinstance(fmt, str) else fmt), i + 1 + n


def objects(m, value, at, heap):
    """value as msgpack-c objects (16 bytes: the type, then the union at +8) at at, their children from heap[0] on."""
    def alloc(n):
        heap[0] += n
        return heap[0] - n
    if isinstance(value, dict):
        kv = alloc(32 * len(value))
        for i, (k, v) in enumerate(value.items()):
            objects(m, k, kv + 32 * i, heap)
            objects(m, v, kv + 32 * i + 16, heap)
        m.write(at, struct.pack('<B7xII', 7, len(value), kv))
    elif isinstance(value, list):
        arr = alloc(16 * len(value))
        for i, v in enumerate(value):
            objects(m, v, arr + 16 * i, heap)
        m.write(at, struct.pack('<B7xII', 6, len(value), arr))
    elif value is None or isinstance(value, bool):
        m.write(at, struct.pack('<B7xQ', 0 if value is None else 1, int(bool(value))))
    elif isinstance(value, float):
        m.write(at, struct.pack('<B7xd', 4, value))     # msgpack-c reads a float32 as a double
    else:
        m.write(at, struct.pack('<B7xq' if value < 0 else '<B7xQ', 3 if value < 0 else 2, value))


@pytest.mark.firmware
def test_built_globals_keep_usb_3_4_trim(m4emu, b):
    """The Globals file's I/O key (0x28de9748's kind 2: key 0, an array of 15 {ID: value}, each from 0x28de9474) holds 0xa2's
    float as 0x99's; read back (0x28de99a4) into a store where it is 0 dB, then the boot's re-apply, it is -6 dB again."""
    read = reader(stock_e0())
    assert read(0x28de98ac, 2) == bytes.fromhex('9625') and read(0x28de98c2, 2) == bytes.fromhex('a52d'), 'IDs 0x96..0xa4'
    assert read(0x28de98b8, 4) == pm.bl(0x28de98b8, ENCODE_PAIR) and read(0x28de98c4, 4) == bytes.fromhex('06f12c06'), 'records'
    b.set(SET, T34, FLOAT, -6.0)
    written = []

    def write(m):
        written.append(m.read(m.reg('r1'), m.reg('r2')))
        m.reg('r0', 0)
    b.m.stub(WRITE, write)
    b.m.write(STREAM, struct.pack('<II', 0x1234, WRITE | 1))
    for pid in range(IO_FIRST, IO_LAST + 1):
        assert b.m.call(ENCODE_PAIR, STREAM, pid, io_record(pid) + 4) == 0
    data = b'\x81\x00\x9f' + b''.join(written)          # the file's map {0: [...]}, as the save writes its head
    assert b'\x81\xcc\xa2\xca' + struct.pack('>f', -6.0) in data
    globals_, end = unpack(data)
    assert end == len(data) and globals_[0][T34 - IO_FIRST] == {T34: -6.0}

    load = Built(m4emu)
    load.init()
    objects(load.m, globals_, HEAP, [HEAP + 16])
    assert load.value(T34) == (FLOAT, 0.0)
    assert load.m.call(DECODE, *struct.unpack('<4I', load.m.read(HEAP, 16))) == 0
    assert load.record(T34)[:3] == (-1, FLOAT, -6.0), 'by its place in the array'
    load.m.call(REAPPLY)
    assert (T34_HANDLE, FLOAT, word(-6.0)) in load.sent

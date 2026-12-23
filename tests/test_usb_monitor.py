"""tools/features/usb_monitor.py and src/m4/usb_monitor.s: the handlers in unicorn (path A's Main sent as Send while the setting says
Send/USB or USB Only, everything else untouched; the setting sent after path A's destination inside USB Input Trim; a turn
or a reset sending path A again only when the destination or the mode changes), the firmware it builds (its setting in
Ins/Outs, the virtual setting, the hooks), and the stock facts the trim rests on (USB In 1/2 Trim is I/O setting 0x99, read from
the I/O store as the stock setters send it). USB In 3/4 Trim (virtual setting 0xf6): its words before each mode word and again
after a turn, a click or a Global Settings reset, the HX Stomp's guard that keeps a code word out of USB In 1/2 Trim after the I/O
init, and the built firmware serving the setting and running the guard through the stock settings code."""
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
from test_hxtra import page_table
from test_virtual_settings import MEMCPY, MUTEX_LOCK, MUTEX_UNLOCK, stock_m4

MODS = features.load()
IDS = setting_ids.by_name()
ID = IDS['usb_monitor.path_a']
T34 = IDS['usb_monitor.usb34_trim']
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
T34_ZERO = um.T34_DB.index(0)               # USB In 3/4 Trim's value for 0 dB, its default
_code = {}


def io_record(pid):
    return IO_STORE + IO_RECORD * (pid - IO_FIRST)


class Monitor:
    """usb_monitor.s in tests/m4emu.py's M4: GET_VALUE answers self.value (None: unset) for the setting, self.t34 for USB In 3/4
    Trim (None: unset), and an I/O setting from its record in the I/O store, as the stock getter does; self.trim is USB In 1/2
    Trim's record (None: GET_VALUE fails); the stock send, ENGINE and SET_OUTPUT logged."""

    def __init__(self, m4emu, profile=um.STOMP, layout=pm.STOMP_MENU, phones=False):
        self.profile = profile
        key = (profile.send, phones)
        if key not in _code:
            inc = um.monitor_inc(profile) + ('.equ UM_PHONES, 1\n' if phones else '@ no Phones block\n')
            _code[key] = m4emu.assemble('src/m4/usb_monitor.s', MODS, IDS,
                                       inc={'usb_monitor.inc': inc}, layout=layout)
        code, self.sym = _code[key]
        self.m = m4emu.M4(code, MOD)
        self.value, self.trim, self.t34 = None, -12.5, None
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
        if pid == T34:
            if self.t34 is None:
                m.reg('r0', -1)
            else:
                m.write(out, struct.pack('<II', 2, self.t34))
                m.reg('r0', 0)
            return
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
    s = um.SETTINGS[0]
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


def test_xl_sends_usb34_trim_before_the_mode(m4emu):
    assert pm.feature_settings(um, pm.XL_MENU) == um.SETTINGS
    mon = Monitor(m4emu, um.XL, pm.XL_MENU)
    mon.value = SEND_USB
    mon.t34 = T34_ZERO - 12
    mon.send(CTX, APP, 0, MAIN)
    assert mon.words == [(3, 29994.0), (TRIM_TYPE, 2000.0 - 12.5)]
    mon.t34 = T34_ZERO
    mon.apply('um_changed', 0x3333, T34)
    assert mon.words[-2:] == [(3, 30000.0), (TRIM_TYPE, 2000.0 - 12.5)]
    mon.t34 = T34_ZERO - 12
    mon.apply('um_page', 0x3333)
    assert mon.words[-2:] == [(3, 29994.0), (TRIM_TYPE, 2000.0 - 12.5)]
    mon.t34 = T34_ZERO
    mon.apply('um_io_reset', 0x3333)
    assert mon.words[-2:] == [(3, 30000.0), (TRIM_TYPE, 2000.0 - 12.5)]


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
    assert stock(profile.io_init, 4) == um.IO_INIT_STOCK
    assert branch_target(profile.io_reset_call, stock(profile.io_reset_call, 4)) == profile.io_reset
    entries, on = pm.menu_entries(load, [splash, um], {'HX_USB_MONITOR': '1'}, IDS, layout=pm.XL_MENU)
    assert um in on
    read = reader(entries[0])
    for fn in (profile.send, profile.changed, profile.page, profile.io_init, profile.io_reset_call):
        assert branch_target(fn, read(fn, 4)) >= pm.XL_MENU.base
    stock_ids = (0x1f, 0x5e, 2, 3, 0x9a, 0x99, 0x9e, 0x9c)
    for site in pm.XL_MENU.sites:
        table = page_table(read, 0, site, pm.XL_MENU)
        assert struct.unpack('<10H', read(table, 20)) == (*stock_ids, ID, T34)


@pytest.mark.firmware
@pytest.mark.parametrize('before, copied, expected', [(-6.0, 29980.0, -6.0), (2000.0, 29980.0, 0.0), (-6.0, -12.5, -12.5)])
def test_xl_built_init_restores_usb12_trim(m4emu, before, copied, expected):
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    load = lambda n: pa.get_entry_swapped(archive, n)
    original = reader(load(0))
    stock = reader(stock_e0())
    calls = ((0x0e, 0x28e24c00, 0x28e2ae80), (0x48, 0x28df3550, 0x28df9674),
             (0x58, 0x28df356c, 0x28df9690), (0x7e, 0x28df3574, 0x28df9698),
             (0xa2, 0x28e24c78, 0x28e2af78), (0xb0, 0x28df35fc, 0x28df9720),
             (0xc4, 0x28e24bb0, 0x28e2aef8))
    left, right = bytearray(stock(um.IO_INIT, 0xe0)), bytearray(original(um.XL.io_init, 0xe0))
    for offset, old_target, xl_target in calls:
        assert branch_target(um.IO_INIT + offset, left[offset:offset + 4]) == old_target
        assert branch_target(um.XL.io_init + offset, right[offset:offset + 4]) == xl_target
        left[offset:offset + 4] = right[offset:offset + 4] = bytes(4)
    assert left == right
    assert struct.unpack('<2I', original(um.XL.io_init + 0xe0, 8)) == (um.XL.store_lock, um.XL.io_store)

    entries, _ = pm.menu_entries(load, [splash, um], {'HX_USB_MONITOR': '1'}, IDS, layout=pm.XL_MENU)
    e0 = entries[0]
    segs = pa._parse_e0_segments(e0)
    _, off, size, va, _ = segs[6]
    b = Built.__new__(Built)
    b.m = m = m4emu.M4(e0[off:off + size], va)
    for _, off, size, va, _ in segs[4:6]:
        m.load(va, e0[off:off + size])
    b.e3 = load(3)
    app = pa.parse_entry3_full(b.e3)['models'][0]
    count, table = app['words'][7], app['words'][11]
    b.params = [b.e3[table + 32 * i:table + 32 * i + 32] for i in range(count)]
    b.last, b.got = {T34_HANDLE: struct.pack('<f', copied)}, []
    for fn in (um.XL.mutex_lock, um.XL.mutex_unlock):
        m.stub(fn)
    m.stub(0x28e2af78, lambda m: m.write(m.reg('r0'), m.read(m.reg('r1'), m.reg('r2'))))
    m.stub(0x28df9674, lambda m: m.reg('r0', INST))
    m.stub(0x28df9690, lambda m: m.reg('r0', count))
    m.stub(0x28df9698, b.desc)
    m.stub(0x28df9720, b.get)
    m.u32(SCTX + 0xc, PCTX - 4)
    record = um.XL.io_store + IO_RECORD * (TRIM_ID - IO_FIRST)
    m.write(record + 4, struct.pack('<B3xf', FLOAT, before))
    assert m.call(um.XL.io_init, SCTX) == 0
    assert (T34_HANDLE, FLOAT, copied) in b.got
    assert struct.unpack('<B3xf', m.read(record + 4, 8)) == (FLOAT, expected)
    assert m.call(pm.XL_MENU.get, TRIM_ID, OUT) == 0
    assert struct.unpack('<B3xf', m.read(OUT, 8)) == (FLOAT, expected)
    container = pm.XL_MENU.virtual_addresses['RECORDS'] + 40 * 112 + 8
    m.write(container, struct.pack('<BxxxI', 2, 1))
    assert m.call(pm.XL_MENU.get, T34, OUT) == 0
    assert struct.unpack('<BxxxI', m.read(OUT, 8)) == (2, T34_ZERO)
    m.stub(um.XL.io_reset, lambda m: m.reg('r0', 0))
    reset = branch_target(um.XL.io_reset_call, reader(e0)(um.XL.io_reset_call, 4))
    assert m.call(reset, SCTX) == 0
    assert m.calls(um.XL.io_reset)[-1][0] == SCTX


@pytest.mark.firmware
@pytest.mark.parametrize('field', ['mutex_lock', 'mutex_unlock', 'store_lock', 'io_store'])
def test_xl_build_stops_on_a_wrong_io_store_address(monkeypatch, field):
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    monkeypatch.setattr(um.XL, field, getattr(um.XL, field) + 4)
    with pytest.raises(SystemExit, match='is not at its stock address'):
        pm.menu_entries(lambda n: pa.get_entry_swapped(archive, n), [splash, um], {'HX_USB_MONITOR': '1'}, IDS,
                        layout=pm.XL_MENU)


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
    mon.t34 = um.T34_DB.index(-6.0)
    mon.words.clear()
    assert mon.apply('um_resend') == []
    assert mon.modes == [(TRIM_TYPE, value, 1, -12.5)]
    assert mon.words == [(3, 29994.0), (TRIM_TYPE, 1000.0 * (value + 1 + 10) - 12.5)], 'USB In 3/4 Trim\'s word again, first'


def test_um_resend_sends_nothing_before_a_send(m4emu):
    mon = WithPhones(m4emu)
    assert mon.apply('um_resend') == [] and mon.modes == [] and mon.words == []


def test_without_the_phones_block_the_trim_keeps_the_resend(mon, m4emu):
    assert 'um_resend' in mon.sym and 'um_ctx' in mon.sym
    xl = Monitor(m4emu, um.XL, pm.XL_MENU)
    assert 'um_resend' in xl.sym and 'um_ctx' in xl.sym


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


# USB In 3/4 Trim: virtual setting 0xf6, its value sent inside USB Input Trim as the trim in dB + 1000 * 30

T34_HANDLE = 56                             # usbInGain0_1's slot in the app, which the init copies into 0x99's record
FLOAT, NAN, INF = 3, float('nan'), float('inf')
STORE_LOCK = 0x2845ee88
LIMITS = bytes(range(0x40, 0x50)) + struct.pack('<I', HANDLE) + bytes(range(0x54, 0x60))   # a record's +0xc..+0x2b: a stand-in


def f32(x):
    return struct.unpack('<f', struct.pack('<f', x))[0]


def word(db):
    """The USB In 3/4 Trim word the DSP gets for a trim, as the M4 works it out in float32."""
    return f32(f32(db) + 1000.0 * T34_CODE)


def test_usb_3_4_trim_setting():
    """-60..+18 dB in 0.5 dB steps, shown as USB In 1/2 Trim shows its value, 0 dB the default and kept as 0 (from_default), on
    virtual ID 0xf6 in Path A Out's container 112; the label's top line, USBIn 3/4, within the 9 characters a virtual label has."""
    s = um.SETTINGS[1]
    assert s.key == 'usb34_trim' and s.label == b'Trim\nUSBIn 3/4' and s.from_default
    assert len(s.values) == 157 and s.values[0] == b'-60.0dB' and s.values[-1] == b'+18.0dB'
    assert s.default == T34_ZERO == 120 and s.values[s.default] == b'0.0dB'
    assert (s.values[T34_ZERO - 1], s.values[T34_ZERO + 1], s.values[108]) == (b'-0.5dB', b'+0.5dB', b'-6.0dB')
    assert all(len(v) < pm.VALUE_LEN for v in s.values)
    assert [(v, c, b, n) for v, c, b, n, who, _ in setting_ids.VIRTUAL if who == 'usb_monitor.usb34_trim'] == [(0xf6, 112, 7, 8)]
    assert T34 == 0xf6


def test_usb_3_4_trim_s_words_are_code_30():
    """29940..30018 for -60..+18 dB, 0 dB 30000.0 exactly, and each 0.5 dB step exact in float32 there: above 500, where
    usb_monitor.asm's CTRL_80 reads a code, code 30."""
    assert (word(-60.0), word(0.0), word(18.0)) == (29940.0, 30000.0, 30018.0)
    assert struct.pack('<f', word(0.0)) == struct.pack('<I', 0x46ea6000)
    for db in um.T34_DB:
        assert round(word(db) / 1000) == T34_CODE and word(db) - 1000 * T34_CODE == db


@pytest.mark.parametrize('t34, db', [(None, 0.0), (0, -60.0), (1, -59.5), (108, -6.0), (T34_ZERO, 0.0), (T34_ZERO + 1, 0.5),
                                     (156, 18.0), (157, 0.0), (255, 0.0)])
@pytest.mark.parametrize('mode', [0, SEND_USB, USB_ONLY, MAIN_SEND])
def test_the_mode_brings_usb_3_4_trim_along_even_at_0_db(mon, mode, t34, db):
    """USB In 3/4 Trim's word goes first and the mode word last, so the last value usbInGain0_1 gets from a preset's load is the
    mode word; an unset trim, or one above its max (a value another build stored), is 0 dB."""
    mon.value, mon.t34 = mode, t34
    mon.send(CTX, APP, 0, MAIN)
    assert mon.modes == [(TRIM_TYPE, mode, -12.5)]
    assert mon.words == [(FLOAT, word(db)), (TRIM_TYPE, 1000.0 * (mode + 1) - 12.5)], 'before the mode word, under its handle'


def test_a_turn_of_usb_3_4_trim_sends_its_word_and_the_mode_word_again(mon):
    mon.value, mon.t34 = USB_ONLY, T34_ZERO
    mon.send(CTX, APP, 0, MAIN)
    mon.words.clear()
    mon.t34 = 80                                    # -20 dB
    assert mon.apply('um_changed', 0x3333, T34) == [], 'path A is not sent again'
    assert mon.words == [(FLOAT, word(-20.0)), (TRIM_TYPE, 1000.0 * (USB_ONLY + 1) - 12.5)]
    mon.words.clear()
    assert mon.apply('um_changed', 0x3333, T34) == [] and mon.words == [], 'nothing when it is what was sent'


@pytest.mark.parametrize('sym, args', [('um_page', (0x3333,)), ('um_io_reset', (0x3333, 0x4444, 0x5555, 0x6666))])
def test_a_click_or_a_global_settings_reset_of_usb_3_4_trim_sends_it_again(mon, sym, args):
    """A click's reset to the default comes through the page repaint; the Global Settings reset's I/O step comes after its reset
    of the main store, which holds the trim's container."""
    mon.value, mon.t34 = SEND_USB, 80
    mon.send(CTX, APP, 0, MAIN)
    mon.words.clear()
    mon.t34 = None                                  # back to the default, as a reset leaves the container
    assert mon.apply(sym, *args) == []
    assert mon.words == [(FLOAT, 30000.0), (TRIM_TYPE, 1000.0 * (SEND_USB + 1) - 12.5)]
    mon.words.clear()
    assert mon.apply(sym, *args) == [] and mon.words == []


def test_usb_3_4_trim_waits_for_the_first_send_of_path_a(mon):
    """Before the boot's first send of path A there is no context to send with: a turn or a reset sends nothing, and that first
    send carries the trim."""
    mon.t34 = 80
    assert mon.apply('um_changed', 0x3333, T34) == [] and mon.words == []
    assert mon.apply('um_io_reset', 0x3333) == [] and mon.words == []
    mon.value = 0
    mon.send(CTX, APP, 0, MAIN)
    assert mon.words[0] == (FLOAT, word(-20.0))


@pytest.fixture
def io(mon):
    """The Monitor with the store's mutex as stubs and USB In 1/2 Trim's record as the init leaves it."""
    for fn in (MUTEX_LOCK, MUTEX_UNLOCK):
        mon.m.stub(fn)
    mon.m.write(io_record(TRIM_ID), struct.pack('<iB3xf', TRIM_NAME, TRIM_TYPE, -12.5) + LIMITS)
    return mon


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


def test_init_leaves_the_other_io_records_alone(io):
    """0xa2 is no row: the guard writes USB In 1/2 Trim's record alone."""
    io.m.write(io_record(0xa2), bytes(range(IO_RECORD)))
    io.m.write(io_record(TRIM_ID) + 4, struct.pack('<B3xf', FLOAT, -6.0))
    before = io.m.read(IO_STORE, IO_RECORD * (IO_LAST + 1 - IO_FIRST))
    init_over(io, struct.pack('<B3xf', FLOAT, -6.0), struct.pack('<B3xf', FLOAT, -6.0))
    assert io.m.read(IO_STORE, IO_RECORD * (IO_LAST + 1 - IO_FIRST)) == before


@pytest.mark.firmware
def test_firmware():
    read, on = built({'HX_USB_MONITOR': '1'}, MODS)
    assert 'usb_monitor' in on
    assert read(um.SEND_FN, 4) != um.SEND_FN_STOCK, 'the send goes to the handler'
    for fn, stock in ((um.CHANGED, um.CHANGED_STOCK), (um.PAGE, um.PAGE_STOCK)):
        assert read(fn, 4) != stock, f'{fn:#x} is chained'
        assert branch_target(fn, read(fn, 4)) > fn, f'{fn:#x} branches to its chain'
    e0 = built_e0({'HX_USB_MONITOR': '1'}, MODS)
    for setting in um.SETTINGS:
        assert_virtual(e0, um, setting)
    assert read(um.IO_INIT, 4) != um.IO_INIT_STOCK and branch_target(um.IO_INIT, read(um.IO_INIT, 4)) > um.IO_INIT
    assert branch_target(um.IO_RESET_CALL, read(um.IO_RESET_CALL, 4)) > um.IO_RESET_CALL
    stock = reader(stock_e0())
    assert read(IO_LABELS, pm.NAME_LEN * (IO_LAST + 1 - IO_FIRST)) == stock(IO_LABELS, pm.NAME_LEN * (IO_LAST + 1 - IO_FIRST)), \
        'the I/O settings keep their labels: 0xa2 is no row'


@pytest.mark.firmware
def test_ins_outs_last_empty_slot_holds_path_a_out_and_page_4_usb_3_4_trim():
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
    for at, n in ((um.IO_INIT, 4), (um.IO_RESET_CALL, 4), (IO_LABELS, pm.NAME_LEN * (IO_LAST + 1 - IO_FIRST))):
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
    code = word(-20.0) if last == 'usb_3_4_trim' else 1000.0 * (USB_ONLY + 1) - 6.0     # a mode word: USB Only, trim -6 dB
    b.last[T34_HANDLE] = struct.pack('<f', code)        # the last word um_mode sent
    b.sent.clear()
    b.changes.clear()
    assert b.m.call(um.IO_INIT, SCTX) == 0
    assert (T34_HANDLE, FLOAT, code) in b.got, 'the init read the code word'
    assert b.value(TRIM_ID) == (FLOAT, -6.0)
    assert b.m.call(REAPPLY) == 0
    assert b.value(TRIM_ID) == (FLOAT, -6.0)
    assert b.m.call(reset, SCTX) == 0
    assert b.value(TRIM_ID) == (FLOAT, 0.0)
    assert [s for s in b.sent if s[0] == T34_HANDLE] == [(T34_HANDLE, FLOAT, -6.0), (T34_HANDLE, FLOAT, 0.0)], \
        'no USB In 3/4 Trim word: no path A send yet gave usb_monitor a context to send it with'
    assert [c for c in b.changes if c[0] == TRIM_ID] == [(TRIM_ID, FLOAT, -6.0), (TRIM_ID, FLOAT, 0.0)]


@pytest.mark.firmware
def test_built_init_puts_0_db_over_a_code_word_usb_in_1_2_trim_held_before_it(b):
    """0x99's record holds a mode word before the init (as a Globals file may, saved while a build left one there), and the app's
    usbInGain0_1 a USB In 3/4 Trim word: after the init 0x99 is 0 dB, which the boot's re-apply sends, not either code word."""
    b.last[T34_HANDLE] = struct.pack('<f', word(-20.0))
    b.put(TRIM_ID, FLOAT, 1000.0 * (USB_ONLY + 1) - 6.0)
    b.sent.clear()
    assert b.m.call(um.IO_INIT, SCTX) == 0
    assert (T34_HANDLE, FLOAT, word(-20.0)) in b.got, 'the init read the code word'
    assert b.value(TRIM_ID) == (FLOAT, 0.0)
    assert b.m.call(REAPPLY) == 0
    assert [s for s in b.sent if s[0] == T34_HANDLE] == [(T34_HANDLE, FLOAT, 0.0)]


@pytest.mark.firmware
def test_built_engine_serves_usb_3_4_trim_from_container_112(b):
    """GET_VALUE, the value text and the label of 0xf6 come from the virtual settings engine: a container 112 that another build
    wrote (Path A Out's Send/USB in bits 0..1, nothing in bits 7..14) reads 0 dB, and the field holds the value less 120."""
    rec = pm.VIRTUAL_ADDRESSES['RECORDS'] + 40 * 112 + 8

    def get():
        b.m.write(OUT, b'\xee' * 8)
        assert b.m.call(GET_VALUE, T34, OUT) == 0
        return struct.unpack('<BxxxI', b.m.read(OUT, 8))

    def text(v):
        b.m.write(OUT, struct.pack('<BxxxI', 2, v))
        b.m.write(DST, b'\0' * 0x20)
        assert b.m.call(TEXT, T34, OUT, DST, 0x14) == 0
        return b.m.read(DST, 0x14).split(b'\0')[0]
    b.m.write(rec, struct.pack('<BxxxI', 2, SEND_USB))
    assert get() == (2, T34_ZERO) and text(T34_ZERO) == b'0.0dB'
    b.m.write(rec, struct.pack('<BxxxI', 2, SEND_USB | (108 - T34_ZERO) % 157 << 7))
    assert get() == (2, 108) and text(108) == b'-6.0dB'
    assert (text(0), text(156)) == (b'-60.0dB', b'+18.0dB')
    b.m.write(DST, b'\0' * 0x40)
    assert b.m.call(LABEL, T34, DST, 0x21) == 0 and b.m.read(DST, 0x21).split(b'\0')[0] == b'Trim\nUSBIn 3/4'



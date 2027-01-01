"""src/m4/editor_extras.s in unicorn. Alone, against stubs: set Global Setting's second handler stores a virtual ID through the
engine's store after a knob turn's checks and answers as the stock handler does, and hands every other ID to the stock handler;
its command's reply says so. Then in a build with every feature that has a setting: a write of a virtual ID changes its
container's field and the get editor command 0x18 calls reads it back, a removed choice and a value out of range are refused,
and the features that act on a change do so on a write as on a knob turn."""
import struct

import msgpack
import pytest

import features
import patch_amp as pa
import patch_menu as pm
import setting_ids
import usb_commands
from features import editor_extras as ee
from features import dist_xover, gr, long_press, phones_block, tap_color, usb_monitor, volume_off
from features import usb_input as ui
from firmware import branch_target, menu_entry0, reader, stock_e0

MODS = features.load()
IDS = setting_ids.by_name()
CODE, STREAM, REQUEST = 0x28e60000, 0x28f80000, 0x28f81000
VIRT_SET, LIMITS, HOOK = 0x28f30000, 0x28f30100, 0x28f30200     # stand-ins for the engine's store and limits, a feature's hook
REGISTER, NO_PARAMS, SEND = ui.STOMP.called[:3]
ERROR_REPLY, REDRAW = ee.CALLED[1][0], gr.STOMP.redraw & ~1
INT, FLOAT, BOOL, NIL = 2, 3, 1, 0
HOOKED, HOOKED_STOCK, PLAIN = 0xf4, 0x9c, 0xd2      # a virtual ID with a hook, a stock ID with one, a virtual ID without
RECORDS = pm.VIRTUAL_ADDRESSES['RECORDS']
FLOAT_ONE = 0x3f800000


def signed(r):
    return r - (1 << 32) if r >> 31 else r


def f2u(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


def request(m, pid, kind, value, seq=0x1234):
    """A request as set Global Setting's first handler 0x28e17c98 leaves it: seq at +0xc, the ID at +0x10 (0x28e17d74), the
    value's {type, value} at +0x14 (its call of 0x28de8ff4 at 0x28e17d5e)."""
    m.write(REQUEST, struct.pack('<IIIHxxIBxxxI', 0, 0, 0, seq, pid, kind, value & 0xffffffff))


class Senders:
    """The editor's two replies as stubs: sent = (stream, seq, status, the result's bytes), errors = (stream, seq, error)."""

    def __init__(self, m):
        self.m, self.sent, self.errors = m, [], []
        m.stub(SEND, self.send)
        m.stub(ERROR_REPLY, self.error)

    def send(self, m):
        n, = m.stack_args(1)
        self.sent.append((m.reg('r0'), m.reg('r1'), m.reg('r2'), m.read(m.reg('r3'), n)))
        m.reg('r0', 0)

    def error(self, m):
        self.errors.append((m.reg('r0'), m.reg('r1'), signed(m.reg('r2'))))
        m.reg('r0', 0)

    def status(self, sym, seq=9):
        """The command's reply, unpacked by key name."""
        self.m.u32(REQUEST + 0xc, seq)
        assert self.m.call(sym, STREAM, REQUEST) == 0
        stream, got_seq, status, raw = self.sent.pop()
        assert (stream, got_seq, status) == (STREAM, seq, 0)
        reply = msgpack.unpackb(raw, strict_map_key=False)
        assert list(reply) == list(range(len(ee.KEYS)))
        return dict(zip(ee.KEYS, reply.values()))


class Extras(Senders):
    """The module alone: the engine, the stock handler, the repaint request and a feature's hook as stubs."""

    def __init__(self, m4emu, virt=True):
        inc = ee.extras_inc(VIRT_SET if virt else None, LIMITS, ((HOOKED, HOOK), (HOOKED_STOCK, HOOK)) if virt else ())
        code, self.sym = m4emu.assemble(ee.MODULE, MODS, IDS, inc=inc)
        super().__init__(m4emu.M4(code, CODE))
        self.registered, self.max, self.limits, self.stored, self.stock = [], 6, 0, 0, 0
        self.m.stub(REGISTER, lambda m: self.registered.append((m.reg('r0'), m.u32(m.reg('r1')), m.u32(m.reg('r1') + 4),
                                                                m.u32(m.reg('r1') + 8))))
        self.m.stub(LIMITS, self.give_limits)
        self.m.stub(VIRT_SET, lambda m: m.reg('r0', self.stored))
        self.m.stub(ee.SET_THEN, lambda m: m.reg('r0', self.stock))
        self.m.stub(HOOK, lambda m: [m.reg(r, 0xdead) for r in ('r0', 'r1', 'r2', 'r3', 'r12')])
        self.m.stub(REDRAW)

    def va(self, sym):
        return CODE + self.sym[sym]

    def give_limits(self, m):
        m.write(m.reg('r1'), struct.pack('<IIBxxxIBxxxIBxxxIBxxxI', 0, m.reg('r0'), INT, 1, INT, 0, INT, self.max, INT, 0))
        m.reg('r0', self.limits)

    def set(self, pid, value, kind=INT):
        """What the handler called, in order, as names; its r0."""
        request(self.m, pid, kind, value)
        self.m.log.clear()
        r0 = self.m.call(self.va('ee_set'), STREAM, REQUEST)
        names = {LIMITS: 'limits', VIRT_SET: 'store', ee.SET_THEN: 'stock', HOOK: 'hook', REDRAW: 'redraw', SEND: 'send',
                 ERROR_REPLY: 'error'}
        return [names[at] for at, _ in self.m.log], signed(r0)


@pytest.fixture
def x(m4emu):
    return Extras(m4emu)


# the ledger and the sources it names

def test_its_command_is_one_stock_leaves_free():
    assert ee.CMD in usb_commands.FREE and ee.CMD == usb_commands.by_feature()['editor_extras']


# the command

def test_it_registers_its_command(x):
    x.m.call(x.va('ee_register'))
    assert x.registered == [(ee.CMD, x.va('ee_status') | 1, NO_PARAMS | 1, 0)]


def test_the_reply_is_the_version_and_the_flags(x):
    x.m.u32(REQUEST + 0xc, 3)
    x.m.call(x.va('ee_status'), STREAM, REQUEST)
    assert x.sent.pop() == (STREAM, 3, 0, bytes([0x82, 0, ee.VERSION, 1, ee.F_SET]))
    assert x.status(x.va('ee_status')) == {'version': ee.VERSION, 'flags': ee.F_SET}


def test_a_build_without_the_engine_answers_with_no_flags(m4emu):
    x = Extras(m4emu, virt=False)
    assert 'ee_set' not in x.sym
    assert x.status(x.va('ee_status')) == {'version': ee.VERSION, 'flags': 0}


# set Global Setting

@pytest.mark.parametrize('pid', [0, 0x16, 0x9d, 0xcb, 0x100, 0x17d])
def test_a_stock_id_is_the_stock_handlers(x, pid):
    x.stock = 0x55
    assert x.set(pid, 1) == (['stock'], 0x55)
    assert [regs[:2] for regs in x.m.calls(ee.SET_THEN)] == [(STREAM, REQUEST)]
    assert not x.sent and not x.errors


def test_a_stock_id_with_a_hook_runs_it_after_the_stock_handler(x):
    x.stock = 0x55
    assert x.set(HOOKED_STOCK, 2) == (['stock', 'hook'], 0x55)


@pytest.mark.parametrize('pid', [setting_ids.VIRTUAL_IDS.start, PLAIN, setting_ids.VIRTUAL_IDS.stop - 1])
@pytest.mark.parametrize('value', [0, 3, 6])
def test_a_virtual_id_is_stored_by_the_engine_and_answered_as_a_stock_write(x, pid, value):
    assert x.set(pid, value) == (['limits', 'store', 'redraw', 'send'], 0)
    assert [regs[:2] for regs in x.m.calls(VIRT_SET)] == [(pid, value)]
    assert [regs[:2] for regs in x.m.calls(LIMITS)][0][0] == pid
    assert [regs[:2] for regs in x.m.calls(REDRAW)] == [(1, 1)]
    assert x.sent == [(STREAM, 0x1234, 0, b'\xc0')] and not x.errors


def test_a_virtual_id_with_a_hook_runs_it_before_and_after_the_store(x):
    assert x.set(HOOKED, 2) == (['limits', 'hook', 'store', 'hook', 'redraw', 'send'], 0)
    assert [regs[:2] for regs in x.m.calls(VIRT_SET)] == [(HOOKED, 2)]


@pytest.mark.parametrize('pid', [PLAIN, HOOKED])
def test_the_value_a_setting_already_has_is_answered_and_nothing_else(x, pid):
    """give_limits says every setting holds 1: no hook, no store (the Globals file stays saved), no repaint request."""
    assert x.set(pid, 1) == (['limits', 'send'], 0)
    assert x.sent == [(STREAM, 0x1234, 0, b'\xc0')] and not x.errors


@pytest.mark.parametrize('value', [7, 0x80, 0x7fffffff, -1, -0x80000000])
def test_a_value_out_of_range_is_refused(x, value):
    assert x.set(PLAIN, value) == (['limits', 'error'], 0)
    assert x.errors == [(STREAM, 0x1234, -22)] and not x.sent


@pytest.mark.parametrize('kind, value', [(FLOAT, FLOAT_ONE), (BOOL, 1), (NIL, 0)])
def test_a_value_that_is_no_int_is_refused(x, kind, value):
    assert x.set(HOOKED, value, kind) == (['error'], 0)
    assert x.errors == [(STREAM, 0x1234, -22)]


def test_an_id_no_setting_has_gets_the_engines_error(x):
    x.limits = -3
    assert x.set(0xfe, 0) == (['limits', 'error'], 0)
    assert x.errors == [(STREAM, 0x1234, -3)]


def test_a_removed_choice_gets_the_stores_error_and_no_repaint(x):
    x.stored = -22
    assert x.set(HOOKED, 2) == (['limits', 'hook', 'store', 'error'], 0)
    assert x.errors == [(STREAM, 0x1234, -22)] and not x.sent


# in a build

WITH_SETTINGS = [mod for mod in MODS if getattr(mod, 'SETTINGS', ())]
USER = tuple(mod.FLAG for mod in WITH_SETTINGS) + (ee.FLAG,)
MUTEX_LOCK, MUTEX_UNLOCK, MEMCPY = 0x28e24c00, 0x28e24bb0, 0x28e24c78
SETTER, SETTER_CONTEXT = pm.STOMP_MENU.setter, pm.STOMP_MENU.context
IO_STORE = 0x2845e98c               # the I/O store's 0x2c-byte records from ID 0x96: type at +4, value at +8
OUT, FRAME, LINK = 0x28f83000, 0x28b00000, 0x281e1030
GET_CALL = 0x28e1c938               # in get Global Setting's second handler 0x28e1c92c: its read of the value


class Built(Senders):
    """The built Entry 0's code segment: the module, the engine, the features and the stock code they call run for real;
    the replies, the locks, the repaint request, the stock setter and the stock second handler are stubs."""

    def __init__(self, m4emu, e0, modules, chains):
        hdr, poff, slen, va, _ = pa._parse_e0_segments(e0)[6]
        super().__init__(m4emu.M4(e0[poff:poff + slen], va))
        self.read, self.modules, self.chains, self.setter = reader(e0), modules, chains, []
        m = self.m
        for fn in (MUTEX_LOCK, MUTEX_UNLOCK, REDRAW, SETTER_CONTEXT):
            m.stub(fn)
        m.stub(MEMCPY, lambda m: m.write(m.reg('r0'), m.read(m.reg('r1'), m.reg('r2'))))
        m.stub(SETTER, self.stock_set)
        m.stub(ee.SET_THEN, lambda m: m.reg('r0', 0x77))
        for cid in setting_ids.CONTAINERS:
            m.write(RECORDS + 40 * cid + 8, struct.pack('<BxxxI', FLOAT, FLOAT_ONE))    # as a unit no build wrote yet
        self.io(volume_off.REPLACES, INT, 2)                                             # the stock Volume Controls: Main+HP

    def stock_set(self, m):
        """The stock setter (context, ID, &{type, value}, source): noted, and an I/O setting stored as it stores one."""
        pid, kind, value = m.reg('r1'), m.read(m.reg('r2'), 1)[0], m.u32(m.reg('r2') + 4)
        self.setter.append((pid, kind, value, m.reg('r3')))
        self.io(pid, kind, value)
        m.reg('r0', 0)

    def io(self, pid, kind, value):
        self.m.write(IO_STORE + 0x2c * (pid - 0x96) + 4, struct.pack('<BxxxI', kind, value))

    def sym(self, path, name):
        return self.modules[path][name]

    def set(self, pid, value, kind=INT):
        request(self.m, pid, kind, value)
        self.sent.clear(), self.errors.clear(), self.setter.clear(), self.m.log.clear()
        self.m.call(self.sym(ee.MODULE, 'ee_set'), STREAM, REQUEST)
        assert len(self.sent) + len(self.errors) + len(self.m.calls(ee.SET_THEN)) == 1, 'one answer'
        return 0 if self.sent else self.errors[0][2] if self.errors else 'stock'

    def get(self, pid):
        """GET_VALUE, which editor command 0x18 answers with."""
        self.m.write(OUT, b'\xee' * 8)
        r0 = self.m.call(pm.GET_VALUE, pid, OUT)
        return signed(r0), struct.unpack('<BxxxI', self.m.read(OUT, 8))

    def field(self, pid):
        cid, bit, bits = setting_ids.packing()[pid]
        kind, word = struct.unpack('<BxxxI', self.m.read(RECORDS + 40 * cid + 8, 8))
        return kind, (word >> bit) & ((1 << bits) - 1)


@pytest.fixture(scope='module')
def user_build():
    """(Entry 0, its modules by path, its chains by site) of the build with USER's switches."""
    stock = stock_e0()
    mp = pytest.MonkeyPatch()
    seen, modules = {}, {}
    real_finish, real_module = pm.Patch.finish_chains, pm.Patch.module

    def finish(self):
        seen.update({site: (c[0], c[1], list(c[2]), list(c[3])) for site, c in self.chains.items()})
        return real_finish(self)

    def module(self, path, inc=None):
        modules[path] = real_module(self, path, inc)
        return modules[path]
    mp.setattr(pm.Patch, 'finish_chains', finish)
    mp.setattr(pm.Patch, 'module', module)
    for flag in USER:
        mp.delenv(flag, raising=False)  # the build goes by the env it is given, whatever the shell exports
    try:
        e0, on = menu_entry0(stock, None, {flag: '1' for flag in USER})
    finally:
        mp.undo()
    assert {'editor_extras', *map(features.name, WITH_SETTINGS)} <= {features.name(m) for m in on}
    return e0, modules, seen


@pytest.fixture
def b(m4emu, user_build):
    return Built(m4emu, *user_build)


@pytest.mark.firmware
def test_stock_registers_set_global_setting_with_the_handlers_it_names():
    read = reader(stock_e0())
    assert read(ee.SET_STUB, len(ee.SET_STUB_STOCK)) == ee.SET_STUB_STOCK
    assert struct.unpack('<2I', read(ee.SET_THEN_LIT, 8)) == (ee.SET_THEN | 1, ee.SET_FIRST | 1)
    assert branch_target(ee.SET_STUB + 8, read(ee.SET_STUB + 8, 4)) == usb_commands.REGISTER
    at = ee.SET_THEN + 0x1e                     # the stock handler's call of the setter, which refuses a virtual ID
    assert branch_target(at, read(at, 4)) == SETTER
    assert branch_target(GET_CALL, read(GET_CALL, 4)) == pm.GET_VALUE


@pytest.mark.firmware
def test_its_hooks_are_the_second_handlers_literal_and_the_registrations(b):
    m = b.modules[ee.MODULE]
    assert struct.unpack('<I', b.read(ee.SET_THEN_LIT, 4))[0] == m['ee_set'] | 1
    assert struct.unpack('<I', b.read(ee.SET_FIRST_LIT, 4))[0] == ee.SET_FIRST | 1
    kind, stock, before, after = b.chains[ui.REGISTER_ALL_CALL]              # More Snapshots registers its command here too
    assert (kind, stock, before) == ('bl', ui.REGISTER_ALL, []) and m['ee_register'] in after


@pytest.mark.firmware
def test_without_a_virtual_setting_set_global_setting_stays_stock():
    e0, on = menu_entry0(stock_e0(), None, {ee.FLAG: '1'})
    assert struct.unpack('<I', reader(e0)(ee.SET_THEN_LIT, 4))[0] == ee.SET_THEN | 1




USER_SETTINGS = [(f'{features.name(mod)}.{s.key}', s) for mod in WITH_SETTINGS for s in mod.SETTINGS]


@pytest.mark.firmware
@pytest.mark.parametrize('name, setting', USER_SETTINGS, ids=[n for n, _ in USER_SETTINGS])
def test_a_write_of_each_setting_changes_its_field_and_reads_back(b, name, setting):
    pid = IDS[name]
    assert b.get(pid) == (0, (INT, setting.default))
    now = setting.default
    for value in range(setting.max + 1):
        if value in setting.removed:
            continue
        assert b.set(pid, value) == 0, value
        assert b.sent == [(STREAM, 0x1234, 0, b'\xc0')]
        assert b.get(pid) == (0, (INT, value))
        if value != now:                                            # the value it has is not stored again
            stored = (value - setting.default) % (setting.max + 1) if setting.from_default else value
            assert b.field(pid) == (INT, stored)
        now = value
    assert b.m.read(pm.VIRTUAL_ADDRESSES['DIRTY'], 1) == b'\1'      # the stock save worker writes the Globals file


@pytest.mark.firmware
@pytest.mark.parametrize('name, setting', USER_SETTINGS, ids=[n for n, _ in USER_SETTINGS])
def test_a_write_of_the_value_a_setting_has_stores_and_repaints_nothing(b, name, setting):
    """An app writing back what it read: the container's record, the store's unsaved flag and the screen are left alone, on a
    unit no build wrote yet (the default) and after a stored value."""
    pid, dirty = IDS[name], pm.VIRTUAL_ADDRESSES['DIRTY']
    cid = setting_ids.packing()[pid][0]
    for value in (setting.default, next(v for v in range(setting.max, -1, -1) if v not in setting.removed and v != setting.default)):
        b.set(pid, value)
        b.m.write(dirty, b'\0')
        before = b.m.read(RECORDS + 40 * cid, 40)
        assert b.set(pid, value) == 0 and b.sent == [(STREAM, 0x1234, 0, b'\xc0')]
        assert b.m.read(RECORDS + 40 * cid, 40) == before and b.m.read(dirty, 1) == b'\0'
        assert not b.m.calls(REDRAW) and not b.setter and not b.m.calls(MUTEX_LOCK)


@pytest.mark.firmware
def test_a_write_keeps_the_other_fields_of_its_container(b):
    assert b.set(IDS['long_press.fs1'], 1) == 0 and b.set(IDS['long_press.hold_time'], 0) == 0
    assert b.set(IDS['long_press.fs3'], 15) == 0
    assert [b.get(IDS[f'long_press.{k}'])[1][1] for k in ('fs1', 'fs2', 'fs3', 'fs4', 'fs5', 'hold_time')] == [1, 5, 15, 7, 8, 0]


@pytest.mark.firmware
def test_a_removed_choice_and_a_value_out_of_range_are_refused(b):
    pid = IDS['long_press.fs1']
    assert long_press.HOLDS[0].removed == (9,)
    assert b.set(pid, 2) == 0
    for value in (9, 16, 255, -1):
        assert b.set(pid, value) == -22, value
        assert b.get(pid) == (0, (INT, 2)) and not b.m.calls(REDRAW)
    assert b.set(IDS['more_blocks.enabled'], 2) == -22 and b.set(IDS['long_press.hold_time'], 7) == -22
    assert b.set(pid, FLOAT_ONE, FLOAT) == -22 and b.set(pid, 1, BOOL) == -22


@pytest.mark.firmware
@pytest.mark.parametrize('pid', [i for i in setting_ids.VIRTUAL_IDS if i not in IDS.values()])
def test_a_virtual_id_this_build_has_no_setting_on_is_unknown(b, pid):
    """A virtual ID no setting holds, in a build with every feature that has a setting."""
    assert b.set(pid, 0) == -3
    assert b.get(pid)[0] == -3


@pytest.mark.firmware
@pytest.mark.parametrize('pid', [0x16, 0x69, 0x9d, 0xcb])
def test_a_stock_id_still_goes_the_stock_way(b, pid):
    """105 (0x69) is a container: the stock handler's setter answers it -21, as before."""
    assert b.set(pid, 1) == 'stock'
    assert b.m.calls(ee.SET_THEN)[0][:2] == (STREAM, REQUEST) and not b.setter


@pytest.mark.firmware
def test_volume_off_follows_a_write_as_it_follows_a_knob_turn(b):
    """Before any Global Settings paint (vo_seen unset), as an app finds the unit: Off sets the stock Volume Controls to Phones
    with the knob's own source and sends unity; Main+HP sets it back and sends the knob's level again."""
    pid, knob = IDS['volume_off.controls'], f2u(0.5)
    vol = b.modules[volume_off.MODULE]
    b.m.write(vol['vo_knob'], struct.pack('<IxB', knob, 1))         # the boot's send of the knob's level, as vo_level notes it
    assert b.set(pid, 2) == 0
    assert b.setter == [(0x9c, INT, 1, 1), (0x9d, FLOAT, FLOAT_ONE, 0)]
    assert b.get(pid) == (0, (INT, 2))
    assert b.set(pid, 2) == 0 and b.setter == []                    # the same value again: nothing to do
    assert b.set(pid, 1) == 0
    assert b.setter == [(0x9c, INT, 2, 1), (0x9d, FLOAT, knob, 0)]
    assert b.set(pid, 0) == 0
    assert b.setter == [(0x9c, INT, 1, 1)] and b.get(pid) == (0, (INT, 0))


@pytest.mark.firmware
def test_volume_off_follows_a_write_of_the_stock_volume_controls(b):
    """The stock handler is a stub here, so the test stores what it would: Main+HP written while Volume Off is Off ends Off."""
    pid, knob = IDS['volume_off.controls'], f2u(0.25)
    b.m.write(b.modules[volume_off.MODULE]['vo_knob'], struct.pack('<IxB', knob, 1))
    assert b.set(pid, 2) == 0
    b.io(0x9c, INT, 2)
    assert b.set(0x9c, 2) == 'stock'
    assert b.get(pid) == (0, (INT, 1)) and b.setter == [(0x9d, FLOAT, knob, 0)]


@pytest.mark.firmware
def test_it_registers_beside_the_stock_commands(b):
    b.m.stub(REGISTER)
    b.m.call(b.sym(ee.MODULE, 'ee_register'))
    (cmd, row, _, _), = b.m.calls(REGISTER)
    assert cmd == ee.CMD and struct.unpack('<3I', b.m.read(row, 12)) == (b.sym(ee.MODULE, 'ee_status') | 1, NO_PARAMS | 1, 0)


HOOK_IDS = ('volume_off.controls', volume_off.REPLACES, 'tap_color.color', tap_color.REPLACES, 'phones_block.monitor',
            phones_block.REPLACES, 'usb_monitor.path_a', 'usb_monitor.usb34_trim', 'dist_xover.auto_gain')


def table(b):
    """{ID: function} of the built module's ee_hooks."""
    at, out = b.sym(ee.MODULE, 'ee_hooks'), {}
    while b.m.u32(at) != 0xffffffff:
        out[b.m.u32(at)] = b.m.u32(at + 4)
        at += 8
    return out


@pytest.mark.firmware
def test_every_setting_whose_feature_hangs_on_the_global_settings_repaints_has_a_hook(b):
    ids = [IDS[i] if isinstance(i, str) else i for i in HOOK_IDS]
    assert sorted(table(b)) == sorted(ids)
    assert table(b)[IDS['tap_color.color']] == b.sym('src/m4/tap_color.s', 'tap_sync_page') | 1
    assert table(b)[IDS['usb_monitor.usb34_trim']] == b.sym('src/m4/usb_monitor.s', 'um_page') | 1


@pytest.mark.firmware
def test_tap_led_color_takes_the_stock_tap_tempo_led_with_it(b):
    """Off is the stock setting Off, a colour On: written over USB, as a turn of the knob writes it."""
    pid, stock = IDS['tap_color.color'], tap_color.REPLACES
    off = tap_color.SETTINGS[0].values.index(b'Off')
    b.m.write(RECORDS + 40 * stock + 8, struct.pack('<BxxxI', BOOL, 1))     # as a stock unit has it: On
    assert b.set(pid, off) == 0
    assert [(s[0], s[2]) for s in b.setter] == [(stock, 0)]
    assert b.get(pid) == (0, (INT, off))


@pytest.mark.firmware
def test_phones_monitor_takes_the_stock_phones_monitor_with_it(b):
    pid, stock = IDS['phones_block.monitor'], phones_block.REPLACES
    b.io(stock, INT, 1)                                                     # the stock Phones Monitor on Main L/R
    b.m.stub(b.sym('src/m4/usb_monitor.s', 'um_resend'))                    # the mode's send to the DSP
    send = phones_block.SETTINGS[0].values.index(b'Send')
    assert b.set(pid, send) == 0
    assert b.setter == [(stock, INT, 2, 1)] and b.get(pid) == (0, (INT, send))
    assert b.m.calls(b.sym('src/m4/usb_monitor.s', 'um_resend'))


@pytest.mark.firmware
def test_usb_monitoring_sends_path_a_again_on_a_write(b):
    """um_sent says Main went out in mode 0, as after a preset's send; the write of another mode sends the destination again."""
    um = b.modules['src/m4/usb_monitor.s']
    engine, output = usb_monitor.STOMP.engine, usb_monitor.STOMP.output
    b.m.stub(engine), b.m.stub(output)
    b.m.write(um['um_sent'], bytes([1, 0]))
    assert b.set(IDS['usb_monitor.path_a'], 1) == 0
    assert b.m.calls(output)


@pytest.mark.firmware
def test_auto_gain_is_sent_on_a_write(b):
    """ag_last holds a context, as after a send: the write sends the setting, which starts by looking the trim's handle up."""
    ag = b.modules['src/m4/dist_xover.s']
    ctx, app, find = 0x28f84000, 0x28f85000, 0x28df35a0
    b.m.u32(ctx, app)
    b.m.u32(ctx + 0xc, ctx + 0x100)
    b.m.u32(ag['ag_last'], ctx)
    b.m.stub(find, lambda m: m.reg('r0', -1))
    assert b.set(IDS['dist_xover.auto_gain'], 1) == 0
    assert b.m.calls(find)


@pytest.mark.firmware
def test_volume_off_locks_only_in_a_build_with_editor_extras():
    """vo_sync runs on two tasks only then; without this feature Volume Off's bytes are as they were."""
    seen = {}
    real = pm.Patch.module
    mp = pytest.MonkeyPatch()
    mp.setattr(pm.Patch, 'module', lambda self, path, inc=None: seen.setdefault(path, real(self, path, inc)))
    try:
        menu_entry0(stock_e0(), None, {volume_off.FLAG: '1'})
        assert 'vo_lock' not in seen.pop(volume_off.MODULE).symbols
        menu_entry0(stock_e0(), None, {volume_off.FLAG: '1', ee.FLAG: '1'})
        assert 'vo_lock' in seen[volume_off.MODULE].symbols
    finally:
        mp.undo()

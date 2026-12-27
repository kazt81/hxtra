"""tools/features/long_press.py and src/m4/long_press.s: the Hold settings, the event handler run in unicorn against a fake stock
handler (held-back presses, clicks, holds, the tuner and FS4/FS5, and where the stock behaviour stays), and the firmware it builds."""
import os
import struct

import pytest

import features
import patch_amp as pa
import patch_menu as pm
import setting_ids
from features import long_press, more_snapshots
from firmware import assert_virtual, branch_target, built, built_e0, menu_entry0, reader, stock_e0

MODS = features.load()
IDS = setting_ids.by_name()
HOLD_IDS = [IDS[f'long_press.fs{n}'] for n in (1, 2, 3, 4, 5)]
FUNCTION_IDS = [IDS[f'long_press.fs{n}_function'] for n in (6, 7, 8, 9, 10)]
HOME_CTOR_CALL, HOME_CTOR = 0x28d96c44, 0x28dc91d0

CODE, OBJ, EVENT, LISTS = 0x28e60000, 0x28128a80, 0x28600000, 0x28128b4c
STOCK = 0x28700000                  # the stock handler, as the veneer hands it over
FUNCS, GUARD, REQUEST_TUNER, GET_LISTS, MOMENTARY = 0x28128a74, 0x28d96134, 0x28d96588, 0x28d96084, 0x28dd83c4
REQUEST_VIEW, REQUEST_PANEL = 0x28d96320, 0x28d9638c
HOME_VIEW, TUNER_VIEW, GLOBAL_EQ_VIEW = 0, 5, 6
TOUCH1, TOUCHED = 9, 0x7d           # touches on footswitches 1..3 are codes 9..11; touched flags at the object's +0x7d + k
FS_MODE = 21
PRESS, RELEASE, CLICK, HOLD = 1, 2, 3, 5
TUNER, FS4, FS5 = 1, 2, 3
FS6 = 4                             # FS6..FS10: 4..8
DIRECT = 10                         # Hold values 10..15: PresetUp, PresetDn, SnpshtUp, SnpshtDn, FS Mode>, GlobalEQ
GET_CONTROLLERS, CONTROLLERS, LOCK, UNLOCK = 0x28d9608c, 0x28480000, 0x28e24c00, 0x28e24bb0
TONE_OF, TONE, GET_BYPASS, CONTROL = 0x28d92a98, 0x28490000, 0x28e04514, 0x28dde408
ON, OFF = 0x3f800000, 0
GET_FUNCTIONS, FUNCTIONS_BASE = 0x28d9607c, 0x28128a70
DISPATCH_EXIT = bytes.fromhex('04b0 70bd')      # add sp,#16; pop {r4,r5,r6,pc}: how the dispatch's cases return
TUNER_FN, STOMP, BANK_UP, PRESET_UP, SNAPSHOT_DN, FS_MODE_UP, TOGGLE_EXP, GLOBAL_EQ = 0, 1, 2, 4, 7, 8, 11, 12     # FS6..FS10 Function values
TAP_CORE = 0x28d9bfa8
WIDGET_LOCK, WIDGET_UNLOCK, MEMSET, BLOCK_INFO = 0x28e24970, 0x28e24ae8, 0x28e24b78, 0x28e0fe94
IS_LOOPER, IS_SHUFFLING_LOOPER = 0x28de778c, 0x28de779c
LOOPERS = (504, 505, 570, 571, 616, 617)    # 1 Switch Looper mono/stereo, Shuffling Looper's two pairs
INFO_SIZE = 0x34
NODES = 0x28630000
COMMAND_CENTER, COMMAND_TYPE, COMMAND_PARAM, CC = 0x28d96094, 0x28de6634, 0x28de671c, 0x281252b8
TAP_COMMAND, SNAPSHOT, LOOPER = 9, 15, 16
COMMAND_HOLD = 0x28dd1e18           # the stock hold's Command Center check, footswitch function 2's row
SNAPSHOT_ACTION, LOOPER_ACTION = 0x28de59a8, 0x28de5a24
UI_BUSY, CRIT_ENTER, CRIT_EXIT, POST = 0x28d95fbc, 0x28e24a90, 0x28e249a8, 0x28d96800
LISTENERS, LOCK_TAKE, LOCK_GIVE, CLOSE_TUNER = 0x281f5d8c, 0x28e249a0, 0x28e24a30, 0x28d965d8
CRIT_STATE = 0x5a


class Handler:
    """lp_event in unicorn: what reaches the stock handler, and the tuner requests."""

    def __init__(self, m4emu):
        code, self.sym = m4emu.assemble('src/m4/long_press.s', MODS, IDS, inc={'long_press.inc': long_press.long_press_inc()})
        self.m = m4emu.M4(code, CODE)
        self.settings = {FS_MODE: 0, **{pid: 0 for pid in HOLD_IDS}}     # Off unless a test sets an action
        self.momentary, self.view, self.seen = set(), HOME_VIEW, []
        self.m.stub(pm.GET_VALUE, self._get_value)
        self.m.stub(STOCK, self._stock)
        self.m.stub(GUARD, lambda m: m.reg('r0', int(m.reg('r0') == self.view)))
        self.m.stub(REQUEST_TUNER)
        self.m.stub(REQUEST_VIEW)
        self.m.stub(REQUEST_PANEL)
        self.m.stub(GET_LISTS, lambda m: m.reg('r0', LISTS))
        self.m.stub(MOMENTARY, lambda m: m.reg('r0', int(m.reg('r1') in self.momentary)))
        self.bypassed, self.order = {}, []
        self.m.stub(GET_CONTROLLERS, lambda m: m.reg('r0', CONTROLLERS))
        self.m.stub(LOCK, lambda m: self.order.append(('lock', m.reg('r0'))))
        self.m.stub(UNLOCK, lambda m: self.order.append(('unlock', m.reg('r0'))))
        self.m.stub(TONE_OF, lambda m: m.reg('r0', TONE))
        self.m.stub(GET_BYPASS, self._get_bypass)
        self.m.stub(CONTROL, lambda m: self.order.append(('control', m.reg('r0'), m.reg('r1'), m.reg('r2'), m.reg('r3'))))
        for i in range(64):
            self.node(i)
        for k in range(5):
            self.function(k, 2)
        self.cases = []
        self.m.stub(GET_FUNCTIONS, lambda m: m.reg('r0', FUNCTIONS_BASE))
        for at in (long_press.SWITCH + 0xe, long_press.TOGGLE_EXP):
            self.m.stub(at, lambda m, at=at: self._case(m, at), code=DISPATCH_EXIT)
        self.models, self.info_fails = {}, set()     # block -> preset model ID; blocks whose info lookup fails
        for k in range(5):
            self.blocks(k)
        self.m.stub(WIDGET_LOCK, lambda m: self.order.append(('wlock',)))
        self.m.stub(WIDGET_UNLOCK, lambda m: self.order.append(('wunlock',)))
        self.m.stub(MEMSET, lambda m: m.write(m.reg('r0'), bytes([m.reg('r1')]) * m.reg('r2')))
        self.m.stub(BLOCK_INFO, self._block_info)
        self.m.stub(IS_LOOPER, lambda m: m.reg('r0', int(m.reg('r0') in (504, 505))))
        self.m.stub(IS_SHUFFLING_LOOPER, lambda m: m.reg('r0', int(m.reg('r0') in (570, 571, 616, 617))))
        self.m.stub(COMMAND_CENTER, lambda m: m.reg('r0', CC))
        self.m.stub(COMMAND_TYPE, lambda m: m.reg('r0', m.read(m.reg('r0') + m.reg('r1') + 0x74, 1)[0]))
        self.m.stub(COMMAND_PARAM, lambda m: m.reg('r0', m.read(m.reg('r0') + 7 * m.reg('r1') + m.reg('r2') + 0x81, 1)[0]))
        self.busy, self.posted = 0, []
        self.m.stub(UI_BUSY, lambda m: m.reg('r0', self.busy))
        self.m.stub(CRIT_ENTER, self._crit_enter)
        self.m.stub(CRIT_EXIT, lambda m: self.order.append(('uncrit', m.reg('r0'))))
        self.m.stub(POST, lambda m: self.posted.append(m.reg('r0')))
        self.m.stub(LOCK_TAKE, lambda m: self.order.append(('take', m.reg('r0'))))
        self.m.stub(LOCK_GIVE, lambda m: self.order.append(('give', m.reg('r0'))))
        self.m.stub(CLOSE_TUNER)

    def _crit_enter(self, m):
        self.order.append(('crit',))
        m.reg('r0', CRIT_STATE)

    def midi(self, cc, value):
        """The MIDI receive's drive of CC cc's assignments at value 0..127, through lp_midi_cc -> what it drove."""
        self.order.clear()
        self.m.call(CODE + self.sym['lp_midi_cc'], CONTROLLERS, 8, cc, struct.unpack('<I', struct.pack('<f', value / 127.0))[0])
        return [o for o in self.order if o[0] == 'control']

    def drain(self):
        """The UI task running the item's function, as a post has it run -> the gets and drives it made."""
        item = CODE + self.sym['midi_item']
        if self.posted:
            assert set(self.posted) == {item} and self.m.u32(item + 8) == (CODE + self.sym['midi_run']) | 1
        self.order.clear()
        self.m.log.clear()
        self.m.call(CODE + self.sym['midi_run'], item)
        assert [o for o in self.order if o[0] == 'uncrit'] == [('uncrit', CRIT_STATE)] * self.order.count(('crit',))
        return [o for o in self.order if o[0] in ('get', 'control')]

    def command(self, k, kind, *params):
        """Footswitch k's Command Center slot (k + 6): its type, and its parameters from p 1 (Behavior for Snpsht and Looper)."""
        self.m.u8(CC + 0x74 + k + 6, kind)
        for p, value in enumerate(params, 1):
            self.m.u8(CC + 0x81 + 7 * (k + 6) + p, value)

    def _block_info(self, m):
        assert m.reg('r0') == TONE
        block, info = m.reg('r1'), m.reg('r2')
        self.order.append(('info', block, m.read(info, INFO_SIZE) == bytes(INFO_SIZE)))
        if block in self.info_fails:
            m.reg('r0', -44)
            return
        if block in self.models:
            m.write(info + 1, struct.pack('<H', self.models[block]))
        m.reg('r0', 0)

    def blocks(self, k, *nodes):
        """Footswitch k's bypass assignment list, as nodes (kind, block): kind 1 a block, as the stock press walks it."""
        head = LISTS + 0x20 * (k + 1)
        at = [NODES + 0x400 * k + 0x40 * i for i in range(len(nodes))]
        for i, (kind, block) in enumerate(nodes):
            self.m.u32(at[i], at[i + 1] if i + 1 < len(nodes) else head)
            self.m.u8(at[i] + 9, kind)
            self.m.u32(at[i] + 0xc, block)
        self.m.u32(head, at[0] if nodes else head)

    def _case(self, m, at):
        """Entered as the dispatch is there: its frame on the stack, r4 k, r6 the object, r0 footswitch k's function slot."""
        k = m.reg('r4')
        assert m.reg('r6') == OBJ and m.reg('r0') == FUNCTIONS_BASE + 2 * k
        r5 = m.reg('r5')
        pressed = m.read(OBJ + 0x78 + k, 1)[0]
        if at == long_press.TOGGLE_EXP:
            assert r5 == OBJ + k, 'TogglEXP reads the pressed byte at r5 + 0x78'
            self.cases.append(('exp', k, pressed))
        else:
            assert r5 == 2 * k
            self.cases.append(('switch', k, m.reg('r3') + 1, pressed))

    def _get_value(self, m):
        pid, out = m.reg('r0'), m.reg('r1')
        if pid in self.settings:
            m.u8(out, 2)
            m.u32(out + 4, self.settings[pid])
            m.reg('r0', 0)
        else:
            m.reg('r0', -1)

    def _stock(self, m):
        ev = m.read(m.reg('r0'), 8)
        assert m.reg('r1') == OBJ
        self.seen.append((ev[0], ev[1], struct.unpack_from('<I', ev, 4)[0]))

    def _get_bypass(self, m):
        assert m.reg('r0') == TONE
        self.order.append(('get', m.reg('r1')))
        if m.reg('r1') in self.bypassed:
            m.u8(m.reg('r2'), self.bypassed[m.reg('r1')])
        m.reg('r0', 0)

    def node(self, i, kind=None, controller=8, cc=0, block=0):
        """Controller node i: free (kind None), or kind 2 a bypass assignment of block to controller (8 MIDI CC) at cc."""
        at = CONTROLLERS + 0xac + 0x48 * i
        self.m.u8(at + 0x44, 0x40 if kind is None else 0)
        self.m.u8(at + 0x28, kind or 0)
        self.m.u8(at + 0x10, controller)
        self.m.u32(at + 0x14, cc)
        self.m.u32(at + 0x2c, block)

    def hold(self, code):
        self.order.clear()
        self.run(*held(code))
        return [o for o in self.order if o[0] in ('get', 'control')]

    def function(self, k, f):
        self.m.u8(FUNCS + 2 * k, f)

    def hold_action(self, n, action):
        self.settings[HOLD_IDS[n - 1]] = action

    def virtual_function(self, n, value):
        self.settings[FUNCTION_IDS[n - 6]] = value

    def event(self, code, kind, source=1):
        self.m.write(EVENT, bytes([source, code, 0, 0]) + struct.pack('<I', kind))
        self.m.call(CODE + self.sym['lp_event'], EVENT, OBJ, STOCK | 1)

    def run(self, *events):
        """Each (code, type) through lp_event -> [(code, type)] the stock handler got, and the tuner requests."""
        self.seen.clear()
        self.m.log.clear()
        for code, kind in events:
            self.event(code, kind)
        assert all(src == 1 for src, _, _ in self.seen)
        return [(c, t) for _, c, t in self.seen], len(self.m.calls(REQUEST_TUNER))

    def requests(self):
        """The view and panel requests, in order."""
        return [('view' if at == REQUEST_VIEW else 'panel', regs[0]) for at, regs in self.m.log if at in (REQUEST_VIEW, REQUEST_PANEL)]


def tap(code):
    return [(code, PRESS), (code, RELEASE), (code, CLICK)]


def held(code):
    return [(code, PRESS), (code, HOLD), (code, RELEASE)]


@pytest.fixture
def h(m4emu):
    return Handler(m4emu)


def test_hold_settings():
    assert long_press.SETTINGS[:5] == long_press.HOLDS
    for n, s in zip((1, 2, 3, 4, 5), long_press.HOLDS):
        assert (s.key, s.label, s.default) == (f'fs{n}', f'Function\nFS{n} Hold'.encode(), n + 3), 'FS1..FS5 Hold default to FS6..FS10'
        assert s.values == (b'Off', b'Tuner', b'FS4', b'FS5', b'FS6', b'FS7', b'FS8', b'FS9', b'FS10', None,
                            b'PresetUp', b'PresetDn', b'SnpshtUp', b'SnpshtDn', b'FS Mode>', b'GlobalEQ')
        assert s.removed == (9,), 'a unit that ran a Stomp banks build may hold FlexBnk> on 9: it reads the default here'
        assert s.max == 15, 'the fields in container 108 are 4 bits'
        assert all(len(v) <= 8 for v in s.values if v)
    assert HOLD_IDS == [0xd2, 0xd3, 0xd4, 0xd5, 0xd6], 'a unit keeps a setting\'s value by ID: never move it once a build has used it'
    assert long_press.FLAG == 'HX_LONG_PRESS' and long_press.VIRTUAL_CC == 20


def test_function_settings():
    """FS6..FS10 Function: FS3..FS5 Function's values with Tuner for TAP/Tunr, Stomp N for this footswitch."""
    assert long_press.SETTINGS[5:10] == long_press.FUNCTIONS
    for n, s in zip((6, 7, 8, 9, 10), long_press.FUNCTIONS):
        assert (s.key, s.label, s.default) == (f'fs{n}_function', f'Function\nFS{n}'.encode(), STOMP)
        assert s.values == (b'Tuner', f'Stomp {n}'.encode(), b'Bank Up', b'Bank Dn', b'PresetUp', b'PresetDn', b'SnpshtUp',
                            b'SnpshtDn', b'FS Mode>', b'<FS Mode', b'AllBypas', b'TogglEXP', b'GlobalEQ')
        assert all(len(v) <= 8 for v in s.values)
    assert FUNCTION_IDS == [0xda, 0xdb, 0xdc, 0xdd, 0xde], 'a unit keeps a setting\'s value by ID: never move it once a build has used it'


def test_xl_hold_settings_cover_eight_switches_and_five_virtual_functions():
    expected_ids = [0xd2, 0xd3, 0xd4, 0xd5, 0xd6, 0xed, 0xee, 0xef]
    keys = [f'long_press.fs{n}' if n <= 5 else f'long_press.fs{n}_hold' for n in range(1, 9)]
    assert [IDS[key] for key in keys] == expected_ids
    assert [setting_ids.packing()[setting_id] for setting_id in expected_ids[5:]] == [(116, 0, 4), (116, 4, 4), (116, 8, 4)]
    assert len(long_press.XL_HOLDS) == 8
    assert all(setting.default == 0 and setting.values == long_press.XL_HOLD_VALUES for setting in long_press.XL_HOLDS)
    assert [setting.label for setting in long_press.XL_FUNCTIONS] == [f'Function\nFS{n}'.encode() for n in range(9, 14)]
    assert all(setting.default == 1 and setting.values == long_press.XL_FUNCTION_VALUES for setting in long_press.XL_FUNCTIONS)
    assert not setting_ids.virtual_problems()
    include = pm.hxtra_inc(MODS, IDS, layout=pm.XL_MENU)
    assert '.equ SETTING_LONG_PRESS_FS8_HOLD, 239\n' in include
    assert long_press.long_press_inc(pm.XL_MENU).startswith('.equ VIRTUAL_FIRST, 9\n')


@pytest.mark.firmware
def test_xl_long_press_patches_the_event_handler_and_virtual_switch_hooks():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    load = lambda n: pa.get_entry_swapped(archive, n)
    patch = pm.Patch(load(0), MODS, IDS, load=load, layout=pm.XL_MENU)
    patch.owner = 'long_press'
    long_press.apply(patch)
    patch.finish_chains()
    output = patch.output()
    module = patch.modules['src/m4/long_press_xl.s']
    assert branch_target(long_press.XL_HANDLER, patch.read(long_press.XL_HANDLER, 4)) == module['xl_hold_event']
    for site, stock, _what in long_press.XL_ASSIGNMENT_CALLS:
        assert patch.read(site, 4) != pm.bl(site, stock)
    assert patch.read(long_press.XL_MIDI_IN_FIRST, 2) == bytes.fromhex('1422')
    assert set(output) == {0}


@pytest.mark.firmware
def test_xl_long_press_registers_through_the_feature_gate():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    load = lambda n: pa.get_entry_swapped(archive, n)
    output, on = pm.menu_entries(load, MODS, {'HX_LONG_PRESS': '1', 'HX_PRESET_COLOR': '1'}, IDS, layout=pm.XL_MENU)
    assert {'long_press', 'preset_color'} <= {features.name(module) for module in on}
    assert set(output) == {0, 7, 8}


def test_xl_holds_default_off_and_pass_all_native_switch_events(m4emu):
    code, symbols = m4emu.assemble('src/m4/long_press_xl.s', MODS, IDS, inc={
        'long_press_xl.inc': long_press.xl_long_press_inc()}, layout=pm.XL_MENU)
    machine = m4emu.M4(code, CODE)
    hold_ids = [IDS[f'long_press.fs{n}'] for n in range(1, 6)] + [IDS[f'long_press.fs{n}_hold'] for n in (6, 7, 8)]
    settings = {21: 0, **{pid: 0 for pid in hold_ids}}
    seen = []

    def get_setting(m):
        pid, output = m.reg('r0'), m.reg('r1')
        if pid not in settings:
            m.reg('r0', -1)
            return
        m.u8(output, 2)
        m.u32(output + 4, settings[pid])
        m.reg('r0', 0)

    machine.stub(pm.XL_MENU.get, get_setting)
    machine.stub(0x28d98ce4, lambda m: m.reg('r0', 0))
    machine.stub(long_press.XL_HANDLER + 4, lambda m: seen.append(m.read(m.reg('r0'), 8)),
                 code=bytes.fromhex('bde8f083'))

    def event(code, kind):
        machine.write(EVENT, bytes([1, code, 0, 0]) + struct.pack('<I', kind))
        machine.call(CODE + symbols['xl_hold_event'], EVENT, OBJ, 0)

    events = []
    for code in range(17, 27):
        events.extend((code, kind) for kind in (1, 5, 2, 3))
    for code in range(9, 17):
        events.extend((code, kind) for kind in (1, 5, 2))
    for code, kind in events:
        event(code, kind)
    assert [(item[1], struct.unpack_from('<I', item, 4)[0]) for item in seen] == events


# FS1..FS8 Hold's switches: 6 and 7 are the dedicated ones (7 is TAP), so FS7, FS8 are 8, 9 (codes 25, 26)
XL_SWITCHES = (0, 1, 2, 3, 4, 5, 8, 9)
XL_CC = 0x28125340
XL_SNAPSHOT_ACTION, XL_LOOPER_ACTION = 0x28deb83c, 0x28deb8ac
XL_LISTS, XL_NODES, XL_TONE = 0x28480000, 0x28488000, 0x28490000
XL_GET_LISTS, XL_WIDGET_LOCK, XL_WIDGET_UNLOCK, XL_MEMSET = 0x28d98c14, 0x28e2ad40, 0x28e2adf0, 0x28e2afb8
XL_TONE_OF, XL_BLOCK_INFO, XL_IS_LOOPER, XL_IS_SHUFFLING_LOOPER = 0x28d95248, 0x28e162bc, 0x28ded7c0, 0x28ded7d0


def xl_commands(machine, commands=()):
    """The XL Command Center getters over a zeroed object, with (slot, type, Behavior) commands in it."""
    machine.stub(long_press.XL_COMMAND_CENTER, lambda m: m.reg('r0', XL_CC))
    machine.stub(long_press.XL_COMMAND_TYPE, lambda m: m.reg('r0', m.read(m.reg('r0') + m.reg('r1') + 0x74, 1)[0]))
    machine.stub(long_press.XL_COMMAND_PARAM,
                 lambda m: m.reg('r0', m.read(m.reg('r0') + 7 * m.reg('r1') + m.reg('r2') + 0x84, 1)[0]))
    for slot, kind, behavior in commands:
        machine.u8(XL_CC + 0x74 + slot, kind)
        machine.u8(XL_CC + 0x84 + 7 * slot + 1, behavior)


def xl_blocks(machine, lists=None, models=None, fails=(), order=None):
    """The XL bypass assignment lists, lists {slot: (kind, block) nodes} with kind 1 a block (the rest empty), and the stock
    lookups the looper walk takes: models {block: preset model ID}, fails the blocks whose lookup fails; the widget lock, its
    release and each lookup (block, whether its info came cleared) go to order."""
    models, order = models or {}, order if order is not None else []
    for slot in range(8):
        head = XL_LISTS + 0x20 * (slot + 1)
        nodes = (lists or {}).get(slot, ())
        at = [XL_NODES + 0x400 * slot + 0x40 * i for i in range(len(nodes))]
        for i, (kind, block) in enumerate(nodes):
            machine.u32(at[i], at[i + 1] if i + 1 < len(nodes) else head)
            machine.u8(at[i] + 9, kind)
            machine.u32(at[i] + 0xc, block)
        machine.u32(head, at[0] if nodes else head)

    def block_info(m):
        assert m.reg('r0') == XL_TONE
        block, info = m.reg('r1'), m.reg('r2')
        order.append(('info', block, m.read(info, INFO_SIZE) == bytes(INFO_SIZE)))
        if block in fails:
            m.reg('r0', -44)
            return
        if block in models:
            m.write(info + 1, struct.pack('<H', models[block]))
        m.reg('r0', 0)

    machine.stub(XL_GET_LISTS, lambda m: m.reg('r0', XL_LISTS))
    machine.stub(XL_WIDGET_LOCK, lambda m: order.append(('wlock',)))
    machine.stub(XL_WIDGET_UNLOCK, lambda m: order.append(('wunlock',)))
    machine.stub(XL_MEMSET, lambda m: m.write(m.reg('r0'), bytes([m.reg('r1')]) * m.reg('r2')))
    machine.stub(XL_TONE_OF, lambda m: m.reg('r0', XL_TONE))
    machine.stub(XL_BLOCK_INFO, block_info)
    machine.stub(XL_IS_LOOPER, lambda m: m.reg('r0', int(m.reg('r0') in (504, 505))))
    machine.stub(XL_IS_SHUFFLING_LOOPER, lambda m: m.reg('r0', int(m.reg('r0') in (570, 571, 616, 617))))


@pytest.mark.parametrize('physical, action, cc', [(0, 2, 20), (1, 3, 21), (2, 4, 22), (3, 5, 23), (6, 4, 22), (7, 6, 24)])
def test_xl_long_press_maps_physical_holds_to_virtual_ccs(m4emu, physical, action, cc):
    code, symbols = m4emu.assemble('src/m4/long_press_xl.s', MODS, IDS, inc={
        'long_press_xl.inc': long_press.xl_long_press_inc()}, layout=pm.XL_MENU)
    machine = m4emu.M4(code, CODE)
    holds = [IDS[f'long_press.fs{n}'] for n in range(1, 6)] + [IDS[f'long_press.fs{n}_hold'] for n in (6, 7, 8)]
    functions = [IDS[f'long_press.fs{n}_function'] for n in range(6, 11)]
    settings = {21: 0, holds[physical]: action, **{pid: 1 for pid in functions}}
    seen, controls = [], []
    manager, controllers = 0x28470000, 0x28480000

    def get_setting(m):
        pid, output = m.reg('r0'), m.reg('r1')
        if pid not in settings:
            m.reg('r0', -1)
            return
        m.u8(output, 2)
        m.u32(output + 4, settings[pid])
        m.reg('r0', 0)

    machine.stub(pm.XL_MENU.get, get_setting)
    machine.stub(0x28d98ce4, lambda m: m.reg('r0', 0))
    machine.stub(0x28d98c0c, lambda m: m.reg('r0', manager))
    machine.stub(0x28de05ac, lambda m: m.reg('r0', 0))
    xl_commands(machine)
    xl_blocks(machine)
    machine.stub(0x28d98c1c, lambda m: m.reg('r0', controllers))
    machine.stub(0x28e2ae80)
    machine.stub(0x28e2aef8)
    machine.stub(0x28de40d0, lambda m: controls.append((m.reg('r0'), m.reg('r1'), m.reg('r2'), m.reg('r3'))))
    machine.stub(long_press.XL_HANDLER + 4, lambda m: seen.append(m.read(m.reg('r0'), 8)),
                 code=bytes.fromhex('bde8f083'))
    switch = XL_SWITCHES[physical]
    machine.u8(manager + 4 + switch * 2, 2)

    def event(kind):
        machine.write(EVENT, bytes([1, 17 + switch, 0, 0]) + struct.pack('<I', kind))
        machine.call(CODE + symbols['xl_hold_event'], EVENT, OBJ, 0)

    event(1)
    event(5)
    event(2)
    assert controls == [(controllers, 11, cc, ON)]
    assert [(item[1], struct.unpack_from('<I', item, 4)[0]) for item in seen] == [(17 + switch, 2)]


XL_SWITCH_SLOTS = 0x2800228c         # stock: each switch's Command Center slot, which the momentary check takes


def xl_tuner_hold(m4emu, fs, switch, commands=(), hold=1, **blocks):
    """FS<fs> Hold = Tuner (hold 1) on stock switch <switch>, with commands and xl_blocks' blocks, pressed, held and released ->
    (tuner requests, the (code, kind) events stock got, the slots the momentary check took)."""
    code, symbols = m4emu.assemble('src/m4/long_press_xl.s', MODS, IDS, inc={
        'long_press_xl.inc': long_press.xl_long_press_inc()}, layout=pm.XL_MENU)
    machine = m4emu.M4(code, CODE)
    hold_id = IDS[f'long_press.fs{fs}_hold' if fs > 5 else f'long_press.fs{fs}']
    settings = {21: 0, hold_id: hold}
    seen, requests, slots = [], [], []

    def get_setting(m):
        pid, output = m.reg('r0'), m.reg('r1')
        if pid not in settings:
            m.reg('r0', -1)
            return
        m.u8(output, 2)
        m.u32(output + 4, settings[pid])
        m.reg('r0', 0)

    machine.stub(pm.XL_MENU.get, get_setting)
    machine.stub(0x28d98ce4, lambda m: m.reg('r0', 0))
    machine.stub(0x28d98c0c, lambda m: m.reg('r0', 0x28470000))
    machine.stub(0x28de05ac, lambda m: (slots.append(m.reg('r1')), m.reg('r0', 0)))
    xl_commands(machine, commands)
    xl_blocks(machine, **blocks)
    machine.stub(0x28d9919c, lambda m: requests.append('tuner'))
    machine.stub(long_press.XL_HANDLER + 4, lambda m: seen.append(m.read(m.reg('r0'), 8)),
                 code=bytes.fromhex('bde8f083'))
    machine.write(XL_SWITCH_SLOTS, bytes([0, 1, 2, 3, 4, 5, 0xff, 0xff, 6, 7]))
    machine.u8(0x28470000 + 4 + switch * 2, 2)

    for kind in (1, 5, 2):
        machine.write(EVENT, bytes([1, 17 + switch, 0, 0]) + struct.pack('<I', kind))
        machine.call(CODE + symbols['xl_hold_event'], EVENT, OBJ, 0)
    return requests, [(item[1], struct.unpack_from('<I', item, 4)[0]) for item in seen], slots


@pytest.mark.parametrize('fs, switch, slot', [(1, 0, 0), (6, 5, 5), (7, 8, 6), (8, 9, 7)])
def test_xl_hold_to_tuner_withholds_the_press_and_releases_stock(m4emu, fs, switch, slot):
    requests, seen, slots = xl_tuner_hold(m4emu, fs, switch)
    assert requests == ['tuner']
    assert set(slots) == {slot}
    assert seen == [(17 + switch, 2)]


XL_COMMAND_SLOTS = [(1, 0, 6), (6, 5, 11), (7, 8, 12), (8, 9, 13)]     # (FS, stock switch, its Command Center slot)


@pytest.mark.parametrize('kind', [SNAPSHOT, LOOPER])
@pytest.mark.parametrize('fs, switch, slot', XL_COMMAND_SLOTS)
def test_xl_a_snapshot_or_looper_command_on_prs_hld_stays_stock(m4emu, kind, fs, switch, slot):
    """Behavior Prs/Hld gives the slot a hold of stock's own (0x28dda2c8), so its switch keeps every event, with a block on it
    too."""
    requests, seen, _ = xl_tuner_hold(m4emu, fs, switch, [(slot, kind, 1)])
    assert requests == []
    assert seen == [(17 + switch, 1), (17 + switch, 5), (17 + switch, 2)]


@pytest.mark.parametrize('kind', [SNAPSHOT, LOOPER])
def test_xl_a_snapshot_or_looper_command_on_prs_rel_keeps_the_hold_action(m4emu, kind):
    requests, seen, _ = xl_tuner_hold(m4emu, 1, 0, [(6, kind, 0)])
    assert requests == ['tuner']
    assert seen == [(17, 2)]


@pytest.mark.parametrize('fs, switch, slot', XL_COMMAND_SLOTS)
def test_xl_a_tap_command_stays_stock(m4emu, fs, switch, slot):
    """Tap taps on the press, as the TAP switch does, rather than on the release."""
    requests, seen, _ = xl_tuner_hold(m4emu, fs, switch, [(slot, TAP_COMMAND, 0)])
    assert requests == []
    assert seen == [(17 + switch, 1), (17 + switch, 5), (17 + switch, 2)]


@pytest.mark.parametrize('kind', [1, 2, 4, 5, 6, 12])
def test_xl_other_commands_keep_the_hold_action(m4emu, kind):
    """They are held back with the switch's blocks; only Snpsht and Looper read the Behavior byte."""
    requests, seen, _ = xl_tuner_hold(m4emu, 1, 0, [(6, kind, 1)])
    assert requests == ['tuner']
    assert seen == [(17, 2)]


def test_xl_a_command_on_another_switch_leaves_the_hold_alone(m4emu):
    requests, seen, _ = xl_tuner_hold(m4emu, 1, 0, [(7, TAP_COMMAND, 0), (12, SNAPSHOT, 1)])
    assert requests == ['tuner']
    assert seen == [(17, 2)]


XL_LOOPER_SWITCHES = [(1, 0, 0), (6, 5, 5), (7, 8, 6), (8, 9, 7)]    # (FS, stock switch, its bypass list's slot)


@pytest.mark.parametrize('model', LOOPERS)
@pytest.mark.parametrize('fs, switch, slot', XL_LOOPER_SWITCHES)
def test_xl_a_looper_footswitch_stays_stock(m4emu, model, fs, switch, slot):
    """The looper latches on the press and its hold (undo, clear) acts only then, so its switch keeps every event as stock."""
    requests, seen, _ = xl_tuner_hold(m4emu, fs, switch, lists={slot: [(1, 7)]}, models={7: model})
    assert requests == []
    assert seen == [(17 + switch, 1), (17 + switch, 5), (17 + switch, 2)]


def test_xl_a_looper_anywhere_in_the_list_counts(m4emu):
    requests, seen, _ = xl_tuner_hold(m4emu, 3, 2, lists={2: [(1, 4), (2, 0), (1, 9)]}, models={4: 100, 9: 505})
    assert requests == []
    assert seen == [(19, 1), (19, 5), (19, 2)]


@pytest.mark.parametrize('model', [0, 100, 503, 506, 569, 572, 615, 618])
def test_xl_other_blocks_keep_the_hold_action(m4emu, model):
    requests, seen, _ = xl_tuner_hold(m4emu, 1, 0, lists={0: [(1, 7)]}, models={7: model})
    assert requests == ['tuner']
    assert seen == [(17, 2)]


def test_xl_a_looper_on_another_switch_leaves_the_hold_alone(m4emu):
    requests, seen, _ = xl_tuner_hold(m4emu, 1, 0, lists={1: [(1, 7)], 6: [(1, 8)]}, models={7: 504, 8: 570})
    assert requests == ['tuner']
    assert seen == [(17, 2)]


def test_xl_only_block_nodes_are_looked_up_and_a_failed_lookup_is_skipped(m4emu):
    order = []
    requests, seen, _ = xl_tuner_hold(m4emu, 1, 0, lists={0: [(2, 3), (1, 5), (1, 6)]}, models={3: 504, 5: 504}, fails={5},
                                      order=order)
    assert requests == ['tuner']
    assert {o[1] for o in order if o[0] == 'info'} == {5, 6}


def test_xl_the_list_is_walked_under_the_widget_lock_with_a_cleared_info(m4emu):
    order = []
    xl_tuner_hold(m4emu, 2, 1, lists={1: [(1, 5), (1, 6)]}, order=order)
    walk = [('wlock',), ('info', 5, True), ('info', 6, True), ('wunlock',)]
    assert order and order == walk * (len(order) // len(walk))


def test_xl_a_footswitch_with_no_hold_action_skips_the_walk(m4emu):
    order = []
    requests, seen, _ = xl_tuner_hold(m4emu, 1, 0, hold=0, lists={0: [(1, 7)]}, models={7: 504}, order=order)
    assert order == []
    assert seen == [(17, 1), (17, 5), (17, 2)]


def test_xl_a_command_that_stays_stock_skips_the_walk(m4emu):
    order = []
    xl_tuner_hold(m4emu, 1, 0, [(6, TAP_COMMAND, 0)], lists={0: [(1, 7)]}, models={7: 504}, order=order)
    assert order == []


@pytest.mark.firmware
def test_xl_the_looper_check_follows_the_stock_press():
    """The XL stock press walks switch k's bypass list, head lists + 0x20 * (SWITCH_SLOTS[k] + 1), under the widget lock; for a
    block node it clears a 0x34-byte info, looks the block up and tests the preset ID at info+1 with the 1 Switch and Shuffling
    Looper predicates, the HX Stomp's code at other addresses."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    read = reader(pa.get_entry_swapped(pa.load_l6ia_from_any(path)[0], 0))
    assert read(0x28dd91f4, 4) == struct.pack('<I', XL_SWITCH_SLOTS), 'the press reads its slot from SWITCH_SLOTS'
    assert branch_target(0x28dd8f12, read(0x28dd8f12, 4)) == XL_WIDGET_LOCK
    assert branch_target(0x28dd8f1a, read(0x28dd8f1a, 4)) == XL_GET_LISTS
    assert read(0x28dd8f22, 2) == bytes.fromhex('f15c'), 'ldrb r1, [r6, r3]: SWITCH_SLOTS[k]'
    assert branch_target(0x28dd8f24, read(0x28dd8f24, 4)) == 0x28ddfb70
    assert read(0x28ddfb70, 2) == bytes.fromhex('0729'), 'cmp r1, #7'
    assert read(0x28ddfb7c, 2) + read(0x28ddfb84, 2) == bytes.fromhex('0134 6301'), 'adds r4, #1; lsls r3, r4, #5'
    assert read(0x28dd8f48, 2) == bytes.fromhex('637a'), 'ldrb r3, [r4, #9]: the node kind'
    assert read(0x28dd8fdc, 4) == bytes.fromhex('0021 3422'), 'movs r1, #0; movs r2, #0x34'
    assert branch_target(0x28dd8fe2, read(0x28dd8fe2, 4)) == XL_MEMSET
    assert branch_target(0x28dd8fe6, read(0x28dd8fe6, 4)) == XL_TONE_OF
    assert read(0x28dd8fea, 2) == bytes.fromhex('e168'), 'ldr r1, [r4, #0xc]: the block'
    assert branch_target(0x28dd8fee, read(0x28dd8fee, 4)) == XL_BLOCK_INFO
    assert read(0x28dd9176, 4) == bytes.fromhex('ddf81d00'), 'ldr.w r0, [sp, #0x1d]: the preset ID at info + 1'
    assert branch_target(0x28dd917c, read(0x28dd917c, 4)) == XL_IS_LOOPER
    assert branch_target(0x28dd9202, read(0x28dd9202, 4)) == XL_IS_SHUFFLING_LOOPER
    assert branch_target(0x28dd8fb8, read(0x28dd8fb8, 4)) == XL_WIDGET_UNLOCK
    assert read(XL_GET_LISTS, 4) == bytes.fromhex('0048 7047'), 'ldr r0, [pc]; bx lr'
    assert read(XL_IS_LOOPER, 4) == bytes.fromhex('a0f5fc70'), 'sub.w r0, r0, #504'
    assert read(XL_IS_SHUFFLING_LOOPER, 4) + read(XL_IS_SHUFFLING_LOOPER + 8, 4) == bytes.fromhex('a0f23a23 a0f51a70'), \
        'subw r3, r0, #570; sub.w r0, r0, #616'


@pytest.mark.firmware
def test_xl_the_command_check_follows_the_stock_hold():
    """The XL getters read a slot's type at cc + 0x74 + slot and parameter p at cc + 0x84 + 7 * slot + p, and the XL stock hold
    runs Snpsht's or Looper's Release side when Behavior (p 1) is 1, for slot SWITCH_SLOTS[k] + 6."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    read = reader(pa.get_entry_swapped(pa.load_l6ia_from_any(path)[0], 0))
    for address, stock, what in long_press.XL_COMMAND_CHECKS:
        assert read(address, len(bytes.fromhex(stock))) == bytes.fromhex(stock), what
    assert read(0x28dda2c8, 2) == bytes.fromhex('8c4d'), 'ldr r5, =SWITCH_SLOTS'
    assert read(0x28dda4fc, 4) == struct.pack('<I', XL_SWITCH_SLOTS)
    for at in (0x28dda2d4, 0x28dda2e8):
        assert read(at - 4, 2) == bytes.fromhex('0631'), 'adds r1, #6: slot SWITCH_SLOTS[k] + 6'
        assert branch_target(at, read(at, 4)) == long_press.XL_COMMAND_TYPE
    assert read(0x28dda2d8, 2) == bytes.fromhex('0f28'), 'cmp r0, #15'
    assert read(0x28dda2ec, 2) == bytes.fromhex('1028'), 'cmp r0, #16'
    for at, action in ((0x28dda2fc, XL_LOOPER_ACTION), (0x28dda47a, XL_SNAPSHOT_ACTION)):
        assert read(at, 2) == bytes.fromhex('0122'), 'movs r2, #1: Behavior'
        assert branch_target(at + 2, read(at + 2, 4)) == long_press.XL_COMMAND_PARAM
        assert read(at + 6, 2) == bytes.fromhex('0128'), 'cmp r0, #1: Prs/Hld'
        assert read(at + 22, 2) == bytes.fromhex('0022'), 'movs r2, #0: the Release side'
        assert branch_target(at + 24, read(at + 24, 4)) == action


def test_xl_dedicated_switches_never_take_the_fs7_fs8_holds(m4emu):
    code, symbols = m4emu.assemble('src/m4/long_press_xl.s', MODS, IDS, inc={
        'long_press_xl.inc': long_press.xl_long_press_inc()}, layout=pm.XL_MENU)
    machine = m4emu.M4(code, CODE)
    settings = {21: 0, IDS['long_press.fs7_hold']: 1, IDS['long_press.fs8_hold']: 1}
    seen, requests = [], []

    def get_setting(m):
        pid, output = m.reg('r0'), m.reg('r1')
        if pid not in settings:
            m.reg('r0', -1)
            return
        m.u8(output, 2)
        m.u32(output + 4, settings[pid])
        m.reg('r0', 0)

    machine.stub(pm.XL_MENU.get, get_setting)
    machine.stub(0x28d98ce4, lambda m: m.reg('r0', 0))
    machine.stub(0x28d98c0c, lambda m: m.reg('r0', 0x28470000))
    machine.stub(0x28de05ac, lambda m: m.reg('r0', 0))
    xl_commands(machine)
    xl_blocks(machine)
    machine.stub(0x28d9919c, lambda m: requests.append('tuner'))
    machine.stub(long_press.XL_HANDLER + 4, lambda m: seen.append(m.read(m.reg('r0'), 8)),
                 code=bytes.fromhex('bde8f083'))
    for switch in range(10):
        machine.u8(0x28470000 + 4 + switch * 2, 2)
    events = [(code, kind) for code in (23, 24) for kind in (1, 5, 2, 3)]
    for code, kind in events:
        machine.write(EVENT, bytes([1, code, 0, 0]) + struct.pack('<I', kind))
        machine.call(CODE + symbols['xl_hold_event'], EVENT, OBJ, 0)
    assert requests == []
    assert [(item[1], struct.unpack_from('<I', item, 4)[0]) for item in seen] == events


@pytest.mark.parametrize('physical', range(5))
@pytest.mark.parametrize('function, bank, current, expected_bank, expected', [
    (2, 0, 1, 0, 2), (3, 0, 1, 0, 0),
    (2, 0, 3, 1, 0), (3, 1, 0, 0, 3),
    (2, 1, 3, 0, 0), (3, 0, 0, 1, 3),
])
def test_xl_hold_snapshot_steps_return_through_real_snapshot_module(m4emu, physical, function, bank, current, expected_bank, expected):
    snapshot_address = 0x28e80000
    snapshot_code, snapshot_symbols = m4emu.assemble(
        more_snapshots.XL_MODULE, MODS, IDS,
        inc={'snapshots.inc': more_snapshots.snapshots_inc()}, layout=pm.XL_MENU)
    code, symbols = m4emu.assemble(
        'src/m4/long_press_xl.s', MODS, IDS,
        inc={'long_press_xl.inc': long_press.xl_long_press_inc(snapshot_address + snapshot_symbols['snaps_xl_action'])},
        layout=pm.XL_MENU)
    machine = m4emu.M4(code, CODE)
    machine.load(snapshot_address, snapshot_code)
    manager, selected = 0x28470000, []
    settings = {IDS[f'long_press.fs{physical + 1}']: physical + 2,
                IDS[f'long_press.fs{physical + 6}_function']: function, 21: 0}

    def get_setting(m):
        setting = m.reg('r0')
        if setting not in settings:
            m.reg('r0', -1)
            return
        m.u8(m.reg('r1'), 2)
        m.u32(m.reg('r1') + 4, settings[setting])
        m.reg('r0', 0)

    machine.stub(pm.XL_MENU.get, get_setting)
    machine.stub(0x28d98ce4, lambda m: m.reg('r0', 0))
    machine.stub(0x28d98c0c, lambda m: m.reg('r0', manager))
    machine.stub(0x28de05ac, lambda m: m.reg('r0', 0))
    xl_commands(machine)
    xl_blocks(machine)
    machine.stub(more_snapshots.XL.manager_get, lambda m: m.reg('r0', manager))
    def select(m):
        selected.append((m.reg('r0'), m.reg('r1')))
        m.u8(manager + more_snapshots.XL.cur, m.reg('r1'))
        m.reg('r0', 1)

    machine.stub(more_snapshots.XL.select, select)
    machine.stub(more_snapshots.XL.redraw)
    machine.stub(long_press.XL_HANDLER + 4, code=bytes.fromhex('bde8f083'))
    machine.u8(manager + 4 + physical * 2, 2)
    machine.u8(manager + more_snapshots.XL.cur, current)
    machine.u8(snapshot_address + snapshot_symbols['snaps_data'], bank)
    machine.u8(snapshot_address + snapshot_symbols['snaps_data'] + 1, 1)
    for kind in (1, 5, 2):
        machine.write(EVENT, bytes([1, 17 + physical, 0, 0]) + struct.pack('<I', kind))
        machine.call(CODE + symbols['xl_hold_event'], EVENT, OBJ, 0)
    assert selected == [(manager, expected)]
    assert machine.read(snapshot_address + snapshot_symbols['snaps_data'], 1)[0] == expected_bank


def test_xl_virtual_snapshot_actions_use_eight_or_native_snapshot_stepper(m4emu):
    code, symbols = m4emu.assemble('src/m4/long_press_xl.s', MODS, IDS, inc={
        'long_press_xl.inc': long_press.xl_long_press_inc()}, layout=pm.XL_MENU)
    machine = m4emu.M4(code, CODE)
    manager, selected = 0x28470000, []
    machine.stub(0x28d98c34, lambda m: m.reg('r0', manager))
    machine.stub(0x28de8dcc, lambda m: selected.append((m.reg('r0'), m.reg('r1'))))
    for action, current, target in ((8, 3, 0), (9, 0, 3)):
        machine.u8(manager + 0xa03, current)
        machine.call(CODE + symbols['xl_step_snapshot'], action)
        assert selected[-1] == (manager, target)

    routed_code, routed_symbols = m4emu.assemble('src/m4/long_press_xl.s', MODS, IDS, inc={
        'long_press_xl.inc': long_press.xl_long_press_inc(0x28e50001)}, layout=pm.XL_MENU)
    routed = m4emu.M4(routed_code, CODE)
    values = []
    routed.stub(0x28e50000, lambda m: values.append((m.reg('r0'), m.reg('r1'))))
    for action in (8, 9):
        routed.call(CODE + routed_symbols['xl_step_snapshot'], action)
    assert values == [(69, 8), (69, 9)]


@pytest.mark.parametrize('action,current,target', [(11, 0, 1), (11, 3, 0), (12, 0, 3), (12, 2, 1)])
def test_xl_virtual_mode_actions_wrap_through_stock_modes(m4emu, action, current, target):
    code, symbols = m4emu.assemble('src/m4/long_press_xl.s', MODS, IDS, inc={
        'long_press_xl.inc': long_press.xl_long_press_inc()}, layout=pm.XL_MENU)
    machine = m4emu.M4(code, CODE)
    wrapper = 0x28e80000
    machine.load(wrapper, bytes.fromhex('20b50d46') + pm.bl(wrapper + 4, CODE + symbols['step_mode']) + bytes.fromhex('20bd'))
    changes, writes = [], []
    machine.stub(0x28dd9300, lambda m: changes.append((m.reg('r0'), m.reg('r1'))))
    machine.stub(0x28e0690c, lambda m: m.reg('r0', 0x28470000))
    machine.stub(0x28e25d20, lambda m: writes.append((m.reg('r0'), m.reg('r1'), m.u32(m.reg('r2') + 4), m.reg('r3'))))
    machine.u8(OBJ + 0x4d, current)
    machine.call(wrapper, action, OBJ)
    assert changes == [(OBJ, target)]
    assert writes == [(0x28470000, 21, target, 6)]


def test_xl_bypass_assign_labels_cc20_to_24_as_fs9_to_13(m4emu):
    code, symbols = m4emu.assemble('src/m4/long_press_xl.s', MODS, IDS, inc={
        'long_press_xl.inc': long_press.xl_long_press_inc()}, layout=pm.XL_MENU)
    machine = m4emu.M4(code, CODE)
    buffer = 0x28710000
    for cc, label in zip(range(20, 25), (b'FS9', b'FS10', b'FS11', b'FS12', b'FS13')):
        machine.write(buffer, b'CC00\0')
        machine.call(CODE + symbols['vfs_cc_text'], cc, buffer + 2)
        assert machine.read(buffer, len(label) + 1) == label + b'\0'


@pytest.mark.firmware
def test_the_values_follow_the_stock_ones_and_the_dispatch_switches_on_value_plus_one():
    """FS3 Function's stock value strings (20-byte slots) are FS6's values from Stomp on, each at its stock value, and the
    dispatch's bytes are as expected."""
    e0 = stock_e0()
    values = long_press.FUNCTIONS[0].values
    first = e0.index(b'TAP/Tunr' + b'\0' * 12 + b'Stomp 3\0')
    stock = [e0[first + 20 * i:].split(b'\0')[0] for i in range(12)]
    assert stock[0] == b'TAP/Tunr' and stock[1:] == [b'Stomp 3'] + list(values[2:GLOBAL_EQ])
    read = reader(e0)
    assert read(long_press.SWITCH, len(long_press.SWITCH_STOCK)) == long_press.SWITCH_STOCK
    assert read(long_press.TOGGLE_EXP, len(long_press.TOGGLE_EXP_STOCK)) == long_press.TOGGLE_EXP_STOCK


def test_with_no_hold_action_every_event_reaches_the_stock_handler_unchanged(h):
    events = tap(12) + held(13) + tap(14) + [(13, 4)]
    assert h.run(*events) == (events, 0)


def test_tap_with_a_hold_action_toggles_on_the_click(h):
    h.hold_action(1, TUNER)
    assert h.run((12, PRESS)) == ([], 0)
    assert h.run((12, RELEASE)) == ([(12, RELEASE)], 0)
    assert h.run((12, CLICK)) == ([(12, PRESS), (12, RELEASE)], 0)


def test_hold_opens_the_tuner_without_toggling(h):
    h.hold_action(2, TUNER)
    assert h.run(*held(13)) == ([(13, RELEASE)], 1)
    assert [5] == [v for v, *_ in h.m.calls(GUARD) if v != GLOBAL_EQ_VIEW]


def test_hold_does_not_open_the_tuner_when_the_guard_refuses(h):
    h.hold_action(3, TUNER)
    h.view = TUNER_VIEW
    assert h.run(*held(14)) == ([(14, RELEASE)], 0)


@pytest.mark.parametrize('action, code', [(FS4, 15), (FS5, 16)])
def test_hold_presses_fs4_or_fs5(h, action, code):
    h.hold_action(1, action)
    assert h.run(*held(12)) == ([(code, PRESS), (code, RELEASE), (12, RELEASE)], 0)


def test_each_footswitch_has_its_own_hold_action(h):
    h.hold_action(1, FS4)
    h.hold_action(3, FS5)
    assert h.run(*held(13)) == (held(13), 0)
    assert h.run(*held(14)) == ([(16, PRESS), (16, RELEASE), (14, RELEASE)], 0)
    assert h.run(*held(12)) == ([(15, PRESS), (15, RELEASE), (12, RELEASE)], 0)


@pytest.mark.parametrize('n, code', [(1, 12), (2, 13), (3, 14)])
@pytest.mark.parametrize('mode', [2, 3])
def test_fs1_to_fs3_stay_stock_in_preset_and_snapshot_mode(h, mode, n, code):
    h.hold_action(n, TUNER)
    h.settings[FS_MODE] = mode
    assert h.run(*held(code), *tap(code)) == (held(code) + tap(code), 0)


@pytest.mark.parametrize('function', [1, 7, 14])
def test_fs4_that_is_not_a_stomp_stays_stock_in_snapshot_mode(h, function):
    h.hold_action(4, TUNER)
    h.settings[FS_MODE] = 3
    h.function(3, function)
    assert h.run(*held(15)) == (held(15), 0)


@pytest.mark.parametrize('function', [1, 5, 14])
def test_footswitches_that_are_not_stomps_stay_stock(h, function):
    h.hold_action(1, TUNER)
    h.function(0, function)
    assert h.run(*held(12)) == (held(12), 0)


def test_a_momentary_footswitch_stays_stock(h):
    h.hold_action(2, TUNER)
    h.momentary.add(1)
    assert h.run(*held(13)) == (held(13), 0)
    assert h.m.calls(GET_LISTS) and h.m.calls(MOMENTARY)[0][1] == 1


@pytest.mark.parametrize('model', LOOPERS)
def test_a_looper_footswitch_stays_stock(h, model):
    """The looper latches on the press and its hold (undo, clear) acts only then, so its switch keeps every event as stock."""
    h.hold_action(1, FS6)
    h.blocks(0, (1, 7))
    h.models[7] = model
    assert h.run(*held(12), *tap(12)) == (held(12) + tap(12), 0)
    assert not h.m.calls(CONTROL)


def test_a_looper_anywhere_in_the_list_counts(h):
    h.hold_action(3, TUNER)
    h.blocks(2, (1, 4), (2, 0), (1, 9))
    h.models.update({4: 100, 9: 505})
    assert h.run(*held(14)) == (held(14), 0)


@pytest.mark.parametrize('kind', [SNAPSHOT, LOOPER])
def test_a_snapshot_or_looper_command_on_prs_hld_stays_stock(h, kind):
    """Behavior Prs/Hld gives the slot a hold of stock's own (0x28dd1e18), so its switch keeps every event, with a block on it too."""
    h.hold_action(1, FS6)
    h.blocks(0, (1, 7))
    h.command(0, kind, 1)
    assert h.run(*held(12), *tap(12)) == (held(12) + tap(12), 0)
    assert not h.m.calls(CONTROL)


@pytest.mark.parametrize('kind', [SNAPSHOT, LOOPER])
def test_a_snapshot_or_looper_command_on_prs_rel_keeps_the_hold_action(h, kind):
    h.hold_action(1, TUNER)
    h.blocks(0, (1, 7))
    h.command(0, kind, 0)
    assert h.run(*held(12)) == ([(12, RELEASE)], 1)


def test_a_tap_command_stays_stock(h):
    """Tap taps on the press, as the TAP switch does, rather than on the release."""
    h.hold_action(2, TUNER)
    h.command(1, TAP_COMMAND)
    assert h.run(*held(13), *tap(13)) == (held(13) + tap(13), 0)


@pytest.mark.parametrize('kind', [1, 2, 4, 5, 6, 12])
def test_other_commands_keep_the_hold_action(h, kind):
    """They are held back with the switch's blocks; only Snpsht and Looper read the Behavior byte."""
    h.hold_action(1, TUNER)
    h.command(0, kind, 1)
    assert h.run(*held(12)) == ([(12, RELEASE)], 1)


def test_each_footswitch_reads_its_own_command_slot(h):
    h.hold_action(4, TUNER)
    h.hold_action(5, TUNER)
    h.command(3, TAP_COMMAND)
    assert h.run(*held(15)) == (held(15), 0)
    assert h.m.calls(COMMAND_TYPE)[-1][:2] == (CC, 9)
    assert h.run(*held(16)) == ([(16, RELEASE)], 1)
    assert h.m.calls(COMMAND_TYPE)[-1][:2] == (CC, 10)


def test_the_command_check_follows_the_stock_hold():
    """The getters read the slot's type at cc + 0x74 + slot and parameter p at cc + 0x81 + 7 * slot + p, and the stock hold runs
    Snpsht's or Looper's Release side when Behavior (p 1) is 1."""
    read = reader(stock_e0())
    assert read(COMMAND_CENTER, 8) == bytes.fromhex('0048 7047') + struct.pack('<I', CC), 'ldr r0, =0x281252b8; bx lr'
    assert read(COMMAND_TYPE, 8) == bytes.fromhex('0144 91f87400 7047'), 'add r1, r0; ldrb.w r0, [r1, #0x74]; bx lr'
    assert read(COMMAND_PARAM, 14) == bytes.fromhex('c1ebc101 0844 1044 90f88100 7047'), \
        'rsb r1, r1, r1, lsl #3; add r0, r1; add r0, r2; ldrb.w r0, [r0, #0x81]; bx lr'
    assert read(COMMAND_HOLD, 2) == bytes.fromhex('a71d'), 'adds r7, r4, #6: slot k + 6'
    assert branch_target(0x28dd1e22, read(0x28dd1e22, 4)) == COMMAND_TYPE
    assert read(0x28dd1e26, 2) == bytes.fromhex('0f28'), 'cmp r0, #15'
    assert read(0x28dd1e34, 2) == bytes.fromhex('1028'), 'cmp r0, #16'
    for at, action in ((0x28dd1e3e, LOOPER_ACTION), (0x28dd1f16, SNAPSHOT_ACTION)):
        assert read(at, 2) == bytes.fromhex('0122'), 'movs r2, #1: Behavior'
        assert branch_target(at + 4, read(at + 4, 4)) == COMMAND_PARAM
        assert read(at + 8, 2) == bytes.fromhex('0128'), 'cmp r0, #1: Prs/Hld'
    assert branch_target(0x28dd1e54, read(0x28dd1e54, 4)) == LOOPER_ACTION
    assert branch_target(0x28dd1f2c, read(0x28dd1f2c, 4)) == SNAPSHOT_ACTION


@pytest.mark.parametrize('model', [0, 100, 503, 506, 569, 572, 615, 618])
def test_other_blocks_keep_the_hold_action(h, model):
    h.hold_action(1, TUNER)
    h.blocks(0, (1, 7))
    h.models[7] = model
    assert h.run(*held(12)) == ([(12, RELEASE)], 1)


def test_only_block_nodes_are_looked_up_and_a_failed_lookup_is_skipped(h):
    h.hold_action(1, TUNER)
    h.blocks(0, (2, 3), (1, 5), (1, 6))
    h.info_fails.add(5)
    h.models.update({3: 504, 5: 504})
    assert h.run(*held(12)) == ([(12, RELEASE)], 1)
    assert [o[1] for o in h.order if o[0] == 'info'] == [5, 6, 5, 6], 'press and hold each walk blocks 5 and 6 only'


def test_the_list_is_walked_under_the_widget_lock_with_a_cleared_info(h):
    h.hold_action(2, TUNER)
    h.blocks(1, (1, 5), (1, 6))
    h.run((13, PRESS))
    assert h.order == [('wlock',), ('info', 5, True), ('info', 6, True), ('wunlock',)]


def test_a_footswitch_with_no_hold_action_skips_the_walk(h):
    h.blocks(0, (1, 7))
    h.models[7] = 504
    h.run(*held(12))
    assert h.order == []


@pytest.mark.parametrize('n, code', [(4, 15), (5, 16)])
@pytest.mark.parametrize('mode', [0, 1, 2, 3])
def test_external_footswitches_4_and_5_have_hold_actions_in_every_mode(h, mode, n, code):
    """Stock sends codes 15/16 to the dispatch in every footswitch mode, as FS4/FS5 keep their function in each."""
    h.hold_action(n, TUNER)
    h.settings[FS_MODE] = mode
    assert h.run(*held(code)) == ([(code, RELEASE)], 1)
    assert h.run(*tap(code)) == ([(code, RELEASE), (code, PRESS), (code, RELEASE)], 0)


def test_external_footswitch_holds_reach_virtual_footswitches(h):
    h.hold_action(5, FS6 + 4)
    h.node(2, kind=2, cc=24, block=6)
    h.bypassed[6] = 0
    assert h.hold(16) == [('get', 6), ('control', CONTROLLERS, 8, 24, OFF)]


def test_other_keys_and_sources_pass(h):
    for n in (1, 2, 3, 4, 5):
        h.hold_action(n, TUNER)
    events = held(17) + held(9) + held(11) + held(0)
    assert h.run(*events) == (events, 0)
    h.seen.clear()
    h.event(12, PRESS, source=2)
    assert h.seen == [(2, 12, PRESS)]


def test_a_hold_whose_action_went_away_gives_the_press_back(h):
    h.hold_action(1, TUNER)
    assert h.run((12, PRESS)) == ([], 0)
    h.hold_action(1, 0)
    assert h.run((12, HOLD), (12, RELEASE)) == ([(12, PRESS), (12, RELEASE), (12, RELEASE)], 0)


def test_stray_clicks_and_holds_pass(h):
    h.hold_action(1, TUNER)
    assert h.run((12, CLICK), (12, HOLD)) == ([(12, CLICK), (12, HOLD)], 0)


@pytest.mark.parametrize('bypassed, value', [(1, ON), (0, OFF)])
def test_virtual_footswitch_turns_its_blocks_to_the_opposite_of_the_first_ones_state(h, bypassed, value):
    h.hold_action(1, FS6)
    h.node(5, kind=2, cc=20, block=7)
    h.node(9, kind=2, cc=20, block=8)
    h.bypassed[7], h.bypassed[8] = bypassed, 1 - bypassed
    assert h.hold(12) == [('get', 7), ('control', CONTROLLERS, 8, 20, value)]
    assert h.seen == [(1, 12, RELEASE)]


@pytest.mark.parametrize('action, cc', [(FS6, 20), (FS6 + 1, 21), (FS6 + 4, 24)])
def test_each_virtual_footswitch_has_its_cc(h, action, cc):
    h.hold_action(2, action)
    h.node(3, kind=2, cc=cc, block=4)
    h.bypassed[4] = 1
    assert h.hold(13) == [('get', 4), ('control', CONTROLLERS, 8, cc, ON)]


def test_the_scan_skips_free_nodes_other_kinds_controllers_and_ccs(h):
    h.hold_action(1, FS6)
    h.node(0, kind=None, cc=20, block=1)
    h.node(1, kind=1, cc=20, block=2)
    h.node(2, kind=2, controller=3, cc=20, block=3)
    h.node(3, kind=2, cc=21, block=4)
    h.node(63, kind=2, cc=20, block=5)
    h.bypassed[5] = 0
    assert h.hold(12) == [('get', 5), ('control', CONTROLLERS, 8, 20, OFF)]


def test_the_scan_holds_only_the_controllers_lock_and_releases_it_before_the_calls(h):
    h.hold_action(1, FS6)
    h.node(4, kind=2, cc=20, block=9)
    h.bypassed[9] = 1
    h.hold(12)
    assert [o[0] for o in h.order] == ['wlock', 'wunlock', 'wlock', 'wunlock', 'lock', 'unlock', 'get', 'control'], \
        'the press and the hold each walk for a looper under the widget lock, released before the scan'
    assert h.order[4][1] == h.order[5][1] == CONTROLLERS + 4


def test_with_no_block_to_read_the_virtual_footswitch_alternates(h):
    h.hold_action(1, FS6)
    assert h.hold(12) == [('control', CONTROLLERS, 8, 20, ON)]
    assert h.hold(12) == [('control', CONTROLLERS, 8, 20, OFF)]
    h.node(6, kind=2, cc=20, block=11)          # assigned, but the getter does not know the block: alternate on
    assert h.hold(12) == [('get', 11), ('control', CONTROLLERS, 8, 20, ON)]
    h.bypassed[11] = 1                           # a read state wins over the alternation
    assert h.hold(12) == [('get', 11), ('control', CONTROLLERS, 8, 20, ON)]


@pytest.mark.parametrize('n, code', [(1, 12), (3, 14), (5, 16)])
def test_a_stored_value_out_of_range_reads_the_default(h, n, code):
    h.hold_action(n, 100)               # a value another build stored
    assert h.hold(code) == [('control', CONTROLLERS, 8, 20 + n - 1, ON)]


def test_an_unset_hold_reads_its_default(h):
    """A virtual setting no build has stored reads its default, so FS1..FS5 Hold start on FS6..FS10 with no first-boot write."""
    h.settings.pop(HOLD_IDS[2], None)
    assert h.hold(14) == [('control', CONTROLLERS, 8, 22, ON)]


def test_a_virtual_footswitch_on_stomp_toggles_its_cc_and_skips_the_dispatch(h):
    h.hold_action(1, FS6)
    h.virtual_function(6, STOMP)
    h.node(5, kind=2, cc=20, block=7)
    h.bypassed[7] = 1
    assert h.hold(12) == [('get', 7), ('control', CONTROLLERS, 8, 20, ON)]
    assert h.cases == []


@pytest.mark.parametrize('value', [BANK_UP, PRESET_UP, SNAPSHOT_DN, FS_MODE_UP, 10])
def test_a_virtual_footswitch_runs_its_function_as_a_press_and_release_of_the_held_footswitch(h, value):
    """The dispatch's switch, for footswitch k, with function value + 1: pressed, then released, as a stock press and release."""
    h.hold_action(2, FS6 + 2)
    h.virtual_function(8, value)
    assert h.hold(13) == []
    assert h.cases == [('switch', 1, value + 1, 1), ('switch', 1, value + 1, 0)]
    assert h.m.read(OBJ + 0x78 + 1, 1) == b'\0', 'footswitch 2 left unpressed, as its held-back press left it'
    assert h.seen == [(1, 13, RELEASE)]


@pytest.mark.parametrize('n, code', [(1, 12), (5, 16)])
def test_each_virtual_footswitch_has_its_own_function_and_runs_on_the_held_footswitch(h, n, code):
    h.hold_action(n, FS6 + 4)
    h.virtual_function(10, PRESET_UP)
    h.virtual_function(9, BANK_UP)
    h.hold(code)
    assert h.cases == [('switch', n - 1, PRESET_UP + 1, 1), ('switch', n - 1, PRESET_UP + 1, 0)]


def test_toggle_exp_switches_exp_unpressed_then_toggles_the_cc(h):
    """TogglEXP's body past its press check, unpressed so its stomp tail leaves the held footswitch's blocks alone, then CC 20 + n."""
    h.hold_action(3, FS6 + 1)
    h.virtual_function(7, TOGGLE_EXP)
    h.m.u8(OBJ + 0x78 + 2, 1)
    h.node(1, kind=2, cc=21, block=3)
    h.bypassed[3] = 0
    assert h.hold(14) == [('get', 3), ('control', CONTROLLERS, 8, 21, OFF)]
    assert h.cases == [('exp', 2, 0)]


def test_tuner_opens_the_tuner_as_a_tuner_hold_does(h):
    h.m.stub(TAP_CORE)
    h.hold_action(3, FS6 + 4)
    h.virtual_function(10, TUNER_FN)
    assert h.run(*held(14)) == ([(14, RELEASE)], 1)
    assert [5] == [v for v, *_ in h.m.calls(GUARD) if v != GLOBAL_EQ_VIEW] and not h.m.calls(TAP_CORE) and h.cases == []
    h.view = TUNER_VIEW
    assert h.run(*held(14)) == ([(14, RELEASE)], 0)


def test_a_stored_function_out_of_range_reads_stomp(h):
    h.hold_action(1, FS6)
    h.virtual_function(6, GLOBAL_EQ + 1)
    assert h.hold(12) == [('control', CONTROLLERS, 8, 20, ON)]
    assert h.cases == []


def f32(value):
    return struct.unpack('<I', struct.pack('<f', value / 127.0))[0]


@pytest.mark.parametrize('value', [127, 0, 64, 1])
def test_midi_cc_20_on_stomp_toggles_its_blocks_on_each_message_whatever_its_value(h, value):
    h.virtual_function(6, STOMP)
    h.node(5, kind=2, cc=20, block=7)
    h.bypassed[7] = 1
    assert h.midi(20, value) == [], 'no drive by the value'
    assert h.posted == [CODE + h.sym['midi_item']]
    assert h.drain() == [('get', 7), ('control', CONTROLLERS, 8, 20, ON)]
    h.bypassed[7] = 0
    h.midi(20, value)
    assert h.drain() == [('get', 7), ('control', CONTROLLERS, 8, 20, OFF)]
    assert h.cases == []


@pytest.mark.parametrize('n, cc', [(6, 20), (8, 22), (10, 24)])
def test_each_midi_cc_presses_its_virtual_footswitch_and_still_drives_its_assignments(h, n, cc):
    """A function other than Stomp runs as a press and release of footswitch k (FS6 + k on CC 20 + k), as a hold runs it."""
    for m in (6, 7, 8, 9, 10):
        h.virtual_function(m, PRESET_UP if m == n else BANK_UP)
    assert h.midi(cc, 127) == [('control', CONTROLLERS, 8, cc, ON)]
    assert h.drain() == []
    assert h.cases == [('switch', n - 6, PRESET_UP + 1, 1), ('switch', n - 6, PRESET_UP + 1, 0)]


@pytest.mark.parametrize('cc', [4, 19, 25, 31])
def test_other_ccs_only_drive_their_assignments(h, cc):
    assert h.midi(cc, 100) == [('control', CONTROLLERS, 8, cc, f32(100))]
    assert h.posted == []


def test_midi_toggl_exp_switches_exp_then_toggles_its_blocks_without_the_value(h):
    h.virtual_function(7, TOGGLE_EXP)
    h.node(1, kind=2, cc=21, block=3)
    h.bypassed[3] = 0
    assert h.midi(21, 127) == []
    assert h.drain() == [('get', 3), ('control', CONTROLLERS, 8, 21, OFF)]
    assert h.cases == [('exp', 1, 0)]


@pytest.mark.parametrize('function, drives', [(STOMP, []), (PRESET_UP, [('control', CONTROLLERS, 8, 20, ON)])])
def test_while_a_preset_loads_midi_presses_are_dropped_as_cc_49_to_53s_are(h, function, drives):
    h.virtual_function(6, function)
    h.busy = 1
    assert h.midi(20, 127) == drives
    assert h.posted == []
    assert h.drain() == [] and h.cases == []


def test_midi_presses_add_up_until_the_ui_task_runs_them(h):
    h.virtual_function(9, SNAPSHOT_DN)
    h.midi(23, 127)
    h.midi(23, 0)
    assert h.drain() == []
    assert h.cases == [('switch', 3, SNAPSHOT_DN + 1, 1), ('switch', 3, SNAPSHOT_DN + 1, 0)] * 2
    h.cases.clear()
    assert h.drain() == [] and h.cases == []


def test_a_midi_press_holds_the_listeners_lock_and_leaves_its_footswitch_as_it_was(h):
    h.virtual_function(9, FS_MODE_UP)
    h.m.u8(OBJ + 0x78 + 3, 1)
    h.midi(23, 127)
    h.drain()
    assert [o for o in h.order if o[0] in ('take', 'give')] == [('take', LISTENERS), ('give', LISTENERS)]
    assert h.cases == [('switch', 3, FS_MODE_UP + 1, 1), ('switch', 3, FS_MODE_UP + 1, 0)]
    assert h.m.read(OBJ + 0x78 + 3, 1) == b'\1', 'FS4, held down, stays pressed'


def test_midi_tuner_opens_the_tuner_and_closes_it_as_cc_68_does(h):
    h.virtual_function(10, TUNER_FN)
    h.midi(24, 127)
    h.drain()
    assert len(h.m.calls(REQUEST_TUNER)) == 1 and not h.m.calls(CLOSE_TUNER)
    h.view = TUNER_VIEW
    h.midi(24, 127)
    h.drain()
    assert not h.m.calls(REQUEST_TUNER) and len(h.m.calls(CLOSE_TUNER)) == 1
    assert h.cases == []


def test_midi_global_eq_opens_global_eq_and_goes_home_from_it(h):
    h.virtual_function(6, GLOBAL_EQ)
    h.midi(20, 127)
    h.drain()
    assert h.requests() == [('view', GLOBAL_EQ_VIEW), ('panel', 8)]
    h.view = GLOBAL_EQ_VIEW
    h.midi(20, 127)
    h.drain()
    assert h.requests() == [('view', HOME_VIEW), ('panel', 1)]


def test_the_direct_values_are_fs6_function_values():
    """long_press.inc's table: Hold value 10 + i runs FS6..FS10 Function value DIRECT_FUNCTIONS[i], the same name."""
    inc = long_press.long_press_inc()
    assert '.equ DIRECT_FIRST, 10' in inc and '.byte 4, 5, 6, 7, 8, 12' in inc
    names = long_press.FUNCTIONS[0].values
    assert [names[i] for i in (4, 5, 6, 7, 8, 12)] == list(long_press.DIRECT) == list(long_press.VALUES[10:])


def test_no_direct_value_is_stomp_or_toggl_exp():
    """direct_switch enters run_function with r1 the table address, not a virtual footswitch: only Stomp and TogglEXP read r1."""
    line = next(s for s in long_press.long_press_inc().splitlines() if s.strip().startswith('.byte'))
    table = [int(v) for v in line.split(None, 1)[1].split(',')]
    assert STOMP not in table and TOGGLE_EXP not in table
    for f in long_press.FUNCTIONS:
        assert f.values[STOMP].startswith(b'Stomp') and f.values[TOGGLE_EXP] == b'TogglEXP'
        assert not {f.values[STOMP], f.values[TOGGLE_EXP]} & set(long_press.DIRECT)


@pytest.mark.parametrize('value, function', [(DIRECT, PRESET_UP), (DIRECT + 1, PRESET_UP + 1), (DIRECT + 2, SNAPSHOT_DN - 1),
                                             (DIRECT + 3, SNAPSHOT_DN), (DIRECT + 4, FS_MODE_UP)])
@pytest.mark.parametrize('n, code', [(1, 12), (4, 15)])
def test_a_direct_value_runs_its_function_as_a_press_and_release_of_the_held_footswitch(h, value, function, n, code):
    """As a virtual footswitch on that function does, with no FS6..FS10 Function read: those stay on Stomp."""
    h.hold_action(n, value)
    assert h.hold(code) == []
    assert h.cases == [('switch', n - 1, function + 1, 1), ('switch', n - 1, function + 1, 0)]
    assert h.m.read(OBJ + 0x78 + n - 1, 1) == b'\0'
    assert h.seen == [(1, code, RELEASE)]
    assert not [v for v, *_ in h.m.calls(pm.GET_VALUE) if v in FUNCTION_IDS]


def test_a_direct_global_eq_opens_global_eq(h):
    h.hold_action(3, DIRECT + 5)
    h.node(0, kind=2, cc=22, block=4)
    assert h.run(*held(14)) == ([(14, RELEASE)], 0)
    assert h.requests() == [('view', GLOBAL_EQ_VIEW), ('panel', 8)]
    assert h.cases == [] and not h.m.calls(CONTROL)


def test_a_direct_value_keeps_the_hold_rules(h):
    """Only a stomp footswitch takes a hold, in Stomp and Scroll mode: the direct values change what a hold does, not when."""
    h.hold_action(1, DIRECT + 4)
    h.settings[FS_MODE] = 2
    assert h.run(*held(12)) == (held(12), 0)
    h.settings[FS_MODE] = 0
    h.function(0, 1)
    assert h.run(*held(12)) == (held(12), 0)
    assert h.cases == []


def test_global_eq_opens_global_eq_as_global_settings_does(h):
    """View gGlobalEQViewID, then its panel 8, as Global Settings' Global EQ item asks; no dispatch, no CC, no tuner."""
    h.hold_action(2, FS6 + 3)
    h.virtual_function(9, GLOBAL_EQ)
    h.node(0, kind=2, cc=23, block=4)
    assert h.run(*held(13)) == ([(13, RELEASE)], 0)
    assert h.requests() == [('view', GLOBAL_EQ_VIEW), ('panel', 8)]
    assert h.cases == [] and not h.m.calls(CONTROL)


@pytest.mark.parametrize('code', [12, 14, 16])
def test_in_global_eq_any_footswitch_press_goes_home_and_its_events_go_with_it(h, code):
    """As the Home key asks: view 0, then panel 1. The press, hold and release never reach the stock handler, so no block toggles
    and no tap counts; the click after the release passes, which the stock handler ignores."""
    h.view = GLOBAL_EQ_VIEW
    assert h.run(*held(code)) == ([], 0)
    assert h.requests() == [('view', HOME_VIEW), ('panel', 1)]
    h.view = HOME_VIEW
    assert h.run(*tap(code)) == (tap(code), 0), 'the next press is a normal one'


def test_global_eq_exit_holds_in_every_footswitch_mode_and_before_a_hold_action(h):
    h.settings[FS_MODE] = 3
    h.hold_action(1, TUNER)
    h.view = GLOBAL_EQ_VIEW
    assert h.run(*tap(12)) == ([(12, CLICK)], 0)
    assert h.requests() == [('view', HOME_VIEW), ('panel', 1)]


def test_outside_global_eq_presses_stay_as_they_were(h):
    h.view = TUNER_VIEW
    assert h.run(*tap(12)) == (tap(12), 0)
    assert h.requests() == []


def test_a_held_footswitchs_touch_hold_is_dropped(h):
    """Its touch hold would open "Assign block to FS?" in the Edit view, as the held-back press never cleared the touch."""
    h.hold_action(1, FS6)
    assert h.run((12, PRESS), (TOUCH1, HOLD)) == ([], 0)
    h.hold_action(2, 0)
    assert h.run((TOUCH1 + 1, PRESS), (TOUCH1 + 1, HOLD)) == ([(TOUCH1 + 1, PRESS), (TOUCH1 + 1, HOLD)], 0), 'a touch alone stays stock'


def test_a_hold_action_clears_its_touch_so_a_later_touch_hold_does_nothing(h):
    h.hold_action(3, FS6)
    h.m.u8(OBJ + TOUCHED + 2, 1)
    h.run(*held(14))
    assert h.m.read(OBJ + TOUCHED + 2, 1) == b'\0'
    h.hold_action(4, FS6)
    h.m.u8(OBJ + TOUCHED + 2, 1)
    h.run(*held(15))
    assert h.m.read(OBJ + TOUCHED + 2, 1) == b'\x01', 'FS4 has no touch'


def test_a_touch_hold_after_a_global_eq_exit_is_dropped(h):
    h.view = GLOBAL_EQ_VIEW
    assert h.run((13, PRESS), (TOUCH1 + 1, HOLD), (13, RELEASE)) == ([], 0)


def test_global_eq_leaves_the_tuner_alone(h):
    h.hold_action(1, FS6)
    h.virtual_function(6, GLOBAL_EQ)
    h.view = TUNER_VIEW
    assert h.run(*held(12)) == ([(12, RELEASE)], 0)
    assert h.requests() == []


@pytest.mark.firmware
def test_global_eq_requests_as_the_stock_global_eq_item_and_home_key_do():
    """Global Settings' Global EQ item ends with view 6 then a tail call of panel 8; the Home key with view 0 then panel 1."""
    read = reader(stock_e0())
    assert branch_target(0x28dce510, read(0x28dce510, 4)) == REQUEST_VIEW and read(0x28dce50e, 2) == bytes([GLOBAL_EQ_VIEW, 0x20])
    assert branch_target(0x28dce51c, read(0x28dce51c, 4)) == REQUEST_PANEL and read(0x28dce514, 2) == bytes([8, 0x20])
    assert branch_target(0x28dcfa1c, read(0x28dcfa1c, 4)) == REQUEST_VIEW and read(0x28dcfa1a, 2) == bytes([HOME_VIEW, 0x20])
    assert branch_target(0x28dcfa26, read(0x28dcfa26, 4)) == REQUEST_PANEL and read(0x28dcfa24, 2) == bytes([1, 0x20])


@pytest.mark.firmware
def test_the_looper_check_follows_the_stock_press():
    """The stock press clears a 0x34-byte info, looks each block up (0x28e0fe94) and, for a looper's category, tests the preset
    ID at info+1 with the 1 Switch and Shuffling Looper predicates; those take the IDs in LOOPERS."""
    read = reader(stock_e0())
    assert read(0x28dd1190, 4) == bytes.fromhex('0021 3422'), 'movs r1, #0; movs r2, #0x34'
    assert branch_target(0x28dd1196, read(0x28dd1196, 4)) == MEMSET
    assert branch_target(0x28dd11a2, read(0x28dd11a2, 4)) == BLOCK_INFO
    assert branch_target(0x28dd13b4, read(0x28dd13b4, 4)) == IS_LOOPER
    assert branch_target(0x28dd13c2, read(0x28dd13c2, 4)) == IS_SHUFFLING_LOOPER
    assert branch_target(0x28dd10e8, read(0x28dd10e8, 4)) == WIDGET_LOCK
    assert branch_target(0x28dd1110, read(0x28dd1110, 4)) == WIDGET_UNLOCK
    assert read(IS_LOOPER, 4) == bytes.fromhex('a0f5fc70'), 'sub.w r0, r0, #504'
    assert read(IS_SHUFFLING_LOOPER, 4) + read(IS_SHUFFLING_LOOPER + 8, 4) == bytes.fromhex('a0f23a23 a0f51a70'), \
        'subw r3, r0, #570; sub.w r0, r0, #616'


BUF = 0x28610000


def cc_text(h, cc):
    """The knob text after lp_cc_text runs on the stock "CC" + digits buffer, as at the three call sites."""
    h.m.write(BUF, b'CC' + str(cc).encode() + b'\0' * 7)
    h.m.call(CODE + h.sym['lp_cc_text'], cc, BUF + 2)
    return h.m.read(BUF, 9).split(b'\0')[0].decode()


@pytest.mark.parametrize('cc, text', [(20, 'FS6'), (21, 'FS7'), (22, 'FS8'), (23, 'FS9'), (24, 'FS10')])
def test_ccs_20_to_24_read_as_the_virtual_footswitches(h, cc, text):
    assert cc_text(h, cc) == text


@pytest.mark.parametrize('cc, text', [(20, 'FS9'), (21, 'FS10'), (22, 'FS11'), (23, 'FS12'), (24, 'FS13')])
def test_xl_ccs_read_as_virtual_footswitches(m4emu, cc, text):
    code, symbols = m4emu.assemble('src/m4/long_press.s', MODS, IDS,
                                   inc={'long_press.inc': long_press.long_press_inc(pm.XL_MENU)}, layout=pm.XL_MENU)
    m = m4emu.M4(code, CODE)
    m.write(BUF, b'CC' + str(cc).encode() + b'\0' * 7)
    m.call(CODE + symbols['lp_cc_text'], cc, BUF + 2)
    assert m.read(BUF, 9).split(b'\0')[0].decode() == text


@pytest.mark.parametrize('cc', [0, 4, 19, 25, 82, 127])
def test_other_ccs_keep_their_numbers(h, cc):
    assert cc_text(h, cc) == f'CC{cc}'


LABEL, NODE, MIDI_IN = 0x28dc63d0, 0x28620000, 0x28e3a0f4
MOV_R2_R5, MOV_R2_R4 = bytes.fromhex('2a46'), bytes.fromhex('2246')


def label(h, cc):
    """The label lp_label hands the knob label setter for a MIDI In node on cc, or for no node (Off) when cc is None."""
    h.m.stub(LABEL)
    h.m.log.clear()
    if cc is not None:
        h.m.u32(NODE + 0x14, cc)
    h.m.call(CODE + h.sym['lp_label'], 0, MIDI_IN, 0 if cc is None else NODE)
    [(knob, text)] = [regs[:2] for regs in h.m.calls(LABEL)]
    assert knob == 0
    return 'MIDI In' if text == MIDI_IN else h.m.read(text, 9).split(b'\0')[0].decode()


@pytest.mark.parametrize('cc', [20, 21, 22, 23, 24])
def test_the_virtual_footswitches_are_labelled_footswin(h, cc):
    assert label(h, cc) == 'FootswIn'


@pytest.mark.parametrize('cc', [None, 0, 4, 19, 25, 127])
def test_off_and_other_ccs_keep_the_midi_in_label(h, cc):
    assert label(h, cc) == 'MIDI In'


def test_each_label_entry_reads_its_callers_node(h, m4emu):
    """At the redraw's label call the MIDI In node is in r5; at the knob refresh's, in r4 (0 when MIDI In is Off)."""
    code, _ = m4emu.assemble('src/m4/long_press.s', MODS, IDS, inc={'long_press.inc': long_press.long_press_inc()})
    at = lambda name: h.sym[name] & ~1
    assert code[at('lp_label_redraw'):at('lp_label_redraw') + 2] == MOV_R2_R5
    assert code[at('lp_label_refresh'):at('lp_label_refresh') + 2] == MOV_R2_R4
    assert at('lp_label_refresh') + 2 == at('lp_label'), 'the refresh entry falls through into lp_label'


@pytest.mark.firmware
def test_build_owns_the_handler_and_hands_lp_event_the_stock_handler():
    read, on = built({'HX_LONG_PRESS': '1'})
    assert on == ['edit_keep', 'fs_xl_ids', 'hang_guard', 'led_resend', 'long_press', 'save_fix', 'splash']
    veneer = branch_target(long_press.HANDLER, read(long_press.HANDLER, 4))
    hw = struct.unpack('<4H', read(veneer, 8))
    imm = lambda a, b: ((a & 0xf) << 12) | (((a >> 10) & 1) << 11) | (((b >> 12) & 7) << 8) | (b & 0xff)
    assert (hw[0] & 0xfbf0, hw[2] & 0xfbf0, (hw[1] >> 8) & 0xf, (hw[3] >> 8) & 0xf) == (0xf240, 0xf2c0, 2, 2)
    stock = imm(hw[0], hw[1]) | imm(hw[2], hw[3]) << 16
    assert stock & 1
    assert read(stock & ~1, 4) == long_press.HANDLER_STOCK
    assert branch_target((stock & ~1) + 4, read((stock & ~1) + 4, 4)) == long_press.HANDLER + 4
    lp_event = branch_target(veneer + 8, read(veneer + 8, 4))
    assert read(lp_event, 2) == bytes.fromhex('2de9')    # push.w {r4-r8,lr}
    assert read(HOME_CTOR_CALL, 4) == pm.bl(HOME_CTOR_CALL, HOME_CTOR), 'no boot hook: unset virtual settings read their defaults'
    assert read(long_press.SWITCH, len(long_press.SWITCH_STOCK)) == long_press.SWITCH_STOCK, 'the dispatch stays stock: lp enters it'
    assert read(long_press.MIDI_IN_FIRST, 2) == bytes([20, 0x22]), 'MIDI In: the first step up from Off is FS6\'s CC 20'
    lp_midi_cc = branch_target(long_press.MIDI_DRIVE_CALL, read(long_press.MIDI_DRIVE_CALL, 4))
    assert read(lp_midi_cc, 4) == bytes.fromhex('a2f1140c'), 'the MIDI receive\'s drive goes to lp_midi_cc (sub.w r12, r2, #20)'
    for site in long_press.CC_TEXT_CALLS:
        assert read(site, 4) != pm.bl(site, long_press.ITOA), f'the CC text at {site:#x} is chained'
    for site, mov in zip((0x28dbb6c2, 0x28dbbce6), (MOV_R2_R5, MOV_R2_R4)):
        assert read(branch_target(site, read(site, 4)), 2) == mov, f'the label call at {site:#x} goes to its lp_label entry'


@pytest.mark.firmware
def test_build_serves_the_holds_and_functions_as_virtual_settings():
    e0 = built_e0({'HX_LONG_PRESS': '1'})
    for s in long_press.SETTINGS:
        assert_virtual(e0, long_press, s)


@pytest.mark.firmware
def test_without_the_flag_the_handler_stays_stock():
    read, on = built({})
    assert 'long_press' not in on
    assert read(long_press.HANDLER, 4) == long_press.HANDLER_STOCK
    assert read(long_press.HOLD_CMP, 4) == long_press.HOLD_CMP_STOCK, 'every hold stays at the stock 1 s'
    assert read(long_press.POST, 4) == long_press.POST_STOCK, 'no blink'
    assert read(long_press.MIDI_IN_FIRST, 2) == long_press.MIDI_IN_FIRST_STOCK
    assert read(long_press.MIDI_DRIVE_CALL, 4) == pm.bl(long_press.MIDI_DRIVE_CALL, long_press.CONTROL)
    for site in long_press.CC_TEXT_CALLS:
        assert read(site, 4) == pm.bl(site, long_press.ITOA)
    for site, _ in long_press.LABEL_CALLS:
        assert read(site, 4) == pm.bl(site, long_press.LABEL)


@pytest.mark.firmware
def test_builds_alongside_the_tuner_bpm_and_dsp_meter():
    _, on = built({'HX_LONG_PRESS': '1', 'HX_BPM': '1', 'HX_DSP_METER': '1', 'HX_TUNER': '1'})
    assert on == ['tuner', 'bpm', 'dsp_meter', 'edit_keep', 'fs_xl_ids', 'hang_guard', 'led_resend', 'long_press', 'save_fix', 'splash']


# Hold Time (src/m4/hold_time.inc)
HOLD_TIME_ID = IDS['long_press.hold_time']
HOLD_TIMES_US = (400000, 500000, 600000, 700000, 800000, 900000, 1000000)
STOCK_LIMIT = 0xf423f
XPSR_C, XPSR_Z = 1 << 29, 1 << 30
# The LED task's 1 ms sleep call: that task's stack is 256 bytes (docs/research/m4/tempo-and-leds.md), and Hold Time stays off it.
LED_TICK_CALL, LED_SLEEP = 0x28db7f44, 0x28e24c58


def test_hold_time_setting():
    s = long_press.HOLD_TIME
    assert long_press.SETTINGS[-1] is s and long_press.XL_SETTINGS[-1] is s, 'last, so the other settings keep their pages'
    assert (s.key, s.label, s.default, s.from_default) == ('hold_time', b'Time\nHold', 6, True)
    assert s.values == (b'0.4 s', b'0.5 s', b'0.6 s', b'0.7 s', b'0.8 s', b'0.9 s', b'1.0 s')
    assert s.values[s.default] == b'1.0 s', 'the default is the stock hold time'
    assert HOLD_TIME_ID == 0xfc and setting_ids.packing()[HOLD_TIME_ID] == (108, 20, 4)
    assert not setting_ids.virtual_problems()


def test_xl_hold_time_takes_codes_17_to_26():
    assert '.equ HOLD_FIRST_CODE, 17\n.equ HOLD_CODES, 10\n' in long_press.xl_long_press_inc()


@pytest.mark.firmware
def test_xl_build_puts_hold_time_in_its_key_task():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    load = lambda n: pa.get_entry_swapped(archive, n)
    patch = pm.Patch(load(0), MODS, IDS, load=load, layout=pm.XL_MENU)
    patch.owner = 'long_press'
    long_press.apply(patch)
    patch.finish_chains()
    module = patch.modules['src/m4/long_press_xl.s']
    assert patch.read(long_press.XL_HOLD_CMP, 4) == pm.bl(long_press.XL_HOLD_CMP, module['lp_hold_cmp'])
    assert patch.read(long_press.XL_HOLD_LIMIT, 4) == STOCK_LIMIT.to_bytes(4, 'little')


def test_hold_time_include_names_the_footswitch_codes():
    assert '.equ HOLD_FIRST_CODE, 12\n.equ HOLD_CODES, 5\n' in long_press.long_press_inc()


def hold_cmp(h, key, counter, elapsed):
    """lp_hold_cmp as the key task's loop runs it: r0 the key's counter, r7 the time since the last pass, r4 the key, r8 the stock limit
    -> (r0, whether the stock bls stays under the limit), with r1-r3 and r12 checked kept."""
    m = h.m
    regs = dict(r0=counter, r7=elapsed, r4=key, r8=STOCK_LIMIT, r1=0x11, r2=0x22, r3=0x33, r12=0x44)
    for r, v in regs.items():
        m.reg(r, v)
    m.reg('sp', 0x28f00000)
    m.reg('lr', 0x28ff0001)
    m.stray = None
    m.uc.emu_start((CODE + h.sym['lp_hold_cmp']) | 1, 0x28ff0000, count=1000)
    assert m.stray is None and m.reg('sp') == 0x28f00000
    assert [m.reg(r) for r in ('r1', 'r2', 'r3', 'r12', 'r4', 'r7', 'r8')] == [0x11, 0x22, 0x33, 0x44, key, elapsed, STOCK_LIMIT]
    from unicorn import arm_const as A
    xpsr = m.uc.reg_read(A.UC_ARM_REG_XPSR)
    return m.reg('r0'), not (xpsr & XPSR_C) or bool(xpsr & XPSR_Z)


def fires_at(h, key, step=10000):
    """The time a held key's hold fires, in 10 ms passes, as the key task counts."""
    counter = 0
    for _ in range(300):
        counter, under = hold_cmp(h, key, counter, step)
        if not under:
            return counter
    raise AssertionError('no hold in 3 s')


def set_hold_time(h, value):
    if value is None:
        h.settings.pop(HOLD_TIME_ID, None)
    else:
        h.settings[HOLD_TIME_ID] = value
    h.run((12, PRESS))


def test_before_any_press_every_hold_is_the_stock_1_s(h):
    for key in (0, 9, 12, 14, 16):
        assert fires_at(h, key) == 1000000


@pytest.mark.parametrize('value', range(7))
def test_footswitch_holds_fire_at_hold_time(h, value):
    set_hold_time(h, value)
    for key in range(12, 17):
        assert fires_at(h, key) == HOLD_TIMES_US[value], f'footswitch code {key}'


@pytest.mark.parametrize('key', [0, 5, 8, 9, 10, 11, 17])
def test_other_keys_keep_the_stock_1_s(h, key):
    set_hold_time(h, 0)
    assert fires_at(h, key) == 1000000, 'knobs, buttons and the touch caps keep the stock hold'


def test_hold_time_compares_as_the_stock_compare(h):
    set_hold_time(h, 0)
    assert hold_cmp(h, 12, 399990, 9) == (399999, True)
    assert hold_cmp(h, 12, 399990, 10) == (400000, False)
    assert hold_cmp(h, 0, 999990, 9) == (999999, True)
    assert hold_cmp(h, 0, 999990, 10) == (1000000, False)


@pytest.mark.parametrize('stored', [None, 7, 15])
def test_unset_or_out_of_range_hold_time_reads_1_s(h, stored):
    set_hold_time(h, 0)
    set_hold_time(h, stored)
    assert fires_at(h, 12) == 1000000


def test_any_footswitch_press_reads_hold_time_and_other_events_dont(h):
    h.settings[HOLD_TIME_ID] = 2
    h.run((9, PRESS), (12, RELEASE), (12, CLICK), (0, PRESS))
    assert fires_at(h, 12) == 1000000, 'only a footswitch press reads the setting'
    h.run((16, PRESS))
    assert fires_at(h, 12) == 600000, 'the external FS5\'s press too'


def test_a_press_still_reaches_the_stock_handler_after_reading_hold_time(h):
    h.settings[HOLD_TIME_ID] = 0
    assert h.run(*tap(12)) == ([(12, PRESS), (12, RELEASE), (12, CLICK)], 0)


class XlHolds:
    """long_press_xl.s under the emulator, its Holds Off: xl_hold_event fed key events, and its lp_hold_cmp."""

    def __init__(self, m4emu):
        code, self.sym = m4emu.assemble('src/m4/long_press_xl.s', MODS, IDS, inc={
            'long_press_xl.inc': long_press.xl_long_press_inc()}, layout=pm.XL_MENU)
        self.m = m4emu.M4(code, CODE)
        hold_ids = [IDS[f'long_press.fs{n}'] for n in range(1, 6)] + [IDS[f'long_press.fs{n}_hold'] for n in (6, 7, 8)]
        self.settings, self.seen = {21: 0, **{pid: 0 for pid in hold_ids}}, []
        self.m.stub(pm.XL_MENU.get, self._get)
        self.m.stub(0x28d98ce4, lambda m: m.reg('r0', 0))
        self.m.stub(long_press.XL_HANDLER + 4, lambda m: self.seen.append(m.read(m.reg('r0'), 2)), code=bytes.fromhex('bde8f083'))

    def _get(self, m):
        pid, output = m.reg('r0'), m.reg('r1')
        if pid not in self.settings:
            m.reg('r0', -1)
            return
        m.u8(output, 2)
        m.u32(output + 4, self.settings[pid])
        m.reg('r0', 0)

    def event(self, code, kind):
        self.m.write(EVENT, bytes([1, code, 0, 0]) + struct.pack('<I', kind))
        self.m.call(CODE + self.sym['xl_hold_event'], EVENT, OBJ, 0)


def test_xl_footswitch_holds_follow_hold_time_from_a_press_through_xl_hold_event(m4emu):
    xl = XlHolds(m4emu)
    assert all(fires_at(xl, key) == 1000000 for key in (9, 17, 26)), 'stock before any press'
    xl.settings[HOLD_TIME_ID] = 1
    for code, kind in ((9, PRESS), (12, PRESS), (17, RELEASE), (17, CLICK), (17, HOLD)):
        xl.event(code, kind)
    assert fires_at(xl, 17) == 1000000, 'a touch, an HX Stomp code, and footswitch events but the press read nothing'
    xl.event(26, PRESS)
    for key in range(17, 27):
        assert fires_at(xl, key) == 500000, f'footswitch code {key}'
    for key in (0, 9, 11, 12, 16, 27):
        assert fires_at(xl, key) == 1000000, f'code {key} keeps the stock 1 s'
    xl.settings[HOLD_TIME_ID] = 0
    xl.event(17, PRESS)
    assert fires_at(xl, 20) == 400000
    assert [bytes(s) for s in xl.seen if s[1] == 17][-1] == bytes([1, 17]), 'the press still reaches the stock handler'


@pytest.mark.firmware
def test_build_puts_hold_time_in_the_key_task_and_leaves_the_led_tick_stock():
    read, _ = built({'HX_LONG_PRESS': '1'})
    target = branch_target(long_press.HOLD_CMP, read(long_press.HOLD_CMP, 4))
    assert read(target, 2) == bytes.fromhex('3844'), 'lp_hold_cmp starts with the add it replaces'
    assert read(long_press.HOLD_LIMIT, 4) == STOCK_LIMIT.to_bytes(4, 'little'), 'the stock limit stays for the other keys'
    assert read(LED_TICK_CALL, 4) == pm.bl(LED_TICK_CALL, LED_SLEEP), 'nothing of long_press runs in the LED task'


# The blink after a hold action (src/m4/hold_blink.inc)
LED_MODES, LED_HALVES = 0x281f35f8, 0x281f3608
LED_MODE_SET, LED_PERIOD_SET, CLOCK = 0x28db8260, 0x28db8138, 0x28da6458
BLINK_HALF, BLINK_US, TICK_US = 120, 600000, 10000
POSTED = 0x28610000                 # an event as the post hands it on: class byte first
OWN_HALF = 250                      # a half-period the ring had before, which the blink gives back


class Blink:
    """lp_event's hold actions and lp_blink_post under the ring driver: its mode and half-period stores, its setters as stock's,
    the µs clock."""

    def __init__(self, h):
        self.h, self.m, self.now = h, h.m, 0
        self.m.stub(CLOCK, lambda m: m.reg('r0', self.now))
        self.m.stub(LED_MODE_SET, lambda m: m.u8(LED_MODES + m.reg('r0'), m.reg('r1')))
        self.m.stub(LED_PERIOD_SET, lambda m: m.u32(LED_HALVES + 4 * m.reg('r0'), max(m.reg('r1') // 2, 1)))
        for k in range(3):
            self.ring(k, 1)

    def ring(self, k, mode, half=OWN_HALF):
        self.m.u8(LED_MODES + k, mode)
        self.m.u32(LED_HALVES + 4 * k, half)

    def mode(self, k):
        return self.m.read(LED_MODES + k, 1)[0]

    def half(self, k):
        return self.m.u32(LED_HALVES + 4 * k)

    def state(self):
        return self.m.read(CODE + self.h.sym['blink_data'], 1)[0]

    def setter_calls(self):
        return [(('mode' if at == LED_MODE_SET else 'period'), regs[0], regs[1]) for at, regs in self.m.log
                if at in (LED_MODE_SET, LED_PERIOD_SET)]

    def hold(self, code):
        self.h.run(*held(code))

    def post(self, at_us, cls=3):
        """lp_blink_post after the post hands on an event of class cls (3 the 100 Hz tick) at at_us."""
        self.now = at_us
        self.m.write(POSTED, bytes([cls, 0, 0, 0, 0, 0, 0, 0]))
        self.m.call(CODE + self.h.sym['lp_blink_post'], POSTED)

    def ticks(self, start_us, end_us, every=TICK_US):
        """Ticks from start_us to end_us -> the time of the first one that ended the blink, or None."""
        for t in range(start_us, end_us + 1, every):
            self.post(t)
            if self.mode(self.led) != 2:
                return t
        return None


@pytest.fixture
def b(h):
    return Blink(h)


def blink_on(b, n=2, action=FS6, function=STOMP, at_us=0):
    """FS n held at at_us, its Hold an action that lands; b.led its ring."""
    b.h.hold_action(n, action)
    if function is not None:
        b.h.virtual_function(6 + action - FS6, function)
    b.led, b.now = n - 1, at_us
    b.hold(11 + n)


def test_the_tick_that_ends_a_blink_is_the_key_loops_100_hz_one():
    """The stock key loop queues a class-3 event, then sleeps 10 ms, every pass: the build checks those bytes (BLINK_CHECKS)."""
    site, stock, _ = long_press.BLINK_CHECKS[0]
    code = bytes.fromhex(stock)
    assert site == 0x28db8e74
    assert code[2:4] == bytes.fromhex('0323'), 'movs r3, #3: the class'
    assert code[8:12] == pm.bl(site + 8, 0x28db88fc), 'bl the key queue\'s put'
    assert code[12:16] == bytes.fromhex('42f21070') and TICK_US == 10000, 'movw r0, #10000: the µs it then sleeps'
    assert code[16:20] == pm.bl(site + 16, 0x28e24c58), 'bl the sleep'


@pytest.mark.parametrize('action, function', [(FS6, STOMP), (FS6 + 4, BANK_UP), (FS6, GLOBAL_EQ), (FS4, None), (FS5, None)])
def test_a_hold_action_that_lands_puts_the_held_rings_on_the_blink_mode(b, action, function):
    blink_on(b, 2, action, function)
    assert b.setter_calls() == [('period', 1, 2 * BLINK_HALF), ('mode', 1, 2)], 'the period first, while the ring is still lit'
    assert b.mode(1) == 2 and b.half(1) == BLINK_HALF and b.state() == 1
    assert b.mode(0) == 1 and b.mode(2) == 1 and b.half(0) == OWN_HALF, 'only that ring'


@pytest.mark.parametrize('value', range(DIRECT, DIRECT + 6))
def test_a_direct_value_that_lands_blinks_its_switch(b, value):
    b.h.hold_action(3, value)
    b.led = 2
    b.hold(14)
    assert b.mode(2) == 2 and b.state() == 1


@pytest.mark.parametrize('action, function', [(TUNER, None), (FS6, TUNER_FN), (0, None)])
def test_no_blink_for_the_tuner_or_a_switch_with_no_action(b, action, function):
    b.h.hold_action(1, action)
    if function is not None:
        b.h.virtual_function(6, function)
    b.hold(12)
    assert b.setter_calls() == [] and b.mode(0) == 1 and b.state() == 0


def test_no_blink_where_the_hold_stays_stock(b):
    b.h.hold_action(1, FS6)
    b.h.momentary.add(0)
    b.hold(12)
    assert b.setter_calls() == [] and b.state() == 0


@pytest.mark.parametrize('mode', [0, 2])
def test_a_ring_that_is_off_or_already_blinking_does_not_blink(b, mode):
    b.ring(0, mode)
    b.h.hold_action(1, FS6)
    b.h.virtual_function(6, STOMP)
    b.hold(12)
    assert b.setter_calls() == [] and b.mode(0) == mode and b.half(0) == OWN_HALF and b.state() == 0


@pytest.mark.parametrize('k', [3, 4])
def test_the_external_footswitches_have_no_ring_to_blink(b, k):
    b.h.hold_action(k + 1, FS6)
    b.h.virtual_function(6, STOMP)
    b.hold(12 + k)
    assert b.setter_calls() == [] and b.state() == 0


def test_the_100_hz_ticks_end_it_at_600_ms_lit_with_its_half_period_back(b):
    blink_on(b)
    b.m.log.clear()
    assert b.ticks(TICK_US, BLINK_US + TICK_US) == BLINK_US, 'the first tick at 600 ms'
    assert b.setter_calls() == [('mode', 1, 1)], 'lit again: the stock setter sends the ring\'s own colour'
    assert b.half(1) == OWN_HALF and b.state() == 0


@pytest.mark.parametrize('cls', [1, 2, 6])
def test_with_no_ticks_the_next_event_of_any_class_ends_it(b, cls):
    blink_on(b)
    b.post(BLINK_US - 1, cls)
    assert b.mode(1) == 2, 'not before 600 ms'
    b.post(2000000, cls)
    assert b.mode(1) == 1 and b.half(1) == OWN_HALF and b.state() == 0


def test_the_end_counts_from_the_start_across_the_clocks_wrap(b):
    b.now = 0xfffff000
    b.h.hold_action(2, FS6)
    b.h.virtual_function(7, STOMP)
    b.led = 1
    b.h.run(*held(13))
    b.post((0xfffff000 + BLINK_US - 1) & 0xffffffff)
    assert b.mode(1) == 2
    b.post((0xfffff000 + BLINK_US) & 0xffffffff)
    assert b.mode(1) == 1


def test_ticks_with_no_blink_touch_nothing(b):
    b.m.log.clear()
    for t in range(0, 1000000, TICK_US):
        b.post(t)
    assert b.setter_calls() == [] and b.m.calls(CLOCK) == [], 'no blink: not even the clock'


def test_a_second_hold_gives_the_first_ring_back_then_blinks_its_own(b):
    blink_on(b, 1)
    b.post(200000)
    b.m.log.clear()
    blink_on(b, 3, at_us=200000)
    assert b.setter_calls() == [('mode', 0, 1), ('period', 2, 2 * BLINK_HALF), ('mode', 2, 2)]
    assert b.mode(0) == 1 and b.half(0) == OWN_HALF and b.mode(2) == 2
    assert b.ticks(200000 + TICK_US, 200000 + BLINK_US + TICK_US) == 200000 + BLINK_US
    assert b.mode(2) == 1 and b.half(2) == OWN_HALF and b.mode(0) == 1


def test_a_second_hold_of_the_same_switch_starts_it_again(b):
    blink_on(b, 2)
    b.post(300000)
    blink_on(b, 2, at_us=300000)
    assert b.mode(1) == 2 and b.half(1) == BLINK_HALF
    b.post(300000 + BLINK_US - TICK_US)
    assert b.mode(1) == 2
    b.post(300000 + BLINK_US)
    assert b.mode(1) == 1 and b.half(1) == OWN_HALF, 'the half-period it had before the first blink'


@pytest.mark.parametrize('mode', [0, 1])
def test_a_preset_change_mid_blink_stands(b, mode):
    blink_on(b)
    b.m.u8(LED_MODES + 1, mode)         # stock's mode setter, for the new preset
    b.m.log.clear()
    b.post(BLINK_US)
    assert b.setter_calls() == [] and b.mode(1) == mode, 'no write over the new preset\'s ring'
    assert b.half(1) == OWN_HALF and b.state() == 0


def test_a_half_period_stock_code_set_mid_blink_stands(b):
    blink_on(b)
    b.m.u32(LED_HALVES + 4, 75)
    b.post(BLINK_US)
    assert b.mode(1) == 1 and b.half(1) == 75


def test_a_blink_another_task_is_starting_or_ending_is_left_alone(b):
    blink_on(b)
    b.m.u8(CODE + b.h.sym['blink_data'], 2)    # busy: another task's post took it
    b.m.log.clear()
    b.post(BLINK_US)
    assert b.setter_calls() == [] and b.mode(1) == 2
    b.h.hold_action(1, FS6)
    b.h.virtual_function(6, STOMP)
    b.hold(12)
    assert b.setter_calls() == [] and b.mode(0) == 1, 'no new blink while another task has it; nothing waits'


@pytest.mark.firmware
def test_build_hangs_the_blinks_end_on_the_post_and_leaves_the_led_tick_stock(monkeypatch):
    seen, modules = {}, {}
    real_finish, real_module = pm.Patch.finish_chains, pm.Patch.module

    def finish(self):
        seen.update({site: [list(x) if isinstance(x, list) else x for x in c] for site, c in self.chains.items()})
        return real_finish(self)

    def module(self, path, inc=None):
        modules[path] = real_module(self, path, inc)
        return modules[path]
    monkeypatch.setattr(pm.Patch, 'finish_chains', finish)
    monkeypatch.setattr(pm.Patch, 'module', module)
    new, _ = menu_entry0(stock_e0(), MODS, {'HX_LONG_PRESS': '1', 'HX_FOOTSWITCH_VIEW': '1'}, IDS)
    kind, stock, before, after, owners = seen[long_press.POST]
    assert (kind, stock) == ('entry', long_press.POST_STOCK)
    assert after == [modules[long_press.MODULE]['lp_blink_post']] and 'long_press' in owners and 'footswitch_view' in owners
    read = reader(new)
    assert read(LED_TICK_CALL, 4) == pm.bl(LED_TICK_CALL, LED_SLEEP), 'nothing of the blink runs in the LED task'
    stock_read = reader(stock_e0())
    for site, code, what in long_press.BLINK_CHECKS:
        assert stock_read(site, len(bytes.fromhex(code))) == bytes.fromhex(code), what

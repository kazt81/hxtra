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
STOCK_TOGGLE, LED_REFRESH, HOME_GET, LAYOUT, HOME = 0x28dd10c0, 0x28dd0b3c, 0x28d960f4, 0x28dc87cc, 0x28470000
BANK_NEXT = 9
FIRST_NODE, LOOPER_FIRST, CUSTOM_RING, CUSTOM_LABEL = 0x28dd71e4, 0x28dd7270, 0x28dd81ec, 0x28dd7fc0
CATEGORY, RING_COLOUR, NAME_COPY = 0x28e0f0ec, 0x28db7e1c, 0x28e0ee1c
PARAMETER_NAME, SETTING_NAME, MEMCPY = 0x28e11338, 0x28d976c8, 0x28e24c78
STOCK_NODE, COLOURS = 0x28640000, 0x28650000
MANAGER_GET, MANAGER, SNAPSHOT_EDITS = 0x28d960a4, 0x28660000, 73     # the snapshot manager: records at +0xc, 0x260 each
FILL, TEXT, REDRAW, FB = 0x100017e8, 0x28db7aa4, 0x28db8508, 0x28660000
COMMAND_CENTER, COMMAND_TYPE, COMMAND_PARAM, CC = 0x28d96094, 0x28de6634, 0x28de671c, 0x281252b8
TAP_COMMAND, SNAPSHOT, LOOPER = 9, 15, 16
COMMAND_HOLD = 0x28dd1e18           # the stock hold's Command Center check, footswitch function 2's row
SNAPSHOT_ACTION, LOOPER_ACTION = 0x28de59a8, 0x28de5a24
UI_BUSY, CRIT_ENTER, CRIT_EXIT, POST = 0x28d95fbc, 0x28e24a90, 0x28e249a8, 0x28d96800
LISTENERS, LOCK_TAKE, LOCK_GIVE, CLOSE_TUNER = 0x281f5d8c, 0x28e249a0, 0x28e24a30, 0x28d965d8
CRIT_STATE = 0x5a


def lp_inc(snap_banks=True):
    """long_press.inc as tools/features/long_press.py writes it, with More snapshots in the build or not."""
    return {'long_press.inc': long_press.long_press_inc(snap_banks)}


class Handler:
    """lp_event in unicorn: what reaches the stock handler, and the tuner requests."""

    def __init__(self, m4emu, snap_banks=True):
        code, self.sym = m4emu.assemble('src/m4/long_press.s', MODS, IDS, inc=lp_inc(snap_banks))
        self.m = m4emu.M4(code, CODE)
        self.snap_calls = []
        self.m.stub(long_press.CC_HANDLER, lambda m: self.snap_calls.append((m.reg('r0'), m.reg('r1'))))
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
        self.lists = {8: []}                            # controller -> its assigned nodes, head first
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
        for fn in (STOCK_TOGGLE, LED_REFRESH, LAYOUT):
            self.m.stub(fn)
        self.m.stub(HOME_GET, lambda m: m.reg('r0', HOME))
        self.m.stub(FIRST_NODE, lambda m: m.reg('r0', STOCK_NODE + m.reg('r1')))
        for fn in (LOOPER_FIRST, CUSTOM_LABEL):
            self.m.stub(fn, lambda m: m.reg('r0', 0x70 + m.reg('r1')))
        self.m.stub(CUSTOM_RING, lambda m: m.reg('r0', 0x800000 + m.reg('r1')))
        self.categories = {}                            # block -> category
        self.m.stub(CATEGORY, self._category)
        self.m.stub(RING_COLOUR, lambda m: (self.order.append(('colour', m.reg('r0'), m.reg('r1'))),
                                            m.write(COLOURS, bytes([m.reg('r0'), m.reg('r1'), 0x5a])), m.reg('r0', COLOURS)))
        self.m.stub(NAME_COPY, self._name)
        self.parameters = {}                            # (block, the parameter's three fields) -> its name
        self.m.stub(PARAMETER_NAME, self._parameter_name)
        self.m.stub(SETTING_NAME, lambda m: (m.write(m.reg('r1'), f'SETTING {m.reg("r0")}'.encode() + b'\0'), m.reg('r0', 0)))
        self.m.stub(MEMCPY, lambda m: m.write(m.reg('r0'), m.read(m.reg('r1'), m.reg('r2'))))
        self.m.stub(MANAGER_GET, lambda m: m.reg('r0', MANAGER))
        self.drawn = []                                 # ('fill', x, y, w, h, colour) and ('text', letter, x, y, font, colour)
        self.m.stub(FILL, lambda m: self.drawn.append(('fill', m.reg('r1'), m.reg('r2'), m.reg('r3'), *m.stack_args(3))))
        self.m.stub(TEXT, lambda m: self.drawn.append(('text', m.read(m.reg('r1'), m.reg('r2')).decode(), m.reg('r3'),
                                                       *m.stack_args(5))))
        self.m.stub(REDRAW)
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

    def _category(self, m):
        assert (m.reg('r0'), m.reg('r2')) == (TONE, 1)
        m.u8(m.reg('r3'), self.categories.get(m.reg('r1'), 0))

    def _parameter_name(self, m):
        """0x28e11338(tone, block, &parameter, &out, 0, 0): the parameter's name at +0x14, as the stock Controller Assign reads it."""
        assert m.reg('r0') == TONE and list(m.stack_args(2)) == [0, 0]
        at = m.reg('r2')
        key = (m.reg('r1'), *struct.unpack('<IIB', m.read(at, 9)))
        if key not in self.parameters:
            m.reg('r0', -1)
            return
        m.write(at + 0x14, self.parameters[key].encode() + b'\0')
        m.reg('r0', 0)

    def _name(self, m):
        """The browser entry's name: the info's +0xc is where _block_info put the block's model ID."""
        entry, out, size = m.reg('r0'), m.reg('r1'), m.reg('r2')
        assert size == 0x11
        model = struct.unpack('<H', m.read(entry - 0xc + 1, 2))[0]
        m.write(out, f'MODEL {model}'.encode() + b'\0')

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

    def node(self, i, kind=None, controller=8, cc=0, block=0, parameter=(0, 0, 0)):
        """Controller node i: free (kind None), or an assignment to controller (8 MIDI CC) at cc: kind 2 block's bypass, 0 a parameter
        of block (parameter: the node's +0x30, +0x34 and +0x38), 1 a setting (its ID at +0x30). An assignment goes to the head of its
        controller's list, as the stock links one."""
        at = CONTROLLERS + 0xac + 0x48 * i
        self.m.u8(at + 0x44, 0x40 if kind is None else 0)
        self.m.u8(at + 0x28, kind or 0)
        self.m.u8(at + 0x10, controller)
        self.m.u32(at + 0x14, cc)
        self.m.u32(at + 0x2c, block)
        self.m.u32(at + 0x30, parameter[0])
        self.m.u32(at + 0x34, parameter[1])
        self.m.u8(at + 0x38, parameter[2])
        for nodes in self.lists.values():
            if i in nodes:
                nodes.remove(i)
        if kind is not None:
            self.lists.setdefault(controller, []).insert(0, i)
        for c, nodes in self.lists.items():
            head = CONTROLLERS + 8 * c + 0xc
            chain = [head] + [CONTROLLERS + 0xac + 0x48 * n for n in nodes] + [head]
            for a, b in zip(chain, chain[1:]):
                self.m.u32(a, b)
                self.m.u32(b + 4, a)

    def entries(self, current, records):
        """The snapshot manager on snapshot current, records[i] snapshot i's controller entries: (node index, lit), 7 bytes each."""
        count = max(len(r) for r in records)
        self.m.u8(MANAGER + 0x741, count)
        self.m.u8(MANAGER + 0x743, current)
        for i, record in enumerate(records):
            for j, (node, lit) in enumerate(record):
                self.m.write(MANAGER + 0xc + 0x260 * i + 0x28 + 7 * j, bytes([node, 0, 0, 0, 0, 0, lit]))

    def entry_lit(self, i, j):
        return self.m.read(MANAGER + 0xc + 0x260 * i + 0x28 + 7 * j + 6, 1)[0]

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
        assert (s.key, s.label, s.default) == (f'fs{n}', f'Function\nFS{n} Hold'.encode(), n + 3), 'FS1..FS5 Hold default to VFS1..VFS5'
        assert s.values == (b'Off', b'Tuner', b'FS4', b'FS5', b'VFS1', b'VFS2', b'VFS3', b'VFS4', b'VFS5', b'FlexBnk>',
                            b'PresetUp', b'PresetDn', b'SnpshtUp', b'SnpshtDn', b'FS Mode>', b'GlobalEQ'), \
            'values only ever added at the end: a unit keeps the number'
        assert s.max == 15, 'the fields in container 108 are 4 bits'
        assert all(len(v) <= 8 for v in s.values)
    assert HOLD_IDS == [0xd2, 0xd3, 0xd4, 0xd5, 0xd6], 'a unit keeps a setting\'s value by ID: never move it once a build has used it'
    assert long_press.FLAG == 'HX_LONG_PRESS' and long_press.VIRTUAL_CC == 20


def test_function_settings():
    """VFS1..VFS5 Function: FS3..FS5 Function's values with Tuner for TAP/Tunr, Stomp Vn for this virtual footswitch."""
    assert long_press.SETTINGS[5:10] == long_press.FUNCTIONS
    for n, s in zip((6, 7, 8, 9, 10), long_press.FUNCTIONS):
        assert (s.key, s.label, s.default) == (f'fs{n}_function', f'Function\nVFS{n - 5}'.encode(), STOMP)
        assert s.values == (b'Tuner', f'Stomp V{n - 5}'.encode(), b'Bank Up', b'Bank Dn', b'PresetUp', b'PresetDn', b'SnpshtUp',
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
    machine.stub(0x28d98c14, lambda m: m.reg('r0', 0))
    machine.stub(0x28de05ac, lambda m: m.reg('r0', 0))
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


@pytest.mark.parametrize('fs, switch, slot', [(1, 0, 0), (6, 5, 5), (7, 8, 6), (8, 9, 7)])
def test_xl_hold_to_tuner_withholds_the_press_and_releases_stock(m4emu, fs, switch, slot):
    code, symbols = m4emu.assemble('src/m4/long_press_xl.s', MODS, IDS, inc={
        'long_press_xl.inc': long_press.xl_long_press_inc()}, layout=pm.XL_MENU)
    machine = m4emu.M4(code, CODE)
    hold_id = IDS[f'long_press.fs{fs}_hold' if fs > 5 else f'long_press.fs{fs}']
    settings = {21: 0, hold_id: 1}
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
    machine.stub(0x28d98c14, lambda m: m.reg('r0', 0))
    machine.stub(0x28de05ac, lambda m: (slots.append(m.reg('r1')), m.reg('r0', 0)))
    machine.stub(0x28d9919c, lambda m: requests.append('tuner'))
    machine.stub(long_press.XL_HANDLER + 4, lambda m: seen.append(m.read(m.reg('r0'), 8)),
                 code=bytes.fromhex('bde8f083'))
    machine.write(XL_SWITCH_SLOTS, bytes([0, 1, 2, 3, 4, 5, 0xff, 0xff, 6, 7]))
    machine.u8(0x28470000 + 4 + switch * 2, 2)

    for kind in (1, 5, 2):
        machine.write(EVENT, bytes([1, 17 + switch, 0, 0]) + struct.pack('<I', kind))
        machine.call(CODE + symbols['xl_hold_event'], EVENT, OBJ, 0)
    assert requests == ['tuner']
    assert set(slots) == {slot}
    assert [(item[1], struct.unpack_from('<I', item, 4)[0]) for item in seen] == [(17 + switch, 2)]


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
    machine.stub(0x28d98c14, lambda m: m.reg('r0', 0))
    machine.stub(0x28de05ac, lambda m: m.reg('r0', 0))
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
    machine.stub(0x28d98c14, lambda m: m.reg('r0', 0))
    machine.stub(0x28de05ac, lambda m: m.reg('r0', 0))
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


@pytest.mark.parametrize('cc', [82, 86, 91, 92, 101])
@pytest.mark.parametrize('value', [127, 0])
def test_midi_cc_82_to_101_toggle_the_banks_blocks_on_each_message_whatever_its_value(h, cc, value):
    """The banks' FS6..FS15 and VFS6..VFS15 are always Stomp: a message is a press, as on CC 20..24, in whatever bank shows."""
    h.node(5, kind=2, cc=cc, block=7)
    h.bypassed[7] = 1
    assert h.midi(cc, value) == [], 'no drive by the value'
    assert h.posted == [CODE + h.sym['midi_item']]
    assert h.drain() == [('get', 7), ('control', CONTROLLERS, 8, cc, ON)]
    h.bypassed[7] = 0
    h.midi(cc, value)
    assert h.drain() == [('get', 7), ('control', CONTROLLERS, 8, cc, OFF)]
    assert h.cases == []


def test_midi_presses_on_a_banks_cc_add_up_and_hold_the_listeners_lock(h):
    h.node(5, kind=2, cc=87, block=7)
    h.bypassed[7] = 1
    h.midi(87, 127)
    h.midi(87, 0)
    assert h.drain() == [('get', 7), ('control', CONTROLLERS, 8, 87, ON)] * 2, '127 then 0: two presses'
    assert [o for o in h.order if o[0] in ('take', 'give')] == [('take', LISTENERS), ('give', LISTENERS)] * 2
    assert h.drain() == []


@pytest.mark.parametrize('cc', [77, 81, 102, 127])
def test_ccs_beside_the_banks_only_drive_their_assignments(h, cc):
    assert h.midi(cc, 100) == [('control', CONTROLLERS, 8, cc, f32(100))]
    assert h.posted == []


def test_while_a_preset_loads_a_banks_midi_press_is_dropped(h):
    h.node(5, kind=2, cc=82, block=7)
    h.busy = 1
    assert h.midi(82, 127) == []
    assert h.posted == [] and h.drain() == []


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


@pytest.mark.parametrize('cc, text', [(20, 'VFS1'), (21, 'VFS2'), (22, 'VFS3'), (23, 'VFS4'), (24, 'VFS5')])
def test_ccs_20_to_24_read_as_the_virtual_footswitches(h, cc, text):
    assert cc_text(h, cc) == text


@pytest.mark.parametrize('cc', [0, 4, 19, 25, 102, 127])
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
    code, _ = m4emu.assemble('src/m4/long_press.s', MODS, IDS, inc=lp_inc())
    at = lambda name: h.sym[name] & ~1
    assert code[at('lp_label_redraw'):at('lp_label_redraw') + 2] == MOV_R2_R5
    assert code[at('lp_label_refresh'):at('lp_label_refresh') + 2] == MOV_R2_R4
    assert at('lp_label_refresh') + 2 == at('lp_label'), 'the refresh entry falls through into lp_label'


def live_bank(h):
    return h.m.read(CODE + h.sym['bank'], 1)[0]


def set_bank(h, b):
    h.m.u8(CODE + h.sym['bank'], b)


def use_banks(h, *bs):
    """The preset assigns a block's bypass to FS(5b+1) (CC 82 + 10(b - 1)) of each bank b in bs, so FlexBnk> visits them."""
    for i, b in enumerate(bs):
        h.node(10 + i, kind=2, cc=long_press.BANK_CC + 10 * (b - 1), block=20 + i)


def stomp(h, k, pressed):
    """The dispatch's Stomp tail call for footswitch k, as a press (pressed 1) or a momentary release (0) reaches it -> the stock
    toggle calls (object, k) and the (CC, value) sent."""
    h.m.u8(OBJ + 0x78 + k, pressed)
    h.order.clear()
    h.m.log.clear()
    h.m.call(CODE + h.sym['lp_stomp'], OBJ, k)
    return [regs[:2] for regs in h.m.calls(STOCK_TOGGLE)], [o[3:] for o in h.order if o[0] == 'control']


def tick(h):
    """lp_tick after a footswitch tick -> the ring refreshes (object, full) and the Home layouts (view, 0) it ran."""
    h.m.log.clear()
    h.m.call(CODE + h.sym['lp_tick'], 0, OBJ)
    return [regs[:2] for regs in h.m.calls(LED_REFRESH)], [regs[:2] for regs in h.m.calls(LAYOUT)]


def cc71(h, m4emu, value):
    """lp_cc71 in place of MIDI CC 71's VIEW_IS(5), the value in r4 -> (r0, r4) it hands back: r4 is the caller's value, which it
    may set to 0 (Stomp mode), so m4emu.M4.call's check of the callee-saved registers does not apply."""
    m = h.m
    m.reg('r0', 5)
    m.reg('r4', value)
    m.reg('sp', m4emu.STACK_TOP)
    m.reg('lr', m4emu.RETURN | 1)
    m.uc.emu_start((CODE + h.sym['lp_cc71']) | 1, m4emu.RETURN, count=m4emu.STEPS)
    assert m.reg('pc') == m4emu.RETURN and m.reg('sp') == m4emu.STACK_TOP
    return m.reg('r0'), m.reg('r4')


def test_stomp_banks_have_no_setting_and_two_banks_past_a():
    assert long_press.SETTINGS == long_press.HOLDS + long_press.FUNCTIONS + (long_press.HOLD_TIME,)
    assert not any(name.startswith('long_press.bank') for name in IDS)
    assert long_press.BANK_CC == 82 and long_press.BANK_CC + 10 * 2 - 1 == 101, 'banks B..C on CC 82..101, short of 120..127'


def test_with_nothing_on_the_banks_a_stomp_press_and_a_momentary_release_reach_the_stock_toggle(h):
    for pressed in (1, 0):
        assert stomp(h, 1, pressed) == ([(OBJ, 1)], [])


@pytest.mark.parametrize('bank, k, cc', [(1, 0, 82), (1, 4, 86), (2, 0, 92), (2, 4, 96)])
def test_in_a_later_bank_a_stomp_press_toggles_that_banks_fs(h, bank, k, cc):
    set_bank(h, bank)
    assert stomp(h, k, 1) == ([], [(cc, ON)])


def test_in_a_later_bank_a_momentary_release_does_nothing(h):
    set_bank(h, 1)
    stomp(h, 0, 1)
    assert stomp(h, 0, 0) == ([], [])


def test_a_momentary_release_follows_the_bank_its_press_acted_in(h):
    set_bank(h, 1)
    stomp(h, 0, 1)
    set_bank(h, 0)
    assert stomp(h, 0, 0) == ([], []), 'pressed in bank B: no stock release in bank A'
    stomp(h, 0, 1)
    set_bank(h, 1)
    assert stomp(h, 0, 0) == ([(OBJ, 0)], []), 'pressed in bank A: its momentary release still toggles in bank B'


def test_bank_next_moves_on_and_after_the_last_bank_back_to_a(h):
    use_banks(h, 1, 2)
    h.hold_action(1, BANK_NEXT)
    got = []
    for _ in range(4):
        h.run(*held(12))
        got.append(live_bank(h))
    assert got == [1, 2, 0, 1]


@pytest.mark.parametrize('assigned, seen', [((), [0, 0]), ((2,), [2, 0, 2]), ((1,), [1, 0, 1]), ((2, 1), [1, 2, 0, 1])])
def test_bank_next_visits_bank_a_and_the_banks_the_preset_assigns_anything_to(h, assigned, seen):
    use_banks(h, *assigned)
    h.hold_action(1, BANK_NEXT)
    got = []
    for _ in seen:
        h.run(*held(12))
        got.append(live_bank(h))
    assert got == seen


@pytest.mark.parametrize('cc', [87, 91, 92, 101])
def test_a_parameter_on_a_banks_fs_or_vfs_puts_the_bank_in_use(h, cc):
    """Controller Assign: a parameter (kind not 2) on any of the bank's ten CCs counts, as a block's bypass does."""
    h.node(5, kind=1, cc=cc, block=7)
    h.hold_action(1, BANK_NEXT)
    h.run(*held(12))
    assert live_bank(h) == (cc - long_press.BANK_CC) // 10 + 1


def test_free_nodes_other_controllers_and_other_ccs_put_no_bank_in_use(h):
    h.node(0, kind=None, cc=92, block=1)
    h.node(1, kind=2, controller=3, cc=92, block=2)
    for i, cc in enumerate((20, 24, 81, 102, 121, 127)):
        h.node(2 + i, kind=2, cc=cc, block=3 + i)
    h.hold_action(1, BANK_NEXT)
    h.run(*held(12))
    assert live_bank(h) == 0


def test_bank_next_looks_at_the_assignments_under_the_controllers_lock(h):
    use_banks(h, 1)
    h.hold_action(1, BANK_NEXT)
    h.order.clear()
    h.run(*held(12))
    locks = [o for o in h.order if o[0] in ('lock', 'unlock')]
    assert locks == [('lock', CONTROLLERS + 4), ('unlock', CONTROLLERS + 4)] and live_bank(h) == 1


def test_bank_next_toggles_nothing_and_opens_nothing(h):
    use_banks(h, 1)
    h.hold_action(2, BANK_NEXT)
    assert h.hold(13) == [] and len(h.m.calls(REQUEST_TUNER)) == 0
    assert h.run(*tap(13)) == ([(13, RELEASE), (13, PRESS), (13, RELEASE)], 0), 'its tap still toggles, on the click'


@pytest.mark.parametrize('bank, n, cc', [(1, 1, 87), (1, 5, 91), (2, 1, 97), (2, 5, 101)])
def test_in_a_later_bank_a_vfs_hold_toggles_that_banks_vfs(h, bank, n, cc):
    set_bank(h, bank)
    h.hold_action(1, FS6 + n - 1)
    assert [o[3:] for o in h.hold(12) if o[0] == 'control'] == [(cc, ON)]


def test_in_a_later_bank_a_vfs_hold_is_always_stomp(h):
    set_bank(h, 1)
    h.hold_action(1, FS6)
    h.virtual_function(6, TUNER_FN)
    assert [o[3:] for o in h.hold(12) if o[0] == 'control'] == [(87, ON)]
    assert len(h.m.calls(REQUEST_TUNER)) == 0 and h.cases == []


def test_in_bank_a_a_vfs_hold_keeps_cc_20_to_24_and_its_function(h):
    h.hold_action(1, FS6 + 1)
    assert [o[3:] for o in h.hold(12) if o[0] == 'control'] == [(21, ON)]
    h.virtual_function(7, TUNER_FN)
    h.hold(12)
    assert len(h.m.calls(REQUEST_TUNER)) == 1


def repaints(h):
    return [regs[:2] for regs in h.m.calls(REDRAW)]


def test_a_bank_next_hold_refreshes_at_once_with_a_full_repaint(h):
    """In the handler, as the stock toggle lays its labels out: the rings, the labels, then a full repaint for the badge."""
    use_banks(h, 1)
    h.hold_action(1, BANK_NEXT)
    h.m.log.clear()
    h.run(*held(12))
    assert ([regs[:2] for regs in h.m.calls(LED_REFRESH)], [regs[:2] for regs in h.m.calls(LAYOUT)], repaints(h)) == \
        ([(OBJ, 0)], [(HOME, 0)], [(1, 1)])
    assert tick(h) == ([], []) and repaints(h) == [], 'nothing left for the tick'


def test_a_bank_change_from_midi_is_done_by_the_tick_once_with_a_full_repaint(h, m4emu):
    assert tick(h) == ([], []), 'nothing to do before a change'
    cc71(h, m4emu, 7)
    assert tick(h) == ([(OBJ, 0)], [(HOME, 0)]) and repaints(h) == [(1, 1)]
    assert tick(h) == ([], []) and repaints(h) == []


def test_the_tick_waits_with_the_rings_for_the_tuner_and_with_the_labels_for_home(h, m4emu):
    cc71(h, m4emu, 7)
    h.view = TUNER_VIEW
    assert tick(h) == ([], [])
    h.view = GLOBAL_EQ_VIEW
    assert tick(h) == ([(OBJ, 0)], [])
    h.view = HOME_VIEW
    assert tick(h) == ([], [(HOME, 0)]) and repaints(h) == [(1, 1)]


def test_a_tap_in_a_later_bank_lays_the_labels_out_without_a_full_repaint(h):
    set_bank(h, 1)
    stomp(h, 0, 1)
    assert tick(h) == ([(OBJ, 0)], [(HOME, 0)]) and repaints(h) == []


def test_the_same_bank_again_asks_for_nothing(h):
    h.m.call(CODE + h.sym['lp_loaded'])
    assert tick(h) == ([], [])


FLEXBNK_IDS = {3: IDS['long_press.fs4_flexbnk'], 4: IDS['long_press.fs5_flexbnk']}


def functions(h, m4emu, k, pressed):
    """lp_functions in place of the footswitch dispatch's call of FS_STATE, as a press (pressed 1) or a release (0) of footswitch k
    reaches it, with the dispatch's r4 k and r6 the handler's object -> the function the dispatch then reads for k."""
    m = h.m
    m.u8(OBJ + 0x78 + k, pressed)
    m.log.clear()
    m.reg('r4', k)
    m.reg('r6', OBJ)
    m.reg('sp', m4emu.STACK_TOP)
    m.reg('lr', m4emu.RETURN | 1)
    m.uc.emu_start((CODE + h.sym['lp_functions']) | 1, m4emu.RETURN, count=m4emu.STEPS)
    assert m.reg('pc') == m4emu.RETURN and m.reg('sp') == m4emu.STACK_TOP and (m.reg('r4'), m.reg('r6')) == (k, OBJ)
    return m.read(m.reg('r0') + 4 + 2 * k, 1)[0]


def test_extras_put_flexbnk_after_togglexp_on_fs4_and_fs5_function():
    assert [(x.stock, x.after + 1, x.value) for x in long_press.EXTRAS] == [(98, 12, b'FlexBnk>'), (99, 12, b'FlexBnk>')]
    assert [IDS[f'long_press.{x.key}'] for x in long_press.EXTRAS] == [0x8062, 0x8063]


@pytest.mark.parametrize('k', [3, 4])
def test_a_flexbnk_tap_steps_the_bank_on_its_press_and_runs_no_function(h, m4emu, k):
    use_banks(h, 1, 2)
    h.settings[FLEXBNK_IDS[k]] = 1
    assert functions(h, m4emu, k, 1) == 0 and live_bank(h) == 1
    assert ([regs[:2] for regs in h.m.calls(LED_REFRESH)], [regs[:2] for regs in h.m.calls(LAYOUT)], repaints(h)) == \
        ([(OBJ, 0)], [(HOME, 0)], [(1, 1)]), 'at once, as a FlexBnk> hold does'
    assert functions(h, m4emu, k, 0) == 0 and live_bank(h) == 1, 'its release: nothing'
    functions(h, m4emu, k, 1)
    functions(h, m4emu, k, 1)
    assert live_bank(h) == 0 and h.cases == [] and h.m.calls(STOCK_TOGGLE) == []


def test_only_the_footswitch_whose_flag_is_set_has_flexbnk(h, m4emu):
    use_banks(h, 1)
    h.settings[FLEXBNK_IDS[4]] = 1
    h.function(3, TOGGLE_EXP + 1)
    for k in (0, 1, 2, 3):
        assert functions(h, m4emu, k, 1) == (TOGGLE_EXP + 1 if k == 3 else 2), 'the stock functions'
    assert live_bank(h) == 0 and [regs[0] for regs in h.m.calls(pm.GET_VALUE)] == [FLEXBNK_IDS[3]]
    assert functions(h, m4emu, 4, 1) == 0 and live_bank(h) == 1


@pytest.mark.parametrize('mode, steps', [(1, True), (2, False), (3, False)])
def test_a_flexbnk_tap_steps_stomp_banks_in_stomp_and_scroll_mode_alone(h, m4emu, mode, steps):
    use_banks(h, 1)
    h.settings[FLEXBNK_IDS[3]] = 1
    h.settings[FS_MODE] = mode
    assert functions(h, m4emu, 3, 1) == 0 and live_bank(h) == int(steps)
    assert h.snap_calls == ([(long_press.SNAP_CC, long_press.SNAP_NEXT)] if mode == SNAPSHOT_MODE else [])


@pytest.mark.parametrize('k', [3, 4])
def test_a_flexbnk_tap_in_snapshot_mode_steps_the_snapshot_banks_on_its_press(h, m4emu, k):
    """With More snapshots, as FS4's and FS5's FlexBnk> hold: the CC handler gets CC 69's 14 from the press; the release and the
    stock function do nothing, and the Stomp bank stays."""
    use_banks(h, 1)
    h.settings[FLEXBNK_IDS[k]] = 1
    h.settings[FS_MODE] = SNAPSHOT_MODE
    assert functions(h, m4emu, k, 1) == 0 and h.snap_calls == [(long_press.SNAP_CC, long_press.SNAP_NEXT)]
    assert functions(h, m4emu, k, 0) == 0 and h.snap_calls == [(long_press.SNAP_CC, long_press.SNAP_NEXT)]
    assert live_bank(h) == 0 and h.m.calls(STOCK_TOGGLE) == []


def test_without_more_snapshots_a_flexbnk_tap_in_snapshot_mode_does_nothing(m4emu):
    h = Handler(m4emu, snap_banks=False)
    use_banks(h, 1)
    h.settings[FLEXBNK_IDS[3]] = 1
    h.settings[FS_MODE] = SNAPSHOT_MODE
    assert functions(h, m4emu, 3, 1) == 0 and live_bank(h) == 0 and h.snap_calls == []


def test_a_hold_of_a_flexbnk_tap_follows_its_hold_setting_whatever_the_stock_function(h):
    """FlexBnk> keeps FS4's stock function (here TogglEXP, which has no hold) and its momentary state: the hold is FS4 Hold's."""
    h.function(3, TOGGLE_EXP + 1)
    h.momentary.add(3)
    h.hold_action(4, TUNER)
    assert h.run(*held(15)) == (held(15), 0), 'without FlexBnk>: stock'
    h.settings[FLEXBNK_IDS[3]] = 1
    assert h.run(*held(15)) == ([(15, RELEASE)], 1)
    assert h.run(*tap(15)) == ([(15, RELEASE), (15, PRESS), (15, RELEASE)], 0), 'its tap: the press, on the click'
    h.hold_action(4, 0)
    assert h.run(*held(15)) == (held(15), 0), 'FS4 Hold Off: every event to stock, whose press is the FlexBnk> step'


@pytest.mark.parametrize('mode', [2, 3])
def test_in_preset_and_snapshot_mode_the_switches_act_in_bank_a_and_the_bank_stays(h, mode):
    """No bank shows there: a Stomp FS4's press reaches the stock toggle, Footswitch View's top row reads VFS1.., and Tap command's
    rings see bank A. Back in Stomp mode the kept bank acts again."""
    set_bank(h, 1)
    h.settings[FS_MODE] = mode
    assert stomp(h, 3, 1) == ([(OBJ, 3)], [])
    assert [h.m.call(CODE + h.sym['lp_view_cc'], i) for i in range(3)] == [20, 21, 22]
    assert h.m.call(CODE + h.sym['lp_bank_live']) == 0
    assert live_bank(h) == 1
    h.settings[FS_MODE] = 0
    assert stomp(h, 3, 1) == ([], [(85, ON)])
    assert h.m.call(CODE + h.sym['lp_bank_live']) == 1


@pytest.mark.parametrize('n, code', [(4, 15), (5, 16)])
@pytest.mark.parametrize('mode, snap_banks', [(2, False), (2, True), (3, False)])
def test_fs4_and_fs5_on_flexbnk_have_no_hold_in_preset_and_snapshot_mode(m4emu, mode, snap_banks, n, code):
    """FlexBnk> does nothing where no bank shows, so its hold is no hold: every event reaches stock at once, as with Hold Off. With
    More snapshots built, Snapshot mode's FlexBnk> steps its banks instead (test_in_snapshot_mode_fs4s_and_fs5s_bank_next_*)."""
    h = Handler(m4emu, snap_banks=snap_banks)
    use_banks(h, 1)
    h.hold_action(n, BANK_NEXT)
    h.settings[FS_MODE] = mode
    assert h.run(*held(code), *tap(code)) == (held(code) + tap(code), 0)
    assert live_bank(h) == 0


@pytest.mark.parametrize('n, code', [(4, 15), (5, 16)])
@pytest.mark.parametrize('mode', [0, 1])
def test_fs4_and_fs5_on_flexbnk_step_the_bank_in_stomp_and_scroll_mode(h, mode, n, code):
    use_banks(h, 1)
    h.hold_action(n, BANK_NEXT)
    h.settings[FS_MODE] = mode
    assert h.run(*held(code)) == ([(code, RELEASE)], 0) and live_bank(h) == 1
    assert h.run(*tap(code)) == ([(code, RELEASE), (code, PRESS), (code, RELEASE)], 0), 'its tap: the press, on the click'


def test_a_flexbnk_hold_that_reaches_preset_mode_gives_the_press_back(h):
    use_banks(h, 1)
    h.hold_action(4, BANK_NEXT)
    assert h.run((15, PRESS)) == ([], 0)
    h.settings[FS_MODE] = 2
    assert h.run((15, HOLD), (15, RELEASE)) == ([(15, PRESS), (15, RELEASE), (15, RELEASE)], 0)
    assert live_bank(h) == 0


@pytest.mark.parametrize('mode', [2, 3])
def test_a_save_in_preset_or_snapshot_mode_keeps_the_bank(h, mode):
    set_bank(h, 2)
    h.settings[FS_MODE] = mode
    assert key_write(h) == (1, [bytes([0x67, 0xc4, 5]) + b'HXSB' + bytes([2])])


def test_scroll_mode_keeps_the_bank_it_shows(h):
    set_bank(h, 2)
    h.settings[FS_MODE] = 1
    assert stomp(h, 3, 1) == ([], [(95, ON)])


def test_a_preset_load_goes_back_to_bank_a(h):
    set_bank(h, 2)
    h.m.call(CODE + h.sym['lp_loaded'])
    assert live_bank(h) == 0
    assert tick(h) == ([(OBJ, 0)], [(HOME, 0)])


STREAM, STREAM_STATE, STREAM_WRITE, DATA = 0x28670000, 0x28671000, 0x28672000, 0x28673000


def key_write(h):
    """lp_key_write on a fake stream {state, write} -> (its return, the bytes written)."""
    written = []
    h.m.stub(STREAM_WRITE, lambda m: (written.append(m.read(m.reg('r1'), m.reg('r2'))), m.reg('r0') == STREAM_STATE or None))
    h.m.u32(STREAM, STREAM_STATE)
    h.m.u32(STREAM + 4, STREAM_WRITE | 1)
    return h.m.call(CODE + h.sym['lp_key_write'], STREAM), written


def key_found(h, key, payload):
    h.m.write(DATA, payload)
    h.m.call(CODE + h.sym['lp_key_found'], key & 0xffffffff, DATA, len(payload))


def file_bank(h):
    return h.m.read(CODE + h.sym['file_bank'], 1)[0]


def test_bank_key():
    assert long_press.BANK_KEY == 0x67, 'after More Snapshots 0x64, Preset Color 0x65 and the third snapshot bank 0x66'


def test_a_save_in_bank_a_writes_no_key(h):
    assert key_write(h) == (0, [])


def test_a_save_in_a_later_bank_writes_it_under_its_key(h):
    set_bank(h, 2)
    assert key_write(h) == (1, [bytes([0x67, 0xc4, 5]) + b'HXSB' + bytes([2])])


def test_the_files_bank_is_read_from_its_key_and_reset_at_start(h):
    key_found(h, 0x67, b'HXSB' + bytes([2]))
    assert file_bank(h) == 2
    key_found(h, -1, b'')
    assert file_bank(h) == 0, 'START: a file without the key opens bank A'


@pytest.mark.parametrize('key, payload', [(0x66, b'HXSB\x02'), (0x67, b'HXSB\x02\x00'), (0x67, b'HXPC\x02'), (0x67, b'HXSB\x03'),
                                          (0x67, b'HXSB\x04')])
def test_other_keys_and_bad_payloads_are_ignored(h, key, payload):
    key_found(h, 0x67, b'HXSB' + bytes([1]))
    key_found(h, key, payload)
    assert file_bank(h) == 1


def test_a_load_opens_the_bank_its_file_was_saved_in_once(h):
    key_found(h, -1, b'')
    key_found(h, 0x67, b'HXSB' + bytes([2]))
    h.m.call(CODE + h.sym['lp_loaded'])
    assert (live_bank(h), file_bank(h)) == (2, 0)
    assert tick(h) == ([(OBJ, 0)], [(HOME, 0)])
    h.m.call(CODE + h.sym['lp_loaded'])
    assert live_bank(h) == 0, 'a parse with no file read before it (an HX Edit write) opens bank A'


@pytest.mark.parametrize('value', [6, 7, 8])
def test_cc71_6_to_8_pick_bank_a_to_c_and_stomp_mode(h, m4emu, value):
    """Even a bank the preset assigns nothing to (here none is in use): a controller calling a bank gets it in every preset."""
    set_bank(h, 2 if value != 8 else 1)
    assert cc71(h, m4emu, value) == (0, 0)
    assert live_bank(h) == value - 6


def test_cc71_11_moves_to_the_next_bank_and_stomp_mode(h, m4emu):
    use_banks(h, 1, 2)
    set_bank(h, 2)
    assert cc71(h, m4emu, 11) == (0, 0) and live_bank(h) == 0
    assert cc71(h, m4emu, 11) == (0, 0) and live_bank(h) == 1


def test_cc71_11_skips_the_banks_the_preset_assigns_nothing_to(h, m4emu):
    use_banks(h, 2)
    assert cc71(h, m4emu, 11) == (0, 0) and live_bank(h) == 2
    assert cc71(h, m4emu, 11) == (0, 0) and live_bank(h) == 0


@pytest.mark.parametrize('value', [0, 3, 4, 5, 9, 10, 12, 127])
def test_cc71_leaves_the_modes_and_9_and_10_alone(h, m4emu, value):
    set_bank(h, 1)
    assert cc71(h, m4emu, value) == (0, value)
    assert live_bank(h) == 1


def test_cc71_still_answers_the_tuner_test(h, m4emu):
    h.view = TUNER_VIEW
    assert cc71(h, m4emu, 7) == (1, 0)
    assert cc71(h, m4emu, 2) == (1, 2)


def node_of(h, entry, k):
    """lp_label_node or lp_led_node (entry) for footswitch k -> the node it returns, 0 for none."""
    h.order.clear()
    return h.m.call(CODE + h.sym[entry], LISTS, k)


def flags_of(h, entries, k):
    return [h.m.call(CODE + h.sym[e], LISTS, k) for e in entries]


# A synthetic node shows its own name, not footswitch k's Customize label; Customize's colour flag stays stock and reaches every bank
LABEL_FLAGS, LED_FLAGS = ('lp_label_custom',), ('lp_led_looper',)


@pytest.mark.parametrize('entry, flags', [('lp_label_node', LABEL_FLAGS), ('lp_led_node', LED_FLAGS)])
def test_in_bank_a_the_labels_and_rings_read_the_stock_nodes_and_flags(h, entry, flags):
    for k in range(3):
        assert node_of(h, entry, k) == STOCK_NODE + k
        assert flags_of(h, flags, k) == [0x70 + k] * len(flags)


@pytest.mark.parametrize('entry, flags', [('lp_label_node', LABEL_FLAGS), ('lp_led_node', LED_FLAGS)])
@pytest.mark.parametrize('bypassed, lit', [(0, 1), (1, 0)])
def test_in_a_later_bank_fs1_to_fs3_show_a_node_for_the_banks_fs_block(h, entry, flags, bypassed, lit):
    set_bank(h, 2)
    h.node(5, kind=2, cc=93, block=6)                  # bank C's FS12, on FS2
    h.models[6], h.categories[6], h.bypassed[6] = 321, 4, bypassed
    node = node_of(h, entry, 1)
    assert node not in (0, STOCK_NODE + 1)
    raw = h.m.read(node, 0x38)
    assert raw[9] == 1 and struct.unpack_from('<I', raw, 0xc)[0] == 6, "a block's node, the block's ID"
    assert raw[0x20] == lit and raw[0x21:0x24] == bytes([4, lit, 0x5a]), 'lit while on; the ring colour for its category'
    assert raw[0x24:0x24 + 10] == b'MODEL 321\0'
    assert ('colour', 4, lit) in h.order
    assert flags_of(h, flags, 1) == [0] * len(flags), 'no looper test'
    assert flags_of(h, flags, 0) == [0x70] * len(flags), 'footswitch 0 was not asked for yet'


@pytest.mark.parametrize('entry, flags', [('lp_label_node', LABEL_FLAGS), ('lp_led_node', LED_FLAGS)])
def test_a_later_banks_fs_with_no_block_shows_nothing(h, entry, flags):
    set_bank(h, 1)
    assert node_of(h, entry, 0) == 0
    assert flags_of(h, flags, 0) == [0] * len(flags)


@pytest.mark.parametrize('entry, flags', [('lp_label_node', LABEL_FLAGS), ('lp_led_node', LED_FLAGS)])
@pytest.mark.parametrize('lit', [0, 1])
def test_in_a_later_bank_a_parameter_alone_shows_white_named_by_it(h, entry, flags, lit):
    """As the stock Controller Assign fills a type 2 node on a footswitch: white, lit as the last press left it, the parameter's name."""
    set_bank(h, 1)
    h.node(5, kind=0, cc=83, block=6, parameter=(0x11, 0x22, 3))      # bank B's FS7, on FS2
    h.parameters[(6, 0x11, 0x22, 3)] = 'Drive'
    h.m.u8(CODE + h.sym['latched'] + 83 - long_press.BANK_CC + 5, lit)
    raw = h.m.read(node_of(h, entry, 1), 0x38)
    assert raw[9] == 2 and struct.unpack_from('<I', raw, 0xc)[0] == 6, "a parameter's node, its block"
    assert raw[0x20] == lit and raw[0x21:0x24] == bytes([0, lit, 0x5a]), 'the colour of category 0: white'
    assert raw[0x24:0x24 + 6] == b'Drive\0'
    assert flags_of(h, flags, 1) == [0] * len(flags), 'no looper test'


def test_in_a_later_bank_a_setting_alone_shows_white_named_by_it(h):
    set_bank(h, 2)
    h.node(7, kind=1, cc=92, parameter=(25, 0, 0))                    # bank C's FS11, on FS1
    raw = h.m.read(node_of(h, 'lp_label_node', 0), 0x38)
    assert raw[9] == 4 and raw[0x20] == 0 and raw[0x24:0x24 + 11] == b'SETTING 25\0'


def test_a_parameter_whose_name_cannot_be_read_shows_unnamed(h):
    set_bank(h, 1)
    h.node(5, kind=0, cc=82, block=6, parameter=(1, 2, 3))
    raw = h.m.read(node_of(h, 'lp_label_node', 0), 0x38)
    assert raw[9] == 2 and raw[0x24] == 0


@pytest.mark.parametrize('kinds', [(2, 0), (0, 2), (0, 2, 1), (1, 0, 2)])
def test_in_a_later_bank_a_block_on_the_cc_shows_before_its_parameters_wherever_the_list_has_it(h, kinds):
    """A preset load leaves the MIDI CC controller's list in its file's order, not newest first: the block's bypass shows whatever its place."""
    set_bank(h, 1)
    h.models[6], h.categories[6], h.bypassed[6] = 321, 4, 0
    h.parameters[(6, 1, 2, 3)] = 'Gain'
    for i, kind in enumerate(reversed(kinds)):                       # each goes to the head: the list ends in kinds' order
        h.node(3 + i, kind=kind, cc=82, block=6, parameter=(25, 0, 0) if kind == 1 else (1, 2, 3))
    h.node(9, kind=0, cc=83, block=7, parameter=(1, 2, 3))           # another CC's parameter, ahead of them all
    raw = h.m.read(node_of(h, 'lp_label_node', 0), 0x38)
    assert raw[9] == 1 and raw[0x24:0x24 + 10] == b'MODEL 321\0'


def test_in_a_later_bank_with_no_block_on_the_cc_its_first_assignment_shows(h):
    set_bank(h, 1)
    h.parameters[(6, 1, 2, 3)] = 'Gain'
    h.node(3, kind=1, cc=82, parameter=(25, 0, 0))
    h.node(4, kind=0, cc=82, block=6, parameter=(1, 2, 3))           # the list's head
    raw = h.m.read(node_of(h, 'lp_label_node', 0), 0x38)
    assert raw[9] == 2 and raw[0x24:0x24 + 5] == b'Gain\0'


@pytest.mark.parametrize('kind', [2, 0])
def test_in_a_later_bank_a_customised_switch_shows_its_banks_own_name(h, kind):
    """The label builder reads the custom label flag after the first node: 0 once that node is synthetic, the stock's in bank A."""
    h.models[6], h.categories[6], h.bypassed[6] = 321, 4, 0
    h.node(5, kind=kind, cc=83, block=6, parameter=(1, 2, 3))         # bank B's FS7, on FS2
    node_of(h, 'lp_label_node', 1)
    assert flags_of(h, ('lp_label_custom',), 1) == [0x71]
    set_bank(h, 1)
    node_of(h, 'lp_label_node', 1)
    assert flags_of(h, ('lp_label_custom',), 1) == [0]
    assert flags_of(h, ('lp_label_custom',), 2) == [0x72], 'FS3 has no synthetic node yet'


def test_in_a_later_bank_a_touch_on_a_parameter_selects_nothing(h):
    """The stock's touch on a parameter node opens footswitch k's Controller Assign, which is not where a bank's CC is assigned."""
    set_bank(h, 1)
    h.node(5, kind=0, cc=82, block=6, parameter=(1, 2, 3))
    h.parameters[(6, 1, 2, 3)] = 'Gain'
    assert node_of(h, 'lp_touch_node', 0) == 0
    assert node_of(h, 'lp_label_node', 0) not in (0, STOCK_NODE), 'its label still shows it'


def test_presses_on_a_parameter_alone_turn_its_ring_lit_and_back(h):
    set_bank(h, 1)
    h.node(5, kind=0, cc=82, block=6, parameter=(1, 2, 3))
    lits = []
    for _ in range(3):
        h.m.call(CODE + h.sym['toggle_slot'], 5)
        lits.append(h.m.read(node_of(h, 'lp_led_node', 0) + 0x20, 1)[0])
    assert lits == [1, 0, 1]


def shown_lit(h, k=1):
    return h.m.read(node_of(h, 'lp_led_node', k) + 0x20, 1)[0]


def selected(h, current):
    h.m.u8(MANAGER + 0x743, current)
    h.m.call(CODE + h.sym['lp_snap_selected'])


def parameter_on_fs7(h, node=5):
    """Bank B's FS7 (CC 83, slot 6, on FS2) holds only a parameter, controller node `node`."""
    set_bank(h, 1)
    h.node(node, kind=0, cc=83, block=6, parameter=(1, 2, 3))
    h.parameters[(6, 1, 2, 3)] = 'Drive'


def test_a_banks_parameter_takes_its_lit_from_the_current_snapshots_record(h):
    """Snapshot Control on: each record holds the parameter's entry, whose byte 6 the stock keeps for a footswitch's lit."""
    parameter_on_fs7(h)
    h.entries(0, [[(5, 1)], [(5, 0)], [(5, 1)]])
    selected(h, 0)
    assert shown_lit(h) == 1
    selected(h, 1)
    assert shown_lit(h) == 0
    selected(h, 2)
    assert shown_lit(h) == 1


def test_with_snapshot_control_off_a_banks_parameter_keeps_its_live_lit(h):
    parameter_on_fs7(h)
    h.entries(0, [[(9, 1)], [(9, 1)], [(9, 1)]])                        # another node's entries only
    h.m.call(CODE + h.sym['toggle_slot'], 6)
    selected(h, 1)
    assert shown_lit(h) == 1, 'no record for it: as the press left it'


@pytest.mark.parametrize('edits, kept', [(0, 1), (1, 0)])
def test_a_press_records_its_lit_in_the_current_snapshot_on_recall_only(h, edits, kept):
    """Snapshot Edits Recall (0): the press's lit goes into the current record, as the stock writes a footswitch's; Discard (1): the
    record keeps the snapshot's, so going back to it brings that lit back."""
    parameter_on_fs7(h)
    h.node(7, kind=0, cc=83, block=6, parameter=(4, 5, 6))             # a second parameter on the same CC
    h.node(8, kind=0, cc=84, block=6, parameter=(1, 2, 3))             # and one on another CC
    h.settings[SNAPSHOT_EDITS] = edits
    h.entries(1, [[(5, 0), (7, 0), (8, 0)], [(5, 0), (7, 0), (8, 0)], [(5, 0), (7, 0), (8, 0)]])
    selected(h, 1)
    h.order.clear()
    h.m.call(CODE + h.sym['toggle_slot'], 6)
    locks = [o for o in h.order if o[0] in ('lock', 'unlock') and o[1] == MANAGER + 4]
    assert locks == ([('lock', MANAGER + 4), ('unlock', MANAGER + 4)] if edits == 0 else [])
    assert shown_lit(h) == 1, 'the press shows at once'
    assert [h.entry_lit(1, j) for j in range(3)] == [kept, kept, 0], 'both entries on CC 83 of snapshot 2, not CC 84'
    assert [h.entry_lit(i, 0) for i in (0, 2)] == [0, 0], 'the other snapshots keep theirs'
    selected(h, 0)
    selected(h, 1)
    assert shown_lit(h) == kept


def test_a_flip_to_another_snapshot_bank_takes_the_lit_of_the_records_it_brings(h):
    """More Snapshots swaps records in and selects: the current index may stay, the records' entries are the new bank's."""
    parameter_on_fs7(h)
    h.entries(0, [[(5, 0)], [(5, 0)], [(5, 0)]])
    selected(h, 0)
    assert shown_lit(h) == 0
    h.entries(0, [[(5, 1)], [(5, 0)], [(5, 0)]])
    selected(h, 0)
    assert shown_lit(h) == 1


def test_a_preset_load_takes_the_banks_lits_from_the_loaded_records(h):
    parameter_on_fs7(h)
    h.entries(2, [[(5, 0)], [(5, 0)], [(5, 0)]])
    selected(h, 2)
    assert shown_lit(h) == 0
    h.m.call(CODE + h.sym['lp_loaded'])
    h.entries(2, [[(5, 0)], [(5, 0)], [(5, 1)]])
    h.m.call(CODE + h.sym['lp_parsed'])
    set_bank(h, 1)                                                  # a load opens the bank its file has: here B
    assert shown_lit(h) == 1


def test_a_press_after_a_select_flips_the_records_lit_not_a_stale_one(h):
    parameter_on_fs7(h)
    h.settings[SNAPSHOT_EDITS] = 0
    h.entries(0, [[(5, 0)], [(5, 1)], [(5, 0)]])
    selected(h, 0)
    assert shown_lit(h) == 0
    selected(h, 1)
    h.order.clear()
    h.m.call(CODE + h.sym['toggle_slot'], 6)
    assert [o for o in h.order if o[0] == 'control'] == [('control', CONTROLLERS, 8, 83, OFF)]
    assert shown_lit(h) == 0 and h.entry_lit(1, 0) == 0, 'snapshot 2 was lit: the press turns it off'


def test_a_preset_load_starts_the_banks_parameters_unlit(h):
    latched = CODE + h.sym['latched']
    h.m.write(latched, bytes([1]) * 25)
    h.m.call(CODE + h.sym['lp_loaded'])
    assert h.m.read(latched, 25) == bytes([1]) * 5 + bytes(20), 'VFS1..VFS5 keep theirs, as before banks'


CUSTOM_RINGS = (0xceff6b, 0x0c1007, 0x0300ff, 0x02000c, 0x002dff, 0x000410, 0x00afd0, 0x000608, 0x00ff84, 0x000c08,
                0x00ff06, 0x000901, 0x80ff00, 0x060d00, 0xff3200, 0x0d0400, 0xff0032, 0x0b0003, 0x2800ff, 0x07000b)


def custom_ring(h, k):
    h.order.clear()
    return h.m.call(CODE + h.sym['lp_led_custom'], LISTS, k)


def test_in_bank_a_a_customised_ring_is_the_stocks(h):
    for k in range(3):
        node_of(h, 'lp_led_node', k)
        assert custom_ring(h, k) == 0x800000 + k


@pytest.mark.parametrize('number', range(12))
@pytest.mark.parametrize('lit', [0, 1])
def test_in_a_later_bank_a_customised_ring_takes_its_number_and_the_synthetic_nodes_lit(h, number, lit):
    """Footswitch k's Customize colour reaches every bank; the stock would take bank A's first node's lit for it."""
    set_bank(h, 1)
    h.node(5, kind=0, cc=83, block=6, parameter=(1, 2, 3))
    h.m.u8(CODE + h.sym['latched'] + 83 - long_press.BANK_CC + 5, lit)
    h.m.u8(LISTS + 32 + 0x3c, number)
    node_of(h, 'lp_led_node', 1)
    want = CUSTOM_RINGS[2 * (number - 1) + (0 if lit else 1)] if 1 <= number <= 10 else 0
    assert custom_ring(h, 1) == want
    assert [o for o in h.order if o[0] in ('lock', 'unlock')] == [('lock', LISTS + 4), ('unlock', LISTS + 4)]


@pytest.mark.firmware
def test_a_customised_rings_colours_are_the_stocks(m4emu):
    """lp_led_custom's colours are what the stock 0x28dd81ec gives for colour numbers 0..11, lit and unlit, run here as stock."""
    from firmware import reader, stock_e0
    m = m4emu.M4(reader(stock_e0())(long_press.CUSTOM_RING, 0x110), long_press.CUSTOM_RING)
    m.stub(LOCK)
    m.stub(UNLOCK)
    lists, node = 0x28700000, 0x28710000
    m.u32(lists + 32 + 0x20, node)
    got = []
    for number in range(1, 11):
        for lit in (1, 0):
            m.u8(lists + 32 + 0x3c, number)
            m.u8(node + 0x20, lit)
            got.append(m.call(long_press.CUSTOM_RING, lists, 1))
    assert tuple(got) == CUSTOM_RINGS
    code, sym = m4emu.assemble('src/m4/long_press.s', MODS, IDS, inc={'long_press.inc': long_press.long_press_inc()})
    assert struct.unpack_from('<20I', code, sym['custom_colours']) == CUSTOM_RINGS


def test_a_block_whose_info_cannot_be_read_shows_nothing(h):
    set_bank(h, 1)
    h.node(0, kind=2, cc=84, block=9)
    h.info_fails.add(9)
    assert node_of(h, 'lp_label_node', 2) == 0


def test_past_fs3_the_stock_node_stays(h):
    set_bank(h, 1)
    assert node_of(h, 'lp_label_node', 3) == STOCK_NODE + 3


def test_the_labels_and_the_rings_build_their_nodes_apart(h):
    set_bank(h, 1)
    for k in range(3):
        h.node(k, kind=2, cc=82 + k, block=3 + k)
        h.models[3 + k] = 500 + k
    label = [node_of(h, 'lp_label_node', k) for k in range(3)]
    led = [node_of(h, 'lp_led_node', k) for k in range(3)]
    assert len(set(label + led)) == 6
    assert [h.m.read(n + 0x24, 9) for n in label] == [h.m.read(n + 0x24, 9) for n in led] == [f'MODEL {500 + k}'.encode() for k in range(3)]


def paint(h):
    """lp_top_paint after the top view's paint -> what it drew, and the full repaints it asked for."""
    h.drawn.clear()
    h.m.log.clear()
    h.m.call(CODE + h.sym['lp_top_paint'], FB, HOME)
    return list(h.drawn), [regs[:2] for regs in h.m.calls(REDRAW)]


BADGE_FILLS = [('fill', 216, 205, 30, 30, 0, 0),                # black, the whole square, then the white outline
               ('fill', 216, 205, 30, 2, 0xffffff, 0), ('fill', 216, 233, 30, 2, 0xffffff, 0),
               ('fill', 216, 205, 2, 30, 0xffffff, 0), ('fill', 244, 205, 2, 30, 0xffffff, 0)]


def test_in_a_preset_with_nothing_on_bank_b_or_c_no_badge_is_drawn(h):
    for i, cc in enumerate((20, 81, 102, 121)):
        h.node(i, kind=2, cc=cc, block=3 + i)
    assert paint(h) == ([], [])


@pytest.mark.parametrize('kind, cc', [(2, 82), (1, 101)])
def test_a_block_or_a_parameter_on_bank_b_or_c_shows_the_badge_in_bank_a(h, kind, cc):
    h.node(5, kind=kind, cc=cc, block=7)
    h.order.clear()
    assert [d[1] for d in paint(h)[0] if d[0] == 'text'] == ['A']
    assert [o for o in h.order if o[0] in ('lock', 'unlock')] == [('lock', CONTROLLERS + 4), ('unlock', CONTROLLERS + 4)]


@pytest.mark.parametrize('bank, letter', [(0, 'A'), (1, 'B'), (2, 'C')])
def test_one_badge_shows_the_live_banks_letter_beside_the_preset_number(h, bank, letter):
    use_banks(h, 1, 2)
    set_bank(h, bank)
    drawn, repaints = paint(h)
    assert drawn == BADGE_FILLS + [('text', letter, 231, 205, 2, 0xffffff, 1, 1)], 'hx28_boldFont, centred, glyphs only'
    assert repaints == []


def test_the_badge_shows_while_any_footswitch_is_a_stomp(h):
    use_banks(h, 1)
    h.function(2, 1)                                    # FS3 on TAP
    assert [d[1] for d in paint(h)[0] if d[0] == 'text'] == ['A']


def test_when_the_badge_is_no_longer_wanted_its_square_is_filled_black_once(h):
    """No repaint erases it: a repaint erases only dirty widgets, and the badge is none."""
    use_banks(h, 1)
    paint(h)
    for k in range(3):
        h.function(k, 14)                               # Snapshot mode
    assert paint(h) == ([BADGE_FILLS[0]], [])
    assert paint(h) == ([], []), 'once'
    for k in range(3):
        h.function(k, 2)
    paint(h)
    h.node(10, kind=None, cc=long_press.BANK_CC, block=20)     # its one assignment taken off, or a preset without banks loaded
    assert paint(h) == ([BADGE_FILLS[0]], [])


@pytest.mark.parametrize('bank, ccs', [(0, [20, 21, 22]), (1, [87, 88, 89]), (2, [97, 98, 99])])
def test_footswitch_views_top_row_reads_the_live_banks_vfs(h, bank, ccs):
    set_bank(h, bank)
    assert [h.m.call(CODE + h.sym['lp_view_cc'], i) for i in range(3)] == ccs


@pytest.mark.parametrize('cc, text', [(82, 'FS6'), (86, 'FS10'), (87, 'VFS6'), (91, 'VFS10'), (92, 'FS11'), (101, 'VFS15'),
                                      (102, 'CC102'), (121, 'CC121'), (81, 'CC81'), (25, 'CC25')])
def test_the_banks_ccs_read_as_their_virtual_footswitches(h, cc, text):
    assert cc_text(h, cc) == text


@pytest.mark.parametrize('cc, text', [(82, 'FootswIn'), (101, 'FootswIn'), (102, 'MIDI In'), (25, 'MIDI In')])
def test_the_banks_ccs_are_labelled_footswin_up_to_bank_c(h, cc, text):
    assert label(h, cc) == text


@pytest.mark.firmware
def test_build_owns_the_handler_and_hands_lp_event_the_stock_handler():
    read, on = built({'HX_LONG_PRESS': '1'})
    assert on == ['long_press', 'save_fix', 'splash']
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


def chain_handlers(read, stub, before, after):
    """The handlers a chain stub (tools/patch_menu.py chain_cave) calls before and after the original."""
    at, befores, afters = stub + 2, [], []
    for _ in range(before):
        befores.append(branch_target(at + 4, read(at + 4, 4)))
        at += 8
    at += 4 + 8 + 6
    for _ in range(after):
        afters.append(branch_target(at + 4, read(at + 4, 4)))
        at += 8
    return befores, afters


@pytest.mark.firmware
def test_build_places_the_stomp_bank_hooks(m4emu):
    _, sym = m4emu.assemble('src/m4/long_press.s', MODS, IDS, inc=lp_inc(False))
    read, _ = built({'HX_LONG_PRESS': '1'})
    module = branch_target(long_press.STOMP_TAIL, read(long_press.STOMP_TAIL, 4)) - sym['lp_stomp']
    sites = [(long_press.STOMP_TAIL, 'lp_stomp'), (long_press.CC71_VIEW_CALL, 'lp_cc71'), (long_press.TOUCH_SELECT, 'lp_touch_node'),
             *((site, handler) for site, _, handler, _ in long_press.DISPLAY_CALLS)]
    assert [branch_target(s, read(s, 4)) for s, _ in sites] == [module + sym[h] for _, h in sites]
    assert read(long_press.STOMP_TAIL, 4) == pa.thumb_bw(long_press.STOMP_TAIL, module + sym['lp_stomp']), 'still a tail call'
    stub = branch_target(long_press.PARSE, read(long_press.PARSE, 4))
    assert chain_handlers(read, stub, 1, 0) == ([module + sym['lp_loaded']], [])
    tick = struct.unpack('<I', read(long_press.TICK_LIT, 4))[0]
    assert tick & 1 and tick != long_press.TICK
    assert chain_handlers(read, tick & ~1, 0, 1) == ([], [module + sym['lp_tick']])
    top = struct.unpack('<I', read(long_press.TOP_PAINT_LIT, 4))[0]
    assert top & 1 and top != long_press.TOP_PAINT
    assert chain_handlers(read, top & ~1, 0, 1) == ([], [module + sym['lp_top_paint']])


@pytest.mark.firmware
def test_without_the_flag_the_stomp_bank_sites_stay_stock():
    read, _ = built({})
    assert read(long_press.STOMP_TAIL, 4) == pa.thumb_bw(long_press.STOMP_TAIL, long_press.STOMP_TOGGLE)
    for site, stock in ((long_press.CC71_VIEW_CALL, long_press.VIEW_IS), (long_press.TOUCH_SELECT, long_press.FIRST_NODE),
                        *((s, f) for s, f, _, _ in long_press.DISPLAY_CALLS)):
        assert read(site, 4) == pm.bl(site, stock)


@pytest.mark.firmware
def test_stomp_banks_build_with_every_footswitch_and_home_feature():
    env = {f: '1' for f in ('HX_LONG_PRESS', 'HX_MORE_SNAPSHOTS', 'HX_FOOTSWITCH_VIEW', 'HX_CC_TAP', 'HX_TAP_COLOR', 'HX_PRESET_COLOR',
                            'HX_LABEL_COLOR', 'HX_LOOPER', 'HX_BPM', 'HX_GR', 'HX_EXP_DISPLAY', 'HX_BREATHING_LINE', 'HX_TUNER',
                            'HX_CLICK', 'HX_VOLUME_OFF', 'HX_USB_MONITOR', 'HX_DSP_METER')}
    _, on = built(env)
    assert {'long_press', 'more_snapshots', 'footswitch_view', 'tap_command', 'preset_color'} <= set(on)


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
    assert on == ['tuner', 'bpm', 'dsp_meter', 'long_press', 'save_fix', 'splash']


@pytest.mark.parametrize('model', LOOPERS)
def test_in_a_later_bank_a_looper_footswitch_holds_that_banks_vfs(h, model):
    """Bank A's looper on FS1 keeps FS1 stock in bank A only: in bank B, FS1 is FS6 and VFS6, the looper unreached."""
    h.hold_action(1, FS6)
    h.blocks(0, (1, 7))
    h.models[7] = model
    set_bank(h, 1)
    assert [o[3:] for o in h.hold(12) if o[0] == 'control'] == [(87, ON)]
    assert h.run(*tap(12))[0] == [(12, RELEASE), (12, PRESS), (12, RELEASE)], 'its tap waits for the release, as any hold'
    set_bank(h, 0)
    assert h.run(*held(12), *tap(12)) == (held(12) + tap(12), 0), 'bank A: stock, as before'


def test_in_a_later_bank_a_momentary_footswitch_holds_that_banks_vfs(h):
    h.hold_action(2, FS6 + 1)
    h.momentary.add(1)
    set_bank(h, 1)
    assert [o[3:] for o in h.hold(13) if o[0] == 'control'] == [(88, ON)]
    set_bank(h, 0)
    assert h.run(*held(13)) == (held(13), 0), 'bank A: stock, as before'


@pytest.mark.parametrize('kind, behavior', [(TAP_COMMAND, 0), (SNAPSHOT, 1), (LOOPER, 1)])
def test_in_a_later_bank_a_command_center_footswitch_holds_that_banks_vfs(h, kind, behavior):
    """Bank A's Command Center command keeps FS1 stock in bank A only: in bank B a tap doesn't fire it, so FS1 holds VFS6."""
    h.hold_action(1, FS6)
    h.command(0, kind, behavior)
    set_bank(h, 1)
    assert [o[3:] for o in h.hold(12) if o[0] == 'control'] == [(87, ON)]
    set_bank(h, 0)
    assert h.run(*held(12)) == (held(12), 0), 'bank A: stock, as before'


def test_in_a_later_bank_a_looper_footswitch_can_hold_bank_next(h):
    use_banks(h, 1)
    h.hold_action(1, BANK_NEXT)
    h.blocks(0, (1, 7))
    h.models[7] = 504
    set_bank(h, 1)
    h.run(*held(12))
    assert live_bank(h) == 0, "back to A, whose looper then keeps FS1's hold"
    h.run(*held(12))
    assert live_bank(h) == 0



def test_in_a_later_bank_a_touch_selects_the_block_its_label_shows(h):
    """Stomp Select's touch: in bank C, FS2's touch selects FS12's first block, not bank A's."""
    set_bank(h, 2)
    h.node(5, kind=2, cc=93, block=6)
    h.models[6] = 321
    node = node_of(h, 'lp_touch_node', 1)
    assert node not in (0, STOCK_NODE + 1)
    raw = h.m.read(node, 0x10)
    assert raw[9] == 1 and struct.unpack_from('<I', raw, 0xc)[0] == 6
    assert node_of(h, 'lp_touch_node', 0) == 0, 'a bank switch with no block: nothing to select'


def test_in_bank_a_a_touch_selects_as_stock(h):
    assert [node_of(h, 'lp_touch_node', k) for k in range(3)] == [STOCK_NODE + k for k in range(3)]


@pytest.mark.parametrize('function', [1, 5, 14])
def test_a_touch_on_a_switch_that_is_not_a_stomp_selects_as_stock(h, function):
    set_bank(h, 1)
    h.function(0, function)
    assert node_of(h, 'lp_touch_node', 0) == STOCK_NODE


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


@pytest.mark.parametrize('n, code', [(4, 15), (5, 16)])
@pytest.mark.parametrize('mode', [2, 3])
def test_fs4_and_fs5_on_flexbnk_in_preset_and_snapshot_mode_read_hold_time_for_their_stock_hold(m4emu, mode, n, code):
    """No hold of their own there, so the press goes to stock at once, and it still reads Hold Time for the stock hold. In
    Snapshot mode only without More snapshots: with it FlexBnk> holds there for its banks."""
    h = Handler(m4emu, snap_banks=mode != SNAPSHOT_MODE)
    use_banks(h, 1)
    h.hold_action(n, BANK_NEXT)
    h.settings[FS_MODE] = mode
    h.settings[HOLD_TIME_ID] = 0
    assert h.run((code, PRESS)) == ([(code, PRESS)], 0)
    assert fires_at(h, code) == 400000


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


def test_a_vfs_hold_in_a_later_bank_blinks_as_in_bank_a(b):
    """In bank B a hold on VFS1 toggles VFS6's blocks (CC 87) rather than running VFS1 Function: it lands, so the ring blinks."""
    set_bank(b.h, 1)
    b.h.hold_action(2, FS6)
    b.led = 1
    b.hold(13)
    assert b.mode(1) == 2 and b.state() == 1


def test_a_flexbnk_hold_does_not_blink(b):
    """The bank badge says it landed, as the tuner's screen does."""
    use_banks(b.h, 1)
    b.h.hold_action(2, BANK_NEXT)
    b.hold(13)
    assert live_bank(b.h) == 1, 'it landed'
    assert b.setter_calls() == [] and b.mode(1) == 1 and b.state() == 0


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


SNAPSHOT_MODE = 3


def test_in_snapshot_mode_fs4s_and_fs5s_bank_next_step_more_snapshots_banks(h):
    """CC 69's SNAP_NEXT through the stock MIDI CC handler, which More snapshots takes as its next bank; the Stomp bank stays."""
    use_banks(h, 1)
    h.settings[FS_MODE] = SNAPSHOT_MODE
    for n, code in ((4, 15), (5, 16)):
        h.hold_action(n, BANK_NEXT)
        h.snap_calls.clear()
        assert h.run(*held(code)) == ([(code, RELEASE)], 0)
        assert h.snap_calls == [(long_press.SNAP_CC, long_press.SNAP_NEXT)] and live_bank(h) == 0
    assert (long_press.SNAP_CC, long_press.SNAP_NEXT) == (69, 14), "More snapshots' value"


def test_in_snapshot_mode_fs4s_tap_still_acts_on_its_release(h):
    h.settings[FS_MODE] = SNAPSHOT_MODE
    h.hold_action(4, BANK_NEXT)
    assert h.run(*tap(15)) == ([(15, RELEASE), (15, PRESS), (15, RELEASE)], 0) and h.snap_calls == []


@pytest.mark.parametrize('function', [2, 7, 8, 14])
def test_in_snapshot_mode_fs4s_bank_next_takes_any_function(h, function):
    """Stomp, SnpshtUp, SnpshtDn, snapshot k: whatever FS4 does, its press waits for the release (the user's choice)."""
    h.settings[FS_MODE] = SNAPSHOT_MODE
    h.hold_action(4, BANK_NEXT)
    h.function(3, function)
    h.run(*held(15))
    assert h.snap_calls == [(69, 14)]


@pytest.mark.parametrize('n, code', [(1, 12), (2, 13), (3, 14)])
def test_in_snapshot_mode_fs1_to_fs3s_bank_next_leave_stock(h, n, code):
    """FS1..FS3's holds are More snapshots' own bank picks."""
    h.settings[FS_MODE] = SNAPSHOT_MODE
    h.hold_action(n, BANK_NEXT)
    assert h.run(*held(code)) == (held(code), 0) and h.snap_calls == []


@pytest.mark.parametrize('n, code, action', [(4, 15, TUNER), (5, 16, FS6)])
def test_in_snapshot_mode_fs4s_and_fs5s_other_holds_act_with_no_bank_step(h, n, code, action):
    """FS4/FS5 hold in every footswitch mode; only FlexBnk> steps More snapshots' banks."""
    h.settings[FS_MODE] = SNAPSHOT_MODE
    h.hold_action(n, action)
    assert h.run(*held(code))[0] == [(code, RELEASE)] and h.snap_calls == []


def test_in_preset_mode_fs4s_bank_next_stays_stock(h):
    h.settings[FS_MODE] = 2
    h.hold_action(4, BANK_NEXT)
    assert h.run(*held(15)) == (held(15), 0) and h.snap_calls == []


def test_in_snapshot_mode_a_momentary_fs4_stays_stock(h):
    h.settings[FS_MODE] = SNAPSHOT_MODE
    h.hold_action(4, BANK_NEXT)
    h.momentary.add(3)
    assert h.run(*held(15)) == (held(15), 0) and h.snap_calls == []


def test_without_more_snapshots_snapshot_mode_stays_stock(m4emu):
    h = Handler(m4emu, snap_banks=False)
    h.settings[FS_MODE] = SNAPSHOT_MODE
    h.hold_action(4, BANK_NEXT)
    assert h.run(*held(15)) == (held(15), 0) and h.snap_calls == []


def test_cc71_11_in_snapshot_mode_steps_more_snapshots_banks_and_keeps_the_mode(h, m4emu):
    """The caller's 11 comes back, which it ignores as it does 6 and up: Snapshot mode stays, and so does the Stomp bank."""
    use_banks(h, 1)
    h.settings[FS_MODE] = SNAPSHOT_MODE
    assert cc71(h, m4emu, 11) == (0, 11)
    assert h.snap_calls == [(69, 14)] and live_bank(h) == 0


def test_cc71_6_to_8_in_snapshot_mode_still_pick_a_stomp_bank_and_stomp_mode(h, m4emu):
    h.settings[FS_MODE] = SNAPSHOT_MODE
    assert cc71(h, m4emu, 7) == (0, 0) and live_bank(h) == 1 and h.snap_calls == []


def test_cc71_11_without_more_snapshots_moves_the_stomp_bank_from_any_mode(m4emu):
    h = Handler(m4emu, snap_banks=False)
    use_banks(h, 1)
    h.settings[FS_MODE] = SNAPSHOT_MODE
    assert cc71(h, m4emu, 11) == (0, 0) and live_bank(h) == 1 and h.snap_calls == []


@pytest.mark.firmware
def test_only_a_build_with_more_snapshots_calls_the_midi_cc_handler_from_long_press():
    """SNAP_BANKS follows the build: long press holds the CC handler's address only beside More snapshots."""
    handler = struct.pack('<I', long_press.CC_HANDLER | 1)
    with_snaps = bytes(built_e0({'HX_LONG_PRESS': '1', 'HX_MORE_SNAPSHOTS': '1'})).count(handler)
    alone = bytes(built_e0({'HX_LONG_PRESS': '1'})).count(handler)
    stock = bytes(built_e0({})).count(handler)
    assert with_snaps > alone == stock


def test_in_snapshot_mode_fs4s_bank_next_checks_its_own_momentary_in_any_stomp_bank(h):
    """Snapshot mode's FS4/FS5 are no bank's switches: the momentary check stays with a later Stomp bank live too."""
    set_bank(h, 1)
    h.settings[FS_MODE] = SNAPSHOT_MODE
    h.hold_action(4, BANK_NEXT)
    h.momentary.add(3)
    assert h.run(*held(15)) == (held(15), 0) and h.snap_calls == []

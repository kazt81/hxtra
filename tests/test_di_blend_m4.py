"""tools/features/di_blend.py and src/m4/di_blend.s in unicorn: the owned send of one node parameter. Path A's Output node's Level
(index 1) and its DI Blend knob (index 3) go to the stock function, whose result goes back; Level is noted when it worked, the
knob always (the stock function fails it with -3, and the UI needs that failure to keep a turned value). After either, the DI
level (knob + Level, dB) goes to the DSP inside USB Input Trim as 130000 + 100 * dB (100000 with the knob at its bottom), only
when it changed. Every other call reaches the stock function as it came, stack arguments too.
db_load, at the end of the value loops of a preset entry's apply (0x28e0d0bc in 0x28e0cc80): for path A's Output it takes the
knob from the entry (key 2 and key 3 at least 4, the knob's type) into the node's slot and sends the knob the node then holds."""
import struct

import pytest

import features
import patch_menu as pm
import setting_ids
from features import di_blend as db
from firmware import branch_target, built, reader, stock_e0
from test_usb_monitor import DST, IO_FIRST, IO_KEYS, IO_LABELS, LABEL, stock_code

MODS = features.load()
IDS = setting_ids.by_name()
MOD = 0x28e60000
STOCK = 0x28e70000                          # stands in for the moved prologue of SET_PARAM
GET_VALUE, PARAM_FIND, PARAM_SEND = 0x28e1f844, 0x28df35a0, 0x28df35e8
TRIM_NAME, TRIM_ID, TRIM_TYPE = 4209, 0x99, 1       # usbInGain0_1, USB In 1/2 Trim, a stand-in for its store's type
DATA = 0x30000000
CTX, APPS, PCTX, VAL, INST, HANDLE = DATA, DATA + 0x100, DATA + 0x8000, DATA + 0x9000, 0x7777, 0x5150
OUT_A, OUT_B, BLOCK = 7, 9, 3               # node handles: path A's Output, path B's, a block
NODE_FIND = 0x28dfa794
MODEL = CTX - 0x43fc                        # the model: ctx = model + 0x43fc
NODE, DESC, REC = DATA + 0xa000, DATA + 0xb000, DATA + 0xc001     # the entry unaligned, as in the load buffer
FLOAT = 3                                   # the value type of the knob's slot here
STACK_TOP = 0x28f00000
_code = {}


def f2u(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


class DI:
    def __init__(self, m4emu):
        if 'db' not in _code:
            _code['db'] = m4emu.assemble('src/m4/di_blend.s', MODS, IDS)
        code, self.sym = _code['db']
        self.m = m4emu.M4(code, MOD)
        self.stock_result, self.has_param, self.send_result, self.trim = 0, True, 0, -6.0
        self.stocked, self.sent = [], []
        self.m.stub(STOCK, self.stock)
        self.m.stub(PARAM_FIND, self.find)
        self.m.stub(PARAM_SEND, self.param)
        self.m.stub(GET_VALUE, self.get_value)
        self.m.stub(NODE_FIND, self.node_find)
        self.found = 0
        self.m.map(DATA, 0x10000)
        self.m.u32(CTX, APPS)
        self.m.u32(CTX + 0xc, PCTX - 4)
        self.m.u32(APPS + 0x2a4, OUT_A)
        self.m.u32(APPS + 0x150 + 0x2a4, OUT_B)
        self.m.u32(APPS + 0xac8, INST)

    def stock(self, m):
        self.stocked.append((m.reg('r0'), m.reg('r1'), m.reg('r2'), m.reg('r3'), *m.stack_args(2)))
        m.reg('r0', self.stock_result & 0xffffffff)

    def find(self, m):
        assert (m.reg('r0'), m.reg('r1'), m.reg('r2')) == (PCTX, INST, TRIM_NAME), 'USB Input Trim, usbInGain0_1'
        if self.has_param:
            m.u32(m.reg('r3'), HANDLE)
        m.reg('r0', 0 if self.has_param else 0xfffffffd)

    def param(self, m):
        assert (m.reg('r0'), m.reg('r1'), m.reg('r2')) == (PCTX, INST, HANDLE)
        self.sent.append(struct.unpack('<Bxxxf', m.read(m.reg('r3'), 8)))
        m.reg('r0', self.send_result & 0xffffffff)

    def get_value(self, m):
        assert m.reg('r0') == TRIM_ID
        if self.trim is None:
            m.reg('r0', 0xffffffff)
        else:
            m.write(m.reg('r1'), struct.pack('<If', TRIM_TYPE, self.trim))
            m.reg('r0', 0)

    def node_find(self, m):
        assert (m.reg('r0'), m.reg('r1')) == (CTX, OUT_A), "path A's Output node by its handle"
        if self.found == 0:
            m.u32(m.reg('r2'), NODE)
        m.reg('r0', self.found & 0xffffffff)

    def node(self, count=4, kind=5, knob=-120.0, knob_type=FLOAT):
        """Path A's Output node: its kind, how many values it has, the knob's slot."""
        self.m.write(NODE, bytes(0x100))
        self.m.u8(NODE + 5, kind)
        self.m.u32(NODE + 0x3c, count)
        self.m.u8(NODE + 0xd0, knob_type)
        self.m.u32(NODE + 0xd4, f2u(knob))

    def knob(self):
        return struct.unpack('<f', self.m.read(NODE + 0xd4, 4))[0]

    def load(self, values, key2=None, key3=None, kind=1, path=0, types=None):
        """db_load as at 0x28e0d0bc, after an entry with values (key 2 and key 3 by default their count) -> r0-r3 after it."""
        self.m.write(DESC, struct.pack('<B3xI', kind, path))
        types = types or [FLOAT] * len(values)
        n = len(values)
        rec = bytes([1, 0, 0, 0, 0, 0, n if key2 is None else key2, n if key3 is None else key3])
        rec += b''.join(struct.pack('<Bf', t, v) for t, v in zip(types, values))
        self.m.write(REC, rec.ljust(0x122, b'\xee'))
        for i, r in enumerate(('r1', 'r2', 'r3')):
            self.m.reg(r, 0x2001 + i)
        r0 = self.m.call(MOD + self.sym['db_load'], 0x55, regs={'r4': DESC, 'r5': MODEL, 'r6': REC})
        return r0, self.m.reg('r1'), self.m.reg('r2'), self.m.reg('r3')

    def set(self, node, index, value, flag=1, r2=0x22):
        """db_set as the owned SET_PARAM(CTX, node, r2, index, [sp] flag, [sp + 4] &value) -> its result (signed)."""
        self.m.write(VAL, struct.pack('<Bxxxf', 3, value))
        self.m.u32(STACK_TOP, flag)
        self.m.u32(STACK_TOP + 4, VAL)
        self.m.reg('r12', STOCK | 1)
        r = self.m.call(MOD + self.sym['db_set'], CTX, node, r2, index)
        return r - (1 << 32) if r & 0x80000000 else r


@pytest.fixture
def di(m4emu):
    return DI(m4emu)


def code(db):
    return 130000.0 + 100.0 * db


@pytest.mark.parametrize('node, index', [(OUT_A, 0), (OUT_A, 2), (OUT_B, 1), (OUT_B, 3), (BLOCK, 1), (BLOCK, 3)])
def test_everything_else_goes_through(di, node, index):
    di.stock_result = -21
    assert di.set(node, index, -10.0, flag=5) == -21, "the stock function's result"
    assert di.stocked == [(CTX, node, 0x22, index, 5, VAL)], 'the registers and the stack arguments as they came'
    assert di.sent == []


@pytest.mark.parametrize('result', [-3, 0])
def test_the_knob_goes_to_the_stock_function_and_to_the_dsp(di, result):
    di.stock_result = result
    assert di.set(OUT_A, 3, -12.0, flag=5) == result, "the stock function's result: -3 on the unit, which keeps the turn"
    assert di.stocked == [(CTX, OUT_A, 0x22, 3, 5, VAL)]
    assert di.sent == [(TRIM_TYPE, code(-12.0))], 'noted whatever the stock function says'


def test_level_goes_on_and_the_di_follows_it(di):
    di.stock_result = 4
    assert di.set(OUT_A, 1, -10.0) == 4
    assert di.stocked == [(CTX, OUT_A, 0x22, 1, 1, VAL)]
    assert di.sent == [(TRIM_TYPE, 100000.0)], 'the first send: Off'
    di.set(OUT_A, 3, -6.0)
    di.set(OUT_A, 1, 3.5)
    assert di.sent[1:] == [(TRIM_TYPE, code(-16.0)), (TRIM_TYPE, code(-2.5))]


@pytest.mark.parametrize('knob, level, sent', [(-120.0, 0.0, 100000.0), (-119.6, 20.0, 100000.0), (-119.0, -120.0, code(-239.0)),
                                               (6.0, 20.0, code(26.0)), (0.0, -0.01, code(-0.01)),
                                               (-200.0, -120.0, 100000.0), (30.0, 20.0, code(40.0))])
def test_the_code(di, knob, level, sent):
    di.set(OUT_A, 1, level)
    di.set(OUT_A, 3, knob)
    assert di.sent[-1][1] == pytest.approx(sent, abs=0.01), 'the code the DSP holds last'


def test_only_a_change_is_sent(di):
    di.set(OUT_A, 3, -12.0)
    di.set(OUT_A, 3, -12.0)
    di.set(OUT_A, 3, -120.0)
    di.set(OUT_A, 1, -20.0)                 # Off stays Off
    di.set(OUT_A, 1, -20.0)
    assert [v for _, v in di.sent] == [code(-12.0), 100000.0]


def test_a_failed_level_is_not_noted(di):
    di.set(OUT_A, 3, -12.0)
    di.stock_result = -3
    assert di.set(OUT_A, 1, -30.0) == -3
    assert [v for _, v in di.sent] == [code(-12.0)]


@pytest.mark.parametrize('what', ['no trim parameter', 'the send fails'])
def test_an_unsent_code_goes_again(di, what):
    if what == 'no trim parameter':
        di.has_param = False
    else:
        di.send_result = -5
    di.set(OUT_A, 3, -12.0)
    di.has_param, di.send_result = True, 0
    di.set(OUT_A, 3, -12.0)
    assert [v for _, v in di.sent][-1] == code(-12.0)
    assert len([v for _, v in di.sent if v == code(-12.0)]) == (1 if what == 'no trim parameter' else 2)


def test_no_trim_stored_sends_type_0(di):
    di.trim = None
    di.set(OUT_A, 3, -12.0)
    assert di.sent == [(0, code(-12.0))]


@pytest.mark.firmware
def test_trim_id_is_usb_in_1_2_trim(m4emu):
    """TRIM_ID, whose type db_send sends with the code, is USB In 1/2 Trim, the I/O setting whose app parameter is usbInGain0_1,
    as in tests/test_usb_monitor.py: its label in IO_LABELS and its key in IO_KEYS. ID 3, which db_send read before, is the main
    store's Send/Return R."""
    read = reader(stock_e0())
    assert read(IO_LABELS + pm.NAME_LEN * (TRIM_ID - IO_FIRST), pm.NAME_LEN).split(b'\0')[0] == b'Trim\nUSB In 1/2'
    assert struct.unpack('<i', read(IO_KEYS + 4 * (TRIM_ID - IO_FIRST), 4)) == (TRIM_NAME,)
    m = stock_code(m4emu)
    for pid, label in ((TRIM_ID, b'Trim\nUSB In 1/2'), (3, b'Return R\nSend/')):
        m.write(DST, b'\0' * pm.NAME_LEN)
        assert m.call(LABEL, pid, DST, pm.NAME_LEN) == 0
        assert m.read(DST, pm.NAME_LEN).split(b'\0')[0] == label, hex(pid)


def test_a_preset_brings_the_knob(di):
    di.node()
    di.set(OUT_A, 1, -10.0)                 # the value loop before: Level
    assert di.load([0.5, -10.0, 0, -6.0]) == (0x55, 0x2001, 0x2002, 0x2003), 'every register as it came'
    assert di.knob() == -6.0, 'in the node: the UI, the edit buffer and a save read it there'
    assert di.sent[-1] == (TRIM_TYPE, code(-16.0)), 'knob + Level to the DSP'
    assert di.stocked == [(CTX, OUT_A, 0x22, 1, 1, VAL)], 'no SET_PARAM for the knob'


def test_a_stock_preset_turns_it_off(di):
    di.node()
    di.set(OUT_A, 3, -12.0)                 # turned before: the DSP plays it
    di.node(knob=-120.0)                    # the load's new node: the default
    di.load([0.5, 0.0, 0])
    assert di.knob() == -120.0
    assert di.sent[-1] == (TRIM_TYPE, 100000.0), 'Off, not the last turn'


@pytest.mark.parametrize('why, kw', [('key 2 below 4', dict(key2=3)), ('key 3 below 4: the second page', dict(key3=3)),
                                     ("not the knob's type", dict(types=[FLOAT] * 3 + [1]))])
def test_an_entry_without_a_knob_keeps_the_node(di, why, kw):
    di.node(knob=-30.0)
    di.load([0.5, 0.0, 0, -6.0], **kw)
    assert di.knob() == -30.0
    assert di.sent == [(TRIM_TYPE, code(-30.0))], "the node's knob goes to the DSP"


@pytest.mark.parametrize('why, kind, path', [('path B', 1, 1), ('dsp 1', 1, 2), ('an Input', 0, 0), ('a block', 6, 0),
                                             ('a Merge', 3, 0)])
def test_other_entries_go_by(di, why, kind, path):
    di.node()
    assert di.load([0.5, 0.0, 0, -6.0], kind=kind, path=path) == (0x55, 0x2001, 0x2002, 0x2003)
    assert di.knob() == -120.0 and di.sent == [] and di.m.calls(NODE_FIND) == []


@pytest.mark.parametrize('why', ['no node', 'not an Output node', 'no knob on it'])
def test_no_knob_node_goes_by(di, why):
    if why == 'no node':
        di.found = -21
    di.node(kind=1 if why == 'not an Output node' else 5, count=3 if why == 'no knob on it' else 4)
    di.load([0.5, 0.0, 0, -6.0])
    assert di.knob() == -120.0 and di.sent == []


@pytest.mark.firmware
def test_firmware():
    read, on = built({'HX_DI_BLEND': '1'}, MODS)
    assert 'di_blend' in on and db.WEB == 'dsp' and db.FLAG == 'HX_DI_BLEND'
    hw = read(db.SET_PARAM, 4)
    assert hw != db.SET_PARAM_STOCK and branch_target(db.SET_PARAM, hw) > db.SET_PARAM, 'SET_PARAM goes to the handler'
    stub = branch_target(db.LOAD_END, read(db.LOAD_END, 4))
    assert stub > db.LOAD_END, "the end of the value loops goes to db_load's stub"
    assert struct.unpack('<2H', read(stub, 4))[1] & 0xd000 == 0xd000, 'a bl to db_load (laid out before the stub)'
    stock = branch_target(stub + 4, read(stub + 4, 4))
    assert read(stock, 4) == db.LOAD_END_STOCK, 'then the stock ldr.w r11, [sp, #0xc] ...'
    assert branch_target(stock + 4, read(stock + 4, 4)) == db.LOAD_END + 4, '... and back to mov r3, r0'
    for fn, stock in ((db.INFO, db.INFO_STOCK), (db.MAP, db.MAP_STOCK)):
        hw = read(fn, 4)
        assert hw != stock and branch_target(fn, hw) > fn, f'{fn:#x} goes to its stub'
    hw = read(db.SEL, 4)
    assert hw != db.SEL_STOCK and branch_target(db.SEL, hw) > db.SEL, 'SEL goes to its stub'
    for site, stock in ((db.MIDI, db.MIDI_READ), (db.PICK, db.SEL), (db.FIND, db.FIND_CHECK), (db.REDRAW, db.REDRAW_CHECK)):
        assert branch_target(site, read(site, 4)) > db.FIND_CHECK, f'the call at {site:#x} goes to its handler, not {stock:#x}'


INFO, OUTV = DATA + 0xd001, DATA + 0xd100   # the block info unaligned at +1 as the stock builds it; the mapper's out
MAP_MODEL = 0x28df0280
VIEW_STOCK = 0x28e71000                     # stands in for the moved prologues of the info builder and the mapper


class View(DI):
    """db_info and db_map with the stock functions stubbed: the info builder fills the info, the mapper the out."""

    def __init__(self, m4emu):
        super().__init__(m4emu)
        self.preset, self.shown, self.info_result, self.model = 517, 4, 0, 0
        self.out = (0, 0)
        self.m.stub(VIEW_STOCK, self.stock_view)
        self.m.stub(MAP_MODEL, self.map_model)
        self.checked = []
        self.m.stub(db.FIND_CHECK, lambda m: (self.checked.append((m.reg('r0'), m.reg('r2'), m.reg('r3'), m.u32(m.reg('r2') + 4))),
                                              m.reg('r0', 0)))

    def stock_view(self, m):
        self.stocked.append((m.reg('r0'), m.reg('r1'), m.reg('r2')))
        if self.mode == 'info':
            m.write(m.reg('r2'), bytes(0x34))
            m.write(m.reg('r2') + 1, struct.pack('<I', self.preset))
            m.u32(m.reg('r2') + 0x14, self.shown)
            m.reg('r0', self.info_result & 0xffffffff)
        elif self.mode == 'sel':
            self.stocked[-1] = (m.reg('r0'), m.reg('r1'), m.reg('r3'), *m.stack_args(4))
            out = m.stack_args(4)[3]
            m.u32(out + 4, self.out[0])
            m.u8(out + 8, self.out[1])
        else:
            m.u32(m.reg('r2') + 4, self.out[0])
            m.u8(m.reg('r2') + 8, self.out[1])

    def map_model(self, m):
        m.u8(m.reg('r0'), self.model)
        m.reg('r0', 517)

    def info(self):
        self.mode = 'info'
        self.m.reg('r12', VIEW_STOCK | 1)
        r = self.m.call(MOD + self.sym['db_info'], 0x11, 0x22, INFO)
        return (r - (1 << 32) if r & 0x80000000 else r), struct.unpack('<I', self.m.read(INFO + 0x14, 4))[0]

    def map(self, ui, index, flag=0, shown=3):
        self.mode = 'map'
        self.m.write(INFO, bytes(0x34))
        self.m.write(INFO + 1, struct.pack('<I', self.preset))
        self.m.write(INFO + 0x14, struct.pack('<I', shown))
        self.out = (index, flag)
        self.m.reg('r12', VIEW_STOCK | 1)
        self.m.call(MOD + self.sym['db_map'], ui, INFO, OUTV)
        assert self.stocked[-1] == (ui, INFO, OUTV), 'the stock mapper first, with the arguments as they came'
        return struct.unpack('<I', self.m.read(OUTV + 4, 4))[0], self.m.read(OUTV + 8, 1)[0]


    MIDI_INFO, MIDI_PARAM = STACK_TOP + 0x84, STACK_TOP + 0x54     # the caller's frame: the info, the mapped parameter

    def midi(self, index, flag=0, shown=3):
        """db_midi as the bl at MIDI with the caller's frame -> (index, flag) MIDI_READ saw, and its result; checks the registers
        and stack arguments reached it untouched."""
        self.m.write(self.MIDI_INFO, bytes(0x34))
        self.m.write(self.MIDI_INFO + 1, struct.pack('<I', self.preset))
        self.m.u32(self.MIDI_INFO + 0x14, shown)
        self.m.write(self.MIDI_PARAM, struct.pack('<iIB', -2, index, flag))
        self.m.u32(STACK_TOP, 0xaa)
        self.m.u32(STACK_TOP + 4, 0xbb)
        seen = []

        def read(m):
            seen.append((m.reg('r0'), m.reg('r1'), m.reg('r2'), m.reg('r3'), *m.stack_args(2), m.reg('lr')))
            seen.append((m.u32(m.reg('r2') + 4), m.read(m.reg('r2') + 8, 1)[0]))
            m.reg('r0', 0x1234)
        self.m.stub(db.MIDI_READ, read)
        r = self.m.call(MOD + self.sym['db_midi'], 0x11, 0x22, self.MIDI_PARAM, 0x44)
        assert seen[0][:6] == (0x11, 0x22, self.MIDI_PARAM, 0x44, 0xaa, 0xbb), 'the call as it came, stack arguments too'
        assert seen[0][6] & ~1 == 0x28ff0000, "the stock function returns to db_midi's caller"
        assert r == 0x1234, 'its result back'
        return seen[1]

    def words(self, shown):
        """The info's first three words and its out pointer as stack arguments at STACK_TOP."""
        self.m.write(STACK_TOP, struct.pack('<IIII', 0x22 | self.preset << 8, 0x33, 0x44, OUTV))

    def sel(self, ui, index, flag=0, shown=3, model=0):
        """db_sel as SEL(ui, shown, 0, model, words, &out), the stock map stubbed -> (index, flag)."""
        self.mode, self.out = 'sel', (index, flag)
        self.words(shown)
        self.stocked.clear()
        self.m.reg('r12', VIEW_STOCK | 1)
        self.m.call(MOD + self.sym['db_sel'], ui, shown, 0, model)
        assert self.stocked == [(ui, shown, model, 0x22 | self.preset << 8, 0x33, 0x44, OUTV)], 'the stock map as it came'
        return struct.unpack('<I', self.m.read(OUTV + 4, 4))[0], self.m.read(OUTV + 8, 1)[0]

    PICK_INFO = STACK_TOP + 0x24

    def pick(self, index, flag=0, shown=3, model=0):
        """db_pick as the bl at PICK in the refresh's frame, SEL stubbed to give (index, flag) -> (index, flag, the frame's shown)."""
        self.words(shown)
        self.m.write(self.PICK_INFO, bytes(0x34))
        self.m.write(self.PICK_INFO + 1, struct.pack('<I', self.preset))
        self.m.u32(self.PICK_INFO + 0x14, shown)
        self.m.u8(STACK_TOP + 0x17, model)
        seen = []

        def sel(m):
            seen.append((m.reg('r0'), *m.stack_args(4)))
            m.u32(OUTV + 4, index)
            m.u8(OUTV + 8, flag)
        self.m.stub(db.SEL, sel)
        self.m.call(MOD + self.sym['db_pick'], 2, shown, 0, model)
        assert seen == [(2, 0x22 | self.preset << 8, 0x33, 0x44, OUTV)], 'SEL with the stack arguments as they came'
        return struct.unpack('<I', self.m.read(OUTV + 4, 4))[0], self.m.read(OUTV + 8, 1)[0], self.m.u32(self.PICK_INFO + 0x14)

    FIND_INFO, FIND_PARAM = STACK_TOP + 0x2c, STACK_TOP + 0x20

    def find_ui(self, ui, shown=3):
        """db_find as the bl at FIND in the footswitch's frame -> the index FIND_CHECK sees for UI index ui."""
        self.m.write(self.FIND_INFO, bytes(0x34))
        self.m.write(self.FIND_INFO + 1, struct.pack('<I', self.preset))
        self.m.u32(self.FIND_INFO + 0x14, shown)
        self.m.write(self.FIND_PARAM, struct.pack('<iIB', -2, ui, 0))
        self.checked.clear()
        self.m.call(MOD + self.sym['db_find'], 0x11, 0x22, self.FIND_PARAM, 0)
        assert self.checked[0][:3] == (0x11, self.FIND_PARAM, 0), 'the call as it came'
        return self.checked[0][3]

    REDRAW_INDEX, REDRAW_INFO = STACK_TOP + 0x1c, STACK_TOP + 0x54

    def redraw(self, index, shown=3, model=0):
        """db_redraw as the bl at REDRAW in 0x28dc06b0's frame -> (the index the frame reads after it, REDRAW_CHECK's arguments)."""
        self.m.write(self.REDRAW_INFO, bytes(0x34))
        self.m.u32(self.REDRAW_INFO + 0x14, shown)
        self.m.u32(self.REDRAW_INDEX, index)
        seen = []
        self.m.stub(db.REDRAW_CHECK, lambda m: seen.append((m.reg('r0'), m.reg('r1'), m.reg('r2'), m.reg('r3'), m.stack_args(1)[0])))
        w0 = 0x01 | self.preset << 8
        self.m.write(STACK_TOP, struct.pack('<I', 0x55))
        self.m.call(MOD + self.sym['db_redraw'], w0, 0x22, 0x33, model)
        assert seen == [(w0, 0x22, 0x33, model, 0x55)], 'REDRAW_CHECK with the arguments as they came'
        return self.m.u32(self.REDRAW_INDEX)


@pytest.fixture
def view(m4emu):
    return View(m4emu)


def test_the_output_shows_three_knobs(view):
    assert view.info() == (0, 3), "OutputMain's shown count 4 -> 3, the stock result back"
    assert view.stocked == [(0x11, 0x22, INFO)]


@pytest.mark.parametrize('why, kw', [('another model', dict(preset=518)), ('a stock count', dict(shown=2)),
                                     ('the builder failed', dict(info_result=-44))])
def test_other_infos_keep_their_count(view, why, kw):
    for k, v in kw.items():
        setattr(view, k, v)
    r, shown = view.info()
    assert (r, shown) == (view.info_result, view.shown), why


@pytest.mark.parametrize('ui, index, want', [(0, 0, 0), (1, 1, 1), (2, 2, 3)])
def test_the_ui_skips_select(view, ui, index, want):
    assert view.map(ui, index) == (want, 0), 'Pan, Level, then the knob (index 3)'


@pytest.mark.parametrize('why, kw, model', [('a special knob (flag 1)', dict(flag=1), 0),
                                            ('a count db_info did not lower', dict(shown=4), 0),
                                            ('the second model shown', {}, 1)])
def test_other_maps_stay(view, why, kw, model):
    view.model = model
    assert view.map(2, 2, **kw) == (2, kw.get('flag', 0)), why


def test_other_models_stay(view):
    view.preset = 518
    assert view.map(2, 2) == (2, 0)


@pytest.mark.parametrize('index, want', [(0, 0), (1, 1), (2, 3)])
def test_midi_skips_select(view, index, want):
    assert view.midi(index) == (want, 0), 'CC 75-77: Pan, Level, then the knob (index 3)'


@pytest.mark.parametrize('why, kw, model, preset', [('a special knob (flag 1)', dict(flag=1), 0, 517),
                                                    ('a count db_info did not lower', dict(shown=4), 0, 517),
                                                    ('the second model shown', {}, 1, 517), ('another model', {}, 0, 518)])
def test_other_midi_knobs_stay(view, why, kw, model, preset):
    view.model, view.preset = model, preset
    assert view.midi(2, **kw) == (2, kw.get('flag', 0)), why


@pytest.mark.parametrize('ui, want', [(0, (0, 0)), (1, (1, 0)), (2, (3, 0))])
def test_assignment_skips_select(view, ui, want):
    assert view.sel(ui, ui) == want, 'the Controller Assign page: Pan, Level, then the knob'


@pytest.mark.parametrize('why, kw, preset', [('a special knob (flag 1)', dict(flag=1), 517), ('a stock count', dict(shown=4), 517),
                                             ('the second model', dict(model=1), 517), ('another model', {}, 518)])
def test_other_assignments_stay(view, why, kw, preset):
    view.preset = preset
    assert view.sel(2, 2, **kw) == (2, kw.get('flag', 0)), why


def test_the_refresh_keeps_the_knob(view):
    assert view.pick(3) == (3, 0, 4), 'the frame counts the knob, so the refresh keeps it selected'


@pytest.mark.parametrize('why, kw, preset', [('below the count', dict(index=1), 517), ('a special knob', dict(index=3, flag=1), 517),
                                             ('a stock count past it', dict(index=4, shown=4), 517),
                                             ('another model', dict(index=3), 518), ('the second model', dict(index=3, model=1), 517)])
def test_other_refreshes_stay(view, why, kw, preset):
    view.preset = preset
    shown = kw.get('shown', 3)
    assert view.pick(**kw) == (kw['index'], kw.get('flag', 0), shown), why


def test_a_turn_redraws_the_knob(view):
    assert [view.redraw(i) for i in range(4)] == [0, 1, 2, 2], 'the knob (index 3) redraws at the UI index 2'


@pytest.mark.parametrize('why, kw', [('stock count', {'shown': 4}), ('second model', {'model': 1})])
def test_other_redraws_stay(view, why, kw):
    assert view.redraw(3, **kw) == 3, why


def test_other_models_redraw_as_stock(view):
    view.preset = 518
    assert view.redraw(3) == 3


def test_a_footswitch_finds_the_knob(view):
    assert [view.find_ui(ui) for ui in range(3)] == [0, 1, 3], 'its parameter 3 at the UI index 2'
    view.preset = 518
    assert view.find_ui(2) == 2, 'other models as stock'


@pytest.fixture(scope='module')
def built_e0():
    from firmware import menu_entry0, stock_e0
    new, _ = menu_entry0(stock_e0(), MODS, {'HX_DI_BLEND': '1'}, IDS)
    return new


class Image:
    """The built Entry 0's code in unicorn: the stock info builder and mapper as they run on the unit, through the stubs to db_info
    and db_map and back into the moved prologues; only the helpers they call are stubbed."""
    FIND, COUNTS, MEMSET, IS_SPECIAL, NODE = 0x28e01d30, 0x28de8f28, 0x10001328, 0x28e0268c, 0x28e099c4
    SRC, SRC2, INF, OUT = 0x28e80000, 0x28e80100, 0x28e80201, 0x28e80300

    def __init__(self, m4emu, e0, counts=(4, 4), model=0):
        import patch_amp as pa
        segs = [s for s in pa._parse_e0_segments(e0) if 0x28000000 <= s[3] < 0x29000000]
        _, poff, slen, dst, _ = segs[0]
        self.m = m4emu.M4(e0[poff:poff + slen], dst)
        for _, poff, slen, dst, _ in segs[1:]:
            self.m.load(dst, e0[poff:poff + slen])
        self.m.load(self.SRC, bytes(0x400))
        self.counts, self.model = counts, model
        self.m.stub(self.FIND, lambda m: (m.u32(m.reg('r1'), m.reg('r0') + 0x10000), m.reg('r0', 0)))
        self.m.stub(self.COUNTS, self.row)
        self.m.stub(self.MEMSET, lambda m: m.write(m.reg('r0'), bytes([m.reg('r1') & 0xff]) * m.reg('r2')))
        self.block = 0
        self.m.stub(MAP_MODEL, lambda m: (m.u8(m.reg('r0'), self.model), m.reg('r0', self.block)))
        self.m.stub(self.IS_SPECIAL, lambda m: m.reg('r0', 0))
        self.seen = []
        for fn in (db.MIDI_READ, db.FIND_CHECK):
            self.m.stub(fn, lambda m: self.seen.append((m.u32(m.reg('r2') + 4), m.read(m.reg('r2') + 8, 1)[0])))

    def row(self, m):
        shown, saved = self.counts
        m.write(m.reg('r1'), struct.pack('<5I', 0, 0, shown, 0, saved))
        m.reg('r0', 0)

    def view_info(self, preset):
        """0x28e0ed14, the unit's Edit view's info, for a block of model `preset` (no second model) -> (result, shown, saved)."""
        def node(m):
            m.write(m.reg('r1'), bytes(0x50))
            m.write(m.reg('r1'), b'\x01')
            m.u32(m.reg('r1') + 0xc, preset)
            m.u32(m.reg('r1') + 0x10, 0xffffffff)
            m.reg('r0', 0)
        if not getattr(self, '_node', False):
            self.m.stub(self.NODE, node)
            self._node = True
        self._preset = preset
        r = self.m.call(db.VIEW_INFO | 1, 0, self.INF)
        return r, self.m.u32(self.INF + 0x14), self.m.u32(self.INF + 0x1c)

    def block_info(self, preset):
        """0x28e0fafc, the info of a block (0x28e0fe94's other nodes; the unit draws the Edit view from it) -> (result, shown, saved)."""
        self.m.write(self.SRC, bytes(0x40))
        self.m.write(self.SRC, b'\x01')
        self.m.u32(self.SRC + 0xc, preset)
        self.m.u32(self.SRC + 0x10, 0xffffffff)
        r = self.m.call(db.BLOCK_INFO | 1, self.SRC, self.INF)
        return r, self.m.u32(self.INF + 0x14), self.m.u32(self.INF + 0x1c)

    def info(self, preset):
        """0x28e0fce4 for an Output of model `preset` (no second model) -> (result, shown, saved) in the info it builds."""
        self.m.u32(self.SRC + 0xc, preset)
        self.m.u32(self.SRC2 + 0xc, 0xffffffff)
        r = self.m.call(db.INFO | 1, self.SRC, self.SRC2, self.INF)
        return r, self.m.u32(self.INF + 0x14), self.m.u32(self.INF + 0x1c)

    def midi(self, index, flag=0):
        """The built bl at MIDI, with the info info() built in the caller's frame and the mapped parameter -> (index, flag)
        MIDI_READ gets."""
        handler = branch_target(db.MIDI, self.m.read(db.MIDI, 4))
        self.m.write(STACK_TOP + 0x84, self.m.read(self.INF, 0x34))
        self.m.write(STACK_TOP + 0x54, struct.pack('<iIB', -2, index, flag))
        self.seen.clear()
        self.m.call(handler, 0, 0, STACK_TOP + 0x54, 0)
        return self.seen[0]

    def sel(self, ui, model=0):
        """The built SEL (controller assignment's map) for UI index ui with the info info() built -> (index, flag)."""
        inf = self.m.read(self.INF, 0x34)
        shown, special = struct.unpack('<II', inf[0x14 + 0x14 * model:0x1c + 0x14 * model])
        self.m.write(STACK_TOP, inf[:12] + struct.pack('<I', self.OUT))
        self.m.write(self.OUT, bytes(12))
        self.m.call(db.SEL | 1, ui, shown, special, model)
        return self.m.u32(self.OUT + 4), self.m.read(self.OUT + 8, 1)[0]

    def pick(self, ui):
        """The built bl at PICK in the refresh's frame, with the info info() built -> (index, flag, the frame's shown)."""
        handler = branch_target(db.PICK, self.m.read(db.PICK, 4))
        inf = self.m.read(self.INF, 0x34)
        self.m.write(STACK_TOP + 0x24, inf)
        self.m.u8(STACK_TOP + 0x17, 0)
        out = STACK_TOP + 0x18
        self.m.write(STACK_TOP, inf[:12] + struct.pack('<I', out))
        self.m.write(out, bytes(12))
        self.m.call(handler, ui, struct.unpack('<I', inf[0x14:0x18])[0], struct.unpack('<I', inf[0x18:0x1c])[0], 0)
        return self.m.u32(out + 4), self.m.read(out + 8, 1)[0], self.m.u32(STACK_TOP + 0x24 + 0x14)

    def find_ui(self, ui):
        """The built bl at FIND in the footswitch's frame, with the info info() built -> the index FIND_CHECK sees."""
        handler = branch_target(db.FIND, self.m.read(db.FIND, 4))
        self.m.write(STACK_TOP + 0x2c, self.m.read(self.INF, 0x34))
        self.m.write(STACK_TOP + 0x20, struct.pack('<iIB', -2, ui, 0))
        self.seen.clear()
        self.m.call(handler, 0, 0, STACK_TOP + 0x20, 0)
        return self.seen[0][0]

    REFRESH, CTX, NODE_INFO, ASSIGNS, FIND_ASSIGN = 0x28dbc418, 0x28d92a98, 0x28e0fe94, 0x28d9608c, 0x28ddea7c
    VIEW = 0x28e80400

    def refresh(self, ui):
        """The built 0x28dbc418 (the Controller Assign page's refresh) with [view + 0x42] = ui, block 5 holding the info info()
        built -> ([view + 0x42] after, the (kind, index, flag) it looks the assignment up by)."""
        if not hasattr(self, 'found'):
            self.found = []
            self.m.stub(self.CTX, lambda m: m.reg('r0', 0x1111))
            self.m.stub(self.NODE_INFO, lambda m: (m.write(m.reg('r2'), m.read(self.INF, 0x34)), m.reg('r0', 0)))
            self.m.stub(self.ASSIGNS, lambda m: m.reg('r0', 0x2222))
            self.m.stub(self.FIND_ASSIGN, lambda m: (self.found.append((m.reg('r3') - (1 << 32), *m.stack_args(2))),
                                                     m.reg('r0', 0)))
        self.block, found = 5, self.found
        found.clear()
        self.m.write(self.VIEW, bytes(0x50))
        self.m.u8(self.VIEW + 0x42, ui)
        self.m.call(self.REFRESH | 1, self.VIEW)
        self.block = 0
        idx, flag = found[0][1], found[0][2] & 0xff
        return self.m.read(self.VIEW + 0x42, 1)[0], (found[0][0], idx, flag)

    def map(self, ui):
        """0x28dbe830 for UI index ui on the info info() built -> (index, flag)."""
        self.m.write(self.OUT, bytes(12))
        self.m.call(db.MAP | 1, ui, self.INF, self.OUT)
        return self.m.u32(self.OUT + 4), self.m.read(self.OUT + 8, 1)[0]


@pytest.mark.firmware
def test_the_built_output_view(m4emu, built_e0):
    im = Image(m4emu, built_e0)
    assert im.info(db.OUT_PRESET) == (0, 3, 4), 'shown 3, saved still 4: the preset keeps all four values'
    assert [im.map(ui) for ui in range(4)] == [(0, 0), (1, 0), (3, 0), (0, 1)], \
        'Pan, Level, DI Blend; a fourth UI index is past the shown ones (flag 1, as stock)'
    assert [im.midi(i) for i in range(3)] == [(0, 0), (1, 0), (3, 0)], 'CC 75-77 as the knobs'
    assert [im.sel(ui) for ui in range(4)] == [(0, 0), (1, 0), (3, 0), (0, 1)], 'controller assignment as the knobs'
    assert [im.pick(ui) for ui in range(3)] == [(0, 0, 3), (1, 0, 3), (3, 0, 4)], "the refresh keeps the knob's index 3"
    assert [im.find_ui(ui) for ui in range(3)] == [0, 1, 3], "a footswitch finds its parameter 3 at the UI's 2"
    assert [im.refresh(ui) for ui in range(3)] == [(0, (-2, 0, 0)), (1, (-2, 1, 0)), (2, (-2, 3, 0))], \
        "the whole refresh: the knob stays selected and its assignment is the knob's (index 3)"


@pytest.mark.firmware
def test_the_units_edit_view_has_three_knobs(m4emu, built_e0):
    # every builder of a block's info lowers the count: a build with db_info alone (0x28e0fce4) still showed select on the unit,
    # and so did one with 0x28e0ed14 too (2026-12-06)
    im = Image(m4emu, built_e0)
    assert im.view_info(db.OUT_PRESET) == (0, 3, 4)
    assert [im.map(ui) for ui in range(4)] == [(0, 0), (1, 0), (3, 0), (0, 1)]
    # the one the unit's Edit view draws from (2026-12-06: Pan, Level, DI Blend once this was hooked too)
    assert im.block_info(db.OUT_PRESET) == (0, 3, 4)
    assert [im.map(ui) for ui in range(4)] == [(0, 0), (1, 0), (3, 0), (0, 1)]
    assert Image(m4emu, built_e0, counts=(6, 6)).block_info(518) == (0, 6, 6)
    assert Image(m4emu, built_e0, counts=(6, 6)).view_info(518) == (0, 6, 6)
    assert Image(m4emu, built_e0, counts=(2, 2)).view_info(db.OUT_PRESET) == (0, 2, 2)


@pytest.mark.firmware
def test_the_refresh_needs_db_pick(m4emu, built_e0):
    """Counter-check: with PICK's stock call back (patched before loading: unicorn keeps code it ran), the refresh drops a selected
    DI Blend to Pan and looks up Pan's assignment."""
    import patch_amp as pa
    from patch_menu import bl
    e0 = bytearray(built_e0)
    for _, poff, slen, dst, _ in pa._parse_e0_segments(built_e0):
        if dst <= db.PICK < dst + slen:
            e0[poff + db.PICK - dst:poff + db.PICK - dst + 4] = bl(db.PICK, db.SEL)
    im = Image(m4emu, bytes(e0))
    im.info(db.OUT_PRESET)
    assert im.refresh(2) == (0, (-2, 0, 0))


@pytest.mark.firmware
def test_the_built_view_of_other_blocks(m4emu, built_e0):
    im = Image(m4emu, built_e0, counts=(6, 6))
    assert im.info(518) == (0, 6, 6)
    assert [im.map(ui) for ui in range(7)] == [(i, 0) for i in range(6)] + [(0, 1)], 'every other model as stock'
    assert [im.midi(i) for i in range(3)] == [(i, 0) for i in range(3)]
    assert [im.sel(ui) for ui in range(7)] == [(i, 0) for i in range(6)] + [(0, 1)]
    assert [im.pick(ui) for ui in range(3)] == [(i, 0, 6) for i in range(3)]
    assert [im.find_ui(ui) for ui in range(3)] == [0, 1, 2]
    im = Image(m4emu, built_e0, counts=(2, 2))
    assert im.info(db.OUT_PRESET) == (0, 2, 2), 'an Output model without the knob keeps its count'
    assert [im.map(ui) for ui in range(3)] == [(0, 0), (1, 0), (0, 1)]

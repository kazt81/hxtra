"""Virtual settings (tools/setting_ids.py VIRTUAL, src/m4/virtual_settings.s): the ledger, the engine's handlers run in unicorn against
fake container records, the stock facts they rest on (emulating the stock store write), and a build with virtual settings run end to
end in unicorn: the owned settings functions, and a knob turn through the stock turn handler and the stock step arithmetic."""
import os
import struct
import tempfile
import types
from dataclasses import replace

import pytest

import features
import m4asm
import patch_amp as pa
import patch_menu as pm
import setting_ids
from features import Setting, splash
from firmware import branch_target, menu_entry0, reader, stock_e0, stock_entry

MODS = features.load()
SETTINGS = {f'{features.name(m)}.{s.key}': s for m in MODS for s in getattr(m, 'SETTINGS', ())}
XL_SETTINGS = {f'{features.name(m)}.{s.key}': s for m in MODS for s in getattr(m, 'XL_SETTINGS', ())}
EXTRAS = {f'{features.name(m)}.{x.key}': x for m in MODS for x in getattr(m, 'EXTRAS', ())}
CLANG = pytest.mark.skipif(not os.path.exists(m4asm.CLANG), reason='no clang')

RECORDS, DIRTY, STORE_LOCK = 0x2845ee9c, 0x2845ee95, 0x2845ee88
MUTEX_LOCK, MUTEX_UNLOCK, MEMCPY = 0x28e24c00, 0x28e24bb0, 0x28e24c78
SETTINGS_CTX, STEP_MATH, CHANGED = 0x28e007ec, 0x28dfe6a8, 0x28dceb30
CLASS_ABOVE, CLASS_BELOW = 0x28e20254, 0x28e20260
TURN_STUB, TURN_EXIT, CLICK_STUB, CLICK_DONE = 0x28dcef96, 0x28dcef8e, 0x28dcee7a, 0x28dceeaa
FLOAT_ONE = 0x3f800000              # what an unset container holds, as type 3

POS = Setting('pos', b'Demo\nPosition', tuple(b'P%d' % i for i in range(5)), default=2)
DIR = Setting('dir', b'Demo\nDirection', (b'Normal', b'Reverse'))
WIDE = Setting('wide', b'Demo\nWide', tuple(b'%d' % i for i in range(200)), default=7)
VIRT = [(0xcc, POS), (0xcd, DIR), (0xce, WIDE)]
PACKING = {0xcc: (105, 0, 3), 0xcd: (105, 3, 1), 0xce: (116, 24, 8)}
FS4_FUNCTION, FLEX, KNOB_SETTER = 98, 12, 0x28e1f458   # FS4 Function: TAP/Tunr .. TogglEXP are 0..11; the extra value after them
FLAG_ID = setting_ids.EXTRA_FLAG | FS4_FUNCTION
EXTRA_VIRT = VIRT + [(FLAG_ID, Setting('flag', b'', (b'Off', b'On')))]
EXTRA_PACKING = {**PACKING, FLAG_ID: (110, 20, 1)}


def record(cid):
    return RECORDS + 40 * cid


# the ledger

def test_ledger_is_sound():
    assert setting_ids.virtual_problems() == []
    names = [name for *_, name, _ in setting_ids.VIRTUAL if name]
    assert len(names) == len(set(names)) and not set(names) & {name for _, name, _ in setting_ids.IDS}
    for vid, cid, bit, bits, name, _ in setting_ids.VIRTUAL:
        if name in EXTRAS:
            assert vid == setting_ids.EXTRA_FLAG | EXTRAS[name].stock, f'{name}: its flag is on 0x8000 | its stock ID'
        elif name:
            variants = [settings[name] for settings in (SETTINGS, XL_SETTINGS) if name in settings]
            assert variants and all(setting.max < 1 << bits for setting in variants), f'{name}: {bits} bits cannot hold its values'


def test_virtual_problems_finds_each_mistake():
    bad = [(0xcb, 105, 0, 4, 'a', ''), (0xcc, 104, 0, 4, 'b', ''), (0xcd, 105, 30, 4, 'c', ''),
           (0xce, 106, 0, 4, 'd', ''), (0xcf, 106, 3, 2, 'e', ''), (0xcf, 107, 0, 1, 'f', '')]
    problems = setting_ids.virtual_problems(bad)
    assert any('0xcb is not a virtual ID' in s for s in problems)
    assert any('104 is not a container' in s for s in problems)
    assert any('bits 30..33' in s for s in problems)
    assert any('bit 3 of 106' in s for s in problems)
    assert any('0xcf is listed twice' in s for s in problems)
    assert setting_ids.virtual_problems([(0xcc, 105, 0, 32, 'a', ''), (0xff, 116, 31, 1, None, '')]) == []
    assert setting_ids.virtual_problems([(0x8062, 110, 20, 1, 'x', '')]) == []
    for vid in (0x8000, 0x817e, 0x62):
        assert any(f'{vid:#x} is not a virtual ID' in s for s in setting_ids.virtual_problems([(vid, 110, 20, 1, 'x', '')]))


def test_packing_and_by_name_take_virtual_lines():
    entries = [(0xcc, 105, 0, 3, 'demo.pos', ''), (0xcd, 105, 3, 1, None, 'demo.dir until a72c76a')]
    assert setting_ids.packing(entries) == {0xcc: (105, 0, 3)}
    assert set(setting_ids.by_name().values()) >= {vid for vid, *_, name, _ in setting_ids.VIRTUAL if name}


def test_add_virtual_refuses_a_field_too_narrow_and_a_long_label():
    with pytest.raises(SystemExit, match='3 bits cannot hold its 200 values'):
        pm.add_virtual(None, [(0xce, WIDE)], {0xce: (116, 0, 3)})
    with pytest.raises(SystemExit, match='label is longer'):
        pm.add_virtual(None, [(0xcc, Setting('x', b'L' * 40, (b'a',)))], {0xcc: (105, 0, 1)})
    with pytest.raises(SystemExit, match='bit 0 of 105'):
        pm.add_virtual(None, [(0xcc, POS), (0xcd, DIR)], {0xcc: (105, 0, 3), 0xcd: (105, 0, 1)})
    assert pm.add_virtual(None, [], {}) is None


def test_virtual_inc_lists_the_table_and_labels():
    inc = pm.virtual_inc(VIRT, PACKING, {'get': 0x28e60000, 'limits': 0x28e60010, 'label': 0x28e60020})
    assert '.equ VIRT_FIRST, 0xcc\n' in inc and '.equ VIRT_LAST, 0xff\n' in inc and '.equ VIRT_COUNT, 3\n' in inc
    assert '.equ GET_STOCK, 0x28e60001\n' in inc and '.equ LABEL_STOCK, 0x28e60021\n' in inc
    assert '    .hword 0xce\n    .byte 116, 24, 8, 199, 7, 2\n' in inc
    assert inc.count('    .byte 68, 101, 109, 111, 10') == 3     # b'Demo\n', each label padded to 36 bytes


def test_virtual_inc_uses_the_device_addresses():
    addresses = {**pm.VIRTUAL_ADDRESSES, 'RECORDS': 0x28460000}
    inc = pm.virtual_inc(VIRT, PACKING, {}, addresses)
    assert '.equ RECORDS, 0x28460000\n' in inc
    assert '.equ STORE_LOCK, 0x2845ee88\n' in inc


# the engine in unicorn

CODE, TABLE, VIEW, DST, OUT, LIMITS = 0x28e60000, 0x28e70000, 0x28e71000, 0x28e72000, 0x28e73000, 0x28e74000
GET_STOCK, LIMITS_STOCK, LABEL_STOCK, TRAMPOLINE, DELTA = 0x28d90000, 0x28d90100, 0x28d90200, 0x28e78000, 0x28e79000


def assemble(virt=VIRT, packing=PACKING, stocks=None, addresses=pm.VIRTUAL_ADDRESSES, extras=()):
    if not os.path.exists(m4asm.CLANG):
        pytest.skip('no clang')
    stocks = stocks or {'get': GET_STOCK, 'limits': LIMITS_STOCK, 'label': LABEL_STOCK}
    with tempfile.TemporaryDirectory() as d:
        for name, text in (('hxtra.inc', pm.hxtra_inc(MODS, setting_ids.by_name())),
                           ('virtual.inc', pm.virtual_inc(virt, packing, stocks, addresses, extras))):
            with open(os.path.join(d, name), 'w') as f:
                f.write(text)
        return m4asm.assemble_module(os.path.join(pm.ROOT, 'src/m4/virtual_settings.s'), include=(d,))


class Engine:
    """virtual_settings.s in unicorn: fake container records, a step that adds the delta, and the stock exits as stubs."""

    def __init__(self, m4emu, addresses=pm.VIRTUAL_ADDRESSES, extras=False):
        self.addresses = addresses
        code, self.sym = assemble(EXTRA_VIRT, EXTRA_PACKING, extras=((FS4_FUNCTION, FLEX),)) if extras else assemble(addresses=addresses)
        self.m = m = m4emu.M4(code, CODE)
        for cid in (105, 110, 116):
            self.set(cid, 3, FLOAT_ONE)
        m.write(TABLE, struct.pack('<9H', 0xcc, 0xcd, 0x40, 0xce, 0xd0, pm.EMPTY_SLOT,      # pages 0 and 1
                                   FS4_FUNCTION, pm.EMPTY_SLOT, pm.EMPTY_SLOT))     # page 2
        for name in ('MUTEX_LOCK', 'MUTEX_UNLOCK', 'CHANGED', 'SETTINGS_CTX', 'CLASS_ABOVE', 'CLASS_BELOW',
                     'TURN_STUB', 'TURN_EXIT', 'CLICK_STUB', 'CLICK_DONE'):
            m.stub(addresses[name] & ~1)
        self.stock = 11                     # FS4 Function as stock keeps it: an int 0..11, set by the knob's store
        m.stub(LABEL_STOCK)
        m.stub(GET_STOCK, self._get_stock if extras else None)
        m.stub(LIMITS_STOCK, self._limits_stock if extras else None)
        if extras:
            m.stub(KNOB_SETTER, self._knob_setter)
        m.stub(addresses['MEMCPY'] & ~1, lambda m: m.write(m.reg('r0'), m.read(m.reg('r1'), m.reg('r2'))))
        m.stub(addresses['STEP_MATH'] & ~1, self._step)
        a = pm.Asm(TRAMPOLINE)              # the stock turn hands the delta over in r5
        a.h(0xb520)                         # push {r5,lr}
        a.movw_movt(5, DELTA)
        a.h(0x682d)                         # ldr r5,[r5]
        a.bl(self.va('virt_turn'))
        a.h(0xbd20)                         # pop {r5,pc}
        m.load(TRAMPOLINE, a.bytes())

    def _get_stock(self, m):
        if m.reg('r0') != FS4_FUNCTION:
            m.reg('r0', -3)
            return
        m.write(m.reg('r1'), struct.pack('<BxxxI', 2, self.stock))
        m.reg('r0', 0)

    def _limits_stock(self, m):
        assert m.reg('r0') == FS4_FUNCTION
        m.write(m.reg('r1'), struct.pack('<II' + 'BxxxI' * 4, 0, FS4_FUNCTION, 2, self.stock, 2, 0, 2, 11, 2, 1))

    def _knob_setter(self, m):
        assert (m.reg('r1'), m.reg('r3')) == (FS4_FUNCTION, 1)
        kind, self.stock = struct.unpack('<BxxxI', m.read(m.reg('r2'), 8))
        assert kind == 2

    def flag(self):
        return self.container(110)[1] >> 20 & 1 if self.container(110)[0] == 2 else 0

    def _step(self, m):
        lim, cur, delta = m.reg('r1'), m.reg('r2'), m.reg('r3')
        out = m.stack_args(1)[0]
        lo, hi = m.u32(lim + 0x14), m.u32(lim + 0x1c)
        v = m.u32(cur + 4) + (delta - (1 << 32) if delta >> 31 else delta)
        m.write(out, struct.pack('<BxxxI', 2, max(lo, min(hi, v))))
        m.reg('r0', 0)

    def va(self, sym):
        return CODE + self.sym[sym]

    def set(self, cid, kind, word):
        self.m.write(self.addresses['RECORDS'] + 40 * cid + 8, struct.pack('<BxxxI', kind, word))

    def container(self, cid):
        return struct.unpack('<BxxxI', self.m.read(self.addresses['RECORDS'] + 40 * cid + 8, 8))

    def get(self, pid):
        self.m.write(OUT, b'\xee' * 8)
        r0 = self.m.call(self.va('virt_get'), pid, OUT)
        return r0 - (1 << 32) if r0 >> 31 else r0, struct.unpack('<BxxxI', self.m.read(OUT, 8))

    def turn(self, slot, delta, page=0):
        self.m.u32(DELTA, delta)
        self.m.log.clear()
        self.m.call(TRAMPOLINE, VIEW, slot, TABLE, page)
        return [at for at, _ in self.m.log]


def test_get_reads_defaults_while_the_container_is_unset(m4emu):
    e = Engine(m4emu)
    assert e.get(0xcc) == (0, (2, 2)) and e.get(0xcd) == (0, (2, 0)) and e.get(0xce) == (0, (2, 7))
    assert e.m.log == []
    for kind, word in ((3, 0x40400000), (1, 1), (0, 0)):    # a float or a bool, as a restore with another type could leave
        e.set(105, kind, word)
        assert e.get(0xcc) == (0, (2, 2)), kind


def test_get_reads_each_field_and_the_default_above_max(m4emu):
    e = Engine(m4emu)
    e.set(105, 2, 4 | 1 << 3 | 0xfffffff0)
    e.set(116, 2, 199 << 24 | 0xffffff)
    assert e.get(0xcc)[1] == (2, 4) and e.get(0xcd)[1] == (2, 1) and e.get(0xce)[1] == (2, 199)
    e.set(105, 2, 7)                        # 7 > Position's max 4: a value from another build
    assert e.get(0xcc)[1] == (2, 2)
    e.set(116, 2, 0xff << 24)
    assert e.get(0xce)[1] == (2, 7)


def test_get_leaves_other_ids_to_stock_and_unused_virtual_ids_unknown(m4emu):
    e = Engine(m4emu)
    for pid in (0x40, 0xcb, 0x100, 0x17d):
        e.m.log.clear()
        e.m.call(e.va('virt_get'), pid, OUT)
        assert [at for at, _ in e.m.log] == [GET_STOCK] and e.m.reg('r0') == pid and e.m.reg('r1') == OUT
    assert e.get(0xd0)[0] == -3 and e.get(0xff)[0] == -3


def test_limits_fill_a_main_store_record(m4emu):
    e = Engine(m4emu)
    e.set(105, 2, 3)
    e.m.write(LIMITS, b'\xee' * 40)
    assert e.m.call(e.va('virt_limits'), 0xcc, LIMITS) == 0
    words = struct.unpack('<10I', e.m.read(LIMITS, 40))
    assert words[:2] == (0, 0xcc) and [w & 0xff for w in words[2::2]] == [2, 2, 2, 2]
    assert words[3::2] == (3, 0, 4, 2)      # value, min, max, default
    e.m.call(e.va('virt_limits'), 0x40, LIMITS)
    assert [at for at, _ in e.m.log] == [LIMITS_STOCK]
    assert e.m.call(e.va('virt_limits'), 0xd0, LIMITS) == 0xfffffffd


def test_class_is_the_main_store_and_other_ids_go_back_to_stock(m4emu):
    e = Engine(m4emu)
    e.m.write(DST, b'\xee')
    assert e.m.call(e.va('virt_class'), 0xcd, DST) == 0 and e.m.read(DST, 1) == b'\0'
    assert e.m.call(e.va('virt_class'), 0xd0, DST) == 0xfffffffd
    for pid, to in ((0x10, CLASS_BELOW), (0xcb, CLASS_BELOW), (0x100, CLASS_ABOVE), (0x17d, CLASS_ABOVE)):
        e.m.log.clear()
        e.m.call(e.va('virt_class'), pid, DST)
        assert [at for at, _ in e.m.log] == [to] and e.m.reg('r0') == pid


def test_label_copies_the_asked_length(m4emu):
    e = Engine(m4emu)
    e.m.write(DST, b'\xee' * 40)
    assert e.m.call(e.va('virt_label'), 0xcd, DST, 0x21) == 0
    assert e.m.read(DST, 40) == b'Demo\nDirection'.ljust(0x21, b'\0') + b'\xee' * 7
    e.m.call(e.va('virt_label'), 0xcc, DST, 100)
    assert e.m.read(DST, 37) == b'Demo\nPosition'.ljust(36, b'\0') + b'\xee'
    e.m.log.clear()
    e.m.call(e.va('virt_label'), 0x30, DST, 0x21)
    assert [at for at, _ in e.m.log] == [LABEL_STOCK]
    assert e.m.call(e.va('virt_label'), 0xd0, DST, 0x21) == 0xfffffffd


def test_turn_steps_stores_and_repaints(m4emu):
    e = Engine(m4emu)
    calls = e.turn(0, 1)
    assert e.container(105) == (2, 3)       # Position 2 -> 3; Direction keeps its default, 0, in bit 3
    assert e.m.read(DIRTY, 1) == b'\1'
    assert calls == [SETTINGS_CTX, STEP_MATH, MUTEX_LOCK, MUTEX_UNLOCK, CHANGED, TURN_EXIT]
    assert e.m.calls(MUTEX_LOCK)[0][0] == STORE_LOCK and e.m.calls(CHANGED)[0][:2] == (VIEW, 0xcc)
    e.turn(1, 1)
    assert e.container(105) == (2, 3 | 1 << 3)
    e.m.write(DIRTY, b'\0')
    assert e.turn(1, 5) == [SETTINGS_CTX, STEP_MATH, TURN_EXIT]        # at its max: no store, no repaint
    assert e.m.read(DIRTY, 1) == b'\0'
    e.turn(0, -9)
    assert e.container(105) == (2, 0 | 1 << 3)


@pytest.mark.parametrize('addresses', [pm.VIRTUAL_ADDRESSES, pm.VIRTUAL_ADDRESSES_XL], ids=['stomp', 'xl'])
def test_device_settings_addresses_control_store_and_navigation(m4emu, addresses):
    e = Engine(m4emu, addresses)
    assert e.get(0xcc) == (0, (2, 2))
    calls = e.turn(0, 1)
    assert e.container(105) == (2, 3)
    assert e.m.read(addresses['DIRTY'], 1) == b'\1'
    assert calls == [addresses[name] & ~1 for name in
                     ('SETTINGS_CTX', 'STEP_MATH', 'MUTEX_LOCK', 'MUTEX_UNLOCK', 'CHANGED', 'TURN_EXIT')]
    assert e.m.calls(addresses['MUTEX_LOCK'] & ~1)[0][0] == addresses['STORE_LOCK']
    assert e.turn(2, 1) == [addresses['TURN_STUB'] & ~1]


def test_turn_of_a_wide_field_keeps_the_others(m4emu):
    e = Engine(m4emu)
    e.set(116, 2, 0x00abcdef)
    e.turn(0, 100, page=1)
    assert e.container(116) == (2, 100 << 24 | 0xabcdef)


def test_turn_on_a_stock_or_empty_slot_is_the_stock_turn(m4emu):
    e = Engine(m4emu)
    for slot, page in ((2, 0), (1, 1), (2, 1)):     # ID 0x40, an unused virtual ID, an empty slot
        assert e.turn(slot, 1, page) == [TURN_STUB]
        assert e.m.calls(TURN_STUB) == [(VIEW, slot, TABLE, page)]
    assert e.container(105) == (3, FLOAT_ONE)


def test_click_resets_to_the_default(m4emu):
    e = Engine(m4emu)
    e.set(105, 2, 4)
    e.m.call(e.va('virt_click'), VIEW, 0, TABLE, 0)
    assert e.container(105) == (2, 2) and [at for at, _ in e.m.log] == [MUTEX_LOCK, MUTEX_UNLOCK, CLICK_DONE]
    e.m.log.clear()
    e.m.call(e.va('virt_click'), VIEW, 2, TABLE, 0)
    assert [at for at, _ in e.m.log] == [CLICK_STUB] and [e.m.reg(f'r{i}') for i in range(4)] == [VIEW, 2, TABLE, 0]


def test_a_store_into_an_unset_container_starts_from_every_default(m4emu):
    e = Engine(m4emu)
    e.m.call(e.va('virt_click'), VIEW, 1, TABLE, 0)  # Direction's reset writes the container; Position must stay 2
    assert e.container(105) == (2, 2)


def test_set_stores_a_field_clamps_to_max_and_refuses_other_ids(m4emu):
    e = Engine(m4emu)
    assert e.m.call(e.va('virt_set'), 0xcc, 4) == 0 and e.container(105) == (2, 4), 'from the defaults: Direction stays 0'
    e.m.call(e.va('virt_set'), 0xcd, 1)
    assert e.container(105) == (2, 4 | 1 << 3)
    e.m.call(e.va('virt_set'), 0xcc, 9)                 # above Position's max 4: max
    assert e.get(0xcc)[1] == (2, 4)
    assert e.m.call(e.va('virt_set'), 0xd0, 1) == (1 << 32) - 3 and e.m.call(e.va('virt_set'), 74, 1) == (1 << 32) - 3


SET_STUB, SETTER_CTX = 0x28e80000, 0x28400000


# an extra value on a stock setting's knob (features.Extra): FS4 Function's FlexBnk>

def test_turn_steps_a_stock_setting_onto_its_extra_value_and_back(m4emu):
    e = Engine(m4emu, extras=True)
    e.stock = 10
    calls = e.turn(0, 1, page=2)
    assert e.stock == 11 and e.flag() == 0 and STEP_MATH in calls and KNOB_SETTER in calls, 'a stock value: the knob\'s store'
    assert e.m.calls(CHANGED)[-1][:2] == (VIEW, FS4_FUNCTION)
    e.m.write(DIRTY, b'\0')
    calls = e.turn(0, 1, page=2)
    assert e.flag() == 1 and e.stock == 11 and KNOB_SETTER not in calls, 'the extra value: the flag alone'
    assert e.container(110) == (2, 1 << 20) and e.m.read(DIRTY, 1) == b'\1' and CHANGED in calls
    assert e.turn(0, 5, page=2) == [LIMITS_STOCK, GET_STOCK, SETTINGS_CTX, STEP_MATH, TURN_EXIT], 'at the top: nothing stored'
    calls = e.turn(0, -1, page=2)
    assert e.flag() == 0 and e.stock == 11 and KNOB_SETTER not in calls and CHANGED in calls, 'back on the stock value it kept'
    e.turn(0, 1, page=2)
    e.turn(0, -3, page=2)
    assert e.flag() == 0 and e.stock == 9


def test_turn_of_a_stock_setting_without_an_extra_value_is_still_the_stock_turn(m4emu):
    e = Engine(m4emu, extras=True)
    assert e.turn(2, 1) == [TURN_STUB] and e.turn(1, 1, page=2) == [TURN_STUB]     # ID 0x40, an empty slot


def test_click_on_the_extra_value_clears_the_flag_before_the_stock_reset(m4emu):
    e = Engine(m4emu, extras=True)
    e.turn(0, 1, page=2)
    e.m.log.clear()
    e.m.call(e.va('virt_click'), VIEW, 0, TABLE, 2)
    assert e.flag() == 0 and [at for at, _ in e.m.log] == [MUTEX_LOCK, MUTEX_UNLOCK, CHANGED, CLICK_STUB]
    assert [e.m.reg(f'r{i}') for i in range(4)] == [VIEW, 0, TABLE, 2]
    e.m.log.clear()
    e.m.call(e.va('virt_click'), VIEW, 0, TABLE, 2)
    assert [at for at, _ in e.m.log] == [CLICK_STUB], 'on a stock value: the stock reset alone'


def test_paint_shows_the_extra_value_while_its_flag_is_set(m4emu):
    e = Engine(m4emu, extras=True)
    m = e.m

    def paint():
        return m.call(e.va('virt_paint_get'), FS4_FUNCTION, OUT), struct.unpack('<BxxxI', m.read(OUT, 8))

    assert paint() == (0, (2, 11))
    m.call(e.va('virt_paint_limits'), FS4_FUNCTION, LIMITS)
    assert struct.unpack_from('<BxxxI', m.read(LIMITS, 40), 0x18) == (2, FLEX), 'the knob reaches the extra value'
    e.turn(0, 1, page=2)
    assert paint() == (0, (2, FLEX)) and e.get(FS4_FUNCTION) == (0, (2, 11)), 'everyone else reads the stock value'
    assert e.get(FLAG_ID) == (0, (2, 1)), 'a feature reads the flag through GET_VALUE (hxtra_setting_get)'
    assert m.call(e.va('virt_paint_get'), 0xcc, OUT) == 0 and struct.unpack('<BxxxI', m.read(OUT, 8)) == (2, 2)
    m.write(LIMITS, b'\xee' * 40)
    m.call(e.va('virt_paint_limits'), 0xcd, LIMITS)
    assert struct.unpack_from('<I', m.read(LIMITS, 40), 0x1c)[0] == 1


def test_an_engine_without_extra_values_has_none_of_their_code(m4emu):
    code, sym = assemble()
    assert 'virt_paint_get' not in sym and 'virt_paint_limits' not in sym
    e = Engine(m4emu)
    e.get(FLAG_ID)
    assert e.m.calls(GET_STOCK)[-1][0] == FLAG_ID, 'a flag ID with no extra value is stock\'s to refuse'


def test_virtual_inc_lists_the_extra_values():
    inc = pm.virtual_inc(EXTRA_VIRT, EXTRA_PACKING, {}, extras=((FS4_FUNCTION, FLEX),))
    assert '.equ EXTRA_COUNT, 1\n' in inc and '.equ EXTRA_FLAG, 0x8000\n' in inc
    assert '.macro VIRT_EXTRAS\n    .hword 0x62\n    .byte 12, 0\n.endm' in inc
    assert '    .hword 0x8062\n    .byte 110, 20, 1, 1, 0, 3\n' in inc
    assert '.equ EXTRA_COUNT, 0\n' in pm.virtual_inc(VIRT, PACKING, {})


def test_add_virtual_refuses_an_extra_value_without_its_flag_or_off_the_stomp():
    with pytest.raises(SystemExit, match='has no flag on 0x8062'):
        pm.add_virtual(None, VIRT, PACKING, [(FS4_FUNCTION, FLEX)])
    with pytest.raises(SystemExit, match='for the HX Stomp only'):
        pm.add_virtual(types.SimpleNamespace(layout=pm.XL_MENU), EXTRA_VIRT, EXTRA_PACKING, [(FS4_FUNCTION, FLEX)])


@pytest.mark.parametrize('engine', [True, False])
def test_hxtra_setting_set_sends_virtual_ids_to_the_engine_and_others_to_the_stock_setter(m4emu, tmp_path, engine):
    src = tmp_path / 'set.s'
    src.write_text('.syntax unified\n.thumb\n.include "hxtra.inc"\nHXTRA_SETTING_SET\n')
    code, sym = m4emu.assemble(str(src), MODS, setting_ids.by_name(), SET_STUB if engine else None)
    m = m4emu.M4(code, CODE)
    engine_calls, stock_calls = [], []
    m.stub(SET_STUB, lambda m: (engine_calls.append((m.reg('r0'), m.reg('r1'))), m.reg('r0', 0)))
    m.stub(pm.SETTER_CONTEXT, lambda m: m.reg('r0', SETTER_CTX))
    m.stub(pm.SETTER, lambda m: stock_calls.append((m.reg('r0'), m.reg('r1'), struct.unpack('<BxxxI', m.read(m.reg('r2'), 8)),
                                                    m.reg('r3'))))
    for pid, value in ((0xcc, 1), (74, 5)):
        m.call(CODE + sym['hxtra_setting_set'], pid, value)
    stock = [(SETTER_CTX, 74, (2, 5), 1)]
    assert (engine_calls, stock_calls) == (([(0xcc, 1)], stock) if engine else ([], [(SETTER_CTX, 0xcc, (2, 1), 1)] + stock))


def test_every_feature_setting_is_virtual():
    real = {name: pid for name, pid in setting_ids.by_name().items() if pid not in setting_ids.VIRTUAL_IDS and name not in EXTRAS}
    assert real == {}, 'a feature setting takes a virtual ID (tools/setting_ids.py VIRTUAL), not a real one'


# stock facts the engine rests on

def stock_m4(m4emu):
    e0 = stock_e0()
    hdr, poff, slen, va, _ = pa._parse_e0_segments(e0)[6]
    m = m4emu.M4(e0[poff:poff + slen], va)
    return m


@pytest.mark.firmware
def test_stock_store_write_refuses_the_containers_and_the_variax_block(m4emu):
    """The store write 0x28e1f0d8 returns -21 and stores nothing for 32..56 and 105..116, so the engine writes containers itself."""
    m = stock_m4(m4emu)
    for pid in (23, 32, 56, 74, 105, 116, 120):
        m.write(record(pid) + 8, b'\0' * 8)
        m.write(DIRTY, b'\0')
        m.write(OUT, struct.pack('<BxxxI', 2, 7))
        r0 = m.call(0x28e1f0d8, pid, OUT, 8)
        refused = 32 <= pid <= 56 or 105 <= pid <= 116
        assert (r0 == 0xffffffeb) == refused, pid
        assert m.read(record(pid) + 8, 8) == (b'\0' * 8 if refused else struct.pack('<BxxxI', 2, 7))
        assert m.read(DIRTY, 1) == (b'\0' if refused else b'\1')



def stock_settings_answers(m4emu, e0, fns, addresses):
    """{ID: (GET_VALUE, limits, class and its out byte, label)} of the stock settings functions for 0xcc..0x100 and 0x17e."""
    _, poff, slen, va, _ = pa._parse_e0_segments(e0)[6]
    out = {}
    get, limits, klass, label = (fns[name] for name in ('get', 'limits', 'class', 'label'))
    for pid in (*range(0xcc, 0x101), 0x17e):
        answers = []
        for fn, args in ((get, (pid, OUT)), (limits, (pid, LIMITS)), (klass, (pid, DST)), (label, (pid, DST, 0x21))):
            m = m4emu.M4(e0[poff:poff + slen], va)
            for lock in ('MUTEX_LOCK', 'MUTEX_UNLOCK'):
                m.stub(addresses[lock] & ~1)
            m.write(DST, b'\xee')
            r0 = m.call(fn, *args)
            answers.append(r0 - (1 << 32) if r0 >> 31 else r0)
            if fn == klass:
                answers.append(m.read(DST, 1))
        out[pid] = tuple(answers)
    return out


@pytest.mark.firmware
@pytest.mark.parametrize('device', ('stomp', 'xl'))
def test_stock_has_no_setting_from_0xcc_to_0xff(m4emu, device):
    """No stock value, limits or label for any virtual ID; the class function, which decides by range alone, gives 0xcc..0xf9 -3
    and 0xfa.. class 0, as the engine gives its own IDs. The HX Stomp XL's four functions are the same code."""
    if device == 'xl':
        path = os.environ.get('HX_STOMP_XL_HXF')
        if not path:
            pytest.skip('HX_STOMP_XL_HXF is not set')
        e0 = pa.get_entry_swapped(pa.load_l6ia_from_any(path)[0], 0)
        layout = pm.XL_MENU
    else:
        e0, layout = stock_e0(), pm.STOMP_MENU
    fns = {name: fn for name, (fn, _) in layout.virtual_hooks.items()}
    got = stock_settings_answers(m4emu, e0, fns, layout.virtual_addresses)
    for pid in setting_ids.VIRTUAL_IDS:
        klass = (0, b'\0') if pid >= 0xfa else (-3, b'\xee')
        assert got[pid] == (-3, -3, *klass, -3), hex(pid)
    assert got[0x100][2:4] == (0, b'\0') and got[0x17e][2] == -3


@pytest.mark.firmware
def test_stock_owned_sites_are_as_expected():
    read = reader(stock_e0())
    for fn, stock in pm.VIRTUAL_HOOKS.values():
        assert read(fn, len(stock)) == stock
    assert read(0x28e1efd8, 2) == bytes.fromhex('882c')      # the store's get stops at 0x88: 105..116 have records
    assert read(0x28de9ae6, 2) == bytes.fromhex('892a')      # the Globals loader wants exactly 137 main-store records
    assert branch_target(0x28e1cbda, read(0x28e1cbda, 4)) == 0x28de967c    # HX Edit's globals message has the main store...
    assert read(0x28de972e, 2) == bytes.fromhex('892d')      # ...every record of it, the containers' raw values among them


@pytest.mark.firmware
def test_xl_stock_settings_addresses_and_container_writes(m4emu):
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    e0 = pa.get_entry_swapped(archive, 0)
    read = reader(e0)
    addresses = pm.VIRTUAL_ADDRESSES_XL
    assert read(0x28e25c70, 4) == pm.VIRTUAL_HOOKS['get'][1]
    assert read(0x28e2667c, 4) == pm.VIRTUAL_HOOKS['class'][1]
    assert read(0x28e266ac, 4) == pm.VIRTUAL_HOOKS['limits'][1]
    for site, value in ((0x28e25d18, addresses['RECORDS']), (0x28e25d0c, addresses['STORE_LOCK']),
                        (0x28e25af8, addresses['DIRTY'] - 5)):
        assert read(site, 4) == struct.pack('<I', value)
    for site, name in ((0x28e24c74, 'MUTEX_LOCK'), (0x28e24c4a, 'MUTEX_UNLOCK'), (0x28e24d34, 'MEMCPY')):
        assert branch_target(site, read(site, 4)) == addresses[name] & ~1
    _, poff, slen, va, _ = pa._parse_e0_segments(e0)[6]
    m = m4emu.M4(e0[poff:poff + slen], va)
    for pid in (23, 32, 56, 74, 105, 116, 120):
        record_address = addresses['RECORDS'] + 40 * pid + 8
        m.write(record_address, b'\0' * 8)
        m.write(addresses['DIRTY'], b'\0')
        m.write(OUT, struct.pack('<BxxxI', 2, 7))
        result = m.call(0x28e25504, pid, OUT, 8)
        refused = 32 <= pid <= 56 or 105 <= pid <= 116
        assert (result == 0xffffffeb) == refused, pid
        assert m.read(record_address, 8) == (b'\0' * 8 if refused else struct.pack('<BxxxI', 2, 7))
        assert m.read(addresses['DIRTY'], 1) == (b'\0' if refused else b'\1')


# a build with virtual settings, end to end

def demo_build():
    demo = types.ModuleType('features.demo')
    demo.SETTINGS = (POS, DIR, WIDE)
    ids = dict(setting_ids.by_name(), **{'demo.pos': 0xcc, 'demo.dir': 0xcd, 'demo.wide': 0xce})
    out, on = pm.menu_entries(stock_entry, MODS + [demo], {}, ids, virtual=PACKING)
    return out[0]


@pytest.mark.firmware
def test_xl_built_menu_serves_and_changes_virtual_settings(m4emu):
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    demo = types.ModuleType('features.demo')
    demo.SETTINGS = (POS, DIR, WIDE)
    ids = {'demo.pos': 0xcc, 'demo.dir': 0xcd, 'demo.wide': 0xce}
    entries, on = pm.menu_entries(lambda n: pa.get_entry_swapped(archive, n), [splash, demo], {}, ids,
                                  virtual=PACKING, layout=pm.XL_MENU)
    assert on == [splash, demo]
    e0 = entries[0]
    _, poff, slen, va, _ = pa._parse_e0_segments(e0)[6]
    m = m4emu.M4(e0[poff:poff + slen], va)
    addresses = pm.XL_MENU.virtual_addresses
    for name in ('MUTEX_LOCK', 'MUTEX_UNLOCK', 'CHANGED'):
        m.stub(addresses[name] & ~1)
    m.stub(addresses['MEMCPY'] & ~1, lambda m: m.write(m.reg('r0'), m.read(m.reg('r1'), m.reg('r2'))))
    record_address = addresses['RECORDS'] + 40 * 105 + 8
    m.write(record_address, struct.pack('<BxxxI', 3, FLOAT_ONE))
    assert m.call(pm.XL_MENU.get, 0xcc, OUT) == 0
    assert m.read(OUT, 8) == struct.pack('<BxxxI', 2, 2)
    assert m.call(pm.XL_MENU.virtual_hooks['label'][0], 0xce, DST, 0x21) == 0
    assert m.read(DST, 11) == b'Demo\nWide\0\0'
    m.write(VIEW, b'\0' * 0x50)
    m.write(VIEW + 0xa, bytes([6, 0]))
    for _ in range(4):
        m.call(0x28dd4a00, VIEW, 0, 1)
    assert m.read(record_address, 8) == struct.pack('<BxxxI', 2, 3)
    assert m.read(addresses['DIRTY'], 1) == b'\1'
    assert m.calls(addresses['CHANGED'] & ~1)[-1][:2] == (VIEW, 0xcc)


@pytest.mark.parametrize('layout', [pm.XL_MENU, replace(pm.XL_MENU)], ids=['xl', 'equivalent-profile'])
def test_xl_menu_rejects_unported_features(layout):
    demo = types.ModuleType('features.demo')
    demo.apply = lambda p: None
    with pytest.raises(SystemExit, match='XL features are not ported'):
        pm.menu_entries(lambda n: b'', [demo], {}, {}, layout=layout)


class Built:
    """The built Entry 0's code segment in unicorn: stock code and the cave run for real; locks and the repaint are stubs."""

    def __init__(self, m4emu, e0):
        hdr, poff, slen, va, _ = pa._parse_e0_segments(e0)[6]
        self.m = m = m4emu.M4(e0[poff:poff + slen], va)
        for fn in (MUTEX_LOCK, MUTEX_UNLOCK, CHANGED):
            m.stub(fn)
        m.stub(MEMCPY, lambda m: m.write(m.reg('r0'), m.read(m.reg('r1'), m.reg('r2'))))     # a veneer to the boot ROM's
        m.write(record(105) + 8, struct.pack('<BxxxI', 3, FLOAT_ONE))
        m.write(record(74) + 8, struct.pack('<BxxxI', 2, 3))

    def get(self, pid):
        r0 = self.m.call(pm.GET_VALUE, pid, OUT)
        return r0 - (1 << 32) if r0 >> 31 else r0, struct.unpack('<BxxxI', self.m.read(OUT, 8))


ALL = {'HX_TUNER': '1', 'HX_BPM': '1', 'HX_DSP_METER': '1', 'HX_LONG_PRESS': '1', 'HX_MORE_SNAPSHOTS': '1', 'HX_BREATHING_LINE': '1',
       'HX_TAP_COLOR': '1', 'HX_USB_MONITOR': '1', 'HX_PRESET_COLOR': '1', 'HX_LOOPER': '1', 'HX_EXP_DISPLAY': '1',
       'HX_PHONES_BLOCK': '1', 'HX_LABEL_COLOR': '1', 'HX_GR': '1', 'HX_VOLUME_OFF': '1'}


@pytest.mark.firmware
def test_every_feature_built_together_reads_and_stores_its_settings_through_the_engine(m4emu, monkeypatch):
    seen, real = {}, pm.Patch.module

    def module(self, path, inc=None):
        seen[path] = real(self, path, inc)
        return seen[path]

    monkeypatch.setattr(pm.Patch, 'module', module)
    new, on = menu_entry0(stock_e0(), MODS, ALL)
    assert {features.name(m) for m in on} >= {'tuner', 'bpm', 'dsp_meter', 'long_press', 'breathing_line'}
    b = Built(m4emu, new)
    for cid in setting_ids.CONTAINERS:
        b.m.write(record(cid) + 8, struct.pack('<BxxxI', 3, FLOAT_ONE))
    for vid, cid, bit, bits, name, _ in setting_ids.VIRTUAL:
        if name in SETTINGS:
            assert b.get(vid) == (0, (2, SETTINGS[name].default)), name
    knob_set = seen['src/m4/tuner.s']['knob_set']       # the tuner page's store, through hxtra_setting_set and virt_set
    b.m.call(knob_set, 1, 1)
    assert b.get(setting_ids.by_name()['tuner.lock']) == (0, (2, 1)) and b.get(setting_ids.by_name()['tuner.activate']) == (0, (2, 0))
    assert struct.unpack('<BxxxI', b.m.read(record(105) + 8, 8)) == (2, 1 << 2 | 1 << 6)     # volume_off.controls' default, Main+HP


@pytest.mark.firmware
def test_build_owns_the_four_settings_functions():
    e0 = demo_build()
    read = reader(e0)
    for name, (fn, stock) in pm.VIRTUAL_HOOKS.items():
        assert branch_target(fn, read(fn, 4)) > 0x28e3f000, name     # a b.w into the code cave
    assert read(pm.NAMES_LONG + pm.NAME_LEN * 0x88, 14) == b'Cabs\nLink Dual'     # no label slot written for a virtual ID


@pytest.mark.firmware
def test_default_build_has_no_virtual_engine():
    new, _ = menu_entry0(stock_e0())
    read = reader(new)
    for fn, stock in pm.VIRTUAL_HOOKS.values():
        assert read(fn, len(stock)) == stock


@pytest.mark.firmware
def test_built_settings_functions_serve_virtual_and_stock_ids(m4emu):
    b = Built(m4emu, demo_build())
    assert b.get(0xcc) == (0, (2, 2)) and b.get(0xce) == (0, (2, 7))
    assert b.get(74) == (0, (2, 3))         # through the hook's copy of GET_VALUE's first instruction
    assert b.get(0xd0)[0] == -3 and b.get(0x89)[0] == -3
    m = b.m
    m.write(LIMITS, b'\xee' * 40)
    assert m.call(0x28e20280, 0xcd, LIMITS) == 0 and struct.unpack_from('<I', m.read(LIMITS, 40), 0x1c)[0] == 1
    assert m.call(0x28e20280, 74, LIMITS) == 0 and m.read(LIMITS + 8, 8) == struct.pack('<BxxxI', 2, 3)
    assert m.call(0x28d97634, 0xce, DST, 0x21) == 0 and m.read(DST, 11) == b'Demo\nWide\0\0'
    assert m.call(0x28d97634, 0x88, DST, 0x21) == 0 and m.read(DST, 14) == b'Cabs\nLink Dual'


@pytest.mark.firmware
def test_built_class_matches_stock_for_stock_ids(m4emu):
    built, stock = Built(m4emu, demo_build()).m, stock_m4(m4emu)
    for pid in (0, 0x10, 0x95, 0x96, 0xbd, 0xcb, 0xd0, 0xfa, 0x100, 0x17d, 0x17e, 0x200):
        if pid in setting_ids.VIRTUAL_IDS:
            continue
        got = []
        for m in (built, stock):
            m.write(DST, b'\xee')
            got.append((m.call(0x28e20250, pid, DST), m.read(DST, 1)))
        assert got[0] == got[1], hex(pid)
    built.write(DST, b'\xee')
    assert built.call(0x28e20250, 0xcc, DST) == 0 and built.read(DST, 1) == b'\0'


@pytest.mark.firmware
def test_built_turn_steps_by_the_stock_knob_arithmetic(m4emu):
    """The stock turn handler 0x28dcef50 on HXtra page 0, slot 0: the dispatch cave, virt_turn, the stock step (four encoder
    counts a step), the container written, the slot repainted through the view's change handler, and the stock exit."""
    b = Built(m4emu, demo_build())
    m = b.m
    m.write(VIEW, b'\0' * 0x50)
    m.write(VIEW + 0xa, bytes([6, 0]))      # category HXtra, page 0
    for count in range(3):
        m.call(0x28dcef50, VIEW, 0, 1)
        assert m.read(record(105) + 8, 1) == b'\3' and m.calls(CHANGED) == [], count
    m.call(0x28dcef50, VIEW, 0, 1)
    assert m.read(record(105) + 8, 8) == struct.pack('<BxxxI', 2, 3)
    assert m.calls(CHANGED)[-1][:2] == (VIEW, 0xcc) and m.read(DIRTY, 1) == b'\1'
    m.call(0x28dcef50, VIEW, 0, 400)
    assert b.get(0xcc) == (0, (2, 4))       # clamped at Position's max
    m.call(0x28dcef50, VIEW, 1, 4)
    assert b.get(0xcd) == (0, (2, 1)) and b.get(0xcc) == (0, (2, 4))


@pytest.mark.firmware
def test_built_turn_on_the_footswitches_pages(m4emu):
    """Long press's Hold settings in Footswitches (MENU 'Footswitches'), from page 2's empty slots on: the stock turn handler steps
    FS1 Hold through the engine."""
    new, _ = menu_entry0(stock_e0(), MODS, {'HX_LONG_PRESS': '1'})
    b = Built(m4emu, new)
    m = b.m
    b.m.write(record(108) + 8, struct.pack('<BxxxI', 3, FLOAT_ONE))
    m.write(VIEW, b'\0' * 0x50)
    m.write(VIEW + 0xa, bytes([2, 1]))      # Footswitches, page 2: FS5 Function, FS1 Hold, FS2 Hold
    m.call(0x28dcef50, VIEW, 1, 4)
    assert b.get(SETTINGS_IDS['long_press.fs1']) == (0, (2, 5))     # FS6 -> FS7
    assert b.get(SETTINGS_IDS['long_press.fs2']) == (0, (2, 5)), 'FS2 Hold keeps its default'
    assert struct.unpack('<BxxxI', m.read(record(108) + 8, 8)) == (2, 0x87655), 'FS1 Hold 5, the others their defaults'


@pytest.mark.firmware
@pytest.mark.parametrize('page, slot', [(0, 0), (0, 1)])    # Stomp Select, FS3 Function; FS4/FS5 Function have FlexBnk> (below)
def test_built_turn_on_a_stock_footswitches_setting_is_the_stock_turn(m4emu, page, slot):
    runs = []
    for e0 in (stock_e0(), menu_entry0(stock_e0(), MODS, {'HX_LONG_PRESS': '1'})[0]):
        m = Built(m4emu, e0).m
        m.write(VIEW, b'\0' * 0x50)
        m.write(VIEW + 0xa, bytes([2, page]))
        for delta in (4, -4, 400):
            m.call(0x28dcef50, VIEW, slot, delta)
        runs.append(([at for at, _ in m.log], m.calls(CHANGED), m.read(RECORDS, 40 * 137), m.read(VIEW, 0x50)))
    assert runs[0] == runs[1], 'the same calls, repaints and stores (the table register left over differs: ours is a copy)'



@pytest.mark.firmware
@pytest.mark.parametrize('page, slot, pid', [(0, 2, 98), (1, 0, 99)])     # FS4 and FS5 Function
def test_built_turn_on_fs4_fs5_function_goes_past_togglexp_to_flexbnk(m4emu, page, slot, pid):
    """With long press, the stock turn handler steps FS4/FS5 Function over the stock values as stock does, then onto FlexBnk>, whose
    flag is set in container 110 while the stock value stays TogglEXP; the slot paint's reads and the value text show it."""
    stores = []

    def turn(delta):
        m.call(0x28dcef50, VIEW, slot, delta)

    def store(m):                           # the knob's store, whose stock body reaches far past what unicorn runs: the value alone
        stores[-1].append((m.reg('r1'), m.read(m.reg('r2'), 8), m.reg('r3')))
        m.write(record(m.reg('r1')) + 8, m.read(m.reg('r2'), 8))

    for e0 in (stock_e0(), menu_entry0(stock_e0(), MODS, {'HX_LONG_PRESS': '1'})[0]):
        b = Built(m4emu, e0)
        m = b.m
        m.stub(KNOB_SETTER, store)
        m.write(record(pid), struct.pack('<II' + 'BxxxI' * 4, 0, pid, 2, 9, 2, 0, 2, 11, 2, 1))  # SnpshtDn; its limits, as boot sets
        m.write(record(110) + 8, struct.pack('<BxxxI', 3, FLOAT_ONE))
        m.write(VIEW, b'\0' * 0x50)
        m.write(VIEW + 0xa, bytes([2, page]))
        stores.append([])
        turn(4)
        turn(-4)
    assert stores[0] == stores[1] == [(pid, struct.pack('<BxxxI', 2, 10), 1), (pid, struct.pack('<BxxxI', 2, 9), 1)], \
        'among the stock values, the store a stock turn makes'
    turn(4)
    paint_get = branch_target(0x28dce764, m.read(0x28dce764, 4))
    paint_limits = branch_target(0x28dce752, m.read(0x28dce752, 4))
    flag = setting_ids.EXTRA_FLAG | pid

    def shown():
        m.write(OUT, b'\xee' * 8)
        assert m.call(paint_get, pid, OUT) == 0
        m.write(DST, b'\0' * 20)
        m.call(pm.TEXT_FN, pid, OUT, DST, 20)
        return struct.unpack('<BxxxI', m.read(OUT, 8))[1], m.read(DST, 9).rstrip(b'\0')

    m.write(LIMITS, b'\xee' * 40)
    m.call(0x28e20280, pid, LIMITS)
    assert struct.unpack_from('<BxxxI', m.read(LIMITS, 40), 0x18) == (2, 11), 'stock limits: TogglEXP last (Extra.after)'
    turn(4)
    assert b.get(pid) == (0, (2, 11)) and shown() == (11, b'TogglEXP') and b.get(flag) == (0, (2, 0))
    del stores[-1][:]
    m.write(LIMITS, b'\xee' * 40)
    m.call(paint_limits, pid, LIMITS)
    assert struct.unpack_from('<BxxxI', m.read(LIMITS, 40), 0x18) == (2, 12), 'the slider has room for FlexBnk>'
    turn(4)
    assert b.get(pid) == (0, (2, 11)) and b.get(flag) == (0, (2, 1)) and shown() == (12, b'FlexBnk>')
    assert m.calls(CHANGED)[-1][:2] == (VIEW, pid)
    turn(400)
    assert b.get(flag) == (0, (2, 1)), 'FlexBnk> is the last value'
    turn(-4)
    assert b.get(pid) == (0, (2, 11)) and b.get(flag) == (0, (2, 0)) and shown() == (11, b'TogglEXP')
    assert stores[-1] == [], 'to FlexBnk> and back to the stock value it kept: no stock store'


@pytest.mark.firmware
def test_built_turn_on_the_displays_page(m4emu):
    """Tap LED Color in Tap Tempo LED's slot (MENU 'Displays', REPLACES 26): the stock turn handler steps it through the engine."""
    new, _ = menu_entry0(stock_e0(), MODS, {'HX_TAP_COLOR': '1'})
    b = Built(m4emu, new)
    m = b.m
    b.m.write(record(111) + 8, struct.pack('<BxxxI', 3, FLOAT_ONE))
    m.write(VIEW, b'\0' * 0x50)
    m.write(VIEW + 0xa, bytes([5, 0]))      # Displays, its one page: LED Ring Brightness, Tap LED Color, an empty slot
    m.call(0x28dcef50, VIEW, 1, 4)
    assert b.get(SETTINGS_IDS['tap_color.color']) == (0, (2, 1))     # Red -> DkOrange
    assert struct.unpack('<BxxxI', m.read(record(111) + 8, 8)) == (2, 1)


@pytest.mark.firmware
def test_built_turn_on_the_displays_second_page(m4emu):
    """Preset LED Color after Tap LED Color fills Displays' first page, so it opens a second: the stock turn steps it through the engine."""
    new, _ = menu_entry0(stock_e0(), MODS, {'HX_TAP_COLOR': '1', 'HX_PRESET_COLOR': '1'})
    b = Built(m4emu, new)
    m = b.m
    b.m.write(record(113) + 8, struct.pack('<BxxxI', 3, FLOAT_ONE))
    m.write(VIEW, b'\0' * 0x50)
    m.write(VIEW + 0xa, bytes([5, 1]))      # Displays, its second page: Preset LED Color
    m.call(0x28dcef50, VIEW, 0, 4)
    assert b.get(SETTINGS_IDS['preset_color.color']) == (0, (2, 1))     # Red -> DkOrange
    assert struct.unpack('<BxxxI', m.read(record(113) + 8, 8)) == (2, 1)


@pytest.mark.firmware
@pytest.mark.parametrize('slot', [0])       # LED Ring Brightness; Tap Tempo LED's slot is Tap LED Color's
def test_built_turn_on_a_stock_displays_setting_is_the_stock_turn(m4emu, slot):
    runs = []
    for e0 in (stock_e0(), menu_entry0(stock_e0(), MODS, {'HX_TAP_COLOR': '1'})[0]):
        m = Built(m4emu, e0).m
        m.write(VIEW, b'\0' * 0x50)
        m.write(VIEW + 0xa, bytes([5, 0]))
        for delta in (4, -4, 400):
            m.call(0x28dcef50, VIEW, slot, delta)
        runs.append(([at for at, _ in m.log], m.calls(CHANGED), m.read(RECORDS, 40 * 137), m.read(VIEW, 0x50)))
    assert runs[0] == runs[1], 'the same calls, repaints and stores'


SETTINGS_IDS = setting_ids.by_name()

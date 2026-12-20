"""Virtual settings (tools/setting_ids.py VIRTUAL, src/m4/virtual_settings.s): the ledger, the engine's handlers run in unicorn against
fake container records, the stock facts they rest on (emulating the stock settings functions), and a build with virtual settings run end to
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
    assert setting_ids.virtual_problems([(0x100, 105, 0, 4, 'g', '')]) == ['0x100 is not a virtual ID (0xcc..0xff, or 0x8000 | a stock ID)']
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


TRIM = Setting('trim', b'Demo\nTrim', tuple(b'%d' % i for i in range(157)), default=120, from_default=True)
NEAR = Setting('near', b'Demo\nNear', tuple(b'N%d' % i for i in range(9)), default=3)
BIASED = VIRT + [(0xcf, TRIM), (0xd0, NEAR)]
BIASED_PACKING = {**PACKING, 0xcf: (106, 0, 8), 0xd0: (106, 8, 4)}


def test_virtual_inc_marks_a_from_default_setting_and_only_then_assembles_its_code():
    inc = pm.virtual_inc(BIASED, BIASED_PACKING, {})
    assert '.equ VIRT_FROM_DEFAULT, 1\n' in inc and f'.equ FROM_DEFAULT, {pm.FROM_DEFAULT:#x}\n' in inc
    assert '    .hword 0xcf\n    .byte 106, 0, 136, 156, 120, 3\n' in inc     # 8 bits | FROM_DEFAULT
    assert '    .hword 0xd0\n    .byte 106, 8, 4, 8, 3, 4\n' in inc
    assert 'VIRT_FROM_DEFAULT' not in pm.virtual_inc(VIRT, PACKING, {})


def test_virtual_inc_assembles_the_wide_window_only_with_a_setting_wider_than_the_stock_step_takes():
    assert '.equ VIRT_WIDE, 1\n' in pm.virtual_inc(VIRT, PACKING, {})            # Wide: 200 values
    narrow = [(0xcc, POS), (0xcd, DIR), (0xce, replace(WIDE, values=WIDE.values[:pm.STEP_RANGE + 1]))]
    assert 'VIRT_WIDE' not in pm.virtual_inc(narrow, PACKING, {})              # 129 values: a range of STEP_RANGE


def test_virtual_inc_gives_the_containers_and_set_edit_buffers_skip():
    inc = pm.virtual_inc(VIRT, PACKING, {})
    assert '.equ CONTAINER_FIRST, 105\n' in inc and '.equ CONTAINER_COUNT, 12\n' in inc
    assert '.equ BUFFER_KEY_SKIP, 10\n' in inc         # from after the bl to the loop's next entry
    xl = pm.XL_MENU
    assert xl.preset_file_key == (0x28df06fa, pm.PRESET_FILE_KEY[1])
    assert xl.preset_buffer_key == (0x28df13f4, pm.PRESET_BUFFER_KEY[1], 0x28df1402)
    assert '.equ BUFFER_KEY_SKIP, 10\n' in pm.virtual_inc(VIRT, PACKING, {}, pm.VIRTUAL_ADDRESSES_XL, xl.preset_buffer_key)


def test_virtual_inc_uses_the_device_addresses():
    addresses = {**pm.VIRTUAL_ADDRESSES, 'RECORDS': 0x28460000}
    inc = pm.virtual_inc(VIRT, PACKING, {}, addresses)
    assert '.equ RECORDS, 0x28460000\n' in inc
    assert '.equ STORE_LOCK, 0x2845ee88\n' in inc


# the engine in unicorn

CODE, TABLE, VIEW, DST, OUT, LIMITS = 0x28e60000, 0x28e70000, 0x28e71000, 0x28e72000, 0x28e73000, 0x28e74000
GET_STOCK, LIMITS_STOCK, LABEL_STOCK, TRAMPOLINE, DELTA = 0x28d90000, 0x28d90100, 0x28d90200, 0x28e78000, 0x28e79000
GLOBALS_STOCK = 0x28d90300


def assemble(virt=VIRT, packing=PACKING, stocks=None, addresses=pm.VIRTUAL_ADDRESSES, extras=()):
    if not os.path.exists(m4asm.CLANG):
        pytest.skip('no clang')
    stocks = stocks or {'get': GET_STOCK, 'limits': LIMITS_STOCK, 'label': LABEL_STOCK, 'globals': GLOBALS_STOCK}
    with tempfile.TemporaryDirectory() as d:
        for name, text in (('hxtra.inc', pm.hxtra_inc(MODS, setting_ids.by_name())),
                           ('virtual.inc', pm.virtual_inc(virt, packing, stocks, addresses, extras=extras))):
            with open(os.path.join(d, name), 'w') as f:
                f.write(text)
        return m4asm.assemble_module(os.path.join(pm.ROOT, 'src/m4/virtual_settings.s'), include=(d,))


class Engine:
    """virtual_settings.s in unicorn: fake container records, a step that adds the delta, and the stock exits as stubs."""

    def __init__(self, m4emu, addresses=pm.VIRTUAL_ADDRESSES, virt=VIRT, packing=PACKING, extras=False):
        self.addresses = addresses
        self.windows = []                   # the min and max each step was given
        if extras:
            packing = EXTRA_PACKING
            code, self.sym = assemble(EXTRA_VIRT, EXTRA_PACKING, extras=((FS4_FUNCTION, FLEX),))
        else:
            code, self.sym = assemble(virt, packing, addresses=addresses)
        self.m = m = m4emu.M4(code, CODE)
        for cid in sorted({cid for cid, _, _ in packing.values()} | {105, 110, 116}):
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
        self.windows.append((lo, hi))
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


FILE_KEY = pm.PRESET_FILE_KEY[0]
BUFFER_KEY, BUFFER_NEXT = pm.PRESET_BUFFER_KEY[0], pm.PRESET_BUFFER_KEY[2]
ENTRY, KEY_TRAMPOLINE = 0x28e75000, 0x28e76000
KEYS = [0, 16, 98, 104, 105, 111, 112, 116, 117, 134, 0x88, 0x89, 0xff]


def file_key_skips(m4emu, e, key):
    """virt_file_key in place of the cmp r11,#0x88 before the stock bhi that skips a key's store: does the bhi skip it?"""
    a = pm.Asm(KEY_TRAMPOLINE)
    a.h(0xe92d, 0x4810)                 # push {r4,r11,lr}
    a.h(0x4683)                         # mov r11,r0
    a.bl(e.va('virt_file_key'))
    a.h(0xf04f, 0x0000, 0xd900, 0x2001)  # mov.w r0,#0 (flags kept); bls 1f; movs r0,#1
    a.h(0xe8bd, 0x8810)                 # 1: pop {r4,r11,pc}
    e.m.load(KEY_TRAMPOLINE, a.bytes())
    return e.m.call(KEY_TRAMPOLINE, key) == 1


@pytest.mark.parametrize('key', KEYS)
def test_file_key_skips_a_container_and_what_stock_skips(m4emu, key):
    assert file_key_skips(m4emu, Engine(m4emu), key) == (key > 0x88 or 105 <= key <= 116)


def buffer_key(m4emu, e, key, value):
    """virt_buffer_key as the loop's bl at BUFFER_KEY calls it: (where it went back to, r3, r2)."""
    m = e.m
    for at in (BUFFER_KEY + 4, BUFFER_NEXT):
        m.stub(at, code=pm.thumb_bw(at, m4emu.RETURN))
    m.write(ENTRY, struct.pack('<3I', 0, 0, key))
    sp = m4emu.STACK_TOP - 0x40
    m.u32(sp + 0x1c, value)
    for r, v in (('r6', ENTRY), ('sp', sp), ('lr', (BUFFER_KEY + 4) | 1), ('r3', 0), ('r2', 0)):
        m.reg(r, v)
    m.log.clear()
    m.stray = None
    m.uc.emu_start(e.va('virt_buffer_key') | 1, m4emu.RETURN, count=100)
    assert m.stray is None and m.reg('pc') == m4emu.RETURN and m.reg('sp') == sp
    [(at, _)] = m.log
    return at, m.reg('r3'), m.reg('r2')


@pytest.mark.parametrize('key', KEYS)
def test_buffer_key_loads_the_entry_and_skips_only_a_containers_store(m4emu, key):
    at, r3, r2 = buffer_key(m4emu, Engine(m4emu), key, 0x12345678)
    assert (r3, r2) == (key, 0x12345678)
    assert at == (BUFFER_NEXT if 105 <= key <= 116 else BUFFER_KEY + 4)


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
    assert e.get(0xd0)[0] == -3 and e.get(0xfa)[0] == -3 and e.get(0xff)[0] == -3


def test_the_last_virtual_id_is_served_like_the_first(m4emu):
    e = Engine(m4emu, virt=[(0xcc, POS), (0xff, DIR)], packing={0xcc: (105, 0, 3), 0xff: (105, 3, 1)})
    e.set(105, 2, 1 << 3)
    assert e.get(0xff) == (0, (2, 1)) and e.get(0xcc) == (0, (2, 0))
    e.m.write(DST, b'\xee')
    assert e.m.call(e.va('virt_class'), 0xff, DST) == 0 and e.m.read(DST, 1) == b'\0' and e.m.log == []
    assert e.m.call(e.va('virt_label'), 0xff, DST, 0x21) == 0 and e.m.read(DST, 15) == b'Demo\nDirection\0'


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
    assert e.m.call(e.va('virt_class'), 0xd0, DST) == 0xfffffffd and e.m.call(e.va('virt_class'), 0xff, DST) == 0xfffffffd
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


# HX Edit's globals upload (editor command 0x56): the stock handler copies every record and, when a re-apply fails, resets all 137

TEMPO = 15                          # a float setting: an int for it fails the stock store write, and the handler resets every record
TEMPO_DEFAULT = 0x42f00000          # 120.0
UPLOAD = (0x28e7a000, 704, 5)       # the handler's data, length and how, as the receive function calls it
BEFORE = {105: (2, 0), 106: (2, 0x393), 108: (2, 0x87654), 110: (3, FLOAT_ONE), 111: (2, 0xa), 116: (3, FLOAT_ONE)}


def upload(m4emu, addresses, writes, result=0):
    """virt_globals around a stock handler that writes {record: (type, word)}: (r0, the handler's calls, the engine, its log)."""
    e = Engine(m4emu, addresses)
    for cid in setting_ids.CONTAINERS:
        e.set(cid, *BEFORE.get(cid, (3, FLOAT_ONE)))
    e.set(TEMPO, 3, 0x42958000)

    def handler(m):
        for rid, (kind, word) in writes.items():
            e.set(rid, kind, word)
        m.reg('r0', result)
    e.m.stub(GLOBALS_STOCK, handler)
    e.m.write(addresses['DIRTY'], b'\0')
    e.m.log.clear()
    r0 = e.m.call(e.va('virt_globals'), *UPLOAD)
    return r0, e.m.calls(GLOBALS_STOCK), e, [at for at, _ in e.m.log]


STOMP_AND_XL = pytest.mark.parametrize('addresses', [pm.VIRTUAL_ADDRESSES, pm.VIRTUAL_ADDRESSES_XL], ids=['stomp', 'xl'])


@STOMP_AND_XL
def test_globals_upload_of_floats_keeps_the_containers(m4emu, addresses):
    """A stock backup holds 105..116 as Variax string levels, 1.0: each container gets its record from before back."""
    r0, calls, e, log = upload(m4emu, addresses, {cid: (3, FLOAT_ONE) for cid in setting_ids.CONTAINERS})
    assert r0 == 0 and [regs[:3] for regs in calls] == [UPLOAD]
    for cid in setting_ids.CONTAINERS:
        assert e.container(cid) == BEFORE.get(cid, (3, FLOAT_ONE)), cid
    assert e.m.read(addresses['DIRTY'], 1) == b'\1'
    assert log == [GLOBALS_STOCK, addresses['MUTEX_LOCK'] & ~1, addresses['MUTEX_UNLOCK'] & ~1]
    assert e.m.calls(addresses['MUTEX_LOCK'])[0][0] == addresses['STORE_LOCK']


@STOMP_AND_XL
def test_globals_upload_that_resets_every_record_keeps_the_containers_not_the_stock_ones(m4emu, addresses):
    """An int tempo fails the re-apply and the stock reset puts every record back to its default: the containers come back, the stock
    settings stay at their defaults, and the handler's error goes back to the receive function."""
    reset = {cid: (3, FLOAT_ONE) for cid in setting_ids.CONTAINERS} | {TEMPO: (3, TEMPO_DEFAULT)}
    r0, _, e, _ = upload(m4emu, addresses, reset, result=0xfffffffd)
    assert r0 == 0xfffffffd
    for cid in setting_ids.CONTAINERS:
        assert e.container(cid) == BEFORE.get(cid, (3, FLOAT_ONE)), cid
    assert e.container(TEMPO) == (3, TEMPO_DEFAULT)


@STOMP_AND_XL
def test_globals_upload_of_ints_sets_the_containers(m4emu, addresses):
    """A backup taken under HXtra holds the containers as ints: they are HXtra's settings, and the upload sets them."""
    ints = {105: (2, 0x11), 107: (2, 0x1234), 111: (2, 0x5), 116: (2, 0x3000000)}
    r0, _, e, log = upload(m4emu, addresses, ints)
    assert r0 == 0
    for cid in setting_ids.CONTAINERS:
        assert e.container(cid) == ints.get(cid, BEFORE.get(cid, (3, FLOAT_ONE))), cid
    assert e.m.read(addresses['DIRTY'], 1) == b'\0'                  # nothing put back: the stock store write marks its own


@STOMP_AND_XL
def test_globals_upload_that_changes_nothing_leaves_the_unsaved_flag(m4emu, addresses):
    r0, _, e, log = upload(m4emu, addresses, {})
    assert r0 == 0 and e.m.read(addresses['DIRTY'], 1) == b'\0'
    for cid in setting_ids.CONTAINERS:
        assert e.container(cid) == BEFORE.get(cid, (3, FLOAT_ONE)), cid
    assert log == [GLOBALS_STOCK, addresses['MUTEX_LOCK'] & ~1, addresses['MUTEX_UNLOCK'] & ~1]


@STOMP_AND_XL
def test_globals_upload_mixed_keeps_ints_and_undoes_floats(m4emu, addresses):
    r0, _, e, _ = upload(m4emu, addresses, {106: (3, FLOAT_ONE), 109: (2, 0xa36), 111: (0, 0), 113: (1, 1)})
    assert e.container(106) == (2, 0x393) and e.container(109) == (2, 0xa36)
    assert e.container(111) == (2, 0xa) and e.container(113) == (3, FLOAT_ONE)


def test_turn_of_a_wide_field_keeps_the_others(m4emu):
    e = Engine(m4emu)
    e.set(116, 2, 0x00abcdef)
    e.turn(0, 100, page=1)
    assert e.container(116) == (2, 100 << 24 | 0xabcdef)


@pytest.mark.parametrize('value, window', [(7, (0, 128)), (64, (0, 128)), (100, (36, 164)), (150, (71, 199)), (199, (71, 199))])
def test_turn_of_a_wide_setting_hands_the_step_a_window_of_its_range(m4emu, value, window):
    """The stock step moves an int whose range is wider than 0x80 by range / 50 a detent: Wide (0..199) gets a 0x80 window
    around its value, within 0..199, so a detent moves it one value; a narrow setting gets its own range."""
    e = Engine(m4emu)
    e.set(116, 2, value << 24)
    e.turn(0, 1, page=1)
    assert e.windows == [window] and e.container(116) == (2, min(value + 1, 199) << 24)
    e.turn(0, 1)
    assert e.windows[-1] == (0, 4), 'Position: 0..4'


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


@pytest.fixture
def biased(m4emu):
    e = Engine(m4emu, virt=BIASED, packing=BIASED_PACKING)
    e.m.write(TABLE + 12, struct.pack('<3H', 0xcf, 0xd0, pm.EMPTY_SLOT))      # page 2
    return e


def test_a_from_default_field_no_build_wrote_reads_its_default(biased):
    e = biased
    assert e.get(0xcf) == (0, (2, 120)) and e.get(0xd0) == (0, (2, 3))      # the container unset: the defaults
    e.set(106, 2, 0)                    # written by a build without these fields: every field 0
    assert e.get(0xcf) == (0, (2, 120)), 'its default, where a plain field reads value 0'
    assert e.get(0xd0) == (0, (2, 0))


def test_a_from_default_field_holds_each_value_less_its_default(biased):
    e = biased
    for v in range(157):
        assert e.m.call(e.va('virt_set'), 0xcf, v) == 0
        assert e.container(106) == (2, 3 << 8 | (v - 120) % 157), v     # the store started from every default: Near's 3 too
        assert e.get(0xcf) == (0, (2, v)), v


@pytest.mark.parametrize('field', [157, 200, 255])
def test_a_from_default_field_above_max_reads_its_default(biased, field):
    biased.set(106, 2, field)
    assert biased.get(0xcf) == (0, (2, 120))


def test_a_from_default_setting_clicks_to_0_turns_and_starts_others_from_their_defaults(biased):
    e = biased
    e.m.call(e.va('virt_click'), VIEW, 1, TABLE, 2)                  # Near's reset writes the unset container
    assert e.container(106) == (2, 3 << 8), "the trim's default is 0 in its field"
    e.turn(0, 1, page=2)
    assert e.container(106) == (2, 3 << 8 | 1) and e.get(0xcf)[1] == (2, 121)
    e.turn(0, -121, page=2)
    assert e.get(0xcf)[1] == (2, 28), 'a turn stops at the edge of its window: 121 - 0x40 is past 156 - 0x80'
    e.turn(0, -121, page=2)
    assert e.container(106) == (2, 3 << 8 | 37) and e.get(0xcf)[1] == (2, 0)     # value 0 is 0 - 120 + 157
    e.turn(0, 156, page=2)
    e.turn(0, 156, page=2)
    assert e.container(106) == (2, 3 << 8 | 36) and e.get(0xcf)[1] == (2, 156)
    e.m.call(e.va('virt_click'), VIEW, 0, TABLE, 2)
    assert e.container(106) == (2, 3 << 8) and e.get(0xcf)[1] == (2, 120)


def test_plain_fields_beside_a_from_default_one_are_as_before(biased):
    e = biased
    e.set(105, 2, 4 | 1 << 3)
    e.set(116, 2, 199 << 24)
    assert e.get(0xcc)[1] == (2, 4) and e.get(0xcd)[1] == (2, 1) and e.get(0xce)[1] == (2, 199)
    e.turn(0, -1)
    assert e.container(105) == (2, 3 | 1 << 3)
    e.m.call(e.va('virt_set'), 0xd0, 8)
    assert e.container(106) == (2, 8 << 8) and e.get(0xd0)[1] == (2, 8)


DOTS = Setting('dots', b'Demo\nDots', (b'Left', b'Right', None, b'Off'))          # as BPM's Dot Position: Both (2) removed
GAPS = Setting('gaps', b'Demo\nGaps', (b'A', None, b'C', None, b'E'), default=4)
REMOVING = VIRT + [(0xcf, DOTS), (0xd1, GAPS)]
REMOVING_PACKING = {**PACKING, 0xcf: (106, 0, 4), 0xd1: (106, 4, 4)}


def test_virtual_inc_marks_a_setting_with_a_removed_choice_and_only_then_assembles_its_code():
    inc = pm.virtual_inc(REMOVING, REMOVING_PACKING, {})
    assert '.equ VIRT_REMOVED, 1\n' in inc and f'.equ REMOVED, {pm.REMOVED:#x}\n' in inc
    assert '    .hword 0xcf\n    .byte 106, 0, 68, 3, 0, 3\n' in inc        # 4 bits | REMOVED; max 3, the stored numbers'
    assert '.macro VIRT_REMOVED_TABLE\n    .hword 0xcf, 0x4\n    .hword 0xd1, 0xa\n.endm\n' in inc
    assert 'VIRT_REMOVED' not in pm.virtual_inc(VIRT, PACKING, {}) and 'VIRT_REMOVED' not in pm.virtual_inc(BIASED, BIASED_PACKING, {})


def test_a_removed_choice_is_refused_where_it_cannot_work():
    for bad in (replace(DOTS, default=2), replace(DOTS, values=(b'Left', b'Right', b'Off', None)),
                replace(DOTS, from_default=True), Setting('far', b'Demo\nFar', (b'x',) * 16 + (None, b'y'))):
        with pytest.raises(SystemExit, match='removed choice|is not a value'):
            pm.check_setting('demo', bad)
    pm.check_setting('demo', DOTS)
    with pytest.raises(SystemExit, match='needs a virtual ID'):
        pm.set_limits(None, 63, DOTS)


@pytest.fixture
def removing(m4emu):
    e = Engine(m4emu, virt=REMOVING, packing=REMOVING_PACKING)
    e.m.write(TABLE + 12, struct.pack('<3H', 0xcf, 0xd1, pm.EMPTY_SLOT))      # page 2
    return e


def test_a_stored_removed_number_reads_the_default_and_the_others_keep_theirs(removing):
    e = removing
    for field, want in ((0, 0), (1, 1), (2, 0), (3, 3), (4, 0), (15, 0)):
        e.set(106, 2, field)
        assert e.get(0xcf) == (0, (2, want)), f'stored {field}: Off stays 3, Both (2) reads Left'
    for field, want in ((0, 0), (1, 4), (2, 2), (3, 4), (4, 4)):
        e.set(106, 2, 0xf | field << 4)
        assert e.get(0xd1) == (0, (2, want)), field


def test_limits_give_stored_numbers_as_the_menu_paints_from_them(removing):
    e = removing
    e.set(106, 2, 3)
    e.m.call(e.va('virt_limits'), 0xcf, LIMITS)
    assert struct.unpack('<10I', e.m.read(LIMITS, 40))[3::2] == (3, 0, 3, 0)     # value, min, max, default


def test_a_turn_steps_over_a_removed_choice(removing):
    e = removing
    e.set(106, 2, 4 << 4)
    for delta, want in ((1, 1), (1, 3), (-1, 1), (-1, 0), (2, 3), (-5, 0)):
        e.turn(0, delta, page=2)
        assert e.container(106) == (2, 4 << 4 | want), (delta, want)
    assert e.windows == [(0, 2)] * 6, 'the step counts three knob positions'
    e.m.write(DIRTY, b'\0')
    e.set(106, 2, 4 << 4 | 3)
    assert e.turn(0, 1, page=2) == [SETTINGS_CTX, STEP_MATH, TURN_EXIT] and e.m.read(DIRTY, 1) == b'\0', 'Off: at its max'
    e.set(106, 2, 4 << 4 | 2)
    e.turn(0, 1, page=2)
    assert e.container(106) == (2, 4 << 4 | 1), 'a stored Both reads Left, so the next is Right'


def test_a_turn_steps_over_several_removed_choices(removing):
    e = removing
    e.set(106, 2, 0)
    for delta, want in ((1, 2), (1, 4), (1, 4), (-1, 2), (-2, 0)):
        e.turn(1, delta, page=2)
        assert e.container(106) == (2, want << 4), (delta, want)


def test_a_click_resets_a_setting_with_a_removed_choice_to_its_default(removing):
    e = removing
    e.set(106, 2, 3 | 2 << 4)
    e.m.call(e.va('virt_click'), VIEW, 0, TABLE, 2)
    assert e.container(106) == (2, 0 | 2 << 4)
    e.m.call(e.va('virt_click'), VIEW, 1, TABLE, 2)
    assert e.container(106) == (2, 0 | 4 << 4)
    e.m.write(DIRTY, b'\0')
    e.set(106, 3, FLOAT_ONE)
    e.m.call(e.va('virt_click'), VIEW, 0, TABLE, 2)
    assert e.container(106) == (2, 0 | 4 << 4), 'an unset container starts from the stored defaults'


def test_set_refuses_a_removed_number_and_stores_the_others(removing):
    e = removing
    e.set(106, 2, 1)
    e.m.write(DIRTY, b'\0')
    assert e.m.call(e.va('virt_set'), 0xcf, 2) == (1 << 32) - 22
    assert e.container(106) == (2, 1) and e.m.read(DIRTY, 1) == b'\0' and MUTEX_LOCK not in [at for at, _ in e.m.log]
    assert e.m.call(e.va('virt_set'), 0xcf, 3) == 0 and e.container(106) == (2, 3)
    assert e.m.call(e.va('virt_set'), 0xcf, 9) == 0 and e.container(106) == (2, 3), 'above max: max'
    assert e.m.call(e.va('virt_set'), 0xd1, 3) == (1 << 32) - 22 and e.m.call(e.va('virt_set'), 0xd1, 2) == 0


def test_plain_settings_in_a_build_with_a_removed_choice_are_as_before(removing):
    e = removing
    e.set(105, 2, 4 | 1 << 3)
    assert e.get(0xcc)[1] == (2, 4) and e.get(0xcd)[1] == (2, 1)
    e.turn(0, -1)
    assert e.container(105) == (2, 3 | 1 << 3) and e.windows == [(0, 4)]
    e.m.call(e.va('virt_set'), 0xcc, 2)
    assert e.get(0xcc)[1] == (2, 2)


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


FILE_KEY_STORED = 0x28dea668          # the file's settings apply goes back here for its next key, stored or skipped


def run_file_key(m4emu, m, key, kind, value):
    """The file's settings apply (0x28dea5c8) from its key check to its next key, for one parsed key, type and value."""
    sp = m4emu.STACK_TOP - 0x80
    m.write(sp + 0x10, struct.pack('<BxxxI', kind, value))
    for r, v in (('r11', key), ('r6', RECORDS), ('sp', sp)):
        m.reg(r, v)
    m.stray = None
    m.uc.emu_start(FILE_KEY | 1, FILE_KEY_STORED, count=100)
    assert m.stray is None and m.reg('pc') == FILE_KEY_STORED


def run_buffer_loop(m4emu, m, entries):
    """Set edit buffer's settings loop (0x28deb394..0x28deb3c8) over (key, value) entries, the parse stubbed to give each value."""
    m.stub(0x28de8ff4, lambda m: m.write(m.stack_args(1)[0], struct.pack('<BxxxI', 1, m.reg('r0'))))
    for i, (key, value) in enumerate(entries):
        m.write(ENTRY + 32 * i, struct.pack('<8I', 0, 0, key, 0, value, 0, 0, 0))
    for r, v in (('r6', ENTRY), ('r8', len(entries)), ('r9', RECORDS), ('sp', m4emu.STACK_TOP - 0x80)):
        m.reg(r, v)
    m.stray = None
    m.uc.emu_start(0x28deb394 | 1, 0x28deb3c8, count=10_000)
    assert m.stray is None and m.reg('pc') == 0x28deb3c8


KEPT = struct.pack('<BxxxI', 2, 0x00000aa5)
FLOAT_DEFAULT = struct.pack('<BxxxI', 3, FLOAT_ONE)


@pytest.mark.firmware
def test_a_preset_carrying_container_keys_leaves_every_container_as_it_was(m4emu):
    """Stock stores a preset's settings by key up to 0x88, so the reload after an over-DSP preset, which carries float 1.0 on the
    containers, put every virtual setting there back to its default; a build with virtual settings skips the containers in both
    stores (a stored preset's load and set edit buffer) and still stores every other key."""
    for built in (False, True):
        m = Built(m4emu, demo_build()).m if built else stock_m4(m4emu)
        keys = (16, 98, 0x88, *setting_ids.CONTAINERS, 0x89)
        for key in keys:
            m.write(record(key) + 8, KEPT)
        for key in keys:
            run_file_key(m4emu, m, key, 3, FLOAT_ONE)
        for key in keys:
            skipped = key == 0x89 or built and key in setting_ids.CONTAINERS
            assert m.read(record(key) + 8, 8) == (KEPT if skipped else FLOAT_DEFAULT), (built, key)
        for cid in setting_ids.CONTAINERS:
            m.write(record(cid) + 8, KEPT)
        run_buffer_loop(m4emu, m, [(16, 0x42f00000)] + [(cid, FLOAT_ONE) for cid in setting_ids.CONTAINERS] + [(98, 1)])
        assert m.u32(record(16) + 0xc) == 0x42f00000 and m.u32(record(98) + 0xc) == 1
        for cid in setting_ids.CONTAINERS:
            assert m.read(record(cid) + 8, 8) == (KEPT if built else struct.pack('<BxxxI', 2, FLOAT_ONE)), (built, cid)


@pytest.mark.firmware
def test_xl_preset_settings_stores_are_the_stomp_ones():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    read = reader(pa.get_entry_swapped(pa.load_l6ia_from_any(path)[0], 0))
    stomp = reader(stock_e0())
    (file_site, _), (buffer_site, _, _) = pm.XL_MENU.preset_file_key, pm.XL_MENU.preset_buffer_key
    assert read(file_site - 8, 0x24) == stomp(FILE_KEY - 8, 0x24)
    assert read(buffer_site - 0x14, 0x24) == stomp(BUFFER_KEY - 0x14, 0x24)


STOCK_SETTINGS_FUNCTIONS = {   # unit: (stock file variable, get, GET_VALUE, store write, limits, label, step, class, mutex lock, unlock)
    'HX Stomp': ('HX_STOMP_HXF', 0x28e1ef64, pm.GET_VALUE, 0x28e1f0d8, 0x28e20280, 0x28d97634, 0x28e20158, 0x28e20250, MUTEX_LOCK,
                 MUTEX_UNLOCK),
    'HX Stomp XL': ('HX_STOMP_XL_HXF', 0x28e25390, 0x28e25c70, 0x28e25504, 0x28e266ac, 0x28d9a324, 0x28e26584, 0x28e2667c, 0x28e2ae80,
                    0x28e2aef8),
}


@pytest.mark.firmware
@pytest.mark.parametrize('unit', STOCK_SETTINGS_FUNCTIONS)
def test_no_stock_store_holds_a_virtual_id(m4emu, unit):
    """Every virtual ID gets -3 from the stock get (which the setters and the reset call first), GET_VALUE, the store write, the limits
    and the label, and nothing from the step; the class function alone gives 0xfa.. class 0, which the engine answers itself."""
    var, get, get_value, store, limits, label, step, klass, lock, unlock = STOCK_SETTINGS_FUNCTIONS[unit]
    path = os.environ.get(var)
    if not path:
        pytest.skip(f'{var} is not set')
    e0 = pa.get_entry_swapped(pa.load_l6ia_from_any(path)[0], 0)
    hdr, poff, slen, va, _ = pa._parse_e0_segments(e0)[6]
    m = m4emu.M4(e0[poff:poff + slen], va)
    for fn in (lock, unlock):
        m.stub(fn)
    for pid in setting_ids.VIRTUAL_IDS:
        for fn, *args in ((get, OUT), (get_value, OUT), (store, OUT, 8), (limits, LIMITS), (label, DST, 0x21)):
            assert m.call(fn, pid, *args) == 0xfffffffd, (hex(fn), hex(pid))
        assert m.call(step, pid, 0, 1) == 0, hex(pid)
        m.write(DST, b'\xee')
        assert (m.call(klass, pid, DST), m.read(DST, 1)) == ((0, b'\0') if pid >= 0xfa else (0xfffffffd, b'\xee')), hex(pid)


@pytest.mark.firmware
def test_stock_owned_sites_are_as_expected():
    read = reader(stock_e0())
    for fn, stock in pm.VIRTUAL_HOOKS.values():
        assert read(fn, len(stock)) == stock
    assert read(FILE_KEY, 4) == pm.PRESET_FILE_KEY[1] and read(BUFFER_KEY, 4) == pm.PRESET_BUFFER_KEY[1]
    assert read(FILE_KEY + 8, 2) == bytes.fromhex('d1d8')     # bhi: the key's store skipped
    assert read(BUFFER_NEXT - 2, 2) == bytes.fromhex('da60')  # str r2,[r3,#0xc]: the store the skip jumps over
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
       'HX_PHONES_BLOCK': '1', 'HX_LABEL_COLOR': '1', 'HX_GR': '1', 'HX_VOLUME_OFF': '1', 'HX_MORE_BLOCKS': '1',
       'HX_DIST_XOVER': '1', 'HX_IO_METER': '1'}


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


GLOBALS_SITES = {   # unit: (stock file variable, the upload's call of the handler, the handler, its reset call, the reset, the menu's)
    'HX Stomp': ('HX_STOMP_HXF', 0x28e1bf22, 0x28dea09c, 0x28dea272, 0x28e20328, 0x28dcf306),
    'HX Stomp XL': ('HX_STOMP_XL_HXF', 0x28e2238a, 0x28df00dc, 0x28df02b2, 0x28e26754, 0x28dd4db6),
}


def unit_e0(var):
    path = os.environ.get(var)
    if not path:
        pytest.skip(f'{var} is not set')
    return pa.get_entry_swapped(pa.load_l6ia_from_any(path)[0], 0)


@pytest.mark.firmware
@pytest.mark.parametrize('unit', GLOBALS_SITES)
def test_stock_globals_upload_copies_unfiltered_and_resets_every_record(unit):
    """HX Edit's globals upload (0x56) reaches the handler from one call; the handler's re-apply skips 105..116, but its copy does
    not, and a failed re-apply calls the reset of every record, which the menu's Factory Settings calls too (left stock)."""
    var, site, handler, reset_call, reset, menu_call = GLOBALS_SITES[unit]
    read = reader(unit_e0(var))
    layout = pm.STOMP_MENU if unit == 'HX Stomp' else pm.XL_MENU
    assert layout.globals_call == (site, handler)
    assert branch_target(site, read(site, 4)) == handler
    assert branch_target(reset_call, read(reset_call, 4)) == reset
    assert branch_target(menu_call, read(menu_call, 4)) == reset
    skip = handler + 0xd2
    assert read(skip, 4) == bytes.fromhex('a4f16903')                 # sub.w r3,r4,#0x69: the re-apply skips 105..116
    assert read(skip + 6, 2) == bytes.fromhex('0b2b')                 # cmp r3,#0xb


def built_globals(m4emu, unit):
    """The built Entry 0 of a demo build for unit in unicorn, with the locks stubbed: (m, the call's new target)."""
    var, site, handler, *_ = GLOBALS_SITES[unit]
    if unit == 'HX Stomp':
        e0, layout = demo_build(), pm.STOMP_MENU
    else:
        archive = pa.load_l6ia_from_any(os.environ.get(var) or pytest.skip(f'{var} is not set'))[0]
        demo = types.ModuleType('features.demo')
        demo.SETTINGS = (POS, DIR, WIDE)
        entries, _ = pm.menu_entries(lambda n: pa.get_entry_swapped(archive, n), [splash, demo], {},
                                     {'demo.pos': 0xcc, 'demo.dir': 0xcd, 'demo.wide': 0xce}, virtual=PACKING, layout=pm.XL_MENU)
        e0, layout = entries[0], pm.XL_MENU
    _, poff, slen, va, _ = pa._parse_e0_segments(e0)[6]
    m = m4emu.M4(e0[poff:poff + slen], va)
    for name in ('MUTEX_LOCK', 'MUTEX_UNLOCK'):
        m.stub(layout.virtual_addresses[name] & ~1)
    return m, layout.virtual_addresses, branch_target(site, reader(e0)(site, 4))


@pytest.mark.firmware
@pytest.mark.parametrize('unit', GLOBALS_SITES)
def test_built_globals_upload_runs_the_handler_through_the_guard(m4emu, unit):
    """In a build with virtual settings the call goes to virt_globals, which calls the stock handler with its arguments and puts back
    the containers it leaves as floats, keeping the ints."""
    _, site, handler, *_ = GLOBALS_SITES[unit]
    m, addresses, target = built_globals(m4emu, unit)
    assert target != handler
    at = lambda cid: addresses['RECORDS'] + 40 * cid + 8
    for cid in setting_ids.CONTAINERS:
        m.write(at(cid), struct.pack('<BxxxI', 2, 0x100 + cid))

    def upload(m):
        assert (m.reg('r0'), m.reg('r1'), m.reg('r2')) == UPLOAD
        for cid in setting_ids.CONTAINERS:
            m.write(at(cid), struct.pack('<BxxxI', *((2, 0x200 + cid) if cid % 2 else (3, FLOAT_ONE))))
        m.reg('r0', 0xfffffffd)
    m.stub(handler, upload)
    assert m.call(target, *UPLOAD) == 0xfffffffd and m.calls(handler)
    for cid in setting_ids.CONTAINERS:
        assert m.read(at(cid), 8) == struct.pack('<BxxxI', 2, (0x200 if cid % 2 else 0x100) + cid), cid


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
def test_built_turn_of_a_wide_setting_moves_one_value_a_detent(m4emu):
    """Wide (0..199) on page 0's third slot, through the stock step: four counts move it one value, as Position, where the
    stock step alone would move 199 / 50, four; eight counts in one event two; it stops at 0 and 199."""
    b = Built(m4emu, demo_build())
    m = b.m
    m.write(record(116) + 8, struct.pack('<BxxxI', 3, FLOAT_ONE))
    m.write(VIEW, b'\0' * 0x50)
    m.write(VIEW + 0xa, bytes([6, 0]))
    m.call(0x28dcef50, VIEW, 2, 4)
    assert b.get(0xce) == (0, (2, 8))
    m.call(0x28dcef50, VIEW, 2, 8)
    assert b.get(0xce) == (0, (2, 10))
    m.call(0x28dcef50, VIEW, 2, -4 * 11)
    assert b.get(0xce) == (0, (2, 0))
    for _ in range(4):
        m.call(0x28dcef50, VIEW, 2, 400)
    assert b.get(0xce) == (0, (2, 199))
    m.call(0x28dcef50, VIEW, 2, -4)
    assert b.get(0xce) == (0, (2, 198))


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

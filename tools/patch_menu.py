#!/usr/bin/env python3
"""patch_menu.py - the HXtra sections of Global Settings and the features of tools/features for the HX Stomp and HX Stomp XL 3.80.0
firmware.

The features say what they add (settings, code, hooks, inputs); this builds their pages, labels, limits and value text, places their
code and M4 modules in the code cave, and refuses two writes to the same bytes of any entry, so two features that hook one place
without sharing it fail the build instead of the last one winning.

Each unit's addresses are a MenuLayout: STOMP_MENU (the default) and XL_MENU. Build for the XL by passing its layout:
menu_entries(load, layout=XL_MENU), patch_menu(l6ia, layout=XL_MENU) or `patch_menu.py --device HX_Stomp_XL`. For another unit, pass
dataclasses.replace(XL_MENU, field=address, ...). The engine reads only the layout. The module-level addresses (GET_VALUE, SITES,
STRIP_LOOPS, ... in LAYOUT_GLOBALS) are the HX Stomp's, copied into STOMP_MENU and XL_MENU at import, so setting one would change
nothing: it raises AttributeError instead. The engine's own M4 modules (strip.s, virtual_settings.s, preset_keys.s) take every
address from the layout through their generated .inc files, so a unit needs no copies of them."""
import argparse
import hashlib
import os
import struct
import sys
import tempfile
import types
from dataclasses import dataclass, replace

import features
import image_store
import l6ia
import patch_amp as pa
import setting_ids

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STOCK_BASE = 0x28d8fa80          # Entry 0 code segment of the HX Stomp 3.80.0 (the XL's differs)
NAMES_LONG, NAMES_SHORT, NAME_LEN = 0x28e25624, 0x28e26498, 27   # 'Page\nName' char[27] per parameter ID, shown name first
EMPTY_SLOT = 0x17e
GET_VALUE = 0x28e1f844           # (ID, out): the value at out + 4
SETTER, SETTER_CONTEXT = 0x28e1f8f4, 0x28e007ec     # (context, ID, record {type, -, -, -, value}, how); context from SETTER_CONTEXT()

# Limits come from the tbh tables at 0x28e1ead4 (ID 18's entry is an enum 0..1). The settings reader keeps IDs up to 0x95 in one store.
LIMITS_TAB_LOW, LIMITS_TAB_HIGH = 0x28e1ebbc, 0x28e1eaf0         # tbh bases for IDs 1..0x37 and 0x3f..0x9a
MAIN_STORE_IDS = (*range(1, 0x38), *range(0x3f, 0x96))
ENUM01_TARGET = 0x28e1ec66       # limits code for an integer 0..1, default 0
LIMITS_TAIL, LIMITS_TAIL_STOCK = 0x28e1ed36, bytes.fromhex('0372')     # stores type r3, default r2, min r1, max r4; strb r3,[r0,#8]
TEXT_FN, TEXT_FN_STOCK, TEXT_FN_CONT = 0x28d9775c, bytes.fromhex('30b5 85b0'), 0x28d97760   # (ID, value) -> text; push {r4,r5,lr}; sub sp,#0x14
STRCPY, VALUE_LEN = 0x28e24c78, 20                               # the function's own copy, and its string stride

# Virtual settings (tools/setting_ids.py VIRTUAL): the settings functions the Global Settings menu calls, for the engine alone
# The preset file (0x28df2060): the features' keys go after the map, whose count, written up front, is rewritten after the TOC; the
# load reads them back with section 10, the bytes from the end of key 10 to the end of the file, which stock parses only as far as
# key 12's names. (site, the stock function it calls, the engine's handler)
PRESET_FILE_CALLS = ((0x28df20f2, 0x28deacf4, 'pk_serialize'), (0x28df210a, 0x28deabdc, 'pk_toc'), (0x28deb53c, 0x28def9a8, 'pk_section'))
# Set edit buffer (0x15: 0x28df1fa4 -> 0x28deb1f4, which reads the buffer by its TOC and never section 10): its call of the snapshot
# parser, the only one on that path (the file load's is 0x28deb862)
PRESET_BUFFER_CALL = (0x28deb34a, 0x28de42c4, 'pk_buffer')
NAMES_KEY = 12
VIRTUAL_HOOKS = {   # name: (function, its stock first instructions)
    'get': (GET_VALUE, bytes.fromhex('b0f5bf7f')),           # cmp.w r0,#0x17e
    'limits': (0x28e20280, bytes.fromhex('cb2808b5')),       # (ID, record) -> the record: cmp r0,#0xcb; push {r3,lr}
    'class': (0x28e20250, bytes.fromhex('cb2805d9')),        # (ID, out byte): cmp r0,#0xcb; bls
    'label': (0x28d97634, bytes.fromhex('f0b5bd28')),        # (ID, dst, length) -> the long label: push {r4-r7,lr}; cmp r0,#0xbd
}
# Preset settings stores that take any key up to 0x88: the reload after an over-DSP preset writes float 1.0 over the containers
PRESET_FILE_KEY = (0x28dea6ba, bytes.fromhex('bbf1880f'))                       # cmp.w r11,#0x88 in the file's settings apply 0x28dea5c8
PRESET_BUFFER_KEY = (0x28deb3b4, bytes.fromhex('b368079a'), 0x28deb3c2)         # set edit buffer's key and value loads; its next entry
# HX Edit's globals upload (editor command 0x56) copies every record unfiltered, and a failed re-apply resets all 137 to 1.0f
GLOBALS_RECEIVED = (0x28e1bf22, 0x28dea09c)     # the upload's receive function: its call of the Global Settings received handler
VIRTUAL_LABEL_LEN = 36           # the menu asks for 0x21 bytes
FROM_DEFAULT = 0x80              # in a virtual setting's width byte (a width is at most 32): its field holds value - default
REMOVED = 0x40                   # in a virtual setting's width byte: it has removed choices, its mask in VIRT_REMOVED_TABLE
REMOVED_SPAN = 16                # the mask's bits: the stored numbers a removed choice may have
STEP_RANGE = 0x80                # the stock step moves a wider int range by range / 50 a detent: the engine narrows it (VIRT_WIDE)
VIRTUAL_ADDRESSES = {
    'RECORDS': 0x2845ee9c, 'STORE_LOCK': 0x2845ee88, 'DIRTY': 0x2845ee95,
    'MUTEX_LOCK': 0x28e24c01, 'MUTEX_UNLOCK': 0x28e24bb1, 'MEMCPY': 0x28e24c79,
    'SETTINGS_CTX': 0x28e007ed, 'STEP_MATH': 0x28dfe6a9, 'CHANGED': 0x28dceb31,
    'CLASS_ABOVE': 0x28e20255, 'CLASS_BELOW': 0x28e20261,
    'TURN_STUB': 0x28dcef97, 'TURN_EXIT': 0x28dcef8f,
    'CLICK_STUB': 0x28dcee7b, 'CLICK_DONE': 0x28dceeab,
    'KNOB_SETTER': 0x28e1f459,      # (context, ID, {type, value}, 1): the store a stock knob turn ends in (the step 0x28e20158)
}
# The paint of a Global Settings slot (0x28dce6e0) reads a setting other than IDs 14 and 15 here, its limits then its value: an extra
# value's flag shows through them (features.Extra). (site, the stock function it calls, the engine's handler)
PAINT_CALLS = ((0x28dce752, 0x28e20280, 'virt_paint_limits'), (0x28dce764, GET_VALUE, 'virt_paint_get'))
VIRTUAL_ADDRESSES_XL = {
    'RECORDS': 0x28461654, 'STORE_LOCK': 0x28461640, 'DIRTY': 0x2846164d,
    'MUTEX_LOCK': 0x28e2ae81, 'MUTEX_UNLOCK': 0x28e2aef9, 'MEMCPY': 0x28e2af79,
    'SETTINGS_CTX': 0x28e0690d, 'STEP_MATH': 0x28e047c9, 'CHANGED': 0x28dd45e1,
    'CLASS_ABOVE': 0x28e26681, 'CLASS_BELOW': 0x28e2668d,
    'TURN_STUB': 0x28dd4a47, 'TURN_EXIT': 0x28dd4a3f,
    'CLICK_STUB': 0x28dd492b, 'CLICK_DONE': 0x28dd495b,
}

# Each feature with settings is a category of its own from 6 on. Each array below has one entry per category.
NAV_CMP, NAV_CMP_STOCK = 0x28dcf162, bytes.fromhex('052b')       # cmp r3,#5 (last category)
NAV_WRAP, NAV_WRAP_STOCK = 0x28dcf1a8, bytes.fromhex('0521')     # movs r1,#5 (going left of the first)
ARRAYS = {   # name: (stock address, literal pool words that point at it)
    'pages': (0x28e3b588, (0x28dce99c, 0x28dcf408)),
    'vals': (0x28e3b5b8, (0x28dce9a8, 0x28dcea8c)),      # the icon by the title: an image index
    'names': (0x28e3b5d0, (0x28dce9a4, 0x28dcea84)),
}
# The icon strip across the top: six image widgets the view sets from these lists of images, dim and lit, at the x of each slot (their
# left edge; their y is the middle). Four copies of one loop set them; each sends the view to src/m4/strip.s, which scrolls the strip.
STRIP_DIM, STRIP_LIT, STRIP_X = 0x28e3b5f8, 0x28e3b628, 0x28e3b610
STRIP_LOOPS = {     # the loop's first instruction (the view in r6): (its stock bytes, the code after it)
    0x28dcf4ee: (bytes.fromhex('7379a3420cbf58f8241057f824102846013455f08afb062c05f12405f0d1'), 0x28dcf50c),
    0x28dcf554: (bytes.fromhex('00e07179a1420cbf58f8241057f824102846013455f056fb062c05f12405f0d1'), 0x28dcf574),
    0x28dcf628: (bytes.fromhex('7379a3420cbf58f8241057f824102846013455f0edfa062c05f12405f0d1'), 0x28dcf646),
    0x28dcf67e: (bytes.fromhex('7379a3420cbf58f8241057f824102846013455f0c2fa062c05f12405f0d1'), 0x28dcf646),
}
STRIP_DIMMED = 0.39             # a stock strip icon's dim pixels are its lit ones times 0.36..0.44, 0.39 on average
STRIP_SCALE = 1.6               # a stock strip icon is its section icon at 1.38..1.78 times the size, 1.6 on average
# Stock categories a feature's MENU may name: (category, its page table, as each dispatch's own literal loads it). The table is
# copied with the features' settings in its trailing empty slots and on pages after it, since the next category's table follows it.
STOCK_CATEGORIES = {'Ins/Outs': (0, 0x28e3b55c), 'Footswitches': (2, 0x28e3b550), 'Displays': (5, 0x28e3b540)}
TITLE_LEN = 64                   # the title setter 0x28dc5f20 copies at most 64 bytes
ICONS = {   # the stock image index of each icon a feature may name (tests check them against Entry 7's names)
    'Icon_Displays': 0x48,       # a feature's section icon when it names none
    'Icon_Tempo': 0x181,
    'Icon_DualIR': 0x100,
}
# Sites that switch on the category with `cmp rN,#5; bhi exit; tbb`: (hook, cat reg, page reg, table reg, tbb, exit, stub).
# The stub is category 2's generic case entered after its table load: it sets the slot in r4 itself, which some cases leave to the category.
SITES = {
    'lookup': (0x28dce652, 3, 3, 2, 0x28dce656, 0x28dce6c0, 0x28dce664),
    'touch': (0x28dceb44, 4, 3, 2, 0x28dceb48, 0x28dceb74, 0x28dcebd0),
    'touch0': (0x28dcec2a, 4, 2, 3, 0x28dcec2e, 0x28dcece0, 0x28dcec44),
    'click': (0x28dcee68, 3, 3, 2, 0x28dcee6c, 0x28dceebc, 0x28dcee7a),
    'turn': (0x28dcef58, 4, 3, 2, 0x28dcef5c, 0x28dcef8e, 0x28dcef96),
}


class Asm:
    """Thumb halfwords with labels, 16-bit conditional/unconditional branches and 32-bit B.W/BL."""

    def __init__(self, base):
        self.base, self.items, self.labels = base, [], {}

    def pos(self):
        return sum(len(x) if isinstance(x, bytes) else x[1] for x in self.items)

    def h(self, *hws):
        self.items.append(b''.join(struct.pack('<H', x) for x in hws))

    def raw(self, data):
        self.items.append(bytes(data))

    def label(self, name):
        self.labels[name] = self.base + self.pos()

    def b16(self, kind, target):    # kind: 'eq', 'ne', 'lo', 'hi', 'ls' or 'b'
        self.items.append((kind, 2, target))

    def bw(self, target):
        self.items.append(('bw', 4, target))

    def bl(self, target):
        self.items.append(('bl', 4, target))

    def movw_movt(self, rd, value):
        self.raw(pa._encode_thumb_movw(rd, value & 0xffff))
        hw1, hw2 = struct.unpack('<2H', pa._encode_thumb_movw(rd, value >> 16))
        self.raw(struct.pack('<2H', hw1 | 0x80, hw2))

    def bytes(self):
        out, at = b'', self.base
        for x in self.items:
            if isinstance(x, bytes):
                out += x
                at += len(x)
                continue
            kind, n, target = x
            dst = self.labels[target] if isinstance(target, str) else target
            if kind in ('bw', 'bl'):
                hw1, hw2 = struct.unpack('<2H', pa.thumb_bw(at, dst))
                out += struct.pack('<2H', hw1, hw2 | (0x4000 if kind == 'bl' else 0))
            else:
                off = (dst - (at + 4)) // 2
                if kind == 'b':
                    assert -1024 <= off < 1024, 'branch out of range'
                    out += struct.pack('<H', 0xe000 | (off & 0x7ff))
                else:
                    assert -128 <= off < 128, 'conditional branch out of range'
                    out += struct.pack('<H', 0xd000 | ({'eq': 0, 'ne': 1, 'lo': 3, 'hi': 8, 'ls': 9}[kind] << 8) | (off & 0xff))
            at += n
        return out


class Cave:
    """Bytes appended to the end of the code segment."""

    def __init__(self, va):
        self.va, self.buf = va, bytearray()

    def next(self, align=4):
        return self.va + len(self.buf) + (-len(self.buf)) % align

    def add(self, data, align=4):
        at = self.next(align)
        self.buf += b'\0' * (at - self.va - len(self.buf)) + data
        return at


thumb_bw = pa.thumb_bw


def bl(at, target):
    hw1, hw2 = struct.unpack('<2H', pa.thumb_bw(at, target))
    return struct.pack('<2H', hw1, hw2 | 0x4000)


@dataclass(frozen=True)
class MenuLayout:
    base: int
    names_long: int
    names_short: int
    limits_low: int
    limits_high: int
    enum01: int
    limits_tail: int
    text_fn: int
    text_cont: int
    strcpy: int
    get: int
    setter: int
    context: int
    virtual_hooks: dict
    virtual_addresses: dict
    paint_calls: tuple
    preset_file_key: tuple
    preset_buffer_key: tuple
    globals_call: tuple
    preset_calls: tuple
    preset_buffer: tuple
    preset_get: int
    preset_flag: int
    nav_cmp: int
    nav_wrap: int
    arrays: dict
    strip_dim: int
    strip_lit: int
    strip_x: int
    strip_image: int
    strip_pos: int
    strip_loops: dict
    categories: dict
    sites: dict


STOMP_MENU = MenuLayout(
    base=STOCK_BASE, names_long=NAMES_LONG, names_short=NAMES_SHORT, limits_low=LIMITS_TAB_LOW,
    limits_high=LIMITS_TAB_HIGH, enum01=ENUM01_TARGET, limits_tail=LIMITS_TAIL, text_fn=TEXT_FN,
    text_cont=TEXT_FN_CONT, strcpy=STRCPY, get=GET_VALUE, setter=SETTER, context=SETTER_CONTEXT,
    virtual_hooks=VIRTUAL_HOOKS, virtual_addresses=VIRTUAL_ADDRESSES, paint_calls=PAINT_CALLS, preset_file_key=PRESET_FILE_KEY,
    preset_buffer_key=PRESET_BUFFER_KEY, globals_call=GLOBALS_RECEIVED, preset_calls=PRESET_FILE_CALLS,
    preset_buffer=PRESET_BUFFER_CALL,
    preset_get=0x28d92a98, preset_flag=0x28e026f0, nav_cmp=NAV_CMP, nav_wrap=NAV_WRAP,
    arrays=ARRAYS, strip_dim=STRIP_DIM, strip_lit=STRIP_LIT, strip_x=STRIP_X, strip_image=0x28e24c19,
    strip_pos=0x28e24c69, strip_loops=STRIP_LOOPS, categories=STOCK_CATEGORIES, sites=SITES)

XL_MENU_SHIFT, XL_DATA_SHIFT = 0x5ab0, 0x66a4
XL_STRIP_LOOPS = {}
for index, (site, (stock, after)) in enumerate(STRIP_LOOPS.items()):
    call = 20 if index == 1 else 18
    xl_site = site + XL_MENU_SHIFT
    XL_STRIP_LOOPS[xl_site] = (stock[:call] + bl(xl_site + call, 0x28e2ade0) + stock[call + 4:], after + XL_MENU_SHIFT)
XL_MENU = replace(
    STOMP_MENU, base=0x28d92230, names_long=0x28e2ba60, names_short=0x28e2c8d4,
    limits_low=0x28e24fe8, limits_high=0x28e24f1c, enum01=0x28e25092, limits_tail=0x28e25136,
    text_fn=0x28d9a44c, text_cont=0x28d9a450, strcpy=0x28e2af78, get=0x28e25c70,
    setter=0x28e25d20, context=0x28e0690c,
    virtual_hooks={name: (fn + (0x2cf0 if name == 'label' else 0x642c), stock) for name, (fn, stock) in VIRTUAL_HOOKS.items()},
    virtual_addresses=VIRTUAL_ADDRESSES_XL, paint_calls=(),
    preset_file_key=(PRESET_FILE_KEY[0] + 0x6040, PRESET_FILE_KEY[1]),
    preset_buffer_key=(PRESET_BUFFER_KEY[0] + 0x6040, PRESET_BUFFER_KEY[1], PRESET_BUFFER_KEY[2] + 0x6040),
    globals_call=(0x28e2238a, 0x28df00dc),
    preset_calls=((0x28df820a, 0x28df0d34, 'pk_serialize'), (0x28df8222, 0x28df0c1c, 'pk_toc'),
                  (0x28df157c, 0x28df59e0, 'pk_section')), preset_buffer=None,
    preset_get=0x28d95248, preset_flag=0x28e08810, nav_cmp=NAV_CMP + XL_MENU_SHIFT, nav_wrap=NAV_WRAP + XL_MENU_SHIFT,
    arrays={name: (table + XL_DATA_SHIFT, tuple(ptr + XL_MENU_SHIFT for ptr in pointers)) for name, (table, pointers) in ARRAYS.items()},
    strip_dim=STRIP_DIM + XL_DATA_SHIFT, strip_lit=STRIP_LIT + XL_DATA_SHIFT, strip_x=STRIP_X + XL_DATA_SHIFT,
    strip_image=0x28e2ade1, strip_pos=0x28e2ae51, strip_loops=XL_STRIP_LOOPS,
    categories={'Ins/Outs': (0, 0x28e41c00), 'Footswitches': (2, 0x28e41bec), 'Displays': (5, 0x28e41bdc)},
    sites={name: (site[0] + XL_MENU_SHIFT, *site[1:4], *(address + XL_MENU_SHIFT for address in site[4:])) for name, site in SITES.items()})

# The globals the layouts above were built from: the engine never reads them again, so a write to one is refused.
LAYOUT_GLOBALS = frozenset((
    'STOCK_BASE', 'NAMES_LONG', 'NAMES_SHORT', 'GET_VALUE', 'SETTER', 'SETTER_CONTEXT', 'LIMITS_TAB_LOW', 'LIMITS_TAB_HIGH',
    'ENUM01_TARGET', 'LIMITS_TAIL', 'TEXT_FN', 'TEXT_FN_CONT', 'STRCPY', 'PRESET_FILE_CALLS', 'PRESET_BUFFER_CALL', 'VIRTUAL_HOOKS',
    'PRESET_FILE_KEY', 'PRESET_BUFFER_KEY', 'GLOBALS_RECEIVED', 'VIRTUAL_ADDRESSES', 'VIRTUAL_ADDRESSES_XL', 'PAINT_CALLS',
    'NAV_CMP', 'NAV_WRAP', 'ARRAYS', 'STRIP_DIM', 'STRIP_LIT', 'STRIP_X', 'STRIP_LOOPS', 'XL_STRIP_LOOPS', 'STOCK_CATEGORIES', 'SITES',
    'XL_MENU_SHIFT', 'XL_DATA_SHIFT'))


class _LayoutGuard(types.ModuleType):
    def __setattr__(self, name, value):
        if name in LAYOUT_GLOBALS:
            raise AttributeError(f'patch_menu.{name} is not read by the engine (STOMP_MENU and XL_MENU copied it at import), so '
                                 f'setting it would change nothing. Build for another unit by passing its layout: '
                                 f'menu_entries(..., layout=XL_MENU), or layout=dataclasses.replace(XL_MENU, ...) for a new one')
        super().__setattr__(name, value)

    def __delattr__(self, name):
        if name in LAYOUT_GLOBALS:
            raise AttributeError(f'patch_menu.{name} cannot be deleted: build for another unit with menu_entries(..., layout=...)')
        super().__delattr__(name)


if getattr(sys.modules.get(__name__), '__dict__', None) is globals():     # also true under runpy, which the setup page's worker uses
    sys.modules[__name__].__class__ = _LayoutGuard


def cmp_imm(r, i):
    return 0x2800 | (r << 8) | i


def limits_entry(pid, layout=STOMP_MENU):
    """(tbh base, address of the ID's entry) of a main-store ID."""
    if pid not in MAIN_STORE_IDS:
        raise SystemExit(f'patch-menu: setting ID {pid} is not in the settings reader\'s main store (1..0x37, 0x3f..0x95)')
    return (layout.limits_low, layout.limits_low + 2 * (pid - 1)) if pid < 0x38 else \
        (layout.limits_high, layout.limits_high + 2 * (pid - 0x3f))


def dispatch_cave(at, site, tables, stub=None):
    """cmp reg,#category -> our table ({category: table}: a feature's own from 6 on, or a stock category's copy with our pages): page
    and table into the generic case's registers, then into that case (or stub, which ends there or at the site's exit itself)."""
    _, reg, page, tab, tbb, exit_, generic = site
    stub = stub or generic
    a = Asm(at)
    for cat in tables:
        a.h(cmp_imm(reg, cat))
        a.b16('eq', f'mine{cat}')
    a.h(cmp_imm(reg, 5))
    a.b16('hi', 'exit')
    a.bw(tbb)
    a.label('exit')
    a.bw(exit_)
    for cat, table in tables.items():
        a.label(f'mine{cat}')
        a.h(0x7ac0 | page)                  # ldrb page,[r0,#0xb]
        a.movw_movt(tab, table)
        a.bw(stub)
    return a.bytes()


def text_cave(at, tables, layout=STOMP_MENU, extras=None):
    """Runs the two instructions the hook replaced, then answers our IDs (ID -> (strings, max, default)) and the extra values of
    stock IDs (ID -> (string, value)), and leaves others to stock."""
    a = Asm(at)
    a.raw(bytes.fromhex('30b5 85b0'))       # push {r4,r5,lr}; sub sp,#0x14
    for pid, (table, max_, default) in tables.items():    # each ID's test next to its case, as a 16-bit bne reaches only 254 bytes
        a.h(cmp_imm(0, pid))
        a.b16('ne', f'not{pid}')
        a.h(0x684c, cmp_imm(4, max_))       # ldr r4,[r1,#4]: the value; cmp r4,#max
        a.b16('ls', f'in{pid}')
        a.h(0x2400 | default)               # movs r4,#default
        a.label(f'in{pid}')
        a.movw_movt(1, table)
        a.bw('common')
        a.label(f'not{pid}')
    for pid, (string, value) in (extras or {}).items():    # last, near the stock case their other values go to
        a.h(cmp_imm(0, pid))
        a.b16('ne', f'notx{pid}')
        a.h(0x684c, cmp_imm(4, value))      # ldr r4,[r1,#4]: the value; cmp r4,#value
        a.b16('ne', 'stock')
        a.movw_movt(1, string)
        a.h(0x2400)                         # movs r4,#0
        a.bw('common')
        a.label(f'notx{pid}')
    a.label('stock')
    a.bw(layout.text_cont)
    a.label('common')
    a.h(0x4610, 0x461a)                     # mov r0,r2 (dst); mov r2,r3 (len)
    a.h(0xeb04, 0x0484, 0xeb01, 0x0184)     # r4 *= 5; r1 += r4 * 4: table + 20 * value
    a.bl(layout.strcpy)
    a.h(0x2000, 0xb005, 0xbd30)             # movs r0,#0; add sp,#0x14; pop {r4,r5,pc}
    return a.bytes()


def cut(code):
    """The offset of an instruction of Thumb code that its end cuts in two, else None."""
    i = 0
    while i < len(code):
        n = 4 if struct.unpack_from('<H', code, i)[0] >> 11 >= 0x1d else 2
        if i + n > len(code):
            return i
        i += n
    return None


def unmovable(code):
    """Why Thumb code cannot run at another address, as (offset of the instruction, reason), else None: an instruction that
    reads the PC (a literal load, adr, a branch, tbb), one the end cuts in two, or an IT block that runs past the end."""
    if cut(code) is not None:
        return cut(code), 'is cut in two by the end of the bytes'
    i, it_at, it_left = 0, 0, 0
    while i < len(code):
        hw = struct.unpack_from('<H', code, i)[0]
        wide = hw >> 11 >= 0x1d
        hw2 = struct.unpack_from('<H', code, i + 2)[0] if wide else 0
        if not wide and (hw & 0xf800 in (0x4800, 0xa000, 0xe000) or hw & 0xf500 == 0xb100
                         or hw & 0xf000 == 0xd000 and hw >> 9 & 7 != 7 or hw & 0xfc00 == 0x4400 and hw >> 3 & 0xf == 15):
            return i, 'reads the PC'
        if wide and (hw & 0xf800 == 0xf000 and hw2 & 0x8000 and (hw2 & 0x5000 or hw & 0x0380 != 0x0380)   # b.w, bl, blx, b<c>.w
                     or hw & 0xfe1f == 0xf81f or hw & 0xfe5f == 0xe85f or hw == 0xe8df    # literal loads, ldrd, tbb/tbh
                     or hw & 0xfe1f == 0xec1f                                              # vldr, ldc and vldm from the PC
                     or hw & 0xfbff in (0xf20f, 0xf2af) and not hw2 & 0x8000):            # adr.w
            return i, 'reads the PC'
        it_left = max(it_left - 1, 0)
        if not wide and hw & 0xff00 == 0xbf00 and hw & 0xf:
            it_at, it_left = i, 4 - ((hw & 0xf) & -(hw & 0xf)).bit_length() + 1
        i += 4 if wide else 2
    return (it_at, 'starts an IT block that runs past the end') if it_left else None


def chain_cave(at, original, before, after):
    """Before handlers, the original, after handlers, each with the hook's r0-r3 (no stack arguments); returns the original's r0, r1."""
    a = Asm(at)
    a.h(0xb57f)                             # push {r0-r6,lr}: the arguments, r4 and r5 for the result, r6 to keep 8-byte alignment
    for h in before:
        a.h(0xe89d, 0x000f)                 # ldm sp,{r0-r3}
        a.bl(h)
    a.h(0xe89d, 0x000f)
    a.movw_movt(12, original | 1)
    a.h(0x47e0, 0x4604, 0x460d)             # blx r12; mov r4,r0; mov r5,r1
    for h in after:
        a.h(0xe89d, 0x000f)
        a.bl(h)
    a.h(0x4620, 0x4629, 0xb004, 0xbd70)     # mov r0,r4; mov r1,r5; add sp,#16; pop {r4-r6,pc}
    return a.bytes()


def padded(s):
    return s.ljust(VALUE_LEN, b'\0')


def check_setting(feature, s):
    head, _, tail = s.label.partition(b'\n')
    if len(head) > 8 or len(tail) > 9:
        raise SystemExit(f'patch-menu: {feature}.{s.key}: label {s.label!r} is longer than 8 characters, newline, 9 characters')
    if not 1 <= len(s.values) <= 256 or any(len(v) >= VALUE_LEN for v in s.choices):
        raise SystemExit(f'patch-menu: {feature}.{s.key}: 1..256 values of at most {VALUE_LEN - 1} bytes')
    if not 0 <= s.default <= s.max or s.default in s.removed:
        raise SystemExit(f'patch-menu: {feature}.{s.key}: default {s.default} is not a value')
    if s.removed and (s.values[-1] is None or s.removed[-1] >= REMOVED_SPAN or s.from_default):
        raise SystemExit(f'patch-menu: {feature}.{s.key}: a removed choice (None) is one of values 0..{REMOVED_SPAN - 1} '
                         'before the last, and not in a from_default setting')


def check_title(feature):
    """Its section's title: TITLE, else its name in words."""
    t = getattr(feature, 'TITLE', None) or features.name(feature).replace('_', ' ').title()
    if not t.isascii() or not t.isprintable() or not 1 <= len(t) < TITLE_LEN:
        raise SystemExit(f'patch-menu: {features.name(feature)}: title {t!r} is not 1..{TITLE_LEN - 1} printable ASCII characters')
    return t.encode()


def icon(feature):
    """The image index of its section's icon: ICON's, else the Displays icon."""
    name = getattr(feature, 'ICON', None) or 'Icon_Displays'
    if name not in ICONS:
        raise SystemExit(f'patch-menu: {features.name(feature)}: icon {name!r} is not in ICONS: add it with its image index')
    return ICONS[name]


def strip_pictures(p, icon):
    """(dim, lit, width) of a feature category's strip icon, from its section icon as the stock ones are: its picture without its
    black border at STRIP_SCALE times the size, lit with its brightest channel at full and dim at STRIP_DIMMED of that."""
    e7, e8 = p.entry(7), p.entry(8)
    im = image_store.image_at(e7.data, e8.data, icon)
    if im.bpp != 16:
        raise SystemExit(f'patch-menu: image {icon:#x} is {im.bpp} bits per pixel, not RGB565')
    pixels = e8.read(im.offset, im.length)
    peak = image_store.peak(pixels)
    if not peak:
        raise SystemExit(f'patch-menu: image {icon:#x} is all black')
    pixels, w, h = image_store.trimmed(pixels, im.width, im.height)
    nw, nh = round(w * STRIP_SCALE), round(h * STRIP_SCALE)
    lit = image_store.resized(image_store.scaled(pixels, 1 / peak), w, h, nw, nh)
    lit_idx = p.add_image(icon, nw, nh, lit)
    return p.add_image(icon, nw, nh, image_store.scaled(lit, STRIP_DIMMED)), lit_idx, nw


def strip_inc(cats, centres, set_image=0x28e24c19, set_pos=0x28e24c69):
    """The text of strip.inc for src/m4/strip.s: the number of categories, each one's (dim, lit, width) and twice the middle x of
    each slot."""
    return '\n'.join([
        '@ strip.inc - generated by tools/patch_menu.py', f'.equ STRIP_COUNT, {len(cats)}',
        f'.equ SET_IMAGE, {set_image:#x}', f'.equ SET_POS, {set_pos:#x}',
        '.macro STRIP_CATS', *(f'    .hword {dim:#x}, {lit:#x}, {w}, 0' for dim, lit, w in cats), '.endm',
        '.macro STRIP_CENTRES', '    .hword ' + ', '.join(str(c) for c in centres), '.endm']) + '\n'


def add_strip(p, icons):
    """The icon strip as a carousel over every category (6 on: one more for each of icons, their section icons' image indices)."""
    layout = getattr(p, 'layout', STOMP_MENU)
    for at, (stock, _) in layout.strip_loops.items():
        p.expect(at, stock, 'a loop of the icon strip')
    e7, e8 = p.entry(7), p.entry(8)
    stock = [(p.u32(layout.strip_dim + 4 * i), p.u32(layout.strip_lit + 4 * i)) for i in range(6)]
    widths = [image_store.image_at(e7.data, e8.data, dim).width for dim, _ in stock]
    centres = [2 * p.u32(layout.strip_x + 4 * i) + w for i, w in enumerate(widths)]
    cats = [(dim, lit, w) for (dim, lit), w in zip(stock, widths)] + [strip_pictures(p, icon) for icon in icons]
    m = p.module('src/m4/strip.s', inc={'strip.inc': strip_inc(cats, centres, layout.strip_image, layout.strip_pos)})
    for at, (_, after) in layout.strip_loops.items():
        a = Asm(at)
        a.h(0x4630)                         # mov r0,r6
        a.bl(m['strip_update'])
        a.b16('b', after)
        p.put(at, a.bytes(), 'the icon strip')


def feature_settings(feature, layout=STOMP_MENU):
    settings = getattr(feature, 'SETTINGS', ())
    return getattr(feature, 'XL_SETTINGS', settings) if layout.base == XL_MENU.base else settings


def feature_extras(feature, layout=STOMP_MENU):
    return () if layout.base == XL_MENU.base else getattr(feature, 'EXTRAS', ())


def hxtra_inc(mods, ids, virt_set=None, layout=STOMP_MENU):
    """The text of hxtra.inc: every setting's ID, max and default, and the HXTRA_SETTING_GET and HXTRA_SETTING_SET macros;
    virt_set, the virtual settings engine's store, when the build has one."""
    lines = ['@ hxtra.inc - generated by tools/patch_menu.py from tools/features and tools/setting_ids.py']
    for m in mods:
        for s in feature_settings(m, layout):
            name = f'{features.name(m)}.{s.key}'
            if name in ids:
                sym = 'SETTING_' + name.replace('.', '_').upper()
                lines += [f'.equ {sym}, {ids[name]}', f'.equ {sym}_MAX, {s.max}', f'.equ {sym}_DEFAULT, {s.default}']
        for x in feature_extras(m, layout):
            name = f'{features.name(m)}.{x.key}'
            if name in ids:
                sym = 'SETTING_' + name.replace('.', '_').upper()
                lines += [f'.equ {sym}, {ids[name]:#x}', f'.equ {sym}_MAX, 1', f'.equ {sym}_DEFAULT, 0']
    get = layout.get | 1
    lines += [
        '.macro HXTRA_SETTING_GET',
        '.thumb_func',
        'hxtra_setting_get:              @ r0 ID, r1 max, r2 default -> r0 the value, the default when it is unset or above max',
        '    push {r1, r2, r4, lr}',
        '    sub sp, #8',
        '    mov r1, sp',
        f'    movw r3, #{get & 0xffff:#x}',
        f'    movt r3, #{get >> 16:#x}',
        '    blx r3                          @ GET_VALUE: r0 < 0 when the ID has no value',
        '    ldr r1, [sp, #4]',
        '    add sp, #8',
        '    pop {r2, r3}                    @ max, default',
        '    cmp r0, #0',
        '    blt 1f',
        '    cmp r1, r2',
        '    it ls',
        '    movls r3, r1',
        '1:  mov r0, r3',
        '    pop {r4, pc}',
        '.endm',
        '.macro HXTRA_SETTING_SET',
        '.thumb_func',
        'hxtra_setting_set:              @ r0 ID, r1 value: stored as an int, a virtual ID by the engine, any other by the stock setter',
        '    push {r4, lr}',
        '    sub sp, #8',
    ]
    if virt_set is not None:
        lines += [
            f'    cmp r0, #{setting_ids.VIRTUAL_IDS.start:#x}',
            '    blo 1f',
            f'    movw r3, #{(virt_set | 1) & 0xffff:#x}',
            f'    movt r3, #{(virt_set | 1) >> 16:#x}',
            '    blx r3',
            '    b 2f',
        ]
    ctx, setter = layout.context | 1, layout.setter | 1
    lines += [
        '1:  mov r4, r0',
        '    movs r2, #2',
        '    strd r2, r1, [sp]',
        f'    movw r3, #{ctx & 0xffff:#x}',
        f'    movt r3, #{ctx >> 16:#x}',
        '    blx r3',
        '    mov r1, r4',
        '    mov r2, sp',
        '    movs r3, #1',
        f'    movw r12, #{setter & 0xffff:#x}',
        f'    movt r12, #{setter >> 16:#x}',
        '    blx r12',
        '2:  add sp, #8',
        '    pop {r4, pc}',
        '.endm',
    ]
    return '\n'.join(lines) + '\n'


class Module:
    """An M4 module placed in the code cave: m['symbol'] is the symbol's address."""

    def __init__(self, va, symbols):
        self.va, self.symbols = va, symbols

    def __getitem__(self, sym):
        return self.va + self.symbols[sym]


def overlap(written, start, end):
    """The first (start, end, owner, what) of written that overlaps start..end, else None."""
    return next((w for w in written if start < w[1] and w[0] < end), None)


class Entry:
    """An entry other than 0 being patched, addressed by offset: writes checked for overlap as Patch.put; Entry 7 also takes records,
    Entry 8 items."""

    MAX = {7: pa.E7_MAX, 8: pa.E8_MAX}

    def __init__(self, p, n, data):
        self.p, self.n, self.stock, self.data = p, n, bytes(data), bytearray(data)
        self.written, self.items, self.records = [], [], []

    def read(self, off, n):
        if off < 0 or off + n > len(self.data):
            raise SystemExit(f'patch-menu: Entry {self.n} has no bytes {off:#x}..{off + n:#x} (it is {len(self.data):#x} long)')
        return bytes(self.data[off:off + n])

    def u32(self, off):
        return struct.unpack('<I', self.read(off, 4))[0]

    def expect(self, off, stock, what):
        if self.read(off, len(stock)) != stock:
            self._written_by_another(off, len(stock), what)
            raise SystemExit(f'patch-menu: {what} is not the stock one (Entry {self.n} at {off:#x})')

    def expect_md5(self, off, n, md5, what):
        if hashlib.md5(self.read(off, n)).hexdigest() != md5:
            self._written_by_another(off, n, what)
            raise SystemExit(f'patch-menu: {what} is not the stock one (Entry {self.n} at {off:#x}, {n} bytes)')

    def _written_by_another(self, off, n, what):
        clash = overlap([w for w in self.written if w[2] != self.p.owner], off, off + n)
        if clash:
            raise SystemExit(f'patch-menu: {self.p.owner} ({what}) and {clash[2]} ({clash[3] or "a write"}) both patch '
                             f'Entry {self.n} at {max(off, clash[0]):#x}')

    def put(self, off, data, what=''):
        """Writes data at off; the bytes must be ones no feature has written yet."""
        self.read(off, len(data))
        clash = overlap(self.written, off, off + len(data))
        if clash:
            raise SystemExit(f'patch-menu: {self.p.owner} ({what or "a write"}) and {clash[2]} ({clash[3] or "a write"}) both patch '
                             f'Entry {self.n} at {max(off, clash[0]):#x}')
        self.written.append((off, off + len(data), self.p.owner, what))
        self.data[off:off + len(data)] = data

    def add_item(self, data):
        """Entry 8: data as a new item after the entry's end; returns its index (an Entry 7 record or glyph refers to it by that)."""
        if self.n != 8:
            raise SystemExit(f'patch-menu: only Entry 8 (the image store) takes items, not Entry {self.n}')
        if not self.items:
            self.put(8, self.read(8, 8), "Entry 8's item count and table offset, which add_item rewrites")
            self.put(20, self.read(20, 4), "Entry 8's size, which add_item rewrites")
        self.items.append(bytes(data))
        return struct.unpack_from('<I', self.data, 8)[0] + len(self.items) - 1

    def add_record(self, data):
        """Entry 7: data (48 bytes) as a new record after a copy of the stock ones; returns its index, the one an image widget takes."""
        if self.n != 7 or len(data) != image_store.RECORD:
            raise SystemExit(f'patch-menu: only Entry 7 (the image index) takes records, of {image_store.RECORD} bytes')
        if not self.records:
            self.put(8, self.read(8, 4), "Entry 7's size, which add_record rewrites")
            self.put(0x14, self.read(0x14, 8), "Entry 7's record offset and count, which add_record rewrites")
        self.records.append(bytes(data))
        return struct.unpack_from('<I', self.data, 0x18)[0] + len(self.records) - 1

    def bytes(self):
        out = bytes(self.data)
        if self.items:
            out = image_store.append_items(out, self.items)
        if self.records:
            out = image_store.append_records(out, self.records)
        if len(out) > self.MAX.get(self.n, len(out)):
            raise SystemExit(f'patch-menu: Entry {self.n} would be {len(out):#x} bytes; its partition holds {self.MAX[self.n]:#x}')
        return out


class Hook:
    """A function start one feature owns: to(handler) jumps from there to the handler, stock is the stock function."""

    def __init__(self, p, fn, prologue, owner, what):
        self.p, self.fn, self.prologue, self.owner, self.what = p, fn, prologue, owner, what
        self.handler = self._stock = None
        if unmovable(prologue) is None:       # takes the cave's next bytes: code laid out at p.next() before own_entry would move
            self._stock = p.add(prologue + thumb_bw(p.next() + len(prologue), fn + len(prologue)))

    @property
    def stock(self):
        """The stock function for a b.w (or a blx with bit 0 set): its prologue in the code cave, then a b.w past it in fn."""
        if self._stock is None:
            at, why = unmovable(self.prologue)
            raise SystemExit(f'patch-menu: {self.owner} ({self.what}): the instruction at {self.fn + at:#x} {why}, so the '
                             f'prologue cannot run elsewhere; redo it in the handler and branch to {self.fn + len(self.prologue):#x}')
        return self._stock

    def to(self, handler):
        """A b.w from fn to handler, so the handler starts with the caller's lr, sp and stack arguments."""
        if self.handler is not None:
            raise SystemExit(f'patch-menu: {self.owner} ({self.what}) set the handler of {self.fn:#x} twice')
        self.handler = handler
        o = self.p.off(self.fn, len(self.prologue))
        self.p.e0[o:o + len(self.prologue)] = thumb_bw(self.fn, handler) + b'\x00\xbf' * ((len(self.prologue) - 4) // 2)
        return self


class Call:
    """A call site one feature owns (Patch.own_call)."""

    def __init__(self, owner, what, handler):
        self.owner, self.what, self.handler = owner, what, handler


class Patch:
    """Entry 0 being patched: writes checked for overlap, the code cave, the features' setting IDs, their inputs, the shared and
    owned hooks, and the other entries (p.entry(n))."""

    load, values = None, {}         # load(n): an entry's stock (swapped) bytes; values: feature -> {var: value}, never mutated

    def __init__(self, e0, mods, ids, load=None, values=None, layout=None):
        self.e0, self.mods, self.ids = bytearray(e0), mods, ids
        self.load, self.values = load, values or {}
        self.segs = pa._parse_e0_segments(self.e0)
        self.layout = layout or STOMP_MENU
        if self.segs[6][3] != self.layout.base:
            named = {STOMP_MENU.base: ' (the HX Stomp\'s: layout=STOMP_MENU)', XL_MENU.base: ' (the HX Stomp XL\'s: layout=XL_MENU)'}
            raise SystemExit(f'patch-menu: Entry 0 code is at {self.segs[6][3]:#x}{named.get(self.segs[6][3], "")}; the selected '
                             f'device layout expects {self.layout.base:#x}')
        _, _, slen, dst, _ = self.segs[6]
        self.cave = Cave(dst + slen)
        self.owner = 'HXtra'
        self.written = []           # (start, end, owner, what)
        self.chains = {}            # site: [kind, original, before, after, owners]

    @property
    def entries(self):              # created on first use, so a Patch built without __init__ (as tests do) has them too
        return self.__dict__.setdefault('_entries', {})

    @property
    def owned(self):
        return self.__dict__.setdefault('_owned', {})

    @property
    def modules(self):              # path: Module, so a feature can read the symbols of one built before it (ORDER)
        return self.__dict__.setdefault('_modules', {})

    @property
    def preset_keys(self):          # key: (owner, writer, finder), in the order the features registered them
        return self.__dict__.setdefault('_preset_keys', {})

    @property
    def preset_callbacks(self):      # zero-argument callbacks around the stock serializer, by before/after phase
        return self.__dict__.setdefault('_preset_callbacks', {'before': [], 'after': []})

    def preset_key(self, key, writer, finder, before=None, after=None):
        """Data of this feature's in the preset file, after the stock map under key (13..0x7f): writer(stream) writes it with the
        stream's write and returns how many keys it wrote, finder(key, data, length) gets each key read back, and START (-1) first
        (src/m4/preset_keys.s). Optional zero-argument before/after callbacks bracket the stock serializer, before its keys are
        written; use these only for state that the stock serializer itself consumes."""
        if not NAMES_KEY < key < 0x80:
            raise SystemExit(f'patch-menu: {self.owner}: preset key {key:#x} is not a free positive fixint ({NAMES_KEY + 1}..0x7f)')
        if key in self.preset_keys:
            raise SystemExit(f'patch-menu: {self.owner} and {self.preset_keys[key][0]} both take preset key {key:#x}')
        self.preset_keys[key] = (self.owner, writer, finder)
        if before:
            self.preset_callbacks['before'].append((self.owner, before))
        if after:
            self.preset_callbacks['after'].append((self.owner, after))

    def off(self, va, n):
        return pa._e0_vaddr_to_foff(self.segs, va, n)

    def read(self, va, n):
        o = self.off(va, n)
        return bytes(self.e0[o:o + n])

    def u32(self, va):
        return struct.unpack('<I', self.read(va, 4))[0]

    def u16(self, va):
        return struct.unpack('<H', self.read(va, 2))[0]

    def expect(self, va, stock, what):
        if self.read(va, len(stock)) != stock:
            clash = overlap([w for w in self.written if w[2] != self.owner], va, va + len(stock))
            if clash:
                raise SystemExit(f'patch-menu: {self.owner} ({what}) and {clash[2]} ({clash[3] or "a write"}) both patch '
                                 f'{max(va, clash[0]):#x}: share it with chain_ptr, chain_bl or chain_entry, or drop one')
            raise SystemExit(f'patch-menu: {what} is not at its stock address')

    def put(self, va, data, what=''):
        """Writes data at va; the bytes must be ones no feature has written yet."""
        clash = overlap(self.written, va, va + len(data))
        if clash:
            start, _, owner, other = clash
            raise SystemExit(f'patch-menu: {self.owner} ({what or "a write"}) and {owner} ({other or "a write"}) both patch '
                             f'{max(va, start):#x}: share it with chain_ptr, chain_bl or chain_entry, or drop one')
        self.written.append((va, va + len(data), self.owner, what))
        o = self.off(va, len(data))
        self.e0[o:o + len(data)] = data

    def next(self, align=4):
        return self.cave.next(align)

    def add(self, data, align=4):
        return self.cave.add(data, align)

    def entry(self, n):
        """Entry n (not 0, which is this Patch's own put/read) to read and write by offset."""
        if n == 0:
            raise SystemExit('patch-menu: Entry 0 is the Patch itself: p.put(), p.read() by address')
        if n not in self.entries:
            self.entries[n] = Entry(self, n, self.load(n))
        return self.entries[n]

    def add_glyph(self, font, slot, width, pixels, what=''):
        """A glyph in an empty slot of an Entry 7 font: its pixels (RGB565, column by column from the bottom, the font's cell
        height; 0 is transparent, so opaque black is 1) as a new Entry 8 item. Two features that take one slot fail."""
        e7, e8 = self.entry(7), self.entry(8)
        image_store.check(e7.data, e8.data)
        count, table = image_store.font(e7.data, font)
        h = image_store.cell_height(e7.data, font)
        if not 0 <= slot < count or image_store.glyph(e7.data, table, slot)[2] != image_store.EMPTY_GLYPH:
            raise SystemExit(f'patch-menu: {self.owner}: slot {slot:#x} of {font.decode()} is not an empty slot')
        if len(pixels) != 2 * width * h:
            raise SystemExit(f'patch-menu: {self.owner}: a {width} wide glyph of {font.decode()} is {2 * width * h} bytes, '
                             f'not {len(pixels)}')
        e7.put(table + 12 * slot, struct.pack('<3I', h, width, e8.add_item(pixels)),
               what or f'the glyph {slot:#x} of {font.decode()}')

    def add_image(self, like, width, height, pixels):
        """A new image (pixels in RGB565, column by column from the bottom, as the stock ones) with a copy of the record of image like
        but its own size and pixels; returns its index, the one an image widget takes."""
        e7, e8 = self.entry(7), self.entry(8)
        if len(pixels) != 2 * width * height:
            raise SystemExit(f'patch-menu: {self.owner}: a {width}x{height} image is {2 * width * height} bytes, not {len(pixels)}')
        image_store.image_at(e7.data, e8.data, like)
        rec = bytearray(e7.read(image_store.record_at(e7.data, like), image_store.RECORD))
        item = e8.add_item(pixels)
        for word, value in ((2, item), (3, item), (5, height), (6, width), (9, item)):     # the stock records repeat the item
            struct.pack_into('<I', rec, 4 * word, value)
        return e7.add_record(rec)

    def input(self, var):
        """The value of one of this feature's inputs (FLAG or INPUTS), as tools/features checked it."""
        mine = self.values.get(self.owner, {})
        if var not in mine:
            raise SystemExit(f'patch-menu: {self.owner} reads {var}, which is not its FLAG or in its INPUTS')
        return mine[var]

    def id(self, name):
        if name not in self.ids:
            raise SystemExit(f'patch-menu: {name} has no ID in tools/setting_ids.py')
        return self.ids[name]

    def module(self, path, inc=None):
        """Assembles an M4 .s (relative to the repository) with hxtra.inc, and the files of inc ({name: text}), on its include
        path, into the code cave."""
        import m4asm
        src = os.path.join(ROOT, path)
        with tempfile.TemporaryDirectory() as d:
            for name, text in {'hxtra.inc': hxtra_inc(self.mods, self.ids, getattr(self, 'virt_set', None),
                                                     getattr(self, 'layout', STOMP_MENU)), **(inc or {})}.items():
                with open(os.path.join(d, name), 'w') as f:
                    f.write(text)
            code, symbols = m4asm.assemble_module(src, include=(d, os.path.dirname(src)))
        self.modules[path] = Module(self.add(code), symbols)
        return self.modules[path]

    def _not_owned(self, site):
        if site in self.owned:
            o = self.owned[site]
            raise SystemExit(f'patch-menu: {self.owner} chains {site:#x}, which {o.owner} owns ({o.what}): it cannot be shared')

    def _chain(self, site, kind, original, before, after):
        c = self.chains.setdefault(site, [kind, original, [], [], []])
        if c[:2] != [kind, original]:
            others = [o for o in dict.fromkeys(c[4]) if o != self.owner] or [self.owner]
            raise SystemExit(f'patch-menu: {self.owner} and {", ".join(others)} hook {site:#x} in different ways')
        c[2] += [before] if before is not None else []
        c[3] += [after] if after is not None else []
        c[4].append(self.owner)

    def chain_ptr(self, lit, stock, before=None, after=None):
        """Handlers around the function whose pointer (Thumb, with bit 0) is the literal at lit."""
        self._not_owned(lit)
        if self.u32(lit) != stock:
            raise SystemExit(f'patch-menu: the function pointer at {lit:#x} is not the stock one')
        self._chain(lit, 'ptr', stock, before, after)

    def chain_bl(self, site, stock, before=None, after=None):
        """Handlers around the call of the bl at site to stock."""
        self._not_owned(site)
        self.expect(site, bl(site, stock), f'the call at {site:#x}')
        self._chain(site, 'bl', stock, before, after)

    def chain_entry(self, fn, stock, before=None, after=None):
        """Handlers around every call of fn, whose first instructions (at least 4 bytes, whole, movable) are stock."""
        self._not_owned(fn)
        if len(stock) < 4:
            raise SystemExit(f'patch-menu: {self.owner}: give at least the 4 bytes a b.w takes of the start of {fn:#x}')
        self.expect(fn, stock, f'the start of the function at {fn:#x}')
        if unmovable(stock) is not None:
            at, why = unmovable(stock)
            raise SystemExit(f'patch-menu: {self.owner}: the instruction at {fn + at:#x} {why}, so it cannot run from the code cave')
        self._chain(fn, 'entry', stock, before, after)

    def own_entry(self, fn, stock, what, handler=None):
        """The start of fn (its first instructions, at least 4 bytes, are stock) for this feature alone, for a handler no chain
        can take: one with stack arguments, or one that rewrites them. Returns a Hook: hook.to(handler) (or handler=) puts a b.w
        to the handler at fn, hook.stock is the stock function to branch to; lay out code at p.next() only after this call,
        as hook.stock takes the cave's next bytes. Another feature that owns, chains or writes over it fails the build."""
        self._unshared(fn, what)
        if len(stock) < 4 or len(stock) % 2 or cut(stock) is not None:
            raise SystemExit(f'patch-menu: {self.owner} ({what}): give at least the 4 bytes a b.w takes, whole instructions')
        self.expect(fn, stock, f'the start of the function at {fn:#x}')
        self.put(fn, stock, what)       # reserves the bytes the b.w replaces
        hook = self.owned[fn] = Hook(self, fn, stock, self.owner, what)
        return hook.to(handler) if handler is not None else hook

    def own_call(self, site, stock, what, handler):
        """The bl or b.w at site to stock, sent to handler instead, for this feature alone: for a call no chain can take, such as
        a tail call (b.w), whose handler returns to the caller's caller. Another feature that owns, chains or writes over it fails."""
        self._unshared(site, what)
        branch = thumb_bw if self.read(site, 4) == thumb_bw(site, stock) else bl
        self.expect(site, branch(site, stock), f'the call at {site:#x}')
        self.put(site, branch(site, handler), what)
        self.owned[site] = Call(self.owner, what, handler)

    def _unshared(self, site, what):
        if site in self.owned:
            o = self.owned[site]
            raise SystemExit(f'patch-menu: {self.owner} ({what}) and {o.owner} ({o.what}) both own {site:#x}: only one feature '
                             'can take a hook that cannot be chained')
        if site in self.chains:
            others = ', '.join(dict.fromkeys(self.chains[site][4]))
            raise SystemExit(f'patch-menu: {self.owner} owns {site:#x} ({what}), which {others} chain: it cannot be shared')

    def finish_chains(self):
        for hook in self.owned.values():
            if hook.handler is None:
                raise SystemExit(f'patch-menu: {hook.owner} owns {hook.fn:#x} ({hook.what}) but gave no handler: hook.to(handler)')
        self.owner = 'HXtra'
        for site, (kind, original, before, after, owners) in sorted(self.chains.items()):
            what = 'the shared hook of ' + ', '.join(dict.fromkeys(owners))
            if kind == 'entry':
                tramp = self.add(original + thumb_bw(self.next() + len(original), site + len(original)))
                stub = self.add(chain_cave(self.next(), tramp, before, after))
                self.put(site, thumb_bw(site, stub), what)
            else:
                stub = self.add(chain_cave(self.next(), original & ~1, before, after))
                self.put(site, struct.pack('<I', stub | 1) if kind == 'ptr' else bl(site, stub), what)

    def entry0(self):
        hdr, poff, slen, dst, nxt = self.segs[6]
        out = bytearray(self.e0[:nxt]) + self.cave.buf
        out += b'\x00' * ((-len(out)) & 3)
        struct.pack_into('<3I', out, hdr, slen + len(self.cave.buf), dst, poff + slen + len(self.cave.buf))
        struct.pack_into('<I', out, 4, len(out))
        if len(out) > pa.E0_MAX:
            raise SystemExit(f'patch-menu: Entry 0 would be {len(out):#x} bytes; its partition holds {pa.E0_MAX:#x}')
        return bytes(l6ia.fix_internal_crcs(bytes(out)))

    def output(self):
        """{entry: bytes}: Entry 0, and every other entry the features changed."""
        out = {0: self.entry0()}
        for n, e in sorted(self.entries.items()):
            data = e.bytes()
            if data != e.stock:
                out[n] = data
        return out


def set_limits(p, pid, s):
    """The 0..1 enum's limits code, or for other limits a snippet in the tail of the ID's long label slot that sets them."""
    layout = getattr(p, 'layout', STOMP_MENU)
    tab, entry = limits_entry(pid, layout)
    if s.removed:
        raise SystemExit(f'patch-menu: setting ID {pid}: a removed choice needs a virtual ID, whose engine steps over it')
    if (s.default, s.max) == (0, 1):
        if tab + 2 * p.u16(entry) != layout.enum01:
            p.put(entry, struct.pack('<H', (layout.enum01 - tab) // 2), f'the limits entry of ID {pid}')
        return
    if s.max > 255:
        raise SystemExit(f'patch-menu: setting ID {pid}: at most 256 values')
    p.expect(layout.limits_tail, LIMITS_TAIL_STOCK, 'the limits code tail')
    at = layout.names_long + NAME_LEN * pid + len(s.label) + 1
    at += at & 1
    code = struct.pack('<4H', 0x2302, 0x2200 | s.default, 0x2100, 0x2400 | s.max) + thumb_bw(at + 8, layout.limits_tail)
    if at + len(code) > layout.names_long + NAME_LEN * (pid + 1):
        raise SystemExit(f'patch-menu: setting ID {pid}: the limits code does not fit after its label: shorten the label')
    p.put(at, code, f'the limits code of ID {pid}')
    p.put(entry, struct.pack('<H', (at - tab) // 2), f'the limits entry of ID {pid}')


def menu_entry0(e0, mods=None, env=os.environ, ids=None, others=None):
    """Entry 0 with HXtra and the enabled features; others(n) gives the stock of another entry they read (a category's strip icons
    are new images in Entries 7 and 8), and without it only features that need Entry 0 alone build."""
    def load(n):
        if not n:
            return e0
        if others is None:
            raise SystemExit(f'patch-menu: a feature needs Entry {n}: build with menu_entries(), which gives every entry')
        return others(n)

    out, on = menu_entries(load, mods, env, ids)
    return out[0], on


def menu_entries(load, mods=None, env=os.environ, ids=None, cwd=None, virtual=None, layout=None):
    """The entries HXtra and the enabled features change, {n: bytes} (load(n) gives an entry's stock, swapped), and the
    features: Entry 0 is edited in place plus code and data appended to its code segment. Paths in inputs are relative to cwd.
    virtual: virtual ID -> (container, first bit, bits), by default tools/setting_ids.py's."""
    mods = features.load() if mods is None else mods
    on = features.enabled(mods, env)
    if layout is not None and layout.base == XL_MENU.base:
        on = [m for m in on if not getattr(m, 'STOMP_ONLY', False)]      # left out on the XL, not refused
        on = sorted(on, key=lambda m: getattr(m, 'XL_ORDER', getattr(m, 'ORDER', 100)))
    if layout is not None and layout.base == XL_MENU.base and any(hasattr(m, 'apply') and not getattr(m, 'XL_PORTED', False) for m in on):
        raise SystemExit('patch-menu: HX Stomp XL features are not ported yet')
    values = {features.name(m): features.values(m, env, cwd) for m in on}
    p = Patch(load(0), mods, setting_ids.by_name() if ids is None else ids, load, values, layout)
    layout = p.layout
    packing = setting_ids.packing() if virtual is None else virtual
    sections, stored = [], []   # (title, icon, [(ID, setting)] in page order) of each feature's category; (ID, setting) of all
    extra = {}                  # stock category -> (ID, setting) on its pages after its own
    swaps = {}                  # stock category -> {stock ID: the ID that takes its slot}
    besides = {}                # stock category -> {stock ID: [the IDs in that setting's page's empty slots]}
    extras = {}                 # stock ID -> (the extra value, its text, its flag's (ID, setting))
    for m in on:
        mine = []
        for s in feature_settings(m, layout):
            check_setting(features.name(m), s)
            mine.append((p.id(f'{features.name(m)}.{s.key}'), s))
        stored += mine
        for x in feature_extras(m, layout):
            fid = p.id(f'{features.name(m)}.{x.key}')
            if fid != setting_ids.EXTRA_FLAG | x.stock or x.stock in extras or len(x.value) >= VALUE_LEN:
                raise SystemExit(f'patch-menu: {features.name(m)}.{x.key}: its flag is on {setting_ids.EXTRA_FLAG:#x} | {x.stock}, '
                                 f'one extra a stock setting, its text at most {VALUE_LEN - 1} bytes')
            extras[x.stock] = (x.after + 1, x.value, (fid, features.Setting(x.key, b'', (b'Off', b'On'))))
        menu = getattr(m, 'MENU', True)
        if isinstance(menu, str) and menu not in layout.categories:
            raise SystemExit(f'patch-menu: {features.name(m)}: MENU is True, False or one of {", ".join(STOCK_CATEGORIES)}')
        if isinstance(menu, str):
            extra.setdefault(layout.categories[menu][0], []).extend(mine)
            if getattr(m, 'REPLACES', None) is not None and mine:
                swaps.setdefault(layout.categories[menu][0], {})[m.REPLACES] = mine[0][0]
            if getattr(m, 'BESIDE', None) is not None and mine:
                besides.setdefault(layout.categories[menu][0], {}).setdefault(m.BESIDE, []).extend(pid for pid, _ in mine)
        elif getattr(m, 'REPLACES', None) is not None:
            raise SystemExit(f'patch-menu: {features.name(m)}: REPLACES needs MENU to name a stock category')
        elif getattr(m, 'BESIDE', None) is not None:
            raise SystemExit(f'patch-menu: {features.name(m)}: BESIDE needs MENU to name a stock category')
        elif menu and mine:
            sections.append((check_title(m), icon(m), mine + [(EMPTY_SLOT, None)] * (-len(mine) % 3)))

    for tab in (layout.names_long, layout.names_short):
        if p.read(tab + NAME_LEN * 22, 8) != b'Main LCD':
            raise SystemExit(f'patch-menu: label array at {tab:#x} is not the stock one')
        for pid, s in (x for _, _, mine in sections for x in mine):
            if s is None or pid in packing:
                continue
            if any(p.read(tab + NAME_LEN * pid, NAME_LEN)):
                raise SystemExit(f'patch-menu: the label of setting ID {pid} at {tab:#x} is not empty: a stock setting, or the patch '
                                 'is already applied')
            p.put(tab + NAME_LEN * pid, s.label, f'the label of ID {pid}')

    if layout.limits_low + 2 * p.u16(layout.limits_low + 2 * 17) != layout.enum01:     # ID 18's entry
        raise SystemExit('patch-menu: the limits table is not at its stock address')
    for pid, s in stored:
        if pid not in packing:
            set_limits(p, pid, s)
    flags = [flag for _, _, flag in extras.values()]
    virt = add_virtual(p, [(pid, s) for pid, s in stored + flags if pid in packing], packing,
                       [(pid, value) for pid, (value, _, _) in extras.items()])
    if sections or extra or extras:     # no feature with a page: stock categories as they are
        add_category(p, sections, virt, extra, swaps, besides, {pid: (value, text) for pid, (value, text, _) in extras.items()})

    for m in on:
        if hasattr(m, 'apply'):
            p.owner = features.name(m)
            m.apply(p)
    if layout.base == XL_MENU.base:
        p.owner = 'xl_page_mode'
        for address, stock in ((0x28d98ce4, '034b1b78181ab0fa'), (0x28d98cb4, '00487047908e1228'),
                       (0x28dd9300, '10b580f84d100446'), (0x28e0690c, '014b1868704700bf'),
                       (0x28e25d20, '2de9f043b1f5bf7f')):
            p.expect(address, bytes.fromhex(stock), 'an XL PAGE mode helper')
        page = p.module('src/m4/page_mode_xl.s')
        p.chain_entry(0x28dbb958, bytes.fromhex('f8b5 0446'), before=page['xl_page_event'])
    add_preset_keys(p)
    p.finish_chains()
    return p.output(), on


def virtual_inc(virt, packing, stocks, addresses=VIRTUAL_ADDRESSES, buffer_key=PRESET_BUFFER_KEY, extras=()):
    """The text of virtual.inc for src/m4/virtual_settings.s: the virtual settings' table and labels, the stock functions, and the
    extra values on stock settings' knobs ((stock ID, the extra value), each with its flag in virt on EXTRA_FLAG | the stock ID); a
    from_default setting's width byte carries FROM_DEFAULT, and VIRT_FROM_DEFAULT assembles the engine's code for it; VIRT_WIDE,
    for a setting with more than STEP_RANGE + 1 values, the turn's window; a setting with a removed choice gets REMOVED in its width
    byte and a VIRT_REMOVED_TABLE line, and VIRT_REMOVED assembles the engine's code for it. A build without any has the engine it
    had before."""
    lines = ['@ virtual.inc - generated by tools/patch_menu.py from tools/setting_ids.py VIRTUAL',
             f'.equ VIRT_FIRST, {setting_ids.VIRTUAL_IDS.start:#x}', f'.equ VIRT_LAST, {setting_ids.VIRTUAL_IDS.stop - 1:#x}',
             f'.equ VIRT_COUNT, {len(virt)}', f'.equ LABEL_LEN, {VIRTUAL_LABEL_LEN}',
             f'.equ EXTRA_COUNT, {len(extras)}', f'.equ EXTRA_FLAG, {setting_ids.EXTRA_FLAG:#x}',
             f'.equ CONTAINER_FIRST, {setting_ids.CONTAINERS.start}', f'.equ CONTAINER_COUNT, {len(setting_ids.CONTAINERS)}',
             f'.equ BUFFER_KEY_SKIP, {buffer_key[2] - buffer_key[0] - 4}']
    if any(s.from_default for _, s in virt):
        lines += ['.equ VIRT_FROM_DEFAULT, 1', f'.equ FROM_DEFAULT, {FROM_DEFAULT:#x}']
    if any(s.max > STEP_RANGE for _, s in virt):
        lines.append('.equ VIRT_WIDE, 1')
    if any(s.removed for _, s in virt):
        lines += ['.equ VIRT_REMOVED, 1', f'.equ REMOVED, {REMOVED:#x}']
    lines += [f'.equ {name}, {address:#x}' for name, address in addresses.items()]
    lines += [f'.equ {name.upper()}_STOCK, {va | 1:#x}' for name, va in stocks.items()]
    lines.append('.macro VIRT_TABLE')
    for i, (vid, s) in enumerate(virt):
        cid, bit, bits = packing[vid]
        width = bits | (FROM_DEFAULT if s.from_default else 0) | (REMOVED if s.removed else 0)
        lines += [f'    .hword {vid:#x}', f'    .byte {cid}, {bit}, {width}, {s.max}, {s.default}, {i}']
    lines += ['.endm', '.macro VIRT_LABELS']
    lines += ['    .byte ' + ', '.join(str(b) for b in s.label.ljust(VIRTUAL_LABEL_LEN, b'\0')) for _, s in virt]
    lines += ['.endm', '.macro VIRT_EXTRAS']
    lines += [f'    .hword {pid:#x}\n    .byte {value}, 0' for pid, value in extras]
    lines.append('.endm')
    if any(s.removed for _, s in virt):
        lines.append('.macro VIRT_REMOVED_TABLE')
        lines += [f'    .hword {vid:#x}, {sum(1 << n for n in s.removed):#x}' for vid, s in virt if s.removed]
        lines.append('.endm')
    return '\n'.join(lines) + '\n'


def add_virtual(p, virt, packing, extras=()):
    """The engine that serves the virtual settings ((ID, setting)), when there are any: the four settings functions the menu calls,
    owned by HXtra (an exclusive site no feature may chain or own), sent to src/m4/virtual_settings.s, and with extras ((stock ID,
    the extra value)), whose flags are among virt, the paint's reads of a slot's limits and value too. Returns the module."""
    if not virt:
        return None
    layout = getattr(p, 'layout', STOMP_MENU)
    flags = {vid for vid, _ in virt}
    for pid, _ in extras:
        if setting_ids.EXTRA_FLAG | pid not in flags:
            raise SystemExit(f'patch-menu: the extra value of setting ID {pid} has no flag on {setting_ids.EXTRA_FLAG | pid:#x}')
    if extras and not (layout.paint_calls and 'KNOB_SETTER' in layout.virtual_addresses):
        raise SystemExit('patch-menu: extra values on stock settings are for the HX Stomp only')
    for vid, s in virt:
        cid, bit, bits = packing[vid]
        if s.max >= 1 << bits:
            raise SystemExit(f'patch-menu: virtual setting {vid:#x}: {bits} bits cannot hold its {s.max + 1} values')
        if len(s.label) >= VIRTUAL_LABEL_LEN:
            raise SystemExit(f'patch-menu: virtual setting {vid:#x}: its label is longer than {VIRTUAL_LABEL_LEN - 1} bytes')
    problems = setting_ids.virtual_problems([(vid, *packing[vid], 'x', '') for vid, _ in virt])
    if problems:
        raise SystemExit('patch-menu: virtual settings: ' + '; '.join(problems))
    owner, p.owner = p.owner, 'HXtra'
    hooks = {name: p.own_entry(fn, stock, f'the virtual settings ({name})') for name, (fn, stock) in layout.virtual_hooks.items()}
    stocks = {name: hooks[name].stock for name in ('get', 'limits', 'label')} | {'globals': layout.globals_call[1]}
    m = p.module('src/m4/virtual_settings.s', inc={'virtual.inc': virtual_inc(virt, packing, stocks, layout.virtual_addresses,
                                                                               layout.preset_buffer_key, extras)})
    for name in layout.virtual_hooks:
        hooks[name].to(m[f'virt_{name}'])
    for site, stock, handler in layout.paint_calls if extras else ():
        p.own_call(site, stock, f'the virtual settings ({handler})', m[handler])
    for (site, stock, *_), handler, what in ((layout.preset_file_key, 'virt_file_key', 'the preset file\'s settings apply'),
                                             (layout.preset_buffer_key, 'virt_buffer_key', 'set edit buffer\'s settings loop')):
        p.expect(site, stock, what)
        p.put(site, bl(site, m[handler]), what + ' (virtual containers)')
    site, handler = layout.globals_call
    p.own_call(site, handler, 'the Global Settings received from the computer (virtual containers)', m['virt_globals'])
    p.virt_set = m['virt_set']
    p.owner = owner
    return m


def preset_keys_inc(keys, layout=STOMP_MENU, callbacks=None):
    """The text of preset_keys.inc for src/m4/preset_keys.s: each key's writer and finder, in the order they were registered."""
    words = lambda i: '\n'.join(f'    .word {h[i] | 1:#x}' for h in keys.values())
    functions = dict(zip(('SERIALIZE', 'TOC_WRITE', 'SECTION_READ'), (stock for _, stock, _ in layout.preset_calls)))
    functions.update(PRESET=layout.preset_get, PRESET_FLAG=layout.preset_flag,
                     BUFFER_PARSE=layout.preset_buffer[1] if layout.preset_buffer else 0)
    addresses = ''.join(f'.equ {name}, {address | 1:#x}\n' for name, address in functions.items())
    callbacks = callbacks or {'before': (), 'after': ()}

    def callback_macro(phase):
        lines = [f'.macro PK_{phase.upper()}']
        for _, fn in callbacks[phase]:
            lines += ['    push {r0-r3}', f'    ldr r3, ={fn | 1:#x}', '    blx r3', '    pop {r0-r3}']
        lines += ['.endm']
        return '\n'.join(lines) + '\n'

    return (f'@ preset_keys.inc - generated by tools/patch_menu.py\n{addresses}'
            f'.macro PK_WRITERS\n{words(1)}\n.endm\n.macro PK_FINDERS\n{words(2)}\n.endm\n'
            f'{callback_macro("before")}{callback_macro("after")}')


def add_preset_keys(p):
    """The engine for the features' keys in the preset file, when there are any: the three sites the file's write and read pass, and
    set edit buffer's call of the snapshot parser, owned by HXtra, sent to src/m4/preset_keys.s. Returns the module."""
    if not p.preset_keys:
        return None
    owner, p.owner = p.owner, 'HXtra'
    layout = getattr(p, 'layout', STOMP_MENU)
    m = p.module('src/m4/preset_keys.s', inc={'preset_keys.inc': preset_keys_inc(p.preset_keys, layout,
                                                                                 p.preset_callbacks)})
    for site, stock, handler in layout.preset_calls:
        p.own_call(site, stock, f'the preset file ({handler})', m[handler])
    if layout.preset_buffer:
        site, stock, handler = layout.preset_buffer
        p.own_call(site, stock, f'set edit buffer ({handler})', m[handler])
    p.owner = owner
    return m


def add_category(p, sections, virt=None, extra=None, swaps=None, besides=None, extras=None):
    """A Global Settings category from 6 on for each of sections ((title, icon image index, [(ID, setting)] in page order, three to a
    page)), the settings extra ({stock category: [(ID, setting)]}) adds to a stock category from its first trailing empty slot on,
    but for those swaps ({stock category: {stock ID: ID}}) puts in a stock setting's slot, which leaves the menu, the others then
    starting on the next page as they did beside it, and those besides ({stock category: {stock ID: [ID]}}) puts in the empty slots of
    that stock setting's page (or of the one in its slot); and their value text, and that of extras ({stock ID: (the extra value,
    its text)}), on stock settings of a category extra grows; virt, the virtual settings' module, takes the turn and the click first."""
    extra, swaps, besides, extras = extra or {}, swaps or {}, besides or {}, extras or {}
    layout = getattr(p, 'layout', STOMP_MENU)
    p.expect(layout.text_fn, TEXT_FN_STOCK, 'the value-text function')
    p.expect(layout.nav_cmp, NAV_CMP_STOCK, 'the category navigation')
    p.expect(layout.nav_wrap, NAV_WRAP_STOCK, 'the category navigation')
    for site in layout.sites.values():
        p.expect(site[0], bytes([5, 0x2b if site[1] == 3 else 0x2c]), 'a category dispatch')

    grown = {}                  # stock category -> its table's IDs with extra's settings
    for cat, mine in extra.items():
        table = next(t for c, t in layout.categories.values() if c == cat)
        n = 3 * p.u32(layout.arrays['pages'][0] + 4 * cat)
        ids = list(struct.unpack(f'<{n}H', p.read(table, 2 * n)))
        while ids and ids[-1] == EMPTY_SLOT:
            ids.pop()
        for stock, pid in swaps.get(cat, {}).items():
            if stock not in ids:
                raise SystemExit(f'patch-menu: setting ID {stock} is not in stock category {cat}, so nothing can take its slot')
            ids[ids.index(stock)] = pid
        placed = set(swaps.get(cat, {}).values())
        for stock, pids in besides.get(cat, {}).items():
            shown = swaps.get(cat, {}).get(stock, stock)
            if shown not in ids:
                raise SystemExit(f'patch-menu: setting ID {stock} is not in stock category {cat}, so nothing can go beside it')
            page = ids.index(shown) // 3 * 3
            ids += [EMPTY_SLOT] * max(0, page + 3 - len(ids))
            empty = [i for i in range(page, page + 3) if ids[i] == EMPTY_SLOT]
            if len(pids) > len(empty):
                raise SystemExit(f'patch-menu: the page of setting ID {stock} has room for {len(empty)} of its {len(pids)} settings')
            for i, pid in zip(empty, pids):
                ids[i] = pid
            placed.update(pids)
        while ids and ids[-1] == EMPTY_SLOT:
            ids.pop()
        if swaps.get(cat):          # the settings added after it keep the pages they had beside the stock setting
            ids += [EMPTY_SLOT] * (-len(ids) % 3)
        ids += [pid for pid, _ in mine if pid not in placed]
        grown[cat] = ids + [EMPTY_SLOT] * (-len(ids) % 3)

    # The per-category arrays with an entry for each section, and the page counts of the stock categories that grow
    added = {'names': [p.add(title + b'\0') for title, _, _ in sections], 'vals': [icon for _, icon, _ in sections],
             'pages': [len(mine) // 3 for _, _, mine in sections]}
    for key, (stock, lits) in layout.arrays.items():
        for lit in lits:
            if p.u32(lit) != stock:
                raise SystemExit(f'patch-menu: a category array pointer at {lit:#x} is not the stock one')
        entries = [p.u32(stock + 4 * i) for i in range(6)]
        if key == 'pages':
            entries = [len(grown[cat]) // 3 if cat in grown else n for cat, n in enumerate(entries)]
        array_va = p.add(b''.join(struct.pack('<I', x) for x in entries + added[key]))
        for lit in lits:
            p.put(lit, struct.pack('<I', array_va), f'the category array {key}')
    tables = {6 + i: p.add(b''.join(struct.pack('<H', pid) for pid, _ in mine)) for i, (_, _, mine) in enumerate(sections)}
    for cat, ids in grown.items():
        tables[cat] = p.add(b''.join(struct.pack('<H', pid) for pid in ids))
    every = [x for _, _, mine in sections for x in mine] + [x for mine in extra.values() for x in mine]
    values = {pid: (p.add(b''.join(padded(v or b'') for v in s.values)), s.max, s.default) for pid, s in every if s is not None}
    for pid in extras:
        if not (virt and any(pid in ids for ids in grown.values())):
            raise SystemExit(f'patch-menu: setting ID {pid} is in no stock category a feature adds settings to, so the virtual '
                             'settings engine never gets its knob: its extra value cannot be chosen')
    texts = {pid: (p.add(padded(text)), value) for pid, (value, text) in extras.items()}

    if sections:
        last = 5 + len(sections)
        p.put(layout.nav_cmp, bytes([last, 0x2b]), 'the category navigation')
        p.put(layout.nav_wrap, bytes([last, 0x21]), 'the category navigation')
        add_strip(p, [icon for _, icon, _ in sections])
    for name, site in layout.sites.items():
        stub = virt[f'virt_{name}'] if virt and name in ('turn', 'click') else None
        p.put(site[0], thumb_bw(site[0], p.add(dispatch_cave(p.next(), site, tables, stub))), f'the category dispatch {name}')
    p.put(layout.text_fn, thumb_bw(layout.text_fn, p.add(text_cave(p.next(), values, layout, texts))), 'the value-text function')


def patch_menu(l6ia_bytes, log=print, cwd=None, layout=STOMP_MENU):
    entries, on = menu_entries(lambda n: pa.get_entry_swapped(l6ia_bytes, n), cwd=cwd, layout=layout)
    new_l6ia, _, _ = l6ia.rebuild_archive(l6ia_bytes, entries)
    others = ''.join(f'; Entry {n}' for n in entries if n)
    log(f'[+] Entry 0: features {", ".join(features.name(m) for m in on) or "none"}{others}')
    return new_l6ia


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input', help='.hxf or L6IA')
    ap.add_argument('output')
    ap.add_argument('--donor', help='Stock .hxf of the unit, when input is a raw L6IA and output a .hxf')
    ap.add_argument('--cwd', help='The directory paths in feature inputs are relative to (default: this one)')
    ap.add_argument('--device', choices=('HX_Stomp', 'HX_Stomp_XL'), default='HX_Stomp',
                    help='The stock device layout (default: HX_Stomp)')
    a = ap.parse_args()
    data, is_hxf = pa.load_l6ia_from_any(a.input)
    layout = XL_MENU if a.device == 'HX_Stomp_XL' else STOMP_MENU
    pa.save_l6ia_to_any(patch_menu(data, cwd=a.cwd, layout=layout), a.output,
                        donor_hxf=a.input if is_hxf else a.donor)
    print(f'[+] Wrote {a.output}')


if __name__ == '__main__':
    main()

"""More blocks (tools/features/more_blocks.py, src/m4/more_blocks.s): the stock M4 code with the feature built in, run in unicorn on a fake
path struct. The allocator, eviction, resource count, DSP total, clear and init must treat an added object as they treat a stock one."""
import os
import struct

import pytest

unicorn = pytest.importorskip('unicorn', reason='no unicorn (pip install unicorn)')
from unicorn import arm_const as A  # noqa: E402

import firmware  # noqa: E402
import m4asm  # noqa: E402
import patch_amp as pa  # noqa: E402
import patch_menu as pm  # noqa: E402
from features import more_blocks  # noqa: E402

pytestmark = [pytest.mark.firmware,
              pytest.mark.skipif(not os.path.exists(m4asm.CLANG), reason='no clang')]

PATH, CTX, GRAPH = 0x28f00000, 0x28f10000, 0x28f11000
STACK = 0x28f80000
RETURN = 0x28ff0000
OBJ = 0x9f4
GEN, TYPED, LOOPER = 0xaf0, 0x3cb4, 0x5a90
ALLOC, RESOURCE_COUNT, RECOUNT, CLEAR = 0x28df4d24, 0x28df9b08, 0x28dfa978, 0x28df4a98
EXTRA = more_blocks.EXTRA


def build(e0):
    p = pm.Patch(e0, [more_blocks], {})
    p.owner = 'more_blocks'
    more_blocks.apply(p)
    p.finish_chains()
    return p.entry0(), p.modules[more_blocks.MODULE]


@pytest.fixture(scope='module')
def stock():
    return firmware.stock_e0()


@pytest.fixture(scope='module')
def patched(stock):
    return build(stock)


class Emu:
    def __init__(self, e0):
        self.uc = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_THUMB | unicorn.UC_MODE_MCLASS)
        self.uc.mem_map(0x28000000, 0x01000000)
        self.uc.mem_map(0x10000000, 0x00100000)
        self.uc.mem_map(0x20000000, 0x00010000)
        for _, poff, slen, dst, _ in pa._parse_e0_segments(bytearray(e0)):
            self.uc.mem_write(dst, bytes(e0[poff:poff + slen]))
        self.uc.mem_write(RETURN, b'\x70\x47')
        self.stopped = None

    def w32(self, a, v):
        self.uc.mem_write(a, struct.pack('<I', v & 0xffffffff))

    def r32(self, a):
        return struct.unpack('<I', self.uc.mem_read(a, 4))[0]

    def w8(self, a, v):
        self.uc.mem_write(a, bytes([v & 0xff]))

    def r8(self, a):
        return self.uc.mem_read(a, 1)[0]

    def reg(self, r):
        return self.uc.reg_read(getattr(A, 'UC_ARM_REG_' + r.upper()))

    def setreg(self, r, v):
        self.uc.reg_write(getattr(A, 'UC_ARM_REG_' + r.upper()), v & 0xffffffff)

    def stub(self, fn, handler):
        fn &= ~1
        self.uc.mem_write(fn, b'\x70\x47')
        self.uc.hook_add(unicorn.UC_HOOK_CODE, lambda uc, addr, size, data: handler(self), begin=fn, end=fn)

    def stop_at(self, *addrs):
        for a in addrs:
            def hit(uc, addr, size, data, a=a):
                self.stopped = a
                uc.emu_stop()
            self.uc.hook_add(unicorn.UC_HOOK_CODE, hit, begin=a, end=a)

    def call(self, fn, *args, sp=STACK, regs=None):
        for i, v in enumerate(args[:4]):
            self.setreg(f'r{i}', v)
        self.setreg('sp', sp)
        self.setreg('lr', RETURN | 1)
        for k, v in (regs or {}).items():
            self.setreg(k, v)
        self.stopped = None
        self.uc.emu_start(fn | 1, RETURN, count=2_000_000)
        return self.reg('r0')


def fresh(e0, m=None, e_live=EXTRA):
    emu = Emu(e0)
    emu.uc.mem_write(PATH, b'\0' * 0x6600)
    emu.uc.mem_write(CTX, b'\0' * 0x100)
    emu.w32(CTX, PATH)                  # ctx[0]: the path set, as 0x28dffeb8 reads it
    emu.w8(PATH + 0x64ac, 1)            # one path
    emu.w8(PATH + 0xac4, 5)
    emu.w32(CTX + 0xc, GRAPH)
    if m is not None:
        emu.w32(m['e_live'], e_live)
    return emu


def gobj(k):
    return PATH + GEN + OBJ * k if k < 5 else (PATH + TYPED + OBJ * (k - 5) if k < 8 else PATH + LOOPER)


def eobj(m, i):
    return m['e_objs'] + OBJ * i


def busy(emu, *objs, kind=None):
    for o in objs:
        emu.w32(o + 0x24, 1)
        if kind is not None:
            emu.w8(o + 0x28, kind)


def test_allocator_takes_added_objects_before_lending_typed_ones(patched):
    e0, m = patched
    emu = fresh(e0, m)
    busy(emu, *map(gobj, range(5)))
    assert emu.call(ALLOC, CTX, PATH, 1) == eobj(m, 0), 'after 0..4, an added object before typed object 5'
    assert emu.r32(eobj(m, 0) + 0x24) & 1 and emu.r8(eobj(m, 0) + 5) == 1 and emu.r8(eobj(m, 0) + 4) == 0
    assert emu.call(ALLOC, CTX, PATH, 8) == eobj(m, 1)
    emu = fresh(e0, m)
    busy(emu, *map(gobj, range(5)), *(eobj(m, i) for i in range(EXTRA)))
    assert emu.call(ALLOC, CTX, PATH, 1) == gobj(5), 'with every added object in use, stock lends typed object 5'


def test_allocator_keeps_the_stock_order_below(patched):
    e0, m = patched
    emu = fresh(e0, m)
    busy(emu, gobj(0))
    assert emu.call(ALLOC, CTX, PATH, 1) == gobj(1)
    emu = fresh(e0, m)
    busy(emu, *map(gobj, range(5)))
    assert emu.call(ALLOC, CTX, PATH, 0x11) == gobj(5), 'a typed kind takes object 5 as on stock'
    emu = fresh(e0, m)
    emu.w8(PATH + 0xac4, 0)
    assert emu.call(ALLOC, CTX, PATH, 1) == eobj(m, 0), 'no general pool: the added objects, then lending'


def test_allocator_full_and_unbound(patched):
    e0, m = patched
    emu = fresh(e0, m)
    busy(emu, *map(gobj, range(8)), *(eobj(m, i) for i in range(EXTRA)))
    assert emu.call(ALLOC, CTX, PATH, 1) == 0
    emu = fresh(e0, m, e_live=0)
    busy(emu, *map(gobj, range(5)))
    assert emu.call(ALLOC, CTX, PATH, 1) == gobj(5), 'no bound added object: stock behaviour'
    emu = fresh(e0, m, e_live=3)
    busy(emu, *map(gobj, range(5)), *(eobj(m, i) for i in range(3)))
    assert emu.call(ALLOC, CTX, PATH, 1) == gobj(5), 'an unbound added object is never handed out'


def test_an_amp_after_thirteen_effects_takes_a_typed_object_without_eviction(patched):
    """Thirteen effects (eight in row B, then five in row A), then the amp: typed object 5 is still free."""
    e0, m = patched
    emu = fresh(e0, m)
    got = [emu.call(ALLOC, CTX, PATH, 1) for _ in range(13)]
    assert got == [gobj(k) for k in range(5)] + [eobj(m, i) for i in range(EXTRA)]
    emu.stop_at(0x28df4e36)
    assert emu.call(ALLOC, CTX, PATH, 0x11) == gobj(5) and emu.stopped is None, 'object 5 is free: no eviction'


def test_eviction_never_moves_an_effect_into_an_added_object(patched):
    """Stock eviction looks in 0..4 only; with them busy the typed kind is refused, though an added object is free."""
    e0, m = patched
    emu = fresh(e0, m)
    busy(emu, *map(gobj, range(8)), kind=1)
    emu.stop_at(0x28df4e36, 0x28df505e)
    emu.call(ALLOC, CTX, PATH, 0x11)
    assert emu.stopped == 0x28df505e


FIELDS = (0xa90, 0xa94, 0xa98, 0xa9c, 0xaa0, 0xaa4, 0xaa8, 0xab4)


def resource_count(e0, m, place):
    emu = fresh(e0, m)
    for addr, kind, model in place:
        emu.w32(addr + 0x24, 1)
        emu.w8(addr + 0x28, kind)
        emu.w32(addr + 0x54, model)
    rc = emu.call(RESOURCE_COUNT, PATH)
    return rc, tuple(emu.r32(PATH + f) for f in FIELDS)


def test_resource_count_counts_added_objects_as_stock_ones(stock, patched):
    e0, m = patched
    blocks = [(1, 0x621), (8, 0x100), (0x20, 0x200), (0x18, 0x8a8), (0x13, 0x300), (0x17, 0x400)]
    ref = resource_count(stock, None, [(gobj(k), kind, model) for k, (kind, model) in enumerate(blocks)])
    got = resource_count(e0, m, [(eobj(m, k + 1), kind, model) for k, (kind, model) in enumerate(blocks)])
    assert ref == got and ref[1][4] == 2
    ref = resource_count(stock, None, [(gobj(0), 1, 0x60c), (gobj(6), 0x11, 0x500), (gobj(2), 1, 0x661), (gobj(3), 0x15, 0x100)])
    got = resource_count(e0, m, [(gobj(0), 1, 0x60c), (gobj(6), 0x11, 0x500), (eobj(m, 7), 1, 0x661), (eobj(m, 0), 0x15, 0x100)])
    assert ref == got


@pytest.mark.parametrize('kind', [1, 0x17, 0x18, 8])
def test_poly_pitch_count_matches_stock_for_every_model(stock, patched, kind):
    e0, m = patched
    for model in range(0x5f0, 0x910):
        ref = resource_count(stock, None, [(gobj(0), kind, model)])[1][4]
        got = resource_count(e0, m, [(eobj(m, 0), kind, model)])[1][4]
        assert ref == got, f'kind {kind:#x} model {model:#x}: stock counts {ref}, an added object {got}'


def test_resource_count_keeps_the_looper_guard(patched):
    e0, m = patched
    emu = fresh(e0, m)
    busy(emu, PATH + LOOPER, kind=0x11)
    assert emu.call(RESOURCE_COUNT, PATH) == 0xfffffffd


def test_dsp_total_includes_added_objects(patched):
    e0, m = patched
    emu = fresh(e0, m)
    busy(emu, gobj(0), kind=1)
    emu.w32(gobj(0) + 0x44, 100)
    busy(emu, eobj(m, 1), kind=8)
    emu.w32(eobj(m, 1) + 0x44, 250)
    emu.w32(eobj(m, 5) + 0x44, 1000)        # not in use: not counted
    assert emu.call(RECOUNT, PATH) == 0 and emu.r32(PATH + 0xa88) == 1500 + 100 + 250


def test_clear_frees_added_objects_first(patched):
    e0, m = patched
    emu = fresh(e0, m)
    for addr, handle in ((gobj(0), 3), (eobj(m, 0), 9), (eobj(m, 4), 12)):
        emu.w32(addr + 0x24, 1)
        emu.w32(addr, handle)
    freed = []

    def free(e):
        sp = e.reg('sp')
        freed.append((e.reg('r1'), e.reg('r2'), e.r32(sp) - sp, e.reg('r3') - sp, e.reg('r0')))
        e.setreg('r0', 0)
    emu.stub(0x28dfcee4, free)
    emu.stub(0x28df48ac, lambda e: e.setreg('r0', 0))
    assert emu.call(CLEAR, CTX, PATH, 1) == 0
    assert [f[0] for f in freed] == [9, 12, 3]
    assert all(f[1] == 1 and f[2] == 0xf and f[3] == 0x10 and f[4] == CTX for f in freed[:2]), 'the stock free and its frame'
    assert emu.r32(PATH + 0xac0) == 8


@pytest.mark.parametrize('fail_id, live', [(None, EXTRA), (0xff2, 3)])
def test_init_binds_added_objects_to_fx5_on(patched, fail_id, live):
    e0, m = patched
    emu = fresh(e0, m, e_live=0x55)
    for i in range(EXTRA):
        emu.uc.mem_write(eobj(m, i), b'\xaa' * OBJ)     # stale bytes: init zeroes them
    emu.w32(PATH + 0xac8, 0x777)
    calls = []

    def find(e):
        calls.append(('find', e.reg('r1'), e.reg('r2')))
        if e.reg('r2') == fail_id:
            e.setreg('r0', 0xffffffeb)
            return
        e.w32(e.reg('r3'), 0x1000 + e.reg('r2'))
        e.setreg('r0', 0)

    def select(e):
        calls.append(('select', e.reg('r1'), e.reg('r2'), e.r32(e.reg('sp'))))
        e.w32(e.reg('r3'), 0xa17)
        e.setreg('r0', 0)

    def param(e):
        e.w32(e.reg('r3'), 0xbeef)
        e.setreg('r0', 0)
    emu.stub(0x28df3558, find)
    emu.stub(0x28df3594, select)
    emu.stub(0x28df35d8, lambda e: e.setreg('r0', 0))
    emu.stub(0x28df35a0, param)
    sp0 = STACK - 0x50
    emu.uc.mem_write(sp0, b'\0' * 0x50)
    emu.stop_at(0x28df66fa)
    emu.call(more_blocks.INIT_SITE, sp=sp0, regs={'r4': PATH, 'r5': CTX, 'r6': PATH, 'r7': 0, 'r8': PATH + 0x5000})
    assert emu.stopped == 0x28df66fa and emu.reg('sp') == sp0
    assert emu.r32(sp0 + 0xc) == 0x28e3db50 and emu.reg('r3') == 0x28e3db50, 'the two instructions the b.w took'
    assert (emu.reg('r4'), emu.reg('r5'), emu.reg('r6')) == (PATH, CTX, PATH)
    assert emu.r32(m['e_live']) == live
    finds = [c[2] for c in calls if c[0] == 'find' and c[1] == 0x777]
    assert finds == list(range(0xfef, 0xfef + (EXTRA if fail_id is None else 4)))
    for i in range(live):
        o = eobj(m, i)
        assert (emu.r32(o + 0x30), emu.r32(o + 0x2c), emu.r32(o + 0x4c), emu.r32(o + 0x34)) == (0x1000 + 0xfef + i, 0x915, 0xbeef,
                                                                                               0x1000 + 0x916)
        assert emu.r32(o + 0x24) == 0 and emu.r32(o + 0x9f0) == 0
    assert all(c[2] == 0x915 and c[3] == 0 for c in calls if c[0] == 'select')
    for i in range(live, EXTRA):
        assert bytes(emu.uc.mem_read(eobj(m, i), OBJ)) == b'\0' * OBJ, 'an unbound object is left zeroed'


def test_writes_stay_inside_the_hooked_sites(stock, patched):
    """Outside the hooked sites the stock code is unchanged."""
    e0, _ = patched
    sites = [(more_blocks.INIT_SITE, 4), (more_blocks.ALLOC_SITE, 4), (more_blocks.CLEAR_FN, 4),
             (more_blocks.RC_BOUND, 4), (more_blocks.RC_MAP, 10), (more_blocks.RC_TAIL, 4), (more_blocks.TOTAL_CALL, 4),
             (more_blocks.LOAD_CALL, 4), (more_blocks.PARAM_SITE, 4), (more_blocks.SAVE_SITE, 4), (more_blocks.OUTPUT_FN, 4),
             (more_blocks.MERGE_FN, 4), (more_blocks.KNOB_SITE, 8), (more_blocks.TITLE_CALL, 4), (more_blocks.STEP_FN, 4)]
    segs_s, segs_p = pa._parse_e0_segments(bytearray(stock)), pa._parse_e0_segments(bytearray(e0))
    _, ps, ls, dst, _ = segs_s[6]
    _, pp, _, _, _ = segs_p[6]
    a, b = stock[ps:ps + ls], e0[pp:pp + ls]
    diff = [dst + i for i in range(ls) if a[i] != b[i]]
    assert diff and all(any(s <= x < s + n for s, n in sites) for x in diff), [hex(x) for x in diff[:8]]


SERIAL_PATH = 0x2843ef18            # the module reads the stock path struct's handles there


@pytest.mark.parametrize('routing, want', [(0x00, 0), (0x01, 0), (0x04, 0), (0x10, 1), (0x11, 1), (0x14, 1), (0x21, 0)])
def test_load_reads_the_serial_flag_from_the_routing_byte(patched, routing, want):
    e0, m = patched
    emu = fresh(e0, m)
    image = 0x28f20000
    emu.w8(image, routing)
    emu.w8(m['serial'], 1 - want)
    emu.call(m['mb_load'], 0, 0, image)
    assert emu.r8(m['serial']) == want


def tables(emu):
    return [(emu.r32(PATH + 0x9e8 + 0x14 * k), emu.r32(PATH + 0x9f4 + 0x14 * k)) for k in range(8)]


@pytest.mark.parametrize('serial', [0, 1])
def test_clear_binds_row_b_for_the_preset(patched, serial):
    e0, m = patched
    emu = fresh(e0, m)
    lower = [(0x100 + k, 0x200 + k) for k in range(8)]
    post = [(0x300 + k, 0x400 + k) for k in range(8)]
    for k in range(8):
        emu.w32(m['lower_set'] + 8 * k, lower[k][0])
        emu.w32(m['lower_set'] + 8 * k + 4, lower[k][1])
        emu.w32(PATH + 0x944 + 0x14 * k, post[k][0])
        emu.w32(PATH + 0x950 + 0x14 * k, post[k][1])
        emu.w32(PATH + 0x9e8 + 0x14 * k, 0xdead)
    emu.w8(m['serial'], serial)
    emu.w8(PATH + 0x69c, 1)
    emu.w8(PATH + 0x7f4, 0)
    emu.stub(0x28dfcee4, lambda e: e.setreg('r0', 0))
    emu.stub(0x28df48ac, lambda e: e.setreg('r0', 0))
    assert emu.call(CLEAR, CTX, PATH, 1) == 0
    assert tables(emu) == (post if serial else lower)
    assert emu.r8(m['bound']) == serial
    assert emu.r8(PATH + 0x69c) == 2 and emu.r8(PATH + 0x7f4) == 2, 'the next split and join values go out'


@pytest.mark.parametrize('bound, which, forced', [(1, 0xae8, True), (1, 0xaec, True), (1, 0xadc, False), (0, 0xae8, False)])
def test_app_parameters_split_and_join_are_zero_in_a_serial_preset(patched, bound, which, forced):
    e0, m = patched
    emu = fresh(e0, m)
    for off, h in ((0xae8, 0x51), (0xaec, 0x52), (0xadc, 0x53)):
        emu.w32(SERIAL_PATH + off, h)
    emu.w8(m['bound'], bound)
    value = 0x28f20000
    emu.w8(value, 1)
    emu.w32(value + 4, 1)
    sent = []
    emu.stub(0x28da82c0, lambda e: sent.append((e.reg('r0'), e.reg('r1'), e.r8(e.reg('r2')), e.r32(e.reg('r2') + 4),
                                               e.reg('r3') == e.reg('r2'))))
    handle = {0xae8: 0x51, 0xaec: 0x52, 0xadc: 0x53}[which]
    emu.call(0x28df35e8, CTX, 0x777, handle, value)
    assert sent == [(0x777, handle, 1, 0 if forced else 1, True)]


@pytest.mark.parametrize('serial, engine, want', [(0, 1, 1), (1, 1, 0x11), (1, 0, 0x10), (0, 4, 4)])
def test_export_writes_the_serial_flag(patched, serial, engine, want):
    e0, m = patched
    emu = fresh(e0, m)
    image = 0x28f20000
    emu.w8(PATH + 1, engine)
    emu.w8(m['serial'], serial)
    emu.stop_at(0x28e09040)
    emu.call(more_blocks.SAVE_SITE, regs={'r3': PATH, 'r4': image})
    assert emu.stopped == 0x28e09040 and emu.r8(image) == want


@pytest.mark.parametrize('bound, idx, value, refused', [(1, 1, 6, True), (1, 0, 6, False), (1, 1, 0, False), (0, 1, 6, False)])
def test_output_setter_refuses_the_merge_down_in_a_serial_preset(patched, bound, idx, value, refused):
    e0, m = patched
    emu = fresh(e0, m)
    emu.w8(m['bound'], bound)
    loc = 0x28f20000
    emu.w8(loc, 3)
    emu.w32(loc + 4, idx)
    emu.stop_at(more_blocks.OUTPUT_FN + 4)          # the stock body, past the moved prologue
    r = emu.call(more_blocks.OUTPUT_FN, 0x28f30000, loc, value)
    if refused:
        assert emu.stopped is None and r == 0
    else:
        assert emu.stopped == more_blocks.OUTPUT_FN + 4


KNOB_RETURN, KNOB_NEXT = 0x28dbff28, 0x28dbff80
LOCK, UNLOCK, PAGE_DRAW, VIEW = 0x28e07844, 0x28e0785c, 0x28dbfac4, 0x28128270
LOWER = [(0x100 + k, 0x200 + k) for k in range(8)]
POST = [(0x300 + k, 0x400 + k) for k in range(8)]


def knob(patched, ident, steps, serial=0, row_b=(), split=0):
    e0, m = patched
    emu = fresh(e0, m)
    emu.uc.mem_write(SERIAL_PATH, b'\0' * 0x6484)
    for k in range(8):
        emu.w32(m['lower_set'] + 8 * k, LOWER[k][0])
        emu.w32(m['lower_set'] + 8 * k + 4, LOWER[k][1])
        emu.w32(SERIAL_PATH + 0x944 + 0x14 * k, POST[k][0])
        emu.w32(SERIAL_PATH + 0x950 + 0x14 * k, POST[k][1])
        bound = POST[k] if serial else LOWER[k]
        emu.w32(SERIAL_PATH + 0x9e8 + 0x14 * k, bound[0])
        emu.w32(SERIAL_PATH + 0x9f4 + 0x14 * k, bound[1])
    for k in row_b:
        emu.w32(SERIAL_PATH + 0x9ec + 0x14 * k, 0x28f40000 + k)
    emu.w8(SERIAL_PATH + 1, split)
    emu.w8(m['serial'], serial)
    emu.w8(m['bound'], serial)
    calls = []
    emu.stub(LOCK, lambda e: calls.append(('lock', e.reg('r0'))))
    emu.stub(UNLOCK, lambda e: calls.append(('unlock', e.reg('r0'))))
    emu.stub(PAGE_DRAW, lambda e: calls.append(('draw', e.reg('r0'), e.reg('r1'))))
    emu.stop_at(KNOB_RETURN, KNOB_NEXT)
    emu.call(more_blocks.KNOB_SITE, regs={'r4': ident, 'r5': VIEW, 'r7': steps})
    rows = [(emu.r32(SERIAL_PATH + 0x9e8 + 0x14 * k), emu.r32(SERIAL_PATH + 0x9f4 + 0x14 * k)) for k in range(8)]
    return emu, m, calls, rows


@pytest.mark.parametrize('ident, stop', [(0x13, KNOB_RETURN), (0, KNOB_NEXT), (5, KNOB_NEXT), (0xa, KNOB_NEXT)])
def test_lower_knob_leaves_other_blocks_to_stock(patched, ident, stop):
    emu, m, calls, _ = knob(patched, ident, 1)
    assert emu.stopped == stop and calls == [] and emu.r8(m['serial']) == 0


@pytest.mark.parametrize('serial, steps, want', [(0, 1, 1), (0, 3, 1), (1, -1, 0), (1, -2, 0)])
def test_lower_knob_on_the_output_turns_serial_and_parallel(patched, serial, steps, want):
    emu, m, calls, rows = knob(patched, 9, steps, serial)
    assert emu.stopped == KNOB_RETURN
    assert (emu.r8(m['serial']), emu.r8(m['bound'])) == (want, want)
    assert rows == (POST if want else LOWER)
    assert emu.r8(SERIAL_PATH + 0x69c) == 2 and emu.r8(SERIAL_PATH + 0x7f4) == 2, 'the next split and join values go out'
    assert calls == [('lock', 0), ('unlock', 0), ('draw', VIEW, 0)], 'under the model lock, then the page drawn again'


@pytest.mark.parametrize('serial, steps', [(0, 0), (0, -1), (1, 1), (1, 0)])
def test_lower_knob_already_there_does_nothing(patched, serial, steps):
    emu, m, calls, rows = knob(patched, 9, steps, serial)
    assert emu.stopped == KNOB_RETURN and calls == []
    assert emu.r8(m['serial']) == serial and rows == (POST if serial else LOWER)


@pytest.mark.parametrize('serial, row_b, split', [(0, (0,), 0), (0, (7,), 0), (1, (3,), 0), (0, (), 2), (1, (), 1)])
def test_lower_knob_refuses_while_row_b_holds_blocks(patched, serial, row_b, split):
    emu, m, calls, rows = knob(patched, 9, -1 if serial else 1, serial, row_b, split)
    assert emu.stopped == KNOB_RETURN
    assert (emu.r8(m['serial']), emu.r8(m['bound'])) == (serial, serial) and rows == (POST if serial else LOWER)
    assert calls == [('lock', 0), ('unlock', 0)], 'refused: nothing drawn'


@pytest.mark.parametrize('bound, title', [(0, b'Output Main L/R'), (1, b'Serial Main L/R')])
def test_output_title_in_a_serial_preset(patched, bound, title):
    e0, m = patched
    emu = fresh(e0, m)
    emu.w8(m['bound'], bound)
    copied = []

    def copy(e):
        src = bytes(e.uc.mem_read(e.reg('r1'), 0x11))
        copied.append((src[:src.index(0)], e.reg('r0'), e.reg('r2')))
    emu.stub(more_blocks.COPY_FN, copy)
    emu.stop_at(0x28dbee38)
    emu.call(0x28dbee2a)
    assert emu.stopped == 0x28dbee38 and copied == [(title, STACK + 0x24, 0x11)]
    assert len(title) < 0x11


@pytest.mark.parametrize('bound, idx, kind, position, ended', [
    (1, 0, 6, 3, True), (1, 0, 6, 0, True), (1, 0, 6, 9, True), (1, 0, 6, 0x19, True), (1, 0, 6, 0x18, True),
    (1, 0, 6, 0xffffffff, True), (1, 0, 1, 0, True), (1, 0, 1, 7, True), (1, 0, 8, 0xffffffff, True), (1, 0, 0, 5, True),
    (1, 0, 6, 8, False), (1, 1, 6, 3, False), (0, 0, 6, 3, False), (0, 0, 6, 9, False), (0, 0, 1, 0, False)])
def test_merge_insert_goes_to_the_end_in_a_serial_preset(patched, bound, idx, kind, position, ended):
    e0, m = patched
    emu = fresh(e0, m)
    emu.w8(m['bound'], bound)
    desc = 0x28f20000
    emu.w32(desc, kind)
    emu.w32(desc + 4, position)
    emu.stop_at(more_blocks.MERGE_FN + 4)           # the stock body, past the moved prologue
    emu.call(more_blocks.MERGE_FN, 0x28f30000, idx, desc, 0x28f31000)
    assert emu.stopped == more_blocks.MERGE_FN + 4
    assert (emu.reg('r0'), emu.reg('r1'), emu.reg('r3')) == (0x28f30000, idx, 0x28f31000)
    got = emu.reg('r2')
    if ended:
        assert got != desc and (emu.r8(got), emu.r32(got + 4)) == (6, 8)
    else:
        assert got == desc and (emu.r32(desc), emu.r32(desc + 4)) == (kind, position)


SNAKE = [0, 1, 2, 3, 4, 5, 6, 7, 8, 11, 12, 13, 14, 15, 16, 17, 18, 9]
ROWS = [0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 9]
SLOTS = 0x2812c590


def step(patched, bound, selected, steps, path=0, split=0):
    e0, m = patched
    emu = fresh(e0, m)
    emu.w8(m['bound'], bound)
    emu.w8(SERIAL_PATH + 1, split)
    emu.w8(SLOTS + 0x20, 0)
    picked = []
    emu.stub(0x28df0280, lambda e: e.setreg('r0', selected))
    emu.stub(0x28df0284, lambda e: (picked.append((e.reg('r0'), e.reg('r1'))), e.setreg('r0', 0)))
    emu.stop_at(more_blocks.STEP_FN + 4)            # the stock body, past the moved prologue
    r = emu.call(more_blocks.STEP_FN, SLOTS, path, steps, 1)
    return emu, r, picked


@pytest.mark.parametrize('order, bound, split', [(SNAKE, 1, 0), (SNAKE, 1, 2), (ROWS, 0, 1), (ROWS, 0, 2)])
@pytest.mark.parametrize('steps', [1, 4, -1, -4])
def test_step_goes_row_by_row(patched, order, bound, split, steps):
    for i, selected in enumerate(order):
        emu, r, picked = step(patched, bound, selected, steps, split=split)
        want = order[(i + (1 if steps > 0 else -1)) % len(order)]
        assert emu.stopped is None and r == 0 and picked == [(want, 0)], (selected, want)
        assert emu.r8(SLOTS + 0x20) == 0xf


@pytest.mark.parametrize('bound, split, selected, steps, path', [
    (0, 0, 1, 1, 0), (0, 0, 8, -1, 0), (1, 0, 10, 1, 0), (1, 1, 19, -1, 0), (1, 0, 1, 0, 0), (0, 1, 1, 0, 0),
    (1, 0, 1, 1, 1), (0, 1, 1, 1, 1), (0, 1, 20, 1, 0)])
def test_step_leaves_the_rest_to_stock(patched, bound, split, selected, steps, path):
    emu, _, picked = step(patched, bound, selected, steps, path, split)
    assert emu.stopped == more_blocks.STEP_FN + 4 and picked == []
    assert (emu.reg('r0'), emu.reg('r1'), emu.reg('r2'), emu.reg('r3')) == (SLOTS, path, steps & 0xffffffff, 1)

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


MORE_BLOCKS_ID, GET_VALUE = 0xf5, 0x28e1f844      # the setting's ID (tools/setting_ids.py) and the stock settings getter


def build(e0):
    p = pm.Patch(e0, [more_blocks], {'more_blocks.enabled': MORE_BLOCKS_ID})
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


def fresh(e0, m=None, e_live=EXTRA, on=1):
    """on: the More Blocks setting the stubbed settings getter gives (On by default, the behaviour most tests check); other
    settings it gives from emu.settings {ID: value}."""
    emu = Emu(e0)
    emu.setting = on
    emu.settings = {}

    def get_value(e):
        if e.reg('r0') == MORE_BLOCKS_ID:
            e.w32(e.reg('r1') + 4, e.setting)
            e.setreg('r0', 0)
        elif e.reg('r0') in e.settings:
            e.w32(e.reg('r1') + 4, e.settings[e.reg('r0')])
            e.setreg('r0', 0)
        else:
            e.setreg('r0', 0xffffffff)
    emu.stub(GET_VALUE, get_value)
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
             (more_blocks.MERGE_FN, 4), (more_blocks.KNOB_SITE, 8), (more_blocks.TITLE_CALL, 4), (more_blocks.STEP_FN, 4),
             (more_blocks.LAYOUT_FN, 4), (more_blocks.PICTURES_FN, 4), (more_blocks.EDIT_PAINT_FN, 4),
             (more_blocks.HOME_LAYOUT_FN, 4), (more_blocks.HOME_PICTURES_FN, 4), (more_blocks.HOME_PAINT_FN, 4),
             (more_blocks.MOVE_FN, 4), (more_blocks.PATH_KNOB_FN, 4), (more_blocks.SET_BLOCK_FN, 4),
             (more_blocks.HX_LOAD_CALL, 4), (more_blocks.HX_MOVE_CALL, 4), (more_blocks.HX_SELECT_CALL, 4),
             (more_blocks.ENGINE_FN, 4), (more_blocks.NORM_CALL, 4), (more_blocks.MIXER_TITLE_CALL, 4),
             (more_blocks.INZ_CALL, 4)] + \
        [(c, 4) for c in more_blocks.PATH_ROW_CALLS + more_blocks.SPLIT_GONE_CALLS]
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


@pytest.mark.parametrize('was_serial, now_serial', [(1, 0), (0, 1), (0, 0), (1, 1)])
def test_a_kept_looper_on_row_b_moves_with_its_slots_binding(patched, was_serial, now_serial):
    """A switch that keeps the looper (the clear's r2 0) leaves it in its slot: where row B's binding changes under it, it moves
    as stock's move 0x28df3798 moves a block, its old disable to 1 first; the restore 0x28df5ab8 leaves it where it stays."""
    e0, m = patched
    emu = fresh(e0, m)
    lower = [(0x100 + k, 0x200 + k) for k in range(8)]
    post = [(0x300 + k, 0x400 + k) for k in range(8)]
    root_p, root_q, looper, k = 0x28f30000, 0x28f30100, 0x28f31000, 5
    old = post if was_serial else lower
    for i in range(8):
        emu.w32(m['lower_set'] + 8 * i, lower[i][0])
        emu.w32(m['lower_set'] + 8 * i + 4, lower[i][1])
        emu.w32(PATH + 0x944 + 0x14 * i, post[i][0])
        emu.w32(PATH + 0x950 + 0x14 * i, post[i][1])
        emu.w32(PATH + 0x9e8 + 0x14 * i, old[i][0])
        emu.w32(PATH + 0x9f0 + 0x14 * i, root_p)
        emu.w32(PATH + 0x9f4 + 0x14 * i, old[i][1])
    emu.w32(root_p, root_q)
    emu.w32(root_q + 0xac8, 0x777)
    slot = PATH + 0x9e8 + 0x14 * k
    emu.w32(slot + 4, looper)
    emu.w32(looper + 0x30, 0xd5)
    emu.w8(m['serial'], now_serial)
    calls = []
    emu.stub(0x28df35e8, lambda e: calls.append(('send', e.reg('r0'), e.reg('r1'), e.reg('r2'), e.r8(e.reg('r3')),
                                                 e.r32(e.reg('r3') + 4), e.r32(slot))))
    emu.stub(0x28df35e0, lambda e: calls.append(('attach', e.reg('r0'), e.reg('r1'), e.reg('r2'))))
    emu.stub(0x28dfcee4, lambda e: e.setreg('r0', 0))
    emu.stub(0x28df48ac, lambda e: e.setreg('r0', 0))
    assert emu.call(CLEAR, CTX, PATH, 0) == 0
    new = post if now_serial else lower
    assert tables(emu) == new
    if was_serial == now_serial:
        assert calls == [], 'bound as before: left alone'
    else:
        assert calls == [('send', GRAPH + 4, 0x777, old[k][1], 1, 1, old[k][0]),
                         ('attach', GRAPH + 4, new[k][0], 0xd5),
                         ('send', GRAPH + 4, 0x777, new[k][1], 1, 0, new[k][0])], 'the old disable sent before the slot is bound'


@pytest.mark.parametrize('was_serial, now_serial', [(1, 0), (0, 1), (2, 0), (0, 2)])
@pytest.mark.parametrize('fail', [0, 1, 2])
def test_a_refused_step_while_a_preset_loads_still_binds_row_b_for_it(patched, was_serial, now_serial, fail):
    """A kept looper's move refused at its old disable (0), its attach (1) or its new disable (2) stops the move where stock's move
    stops, but row B is bound for the preset all the same: its blocks go where its routing asks, and bound, which the title and
    mb_param read, agrees with serial, which a save writes. The looper stays where the refused send left it. A tail preset (2,
    the Merge after column 4) the same: the looper on its tail, row B's tail bound to post.4..7; no stock splitToLower and
    joinToLower seen yet for the new preset."""
    e0, m = patched
    emu = fresh(e0, m)
    lower = [(0x100 + k, 0x200 + k) for k in range(8)]
    post = [(0x300 + k, 0x400 + k) for k in range(8)]
    root_p, root_q, looper, k = 0x28f30000, 0x28f30100, 0x28f31000, 5
    rows = {0: lower, 1: post, 2: [post[i] if i >= 4 else lower[i] for i in range(8)]}
    old, new = rows[was_serial], rows[now_serial]
    for i in range(8):
        emu.w32(m['lower_set'] + 8 * i, lower[i][0])
        emu.w32(m['lower_set'] + 8 * i + 4, lower[i][1])
        emu.w32(PATH + 0x944 + 0x14 * i, post[i][0])
        emu.w32(PATH + 0x950 + 0x14 * i, post[i][1])
        emu.w32(PATH + 0x9e8 + 0x14 * i, old[i][0])
        emu.w32(PATH + 0x9f0 + 0x14 * i, root_p)
        emu.w32(PATH + 0x9f4 + 0x14 * i, old[i][1])
    emu.w32(root_p, root_q)
    emu.w32(root_q + 0xac8, 0x777)
    slot = PATH + 0x9e8 + 0x14 * k
    emu.w32(slot + 4, looper)
    emu.w32(looper + 0x30, 0xd5)
    emu.w8(m['serial'], now_serial)
    emu.w8(m['bound'], was_serial)
    emu.w8(m['tail_m'], 4)
    emu.w8(m['want_ok'], 1)
    emu.w8(PATH + 0x69c, 1)
    emu.w8(PATH + 0x7f4, 0)
    calls = []

    def answer(e, call):
        calls.append(call)
        e.setreg('r0', -304 if len(calls) - 1 == fail else 0)
    emu.stub(0x28df35e8, lambda e: answer(e, ('send', e.reg('r0'), e.reg('r1'), e.reg('r2'), e.r8(e.reg('r3')),
                                              e.r32(e.reg('r3') + 4), e.r32(slot))))
    emu.stub(0x28df35e0, lambda e: answer(e, ('attach', e.reg('r0'), e.reg('r1'), e.reg('r2'))))
    emu.stub(0x28dfcee4, lambda e: e.setreg('r0', 0))
    emu.stub(0x28df48ac, lambda e: e.setreg('r0', 0))
    assert emu.call(CLEAR, CTX, PATH, 0) == 0, 'the clear answers as stock'
    steps = [('send', GRAPH + 4, 0x777, old[k][1], 1, 1, old[k][0]),
             ('attach', GRAPH + 4, new[k][0], 0xd5),
             ('send', GRAPH + 4, 0x777, new[k][1], 1, 0, new[k][0])]
    assert calls == steps[:fail + 1], 'stopped at the refused send'
    assert tables(emu) == new
    assert (emu.r8(m['serial']), emu.r8(m['bound'])) == (now_serial, now_serial)
    assert emu.r8(PATH + 0x69c) == 2 and emu.r8(PATH + 0x7f4) == 2, 'the next split and join values go out'
    assert emu.r8(m['want_ok']) == 0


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


@pytest.mark.parametrize('serial, engine, want', [(0, 1, 1), (1, 1, 0x11), (1, 0, 0x10), (0, 4, 4), (2, 1, 0x21), (2, 3, 0x23)])
def test_export_writes_the_serial_flag(patched, serial, engine, want):
    e0, m = patched
    emu = fresh(e0, m)
    image = 0x28f20000
    emu.w8(PATH + 1, engine)
    emu.w8(m['serial'], serial)
    emu.stop_at(0x28e09040)
    emu.call(more_blocks.SAVE_SITE, regs={'r3': PATH, 'r4': image})
    assert emu.stopped == 0x28e09040 and emu.r8(image) == want


@pytest.mark.parametrize('bound, idx, value, refused', [(1, 1, 6, True), (1, 0, 6, False), (1, 1, 0, False), (0, 1, 6, False),
                                                       (2, 1, 6, True), (2, 1, 0, False)])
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


ENGINE_ID = 0x5a5a
SET_SPLIT, SET_JOIN, SEND, ATTACH, LOAD = 0x28df57f8, 0x28df5830, 0x28df35e8, 0x28df35e0, 0x28df03a8
ROOT_P, ROOT_Q, ROOT_ID = 0x28f30000, 0x28f30100, 0x777
MUTE, SLOT_FILL, ROWS_LAYOUT, ROWS_PICTURES, REPAINT = 0x28dfa434, 0x28dd2b48, 0x28dc1634, 0x28dc18f0, 0x28db8508
EDITED_SET = 0x28d95fd4
ENGINE = CTX - 0x43fc               # the engine whose +0x43fc is the context
MERGE_COPY = ENGINE + 0xa74         # the engine's copy of path 0's Merge
REFUSED = -304


def knob(patched, ident, steps, serial=0, row_b=(), caches=(0, 0), context=CTX, on=1, cells=(), split=0, fail=None, m_col=8):
    """cells: the slot model's (row, column) pairs holding a block, as the More Blocks check reads them. caches: the split and
    join values the preset asked for. context: the clear's, saved by the last load's bind (0: no load yet). split: the path's
    split byte (0 none, 1 merged, 2 the Merge down). fail: (call, n), the n-th call of that kind (0 first) returns REFUSED.
    m_col: the Merge's column M; serial 2 (tail) binds row B's slots from it on to post."""
    e0, m = patched
    emu = fresh(e0, m, on=on)
    emu.uc.mem_write(SLOTS + 0x37, b'\0' * 16)
    for r, k in cells:
        emu.w8(SLOTS + (0x3f if r else 0x37) + k, 3)
    emu.uc.mem_write(SERIAL_PATH, b'\0' * 0x6484)
    for k in range(8):
        emu.w32(m['lower_set'] + 8 * k, LOWER[k][0])
        emu.w32(m['lower_set'] + 8 * k + 4, LOWER[k][1])
        emu.w32(SERIAL_PATH + 0x944 + 0x14 * k, POST[k][0])
        emu.w32(SERIAL_PATH + 0x950 + 0x14 * k, POST[k][1])
        bound = POST[k] if serial == 1 or (serial == 2 and k >= m_col) else LOWER[k]
        emu.w32(SERIAL_PATH + 0x9e8 + 0x14 * k, bound[0])
        emu.w32(SERIAL_PATH + 0x9f0 + 0x14 * k, ROOT_P)
        emu.w32(SERIAL_PATH + 0x9f4 + 0x14 * k, bound[1])
    emu.w32(ROOT_P, ROOT_Q)
    emu.w32(ROOT_Q + 0xac8, ROOT_ID)
    for k in row_b:
        emu.w32(SERIAL_PATH + 0x9ec + 0x14 * k, 0x28f40000 + 0x40 * k)
        emu.w32(0x28f40000 + 0x40 * k + 0x30, 0xd0 + k)
    emu.w8(SERIAL_PATH + 0x69c, caches[0])
    emu.w8(SERIAL_PATH + 0x7f4, caches[1])
    emu.w32(SERIAL_PATH + 0xabc, 8 - m_col)
    emu.w8(m['serial'], serial)
    emu.w8(m['bound'], serial)
    emu.w8(m['tail_m'], m_col if serial == 2 else 0)
    emu.w32(m['context'], context)
    emu.w8(SERIAL_PATH + 1, split)
    calls = []

    def answer(e, call):
        calls.append(call)
        e.setreg('r0', REFUSED if fail == (call[0], sum(c[0] == call[0] for c in calls) - 1) else 0)
    emu.stub(LOCK, lambda e: calls.append(('lock', e.reg('r0'))))
    emu.stub(UNLOCK, lambda e: calls.append(('unlock', e.reg('r0'))))
    emu.stub(PAGE_DRAW, lambda e: calls.append(('draw', e.reg('r0'), e.reg('r1'))))
    emu.stub(MUTE, lambda e: answer(e, ('mute', e.reg('r0'), e.reg('r1'), e.reg('r2'))))
    emu.stub(SLOT_FILL, lambda e: calls.append(('fill', e.reg('r0'), e.reg('r1'))))
    emu.stub(ROWS_LAYOUT, lambda e: calls.append(('layout', e.reg('r0'))))
    emu.stub(ROWS_PICTURES, lambda e: calls.append(('pictures', e.reg('r0'))))
    emu.stub(REPAINT, lambda e: calls.append(('repaint', e.reg('r0'), e.reg('r1'))))
    emu.stub(EDITED_SET, lambda e: calls.append(('edited', e.reg('r0'))))
    emu.stub(m['merge_stock'], lambda e: answer(e, ('merge', e.reg('r0'), e.reg('r1'), e.r8(e.reg('r2')), e.r32(e.reg('r2') + 4),
                                                    e.reg('r3'))))
    emu.stub(SEND, lambda e: answer(e, ('send', e.reg('r0'), e.reg('r1'), e.reg('r2'), e.r8(e.reg('r3')),
                                        e.r32(e.reg('r3') + 4))))
    emu.stub(ATTACH, lambda e: answer(e, ('attach', e.reg('r0'), e.reg('r1'), e.reg('r2'))))
    emu.stub(SET_SPLIT, lambda e: calls.append(('split', e.reg('r0'), e.reg('r1'), e.reg('r2'))))
    emu.stub(SET_JOIN, lambda e: calls.append(('join', e.reg('r0'), e.reg('r1'), e.reg('r2'))))
    emu.stub(LOAD, lambda e: calls.append(('load',)))
    emu.stop_at(KNOB_RETURN, KNOB_NEXT)
    emu.call(more_blocks.KNOB_SITE, regs={'r4': ident, 'r5': VIEW, 'r7': steps})
    rows = [(emu.r32(SERIAL_PATH + 0x9e8 + 0x14 * k), emu.r32(SERIAL_PATH + 0x9f4 + 0x14 * k)) for k in range(8)]
    return emu, m, calls, rows


REDRAWN = [('mute', CTX, SERIAL_PATH, 0), ('fill', 0x2812c590, 0), ('unlock', 0), ('layout', 0x281282f8),
           ('pictures', 0x281282f8), ('repaint', 1, 0), ('draw', VIEW, 0)]
EDITED = [('edited', 1)]


def switched(caches=(0, 0), moves=(), merge=False):
    """The calls of a switch: under the model lock and stock's mute, the Merge to the end (merge), row B's blocks moved, the
    preset's split and join values sent again; then the slot model read again from the block model, and the Edit view's top
    half laid out again from it and its paint asked for (the page's paint, which PAGE_DRAW asks for, leaves the rows); last,
    out of the model lock, stock's edited mark set, as a knob's edit sets it."""
    sent = [(w, CTX, SERIAL_PATH, v) for w, v in zip(('split', 'join'), caches) if v <= 1]
    ended = [('merge', ENGINE, 0, 6, 8, MERGE_COPY)] if merge else []
    return [('lock', 0), ('mute', CTX, SERIAL_PATH, 1)] + ended + list(moves) + sent + REDRAWN + EDITED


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
    assert calls == switched(), 'row B empty: nothing to move'


@pytest.mark.parametrize('serial, steps', [(0, 0), (0, -1), (1, 1), (1, 0)])
def test_lower_knob_already_there_does_nothing(patched, serial, steps):
    emu, m, calls, rows = knob(patched, 9, steps, serial)
    assert emu.stopped == KNOB_RETURN and calls == []
    assert emu.r8(m['serial']) == serial and rows == (POST if serial else LOWER)


def test_lower_knob_before_any_load_does_nothing(patched):
    emu, m, calls, rows = knob(patched, 9, 1, 0, (2,), context=0)
    assert emu.stopped == KNOB_RETURN and calls == []
    assert (emu.r8(m['serial']), emu.r8(m['bound'])) == (0, 0) and rows == LOWER


def test_lower_knob_with_more_blocks_off_leaves_a_preset_with_one_block_a_column_alone(patched):
    emu, m, calls, rows = knob(patched, 9, 1, on=0, cells=[(0, 0), (0, 1), (1, 4), (1, 5)])
    assert emu.stopped == KNOB_RETURN and calls == [], 'nothing, as stock'
    assert (emu.r8(m['serial']), emu.r8(m['bound'])) == (0, 0) and rows == LOWER


def test_lower_knob_with_more_blocks_off_still_turns_a_preset_that_needs_both_rows(patched):
    emu, m, calls, rows = knob(patched, 9, 1, on=0, cells=[(0, 0), (1, 0)])
    assert emu.stopped == KNOB_RETURN and (emu.r8(m['serial']), emu.r8(m['bound'])) == (1, 1) and rows == POST
    assert calls == switched()


@pytest.mark.parametrize('serial, row_b', [(0, (0,)), (0, (7,)), (1, (3,)), (0, (0, 1, 2, 3, 4, 5, 6, 7)), (1, (2, 5))])
def test_lower_knob_moves_row_bs_blocks_in_place(patched, serial, row_b):
    """No reload (0x15's load drops every block for a preset change's gap): each block on row B leaves its old node, its old
    disable to 1, and after the bind goes on the new node, its new disable to 0, as stock's move 0x28df3798 moves a block."""
    want = 1 - serial
    emu, m, calls, rows = knob(patched, 9, -1 if serial else 1, serial, row_b)
    old, new = (POST, LOWER) if serial else (LOWER, POST)
    graph = GRAPH + 4
    moves = ([('send', graph, ROOT_ID, old[k][1], 1, 1) for k in row_b] +
             [c for k in row_b for c in (('attach', graph, new[k][0], 0xd0 + k), ('send', graph, ROOT_ID, new[k][1], 1, 0))])
    assert emu.stopped == KNOB_RETURN
    assert calls == switched(moves=moves)
    assert (emu.r8(m['serial']), emu.r8(m['bound'])) == (want, want) and rows == new


@pytest.mark.parametrize('caches', [(1, 1), (0, 1), (2, 2), (1, 2)])
def test_lower_knob_sends_the_presets_split_and_join_values_again(patched, caches):
    """The setters send what the preset asked for, which mb_param turns to 0 while serial; 2, a bind since and no value, none."""
    emu, m, calls, _ = knob(patched, 9, 1, 0, (4,), caches=caches)
    assert [c for c in calls if c[0] in ('split', 'join')] == [c for c in switched(caches) if c[0] in ('split', 'join')]
    assert emu.r8(SERIAL_PATH + 0x69c) == 2 and emu.r8(SERIAL_PATH + 0x7f4) == 2, 'cleared by the bind; the setters cache them'


@pytest.mark.parametrize('split', [1, 2, 4])
def test_lower_knob_turning_serial_takes_the_merge_to_the_end_first(patched, split):
    """A Merge after a middle column leaves row A's later blocks on post.0..7, where row B would land ahead of them; a Merge
    down leaves path B on its own output. Stock's insert takes it up and to the end while row B is still on lower.0..7, as a
    serial preset's load does through mb_merge."""
    emu, m, calls, rows = knob(patched, 9, 1, 0, (2,), split=split)
    g = GRAPH + 4
    moves = [('send', g, ROOT_ID, LOWER[2][1], 1, 1), ('attach', g, POST[2][0], 0xd2), ('send', g, ROOT_ID, POST[2][1], 1, 0)]
    assert emu.stopped == KNOB_RETURN
    assert calls == switched(moves=moves, merge=True)
    assert (emu.r8(m['serial']), emu.r8(m['bound'])) == (1, 1) and rows == POST


@pytest.mark.parametrize('split', [0, 1])
def test_lower_knob_turning_parallel_leaves_the_merge_at_the_end(patched, split):
    emu, m, calls, rows = knob(patched, 9, -1, 1, (2,), split=split)
    assert emu.stopped == KNOB_RETURN and 'merge' not in [c[0] for c in calls]
    assert (emu.r8(m['serial']), emu.r8(m['bound'])) == (0, 0) and rows == LOWER


@pytest.mark.parametrize('serial, split, fail, bound', [
    (0, 0, ('mute', 0), False), (0, 1, ('merge', 0), False), (0, 0, ('send', 0), False), (1, 0, ('send', 1), False),
    (0, 1, ('attach', 0), True), (1, 0, ('send', 2), True), (0, 0, ('attach', 1), True)])
def test_lower_knob_stops_where_stock_would_and_lets_the_mute_go(patched, serial, split, fail, bound):
    """A refused send stops the switch as it stops stock's move (0x28df37e8, 0x28df384c): before the bind, row B stays bound
    as it was and the preset keeps its mode; after it, the new binding stays. The mute's 0 goes out on every way out: its 1
    counted even when refused, and a count left above 0 would hold the output down. Past the mute the preset is marked edited,
    since something may have moved; a refused mute moved nothing."""
    row_b = (2, 5)
    emu, m, calls, rows = knob(patched, 9, -1 if serial else 1, serial, row_b, split=split, fail=fail)
    old, new = (POST, LOWER) if serial else (LOWER, POST)
    g = GRAPH + 4
    steps = ([('mute', CTX, SERIAL_PATH, 1)] + ([('merge', ENGINE, 0, 6, 8, MERGE_COPY)] if split and not serial else []) +
             [('send', g, ROOT_ID, old[k][1], 1, 1) for k in row_b] +
             [c for k in row_b for c in (('attach', g, new[k][0], 0xd0 + k), ('send', g, ROOT_ID, new[k][1], 1, 0))])
    at = [i for i, c in enumerate(steps) if c[0] == fail[0]][fail[1]]
    resent = [] if fail[0] in ('mute', 'merge') else [('split', CTX, SERIAL_PATH, 0), ('join', CTX, SERIAL_PATH, 0)]
    assert emu.stopped == KNOB_RETURN
    assert calls == [('lock', 0)] + steps[:at + 1] + resent + REDRAWN + ([] if fail[0] == 'mute' else EDITED)
    assert emu.r8(m['switched']) == 0
    want = 1 - serial if bound else serial
    assert (emu.r8(m['serial']), emu.r8(m['bound'])) == (want, want) and rows == (new if bound else old)


def test_stocks_mute_counts_and_waits_11_ms_on_the_first(patched):
    """What the switch takes from stock's mute 0x28dfa434: the first 1 sends 1 to the path's two mute parameters and waits
    0x2af8 (11 ms) for the fade; a 1 and a 0 inside it only count; the last 0 sends 0."""
    e0, m = patched
    emu = fresh(e0, m)
    emu.w32(PATH + 0xac8, ROOT_ID)
    emu.w32(PATH + 0xacc, 0x61)
    emu.w32(PATH + 0xad0, 0x62)
    calls = []
    emu.stub(0x28df5b44, lambda e: (e.w8(e.reg('r2'), 0), e.setreg('r0', 0)))
    emu.stub(SEND, lambda e: (calls.append(('send', e.reg('r0'), e.reg('r1'), e.reg('r2'), e.r8(e.reg('r3')),
                                            e.r32(e.reg('r3') + 4))), e.setreg('r0', 0)))
    emu.stub(0x28e24c58, lambda e: calls.append(('wait', e.reg('r0'))))
    got = []
    for v in (1, 1, 0, 0):
        assert emu.call(MUTE, CTX, PATH, v) == 0
        got.append((calls[:], emu.r32(PATH + 0xa8c)))
        calls.clear()
    g = GRAPH + 4
    assert got == [([('send', g, ROOT_ID, 0x62, 1, 1), ('send', g, ROOT_ID, 0x61, 1, 1), ('wait', 0x2af8)], 1), ([], 2), ([], 1),
                   ([('send', g, ROOT_ID, 0x62, 1, 0), ('send', g, ROOT_ID, 0x61, 1, 0)], 0)]


@pytest.mark.parametrize('split, position, after, moves', [(1, 2, 6, [1] * 6), (1, 8, 0, []), (2, 0xffffffff, 0, [2]),
                                                           (4, 0xffffffff, 0, [2]), (4, 2, 6, [2] + [1] * 6)])
def test_stocks_merge_insert_given_the_engines_copy_moves_the_merge_and_makes_none(patched, split, position, after, moves):
    """What the switch takes from stock's Merge insert 0x28e09570, called as the knob calls it: with the engine's own copy of
    the Merge as the block it finds nothing to make (0x28e091c0 not called) and moves the Merge a column at a time
    (0x28df7208 with 1, on the context), up first when it was down (2) or the split byte is 4, which the insert takes as 2
    (0x28e09612), and records it at the end."""
    e0, m = patched
    emu = fresh(e0, m)
    emu.w32(ENGINE + 0xac8, position)
    emu.uc.mem_write(MERGE_COPY, bytes([2, 0, 0, 0, 7, 0, 0, 0, 0x34, 0x12, 0, 0]) + b'\0' * 0x44)
    emu.w8(PATH + 1, split)
    emu.w32(PATH + 0xabc, after)
    emu.w32(PATH + 0xab8, 0)
    calls = []
    emu.stub(0x28df7208, lambda e: (calls.append((e.reg('r0'), e.reg('r1'), e.reg('r2'))), e.setreg('r0', 0)))
    emu.stub(0x28e091c0, lambda e: (calls.append('made'), e.setreg('r0', 0)))
    assert emu.call(m['merge_stock'], ENGINE, 0, m['merge_end'], MERGE_COPY) == 0
    assert calls == [(CTX, PATH, d) for d in moves]
    assert emu.r32(ENGINE + 0xac8) == 8


@pytest.mark.parametrize('bound, title', [(0, b'Output Main L/R'), (1, b'Serial Main L/R'), (2, b'Output Main L/R')])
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


@pytest.mark.parametrize('bound', [0, 1])
def test_input_on_usb_5_6_keeps_its_title_in_a_serial_preset(patched, bound):
    e0, m = patched
    emu = fresh(e0, m)
    emu.w8(m['bound'], bound)
    copied = []

    def copy(e):
        src = bytes(e.uc.mem_read(e.reg('r1'), 0x11))
        copied.append(src[:src.index(0)])
    emu.stub(more_blocks.COPY_FN, copy)
    emu.stop_at(0x28dbee38)
    emu.call(0x28dbee8e)                  # the Input on USB 5/6 takes the Output's copy
    assert emu.stopped == 0x28dbee38 and copied == [b'Input USB 5/6']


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
SLOTS = 0x2812c590


def step(patched, bound, selected, steps, path=0, split=0, on=1, cells=(), cols=None):
    """cols: the slot model's (Split column, Merge column), the columns the Split comes before and the Merge after."""
    e0, m = patched
    emu = fresh(e0, m, on=on)
    emu.uc.mem_write(SLOTS + 0x37, b'\0' * 16)
    if cols:
        emu.w8(SLOTS + 0x21, cols[0])
        emu.w8(SLOTS + 0x22, cols[1])
    for r, k in cells:
        emu.w8(SLOTS + (0x3f if r else 0x37) + k, 3)
    emu.w8(m['bound'], bound)
    emu.w8(SERIAL_PATH + 1, split)
    emu.w8(SLOTS + 0x20, 0)
    picked = []
    emu.stub(0x28df0280, lambda e: e.setreg('r0', selected))
    emu.stub(0x28df0284, lambda e: (picked.append((e.reg('r0'), e.reg('r1'))), e.setreg('r0', 0)))
    emu.stop_at(more_blocks.STEP_FN + 4)            # the stock body, past the moved prologue
    r = emu.call(more_blocks.STEP_FN, SLOTS, path, steps, 1)
    return emu, r, picked


@pytest.mark.parametrize('split', [0, 2])
@pytest.mark.parametrize('steps', [1, 4, -1, -4])
def test_serial_step_goes_row_by_row(patched, split, steps):
    for i, selected in enumerate(SNAKE):
        emu, r, picked = step(patched, 1, selected, steps, split=split)
        want = SNAKE[(i + (1 if steps > 0 else -1)) % len(SNAKE)]
        assert emu.stopped is None and r == 0 and picked == [(want, 0)], (selected, want)
        assert emu.r8(SLOTS + 0x20) == 0xf


def parallel_cycle(patched, split_col, merge_col, row_a, row_b, start, steps, on=1):
    """A parallel preset with a split (the slot model's columns split_col and merge_col, the blocks in row_a / row_b, columns
    1..8), stepped from start until it comes back, through the module and the stock step it calls, with the More Blocks setting
    on. -> the IDs picked."""
    e0, m = patched
    out, now = [start], [start]
    for _ in range(40):
        emu = fresh(e0, m, on=on)
        emu.w8(m['bound'], 0)
        emu.w8(SERIAL_PATH + 1, 1)
        emu.w8(SLOTS + 0x20, 0)
        emu.w8(SLOTS + 0x21, split_col)
        emu.w8(SLOTS + 0x22, merge_col)
        emu.w8(SLOTS + 0x23, 1)
        for c in range(1, 9):
            emu.w8(SLOTS + 0x37 + c - 1, 3 if c in row_a else 0)
            emu.w8(SLOTS + 0x3f + c - 1, 3 if c in row_b else 0)

        def pick(e):
            now[0] = e.reg('r0')
            e.setreg('r0', 0)
        emu.stub(0x28df0280, lambda e: e.setreg('r0', now[0]))
        emu.stub(0x28df0284, pick)
        emu.call(more_blocks.STEP_FN, SLOTS, 0, steps, 1)
        out.append(now[0])
        if now[0] == start:
            return out
    raise AssertionError(f'no way back to {start}: {out}')


PARALLEL = [
    # 40C as the unit showed it: rows A 1-3 and 5-8, B4, the Split before column 4 and the Merge after it
    (3, 3, {1, 2, 3, 5, 6, 7, 8}, {4}, [0, 1, 2, 3, 10, 4, 14, 19, 5, 6, 7, 8, 9]),
    # the line over every column: both rows' cells, empty ones too, column by column
    (0, 7, {1, 2, 3, 4, 5}, {1, 2, 3, 4, 5, 7},
     [0, 10, 1, 11, 2, 12, 3, 13, 4, 14, 5, 15, 6, 16, 7, 17, 8, 18, 19, 9]),
    # a line over columns 3-7 with gaps on both rows; columns 1, 2 and 8 off it as stock
    (2, 6, {1, 2, 8}, {3, 5, 7}, [0, 1, 2, 10, 3, 13, 4, 14, 5, 15, 6, 16, 7, 17, 19, 8, 9]),
]


@pytest.mark.parametrize('split_col, merge_col, row_a, row_b, order', PARALLEL)
def test_parallel_step_stops_on_both_rows_along_row_bs_line(patched, split_col, merge_col, row_a, row_b, order):
    assert parallel_cycle(patched, split_col, merge_col, row_a, row_b, 0, 1) == order + [0]
    assert parallel_cycle(patched, split_col, merge_col, row_a, row_b, 0, -1) == (order + [0])[::-1]


@pytest.mark.parametrize('split_col, merge_col, row_a, row_b, order', PARALLEL)
def test_parallel_step_comes_round_from_any_stop(patched, split_col, merge_col, row_a, row_b, order):
    for i, start in enumerate(order[1:], 1):
        on = parallel_cycle(patched, split_col, merge_col, row_a, row_b, start, 1)
        assert on == order[i:] + order[:i + 1], start
        back = parallel_cycle(patched, split_col, merge_col, row_a, row_b, start, -1)
        assert back == on[::-1], start


PARALLEL_OFF = [
    # More Blocks Off, a preset with one block a column: stock's one cell a column, the empty A4 above B4 left out
    (3, 3, {1, 2, 3, 5, 6, 7, 8}, {4}, [0, 1, 2, 3, 10, 14, 19, 5, 6, 7, 8, 9]),
    # two blocks in a column: the preset needs both rows, so it steps as with More Blocks On
    PARALLEL[1][:4] + (PARALLEL[1][4],),
    (2, 6, {1, 2, 8}, {3, 5, 7}, [0, 1, 2, 10, 13, 4, 15, 6, 17, 19, 8, 9]),
]


@pytest.mark.parametrize('split_col, merge_col, row_a, row_b, order', PARALLEL_OFF)
def test_parallel_step_with_more_blocks_off_is_stocks_unless_the_preset_needs_both_rows(patched, split_col, merge_col, row_a,
                                                                                        row_b, order):
    assert parallel_cycle(patched, split_col, merge_col, row_a, row_b, 0, 1, on=0) == order + [0]
    assert parallel_cycle(patched, split_col, merge_col, row_a, row_b, 0, -1, on=0) == (order + [0])[::-1]


def test_serial_step_with_more_blocks_off_goes_row_by_row_with_a_block_on_row_b(patched):
    emu, r, picked = step(patched, 1, 8, 1, on=0, cells=[(1, 2)])
    assert emu.stopped is None and picked == [(11, 0)], 'a serial preset with a block on row B needs both rows'
    emu, r, picked = step(patched, 1, 8, 1, on=0)
    assert emu.stopped == more_blocks.STEP_FN + 4 and picked == [], 'row B empty: stock'


@pytest.mark.parametrize('bound, split, selected, steps, path', [
    (0, 0, 1, 1, 0), (0, 0, 8, -1, 0), (1, 0, 10, 1, 0), (1, 1, 19, -1, 0), (1, 0, 1, 0, 0), (0, 1, 1, 0, 0),
    (1, 0, 1, 1, 1), (0, 1, 1, 1, 1), (0, 1, 20, 1, 0)])
def test_step_leaves_the_rest_to_stock(patched, bound, split, selected, steps, path):
    emu, _, picked = step(patched, bound, selected, steps, path, split)
    assert emu.stopped == more_blocks.STEP_FN + 4 and picked == []
    assert (emu.reg('r0'), emu.reg('r1'), emu.reg('r2'), emu.reg('r3')) == (SLOTS, path, steps & 0xffffffff, 1)


MODEL, PICTURES, EDIT_TOP = 0x2812c590, 0x28e3a8c0, 0x281282f8
HOME_PICTURES, TOP_VIEW = 0x28e3abdc, 0x2812aae0
W = dict(init=0x28e24ab0, anchor=0x28e24aa8, set=0x28e24c18, pos=0x28e24c68, show=0x28e24a98, erase=0x28e24b68,
         draw=0x28e24a00)


def rows(patched, cells, selected, split=1, mode=0, looper_on=1, ready=0, handler='mb_rows', view=EDIT_TOP):
    """cells: {column: (row A category, off, row B category, off)}; returns each widget's last picture, place and visibility."""
    e0, m = patched
    emu = fresh(e0, m)
    emu.uc.mem_write(MODEL, b'\0' * 0x50)
    emu.w8(MODEL + 0x23, split)
    for k, (ca, oa, cb, ob) in cells.items():
        emu.w8(MODEL + 0x37 + k, ca)
        emu.w8(MODEL + 0x27 + k, oa)
        emu.w8(MODEL + 0x3f + k, cb)
        emu.w8(MODEL + 0x2f + k, ob)
    emu.w8(0x28128270 + 0x5c, mode)
    emu.w32(m['rows_ready'], ready)
    log, state, order = [], {}, []

    def rec(name):
        def f(e):
            w = e.reg('r0')
            log.append(name)
            order.append((name, w))
            st = state.setdefault(w, {})
            if name == 'set':
                st['picture'] = e.reg('r1')
            elif name == 'pos':
                st['pos'] = (e.reg('r1'), e.reg('r2'))
            elif name == 'show':
                st['shown'] = e.reg('r1')
            elif name == 'init':
                st['node'] = e.reg('r1')
            elif name == 'anchor':
                st['anchor'] = e.reg('r1')
        return f
    for name, fn in W.items():
        emu.stub(fn, rec(name))
    emu.stub(0x28e24970, lambda e: log.append('lock'))
    emu.stub(0x28e24ae8, lambda e: log.append('unlock'))
    emu.stub(0x28df0280, lambda e: (log.append('selected'), e.setreg('r0', selected)))
    emu.stub(0x28d9609c, lambda e: e.setreg('r0', 0x777))
    emu.stub(0x28de86c0, lambda e: e.setreg('r0', looper_on if e.reg('r0') == 0x777 else 99))
    emu.call(m[handler], view)
    table = PICTURES if handler == 'mb_rows' else HOME_PICTURES

    def pic(cat, off, sel):
        return emu.r32(table + 4 * (cat * 6 + (1 if off else 0) + ((2 if mode in (1, 2) else 4) if sel else 0)))
    widgets = m['row_widgets'] if handler == 'mb_rows' else m['home_widgets']
    ours = [state.get(widgets + 0x24 * k, {}) for k in range(8)]
    stock = [state.get(EDIT_TOP + 0x4a4 + 0x24 * k, {}) for k in range(8)]
    for k in range(8):                  # each of ours is placed before its picture is set (the damage from (0, 0))
        mine = [n for n, w in order if w == widgets + 0x24 * k and n in ('pos', 'set')]
        assert mine in ([], ['pos', 'set']), (k, mine)
    return emu, m, log, ours, stock, pic


def test_rows_set_up_their_widgets_once(patched):
    emu, m, log, ours, _, _ = rows(patched, {}, 0)
    assert log[:2] == ['selected', 'lock'] and log[-1] == 'unlock', 'the selection before the widget lock, as stock'
    assert [(o['node'], o['anchor']) for o in ours] == [(m['row_nodes'] + 0x28 * k, 4) for k in range(8)]
    assert emu.r32(m['rows_ready']) == 1
    _, _, log, ours, _, _ = rows(patched, {}, 0, ready=1)
    assert 'init' not in log


@pytest.mark.parametrize('split, y', [(1, 0xb5), (0, 0xa5)])
def test_rows_show_row_a_under_a_row_b_block(patched, split, y):
    cells = {0: (5, 0, 7, 0), 1: (6, 1, 3, 0), 2: (0, 0, 4, 0), 3: (2, 0, 0, 0)}
    _, _, _, ours, stock, pic = rows(patched, cells, 0, split=split)
    assert ours[0] == dict(ours[0], picture=pic(5, 0, 0), pos=(41, y), shown=1)
    assert ours[1] == dict(ours[1], picture=pic(6, 1, 0), pos=(75, y), shown=1)
    assert ours[2].get('shown') == 0, 'row A empty under a row-B block: ours hidden'
    assert ours[3].get('shown') == 0 and all(ours[k].get('shown') == 0 for k in range(4, 8)), 'row B empty: ours hidden'
    assert all('picture' not in st and 'shown' not in st for st in stock), 'stock widgets untouched with nothing selected'


@pytest.mark.parametrize('mode', [0, 1, 2])
def test_rows_move_the_selection_to_row_a(patched, mode):
    cells = {4: (5, 1, 7, 1)}
    _, _, _, ours, stock, pic = rows(patched, cells, 5, mode=mode)          # A5
    assert ours[4] == dict(ours[4], picture=pic(5, 1, 1), pos=(41 + 34 * 4, 0xb5), shown=1)
    assert stock[4] == {'picture': pic(7, 1, 0)}, 'the row-B block stock drew as selected, drawn unselected'


def test_rows_draw_the_cursor_on_an_empty_row_b_cell(patched):
    cells = {1: (3, 0, 0, 0)}
    _, _, _, ours, stock, pic = rows(patched, cells, 12)                     # B2 under A2
    assert ours[1] == dict(ours[1], picture=pic(0, 0, 1), pos=(75, 0x95), shown=1)
    assert stock[1] == {'picture': pic(3, 0, 0)}
    _, _, _, ours, stock, pic = rows(patched, {}, 13)                        # B3, both cells empty
    assert ours[2] == dict(ours[2], picture=pic(0, 0, 1), pos=(109, 0x95), shown=1)
    assert stock[2] == {'shown': 0}, 'the cursor stock drew on row A hidden'


def test_rows_leave_a_selected_row_b_block_to_stock(patched):
    _, _, _, ours, stock, pic = rows(patched, {6: (5, 0, 7, 0)}, 17)         # B7 selected, A7 under it
    assert ours[6] == dict(ours[6], picture=pic(5, 0, 0), shown=1) and stock[6] == {}


@pytest.mark.parametrize('looper_on', [0, 1])
def test_rows_take_the_loopers_state_from_the_looper(patched, looper_on):
    _, _, _, ours, _, pic = rows(patched, {0: (0x12, 0, 7, 0)}, 0, looper_on=looper_on)
    assert ours[0]['picture'] == pic(0x12, not looper_on, 0)


def held(which, inner):
    """The calls of a paint hook: the erase takes the widget lock and keeps it, the draw gives it back at its end, around the
    calls inner makes under their own lock."""
    return ['lock'] + inner if which == 'erase' else inner + ['unlock']


@pytest.mark.parametrize('which', ['erase', 'draw'])
@pytest.mark.parametrize('ready', [0, 1])
def test_rows_are_painted_with_the_edit_view(patched, which, ready):
    e0, m = patched
    emu = fresh(e0, m)
    emu.w32(m['rows_ready'], ready)
    calls = []
    emu.stub(W[which], lambda e: calls.append((e.reg('r0'), e.reg('r1'), e.reg('r2'))))
    emu.stub(0x28e24970, lambda e: calls.append('lock'))
    emu.stub(0x28e24ae8, lambda e: calls.append('unlock'))
    fb = 0x28d1ce98
    emu.call(m['mb_rows_' + which], fb, EDIT_TOP)
    if ready:
        assert calls == held(which, ['lock'] + [(fb, fb, m['row_widgets'] + 0x24 * k) for k in range(8)] + ['unlock'])
    else:
        assert calls == held(which, [])


@pytest.mark.parametrize('split, y', [(1, 0x93), (0, 0x8d)])
def test_home_rows_show_row_a_under_a_row_b_block(patched, split, y):
    cells = {0: (5, 0, 7, 0), 1: (6, 1, 3, 0), 2: (0, 0, 4, 0), 3: (2, 0, 0, 0), 4: (0x12, 0, 7, 0)}
    emu, m, log, ours, stock, pic = rows(patched, cells, 1, split=split, handler='mb_home_rows', view=TOP_VIEW)
    assert 'selected' not in log and log[0] == 'lock' and log[-1] == 'unlock'
    assert [(o['node'], o['anchor']) for o in ours] == [(m['home_nodes'] + 0x28 * k, 4) for k in range(8)]
    assert ours[0] == dict(ours[0], picture=pic(5, 0, 0), pos=(90, y), shown=1), 'no selection on the top view'
    assert ours[1] == dict(ours[1], picture=pic(6, 1, 0), pos=(110, y), shown=1)
    assert ours[4] == dict(ours[4], picture=pic(0x12, 0, 0), pos=(170, y), shown=1)
    assert [ours[k]['shown'] for k in (2, 3, 5, 6, 7)] == [0] * 5
    assert all(st == {} for st in stock)


@pytest.mark.parametrize('which', ['erase', 'draw'])
@pytest.mark.parametrize('ready, hidden', [(1, 0), (1, 1), (0, 0)])
def test_home_rows_are_painted_with_the_top_views_slots(patched, which, ready, hidden):
    e0, m = patched
    emu = fresh(e0, m)
    emu.w32(m['home_ready'], ready)
    emu.w8(TOP_VIEW + 9, hidden)
    calls = []
    emu.stub(W[which], lambda e: calls.append((e.reg('r0'), e.reg('r1'), e.reg('r2'))))
    emu.stub(0x28e24970, lambda e: calls.append('lock'))
    emu.stub(0x28e24ae8, lambda e: calls.append('unlock'))
    fb = 0x28d1ce98
    emu.call(m['mb_home_' + which], fb, TOP_VIEW)
    if ready and not hidden:
        assert calls == held(which, ['lock'] + [(fb, fb, m['home_widgets'] + 0x24 * k) for k in range(8)] + ['unlock'])
    else:
        assert calls == held(which, [])



def move(patched, selected, steps, cells, path=0, busy=0, check=0, result=0, on=1, tail_m=None):
    """cells: {column: (row A category, row B category)}; returns the calls and the slot model's rows after. tail_m: a tail
    preset's Merge column."""
    e0, m = patched
    emu = fresh(e0, m, on=on)
    if tail_m is not None:
        emu.w8(m['bound'], 2)
        emu.w8(m['tail_m'], tail_m)
    emu.uc.mem_write(MODEL, b'\0' * 0xa0)
    for k, (ca, cb) in cells.items():
        emu.w8(MODEL + 0x37 + k, ca)
        emu.w8(MODEL + 0x3f + k, cb)
        emu.w8(MODEL + 0x27 + k, 0x10 + ca)          # off flags told apart by their category
        emu.w8(MODEL + 0x2f + k, 0x10 + cb)
    emu.w8(MODEL + 0x9c, busy)
    calls = []
    emu.stub(0x28df0280, lambda e: e.setreg('r0', selected))
    emu.stub(0x28d92a98, lambda e: e.setreg('r0', ENGINE_ID))
    emu.stub(0x28e0eb9c, lambda e: calls.append(('lock', e.reg('r0'))))
    emu.stub(0x28e0eba0, lambda e: calls.append(('unlock', e.reg('r0'))))
    emu.stub(0x28e0289c, lambda e: (calls.append(('check', e.reg('r0'), e.reg('r1'))), e.setreg('r0', check)))
    emu.stub(0x28e030bc, lambda e: (calls.append(('move', e.reg('r0'), e.reg('r1'), e.reg('r2'))), e.setreg('r0', result)))
    emu.stub(0x28e03380, lambda e: (calls.append(('swap', e.reg('r0'), e.reg('r1'))), e.setreg('r0', result)))
    emu.stub(0x28df0284, lambda e: (calls.append(('pick', e.reg('r0'), e.reg('r1'))), e.setreg('r0', 0)))
    emu.stop_at(more_blocks.MOVE_FN + 4)
    emu.call(more_blocks.MOVE_FN, MODEL, path, steps)
    rows = [[emu.r8(MODEL + base + k) for k in range(8)] for base in (0x37, 0x3f, 0x27, 0x2f)]
    return emu, calls, rows


LOCKED = [('lock', ENGINE_ID)]
UNLOCKED = [('unlock', ENGINE_ID)]


@pytest.mark.parametrize('selected, steps, cells, op, picked, swapped', [
    (3, 1, {2: (5, 0)}, ('move', ENGINE_ID, 3, 4), 4, (0, 2, 3)),            # A3 to the empty A4
    (3, 1, {2: (5, 7), 3: (0, 6)}, ('move', ENGINE_ID, 3, 4), 4, (0, 2, 3)),  # row B's blocks do not count
    (3, 1, {2: (5, 0), 3: (6, 0)}, ('swap', ENGINE_ID, 4), 4, (0, 2, 3)),      # A4 taken: they trade places
    (3, -1, {1: (6, 0), 2: (5, 0)}, ('swap', ENGINE_ID, 3), 2, (0, 2, 1)),
    (3, -4, {2: (5, 0)}, ('move', ENGINE_ID, 3, 2), 2, (0, 2, 1)),
    (15, 1, {4: (0, 5), 5: (6, 0)}, ('move', ENGINE_ID, 15, 16), 16, (1, 4, 5)),
    (15, -1, {3: (0, 6), 4: (5, 5)}, ('swap', ENGINE_ID, 15), 14, (1, 4, 3)),
])
def test_move_keeps_the_block_in_its_row(patched, selected, steps, cells, op, picked, swapped):
    emu, calls, rows = move(patched, selected, steps, cells)
    assert emu.stopped is None
    check = [('check', ENGINE_ID, selected)] if op[0] == 'move' else []
    assert calls == LOCKED + check + [op, ('pick', picked, 0)] + UNLOCKED
    row, a, b = swapped
    before = {(r, k): v for k, (ca, cb) in cells.items() for r, v in ((0, ca), (1, cb))}
    want = [[before.get((r, k), 0) for k in range(8)] for r in (0, 1)]
    offs = [[0x10 + before[(r, k)] if (r, k) in before else 0 for k in range(8)] for r in (0, 1)]
    for rw in (want, offs):
        rw[row][a], rw[row][b] = rw[row][b], rw[row][a]
    assert rows[:2] == want
    assert rows[2:] == offs, 'the off flags move with their blocks'


@pytest.mark.parametrize('selected, steps, busy', [(8, 1, 0), (1, -1, 0), (18, 1, 0), (11, -1, 0), (3, 1, 1)])
def test_move_stops_at_the_rows_ends(patched, selected, steps, busy):
    emu, calls, rows = move(patched, selected, steps, {0: (5, 5), 7: (6, 6)}, busy=busy)
    assert emu.stopped is None and calls == []


def test_move_leaves_the_model_when_the_request_fails(patched):
    emu, calls, rows = move(patched, 3, 1, {2: (5, 0)}, check=-1)
    assert calls == LOCKED + [('check', ENGINE_ID, 3)] + UNLOCKED and rows[0][2:4] == [5, 0]
    emu, calls, rows = move(patched, 3, 1, {2: (5, 0), 3: (6, 0)}, result=-19)
    assert calls == LOCKED + [('swap', ENGINE_ID, 4)] + UNLOCKED and rows[0][2:4] == [5, 6]


def test_move_with_more_blocks_off_is_stocks_unless_the_preset_needs_both_rows(patched):
    emu, calls, _ = move(patched, 3, 1, {2: (5, 0), 4: (0, 6)}, on=0)
    assert emu.stopped == more_blocks.MOVE_FN + 4 and calls == [], 'one block a column: stock'
    emu, calls, _ = move(patched, 15, -1, {3: (0, 6), 4: (5, 5)}, on=0)
    assert emu.stopped is None and calls == LOCKED + [('swap', ENGINE_ID, 15), ('pick', 14, 0)] + UNLOCKED, \
        'two blocks in column 5: as with More Blocks On'


@pytest.mark.parametrize('selected, steps, path', [(10, 1, 0), (19, -1, 0), (0, 1, 0), (9, 1, 0), (3, 0, 0), (3, 1, 1)])
def test_move_leaves_the_rest_to_stock(patched, selected, steps, path):
    emu, calls, _ = move(patched, selected, steps, {2: (5, 0)}, path=path)
    assert emu.stopped == more_blocks.MOVE_FN + 4 and calls == []
    assert (emu.reg('r0'), emu.reg('r1'), emu.reg('r2')) == (MODEL, path, steps & 0xffffffff)


@pytest.mark.parametrize('selected, cells, to_stock', [
    (1, {0: (5, 7)}, False), (1, {0: (5, 0)}, True), (12, {1: (6, 5)}, False), (12, {1: (0, 5)}, True),
    (10, {0: (5, 7)}, True), (19, {0: (5, 7)}, True)])
def test_path_knob_leaves_a_taken_cell_alone(patched, selected, cells, to_stock):
    e0, m = patched
    emu = fresh(e0, m)
    emu.uc.mem_write(MODEL, b'\0' * 0xa0)
    for k, (ca, cb) in cells.items():
        emu.w8(MODEL + 0x37 + k, ca)
        emu.w8(MODEL + 0x3f + k, cb)
    emu.stub(0x28df0280, lambda e: e.setreg('r0', selected))
    emu.stop_at(more_blocks.PATH_KNOB_FN + 4)
    emu.call(more_blocks.PATH_KNOB_FN, MODEL, 1)
    assert (emu.stopped == more_blocks.PATH_KNOB_FN + 4) == to_stock
    if to_stock:
        assert (emu.reg('r0'), emu.reg('r1')) == (MODEL, 1)


@pytest.mark.parametrize('selected, row', [(1, 0), (8, 0), (11, 1), (18, 1), (10, 'stock'), (19, 'stock'), (0, 'stock')])
def test_path_knob_shows_the_selected_blocks_row(patched, selected, row):
    e0, m = patched
    emu = fresh(e0, m)
    emu.stub(more_blocks.ROW_FN, lambda e: e.setreg('r0', 0x77))
    for site in more_blocks.PATH_ROW_CALLS:
        emu.stop_at(site + 4)
        emu.call(site, MODEL, 0, 3, regs={'r4': selected})
        assert emu.reg('r0') == (0x77 if row == 'stock' else row)



def added(patched, ident, row_b, split=0, check=0, row_a=tuple(range(8)), on=1):
    e0, m = patched
    emu = fresh(e0, m, on=on)
    emu.uc.mem_write(SERIAL_PATH, b'\0' * 0x6484)
    emu.uc.mem_write(MODEL, b'\0' * 0xa0)
    for k in row_a:
        emu.w8(MODEL + 0x37 + k, 5)
    emu.w8(SERIAL_PATH + 1, split)
    for k in row_b:
        emu.w32(SERIAL_PATH + 0x9ec + 0x14 * k, 0x28f40000 + k)
    calls = []
    emu.stub(0x28d92a98, lambda e: e.setreg('r0', ENGINE_ID))
    emu.stub(0x28e0eb9c, lambda e: calls.append(('lock', e.reg('r0'))))
    emu.stub(0x28e0eba0, lambda e: calls.append(('unlock', e.reg('r0'))))
    emu.stub(0x28e0289c, lambda e: (calls.append(('check', e.reg('r0'), e.reg('r1'))), e.setreg('r0', check)))
    emu.stub(0x28e030bc, lambda e: (calls.append(('move', e.reg('r0'), e.reg('r1'), e.reg('r2'))), e.setreg('r0', 0)))
    emu.stub(0x28df0284, lambda e: (calls.append(('pick', e.reg('r0'), e.reg('r1'))), e.setreg('r0', 0)))
    emu.call(m['mb_added'], ENGINE_ID, ident, 0x1234, 1)
    return calls


@pytest.mark.parametrize('ident, row_b, row_a, there', [
    (12, (1,), (), 2), (12, (1,), (0, 2), 2), (12, (1,), (1,), 1), (12, (1,), (0, 1, 2), 4), (18, (7,), (7,), 1),
    (12, (1,), tuple(range(8)), 11), (11, (0,), tuple(range(8)), 12), (11, (0, 1, 2), tuple(range(8)), 14)])
def test_a_block_added_on_row_b_with_no_split_goes_away_and_back(patched, ident, row_b, row_a, there):
    """To row A's empty cell in its own column, else the first empty one, else (row A full) an empty row-B cell."""
    assert added(patched, ident, row_b, row_a=row_a) == LOCKED + [
        ('check', ENGINE_ID, ident), ('move', ENGINE_ID, ident, there),
        ('check', ENGINE_ID, there), ('move', ENGINE_ID, there, ident), ('pick', ident, 0)] + UNLOCKED


@pytest.mark.parametrize('ident, row_b, split', [(12, (1,), 1), (12, (1,), 2), (3, (1,), 0), (12, (), 0), (12, (0,), 0),
                                                 (11, tuple(range(8)), 0), (10, (0,), 0), (19, (0,), 0)])
def test_a_block_added_elsewhere_is_left_alone(patched, ident, row_b, split):
    assert added(patched, ident, row_b, split=split) == []


def test_a_block_added_on_row_b_with_more_blocks_off_is_left_to_stock(patched):
    assert added(patched, 12, (1,), row_a=(), on=0) == [], 'one block a column: stock'


def test_a_failed_check_stops_the_round_trip(patched):
    assert added(patched, 12, (1,), check=-1) == LOCKED + [('check', ENGINE_ID, 12)] + UNLOCKED


R = dict(init=0x28e24988, layer=0x28e24a18, color=0x28e24b98, pos=0x28e24af0, size=0x28e24b28, show=0x28e24b00,
         erase=0x28e24b40, draw=0x28e24b58)
Z_HIDDEN = [0x290, 0x40c, 0x2b4, 0x430]


def z(patched, bound, split, ready=0, home=False):
    e0, m = patched
    emu = fresh(e0, m)
    emu.uc.mem_write(MODEL, b'\0' * 0xa0)
    emu.w8(MODEL + 0x23, split)
    emu.w8(m['bound'], bound)
    emu.w32(m['home_z_ready' if home else 'z_ready'], ready)
    state, order = {}, []

    def rec(kind, name):
        def f(e):
            w = e.reg('r0')
            order.append((kind, name, w))
            st = state.setdefault(w, {})
            if name in ('pos', 'size'):
                st[name] = (e.reg('r1'), e.reg('r2'))
            elif name in ('show', 'set', 'layer', 'color'):
                st[name] = e.reg('r1')
        return f
    for name, fn in W.items():
        emu.stub(fn, rec('img', name))
    for name, fn in R.items():
        emu.stub(fn, rec('rect', name))
    emu.stub(0x28e24970, lambda e: None)
    emu.stub(0x28e24ae8, lambda e: None)
    emu.stub(0x28df0280, lambda e: e.setreg('r0', 0))
    emu.call(m['mb_home_rows'] if home else m['mb_rows'], TOP_VIEW if home else EDIT_TOP)
    base = m['home_z_lines' if home else 'z_lines']
    lines = [state.get(base + 0x1c * k, {}) for k in range(3)]
    return emu, m, state, order, lines


def test_a_serial_preset_is_drawn_as_one_chain(patched):
    emu, m, state, order, lines = z(patched, 1, 1)
    assert [ln['show'] for ln in lines] == [1, 1, 1]
    assert [(ln['pos'], ln['size']) for ln in lines] == [((299, 0xb6), (2, 0x12)), ((22, 0xa6), (279, 2)),
                                                          ((22, 0xa6), (2, 0x12))], 'right turn, back, left turn'
    assert all(ln['layer'] == 6 and ln['color'] == 0x666666 for ln in lines)
    for k in range(3):                                  # placed before sized: no damage from (0, 0)
        mine = [n for kind, n, w in order if w == m['z_lines'] + 0x1c * k and n in ('pos', 'size')]
        assert mine == ['pos', 'size']
    assert all(state[EDIT_TOP + off]['show'] == 0 for off in Z_HIDDEN), 'the Split and the Merge hidden'
    assert state[EDIT_TOP + 0x224] == {'pos': (22, 0x96), 'size': (0x136 - 22, 2)}, 'row B line on to the Output'
    assert state[EDIT_TOP + 0x34c] == {'pos': (0x136, 0x95)}, 'the Output on row B'
    assert emu.r32(m['z_ready']) == 1


@pytest.mark.parametrize('bound, split', [(0, 1), (1, 0), (0, 0)])
def test_other_presets_keep_stocks_lines(patched, bound, split):
    emu, m, state, order, lines = z(patched, bound, split, ready=1)
    assert [ln.get('show') for ln in lines] == [0, 0, 0]
    assert all(EDIT_TOP + off not in state for off in Z_HIDDEN + [0x224, 0x34c])
    assert not any(n == 'init' and m['z_lines'] <= w < m['z_lines'] + 3 * 0x1c for kind, n, w in order if kind == 'rect')


@pytest.mark.parametrize('which', ['erase', 'draw'])
@pytest.mark.parametrize('ready', [0, 1])
def test_the_chains_lines_are_painted_with_the_edit_view(patched, which, ready):
    e0, m = patched
    emu = fresh(e0, m)
    emu.w32(m['rows_ready'], 0)
    emu.w32(m['z_ready'], ready)
    calls = []
    emu.stub(R[which], lambda e: calls.append((e.reg('r0'), e.reg('r1'), e.reg('r2'))))
    emu.stub(0x28e24970, lambda e: calls.append('lock'))
    emu.stub(0x28e24ae8, lambda e: calls.append('unlock'))
    fb = 0x28d1ce98
    emu.call(m['mb_rows_' + which], fb, EDIT_TOP)
    if ready:
        assert calls == held(which, ['lock'] + [(fb, fb, m['z_lines'] + 0x1c * k) for k in range(3)] + ['unlock'])
    else:
        assert calls == held(which, [])


def test_the_home_view_draws_a_serial_preset_as_one_chain(patched):
    emu, m, state, order, lines = z(patched, 1, 1, home=True)
    assert [ln['show'] for ln in lines] == [1, 1, 1]
    assert [(ln['pos'], ln['size']) for ln in lines] == [((247, 0x94), (1, 8)), ((80, 0x8d), (168, 1)),
                                                          ((80, 0x8d), (1, 8))]
    assert all(state[TOP_VIEW + off]['show'] == 0 for off in (0x420, 0x59c, 0x444, 0x5c0))
    assert state[TOP_VIEW + 0x3b4] == {'pos': (80, 0x86), 'size': (0xf8 - 80, 1)}
    assert state[TOP_VIEW + 0x4dc] == {'pos': (0xf8, 0x85)}
    assert emu.r32(m['home_z_ready']) == 1 and emu.r32(m['z_ready']) == 0


@pytest.mark.parametrize('bound, split', [(0, 1), (1, 0)])
def test_the_home_view_keeps_stocks_lines_otherwise(patched, bound, split):
    emu, m, state, order, lines = z(patched, bound, split, ready=1, home=True)
    assert [ln.get('show') for ln in lines] == [0, 0, 0]
    assert all(TOP_VIEW + off not in state for off in (0x420, 0x59c, 0x444, 0x5c0, 0x3b4, 0x4dc))


@pytest.mark.parametrize('which', ['erase', 'draw'])
@pytest.mark.parametrize('hidden', [0, 1])
def test_the_home_views_chain_is_painted_with_its_slots(patched, which, hidden):
    e0, m = patched
    emu = fresh(e0, m)
    emu.w32(m['home_ready'], 0)
    emu.w32(m['home_z_ready'], 1)
    emu.w8(TOP_VIEW + 9, hidden)
    calls = []
    emu.stub(R[which], lambda e: calls.append((e.reg('r0'), e.reg('r1'), e.reg('r2'))))
    emu.stub(0x28e24970, lambda e: calls.append('lock'))
    emu.stub(0x28e24ae8, lambda e: calls.append('unlock'))
    fb = 0x28d1ce98
    emu.call(m['mb_home_' + which], fb, TOP_VIEW)
    if hidden:
        assert calls == held(which, [])
    else:
        assert calls == held(which, ['lock'] + [(fb, fb, m['home_z_lines'] + 0x1c * k) for k in range(3)] + ['unlock'])


@pytest.mark.parametrize('home, hidden', [(False, 0), (True, 0), (True, 1)])
def test_the_widget_lock_is_held_from_our_erase_to_our_draw(patched, home, hidden):
    """A layout on the UI task between our erase and our draw would hide one of ours, and the draw would clear its dirty mark
    with its picture still on the screen: the lock is held through stock's paint, as stock holds it through its own."""
    e0, m = patched
    emu = fresh(e0, m)
    for ready in ('rows_ready', 'z_ready', 'home_ready', 'home_z_ready'):
        emu.w32(m[ready], 1)
    emu.w8(TOP_VIEW + 9, hidden)
    depth, seen = [0], []

    def unlock(e):
        depth[0] -= 1
        assert depth[0] >= 0

    emu.stub(0x28e24970, lambda e: depth.__setitem__(0, depth[0] + 1))
    emu.stub(0x28e24ae8, unlock)
    for fn in (W['erase'], W['draw'], R['erase'], R['draw']):
        emu.stub(fn, lambda e: seen.append(depth[0]))
    view, name = (TOP_VIEW, 'mb_home_') if home else (EDIT_TOP, 'mb_rows_')
    emu.call(m[name + 'erase'], 0x28d1ce98, view)
    assert depth[0] == 1, 'held while stock paints'
    emu.call(m[name + 'draw'], 0x28d1ce98, view)
    assert depth[0] == 0
    assert seen == ([] if hidden else [2] * 2 * (8 + 3))


DSP_BASE = 0x28f50000                   # a stand-in dsp_meter: number() at +0, cost_of() at +0x10, read_settings() at +0x20


@pytest.fixture(scope='module')
def with_dsp(stock):
    p = pm.Patch(stock, [more_blocks], {'more_blocks.enabled': MORE_BLOCKS_ID})
    p.owner = 'more_blocks'
    p.modules[more_blocks.DSP_METER] = pm.Module(DSP_BASE, {'number': 0, 'cost_of': 0x10, 'read_settings': 0x20})
    more_blocks.apply(p)
    p.finish_chains()
    return p.entry0(), p.modules[more_blocks.MODULE]


def numbers(built, columns, flags=0, model=0x28f60000):
    """columns: {k: (shown, picture, row B's category)} for our widget k; returns the calls after mb_rows_draw gives back the
    widget lock mb_rows_erase took, which comes first: the numbers take the model's lock outside it."""
    e0, m = built
    emu = fresh(e0, m)
    emu.uc.mem_write(MODEL, b'\0' * 0xa0)
    emu.w32(0x28449e78, model)
    emu.w32(m['rows_ready'], 0)
    emu.w32(m['z_ready'], 0)
    for k, (shown, pic, cb) in columns.items():
        w = m['row_widgets'] + 0x24 * k
        emu.w32(w, pic)
        emu.w8(w + 0x1d, shown)
        emu.w8(MODEL + 0x3f + k, cb)
    calls = []
    emu.stub(DSP_BASE, lambda e: calls.append(('number', e.reg('r0'), e.reg('r1'), e.reg('r4'))))
    emu.stub(DSP_BASE + 0x10, lambda e: (calls.append(('cost', e.reg('r0'), e.reg('r7'))),
                                         e.setreg('r0', 1000 * (e.reg('r0') + 1) + 49)))
    emu.stub(DSP_BASE + 0x20, lambda e: (calls.append('settings'), e.setreg('r0', flags), e.setreg('r1', 0)))
    emu.stub(0x28e07844, lambda e: calls.append(('model_lock', e.reg('r0'))))
    emu.stub(0x28e0785c, lambda e: calls.append(('model_unlock', e.reg('r0'))))
    emu.stub(0x28e24970, lambda e: calls.append('lock'))
    emu.stub(0x28e24ae8, lambda e: calls.append('unlock'))
    fb = 0x28d1ce98
    emu.call(m['mb_rows_draw'], fb, EDIT_TOP)
    assert calls[0] == 'unlock'
    return calls[1:], fb, m


def test_the_row_a_blocks_get_dsp_meters_numbers(with_dsp):
    cols = {0: (1, 0x21, 7), 1: (1, 0x67, 0), 2: (0, 0x21, 7), 3: (1, 0x21, 0), 5: (1, 0x30, 4)}
    calls, fb, m = numbers(with_dsp, cols)
    w = [m['row_widgets'] + 0x24 * k for k in range(8)]
    assert calls == [('model_lock', 0), ('cost', 0, 0x28f60000), ('cost', 5, 0x28f60000), ('model_unlock', 0), 'settings',
                     'lock', ('number', w[0], 10, fb), ('number', w[5], 60, fb), 'unlock'], \
        'shown row-A blocks only (not the cursor, a hidden widget, or with row B empty), costed under the model lock'


def test_the_numbers_follow_dsp_meters_settings(with_dsp):
    calls, _, _ = numbers(with_dsp, {0: (1, 0x21, 7)}, flags=1)
    assert 'lock' not in calls and not any(c[0] == 'number' for c in calls if isinstance(c, tuple)), 'Edit Blocks Off'
    calls, _, _ = numbers(with_dsp, {0: (1, 0x21, 7)}, model=0)
    assert calls == [], 'no DSP model yet'


def test_no_numbers_without_the_dsp_meter(patched):
    calls, _, _ = numbers(patched, {0: (1, 0x21, 7)})
    assert calls == []


@pytest.mark.parametrize('home', [False, True])
def test_every_draw_draws_ours_again(patched, home):
    """Stock's erase of a widget it moves or hides can blank ours: each draw marks all of ours dirty first."""
    e0, m = patched
    emu = fresh(e0, m)
    nodes = [(m['home_nodes' if home else 'row_nodes'], 8), (m['home_z_nodes' if home else 'z_nodes'], 3)]
    for base, n in nodes:
        for k in range(n):
            emu.w8(base + 0x28 * k + 0x24, 0)
    emu.w8(TOP_VIEW + 9, 0)
    for fn in (0x28e24970, 0x28e24ae8, W['draw'], R['draw']):
        emu.stub(fn, lambda e: None)
    emu.call(m['mb_home_draw' if home else 'mb_rows_draw'], 0x28d1ce98, TOP_VIEW if home else EDIT_TOP)
    assert all(emu.r8(base + 0x28 * k + 0x24) == 1 for base, n in nodes for k in range(n))


DSP_RECORDS = 0x28f70000


def hx_guard(patched, taken, bound=0, model=DSP_RECORDS):
    """taken: the DSP model's record indices that hold a block (A k at k, B k at 8 + k)."""
    e0, m = patched
    emu = fresh(e0, m)
    emu.w32(0x28449e78, model)
    for i in range(16):
        emu.w32(DSP_RECORDS + 0x54 * i + 0x14, (3 + i) if i in taken else 0xff)
    emu.w8(m['bound'], bound)
    calls = []
    emu.stub(0x28e07844, lambda e: calls.append('lock'))
    emu.stub(0x28e0785c, lambda e: calls.append('unlock'))
    return emu, m, calls


@pytest.mark.parametrize('taken, bound, refused', [
    (range(8), 0, False), (range(16), 0, True), (list(range(8)) + [8], 0, True), ([0, 8, 1, 9], 0, True),
    ([0, 1, 8], 0, True), ([0, 1, 2, 3, 12, 13, 14, 15], 0, False), ([0, 1, 2, 3, 12, 13, 14, 15], 1, True),
    ([0], 1, False), ((), 1, False), ((), 0, False), ([0, 1, 2, 3, 12, 13, 14, 15], 2, True), ([0], 2, False)])
def test_hx_edits_whole_preset_write_is_refused_when_it_would_drop_row_b(patched, taken, bound, refused):
    """Refused while row B holds a block and a column holds two (A1 + A2 + B1 would lose B1) or the preset is serial (bound):
    HX Edit shows one block a column and no serial flag. A single-row or a parallel preset with one block a column loads."""
    emu, m, calls = hx_guard(patched, set(taken), bound)
    loaded = []
    emu.stub(0x28df03a8, lambda e: (loaded.append((e.reg('r0'), e.reg('r1'))), e.setreg('r0', 0)))
    emu.stop_at(more_blocks.HX_LOAD_CALL + 4)
    emu.call(more_blocks.HX_LOAD_CALL - 4, regs={'r7': 0x28225170, 'r3': 0x1234})     # mov r1, r3; mov r0, r7; bl
    assert emu.stopped == more_blocks.HX_LOAD_CALL + 4
    if refused:
        assert loaded == [] and emu.reg('r0') == 0xfffffed0
    else:
        assert loaded == [(0x28225170, 0x1234)] and emu.reg('r0') == 0
    assert calls.count('lock') == calls.count('unlock')


# ---- a whole-preset write that carries the second row itself: it loads, where HX Edit's copy is refused

BLOB = 0x28e80000 + 1               # nothing of the image is there; odd, as nothing says where the blob starts
BOTH_ROWS, SPREAD = set(range(16)), {0, 1, 2, 3, 12, 13, 14, 15}      # the unit's cells (A k at k, B k at 8 + k)


def mp(v):
    """v in MessagePack, as the unit writes it (an array of 16 or more: 0xdc)."""
    if v is None or isinstance(v, bool):
        return {None: b'\xc0', False: b'\xc2', True: b'\xc3'}[v]
    if isinstance(v, float):
        return b'\xca' + struct.pack('>f', v)
    if isinstance(v, int):
        return bytes([v & 0xff]) if -32 <= v < 128 else b'\xcc' + bytes([v]) if 0 <= v < 256 else b'\xd1' + struct.pack('>h', v)
    if isinstance(v, str):
        b = v.encode()
        return bytes([0xa0 | len(b)]) + b if len(b) < 32 else b'\xd9' + bytes([len(b)]) + b
    if isinstance(v, bytes):
        return v                                            # MessagePack already
    n = len(v)
    if isinstance(v, dict):
        return (bytes([0x80 | n]) if n < 16 else b'\xde' + struct.pack('>H', n)) + b''.join(mp(k) + mp(x) for k, x in v.items())
    return (bytes([0x90 | n]) if n < 16 else b'\xdc' + struct.pack('>H', n)) + b''.join(map(mp, v))


def grid(taken, looper=None):
    """The 20 cells {type, body}, a block at each of taken (A k at k, B k at 8 + k); looper: the one of type 7."""
    cells = [{0x13: 8, 0x14: None} for _ in range(20)]
    for at, kind in ((0, 0), (9, 1), (10, 2), (19, 3)):       # the Input, the Output, the Split, the Merge
        cells[at] = {0x13: kind, 0x14: {9: True, 0xb: [1.0, -300]}}
    for k in taken:
        cells[k + 1 if k < 8 else k + 3] = {0x13: 7 if k == looper else 6, 0x14: {
            0x18: {0x17: False, 0x19: 141, 0x1a: -1}, 9: 1, 0xa: True, 0xb: {2: 3, 3: 3, 4: [0.5, 200, True]}, 0xc: {2: 0, 3: 0, 4: []}}}
    return cells


def blob(taken=(), routing=0, looper=None, blocks=None, after=b''):
    """A preset as the unit hands it over (0x16) and takes it (0x15). blocks: the blocks section instead, in MessagePack."""
    sections = {7: {0: 'x' * 40, 1: 5}, 0: blocks or {0x15: routing, 0x16: grid(taken, looper)}, 1: [1, 2], 3: {}, 4: {}, 2: {}, 5: {}, 6: {}, 10: {}}
    body, at = bytes([0x80 | len(sections)]), {}
    for k, v in sections.items():
        at[k] = 61 + len(body)
        body += mp(k) + mp(v) + (after if k == 0 else b'')
    end = 61 + len(body)
    return b'\xa9l6-helix\0\xda\0\x30' + struct.pack('<12I', 61, *(at[k] for k in (0, 1, 3, 4, 2, 5, 6, 7, 10)), end, end) + body


class Writes:
    """0x15's load of blobs, from its call site, while the unit's preset has blocks at taken and row B bound for bound."""

    def __init__(self, patched, taken=BOTH_ROWS, bound=0):
        self.emu, self.m, self.calls = hx_guard(patched, taken, bound)
        self.loaded, self.outside, self.span = [], [], (0, 0)
        self.emu.stub(0x28df03a8, lambda e: (self.loaded.append((e.reg('r0'), e.reg('r1'))), e.setreg('r0', 0)))
        self.emu.stop_at(more_blocks.HX_LOAD_CALL + 4)
        self.emu.uc.hook_add(unicorn.UC_HOOK_MEM_READ, self.read, begin=BLOB - 0x1000, end=BLOB + 0x20000)
        self.emu.uc.hook_add(unicorn.UC_HOOK_MEM_WRITE, self.write)

    def read(self, uc, access, addr, size, value, data):
        if not self.span[0] <= addr <= addr + size <= self.span[1]:
            self.outside.append(('read', hex(addr), size))

    def write(self, uc, access, addr, size, value, data):
        if not STACK - 0x100 <= addr < STACK:
            self.outside.append(('write', hex(addr), size))

    def __call__(self, data, length=None):
        """Whether the preset loads; nothing outside the blob's length is read and nothing but the stack is written."""
        self.emu.uc.mem_write(BLOB, data)
        length = len(data) if length is None else length
        self.span = BLOB, BLOB + length
        self.loaded.clear()
        self.emu.call(more_blocks.HX_LOAD_CALL - 4, regs={'r7': BLOB, 'r3': length, 'r4': 0x44, 'r5': 0x55, 'r6': 0x66, 'r8': 0x88, 'r11': 0xbb})
        assert self.emu.stopped == more_blocks.HX_LOAD_CALL + 4, 'it returns'
        assert self.outside == []
        assert [self.emu.reg(r) for r in ('sp', 'r4', 'r5', 'r6', 'r7', 'r8', 'r11')] == [STACK, 0x44, 0x55, 0x66, BLOB, 0x88, 0xbb]
        assert self.emu.reg('r0') == (0 if self.loaded else 0xfffffed0)
        assert self.loaded in ([], [(BLOB, length)])
        return bool(self.loaded)


STATES = [(BOTH_ROWS, 0), ({0, 8}, 0), (SPREAD, 1), (SPREAD, 2)]        # the unit's presets HX Edit's copy would drop row B of


@pytest.mark.parametrize('unit, bound', STATES)
@pytest.mark.parametrize('taken, routing', [
    (range(8), 0), ((), 0), (SPREAD, 0), (SPREAD, 3), ({9}, 0), ({0, 1, 2, 11}, 4)])
def test_a_write_with_one_block_a_column_and_no_flag_is_still_refused(patched, unit, bound, taken, routing):
    """HX Edit's copy of the unit's preset. The same bytes come from an editor that knows both rows once it takes out one block of
    the last pair in a column: refused too, the limit."""
    assert not Writes(patched, unit, bound)(blob(taken, routing))


@pytest.mark.parametrize('unit, bound', STATES)
@pytest.mark.parametrize('taken, routing, looper', [
    *[(range(n), 0, None) for n in range(9, 17)],           # 9 to 16 blocks
    ({0, 8}, 0, None), ({7, 15}, 0, None), ({0, 1, 2, 3, 4, 5, 6, 14}, 2, None),        # 8 or fewer, two in a column
    ({3, 11}, 0, 11), ({3, 11}, 0, 3),                      # one of the two a looper
    (SPREAD, 0x10, None), ({0}, 0x11, None), (range(16), 0x13, None),                   # serial
    (SPREAD, 0x21, None), (range(16), 0x23, None)])         # tail
def test_a_write_that_carries_the_second_row_loads(patched, unit, bound, taken, routing, looper):
    writes = Writes(patched, unit, bound)
    assert writes(blob(taken, routing, looper))
    assert writes.calls.count('lock') == writes.calls.count('unlock')


@pytest.mark.parametrize('unit, bound', [(range(8), 0), (SPREAD, 0), ({0}, 1), ((), 0)])
def test_a_write_over_an_ordinary_preset_is_not_looked_at(patched, unit, bound):
    writes = Writes(patched, set(unit), bound)
    writes.emu.uc.hook_add(unicorn.UC_HOOK_MEM_READ, lambda *a: writes.outside.append('the blob read'), begin=BLOB, end=BLOB + 0x4000)
    assert writes(blob(range(8))) and writes(blob(range(16))) and writes(b'\0' * 70)


def test_a_blob_cut_short_is_refused_at_every_length(patched):
    writes, whole = Writes(patched), blob(range(16), 0x10)
    assert writes(whole)
    assert [n for n in range(len(whole)) if writes(whole, n)] == []


def test_the_flag_or_the_grid_alone_in_a_broken_section_is_not_enough(patched):
    writes, cells = Writes(patched), mp(grid(range(16)))
    ok = lambda blocks, **kw: writes(blob(blocks=blocks, **kw))      # noqa: E731
    assert ok(b'\x82\x15\x10\x16' + cells) and ok(b'\x82\x16' + cells + b'\x15\0') and ok(b'\xde\0\x02\x15\xcc\x10\x16' + cells)
    assert ok(b'\x83\x15\0\x01\xda\x01\0' + b'q' * 256 + b'\x16' + cells), 'a key it does not know is passed over'
    for bad in (b'\x80', b'\xc0', b'\x91\x10', b'\x81\x15', b'\x82\x15\x10', b'\x83\x15\x10\x16' + cells,     # no map, or not all of it
                b'\x81\x15\x10\x16' + cells,                                    # more than its map says
                b'\x82\x15\xcd\0\x10\x16' + cells, b'\x82\x15\xc0\x16' + cells,  # a routing byte that is not one
                b'\x82\x15\x10\x16\xc0', b'\x82\x15\0\x16' + mp(grid(range(16))[:15]), b'\x82\x15\0\x16' + mp(grid(range(16)) + [None]),
                b'\x82\x15\0\x16\xdc\xff\xff' + cells[3:], b'\x82\x15\0\x16\xdd\0\0\0\x14' + cells[3:],     # a grid of another size
                b'\x83\x15\x10\x01\xc1\x16' + cells, b'\x83\x15\x10\x01\xdf\xff\xff\xff\xff\x16' + cells,   # heads no preset has
                b'\x83\x15\x10\x01\xdb\xff\xff\xff\xff\x16' + cells, b'\x83\x15\x10\x01\xde\xff\xff\x16' + cells,
                b'\x83\x15\x10\x01' + b'\x91' * 3000 + b'\x16' + cells):
        assert not ok(bad), bad[:12].hex()
    assert not ok(b'\x82\x15\x10\x16' + cells, after=b'\0'), 'bytes between the sections'


def test_a_blob_whose_name_or_offsets_are_wrong_is_refused(patched):
    writes, whole = Writes(patched), blob(range(16), 0x10)
    first, second = struct.unpack_from('<II', whole, 17)

    def put(at, word):
        return whole[:at] + struct.pack('<I', word & 0xffffffff) + whole[at + 4:]
    for at in range(13):
        assert not writes(whole[:at] + bytes([whole[at] ^ 1]) + whole[at + 1:])
    for word in range(12):
        for v in (len(whole) + 1, 0x7fffffff, 0x80000000, -1):
            assert not writes(put(13 + 4 * word, v)), (word, v)
    for v in (0, 60, first - 1, first + 1, second, second + 1):
        assert not writes(put(17, v)), v
    for v in (0, 61, first, first + 1, second - 1, second + 1, len(whole)):
        assert not writes(put(21, v)), v


def test_a_damaged_blob_never_leads_past_its_end(patched):
    """Bytes changed at random: whatever the answer, Writes checks each read and write; and a blob taken carries the second row by
    a plain reading of it."""
    import random
    msgpack = pytest.importorskip('msgpack')
    writes, rnd = Writes(patched), random.Random(7)
    wholes, taken = [blob(range(16)), blob({0, 8}), blob(SPREAD, 0x10), blob(range(8))], 0
    for _ in range(3000):
        b = bytearray(rnd.choice(wholes))
        for _ in range(rnd.choice((1, 1, 2, 5))):
            b[rnd.randrange(13, len(b))] = rnd.choice((rnd.randrange(256), 0xda, 0xdc, 0xde, 0xdf, 0xc6, 0xff))
        if not writes(bytes(b)):
            continue
        taken += 1
        a, z = struct.unpack_from('<II', b, 17)
        section = msgpack.unpackb(bytes(b[a + 1:z]), strict_map_key=False, raw=True, object_pairs_hook=lambda pairs: {
            k if isinstance(k, int) else repr(k): v for k, v in pairs})
        cells = [isinstance(c, dict) and c.get(0x13) in (6, 7) and c.get(0x14) is not None for c in section[0x16]]
        assert len(cells) == 20 and (section[0x15] >> 4 in (1, 2) or any(cells[k] and cells[k + 10] for k in range(1, 9)))
    assert taken > 300, 'most bytes are values: many damaged blobs still read as presets'


def test_the_grid_is_read_as_the_stock_decoder_reads_it(patched):
    """0x28dedda8 (section, length, &offset, image), which the load runs: the routing byte is the image's first, a cell's type is at
    + 0x122 p + 1. It says which cells hold a block and which flag is set as the blob was made, so as the check takes them."""
    MEMSET, IMAGE = 0x28e24b78, 0x28e90000
    for taken, routing, looper in ((range(16), 0x13, None), ({0, 8}, 0, 8), (SPREAD, 0x21, None), ((), 0, None)):
        emu = fresh(patched[0])
        emu.stub(MEMSET, lambda e: e.uc.mem_write(e.reg('r0'), bytes([e.reg('r1') & 0xff]) * e.reg('r2')))
        cells = [{**c, 0x14: c[0x14] and {}} for c in grid(taken, looper)]      # no values: the decoder allocates for them
        b = blob(blocks={0x15: routing, 0x16: cells})
        a, z = struct.unpack_from('<II', b, 17)
        emu.uc.mem_write(BLOB, b)
        emu.w32(IMAGE - 4, 1)
        emu.uc.mem_write(IMAGE, b'\0' * 0x16a9)
        emu.call(0x28dedda8, BLOB + a, z - a, IMAGE - 4, IMAGE)
        assert emu.r32(IMAGE - 4) == z - a and emu.r8(IMAGE) == routing
        assert {p for p in range(20) if emu.r8(IMAGE + 0x122 * p + 1) in (6, 7)} == {k + 1 if k < 8 else k + 3 for k in taken}


@pytest.mark.parametrize('to, taken, refused', [(2, {1}, True), (2, {0}, False), (12, {9}, True), (12, {1}, False),
                                                (18, {15}, True), (18, set(), False), (10, set(range(16)), False),
                                                (9, set(range(16)), False)])
def test_hx_edits_move_is_refused_onto_a_taken_cell(patched, to, taken, refused):
    emu, m, calls = hx_guard(patched, taken)
    emu.uc.mem_write(0x28f20000, b'\0' * 0x20)
    emu.w32(0x28f20000 + 0x14, to)
    moved = []
    emu.stub(0x28e030bc, lambda e: (moved.append((e.reg('r0'), e.reg('r1'), e.reg('r2'))), e.setreg('r0', 0)))
    emu.stop_at(more_blocks.HX_MOVE_CALL + 4)
    emu.call(more_blocks.HX_MOVE_CALL - 4, regs={'r0': 0x5a5a, 'r6': 3, 'r4': 0x28f20000})   # ldr r2, [r4, #0x14]; mov r1, r6; bl
    assert emu.stopped == more_blocks.HX_MOVE_CALL + 4
    if refused:
        assert moved == [] and emu.reg('r0') == 0xfffffed0
    else:
        assert moved == [(0x5a5a, 3, to)] and emu.reg('r0') == 0


UI_BUSY, REQ_SETLIST, REQ_PRESET, REQ_FLAG, REQ_EVENT = 0x2812b401, 0x281ccaf8, 0x281ccaf4, 0x281ccb7f, 0x281ccb84


def hx_select(patched, busy=0, done_after=None, setlist=0, preset=117, busy_at=()):
    """HX Edit's 0x14 select of (setlist, preset) from its call site, with the UI task stood in for: it clears the request flag
    at the sleep number done_after (never with None) and sets the busy byte to v at each (sleep number, v) of busy_at. Returns
    the calls, the emulator and r0; an exit records the critical section's state, the setlist, the preset and the flag."""
    e0, m = patched
    emu = fresh(e0, m)
    emu.w8(UI_BUSY, busy)
    emu.w32(REQ_SETLIST, 0x77)
    emu.w32(REQ_PRESET, 0x66)
    emu.w8(REQ_FLAG, 0)
    calls = []

    def sleep(e):
        calls.append(('sleep', e.reg('r0')))
        n = sum(c[0] == 'sleep' for c in calls)
        if done_after is not None and n == done_after:
            e.w8(REQ_FLAG, 0)
        for at, v in busy_at:
            if n == at:
                e.w8(UI_BUSY, v)

    emu.stub(0x28e24a90, lambda e: (calls.append('enter'), e.setreg('r0', 0x5a)))
    emu.stub(0x28e249a8, lambda e: calls.append(('exit', e.reg('r0'), e.r32(REQ_SETLIST), e.r32(REQ_PRESET), e.r8(REQ_FLAG))))
    emu.stub(0x28d96800, lambda e: calls.append(('post', e.reg('r0'), e.r8(REQ_FLAG))))
    emu.stub(0x28e24c58, sleep)
    emu.stub(0x28df02fc, lambda e: calls.append('select on the USB task'))
    emu.stop_at(more_blocks.HX_SELECT_CALL + 4)
    emu.call(more_blocks.HX_SELECT_CALL, regs={'r0': setlist, 'r1': preset})
    assert emu.stopped == more_blocks.HX_SELECT_CALL + 4
    return calls, emu, emu.reg('r0')


def test_hx_edits_select_is_asked_of_the_ui_task_and_waited_for(patched):
    """On the USB task a big stored preset hangs the unit within a minute of power-on: the UI task selects it, as for MIDI."""
    calls, emu, r0 = hx_select(patched, done_after=3, setlist=0, preset=117)
    assert calls == ['enter', ('exit', 0x5a, 0, 117, 0), ('post', REQ_EVENT, 1)] + [('sleep', 10000)] * 3, \
        'written under the critical section, the flag set before the post'
    assert r0 == 0 and emu.r8(REQ_FLAG) == 0


def test_hx_edits_select_is_refused_while_the_ui_is_busy(patched):
    """The UI task's 0x28d9ae88 skips a request while the busy byte is set and is not posted again: asked, it would be made late."""
    calls, emu, r0 = hx_select(patched, busy=1, done_after=1)
    assert calls == [] and r0 == 0xfffffed0
    assert (emu.r32(REQ_SETLIST), emu.r32(REQ_PRESET), emu.r8(REQ_FLAG)) == (0x77, 0x66, 0), 'nothing asked'


@pytest.mark.parametrize('preset', [126, 127, 0xffffffff])
def test_a_select_past_the_last_preset_is_refused_as_midi_refuses_it(patched, preset):
    calls, emu, r0 = hx_select(patched, preset=preset)
    assert calls == [] and r0 == 0xfffffed0
    assert (emu.r32(REQ_SETLIST), emu.r32(REQ_PRESET), emu.r8(REQ_FLAG)) == (0x77, 0x66, 0), 'nothing asked'


def test_the_last_preset_is_asked_for(patched):
    calls, emu, r0 = hx_select(patched, done_after=1, preset=125)
    assert ('exit', 0x5a, 0, 125, 0) in calls and r0 == 0


@pytest.mark.parametrize('busy_at', [(), ((1, 1), (100, 0))], ids=['never busy', 'busy came and went'])
def test_hx_edits_select_not_done_in_3_s_while_not_busy_is_posted_again_and_answered_0(patched, busy_at):
    """The callback may have skipped it while busy was up (and is not posted again), or the UI task may still be selecting it."""
    calls, emu, r0 = hx_select(patched, busy_at=busy_at)
    assert calls[3:] == [('sleep', 10000)] * 300 + ['enter', ('exit', 0x5a, 0, 117, 1), ('post', REQ_EVENT, 1)]
    assert r0 == 0 and emu.r8(REQ_FLAG) == 1, 'left asked'


def test_hx_edits_select_not_done_in_3_s_while_busy_is_taken_back_and_refused(patched):
    """Busy set after the check: the callback skips it. Taken back with the UI task held off, so it can't be selected after -304."""
    calls, emu, r0 = hx_select(patched, busy_at=((1, 1),))
    assert calls[3:] == [('sleep', 10000)] * 300 + ['enter', ('exit', 0x5a, 0, 117, 0)], 'cleared in the critical section, not posted'
    assert r0 == 0xfffffed0 and emu.r8(REQ_FLAG) == 0


def test_hx_stomp_only():
    assert more_blocks.STOMP_ONLY and not getattr(more_blocks, 'XL_PORTED', False)


@pytest.mark.firmware
def test_xl_builds_leave_it_out():
    """An HX Stomp XL build asked for More Blocks is not refused: it leaves the module out."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    import features
    import setting_ids
    archive = pa.load_l6ia_from_any(path)[0]
    _, enabled = pm.menu_entries(lambda index: pa.get_entry_swapped(archive, index), features.load(),
                                 {'HX_MORE_BLOCKS': '1'}, setting_ids.by_name(), layout=pm.XL_MENU)
    assert 'more_blocks' not in {features.name(m) for m in enabled}


def test_no_dsp_model_no_refusal(patched):
    emu, m, calls = hx_guard(patched, set(range(16)), model=0)
    loaded = []
    emu.stub(0x28df03a8, lambda e: (loaded.append(1), e.setreg('r0', 0)))
    emu.stop_at(more_blocks.HX_LOAD_CALL + 4)
    emu.call(more_blocks.HX_LOAD_CALL - 4, regs={'r7': 0x28225170, 'r3': 0x10})
    assert loaded == [1]


# A tail preset (the routing byte's high nibble 2): row B's cells from the Merge's column M on run after row A's tail, on
# post.M..7, with M pinned to 4..7 while it lasts.

TABLES = {0: 0x7fc, 1: 0x8a0, 2: 0x9e8, 3: 0x944}  # regions: 0 pre, 1 upper, 2 lower (row B), 3 post
BLOCKS, LOC = 0x28f40000, 0x28f13000


@pytest.mark.parametrize('routing, split, merge, n, want, m_col', [
    (0x21, 1, 1, 5, 2, 4), (0x21, 1, 1, 8, 2, 7), (0x23, 1, 1, 6, 2, 5), (0x21, 1, 1, 4, 0, None), (0x21, 1, 1, 9, 0, None),
    (0x21, 1, 1, 0, 0, None), (0x22, 1, 1, 6, 0, None), (0x24, 1, 1, 6, 0, None), (0x20, 1, 1, 6, 0, None),
    (0x21, 0, 1, 6, 0, None), (0x21, 1, 0, 6, 0, None), (0x31, 1, 1, 6, 0, None), (0x11, 1, 1, 6, 1, None)])
def test_load_reads_a_tail_preset(patched, routing, split, merge, n, want, m_col):
    """Tail only with the Split and the Merge on, the Merge up (state 1 or 3) and its position word N = M + 1 at 5..8."""
    e0, m = patched
    emu = fresh(e0, m)
    image = 0x28f20000
    emu.w8(image, routing)
    emu.w8(image + 0xc76, split)
    emu.w8(image + 0x16a8, merge)
    emu.w32(image + 0x161a, n)
    emu.w8(m['tail_m'], 0x55)
    emu.call(m['mb_load'], 0, 0, image)
    assert emu.r8(m['serial']) == want
    assert emu.r8(m['tail_m']) == (m_col if m_col is not None else 0x55)
    assert emu.r8(m['loading']) == 1
    emu.call(m['mb_loaded'], 0, 0, image)
    assert emu.r8(m['loading']) == 0


def row_b_tables(emu, m, bound_rows):
    lower = [(0x100 + k, 0x200 + k) for k in range(8)]
    post = [(0x300 + k, 0x400 + k) for k in range(8)]
    for k in range(8):
        emu.w32(m['lower_set'] + 8 * k, lower[k][0])
        emu.w32(m['lower_set'] + 8 * k + 4, lower[k][1])
        emu.w32(PATH + 0x944 + 0x14 * k, post[k][0])
        emu.w32(PATH + 0x950 + 0x14 * k, post[k][1])
        emu.w32(PATH + 0x9e8 + 0x14 * k, bound_rows[k][0] if bound_rows else 0xdead)
        emu.w32(PATH + 0x9f4 + 0x14 * k, bound_rows[k][1] if bound_rows else 0xdead)
    return lower, post


@pytest.mark.parametrize('m_col', [4, 5, 6, 7])
def test_clear_binds_a_tail_presets_row_b(patched, m_col):
    e0, m = patched
    emu = fresh(e0, m)
    lower, post = row_b_tables(emu, m, None)
    emu.w8(m['serial'], 2)
    emu.w8(m['tail_m'], m_col)
    emu.w8(m['want_ok'], 1)
    emu.stub(0x28dfcee4, lambda e: e.setreg('r0', 0))
    emu.stub(0x28df48ac, lambda e: e.setreg('r0', 0))
    assert emu.call(CLEAR, CTX, PATH, 1) == 0
    assert tables(emu) == [post[k] if k >= m_col else lower[k] for k in range(8)], 'the tail on post.M..7, the span on lower'
    assert emu.r8(m['bound']) == 2 and emu.r8(m['want_ok']) == 0
    assert emu.r8(PATH + 0x69c) == 2 and emu.r8(PATH + 0x7f4) == 2


@pytest.mark.parametrize('was, now, k, moved', [(2, 0, 6, True), (2, 0, 3, False), (0, 2, 6, True), (1, 2, 3, True),
                                                (1, 2, 6, False), (2, 2, 6, False), (2, 1, 3, True)])
def test_a_kept_looper_moves_with_a_tail_presets_binding(patched, was, now, k, moved):
    """M 5: the looper's slot k is rewired, its old disable to 1 first, only where the slot's binding changes."""
    e0, m = patched
    emu = fresh(e0, m)
    lower = [(0x100 + i, 0x200 + i) for i in range(8)]
    post = [(0x300 + i, 0x400 + i) for i in range(8)]

    def bound_for(mode, i):
        return post[i] if mode == 1 or (mode == 2 and i >= 5) else lower[i]
    row_b_tables(emu, m, [bound_for(was, i) for i in range(8)])
    root_p, root_q, looper = 0x28f30000, 0x28f30100, 0x28f31000
    for i in range(8):
        emu.w32(PATH + 0x9f0 + 0x14 * i, root_p)
    emu.w32(root_p, root_q)
    emu.w32(root_q + 0xac8, 0x777)
    slot = PATH + 0x9e8 + 0x14 * k
    emu.w32(slot + 4, looper)
    emu.w32(looper + 0x30, 0xd5)
    emu.w8(m['serial'], now)
    emu.w8(m['tail_m'], 5)
    calls = []
    emu.stub(0x28df35e8, lambda e: calls.append(('send', e.reg('r2'), e.r32(e.reg('r3') + 4))))
    emu.stub(0x28df35e0, lambda e: calls.append(('attach', e.reg('r1'), e.reg('r2'))))
    emu.stub(0x28dfcee4, lambda e: e.setreg('r0', 0))
    emu.stub(0x28df48ac, lambda e: e.setreg('r0', 0))
    assert emu.call(CLEAR, CTX, PATH, 0) == 0
    assert tables(emu) == [bound_for(now, i) for i in range(8)]
    old, new = bound_for(was, k), bound_for(now, k)
    assert calls == ([('send', old[1], 1), ('attach', new[0], 0xd5), ('send', new[1], 0)] if moved else [])


def engine_preset(emu, m, s, m_col, blocks, bound=2, loading=0):
    """The fake path with the Split before column s and the Merge before column m_col, blocks {(region, index): n} on its
    tables, and the stock calls the move engine makes beyond the path stubbed."""
    emu.uc.mem_write(PATH, b'\0' * 0x6600)
    emu.w8(PATH + 0x64ac, 1)
    emu.w8(PATH + 0xac4, 5)
    emu.w8(m['bound'], bound)
    emu.w8(m['serial'], bound)
    emu.w8(m['tail_m'], m_col)
    emu.w8(m['loading'], loading)
    emu.w8(PATH + 1, 1)
    emu.w32(PATH + 0xab8, s)
    emu.w32(PATH + 0xabc, 8 - m_col)
    emu.w32(PATH + 0xac0, m_col - s)
    emu.w32(PATH + 0xac8, 0x777)
    for region, base in TABLES.items():
        emu.w32(PATH + base - 4, PATH)
        for i in range(8):
            a = PATH + base + 0x14 * i
            emu.w32(a, 0x1000 * (region + 1) + i)
            emu.w32(a + 8, PATH + base - 4)
            emu.w32(a + 0xc, 0x2000 * (region + 1) + i)
    for (region, i), n in blocks.items():
        b, a = BLOCKS + 0x1000 * n, PATH + TABLES[region] + 0x14 * i
        emu.uc.mem_write(b, b'\0' * 0x1000)
        emu.w32(b + 0x24, 2)
        emu.w32(b + 0x30, 0xb000 + n)
        emu.w32(b + 0x9f0, a)
        emu.w32(a + 4, b)
        emu.w32(a + 0x10, 6)


def engine_emu(patched):
    e0, m = patched
    emu = fresh(e0, m)
    for fn in (0x28df35e8, 0x28df35e0, 0x28e006cc, 0x28df367c):  # sends, attaches, the path's state message, a swap's refresh
        emu.stub(fn, lambda e: e.setreg('r0', 0))
    emu.stub(0x28e24c58, lambda e: None)
    for k in range(8):
        emu.w32(m['lower_set'] + 8 * k, 0x3000 + k)
        emu.w32(m['lower_set'] + 8 * k + 4, 0x6000 + k)
    return emu, m


def engine_layout(emu):
    return {(r, i): (emu.r32(PATH + base + 0x14 * i + 4) - BLOCKS) // 0x1000
            for r, base in TABLES.items() for i in range(8) if emu.r32(PATH + base + 0x14 * i + 4)}


def engine_move(emu, m, s, m_col, blocks, src, op, **kw):
    engine_preset(emu, m, s, m_col, blocks, **kw)
    emu.w8(LOC, 0)
    emu.w8(LOC + 1, src[0])
    emu.w32(LOC + 4, src[1])
    emu.w32(STACK, op)
    r = emu.call(more_blocks.ENGINE_FN, CTX, LOC, PATH, BLOCKS + 0x1000 * blocks[src])
    return (r - (1 << 32) if r & 0x80000000 else r), (emu.r32(PATH + 0xab8), 8 - emu.r32(PATH + 0xabc)), engine_layout(emu)


SPAN_FULL = {(1, 0): 1, (1, 1): 2, (1, 2): 3, (1, 3): 4}
TAIL_FULL = {(3, 0): 5, (3, 1): 6, (3, 2): 7, (3, 3): 8}


@pytest.mark.parametrize('blocks, src, op, kw, refused, after', [
    ({**SPAN_FULL, (3, 0): 5, (2, 1): 10}, (1, 3), 1, {}, True, None),                     # right across onto a taken cell
    ({(1, 3): 4, (2, 1): 10}, (1, 3), 1, {}, False, {(3, 0): 4, (2, 1): 10}),              # right across onto an empty cell
    ({(1, 3): 4, (3, 0): 5, (2, 1): 10}, (3, 0), 0, {}, True, None),                        # left across onto a taken cell
    ({(3, 0): 5, (2, 1): 10}, (3, 0), 0, {}, False, {(1, 3): 5, (2, 1): 10}),              # left across onto an empty cell
    ({**TAIL_FULL, (2, 5): 14}, (2, 5), 2, {}, True, None),                                 # B6 up into a full tail
    ({(3, 1): 6, (2, 5): 14, (2, 1): 10}, (2, 5), 2, {}, False, None),                      # B6 up onto A6, room in the tail
    ({**SPAN_FULL, (2, 1): 10, (2, 6): 15}, (2, 1), 2, {}, True, None),                     # B2 up into a full span
    ({**SPAN_FULL, (3, 0): 5, (2, 1): 10}, (1, 3), 1, {'loading': 1}, False, None),        # the load's own moves: stock's
    ({**SPAN_FULL, (3, 0): 5, (2, 1): 10}, (1, 3), 1, {'bound': 0}, False, None),          # a parallel preset: stock's
])
def test_the_move_engine_keeps_a_tail_presets_merge(patched, blocks, src, op, kw, refused, after):
    """S 0, M 4. Refused (-4, nothing moved) only where stock would move the Merge or push it; else stock moves the block."""
    emu, m = engine_emu(patched)
    r, sm, lay = engine_move(emu, m, 0, 4, blocks, src, op, **kw)
    if refused:
        assert r == -4 and sm == (0, 4) and lay == blocks
    else:
        assert r == 0 and lay != blocks
        if kw:
            assert sm != (0, 4), 'stock moves the Merge here'
        else:
            assert sm == (0, 4)
    if after is not None:
        assert lay == after


def test_the_move_engine_never_moves_a_tail_presets_merge(patched):
    """Random layouts, every move: in a tail preset S may change but M only goes with row B emptied (the Split removed,
    the preset parallel again)."""
    import random
    emu, m = engine_emu(patched)
    runs = refused = 0
    for s, m_col in ((0, 4), (1, 5), (2, 6), (0, 7), (3, 5)):
        cells = ([(0, i) for i in range(s)] + [(1, i) for i in range(m_col - s)] + [(3, i) for i in range(8 - m_col)] +
                 [(2, c) for c in range(8)])
        for seed in range(6):
            rnd = random.Random(seed * 31 + s * 7 + m_col)
            blocks = {c: k + 1 for k, c in enumerate(cells) if rnd.random() < 0.6}
            if not any(c[0] == 2 for c in blocks):
                blocks[(2, rnd.randrange(8))] = 30
            for src in list(blocks):
                for op in range(4):
                    r, sm, lay = engine_move(emu, m, s, m_col, blocks, src, op)
                    runs += 1
                    refused += r == -4 and lay == blocks
                    if any(c[0] == 2 for c in lay):
                        assert sm[1] == m_col, (s, m_col, blocks, src, op, r, sm)
                        assert emu.r8(m['bound']) == 2
                    else:
                        assert emu.r8(m['bound']) == 0 and emu.r8(m['serial']) == 0
    assert runs > 500 and refused > 10


def test_row_b_emptied_by_the_move_engine_ends_a_tail_preset(patched):
    """The last row-B block going up: stock removes the Split, the chain after it makes the preset parallel and binds
    row B to lower.0..7 again."""
    emu, m = engine_emu(patched)
    r, sm, lay = engine_move(emu, m, 0, 5, {(2, 1): 10, (1, 0): 1}, (2, 1), 2)
    assert r == 0 and (2, 1) not in lay and emu.r8(PATH + 1) == 0
    assert emu.r8(m['bound']) == 0 and emu.r8(m['serial']) == 0
    assert tables(emu) == [(0x3000 + k, 0x6000 + k) for k in range(8)]


@pytest.mark.parametrize('bound, split, reset', [(2, 0, True), (2, 1, False), (1, 0, False), (0, 0, False)])
def test_the_split_removal_ends_only_a_tail_preset(patched, bound, split, reset):
    e0, m = patched
    emu = fresh(e0, m)
    tail = [(0x300 + k, 0x400 + k) if k >= 4 else (0x100 + k, 0x200 + k) for k in range(8)]
    lower, _ = row_b_tables(emu, m, tail)
    emu.w8(m['bound'], bound)
    emu.w8(m['serial'], bound)
    emu.w8(m['tail_m'], 4)
    emu.w8(PATH + 1, split)
    emu.call(m['mb_split_gone'], CTX, PATH)
    assert (emu.r8(m['bound']), emu.r8(m['serial'])) == ((0, 0) if reset else (bound, bound))
    assert tables(emu) == (lower if reset else tail)


@pytest.mark.parametrize('loading, idx, kind, position, passed', [
    (0, 0, 6, 5, True), (0, 0, 6, 4, False), (0, 0, 6, 6, False), (0, 0, 6, 8, False), (0, 0, 6, 9, False),
    (0, 0, 6, 0x19, False), (0, 0, 1, 5, False), (0, 0, 8, 0xffffffff, False), (1, 0, 6, 4, True), (1, 0, 6, 9, True),
    (0, 1, 6, 4, True)])
def test_merge_insert_keeps_a_tail_presets_merge(patched, loading, idx, kind, position, passed):
    """M 5: the load's request and another path's pass; any other that would move the Merge or take it down is refused."""
    e0, m = patched
    emu = fresh(e0, m)
    emu.w8(m['bound'], 2)
    emu.w8(m['loading'], loading)
    emu.w32(SERIAL_PATH + 0xabc, 3)
    desc = 0x28f20000
    emu.w32(desc, kind)
    emu.w32(desc + 4, position)
    emu.stop_at(more_blocks.MERGE_FN + 4)
    r = emu.call(more_blocks.MERGE_FN, 0x28f30000, idx, desc, 0x28f31000)
    if passed:
        assert emu.stopped == more_blocks.MERGE_FN + 4 and emu.reg('r2') == desc
    else:
        assert emu.stopped is None and r == 0xfffffed0


@pytest.mark.parametrize('bound, asked', [(2, False), (0, True), (1, True)])
def test_the_rebuild_leaves_a_tail_presets_merge(patched, bound, asked):
    e0, m = patched
    emu = fresh(e0, m)
    emu.w8(m['bound'], bound)
    calls = []
    emu.stub(0x28e041e0, lambda e: (calls.append((e.reg('r0'), e.reg('r1'))), e.setreg('r0', 7)))
    r = emu.call(m['mb_norm'], 0x1234, 1, 2)
    assert calls == ([(0x1234, 1)] if asked else []) and r == (7 if asked else 0)


def tail_params(patched, taken=(), want_ok=1, span_on=0, m_col=5):
    e0, m = patched
    emu = fresh(e0, m)
    emu.w8(m['bound'], 2)
    emu.w8(m['tail_m'], m_col)
    emu.w8(m['want_ok'], want_ok)
    emu.w8(m['span_on'], span_on)
    for off, h in ((0xae8, 0x51), (0xaec, 0x52), (0xac8, 0x777)):
        emu.w32(SERIAL_PATH + off, h)
    for k in range(8):
        slot = SERIAL_PATH + 0x9e8 + 0x14 * k
        emu.w32(slot + 0xc, 0x200 + k)
        emu.w32(slot + 0x10, 6 if k in taken else 0)
    for i, v in ((0, 1), (8, 1)):
        emu.w8(m['want'] + i, 3)
        emu.w32(m['want'] + i + 4, v)
    sent = []
    emu.stub(0x28da82c0, lambda e: (sent.append((e.reg('r0'), e.reg('r1'), e.r8(e.reg('r2')), e.r32(e.reg('r2') + 4),
                                                 e.reg('r3') == e.reg('r2'))), e.setreg('r0', 0x99)))
    return emu, m, sent


def param_send(emu, handle, value, kind=1):
    v = 0x28f20000
    emu.w8(v, kind)
    emu.w32(v + 4, value)
    return emu.call(0x28df35e8, CTX, 0x777, handle, v)


@pytest.mark.parametrize('handle, taken, value', [(0x51, (), 0), (0x52, (), 0), (0x51, (2,), 1), (0x52, (4,), 1),
                                                  (0x51, (5, 6, 7), 0)])
def test_split_and_join_follow_a_tail_presets_span(patched, handle, taken, value):
    """M 5: 0 while the span (row B's slots 0..4) holds no block, row B's tail not counted; else stock's value, which is kept."""
    emu, m, sent = tail_params(patched, taken, want_ok=0)
    param_send(emu, handle, 1, kind=2)
    assert sent == [(0x777, handle, 2, value, True)]
    which = 0 if handle == 0x51 else 8
    assert (emu.r8(m['want'] + which), emu.r32(m['want'] + which + 4)) == (2, 1)
    assert emu.r8(m['want_ok']) == 1 and emu.r8(m['span_on']) == value


@pytest.mark.parametrize('taken, span_on, want_ok, handle, value, resent', [
    ((), 0, 1, 0x202, 0, 1),            # a block comes into the empty span: stock's values again
    ((2,), 1, 1, 0x202, 1, 0),          # the span's last block goes: 0s
    ((2, 3), 1, 1, 0x202, 1, None),     # another stays
    ((), 0, 1, 0x206, 0, None),         # the tail's slot
    ((), 0, 0, 0x202, 0, None),         # no stock values yet
    ((2,), 1, 1, 0x202, 0, None)])      # no change
def test_a_span_slots_disable_sends_split_and_join_again(patched, taken, span_on, want_ok, handle, value, resent):
    emu, m, sent = tail_params(patched, taken, want_ok=want_ok, span_on=span_on)
    r = param_send(emu, handle, value)
    assert r == 0x99, 'the disable\'s own result'
    assert sent[0] == (0x777, handle, 1, value, True)
    if resent is None:
        assert sent[1:] == []
    else:
        assert sent[1:] == [(0x777, 0x51, 3, resent, True), (0x777, 0x52, 3, resent, True)]
        assert emu.r8(m['span_on']) == resent


@pytest.mark.parametrize('frm, to, refused', [(16, 2, True), (3, 17, True), (18, 12, True), (13, 2, False), (3, 14, False),
                                              (1, 2, False)])
def test_hx_edits_move_keeps_off_a_tail_presets_row_b_tail(patched, frm, to, refused):
    """M 5: HX Edit takes B6..B8 for path B's cells."""
    emu, m, calls = hx_guard(patched, set(), bound=2)
    emu.w8(m['tail_m'], 5)
    emu.uc.mem_write(0x28f20000, b'\0' * 0x20)
    emu.w32(0x28f20000 + 0x14, to)
    moved = []
    emu.stub(0x28e030bc, lambda e: (moved.append((e.reg('r0'), e.reg('r1'), e.reg('r2'))), e.setreg('r0', 0)))
    emu.stop_at(more_blocks.HX_MOVE_CALL + 4)
    emu.call(more_blocks.HX_MOVE_CALL - 4, regs={'r0': 0x5a5a, 'r6': frm, 'r4': 0x28f20000})
    assert emu.stopped == more_blocks.HX_MOVE_CALL + 4
    if refused:
        assert moved == [] and emu.reg('r0') == 0xfffffed0
    else:
        assert moved == [(0x5a5a, frm, to)] and emu.reg('r0') == 0


@pytest.mark.parametrize('bound, selected, to_stock', [(2, 19, False), (0, 19, True), (1, 19, True), (2, 10, True)])
def test_path_knob_leaves_a_tail_presets_merge(patched, bound, selected, to_stock):
    e0, m = patched
    emu = fresh(e0, m)
    emu.uc.mem_write(MODEL, b'\0' * 0xa0)
    emu.w8(m['bound'], bound)
    emu.stub(0x28df0280, lambda e: e.setreg('r0', selected))
    emu.stop_at(more_blocks.PATH_KNOB_FN + 4)
    emu.call(more_blocks.PATH_KNOB_FN, MODEL, 1)
    assert (emu.stopped == more_blocks.PATH_KNOB_FN + 4) == to_stock


def tail_order(s, m_col):
    return ([0] + list(range(1, s + 1)) + [10] + [x for c in range(s, m_col) for x in (c + 1, c + 11)] + [19] +
            list(range(m_col + 1, 9)) + list(range(m_col + 11, 19)) + [9])


@pytest.mark.parametrize('s, m_col', [(0, 4), (1, 5), (2, 7), (0, 7), (3, 4)])
@pytest.mark.parametrize('steps', [1, 3, -1, -2])
def test_a_tail_preset_steps_in_its_signals_order(patched, s, m_col, steps):
    """Input, A1..A(S), the Split, each span column's A and B, the Merge, row A's tail, row B's tail, the Output: empty cells
    too, one cell a turn, wrapping at the ends."""
    order = tail_order(s, m_col)
    assert len(order) == 20 - s and sorted(order) == sorted(set(order))
    for i, selected in enumerate(order):
        emu, r, picked = step(patched, 2, selected, steps, split=1, cols=(s, m_col - 1))
        want = order[(i + (1 if steps > 0 else -1)) % len(order)]
        assert emu.stopped is None and r == 0 and picked == [(want, 0)], (selected, want, picked)
        assert emu.r8(SLOTS + 0x20) == 0xf


@pytest.mark.parametrize('selected, steps, cells, op', [
    (15, 1, {4: (0, 5), 5: (0, 0)}, None),                                  # B5 (span, M 5) to B6 (tail): stopped
    (16, -1, {4: (0, 0), 5: (0, 5)}, None),                                 # B6 (tail) to B5 (span): stopped
    (16, 1, {5: (0, 5), 6: (0, 6)}, ('swap', ENGINE_ID, 17)),               # within the tail: as before
    (14, 1, {3: (0, 5), 4: (0, 0)}, ('move', ENGINE_ID, 14, 15)),           # within the span
    (5, 1, {4: (5, 0), 5: (6, 0)}, ('swap', ENGINE_ID, 6)),                 # row A across: the engine decides
])
def test_the_move_mode_keeps_a_tail_presets_row_b_block_on_its_side_of_the_merge(patched, selected, steps, cells, op):
    emu, calls, rows = move(patched, selected, steps, cells, tail_m=5)
    assert emu.stopped is None
    if op is None:
        assert calls == []
    else:
        assert op in calls


def tail_rows(m_col):
    return [POST[k] if k >= m_col else LOWER[k] for k in range(8)]


def tail_moves(row_b, old, new):
    """move_rows' calls for the blocks in row_b whose binding changes from old to new."""
    g, moved = GRAPH + 4, [k for k in row_b if old[k] != new[k]]
    return ([('send', g, ROOT_ID, old[k][1], 1, 1) for k in moved] +
            [c for k in moved for c in (('attach', g, new[k][0], 0xd0 + k), ('send', g, ROOT_ID, new[k][1], 1, 0))])


@pytest.mark.parametrize('split, m_col', [(1, 4), (1, 7), (3, 5)])
def test_lower_knob_on_the_merge_turns_a_parallel_preset_into_a_tail_one(patched, split, m_col):
    """The Split and the Merge up (state 1, or 3 with the Split down) and M 4..7: row B's empty tail bound to post.M..7 in
    place, under stock's mute, as the Output's switch; the span's block stays on lower.0, and the Merge where it is."""
    emu, m, calls, rows = knob(patched, 0x13, 1, 0, (0,), split=split, m_col=m_col)
    assert emu.stopped == KNOB_RETURN
    assert (emu.r8(m['serial']), emu.r8(m['bound']), emu.r8(m['tail_m'])) == (2, 2, m_col)
    assert rows == tail_rows(m_col)
    assert calls == switched()


@pytest.mark.parametrize('serial, split, m_col, steps', [(0, 1, 8, 1), (0, 1, 3, 1), (0, 0, 5, 1), (0, 2, 5, 1), (0, 4, 5, 1),
                                                         (1, 1, 8, 1), (1, 1, 8, -1), (2, 1, 5, 1), (0, 1, 5, -1),
                                                         (0, 1, 5, 0)])
def test_lower_knob_on_the_merge_does_nothing_otherwise(patched, serial, split, m_col, steps):
    """No Split, the Merge down, M outside 4..7, a serial preset, already there, or no turn."""
    emu, m, calls, rows = knob(patched, 0x13, steps, serial, (0,), split=split, m_col=m_col)
    assert emu.stopped == KNOB_RETURN and calls == []
    assert (emu.r8(m['serial']), emu.r8(m['bound'])) == (serial, serial)


@pytest.mark.parametrize('ident, steps', [(0x13, -1), (9, -1)])
def test_a_tail_preset_with_its_tail_empty_turns_parallel_where_its_merge_is(patched, ident, steps):
    """The Merge's knob left, or the Output's: the span's block stays on lower.1 and the Merge after column 5."""
    emu, m, calls, rows = knob(patched, ident, steps, 2, (1,), split=1, m_col=5)
    assert emu.stopped == KNOB_RETURN
    assert (emu.r8(m['serial']), emu.r8(m['bound'])) == (0, 0) and rows == LOWER
    assert calls == switched()


@pytest.mark.parametrize('ident', [0x13, 9])
@pytest.mark.parametrize('row_b', [(5,), (1, 7), (5, 6, 7)])
def test_a_tail_preset_with_blocks_in_its_tail_turns_parallel_in_place(patched, ident, row_b):
    """The Merge goes to the end first, while row B's tail is still on post.5..7, which the Merge's moves leave alone; then
    those blocks move to lower.5..7, in the span. No reload."""
    emu, m, calls, rows = knob(patched, ident, -1, 2, row_b, split=1, m_col=5)
    assert emu.stopped == KNOB_RETURN
    assert calls == switched(moves=tail_moves(row_b, tail_rows(5), LOWER), merge=True)
    assert (emu.r8(m['serial']), emu.r8(m['bound'])) == (0, 0) and rows == LOWER


@pytest.mark.parametrize('row_b', [(6,), (1, 6), ()])
def test_lower_knob_on_the_output_turns_a_tail_preset_serial(patched, row_b):
    """The Merge to the end first, as from parallel; the tail's blocks are on post.k already and stay."""
    emu, m, calls, rows = knob(patched, 9, 1, 2, row_b, split=1, m_col=5)
    assert emu.stopped == KNOB_RETURN
    assert calls == switched(moves=tail_moves(row_b, tail_rows(5), POST), merge=True)
    assert (emu.r8(m['serial']), emu.r8(m['bound'])) == (1, 1) and rows == POST


@pytest.mark.parametrize('fail, bound', [(('mute', 0), 2), (('merge', 0), 2), (('send', 0), 2), (('attach', 0), 0)])
@pytest.mark.parametrize('ident', [0x13, 9])
def test_a_tail_presets_switch_stops_where_stock_would(patched, fail, bound, ident):
    """As the Output's switch: before the bind the tail preset stays as it was, after it the new binding stays. Past the mute
    the preset is marked edited, since something may have moved; a refused mute moved nothing."""
    emu, m, calls, rows = knob(patched, ident, -1, 2, (5,), split=1, m_col=5, fail=fail)
    end = REDRAWN + ([] if fail[0] == 'mute' else EDITED)
    assert emu.stopped == KNOB_RETURN and calls[-len(end):] == end
    assert [c for c in calls if c[0] == 'edited'] == ([] if fail[0] == 'mute' else EDITED)
    assert emu.r8(m['switched']) == 0
    assert (emu.r8(m['serial']), emu.r8(m['bound'])) == (bound, bound)
    assert rows == (LOWER if bound == 0 else tail_rows(5))


@pytest.mark.parametrize('ident, steps, serial, row_b', [
    (0x13, 1, 0, (0,)),         # the Merge's knob: tail on
    (0x13, -1, 2, (1,)),        # tail off, the tail empty: the Merge stays
    (0x13, -1, 2, (1, 6)),      # tail off, the Merge to the end first
    (9, -1, 2, (1, 6)),         # the Output's knob: tail to parallel
    (9, 1, 2, (1, 6))])         # tail to serial
def test_a_tail_switch_marks_the_preset_edited_once_at_its_end(patched, ident, steps, serial, row_b):
    """Every switch into or out of tail sets stock's edited mark with 1, once, last, out of the model lock."""
    emu, m, calls, rows = knob(patched, ident, steps, serial, row_b, split=1, m_col=5)
    assert emu.stopped == KNOB_RETURN
    assert [c for c in calls if c[0] == 'edited'] == EDITED and calls[-1] == EDITED[0]
    assert calls.index(('unlock', 0)) < len(calls) - 1
    assert emu.r8(m['switched']) == 0


@pytest.mark.parametrize('bound, title', [(0, b'Mixer'), (1, b'Mixer'), (2, b'Mixer + Serial')])
def test_the_merges_title_in_a_tail_preset(patched, bound, title):
    e0, m = patched
    emu = fresh(e0, m)
    emu.w8(m['bound'], bound)
    copied = []

    def copy(e):
        src = bytes(e.uc.mem_read(e.reg('r1'), 0x11))
        copied.append((src[:src.index(0)], e.reg('r2')))
    emu.stub(more_blocks.COPY_FN, copy)
    emu.stop_at(more_blocks.MIXER_TITLE_CALL + 4)
    emu.call(more_blocks.MIXER_TITLE_CALL - 6, regs={'sb': STACK + 0x24})   # ldr r1, =Mixer; movs r2, #0x11; mov r0, sb; bl
    assert emu.stopped == more_blocks.MIXER_TITLE_CALL + 4 and copied == [(title, 0x11)]
    assert len(title) < 0x11


@pytest.mark.parametrize('bound', [0, 1, 2])
def test_stocks_split_and_join_values_are_kept_in_any_preset(patched, bound):
    emu, m, sent = tail_params(patched, (2,), want_ok=0, span_on=1)
    emu.w8(m['bound'], bound)
    param_send(emu, 0x52, 7, kind=4)
    assert (emu.r8(m['want'] + 8), emu.r32(m['want'] + 12), emu.r8(m['want_ok'])) == (4, 7, 1)


def inz(patched, blocks, bound=2, m_col=4, on_only=0, on=()):
    """Guitar In-Z's Auto in its loop's call: blocks {(region, index): n}, each with In-Z value n."""
    emu, m = engine_emu(patched)
    engine_preset(emu, m, 0, m_col, blocks, bound=bound)
    for n in blocks.values():
        emu.w8(BLOCKS + 0x1000 * n + 0x48, n)
        emu.w32(BLOCKS + 0x1000 * n + 0x20, 1 if n in on else 0)
    emu.settings[0x7f] = on_only
    out = 0x28f13800
    emu.w8(out, 8)
    emu.stop_at(more_blocks.INZ_CALL + 4)
    emu.call(more_blocks.INZ_CALL - 6, regs={'r6': CTX, 'r1': PATH, 'r7': 0, 'r5': 0})  # mla r1, r7, r5, r1; add r2, sp, #7
    assert emu.stopped == more_blocks.INZ_CALL + 4
    return emu.reg('r0'), emu.r8(STACK + 7)


@pytest.mark.parametrize('blocks, bound, on_only, on, want', [
    ({(3, 0): 5, (2, 4): 9}, 2, 0, (), (1, 5)),                 # A5 before B5
    ({(3, 1): 6, (2, 4): 9}, 2, 0, (), (1, 6)),
    ({(2, 4): 9}, 2, 0, (), (1, 9)),                            # only row B's tail
    ({(1, 0): 1, (3, 0): 5, (2, 4): 9}, 2, 0, (), (1, 1)),      # a block before the Merge: stock's
    ({(2, 1): 2, (3, 0): 5}, 2, 0, (), (1, 2)),
    ({(3, 0): 5, (2, 4): 9}, 0, 0, (), (1, 9)),                 # a parallel preset: stock's order
    ({(3, 0): 5, (3, 1): 6, (2, 4): 9}, 2, 1, (6, 9), (1, 6)),  # the first that is on
    ({(3, 0): 5, (2, 4): 9}, 2, 1, (9,), (1, 9)),
    ({}, 2, 0, (), (0, 8))])
def test_in_z_auto_takes_a_tail_presets_row_a_tail_first(patched, blocks, bound, on_only, on, want):
    assert inz(patched, blocks, bound, on_only=on_only, on=on) == want


TZ = {False: ('tz_rel', 0x281282f8, 0x4a4, 0x34c), True: ('home_tz_rel', 0x2812aae0, 0x634, 0x4dc)}


def tz_lines(emu, m, home):
    rel = m[TZ[home][0]]
    return rel + emu.r32(rel)


@pytest.mark.parametrize('home', [False, True])
@pytest.mark.parametrize('m_col', [4, 7])
def test_a_tail_preset_is_drawn_as_one_chain_past_the_merge(patched, home, m_col):
    """The layout hides and shrinks the four lines for the new M and puts the Output on row B; the next paint places them,
    draws them, then draws again every row-B picture and the Output over them."""
    e0, m = patched
    emu = fresh(e0, m)
    emu.uc.mem_write(MODEL, b'\0' * 0xa0)
    emu.w8(MODEL + 0x23, 1)
    emu.w8(m['bound'], 2)
    emu.w8(m['tail_m'], m_col)
    view = TZ[home][1]
    state, order = {}, []

    def rec(kind, name):
        def f(e):
            w = e.reg('r2') if name == 'draw' else e.reg('r0')
            order.append((kind, name, w))
            st = state.setdefault(w, {})
            if name in ('pos', 'size'):
                st[name] = (e.reg('r1'), e.reg('r2'))
            elif name in ('show',):
                st[name] = e.reg('r1')
        return f
    for name, fn in W.items():
        emu.stub(fn, rec('img', name))
    for name, fn in R.items():
        emu.stub(fn, rec('rect', name))
    emu.stub(0x28e24970, lambda e: None)
    emu.stub(0x28e24ae8, lambda e: None)
    emu.stub(0x28df0280, lambda e: e.setreg('r0', 0))
    nodes = 0x28f50000
    for k in range(8):                                  # stock's slot widgets with a node each, and the Output's
        emu.w32(view + TZ[home][2] + 0x24 * k + 0x20, nodes + 0x28 * k)
    emu.w32(view + TZ[home][3] + 0x20, nodes + 0x28 * 8)
    emu.call(m['mb_home_rows'] if home else m['mb_rows'], view)
    tz = tz_lines(emu, m, home)
    rects = [tz + 0x1c * k for k in range(4)]
    assert emu.r8(tz + 4 * 0x1c + 4 * 0x28) == 0 and emu.r8(tz + 4 * 0x1c + 4 * 0x28 + 1) == 1, 'to be placed at the paint'
    assert all(state[r]['show'] == 0 and state[r]['size'] == (0, 0) for r in rects), 'hidden and shrunk in the layout'
    assert not any(n == 'pos' and w in rects for kind, n, w in order), 'not moved in the layout'
    out = TZ[home][3]
    assert state[view + out]['pos'] == ((0x136, 0x95) if not home else (0xf8, 0x85)), 'the Output on row B'
    order.clear()
    state.clear()
    fb = 0x28f60000
    emu.call(m['mb_home_draw'] if home else m['mb_rows_draw'], fb, view)
    if home:
        x0, dx, t, right, gap, b_top, out_x, a_top = 82, 20, 1, 247, 0x8d, 0x86, 0xf8, 0x94
    else:
        x0, dx, t, right, gap, b_top, out_x, a_top = 27, 34, 2, 299, 0xa6, 0x96, 0x136, 0xb6
    xl = x0 + dx * m_col
    want = [((right, a_top), (t, a_top - gap + t)), ((xl, gap), (right + t - xl, t)), ((xl, gap), (t, gap - b_top + t)),
            ((xl, b_top), (out_x - xl, t))]
    assert [(state[r]['pos'], state[r]['size']) for r in rects] == want
    assert all(state[r]['show'] == 1 for r in rects)
    for r in rects:
        mine = [n for kind, n, w in order if w == r and n in ('pos', 'size', 'draw')]
        assert mine == ['pos', 'size', 'draw'], 'placed, sized, then drawn'
    drawn = [w for kind, n, w in order if kind == 'img' and n == 'draw']
    stock = [view + TZ[home][2] + 0x24 * k for k in range(8)] + [view + out]
    assert [w for w in drawn if w in stock] == stock, 'every row-B picture and the Output drawn again, after the lines'
    last_line = max(i for i, (kind, n, w) in enumerate(order) if w in rects and n == 'draw')
    assert all(i > last_line for i, (kind, n, w) in enumerate(order) if kind == 'img' and n == 'draw' and w in stock)
    assert all(emu.r8(nodes + 0x28 * k + 0x24) == 1 for k in range(9)), 'their nodes marked dirty first'
    assert emu.r8(tz + 4 * 0x1c + 4 * 0x28) == m_col and emu.r8(tz + 4 * 0x1c + 4 * 0x28 + 1) == 0
    order.clear()                                       # the next paint: the lines drawn, only the tail's pictures again
    emu.call(m['mb_home_draw'] if home else m['mb_rows_draw'], fb, view)
    assert not any(n in ('pos', 'size') for kind, n, w in order if w in rects)
    drawn = [w for kind, n, w in order if kind == 'img' and n == 'draw' and w in stock]
    assert drawn == stock[m_col:], 'the tail\'s pictures and the Output'


@pytest.mark.parametrize('bound, split', [(0, 1), (1, 1), (2, 0)])
def test_other_presets_keep_the_tail_chain_hidden(patched, bound, split):
    emu, m, state, order, lines = z(patched, bound, split)
    tz = tz_lines(emu, m, False)
    rects = [tz + 0x1c * k for k in range(4)]
    assert all(state.get(r, {}).get('show', 0) == 0 for r in rects)
    assert not any(n in ('pos', 'size') and w in rects for kind, n, w in order)

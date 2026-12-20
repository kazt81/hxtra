"""tools/features/fs_mode_cycle.py and src/m4/fs_mode_cycle.s: FS Mode Cycle's step in unicorn (every value, mode and direction
against a model; stock with nothing left out, a mode past Snapshot or an unread one; before the setter, which gets its arguments
and the mode it picks), the stock steps it follows, and the firmware it builds: both steps through it, PAGE's stock, and a long
press Hold set to FS Mode> through it too (long press's handler, the stock dispatch and this step in one run)."""
import struct

import pytest

import features
import m4cache
import patch_menu as pm
import setting_ids
from features import fs_mode_cycle as fmc
from features import long_press, looper, more_snapshots
from firmware import assert_virtual, branch_target, built, built_e0, reader, stock_e0
from test_label_color import category_tables
from test_long_press import DIRECT, Handler

MODS = features.load()
IDS = setting_ids.by_name()
ID = IDS['fs_mode_cycle.skip']
MOD, CHAIN, REC, CONTEXT = 0x28e60000, 0x28e61000, 0x28700000, 0x28700800
GET_VALUE, SETTER, FS_MODE, HOW = 0x28e1f844, 0x28e1f8f4, 0x15, 6
FS_STEP, CC_STEP = 0x28dd1722, 0x28d9b21c
PAGE_STEPS = (0x28dc86a4, 0x28dc86d4)
DISPATCH = (0x28dd14a0, 0x28dd1980)     # the footswitch dispatch 0x28dd14a0 and its cases, FS_STEP among them
FS_MODE_UP = DIRECT + 4                 # long press's Hold value FS Mode>
FOOTSWITCHES = 2
_code = []


def model(mask, mode, new):
    """The mode a step from mode to new (one either way, 3 -> 0 and 0 -> 3) goes to with the modes in mask left out."""
    if not mask or not 0 <= mode <= 3 or (new - mode) & 3 not in (1, 3):
        return new
    step = (new - mode) & 3
    return next(((mode + step * i) & 3 for i in range(1, 5) if not mask >> ((mode + step * i) & 3) & 1), new)


class Cycle:
    def __init__(self, m4emu):
        if not _code:
            _code.append(m4emu.assemble(fmc.MODULE, MODS, IDS))
        code, self.sym = _code[0]
        self.m = m4emu.M4(code, MOD)
        self.mask, self.mode = 0, 0     # None: GET_VALUE finds no value
        self.m.stub(GET_VALUE, self.get_value)

    def get_value(self, m):
        pid = m.reg('r0')
        assert pid in (ID, FS_MODE), f'GET_VALUE({pid:#x})'
        v = self.mask if pid == ID else self.mode
        if v is None:
            m.reg('r0', -1)
            return
        m.write(m.reg('r1'), struct.pack('<II', 2, v))
        m.reg('r0', 0)

    def step(self, new, at=None):
        self.m.write(REC, struct.pack('<BxxxI', 2, new))
        self.m.log.clear()
        self.m.call(at or MOD + self.sym['fs_mode_cycle_step'], CONTEXT, FS_MODE, REC, HOW)
        return struct.unpack('<BxxxI', self.m.read(REC, 8))


@pytest.fixture
def cyc(m4emu):
    return Cycle(m4emu)


def test_feature():
    s, = fmc.SETTINGS
    assert (fmc.MENU, s.key, s.label, s.default, s.max) == ('Footswitches', 'skip', b'Cycle\nFS Mode', 0, 14)
    assert fmc.ORDER > max(getattr(m, 'ORDER', 100) for m in (long_press, looper, more_snapshots)), \
        'their Footswitches settings keep their slots'
    assert s.values[:4] == (b'StScPrSn', b'--ScPrSn', b'St--PrSn', b'----PrSn') and s.values[-1] == b'St------'
    assert all(len(v) == 8 for v in s.values), 'every value shows whole'
    assert getattr(fmc, 'WEB', True) is True and fmc.FLAG in m4cache.web_flags(), 'in every page build: no DSP room, so no checkbox'
    assert not getattr(fmc, 'XL_PORTED', False)
    assert [(v, c, b, n) for v, c, b, n, who, _ in setting_ids.VIRTUAL if who == 'fs_mode_cycle.skip'] == [(0xd1, 115, 10, 4)]


@pytest.mark.parametrize('way', (1, -1))
@pytest.mark.parametrize('mode', range(4))
@pytest.mark.parametrize('mask', range(15))
def test_each_value_steps_to_the_next_mode_left_in(cyc, mask, mode, way):
    cyc.mask, cyc.mode = mask, mode
    new = (mode + way) & 3
    assert cyc.step(new) == (2, model(mask, mode, new))


def test_the_steps_with_scroll_left_out(cyc):
    cyc.mask = 0b0010
    for mode, new, want in ((0, 1, 2), (2, 3, 3), (3, 0, 0), (0, 3, 3), (3, 2, 2), (2, 1, 0), (1, 2, 2), (1, 0, 0)):
        cyc.mode = mode
        assert cyc.step(new) == (2, want), (mode, new)


def test_with_only_the_mode_now_left_in_it_stays(cyc):
    cyc.mask, cyc.mode = 0b1110, 0
    assert cyc.step(1) == (2, 0) and cyc.step(3) == (2, 0)


def test_with_nothing_left_out_it_is_stock_and_reads_only_its_setting(cyc):
    cyc.mode = 2
    assert cyc.step(3) == (2, 3)
    assert [regs[0] for regs in cyc.m.calls(GET_VALUE)] == [ID]


@pytest.mark.parametrize('mode, new', ((5, 6), (4, 2), (0xff, 0), (None, 0)))
def test_a_mode_past_snapshot_or_unread_goes_to_the_setter_as_it_is(cyc, mode, new):
    """Each new is one step from 0xff, what a mode out of 0..3 reads as, so only the mode's own check keeps it."""
    cyc.mask, cyc.mode = 0b0001, mode
    assert cyc.step(new) == (2, new)


@pytest.mark.parametrize('mask, mode, new', ((0b0100, 0, 2), (0b1000, 1, 3)))
def test_a_write_two_steps_away_goes_to_the_setter_as_it_is(cyc, mask, mode, new):
    cyc.mask, cyc.mode = mask, mode
    assert cyc.step(new) == (2, new)


def test_it_runs_before_the_setter_which_gets_its_arguments_and_the_mode_it_picks(cyc):
    cyc.mask, cyc.mode = 0b0010, 0
    seen = []
    cyc.m.stub(SETTER, lambda m: (seen.append((m.reg('r0'), m.reg('r1'), m.reg('r2'), m.reg('r3'),
                                               struct.unpack('<I', m.read(REC + 4, 4))[0])), m.reg('r0', 0x77)))
    cyc.m.load(CHAIN, pm.chain_cave(CHAIN, SETTER, [MOD + cyc.sym['fs_mode_cycle_step']], []))
    assert cyc.step(1, at=CHAIN) == (2, 2)
    assert seen == [(CONTEXT, FS_MODE, REC, HOW, 2)]


@pytest.mark.firmware
def test_the_stock_steps_it_follows():
    """FS Mode> / <FS Mode and CC 71's 4 / 5 read the mode with GET_VALUE into a buffer, step it by one and write {2, mode} through
    the setter with how 6; PAGE's two steps call the same setter."""
    read = reader(stock_e0())
    for site, _, stock in fmc.STEPS:
        assert read(site, 4) == pm.bl(site, SETTER)
        for at, code in stock:
            assert read(at, len(bytes.fromhex(code))) == bytes.fromhex(code), hex(at)
    for at in (0x28dd1718, 0x28d9b212):
        assert branch_target(at, read(at, 4)) == pm.SETTER_CONTEXT
    for at in (0x28dd1702, 0x28dd1738, 0x28d9b1fc, 0x28d9b67e):
        assert branch_target(at, read(at, 4)) == GET_VALUE
    for site in PAGE_STEPS:
        assert read(site, 4) == pm.bl(site, SETTER)


@pytest.mark.firmware
def test_the_build_runs_the_handler_before_both_steps_and_leaves_page_stock(m4emu):
    read, on = built({fmc.FLAG: '1'})
    assert 'fs_mode_cycle' in on
    code, sym = m4emu.assemble(fmc.MODULE, MODS, IDS)
    for site in (FS_STEP, CC_STEP):
        stub = branch_target(site, read(site, 4))
        module_at = branch_target(stub + 6, read(stub + 6, 4)) - sym['fs_mode_cycle_step']   # push, ldm, then the handler
        assert read(module_at, len(code)) == code
    for site in PAGE_STEPS:
        assert read(site, 4) == pm.bl(site, SETTER)


@pytest.mark.firmware
@pytest.mark.parametrize('n, code', ((1, 12), (4, 15), (5, 16)))
def test_a_hold_set_to_fs_mode_up_steps_only_through_the_modes_left_in(m4emu, n, code):
    """Long press's Hold value FS Mode> runs the stock dispatch's FS Mode> case (run_function, stock_case, the tbh at 0x28dd14e0),
    whose setter call is FS_STEP: a hold steps as a FS Mode> press does, where the hold acts (FS1 only in Stomp and Scroll)."""
    read = reader(built_e0({fmc.FLAG: '1', long_press.FLAG: '1'}))
    h = Handler(m4emu)
    module, sym = m4emu.assemble(fmc.MODULE, MODS, IDS)
    stub = branch_target(FS_STEP, read(FS_STEP, 4))
    module_at = branch_target(stub + 6, read(stub + 6, 4)) - sym['fs_mode_cycle_step']
    for at, size in ((DISPATCH[0], DISPATCH[1] - DISPATCH[0]), (stub, 0x40), (module_at, len(module))):
        h.m.load(at, read(at, size))
    writes = []
    h.m.stub(SETTER, lambda m: writes.append((m.reg('r1'), struct.unpack('<BxxxI', m.read(m.reg('r2'), 8)), m.reg('r3'))))
    h.m.stub(pm.SETTER_CONTEXT, lambda m: m.reg('r0', CONTEXT))
    h.hold_action(n, FS_MODE_UP)
    for mode in range(4):
        for mask in range(15):
            h.settings.update({ID: mask, FS_MODE: mode})
            writes.clear()
            h.hold(code)
            acts = n >= 4 or mode < 2
            assert writes == ([(FS_MODE, (2, model(mask, mode, (mode + 1) & 3)), HOW)] if acts else []), (mode, mask)


@pytest.mark.firmware
def test_without_the_flag_every_step_stays_stock():
    read, on = built({})
    assert 'fs_mode_cycle' not in on
    for site in (FS_STEP, CC_STEP) + PAGE_STEPS:
        assert read(site, 4) == pm.bl(site, SETTER)


@pytest.mark.firmware
def test_build_serves_the_setting_as_virtual():
    assert_virtual(built_e0({fmc.FLAG: '1'}), fmc, fmc.SETTINGS[0])


@pytest.mark.firmware
def test_every_other_setting_keeps_its_page_and_slot_in_a_build_with_every_feature():
    env = {f: '1' for m in MODS for f in features.flags(m)}
    without = category_tables(built({k: v for k, v in env.items() if k != fmc.FLAG})[0])
    with_ = category_tables(built(env)[0])
    assert with_.keys() == without.keys() and FOOTSWITCHES in {cat for cat, _ in with_}, 'Footswitches is read'
    for key, ids in with_.items():
        if key[0] == FOOTSWITCHES:
            kept = list(without[key])
            while kept and kept[-1] == pm.EMPTY_SLOT:
                kept.pop()
            assert list(ids[:len(kept)]) == kept and ids[len(kept)] == ID, key
            assert set(ids[len(kept) + 1:]) <= {pm.EMPTY_SLOT}, key
        else:
            assert ids == without[key], key

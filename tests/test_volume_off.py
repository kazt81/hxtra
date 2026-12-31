"""tools/features/volume_off.py and src/m4/volume_off.s: Volume Controls' virtual setting kept in step with the stock one in unicorn
(a turn sets the stock setting, Off as Phones; the stock setting changed elsewhere sets this one), the knob's level sent as unity
while Off (only with the stock setting on Phones) and the knob's last level again after it, and the firmware it builds."""
import os
import struct

import pytest

import features
import m4cache
import patch_amp as pa
import patch_menu as pm
import setting_ids
from features import splash
from features import volume_off as vo
from firmware import assert_virtual, branch_target, built, built_e0, reader, stock_e0

MODS = features.load()
IDS = setting_ids.by_name()
ID = IDS['volume_off.controls']
MOD = 0x28e60000
GET_VALUE, SETTER, SETTER_CONTEXT, VIRT_SET = 0x28e1f844, 0x28e1f8f4, 0x28e007ec, 0x28700400
MUTEX_LOCK, MUTEX_UNLOCK = (pm.VIRTUAL_ADDRESSES[k] & ~1 for k in ('MUTEX_LOCK', 'MUTEX_UNLOCK'))
CONTEXT = 0x28700800
STOCK_ID, LEVEL_ID = 0x9c, 0x9d
STOCK_PHONES, STOCK_MAIN_HP = 1, 2
PHONES, MAIN_HP, OFF = 0, 1, 2
DATA, REC = 0x30000000, 0x30000100
UNITY = 1.0
_code = {}


class Volume:
    def __init__(self, m4emu, layout=pm.STOMP_MENU, lock=False):
        key = layout.base, lock
        if key not in _code:
            _code[key] = m4emu.assemble(vo.MODULE, MODS, IDS, virt_set=VIRT_SET,
                                        inc={'vol.inc': vo.vol_inc(vo.STOMP if layout is pm.STOMP_MENU else vo.XL, lock)},
                                        layout=layout)
        code, self.sym = _code[key]
        self.m = m4emu.M4(code, MOD)
        self.value, self.stock = MAIN_HP, STOCK_MAIN_HP
        self.stored, self.levels = [], []      # the stock Volume Controls' writes; the knob levels sent (value, source)
        self.m.stub(GET_VALUE, self.get_value)
        self.m.stub(SETTER_CONTEXT, lambda m: m.reg('r0', CONTEXT))
        self.m.stub(SETTER, self.setter)
        self.m.stub(VIRT_SET, self.virt_set)
        self.m.stub(MUTEX_LOCK, lambda m: self.hold(m, 1))
        self.m.stub(MUTEX_UNLOCK, lambda m: self.hold(m, -1))
        self.held = 0                       # vo_sync's own mutex: its depth
        self.m.map(DATA, 0x1000)

    def hold(self, m, step):
        assert m.reg('r0') == MOD + self.sym['vo_lock']
        self.held += step
        assert self.held in (0, 1), 'taken once, released once'

    def get_value(self, m):
        pid = m.reg('r0')
        assert pid in (ID, STOCK_ID), f'GET_VALUE({pid:#x})'
        v = self.value if pid == ID else self.stock
        if v is None:
            m.reg('r0', -1)
            return
        m.write(m.reg('r1'), struct.pack('<II', 2, v))
        m.reg('r0', 0)

    def setter(self, m):
        pid = m.reg('r1')
        assert m.reg('r0') == CONTEXT
        if pid == STOCK_ID:
            assert m.reg('r3') == 1, 'as its knob writes it'
            self.stock = struct.unpack('<I', m.read(m.reg('r2') + 4, 4))[0]
            self.stored.append(self.stock)
        else:
            assert pid == LEVEL_ID
            kind, level = struct.unpack('<Bxxxf', m.read(m.reg('r2'), 8))
            assert kind == 3, 'a float, as the knob sends it'
            self.levels.append((round(level, 4), m.reg('r3')))

    def virt_set(self, m):
        assert m.reg('r0') == ID
        self.value = m.reg('r1')

    def knob(self, level, source=0):
        """A send of the knob's level through an owned call, as the knob's handler or the boot makes it."""
        self.m.write(REC, struct.pack('<Bxxxf', 3, level))
        self.m.call(MOD + self.sym['vo_level'], CONTEXT, LEVEL_ID, REC, source)

    def turn(self, value):
        self.value = value
        self.m.call(MOD + self.sym['vo_changed'], 0, ID)

    def page(self):
        self.m.call(MOD + self.sym['vo_page'], 0)


@pytest.fixture
def vol(m4emu):
    return Volume(m4emu)


def test_feature_setting():
    assert vo.MENU == 'Ins/Outs' and vo.REPLACES == STOCK_ID
    assert vo.SETTINGS[0].values == (b'Phones', b'Main+HP', b'Off') and vo.SETTINGS[0].default == MAIN_HP, 'the stock default'
    assert getattr(vo, 'WEB', True) is True, 'in every page build: no DSP room, so no checkbox'
    assert vo.XL_PORTED and vo.XL_SETTINGS == vo.SETTINGS
    assert [(v, c, b, n) for v, c, b, n, who, _ in setting_ids.VIRTUAL if who == 'volume_off.controls'] == [(0xf4, 105, 6, 2)]


def test_every_page_build_has_it():
    assert vo.FLAG in m4cache.web_flags()
    assert vo in features.enabled(MODS, {vo.FLAG: '1'}) and vo not in features.enabled(MODS, {})


@pytest.mark.parametrize('value, stock', ((PHONES, STOCK_PHONES), (MAIN_HP, STOCK_MAIN_HP), (OFF, STOCK_MAIN_HP)))
def test_the_knob_goes_through_unless_off(vol, value, stock):
    """Off with the stock on Main+HP is HX Edit ending Off before any repaint: the knob works again."""
    vol.value, vol.stock = value, stock
    vol.knob(0.5, 7)
    assert vol.levels == [(0.5, 7)], 'the stock setter, with the caller\'s record and source'


def test_off_sends_unity_for_every_knob_level(vol):
    vol.value, vol.stock = OFF, STOCK_PHONES
    vol.knob(0.25)
    vol.knob(0.0, 3)
    assert vol.levels == [(UNITY, 0), (UNITY, 3)]


def test_turns_set_the_stock_setting_and_the_level(vol):
    vol.knob(0.375)
    vol.page()                      # the first paint: in step already
    vol.levels.clear()
    vol.turn(OFF)
    assert vol.stored == [STOCK_PHONES] and vol.levels == [(UNITY, 0)], 'Off is Phones to the stock, at unity'
    vol.knob(0.75)
    assert vol.levels[-1] == (UNITY, 0)
    vol.turn(MAIN_HP)
    assert vol.stored == [STOCK_PHONES, STOCK_MAIN_HP] and vol.levels[-1] == (0.75, 0), 'the knob\'s last level again'
    vol.turn(PHONES)
    assert vol.stored[-1] == STOCK_PHONES and len(vol.levels) == 3, 'no level change between Phones and Main+HP'


def test_off_to_phones_keeps_the_stock_and_restores_the_knob(vol):
    vol.value, vol.stock = PHONES, STOCK_PHONES
    vol.knob(0.5)
    vol.page()
    vol.turn(OFF)
    assert vol.stored == [] and vol.levels[-1] == (UNITY, 0)
    vol.turn(PHONES)
    assert vol.stored == [] and vol.levels[-1] == (0.5, 0)


def test_no_level_seen_nothing_to_restore(vol):
    vol.page()
    vol.turn(OFF)
    vol.turn(MAIN_HP)
    assert vol.levels == [(UNITY, 0)]


def test_other_settings_are_ignored(vol):
    vol.page()
    vol.value = OFF
    vol.m.call(MOD + vol.sym['vo_changed'], 0, ID + 1)
    assert vol.stored == [] and vol.levels == []


@pytest.mark.parametrize('value, stock, now, level', (
    (PHONES, STOCK_MAIN_HP, MAIN_HP, None), (MAIN_HP, STOCK_PHONES, PHONES, None),
    (OFF, STOCK_PHONES, OFF, None), (OFF, STOCK_MAIN_HP, MAIN_HP, 0.625)))
def test_the_stock_setting_decides_at_a_paint(vol, value, stock, now, level):
    """A unit whose stock Volume Controls was set elsewhere (HX Edit, a stock build): Main+HP is Main+HP, Phones keeps Off; leaving
    Off that way sends the knob's level again."""
    vol.value, vol.stock = value, stock
    vol.knob(0.625)
    vol.levels.clear()
    vol.page()
    assert vol.value == now and vol.stored == []
    assert vol.levels == ([] if level is None else [(level, 0)])


def test_a_click_reset_is_a_turn(vol):
    vol.value, vol.stock = OFF, STOCK_PHONES
    vol.knob(0.5)
    vol.page()
    vol.levels.clear()
    vol.value = MAIN_HP             # the stock reset to the default, then the page repaint
    vol.page()
    assert vol.stored == [STOCK_MAIN_HP] and vol.levels == [(0.5, 0)]


def test_xl_code_takes_the_xl_settings_functions(m4emu):
    code, _ = m4emu.assemble(vo.MODULE, MODS, IDS, inc={'vol.inc': vo.vol_inc(vo.XL)}, layout=pm.XL_MENU)
    for fn in (pm.XL_MENU.get, pm.XL_MENU.setter, pm.XL_MENU.context):
        assert struct.pack('<I', fn | 1) in code


def test_with_the_lock_the_sync_runs_under_its_own_mutex(m4emu):
    """Editor extras: the UI task's paints and the editor task's writes both run vo_sync over vo_seen, so it takes its mutex
    before the first read and releases it after the last send, on every way out."""
    vol = Volume(m4emu, lock=True)
    assert vol.m.read(MOD + vol.sym['vo_lock'], 8) == bytes(8), 'free: no owner, count 0'
    vol.knob(0.375)
    for step in (vol.page, lambda: vol.turn(OFF), vol.page, lambda: vol.turn(MAIN_HP), lambda: vol.turn(PHONES)):
        vol.m.log.clear()
        step()
        calls = [at for at, _ in vol.m.log]
        assert calls[0] == MUTEX_LOCK and calls[-1] == MUTEX_UNLOCK and calls.count(MUTEX_LOCK) == calls.count(MUTEX_UNLOCK) == 1
        assert vol.held == 0
    assert vol.stored == [STOCK_PHONES, STOCK_MAIN_HP, STOCK_PHONES]
    vol.stock = None                        # no stock value: the early way out releases it too
    vol.m.log.clear()
    vol.page()
    assert [at for at, _ in vol.m.log][-1] == MUTEX_UNLOCK and vol.held == 0


ROM_MUTEX = (0x10000500, 0x10000634)            # the ROM's take 0x10000500 and release 0x100005b4
ROM_TAKE, ROM_RELEASE, ROM_TASK, ROM_WAITERS = 0x10000500, 0x100005b4, 0x100007c8, 0x100007bc
ROM_IRQ_OFF, ROM_IRQ_BACK, ROM_HANDLER = 0x100003b0, 0x100003c0, 0x100003c8
TASK = 0x28700000


@pytest.mark.firmware
def test_the_roms_mutex_is_eight_bytes_free_at_zero_and_nests(m4emu):
    """The stock code run in unicorn: the veneers the build names reach the ROM's take and release, which keep {owner, count}
    in the mutex and nothing elsewhere, so eight zeroed bytes of the module are a free mutex; the owner's second take counts."""
    read = reader(stock_e0())
    for veneer, rom in ((MUTEX_LOCK, 0x100034bc), (MUTEX_UNLOCK, 0x100034d0)):
        assert read(veneer, 8) == bytes.fromhex('5ff800f0') + struct.pack('<I', rom | 1)
    assert branch_target(0x100034be, read(0x100034be, 4)) == ROM_TAKE
    assert branch_target(0x100034d2, read(0x100034d2, 4)) == ROM_RELEASE
    m = m4emu.M4(read(ROM_MUTEX[0], ROM_MUTEX[1] - ROM_MUTEX[0]), ROM_MUTEX[0])
    m.stub(ROM_IRQ_OFF), m.stub(ROM_IRQ_BACK)
    m.stub(ROM_HANDLER, lambda m: m.reg('r0', 0))       # a task, not a handler (CONTROL is not 0)
    m.stub(ROM_TASK, lambda m: m.reg('r0', TASK))
    m.stub(ROM_WAITERS, lambda m: m.reg('r0', 0))
    mutex = TASK + 0x100
    held = lambda: struct.unpack('<2I', m.read(mutex, 8))
    assert m.call(ROM_TAKE, mutex) == 0 and held() == (TASK, 1)
    assert m.call(ROM_TAKE, mutex) == 0 and held() == (TASK, 2)
    assert m.call(ROM_RELEASE, mutex) == 0 and held() == (TASK, 1)
    assert m.call(ROM_RELEASE, mutex) == 0 and held() == (0, 0)


@pytest.mark.firmware
def test_firmware():
    read, on = built({vo.FLAG: '1'}, MODS)
    assert 'volume_off' in on
    targets = {branch_target(site, read(site, 4)) for site, _ in vo.STOMP.level_calls}
    assert len(targets) == 1 and SETTER not in targets, 'both level sends go to vo_level'
    for fn, stock in ((vo.CHANGED, vo.CHANGED_STOCK), (vo.PAGE, vo.PAGE_STOCK)):
        assert read(fn, 4) != stock, f'{fn:#x} is hooked'
    assert_virtual(built_e0({vo.FLAG: '1'}, MODS), vo, vo.SETTINGS[0])


@pytest.mark.firmware
def test_without_the_flag_the_level_sends_stay_stock():
    read, on = built({}, MODS)
    assert 'volume_off' not in on
    for site, _ in vo.STOMP.level_calls:
        assert read(site, 4) == pm.bl(site, SETTER)


@pytest.mark.firmware
def test_the_level_is_set_after_the_globals_load():
    """The boot (0x28d93340..) calls the settings init 0x28d969a8, which loads the Globals (0x28e205b8), and only after it succeeds
    0x28d96a6c, whose knob level send vo_level takes: the setting is there when the boot reads it."""
    read = reader(pa.get_entry_swapped(pa.load_l6ia_from_any(os.environ['HX_STOMP_HXF'])[0], 0))
    assert branch_target(0x28d93352, read(0x28d93352, 4)) == 0x28d969a8
    assert branch_target(0x28d96a0e, read(0x28d96a0e, 4)) == 0x28e205b8
    assert read(0x28d93356, 4) == bytes.fromhex('0028 0ddb')                  # cmp r0, #0; blt: skipped when the init fails
    assert branch_target(0x28d9335a, read(0x28d9335a, 4)) == 0x28d96a6c
    assert 0x28d96a6c < vo.STOMP.level_calls[1][0] < 0x28d96a6c + 0x600


@pytest.mark.firmware
def test_xl_build_sends_the_level_calls_to_the_module():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    load = lambda n: pa.get_entry_swapped(archive, n)
    stock_read = reader(load(0))
    for site, _ in vo.XL.level_calls:
        assert stock_read(site, 4) == pm.bl(site, pm.XL_MENU.setter)
    entries, on = pm.menu_entries(load, [vo, splash], {vo.FLAG: '1'}, IDS, layout=pm.XL_MENU)
    assert vo in on
    read = reader(entries[0])
    assert len({branch_target(site, read(site, 4)) for site, _ in vo.XL.level_calls}) == 1
    assert read(vo.CHANGED + pm.XL_MENU_SHIFT, 4) != vo.CHANGED_STOCK

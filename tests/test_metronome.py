"""tools/features/metronome.py and src/m4/metronome.s: the Metronome block's stand-ins in unicorn, and its block category and hooks
in the firmware they build; its created-off hooks in unicorn, the stock lists they follow, and the name tools/patch_click.py writes
into them."""
import os
import re
import struct

import pytest

import features
import patch_amp as pa
import patch_click
import patch_menu as pm
import setting_ids
from features import metronome as mt, splash
from firmware import branch_target, built, reader, stock_e0

MODS = features.load()
IDS = setting_ids.by_name()
CODE = 0x28e60000
PITCH, WAH, VOLUME_PAN, SEND_RETURN = 8, 0xa, 0x10, 0x11
OTHER_IDS = (patch_click.PRESET_ID + 0x100, 0x1b5 + 0x10000, 509, 0, -1)


def add_category(m4emu, preset_id, category, profile=mt.STOMP, layout=pm.STOMP_MENU):
    """metronome_add_cat in unicorn, called as the bl at the add switch is: the caller's block info where the site's load says (its
    category at +0xc); the r3 it returns."""
    code, sym = m4emu.assemble('src/m4/metronome.s', MODS, IDS,
                               inc={'metronome.inc': mt.metronome_inc(profile)}, layout=layout)
    m = m4emu.M4(code, CODE)
    info = bytearray(0x34)
    struct.pack_into('<BI', info, 0, 1, preset_id & 0xffffffff)
    info[0xc] = category
    m.write(m4emu.STACK_TOP + mt.ADD_SWITCH_STOCK[2] - 0xc, info)
    m.call(CODE + sym['metronome_add_cat'])
    return m.reg('r3')


def test_the_metronome_added_falls_outside_the_add_switch(m4emu):
    assert patch_click.BROWSER == VOLUME_PAN
    assert not PITCH <= add_category(m4emu, patch_click.PRESET_ID, VOLUME_PAN) <= SEND_RETURN, 'the switch\'s default: no FS5'


def test_xl_add_switch_keeps_other_blocks_unchanged(m4emu):
    assert add_category(m4emu, patch_click.PRESET_ID, VOLUME_PAN, mt.XL, pm.XL_MENU) == patch_click.CATEGORY
    assert add_category(m4emu, 509, VOLUME_PAN, mt.XL, pm.XL_MENU) == VOLUME_PAN


@pytest.mark.firmware
def test_xl_metronome_ui_hooks_match_stock(m4emu):
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    load = lambda index: pa.get_entry_swapped(archive, index)
    stock = reader(load(0))
    assert stock(mt.XL.add_switch, 6) == mt.ADD_SWITCH_STOCK + bytes.fromhex('083b')
    assert branch_target(mt.XL.assign, stock(mt.XL.assign, 4)) == mt.XL.block_category
    entries, enabled = pm.menu_entries(load, [splash, mt], {'HX_CLICK': '1'}, IDS, layout=pm.XL_MENU)
    assert mt in enabled
    read = reader(entries[0])
    assert branch_target(mt.XL.add_switch, read(mt.XL.add_switch, 4)) >= pm.XL_MENU.base
    assert read(mt.XL.categories + 0x2c * mt.METRONOME, len(mt.NAME)).startswith(mt.NAME)
    code, sym = m4emu.assemble('src/m4/metronome.s', MODS, IDS, inc={'metronome.inc': mt.metronome_inc(mt.XL)}, layout=pm.XL_MENU)
    module = branch_target(mt.XL.add_switch, read(mt.XL.add_switch, 4)) - sym['metronome_add_cat']
    assert read(module, len(code)) == code
    for site in mt.XL.tile_calls:
        assert branch_target(site, stock(site, 4)) == mt.TILE_CATEGORY
        assert stock(site + 4, 8) == bytes.fromhex('97f82030 9df81420'), 'ldrb r3, [r7, #0x20]; ldrb r2, [sp, #0x14]: r2, r3 reloaded'
        assert branch_target(site, read(site, 4)) == module + sym['metronome_tile_cat']


@pytest.mark.firmware
def test_xl_stomp_tile_tables_stop_before_the_metronomes_category():
    """The stock XL tile painter's {on, off} picture tables (4-switch, 6-switch) and its text colours sit back to back, 0x18 records
    each, so category 0x19 reads record 1 of the next one; Volume's records are inside. The painter's literals name them."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    stock = reader(pa.get_entry_swapped(pa.load_l6ia_from_any(path)[0], 0))
    word = lambda a: struct.unpack('<I', stock(a, 4))[0]
    four, six, colours = mt.TILE_TABLES
    assert [word(lit) for lit in (0x28dcc298, 0x28dcc2a0, 0x28dcc2ac)] == [four, six, colours]
    assert six == four + 8 * mt.TILE_RECORDS and colours == six + 8 * mt.TILE_RECORDS
    assert struct.unpack('<2I', stock(four + 8 * mt.METRONOME, 8)) == (0x1c1, 0x1c1) == struct.unpack('<2I', stock(six + 8, 8))
    assert struct.unpack('<2I', stock(six + 8 * mt.METRONOME, 8)) == (0xffffffff, 0xffffffff), 'image -1: the widget keeps its last'
    assert struct.unpack('<2I', stock(four + 8 * VOLUME, 8)) == (0x8b, 0x16c)
    assert struct.unpack('<2I', stock(six + 8 * VOLUME, 8)) == (0x9d, 0x124)
    assert struct.unpack('<2I', stock(colours + 8 * VOLUME, 8)) == (0, 0x979797)


@pytest.mark.firmware
def test_xl_metronome_uses_the_shared_dsp_model():
    stomp_path, xl_path = os.environ.get('HX_STOMP_HXF'), os.environ.get('HX_STOMP_XL_HXF')
    if not stomp_path or not xl_path:
        pytest.skip('set HX_STOMP_HXF and HX_STOMP_XL_HXF')
    archives = [pa.load_l6ia_from_any(path)[0] for path in (stomp_path, xl_path)]
    outputs = [patch_click.add_click(archive, log=lambda *_: None)[0] for archive in archives]
    for index in (2, 3, 4):
        assert pa.get_entry_swapped(outputs[0], index) == pa.get_entry_swapped(outputs[1], index)


@pytest.mark.parametrize('category', (PITCH, WAH, VOLUME_PAN, SEND_RETURN, 5))
@pytest.mark.parametrize('preset_id', OTHER_IDS)
def test_every_other_block_added_keeps_its_category(m4emu, preset_id, category):
    assert add_category(m4emu, preset_id, category) == category


def test_the_stand_in_reads_the_add_sites_frame():
    ldrb, off = mt.ADD_SWITCH_STOCK, mt.ADD_SWITCH_STOCK[2]          # ldrb.w r3, [sp, #off]: the block info's category
    assert ldrb[:2] == bytes.fromhex('9df8') and ldrb[3] >> 4 == 3
    asm = open(pm.ROOT + '/src/m4/metronome.s').read()
    body = asm[asm.index('metronome_add_cat:'):asm.index('bx lr', asm.index('metronome_add_cat:'))]
    assert f'ldrb.w r3, [sp, #{off:#x}]' in body and f'ldr.w r3, [sp, #{off - 0xb:#x}]' in body, 'the preset ID at info +1'


VOLUME, UNKNOWN = 0x0e, 0x19


def assign_category(m4emu, preset_id, result=0, category=UNKNOWN):
    """metronome_assign_cat in unicorn, the block category getter stubbed to store category and return result: (r0, the byte)."""
    code, sym = m4emu.assemble('src/m4/metronome.s', MODS, IDS, inc={'metronome.inc': mt.metronome_inc()})
    m = m4emu.M4(code, CODE)
    out = m4emu.STACK_TOP - 0x100
    m.stub(mt.BLOCK_CATEGORY, lambda m: (m.u8(m.reg('r2'), category), m.reg('r0', result)))
    r0 = m.call(CODE + sym['metronome_assign_cat'], 0x28a00000, preset_id & 0xffffffff, out)
    assert [regs[:3] for regs in m.calls(mt.BLOCK_CATEGORY)] == [(0x28a00000, preset_id & 0xffffffff, out)]
    return r0, m.read(out, 1)[0]


def test_the_footswitch_assign_sees_the_metronome_as_volume(m4emu):
    assert assign_category(m4emu, patch_click.PRESET_ID) == (0, VOLUME)
    assert assign_category(m4emu, patch_click.PRESET_ID, result=7)[0] == 7


@pytest.mark.parametrize('preset_id', OTHER_IDS)
def test_the_footswitch_assign_sees_every_other_block_as_it_is(m4emu, preset_id):
    assert assign_category(m4emu, preset_id) == (0, UNKNOWN)
    assert assign_category(m4emu, preset_id, category=5) == (0, 5)
    assert assign_category(m4emu, preset_id, result=-22 & 0xffffffff)[0] == -22 & 0xffffffff


STOCK_LED = 0x28e70000


def led_colour(m4emu, category, on=1):
    """metronome_led_colour in unicorn, r12 at a stub of the stock lookup: the category and on/off it passes on."""
    code, sym = m4emu.assemble('src/m4/metronome.s', MODS, IDS, inc={'metronome.inc': mt.metronome_inc()})
    m = m4emu.M4(code, CODE)
    m.stub(STOCK_LED)
    m.reg('r12', STOCK_LED | 1)
    m.call(CODE + sym['metronome_led_colour'], category, on)
    return m.calls(STOCK_LED)[0][:2]


def test_the_metronomes_led_takes_volumes_colour(m4emu):
    assert led_colour(m4emu, mt.METRONOME) == (VOLUME, 1)
    assert led_colour(m4emu, mt.METRONOME, on=0) == (VOLUME, 0)


@pytest.mark.parametrize('category', (0, 4, 7, VOLUME, 0x16, 0x17, 0x18, 0x1a, 0xff))
def test_every_other_leds_category_is_left_alone(m4emu, category):
    assert led_colour(m4emu, category) == (category, 1)


def tile_category(m4emu, category, result=0):
    """metronome_tile_cat (XL) in unicorn, the tile's category getter stubbed to store category and return result: (r0, the byte)."""
    code, sym = m4emu.assemble('src/m4/metronome.s', MODS, IDS, inc={'metronome.inc': mt.metronome_inc(mt.XL)}, layout=pm.XL_MENU)
    m = m4emu.M4(code, CODE)
    out = m4emu.STACK_TOP - 0x100
    m.stub(mt.TILE_CATEGORY, lambda m: (m.u8(m.reg('r3'), category), m.reg('r0', result)))
    r0 = m.call(CODE + sym['metronome_tile_cat'], 0x28a00000, 0x1234, 1, out)
    assert [regs[:4] for regs in m.calls(mt.TILE_CATEGORY)] == [(0x28a00000, 0x1234, 1, out)]
    return r0, m.read(out, 1)[0]


def test_the_xl_stomp_tile_sees_the_metronome_as_volume(m4emu):
    assert tile_category(m4emu, mt.METRONOME) == (0, VOLUME)
    assert tile_category(m4emu, mt.METRONOME, result=-3 & 0xffffffff) == (-3 & 0xffffffff, VOLUME)


@pytest.mark.parametrize('category', (0, 4, 7, VOLUME, 0x16, 0x17, 0x18, 0x1a, 0xff))
def test_the_xl_stomp_tile_sees_every_other_category_as_it_is(m4emu, category):
    assert tile_category(m4emu, category, result=5) == (5, category)


def test_the_hx_stomp_module_has_no_tile_hook(m4emu):
    stomp, sym = m4emu.assemble('src/m4/metronome.s', MODS, IDS, inc={'metronome.inc': mt.metronome_inc()})
    xl, xl_sym = m4emu.assemble('src/m4/metronome.s', MODS, IDS, inc={'metronome.inc': mt.metronome_inc(mt.XL)}, layout=pm.XL_MENU)
    assert 'metronome_tile_cat' not in sym and 'metronome_tile_cat' in xl_sym
    assert not hasattr(mt.STOMP, 'tile_calls') and len(stomp) < len(xl)


def test_its_constants_are_the_click_tools():
    asm = open(pm.ROOT + '/src/m4/metronome.s').read()
    assert int(re.search(r'\.equ PRESET_ID, (\d+)', asm).group(1)) == patch_click.PRESET_ID
    assert int(re.search(r'\.equ METRONOME, (0x[0-9a-f]+)', asm).group(1), 16) == mt.METRONOME
    assert int(re.search(r'\.equ PLAIN, (\d+)', asm).group(1)) == patch_click.CATEGORY
    assert mt.NAME == patch_click.DISPLAY.encode() and mt.FLAG == 'HX_CLICK' and not getattr(mt, 'SETTINGS', ())


@pytest.mark.firmware
def test_build_sends_the_add_switchs_category_load_to_the_module(m4emu):
    code, sym = m4emu.assemble('src/m4/metronome.s', MODS, IDS, inc={'metronome.inc': mt.metronome_inc()})
    read, on = built({'HX_CLICK': '1'})
    assert 'metronome' in on
    module = branch_target(mt.ADD_SWITCH, read(mt.ADD_SWITCH, 4)) - sym['metronome_add_cat']
    assert read(module, len(code)) == code
    assert read(mt.ADD_SWITCH + 4, 2) == bytes.fromhex('083b'), 'the stock subs r3, #8 follows'
    assert branch_target(mt.ASSIGN_CATEGORY, read(mt.ASSIGN_CATEGORY, 4)) == module + sym['metronome_assign_cat']
    tramp = branch_target(mt.LED_COLOUR, read(mt.LED_COLOUR, 4))
    assert branch_target(tramp + 8, read(tramp + 8, 4)) == module + sym['metronome_led_colour'], 'movw/movt r12, then b.w'


@pytest.mark.firmware
def test_build_makes_the_unknown_block_category_metronome_with_icon_tempo():
    read, _ = built({'HX_CLICK': '1'})
    rec = read(mt.CATEGORIES + 0x2c * mt.METRONOME, 0x2c)
    assert rec[:0x11].rstrip(b'\0') == rec[0x11:0x1c].rstrip(b'\0') == b'Metronome'
    colour, dim, icon, off = struct.unpack_from('<4I', rec, 0x1c)
    assert (colour, dim, icon) == (0x3cceb5, 0x21665d, pm.ICONS['Icon_Tempo']) and off not in (icon, 0xde)
    assert read(mt.CATEGORIES + 0x2c * 0x18, 0x2c)[:4] == b'None', 'the record before it is stock'


@pytest.mark.firmware
def test_without_the_flag_both_stay_stock():
    read, on = built({})
    assert 'metronome' not in on
    assert read(mt.ADD_SWITCH, 4) == mt.ADD_SWITCH_STOCK
    assert read(mt.CATEGORIES + 0x2c * mt.METRONOME, 0x2c) == mt.UNKNOWN_STOCK
    assert branch_target(mt.ASSIGN_CATEGORY, read(mt.ASSIGN_CATEGORY, 4)) == mt.BLOCK_CATEGORY
    assert read(mt.LED_COLOUR, 4) == mt.LED_COLOUR_STOCK
    assert all(read(site, len(stock)) == stock for _, site, stock, _, _ in mt.CREATED_OFF)


# ---- created off

ON, OFF = 0x28e71000, 0x28e72000    # where a created-off hook's stock trampoline and its off target sit here
NAME_INDEX = {0: 0x1086, 3: 0x108c}  # the Metronome's name index by NAM slots: patch_click.py adds it after NAM A2 Lite's strings


def created_off(m4emu, code, name):
    """A created-off hook's code at CODE in unicorn, the model's name index in r3: (where it went, the r0, r1 and r3 it took there)."""
    m = m4emu.M4(code, CODE)
    m.stub(ON)
    m.stub(OFF)
    m.call(CODE, 0x11, 0x22, 0x33, name)
    (went, regs), = m.log
    return went, (regs[0], regs[1], regs[3])


@pytest.mark.parametrize('name', [0x108c, 0x1086, 0x8a8, 0x661, 0, 0x10000 + 0x108c, 0xffffffff])
def test_a_created_off_hook_sends_its_name_off_and_any_other_on(m4emu, name):
    code = mt.created_off(CODE, ON, OFF, name=0x108c)
    assert created_off(m4emu, code, name) == (OFF if name == 0x108c else ON, (0x11, 0x22, name))


def test_before_patch_click_writes_the_name_every_block_goes_on(m4emu):
    code = mt.created_off(CODE, ON, OFF)
    assert all(created_off(m4emu, code, name)[0] == ON for name in (*range(0, 0x2000, 0x3b), *NAME_INDEX.values()))
    assert mt.NO_NAME > max(NAME_INDEX.values()) + 0x1000


@pytest.mark.firmware
def test_the_hooks_follow_the_stock_lists():
    """Each list tests the model's name index in r3 with `movw r2, #name; cmp r3, r2; beq`, sending the 3 Note and 4 OSC Generators
    (with the loopers by kind) to the off code the hook takes too; the code after the list, which the hook's stock trampoline
    runs, makes the block on. Neither path reads r2 before it sets it."""
    read = reader(stock_e0())
    assert read(0x28dfc646, 4) == bytes.fromhex('0a9b 5b68'), 'ldr r3, [sp, #0x28]; ldr r3, [r3, #4]: the name'
    assert read(0x28dfd1ea, 2) == bytes.fromhex('e369'), 'ldr r3, [r4, #0x1c]: the name'
    for va, name in ((0x28dfc658, 0xaee), (0x28dfc660, 0xad5), (0x28dfd1fa, 0xaee), (0x28dfd202, 0xad5)):
        assert read(va, 6) == pa._encode_thumb_movw(2, name) + bytes.fromhex('9342')
    assert read(0x28dfc666, 2) == bytes.fromhex('27d0'), 'beq 0x28dfc6b8'
    assert read(0x28dfd208, 2) == bytes.fromhex('bad0'), 'beq 0x28dfd180'
    for last, site, stock, off, off_stock in mt.CREATED_OFF:
        assert read(last, 6) == mt.LIST_END and read(site, len(stock)) == stock and read(off, len(off_stock)) == off_stock
    assert read(0x28dfc6b2, 6) == bytes.fromhex('43f00103 03e0'), 'orr r3, r3, #1; b 0x28dfc6c0: on'
    assert read(0x28dfd246, 4) == pm.bl(0x28dfd246, 0x28dfc0b4), 'the on/off setter, with the command\'s on'


@pytest.mark.firmware
def test_build_puts_a_created_off_hook_after_each_list():
    read, _ = built({'HX_CLICK': '1'})
    for _, site, stock, off, _ in mt.CREATED_OFF:
        hook = branch_target(site, read(site, 4))
        code = read(hook, 16)
        tramp = branch_target(hook + 12, code[12:])
        assert code == mt.created_off(hook, tramp, off)
        assert read(tramp, len(stock)) == stock and branch_target(tramp + 4, read(tramp + 4, 4)) == site + 4


@pytest.mark.firmware
def test_xl_created_off_hooks_name_the_metronome(m4emu):
    import l6ia

    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    stock = reader(pa.get_entry_swapped(archive, 0))
    assert stock(0x28e027ce, 4) == bytes.fromhex('00f0 5481')
    assert stock(0x28e03364, 2) == bytes.fromhex('9ed0')
    for last, site, expected, off, off_expected in mt.XL_CREATED_OFF:
        assert stock(last, 6) == mt.LIST_END
        assert stock(site, len(expected)) == expected
        assert stock(off, len(off_expected)) == off_expected
    no_click, _ = pm.menu_entries(lambda n: pa.get_entry_swapped(archive, n), [splash, mt],
                                  {}, IDS, layout=pm.XL_MENU)
    no_click_read = reader(no_click[0])
    for _, site, expected, _, _ in mt.XL_CREATED_OFF:
        assert no_click_read(site, len(expected)) == expected
    entries, _ = pm.menu_entries(lambda n: pa.get_entry_swapped(archive, n), [splash, mt],
                                 {'HX_CLICK': '1'}, IDS, layout=pm.XL_MENU)
    added, info = patch_click.add_click(l6ia.rebuild_archive(archive, entries)[0], log=lambda *_: None)
    out, hooks = patch_click.created_off(added, info['name'], log=lambda *_: None)
    read = reader(pa.get_entry_swapped(out, 0))
    for site, off in ((0x28e027d2, 0x28e027dc), (0x28e03366, 0x28e032a4)):
        hook = branch_target(site, read(site, 4))
        assert hook in hooks
        code = read(hook, 16)
        assert code == mt.created_off(hook, branch_target(hook + 12, code[12:]), off, name=info['name'])
        relocated = mt.created_off(CODE, ON, OFF, name=info['name'])
        assert created_off(m4emu, relocated, info['name'])[0] == OFF
        assert created_off(m4emu, relocated, 0x8a8)[0] == ON


@pytest.mark.firmware
@pytest.mark.parametrize('slots', NAME_INDEX)
def test_patch_click_writes_the_metronomes_name_into_both_hooks(m4emu, monkeypatch, slots):
    """With NAM A2 Lite's strings in Entry 3 or without them (HX_NAM_SLOTS=0, patch_menu.py on the stock file), as build.py
    runs the steps: the hooks then send the Metronome off, and any other block on."""
    import kit_patch_amp as kit
    import l6ia
    import m4cache
    monkeypatch.setenv('HX_NAM_SLOTS', str(slots))
    base = m4cache.image(os.environ['HX_STOMP_HXF'], bool(slots))
    entries, _ = pm.menu_entries(lambda n: pa.get_entry_swapped(base, n), env={'HX_CLICK': '1', 'HX_NAM_SLOTS': str(slots)})
    data, _, _ = l6ia.rebuild_archive(base, entries)
    with pytest.raises(SystemExit, match='found 0 created-off tests'):
        patch_click.created_off(base, NAME_INDEX[slots], log=lambda *a: None)
    added, info = patch_click.add_click(data, log=lambda *a: None)
    out, sites = patch_click.created_off(added, info['name'], log=lambda *a: None)
    assert info['name'] == NAME_INDEX[slots]
    assert kit.find_model(kit.parse_entry3_full(kit.get_entry_swapped(out, 3)), patch_click.NAME)['words'][2] == info['name']
    read = reader(kit.get_entry_swapped(out, 0))
    hooks = [branch_target(site, read(site, 4)) for _, site, _, _, _ in mt.CREATED_OFF]
    assert sites == hooks
    for hook, (_, site, _, off, _) in zip(hooks, mt.CREATED_OFF):
        code = read(hook, 16)
        assert code == mt.created_off(hook, branch_target(hook + 12, code[12:]), off, name=info['name'])
        relocated = mt.created_off(CODE, ON, OFF, name=pa._decode_thumb_movw(code[:4])[1])
        assert created_off(m4emu, relocated, info['name'])[0] == OFF and created_off(m4emu, relocated, 0x8a8)[0] == ON
    with pytest.raises(SystemExit, match='found 0 created-off tests'):
        patch_click.created_off(out, info['name'], log=lambda *a: None)


def assert_hooks_name_the_metronome(data):
    """For a build.py image with HX_CLICK (its pinned builds call this): both created-off hooks test the Metronome's name index
    in its Entry 3, as the steps after tools/patch_click.py leave it."""
    import kit_patch_amp as kit
    name = kit.find_model(kit.parse_entry3_full(kit.get_entry_swapped(data, 3)), patch_click.NAME)['words'][2]
    read = reader(kit.get_entry_swapped(data, 0))
    for _, site, _, off, _ in mt.CREATED_OFF:
        hook = branch_target(site, read(site, 4))
        code = read(hook, 16)
        assert code == mt.created_off(hook, branch_target(hook + 12, code[12:]), off, name=name), f'the hook at {site:#x}'

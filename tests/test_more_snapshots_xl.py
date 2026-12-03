"""XL-only More Snapshots patch and assembly checks."""
import os
import struct

import pytest

import features
import image_store
import patch_amp as pa
import patch_menu as pm
import setting_ids
from features import long_press, more_snapshots as ms
from firmware import branch_target, reader

MODS = features.load()
IDS = setting_ids.by_name()


def test_xl_snapshot_bank_setting_is_not_exposed():
    assert pm.feature_settings(ms, pm.XL_MENU) == ()
    assert pm.feature_settings(ms, pm.STOMP_MENU) == ms.SETTINGS


def test_xl_snapshot_module_allocates_four_extra_records(m4emu):
    code, symbols = m4emu.assemble('src/m4/more_snapshots.s', MODS, IDS,
                                   inc={'snapshots.inc': ms.snapshots_inc(ms.XL)}, layout=pm.XL_MENU)
    assert symbols['snaps_staged'] - symbols['snaps_shadow'] == 4 * ms.XL.record
    assert len(code) >= symbols['snaps_staged'] + 4 * ms.XL.record


@pytest.mark.parametrize('value', range(10))
def test_xl_cc_handler_keeps_stock_epilogue(m4emu, value):
    code, symbols = m4emu.assemble('src/m4/more_snapshots.s', MODS, IDS,
                                   inc={'snapshots.inc': ms.snapshots_inc(ms.XL)}, layout=pm.XL_MENU)
    address, manager = 0x28e60000, 0x28470000
    machine = m4emu.M4(code, address)
    selected, done = [], []
    machine.stub(ms.XL.manager_get, lambda m: m.reg('r0', manager))
    machine.stub(ms.XL.select, lambda m: selected.append((m.reg('r0'), m.reg('r1'))))
    machine.stub(ms.XL.cc_done, lambda m: done.append((m.reg('r0'), m.reg('r1'))))
    machine.u8(manager + ms.XL.cur, 1)
    machine.u8(address + symbols['snaps_data'], value // 4 if value < 8 else 0)
    machine.u8(address + symbols['snaps_data'] + 1, 1)
    machine.call(address + symbols['snaps_xl_cc69'], 69, value)
    assert selected == [(manager, value % 4 if value < 8 else 2 if value == 8 else 0)]
    assert done == [(69, value)]


@pytest.mark.parametrize('value', [10, 127])
def test_xl_cc_handler_passes_other_values_to_stock(m4emu, value):
    code, symbols = m4emu.assemble('src/m4/more_snapshots.s', MODS, IDS,
                                   inc={'snapshots.inc': ms.snapshots_inc(ms.XL)}, layout=pm.XL_MENU)
    address = 0x28e60000
    machine = m4emu.M4(code, address)
    calls = []
    machine.stub(ms.XL.cc_remainder, lambda m: calls.append((m.reg('r0'), m.reg('r1'))))
    machine.call(address + symbols['snaps_xl_cc69'], 69, value)
    assert calls == [(69, value)]


@pytest.mark.firmware
def test_xl_more_snapshots_registers_native_hooks_and_builds_through_gate():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    load = lambda index: pa.get_entry_swapped(archive, index)
    patch = pm.Patch(load(0), MODS, IDS, load=load, layout=pm.XL_MENU)
    patch.owner = 'more_snapshots'
    ms.apply(patch)
    snapshot_action = patch.modules['src/m4/more_snapshots.s']['snaps_xl_action']
    patch.owner = 'long_press'
    long_press.apply_xl(patch)
    long_press_module = patch.modules[long_press.XL_MODULE]
    long_press_size = patch.next() - long_press_module.va
    engine = pm.add_preset_keys(patch)
    patch.finish_chains()
    read = reader(patch.entry0())
    assert engine is not None
    assert [branch_target(site, read(site, 4)) for site, _, handler in pm.XL_MENU.preset_calls] == [
        engine[handler] for _, _, handler in pm.XL_MENU.preset_calls]
    for site, stock in ms.XL.select_sites:
        assert branch_target(site, read(site, 4)) != stock
    module = patch.modules['src/m4/more_snapshots.s']
    assert struct.pack('<I', snapshot_action | 1) in read(long_press_module.va, long_press_size)
    assert branch_target(ms.XL.next_cur[0], read(ms.XL.next_cur[0], 4)) == module['snaps_next_cur']
    assert branch_target(ms.XL.prev_cur[0], read(ms.XL.prev_cur[0], 4)) == module['snaps_prev_cur']
    assert set(patch.output()) == {0, 7, 8}

    output, enabled = pm.menu_entries(load, MODS, {'HX_MORE_SNAPSHOTS': '1'}, IDS, layout=pm.XL_MENU)
    assert 'more_snapshots' in [features.name(feature) for feature in enabled]
    assert set(output) == {0, 7, 8}


@pytest.mark.firmware
def test_xl_play_tiles_append_four_numbered_snapshots():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    entry7, entry8 = pa.get_entry_swapped(archive, 7), pa.get_entry_swapped(archive, 8)
    items, records, originals, variants = ms.xl_play_tiles(entry7, entry8)
    assert len(items) == len(records) == len(originals) == len(variants) == 24
    assert len(set(originals)) == 24
    updated7 = image_store.append_records(entry7, records)
    updated8 = image_store.append_items(entry8, items)
    for original, variant in zip(originals, variants):
        source = image_store.image_at(entry7, entry8, original)
        appended = image_store.image_at(updated7, updated8, variant)
        assert (appended.width, appended.height, appended.bpp) == (source.width, source.height, source.bpp)
        assert appended.item != source.item

"""XL-only More Snapshots patch and assembly checks."""
import os
import struct

import pytest
import unicorn

import features
import image_store
import patch_amp as pa
import patch_menu as pm
import setting_ids
from features import long_press, more_snapshots as ms
from firmware import branch_target, reader
from test_more_snapshots import chain_handlers

MODS = features.load()
IDS = setting_ids.by_name()


def test_xl_snapshot_bank_setting_is_not_exposed():
    assert pm.feature_settings(ms, pm.XL_MENU) == ()
    assert pm.feature_settings(ms, pm.STOMP_MENU) == ms.SETTINGS


def test_xl_snapshot_module_allocates_four_extra_records(m4emu):
    code, symbols = m4emu.assemble(ms.XL_MODULE, MODS, IDS,
                                   inc={'snapshots.inc': ms.snapshots_inc()}, layout=pm.XL_MENU)
    assert symbols['snaps_staged'] - symbols['snaps_shadow'] == 4 * ms.XL.record
    assert len(code) >= symbols['snaps_staged'] + 4 * ms.XL.record


@pytest.mark.parametrize('value', range(10))
def test_xl_cc_handler_keeps_stock_epilogue(m4emu, value):
    code, symbols = m4emu.assemble(ms.XL_MODULE, MODS, IDS,
                                   inc={'snapshots.inc': ms.snapshots_inc()}, layout=pm.XL_MENU)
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
    code, symbols = m4emu.assemble(ms.XL_MODULE, MODS, IDS,
                                   inc={'snapshots.inc': ms.snapshots_inc()}, layout=pm.XL_MENU)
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
    snapshot_action = patch.modules[ms.XL_MODULE]['snaps_xl_action']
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
    module = patch.modules[ms.XL_MODULE]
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


@pytest.mark.parametrize('bank_b', [0, 1])
def test_xl_medium_tile_lookup_takes_the_bank_b_variant(m4emu, bank_b):
    originals, variants = tuple(range(0x110, 0x128)), tuple(range(0x240, 0x258))
    code, symbols = m4emu.assemble(ms.XL_MODULE, MODS, IDS,
                                   inc={'snapshots.inc': ms.snapshots_inc(originals, variants)}, layout=pm.XL_MENU)
    address, table = 0x28e60000, 0x28470000
    machine = m4emu.M4(code, address)
    machine.u8(address + symbols['snaps_data'], bank_b)
    machine.u32(table + 0x1006 * 4, originals[5])     # call() hands r6 = 0x1006 over as the tile index
    machine.reg('r12', 0x1c)
    machine.call(address + symbols['snaps_xl_play_lookup_medium'], 0x10, 0x11, table, 0x13)
    assert machine.reg('r1') == (variants[5] if bank_b else originals[5])
    assert [machine.reg(r) for r in ('r0', 'r2', 'r3', 'r12')] == [0x10, table, 0x13, 0x1c]


def xl_snapshot_patch(path):
    archive = pa.load_l6ia_from_any(path)[0]
    load = lambda index: pa.get_entry_swapped(archive, index)
    patch = pm.Patch(load(0), MODS, IDS, load=load, layout=pm.XL_MENU)
    patch.owner = 'more_snapshots'
    ms.apply(patch)
    pm.add_preset_keys(patch)
    patch.finish_chains()
    return patch, load


@pytest.mark.firmware
def test_xl_recalls_stay_stock_and_tile_sets_take_bank_b():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    patch, _ = xl_snapshot_patch(path)
    read = reader(patch.entry0())
    module = patch.modules[ms.XL_MODULE]
    for site, stock in ms.XL.recall_sites:
        assert branch_target(site, read(site, 4)) == stock
    for fn in (0x28dea140, 0x28de7a60):     # the parser and the snapshot reset stay stock: HX Edit's write-back keeps bank B
        assert read(fn, 4) == bytes.fromhex('2de9f04f')
    assert branch_target(0x28dca876, read(0x28dca876, 4)) == module['snaps_xl_play_set']
    site, _ = ms.XL_PLAY_LOOKUP_MEDIUM
    assert branch_target(site, read(site, 4)) == module['snaps_xl_play_lookup_medium']


@pytest.mark.firmware
def test_xl_snapshot_blink_keeps_the_bank_b_tile_lit(m4emu):
    """Stock Snapshot mode's blink tick (Snapsht Mode 0, unused snapshots) sets the lit tile in both phases: both must be bank B's."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    patch, load = xl_snapshot_patch(path)
    e0 = patch.entry0()
    segments = [s for s in pa._parse_e0_segments(e0) if 0x28000000 <= s[3] < 0x29000000]
    machine = m4emu.M4(bytes(e0[segments[0][1]:segments[0][1] + segments[0][2]]), segments[0][3])
    for segment in segments[1:]:
        machine.load(segment[3], bytes(e0[segment[1]:segment[1] + segment[2]]))
    names = image_store.names(load(7))
    manager, widgets, ui = 0x28470000, 0x28480000, 0x28490000
    lit = names.index(b'Play_Snapshot2Sel')
    sets = []

    def snapsht_mode(m):
        m.u32(m.reg('r1'), 2)
        m.u32(m.reg('r1') + 4, 0)
    machine.stub(0x28e25c70, snapsht_mode)
    machine.stub(0x28d98cf8, lambda m: m.reg('r0', 1))
    machine.stub(0x28d98cb4, lambda m: m.reg('r0', ui))
    machine.stub(0x28d98c34, lambda m: m.reg('r0', manager))
    for fn in (0x28e2ae88, 0x28e2afc8, 0x28e2af10, 0x28dbb630, 0x28df6294, 0x28df6338):
        machine.stub(fn)
    machine.stub(0x28e2ade0, lambda m: sets.append(m.reg('r1')))
    machine.u8(ui + 0x41, 0)
    machine.u8(ui + 0x4d, 2)
    machine.u8(manager + ms.XL.cur, 1)
    machine.u8(patch.modules[ms.XL_MODULE]['snaps_data'], 1)
    shown = []
    for counter in (0x63, 0x4f):        # the tick before each phase: 0 lights every tile, 0x50 blanks all but the lit one
        sets.clear()
        machine.u8(widgets + 6, 0)
        machine.u32(widgets + 8, 1)
        machine.u32(widgets + 0xc, counter)
        machine.call(0x28dca644, 0, widgets)
        assert len(sets) == 4
        shown.append(sets[1])
    assert shown[0] == shown[1] != lit
    assert shown[0] >= len(names)


MATCH_AT, MATCH_MANAGER = 0x28e60000, 0x28470000
SWITCH_ENTRIES, CONTROLLER_ENTRIES = 0x1e8, 0x28


def switch_entry(slot, value):
    return bytes([slot]) + bytes([value]) * 8


def match_machine(m4emu, select=lambda m: m.reg('r0', 1)):
    code, symbols = m4emu.assemble(ms.XL_MODULE, MODS, IDS,
                                   inc={'snapshots.inc': ms.snapshots_inc()}, layout=pm.XL_MENU)
    machine = m4emu.M4(code, MATCH_AT)
    machine.stub(ms.XL.select, select)
    machine.stub(ms.XL.redraw)
    machine.u8(MATCH_AT + symbols['snaps_data'] + 1, 1)     # bank B already made: the flip only swaps
    return machine, symbols


def manager_record(k):
    return MATCH_MANAGER + 0xc + k * ms.XL.record


def flip(machine, symbols):
    machine.call(MATCH_AT + symbols['snaps_flip'], MATCH_MANAGER, 0)


@pytest.mark.parametrize('marked', [False, True])
def test_xl_flip_keeps_footswitch_entries_in_step_with_the_live_bank(m4emu, marked):
    machine, symbols = match_machine(m4emu)
    shadow = MATCH_AT + symbols['snaps_shadow']
    machine.u8(MATCH_MANAGER + ms.XL.switches, 2)
    for k in range(ms.XL.native):
        live, stored = manager_record(k), shadow + k * ms.XL.record      # bank A live; bank B saved before slot 7 was assigned
        machine.write(live + SWITCH_ENTRIES, switch_entry(0, 0xa0 + k) + switch_entry(7, 0xa8 + k))
        machine.write(stored + SWITCH_ENTRIES, switch_entry(0, 0xb0 + k) + switch_entry(0xff, 0))
    if marked:
        machine.call(MATCH_AT + symbols['snaps_removing'], MATCH_MANAGER, 0)
    flip(machine, symbols)
    for k in range(ms.XL.native):
        first = 0xa0 + k if marked else 0xb0 + k     # a slot stock replaced in the live bank takes the live bank's entry
        assert machine.read(manager_record(k) + SWITCH_ENTRIES, 18) == switch_entry(0, first) + switch_entry(7, 0xa8 + k)
    assert machine.read(MATCH_AT + symbols['snaps_data'] + 8, 2) == bytes(2)


def test_xl_flip_takes_the_live_banks_controller_entries_where_keys_differ(m4emu):
    machine, symbols = match_machine(m4emu)
    shadow = MATCH_AT + symbols['snaps_shadow']
    machine.u8(MATCH_MANAGER + ms.XL.controllers, 2)
    for k in range(ms.XL.native):
        machine.write(manager_record(k) + CONTROLLER_ENTRIES, bytes([1, 0x11, 0, 0, 0, 0, k]) + bytes([2, 0x22, 0, 0, 0, 0, k]))
        machine.write(shadow + k * ms.XL.record + CONTROLLER_ENTRIES,
                      bytes([1, 0x55, 0, 0, 0, 0, k]) + bytes([9, 0x99, 0, 0, 0, 0, k]))
    flip(machine, symbols)
    for k in range(ms.XL.native):
        assert machine.read(manager_record(k) + CONTROLLER_ENTRIES, 14) == (
            bytes([1, 0x55, 0, 0, 0, 0, k]) + bytes([2, 0x22, 0, 0, 0, 0, k]))


def test_xl_removal_marks_only_command_center_slots(m4emu):
    machine, symbols = match_machine(m4emu)
    marked = MATCH_AT + symbols['snaps_data'] + 8
    for slot in (0, 13, 14, 0xff):
        machine.call(MATCH_AT + symbols['snaps_removing'], MATCH_MANAGER, slot)
    assert machine.read(marked, 2) == struct.pack('<H', 1 | 1 << 13)
    machine.call(MATCH_AT + symbols['snaps_loaded'])
    assert machine.read(marked, 2) == bytes(2)


@pytest.mark.parametrize('handler', [handler for _, _, handler in ms.XL.sends])
@pytest.mark.parametrize('saving', [0, 1])
def test_xl_select_sends_nothing_during_a_saves_flips(m4emu, handler, saving):
    code, symbols = m4emu.assemble(ms.XL_MODULE, MODS, IDS,
                                   inc={'snapshots.inc': ms.snapshots_inc()}, layout=pm.XL_MENU)
    machine = m4emu.M4(code, MATCH_AT)
    target = next(target for _, target, name in ms.XL.sends if name == handler)
    sent = []
    machine.stub(target, lambda m: sent.append([m.reg(f'r{i}') for i in range(4)]))
    machine.u8(MATCH_AT + symbols['snaps_data'] + 2, saving)
    machine.call(MATCH_AT + symbols[handler], 10, 11, 12, 13)
    assert sent == ([] if saving else [[10, 11, 12, 13]])


def test_xl_save_keeps_saving_through_the_flip_back(m4emu):
    during = []
    machine, symbols = match_machine(m4emu, lambda m: (during.append(m.read(data + 2, 1)[0]), m.reg('r0', 1)))
    data = MATCH_AT + symbols['snaps_data']
    machine.stub(ms.XL.manager_get, lambda m: m.reg('r0', MATCH_MANAGER))
    machine.u8(data, 1)
    machine.call(MATCH_AT + symbols['snaps_saving'])
    machine.call(MATCH_AT + symbols['snaps_saved'])
    assert during == [1, 1]
    assert machine.read(data, 3) == bytes([1, 1, 0])


@pytest.mark.parametrize('reassigned', [False, True])
def test_xl_save_in_bank_a_brings_the_waiting_bank_in_step(m4emu, reassigned):
    selects = []
    machine, symbols = match_machine(m4emu, lambda m: (selects.append(m.reg('r1')), m.reg('r0', 1)))
    machine.stub(ms.XL.manager_get, lambda m: m.reg('r0', MATCH_MANAGER))
    shadow = MATCH_AT + symbols['snaps_shadow']
    machine.u8(MATCH_MANAGER + ms.XL.switches, 2)
    for k in range(ms.XL.native):
        machine.write(manager_record(k) + SWITCH_ENTRIES, switch_entry(0, 0xa0 + k) + switch_entry(7, 0xa8 + k))
        machine.write(shadow + k * ms.XL.record + SWITCH_ENTRIES, switch_entry(0, 0xb0 + k) + switch_entry(0xff, 0))
    live = [machine.read(manager_record(k), ms.XL.record) for k in range(ms.XL.native)]
    if reassigned:
        machine.call(MATCH_AT + symbols['snaps_removing'], MATCH_MANAGER, 0)
    machine.call(MATCH_AT + symbols['snaps_saving'])
    for k in range(ms.XL.native):
        first = 0xa0 + k if reassigned else 0xb0 + k
        assert machine.read(shadow + k * ms.XL.record + SWITCH_ENTRIES, 18) == switch_entry(0, first) + switch_entry(7, 0xa8 + k)
    assert machine.read(MATCH_AT + symbols['snaps_data'] + 8, 2) == bytes(2)
    machine.call(MATCH_AT + symbols['snaps_saved'])
    assert [machine.read(manager_record(k), ms.XL.record) for k in range(ms.XL.native)] == live
    assert selects == [] and machine.read(MATCH_AT + symbols['snaps_data'], 3) == bytes([0, 1, 0])
    flip(machine, symbols)
    for k in range(ms.XL.native):
        first = 0xa0 + k if reassigned else 0xb0 + k
        assert machine.read(manager_record(k) + SWITCH_ENTRIES, 18) == switch_entry(0, first) + switch_entry(7, 0xa8 + k)


def test_xl_save_in_bank_a_without_bank_b_changes_nothing(m4emu):
    machine, symbols = match_machine(m4emu)
    machine.stub(ms.XL.manager_get, lambda m: m.reg('r0', MATCH_MANAGER))
    machine.u8(MATCH_AT + symbols['snaps_data'] + 1, 0)
    machine.u8(MATCH_MANAGER + ms.XL.switches, 1)
    machine.write(manager_record(0) + SWITCH_ENTRIES, switch_entry(3, 0x33))
    size = symbols['snaps_staged'] + ms.XL.extra * ms.XL.record
    before = machine.read(MATCH_AT, size), machine.read(manager_record(0), ms.XL.native * ms.XL.record)
    machine.call(MATCH_AT + symbols['snaps_saving'])
    machine.call(MATCH_AT + symbols['snaps_saved'])
    assert (machine.read(MATCH_AT, size), machine.read(manager_record(0), ms.XL.native * ms.XL.record)) == before


@pytest.mark.firmware
def test_xl_removal_and_select_sends_are_hooked():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    patch, _ = xl_snapshot_patch(path)
    read = reader(patch.entry0())
    module = patch.modules[ms.XL_MODULE]
    fn, _ = ms.XL.remove
    stub = branch_target(fn, read(fn, 4))
    assert read(stub, 6) == bytes.fromhex('7fb5 9de80f00')         # the chain stub: push {r0-r6,lr}; ldm sp, {r0-r3}
    assert branch_target(stub + 6, read(stub + 6, 4)) == module['snaps_removing']
    for site, _target, handler in ms.XL.sends:
        assert branch_target(site, read(site, 4)) == module[handler]
    assert branch_target(ms.XL_CC69_OUT_CALL, read(ms.XL_CC69_OUT_CALL, 4)) == module['snaps_cc69_out']


@pytest.mark.parametrize('bank', [0, 1])
@pytest.mark.parametrize('saving', [0, 1])
@pytest.mark.parametrize('index', range(4))
def test_xl_cc_69_out_sends_5_to_8_as_4_to_7(m4emu, bank, saving, index):
    """Select's CC 69 out gets 4 more in bank B, as CC 69 in reads 4..7; a save's flips send none."""
    code, symbols = m4emu.assemble(ms.XL_MODULE, MODS, IDS,
                                   inc={'snapshots.inc': ms.snapshots_inc()}, layout=pm.XL_MENU)
    machine = m4emu.M4(code, MATCH_AT)
    sent = []
    machine.stub(ms.XL_CC69_POST, lambda m: sent.append(m.reg('r0')))
    machine.u8(MATCH_AT + symbols['snaps_data'], bank)
    machine.u8(MATCH_AT + symbols['snaps_data'] + 2, saving)
    machine.call(MATCH_AT + symbols['snaps_cc69_out'], index)
    assert sent == ([] if saving else [index + 4 * bank])


@pytest.mark.parametrize('start', [0, 1])
def test_xl_flip_selects_with_byte_0_on_the_bank_it_selects_in(m4emu, start):
    """The XL's cross flips byte 0 before its select, so the select's CC 69 out reads the incoming bank."""
    seen = []
    machine, symbols = match_machine(m4emu, lambda m: (seen.append(m.read(data, 1)[0]), m.reg('r0', 1)))
    data = MATCH_AT + symbols['snaps_data']
    machine.u8(data, start)
    flip(machine, symbols)
    assert seen == [start ^ 1]


@pytest.mark.firmware
def test_xl_cc_69_out_hook_follows_the_stock_code():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    read = reader(pa.get_entry_swapped(pa.load_l6ia_from_any(path)[0], 0))
    assert branch_target(ms.XL_CC69_OUT_CALL, read(ms.XL_CC69_OUT_CALL, 4)) == ms.XL_CC69_POST
    assert read(ms.XL_CC69_OUT_CALL - 2, 2) == bytes.fromhex('5846'), 'mov r0, fp: the index'
    assert read(ms.XL_CC69_POST + 0x1c, 4) == bytes.fromhex('40f60253'), 'movw r3, #0xd02'
    assert read(0x28d98470, 2) == bytes.fromhex('2a79') and read(0x28d98480, 2) == bytes.fromhex('4523'), (
        'ldrb r2, [r5, #4]; movs r3, #0x45')


def test_xl_every_way_to_a_snapshot_sends_its_own_cc_69_value(m4emu):
    """The lit one again, a press within bank B, CC 69's values and next across the banks send 0..3 for 1..4 and 4..7 for 5..8; a
    save's two flips send nothing, in either bank."""
    posts = []

    def select(m):
        posts.append((m.reg('r1'), m.read(data, 3)))
        m.u8(MATCH_MANAGER + ms.XL.cur, m.reg('r1'))
        m.reg('r0', 1)

    machine, symbols = match_machine(m4emu, select)
    data = MATCH_AT + symbols['snaps_data']
    sent = []
    machine.stub(ms.XL_CC69_POST, lambda m: sent.append(m.reg('r0')))
    machine.stub(ms.XL.manager_get, lambda m: m.reg('r0', MATCH_MANAGER))
    machine.stub(ms.XL.cc_done)

    def run(sym, *args):
        posts.clear()
        machine.call(MATCH_AT + symbols[sym], *args)
        kept = machine.read(data, 3)
        sent.clear()
        for index, state in posts:
            machine.write(data, state)
            machine.call(MATCH_AT + symbols['snaps_cc69_out'], index)
        machine.write(data, kept)
        return list(sent)

    steps = ((('snaps_select', MATCH_MANAGER, 0), [4]), (('snaps_select', MATCH_MANAGER, 2), [6]),
             (('snaps_xl_cc69', 69, 1), [1]), (('snaps_xl_cc69', 69, 7), [7]), (('snaps_xl_cc69', 69, 8), [0]),
             (('snaps_saving',), []), (('snaps_saved',), []), (('snaps_select', MATCH_MANAGER, 0), [4]),
             (('snaps_saving',), []), (('snaps_saved',), []), (('snaps_select', MATCH_MANAGER, 1), [5]))
    for i, ((sym, *args), expected) in enumerate(steps):
        assert run(sym, *args) == expected, f'step {i}'


def test_xl_bank_flip_repaints_play_on_redraws_first_list(m4emu):
    """XL Play (the main view 0x2812b5e8) registers on REDRAW's first list, so a flip asks for (1, 0), as stock's label update does."""
    code, symbols = m4emu.assemble(ms.XL_MODULE, MODS, IDS,
                                   inc={'snapshots.inc': ms.snapshots_inc()}, layout=pm.XL_MENU)
    address, manager = 0x28e60000, 0x28470000
    machine = m4emu.M4(code, address)
    selected, redraws = [], []
    machine.stub(ms.XL.select, lambda m: (selected.append(m.reg('r1')), m.reg('r0', 1)))
    machine.stub(ms.XL.redraw, lambda m: redraws.append((m.reg('r0'), m.reg('r1'))))
    machine.u8(manager + ms.XL.cur, 2)
    machine.u8(manager + ms.XL.busy, 0)
    machine.u8(address + symbols['snaps_data'] + 1, 1)      # bank B already waiting in snaps_shadow
    machine.call(address + symbols['snaps_select'], manager, 2)
    assert selected == [2]
    assert redraws == [(1, 0)]
    assert machine.read(address + symbols['snaps_data'], 1) == b'\x01'


@pytest.mark.firmware
def test_xl_play_is_registered_on_redraws_first_list():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    read = reader(pa.get_entry_swapped(archive, 0))
    redraw = ms.XL.redraw & ~1
    u32 = lambda address: struct.unpack('<I', read(address, 4))[0]
    assert (u32(0x28d99a3c), u32(0x28d99a44)) == (0x2812b5e8, 0x28dcc98d)     # the main view and its paint, as registered
    assert branch_target(0x28d9983e, read(0x28d9983e, 4)) == 0x28dbb6bc       # by the first list's registration
    assert [u32(redraw + 0x40), u32(0x28dbb230)] == [0x281f5778, 0x281f5d7c]  # REDRAW's first flag, and the list it walks
    assert u32(0x28dbb714) == 0x281f5d7c                                    # the list head that registration appends to
    assert read(0x28dcc8dc, 4) == bytes.fromhex('00210120')                  # stock's label update ends REDRAW(1, 0)
    assert branch_target(0x28dcc8e0, read(0x28dcc8e0, 4)) == redraw


PLAY, PLAY_VIEW, CUR_VIEW = 0x2812b5e8, 8, 0x28128558     # Play (the main view), its number, the current view's number
COLOUR, RELAYOUT_AT = 0x26c, 10                             # a record's colour (0x28de8dbc), RELAYOUT in snaps_data


def tick_machine(m4emu, select=lambda m: m.reg('r0', 1), during_layout=lambda m: None):
    """match_machine with the tick's view check (on Play unless view[0] says otherwise) and Play's getter stubbed, and the tile
    layout logging (its view, the four records' colours) as it reads them."""
    machine, symbols = match_machine(m4emu, select)
    view, layouts = [PLAY_VIEW], []
    machine.stub(ms.XL_VIEW_IS, lambda m: m.reg('r0', int(m.reg('r0') == view[0])))
    machine.stub(ms.XL_PLAY_GET, lambda m: m.reg('r0', PLAY))
    machine.stub(ms.XL_TILES, lambda m: (layouts.append((m.reg('r0'), colours(m))), during_layout(m)))
    machine.stub(ms.XL.manager_get, lambda m: m.reg('r0', MATCH_MANAGER))
    return machine, symbols, view, layouts


def colours(machine):
    return [machine.read(manager_record(k) + COLOUR, 1)[0] for k in range(ms.XL.native)]


def two_banks(machine, symbols, live, waiting):
    shadow = MATCH_AT + symbols['snaps_shadow']
    for k in range(ms.XL.native):
        machine.u8(manager_record(k) + COLOUR, live + k)
        machine.u8(shadow + k * ms.XL.record + COLOUR, waiting + k)


def tick(machine, symbols):
    machine.call(MATCH_AT + symbols['snaps_xl_tick'], 0, 0x28730000)


@pytest.mark.parametrize('lit', range(4))
def test_xl_cross_lays_plays_tiles_out_again_from_the_records_put_back(m4emu, lit):
    """While a cross's select runs, record j holds the outgoing record, so select's own tile layout, when it runs then from another
    task, draws tile j from it. The next footswitch tick on Play lays the tiles out again from the records put back."""
    during = []
    machine, symbols, _, layouts = tick_machine(m4emu, lambda m: (during.append(colours(m)), m.reg('r0', 1)))
    data = MATCH_AT + symbols['snaps_data']
    two_banks(machine, symbols, 0xa0, 0xb0)
    machine.u8(MATCH_MANAGER + ms.XL.cur, lit)
    machine.call(MATCH_AT + symbols['snaps_select'], MATCH_MANAGER, lit)
    stand_in = [0xb0 + k for k in range(4)]
    stand_in[1 if lit == 0 else 0] = 0xa0 + lit
    assert during == [stand_in] and layouts == []
    assert machine.read(data, 1) == b'\x01' and machine.read(data + RELAYOUT_AT, 1) == b'\x01'
    tick(machine, symbols)
    assert layouts == [(PLAY, [0xb0 + k for k in range(4)])]
    assert [c[:2] for c in machine.calls(ms.XL.redraw)] == [(1, 0), (1, 0)], "the cross's repaint, then the layout's"
    assert machine.read(data + RELAYOUT_AT, 1) == b'\x00'
    tick(machine, symbols)
    assert len(layouts) == 1


@pytest.mark.parametrize('lit', [0, 2])
def test_xl_cross_marks_the_layout_due_only_once_record_j_is_put_back(m4emu, lit):
    """A tick from another task between the mark and record j's restore would lay out from the stand-in and clear the mark, and
    nothing would lay the tiles out again: the mark must still be clear while select runs and when record j is put back."""
    seen = {}
    machine, symbols, _, _ = tick_machine(m4emu, lambda m: (seen.setdefault('select', relayout(m)), m.reg('r0', 1)))
    data, temp = MATCH_AT + symbols['snaps_data'], MATCH_AT + symbols['snaps_temp']
    relayout = lambda m: m.read(data + RELAYOUT_AT, 1)[0]
    restores = []
    machine.uc.hook_add(unicorn.UC_HOOK_CODE,
                        lambda uc, addr, size, _: restores.append(relayout(machine)) if machine.reg('r1') == temp else None,
                        begin=MATCH_AT + symbols['snaps_copy'], end=MATCH_AT + symbols['snaps_copy'])
    two_banks(machine, symbols, 0xa0, 0xb0)
    machine.u8(MATCH_MANAGER + ms.XL.cur, lit)
    machine.call(MATCH_AT + symbols['snaps_select'], MATCH_MANAGER, lit)
    assert seen == {'select': 0} and restores and set(restores) == {0}, 'clear while select runs and when record j is put back'
    assert relayout(machine) == 1


@pytest.mark.parametrize('relayout, saving, view, laid_out, left', [
    (0, 0, PLAY_VIEW, False, 0), (1, 0, PLAY_VIEW, True, 0), (1, 0, 4, False, 1), (1, 1, PLAY_VIEW, False, 1)],
    ids=['none due', 'due on Play', 'due away from Play', "due between a save's flips"])
def test_xl_tick_lays_the_tiles_out_only_when_due_on_play_outside_a_saves_flips(m4emu, relayout, saving, view, laid_out, left):
    machine, symbols, current, layouts = tick_machine(m4emu)
    data = MATCH_AT + symbols['snaps_data']
    current[0] = view
    machine.u8(data + 2, saving)
    machine.u8(data + RELAYOUT_AT, relayout)
    tick(machine, symbols)
    assert len(layouts) == int(laid_out) and len(machine.calls(ms.XL.redraw)) == int(laid_out)
    assert [c[0] for c in machine.calls(ms.XL_VIEW_IS)] == ([PLAY_VIEW] if relayout and not saving else [])
    assert machine.read(data + RELAYOUT_AT, 1) == bytes([left])
    if left and not saving:
        current[0] = PLAY_VIEW
        tick(machine, symbols)
        assert len(layouts) == 1 and machine.read(data + RELAYOUT_AT, 1) == b'\x00', "laid out on Play's return"


def test_xl_save_in_bank_b_lays_the_tiles_out_once_after_its_flip_back(m4emu):
    machine, symbols, _, layouts = tick_machine(m4emu)
    data = MATCH_AT + symbols['snaps_data']
    two_banks(machine, symbols, 0xb0, 0xa0)
    machine.write(data, bytes([1, 1]))
    machine.u8(MATCH_MANAGER + ms.XL.cur, 2)
    machine.call(MATCH_AT + symbols['snaps_saving'])
    tick(machine, symbols)
    assert layouts == [] and machine.read(data, 3) == bytes([0, 1, 1])
    machine.call(MATCH_AT + symbols['snaps_saved'])
    tick(machine, symbols)
    tick(machine, symbols)
    assert layouts == [(PLAY, [0xb0 + k for k in range(4)])]


def test_xl_cross_during_the_tiles_layout_lays_them_out_again(m4emu):
    """A cross in another task while the tick's layout reads the records stores RELAYOUT after the tick cleared it."""
    machine, symbols, _, layouts = tick_machine(m4emu, during_layout=lambda m: m.u8(data + RELAYOUT_AT, 1))
    data = MATCH_AT + symbols['snaps_data']
    machine.u8(data + RELAYOUT_AT, 1)
    tick(machine, symbols)
    assert len(layouts) == 1 and machine.read(data + RELAYOUT_AT, 1) == b'\x01'
    tick(machine, symbols)
    assert len(layouts) == 2


@pytest.mark.firmware
@pytest.mark.parametrize('view, relayout', [(PLAY_VIEW, 1), (4, 1), (PLAY_VIEW, 0)])
def test_xl_built_footswitch_tick_lays_plays_tiles_out_after_a_cross(m4emu, view, relayout):
    """The build chains snaps_xl_tick after the stock footswitch tick; stock's view check and Play's getter run as built."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    patch, _ = xl_snapshot_patch(path)
    machine, read = xl_machine(m4emu, patch)
    module = patch.modules[ms.XL_MODULE]
    stub = struct.unpack('<I', read(ms.XL_TICK_LIT, 4))[0]
    assert stub & 1 and stub != ms.XL_TICK
    assert chain_handlers(read, stub & ~1, 0, 1) == ([], [module['snaps_xl_tick']])
    for fn in (ms.XL_TICK, ms.XL_TILES, ms.XL.redraw):
        machine.stub(fn)
    machine.u8(CUR_VIEW, view)
    machine.u8(module['snaps_data'] + RELAYOUT_AT, relayout)
    machine.call(stub, 0x11, 0x28128e90)
    assert [c[:2] for c in machine.calls(ms.XL_TICK)] == [(0x11, 0x28128e90)]
    laid_out = view == PLAY_VIEW and relayout
    assert [c[0] for c in machine.calls(ms.XL_TILES)] == ([PLAY] if laid_out else [])
    assert [c[:2] for c in machine.calls(ms.XL.redraw)] == ([(1, 0)] if laid_out else [])


@pytest.mark.firmware
def test_xl_stock_footswitch_tick_view_check_play_and_its_tile_layout():
    """The addresses snaps_xl_tick calls, in the stock XL firmware: the footswitch tick registered with the footswitch handler and
    dropped with it, the view check, Play's getter, and the tile layout that stock runs after a select's event and in the footswitch
    object's message handler (0x28ddadb0) after VIEW_IS(8), followed by REDRAW(1, 0)."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    read = reader(pa.get_entry_swapped(pa.load_l6ia_from_any(path)[0], 0))
    u32 = lambda address: struct.unpack('<I', read(address, 4))[0]
    view_is, play_get, tiles, redraw = ms.XL_VIEW_IS & ~1, ms.XL_PLAY_GET & ~1, ms.XL_TILES & ~1, ms.XL.redraw & ~1
    assert u32(ms.XL_TICK_LIT) == ms.XL_TICK and u32(long_press.XL_LISTENER) == long_press.XL_HANDLER | 1
    assert read(0x28ddb23c, 4) == bytes.fromhex('464b4749') and read(u32(0x28ddb35c), 8) == b'fspv-sw\0'
    assert read(0x28ddb246, 4) == bytes.fromhex('c4e90234'), 'strd r3, r4, [r4, #8]: the footswitch handler and its object'
    assert read(0x28ddb258, 4) == bytes.fromhex('414a4249') and read(u32(0x28ddb364), 10) == b'fspv-tick\0'
    assert read(0x28ddb25c, 10) == bytes.fromhex('0323 84f82c30 c4e90924'), 'class 3; strd r2, r4, [r4, #36]: the tick, the object'
    assert [branch_target(s, read(s, 4)) for s in (0x28ddb254, 0x28ddb26a)] == [0x28dbc790] * 2
    assert [branch_target(s, read(s, 4)) for s in (0x28ddb2e2, 0x28ddb2ea)] == [0x28dbc7f4] * 2, 'and dropped together'
    assert read(view_is, 12) == bytes.fromhex('034b 1b78 181a b0fa80f0 4009') and u32(view_is + 0x10) == CUR_VIEW
    assert read(play_get, 4) == bytes.fromhex('0048 7047') and u32(play_get + 4) == PLAY == u32(0x28d99a3c)
    assert read(tiles + 0x12, 4) == bytes.fromhex('3378 13b9'), 'returns at once while Play is not shown'
    assert read(0x28dcc7cc, 4) == bytes.fromhex('5378 0d2b') and read(0x28dcc7d2, 2) == bytes([PLAY_VIEW, 0x20])
    assert branch_target(0x28dcc7d6, read(0x28dcc7d6, 4)) == view_is
    assert read(0x28dcc7e4, 2) == bytes.fromhex('2846') and branch_target(0x28dcc7e6, read(0x28dcc7e6, 4)) == tiles
    assert read(0x28ddae3a, 2) == bytes([PLAY_VIEW, 0x20]) and read(0x28ddae40, 4) == bytes.fromhex('0028 c6d0')
    assert read(0x28ddae4c, 4) == bytes.fromhex('0021 0120')
    assert [branch_target(s, read(s, 4)) for s in (0x28ddae3c, 0x28ddae44, 0x28ddae48, 0x28ddae50)] == [
        view_is, play_get, tiles, redraw]


def xl_machine(m4emu, patch):
    """The built XL Entry 0 in unicorn, every segment of it."""
    e0 = patch.entry0()
    segments = [s for s in pa._parse_e0_segments(e0) if 0x28000000 <= s[3] < 0x29000000]
    machine = m4emu.M4(bytes(e0[segments[0][1]:segments[0][1] + segments[0][2]]), segments[0][3])
    for segment in segments[1:]:
        machine.load(segment[3], bytes(e0[segment[1]:segment[1] + segment[2]]))
    return machine, reader(e0)


@pytest.mark.firmware
def test_xl_load_parse_resets_the_bank_state_even_when_it_fails(m4emu):
    """The section loop's parser call (0x28df189a) drops bank B before the parse, keeping key 0x64 and its mark for the load's
    end; HX Edit's 0x15 parse (0x28df138a) stays stock."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    patch, _ = xl_snapshot_patch(path)
    machine, read = xl_machine(m4emu, patch)
    data = patch.modules[ms.XL_MODULE]['snaps_data']
    site, parser = ms.XL.parse_call
    assert read(parser, 4) == bytes.fromhex('2de9f04f')
    assert branch_target(0x28df138a, read(0x28df138a, 4)) == parser
    seen = []
    machine.stub(parser, lambda m: (seen.append(m.read(data, 12)), m.reg('r0', 0xffffffff)))
    machine.write(data, bytes([1, 1, 0, 1, 1, 1, 1, 1, 0xff, 0x3f, 0, 0]))     # bank B live, key 0x64 staged and marked
    assert machine.call(branch_target(site, read(site, 4)), 0x28470000, 0x11, 0x12, 1) == 0xffffffff
    assert seen == [bytes([0, 0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 0])]
    assert machine.calls(parser) == [(0x28470000, 0x11, 0x12, 1)]


@pytest.mark.firmware
@pytest.mark.parametrize('first_fails', [False, True])
def test_xl_save_in_bank_b_flips_once_around_both_writers(m4emu, first_fails):
    """A save flips to bank A before its first writer (0x28df877a) and back before its lock release (0x28df878e), once for both."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    patch, _ = xl_snapshot_patch(path)
    machine, read = xl_machine(m4emu, patch)
    module = patch.modules[ms.XL_MODULE]
    data, shadow = module['snaps_data'], module['snaps_shadow']
    manager, stream, lock = 0x28470000, 0x28490000, 0x284a0000
    (first, writer1), (unlock_at, unlock) = ms.XL.save_first, ms.XL.save_unlock
    assert read(0x28df8786, 4) == pm.bl(0x28df8786, 0x28df8260)              # the second writer's call stays stock
    marks = lambda base: [machine.read(base + i * ms.XL.record + 0x274, 1)[0] for i in range(4)]
    seen, selects = [], []
    machine.stub(ms.XL.manager_get, lambda m: m.reg('r0', manager))
    machine.stub(ms.XL.select, lambda m: (selects.append(m.reg('r1')), m.u8(manager + ms.XL.cur, m.reg('r1')), m.reg('r0', 1)))
    machine.stub(ms.XL.redraw)
    machine.stub(writer1, lambda m: (seen.append(('first', m.read(data, 3), marks(manager + 0xc))),
                                     m.reg('r0', 0xffffffff if first_fails else 1)))
    machine.stub(0x28df8260, lambda m: seen.append(('second', m.read(data, 3), marks(manager + 0xc))))
    machine.stub(unlock, lambda m: seen.append(('unlock', m.read(data, 3), marks(manager + 0xc))))
    for i in range(4):
        machine.u8(manager + 0xc + i * ms.XL.record + 0x274, 0xbb)
        machine.u8(shadow + i * ms.XL.record + 0x274, 0xaa)
    machine.u8(manager + ms.XL.cur, 2)
    machine.u8(manager + ms.XL.busy, 1)
    machine.write(data, bytes([1, 1]))
    result = machine.call(branch_target(first, read(first, 4)), stream, stream + 4)
    if result != 0xffffffff:
        machine.call(0x28df8260, stream, stream + 4)
    machine.call(branch_target(unlock_at, read(unlock_at, 4)), lock)
    in_a = (bytes([0, 1, 1]), [0xaa] * 4)
    assert seen == [('first', *in_a)] + ([] if first_fails else [('second', *in_a)]) + [('unlock', bytes([1, 1, 0]), [0xbb] * 4)]
    assert selects == [2, 2]                                                 # one flip there and one back, not one per writer
    assert [call[0] for call in machine.calls(unlock)] == [lock]
    assert machine.read(manager + ms.XL.busy, 1) == b'\x01'


@pytest.mark.firmware
def test_xl_save_hooks_sit_on_one_save_lock_and_the_convert_path_keeps_its_bracket():
    """The bracket's two sites share the save's lock (0x28df86da..0x28df878e); a converting load's first writer keeps a flip."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    patch, _ = xl_snapshot_patch(path)
    read = reader(patch.entry0())
    lock_literal = lambda at: (at + 4 & ~3) + (read(at, 2)[0] << 2)
    assert read(0x28df86da, 4) == pm.bl(0x28df86da, 0x28e2ae80)
    assert lock_literal(0x28df86d6) == lock_literal(0x28df878c) == 0x28df8804
    for site in (0x28df8786, 0x28df83a8):                                   # the second writer's calls stay stock
        assert read(site, 4) == pm.bl(site, 0x28df8260)
    for site, stock in (ms.XL.save_first, ms.XL.save_unlock, ms.XL.convert_first):
        assert branch_target(site, read(site, 4)) != stock                  # each one led through a chain cave
    assert read(0x28df0904, 4) == bytes.fromhex('2de9f041')                  # the second serializer's entry stays stock


@pytest.mark.firmware
def test_xl_save_in_bank_b_sends_no_cc_69_through_the_built_hooks(m4emu):
    """A save in bank B through the built image's save_first and save_unlock chains: both flips' selects send no CC 69; a select
    after does."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    patch, _ = xl_snapshot_patch(path)
    machine, read = xl_machine(m4emu, patch)
    data = patch.modules[ms.XL_MODULE]['snaps_data']
    manager, stream, lock = 0x28470000, 0x28490000, 0x284a0000
    (first, writer1), (unlock_at, unlock) = ms.XL.save_first, ms.XL.save_unlock
    cc69_out = branch_target(ms.XL_CC69_OUT_CALL, read(ms.XL_CC69_OUT_CALL, 4))
    selects, sent = [], []
    machine.stub(ms.XL.manager_get, lambda m: m.reg('r0', manager))
    machine.stub(ms.XL.select, lambda m: (selects.append((m.reg('r1'), m.read(data, 3))), m.u8(manager + ms.XL.cur, m.reg('r1')),
                                          m.reg('r0', 1)))
    machine.stub(ms.XL.redraw)
    machine.stub(writer1, lambda m: m.reg('r0', 1))
    machine.stub(0x28df8260)
    machine.stub(unlock)
    machine.stub(ms.XL_CC69_POST, lambda m: sent.append(m.reg('r0')))
    machine.u8(manager + ms.XL.cur, 2)
    machine.write(data, bytes([1, 1]))
    machine.call(branch_target(first, read(first, 4)), stream, stream + 4)
    machine.call(0x28df8260, stream, stream + 4)
    machine.call(branch_target(unlock_at, read(unlock_at, 4)), lock)
    assert [index for index, _ in selects] == [2, 2]
    kept = machine.read(data, 3)
    for index, state in selects + [(2, kept)]:
        machine.write(data, state)
        machine.call(cc69_out, index)
    assert sent == [6]                                                       # only the select after the save, as snapshot 7

def command_center_snap(m4emu, path, cur, bank_b, command):
    """The built image's Command Center snapshot action 0x28deb83c(cc, slot 0, released) for a slot whose command is command
    (3 + n: SNAP n + 1; 1 Next, 2 Prev): (select's (manager, index) calls, snaps_data's first two bytes after, the redraws)."""
    patch, _ = xl_snapshot_patch(path)
    machine, read = xl_machine(m4emu, patch)
    data = patch.modules[ms.XL_MODULE]['snaps_data']
    manager, cc = 0x28470000, 0x28490000
    machine.stub(ms.XL.manager_get, lambda m: m.reg('r0', manager))
    machine.stub(0x28de958c, lambda m: m.reg('r0', m.read(manager + ms.XL.cur, 1)[0]))       # the current snapshot's read
    machine.stub(ms.XL.select, lambda m: m.reg('r0', 1))
    machine.stub(ms.XL.redraw)
    machine.u8(manager + ms.XL.cur, cur)
    machine.u8(manager + ms.XL.busy, 1)
    machine.write(data, bytes([int(bank_b), 1]))
    machine.u8(cc + 0x84 + 3, command)
    machine.call(0x28deb83c, cc, 0, 0)
    return ([(r0, r1) for r0, r1, _, _ in machine.calls(ms.XL.select)], machine.read(data, 2),
            len(machine.calls(ms.XL.redraw)))


@pytest.mark.firmware
def test_xl_command_center_snapshot_selects_stay_stock():
    """SNAP n (0x28deb86c) and Next/Prev (0x28deb890) are the stock tail calls of select, as on the HX Stomp: no bank flip."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    patch, load = xl_snapshot_patch(path)
    stock, built = reader(load(0)), reader(patch.entry0())
    for site, select in ms.XL.cc_snap_sites:
        assert built(site, 4) == stock(site, 4) and branch_target(site, stock(site, 4)) == select
    assert not set(ms.XL.cc_snap_sites) & set(ms.XL.select_sites)


@pytest.mark.firmware
@pytest.mark.parametrize('bank_b', [False, True])
def test_xl_command_center_snap_on_the_current_snapshot_stays_in_the_bank(m4emu, bank_b):
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    selects, data, redraws = command_center_snap(m4emu, path, cur=1, bank_b=bank_b, command=3 + 1)
    assert selects == [(0x28470000, 1)]                            # stock reselects snapshot 2 (or 6)
    assert data == bytes([int(bank_b), 1]) and redraws == 0         # no flip, no cross's repaint


@pytest.mark.firmware
@pytest.mark.parametrize('command, index', [(3 + 3, 3), (1, 2), (2, 0)])
def test_xl_command_center_snap_in_bank_b_selects_there_as_before(m4emu, command, index):
    """With bank B live, SNAP 4 selects 8 and Next/Prev step within 5–8, as they did through snaps_select."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    selects, data, redraws = command_center_snap(m4emu, path, cur=1, bank_b=True, command=command)
    assert selects == [(0x28470000, index)]
    assert data == bytes([1, 1]) and redraws == 0


STREAM, WRITE, FILE_AT, FINISH_AT = 0x28490000, 0x284a0000, 0x284b0000, 0x284c0000
START, FILE_KEY = 0xffffffff, 0x64
XL_REC = ms.XL.record
FILE_LEN = 8 + ms.XL.extra * XL_REC


def open_machine(m4emu):
    """The module with select, the redraw, the manager getter, CC 69's post and a stream's write stubbed, and FINISH_AT: the
    load's epilogue as stock reaches it, push.w {r4-r8, lr} then the own_entry's b.w to snaps_xl_load_finish."""
    selects, writes = [], []

    def select(m):
        selects.append(m.reg('r1'))
        m.u8(MATCH_MANAGER + ms.XL.cur, m.reg('r1'))
        m.reg('r0', 1)

    machine, symbols = match_machine(m4emu, select)
    machine.stub(ms.XL.manager_get, lambda m: m.reg('r0', MATCH_MANAGER))
    machine.stub(ms.XL_CC69_POST)
    machine.stub(WRITE, lambda m: writes.append(m.read(m.reg('r1'), m.reg('r2'))))
    machine.u32(STREAM, 0x1234)
    machine.u32(STREAM + 4, WRITE | 1)
    machine.u8(MATCH_AT + symbols['snaps_data'] + 1, 0)
    machine.load(FINISH_AT, bytes.fromhex('2de9 f041') + pm.thumb_bw(FINISH_AT + 4, MATCH_AT + symbols['snaps_xl_load_finish']))
    return machine, symbols, selects, writes


def bank_a(k):
    return bytes([0xa0 + k]) * XL_REC


def bank_b(k):
    return bytes([0xb0 + k]) * XL_REC


@pytest.mark.parametrize('bank, saving, mark', [(0, True, 0), (1, True, 1), (1, False, 0)],
                         ids=['save in A', 'save in B', 'read in B outside a save'])
def test_xl_a_save_marks_key_0x64_with_the_bank_it_flipped_from(m4emu, bank, saving, mark):
    """Key 0x64's first spare byte is 1 only when the save's flips took it from bank B to A: the file's map is then bank A's
    place of the snapshot playing, and a load crosses back. HX Edit's read (0x16) writes without the flips, and so with no mark."""
    machine, symbols, selects, writes = open_machine(m4emu)
    data = MATCH_AT + symbols['snaps_data']
    machine.write(data, bytes([bank, 1]))
    if saving:
        machine.call(MATCH_AT + symbols['snaps_saving'])
    assert machine.call(MATCH_AT + symbols['snaps_key_write'], STREAM) == 1
    if saving:
        machine.call(MATCH_AT + symbols['snaps_saved'])
    assert writes[0] == bytes([FILE_KEY, 0xc5, FILE_LEN >> 8, FILE_LEN & 0xff]) + b'HX8B' + bytes([1, mark, 0, 0])
    assert len(writes) == 2 and len(writes[1]) == ms.XL.extra * XL_REC


def read_file(machine, symbols, mark, records=None):
    """Section 10's read of key 0x64, as preset_keys.s hands it on: START, then the key's data."""
    machine.call(MATCH_AT + symbols['snaps_key_found'], START, 0, 0)
    records = records or [bank_b(k) for k in range(ms.XL.extra)]
    machine.write(FILE_AT, b'HX8B' + bytes([1, mark, 0, 0]) + b''.join(records))
    machine.call(MATCH_AT + symbols['snaps_key_found'], FILE_KEY, FILE_AT, FILE_LEN)


@pytest.mark.parametrize('mark, opened', [(0, 0), (1, 1), (2, 0)])
def test_xl_key_0x64s_mark_is_read_with_bank_b(m4emu, mark, opened):
    machine, symbols, _, _ = open_machine(m4emu)
    data = MATCH_AT + symbols['snaps_data']
    read_file(machine, symbols, mark)
    assert machine.read(data + 6, 2) == bytes([1, opened])
    machine.call(MATCH_AT + symbols['snaps_key_found'], START, 0, 0)       # the next file's read starts with no mark
    assert machine.read(data + 6, 2) == bytes(2)


def load(machine, symbols, mark, cur, result=0, asked=False):
    """A stored preset's load as the build hooks it: key 0x64 read, the parse's chain (snaps_xl_parsing, then stock's bank A at
    current snapshot cur), a select of a snapshot asked for during the load if any, then the section loop's exit -> its result."""
    read_file(machine, symbols, mark)
    machine.call(MATCH_AT + symbols['snaps_xl_parsing'])
    for k in range(ms.XL.native):
        machine.write(manager_record(k), bank_a(k))
    machine.u8(MATCH_MANAGER + ms.XL.cur, cur)
    machine.u8(MATCH_MANAGER + ms.XL.prev, 3 - cur)
    machine.u8(MATCH_MANAGER + ms.XL.busy, 1)
    if asked:
        machine.call(MATCH_AT + symbols['snaps_cc69_out'], cur)            # select's last call, its CC 69 out
    return machine.call(FINISH_AT, result)


@pytest.mark.parametrize('cur', range(4))
def test_xl_a_preset_saved_in_bank_b_opens_on_its_snapshot_there(m4emu, cur):
    """Saved on 5..8 (the map's current snapshot 1..4): at the load's end one flip, as the lit one tapped, opens it on 5..8
    with the file's bank B live and bank A waiting; the previous snapshot and the busy byte stay as the load left them."""
    machine, symbols, selects, _ = open_machine(m4emu)
    data = MATCH_AT + symbols['snaps_data']
    assert load(machine, symbols, 1, cur) == 0
    assert selects == [cur]
    assert machine.read(data, 2) == bytes([1, 1]) and machine.read(data + 6, 2) == bytes([0, 0])
    assert [machine.read(manager_record(k), XL_REC) for k in range(4)] == [bank_b(k) for k in range(4)]
    shadow = MATCH_AT + symbols['snaps_shadow']
    assert [machine.read(shadow + k * XL_REC, XL_REC) for k in range(4)] == [bank_a(k) for k in range(4)]
    assert machine.read(MATCH_MANAGER + ms.XL.prev, 1)[0] == 3 - cur
    assert machine.read(MATCH_MANAGER + ms.XL.busy, 1) == b'\x01'


@pytest.mark.parametrize('mark, result, asked', [(0, 0, False), (1, 0xffffffff, False), (1, 0, True)],
                         ids=['saved in A', 'load failed', 'a snapshot asked for during the load'])
def test_xl_a_load_opens_in_bank_a_unless_saved_in_bank_b(m4emu, mark, result, asked):
    machine, symbols, selects, _ = open_machine(m4emu)
    data = MATCH_AT + symbols['snaps_data']
    assert load(machine, symbols, mark, 2, result, asked) == result
    assert selects == []
    assert machine.read(data, 1) == b'\x00' and machine.read(data + 7, 1) == b'\x00'
    assert [machine.read(manager_record(k), XL_REC) for k in range(4)] == [bank_a(k) for k in range(4)]


@pytest.mark.firmware
@pytest.mark.parametrize('layout, view, widget', [(0x28dca8f0, 8, 0x14), (0x28dcf39c, 10, 0x1cc)], ids=['Play header', 'Pedal Edit Select'])
@pytest.mark.parametrize('red', [0, 1])
@pytest.mark.parametrize('index', range(8))
def test_xl_snapshot_camera_follows_the_event_index_into_bank_b(m4emu, layout, view, widget, red, index):
    """Select's event {2, 0x0d, index} sets the camera with the index CC 69 out gave it, 4..7 in bank B: each layout picks the
    bank's place, and its image set, through snaps_xl_play_set, shows that place's 5..8 while bank B is live."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    patch, load = xl_snapshot_patch(path)
    machine, read = xl_machine(m4emu, patch)
    module = patch.modules[ms.XL_MODULE]
    names = image_store.names(load(7))
    view_at, sets = 0x28480000, []
    for site in ms.XL_CAMERA_INDEX:
        assert read(site, 4) == ms.XL_CAMERA_INDEX_ANY
    machine.stub(0x28e25c70, lambda m: m.u32(m.reg('r1') + 4, red))        # setting 0x49, the camera's red style
    machine.stub(0x28d98ce4, lambda m: m.reg('r0', int(m.reg('r0') == view)))
    for fn in (0x28e2ad40, 0x28e2adf0, 0x28dbb630):
        machine.stub(fn)
    machine.stub(0x28e2ade0, lambda m: sets.append((m.reg('r0') - view_at, m.reg('r1'))))
    machine.u8(module['snaps_data'], index >> 2)
    machine.call(layout, view_at, index)
    camera = names.index(b'Icon_Snapshot%d%s' % (index % 4 + 1, b'Red' if red else b''))
    originals = struct.unpack('<24H', machine.read(module['snaps_xl_play_originals'], 48))
    variants = struct.unpack('<24H', machine.read(module['snaps_xl_play_variants'], 48))
    assert sets == [(widget, variants[originals.index(camera)] if index >= 4 else camera)]


@pytest.mark.firmware
def test_xl_load_ends_reach_snaps_xl_load_finish():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    patch, _ = xl_snapshot_patch(path)
    read = reader(patch.entry0())
    for site, _ in ms.XL.load_finish_sites:
        assert branch_target(site, read(site, 4)) == patch.modules[ms.XL_MODULE]['snaps_xl_load_finish']


def xl_bl_sites(e0, targets):
    """{target: [address of every bl or b.w to it]} over the XL app's code segments."""
    found = {t: [] for t in targets}
    for _, at, size, dst, _ in pa._parse_e0_segments(e0):
        code = e0[at:at + size]
        for o in range(0, size - 3, 2):
            h1, h2 = struct.unpack_from('<2H', code, o)
            if h1 & 0xf800 == 0xf000 and h2 & 0xd000 == 0xd000 and branch_target(dst + o, code[o:o + 4]) in found:
                found[branch_target(dst + o, code[o:o + 4])].append(dst + o)
    return found


XL_CUR_GET = 0x28de958c                                        # ldrb.w r0, [r0, #0xa03]; bx lr
XL_CAMERA_CALLERS = {
    0x28dca8f0: {0x28dcc6f8: (0x28dcc6e6, 'bl', '0446'), 0x28dcc7e0: (0x28dcc7d4, '1479', ''),
                 0x28dcc88e: (0x28dcc87e, '93f8034a', ''), 0x28dcc958: (0x28dcc93e, 'bl', '0446')},
    0x28dcf39c: {0x28dcf8b4: (0x28dcf8ac, 'bl', '0146'), 0x28dcfa74: (0x28dcfa6c, 'bl', '0146'),
                 0x28dcfade: (0x28dcfad6, 'bl', '0146'), 0x28dcfb60: (0x28dcfb58, 'bl', '0146'),
                 0x28dd64ec: (0x28dd64ea, '1979', '')}}
XL_CUR_WRITERS = {0x28de799c, 0x28de79b0, 0x28de7a0a, 0x28de8e32, 0x28de925e, 0x28de9aaa, 0x28dea17a, 0x28dea3c2}
XL_CUR_BOUNDS = {0x28de8e18: 'bbf1030f', 0x28de8e20: '00f27483',  # select: cmp.w r11, #3; bhi.w before its store at 0x28de8e32
                 0x28de925a: '94f804ba',                     # select's way back: ldrb.w r11, [r4, #0xa04], the last one
                 0x28de79fe: '0022', 0x28de9a8a: '0025', 0x28dea174: '0023'}   # resets: movs r2/r5/r3, #0


@pytest.mark.firmware
def test_xl_snapshot_cameras_get_more_than_3_only_from_cc69_out():
    """and.w r4, r4, #3 only changes what an index over 3 draws, and only CC 69 out's event gives one. Each camera caller passes
    the current snapshot (via 0x28de958c or ldrb.w r4, [r3, #0xa03]) or the {2, 0x0d, index} event's index (ldrb [rN, #4]); the
    event's only post, 0x28df66c0, has one call, select's at 0x28de911a, which More Snapshots owns. Of the current snapshot's
    writers, select's is bounded to 0..3, the way back copies the last one, three store 0, and the reorder and the file loader
    write record indices that stock already uses as one of the 4 records'."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    patch, load = xl_snapshot_patch(path)
    stock = load(0)
    read = reader(stock)
    sites = xl_bl_sites(stock, [*XL_CAMERA_CALLERS, 0x28df66c0])
    assert read(XL_CUR_GET, 6) == bytes.fromhex('90f8030a7047')
    for layout, callers in XL_CAMERA_CALLERS.items():
        assert sites[layout] == sorted(callers)
        for call, (at, source, then) in callers.items():
            if source == 'bl':
                assert branch_target(at, read(at, 4)) == XL_CUR_GET and read(at + 4, 2) == bytes.fromhex(then)
            else:
                assert read(at, len(source) // 2) == bytes.fromhex(source)
            # r1 straight from the source (mov r1, r0, or ldrb r1, [r3, #4]), or via r4, which the view test between keeps
            direct = then == '0146' or source == '1979'
            assert call in (at + 8, at + 2) if direct else read(call - 4, 4)[:2] == bytes.fromhex('2146')   # mov r1, r4; mov r0, rN
    assert sites[0x28df66c0] == [0x28de911a]
    assert branch_target(0x28de911a, reader(patch.entry0())(0x28de911a, 4)) == patch.modules[ms.XL_MODULE]['snaps_cc69_out']
    writers = []
    for _, at, size, dst, _ in pa._parse_e0_segments(stock):
        writers += [dst + o for o in range(0, size - 3, 2)
                    if struct.unpack_from('<H', stock, at + o)[0] & 0xfff0 == 0xf880
                    and struct.unpack_from('<H', stock, at + o + 2)[0] & 0xfff == 0xa03]
    assert set(writers) == XL_CUR_WRITERS
    for at, code in XL_CUR_BOUNDS.items():
        assert read(at, len(code) // 2) == bytes.fromhex(code)

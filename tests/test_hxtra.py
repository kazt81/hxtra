"""tools/patch_menu.py's HXtra engine, tools/features and tools/setting_ids.py: IDs claimed once, settings that fit the menu,
writes that may not overlap, shared hooks, and the generated hxtra.inc."""
import os
import struct
import types

import pytest

import features
import image_store
import m4asm
import patch_amp as pa
import patch_menu as pm
import setting_ids
import usb_commands
from features import Setting, StockRow
from firmware import branch_target, built, menu_entry0, reader, stock, stock_e0

MODS = features.load()
SETTINGS = {f'{features.name(m)}.{s.key}': s for m in MODS for s in getattr(m, 'SETTINGS', ())}
XL_SETTINGS = {f'{features.name(m)}.{s.key}': s for m in MODS for s in getattr(m, 'XL_SETTINGS', ())}
ROWS = {f'{features.name(m)}.{r.key}': r for m in MODS for r in (*getattr(m, 'STOCK_ROWS', ()), *getattr(m, 'XL_STOCK_ROWS', ()))}
CLANG = pytest.mark.skipif(not os.path.exists(m4asm.CLANG), reason='no clang')
IO_KEYED = {0x99, 0x9a, 0x9c, 0x9d, 0x9e}           # I/O IDs whose stock key names an app parameter (0x28e3ec68)
IO_ENGINE = {0x98, 0x9c, 0x9e, 0x9f, 0xa0, 0xa1}    # I/O IDs whose stock setters call the engine (0x28e02344) around the send


def test_ids_claimed_once():
    pids = [pid for pid, _, _ in setting_ids.IDS]
    names = [name for _, name, _ in setting_ids.IDS if name]
    assert len(pids) == len(set(pids)), 'an ID is listed twice in tools/setting_ids.py'
    assert len(names) == len(set(names)), 'a setting has two IDs in tools/setting_ids.py'
    assert all(pid in pm.MAIN_STORE_IDS for pid in pids)


def test_stock_rows_claimed_once_on_io_ids():
    pids = [pid for pid, _, _ in setting_ids.STOCK]
    names = [name for _, name, _ in setting_ids.STOCK if name]
    assert len(pids) == len(set(pids)) and len(names) == len(set(names))
    assert all(pid in setting_ids.IO_IDS for pid in pids), 'an I/O-store ID'
    assert not set(pids) & (IO_KEYED | IO_ENGINE), 'no app parameter of its own, no engine call around its send'
    assert not set(names) & ({name for _, name, _ in setting_ids.IDS} | {name for *_, name, _ in setting_ids.VIRTUAL})


def test_usb_commands_claimed_once_and_free_in_stock():
    cmds = [cmd for cmd, _, _ in usb_commands.COMMANDS]
    names = [name for _, name, _ in usb_commands.COMMANDS if name]
    assert len(cmds) == len(set(cmds)), 'a command is listed twice in tools/usb_commands.py'
    assert len(names) == len(set(names)), 'a feature has two commands in tools/usb_commands.py'
    assert set(cmds) <= set(usb_commands.FREE), 'a command stock 3.80 registers'
    assert set(names) <= {features.name(m) for m in MODS}, 'a command claimed by no feature: set it to None, keeping the note'


@pytest.mark.firmware
def test_usb_commands_free_is_what_stock_leaves():
    found = usb_commands.registered(reader(stock_e0()), branch_target)
    assert len(found) == len(set(found)) == 110
    assert set(range(usb_commands.COUNT)) - set(found) == set(usb_commands.FREE)


def test_no_avoided_id_is_claimed():
    assert [pid for pid, name, note in setting_ids.IDS if name and note.startswith('avoid')] == []


def test_every_setting_has_an_id_and_every_claim_a_setting():
    ids = setting_ids.by_name()
    settings = set(SETTINGS) | set(XL_SETTINGS) | set(ROWS)
    assert settings - set(ids) == set(), 'settings with no line in tools/setting_ids.py'
    assert set(ids) - settings == set(), 'IDs claimed by no feature setting: set them to None, keeping the note'


@pytest.mark.parametrize('name, setting', [*SETTINGS.items(), *XL_SETTINGS.items()])
def test_setting_fits_the_menu(name, setting):
    pm.check_setting(name.split('.')[0], setting)


def test_feature_names_are_unique_and_conflicts_known():
    names = [features.name(m) for m in MODS]
    assert len(names) == len(set(names))
    for m in MODS:
        assert set(getattr(m, 'CONFLICTS', ())) <= set(names), f'{features.name(m)} conflicts with an unknown feature'


def fake(name, **attrs):
    m = types.ModuleType(f'features.{name}')
    m.__dict__.update(attrs)
    return m


def test_enabled_by_flag_and_conflicts():
    a, b, c = fake('a'), fake('b', FLAG='HX_B'), fake('c', FLAG='HX_C', CONFLICTS=('b',))
    assert features.enabled([a, b, c], {}) == [a]
    assert features.enabled([a, b, c], {'HX_B': '1'}) == [a, b]
    with pytest.raises(SystemExit, match='c cannot be built with b'):
        features.enabled([a, b, c], {'HX_B': '1', 'HX_C': '1'})


def test_check_setting_refuses_long_labels_and_values():
    pm.check_setting('f', Setting('k', b'Activate\nLock Tnr1', (b'Off', b'On')))
    with pytest.raises(SystemExit, match='label'):
        pm.check_setting('f', Setting('k', b'Activate1\nTuner', (b'Off', b'On')))
    with pytest.raises(SystemExit, match='values'):
        pm.check_setting('f', Setting('k', b'A\nB', (b'x' * 20,)))
    with pytest.raises(SystemExit, match='default'):
        pm.check_setting('f', Setting('k', b'A\nB', (b'Off', b'On'), default=2))


def test_title_is_title_else_the_name_in_words():
    assert pm.check_title(fake('breathing_line')) == b'Breathing Line'
    assert pm.check_title(fake('dsp_meter', TITLE='DSP Display')) == b'DSP Display'
    for bad in ('x' * pm.TITLE_LEN, 'Caf\u00e9', 'A\nB'):
        with pytest.raises(SystemExit, match='title'):
            pm.check_title(fake('f', TITLE=bad))


@pytest.mark.parametrize('m', [m for m in MODS if getattr(m, 'SETTINGS', ()) and getattr(m, 'MENU', True) is True],
                         ids=features.name)
def test_every_feature_with_a_page_names_it(m):
    assert getattr(m, 'TITLE', None), f'{features.name(m)} has a Global Settings category of its own but no TITLE'
    pm.check_title(m)
    pm.icon(m)


def test_icon_is_icon_else_the_displays_icon():
    assert pm.icon(fake('f')) == pm.ICONS['Icon_Displays'] == 0x48
    assert pm.icon(fake('f', ICON='Icon_Tempo')) == pm.ICONS['Icon_Tempo']
    with pytest.raises(SystemExit, match='not in ICONS'):
        pm.icon(fake('f', ICON='Icon_Nope'))


@pytest.mark.firmware
def test_icons_are_the_stock_images_of_their_names():
    names = image_store.names(pa.get_entry_swapped(stock(), 7))
    assert {name: names.index(name.encode()) for name in pm.ICONS} == pm.ICONS
    assert reader(stock_e0())(0x28e3b5b8 + 4 * 5, 4) == struct.pack('<I', pm.ICONS['Icon_Displays'])


@pytest.mark.firmware
def test_xl_menu_layout_matches_stock():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    read = reader(pa.get_entry_swapped(archive, 0))
    layout = pm.XL_MENU
    for tab in (layout.names_long, layout.names_short):
        assert read(tab + pm.NAME_LEN * 22, 8) == b'Main LCD'
    assert layout.limits_low + 2 * struct.unpack('<H', read(layout.limits_low + 2 * 17, 2))[0] == layout.enum01
    assert read(layout.limits_tail, len(pm.LIMITS_TAIL_STOCK)) == pm.LIMITS_TAIL_STOCK
    for site, stock in ((layout.text_fn, pm.TEXT_FN_STOCK), (layout.nav_cmp, pm.NAV_CMP_STOCK),
                        (layout.nav_wrap, pm.NAV_WRAP_STOCK)):
        assert read(site, len(stock)) == stock
    for fn, stock in layout.virtual_hooks.values():
        assert read(fn, len(stock)) == stock
    for site in layout.sites.values():
        assert read(site[0], 2) == bytes([5, 0x2b if site[1] == 3 else 0x2c])
    for table, pointers in layout.arrays.values():
        assert all(struct.unpack('<I', read(pointer, 4))[0] == table for pointer in pointers)
    for name, pointers in {'Footswitches': (0x28dd4184, 0x28dd489c, 0x28dd49f4, 0x28dd4be4),
                           'Displays': (0x28dd4178, 0x28dd49e8, 0x28dd4bd8)}.items():
        assert all(struct.unpack('<I', read(pointer, 4))[0] == layout.categories[name][1] for pointer in pointers)
    for site, (stock, _) in layout.strip_loops.items():
        assert read(site, len(stock)) == stock
    names = image_store.names(pa.get_entry_swapped(archive, 7))
    assert {name: names.index(name.encode()) for name in pm.ICONS} == pm.ICONS


BASE = 0x28d8fa80


def patch():
    """A Patch over 64 KB of zeros mapped at BASE, without firmware."""
    p = pm.Patch.__new__(pm.Patch)
    p.e0, p.mods, p.ids = bytearray(0x10000), [], {}
    p.segs = [(0, 0, 0x8000, BASE, 0x8000)] * 7
    p.cave, p.owner, p.written, p.chains = pm.Cave(BASE + 0x8000), 'HXtra', [], {}
    return p


def test_put_refuses_overlapping_writes():
    p = patch()
    p.owner = 'gr'
    p.put(BASE + 0x100, b'\0' * 4, 'the Home paint')
    p.put(BASE + 0x104, b'\1' * 4)
    p.owner = 'bpm'
    with pytest.raises(SystemExit, match=r'bpm \(the Home paint\) and gr \(the Home paint\) both patch 0x28d8fb82'):
        p.put(BASE + 0x102, b'\0' * 2, 'the Home paint')


def test_chains_share_a_site_in_feature_order():
    p = patch()
    lit, fn = BASE + 0x200, 0x10001095
    p.put(lit, struct.pack('<I', fn))
    p.written.clear()
    p.owner = 'gr'
    p.chain_ptr(lit, fn, before=BASE + 0x9000)
    p.owner = 'bpm'
    p.chain_ptr(lit, fn, before=BASE + 0x9100, after=BASE + 0x9200)
    with pytest.raises(SystemExit, match='bpm and gr hook 0x28d8fc80 in different ways'):
        p.chain_entry(lit, struct.pack('<I', fn))
    p.finish_chains()
    stub = p.u32(lit) - 1
    assert stub == BASE + 0x8000
    assert p.cave.buf.startswith(pm.chain_cave(stub, fn & ~1, [BASE + 0x9000, BASE + 0x9100], [BASE + 0x9200]))


def test_a_shared_hook_and_a_plain_write_to_it_fail():
    p = patch()
    site, target = BASE + 0x300, BASE + 0x5000
    p.put(site, pm.bl(site, target))
    p.written.clear()
    p.owner = 'dsp_meter'
    p.chain_bl(site, target, after=BASE + 0x9000)
    p.owner = 'bpm'
    p.put(site, b'\0' * 4, 'its own hook')
    with pytest.raises(SystemExit, match='both patch'):
        p.finish_chains()


def test_entry_chain_moves_the_prologue():
    p = patch()
    fn, stock = BASE + 0x400, bytes.fromhex('10b5 86b0')
    p.put(fn, stock)
    p.written.clear()
    p.chain_entry(fn, stock, before=BASE + 0x9000)
    p.finish_chains()
    tramp = BASE + 0x8000
    assert p.cave.buf[:8] == stock + pm.thumb_bw(tramp + 4, fn + 4)
    assert p.read(fn, 4) == pm.thumb_bw(fn, tramp + 8)


def test_hxtra_inc_lists_every_setting():
    inc = pm.hxtra_inc(MODS, setting_ids.by_name())
    for name, s in SETTINGS.items():
        sym = 'SETTING_' + name.replace('.', '_').upper()
        assert f'.equ {sym}, {setting_ids.by_name()[name]}\n' in inc
        assert f'.equ {sym}_MAX, {s.max}\n' in inc
        assert f'.equ {sym}_DEFAULT, {s.default}\n' in inc
    for name in ROWS:
        assert f'.equ SETTING_{name.replace(".", "_").upper()}, {setting_ids.by_name()[name]:#x}\n' in inc
    assert '.macro HXTRA_SETTING_GET' in inc


@CLANG
def test_module_assembles_with_hxtra_inc(tmp_path):
    src = tmp_path / 'm.s'
    src.write_text('.syntax unified\n.thumb\n.include "hxtra.inc"\nentry:\n    movs r0, #SETTING_TUNER_LOCK\n'
                   '    movs r1, #SETTING_TUNER_LOCK_MAX\n    movs r2, #SETTING_TUNER_LOCK_DEFAULT\n    b hxtra_setting_get\n'
                   'HXTRA_SETTING_GET\n')
    p = patch()
    p.mods, p.ids = MODS, setting_ids.by_name()
    m = p.module(str(src))
    assert m.va == BASE + 0x8000 and m['entry'] == m.va and m['hxtra_setting_get'] == m.va + 8
    assert p.cave.buf[:2] == struct.pack('<H', 0x2000 | setting_ids.by_name()['tuner.lock'])


@CLANG
def test_m4asm_refuses_relocations(tmp_path):
    src = tmp_path / 'r.s'
    src.write_text('.syntax unified\n.thumb\nf:\n    bl g\n.global g\n.thumb_func\ng:\n    bx lr\n')
    with pytest.raises(SystemExit, match='relocations'):
        m4asm.assemble_module(str(src))


@pytest.mark.firmware
def test_a_feature_with_settings_and_a_shared_hook_builds():
    """The tuner plus a feature with a 0..4 and a 0..1 setting on a second page, chaining the Home view's paint function."""
    e0 = stock_e0()
    paint_lit, paint = 0x28d96e28, 0x28dc8d39

    def apply(p):
        p.chain_ptr(paint_lit, paint, after=p.add(b'\x70\x47'))

    demo = fake('demo', SETTINGS=(Setting('pos', b'Demo\nPosition', (b'A', b'B', b'C', b'D', b'E'), default=2),
                                  Setting('dir', b'Demo\nDirection', (b'Normal', b'Reverse'))), apply=apply)
    ids = dict(setting_ids.by_name(), **{'demo.pos': 102, 'demo.dir': 128})
    new, on = menu_entry0(e0, MODS + [demo], {'HX_TUNER': '1'}, ids)
    assert [features.name(m) for m in on] == ['tuner', 'splash', 'demo']
    read = reader(new)
    assert read(pm.NAMES_LONG + pm.NAME_LEN * 102, 13) == b'Demo\nPosition'
    tab, entry = pm.limits_entry(102)
    snippet = tab + 2 * struct.unpack('<H', read(entry, 2))[0]
    assert read(snippet, 8) == struct.pack('<4H', 0x2302, 0x2202, 0x2100, 0x2404)
    tab, entry = pm.limits_entry(128)
    assert tab + 2 * struct.unpack('<H', read(entry, 2))[0] == pm.ENUM01_TARGET
    stub = struct.unpack('<I', read(paint_lit, 4))[0]
    assert stub != paint and stub & 1


@pytest.mark.firmware
def test_each_feature_is_a_category_with_its_title_and_icon():
    """BPM and breathing line are categories 6 and 7 (in ORDER), each with its TITLE, ICON, page count and own table; long press
    stays in Footswitches; navigation now ends at 7."""
    read, on = built({'HX_BPM': '1', 'HX_LONG_PRESS': '1', 'HX_BREATHING_LINE': '1'})
    assert on[:3] == ['bpm', 'breathing_line', 'long_press']
    arrays = {key: struct.unpack('<I', read(lits[0], 4))[0] for key, (_, lits) in pm.ARRAYS.items()}
    names = [read(struct.unpack('<I', read(arrays['names'] + 4 * cat, 4))[0], pm.TITLE_LEN).split(b'\0')[0] for cat in range(8)]
    assert names == [b'Ins/Outs', b'Preferences', b'Footswitches', b'EXP Pedals', b'MIDI/Tempo', b'Displays', b'BPM Display',
                     b'Breathing Line']
    assert struct.unpack('<8I', read(arrays['vals'], 32))[6:] == (pm.ICONS['Icon_Tempo'], pm.ICONS['Icon_DualIR'])
    assert struct.unpack('<8I', read(arrays['pages'], 32)) == (3, 4, 5, 1, 4, 1, 1, 2)
    assert read(pm.NAV_CMP, 2) == b'\x07\x2b' and read(pm.NAV_WRAP, 2) == b'\x07\x21'
    ids = setting_ids.by_name()
    for site in pm.SITES:
        assert struct.unpack('<3H', read(page_table(read, 6, site), 6)) == tuple(ids[f'bpm.{k}'] for k in ('font', 'color', 'dot'))
        assert struct.unpack('<3H', read(page_table(read, 7, site), 6)) == tuple(
            ids[f'breathing_line.{k}'] for k in ('color', 'motion', 'speed'))
        assert struct.unpack('<3H', read(page_table(read, 7, site) + 6, 6)) == (
            ids['breathing_line.thickness'], pm.EMPTY_SLOT, pm.EMPTY_SLOT)


def test_stock_uses_finds_reads_writes_and_loops():
    base = 0x28d90000
    a = struct.pack('<H', 0x203f) + pm.bl(base + 2, pm.GET_VALUE)                      # movs r0,#63; bl GET_VALUE
    b = struct.pack('<H', 0x2155) + pm.bl(base + len(a) + 2, setting_ids.SETTERS[1])   # movs r1,#85; bl a setter
    c = struct.pack('<4H', 0x2469, 0x2c6c, 0x4620, 0xbf00)                             # movs r4,#105; cmp r4,#108; mov r0,r4; nop
    c += pm.bl(base + len(a) + len(b) + len(c), pm.GET_VALUE)
    blob = a + b + c
    uses = setting_ids.stock_uses(struct.unpack(f'<{len(blob) // 2}H', blob), base, pm.GET_VALUE)
    assert uses[63] == {'read': 1} and uses[85] == {'write': 1}
    assert [pid for pid in range(100, 112) if uses[pid]['loop']] == [105, 106, 107, 108]


def test_text_cave_takes_many_settings():
    tables = {pid: (BASE + 0x9000, 255, 0) for pid in pm.MAIN_STORE_IDS[:90]}
    assert len(pm.text_cave(BASE, tables)) > 90 * 20


FS_TABLE, FS_STOCK_IDS = pm.STOCK_CATEGORIES['Footswitches'][1], (17, 97, 98, 99, pm.EMPTY_SLOT, pm.EMPTY_SLOT)
STOCK_TABLES = (0x28e3b540, 0x28e3b5b8)     # every category's page table, from Ins/Outs' to the end of Preferences'


def page_table(read, cat, site='lookup', layout=pm.STOMP_MENU):
    """The table a built dispatch cave loads for cat: its movw/movt after the cmp/beq for cat."""
    cave = branch_target(layout.sites[site][0], read(layout.sites[site][0], 4))
    code = read(cave, 64)
    at = next(i for i in range(0, 60, 2) if code[i:i + 2] == bytes([cat, 0x28 + layout.sites[site][1]]))
    target = at + 2 + 4 + 2 * code[at + 2] + 2   # the beq's target, past the ldrb page
    lo, hi = struct.unpack_from('<2I', code, target)
    imm = lambda w: ((w >> 16 & 0xff) | (w >> 28 & 7) << 8 | (w >> 10 & 1) << 11 | (w & 0xf) << 12)
    return imm(lo) | imm(hi) << 16


@pytest.mark.firmware
@pytest.mark.parametrize('category', ['Ins/Outs', 'Footswitches', 'Displays'])
def test_xl_stock_categories_keep_their_settings_when_extended(category):
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    load = lambda n: pa.get_entry_swapped(archive, n)
    stock = reader(load(0))
    layout = pm.XL_MENU
    index, table = layout.categories[category]
    pages = struct.unpack('<I', stock(layout.arrays['pages'][0] + 4 * index, 4))[0]
    original = list(struct.unpack(f'<{pages * 3}H', stock(table, pages * 6)))
    while original and original[-1] == pm.EMPTY_SLOT:
        original.pop()
    demo = fake('demo', MENU=category, SETTINGS=(Setting('x', b'Test', (b'Off', b'On')),))
    entries, _ = pm.menu_entries(load, [demo], {}, {'demo.x': 0xcc}, layout=layout)
    read = reader(entries[0])
    expected = original + [0xcc]
    expected += [pm.EMPTY_SLOT] * (-len(expected) % 3)
    for site in layout.sites:
        actual = page_table(read, index, site, layout)
        assert struct.unpack(f'<{len(expected)}H', read(actual, len(expected) * 2)) == tuple(expected)


@pytest.mark.firmware
def test_footswitches_gets_the_hold_and_function_pages_and_other_categories_stay_stock():
    e0 = stock_e0()
    read, stock = reader(menu_entry0(e0, MODS, {'HX_LONG_PRESS': '1'})[0]), reader(e0)
    assert read(*STOCK_TABLES[:1], STOCK_TABLES[1] - STOCK_TABLES[0]) == stock(STOCK_TABLES[0], STOCK_TABLES[1] - STOCK_TABLES[0])
    assert struct.unpack('<6H', read(FS_TABLE, 12)) == FS_STOCK_IDS
    pages = struct.unpack('<I', read(pm.ARRAYS['pages'][1][0], 4))[0]
    assert struct.unpack('<6I', read(pages, 24)) == (3, 4, 5, 1, 4, 1)
    assert read(pm.NAV_CMP, 2) == pm.NAV_CMP_STOCK, 'no feature with a category of its own: navigation stays stock'
    ids = setting_ids.by_name()
    hold = tuple(ids[f'long_press.fs{n}'] for n in range(1, 6))
    functions = tuple(ids[f'long_press.fs{n}_function'] for n in range(6, 11))
    for site in pm.SITES:      # FS5 Function's page takes FS1 and FS2 Hold in its empty slots, then FS3..FS5 Hold, FS6..FS10 Function
        assert struct.unpack('<14H', read(page_table(read, 2, site), 28)) == FS_STOCK_IDS[:4] + hold + functions, site


@pytest.mark.firmware
def test_a_feature_category_and_footswitches_pages_together():
    read, _ = built({'HX_LONG_PRESS': '1', 'HX_BPM': '1'})
    pages = struct.unpack('<I', read(pm.ARRAYS['pages'][1][0], 4))[0]
    assert struct.unpack('<7I', read(pages, 28)) == (3, 4, 5, 1, 4, 1, 1)
    ids = setting_ids.by_name()
    assert struct.unpack('<3H', read(page_table(read, 6), 6)) == tuple(ids[f'bpm.{k}'] for k in ('font', 'color', 'dot'))
    assert struct.unpack('<10H', read(page_table(read, 2) + 8, 20)) == tuple(ids[f'long_press.fs{n}'] for n in range(1, 6)) + tuple(
        ids[f'long_press.fs{n}_function'] for n in range(6, 11))


@pytest.mark.firmware
def test_menu_must_name_a_stock_category():
    demo = fake('demo', MENU='Tempo', SETTINGS=(Setting('a', b'A', (b'0', b'1')),))
    with pytest.raises(SystemExit, match='MENU is True, False or one of Ins/Outs, Footswitches'):
        menu_entry0(stock_e0(), [demo], {}, dict(setting_ids.by_name(), **{'demo.a': 0xcc}))


@pytest.mark.firmware
def test_replaces_puts_the_first_setting_in_a_stock_slot_and_keeps_later_pages():
    two = (Setting('a', b'A', (b'0', b'1')), Setting('b', b'B', (b'0', b'1')))
    demo = fake('demo', MENU='Displays', REPLACES=26, SETTINGS=two)
    ids = dict(setting_ids.by_name(), **{'demo.a': 0xcc, 'demo.b': 0xcd})
    new, _ = menu_entry0(stock_e0(), [demo], {}, ids)
    read = reader(new)
    pages = struct.unpack('<I', read(pm.ARRAYS['pages'][1][0], 4))[0]
    assert struct.unpack('<6I', read(pages, 24)) == (3, 4, 2, 1, 4, 2), 'Displays has two pages'
    for site in pm.SITES:      # Tap Tempo LED's slot, the page's empty slot kept, the other setting on the next page
        assert struct.unpack('<6H', read(page_table(read, 5, site), 12)) == (25, 0xcc, pm.EMPTY_SLOT, 0xcd, pm.EMPTY_SLOT,
                                                                              pm.EMPTY_SLOT), site


@pytest.mark.firmware
def test_beside_fills_the_empty_slots_of_a_replaced_settings_page_and_keeps_later_pages():
    swap = fake('swap', MENU='Displays', REPLACES=26, ORDER=10, SETTINGS=(Setting('a', b'A', (b'0', b'1')),))
    by = fake('by', MENU='Displays', BESIDE=26, ORDER=-1, SETTINGS=(Setting('b', b'B', (b'0', b'1')),))
    late = fake('late', MENU='Displays', ORDER=110, SETTINGS=(Setting('c', b'C', (b'0', b'1')),))
    ids = dict(setting_ids.by_name(), **{'swap.a': 0xcc, 'by.b': 0xcd, 'late.c': 0xce})
    read = reader(menu_entry0(stock_e0(), [by, swap, late], {}, ids)[0])
    for site in pm.SITES:
        assert struct.unpack('<6H', read(page_table(read, 5, site), 12)) == (25, 0xcc, 0xcd, 0xce, pm.EMPTY_SLOT, pm.EMPTY_SLOT), site


@pytest.mark.firmware
def test_beside_needs_room_on_the_page():
    two = (Setting('a', b'A', (b'0', b'1')), Setting('b', b'B', (b'0', b'1')))
    demo = fake('demo', MENU='Displays', BESIDE=26, SETTINGS=two)
    with pytest.raises(SystemExit, match='the page of setting ID 26 has room for 1 of its 2 settings'):
        menu_entry0(stock_e0(), [demo], {}, dict(setting_ids.by_name(), **{'demo.a': 0xcc, 'demo.b': 0xcd}))


@pytest.mark.firmware
def test_beside_needs_a_stock_category():
    demo = fake('demo', MENU=True, BESIDE=26, SETTINGS=(Setting('a', b'A', (b'0', b'1')),))
    with pytest.raises(SystemExit, match='BESIDE needs MENU to name a stock category'):
        menu_entry0(stock_e0(), [demo], {}, dict(setting_ids.by_name(), **{'demo.a': 0xcc}))


@pytest.mark.firmware
def test_replaces_needs_a_stock_setting_of_that_category():
    demo = fake('demo', MENU='Displays', REPLACES=27, SETTINGS=(Setting('a', b'A', (b'0', b'1')),))
    with pytest.raises(SystemExit, match='setting ID 27 is not in stock category 5'):
        menu_entry0(stock_e0(), [demo], {}, dict(setting_ids.by_name(), **{'demo.a': 0xcc}))


ROW_DEMO = dict(MENU='Ins/Outs', SETTINGS=(Setting('a', b'A', (b'0', b'1')),), STOCK_ROWS=(StockRow('row', 0x99),))
INS_OUTS_STOCK = (0x1f, 0x5e, 2, 3, 0x9a, 0x99, 0x9e, 0x9c)


def test_stock_rows_are_the_hx_stomp_s_and_the_xl_takes_only_its_own():
    rows, xl_rows = ROW_DEMO['STOCK_ROWS'], (StockRow('xl_row', 0x99),)
    demo = fake('demo', **ROW_DEMO)
    assert pm.feature_rows(demo) == rows and pm.feature_rows(demo, pm.XL_MENU) == (), 'no fallback to STOCK_ROWS on the XL'
    both = fake('demo', **dict(ROW_DEMO, XL_STOCK_ROWS=xl_rows))
    assert pm.feature_rows(both) == rows and pm.feature_rows(both, pm.XL_MENU) == xl_rows
    ids = {'demo.a': 0xcc, 'demo.row': 0xa3, 'demo.xl_row': 0xa3}
    assert '.equ SETTING_DEMO_ROW, 0xa3' in pm.hxtra_inc([demo], ids).splitlines()
    assert 'SETTING_DEMO_ROW' not in pm.hxtra_inc([demo], ids, layout=pm.XL_MENU)
    assert '.equ SETTING_DEMO_XL_ROW, 0xa3' in pm.hxtra_inc([both], ids, layout=pm.XL_MENU).splitlines()


@pytest.mark.firmware
def test_stock_row_follows_the_settings_in_its_stock_category_and_shows_its_like():
    demo = fake('demo', **ROW_DEMO)
    new, _ = menu_entry0(stock_e0(), [demo], {}, dict(setting_ids.by_name(), **{'demo.a': 0xcc, 'demo.row': 0xa3}))
    read = reader(new)
    pages = struct.unpack('<I', read(pm.ARRAYS['pages'][1][0], 4))[0]
    assert read(pages, 4) == struct.pack('<I', 4), 'Ins/Outs has four pages'
    for site in pm.SITES:      # the setting in the last stock slot, then the row on a page of its own
        want = (*INS_OUTS_STOCK, 0xcc, 0xa3, pm.EMPTY_SLOT, pm.EMPTY_SLOT)
        assert struct.unpack('<12H', read(page_table(read, 0, site), 24)) == want, site
    cave = branch_target(pm.TEXT_FN, read(pm.TEXT_FN, 4))
    assert struct.pack('<3H', 0x28a3, 0xd100, 0x2099) in read(cave, 0x24), 'past the setting: cmp r0,#0xa3; bne; movs r0,#0x99'


@pytest.mark.firmware
@pytest.mark.parametrize('menu, row, error', [
    (True, 0xa3, 'STOCK_ROWS needs MENU to name a stock category'),
    ('Ins/Outs', 0x99, 'setting ID 0x99 is in stock category 0 already'),
    ('Ins/Outs', 0xcc, 'ID 0xcc is a virtual ID'),
])
def test_stock_row_refused(menu, row, error):
    demo = fake('demo', **dict(ROW_DEMO, MENU=menu))
    with pytest.raises(SystemExit, match=error):
        menu_entry0(stock_e0(), [demo], {}, dict(setting_ids.by_name(), **{'demo.a': 0xcd, 'demo.row': row}))


@pytest.mark.firmware
def test_replaces_needs_a_stock_category():
    demo = fake('demo', MENU=True, REPLACES=26, SETTINGS=(Setting('a', b'A', (b'0', b'1')),))
    with pytest.raises(SystemExit, match='REPLACES needs MENU to name a stock category'):
        menu_entry0(stock_e0(), [demo], {}, dict(setting_ids.by_name(), **{'demo.a': 0xcc}))

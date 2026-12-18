"""tools/features/label_color.py and src/m4/label_color.s: the selectable Label Color setting, Stomp/XL handlers, repaint and build hooks."""
import os
import struct

import pytest

import features
import patch_menu as pm
import patch_amp as pa
import setting_ids
from features import label_color as lc
from features import splash, tap_color, tuner
from firmware import assert_virtual, branch_target, built, built_e0, reader, stock_e0, stock_entry
import test_virtual_settings as tvs
from test_hxtra import page_table

MODS = features.load()
IDS = setting_ids.by_name()
MOD, TRAMPOLINE, INFO, NAME = 0x28e60000, 0x28e5f000, 0x28e5e000, 0x28e5d000
FRAME = 0x28f00000 - 8              # the knob drawer's sp, under the trampoline's push
DELUXE, NAM_ID = 119, 555           # Deluxe Comp Mono, 7 parameters of its own
PARAMS = [(DELUXE, 7), (NAM_ID, 0)]
WHITE, TEAL, RED, GRAY = 0xffffff, 0x3cceb5, 0xff0000, 0xb1b1b1
SETTING = lc.SETTINGS[0]
VIEW = 0x2812957c
ENGINE_ASSEMBLE = tvs.assemble
_code = {}


class Label:
    """label_color.s in tests/m4emu.py's M4: GET_VALUE answers self.value for Label Color (None: unset); the stock label colour,
    label text and page repaint stubbed and logged."""

    def __init__(self, m4emu, profile=lc.STOMP):
        self.profile = profile
        self.label_colour, self.param_label, self.page = profile.label_colour, profile.param_label, profile.page
        key = (profile.label_colour, profile.param_label, profile.page)
        if key not in _code:
            _code[key] = m4emu.assemble(lc.MODULE, MODS, IDS, inc={'label.inc': lc.label_inc(PARAMS, profile)},
                                         layout=profile.layout)
        code, self.sym = _code[key]
        self.m = m4emu.M4(code, MOD)
        self.value = None
        # push {r5, lr}; mov r5, r2; blx r3; pop {r5, pc}: the callers' r5 holds the setting ID or the block info
        self.m.load(TRAMPOLINE, bytes.fromhex('20b5 1546 9847 20bd'))
        self.m.stub(profile.layout.get & ~1, self.get_value)
        for fn in (self.label_colour, self.param_label, self.page):
            self.m.stub(fn)

    def get_value(self, m):
        assert m.reg('r0') == IDS['label_color.color']
        if self.value is None:
            m.reg('r0', -1)
        else:
            m.write(m.reg('r1'), struct.pack('<II', 0, self.value))
            m.reg('r0', 0)

    def colour(self, slot, pid):
        """The section paint's colour call for slot showing setting pid -> the colour passed on to the stock call."""
        self.m.log.clear()
        self.m.call(TRAMPOLINE, slot, WHITE, pid, MOD + self.sym['label_colour'] | 1)
        (got,) = self.m.calls(self.label_colour)
        assert got[0] == slot
        return got[1]

    def param(self, knob, preset_id, index, second=None):
        """The knob drawer labelling knob with parameter index of preset_id (the block's second model with second, the first's
        ID) -> the colour set first, or None."""
        first, other = (preset_id, 0xffffffff) if second is None else (second, preset_id)
        self.m.write(INFO, b'\x01' + struct.pack('<II', first, other))
        self.m.u32(FRAME + 0x6c, index)
        self.m.u8(FRAME + 0x70, int(second is not None))
        self.m.log.clear()
        self.m.call(TRAMPOLINE, knob, NAME, INFO, MOD + self.sym['label_param'] | 1)
        assert [c[:2] for c in self.m.calls(self.param_label)] == [(knob, NAME)], 'then the label'
        colours = self.m.calls(self.label_colour)
        assert len(colours) <= 1 and all(c[0] == knob for c in colours)
        return colours[0][1] if colours else None


@pytest.fixture
def label(m4emu):
    return Label(m4emu)


def test_the_feature():
    assert lc.FLAG == 'HX_LABEL_COLOR' and getattr(lc, 'WEB', True) is True, 'every web build: a Global Setting, no checkbox'
    assert lc.MENU == 'Displays' and lc.BESIDE == tap_color.REPLACES, "beside Tap LED Color, in Tap Tempo LED's page"
    assert lc.XL_PORTED and lc.XL_SETTINGS == lc.SETTINGS


def test_the_setting_is_the_tap_led_palette_teal_first_and_white():
    assert SETTING.label == b'Color\nLabel' and SETTING.default == 0 and SETTING.values[0] == b'Teal'
    assert sorted(SETTING.values) == sorted(tap_color.SETTINGS[0].values[:10]), 'no Rainbow, Random or Off'
    assert all(len(v) <= 8 for v in SETTING.values)
    assert IDS['label_color.color'] == 0xf1
    assert setting_ids.packing()[0xf1] == (111, 4, 4), "beside Tap LED Color's bits 0..3"


def test_each_value_is_its_palette_colour_and_white_the_stock_labels_white():
    palette = dict(zip(tap_color.SETTINGS[0].values, tap_color.TEXTS))
    assert lc.COLOURS == tuple(WHITE if v == b'White' else palette[v] for v in SETTING.values)
    assert lc.COLOURS[0] == TEAL and GRAY not in lc.COLOURS


@pytest.mark.parametrize('pid', (0xcc, 0xdf, 0xf9, 0xff))
def test_an_hxtra_setting_is_teal_by_default(label, pid):
    assert label.colour(1, pid) == TEAL


@pytest.mark.parametrize('value', range(len(SETTING.values)))
def test_an_hxtra_setting_takes_label_colors_colour(label, value):
    label.value = value
    assert label.colour(2, 0xdf) == lc.COLOURS[value]


@pytest.mark.parametrize('value', (len(SETTING.values), 0xff))
def test_a_value_past_the_palette_is_teal(label, value):
    label.value = value
    assert label.colour(0, 0xcc) == TEAL


@pytest.mark.parametrize('value', range(len(SETTING.values)))
def test_every_value_leaves_a_stock_setting_white(label, value):
    label.value = value
    assert label.colour(1, 25) == WHITE


@pytest.mark.parametrize('pid', (0, 25, 26, 0xcb, 0x100, 0x17e))
def test_a_stock_setting_stays_white(label, pid):
    assert label.colour(1, pid) == WHITE


@pytest.mark.parametrize('index', (7, 8, 9))
def test_a_gr_knob_is_teal(label, index):
    assert label.param(1, DELUXE, index) == TEAL


@pytest.mark.parametrize('index', (0, 6))
def test_a_compressors_own_parameter_keeps_the_page_loops_white(label, index):
    assert label.param(1, DELUXE, index) is None


@pytest.mark.parametrize('index', (0, 5, 9))
def test_every_nam_parameter_is_teal(label, index):
    assert label.param(2, NAM_ID, index) == TEAL


def test_a_stock_model_keeps_white(label):
    assert label.param(0, 120, 9) is None


def test_the_second_model_of_a_block_is_matched_by_its_own_id(label):
    assert label.param(0, NAM_ID, 1, second=DELUXE) == TEAL
    assert label.param(0, 120, 8, second=DELUXE) is None, "the first model's ID does not count"


@pytest.mark.parametrize('value', (None, 1, len(SETTING.values) - 1))
def test_a_gr_knob_takes_label_colors_colour(label, value):
    label.value = value
    assert label.param(3, DELUXE, 8) == lc.COLOURS[value or 0]
    assert label.param(3, DELUXE, 2) is None, "the compressor's own keeps white"


@pytest.mark.parametrize('value', (None, 2, len(SETTING.values) - 1))
def test_label_any_gives_the_tuner_page_label_colors_colour(label, value):
    label.value = value
    label.m.log.clear()
    label.m.call(MOD + label.sym['label_any'], 1, WHITE)
    assert [c[:2] for c in label.m.calls(lc.LABEL_COLOUR)] == [(1, lc.COLOURS[value or 0])]


def engine(m4emu, monkeypatch, names):
    """virtual_settings.s in unicorn (tests/test_virtual_settings.py's Engine) serving the settings names, packed as the ledger has them."""
    settings = {f'{features.name(m)}.{s.key}': s for m in MODS for s in getattr(m, 'SETTINGS', ())}
    virt = [(IDS[n], settings[n]) for n in names]
    packing = {IDS[n]: setting_ids.packing()[IDS[n]] for n in names}
    monkeypatch.setattr(tvs, 'assemble', lambda *_, addresses: ENGINE_ASSEMBLE(virt, packing, addresses=addresses))
    e = tvs.Engine(m4emu)
    e.set(111, 3, tvs.FLOAT_ONE)
    return e


@pytest.mark.parametrize('tap', (0, 5, 12))
def test_a_container_a_build_without_label_color_stored_tap_led_color_in_reads_teal(m4emu, monkeypatch, tap):
    tap_id, label_id = IDS['tap_color.color'], IDS['label_color.color']
    old = engine(m4emu, monkeypatch, ['tap_color.color'])
    assert old.m.call(old.va('virt_set'), tap_id, tap) == 0
    kind, word = old.container(111)
    assert kind == 2 and word >> 4 & 0xf == 0, 'an int now, with bits 4..7 clear'
    new = engine(m4emu, monkeypatch, ['tap_color.color', 'label_color.color'])
    assert new.get(label_id) == (0, (2, 0)), 'unset: the default'
    new.set(111, kind, word)
    assert new.get(label_id) == (0, (2, 0)) and new.get(tap_id) == (0, (2, tap))
    assert lc.COLOURS[0] == TEAL


def test_a_turn_of_label_color_repaints_the_page(label):
    label.m.log.clear()
    label.m.call(MOD + label.sym['label_changed'], VIEW, IDS['label_color.color'])
    assert [c[:1] for c in label.m.calls(lc.PAGE)] == [(VIEW,)]


@pytest.mark.parametrize('pid', (25, IDS['tap_color.color'], IDS['label_color.color'] + 1))
def test_a_turn_of_another_setting_leaves_the_page(label, pid):
    label.m.log.clear()
    label.m.call(MOD + label.sym['label_changed'], VIEW, pid)
    assert label.m.calls(lc.PAGE) == []


def test_xl_label_handlers_share_the_same_behavior(m4emu):
    label = Label(m4emu, lc.XL)
    assert label.colour(1, IDS['label_color.color']) == TEAL
    assert label.colour(1, 25) == WHITE
    assert label.param(1, DELUXE, 7) == TEAL
    assert label.param(1, DELUXE, 6) is None
    assert label.param(2, NAM_ID, 1, second=DELUXE) == TEAL


def test_xl_label_color_turn_repaints_its_open_page(m4emu):
    label = Label(m4emu, lc.XL)
    label.m.log.clear()
    label.m.call(MOD + label.sym['label_changed'], VIEW, IDS['label_color.color'])
    assert [call[:1] for call in label.m.calls(lc.XL.page)] == [(VIEW,)]


def test_label_color_is_built_before_tuner():
    assert lc.ORDER < getattr(tuner, 'ORDER', 100) and tuner.LABEL_COLOR == lc.MODULE


def stock_params(di_blend_on=False, dist_on=False):
    import patch_amp as pa
    e0 = stock_e0()
    read = reader(e0)
    return lc.hxtra_params(read, lambda a: struct.unpack('<I', read(a, 4))[0], pa._parse_e0_segments(e0), stock_entry(3),
                           di_blend_on, dist_on)


@pytest.mark.firmware
def test_the_table_is_the_gr_compressors_then_metronome():
    import patch_comp
    params = stock_params()
    assert len(params) == len(patch_comp.COMP_MODELS) + 1, 'no NAM in a stock Entry 3'
    assert dict(params)[119] == 7 and dict(params)[121] == 3, 'Deluxe Comp Mono and Red Squeeze Mono'
    assert params[-1] == (lc.METRONOME, 0)


@pytest.mark.firmware
def test_di_blend_adds_the_outputs_knob():
    from features import di_blend
    assert stock_params(True) == stock_params() + [(di_blend.OUT_PRESET, di_blend.KNOB_INDEX)], 'DI Blend (index 3) in its colour'


def test_apply_names_di_blend_as_p_values_does():
    from features import di_blend
    assert features.name(di_blend) == 'di_blend'     # apply's key into p.values


def test_the_metronome_id_is_patch_clicks():
    import patch_click
    assert lc.METRONOME == patch_click.PRESET_ID


@pytest.mark.firmware
def test_build_sends_the_label_calls_to_the_module(m4emu):
    read, on = built({'HX_LABEL_COLOR': '1'})
    assert 'label_color' in on
    code, sym = m4emu.assemble(lc.MODULE, MODS, IDS, inc={'label.inc': lc.label_inc(stock_params())})
    module = branch_target(lc.LABEL_CALL, read(lc.LABEL_CALL, 4)) - sym['label_colour']
    assert read(module, len(code)) == code
    assert branch_target(lc.PARAM_CALL, read(lc.PARAM_CALL, 4)) == module + sym['label_param']


@pytest.mark.firmware
def test_xl_build_sends_the_label_calls_to_the_module(m4emu):
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    load = lambda n: pa.get_entry_swapped(archive, n)
    stock_read = reader(load(0))
    assert stock_read(0x28dc26b4, 6) == bytes.fromhex('2de9f04fa7b0')
    assert stock_read(0x28dc2716, 4) == bytes.fromhex('9df86c20')
    assert stock_read(0x28dc2744, 4) == bytes.fromhex('9df87030')
    assert branch_target(0x28dd4412, stock_read(0x28dd4412, 4)) == 0x28dc9594
    assert branch_target(0x28dc28f0, stock_read(0x28dc28f0, 4)) == 0x28dc9510
    entries, on = pm.menu_entries(load, [lc, splash], {'HX_LABEL_COLOR': '1'}, IDS, layout=pm.XL_MENU)
    assert lc in on
    read = reader(entries[0])
    params = lc.hxtra_params(stock_read, lambda address: struct.unpack('<I', stock_read(address, 4))[0],
                             pa._parse_e0_segments(load(0)), load(3))
    code, symbols = m4emu.assemble(lc.MODULE, MODS, IDS, inc={'label.inc': lc.label_inc(params, lc.XL)},
                                   layout=pm.XL_MENU)
    module = branch_target(0x28dd4412, read(0x28dd4412, 4)) - symbols['label_colour']
    assert read(module, len(code)) == code
    assert branch_target(0x28dc28f0, read(0x28dc28f0, 4)) == module + symbols['label_param']


@pytest.mark.firmware
def test_without_the_flag_the_label_calls_stay_stock():
    read, on = built({})
    assert 'label_color' not in on
    assert read(lc.LABEL_CALL, 4) == pm.bl(lc.LABEL_CALL, lc.LABEL_COLOUR)
    assert read(lc.PARAM_CALL, 4) == pm.bl(lc.PARAM_CALL, lc.PARAM_LABEL)
    assert read(lc.CHANGED, 4) == lc.CHANGED_STOCK


@pytest.mark.firmware
def test_build_chains_the_slot_repaint_to_label_changed():
    read, _ = built({'HX_LABEL_COLOR': '1'})
    assert read(lc.CHANGED, 4) != lc.CHANGED_STOCK


@pytest.mark.firmware
def test_build_serves_label_color_as_a_virtual_setting():
    assert_virtual(built_e0({'HX_LABEL_COLOR': '1'}), lc, SETTING)


@pytest.mark.firmware
def test_label_color_takes_the_empty_slot_beside_tap_led_color_and_later_settings_keep_their_pages():
    read, _ = built({'HX_LABEL_COLOR': '1', 'HX_TAP_COLOR': '1', 'HX_PRESET_COLOR': '1', 'HX_EXP_DISPLAY': '1'})
    want = (25, IDS['tap_color.color'], IDS['label_color.color'], IDS['preset_color.color'], IDS['preset_color.this'],
            IDS['exp_display.left'], IDS['exp_display.right'], pm.EMPTY_SLOT, pm.EMPTY_SLOT)
    for site in pm.SITES:
        assert struct.unpack('<9H', read(page_table(read, 5, site), 18)) == want, site


def category_tables(read):
    """{(category, site): its slots' IDs} of every category a build's dispatch caves serve from a table of their own: each cave's
    cmp reg,#category; beq pairs, each beq to ldrb page then the table's movw/movt (patch_menu.dispatch_cave)."""
    pages = struct.unpack('<I', read(pm.ARRAYS['pages'][1][0], 4))[0]
    imm = lambda w: ((w >> 16 & 0xff) | (w >> 28 & 7) << 8 | (w >> 10 & 1) << 11 | (w & 0xf) << 12)
    out = {}
    for site, (hook, reg, *_) in pm.SITES.items():
        cave = branch_target(hook, read(hook, 4))
        code = read(cave, 1024)
        at = 0
        while code[at + 1] == 0x28 + reg and code[at + 3] == 0xd0:
            cat = code[at]
            lo, hi = struct.unpack_from('<2I', code, at + 2 + 4 + 2 * code[at + 2] + 2)
            n = 3 * struct.unpack('<I', read(pages + 4 * cat, 4))[0]
            out[cat, site] = struct.unpack(f'<{n}H', read(imm(lo) | imm(hi) << 16, 2 * n))
            at += 4
    return out


@pytest.mark.firmware
def test_every_other_setting_keeps_its_page_and_slot_in_a_build_with_every_feature():
    env = {f: '1' for m in MODS for f in features.flags(m)}
    without = category_tables(built({k: v for k, v in env.items() if k != lc.FLAG})[0])
    with_ = category_tables(built(env)[0])
    assert with_.keys() == without.keys(), 'no category or page added'
    assert {cat for cat, _ in with_} >= {0, 2, 5, 6}, 'Ins/Outs, Footswitches, Displays and the feature sections are read'
    for key, ids in with_.items():
        changed = [(i, a, b) for i, (a, b) in enumerate(zip(without[key], ids)) if a != b]
        if key[0] == 5:
            assert changed == [(2, pm.EMPTY_SLOT, IDS['label_color.color'])], key
        else:
            assert changed == [] and len(ids) == len(without[key]), key


@pytest.mark.firmware
def test_without_tap_led_color_label_color_is_beside_the_stock_tap_tempo_led():
    read, _ = built({'HX_LABEL_COLOR': '1'})
    pages = struct.unpack('<I', read(pm.ARRAYS['pages'][1][0], 4))[0]
    assert struct.unpack('<6I', read(pages, 24)) == (3, 4, 2, 1, 4, 1), 'no new page'
    for site in pm.SITES:
        assert struct.unpack('<3H', read(page_table(read, 5, site), 6)) == (25, 26, IDS['label_color.color']), site


@pytest.mark.firmware
def test_builds_alongside_every_other_feature():
    env = {f: '1' for m in MODS for f in features.flags(m)}
    _, on = built(env)
    assert {'label_color', 'tuner', 'gr', 'tap_color'} <= set(on)


@pytest.mark.firmware
def test_with_dist_xover_the_distortions_follow_with_their_stock_counts():
    import patch_amp as pa
    import patch_dist
    base = stock_params()
    params = stock_params(dist_on=True)
    info = pa.parse_entry3_full(stock_entry(3))
    names = patch_dist.candidates(info)
    assert params[:len(base)] == base and len(params) == len(base) + len(names) == len(base) + 61
    models = {m['name']: m for m in info['models']}
    assert [n for _, n in params[len(base):]] == [patch_dist.insert_at(models[n]['params']) for n in names]
    first = dict(zip(names, (n for _, n in params[len(base):])))
    assert first['HD2_DistTeemahMono'] == 5 and first['HD2_DM4FuzzPi'] == 5
    assert first[patch_dist.BRONZE] == 4 and first[patch_dist.KILLER_Z] == 5, 'their knobs go before Smart'

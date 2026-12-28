"""tools/features/tuner.py and src/m4/tuner.s: Tuner Activation, Lock Tuner Settings and the note names on a third page of the tuner's
settings, run in unicorn at each unit's addresses (the tap, the page's paint, knob turns and presses, Lock On everywhere else, the
note's letter and sign, and the hooks around them), and the HX Stomp firmware (tests/test_tuner_xl.py has the XL's)."""
import hashlib
import struct

import pytest

import features
import patch_menu as pm
import setting_ids
from features import tuner
import image_store
import patch_amp as pa
from firmware import assert_virtual, branch_target, built, built_e0, reader, stock_entry

TUNER_STOCK_LABEL_COLOUR = '26851abab3dfe9fee66569f08d649c09'     # tuner.s with the note names and SHARP, the stock label colour written in
MODS = features.load()
IDS = setting_ids.by_name()
ACTIVATE, LOCK, NOTES = IDS['tuner.activate'], IDS['tuner.lock'], IDS['tuner.notes']
CODE, VIEW, EVENT, TRAMP = 0x28e60000, 0x28500000, 0x28510000, 0x28e70000
LETTERS, LETTER_WIDGET, SHARP = 0x28520000, 0x28530000, 0x245     # a letters table and widget of the test's, and the sharp's index
FLATS = (0, 1, 0, 1, 0, 0, 1, 0, 1, 0, 1, 0)    # C, Db, D, Eb, E, F, Gb, G, Ab, A, Bb, B: the notes named with a flat
VIRT_SET = 0x28e80000        # the virtual settings engine's store, as hxtra_setting_set calls it
FLOAT_ONE = 0x3f800000
UNITS = {'stomp': (tuner.STOMP, pm.STOMP_MENU), 'xl': (tuner.XL, pm.XL_MENU)}


@pytest.fixture(params=list(UNITS))
def unit(request):
    return request.param


def inc(unit='stomp', label_any=None):
    return {'tuner.inc': tuner.tuner_inc(UNITS[unit][0], label_any), 'tuner_sharp.inc': tuner.sharp_inc(SHARP)}


def cstr(m, va):
    data = m.read(va, 32)
    return data[:data.index(b'\0')]


class Page:
    """tuner.s in unicorn at unit's addresses (self.layout): settings {ID: value} behind GET_VALUE, the view at VIEW on `page`."""

    def __init__(self, m4emu, unit='stomp', page=tuner.PAGE):
        lay, menu = UNITS[unit]
        self.layout = lay
        code, sym = m4emu.assemble('src/m4/tuner.s', MODS, IDS, VIRT_SET, inc=inc(unit), layout=menu)
        self.at = {k: CODE + v for k, v in sym.items()}
        self.m = m = m4emu.M4(code, CODE)
        self.settings, self.written, self.steps, self.guard = {}, [], 0, 0
        m.stub(menu.get, self._get)
        m.stub(VIRT_SET, self._set)
        m.stub(lay.steps, lambda m: m.reg('r0', self.steps))
        m.stub(lay.guard, lambda m: m.reg('r0', self.guard))
        for fn in (lay.request, lay.tap_core):
            m.stub(fn)
        for fn in (lay.paint, lay.show, lay.value_text, lay.position, lay.label, *(fn for fn, _ in lay.knob_colours)):
            m.stub(fn)
        for fn in (lay.paint_tbh, lay.paint_end):
            m.stub(fn, code=struct.pack('<H', 0xbd10))                 # pop {r4,pc}: what via() pushed, as the paint's own epilogue
        for fn in (lay.reset_ret, *(site + 4 for site in lay.reset_sites)):
            m.stub(fn, code=struct.pack('<H', 0xbd38))                 # pop {r3,r4,r5,pc}, as the event handler's epilogue
        m.stub(lay.turn + 4, code=struct.pack('<H', 0xbdf8))           # pop {r3-r7,pc}: the stock turn, after the moved prologue
        for fn in (lay.next_read + 4, lay.prev_read + 4, lay.dots_read + 4):
            m.stub(fn, code=struct.pack('<H', 0xbd10))                 # pop {r4,pc}
        m.stub(lay.page_store + 4, code=struct.pack('<H', 0xbd30))     # pop {r4,r5,pc}
        m.stub(lay.note_read + 4, code=struct.pack('<H', 0xbd30))      # pop {r4,r5,pc}: what note() pushed
        m.stub(lay.set_image, lambda m: m.u32(m.reg('r0'), m.reg('r1')))     # an image widget's image is its first word
        m.write(lay.flats, bytes(FLATS))
        m.write(LETTERS, struct.pack('<12I', *range(100, 112)))
        m.u32(lay.accidental, tuner.TUNER_FLAT)
        m.u32(lay.last_note, 57)
        self.page(page)

    def _get(self, m):
        pid = m.reg('r0')
        if pid in self.settings:
            m.u32(m.reg('r1') + 4, self.settings[pid])
            m.reg('r0', 0)
        else:
            m.reg('r0', -1)

    def _set(self, m):
        pid, value = m.reg('r0'), m.reg('r1')
        assert pid in (ACTIVATE, LOCK, NOTES), 'only virtual IDs reach the engine'
        self.written.append((pid, 2, value))
        self.settings[pid] = value
        m.reg('r0', 0)

    def page(self, n):
        self.m.u8(VIEW + 0x74, n)

    def turn(self, knob, steps):
        self.steps = steps
        self.m.write(EVENT, struct.pack('<4Bi', 0, knob, 0, 0, 1234))
        return self.m.call(self.at['tuner_turn'], EVENT, VIEW)

    def press(self, knob):
        return self.m.call(self.at['tuner_press'], VIEW, knob)

    def via(self, cave, *hws):
        """A function that pushes and sets r3/r4 (which m4emu.call keeps for itself) as hws say, then branches to cave, as the stock
        function it hooks does: cave leaves through a stub that pops."""
        a = pm.Asm(TRAMP)
        a.h(*hws)
        a.bw(cave)
        self.m.load(TRAMP, a.bytes())
        return TRAMP

    def painted(self, fn):
        return [regs[:2] for regs in self.m.calls(fn)]

    def note(self, n):
        """tuner_note, as the tuner's update reaches it with a new note n mod 12 (r5), its letters (r2) and letter widget (r0): the
        letter it hands on, and the update's r0 after it."""
        self.m.call(self.via(self.at['tuner_note'], 0xb530, 0x460d), LETTER_WIDGET, n, LETTERS)    # push {r4,r5,lr}; mov r5,r1
        (widget, letter, *_), = self.m.calls(self.layout.note_read + 4)[-1:]
        assert widget == LETTER_WIDGET
        return letter - 100


def test_settings_stay_off_hxtra():
    assert tuner.MENU is False
    assert [s.label for s in tuner.SETTINGS] == [b'Activate', b'Lock', b'Notes']
    assert [(s.values, s.default) for s in tuner.SETTINGS] == [((b'Hold', b'Press'), 0), ((b'Off', b'On'), 0),
                                                               ((b'Flats', b'Sharps'), 0)]


@pytest.mark.parametrize('activate', [None, 0, 2])
def test_tap_in_hold_mode_runs_the_stock_tap_core(m4emu, unit, activate):
    t = Page(m4emu, unit)
    if activate is not None:
        t.settings[ACTIVATE] = activate
    t.m.call(t.at['tuner_tap'], 11, 22, 33, 44)
    assert [args[:4] for args in t.m.calls(t.layout.tap_core)] == [(11, 22, 33, 44)], 'its arguments as the tail call had them'
    assert t.m.calls(t.layout.request) == []


@pytest.mark.parametrize('guard, opened', [(0, True), (1, False)])
def test_tap_in_press_mode_asks_for_the_tuner_as_the_stock_hold_does(m4emu, unit, guard, opened):
    t = Page(m4emu, unit)
    t.settings[ACTIVATE], t.guard = 1, guard
    t.m.call(t.at['tuner_tap'], 11, 22, 33, 44)
    assert [args[0] for args in t.m.calls(t.layout.guard)] == [{'stomp': 5, 'xl': 4}[unit]], 'the unit\'s tuner view'
    assert len(t.m.calls(t.layout.request)) == opened and t.m.calls(t.layout.tap_core) == []


@pytest.mark.parametrize('activate, lock, notes', [(0, 0, 0), (1, 1, 1), (1, 0, 1)])
def test_paint_draws_the_three_knobs(m4emu, unit, activate, lock, notes):
    t = Page(m4emu, unit)
    t.settings.update({ACTIVATE: activate, LOCK: lock, NOTES: notes})
    t.m.call(t.at['tuner_paint'], VIEW)
    assert t.painted(t.layout.show) == [(0, 1), (1, 1), (2, 1)]
    values = (activate, lock, notes)
    texts = [(k, cstr(t.m, va)) for k, va in t.painted(t.layout.value_text)]
    assert texts == [(k, s.values[v]) for k, (s, v) in enumerate(zip(tuner.SETTINGS, values))]
    assert t.painted(t.layout.position) == [(k, FLOAT_ONE * v) for k, v in enumerate(values)]
    assert [(k, cstr(t.m, va)) for k, va in t.painted(t.layout.label)] == [(k, s.label) for k, s in enumerate(tuner.SETTINGS)]
    for fn, colour in t.layout.knob_colours:
        assert t.painted(fn) == [(0, colour), (1, colour), (2, colour)]


def test_paint_draws_unset_and_stray_values_as_the_default(m4emu, unit):
    t = Page(m4emu, unit)
    t.settings.update({LOCK: 7, NOTES: 2})
    t.m.call(t.at['tuner_paint'], VIEW)
    assert [cstr(t.m, va) for _, va in t.painted(t.layout.value_text)] == [b'Hold', b'Off', b'Flats']


@pytest.mark.parametrize('knob, pid', [(0, ACTIVATE), (1, LOCK), (2, NOTES)])
def test_turn_steps_the_setting_and_repaints(m4emu, unit, knob, pid):
    t = Page(m4emu, unit)
    t.settings.update({ACTIVATE: 0, LOCK: 0, NOTES: 0})
    assert t.turn(knob, 1) == 1
    assert t.written == [(pid, 2, 1)] and [args[0] for args in t.m.calls(t.layout.paint)] == [VIEW]
    assert t.m.calls(t.layout.steps)[0][0] == 1234
    assert t.turn(knob, -3) == 1
    assert t.written[-1] == (pid, 2, 0)


@pytest.mark.parametrize('value, steps', [(1, 1), (1, 5), (0, -1), (0, 0)])
def test_turn_past_an_end_changes_nothing(m4emu, unit, value, steps):
    t = Page(m4emu, unit)
    t.settings.update({ACTIVATE: value, LOCK: 0})
    assert t.turn(0, steps) == 1
    assert t.written == [] and t.m.calls(t.layout.paint) == []


def test_turn_of_a_knob_past_the_page_changes_nothing(m4emu, unit):
    t = Page(m4emu, unit)
    assert t.turn(3, 1) == 1
    assert t.written == [] and t.m.calls(t.layout.paint) == []
    assert t.m.calls(t.layout.steps) == [], 'the stock counts detents of knobs 0..2 only'


def test_lock_on_does_not_lock_its_own_page(m4emu, unit):
    t = Page(m4emu, unit)
    t.settings.update({ACTIVATE: 0, LOCK: 1})
    assert t.turn(1, -1) == 1
    assert t.written == [(LOCK, 2, 0)]


@pytest.mark.parametrize('page', [0, 1, 2, 3])
@pytest.mark.parametrize('lock', [0, 1, None])
def test_other_pages_are_stock_unless_locked(m4emu, unit, page, lock):
    t = Page(m4emu, unit, page)
    if lock is not None:
        t.settings[LOCK] = lock
    assert t.turn(0, 1) == (lock == 1)
    assert t.press(0) == (lock == 1)
    assert t.written == [] and t.m.calls(t.layout.steps) == []


@pytest.mark.parametrize('knob, pid', [(0, ACTIVATE), (1, LOCK), (2, NOTES)])
def test_press_resets_to_the_default(m4emu, unit, knob, pid):
    t = Page(m4emu, unit)
    t.settings.update({ACTIVATE: 1, LOCK: 1, NOTES: 1})
    assert t.press(knob) == 1
    assert t.written == [(pid, 2, 0)] and len(t.m.calls(t.layout.paint)) == 1
    assert t.press(knob) == 1
    assert len(t.written) == 1 and len(t.m.calls(t.layout.paint)) == 1, 'already the default'


def test_press_of_a_knob_past_the_page_changes_nothing(m4emu, unit):
    t = Page(m4emu, unit)
    t.settings.update({ACTIVATE: 1, LOCK: 1, NOTES: 1})
    assert t.press(3) == 1
    assert t.written == []


@pytest.mark.parametrize('page, lock, stock', [(0, 0, True), (2, 1, False), (4, 0, False)])
def test_turn_hook_runs_the_stock_turn_only_when_the_handler_lets_it(m4emu, unit, page, lock, stock):
    t = Page(m4emu, unit, page)
    t.settings.update({ACTIVATE: 0, LOCK: lock})
    t.m.write(EVENT, struct.pack('<4Bi', 0, 0, 0, 0, 1))
    t.m.call(t.at['tuner_turn_hook'], EVENT, VIEW, 0x77)
    assert [args[:3] for args in t.m.calls(t.layout.turn + 4)] == ([(EVENT, VIEW, 0x77)] if stock else [])


@pytest.mark.parametrize('knob', [0, 1, 2])
@pytest.mark.parametrize('page, lock, stock', [(1, 0, True), (1, 1, False), (4, 1, False)])
def test_reset_hooks_run_the_stock_reset_only_when_the_handler_lets_it(m4emu, unit, knob, page, lock, stock):
    t = Page(m4emu, unit, page)
    site, = (s for s, k in t.layout.reset_sites.items() if k == knob)
    t.settings.update({ACTIVATE: 1, LOCK: lock, NOTES: 1})
    t.m.call(t.via(t.at[f'tuner_reset{knob}'], 0xb538, 0x460c), 0, VIEW)    # push {r3-r5,lr}; mov r4,r1: the view
    assert [args[1] for args in t.m.calls(site + 4)] == ([VIEW] if stock else [])
    assert len(t.m.calls(t.layout.reset_ret)) == (not stock)
    if page == tuner.PAGE:
        assert t.written == [((ACTIVATE, LOCK, NOTES)[knob], 2, 0)]


@pytest.mark.parametrize('notes', [None, 0, 2])
def test_flats_keep_the_stock_letter_and_sign(m4emu, unit, notes):
    t = Page(m4emu, unit)
    if notes is not None:
        t.settings[NOTES] = notes
    assert [t.note(n) for n in range(12)] == list(range(12))
    assert t.m.calls(t.layout.set_image) == [], 'the flat\'s widget already shows Tuner_Flat'


def test_sharps_name_the_letter_below_and_show_the_sharp(m4emu, unit):
    t = Page(m4emu, unit)
    t.settings[NOTES] = 1
    assert [t.note(n) for n in range(12)] == [0, 0, 2, 2, 4, 5, 5, 7, 7, 9, 9, 11]     # C C# D D# E F F# G G# A A# B
    assert [args[:2] for args in t.m.calls(t.layout.set_image)] == [(t.layout.accidental, SHARP)], 'set once, then kept'
    assert t.m.u32(t.layout.accidental) == SHARP


def test_back_to_flats_the_flat_returns(m4emu, unit):
    t = Page(m4emu, unit)
    t.settings[NOTES] = 1
    t.note(1)
    t.settings[NOTES] = 0
    assert t.note(1) == 1
    widget = t.layout.accidental
    assert [args[:2] for args in t.m.calls(t.layout.set_image)] == [(widget, SHARP), (widget, tuner.TUNER_FLAT)]


@pytest.mark.parametrize('knob, cleared', [(0, False), (1, False), (2, True)])
def test_a_change_of_the_note_names_draws_the_note_again(m4emu, unit, knob, cleared):
    t = Page(m4emu, unit)
    t.settings.update({ACTIVATE: 0, LOCK: 0, NOTES: 0})
    assert t.turn(knob, 1) == 1
    assert t.m.u32(t.layout.last_note) == (0xffffffff if cleared else 57)


def test_the_sharp_is_the_flats_size_in_the_stores_format():
    w, h = len(tuner.SHARP[0]), len(tuner.SHARP)
    assert (w, h) == (10, 28) and all(len(row) == w for row in tuner.SHARP)
    px = tuner.sharp_pixels()
    assert len(px) == 2 * w * h
    at = lambda x, y: struct.unpack_from('<H', px, 2 * (x * h + (h - 1 - y)))[0]     # column by column from the bottom
    assert at(2, 13) == 0xffff and at(0, 0) == 0, 'a stem white, the corner black'


ORDER = [0, 1, tuner.PAGE, 2, 3]       # the pages as paged and dotted: this one third, the string pages after it


@pytest.mark.parametrize('page', range(5))
@pytest.mark.parametrize('entry, read', [('tuner_next_page', 'next_read'), ('tuner_prev_page', 'prev_read')])
def test_paging_reads_the_pages_place_in_the_order(m4emu, unit, page, entry, read):
    t = Page(m4emu, unit, page)
    t.m.call(t.via(t.at[entry], 0xb510), 0, VIEW)                       # push {r4,lr}
    assert [args[3] for args in t.m.calls(getattr(t.layout, read) + 4)] == [ORDER.index(page)]


@pytest.mark.parametrize('place', range(5))
def test_a_page_change_stores_the_page_at_its_new_place(m4emu, unit, place):
    t = Page(m4emu, unit)
    t.m.call(t.via(t.at['tuner_store_page'], 0xb530, 0x4603, 0x460c), place, VIEW)   # push {r4,r5,lr}; mov r3,r0; mov r4,r1
    assert [args[::3] for args in t.m.calls(t.layout.page_store + 4)] == [(VIEW, ORDER[place])]


@pytest.mark.parametrize('page', range(5))
def test_the_page_dots_mark_the_pages_place_in_the_order(m4emu, unit, page):
    t = Page(m4emu, unit, page)
    t.m.call(t.via(t.at['tuner_dots'], 0xb510, 0x460c), 0, VIEW)          # push {r4,lr}; mov r4,r1
    assert [args[0] for args in t.m.calls(t.layout.dots_read + 4)] == [ORDER.index(page)]


@pytest.mark.parametrize('page, to', [(0, 'paint_tbh'), (3, 'paint_tbh'), (4, None), (5, 'paint_end')])
def test_paint_switch_sends_page_4_to_its_paint(m4emu, unit, page, to):
    t = Page(m4emu, unit)
    to = to and getattr(t.layout, to)
    t.settings.update({ACTIVATE: 0, LOCK: 0})
    t.m.call(t.via(t.at['tuner_switch'], 0xb510, 0x4603, 0x460c), page, VIEW)   # push {r4,lr}; mov r3,r0; mov r4,r1
    shown = t.painted(t.layout.show)
    if to is None:
        assert shown == [(0, 1), (1, 1), (2, 1)] and len(t.m.calls(t.layout.paint_end)) == 1
    else:
        assert shown == [] and len(t.m.calls(to)) == 1 and len(t.m.calls(t.layout.paint_end)) == (to == t.layout.paint_end)


def test_without_label_color_the_module_is_the_pinned_one(m4emu):
    now, _ = m4emu.assemble('src/m4/tuner.s', MODS, IDS, VIRT_SET, inc=inc())
    assert hashlib.md5(now).hexdigest() == TUNER_STOCK_LABEL_COLOUR


def test_the_label_row_is_label_colors_when_it_is_built(m4emu, unit):
    layout, menu = UNITS[unit]
    code, sym = m4emu.assemble('src/m4/tuner.s', MODS, IDS, VIRT_SET, inc=inc(unit, 0x28e70120), layout=menu)
    rows = [struct.unpack_from('<II', code, sym['colours'] + 8 * k) for k in range(len(layout.knob_colours))]
    assert rows == [(0x28e70121, 0xffffff)] + [(fn | 1, c) for fn, c in layout.knob_colours[1:]]


@pytest.mark.firmware
def test_a_build_with_label_color_sends_the_page_labels_to_it(monkeypatch):
    placed, real = {}, pm.Patch.module

    def module(self, path, inc=None):
        placed[path] = real(self, path, inc)
        return placed[path]

    monkeypatch.setattr(pm.Patch, 'module', module)
    read, on = built({'HX_TUNER': '1', 'HX_LABEL_COLOR': '1'})
    assert on.index('label_color') < on.index('tuner'), 'built first, so tuner can name it'
    row = placed['src/m4/tuner.s']['colours']
    assert struct.unpack('<II', read(row, 8)) == (placed[tuner.LABEL_COLOR]['label_any'] | 1, 0xffffff)


@pytest.mark.firmware
def test_firmware_has_five_tuner_pages_and_no_hxtra_section_of_its_own():
    e0 = built_e0({'HX_TUNER': '1'})
    read = reader(e0)
    assert read(pm.NAV_CMP, 2) == pm.NAV_CMP_STOCK and read(pm.TEXT_FN, 4) == pm.TEXT_FN_STOCK, 'no HXtra section'
    for s in tuner.SETTINGS:
        assert_virtual(e0, tuner, s)
    for pid in (29, 104):
        assert read(pm.NAMES_LONG + pm.NAME_LEN * pid, pm.NAME_LEN) == bytes(pm.NAME_LEN), 'its old real IDs are left alone'
    assert read(tuner.NEXT_PAGE, 2) == b'\x03\x2b' and read(tuner.PAGE_DOTS, 2) == b'\x05\x20'
    assert all(read(site, 2) == b'\x04\x2b' for site in tuner.PAGE_CLAMPS)
    for site in (tuner.PAINT_SWITCH, tuner.TURN_FN, tuner.TAP_SITE, *tuner.RESET_SITES, tuner.NEXT_READ, tuner.PREV_READ,
                 tuner.PAGE_STORE, tuner.DOTS_READ, tuner.NOTE_READ):
        hw1, hw2 = struct.unpack('<2H', read(site, 4))
        assert hw1 >> 11 == 0x1e and hw2 & 0xd000 == 0x9000, f'no b.w at {site:#x}'


@pytest.mark.firmware
def test_without_its_flag_the_tuner_is_stock():
    read, on = built({})
    assert on == ['edit_keep', 'fs_xl_ids', 'hang_guard', 'save_fix', 'splash']
    assert read(pm.NAV_CMP, 2) == pm.NAV_CMP_STOCK and read(pm.TEXT_FN, 4) == pm.TEXT_FN_STOCK, 'no HXtra section'
    assert read(tuner.NEXT_PAGE, 2) == tuner.NEXT_PAGE_STOCK and read(tuner.PAGE_DOTS, 2) == tuner.PAGE_DOTS_STOCK
    assert read(tuner.TAP_SITE, 4) == pm.thumb_bw(tuner.TAP_SITE, tuner.TAP_CORE) and read(tuner.TURN_FN, 4) == tuner.TURN_FN_STOCK
    assert read(tuner.NOTE_READ, 4) == tuner.NOTE_READ_STOCK


@pytest.mark.firmware
def test_hxtra_holds_only_the_other_features_settings():
    read, on = built({'HX_TUNER': '1', 'HX_BPM': '1'})
    assert on == ['tuner', 'bpm', 'edit_keep', 'fs_xl_ids', 'hang_guard', 'save_fix', 'splash']
    assert read(pm.NAV_CMP, 2) == b'\x06\x2b'
    pages = struct.unpack('<I', read(pm.ARRAYS['pages'][1][0], 4))[0]
    assert struct.unpack('<I', read(pages + 4 * 6, 4))[0] == 1, "BPM's three settings: one page"
    assert read(pm.VIRTUAL_HOOKS['label'][0], 4) != pm.VIRTUAL_HOOKS['label'][1], 'the engine labels BPM\'s virtual settings'


@pytest.mark.firmware
@pytest.mark.parametrize('env', [{'HX_TUNER': '1'}, {'HX_TUNER': '1', 'HX_BPM': '1', 'HX_LABEL_COLOR': '1', 'HX_CLICK': '1'}])
def test_firmware_sends_the_note_to_tuner_note_and_has_the_sharp(monkeypatch, env):
    placed, real = {}, pm.Patch.module

    def module(self, path, inc=None):
        placed[path] = (real(self, path, inc), inc)
        return placed[path][0]

    monkeypatch.setattr(pm.Patch, 'module', module)
    out, _ = pm.menu_entries(stock_entry, env=env)
    read = reader(out[0])
    m, inc = placed['src/m4/tuner.s']
    assert branch_target(tuner.NOTE_READ, read(tuner.NOTE_READ, 4)) == m['tuner_note']
    e7, e8 = out[7], out[8]
    stock_count = struct.unpack_from('<I', stock_entry(7), 0x18)[0]
    sharps = [i for i in range(stock_count, struct.unpack_from('<I', e7, 0x18)[0])
              if (lambda im: (im.width, im.height, e8[im.offset:im.offset + im.length]))(image_store.image_at(e7, e8, i))
              == (10, 28, tuner.sharp_pixels())]
    assert len(sharps) == 1 and inc['tuner_sharp.inc'] == tuner.sharp_inc(sharps[0])
    code = read(m.va, m.symbols['knob_get'])
    assert pa._encode_thumb_movw(1, sharps[0]) in code[m.symbols['tuner_note']:], 'tuner_note gives that image'
    flat = image_store.image_at(e7, e8, tuner.TUNER_FLAT)
    assert (flat.width, flat.height) == (10, 28), 'Tuner_Flat, whose place the sharp takes'

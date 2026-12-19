"""tools/features/breathing_line.py and src/m4/breathing_line.s: the settings and their IDs, the hooks on the firmware, and the
handlers run in tests/m4emu.py against a model of each Type and Color."""
import math
import os
import struct
from types import SimpleNamespace

import pytest

import features
import patch_amp as pa
import patch_menu as pm
import setting_ids
from features import breathing_line as bl, footswitch_view, gr
from firmware import assert_virtual, branch_target, menu_entry0, reader, stock_e0

RATES = [round(2 ** 32 / (ms * 1000)) for ms in (8000, 6000, 4800, 4000, 3200, 2500, 2000, 1500, 1100, 800)]

SCHEMES = [(c, c, c) for c in (0xffffff, 0xff0000, 0x00ff00, 0x0060ff)] + [
    (0xff1800, 0xff7000, 0xffc800), (0x0050ff, 0x00d0ff, 0xd0f8ff), (0x9000ff, 0xff2a7a, 0xff8a00),     # Fire, Ice, Sunset
    (0x0018ff, 0x0090ff, 0x00ffd0), (0x00ff70, 0x00b0ff, 0x9a00ff), (0xff00d0, 0x5000ff, 0x00f0ff)]     # Ocean, Aurora, Neon
BEATS = [1, 4, 2, 2, 2, 1, 8]       # Speed Tempo: beats a cycle for each Type
TEMPO = 10                          # Speed's Tempo value
FSV_HOLD = {sym: off for _, _, sym, off in footswitch_view.HOLDS}['bl_data']    # Footswitch View's hold: ms since a Home paint
SINE = [round(127.5 + 127.5 * math.sin(2 * math.pi * a / 256)) for a in range(256)]


def test_settings_values_defaults_and_ids():
    s = {x.key: x for x in bl.SETTINGS}
    assert [x.label for x in bl.SETTINGS] == [b'Color', b'Type', b'Speed', b'Size', b'Views\nShow Line']
    assert s['color'].values == (b'White', b'Red', b'Green', b'Blue', b'Fire', b'Ice', b'Sunset', b'Ocean', b'Aurora', b'Neon',
                                 b'Rainbow')
    assert s['color'].values[s['color'].default] == b'Rainbow' and len(s['color'].values) == len(SCHEMES) + 1
    assert s['motion'].values == (b'Off', b'Steady', b'Breathe', b'Cylon', b'Comet', b'Heart', b'Sparkle')
    assert s['motion'].values[s['motion'].default] == b'Breathe'
    assert s['speed'].values == tuple(str(n).encode() for n in range(1, 11)) + (b'Tempo',)
    assert s['speed'].values[s['speed'].default] == b'4'
    assert s['thickness'].values == (b'Normal', b'S', b'M', b'L', b'XL')
    assert s['thickness'].default == 0
    assert s['views'].values == (b'Home', b'Edit', b'Both') and s['views'].default == 0
    xl_settings = {setting.key: setting for setting in pm.feature_settings(bl, pm.XL_MENU)}
    assert xl_settings['views'].values == (b'Both', b'Play', b'Edit') and xl_settings['views'].default == 0
    ids = setting_ids.by_name()
    assert (ids['breathing_line.color'], ids['breathing_line.motion'], ids['breathing_line.speed'],
            ids['breathing_line.thickness'], ids['breathing_line.views']) == (0xd7, 0xd8, 0xd9, 0xf7, 0xfa)
    fields = {who: (cid, bit, bits) for _, cid, bit, bits, who, _ in setting_ids.VIRTUAL}
    assert [fields[f'breathing_line.{k}'] for k in ('color', 'motion', 'speed', 'thickness')] == [
        (109, 0, 4), (109, 4, 4), (109, 8, 4), (109, 12, 4)]
    assert fields['breathing_line.views'] == (109, 16, 4)
    assert bl.FLAG == 'HX_BREATHING_LINE'


def breathing_line_paint_hooks(layout, calls=None):
    paint_hooks = []
    patch = SimpleNamespace(layout=layout, modules={})
    patch.module = lambda path, inc: {name: name for name in (
        'bl_paint', 'bl_paint_play', 'bl_paint_edit', 'bl_tick', 'bl_view_lock', 'bl_view_unlock', 'bl_flip_wait')}
    patch.chain_ptr = lambda site, target, **kwargs: paint_hooks.append((site, target))
    patch.chain_bl = lambda site, target, **kwargs: (calls if calls is not None else []).append((site, target, kwargs))
    bl.apply(patch)
    return paint_hooks


def test_stomp_breathing_line_hooks_home_and_edit_paints():
    calls = []
    assert set(breathing_line_paint_hooks(pm.STOMP_MENU, calls)) == {
        (bl.HOME_PAINT_LIT, bl.HOME_PAINT), (bl.EDIT_PAINT_LIT, bl.EDIT_PAINT)}
    assert [c[0] for c in calls] == [bl.LED_TICK_CALL], 'the HX Stomp shows a frame at once: its paint loop is left alone'


def test_xl_breathing_line_makes_the_paint_loop_wait_for_the_flip():
    """The line's repaints come every 25 ms; on the XL a shown frame reaches the panel one or two LCD frames later (#272)."""
    calls = []
    breathing_line_paint_hooks(pm.XL_MENU, calls)
    assert (bl.PAINT_WAKE, bl.PAINT_SEM_TAKE, {'after': 'bl_flip_wait'}) in calls


def test_xl_breathing_line_paints_play_edit_and_pedal_edit_views():
    """Holding MODE opens Pedal Edit, a view of its own with Play's tiles: the line drew on Play only."""
    calls = []
    assert set(breathing_line_paint_hooks(pm.XL_MENU, calls)) == {
        (0x28d99a44, 0x28dcc98d), (bl.XL.paint_lit, bl.XL.paint), (gr.PEDAL_PAINT_LIT, gr.PEDAL_PAINT)}
    assert [c for c in calls if c[0] in gr.PEDAL_LOCKS] == [
        (site, gr.WIDGET_LOCK, {'before': 'bl_view_lock'}) for site in gr.PEDAL_LOCKS]
    assert [c for c in calls if c[0] in gr.PEDAL_SYNCS] == [
        (site, gr.VIEW_SYNC, {'after': 'bl_view_unlock'}) for site in gr.PEDAL_SYNCS]


def test_xl_pedal_edit_transitions_take_the_view_mutex_first(m4emu):
    """Run through the chain stubs the build puts at a transition's lock and sync: mutex, widget lock; sync, mutex released."""
    code, sym = m4emu.assemble('src/m4/breathing_line.s', features.load(), setting_ids.by_name(),
                               inc={'gr.inc': '.equ GR_SHOWN, 0\n', 'breathing.inc': bl.line_inc(bl.XL)}, layout=pm.XL_MENU)
    m = m4emu.M4(code, MOD)
    lock_cave, sync_cave = MOD + 0x40000, MOD + 0x40100
    m.load(lock_cave, pm.chain_cave(lock_cave, gr.WIDGET_LOCK, [MOD + sym['bl_view_lock']], []))
    m.load(sync_cave, pm.chain_cave(sync_cave, gr.VIEW_SYNC, [], [MOD + sym['bl_view_unlock']]))
    for fn in (gr.MUTEX_LOCK, gr.WIDGET_LOCK, gr.VIEW_SYNC, gr.MUTEX_UNLOCK):
        m.stub(fn)
    m.call(lock_cave)
    m.call(sync_cave)
    assert [(fn, regs[0]) for fn, regs in m.log] == [
        (gr.MUTEX_LOCK & ~1, gr.VIEW_MUTEX), (gr.WIDGET_LOCK, 0), (gr.VIEW_SYNC, 0), (gr.MUTEX_UNLOCK & ~1, gr.VIEW_MUTEX)]


def test_stomp_edit_view_is_opt_in_and_uses_the_free_divider_band(line):
    assert line.paint(view='edit', motion=1, color=0, speed=0) == []
    fills = line.paint(view='edit', views=1, motion=1, color=0, speed=0)
    assert len(fills) == 80
    assert [fill[1] for fill in fills] == list(range(0, 320, 4))
    assert {(fill[2], fill[4]) for fill in fills} == {(120, 2)}
    assert len(line.paint(view='edit', views=2, motion=1, color=0, speed=0)) == 80
    assert line.paint(view='play', views=1, motion=1, color=0, speed=0) == []
    assert len(line.paint(view='play', views=2, motion=1, color=0, speed=0)) == 80


def test_stomp_edit_animation_requests_both_edit_paint_lists(line):
    line.paint(view='edit', views=1, motion=2, color=0, speed=0)
    for _ in range(25):
        line.call('bl_tick')
    assert [args[:2] for args in line.m.calls(bl.STOMP.redraw)] == [(1, 1)]


@pytest.mark.parametrize('thickness', [0, 3])
def test_stomp_edit_off_restores_the_free_divider_band(line, thickness):
    line.m.stub(FILL, model_fill)
    fb, screen = FBS[0], background()
    line.m.write(fb, screen)
    shown = line.paint(fb=fb, view='edit', views=1, motion=1, color=0, speed=0, thickness=thickness)
    assert line.m.read(fb, FB_BYTES) == drawn(screen, shown)
    assert line.paint(fb=fb, view='edit', views=0, motion=1, color=0, speed=0) == []
    assert line.m.read(fb, FB_BYTES) == screen
    assert not any(line.dirty(k) for k in range(4))


# --- the build, on the stock firmware ---

@pytest.mark.firmware
@pytest.mark.parametrize('count, width', [(1, 320), (3, 106), (4, 80), (8, 40)])
def test_xl_stock_divider_sizes_one_selection_over_a_background(m4emu, count, width):
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    stock = reader(pa.get_entry_swapped(archive, 0))
    size, position, selected = 0x28e2aed0, 0x28e2aeb8, 0x281f9298
    assert branch_target(0x28dc97f0, stock(0x28dc97f0, 4)) == size
    assert branch_target(0x28dc980c, stock(0x28dc980c, 4)) == position
    assert struct.unpack('<II', stock(0x28dc9818, 8)) == (selected, selected - 0x1c)
    assert struct.unpack('<II', stock(0x28dc89d8, 8)) == (selected - 0x1c, selected)
    assert bl.XL.play_segments == bl.XL.edit_segments == selected - 0x1c
    assert struct.unpack('<I', stock(0x28d99df8, 4))[0] == 0x28d96565
    assert struct.unpack('<I', stock(0x28d99e0c, 4))[0] == 0x2812c240
    assert branch_target(0x28dc880e, stock(0x28dc880e, 4)) == 0x28e2ad98
    assert branch_target(0x28dc8818, stock(0x28dc8818, 4)) == 0x28e2ad98
    machine = m4emu.M4(stock(0x28dc97c8, 0x58), 0x28dc97c8)
    machine.stub(size)
    machine.stub(position)
    machine.u32(selected + 8, 119)
    machine.call(0x28dc97c8, count)
    assert [args[:3] for args in machine.calls(size)] == [(selected, width, 2)]
    assert [args[:3] for args in machine.calls(position)] == ([(selected, 0, 119)] if count == 1 else [])


@pytest.mark.firmware
def test_xl_build_hooks_edit_divider_and_tick():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    load = lambda index: pa.get_entry_swapped(archive, index)
    entries, enabled = pm.menu_entries(load, features.load(), {'HX_BREATHING_LINE': '1'},
                                       setting_ids.by_name(), layout=pm.XL_MENU)
    assert 'breathing_line' in [features.name(feature) for feature in enabled]
    read, stock = reader(entries[0]), reader(load(0))
    assert read(bl.XL.play_paint_lit, 4) != stock(bl.XL.play_paint_lit, 4)
    assert read(bl.XL.paint_lit, 4) != stock(bl.XL.paint_lit, 4)
    assert read(bl.XL.tick, 4) != stock(bl.XL.tick, 4)
    assert struct.unpack('<I', stock(gr.PEDAL_PAINT_LIT, 4))[0] == gr.PEDAL_PAINT
    assert read(gr.PEDAL_PAINT_LIT, 4) != stock(gr.PEDAL_PAINT_LIT, 4)
    assert branch_target(bl.PAINT_WAKE, stock(bl.PAINT_WAKE, 4)) == bl.PAINT_SEM_TAKE
    assert branch_target(bl.PAINT_WAKE, read(bl.PAINT_WAKE, 4)) != bl.PAINT_SEM_TAKE
    for site, original in [*((s, gr.WIDGET_LOCK) for s in gr.PEDAL_LOCKS), *((s, gr.VIEW_SYNC) for s in gr.PEDAL_SYNCS)]:
        assert branch_target(site, stock(site, 4)) == original
        assert branch_target(site, read(site, 4)) != original
    for setting in pm.feature_settings(bl, pm.XL_MENU):
        assert_virtual(entries[0], bl, setting)
    assert b''.join(pm.padded(v) for v in (b'Normal', b'S', b'M', b'L', b'XL')) in entries[0]


@pytest.mark.firmware
def test_xl_existing_breathing_settings_keep_both_views(m4emu):
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    entries, _ = pm.menu_entries(lambda n: pa.get_entry_swapped(archive, n), features.load(),
                                 {'HX_BREATHING_LINE': '1'}, setting_ids.by_name(), layout=pm.XL_MENU)
    _, poff, slen, va, _ = pa._parse_e0_segments(entries[0])[6]
    m = m4emu.M4(entries[0][poff:poff + slen], va)
    record = pm.XL_MENU.virtual_addresses['RECORDS'] + 40 * 109
    m.write(record + 8, struct.pack('<BxxxI', 2, 0x432a))
    out = 0x28f10000
    assert m.call(pm.XL_MENU.get, IDS['views'], out) == 0
    assert struct.unpack('<BxxxI', m.read(out, 8)) == (2, 0)
    assert bl.XL_SETTINGS[-1].values[0] == b'Both'



XL_HIDE_HEADER, XL_SHOW_DIVIDER = 0x28dc8aa4, 0x28dc9150    # stock: every header widget hidden; the divider's setVisible


@pytest.mark.firmware
def test_xl_stock_menu_hides_the_divider_and_panel_0_is_no_panel():
    """What the Play gate rests on: the byte the stock current-panel test reads, set_panel(0) storing 0 there, the Menu's
    hide-all on show and on close, and the Command Center's panel 13 showing the divider again."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    stock = reader(pa.get_entry_swapped(pa.load_l6ia_from_any(path)[0], 0))
    word = lambda va: struct.unpack('<I', stock(va, 4))[0]
    panels = 0x28e2b474
    assert word(0x28d98d08) == bl.XL.panel
    assert word(panels) == 0
    assert word(0x28d9749c) == bl.XL.panel
    assert word(0x28dc9158) == bl.XL.play_segments
    assert branch_target(0x28dc9154, stock(0x28dc9154, 4)) == 0x28e2afc0
    assert word(panels + 4 * 2) == 0x2812a344
    assert branch_target(0x28dd408c, stock(0x28dd408c, 4)) == XL_HIDE_HEADER
    assert branch_target(0x28dd40b2, stock(0x28dd40b2, 4)) == XL_HIDE_HEADER
    assert branch_target(0x28dc0cdc, stock(0x28dc0cdc, 4)) == XL_SHOW_DIVIDER

@pytest.mark.firmware
def test_build_serves_the_settings_virtually_and_hooks_the_paint_and_the_tick():
    e0 = stock_e0()
    new, on = menu_entry0(e0, None, {'HX_BREATHING_LINE': '1'})
    assert 'breathing_line' in [features.name(m) for m in on]
    for s in bl.SETTINGS:
        assert_virtual(new, bl, s)
    assert b''.join(pm.padded(v) for v in (b'Normal', b'S', b'M', b'L', b'XL')) in new
    read, stock = reader(new), reader(e0)
    assert read(bl.HOME_PAINT_LIT, 4) != stock(bl.HOME_PAINT_LIT, 4)
    assert read(bl.EDIT_PAINT_LIT, 4) != stock(bl.EDIT_PAINT_LIT, 4)
    assert read(bl.LED_TICK_CALL, 4) != stock(bl.LED_TICK_CALL, 4)


@pytest.mark.firmware
def test_a_build_with_the_gr_meter_hands_the_line_its_shown_word(monkeypatch):
    """GR is built first (ORDER), so the line gets the address of the word that says its meter shows; without GR, 0."""
    assert gr.ORDER < getattr(bl, 'ORDER', 100)
    seen, real = {}, pm.Patch.module

    def module(self, path, inc=None):
        seen[path] = (real(self, path, inc), inc)
        return seen[path][0]
    monkeypatch.setattr(pm.Patch, 'module', module)
    menu_entry0(stock_e0(), None, {'HX_BREATHING_LINE': '1', 'HX_GR': '1'})
    data = seen[gr.MODULE][0]['data']
    assert seen['src/m4/breathing_line.s'][1]['gr.inc'] == (
        f'.equ GR_SHOWN, {data + gr.SHOWN:#x}\n.equ GR_LAYOUT, {data + gr.LAYOUT:#x}\n'
        f'.equ GR_EDIT_DRAWN, {data + gr.DRAWN:#x}\n')
    seen.clear()
    menu_entry0(stock_e0(), None, {'HX_BREATHING_LINE': '1'})
    assert seen['src/m4/breathing_line.s'][1]['gr.inc'] == (
        '.equ GR_SHOWN, 0x0\n.equ GR_LAYOUT, 0x0\n.equ GR_EDIT_DRAWN, 0x0\n')


@pytest.mark.firmware
def test_xl_build_with_gr_hands_the_line_its_middle_divider_word(monkeypatch):
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    seen, real = {}, pm.Patch.module

    def module(self, path, inc=None):
        seen[path] = (real(self, path, inc), inc)
        return seen[path][0]

    monkeypatch.setattr(pm.Patch, 'module', module)
    pm.menu_entries(lambda n: pa.get_entry_swapped(archive, n), features.load(),
                    {'HX_BREATHING_LINE': '1', 'HX_GR': '1'}, setting_ids.by_name(), layout=pm.XL_MENU)
    gr_module = seen[gr.MODULE][0]
    assert seen['src/m4/breathing_line.s'][1]['gr.inc'] == (
        f'.equ GR_SHOWN, {gr_module["gr_line_middle"]:#x}\n.equ GR_LAYOUT, 0x0\n.equ GR_EDIT_DRAWN, 0x0\n')


PAINT_SEMAPHORE = 0x281f5764         # what the XL repaint request gives and the paint loop takes


@pytest.mark.firmware
def test_xl_paint_loop_paints_again_without_waiting_for_the_flip():
    """The stock loop: take the request, paint, show, start the copy into the next buffer, take the next request. Nothing waits
    for the panel, so a frame shown late can still be on it when the loop paints the buffer after next."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    stock = reader(pa.get_entry_swapped(pa.load_l6ia_from_any(path)[0], 0))
    assert stock(bl.PAINT_WAKE - 2, 2) == bytes.fromhex('5846')                 # mov r0, fp
    assert struct.unpack('<I', stock(0x28dbb240, 4))[0] == PAINT_SEMAPHORE       # fp's literal
    assert branch_target(bl.PAINT_WAKE, stock(bl.PAINT_WAKE, 4)) == bl.PAINT_SEM_TAKE
    assert struct.unpack('<I', stock(0x28dbb678, 4))[0] == PAINT_SEMAPHORE       # the request (0x28dbb630) gives it
    assert branch_target(0x28dbb1b4, stock(0x28dbb1b4, 4)) == SHOW               # show the painted buffer
    assert branch_target(0x28dbb1cc, stock(0x28dbb1cc, 4)) == 0x28da4294         # copy it into the next
    assert stock(0x28dbb1d6, 2) == bytes.fromhex('8fe7')                         # b 0x28dbb0f8: back to the take


SHOW, LCD_IRQ = 0x28d9b420, 0x28d9acb0
UPBASE_WRITE, LCD_EVENT, LCD_IRQ_OFF = 0x28da290c, 0x28d9ac34, 0x28da2978


@pytest.mark.firmware
def test_xl_shown_frame_reaches_the_panel_at_the_second_lcd_interrupt(m4emu):
    """The stock XL show only marks the frame pending; the LCD interrupt writes it to UPBASE, which the panel loads at the
    next frame, the interrupt after. The HX Stomp writes UPBASE in the show itself (0x28d9f990)."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    stock = reader(pa.get_entry_swapped(pa.load_l6ia_from_any(path)[0], 0))
    m = m4emu.M4(stock(SHOW, 0x50), SHOW)
    m.load(LCD_IRQ, stock(LCD_IRQ, 0x90))
    for fn in (0x28da2930, 0x28da2964, 0x28da2948, UPBASE_WRITE, LCD_EVENT, LCD_IRQ_OFF):
        m.stub(fn)
    fb = 0x28d1f650 + 0x25800
    m.write(LCD_UP, bytes([1, 1]))

    def state():
        return tuple(m.read(LCD_PENDING, 3))
    m.call(SHOW, fb)
    assert m.u32(bl.LCD + 0x24) == fb and state() == (1, 0, 0) and m.calls(UPBASE_WRITE) == []
    m.call(LCD_IRQ)
    assert state() == (0, 1, 0) and [regs[0] for regs in m.calls(UPBASE_WRITE)] == [fb]
    m.log.clear()
    m.call(LCD_IRQ)
    assert state() == (0, 0, 1) and m.calls(UPBASE_WRITE) == []
    m.call(LCD_IRQ)
    assert state() == (0, 0, 0) and len(m.calls(LCD_IRQ_OFF)) == 1


# --- the handlers, run in unicorn: a model of each first ---

M32 = 0xffffffff
CENTRE = 632                        # the line's middle in 1/16 strips
EYE_CORE = 64                       # Cylon's eye: full on 4 strips either side of its centre


def fall(d, width):
    return 0 if not 0 <= d < width else 255 - d * 255 // width


def fall2(d, width):
    return (fall(d, width) ** 2 + 255) >> 8


def beat(u):
    return 0 if not 0 <= u < 56 else u * 255 // 6 if u < 6 else fall2(u - 6, 50)


def spark(phase, strip, seed):
    h = (strip + 80 * (seed + (phase >> 6))) * 0x9e3779b1 & M32
    h ^= h >> 15
    h = h * 0x85ebca6b & M32
    h ^= h >> 13
    if h >> 28 >= 3:
        return 0
    d = (phase & 63) - (h >> 8 & 31)
    return 0 if d < 0 else 128 + 127 * d if d < 2 else fall2(d - 2, 30)


def sparkle(strip, t, cycles):
    return max(spark(t, strip, 8 * cycles & M32), spark((t + 32) & 255, strip, 8 * cycles + 4 & M32))


def level(motion, strip, t16, cycles=0):
    t, at = t16 >> 8, strip * 16
    if motion in (0, 1):
        return 255
    if motion == 2:
        return (SINE[(t + 192) & 255] ** 2 + 255) >> 8
    if motion == 3:
        eye, trail = SINE[(t + 192) & 255] * 79 * 16 // 255, 2 * abs(SINE[t] - 128) + 32
        behind = eye - at if t < 128 else at - eye
        return fall2(max(behind - EYE_CORE, 0), trail) if behind >= 0 else fall(max(-behind - EYE_CORE, 0), 24)
    if motion == 4:
        behind = (t16 * (80 * 16 + 320) >> 16) - at
        return fall2(behind, 320) if behind >= 0 else fall(-behind, 16)
    if motion == 5:
        return max(beat(t), beat(t - 48) * 3 // 4) * (255 - abs(at - CENTRE) * 150 // CENTRE) >> 8
    return sparkle(strip, t, cycles)


def hue(h):
    region, up = h // 43, (h % 43) * 6
    down = 255 - up
    return [(255, up, 0), (down, 255, 0), (0, 255, up), (0, down, 255), (up, 0, 255), (255, 0, down)][region]


def rgb(r, g, b):
    return r << 16 | g << 8 | b


def dim(c):
    """A quarter of each channel: a colour at level 0."""
    return sum(((c >> s & 255) // 4) << s for s in (0, 8, 16))


def lift(lvl):
    """The level eased out, so the line spends less time near its dimmest."""
    return 255 - (((255 - lvl) ** 2 + 255) >> 8)


def mix(a, b, k):
    k += k >> 7
    return sum(((a >> s & 255) + (((b >> s & 255) - (a >> s & 255)) * k >> 8)) << s for s in (0, 8, 16))


def colour(scheme, strip, t16, lvl):
    h = (strip * 16 // 5 + (t16 >> 8)) & 255
    if scheme == len(SCHEMES):
        c = rgb(*hue(h))
    else:
        stops, seg = SCHEMES[scheme], h * 3 >> 8
        c = mix(stops[seg], stops[(seg + 1) % 3], h * 3 & 255)
    return mix(dim(c), c, lift(lvl))


MOD = 0x28e60000
SEGMENTS, NODES = 0x2812a594, 0x2812b000
REDRAW, GET_VALUE, CLOCK, LOCK, UNLOCK, FILL = 0x28db8508, 0x28e1f844, 0x28da6458, 0x28e24970, 0x28e24ae8, 0x100017e8
IDS = {'color': 0xd7, 'motion': 0xd8, 'speed': 0xd9, 'thickness': 0xf7, 'views': 0xfa}
START_MS = 2000                     # the line starts this long after the first Home paint
_code = {}


class Line:
    """breathing_line.s in the M4, with a stock or XL divider; settings and the clock are modelled."""

    def __init__(self, m4emu, text, sym, profile=bl.STOMP):
        self.sym, self.settings, self.now, self.fills = sym, {}, 0, []
        self.profile = profile
        self.m = m4emu.M4(text, MOD)
        for at in (profile.redraw & ~1, profile.lock & ~1, profile.unlock & ~1):
            self.m.stub(at)
        self.m.stub(profile.get & ~1, self.get_value)
        self.m.stub(profile.clock & ~1, lambda m: m.reg('r0', self.now))
        self.m.stub(FILL, lambda m: self.fills.append((m.reg('r0'), m.reg('r1'), m.reg('r2'), m.reg('r3'), *m.stack_args(3))))
        if profile is bl.XL:
            for k in range(2):
                self.segment(k, h=2 if k == 1 else 1, segments=profile.edit_segments, node_index=k)
        else:
            for k in range(4):
                self.segment(k, segments=profile.play_segments, node_index=k)
        self.set_data(6, START_MS + 1)

    def segment(self, k, h=1, visible=1, segments=None, node_index=None):
        segments = segments if segments is not None else self.profile.play_segments
        node_index = k if node_index is None else node_index
        w = segments + 0x1c * k
        if self.profile is bl.XL and segments == self.profile.edit_segments:
            self.m.u32(w + 4, 0)
            self.m.u32(w + 8, 120)
            self.m.u32(w + 12, 320)
            self.m.u32(w + 16, h)
            self.m.u8(w + 0x14, 6)
            self.m.u8(w + 0x15, visible)
        else:
            self.m.write(w, struct.pack('<5I', 0x666666, 80 * k, 0x77, 80, h) + bytes([0, visible, 0, 0]))
        self.m.u32(w + 0x18, NODES + 0x28 * node_index)
        self.m.u8(NODES + 0x28 * node_index + 0x24, 0)

    def dirty(self, k):
        return self.m.read(NODES + 0x28 * k + 0x24, 1)[0]

    def get_value(self, m):
        m.write(m.reg('r1'), struct.pack('<II', 2, self.settings.get(m.reg('r0'), m.reg('r2'))))
        m.reg('r0', 0)

    def call(self, sym, *args):
        self.m.log.clear()
        return self.m.call(MOD + self.sym[sym], *args)

    def data(self, i):
        return self.m.u32(MOD + self.sym['bl_data'] + 4 * i)

    def set_data(self, i, v):
        self.m.u32(MOD + self.sym['bl_data'] + 4 * i, v)

    def paint(self, fb=0x28d1ce98, stock=None, view=None, **settings):
        self.settings = {IDS[k]: v for k, v in settings.items()} | (stock or {})
        self.fills = []
        view = view or ('edit' if self.profile is bl.XL else 'play')
        if self.profile is bl.XL and view == 'play':
            selected = self.profile.play_segments + 0x1c
            self.m.u32(selected + 4, 240)
            self.m.u32(selected + 8, 119)
            self.m.u32(selected + 12, 80)
        self.call(f'bl_paint_{view}', fb)
        return self.fills

    def expected_redraw(self):
        if self.profile is bl.XL:
            return (1, 1) if self.data(7) == 0 else (1, 0)
        return (1, 1) if self.data(7) == 1 else (0, 1)


@pytest.fixture
def line(m4emu):
    if 'line' not in _code:
        _code['line'] = m4emu.assemble('src/m4/breathing_line.s', features.load(), setting_ids.by_name(),
                                       inc={'gr.inc': '.equ GR_SHOWN, 0\n.equ GR_LAYOUT, 0\n.equ GR_EDIT_DRAWN, 0\n',
                                            'breathing.inc': bl.line_inc()})
    return Line(m4emu, *_code['line'])


GR_SHOWN = 0x28e7f000               # the GR meter's shown word, in a build with both
GR_LAYOUT = GR_SHOWN + gr.LAYOUT - gr.SHOWN


@pytest.fixture
def line_gr(m4emu):
    if 'line_gr' not in _code:
        _code['line_gr'] = m4emu.assemble('src/m4/breathing_line.s', features.load(), setting_ids.by_name(),
                                      inc={'gr.inc': f'.equ GR_SHOWN, {GR_SHOWN:#x}\n.equ GR_LAYOUT, {GR_LAYOUT:#x}\n'
                                                     f'.equ GR_EDIT_DRAWN, {GR_SHOWN + gr.DRAWN - gr.SHOWN:#x}\n',
                                          'breathing.inc': bl.line_inc()})
    return Line(m4emu, *_code['line_gr'])


@pytest.fixture
def line_xl(m4emu):
    if 'line_xl' not in _code:
        _code['line_xl'] = m4emu.assemble('src/m4/breathing_line.s', features.load(), setting_ids.by_name(),
                                      inc={'gr.inc': '.equ GR_SHOWN, 0\n.equ GR_LAYOUT, 0\n.equ GR_EDIT_DRAWN, 0\n',
                                          'breathing.inc': bl.line_inc(bl.XL)},
                                          layout=pm.XL_MENU)
    return Line(m4emu, *_code['line_xl'], profile=bl.XL)


def test_xl_edit_divider_is_animated_with_xl_apis(line_xl):
    fills = line_xl.paint(fb=0x28d1f650, motion=1, color=0, speed=0)
    assert len(fills) == 80
    assert [fill[1] for fill in fills] == list(range(0, 320, 4))
    assert all(fill[0] == 0x28d1f650 and fill[2] == 120 and fill[3] == 4 and fill[4] == 2 for fill in fills)


def test_xl_edit_divider_guard_skips_other_rectangles(line_xl):
    for k in range(2):
        line_xl.m.u32(bl.XL.segments + 0x1c * k + 12, 319)
    assert line_xl.paint(fb=0x28d1f650, motion=1, color=0, speed=0) == []


def test_xl_play_divider_uses_the_native_rectangle_pair(line_xl):
    fills = line_xl.paint(fb=0x28d1f650, motion=1, color=0, speed=0, view='play')
    assert len(fills) == 80
    assert [fill[1] for fill in fills] == list(range(0, 320, 4))
    assert {(fill[2], fill[4]) for fill in fills if fill[1] < 240} == {(156, 1)}
    assert {(fill[2], fill[4]) for fill in fills if fill[1] >= 240} == {(155, 2)}


def test_xl_animation_requests_the_edit_display_list(line_xl):
    line_xl.paint(fb=0x28d1f650, motion=2, color=0, speed=0)
    for _ in range(25):
        line_xl.call('bl_tick')
    assert [args[:2] for args in line_xl.m.calls(bl.XL.redraw)] == [(1, 0)]


def test_xl_play_animation_requests_both_display_lists(line_xl):
    line_xl.paint(fb=0x28d1f650, motion=2, color=0, speed=0, view='play')
    for _ in range(25):
        line_xl.call('bl_tick')
    assert [args[:2] for args in line_xl.m.calls(bl.XL.redraw)] == [(1, 1)]


def hide_xl_divider(line):
    for k in range(2):
        line.m.u8(bl.XL.play_segments + 0x1c * k + 0x15, 0)


def test_xl_play_draws_over_the_divider_a_closed_panel_left_hidden(line_xl):
    """#384: the Menu's hide-all hides the divider and Play never shows it again; with no panel up the line still draws."""
    hide_xl_divider(line_xl)
    fills = line_xl.paint(fb=0x28d1f650, motion=1, color=0, speed=0, view='play')
    assert len(fills) == 80
    assert {(fill[2], fill[4]) for fill in fills if fill[1] < 240} == {(156, 1)}
    assert {(fill[2], fill[4]) for fill in fills if fill[1] >= 240} == {(155, 2)}


def test_xl_play_still_needs_the_divider_geometry(line_xl):
    hide_xl_divider(line_xl)
    line_xl.m.u32(bl.XL.play_segments + 12, 319)
    assert line_xl.paint(fb=0x28d1f650, motion=1, color=0, speed=0, view='play') == []


@pytest.mark.parametrize('panel', [2, 11, 13])
def test_xl_play_draws_nothing_while_a_panel_is_up(line_xl, panel):
    """The Menu (2) and the Command Center's panels (11, 13) own the screen over Play; 13 even shows the divider again."""
    line_xl.m.u8(bl.XL.panel, panel)
    assert line_xl.paint(fb=0x28d1f650, motion=1, color=0, speed=0, view='play') == []


def test_xl_play_line_comes_back_when_the_panel_closes(line_xl):
    """Repaints go on under a panel, so the first Play paint after it closes draws the line without a VIEW press."""
    line_xl.m.u8(bl.XL.panel, 2)
    hide_xl_divider(line_xl)
    line_xl.paint(fb=0x28d1f650, motion=2, color=0, speed=0, view='play')
    for _ in range(25):
        line_xl.call('bl_tick')
    assert [args[:2] for args in line_xl.m.calls(bl.XL.redraw)] == [(1, 1)]
    line_xl.m.u8(bl.XL.panel, 0)
    assert len(line_xl.paint(fb=0x28d1f650, motion=1, color=0, speed=0, view='play')) == 80


def test_xl_edit_draws_under_its_home_panel_but_not_over_a_hidden_divider(line_xl):
    """Edit's own layouts show the divider, so there hidden still means not drawn; the panel gate is Play's alone."""
    line_xl.m.u8(bl.XL.panel, 1)
    assert len(line_xl.paint(fb=0x28d1f650, motion=1, color=0, speed=0)) == 80
    hide_xl_divider(line_xl)
    assert line_xl.paint(fb=0x28d1f650, motion=1, color=0, speed=0) == []


def test_only_the_xl_line_reads_the_panel():
    """The HX Stomp's line is built from the same source: its build stays as it was."""
    assert f'LINE_PANEL, {bl.XL.panel:#x}' in bl.line_inc(bl.XL)
    assert 'LINE_PANEL' not in bl.line_inc()


LCD_UP, LCD_PENDING, LCD_WRITTEN = bl.LCD, bl.LCD + bl.LCD_FLIP, bl.LCD + bl.LCD_FLIP + 1


class Flips:
    """The XL display state as the LCD interrupt moves a shown frame on: (pending, written) after each sleep of the wait."""

    def __init__(self, line, states, up=(1, 1)):
        self.line, self.states, self.sleeps = line, list(states), []
        line.m.write(LCD_UP, bytes(up))
        self.set(self.states.pop(0) if self.states else (0, 0))
        line.m.stub(bl.XL.sleep, self.sleep)

    def set(self, state):
        self.line.m.write(LCD_PENDING, bytes(state))

    def sleep(self, m):
        self.sleeps.append(m.reg('r0'))
        if self.states:
            self.set(self.states.pop(0))


def test_xl_flip_wait_returns_at_once_when_the_last_frame_is_on_the_panel(line_xl):
    flips = Flips(line_xl, [(0, 0)])
    line_xl.call('bl_flip_wait')
    assert flips.sleeps == []


def test_xl_flip_wait_sleeps_until_the_frame_is_loaded(line_xl):
    """Pending until the next LCD interrupt writes it to UPBASE, then written until the one after loads it."""
    flips = Flips(line_xl, [(1, 0), (1, 0), (0, 1), (0, 1), (0, 0)])
    line_xl.call('bl_flip_wait')
    assert flips.sleeps == [1000] * 4


def test_xl_flip_wait_gives_up_after_its_limit(line_xl):
    flips = Flips(line_xl, [(1, 0)])
    line_xl.call('bl_flip_wait')
    assert flips.sleeps == [1000] * 50


@pytest.mark.parametrize('up', [(0, 1), (1, 0), (0, 0)])
def test_xl_flip_wait_does_not_wait_while_the_panel_is_down(line_xl, up):
    """No LCD interrupt runs to clear a pending frame: waiting would only slow every paint."""
    flips = Flips(line_xl, [(1, 1)], up=up)
    line_xl.call('bl_flip_wait')
    assert flips.sleeps == []


def test_xl_paint_loop_waits_for_its_request_then_the_flip(line_xl):
    """Through the chain stub the build puts at the loop's semaphore take: the take, then the wait; the take's result kept."""
    m = line_xl.m
    cave = MOD + 0x40000
    m.load(cave, pm.chain_cave(cave, bl.PAINT_SEM_TAKE, [], [MOD + line_xl.sym['bl_flip_wait']]))
    m.stub(bl.PAINT_SEM_TAKE, lambda m: m.reg('r0', 7))
    flips = Flips(line_xl, [(1, 0), (0, 0)])
    m.log.clear()
    assert m.call(cave, PAINT_SEMAPHORE) == 7
    assert [(fn, regs[0]) for fn, regs in m.log] == [(bl.PAINT_SEM_TAKE, PAINT_SEMAPHORE), (bl.XL.sleep, 1000)]
    assert flips.sleeps == [1000]


def test_stomp_animation_requests_the_home_display_list(line):
    line.paint(motion=2, color=0, speed=0, view='play')
    for _ in range(25):
        line.call('bl_tick')
    assert [args[:2] for args in line.m.calls(REDRAW)] == [(0, 1)]


PHASES = (0, 1, 0x1234, 0x3fff, 0x4000, 0x7fff, 0x8000, 0x8001, 0xa000, 0xbfff, 0xc000, 0xfeff, 0xffff)


@pytest.mark.parametrize('motion', range(7))
def test_level_matches_the_model(line, motion):
    for strip in range(80):
        for t16 in PHASES + tuple(range(0, 0x10000, 0x0f1)):
            if strip % 7 and t16 not in PHASES:
                continue
            assert line.call('bl_level', motion, strip, t16) == level(motion, strip, t16), (strip, hex(t16))
    line.set_data(5, 7)
    for strip in range(80):
        assert line.call('bl_level', motion, strip, 0x5a00) == level(motion, strip, 0x5a00, 7), 'cycle 7'


def test_levels_have_their_shape():
    assert level(2, 0, 0) == 0 and level(2, 0, 128 << 8) == 255
    assert level(3, 0, 0) == 255 and level(3, 79, 0x8000) == 255 and level(3, 40, 0) == 0
    fast = [level(3, s, 64 << 8) for s in range(80)]
    full = [s for s, v in enumerate(fast) if v == 255]
    assert len(full) >= 8 and full == list(range(full[0], full[-1] + 1)), 'a wide eye, full on across its middle'
    assert sum(v > 0 for v in fast[:full[0]]) > 12 and sum(v > 0 for v in fast[full[-1] + 1:]) < 3, 'a long trail behind, a short fade ahead'
    assert level(4, 10, 0) == 0 and max(level(4, 10, t << 8) for t in range(256)) > 240
    assert level(5, 39, 6 << 8) > 250 and level(5, 0, 6 << 8) < 110 and level(5, 39, 54 << 8) > 180 and level(5, 39, 200 << 8) == 0
    for cycles in (0, 1, 2):
        lit = [sum(level(6, s, t << 8, cycles) > 0 for s in range(80)) for t in range(0, 256, 8)]
        assert 0 < min(lit) and max(lit) < 24, 'never dark, and a few strips lit at a time'
    assert [level(6, s, 0x2000, 0) for s in range(80)] != [level(6, s, 0x2000, 1) for s in range(80)], 'new strips each cycle'


def test_shade_is_brighter_than_the_level():
    assert dim(0xffffff) == 0x3f3f3f and colour(0, 0, 0, 0) == 0x3f3f3f, 'a quarter of the colour at level 0'
    assert lift(0) == 0 and lift(255) == 255 and lift(128) > 180, 'half a level shows well over half bright'


def test_hue_matches_the_model(line):
    for h in range(256):
        assert line.call('bl_hue', h) == rgb(*hue(h)), h


@pytest.mark.parametrize('scheme', range(len(SCHEMES) + 1))
def test_colour_matches_the_model(line, scheme):
    for strip in (0, 1, 33, 79):
        for t16 in (0, 0x4000, 0xff00):
            for lvl in (0, 1, 100, 128, 254, 255):
                assert line.call('bl_colour', scheme, strip, t16, lvl) == colour(scheme, strip, t16, lvl)
    if scheme < len(SCHEMES):
        assert colour(scheme, 0, 0, 255) == SCHEMES[scheme][0] and colour(scheme, 0, 0, 0) == dim(SCHEMES[scheme][0])


def test_tables_are_as_modelled(line):
    def words(sym, n):
        return list(struct.unpack(f'<{n}I', line.m.read(MOD + line.sym[sym], 4 * n)))
    assert words('bl_rates', 10) == RATES
    assert words('bl_schemes', 3 * len(SCHEMES)) == [c for stops in SCHEMES for c in stops]
    assert list(line.m.read(MOD + line.sym['bl_sine'], 256)) == SINE


def test_paint_fills_each_strip_as_tall_as_its_segment(line):
    line.segment(2, h=2)
    line.now = 1_000_000
    fills = line.paint(color=1, motion=1, speed=3)
    assert len(fills) == 80
    for i, (fb, x, y, w, h, c, anchor) in enumerate(fills):
        assert (fb, x, y, w, h, c, anchor) == (0x28d1ce98, 4 * i, 0x77, 4, 2 if x // 80 == 2 else 1, 0xff0000, 6)
    assert line.data(0) == 1 and line.data(1) == 0
    assert line.m.calls(LOCK) and line.m.calls(UNLOCK)


def test_paint_skips_a_hidden_segment(line):
    line.segment(0, visible=0)
    assert [x for _, x, *_ in line.paint(motion=3)] == list(range(80, 320, 4))


def test_paint_moves_the_phase_by_the_time_since_the_last(line):
    line.paint(motion=2, speed=9)
    line.now += 400_000                         # half of Speed 10's 0.8 s
    phase = line.data(4)
    fills = line.paint(motion=2, speed=9, color=0)
    assert line.data(4) == (phase + 400_000 * RATES[9]) & 0xffffffff
    t16 = line.data(4) >> 16
    assert abs(t16 - 0x8000) < 4
    assert fills[0][5] == colour(0, 0, t16, level(2, 0, t16))


def test_paint_survives_the_clock_wrapping(line):
    line.now = 0xffff0000
    line.paint(motion=2, speed=0)
    phase = line.data(4)
    line.now = 0x00010000
    line.paint(motion=2, speed=0)
    assert line.data(4) == (phase + 0x20000 * RATES[0]) & 0xffffffff


def f32(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


def tempo_rate(bpm, motion):
    """The Tempo rate: 2^32 / BEATS[motion] beats of a whole-ms beat in µs, rounded as bl_tempo_rate rounds it."""
    cycle = int(60000 / f32_value(bpm)) * 1000 * BEATS[motion]
    q, r = divmod(M32, cycle)
    return q + (r >= cycle >> 1)


def f32_value(x):
    return struct.unpack('<f', struct.pack('<f', x))[0]


def rate_after(line, us, **paint):
    line.paint(**paint)
    phase = line.data(4)
    line.now += us
    line.paint(**paint)
    return (line.data(4) - phase) & M32, us


@pytest.mark.parametrize('motion', range(1, 7))
def test_tempo_runs_a_cycle_in_each_types_beats(line, motion):
    stock = {14: 2, 15: f32(120.0)}                 # Tempo Select Global, Global BPM 120
    delta, us = rate_after(line, 100_000, motion=motion, speed=TEMPO, stock=stock)
    assert delta == us * tempo_rate(120.0, motion)
    assert abs(tempo_rate(120.0, motion) - 2 ** 32 / (500_000 * BEATS[motion])) < 1


def test_tempo_follows_preset_bpm_unless_tempo_select_is_global(line):
    for select in (0, 1):                           # Preset, Snapshot
        stock = {14: select, 15: f32(120.0), 16: f32(90.0)}
        delta, us = rate_after(line, 100_000, motion=2, speed=TEMPO, stock=stock)
        assert delta == us * tempo_rate(90.0, 2)


def test_tempo_takes_the_beat_in_whole_ms_as_the_stock_beat(line):
    stock = {14: 2, 15: f32(133.0)}                 # 451.13 ms: the stock beat runs at 451
    delta, us = rate_after(line, 100_000, motion=5, speed=TEMPO, stock=stock)
    assert delta == us * round(2 ** 32 / (451_000 * BEATS[5]))


@pytest.mark.parametrize('bpm', [0.0, 0.5, 1024.0, float('nan')])
def test_tempo_without_a_tempo_runs_at_the_default_speed(line, bpm):
    stock = {14: 2, 15: f32(bpm)}
    delta, us = rate_after(line, 100_000, motion=2, speed=TEMPO, stock=stock)
    assert delta == us * RATES[bl.SETTINGS[2].default]


def test_paint_uses_the_defaults_for_values_above_max(line):
    fills = line.paint(color=15, motion=12, speed=14)                   # what a 4-bit field holds above each max
    t16 = line.data(4) >> 16
    assert line.data(0) == 1 and len(fills) == 80
    assert fills[5][5] == colour(len(SCHEMES), 5, t16, level(2, 5, t16))


def test_paint_counts_cycles_for_sparkle(line):
    line.paint(motion=6, speed=9)
    counted = []
    for _ in range(4):
        line.now += 500_000                     # 5/8 of a cycle at Speed 10
        line.paint(motion=6, speed=9)
        counted.append(line.data(5))
    assert counted == [0, 1, 1, 2]


def test_off_draws_nothing_and_hands_the_line_back_to_the_stock_segments(line):
    assert line.paint(motion=0) == [] and line.data(0) == 0
    assert not any(line.dirty(k) for k in range(4)), 'never on: nothing to give back'
    line.paint(motion=3)
    assert line.data(0) == 1
    assert line.paint(motion=0) == []
    assert all(line.dirty(k) for k in range(4)) and line.data(0) == 2, 'the stock paint redraws them on the next paint'
    for k in range(4):
        line.segment(k)
    assert line.paint(motion=0) == [] and line.data(0) == 0
    assert not any(line.dirty(k) for k in range(4))


def test_line_hides_for_a_middle_gr_meter(line_gr):
    line_gr.m.u32(GR_SHOWN, 1)
    line_gr.m.u32(GR_LAYOUT, 4 << 8)  # Right: the meter does not overlap the divider
    assert len(line_gr.paint(motion=3)) == 80 and line_gr.data(0) == 1
    line_gr.m.u32(GR_LAYOUT, 0)       # Middle: the meter replaces the divider
    assert line_gr.paint(motion=3) == []
    assert all(line_gr.dirty(k) for k in range(4)) and line_gr.data(0) == 2, 'the stock segments back, for the meter'
    assert line_gr.paint(motion=3) == [] and line_gr.data(0) == 0
    assert ticks(line_gr, 100) == 0, 'no repaints while it holds'
    line_gr.m.u32(GR_SHOWN, 0)
    assert len(line_gr.paint(motion=3)) == 80 and line_gr.data(0) == 1



@pytest.mark.parametrize('view', ['home', 'edit'])
def test_line_hides_for_gr_show_db_and_number_at_any_position(line_gr, view):
    """Show dB's number (bit 4, and Number, which sets it too) sits on the middle line whatever the meter's Position: the line hides
    while it shows and comes back once it is off."""
    line_gr.m.u32(GR_SHOWN, 1)
    layout = 0x8a000000 | 1 << 8 | 0x10                     # Top, Show dB
    line_gr.m.u32(GR_LAYOUT, layout)
    line_gr.m.u32(GR_SHOWN + gr.DRAWN - gr.SHOWN, layout)
    kw = {'view': 'edit', 'views': 1} if view == 'edit' else {}
    assert line_gr.paint(motion=3, **kw) == []
    layout &= ~0x10                                         # Show dB Off: the meter at Top leaves the line alone
    line_gr.m.u32(GR_LAYOUT, layout)
    line_gr.m.u32(GR_SHOWN + gr.DRAWN - gr.SHOWN, layout)
    line_gr.paint(motion=3, **kw)
    assert len(line_gr.paint(motion=3, **kw)) == 80

def test_stomp_edit_hides_only_for_a_drawn_middle_gr_meter(line_gr):
    line_gr.m.u32(GR_SHOWN, 1)
    line_gr.m.u32(GR_LAYOUT, 0x8a000000)
    line_gr.m.u32(GR_SHOWN + gr.DRAWN - gr.SHOWN, 0)
    assert len(line_gr.paint(view='edit', views=1, motion=1)) == 80
    line_gr.m.u32(GR_SHOWN + gr.DRAWN - gr.SHOWN, 0x8a000000)
    assert line_gr.paint(view='edit', views=1, motion=1) == []
    line_gr.m.u32(GR_SHOWN + gr.DRAWN - gr.SHOWN, 0x8a000400)
    assert len(line_gr.paint(view='edit', views=1, motion=1)) == 80


@pytest.mark.parametrize('fixture', ['line', 'line_xl'])
@pytest.mark.parametrize('value', [1, 2, 3, 4])
def test_thickness_changes_the_rendered_line(request, fixture, value):
    line = request.getfixturevalue(fixture)
    fills = line.paint(motion=1, color=0, speed=0, thickness=value)
    assert len(fills) == 80
    assert {fill[4] for fill in fills} == {(2 if fixture == 'line_xl' else 1) + value}


@pytest.mark.parametrize(('fixture', 'view'), [('line', 'play'), ('line_xl', 'play')])
def test_thickness_applies_in_play_view(request, fixture, view):
    line = request.getfixturevalue(fixture)
    if fixture == 'line_xl':
        line.segment(1, h=2, segments=bl.XL.play_segments, node_index=1)
    else:
        line.segment(1, h=2)
    fills = line.paint(motion=1, color=0, speed=0, thickness=3, view=view)
    assert len(fills) == 80
    selected_start, selected_end = (240, 320) if fixture == 'line_xl' else (80, 160)
    assert {fill[4] for fill in fills if not selected_start <= fill[1] < selected_end} == {4}
    assert {fill[4] for fill in fills if selected_start <= fill[1] < selected_end} == {5}
    if fixture == 'line_xl':
        assert {fill[2] for fill in fills if fill[1] < selected_start} == {156}
        assert {fill[2] for fill in fills if fill[1] >= selected_start} == {155}


def test_xl_view_selector_preserves_both_as_the_default(line_xl):
    assert len(line_xl.paint(motion=1, color=0, speed=0, view='play')) == 80
    assert len(line_xl.paint(motion=1, color=0, speed=0, view='edit')) == 80
    assert len(line_xl.paint(motion=1, color=0, speed=0, view='play', views=0)) == 80
    assert len(line_xl.paint(motion=1, color=0, speed=0, view='edit', views=0)) == 80
    assert line_xl.paint(motion=1, color=0, speed=0, view='play', views=2) == []
    assert line_xl.paint(motion=1, color=0, speed=0, view='edit', views=1) == []


FBS = [0x28a00000 + 0x25800 * k for k in range(3)]   # the UI loop's 3 framebuffers, 320 columns of 240 pixels, bottom-up
FB_BYTES = 0x25800
HOME_GONE_MS = 1000                                 # src/m4/breathing_line.s: no Home paint this long, another view is up
ROM_CODE = 0x100000f0                               # where Entry 0's copy of the boot ROM's functions goes


def pixel(c):
    """0xRRGGBB as the framebuffer's 5-6-5 halfword, blue high."""
    return (c >> 3 & 31) << 11 | (c >> 10 & 63) << 5 | (c >> 19 & 31)


def model_fill(m):
    """The ROM fill 0x100017e8 at anchor 6: rows [y - h, y) of columns [x, x + w) (test_stock_fill_is_the_model checks it)."""
    fb, x, y, w = (m.reg(r) for r in ('r0', 'r1', 'r2', 'r3'))
    h, c, anchor = m.stack_args(3)
    assert anchor == 6
    for col in range(x, x + w):
        m.write(fb + 2 * (240 * col + y - h), struct.pack('<H', pixel(c)) * h)


def stock_fill(line):
    """The real fill: stock Entry 0's copy of the boot ROM's functions over the FILL stub (its log hook still records the calls)."""
    e0 = stock_e0()
    (off, n), = [(off, n) for _, off, n, dst, _ in pa._parse_e0_segments(e0) if dst == ROM_CODE]
    line.m.load(ROM_CODE, e0[off:off + n])


def background():
    """A screen whose every pixel differs from its neighbours and from the line's white."""
    return struct.pack('<76800H', *((y * 0x0101 + x) & 0x7fff for x in range(320) for y in range(240)))


def drawn(screen, fills):
    """screen with fills drawn on it as the anchor-6 fill draws them."""
    px = list(struct.unpack('<76800H', screen))
    for _, x, y, w, h, c, _ in fills:
        for col in range(x, x + w):
            px[240 * col + y - h:240 * col + y] = [pixel(c)] * h
    return struct.pack('<76800H', *px)


class Screens:
    """Paint k into framebuffer k % 3, then its GPDMA copy into the next, as the UI loop does (0x28db809c..0x28db80c0)."""

    def __init__(self, line, screen):
        self.line, self.k = line, 0
        for fb in FBS:
            line.m.write(fb, screen)

    def paint(self, **settings):
        """The shown framebuffer's pixels after a paint."""
        fb, nxt = FBS[self.k % 3], FBS[(self.k + 1) % 3]
        self.k += 1
        self.fills = self.line.paint(fb=fb, **settings)
        shown = self.line.m.read(fb, FB_BYTES)
        self.line.m.write(nxt, shown)
        return shown


def test_model_fill_draws_above_y():
    """Anchor 6 puts y at the top edge of a bottom-up framebuffer: the rows below it."""
    screen = drawn(bytes(FB_BYTES), [(FBS[0], 8, 0x77, 4, 5, 0xffffff, 6)])
    rows = {(i // 240, i % 240) for i, v in enumerate(struct.unpack('<76800H', screen)) if v}
    assert rows == {(x, y) for x in range(8, 12) for y in range(0x77 - 5, 0x77)}


@pytest.mark.firmware
def test_stock_fill_is_the_model(m4emu):
    m = m4emu.M4(b'', 0x28f80000)
    e0 = stock_e0()
    (off, n), = [(off, n) for _, off, n, dst, _ in pa._parse_e0_segments(e0) if dst == ROM_CODE]
    m.load(ROM_CODE, e0[off:off + n])
    for x, y, w, h, c in ((0, 0x77, 4, 1, 0xffffff), (80, 0x77, 4, 6, 0xff8040), (316, 120, 4, 2, 0x123456), (40, 156, 4, 5, 0x00ff00)):
        m.write(FBS[0], bytes(FB_BYTES))
        m.write(m4emu.STACK_TOP, struct.pack('<3I', h, c, 6))      # the stack arguments, at SP as call() enters
        m.call(FILL, FBS[0], x, y, w)
        assert m.read(FBS[0], FB_BYTES) == drawn(bytes(FB_BYTES), [(FBS[0], x, y, w, h, c, 6)]), (x, y, h)


FILLS = ['model', pytest.param('stock', marks=pytest.mark.firmware)]


def screens(request, fixture, fill):
    line = request.getfixturevalue(fixture)
    if fill == 'stock':
        if fixture != 'line':
            pytest.skip('the stock fill is checked on the HX Stomp file')
        stock_fill(line)
    else:
        line.m.stub(FILL, model_fill)
    return line, Screens(line, background())


@pytest.mark.parametrize('fill', FILLS)
@pytest.mark.parametrize('fixture', ['line', 'line_xl'])
@pytest.mark.parametrize('next_motion,next_thickness', [(0, 4), (1, 0), (1, 1), (1, 4)])
def test_extra_thickness_is_removed_after_a_change(request, fixture, fill, next_motion, next_thickness):
    line, s = screens(request, fixture, fill)
    screen = background()
    for _ in range(4):
        assert s.paint(motion=1, color=0, speed=0, thickness=4) == drawn(screen, s.fills)
    other = 2 * (240 * 100 + (120 if fixture == 'line_xl' else 0x77) - 3)   # another widget's pixel in the old band
    line.m.write(FBS[s.k % 3] + other, struct.pack('<H', 0x5678))
    screen = screen[:other] + struct.pack('<H', 0x5678) + screen[other + 2:]
    for _ in range(4):
        shown = s.paint(motion=next_motion, color=0, speed=0, thickness=next_thickness)
        assert shown == drawn(screen, s.fills if next_motion else []), 'the old band is gone, the other pixel kept'


@pytest.mark.parametrize('fill', FILLS)
def test_moving_the_selection_leaves_no_row_behind(request, fill):
    line, s = screens(request, 'line', fill)
    line.segment(1, h=2)
    assert s.paint(motion=1, color=0, speed=0, thickness=4) == drawn(background(), s.fills)
    assert {f[4] for f in s.fills if 80 <= f[1] < 160} == {6}
    line.segment(1)
    line.segment(2, h=2)
    assert s.paint(motion=1, color=0, speed=0, thickness=4) == drawn(background(), s.fills)


def test_saved_pixels_are_dropped_after_a_home_gap(line):
    """Back on Home after another view: its fresh screen is not patched with the line's old pixels, even where they match."""
    line.m.stub(FILL, model_fill)
    s = Screens(line, background())
    s.paint(motion=1, color=0, speed=0, thickness=4)
    fresh = bytes([0xff]) * FB_BYTES                    # every pixel the line's white
    line.m.write(FBS[s.k % 3], fresh)
    line.set_data(1, HOME_GONE_MS)
    assert s.paint(motion=1, color=0, speed=0, thickness=0) == drawn(fresh, s.fills)


@pytest.mark.parametrize(('fixture', 'old_view', 'new_view', 'old_setting'), [
    ('line', 'play', 'edit', 0),
    ('line', 'edit', 'play', 1),
    ('line_xl', 'play', 'edit', 1),
    ('line_xl', 'edit', 'play', 2),
])
def test_switching_views_discards_pixels_saved_by_the_previous_view(request, fixture, old_view, new_view, old_setting):
    line = request.getfixturevalue(fixture)
    line.m.stub(FILL, model_fill)
    previous_fb, current_fb = FBS[:2]
    previous = background()
    line.m.write(previous_fb, previous)
    line.paint(fb=previous_fb, view=old_view, views=old_setting, motion=1, color=0, speed=0, thickness=3)

    current = drawn(background(), line.fills)
    line.m.write(current_fb, current)
    assert line.paint(fb=current_fb, view=new_view, views=old_setting, motion=1, color=0, speed=0, thickness=3) == []
    assert line.m.read(current_fb, FB_BYTES) == current, 'the previous view must not restore its saved pixels here'


def ticks(line, n):
    count = 0
    for _ in range(n):
        line.call('bl_tick')
        assert all(regs[:2] == line.expected_redraw() for regs in line.m.calls(REDRAW)), 'repaint the last view that drew the line'
        count += len(line.m.calls(REDRAW))
    return count


def test_tick_asks_for_a_repaint_every_25_ms_while_running(line):
    assert ticks(line, 100) == 0, 'no paint yet'
    line.paint(motion=3)
    assert ticks(line, 100) == 4


def test_line_starts_2_s_after_the_first_home_paint(line):
    """User decision: the BPM shows at 1 s and the line starts at 2 s, as both starting together glitched at boot."""
    line.set_data(6, 0)
    assert ticks(line, 3000) == 0, 'no Home paint yet'
    assert line.paint(motion=3) == [] and line.data(0) == 0
    assert ticks(line, START_MS - 1) == 0
    assert line.paint(motion=3) == [], 'a later paint does not restart the count'
    assert ticks(line, 1) == 1, 'a paint to start the line'
    assert len(line.paint(motion=3)) == 80 and line.data(0) == 1
    assert ticks(line, 25) == 1 and line.data(6) == START_MS + 1


def test_tick_stops_once_the_home_view_stops_painting(line):
    line.paint(motion=3)
    assert ticks(line, 2000) == 40, 'a second of frames, then the Home view is taken to be gone'
    line.paint(motion=3)
    assert ticks(line, 50) == 2


def test_tick_holds_while_the_footswitches_screen_shows(line):
    """Footswitch View writes its hold into the ms since the last Home paint after each paint under its screen (footswitch_view.py
    HOLDS): the Home paint goes on under the screen, yet no repaint is asked for until the next Home paint after it is left."""
    line.paint(motion=3)
    assert ticks(line, 50) == 2
    line.set_data(FSV_HOLD // 4, 0xffffffff)
    assert ticks(line, 2000) == 0
    line.paint(motion=3)
    assert ticks(line, 50) == 2


def test_tick_runs_on_for_the_stock_lines_repaint_then_stops(line):
    line.paint(motion=3)
    line.paint(motion=0)
    assert ticks(line, 25) == 1
    line.paint(motion=0)
    assert ticks(line, 100) == 0

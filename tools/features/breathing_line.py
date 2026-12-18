"""Breathing line: the Home/Play and Edit dividers animated in Type's pattern, Color's colours and at Speed (src/m4/breathing_line.s)."""
import types

import patch_menu as pm
from features import Setting, gr

FLAG = 'HX_BREATHING_LINE'
XL_PORTED = True
MODULE = 'src/m4/breathing_line.s'
TITLE = 'Breathing Line'
ICON = 'Icon_DualIR'
VIEW_VALUES = (b'Home', b'Edit', b'Both')
SETTINGS = (
    Setting('color', b'Color', (b'White', b'Red', b'Green', b'Blue', b'Fire', b'Ice', b'Sunset', b'Ocean', b'Aurora', b'Neon',
                                       b'Rainbow'), default=10),
    Setting('motion', b'Type', (b'Off', b'Steady', b'Breathe', b'Cylon', b'Comet', b'Heart', b'Sparkle'), default=2),
    Setting('speed', b'Speed', tuple(str(n).encode() for n in range(1, 11)) + (b'Tempo',), default=3),
    Setting('thickness', b'Size', (b'Normal', b'S', b'M', b'L', b'XL')),
    Setting('views', b'Views\nShow Line', VIEW_VALUES),
)
XL_SETTINGS = SETTINGS[:-1] + (Setting('views', b'Views\nShow Line', (b'Both', b'Play', b'Edit')),)

HOME_PAINT_LIT, HOME_PAINT = 0x28d96e28, 0x28dc8d39                  # the Home view's paint function, as registered
EDIT_PAINT_LIT, EDIT_PAINT = 0x28d96da0, 0x28dc27f9                 # the Stomp Edit view's top paint
LED_TICK_CALL, LED_SLEEP = 0x28db7f44, 0x28e24c58                    # the LED task's 1 ms sleep: the animation's clock
STOMP = types.SimpleNamespace(play_segments=0x2812a594, edit_segments=0x2812a594,
                                        play_paint_lit=HOME_PAINT_LIT, play_paint=HOME_PAINT,
                                        edit_paint_lit=EDIT_PAINT_LIT, edit_paint=EDIT_PAINT,
                                        redraw=0x28db8508, clock=0x28da6458, lock=0x28e24970,
                                        unlock=0x28e24ae8, get=0x28e1f844, tick=LED_TICK_CALL, sleep=LED_SLEEP)
XL = types.SimpleNamespace(segments=0x281f927c, redraw=0x28dbb631, clock=0x28da93ad, lock=0x28e2ad41,
                           unlock=0x28e2adf1, get=0x28e25c71,
                                    play_segments=0x281f927c, edit_segments=0x281f927c,
                                    play_paint_lit=0x28d99a44, play_paint=0x28dcc98d,
                           paint_lit=0x28d99a38, paint=0x28dc5939, tick=0x28dbb0a6, sleep=0x28e2aee0,
                           selected=0x281f9298, panel=0x28128550, layout=pm.XL_MENU)
# the paint loop's wait for a repaint request; the display state the LCD interrupt flips a shown frame through, its pending and
# written-not-loaded bytes at +0x2c, +0x2d
PAINT_WAKE, PAINT_SEM_TAKE, LCD, LCD_FLIP = 0x28dbb0fa, 0x28e2ad28, 0x281304d4, 0x2c


def line_inc(profile=STOMP):
    return ''.join(f'.equ {name}, {value:#x}\n' for name, value in (
        ('LINE_PLAY_SEGMENTS', profile.play_segments), ('LINE_EDIT_SEGMENTS', profile.edit_segments),
        ('LINE_PLAY_Y_OFFSET', 36 if profile is XL else 0),
        ('LINE_STOMP_EDIT_Y', 120),
        ('LINE_REDRAW', profile.redraw | 1), ('LINE_CLOCK', profile.clock | 1),
        ('LINE_LOCK', profile.lock | 1), ('LINE_UNLOCK', profile.unlock | 1), ('LINE_GET', profile.get | 1),
        ('LINE_XL', int(profile is XL)), ('LINE_SELECTED', getattr(profile, 'selected', 0)),
        *((('LINE_VIEW_MUTEX', gr.VIEW_MUTEX), ('LINE_MUTEX_LOCK', gr.MUTEX_LOCK), ('LINE_MUTEX_UNLOCK', gr.MUTEX_UNLOCK),
           ('LINE_LCD', LCD), ('LINE_LCD_FLIP', LCD_FLIP), ('LINE_SLEEP', profile.sleep | 1), ('LINE_PANEL', profile.panel))
          if profile is XL else ())))


def apply(p):
    profile = XL if getattr(p, 'layout', pm.STOMP_MENU).base == pm.XL_MENU.base else STOMP
    meter = p.modules.get(gr.MODULE)
    if meter and profile is STOMP:
        shown, layout = meter['data'] + gr.SHOWN, meter['data'] + gr.LAYOUT
        edit_drawn = meter['data'] + gr.DRAWN
    elif meter:
        shown, layout = meter['gr_line_middle'], 0
        edit_drawn = 0
    else:
        shown, layout = 0, 0
        edit_drawn = 0
    gr_inc = f'.equ GR_SHOWN, {shown:#x}\n.equ GR_LAYOUT, {layout:#x}\n.equ GR_EDIT_DRAWN, {edit_drawn:#x}\n'
    m = p.module(MODULE, inc={'gr.inc': gr_inc,
                                                  'breathing.inc': line_inc(profile)})
    if profile is XL:
        p.chain_ptr(profile.play_paint_lit, profile.play_paint, after=m['bl_paint_play'])
        p.chain_ptr(profile.paint_lit, profile.paint, after=m['bl_paint_edit'])
        gr.pedal_edit(p, m['bl_paint_play'], m['bl_view_lock'], m['bl_view_unlock'])
        p.chain_bl(profile.tick, profile.sleep, after=m['bl_tick'])
        p.chain_bl(PAINT_WAKE, PAINT_SEM_TAKE, after=m['bl_flip_wait'])
        return
    p.chain_ptr(profile.play_paint_lit, profile.play_paint, after=m['bl_paint'])
    p.chain_ptr(profile.edit_paint_lit, profile.edit_paint, after=m['bl_paint_edit'])
    p.chain_bl(profile.tick, profile.sleep, after=m['bl_tick'])

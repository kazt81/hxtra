"""The gain-reduction meter on the Home screen and a compressor's Edit view (src/m4/gr.s), set by each compressor block's own
Mtr knobs (tools/patch_comp.py).

Global Settings > GR Meter (HX Stomp only): Segment Size draws it, on Home and in the Edit view, as the ten lights (Large) or as 24
segments of 1 dB (Small), or as the reduction alone in tenths, -18.1dB (Number); Show dB adds it in whole dB, -24dB. Both numbers
draw at the middle line's end through numbox.s (tools/numbox.py). The DSP side (src/sharc/gr.asm) goes in with the knobs, in Block 3
room that NAM's third slot would take (tools/block3.py)."""
import types

import numbox
import patch_menu as pm
from features import Setting

FLAG = 'HX_GR'
WEB = 'dsp'
XL_PORTED = True
TITLE = 'GR Meter'
SETTINGS = (     # a label's last line shows on top
    Setting('seg_size', b'Size\nSegment', (b'Large', b'Small', b'Number')),
    Setting('show_db', b'Show dB', (b'Off', b'On')),
)
XL_SETTINGS = ()                    # the XL meter keeps its lights alone
ORDER = 90                          # before the breathing line and EXP display, which read this module's state
MODULE = 'src/m4/gr.s'
SHOWN = 20                          # data + 20 in the module: nonzero while the meter shows
LAYOUT = 40                         # data + 40, while SHOWN: Position (POSITIONS) in bits 8..15, Mtr Size in px in bits 24..30
DRAWN = 48                          # data + 48: layout drawn into the framebuffer, or 0
HELD = 64                           # data + 64 (HX Stomp): nonzero while Footswitch View's screen shows; the repaint waits
POSITIONS = ('Middle', 'Top', 'Left', 'Bottom', 'Right')
SIZES = (5, 10, 15, 20)             # Mtr Size S, M, L and XL in px

RX_CB_LIT, RX_CB = 0x28da6134, 0x10001095                   # the receive callback of the DSP stream (frames of 256 words)
HOME_CTOR_CALL, HOME_CTOR = 0x28d96c44, 0x28dc91d0          # bl to the Home view's constructor at boot
HOME_PAINT_LIT, HOME_PAINT = 0x28d96e28, 0x28dc8d39         # the Home view's paint function, as registered
EDIT_PAINT_LIT, EDIT_PAINT = 0x28d96da0, 0x28dc27f9         # the Edit view top half's paint (list B), shared with dsp_meter
VIEW_PAINT_LIT, VIEW_PAINT = 0x28d96e38, 0x28d947c9         # the generic list A paint: the Edit view's bottom half and nine others

STOMP = types.SimpleNamespace(layout=pm.STOMP_MENU, rx_cb_lit=RX_CB_LIT, rx_cb=RX_CB, redraw=0x28db8509, repaint_shift=28,
                                        selected=0x28df0281, dsp_ptr=0x28449e78, dsp_lock=0x28e07845,
                                        dsp_unlock=0x28e0785d)
XL = types.SimpleNamespace(rx_cb_lit=0x28da90b4, rx_cb=RX_CB, redraw=0x28dbb631, repaint_shift=26,
                           selected=0x28df62bd, dsp_ptr=0x2844c5e8, dsp_lock=0x28e0db89,
                                    dsp_unlock=0x28e0dba1, layout=pm.XL_MENU, play_paint_lit=0x28d99a44, play_paint=0x28dcc98d,
                           edit_paint_lit=0x28d99a38, edit_paint=0x28dc5939)
# The XL's panel byte, and the panels its views paint under: Edit's own, and Pedal Edit's over Play (Play's own is 0); while another,
# such as the Menu, has the screen, the views' paints run on under it and the meter stays off
XL_PANEL, XL_EDIT_PANEL, XL_PEDAL_PANEL = 0x28128550, 1, 14
# The XL Play view's middle line is 36 rows above Edit's (breathing_line.py); 37 centres the lights on it, and a 13-row gap between the
# preset name and the tiles takes at most M's 10 px there
XL_PLAY_LIFT, XL_PLAY_MAX = 37, 10
# The XL's Pedal Edit view, MODE held: its tiles are where Play's are, so Play's drawing fits it
PEDAL_PAINT_LIT, PEDAL_PAINT = 0x28d99a60, 0x28dcf911
# Its transitions lock widgets then the view-list mutex, the paint task's reverse: the recursive mutex goes first, as for Play (bpm.py)
PEDAL_LOCKS, PEDAL_SYNCS, WIDGET_LOCK, VIEW_SYNC = (0x28dcf876, 0x28dcf896), (0x28dcf87e, 0x28dcf89e), 0x28e2ad40, 0x28dbb67c
VIEW_MUTEX, MUTEX_LOCK, MUTEX_UNLOCK = 0x281f5d80, 0x28e2af31, 0x28e2ad69


def pedal_edit(p, paint, lock, unlock):
    """paint (if any) after XL Pedal Edit's paint; lock and unlock, the view-list mutex, around its transitions' locking."""
    if paint is not None:
        p.chain_ptr(PEDAL_PAINT_LIT, PEDAL_PAINT, after=paint)
    for site in PEDAL_LOCKS:
        p.chain_bl(site, WIDGET_LOCK, before=lock)
    for site in PEDAL_SYNCS:
        p.chain_bl(site, VIEW_SYNC, after=unlock)


def xl_play_middle_rows(t):
    """middle_rows in the XL Play and Pedal Edit views, as top-down screen rows: lifted XL_PLAY_LIFT rows, at most XL_PLAY_MAX px high."""
    t = min(t, XL_PLAY_MAX)
    bottom = (t + 1) // 2 + 118 - t + XL_PLAY_LIFT
    return 239 - (bottom + t - 1), 239 - bottom


def middle_rows(t):
    """The lowest and highest row the lights cover at Middle and Mtr Size t px: gr.s's layout puts each at y (t + 1) // 2 + 118,
    t px high, and a rectangle widget's layer 6 fills rows [y - t, y)."""
    top = (t + 1) // 2 + 117
    return top - t + 1, top


def comp_names(e3):
    """The Entry 3 string index of each metered compressor model's name: a block object's model, as the M4 keeps it."""
    import patch_comp as pc
    index = pc.e3_strings(e3)[3]
    return [index[name] for name, _ in pc.COMP_MODELS]


def inc(names):
    """gr.inc: the compressor models the Edit view shows the meter for."""
    return {'gr.inc': '@ gr.inc - generated by tools/features/gr.py from the stock Entry 3\n'
                      f'.equ COMP_COUNT, {len(names)}\n.macro COMP_NAMES\n    .hword {", ".join(map(str, names))}\n.endm\n'}


def profile_inc(profile):
    values = {'GR_XL': int(profile is XL), 'GR_REDRAW': profile.redraw, 'GR_REPAINT_SHIFT': profile.repaint_shift,
              'GR_SELECTED': profile.selected, 'GR_DSP_PTR': profile.dsp_ptr,
              'GR_DSP_LOCK': profile.dsp_lock, 'GR_DSP_UNLOCK': profile.dsp_unlock}
    if profile is XL:
        values.update({'GR_VIEW_MUTEX': VIEW_MUTEX, 'GR_MUTEX_LOCK': MUTEX_LOCK, 'GR_MUTEX_UNLOCK': MUTEX_UNLOCK,
                       'GR_PANEL': XL_PANEL, 'GR_EDIT_PANEL': XL_EDIT_PANEL, 'GR_PEDAL_PANEL': XL_PEDAL_PANEL,
                       'GR_PLAY_LIFT': XL_PLAY_LIFT, 'GR_PLAY_MAX': XL_PLAY_MAX})
    return ''.join(f'.equ {name}, {address:#x}\n' for name, address in values.items())


def apply(p):
    profile = XL if getattr(p, 'layout', pm.STOMP_MENU).base == pm.XL_MENU.base else STOMP
    box = numbox.inc(None if profile is XL else numbox.build(p))     # Number's and Show dB's box: HX Stomp only
    m = p.module(MODULE, inc={**inc(comp_names(p.load(3))), 'gr_profile.inc': profile_inc(profile), **box})
    p.chain_ptr(profile.rx_cb_lit, profile.rx_cb, before=m['frame'])
    if profile is XL:
        p.chain_ptr(profile.play_paint_lit, profile.play_paint, after=m['gr_play'])
        p.chain_ptr(profile.edit_paint_lit, profile.edit_paint, after=m['gr_edit'])
        pedal_edit(p, m['gr_play'], m['gr_view_lock'], m['gr_view_unlock'])
        return
    p.chain_bl(HOME_CTOR_CALL, HOME_CTOR, after=m['construct'])
    p.chain_ptr(HOME_PAINT_LIT, HOME_PAINT, before=m['erase'], after=m['draw'])
    p.chain_ptr(EDIT_PAINT_LIT, EDIT_PAINT, after=m['edit_top'])
    p.chain_ptr(VIEW_PAINT_LIT, VIEW_PAINT, after=m['edit_params'])

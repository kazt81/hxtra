"""Overload Guard: past 100% DSP load the sound glitches, but the unit keeps answering and comes back once the load drops; the
screen says why for 2 s, "DSP Overload!" / "Sound may glitch". The web page builds it always, as the I/O meters (no box, no
setting); HX_OVERLOAD_GUARD for build.py.

The DSP side (tools/patch_overload.py, src/sharc/overload_guard.asm) gives an audio block away when the tasks under the audio
task are owed time and the link task has messages from the M4 to take, and the blocks right after it while somebody still waits,
so a write gets through the link and is applied at once, and counts the blocks in frame word 252. src/m4/overload_guard.s reads
that count before the DSP stream's receive callback, and the 100 Hz tick before the UI events' post: a rise of 5 or more in half a
second shows the stock Alert view once, and again only after 5 s without one (docs/research/features/overload-guard.md).

The HX Stomp XL's Entry 2 is the HX Stomp's, so the DSP side is the same on both. On the M4 the XL's Alert view, its request, the
boot's app-up byte, the view byte and the request task's bits are the same code and fields at other addresses (XL below), and the
build fails if the stock bytes there are not the ones the module reads."""
import types

import patch_menu as pm
from features import gr

FLAG = 'HX_OVERLOAD_GUARD'
XL_PORTED = True
MODULE = 'src/m4/overload_guard.s'

RX_CB_LIT, RX_CB = gr.RX_CB_LIT, gr.RX_CB
POST, POST_STOCK = 0x28db8830, bytes.fromhex('f8b5 0446')   # (event): every UI event to its listeners; push {r3-r7,lr}; mov r4,r0
# The stock firmware the module calls and reads on each unit (overload_guard.inc), as the stock "DSP Bypass!" alert uses it
STOMP = types.SimpleNamespace(
    rx_cb_lit=RX_CB_LIT, post=POST,
    alert=0x28d960b4, alert_obj=0x28124074,         # () -> the Alert view's object
    alert_text=0x28dcf7ac,                          # (object, line 1, line 2): line 1's widget at +0x78, first word the string
    alert_time=0x28dcf7ec,                          # (object, ms): ms / 10 at +0x128
    alert_show=0x28d96448, requests=0x2812d27c,     # (): sets bit 0x80000 of the request task's bits, its literal at +0x40
    app_up_get=0x28d96844, app_up=0x28128a6d,       # () -> the byte the boot sets to 1 once its preset is loaded
    alert_test=0x28d93de2, view=0x28128260, alert_view=7)   # the request task's ldr r2, =view; ldrb r1, [r2]; cmp r1, #alert_view
XL = types.SimpleNamespace(
    rx_cb_lit=gr.XL.rx_cb_lit, post=0x28dbb958,
    alert=0x28d98c44, alert_obj=0x281240fc, alert_text=0x28dd525c, alert_time=0x28dd529c,
    alert_show=0x28d9905c, requests=0x2812e3a4, app_up_get=0x28d994b4, app_up=0x28128d65,
    alert_test=0x28d96a12, view=0x28128558, alert_view=6)


def profile_of(p):
    return XL if getattr(p, 'layout', pm.STOMP_MENU).base == pm.XL_MENU.base else STOMP


def stock(profile):
    """(address, the stock bytes there, what) of each call and field the module reads on the unit of profile."""
    word = lambda value: value.to_bytes(4, 'little')
    test_lit = ((profile.alert_test + 4) & ~3) + 0x160
    return ((profile.alert, bytes.fromhex('0048 7047') + word(profile.alert_obj), "the Alert view's object"),
            (profile.alert_text, bytes.fromhex('f8b5 0446 00f1 7807'), "the Alert view's text"),
            (profile.alert_time, bytes.fromhex('034b a3fb 0131 c908 c0f8 2811'), "the Alert view's time"),
            (profile.alert_show, bytes.fromhex('10b5'), "the Alert view's request"),
            (profile.alert_show + 0x40, word(profile.requests), "the Alert view's request's bits"),
            (profile.app_up_get, bytes.fromhex('014b 1878 7047 00bf') + word(profile.app_up), "the app-up byte's getter"),
            (profile.alert_test, bytes.fromhex('584a 1178') + bytes([profile.alert_view, 0x29]), "the request task's view test"),
            (test_lit, word(profile.view), "the request task's view byte"))


def guard_inc(profile):
    return ''.join(f'.equ {name}, {value:#x}\n' for name, value in (
        ('APP_UP', profile.app_up), ('VIEW', profile.view), ('ALERT_VIEW', profile.alert_view), ('REQUESTS', profile.requests),
        ('ALERT', profile.alert), ('ALERT_TEXT', profile.alert_text), ('ALERT_TIME', profile.alert_time),
        ('ALERT_SHOW', profile.alert_show)))


def apply(p):
    profile = profile_of(p)
    for at, stock_bytes, what in stock(profile):
        p.expect(at, stock_bytes, what)
    m = p.module(MODULE, inc={'overload_guard.inc': guard_inc(profile)})
    p.chain_ptr(profile.rx_cb_lit, RX_CB, before=m['notice_frame'])
    p.chain_entry(profile.post, POST_STOCK, before=m['notice_post'])

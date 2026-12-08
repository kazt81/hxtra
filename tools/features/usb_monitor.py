"""USB Monitor: Global Settings > Ins/Outs > Path A Out picks where path A's Output block goes: Main L/R (stock), Send/USB (the
Send bus: the Send jacks and USB 3/4 to the computer), USB Only (USB 3/4 alone, the Send jacks silent) or Main+Snd (Main L/R, and
the Send bus too, on top of what goes there already: issue #93). With Send/USB or USB Only a DAW records and monitors the processed
sound while Main and the phones play only what it sends back on USB 1/2: software monitoring (issue #81). The stock firmware lets only path B reach the Send bus, and only by moving its merge to the end.

src/m4/usb_monitor.s owns the function that sends a path's destination to the DSP: it sends Send for path A's Main, and after it
the setting inside USB Input Trim (trim + 1000 * (mode + 1)), which src/sharc/usb_monitor.asm takes back out into its mode word
(tools/patch_usbmon.py; USB Only silences the Send jacks' writer, Main+Snd adds Main into the Send jacks' words). With the Phones
block (tools/features/phones_block.py) the word carries its Phones Monitor too: trim + 1000 * (mode + 1 + 5 * (HP Block + 1)), and
um_resend sends it again when Phones Monitor turns. A preset saved meanwhile holds Send for path A, which a stock unit refuses on load, leaving path
A on Main. A turn or a reset of the setting sends path A's destination again at once. A checkbox in the web page's DSP features
(WEB 'dsp': its DSP code takes Block 3 room, tools/block3.py) and HX_USB_MONITOR for build.py.

Ins/Outs > USB In 3/4 Trim (page 4, after Path A Out) is the stock I/O setting 0xa2 (tools/setting_ids.py STOCK), which works as
USB In 1/2 Trim does: -60..+18 dB, the stock knob steps, a click and a Global Settings reset to 0 dB, saved with the Globals. Its
record takes USB In 1/2 Trim's limits after each I/O init, and its stock setters' sends go to USB Input Trim as the trim + 1000 *
30 (code 30, above the mode words' K 1..24; also before each mode word), which src/sharc/usb_monitor.asm takes as the gain of USB
3/4 into the Send jacks (with the Phones block, its control wrapper src/sharc/phones_block.asm hands code 30 on to usb_monitor.asm's).
The I/O init copies the app's usbInGain0_1 into USB In 1/2 Trim's record, and the app may hold the last word sent on it: when
the copy is a code word (above 500), USB In 1/2 Trim gets back the value it held before the init, or 0 dB when that was a code
word too. HX Stomp only: the row is a STOCK_ROWS entry and its hooks are the HX Stomp's I/O store's, so an HX Stomp XL build
has Path A Out alone (no XL_STOCK_ROWS), and its M4 code leaves the trim out (usb_monitor.s, SETTING_USB_MONITOR_USB34_TRIM)."""
import sys
import types

from features import Setting, StockRow
import patch_menu as pm

FLAG = 'HX_USB_MONITOR'
XL_PORTED = True
WEB = 'dsp'
MENU = 'Ins/Outs'
SETTINGS = (     # Ins/Outs' last empty slot; a label's last line shows on top
    Setting('path_a', b'Out\nPath A', (b'Main L/R', b'Send/USB', b'USB Only', b'Main+Snd')),
)
STOCK_ROWS = (StockRow('usb34_trim', like=0x99),)   # its value text is USB In 1/2 Trim's: '-6.0dB'

SEND_FN = 0x28df5760                # (ctx, app, path, value): a path's destination to the DSP, after 0x28e002a8's range check
SEND_FN_STOCK = bytes.fromhex('f0b5 85b0')          # push {r4-r7, lr}; sub sp, #0x14
CHANGED = 0x28dceb30                # (view, ID): the Global Settings slot repaint after a change, stock or virtual
CHANGED_STOCK = bytes.fromhex('70b5 1029')          # push {r4-r6, lr}; cmp r1, #0x10
PAGE = 0x28dce854                   # (view): the Global Settings page repaint, as after a click's reset
PAGE_STOCK = bytes.fromhex('2de9 f047')             # push.w {r4-r10, lr}
IO_INIT = 0x28e20368                # (ctx): the I/O store's init, at boot, a Global Settings reset and HX Edit's globals
IO_INIT_STOCK = bytes.fromhex('2de9 f04f')          # push.w {r4-r11, lr}
PARAM_SEND = 0x28df35e8             # (ctx, instance, handle, &{type, value}): an app parameter to the DSP
IO_SENDS = (                        # each I/O setter's bl PARAM_SEND, and the handler that knows where the setter keeps the ID
    (0x28e1fad8, 'um_io_send_r5'),  # 0x28e1f8f4, the setter other code calls (the boot's re-applies among them)
    (0x28e1f634, 'um_io_send_r5'),  # 0x28e1f458, a knob's step
    (0x28e1fe64, 'um_io_send_r4'),  # 0x28e1fb7c, a click's reset to the record's default
)
IO_RESET_CALL, IO_RESET = 0x28dcf346, 0x28e1fe98    # the Global Settings reset's call of the I/O reset (ctx)
IO_LABELS = 0x28e252f4              # the I/O settings' long labels, char[27] from ID 0x96 (0x28d97634)
T34_LABEL = b'Trim\nUSB In 3/4'
STOMP = types.SimpleNamespace(send=SEND_FN, changed=CHANGED, page=PAGE, engine=0x28d92a98, output=0x28e03c68,
                              find=0x28df35a0, param_send=PARAM_SEND, get=pm.GET_VALUE)
XL = types.SimpleNamespace(send=0x28dfb884, changed=0x28dd45e0, page=0x28dd4304, engine=0x28d95248, output=0x28e09d88,
                           find=0x28df96c4, param_send=0x28df970c, get=0x28e25c70)


def monitor_inc(profile):
    addresses = {'ENGINE': profile.engine, 'SET_OUTPUT': profile.output, 'PARAM_FIND': profile.find,
                 'PARAM_SEND': profile.param_send, 'GET_VALUE': profile.get}
    return ''.join(f'.equ {name}, {address | 1:#x}\n' for name, address in addresses.items())


def apply(p):
    layout = getattr(p, 'layout', pm.STOMP_MENU)
    profile = XL if layout.base == pm.XL_MENU.base else STOMP
    hook = p.own_entry(profile.send, SEND_FN_STOCK, 'the send of a path\'s destination to the DSP')
    phones = 'phones_block' in p.values     # built with it (p.mods is every feature): its mode rides in the same code word (phones_block.asm)
    inc = monitor_inc(profile) + ('.equ UM_PHONES, 1\n' if phones else '@ no Phones block\n')
    m = p.module('src/m4/usb_monitor.s', inc={'usb_monitor.inc': inc})
    p.chain_entry(profile.changed, CHANGED_STOCK, after=m['um_changed'])
    p.chain_entry(profile.page, PAGE_STOCK, after=m['um_page'])
    if any(r.key == 'usb34_trim' for r in pm.feature_rows(sys.modules[__name__], layout)):
        if profile is not STOMP:
            raise SystemExit('usb_monitor: USB In 3/4 Trim hooks the HX Stomp\'s I/O store alone')
        p.chain_entry(IO_INIT, IO_INIT_STOCK, before=m['um_io_init_save'], after=m['um_io_init'])
        for site, handler in IO_SENDS:
            p.own_call(site, PARAM_SEND, f'the I/O setter\'s send at {site:#x}', m[handler])
        p.chain_bl(IO_RESET_CALL, IO_RESET, after=m['um_io_reset'])
        label = IO_LABELS + pm.NAME_LEN * (p.id('usb_monitor.usb34_trim') - 0x96)
        p.expect(label, b' '.ljust(pm.NAME_LEN, b'\0'), 'the empty label of I/O setting 0xa2')
        p.put(label, T34_LABEL, 'the label of USB In 3/4 Trim')
    a = pm.Asm(p.next())
    a.movw_movt(12, hook.stock | 1)
    a.bw(m['um_send'])
    hook.to(p.add(a.bytes()))

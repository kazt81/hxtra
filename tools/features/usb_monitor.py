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

Ins/Outs > USB In 3/4 Trim (after Path A Out) sets the level of USB 3/4 into the Send jacks: -60..+18 dB in 0.5 dB steps, a click
and a Global Settings reset to 0 dB. It is a from_default virtual setting (tools/setting_ids.py VIRTUAL 0xf6), so a unit whose
container 112 another build wrote starts at 0 dB. usb_monitor.s sends it to USB Input Trim as the trim in dB + 1000 * 30 (code 30,
above the mode words' K 1..24), just before each mode word and again after a turn, a click or a Global Settings reset, which
src/sharc/usb_monitor.asm takes as the gain of USB 3/4 into the Send jacks (with the Phones block, its control wrapper
src/sharc/phones_block.asm hands code 30 on to usb_monitor.asm's). The I/O init copies the app's usbInGain0_1 into USB In 1/2
Trim's record, and the app may hold the last word sent on it: when the copy is a code word (above 500), USB In 1/2 Trim gets back
the value it held before the init, or 0 dB when that was a code word too. The build checks each unit's I/O init for the store's
lock, unlock and addresses that usb_monitor.s takes from its profile."""
import struct
import types

from features import Setting
import patch_menu as pm

FLAG = 'HX_USB_MONITOR'
XL_PORTED = True
WEB = 'dsp'
MENU = 'Ins/Outs'
T34_DB = tuple(-60 + i / 2 for i in range(157))     # USB In 3/4 Trim's values in dB, as USB In 1/2 Trim's limits: -60..+18
SETTINGS = (     # Ins/Outs' last empty slot, then a page of their own; a label's last line shows on top
    Setting('path_a', b'Out\nPath A', (b'Main L/R', b'Send/USB', b'USB Only', b'Main+Snd')),
    Setting('usb34_trim', b'Trim\nUSBIn 3/4', tuple(b'0.0dB' if db == 0 else b'%+.1fdB' % db for db in T34_DB),
            default=T34_DB.index(0), from_default=True),     # the text as USB In 1/2 Trim's: '-6.0dB', '0.0dB', '+18.0dB'
)
SEND_FN = 0x28df5760                # (ctx, app, path, value): a path's destination to the DSP, after 0x28e002a8's range check
SEND_FN_STOCK = bytes.fromhex('f0b5 85b0')          # push {r4-r7, lr}; sub sp, #0x14
CHANGED = 0x28dceb30                # (view, ID): the Global Settings slot repaint after a change, stock or virtual
CHANGED_STOCK = bytes.fromhex('70b5 1029')          # push {r4-r6, lr}; cmp r1, #0x10
PAGE = 0x28dce854                   # (view): the Global Settings page repaint, as after a click's reset
PAGE_STOCK = bytes.fromhex('2de9 f047')             # push.w {r4-r10, lr}
IO_INIT = 0x28e20368                # (ctx): the I/O store's init, at boot, a Global Settings reset and HX Edit's globals
IO_INIT_STOCK = bytes.fromhex('2de9 f04f')          # push.w {r4-r11, lr}
IO_INIT_LOCK, IO_INIT_UNLOCK, IO_INIT_POOL = 0x0e, 0xc4, 0xe0     # in the I/O init: bl lock, bl unlock, then {store lock, records}
PARAM_SEND = 0x28df35e8             # (ctx, instance, handle, &{type, value}): an app parameter to the DSP
IO_RESET_CALL, IO_RESET = 0x28dcf346, 0x28e1fe98    # the Global Settings reset's call of the I/O reset (ctx), after the main store's
STOMP = types.SimpleNamespace(send=SEND_FN, changed=CHANGED, page=PAGE, engine=0x28d92a98, output=0x28e03c68,
                              find=0x28df35a0, param_send=PARAM_SEND, get=pm.GET_VALUE, io_init=IO_INIT,
                              io_reset_call=IO_RESET_CALL, io_reset=IO_RESET, io_store=0x2845e98c, store_lock=0x2845ee88,
                              mutex_lock=0x28e24c00, mutex_unlock=0x28e24bb0)
XL = types.SimpleNamespace(send=0x28dfb884, changed=0x28dd45e0, page=0x28dd4304, engine=0x28d95248, output=0x28e09d88,
                           find=0x28df96c4, param_send=0x28df970c, get=0x28e25c70, io_init=0x28e26794,
                           io_reset_call=0x28dd4df6, io_reset=0x28e262c4, io_store=0x28461144, store_lock=0x28461640,
                           mutex_lock=0x28e2ae80, mutex_unlock=0x28e2aef8)


def monitor_inc(profile):
    addresses = {'ENGINE': profile.engine, 'SET_OUTPUT': profile.output, 'PARAM_FIND': profile.find,
                 'PARAM_SEND': profile.param_send, 'GET_VALUE': profile.get,
                 'MUTEX_LOCK': profile.mutex_lock, 'MUTEX_UNLOCK': profile.mutex_unlock}
    memory = {'IO_STORE': profile.io_store, 'STORE_LOCK': profile.store_lock}
    return (''.join(f'.equ {name}, {address | 1:#x}\n' for name, address in addresses.items())
            + ''.join(f'.equ {name}, {address:#x}\n' for name, address in memory.items()))


def apply(p):
    layout = getattr(p, 'layout', pm.STOMP_MENU)
    profile = XL if layout.base == pm.XL_MENU.base else STOMP
    hook = p.own_entry(profile.send, SEND_FN_STOCK, 'the send of a path\'s destination to the DSP')
    phones = 'phones_block' in p.values     # built with it (p.mods is every feature): its mode rides in the same code word (phones_block.asm)
    inc = monitor_inc(profile) + ('.equ UM_PHONES, 1\n' if phones else '@ no Phones block\n')
    m = p.module('src/m4/usb_monitor.s', inc={'usb_monitor.inc': inc})
    p.chain_entry(profile.changed, CHANGED_STOCK, after=m['um_changed'])
    p.chain_entry(profile.page, PAGE_STOCK, after=m['um_page'])
    init = profile.io_init
    p.expect(init + IO_INIT_LOCK, pm.bl(init + IO_INIT_LOCK, profile.mutex_lock), "the I/O init's store lock")
    p.expect(init + IO_INIT_UNLOCK, pm.bl(init + IO_INIT_UNLOCK, profile.mutex_unlock), "the I/O init's store unlock")
    p.expect(init + IO_INIT_POOL, struct.pack('<2I', profile.store_lock, profile.io_store), "the I/O init's store lock and records")
    p.chain_entry(init, IO_INIT_STOCK, before=m['um_io_init_save'], after=m['um_io_init'])
    p.chain_bl(profile.io_reset_call, profile.io_reset, after=m['um_io_reset'])
    a = pm.Asm(p.next())
    a.movw_movt(12, hook.stock | 1)
    a.bw(m['um_send'])
    hook.to(p.add(a.bytes()))

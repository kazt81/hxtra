"""Hang Guard: a full key queue no longer stops the unit until a power cycle; the event that did not fit is dropped. In every
build, no setting: it changes no sound and no screen.

Every UI event goes through the key queue's put (0x28db88fc): the key loop's tick every 10 ms, the footswitches, the knobs
and USB input; only the key task, the queue's drain, takes them out, and hands each to the UI's listeners (0x28db8830). When the
key task does not come back for 10 s (a listener waiting on a preset write while the DSP is past its time; a test build that
holds it in a sleep) the queue's 1000 events fill, and the stock put, having let the queue's lock go, stops at a bkpt
(0x28db89ac). With no debugger the HardFault handler returns to that bkpt for ever, and the unit answers nothing over USB
until a power cycle. A nop there makes the put return as it does after an event that fit (docs/research/features/hang-guard.md).

The HX Stomp XL's put is the same code at other addresses, so each unit's stop is a fixed address in its layout, and the build
fails if the stock bytes there are not the stop's."""
import types

import patch_menu as pm

XL_PORTED = True

STOMP = types.SimpleNamespace(stop=0x28db89ac)     # stock HX Stomp 3.80: bkpt #0 in the key queue's put (0x28db88fc)
XL = types.SimpleNamespace(stop=0x28dbbad4)        # stock HX Stomp XL 3.80: the same, in its put (0x28dbba24)
STOP = STOMP.stop
NOP = bytes.fromhex('00bf')
STOCK = bytes.fromhex('00be 0bb0 f0bd')            # bkpt #0; add sp, #0x2c; pop {r4-r7, pc}


def layout_of(p):
    return XL if getattr(p, 'layout', pm.STOMP_MENU).base == pm.XL_MENU.base else STOMP


def apply(p):
    stop = layout_of(p).stop
    p.expect(stop, STOCK, "the key queue's stop")
    p.put(stop, NOP, "the key queue's stop")

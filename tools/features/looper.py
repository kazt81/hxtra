"""Looper: the 1 Switch Looper's footswitch (src/m4/looper.s), two settings in Global Settings > Footswitches.

Looper Stop>Ply (Press, Release) says when a press on a stopped loop starts it. Press, the default, is stock: it plays at once, so
a hold to clear the loop plays it for a second first. Release holds the play back to the release: a tap plays the loop as the
footswitch comes up, later than stock by the length of the press, a 1 s hold clears it without playing it, and a quick second press
stops as stock.

Looper DblPress (Release, Stock) says when the double-press window closes. Stock, the default, closes it 20 ticks after the first
press while the overdub a press on a playing loop arms starts 21 ticks after its release, so a second press in between neither stops
nor comes after the overdub, and its release arms the overdub again. Release keeps the window open after a first press's release
that finds the loop playing until that overdub starts (or would), so every second press before it stops; after any other release
(of the press that started recording, or in play once) the window is stock. Every other press, release and hold stays stock, as do the
Shuffling Looper, MIDI CC 60..66 and the Command Center's Looper commands. The looper's code: docs/research/features/looper.md."""
import types

from features import Setting
import patch_menu as pm

FLAG = 'HX_LOOPER'
XL_PORTED = True
MENU = 'Footswitches'
SETTINGS = (Setting('stop_play', b'Stop>Ply\nLooper', (b'Press', b'Release')),            # stock behaviour by default
            Setting('dbl_press', b'DblPress\nLooper', (b'Release', b'Stock'), default=1))  # stock behaviour by default

# The 1 Switch Looper's footswitch state machine (switch, event): owned, as a held-back play runs it with another event. The
# footswitch handler's press (0x28dd1444), hold (0x28dd1c6c) and release (0x28dd1d28) are its only calls.
STATE_MACHINE, STATE_MACHINE_STOCK = 0x28d92490, bytes.fromhex('38b5 0d46')     # push {r3-r5,lr}; mov r5,r1
LOOPER_CALL, PLAY_CALL = 0x04, 0x72    # in the state machine: its bl to the looper getter, and its first bl to Play
STOMP = types.SimpleNamespace(state_machine=STATE_MACHINE, looper=0x28d9609c, play=0x28de7c34)
XL = types.SimpleNamespace(state_machine=0x28d94c3c, looper=0x28d98c2c, play=0x28dedc74)
XL_STATE_MACHINE = XL.state_machine


def looper_inc(xl=False):
    profile = XL if xl else STOMP
    return f'.equ LOOPER, {profile.looper | 1:#x}\n.equ PLAY, {profile.play | 1:#x}\n'


def apply(p):
    xl = getattr(p, 'layout', pm.STOMP_MENU).base == pm.XL_MENU.base
    profile = XL if xl else STOMP
    machine = profile.state_machine
    p.expect(machine + LOOPER_CALL, pm.bl(machine + LOOPER_CALL, profile.looper), "the looper state machine's looper getter")
    p.expect(machine + PLAY_CALL, pm.bl(machine + PLAY_CALL, profile.play), "the looper state machine's Play")
    hook = p.own_entry(machine, STATE_MACHINE_STOCK, "the 1 Switch Looper's footswitch state machine")
    m = p.module('src/m4/looper.s', inc={'looper.inc': looper_inc(xl)})
    a = pm.Asm(p.next())
    a.movw_movt(2, hook.stock | 1)
    a.bw(m['looper_event'])
    hook.to(p.add(a.bytes()))

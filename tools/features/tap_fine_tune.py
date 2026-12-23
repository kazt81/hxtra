"""Tap Fine Tune: after a tap, FS1 and FS2 move the tempo to the next whole BPM down and up for a few seconds, so a tapped 99.6
becomes 100 in one press (src/m4/tap_fine_tune.s). Global Settings > MIDI/Tempo > Tempo FineTune (Off, 1 s, 2 s, 4 s, FS3/8s).

A tap starts it: the TAP footswitch (FS3..FS5), MIDI CC 64, the first tap after a pause too (which stock does not write), while
the Play view shows and no external MIDI clock runs; not a Tap command's, whose footswitch release would close the panel at once.
The stock tempo panel (Tempo and BPM, the BPM to a tenth) then stays up in place of the footswitch labels for as long as it lasts.
FS1 is -1 and FS2 +1 from the BPM the panel shows; held, they jump to the next multiple of ten after 0.5 s and on every 0.4 s,
within 20..240. FS3 ends it, its press and release kept from the snapshot or block it would select. A footswitch that is TAP keeps
tapping (FS3 in Stomp and Scroll, which then cannot end it; FS4 and FS5, and MIDI CC 52 and 53 for them, whose release is taken as
it would close the panel), and its hold is stock's: the tuner opens, which ends it. Each tap and each step restarts the time; when
it runs out (1, 2 or 4 s; FS3/8s: never, but 8 s while FS3 is TAP), a press of FS3 within 0.4 s after is dropped, so one that meant
to end it does not select snapshot 3. Leaving the Play view, closing the panel (the tuner, the Menu, VIEW, a turn of the Upper or
Lower Knob, any other footswitch's release) or an external clock starting ends it too.

A step writes the tempo as a tap does (the settings setter, Global or Preset BPM by Tempo Select), so the BPM display, the TAP
ring's blink and a snapshot's tempo follow, and clears the tap history, so the next tap starts a new measure. Footswitch events are
taken before the key events' post by turning their type into one no listener handles; a footswitch pressed before it started, and
one MIDI CC 49..51 stands in for, stays stock."""
from features import Setting, tap_command

FLAG = 'HX_TAP_FINE_TUNE'
MENU = 'MIDI/Tempo'
ORDER = 150                         # after tap_command (its tc_active), between screen_mirror and footswitch_view on the post
SETTINGS = (Setting('timeout', b'FineTune\nTempo', (b'Off', b'1 s', b'2 s', b'4 s', b'FS3/8s')),)

POST, POST_STOCK = 0x28db8830, bytes.fromhex('f8b5 0446')           # (event): every UI event to its listeners; push {r3-r7,lr}; mov r4,r0
TAP_CORE, TAP_CORE_STOCK = 0x28d9bfa8, bytes.fromhex('10b5 86b0')   # the tap tempo core, every tap's way in; push {r4,lr}; sub sp,#0x18


def apply(p):
    tc = p.modules.get(tap_command.MODULE)
    m = p.module('src/m4/tap_fine_tune.s',
                 {'tap_fine_tune.inc': f'.equ TC_ACTIVE, {(tc["tc_active"] | 1) if tc else 0:#x}\n'})
    p.chain_entry(POST, POST_STOCK, before=m['tap_fine_tune_post'])
    p.chain_entry(TAP_CORE, TAP_CORE_STOCK, after=m['tap_fine_tune_tap'])

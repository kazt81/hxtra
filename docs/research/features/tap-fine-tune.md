# Tap Fine Tune

After a tap, FS1 and FS2 step the tempo to the next whole BPM down and up while the stock tempo panel stays up; FS3 or the time ends it (`HX_TAP_FINE_TUNE`, `tools/features/tap_fine_tune.py`, `src/m4/tap_fine_tune.s`; issue #288). M4 only. HX Stomp only: the HX Stomp XL's tempo panel and key codes have not been looked at, so it is not ported (`XL_PORTED` unset). The tempo settings, the tap core and the tempo panel: [m4/tempo-and-leds.md](../m4/tempo-and-leds.md). Status tags as in [conventions.md](../conventions.md).

## The setting

- **Tempo FineTune** [verified on unit]: virtual `0xff`, container 111 bits 12..15, past Tap LED Color's bits 0..3, Label Color's 4..7 and Distortion Mix Auto-Gain's 8..9 (`tools/setting_ids.py`). Bits 10..11 stay empty: builds before the move kept the setting in bits 8..11, so a unit that ran one may hold its old value there, while 12..15 were never written and read Off. Values Off, 1 s, 2 s, 4 s, FS3/8s (no time limit while FS3 ends it; 8 s while FS3 is TAP, as FS3 then taps and cannot end it); Off is 0, the default, so a unit that stored container 111 before reads Off. It sits in MIDI/Tempo, on page 4 beside Snapshot CC Send: `MENU = 'MIDI/Tempo'`, category 4, page table `0x28e3b570` in `tools/patch_menu.py` STOCK_CATEGORIES. The five category dispatches handle category 4 as they do Footswitches (category 2) [verified offline], and the unit shows the setting there and turns it (run T12 below). The unit runs had the setting on `0xf8` and then `0xfb`, both in bits 8..11; it moved to `0xfb` when `0xf8` went to Setlists (#319), on the wider ID range of #336, to `0xfd`, bits 12..15, when `0xfb` went to Distortion Mix's Auto-Gain (#411), and to `0xff`, the same bits, when `0xfd` went to the I/O meters (#436). A unit keeps the value in the bits, not under the ID, so the last move keeps what it stored.

## Hooks

Two shared hooks (`chain_entry`), no owned site:

- **After the tap core** `0x28d9bfa8` (`push {r4,lr}; sub sp,#0x18`): every tap goes through it: the TAP footswitch (from `0x28dd1656`), MIDI CC 64 (from `0x28d9b4c8`), the tuner page's and a Tap command's. BPM Display hooks the same entry before it. The handler only marks the tap; the tick decides. A Tap command's tap reaches it with r0 the Command Center `0x281252b8` (`tc_fire`'s first argument) and is left alone: that footswitch's release would close the tempo panel at once, and a Stomp switch's release does more in stock (momentary, Long press's click), so it cannot be taken.
- **Before the key events' post** `0x28db8830` (`push {r3-r7,lr}; mov r4,r0`), shared with Footswitch View, the MIDI block and the screen mirror. ORDER 150: after Tap Command (120), whose `tc_active` it reads, and before Footswitch View (200).

The post runs in the UI task. Its class 3 events are the 100 Hz tick; class 1 codes 12..16 are FS1..FS5, with type 1 press, 2 release, 3 click, 5 hold. A CC 64 tap comes from the MIDI request task, so the state the two tasks share is written one byte or word at a time.

## Footswitches

- **Taken or left at the press** [verified on unit]: each key's way is decided at its press and kept up to its next press, so the stock handler, Long press and More snapshots see a press whole or not at all. A taken event gets type 0. The class 1 listeners handle types 1, 2 and 5 only [verified offline], so it reaches none. A code of 0xff (Footswitch View's NO_KEY) would not do: the tempo panel's listener closes the panel on any release above code 14.
- **The touch mark** [verified offline]: a stock press clears footswitch k's touch byte `0x28128a80 + 0x7d + k`, whose release otherwise acts (a snapshot copy, a swap). Taking a press clears it too.
- **Never taken**: a TAP footswitch's press (function byte `0x28128a74 + 2k` = 1), a Tap command's footswitch (`tc_active`), a key MIDI CC 49..51 stands in for (`0x28128a80 + 0x6d` set, codes 12..14), and every key while the post drops them (`0x281f71f4` non-zero: boot, the editor's commands). A key pressed before Fine Tune started stays stock to its release.
- **MIDI CC 49..51** [verified offline]: they stay stock and do what FS1..FS3 do in stock. In Snapshot mode, CC 49 and 50 select snapshot 1 or 2, and their release closes the tempo panel, which ends Fine Tune. CC 51 selects snapshot 3 and Fine Tune goes on, as FS3's release (code 14) leaves the panel up. With FS3/8s and FS3 not TAP there is no time limit either, so Fine Tune then ends by the footswitch FS3, CC 49 or 50, a turn of the Upper or Lower Knob, or leaving the Play view.
- **MIDI CC 52 and 53** [verified on unit]: they go FS4's and FS5's way, as a press of the footswitch does. The stock footswitch handler reads the stand-in byte for codes 12..14 only (`0x28dd1a24`), so for codes 15 and 16 it changes nothing in stock. `0x28d9ae88` posts a latching switch's press, release and click back to back with the byte set (`0x28d9af04`, `0x28d9af2c..0x28d9af38`, `0x28d9aee0`); left to stock, a TAP FS4's or FS5's release would close the tempo panel, so every second message would end Fine Tune.
- **FS3 as TAP** [verified on unit]: its taps go on, so it cannot end Fine Tune; FS3/8s then runs out after 8 s (Timing).
- **FS4 and FS5 as TAP** [verified on unit]: their release (code 15 or 16) would close the tempo panel. In stock it only clears the pressed byte `0x28128a80 + 0x78 + k`, so Fine Tune takes it and clears the byte itself, including the release of the tap that started it.
- **A TAP footswitch's hold** [verified on unit]: FS3, FS4 or FS5 as TAP, held (type 5), is left to stock with the release after it, in Fine Tune or not, so the tuner opens as in stock; the next tick sees the tuner's screen and ends Fine Tune. A hold from the Play view taps at its press, so the tempo panel shows for about a second until the tuner opens. Fine Tune does not call `0x28d96538` at the hold, so its request for the panel under it cannot follow the tuner's.

## A step

- **From the BPM shown** [verified offline, unicorn in `tests/test_tap_fine_tune.py`]: `GET_VALUE` (`0x28e1f844`) of `ID 14 == 2 ? 15 : 16`, rounded to a tenth exactly in integer arithmetic on the float's bits (no VFP, as `bpm.s` does), then the next whole BPM down or up, or with a jump the next multiple of ten, within 20..240, the limits of IDs 15 and 16 (a tap clamps to 40..240).
- **Written as a tap writes it** [verified on unit]: the settings setter `0x28e1f8f4(0x28e007ec(), ID, {3, float}, how)`, between the Tap Tempo Pitch calls `0x28e0f6a8(model, on)`. BPM Display, the TAP ring, a tempo-synced delay and the Metronome follow it, and with Tempo Select on Snapsht and Snapshot Edits on Recall the snapshot keeps it. The setter does not check limits, hence the clamp above.
- **The tap history cleared** [verified on unit]: the last tap `0x281cd078` (µs) is set to now − 2 s. A tap 1.71 s or more after the last one starts a new measure without writing the tempo; without this the next tap would compute from the intervals before the step and undo it.
- **No step under an external MIDI clock** (`0x28d9685c()` non-zero) [verified offline]: the setter would write the saved BPM alone. Fine Tune does not start under a clock and ends when one starts.
- **One tenth's rounding** [verified offline]: the panel rounds a float32 (×10, +0.5, truncate) where the step rounds exactly, so for about 0.005% of the floats in 20..240 (99.95f among them) the two differ by a tenth, and one press may leave the display as it was. Not handled: a tap lands there about once in 100,000.

## Timing

All in UI ticks (100 a second): the time 100, 200 or 400 ticks from the last tap or step; FS3/8s none, but 800 while FS3's function byte is TAP, read on every tick, so a change of footswitch mode by MIDI CC 71 while Fine Tune is on cannot leave it with no way out; a held FS1 or FS2 jumps after 50 ticks, then every 40; after the time runs out, a press of FS3 within 40 ticks is dropped, so a late press meant to end it does not select snapshot 3; Fine Tune waits up to 50 ticks for the tempo panel it asked for. While it lasts, each tick writes 150 to the panel's ticks left. Asking for the panel again could close it, when the request lands with the panel's own timeout.

## Left out

- **The HX Stomp XL**: not ported (above). XL web builds leave it out; a checkout XL build with `HX_TAP_FINE_TUNE` stops with `patch-menu: HX Stomp XL features are not ported yet`.
- **A ring colour as the mode's sign**: the LED send is BPM Display's own site and the LED refresh Tap Command's; from a shared hook it would fight the stock writes. The tempo panel is the only sign.

## On the unit

Sub, 2026-12-07: `finetune dev2` (MD5 `54e067bf06b59bf57ada0b4f1a21cf39`, the setting on `0xf8`), a RAM run over the installed HXtra build. Taps were MIDI CC 64 from the Mac and footswitch presses came over USB (`hx_input`).

| Run | Result |
|--|--|
| T1 | Snapshot mode: five CC 64 taps show the panel at 100.2; FS2 gives 101.0 and FS1 100.0, and snapshot 1's ring stays lit |
| T2 | From 100, FS1 held 1 s: 99, 90, 80; FS2 held 1.45 s: 81, 90, 100, 110 |
| T3 | FS3 closes the panel and does not select snapshot 3 |
| T4 | 2 s: an FS3 press 2.2 s after the last tap is dropped; one at 3.2 s selects snapshot 3 |
| T5 | FS3: the panel stays up after 10 s, and FS3 ends it |
| T6 | FS3 Function TAP: FS3's taps go on; FS1 and FS2 step without switching blocks; a hold ends it with no tuner; the next hold opens the tuner as in stock |
| T7 | The tuner (CC 68), VIEW and the Upper Knob end it, and FS2 then selects snapshot 2 as in stock. The Upper Knob's first turn only closes the panel, as with the stock panel |
| T8 | One tap right after a step to 101.0 leaves 101.0; four taps measure again |
| T9 | The Metronome's clicks 600.0 ms apart at 100 BPM, 588.2 ms after a step to 102.0 |
| T10 | Snapshot Edits Recall: 102.0 on snapshot 1 is still there after snapshot 2 and back. With Discard it goes back, as a tapped tempo does |
| T11 | Off: taps show no panel, and FS2 selects snapshot 2 |
| T12 | MIDI/Tempo page 4 shows the setting beside Snapshot CC Send, and it turns |
| T13 | Held, the steps stop at 20.0 and 240.0 |
| T14 | BPM Display keeps the tempo from before until Fine Tune ends, as under the stock panel |
| T15 | Snapshot mode, FS4 Function TAP: FS4's taps show the panel and its release does not close it; FS2 steps, FS3 ends it, and the snapshot stays |

Sub, 2026-12-13: `finetune dev3` (MD5 `e2463a0b4fadf3cfd5f5fddc3157c271`, the setting on `0xfb`, with `next` 92460a9 and #336), a RAM run over the installed HXtra build, with the same flags. T1, T3, T10 (Snapshot Edits on Recall), T11 and T12 gave the results above. Held for 0.6, 1.0, 1.4, 1.8, 2.2 and 3.0 s, FS1 and FS2 jumped 1, 2, 3, 4, 5 and 6 times, as the jumps at 0.5 s and then every 0.4 s give.

Sub, 2026-12-14: a RAM run of a build with this feature at `8b7b00c` and other HXtra features (MD5 `6caf9e70b010487891da82c009431c9d`), Snapshot mode, FineTune on FS3 so that the panel stays up. T9 recorded the clicks after FS3 had ended Fine Tune; here they were recorded with the panel still up. The Metronome's clicks followed each step at once: 597.1 ms after taps at 100.5, 588.2 ms after two FS2 presses (102.0), 582.5 ms after one more (103.0), and 576.9 ms after Knob 3 (the stock BPM knob) turned it to 104.0. Two FS2 presses gave 588.2 ms with the panel up under every Tempo Select (Preset, Snapsht, Global) and both Tap Tempo Pitch values (Authentc, Transpr). BPM Display kept the tempo from before while the panel showed 102.0 and 103.0 (T14).

Sub, 2026-12-16: `finetune dev4` (MD5 `fac18f6caa8398ff1d792d33c662e625`, the values Off, 1 s, 2 s, 4 s, FS3/8s, a TAP footswitch's hold left to stock), a RAM run over the installed HXtra build, with the same flags; presses, holds and releases sent over USB (`hx_input`). FS4 and FS5 Function TAP/Tunr, Long Press FS4 and FS5 Hold Off. With FineTune on 2 s, a hold from the Play view opened the tuner in Stomp, Scroll, Preset and Snapshot mode, and so it did with Off and 4 s. In Fine Tune (CC 64 taps, Snapshot mode), a short FS4 press tapped and kept the panel up, and an FS4 or FS5 hold opened the tuner, which ended Fine Tune. With 1 s, FS5 was held from the Play view ten times, the hold sent 0.90 to 1.10 s after the press, either side of the time running out (the panel was up 0.35 s after the press): the tuner opened every time, and its parameters (Output, Refrnc, Type) still showed 1.4 s after the hold, so the request for the panel under the tempo panel at the end of the time does not paint the Play view over the tuner. FS3 Function TAP/Tunr in Stomp mode with FS3/8s: the panel was up 7 s after the last FS3 tap and gone at 9.5 s, and an FS3 hold in Fine Tune opened the tuner. Snapshot mode with FS3/8s: the panel was still up 10 s after CC 64 taps, FS3 ended it with the snapshot kept, and the next FS3 selected snapshot 3. T6's hold now opens the tuner instead of ending Fine Tune with none.

<div align="center">

<a href="https://wisemandenny.github.io/hxtra/web/"><img src="docs/assets/banner.svg" alt="HXtra: custom firmware for the Line 6 HX Stomp" width="100%"></a>

[![Release](https://img.shields.io/github/v/release/wisemandenny/hxtra?style=flat-square&color=ff2e93&label=release)](https://github.com/wisemandenny/hxtra/releases/latest)
[![License: GPL-3.0](https://img.shields.io/github/license/wisemandenny/hxtra?style=flat-square&color=blue)](LICENSE)
[![Stars](https://img.shields.io/github/stars/wisemandenny/hxtra?style=flat-square&color=yellow)](https://github.com/wisemandenny/hxtra/stargazers)
[![Last commit](https://img.shields.io/github/last-commit/wisemandenny/hxtra?style=flat-square)](https://github.com/wisemandenny/hxtra/commits/main)

<!-- demo: tour, a short loop of the virtual HX Stomp from tools/hx_mirror.py -->
<p><img src="https://github.com/user-attachments/assets/99592c3e-ca54-4d37-9175-e349437fe3bb" width="480" alt="A tour of HXtra on the HX Stomp: the BPM display, the Breathing Line, DSP usage in the Edit view, six snapshots and the Rainbow TAP LED"></p>

</div>

<a href="https://wisemandenny.github.io/hxtra/web/#recovery"><img src="docs/assets/safe.svg" alt="100% safe for your HX Stomp: HXtra never touches the bootloader, so the stock firmware can always go back on." width="100%"></a>

<table>
<tr>
<td width="33%" valign="top">

&nbsp;

<img src="docs/assets/icons/try.svg" width="40" height="40" align="absmiddle" alt=""> **[Try before you install](https://wisemandenny.github.io/hxtra/web/#try-without-installing)**

Run HXtra from the HX Stomp's memory for one session. Nothing is written to the unit, and a power-cycle brings back what you had.

&nbsp;

</td>
<td width="33%" valign="top">

&nbsp;

<img src="docs/assets/icons/recover.svg" width="40" height="40" align="absmiddle" alt=""> **[Always recoverable](https://wisemandenny.github.io/hxtra/web/#recovery)**

If an install ever stops at the splash screen, hold Page Right while powering on and reinstall stock with Line 6 Updater. Every feature ran on a real HX Stomp before release.

&nbsp;

</td>
<td width="33%" valign="top">

&nbsp;

<img src="docs/assets/icons/install.svg" width="40" height="40" align="absmiddle" alt=""> **[Install from your browser](https://wisemandenny.github.io/hxtra/web/)**

The setup page builds HXtra locally from your own firmware file, right in your browser. Your firmware file never leaves your computer, and there's no software to set up.

&nbsp;

</td>
</tr>
</table>

## Installation

<p align="center"><a href="https://wisemandenny.github.io/hxtra/web/"><img src="docs/assets/install-hxtra.svg" alt="Install HXtra" width="60%"></a></p>

HXtra runs on the HX Stomp and the HX Stomp XL. The HX Stomp XL build has most of the features, and much less testing: see the [FAQ](#faq) for what it gets.

## Features

HXtra's settings and block knobs have teal labels, so you can tell them from the stock ones at a glance. Label Color (Global Settings > Displays, beside Tap LED Color) picks another colour, or White for stock labels.

<sub>*Demos were recorded from a real HX Stomp's screen, along with its audio and button presses, then overlaid on a simulated HX Stomp.*</sub>

### <img src="docs/assets/icons/tuner.svg" width="28" height="28" align="top" alt=""> Extra tuner settings

*On the tuner's own third page*

- **Tuner button** (Hold, Press): "Hold" opens the tuner when you hold TAP (stock behavior); "Press" opens it with a press, and TAP no longer taps the tempo.
- **Tuner lock** (Off, On): On locks the tuner's other settings (Output, Reference, Type, Trails, Offsets).
- **Note names** (Flats, Sharps): "Flats" names the notes between two letters with a flat, as the stock tuner does (Db, Eb, Gb, Ab, Bb); "Sharps" with a sharp (C#, D#, F#, G#, A#).

<a href="https://wisemandenny.github.io/hxtra/web/features.html#tuner-settings"><img src="docs/assets/icons/watch-demo.svg" width="124" height="28" alt="Watch demo"></a>

### <img src="docs/assets/icons/bpm.svg" width="40" height="28" align="top" alt=""> BPM Display

*Global Settings › BPM Display*

- **Font size** (XL, L, M, S, Off): the size of the tempo text at the top left of the Home screen. Off hides it.
- **Color** (White, Gray, Red, Orange, Yellow, Green, Cyan, Blue, Purple, Tempo): the tempo text's and the beat dot's colour. Tempo follows the TAP footswitch's colour (Tap LED Color).
- **Dot position** (Left, Right, Off): where the beat dot blinks with TAP, beside the preset number. Off hides it; with both Off the BPM display is off.

<a href="https://wisemandenny.github.io/hxtra/web/features.html#bpm"><img src="docs/assets/icons/watch-demo.svg" width="124" height="28" alt="Watch demo"></a>

### <img src="docs/assets/icons/breathing-line.svg" width="28" height="28" align="top" alt=""> Breathing Line

*Global Settings › Breathing Line*

- **Color** (White, Red, Green, Blue, Fire, Ice, Sunset, Ocean, Aurora, Neon, Rainbow): the colour or gradient of the divider.
- **Type** (Off, Steady, Breathe, Cylon, Comet, Heart, Sparkle): how it moves; Off gives back the stock line.
- **Speed** (1–10, Tempo): the speed of the animation. 1 = 8s/cycle, 10 = 0.8s/cycle; Tempo follows the tempo.
- **Size** (Normal, S, M, L, XL): the line's thickness. S–XL add 1–4 pixels to the stock line; these sizes differ from the GR meter's.
- **Views** (Home on Stomp, Play on XL, Edit, Both): where the line appears. Stomp defaults to Home; XL defaults to Both.

<a href="https://wisemandenny.github.io/hxtra/web/features.html#breathing-line"><img src="docs/assets/icons/watch-demo.svg" width="124" height="28" alt="Watch demo"></a>

### <img src="docs/assets/icons/dsp-usage.svg" width="32" height="32" align="top" alt=""> DSP Usage Display

*Global Settings › DSP Usage Display*

- Each block shows its share of the DSP, in the Edit view and in the model browser, and the top right corner the total.
- **Model Browser** (On, Off): the shares in the model browser.
- **Edit Blocks** (On, Off): the shares on the Edit view's blocks.
- **Total** (Small, Large, Off): the total in the top right corner. Small, the default, draws it in the meter's small digits; Large in the title's font; Off leaves the corner to the title, so a long preset name isn't covered.

<a href="https://wisemandenny.github.io/hxtra/web/features.html#dsp-usage-display"><img src="docs/assets/icons/watch-demo.svg" width="124" height="28" alt="Watch demo"></a>

### <img src="docs/assets/icons/gr-meter.svg" width="28" height="28" align="top" alt=""> Compressor Gain Reduction Meter

*New settings on the Deluxe, LA Studio, Kinky, Ampeg Opto, Rochester and Red Squeeze compressors; Global Settings › GR Meter*

- **Mtr Size** (Off, S, M, L, XL): the meter's thickness. Each size is an additional 5px; off disables the meter.
- **Mtr Pos** (Middle, Top, Left, Bottom, Right): Location of the meter on the Home screen and on the compressor's edit screen. Middle takes the place of the line across the middle, and disables breathing line.
- **Mtr Dir** (Normal, Reverse): Normal fills left to right or top to bottom; Reverse the other way. Useful for Left/Right position settings.
- **Segment Size** (Large, Small, Number), in Global Settings › GR Meter: Large draws the ten lights; Small draws 24 evenly spaced segments of 1 dB; Number shows the reduction alone in tenths (e.g. -18.1dB), in the knob values' font at the right end of the middle line (the left end in Reverse), whatever the meter's position. Small at Middle and Number hide the middle line and the Breathing Line while they show; both come back when they're off. On the Home screen and in the compressor's Edit view.
- **Show dB** (Off, On), in Global Settings › GR Meter: adds the reduction in whole dB (e.g. -8dB), in the knob values' font at the right end of the middle line (the left end in Reverse), wherever the meter is; the middle line and the Breathing Line hide while it shows and come back when it's off.
- Segment Size and Show dB are HX Stomp only: the HX Stomp XL has no GR Meter section, and its meter always draws the ten lights.

The meter also shows while you edit the compressor, so you can dial in Threshold, Ratio, Attack and Release while you play.

<a href="https://wisemandenny.github.io/hxtra/web/features.html#gr-meter"><img src="docs/assets/icons/watch-demo.svg" width="124" height="28" alt="Watch demo"></a>

### <img src="docs/assets/icons/exp-display.svg" width="28" height="28" align="top" alt=""> EXP Display

*Global Settings › Displays, pages 2 and 3. HX Stomp only*

- Shows where EXP 1 and EXP 2 are on the Home screen: a bar at each edge of the screen, from 0 at the bottom to 100 just under the line across the middle, and above that line, beside the signal flow, EXP1 or EXP2 over the value from 0 to 100, in the pedal's colour (EXP 1 red, EXP 2 green, as TogglEXP lights them).
- **Home EXP Left** and **Home EXP Right** (Off, EXP 1, EXP 2): what each side shows; both Off to start with, so the Home screen stays stock until you turn a side on.
- The value is the one your blocks get, so MIDI CC 1 and 2 move it too. With EXP 1 or EXP 2 Position saved per preset or per snapshot (Global Settings › EXP Pedals), changing preset, or snapshot when it is per snapshot, gives your blocks the saved position: the bar then shows only its outline until you move the pedal, while the value shows where the pedal is. The outline is about your blocks: a Command Center EXP MIDI CC has no saved position, and a preset change sends nothing for it. With TogglEXP and one pedal, the side the pedal no longer moves turns grey and keeps its last value. With no pedal (or its jack set to a footswitch), a side moved by MIDI CC 1 or 2 keeps the last value, as your blocks do, until you change preset (or snapshot, when that Position is saved per snapshot); otherwise it shows an empty bar and --.
- With the gain reduction meter on the Home screen, the bars and values move aside for it.

### <img src="docs/assets/icons/io-meter.svg" width="28" height="28" align="top" alt=""> I/O Meters

*Global Settings › Displays, page 3*

- Two peak meters side by side, the input on the left and the Main output on the right, each 16 segments from −75 to 0 dBFS in 5 dB steps: green, yellow from −15 dBFS, red at 0 dBFS (a full-scale sample). A bar jumps up at once and falls at 30 dB a second, with no peak hold.
- **I/O Meters** (Off, Home, Edit, Both): where they show: just under the line across the middle of the Home screen, between the blocks and the knobs in the Edit view, or both. Off to start with.
- **I/O Number** (Off, Live, Max 10s): each side's loudness beside its meter, in LUFS as ITU-R BS.1770 measures it (K-weighted, over the last 400 ms). Live, or the loudest of the last 10 seconds, which starts again when you change preset; below −70 it shows --.-. In the Edit view the meters get shorter to make room; on the Home screen a number gives way to the EXP readout on its side. Off to start with.
- Input is what reaches path A's Input block, before its gate; output is the Main output as USB 1/2 record it, before Global EQ and the volume knob.
- With the gain reduction meter at Middle with Mtr Size L or XL, the meters leave the Home screen to it. They also give way to its Number or Show dB readout, and in the Edit view to its meter at Middle; with it at Left or Right, the number on that side gives way.
- HX Stomp only. Every build has them, and they take 363 words of the DSP's spare memory, so some combinations of DSP features no longer fit on the setup page, such as the largest sets beside 2 NAM A2 Lite blocks.

### <img src="docs/assets/icons/long-press.svg" width="28" height="28" align="top" alt=""> Virtual Footswitches (VFS1-5)

*Global Settings › Footswitches*

- **Assign a block**: in the block's Bypass Assign, press Page › once to see MIDI In, then turn MIDI In up from Off: VFS1 is one click up, VFS5 five
- **Parameters**: assign one to the same FS in Controller Assign, and it follows the footswitch too.
- **MIDI**: **underneath, VFS1 … VFS5 are MIDI CC 20 … 24.** HX Edit shows them that way. Each message on one of those CCs presses its footswitch once, whatever the value, and its VFS1 … VFS5 Function runs as on a hold. With Stomp, the default, each message toggles the blocks: they no longer turn on at 64 … 127 and off at 0 … 63. A controller that sends 127 on press and 0 on release presses twice, so set it to send one message per press (a latching or toggle mode). HX Stomp only: on the HX Stomp XL, these CCs still turn the blocks on and off by the value.
- **Command Center**: it has slots for FS1 … FS5 only. To send MIDI from VFS1 … VFS5, assign a MIDI Block to it.
- **HX Stomp XL**: the virtual footswitches are FS9 … FS13, on the same MIDI CC 20 … 24.

<a href="https://wisemandenny.github.io/hxtra/web/features.html#virtual-footswitches"><img src="docs/assets/icons/watch-demo.svg" width="124" height="28" alt="Watch demo"></a>

### <img src="docs/assets/icons/long-press.svg" width="28" height="28" align="top" alt=""> Foot Switch Long Press

*Global Settings › Footswitches*

- **FS1 … FS5 Hold** (Off, Tuner, FS4, FS5, VFS1 … VFS5, FlexBnk&gt;, PresetUp, PresetDn, SnpshtUp, SnpshtDn, FS Mode&gt;, GlobalEQ): what holding that footswitch for Hold Time (a second by default) does while it's a Stomp switch, for FS1 … FS3 only outside Preset and Snapshot mode and for FS4 and FS5 in every footswitch mode. VFS1 … VFS5 are virtual footswitches: assign blocks to them in Bypass Assign. PresetUp … GlobalEQ run that function themselves, as a VFS1 … VFS5 Function set to it would, with no virtual footswitch. FlexBnk&gt; steps to the next Stomp bank (see Stomp Banks below). With More Snapshots in your build, FlexBnk&gt; on FS4 or FS5 also works in Snapshot mode, on the snapshot banks (see More Snapshots below).
- **VFS1 … VFS5 Function** (Tuner, Stomp V1 … V5, Bank Up, Bank Dn, PresetUp, PresetDn, SnpshtUp, SnpshtDn, FS Mode&gt;, &lt;FS Mode, AllBypas, TogglEXP, GlobalEQ): what that virtual footswitch does, as FS3 … FS5 Function do for the real ones. Stomp Vn, the default, toggles its blocks; GlobalEQ opens Global EQ, and any footswitch press goes back to Home.
- **Switch a virtual footswitch**: hold the footswitch whose Hold is set to that VFS. By default, holding FS1 switches VFS1, and so on up to FS5 and VFS5.
- **Hold Time** (0.4 s … 1.0 s): how long a footswitch is held before its hold acts. Every footswitch hold follows it, the stock ones too (the tuner on TAP, the looper's undo); 1.0 s is stock.
- When a hold action lands, the held switch's LED blinks twice in its own colour; Tuner shows its own screen instead. The HX Stomp XL has no blink.
- **HX Stomp XL**: FS1 … FS8 Hold (Off by default) choose from Off, Tuner, FS4, FS5 and FS9 … FS13, and work only outside Preset and Snapshot mode. PresetUp … GlobalEQ, and FS4 and FS5 holding in every mode, are HX Stomp only.

<a href="https://wisemandenny.github.io/hxtra/web/features.html#long-press"><img src="docs/assets/icons/watch-demo.svg" width="124" height="28" alt="Watch demo"></a>

### <img src="docs/assets/icons/long-press.svg" width="28" height="28" align="top" alt=""> Stomp Banks

*No setting of its own: Bypass Assign › MIDI In on FS6 … FS15 or VFS6 … VFS15, and FlexBnk&gt; on a Hold or on FS4 / FS5 Function*

- **Banks B and C**: a preset that assigns a block or a parameter to bank B's or C's switches gets that bank besides bank A, which is FS1 … FS5 and VFS1 … VFS5, as above; a preset that assigns nothing there works as before. In bank B, a tap of FS1 … FS5 presses the virtual footswitches FS6 … FS10 instead, and a hold set to VFS1 … VFS5 presses VFS6 … VFS10; bank C has FS11 … FS15 and VFS11 … VFS15. FS1 … FS3's labels and rings show the live bank's assignments as bank A's do: a block's name and colour, or a parameter's name in white, lit or dim per snapshot. With a block and a parameter on one switch, the block shows. A switch's Customize colour shows in every bank, its Customize name in bank A only. In a preset with bank B or C, the live bank's letter (A … C) shows right of the preset number, in bank A too.
- **Assign a block**: in its Bypass Assign, turn MIDI In up past VFS5 and the plain CCs 25 … 48 to reach FS6 … FS15 and VFS6 … VFS15. Underneath they are MIDI CC 82 … 101, ten a bank:

  | Bank | Taps | Holds |
  |--|--|--|
  | B | FS6 … FS10: CC 82 … 86 | VFS6 … VFS10: CC 87 … 91 |
  | C | FS11 … FS15: CC 92 … 96 | VFS11 … VFS15: CC 97 … 101 |

- **MIDI**: each message on CC 82 … 101 presses that switch once, whatever its value, as on CC 20 … 24, whichever bank shows: it toggles the switch's blocks. They no longer turn on at 64 … 127 and off at 0 … 63, and a controller that sends 127 on press and 0 on release presses twice, so set it to send one message per press (a latching or toggle mode).
- **Change bank**: hold a footswitch whose Hold is FlexBnk&gt;, or press an external FS4 or FS5 whose Function is FlexBnk&gt; (after TogglEXP): it visits bank A and the banks the preset assigns a block or a parameter to (Bypass Assign or Controller Assign), and after the last comes A. FS4 and FS5 on FlexBnk&gt; step the bank in Stomp and Scroll mode and do nothing in Preset mode; in Snapshot mode they do nothing either, unless More Snapshots is in your build (see More Snapshots below); their hold is still their FS4 / FS5 Hold, and underneath they keep the function they had before, which HX Edit shows and a firmware without HXtra uses. Or send MIDI CC 71 with a value of 6 … 8 (Stomp mode in bank A … C, even one with nothing assigned) or 11 (Stomp mode in the next bank, as FlexBnk&gt; picks it). With More Snapshots in your build, CC 71's 11 in Snapshot mode does what a FlexBnk&gt; hold does there instead, and Snapshot mode stays (see More Snapshots below). Changing footswitch mode or opening the tuner keeps the bank, and MIDI CC 49 … 53, which press FS1 … FS5, follow it.
- **Each preset** opens in the bank it was saved in. A preset saved in bank A is saved as before.
- **Preset and Snapshot mode**: no bank shows there, so the footswitches act in bank A (an external FS4 or FS5 on Stomp toggles bank A's blocks, and a hold on VFS1 … VFS5 presses those). The bank stays: Stomp and Scroll mode show and use it again, and a save keeps it. FlexBnk&gt; does nothing there: an external FS4 or FS5 whose FS4 / FS5 Hold is FlexBnk&gt; has no hold, so it acts on the press, as stock. With More Snapshots in your build, Snapshot mode is the exception: there FlexBnk&gt; steps the snapshot banks, held or pressed (see Change bank above).
- **Limits**:
  - Bank B and up only latch: keep momentary blocks and loopers on bank A's footswitches (a looper's Bypass Assign has no MIDI In).
  - In bank A, a momentary footswitch, one with a looper on it, or one whose Command Center command is Tap, or Snpsht or Looper on Prs/Hld, has no hold, as with Long Press. In bank B and up the same footswitch presses that bank's switches, so it holds as the others do.
  - In bank B and up, a tap doesn't send FS1 … FS5's Command Center commands, and a Tap command doesn't blink the ring.
  - A footswitch set to TAP stays TAP in every bank.
  - An external FS4 or FS5 on FlexBnk&gt; doesn't send its Command Center commands.
  - When HX Edit writes a whole preset to the HX Stomp, as importing one or restoring a backup does, the preset opens in bank A.
  - A parameter on bank B's or C's switches whose Snapshot Control is Off starts dim after a preset loads.
  - HX Stomp only: the XL has no Stomp banks.

### <img src="docs/assets/icons/looper.svg" width="28" height="28" align="top" alt=""> Looper

*Global Settings › Footswitches. HX Stomp only*

- **Looper Stop&gt;Ply** (Press, Release): when a press of the 1 Switch Looper's footswitch starts a stopped loop. Press, the default, plays it at once, as stock, so holding the footswitch to clear the loop plays it for a second first. Release plays it when you lift the footswitch instead: a tap plays the loop, later than on stock by as long as your foot is down, a 1 s hold clears it without playing it, and a quick double press still stops. While a loop plays, a double press whose second press you hold already clears it without playing it again, as stock: Release is for clearing a stopped loop without hearing it.
- **Looper DblPress** (Release, Stock): how long a quick double press stops the loop. On stock, the second press has to come within about 0.2 s of the first press, while a press on a playing loop starts an overdub about 0.2 s after you lift it, so a second press between the two starts the overdub instead of stopping. Release lets the second press stop the loop until about 0.2 s after you lift the first press, the moment that overdub would start, whenever the loop is playing as you lift it (also after a press that closes the loop or ends an overdub); after the press that starts recording, and in play once, the timing stays stock. Stock, the default, keeps the stock timing. Everything else the footswitch does stays as stock.

### <img src="docs/assets/icons/snapshots.svg" width="104" height="32" align="top" alt=""> More Snapshots (4-9)

*Global Settings › Footswitches*

- Nine snapshots per preset: hold FS1, FS2 or FS3 for Hold Time (a second by default; always a second in a build without Foot Switch Long Press) and the snapshot footswitches select snapshots 1–3, 4–6 or 7–9, then tap one to select it. A hold changes no sound.
- **Snapshot BankSel** (Hold, Tap): Hold, the default, works as above. With Tap, press the lit snapshot footswitch again to flip between 1–3 and 4–6.
- The first time you go to a preset's 4–6 or 7–9, each starts as a copy of its counterpart in 1–3 (4 and 7 of 1, 5 and 8 of 2, 6 and 9 of 3), then keeps its own sound.
- On 4–9, the preset list's snapshot knob (Knob 2) shows the snapshot's number and the CC 69 value that selects it, so you can rename 4–9 there as you do 1–3. Clear Snapshot Name gives back SNAPSHOT 4 to SNAPSHOT 9.
- Next and previous snapshot (SnpshtUp, SnpshtDn, MIDI CC 69) step through every snapshot the preset has: on Hold, next on 3 goes to 4, on 6 to 7 and on 9 back to 1; on Tap they stay within 1–6.
- MIDI CC 69 selects any of the nine directly: values 0–7 for snapshots 1–8, as on the Helix, and 10 for 9. On Hold, 11, 12 and 13 point the footswitches at 1–3, 4–6 or 7–9.
- With the snapshot CC send on in Global Settings, selecting a snapshot sends MIDI CC 69 out with the same values, so other gear can tell 4–9 from 1–3 (on the HX Stomp XL, 5–8 send 4–7). A save sends none. A preset saved on snapshot 4–9 sends its CC 69 when it loads; on 1–3 it sends none, as stock does.
- On the HX Stomp, a preset opens on the snapshot it was saved on, 4–9 included (the HX Stomp XL still opens in 1–4). One saved in 4–9 with an earlier HXtra opens in 1–3 until you save it again.
- In Hold, a snapshot change from MIDI CC 69 or HX Edit switches the sound but leaves the footswitches on the bank they show; hold a footswitch to move them.
- The Command Center's Snpsht selects within the bank you hear, as HX Edit's snapshot buttons do: SNAP 1 selects 4 in 4–6 and 7 in 7–9, and its Next and Prev stay within the bank. With Tap, SNAP on the lit snapshot flips between 1–3 and 4–6, as the lit footswitch does: on 4, SNAP 1 selects 1.
- **FlexBnk&gt;** (Snapshot BankSel on Hold): in Snapshot mode, MIDI CC 69 value 14 points the snapshot footswitches at the next bank, from 1–3 to 4–6, to 7–9 and back to 1–3, as holding FS1, FS2 or FS3 does: no sound changes, and your next tap selects in that bank (making it if the preset has none yet). With Foot Switch Long Press in your build, so do holding FS4 or FS5 with its Hold set to FlexBnk&gt;, pressing an external FS4 or FS5 whose Function is FlexBnk&gt;, and MIDI CC 71 value 11. With Tap it does nothing.
- **HX Stomp XL**: snapshots 1–4 and 5–8. Press the lit snapshot footswitch again to switch banks; MIDI CC 69 values 0–7 select 1–8. Snapshot BankSel, the copy of 1–3 and the preset list's 4–9 are HX Stomp only.

<a href="https://wisemandenny.github.io/hxtra/web/features.html#more-snapshots"><img src="docs/assets/icons/watch-demo.svg" width="124" height="28" alt="Watch demo"></a>

### <img src="docs/assets/icons/snapshots.svg" width="104" height="32" align="top" alt=""> Lit Snapshot Switches

*Stomp mode: footswitches with a Command Center Snpsht command, on the HX Stomp and HX Stomp XL. No settings*

- A footswitch whose Snpsht Press value differs from snapshot to snapshot steps through them (for example 1 → 2 → 3 → 1). Stock lights it for the snapshot its next press calls, dimmed. HXtra lights its LED and label for the snapshot that is playing, in that snapshot's colour, whenever that switch calls it.
- A switch with one snapshot on Press and another on Release (Prs/Rel, Prs/Hld) is lit while either plays; stock lights it only for the Press one.
- While a snapshot the switch never calls is playing, it looks as stock. Only the display changes: presses, holds, HX Edit and saves work as before.

### <img src="docs/assets/icons/tap-command.svg" width="28" height="28" align="top" alt=""> Tap Command

*Menu › Command Center, on FS1 … FS5*

- **Tap** (a Command for an FS slot, after Hotkey): the footswitch taps the tempo as TAP does, only in the presets where you put it, and its ring blinks the tempo. The footswitch must be a Stomp switch (Global Settings › Footswitches for FS3 … FS5). On stock firmware the footswitch doesn't tap.

<a href="https://wisemandenny.github.io/hxtra/web/features.html#tap-command"><img src="docs/assets/icons/watch-demo.svg" width="124" height="28" alt="Watch demo"></a>

### <img src="docs/assets/icons/tap-color.svg" width="28" height="28" align="top" alt=""> TAP LED Color

*Global Settings › Displays*

- **Tap LED Color** (Red, DkOrange, LtOrange, Yellow, Green, Teal, Blue, Violet, Pink, White, Rainbow, Random, Off): the colour of the TAP footswitch's blinking LED ring, and the icon and label of TAP/TUNER on the Home screen. Rainbow fades the ring a small step through the rainbow on each beat; Random picks a new colour at each beat. Both keep the label white. Off stops the blink: it takes the place of the stock Tap Tempo LED setting.

<a href="https://wisemandenny.github.io/hxtra/web/features.html#tap-led-color"><img src="docs/assets/icons/watch-demo.svg" width="124" height="28" alt="Watch demo"></a>

### <img src="docs/assets/icons/preset-color.svg" width="28" height="28" align="top" alt=""> Preset Mode LED Color

*Global Settings › Displays, page 2*

- **This Preset** (None, Red, DkOrange, LtOrange, Yellow, Green, Teal, Blue, Violet, Pink, White): the current preset's own colour, kept when you save the preset. In Preset footswitch mode its ring and its switch icon on the Home screen are lit in that colour while it is selected, and dimmed while it is not.
- **Preset LED Color** (Red, DkOrange, LtOrange, Yellow, Green, Teal, Blue, Violet, Pink, White): the colour of a preset without its own while it is selected. Such a preset's ring stays off while it is not, as stock.
- A Command Center Preset command in Stomp mode keeps the stock red ring and icon.

<a href="https://wisemandenny.github.io/hxtra/web/features.html#preset-led-color"><img src="docs/assets/icons/watch-demo.svg" width="124" height="28" alt="Watch demo"></a>

### <img src="docs/assets/icons/metronome.svg" width="35" height="28" align="top" alt=""> Metronome

*New block: Volume/Pan › Metronome*

- **Time** (a note value, synced to the tempo): the beat, as a delay's Time.
- **Level** (−60 … +6 dB): the click's volume.
- **Accent** (Off, 2 … 12): every nth beat is a downbeat, a higher click.
- **Thru** (Off, On): On plays your signal with the click under it; Off plays the click alone.
- On the HX Stomp XL, a saved Metronome loads as saved and follows Snapshot Bypass; on the HX Stomp it loads off and snapshots leave it alone.

<a href="https://wisemandenny.github.io/hxtra/web/features.html#metronome"><img src="docs/assets/icons/watch-demo.svg" width="124" height="28" alt="Watch demo"></a>

### <img src="docs/assets/icons/usb-monitor.svg" width="28" height="28" align="top" alt=""> USB & Send Routing

*Global Settings › Ins/Outs › Path A Out and USB In 3/4 Trim*

- **Path A Out**: where path A's output goes, in every preset.
  - **Main L/R**: as stock.
  - **Send/USB**: to your computer on USB 3/4, so you monitor through your DAW. Main and the phones play what the computer sends back. The Send jacks get it too.
  - **USB Only**: to your computer only; the Send jacks stay silent.
  - **Main+Snd**: Main L/R as usual, plus a copy to the Send jacks and USB 3/4, taken before Global EQ and the Volume knob: a front-of-house feed.
- **USB In 3/4 Trim**, right after Path A Out: the level of the computer's USB 3/4 playback on the Send jacks, and on the phones when Phones Monitor is Send (−60 … +18 dB in 0.5 dB steps; 0 dB leaves the sound as before). HX Stomp only: the HX Stomp XL has Path A Out alone.
- Don't use Send/USB or Main+Snd in a preset with an FX Loop block: it feeds back.

### <img src="docs/assets/icons/footswitch-view.svg" width="28" height="28" align="top" alt=""> Footswitch View

*The VIEW button. HX Stomp only*

- **VIEW** steps Play › Edit › Footswitches › Play. The Footswitches screen shows your switches as the HX Stomp XL does: VFS1, VFS2 and VFS3 on top, FS1, FS2 and FS3 below, each with its block's name, lit in the block's colour when it's on and dimmed when it's off. A Command Center command shows its name, or the preset number a Preset command selects.
- **VFS1 … VFS3** are the virtual footswitches: they show the blocks whose Bypass Assign has MIDI In set to VFS1 … VFS3 (MIDI CC 20 … 22). With Stomp Banks, the top row is the live bank's (VFS6 … VFS8 in bank B), and the bank's letter shows beside the preset number.
- The footswitches and knobs work as in Play while the screen is up. Leaving it any other way (the tuner, the Menu) turns it off, so you come back to Play.

### <img src="docs/assets/icons/midi-block.svg" width="28" height="28" align="top" alt=""> MIDI Block

*New block: Modulation › MIDI. On the setup page: the DSP features' MIDI and Phones blocks box, off until ticked. HX Stomp only*

Sends a MIDI message out of MIDI Out and USB when the block turns on or off (a footswitch, Bypass Assign, a snapshot) and when a preset loads with it. Your sound passes through unchanged.

- **Chan** (All, 1 … 16): the MIDI channel. All sends on every channel.
- **Type** (CC, PC): CC sends CC Num with On when the block turns on and with Off when it turns off; PC sends program change Num when it turns on.
- **Num** (0 … 127): the CC or program number.
- **On**, **Off** (0 … 127): the CC's value as the block turns on and off.

### <img src="docs/assets/icons/phones-block.svg" width="28" height="28" align="top" alt=""> Phones Block

*New block: Send/Return › Phones, and Global Settings › Ins/Outs › Phones Monitor. On the setup page: the DSP features' MIDI and Phones blocks box, off until ticked. HX Stomp only*

- **Phones Monitor** (Main L/R, Send, HP Block, Dry, Input): HP Block makes the phones play only what the Phones blocks send them, Dry the guitar inputs as USB 5/6 carries them, and Input path A's Input block after its noise gate, all still through the Volume knob: Dry and Input make the HX Stomp a splitter without a block. Main L/R, the Send jacks and USB play as usual. Main L/R and Send are the stock choices.
- **Level** (−60 … +6 dB): what the block sends to the phones. **Dry Thru** (−60 … +6 dB): what it passes on down the chain. −60 dB is off.
- It works beside USB & Send Routing: both settings ride to the DSP in one word.

### <img src="docs/assets/icons/volume-off.svg" width="28" height="28" align="top" alt=""> Volume Off

*Global Settings › Ins/Outs › Volume Controls*

- **Volume Controls** (Phones, Main+HP, Off): Off makes the VOLUME knob do nothing. The phones and Main L/R both play at unity (0 dB), the level of the knob fully up, from power-up on. With Phones Monitor it makes the HX Stomp a signal splitter with no block. Phones and Main+HP are the stock choices; switching back from Off returns to where the knob is. HX Edit shows Off as Phones.

### <img src="docs/assets/icons/more-blocks.svg" width="28" height="28" align="top" alt=""> More Blocks

*Global Settings › More Blocks; the Edit view; the Lower Knob on the Output or the Merge block. HX Stomp only*

Up to 16 blocks a preset, on the two rows of eight the Edit view already has: the top row, and the bottom row between the Split and the Merge.

- **More Blocks** (Off, On): On lets you put blocks on both rows of a column and make a preset serial or tail, as below. Off, the default, keeps a preset with one block in each column working as stock; presets made with it On still open, play and can be edited with it Off.
- **Parallel**, as stock: the two rows play side by side. Between the Split and the Merge, the Upper Knob stops on both rows' cells, empty ones too, so you can put a block on either row there from the model list; elsewhere it stops as on stock. To make the bottom row longer, move a block down with the Path knob in move mode, as on stock.
- **Serial**: the bottom row plays after the top row, one chain of up to 16 blocks, drawn as a Z. Select the Output block and turn the Lower Knob right; turn it left for parallel again. A serial preset's Output reads Serial Main L/R, and the Upper Knob steps through every cell of both rows, empty ones too.
- **Tail**: the bottom row's cells after the Merge play after the top row's, one chain after the Mixer, drawn on past the Merge. With the Merge after column 4 to 7, select it and turn the Lower Knob right; turn it left for parallel again. The Merge reads Mixer + Serial and stays where it is while the preset is a tail one: turn tail off to move it.
- **Move mode** moves the selected block within its own row. The Path knob moves it to the other row when that row's cell is empty.
- A preset with no Split looks and works as stock.
- **HX Edit** shows the top row's 8 blocks only. While a preset has two blocks in a column, or is serial or tail with a block on the bottom row, the HX Stomp refuses HX Edit's drags that would rewrite the whole preset ("Failed to move item(s)"), so nothing on the bottom row is lost. Edit those presets on the HX Stomp.

### <img src="docs/assets/icons/real-names.svg" width="28" height="28" align="top" alt=""> Real Block Names

*No settings*

- Renames blocks to the gear they were based on: e.g. Deez One Mod becomes Boss DS-1 Mod.

<a href="https://wisemandenny.github.io/hxtra/web/features.html#real-block-names"><img src="docs/assets/icons/watch-demo.svg" width="124" height="28" alt="Watch demo"></a>

### <img src="docs/assets/icons/fx-gate.svg" width="28" height="28" align="top" alt=""> FX Loop Noise Gate

*Gate, Threshold and Decay knobs on the FX Loop and Return blocks*

- A noise gate on what comes back from the loop, like the Input block's, so a noisy pedal in the loop no longer takes a Noise Gate block.
- Each FX Loop and Return block then counts 0.2% (mono) or 0.4% (stereo) more toward the DSP limit.

<a href="https://wisemandenny.github.io/hxtra/web/features.html#fx-loop-gate"><img src="docs/assets/icons/watch-demo.svg" width="124" height="28" alt="Watch demo"></a>

### <img src="docs/assets/icons/gate-sidechain.svg" width="28" height="28" align="top" alt=""> Noise Gate Input Sidechain

*Input Sidechain knob on the Noise Gate block*

- On, the Noise Gate opens and closes on your guitar as it comes in, so a gate after a high-gain drive follows the clean guitar.
- Each Noise Gate block then counts 0.1% (mono) or 0.2% (stereo) more toward the DSP limit.
- *Experimental:* tested with recorded signals, not yet with a played instrument, so it may need tuning. It works only with a cable in the HX Stomp's guitar input.

<a href="https://wisemandenny.github.io/hxtra/web/features.html#gate-sidechain"><img src="docs/assets/icons/watch-demo.svg" width="124" height="28" alt="Watch demo"></a>

### <img src="docs/assets/icons/dist-xover.svg" width="28" height="28" align="top" alt=""> Distortion Mix

*Frequency, Mode and Mix knobs on the mono distortions, and Global Settings › Distortion › Auto-Gain; a DSP box on the setup page. HX Stomp only*

- **Frequency** (Off, 20 … 1000 Hz): the drive hears only the input above it, so the lows of a bass stay clean under a distorted top.
- **Mode**: the clean signal mixed back in carries the full range (Full) or only what is below Frequency (Xover).
- **Mix** (0 … 100 %): from the clean input alone to the drive alone. Named Blend on Megaphone and Bitcrusher.
- **Auto-Gain** (Off by default): On turns the drive down by as much as it adds, so Mix keeps an even loudness; Off leaves the block's own level.
- At the defaults (Frequency Off, Mix 100 %, Auto-Gain Off) each block sounds as on stock firmware, and counts 1% more toward the DSP limit.

### <img src="docs/assets/icons/hold-sustain.svg" width="28" height="28" align="top" alt=""> Hold Sustain

*New block: Pitch/Synth › Mono › Hold Sustain. HX Stomp only*

- Turn the block on and the sound you just played rings on, as if frozen; turn it off and it fades out.
- **Attack** (0.01 … 4 s) and **Release** (0.05 … 10 s): how long the held sound takes to come in and to fade out.
- **FX Level** and **Dry Level** (−60 … +6 dB): the held sound's volume, and your signal's while it plays.
- The block counts 8.0% toward the DSP limit, whether it is on or off, and fits in a build with 1 NAM A2 Lite block or none.

<a href="https://wisemandenny.github.io/hxtra/web/features.html#hold-sustain"><img src="docs/assets/icons/watch-demo.svg" width="124" height="28" alt="Watch demo"></a>

### <img src="docs/assets/icons/di-blend.svg" width="28" height="28" align="top" alt=""> DI Blend

*DI Blend knob on path A's Output block, next to Pan and Level*

- Mixes the unprocessed input under the processed sound, like a second DI track: Off (the default) or −120 to +12 dB, saved with the preset.
- Follows Output Level, and goes to Main L/R, the phones and USB 1/2 with no delay against the processed sound. With Path A Out on Send/USB or USB Only it stays silent.
- Not tried with HX Edit yet: an edit there that writes the whole preset back may drop the knob. HX Stomp only.

### <img src="docs/assets/icons/nam.svg" width="28" height="28" align="top" alt=""> NAM A2 Lite

- [Neural Amp Modeler](https://www.neuralampmodeler.com) captures on the HX Stomp's own DSP, from [hx-stomp-nam-lite](https://github.com/nocaseguy/hx-stomp-nam-lite). The setup page converts your `.nam` files.

<div align="center">

<a href="https://wisemandenny.github.io/hxtra/web/features.html"><img src="docs/assets/feature-guide.svg" alt="Read the feature guide" width="45%"></a>

</div>

## Engineering

<table>
<tr>
<td width="50%" valign="top">

### <img src="docs/assets/icons/dev-module.svg" width="28" height="28" align="top" alt=""> Feature modules
Each feature is one Python module in `tools/features/` with its Cortex-M4 code in `src/m4/`, and the build automatically finds it.

&nbsp;

</td>
<td width="50%" valign="top">

### <img src="docs/assets/icons/dev-hooks.svg" width="28" height="28" align="top" alt=""> Hook layer
Features reach the firmware only through hooks that the patcher, `tools/patch_menu.py`, lets them share, and every write checks the stock bytes first, so a clash fails the build, not the unit.

&nbsp;

</td>
</tr>
<tr>
<td valign="top">

### <img src="docs/assets/icons/dev-settings.svg" width="28" height="28" align="top" alt=""> Virtual global settings
The patcher makes up its own setting IDs and packs their values into unused records the HX Stomp already saves, increasing the capacity from 10 settings to 46.

&nbsp;

</td>
<td valign="top">

### <img src="docs/assets/icons/dev-pipeline.svg" width="28" height="28" align="top" alt=""> From Python to HX Stomp
`tools/m4asm.py` assembles each feature's code with `clang`, the patcher places it in free space in the firmware and points the hooked stock calls at it, and `tools/hxf.py` packs the result into a new `.hxf`.

&nbsp;

</td>
</tr>
<tr>
<td valign="top">

### <img src="docs/assets/icons/dev-tested.svg" width="28" height="28" align="top" alt=""> Emulated first
Every feature's M4 code runs on an emulated Cortex-M4 ([unicorn](https://www.unicorn-engine.org), `tests/m4emu.py`) before it runs on a unit, and a pinned MD5 of the whole build catches any byte that changes by accident.

&nbsp;

</td>
<td valign="top">

### <img src="docs/assets/icons/dev-mirror.svg" width="28" height="28" align="top" alt=""> Screen mirror and demo videos
A developer build streams the HX Stomp's screen over USB, and `tools/hx_mirror.py` records it with every control event and renders the demo videos on the [feature tour](https://wisemandenny.github.io/hxtra/web/features.html).

&nbsp;

</td>
</tr>
</table>

<div align="center">

<a href="docs/architecture.md"><img src="docs/assets/engineering-guide.svg" alt="Read the engineering guide" width="51%"></a>

</div>

## Why use AI?

<table>
<tr>
<td width="50%" valign="top">

### 100% reverse engineered
The HX Stomp has no SDK, no documentation, no source code and no debug symbols. Everything HXtra changes had to be found first by reading raw disassembly of a stripped binary that runs on two processors: the Cortex-M4 that runs the screen and footswitches, and the SHARC DSP that processes the audio.

&nbsp;

</td>
<td valign="top">

### AI only writes code
One person chose every feature and decided how each should look, feel and behave, and shelved ideas that were unsafe or not worth the risk. I loaded every test build onto my own HX Stomp, played through it and watched the screen, which is where most bugs were caught, and tuned animation speeds, colours and the click's volume by eye and ear. All AI did is write the code.

&nbsp;

</td>
</tr>
</table>

## FAQ

<table>
<tr>
<td width="50%" valign="top">

### <img src="docs/assets/icons/faq-stock.svg" width="28" height="28" align="top" alt=""> How do I go back to stock firmware?
[See the recovery guide on the setup page](https://wisemandenny.github.io/hxtra/web/#recovery)

&nbsp;

### <img src="docs/assets/icons/faq-xl.svg" width="28" height="28" align="top" alt=""> Does HXtra run on the HX Stomp XL?
*Yes, with fewer features and much less testing than on the HX Stomp.*

- Pick HX Stomp XL in the setup page's first step and give it your own HX Stomp XL 3.80.0 firmware file. The page builds every feature the HX Stomp XL has, with 2 NAM A2 Lite blocks; Real block names is the one choice.
- **On the HX Stomp XL**: NAM A2 Lite, BPM Display, Breathing Line, DSP Usage Display, the gain reduction meter (without its GR Meter section), Label Color, Foot Switch Long Press and Virtual Footswitches, More Snapshots (1–4 and 5–8), Lit Snapshot Switches, Preset Mode LED Color, Real Block Names, TAP LED Color, Tap Command, the tuner settings, Volume Off, USB & Send Routing (Path A Out alone), the Metronome, FX Loop Noise Gate and Noise Gate Input Sidechain.
- **HX Stomp only**: EXP Display, I/O Meters, Footswitch View, the Looper settings, More Blocks, the MIDI and Phones blocks, Hold Sustain, DI Blend and Distortion Mix.
- **Less tested**: HX Stomp XL builds have had far fewer hours on a real unit. They're checked by automated tests and by the test runs HX Stomp XL owners report on [#272](https://github.com/wisemandenny/hxtra/issues/272). Its open issues are under [Known issues](#known-issues).

&nbsp;

</td>
<td width="50%" valign="top">

### <img src="docs/assets/icons/faq-presets.svg" width="28" height="28" align="top" alt=""> Will this break my presets?
- **No.** Presets made on stock firmware open in HXtra.
- A preset saved with snapshots 4–9 still loads on stock firmware, as snapshots 1–3, and on an HXtra build with six snapshots, as 1–6.
- A preset that uses a block your build leaves out, such as the Metronome or a Noise Gate with Input Sidechain On, opens with no blocks on that build and on stock firmware. Don't save it there: it is still stored as it was, and opens again on a build with that feature.
- A preset with 3 NAM blocks, saved on a build with 3 NAM slots, plays only 2 of them on a build with 2, the setup page's most: the third passes its input through, as any NAM block beyond a build's slots does. A build with `HX_NAM_SLOTS=3` ([build it yourself](docs/building.md)) plays all three again.
- A preset with more than 8 blocks opens with no blocks on stock firmware and on older HXtra releases, and a serial or tail one plays as parallel there. HX Edit's exports and backups of these presets haven't been checked.
- HX Edit opens, exports and imports HXtra presets, but its exports (`.hlx`) and backups (`.hxb`) hold snapshots 1–3 only.
- A preset saved with a Distortion Mix distortion in it probably opens with no blocks on a build without Distortion Mix and on stock firmware (not tested yet). Don't save it there: it is still stored as it was, and opens again on a build with Distortion Mix.
- HX Edit drops the Metronome block: its exports hold the block with no values, and importing one leaves that slot empty. Add the Metronome again after an import.
- Presets made with an older release of [hx-stomp-nam-lite](https://github.com/nocaseguy/hx-stomp-nam-lite) won't load their NAM blocks in HXtra, so add NAM to those presets again. Presets from its current release open as they are.

&nbsp;

</td>
</tr>
<tr>
<td valign="top">

### <img src="docs/assets/icons/faq-dsp.svg" width="28" height="28" align="top" alt=""> Does HXtra use up extra DSP?
HXtra itself doesn't: it runs on the processor that drives the screen and footswitches. A few features put code on the DSP and use a little:

- **Compressor Gain Reduction Meter**, on the compressors that have it
- **Metronome**, while the block is in a preset
- **Hold Sustain**, while the block is in a preset
- **DI Blend**, a little all the time, and a little more while the knob is not Off
- **Distortion Mix**, 1% on each mono distortion block, when ticked on the setup page, and a little for the Auto-Gain setting
- **FX Loop Noise Gate**, on each FX Loop and Return block
- **Noise Gate Input Sidechain**, on each Noise Gate block
- **USB & Send Routing**, to move path A's output, and to trim USB 3/4's playback on the Send jacks while USB In 3/4 Trim is not at 0 dB
- **MIDI Block**, while the block is in a preset
- **Phones Block**, while the block is in a preset, and on the phones' two gains and the Input blocks' outputs while Phones Monitor is HP Block, Dry or Input
- **NAM A2 Lite** blocks, like any amp block

If you hear crackling, leave those out on the setup page.

&nbsp;

</td>
<td valign="top">

### <img src="docs/assets/icons/faq-choose.svg" width="28" height="28" align="top" alt=""> Can I choose which features I get?
Partly. On the setup page you pick the **DSP features**: how many NAM A2 Lite blocks (2, 1 or none), the gain reduction meter, the Metronome, the FX Loop gate, USB & Send Routing, Input Sidechain, the MIDI and Phones blocks (one box), Hold Sustain, DI Blend and Distortion Mix. They share the HX Stomp's spare DSP memory, so the page shows what's left as you tick, and fewer NAM blocks leave room for more of the others. Real block names is a box too. Every other feature is always in; to leave one of those out, [build it yourself](docs/building.md).

&nbsp;

</td>
</tr>
<tr>
<td valign="top">

### <img src="docs/assets/icons/faq-platforms.svg" width="28" height="28" align="top" alt=""> Which operating systems are supported?
*Only macOS and Windows are fully supported.*

- The setup page builds HXtra on Windows, macOS and Linux, in any modern browser.
- Its Run from RAM step needs Chrome or Edge.
- Installing uses Line 6 Updater, which runs on Windows and macOS.
- Building from the command line needs clang to assemble the features' code: Apple's Command Line Tools on a Mac, or clang on Linux and WSL (`apt install clang`). Both give the same build, MD5 included.

&nbsp;

</td>
<td valign="top">

### <img src="docs/assets/icons/faq-legal.svg" width="28" height="28" align="top" alt=""> Is this legal?
*This isn't legal advice, and where you live matters.*

- **No locks are broken.** The firmware isn't encrypted or signed, so HXtra doesn't violate copy protection. That is what anti-circumvention laws such as the US DMCA (§1201) forbid.
- **Reverse engineering for compatible software is protected** in the US (*Sega v. Accolade*), the EU (Software Directive, Articles 5(3) and 6), the UK (CDPA ss. 50B and 50BA) and Canada (Copyright Act s. 30.61).
- **This repo does not contain Line 6 IP** The patcher holds only addresses, table layouts and a few short runs of stock bytes it checks before writing. You bring your own copy of the official firmware, and the build changes it on your computer.
- **Changing the firmware on your own unit** is private use. US law lets the owner of a program's copy adapt it to run it on their machine (17 U.S.C. §117), other countries are less clear, and Line 6's license terms may forbid it: that is a contract matter between you and Line 6.
- **Don't share the built `.hxf`.** It is Line 6's firmware with changes, and passing it on would infringe their copyright.
- No NAM captures are included either; you bring your own.

&nbsp;

</td>
</tr>
</table>

## Known issues

- With the breathing line on, the BPM beat dot sometimes draws half lit.
- Tapping the tempo doesn't yet move the Metronome's beat onto your taps.
- With HX Edit connected, snapshots 4–9 can chop any block that differs from snapshots 1–3, which sounds like a buzz on a reverb. Each time HX Edit reads the preset, the HX Stomp briefly switches to 1–3 and back. Quit HX Edit completely (closing its window isn't enough) before playing on snapshots 4–9.
- A preset made before 1.2 (on stock firmware or an earlier HXtra) that is close to the DSP limit may open empty. With FX Loop Noise Gate in your build, each FX Loop and Return block counts 0.2% more (0.4% stereo); with Input Sidechain, each Noise Gate block counts 0.1% more (0.2% stereo). With Distortion Mix, each mono distortion block counts 1% more. To fix it, remove a block from the preset on stock firmware, or untick those features on the setup page.
- After loading a preset that's over the DSP limit (it loads empty), Path A Out acts as Main L/R until you change Path A Out (turn it away and back).
- HX Stomp XL: opening the Command Center sometimes leaves the Home screen's preset number, name and snapshot icon showing under it ([#385](https://github.com/wisemandenny/hxtra/issues/385)).
- HX Stomp XL: the Breathing Line stops moving while the TAP tempo pop-up or a header notice is up ([#387](https://github.com/wisemandenny/hxtra/issues/387)).
- HX Stomp XL, Preset mode: as you switch presets, a footswitch's LED and tile can flash the wrong colour for a moment ([#403](https://github.com/wisemandenny/hxtra/issues/403)), and a preset's tile sometimes shows its colour with no name on it ([#404](https://github.com/wisemandenny/hxtra/issues/404)).

Found something else? [Open an issue](https://github.com/wisemandenny/hxtra/issues/new/choose).

## Acknowledgements

- **[Derek Bui (nocaseguy)](https://github.com/nocaseguy)**, for [hx-stomp-nam-lite](https://github.com/nocaseguy/hx-stomp-nam-lite), the foundation HXtra is forked from. It brought the SHARC assembler and simulator, the NAM A2 Lite kernel, the firmware container tools, the RAM loader and the setup page, and it showed that the HX Stomp's firmware can be changed safely.
- **[ghidra-sharc](https://github.com/roblg/ghidra-sharc)**, whose SHARC opcode tables the assembler adapts.
- **[Neural Amp Modeler](https://github.com/sdatkinson/neural-amp-modeler)**, by Steven Atkinson.
- **[Jason Shimmy](https://jasonshimmy.com/)**, for [HelixHelp](https://helixhelp.com/), whose model list gives Real block names the gear each model is based on.

## License

HXtra is [GPL-3.0-or-later](LICENSE). Third-party notices are in [NOTICE](NOTICE). Line 6, Helix, HX Stomp, HX Effects and HX Edit are trademarks of Yamaha Guitar Group, Inc. HXtra is not affiliated with, endorsed by or supported by Line 6 or Yamaha Guitar Group.

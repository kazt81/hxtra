# HXtra features

Every feature, where to find it on the HX Stomp, every setting and a demo of each is on the **[features page](https://wisemandenny.github.io/hxtra/web/features.html)**. Its source is [`web/features.html`](../web/features.html), and its sections keep this guide's old anchors, e.g. [`#long-press`](https://wisemandenny.github.io/hxtra/web/features.html#long-press).

## HX Stomp XL

The HX Stomp XL build has fewer features than the HX Stomp build.

- **Not on the HX Stomp XL**: EXP Display, I/O Meters, FS Mode Cycle, Footswitch View, MIDI Block, Phones Block, More Blocks, Distortion Mix, Hold Sustain and DI Blend.
- **HX Stomp only, in features both have**: the GR Meter section (Segment Size, Show dB), Snapshot BankSel and the preset list's 4–6, holds that run PresetUp … GlobalEQ themselves, and MIDI CC 20 … 24 toggling the virtual footswitches' blocks.
- The setup page builds every other feature on the features page for the HX Stomp XL, with 2 NAM A2 Lite blocks; Real Block Names is the one choice.

## Details not yet on the features page

These details were in the README's feature list and are kept here until the features page carries them.

### Breathing Line

- Size's S … XL add 1 … 4 pixels to the stock line; these sizes differ from the gain reduction meter's.

### Compressor Gain Reduction Meter

- On the HX Stomp XL's Play view, Middle sits on the line between the preset name and the tiles, and L and XL draw at M's size there, as the gap holds no more. The Edit view keeps every size.

### Virtual Footswitches

- With FS6 … FS10 Function on Stomp, the default, each MIDI CC 20 … 24 message toggles the blocks: they no longer turn on at 64 … 127 and off at 0 … 63. A controller that sends 127 on press and 0 on release presses twice, so set it to send one message per press (a latching or toggle mode).
- That toggling is HX Stomp only: on the HX Stomp XL, MIDI CC 20 … 24 still turn the blocks on and off by the value.

### Foot Switch Long Press

- On the HX Stomp XL, FS1 … FS8 Hold choose from Off, Tuner, FS4, FS5 and FS9 … FS13.

### More Snapshots

- With the snapshot CC send on in Global Settings, selecting a snapshot sends MIDI CC 69 out with the same values, so other gear can tell 4–6 from 1–3 (on the HX Stomp XL, 5–8 send 4–7). A save sends none. A preset saved on snapshot 4–6 (5–8 on the HX Stomp XL) sends its CC 69 when it loads; on 1–3 it sends none, as stock does.
- On the HX Stomp XL, a preset saved in 5–8 with an earlier HXtra opens in 1–4 until you save it again.
- Snapshot BankSel, new 4–6 starting as copies of 1–3, and the preset list's 4–6 are HX Stomp only.

### Metronome

- On the HX Stomp XL, the Metronome is checked offline, not yet on a unit.

### Footswitch View

- Leaving the Footswitches screen any other way than with VIEW (the tuner, the Menu) turns it off, so you come back to Play.

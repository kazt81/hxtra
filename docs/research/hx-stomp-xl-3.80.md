# HX Stomp XL 3.80.0 measurements

**Status: verified offline from the stock 3.80.0 images.** Stock image MD5s: HX Stomp `a2cd8f4ae56f49415380270ebc484bf1`; HX Stomp XL `329e3a26d60d3de1988b6785fa833ee1`.

## Entry payloads

Payload sizes are read from each stock `.hxf`'s L6IA entries (`tools/hxf_ram.py load`) [verified offline]. The sector starts and capacities are the existing HX Stomp map used by `tools/hxf_ram.py`; whether the XL uses the same map remains unverified. Payload capacity excludes the 512-byte entry sub-header sector.

| Entry | XL payload bytes | Stomp payload bytes | Partition start (sector) | Partition sectors |      Payload capacity (bytes) |
| ----: | ---------------: | ------------------: | -----------------------: | ----------------: | ----------------------------: |
|     0 |          911,756 |             895,120 |                    `0x0` |            32,769 |                    16,777,216 |
|     1 |          181,516 |             181,516 |                 `0x8001` |             2,049 |                     1,048,576 |
|     2 |          490,648 |             490,648 |                 `0x8802` |             1,025 |                       524,288 |
|     3 |          830,900 |             830,900 |                 `0x8c03` |             2,057 |                     1,052,672 |
|     4 |       12,575,736 |          12,575,736 |                 `0x940c` |            31,737 |                    16,248,832 |
|     5 |           17,108 |              17,108 |                `0x11005` |             1,025 |                       524,288 |
|     6 |           26,372 |              26,372 |                `0x11406` |            32,769 |                    16,777,216 |
|     7 |           52,032 |              52,032 |                `0x19407` |             2,049 |                     1,048,576 |
|     8 |        4,822,676 |           4,822,676 |                `0x19c08` |         1,071,947 |                   548,836,352 |
|     9 |              132 |                 132 |               `0x11f753` |             4,611 |                     2,360,320 |
|    10 |              764 |                 764 |               `0x120956` |               161 |                        81,920 |
|    11 |            4,080 |               4,020 |               `0x1209f7` |               161 |                        81,920 |
|    12 |          444,196 |             350,028 |               `0x120a98` |           526,914 |                   269,779,456 |
|    13 |        1,046,388 |             952,612 |               `0x1a14da` |           529,276 |                   270,988,800 |
|    14 |       54,264,320 |          54,264,320 |               `0x222856` |         remainder | not bounded by the static map |

Entries 1–10 and 14 have equal HX Stomp and HX Stomp XL payload sizes. Entries 0, 11, 12 and 13 differ. Entry 14 is the final partition in the loader's map; its end depends on the physical eMMC size.

The physical XL eMMC sector count was not queried: the XL was in normal application mode, not the RAM loader's info mode. The listed partition values are not a live capacity or partition-table read from the XL.

## Preset DSP limit

The HX Stomp stock app's limit function at `0x28e01e88` and an identical XL function at `0x28e07fa8` were located by instruction signature [verified offline]. Unicorn calls return `[1, 1, 0]` for totals `[8999, 9000, 9001]` on both functions. The XL function's connection to preset admission has not yet been verified; the shared 9,000-unit (90%) preset limit remains a hypothesis.

- **Fixed cost 1500, as on the HX Stomp** [verified offline]: the XL preset total `0x28e00440(preset)` (its one caller `0x28e00aa0`) is the HX Stomp's `0x28dfa31c` instruction for instruction ([m4/dsp-cost.md](m4/dsp-cost.md)). It starts from `movw r3, #0x5dc` (1500) at `0x28e00454` (HX Stomp `0x28dfa330`), the else arm of the `itet mi` at `0x28e0044e`, or adds 1500 to `+0xb34` when bit 0 of `+0xb14` is set, adds each in-use block's cost and stores the sum at `preset + 0xa88` (`0x28e004f8`).

## The main view (Play)

The XL has no separate Home and top views: one main view, `0x2812b5e8`, holds the footswitch tiles and the preset number, name and snapshot icon [verified offline: its paint `0x28dcc98c`, registered as `0x28dcc98d` at literal `0x28d99a44`].

- **Widgets** (offsets from `0x2812b5e8`): footswitch tile images at `+0x60`, six `0x24` apart; tile texts at `+0x228`, `+0x4a0` and `+0x718`, six each, `0x30` apart; preset number `+0xa70`, preset name `+0xacc`, snapshot icon `+0x14`, picture `+0xb90`.
- **Tile build** `0x28dcb6ec(view, tile, preset)` [verified offline]: draws one tile, selected when `preset` is the current one (`0x28df62a8()`): its image first (`0x196` or `0x221` selected, `0x1ae` or `0x152` not), then its three texts. The layout `0x28dcc4b4` calls it for each Preset tile (`0x28dcc54e`) with `(current & ~3) + place`, the place from the byte table `0x28e411ec` (`ff 02 03 ff 00 01`: PRST, C, D on top, PRST, A, B below), or `bank * 4 + place` while a bank is pending (footswitch object `0x28128e90` `+0x41`, bank at `+0x40`).
- **Widget calls draw at once** [verified offline]: set_image (`0x28e2ade0` → `0x10001d14`) blits the image into the surface as it sets it, and set_text (`0x28e2adc8` → `0x100021dc`) renders and blits the text every time, changed or not; set text colour (`0x28e2ae78`) and set visible (`0x28e2ae88`) do nothing when the value is unchanged. Nothing redraws in z-order, so an image set after a tile's texts covers them until the texts are set again; the stock build skips set_image when a tile already has its unselected image (`0x28dcb7aa`). Preset LED Color's paint handler covered a tile's name this way (#404).
- **`+3`, tiles hidden**: the paint skips every tile's erase and draw while the byte at `+3` is non-zero, and always draws the number, name, icon and picture. Stock writes it only in "hide Play" `0x28dcc8e4` (sets 1) and HOME_SHOW `0x28dcc964` (clears it), both under the widget lock `0x28e2ad40` and both followed by the screen clear `0x28dbb67c`. Every reader tests zero or non-zero. With `+3` set, the Play layout `0x28dcc6d4` also skips the tile layout (`0x28dca3c8`, `0x28dcc4b4`).
- **CUR_VIEW** `0x28128558`, the view index [verified offline]: the view table `0x28e2b4b0` holds 8-byte {cell, name} entries: 0 gEditViewID, 1 gModelListViewID, 2 gGlobalViewID, 3 gSaveViewID, 4 gTunerViewID, 5 gGlobalEQViewID, 6 gAlertViewID, 7 gPresetListViewID, 8 gPerformanceViewID (cell `0x2812c21c`, whose node is the main view's paint), 9 gPedalEditViewID (`0x2812b5e4`), 10 gPedalEditSelectViewID (`0x2812b2d8`), 11 gCommandCenterViewID (`0x28125f7c`, registered at `0x28d99908`, paint `0x28dc0fc1`). set_view(n) `0x28d98eec` stores n at `0x2812cbcf` and raises request bit 0x1. The view dispatcher's view step (`0x28d96be4..0x28d96c2e`) sets CUR_VIEW, hides the old view's node with `0x28dbb784(old, 0, 0)` and shows the new one; it calls no view's hide and clears no screen. Before panels 2, 9 and 10 the dispatcher hides the view under them: `0x2812b5e8` (`0x28dcc8e4`) for 8, `0x2812b2dc` (`0x28dd0118`) for 9, `0x2812aa88` (`0x28dcf86c`) for 10. CUR_PANEL is `0x28128550` ([features/breathing-line.md](features/breathing-line.md)).
- **Repaint lists**: `REDRAW(a, b)` `0x28dbb630` sets the flags `0x281f5778` (a) and `0x281f576c` (b). The paint task `0x28dbb0e4` walks list `0x281f5d7c` for a and `0x281f55d0` for b. The main view registers through `0x28dbb6bc` (`0x28d9983e`), so it is on a's list: Play repaints with `REDRAW(1, 0)`, as stock's label update ends (`0x28dcc8dc`). On the HX Stomp, Home was on the second list. Views registered through `0x28dbb7e4` are on b's.
- **The snapshot icon** [verified offline: disassembly; the built layouts run in unicorn by `tests/test_more_snapshots_xl.py`] (#479, 2026-12-22): `0x28dca8f0(view, index)` sets the icon (`+0x14`) to `Icon_Snapshot1..4` (images 416, 113, 271, 436) or, with setting `0x49` set, their `Red` forms. Play's handler calls it with `CUR` at its layouts (`0x28dcc6f8`, `0x28dcc88e`, `0x28dcc958`) and, at `0x28dcc7e0`, with the index of select's snapshot event `{2, 0x0d, index}`, the event MIDI sends out as CC 69. Pedal Edit Select's (view 10) camera `0x28dcf39c(view, index)` (widget `+0x1cc`) takes the same event at `0x28dd64ec`. Both begin `cmp r4, #3; bhi`, so an index above 3 set no image. More Snapshots' CC 69 out posts 4..7 for 5..8, so the icon kept its last 1–4 digit while bank B played. More Snapshots now writes `and.w r4, r4, #3` at `0x28dca904` and `0x28dcf3bc`; the image set, already routed through the tile substitution, shows the bank's 5–8 picture.
- **Beat task** `0x28d9ed30`: the clock time at `0x281ce1b0`, the last turn (µs) at `0x281ce1b4`, and the period (ms) at `0x281cdd84` (HX Stomp `0x281cd070`, `0x281cd074`, `0x281ccc44`), the same code as the HX Stomp's `0x28d9bdfc` ([m4/tempo-and-leds.md](m4/tempo-and-leds.md)).

## The Menu over Play

- **PAGE in the Menu** [verified offline: disassembly; `tests/test_page_mode_xl.py`] (#477, 2026-12-22): the Menu (PAGE ◀ + PAGE ▶) is panel 2 drawn over Play, and the view byte stays 8 while it is open ([features/breathing-line.md](features/breathing-line.md)). `xl_page_event` (`src/m4/page_mode_xl.s`, chained before the UI event post `0x28dbb958`) stepped the footswitch mode on a PAGE click whenever view 8 was current, so each PAGE press that turned a Menu page also stepped the mode under it. It now also requires the panel byte `0x28128550` to be 0 (the stock test `0x28d98cf8(0)`), and drops a press armed before a panel opened, as it does one armed before Play was left.

## Command Center

[verified offline] The XL's Command Center has the HX Stomp's layout with 16 slots instead of 13 ([m4/command-center.md](m4/command-center.md)).

- The object is `0x28125340`, from `0x28d98c24()` (HX Stomp `0x281252b8`, `0x28d96094`).
- **Opening it** [verified offline]: set_view(11), then set_panel(13) (`0x28dd0986`/`0x28dd0992`, `0x28dd3ff8`/`0x28dd3ffc`); set_panel(n) `0x28d98f4c` stores n at `0x2812cbce` and raises request bit 0x2. Panel 13's cell is `0x2812533c` in the panel table `0x28e2b474`. The view step hides the Performance view's node, so Play does not paint under the Command Center. Nothing in the Command Center view's code calls the screen clear `0x28dbb67c`. Its show (`0x28dc10d6`) draws its own background instead, a 320 x 240 black rectangle, its top line, its divider and three images, through the buffer getter `0x28dbb600`, which does not wait for the paint task's copy into that buffer. A copy still running put the previous screen back over it: the #385 leftovers [verified offline; fix and frame in [features/draw-wait.md](features/draw-wait.md)].
- Slots: 0..5 Instant 1..6, 6..13 FS1..FS8 (slot = footswitch index + 6), 14..15 EXP 1..2. The Command knob's choice counts per slot (`0x28e42d18`, a word each) are 6, 10 and 2.
- Slot s's type is the byte at `cc + 0x74 + s` (getter `0x28dec634`). Its parameters are 7 bytes at `cc + 0x84 + 7s` (getter `0x28dec71c`; the HX Stomp's `+0x81` moves by the three extra type bytes).
- The 22 types' short names are at `0x28e42d58` (8 bytes each, the HX Stomp's list) and their parameter counts at `0x28e42e08`. The snapshot command's "SNAP 1".."SNAP 4" strings are at `0x28e40b78`.
- **MIDI CC controller kind 0xb**: the XL's MIDI CC receive passes kind `0xb` to the controller set `0x28de40d0` (`movs r1, #0xb` at `0x28d9e842`). The HX Stomp's passes 8 to `0x28dde408` (`0x28d9b90e`). `src/m4/long_press_xl.s` fires its virtual footswitches with 11.

## HX Stomp-only parts of ported features

- **MIDI CC 20..24 as presses of the virtual footswitches** [verified offline: XL `HX_LONG_PRESS` build byte-identical with next's, 2026-12-18]: `lp_midi_cc` owns the HX Stomp's MIDI receive call `0x28d9b91a`, and `tools/features/long_press.py`'s `apply()` returns `apply_xl(p)` before that hook, so `src/m4/long_press_xl.s` has none. On the XL a CC 20..24 message still turns its virtual footswitch's blocks on (64..127) or off (0..63), as stock does, and runs no FS Function ([features/long-press.md](features/long-press.md)).

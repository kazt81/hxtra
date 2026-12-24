# Edit Keep (`tools/features/edit_keep.py`, `src/m4/edit_keep.s`) [verified on unit from RAM, 2026-12-21; in every HX Stomp build, no setting]

The knobs HXtra adds to stock models keep their values when HX Edit writes the whole preset (issue #447). Status tags as in [conventions.md](../conventions.md).

## What is lost, and where

- HX Edit 3.82 writes the edit buffer whole (editor command `0x15`) when a drag makes another block change places; a drag to a free slot is a move, `0x2b` ([m4/usb-editor.md](../m4/usb-editor.md)). The preset it sends is its own copy, in which a block has only the knobs HX Edit's model list gives it: FX Loop L comes as Send, Return, Mix and Trails, the Noise Gate as Threshold, Decay and Level.
- `0x28e0cc80(model, &{kind, path}, record)` applies one block's record ([m4/presets.md](../m4/presets.md)). An effect's record (type 6, the branch at `0x28e0cec8`) [verified offline, disassembly]: the model's preset ID a u32 at `+6`, the values' count at `+0x10` (the preset's key 2), the first list's count at `+0x11` (key 3), and the values from `+0x12`, 5 bytes each, `{u8 type, u32 value}`. Its loop (`0x28e0cf7e`..`0x28e0cfc2`) sends value i as index i of the first list while i is under the first list's count, and as index i less that count of the second list after it (`0x28e08454`, with the request `{-2, index, u8 list}`). Nothing is sent for an index the record does not have: the block keeps the default it was made with.
- The added knobs sit at the end of the first list: FX Loop L's values are Send, Return, Mix, Gate, Thresh, Decay, then Trails in the second list (counts 7 and 6; HX Edit's 4 and 3); the Noise Gate's are Threshold, Decay, Level, Input SC (4 and 4; HX Edit's 3 and 3).

## The fix

- `ek_arm`, before `0x15`'s rebuild of the preset (the call of `0x28df2038` at `0x28df03bc`, in the parse `0x28df03a8`): for each block position of the two rows (1..8 and 11..18) it notes the model's preset ID (`0x28e0fe94`, at info `+1`) and the first list's values, read one by one with `0x28e11338` (the read the MIDI block uses) until a read fails. `ek_disarm` after that call.
- `ek_apply`, before `0x28e0cc80`, while armed: a type-6 record whose first list is shorter than the one noted for the same model gets the noted values from its own count on put in, its second list moved up, and both counts raised, so the stock loop sends them as it sends the rest.
- Each noted block serves one record: the one whose values equal the record's as far as the record's first list goes (a block that only changed places). A record no note holds is left alone, so a block never takes another's values, and the record ends up with exactly the noted first list wherever the added knobs sit in it.
- A note holds at most 24 values of a first list (`FIRST`): an added knob past them keeps its default. A record grows to at most 48 values (`MOST`) inside its 0x122-byte slot, else it is left alone.

On the unit (`HX_EDIT_KEEP=1 HX_FX_GATE=1 HX_GATE_SC=1`, in a test build that also counts the editor commands at the editor's dispatch, to see what HX Edit sent; the edit buffer read with `hx_ctl.py` after HX Edit was closed):

| edit buffer | drag in HX Edit | sent | after |
|---|---|---|---|
| FX Loop L (Gate On, −37 dB, 300 ms), Noise Gate (Input SC On) | FX Loop L past the Noise Gate | `0x15` | every value kept (without Edit Keep: Gate Off, −48 dB, 100 ms, Input SC Off) |
| Noise Gate (−41 dB, SC On), Noise Gate (−20 dB, SC Off), FX Loop L (Gate On) | the first Noise Gate past the second | `0x15` | the two gates in the new order, each with its own Input SC; the FX Loop's gate kept |

## Limits and what is open

- A whole preset from HX Edit that is not the edit buffer's own (a `.hlx` file imported, a preset pasted) matches no note, so its added knobs get their defaults, as without Edit Keep. Loading a preset of the unit from HX Edit is `0x14`, not `0x15`, and is not touched.
- A knob a feature adds elsewhere than at the end of the first list keeps its default: HX Edit's record is then no prefix of the note, so no note matches it. `tests/test_edit_keep.py` checks that the FX Loop gate's, Input SC's and GR's knobs are last in their models' first lists [verified offline]. Distortion Mix puts its knobs before Bronze Master's and Killer Z's hidden knob: those two get the unit's values back only if HX Edit's record stops before the hidden knob, else their defaults [hypothesis].
- It acts on any model, and was tried on two. `ek_apply` compares preset IDs only: any type-6 record whose first list is shorter than the one noted for its model gets values put in, whatever feature (or none) made the lists differ. On the unit it was run with the FX Loop gate and Input Sidechain. Not checked: a `0x15` write of a preset of stock blocks only (an amp with its cab, a looper, an IR, a distortion) on this build and a stock one, to see that no stock model's record is ever shorter than the block's own list; the stock loop drops the whole preset when a write of a value is refused ([m4/split-routing.md](../m4/split-routing.md)).
- Two blocks of one model keep their own added values through a trade of places only while the values HX Edit sends back for them differ and are bit for bit the unit's. With the same stock values in both (two Noise Gates alike but for Input SC), the first such block serves the first record, so the added values stay in the old order; with one float of a block changed on HX Edit's side (it clamps values to its own ranges, [HX_EDIT_DROPS_NAM.md](../HX_EDIT_DROPS_NAM.md)), no note matches and that block's added knobs get their defaults [verified offline: the module in unicorn].
- Whether the DSP takes the values was not listened to: the stock loop sends them like any other, and they read back from the block.
- The HX Stomp XL is not looked up. `tests/test_edit_keep.py` runs the module in unicorn.
- **The stock functions it calls** are written once, in `tools/features/edit_keep.py` `CALLED`, which gives `edit_keep.s` their addresses as `keep.inc` and asserts each one's first bytes before the build writes anything: the block model's context `0x28d92a98` (`7cf0 74b8`, a `b.w 0x28e0eb84`), the block's info `0x28e0fe94`, the parameter read `0x28e11338` (`2de9 f043 85b0`) and the ROM's memset through its veneer `0x28e24b78` (`5ff8 00f0 2913 0010`) [verified offline against the stock file, `tests/test_edit_keep.py`].

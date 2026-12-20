# FS Mode Cycle

FS Mode> / <FS Mode and MIDI CC 71's values 4 and 5 step only through the footswitch modes the setting leaves in; PAGE◀ / PAGE▶ and every write of a given mode stay stock (`HX_FS_MODE_CYCLE`, `tools/features/fs_mode_cycle.py`, `src/m4/fs_mode_cycle.s`; issue #313). M4 only. HX Stomp only: the HX Stomp XL has its own PAGE cycle (`page_mode_xl.s`) and its own addresses, and its FS Mode> and CC 71 code has not been read.

## The setting

- **FS Mode Cycle** [verified on unit]: virtual `0xd1`, container 115 bits 10..13, beside gr's bits 4..9 (`tools/setting_ids.py`). `0xd1` held the removed DSP Display, whose field (container 107 bits 0..3) stays on a line with no ID; no unit stores a virtual ID, so the old value does not come back here. No field has held those bits, so a unit that stored container 115 before reads 0, stock. The value is the mask of the modes left out (bit 0 Stomp, 1 Scroll, 2 Preset, 3 Snapshot), 0..14; 15 (all four out) is not offered. A virtual setting's stored value is the index of the shown name (the engine indexes the names by it), so the names are in mask order: StScPrSn (0), --ScPrSn (1), St--PrSn (2), … St------ (14). Decided (2026-12-08): mask order, after turning the knob on the unit; a count order (four in, then three, two, one) would need an index-to-mask table.
- **Where** [verified on unit with every feature; the page without Foot Switch Long Press offline]: Global Settings > Footswitches, ORDER 150, after Foot Switch Long Press, Looper and More Snapshots, so their slots stay. With every feature it is page 6, slot 3; without Foot Switch Long Press, page 3. The label reads "FS Mode / Cycle". It takes no DSP, so no setup-page checkbox (`WEB` left at its default).

## The mode and its writers

Setting 21 (`0x15`) is the footswitch mode: 0 Stomp, 1 Scroll, 2 Preset, 3 Snapshot. Its writes go through the settings setter `0x28e1f8f4(context, 0x15, {2, mode}, how)` [verified offline, by disassembly]:

| Writer | Call | What it writes |
|--|--|--|
| PAGE▶ / PAGE◀ (the Home key listener `0x28dc8618`, on release) | `0x28dc86a4` / `0x28dc86d4` | mode + 1 (3 → 0) / mode − 1 (0 → 3) |
| FS Mode> / <FS Mode (FS3..FS5 Function, and Foot Switch Long Press's FS6..FS10 Function and Hold value FS Mode>, which enters the dispatch's FS Mode> case through `stock_case`) | `0x28dd1722`, shared | mode + 1 (3 → 0) / mode − 1 (0 → 3) |
| MIDI CC 71 = 4 / 5 | `0x28d9b21c`, shared | mode + 1 (3 → 0) / mode − 1 (0 → 3) |
| MIDI CC 71 = 0..3 | `0x28d9b664` | that mode |
| Preset mode forced (Bank Up / Bank Dn among them) | `0x28dd1596`, `0x28dd1698`, `0x28dd1a90` | Preset |
| The mode put back afterwards | `0x28dd17d4`, `0x28d94402` | the mode saved before |
| Reset | `0x28dcf37c` | a given mode |

These are the setter calls found that pass `0x15` as an immediate. 34 other setter calls pass the ID in a register and have not been read one by one [hypothesis: none of them steps the mode].

- **The menu chord** never reaches the Home key listener: the boot listener `0x28d95b94` takes its releases [verified offline].
- **FS4 and FS5** reach the press dispatch in every mode (`0x28dd1a16..0x28dd1a20`; in Preset and Snapshot mode codes 15 and 16 go to `0x28dd1b92`), so FS Mode> on FS4 or FS5 steps in every mode. FS1..FS3 take the preset or snapshot path in those two modes [verified offline].
- **The setter skips its notify** when it writes the value already stored, `[0x28128a6d]` is non-zero (set to 1 at boot, `0x28d96fbe`) and `how` is not 5 (`0x28e1f978`) [verified offline; on the unit, a step that keeps the mode changed the screen no more than at rest].

## The hook

`chain_bl` before handlers on the two shared step calls, `0x28dd1722` and `0x28d9b21c`; no `own_*`. PAGE's two calls stay stock. The build checks the stock step code before each call (the `+1 / 3 → 0` and `−1 / 0 → 3` arithmetic, and the `{2, mode}` record built on the stack), not only the call's bytes: the same six bytes recur at `0x28dd17ca`.

`fs_mode_cycle_step` runs before the setter has written anything. With the setting at 0 it returns at once. Otherwise it reads setting 21, takes the direction from the record's mode minus the current one (`& 3`: 1 up, 3 down; anything else, as from a write of a given mode, is left alone), and walks in that direction to the next mode that is in, writing it into the record. With only the current mode in, the walk comes back to it, and the setter writes the same value, so nothing repaints.

## Modes added later

A later footswitch mode (Stomp-mode banks, a tempo mode) should not add values to setting 21: `0x28dd24dc` ignores values from 4, the layout `0x28dc87cc` draws Stomp for them, and PAGE's arithmetic runs past 3 [verified offline]. Such a mode rides on its parent stock mode plus HXtra's own state, and joins the cycle through the same two handlers.

## Left out

- **PAGE◀ / PAGE▶**: kept stock on purpose, so the unit's own buttons still reach every mode and the four-step PAGE round `tools/hx_devtest.py` relies on still works.
- **The HX Stomp XL**: not ported (above). XL web builds leave it out; a checkout XL build with `HX_FS_MODE_CYCLE` stops with `patch-menu: HX Stomp XL features are not ported yet`.

## On the unit

2026-12-16: this branch with `next` c195883 merged in, built with every M4 feature and FS Mode Cycle and no NAM slots (MD5 `ad5e85cc5725616b758c59e1b814c4eb`), run from RAM over an installed HXtra build with the same features, so no installed sector was mixed in. Presses came over USB and CC 71 from the Mac. Modes were told apart by the footswitch label area, learnt through PAGE; FS3 Function was set to TAP/Tunr first, since Stomp mode is told by its TAP label. `local/page-mode-select/unit/t1_cycle.py`, 16 checks, all passed (the same checks passed on 2026-12-08, with the setting on `0xf9`):

| Value | Result |
|--|--|
| StScPrSn | FS4 (FS Mode>) and FS5 (<FS Mode) step through all four, as stock |
| StScPr-- | FS Mode> goes Stomp → Scroll → Preset → Stomp; <FS Mode Stomp → Preset → Scroll → Stomp |
| St--PrSn | FS Mode> goes Stomp → Preset → Snapshot → Stomp. PAGE▶ still reaches Scroll, and FS Mode> from there goes to Preset. CC 71's 4 and 5 step the same way; 1 and 0 select Scroll and Stomp directly |
| St------ | FS4 and CC 71 = 4 keep Stomp, and the screen changes no more than at rest |
| StScPrSn again | stock again |

The setting showed on the last Footswitches page, third, after Looper DblPress and Snapshot BankSel, its label on two lines, FS Mode and Cycle.

# Lit Snapshot Switches

In Stomp mode, a footswitch whose Command Center Snpsht command calls the snapshot that is playing shows that snapshot on its LED and Home label, lit in its colour (`HX_CC_SNAP_LIT`, `tools/features/cc_snap_lit.py`, `src/m4/cc_snap_lit.s`; issue #341). Display only. The Command Center's object and its slots are described in [m4/command-center.md](../m4/command-center.md), the snapshot manager and its records in [m4/snapshots.md](../m4/snapshots.md). Status tags as in [conventions.md](../conventions.md).

## How stock draws a Snpsht switch [verified offline: disassembly of the stock 3.80.0 HX Stomp and HX Stomp XL files]

- The footswitch LED's Command Center case (HX Stomp `0x28dd06c8(k)`, XL `0x28dd8194`) and the Home footswitch label (HX Stomp `0x28dc7288(home, k)`, XL `0x28dcc2b0`) both read slot k + 6's type (HX Stomp `0x28de6634`, XL `0x28dec634`), and for type 15 (Snpsht) its **Press** value through the getter `(cc, slot, 2)`. If Press is 0 they read **Release** `(cc, slot, 3)` instead. Values 1 and 2 (next, previous) have their own looks. A value v ≥ 3 is compared with the current snapshot (HX Stomp `0x28de3750`, manager `+0x743`; XL `+0xa03`): if they are equal, the switch is lit in that snapshot's colour; otherwise it is dimmed in snapshot v − 3's colour (`0x28de2f80`), with that snapshot's name or camera.
- So the switch only ever shows one snapshot, the Press one. On a switch that cycles (a different Press value stored in each snapshot), the live Press is always the next snapshot, so the switch is never lit. With Press 1 and Release 2 (Prs/Rel or Prs/Hld), it is dimmed while 2 plays.
- The getter is HX Stomp `0x28de671c(cc, s, p)` = byte `cc + 0x81 + 7s + p` (XL `0x28dec71c`, `+0x84`). The four display reads are its only calls in Snapshot-type branches: HX Stomp `0x28dd06f4` (LED, Press), `0x28dd082c` (LED, Release), `0x28dc72bc` (label, Press), `0x28dc75dc` (label, Release); XL `0x28dd81c6`, `0x28dd8402`, `0x28dcc324`, `0x28dcc386`. The other calls are the Looper branches (`0x28dc743a`, `0x28dc75ce`, `0x28dd0786`, `0x28dd0842`), parameter 1 (Behavior) reads in the press, the hold and the knobs, and the editor's and serializers' copies of all seven bytes (HX Stomp `0x28dd62c0`, `0x28e1b92a`, `0x28e1d09c`).
- Per-snapshot values: each snapshot record (HX Stomp `0x260` bytes from manager `+0xc`, XL `0x278`) holds footswitch entries, 9 bytes each from `+0x1e8` (the slot, then the 7 parameter bytes select writes into the Command Center with `0x28de672c`, `0x28de3244`; no type: the slot's type is the live one, `0x28de6634` = byte `cc + 0x74 + s`, so an entry's byte 1 is parameter 0, not the type), with the count at manager `+0x742` (XL `+0xa02`). There is room for 11 entries on the HX Stomp (to the valid byte at `+0x24b`) and 14 on the XL.

## What HXtra changes [verified offline: the built image's call targets; `tests/test_cc_snap_lit.py` emulates `cs_value` in CI]

- `cs_value` is called in place of the getter at those four reads (`p.own_call`). It returns the stock value unless the value is a snapshot (3 .. 2 + the unit's snapshot count) and the switch **calls the snapshot playing**: the live Press or Release, or the Press or Release of that slot's entry in any record of the live bank, equals the current snapshot + 3. In that case it returns the current snapshot, so stock draws it lit in its colour, with its name.
- Nothing is written, and no lock is taken (byte reads only; a read during a bank swap can at worst show one stale frame). The count is capped at the record's room. A current index outside the records leaves the read stock.
- Values are bank-relative, as with [More Snapshots](more-snapshots.md) (SNAP 1 selects 4 in 4–6 and 7 in 7–9), and only the live bank's records are read, so in banks B and C the switch follows 4–6 and 7–9 the same way [hypothesis: to check on the unit].
- [Footswitch View](footswitch-view.md) copies the Play view's label widgets, so its FS1–FS3 tiles follow the label.
- On the HX Stomp, with Snapshot BankSel on Tap, a lit Snpsht switch no longer always means its press reselects the playing snapshot (and so flips the bank): a cycling switch lit on the playing snapshot still calls the next one.

## Unit checks

None yet.

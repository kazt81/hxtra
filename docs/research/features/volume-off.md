# Volume Off

Global Settings > Ins/Outs > Volume Controls gets a third value, Off: the VOLUME knob does nothing, and the phones and Main play at unity (`HX_VOLUME_OFF`, `tools/features/volume_off.py`, `src/m4/volume_off.s`; issue #191). M4 only: the DSP gets only stock values. How the outputs work: [sharc/usb-routing.md](../sharc/usb-routing.md). Status tags as in [conventions.md](../conventions.md).

## The stock setting and the knob [verified offline, the stock 3.80.0 HX Stomp and HX Stomp XL files]

- **Volume Controls is I/O setting `0x9c`**: the key table `0x28e3ec68` (4-byte entries, index ID − 0x96) gives 4206, `masterVolSelect`, 1 Phones, 2 Main+HP (Entry 3's list), default 2. Its label is "Controls\nVolume". It is page 3 slot 2 of Ins/Outs on both units.
- **The knob's level is I/O setting `0x9d`**: key 4197, `masterVolume`, a float 0..1, default 1.0.
- **The app's curve** (blob 1's map, node 105, op 3) gives −120, −48, −24, −18, −12, −9, −6, −3 and 0 dB at 0, 1/8 … 1: the knob fully up is 0 dB. It writes the phones' Level gains [134] and [133] pid 1. Main's gains [119] and [123] (and [85] pid 2) get it through node 152, an op `0x2b` select whose port 0 is `masterVolSelect == 1`: with Phones they get its constant, 0 dB. So stock Phones mode holds Main at unity.
- **Every send of `0x9d`** goes through the stock setter `0x28e1f8f4(context, ID, &{type, value}, source)`:
  - `0x28d93dac`: the VOLUME knob's handler `0x28d93d8c` (its pointer at `0x28d96d84`), {3, the event's float}, source 0, unless the event's byte 1 is set;
  - `0x28d96abc`: early in the boot's UI setup `0x28d96a6c`, {3, 0.0}, a mute;
  - `0x28d96f54`: later in it, {3, `0x28db95bc(0)`}, the knob's position.
  - On the XL: `0x28d9655c` (handler `0x28d9653c`, pointer `0x28d99a2c`), `0x28d99760` and `0x28d99c48`, the setter `0x28e25d20`.
- **The I/O re-apply loop** (`0x28e1feb0..`) sets 0x96, 0x99, 0x9a, 0x9b, 0x9c and goes on at 0x9e: it skips `0x9d`. The level never comes back from the Globals; it comes from the knob.
- **Boot order**: the boot (`0x28d93340..`) calls the settings init `0x28d969a8` at `0x28d93352`, which loads the Globals (`0x28e205b8` at `0x28d96a0e`), and only when that returns ≥ 0 calls `0x28d96a6c` (`0x28d9335a`). So the virtual setting's container is loaded before the boot sends the knob's level (tests/test_volume_off.py).

## How it works [verified offline, unicorn: tests/test_volume_off.py]

- **The setting**: virtual ID `0xf4`, container 105 bits 6..7, REPLACES `0x9c` in its Ins/Outs slot: 0 Phones, 1 Main+HP (the default, as stock), 2 Off.
- **The level**: the feature owns both knob-level calls (`0x28d93dac`, `0x28d96f54`; the boot's mute stays stock). `vo_level` keeps each level it is handed and, while the setting is Off **and** the stock setting reads Phones, puts 1.0 (0 dB) in the record before the stock setter sends it. The second test means HX Edit picking Main+HP ends Off at once, before any repaint.
- **Keeping in step** (`vo_sync`, after the slot repaint `0x28dceb30` for `0xf4` and after the page repaint `0x28dce854`, as `ph_sync` in [phones-block.md](phones-block.md)):
  - A turn writes the stock setting as its knob would (source 1): Main+HP for Main+HP, Phones for Phones and for Off.
  - Otherwise, at the first paint or after a change from HX Edit, the stock decides: Main+HP makes this Main+HP, and Phones makes it Phones unless it is Off.
  - A change into Off sends `0x9d` = 1.0; a change out of it sends the knob's last level again, both through the stock setter (not the owned calls).
- **Off at power-up**: the boot's knob-level send comes after the Globals load and goes out as 1.0, and Off keeps the stock setting on Phones, which is saved. The phones and Main start at unity whatever the knob's position.
- With Off, HX Edit and a stock firmware see Volume Controls = Phones.

## On the unit [verified on unit, 2026-12-02]

RAM run of vol-off-2 (`173b9bc5…`, the setup page's default selection plus HX_SCREEN_MIRROR and HX_USB_INPUT, so the Phones block's replacement sat beside this one in Ins/Outs). Plucks played on USB 1/2 from the computer, the phones recorded on Volt input 1 and Main L on input 2, levels in dBFS, the knob left where it was:

| Volume Controls | phones | Main |
|---|---|---|
| Main+HP | −45.6 | −47.8 |
| Off | −26.9 | −29.1 |
| Phones | −45.6 | −29.0 |

- Off raised both by 18.7 dB, and Main under Off matched Main under stock Phones: unity. Off → Main+HP and Off → Phones brought the knob's level back. Phones → Off went to unity on three takes in a row; one earlier take read silent on both channels, which Main can't be in that state (a playback dropout).
- A knob press (the reset) from Off gave Main+HP at the knob's level.
- Off held for 8 minutes at a constant level (every 1 s window within 0.1 dB).
- hx_devtest's `volume_off` case passed: the slot reads Volume Controls and turns to Phones, Main+HP and Off.
- The knob turned while Off (by hand: it can't be turned over USB; all the way down, then all the way up, then back): 172 knob events over 9 s in the screen mirror's event log, and the phones and Main stayed at −26.9 and −29.0 in every 1 s window of the 5-minute take.
- Not checked on the unit: Off at power-up, which rests on the boot order above; a RAM run keeps no setting across a power-cycle.

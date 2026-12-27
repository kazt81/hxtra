# LED Resend

Always built on the HX Stomp, no setting. `tools/features/led_resend.py`, `src/m4/led_resend.s`, `tests/test_led_resend.py`.

## The fault

**The send** [verified offline, by disassembly]: `0x28d98f74(led, rgb)` turns the colour into percents and passes the message `{0, led, 0, R%, G%, B%}` to the LED I2C send `0x28d9d72c(message)` ([front panel LEDs](../m4/tempo-and-leds.md)). Under the TX lock (`0x281ced5c`) the send reads the free bytes of the TX buffer (`0x281ced64`, 80 bytes) with `0x28db9a58` at `0x28d9d838`. A ring's frame is 8 bytes: a length, a checksum and the 6-byte message. With fewer free bytes it only lets the lock go (`0x28d9d886`, the unlock at `0x28d9d888`) and returns. The message is dropped with no flag, and nothing sends it again. The LED driver has already stored the ring's colour (`0x281f35e0 + 3k`) and mode (`0x281f35f8 + k`), so the driver and the ring disagree until that ring's next send.

**On a unit** [verified on unit, HX Stomp, 2026-12-25, debug builds that report each ring message that went in or was dropped]:

- After a preset change from a preset whose FS2 is empty or dark to one that lights FS2, FS2 stayed dark. It happened in 3 of 51 changes with a build without the looper mode, and in 16 of 67 with a build that logged the drops.
- In 15 of those 16, FS2's colour was dropped about 0.16 s after the change, together with two of the TAP ring's red. The 16th had no FS2 drop in the logged window.
- Every message to FS1..FS3 around a change came from stock code: the LED refresh (`0x28dd0b3c`, which sent the dropped FS2 colour), the TAP ring's set-up (`0x28dd0ab8`: 180 messages to FS3 over 36 changes, 28 of them dropped) and the beat task (`0x28d9bea8` and others).
- After the tuner was opened and closed, a preset change left FS2 dark in 5 of 8. No ring stayed lit that should have gone dark.
- Not checked on the stock firmware alone: the debug builds had other HXtra features, so their timing is not stock's.

## The fix

| Where | When | What |
|--|--|--|
| `lr_free`, owns the bl of `0x28db9a58` at `0x28d9d838` | inside the TX lock, before the frame is written | For a resend whose ring had another message since `lr_tick` copied it: no free bytes, so the send drops it |
| `lr_fit`, owns the unlock at `0x28d9d86c` | the frame went in | For a ring colour (`{0, 0..2, ...}`): the ring's mark cleared, its count up by one |
| `lr_drop`, owns the unlock at `0x28d9d888` | the frame did not fit | For a ring colour that is not a resend: its R, G, B kept for the ring, the mark set, the count up by one. A dropped resend changes nothing, so it keeps its mark |
| `lr_tick`, chained after the footswitch tick (`0x28dd1014`, class 3, 100 Hz) | in the key task | The first marked ring: when the buffer has 16 free bytes (its own frame and one more), its kept colour is copied into `lr_buf` with the ring's count and sent through `0x28d9d72c`. One ring a tick |

- The marks, the counts and the kept colours change only inside the TX lock. `lr_tick` reads them without it, and `lr_free` checks under the lock that the copy is still the ring's newest. So a resend never lands after a newer colour for its ring.
- The resend goes in as the dropped message did, after whatever the first sender did to it (for example the BPM feature's dark TAP ring).
- It runs in the key task, which already sends ring colours (the stock LED refresh from the footswitch handler), and not in the LED task, whose stack is 256 bytes ([front panel LEDs](../m4/tempo-and-leds.md)).
- Left alone: ring 3 and the controller's other messages (kind 1), which stock drops in the same way. The HX Stomp XL's send is not looked up, so XL builds leave the feature out.

## Tests [verified offline: tests/test_led_resend.py]

The built image's send (`0x28d9d72c` with its three calls changed), with the module where the build put it, runs in unicorn against a TX buffer whose free bytes each test sets:

- A colour that fits is sent once.
- A dropped colour is sent again by the tick once 16 bytes are free, and not before.
- A newer colour that goes in cancels the resend. Of two dropped colours, the last is sent.
- Each ring keeps its own colour, and one ring is sent a tick.
- A resend that is dropped keeps its mark.
- A resend gone stale reads no free bytes.
- Ring 3 and kind-1 messages are neither kept nor sent again.

With the mark never set (a change to the module made to test the tests), 4 of the tests fail.

## On a unit [verified on unit, HX Stomp, 2026-12-27, RAM runs]

Two debug builds (not in the repository) of the same tree: the daily all-in build of the day with this feature, plus a mirror flag on each ring whose last colour that went into the TX buffer differs from the driver's (in percents, as the send makes them) and a log of each dropped ring colour and each resend that went in. They differ only in that the control's tick never sends. Presets: two with only a Gain block (FS2 empty), two with a 1 Switch Looper on FS1 and a Gain block on FS2; FS3 TAP. A ring counts as left stale when, 1.5 s after the event, every mirror frame of the last 0.5 s shows it meant to show and apart.

| | Control (no resend) | LED Resend |
|--|--|--|
| Preset changes among the four (every ordered pair, three rounds), snapshot changes and FS1 presses, twice | FS2 left stale in 7 of 102; a ring apart at some time in 15 | 0 of 102; apart at no time |
| The tuner shown and closed, then a change from an empty-FS2 preset to a lit one | FS2 left stale in 8 of 24 | 0 of 24; apart for a moment in 1 |
| Events with a ring colour dropped | 46 | 68, and a resend went in after 67 of them |

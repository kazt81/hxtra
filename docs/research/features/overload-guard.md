# Overload Guard

The setup page builds it always, as the I/O meters (no box, no setting); `HX_OVERLOAD_GUARD=1` for `build.py`. HX Stomp and HX Stomp XL. `tools/features/overload_guard.py`, `tools/patch_overload.py`, `src/sharc/overload_guard.asm`, `src/m4/overload_guard.s`, `tests/test_overload_guard.py`, `tests/test_overload_notice.py`. [Hang Guard](hang-guard.md) is its other half.

## The fault [on unit, 2026-12; stock 3.80 run from RAM]

Over 100% load the SHARC's audio task never waits for its semaphore: the next block is due before the last one ends. Every task under it gets no time, the link task to the M4 among them, so the link carries no data frames while the load stays over 100%. That alone does not stop the M4: the unit still answered after 120 s at 103% and 60 s at 109%.

A preset written over USB in that state does stop it. The M4's 1 KB send buffer to the SHARC fills, and the key task waits for room with no timeout. 10 s later the key queue is full and its put stops the M4 for good ([Hang Guard](hang-guard.md)). Writes made while over 100% stopped the unit 4 times in 5 (stock 3.80 1 of 1, at about 115%; the DSP meter build 3 of 4). 33 writes at 94–98% on the meter build never did.

## The DSP side: give blocks away

The audio task's wait is the `CJUMP 0x8eaf4 (DB)` at VISA `0x1763a7`. A tag-3 LDR block points it at `ay_wait` in `src/sharc/overload_guard.asm`, which calls the stock wait and then decides whether to run the block it was released for.

- `AY_B` is a bucket of cycles (`EMUCLK`). Each wait adds the cycles the tasks under the audio task got while it slept, and takes off 1/16 of the cycles the audio task was busy before it. It is capped at 128 blocks' worth.
- While the FFT worker was busy (`0xc4d18` not its own address), the time it took is its own and adds nothing.
- With the bucket at 0 or less and a third task ready (audio and idle always are), the block is given away: the task sleeps again, with the semaphore set to 0, so a release already counted goes too. With nobody else ready the bucket is set to at least 16 blocks' worth.
- Each block given away adds one to `AY_N`. Its low 16 bits go to the M4 in word 252 of both outgoing SPI frames, high half `0x0F5A`, unless the frame's payload reaches that word. Interrupts are off for the two writes.

Below 100% the tasks under the audio task get far more than 1/16, so the bucket stays full and nothing is given away. 63 instructions and 5 data words in Block 3 (`tools/block3.py`: 102 words; Entry 2: 424 bytes).

## The M4 side: the notice

`notice_frame` runs before the DSP stream's receive callback (`0x28da6134`) and keeps the last count from a frame with word 0's magic, word 252's tag and a payload short of it. `notice_post` runs before the UI events' post (`0x28db8830`) and counts the key loop's 100 Hz tick (class 3). Every 50 ticks it reads the count's rise: 5 or more is an overloaded half second.

- Once the first preset has loaded, an overloaded half second while armed shows the stock Alert view (as "DSP Bypass!" does) with "DSP Overload!" / "Sound may glitch". It is armed at first, and again after 10 half seconds in a row without overload.
- While another alert is up or asked for, it waits, armed.
- The Alert view counts its time down by one at each tick it is handed (the class-3 listener `0x28dcf764`; `0x28dcf7ec` sets ms / 10 at `+0x128`). Ticks queued while the key task was held up by a preset write come all at once and would close it at once. So while the alert's line 1 is the notice's and it was shown less than 2 s ago, each tick sets the count to the time left by the SysTick count (`0x10081008`, 10 µs).

## The HX Stomp XL [verified offline: disassembly of the stock XL 3.80 image, tests/test_overload_guard.py, tests/test_overload_notice.py]

The XL's stock Entry 2 is the HX Stomp's byte for byte, so `tools/patch_overload.py` gives both the same DSP side. On the M4 each call and field below is the HX Stomp's code at another address, instruction for instruction apart from relocated calls. `tools/features/overload_guard.py` keeps both units' addresses (`STOMP`, `XL`), writes them into `overload_guard.inc` for the same `src/m4/overload_guard.s`, and fails the build if the stock bytes it expects there differ.

| | HX Stomp | HX Stomp XL |
|--|--|--|
| the DSP stream's receive callback (its pointer) | `0x28da6134` | `0x28da90b4` |
| the UI events' post | `0x28db8830` | `0x28dbb958` |
| the Alert view's object (its getter) | `0x28124074` (`0x28d960b4`) | `0x281240fc` (`0x28d98c44`) |
| its text, its time | `0x28dcf7ac`, `0x28dcf7ec` | `0x28dd525c`, `0x28dd529c` |
| its request (bit `0x80000`), the request task's bits | `0x28d96448`, `0x2812d27c` | `0x28d9905c`, `0x2812e3a4` |
| the class-3 listener that counts it down | `0x28dcf764` | `0x28dd5214` |
| the boot's app-up byte (its getter) | `0x28128a6d` (`0x28d96844`) | `0x28128d65` (`0x28d994b4`) |
| the view byte, the Alert view's number | `0x28128260`, 7 | `0x28128558`, 6 |

- The stock bypass alert ("DSP Bypass!" or "Analog Bypass!") is the model on both: at `0x28d94b4e` (XL `0x28d968fe`) it sets the text and the time on the getter's object and sets bit `0x80000` in the same request bits.
- The view numbers are each unit's `gAlertViewID` in its view table (`0x28e25098`, XL `0x28e2b4b0`). The request task tests them the same way: `ldrb r1, [view]; cmp r1, #7` at `0x28d93de2` (XL `#6` at `0x28d96a12`).
- The SysTick handler and its count `0x10081008` are byte for byte the same on both. Its 10 µs period was measured on the HX Stomp; on the XL the notice it times stayed 1.95–2.09 s (below).
- On the XL the PAGE mode handler (`xl_page_mode` in `tools/patch_menu.py`) shares the post; the notice runs before it.

On an HX Stomp XL [verified on unit, 2026-12-25, RAM run]: the M4 side above with #442's DSP side, built with the XL setup page's features, the screen mirror and USB input, 4 scripts: 40 checks passed, none failed. The unit never stopped.

- A preset at 92–98% for 180 s: no notice, and the unit answered throughout.
- Every write that started an overload showed "DSP Overload!" / "Sound may glitch". Timed twice, it came up 0.6–0.7 s after the write was sent and stayed 1.95–2.09 s, by the unit's clock, which the screen mirror's frames carry. In the frames after it closed nothing of it was left, in any of the three buffers ([draw-wait.md](draw-wait.md)).
- One notice an overload: none again while the load stayed over 100%, none for a write made during it, none for an overload that began 2.5 s after the last one ended, and one again after 12 s without.
- 10 writes made while over 100% each returned in 2.52–2.61 s and read back as written, and the unit kept answering, never more than 1.14 s between answers.
- Back on a light preset: no notice, and PAGE still turned the footswitch mode in the Play view and the Menu's page.
- Not checked: the sound, and the count in frame word 252, which that build could not show.

## On a unit [2026-12-19 and 20, HX Stomp, RAM run]

A prototype of both sides, run from RAM on top of the DSP meter build, two runs of 11 steps. The unit never stopped. Every write made while over 100% returned in 2.5–2.6 s and read back correctly, and HX Edit's link answered after every step.

| Load (meter build) | Blocks given away | Blocks missed anyway | Recording | Notice |
|--|--|--|--|--|
| 92–93% for 5–10 min | 0 | 0 | clean | none |
| about 102% | 3.8% | 0 | dropouts | at the start |
| about 112% | 4.4–4.7% | 7.4–7.6% | dropouts | none (still over) |
| back to a light preset | 0 | 0 | clean | none |

At about 112% giving blocks away is not enough, and the audio task still misses some, but the link keeps running. The notice showed in the first mirror frame after each write that started an overload; the mirror's next frame, 0.3 s later, showed the screen from before it. That was before the 2 s hold above.

The final code, built with the daily all-in's other features, run from RAM after power-on (2026-12-20, two boots, 15 writes): every write returned in 2.54–2.62 s and the unit answered after each. Blocks given away, at 3,000 blocks a second (16 samples at 48 kHz): 3.8% at the step the meter build read as about 102%, and 4.8% at about 112%. A diagnostic build of the same code also drew the notice's state as dots on the screen:

- The count reached the M4 in every frame, about 2,350 a second, and stayed flat while the load was under 100%.
- A notice was shown at each start of an overload, while the write was still going on.
- The first mirror frame after the write returned, 0.15 s later, showed the notice 1.80 s after it was shown. It closed at 2.0 s, ended by the hold's SysTick count (2.005 s).
- The key loop's ticks never paused for more than 63 ms during the write, so the notice is drawn while the preset loads.

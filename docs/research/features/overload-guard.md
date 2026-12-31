# Overload Guard

The setup page builds it always, as the I/O meters (no box, no setting); `HX_OVERLOAD_GUARD=1` for `build.py`. HX Stomp and HX Stomp XL. `tools/features/overload_guard.py`, `tools/patch_overload.py`, `src/sharc/overload_guard.asm`, `src/m4/overload_guard.s`, `tests/test_overload_guard.py`, `tests/test_overload_notice.py`. [Hang Guard](hang-guard.md) is its other half.

## The fault [on unit, 2026-12; stock 3.80 run from RAM]

Over 100% load the SHARC's audio task never waits for its semaphore: the next block is due before the last one ends. Every task under it gets no time, the link task to the M4 among them, so the link carries no data frames while the load stays over 100%. That alone does not stop the M4: the unit still answered after 120 s at 103% and 60 s at 109%.

A preset written over USB in that state does stop it. The M4's 1 KB send buffer to the SHARC fills, and the key task waits for room with no timeout. 10 s later the key queue is full and its put stops the M4 for good ([Hang Guard](hang-guard.md)). Writes made while over 100% stopped the unit 4 times in 5 (stock 3.80 1 of 1, at about 115%; the DSP meter build 3 of 4). 33 writes at 94–98% on the meter build never did.

## The DSP side: give blocks away

The audio task's wait is the `CJUMP 0x8eaf4 (DB)` at VISA `0x1763a7`. A tag-3 LDR block points it at `ay_wait` in `src/sharc/overload_guard.asm`, which calls the stock wait and then decides whether to run the block it was released for.

- `AY_B` is a bucket of cycles (`EMUCLK`). Each wait adds the cycles the tasks under the audio task got while it slept, and takes off 1/16 of the cycles the audio task was busy before it. It is capped at 128 blocks' worth.
- While the FFT worker was busy (`0xc4d18` not its own address), the time it took is its own and adds nothing.
- With the bucket at 0 or less and a third task ready (audio and idle always are), the block may be given away: the task sleeps again, with the semaphore set to 0, so a release already counted goes too. Until 2026-12-22 (#442) every such block was; which of them are now is the next two sections. With nobody else ready the bucket is set to at least 16 blocks' worth.
- Each block given away adds one to `AY_N`. Its low 16 bits go to the M4 in word 252 of both outgoing SPI frames, high half `0x0F5A`, unless the frame's payload reaches that word. Interrupts are off for the two writes.

Below 100% the tasks under the audio task get far more than 1/16, so the bucket stays full and nothing is given away. 86 instructions and 6 data words in Block 3 (`tools/block3.py`: 135 words; Entry 2: 556 bytes); #442's code took 63 and 5 (102 words, 424 bytes). So 3 more of the setup page's 226 selections beside 2 NAM slots stop fitting (14 against #442's 11) and 2 more of the 252 beside 1 slot (6 against 4) [verified offline: `block3.fits` over the page's DSP boxes]. The count goes out through one routine, `ay_put`, with the word's index in M4, which the stock DSP code uses as scratch too. A block that runs on its bucket takes 35 of the guard's instructions (counted in ssim, `tests/test_overload_guard.py`; not measured on a unit).

## Only while the link task has messages to take [on unit, 2026-12-20, the first unit, another build; offline: disassembly, `tests/test_overload_guard.py`]

Giving 1/16 away all the time past 100% costs dropouts while nothing is being written (3.8% of blocks at about 102%, below), and only a write needs the link. So with the bucket at 0 or less and a third task ready, a block is given away only while the link task has messages from the M4 that it has not taken:

- **The count** [verified offline: disassembly]. The link's receive callback takes a buffer for each incoming message (`0x1742f9`), takes 1 off the count at `+24` of the link's state (`0x173c6a`: `DM(19, I3)`, `I3` the state + 5), copies the payload in and queues it for the link task (`0x17493e`); where it gives the buffer back at once it puts the 1 back (`0x173cb2..0x173cbb`). The state is the callback's argument, kept at `DM(0xc4cc9)`. A buffer is counted back in the buffer's return (`0x1739f0`), which the link task calls (a reading in issue 441).
- `ay_wait` keeps the most that count has ever been (`AY_M`): all the buffers free. A count under it means the link task holds messages it has not taken, and the block is given away.
- With the count at its most, the block runs and the bucket is put back to 0, so no debt builds up for the first write to pay. Two cases give a block away all the same, both in the next section: the blocks right after one given away, while somebody still waits, and one waiting block in 512.
- With no link yet (`DM(0xc4cc9)` 0), the block is given away as before.

What did not work [on unit, 2026-12-20, the first unit, another build]: reading the M4's incoming frames instead, a block given away when a frame's header (word 1, the payload's length in its low half) had a length, first for 64 more blocks, then latched until nobody else was ready. Both stopped answering in a recipe of writes at 4 to 8 blocks where #442's code and the count did not. A version of the count that also gave one block in 4,096 away whatever its signal said was taken out: it did not keep those two answering, and the second unit showed no difference with it.

## A preset written past 100% was heard late (issue 441) [on unit, 2026-12-22, two units; offline: disassembly, `tests/test_overload_guard.py`]

With the count alone, a preset written to the edit buffer past 100% was heard late: in 8 of 18 switches on the first unit, up to 13.8 s after the call (0.3 to 0.45 s otherwise), and about 12 and 20 s after the write's return on the second; a read of the edit buffer right after the write waited with it. #442's code, which gives every such block away, did not have it.

### What the recordings show [on unit, the first unit]

A 751 Hz sine into USB 5/6, USB 1 recorded, two presets written by turns, T6 (6 blocks, just past 100%) and T7 (7 blocks, well past), 35 s apart with the USB session open, then 22 s of rest on each with the session closed. A dropped block is one disturbance of the sine's phase about 2 blocks long, so the blocks given away can be timed one by one (the scripts are not in the repository).

- **Past 100% the DSP is in one of two states.** Talking: every 200 ms or so a few blocks go (the count, session open: 3 to 5 blocks 26 apart, 18 to 20 a second). Quiet: none at all for the rest of a 35 s window, the M4 sending nothing either. The quiet state is the clean one (0 steps a second at T6, 253 to 262 at T7 against 279 to 284), and the late presets followed it: each after a quiet window and none after a talking one.
- **A late write's first message arrives when an on-time one's does**, 0.30 to 0.32 s after the call. Then a block goes every 26 (8.67 ms), all with a message held, and only after N of them the old preset is muted and the new one built. N is about 13 for each second the DSP had been quiet: 111 after 8.1 s, 242 after 18.3 s, 363 after 27.2 s, 427 after 32.5 s, 459 and 462 after 35.1 and 35.2 s. So work piles up on the DSP side while it is quiet, without a bound seen, and each piece takes one dropped block before the link task gets to the write's message. What the pieces are was not read from the code [hypothesis: what the DSP's timers queue for the M4 with nobody to send it].
- **The 26 blocks are the bucket's**: with nobody waiting it is put back to 16 blocks' worth, which the share uses up in 17 blocks once somebody waits again; the other 8 or so (2.7 ms) pass before the next piece is ready.
- **Well past 100% a dropped block is short.** The audio task is more than a block late there, its wait returns at once, and the block it drops lasts only to the next release: any part of a block.

### What the DSP's code shows [verified offline: disassembly, `tools/sharc/visa_dis.py`]

- The tasks, by the priority their creation gives them (`0x8ebe4`, R12): audio `0x5a` (`0x1763a4`), the FFT worker `0x58` (`0x177934`), a timer task `0x56` (`0x173fdf`), `0x55` (`0x176790`), the message bus `8` (`0x17a659`), and at `1`, the lowest but idle, a work queue's task (`0x1738fe`, queue `0xc3a8b`): its loop (`0x1741c7`) takes the queue's items and calls each one's function. The link's set-up hands the buffer's return `0x1739c7` over as a callback (`0x608403`); that this task is the one that takes the link's messages is a reading the priorities fit [hypothesis].
- The core timer's period is 100 × `0x6ddd0` cycles (`0x176308`): 100 ms at 450 MHz. Its handler gives the timer task's semaphore (`0x173fcf`), and the timer task runs the timers that are due (`0x175cb3`). The work queue's task starts one of 200 ms (`0x174073`, callback `0x1738ec`), which walks a list of the message layer (`0x174a41`). So the DSP has work of its own every 100 and 200 ms, whoever sends.
- The link's set-up (`0x6082b3`, called at `0x60848c` with 5) builds 5 receive buffers; word 1's sequence and acknowledge are in [m4/dsp-link.md](../m4/dsp-link.md).

### What the wait does now

- **A dropped block is followed while somebody still waits.** A block given away for a held message, or by the net, leaves the bucket `LATCH + FILL` in debt (`0x40000` + 460,000 cycles). With the debt past `LATCH` the next block goes too, whatever the count says. Each dropped block's sleep pays its cycles, so it ends after 3 blocks' worth and a little: 3 more blocks after a whole first one, 3 or 4 after a short one. It ends at once when nobody waits (the bucket is put back to 16 blocks' worth as before). The work a message asks for comes after the link task has taken it, with the count back at its most; this is what serves it.
- **While messages stay held, every block goes.** When the sleeps have paid one debt and the count still shows a held message, the next debt starts: where the bucket alone gave one block in about 17, the work in front of the link task now takes as many blocks in a row as it needs. Not bounded by a count: it ends when the link task has taken its messages.
- **The net: one waiting block in 512.** With nothing held, somebody waiting and the bucket empty, the block runs and the bucket is put back to 0, but for the block whose wait ended with EMUCLK's bits 4..12 all 0: that one is given away (and followed as above). No memory counts it; a wait ends on a cycle that differs from block to block, so it is one in 512 on average, 170 ms of waiting. It keeps the DSP's own timers going when the M4 is quiet.
- Under 100% nothing changes: all of it sits behind the bucket's test.

### Measured on the first unit [2026-12-22, HX Stomp, RAM runs, another build]

Not this tree's build: another build (commit `6dde057`, outside this repository), with 2 NAM slots and features next does not have, among them a load meter whose lines sit in the guard's source there. This file is that one without those lines; the two assemble to the same 86 instructions and 6 words. 18 switches a build, each build measured once. Steps a second: the sine mixed down and averaged over 64 samples, a step being a change of phase of more than 0.5 rad between readings; dropouts a second count each disturbance once.

| | the count | a hold of 256 blocks | **this code** |
|--|--|--|--|
| New preset heard, from the call: T6 → T7 | 0.26–0.34 s in 7, 1.26 and 2.41 s | 0.27–0.33 s | 0.25–0.34 s |
| the same, T7 → T6 | 0.41–0.46 s in 3, 2.2–13.8 s in 6 | 0.41–0.47 s | 0.39–0.45 s in 7, 0.53 and 0.73 s |
| Switches heard more than 1 s after the call | 8 of 18 | 0 | 0 |
| Edit buffer read right after the write | 0.02 s in 7, 0.93, 4.92 and 6.68 s | 0.02 s in 10 | 0.02 s in 10 |
| Rest at T6, no session: steps a second (dropouts) | 6.6 (7.4) | 30.4 (28.7) | 9.7 (9.6) |
| T6, session open, last 10 s of each window | 14.3–17.8 talking (18–22), 0, 3.4 and 5.4 quiet | 68.7–93.7 (71–97) | 17.5–22.9 (11–16) |
| Rest at T7, no session | 255 (quiet) | 272 | 272 |
| Under 100% (5 blocks) | 0 | 0 | 0 |

"A hold" kept giving blocks away for the next 256 would-be-dropped blocks after a message (suggested in issue 441): on time, but any message armed it, so the rest was noisy. #442's code was not recorded with this recipe on this unit. The count's 0 at T6 and its 255 at T7 are the quiet state, the one a late preset follows.

### Measured on the second unit [2026-12-22, HX Stomp, RAM run; reported in issue 441]

The same source with the load meter's lines left out, as here; a 751 Hz sine in over USB, the dropouts counted from the recording, 60 s with nothing written after the write, one run of each build.

| | #442 | this code |
|--|--|--|
| New preset heard, in 5 writes past 100% | before the write's return | about 0.4 s after the write was sent, before its return (2.5–2.6 s) |
| Dropouts a second at preset 7968, written from under 100% | 117 | 57 |
| at 8878, written from 7968 | 347 | 390 |
| at 7968, written from 8878 | 117 | 58 |
| at 8901 (Poly Sustain and others, about 100%) | 9.8 | 0.5 |

All ten writes returned, and the edit buffer read right after each answered. Of the 57 at 7968 the guard gave away 38 or fewer; the rest are blocks the audio task misses on its own. The notice showed when the load first went past 100% and not at the next three writes while it stayed over (with the count it showed at each); at Poly Sustain it showed at the write and 4 more times in 2 minutes.

### Not checked

Each build was measured once on each unit. Loads between 94 and 100% on the first unit (the second unit's 8901 is the one such preset run). Quiet times of minutes. Preset changes from the footswitches and from HX Edit: both recipes write the edit buffer over USB. Whether the notice's rule (5 blocks in half a second, again after 5 s without) suits the new pattern of blocks given away. This tree's build as it is: both units ran the same guard code in other builds.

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

Again on 2026-12-28 [verified on unit, RAM run], with next 381bb263 merged in, so with #487's DSP side, the same 4 scripts: the same 40 checks passed, none failed. The notice came up 0.6–0.7 s and 1.1–1.2 s after the write was sent and stayed 1.97–2.14 s. The 10 writes made while over 100% returned in 2.52–2.58 s, never more than 1.13 s between answers.

## On a unit [2026-12-19 and 20, HX Stomp, RAM run]

These runs are of #442's code, which gave every block the bucket asked for away.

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

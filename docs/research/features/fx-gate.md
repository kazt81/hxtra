# FX Loop gate (`HX_FX_GATE=1`, `src/sharc/fx_gate.asm`, `tools/patch_gate.py`, `tools/features/fx_gate.py`)

Issue #69: a noise gate built into the FX Loop and Return blocks. Status tags as in [conventions.md](../conventions.md); the facts are in [sharc/cores/gates.md](../sharc/cores/gates.md).

- Decided (2026-11-14): the gate goes on the stock models, with their Static Model Table cost raised by the gate's, it gates the return only (no Pre/Post), the Mixer gets none, and the web page offers it unticked (`WEB = 'opt-in'`). The cost was first the Noise Gate block's (150 mono, 190 stereo); the wrapper costs about 260 cycles a block a reader, so it is 20 a reader (measured since: below).
- First design, a `0x2720` member inserted in the four composites: blocks went dead whenever the new member was bound (noise-gate-1..11, RAM runs measured over USB; what each changed is in gates.md). Second design, a wrapper around the return reader: works [verified on unit, noise-gate-12 `4c259806…`, noise-gate-13 `b68052ee…`]: with Gate On and Threshold −30 dB the hiss between plucks (−45 dB) goes to digital silence and the plucks pass; Gate Off or a threshold under the hiss passes it; Decay 1 s closes slower; FX Loop 1/2 gates likewise.
- How it was measured: the Input block on USB 5/6 by rewriting the edit buffer (`hx_ctl.py` load-preset, Input key 5 = 6), plucks over hiss played into USB 5/6 from the Mac, USB 1/2 recorded, a cable from Send L/R to Return L; a block is alive when Return −60 dB drops the output by 60 dB.
- Builds [verified offline]: `HX_FX_GATE=1` MD5 `ebd17817…`; with `HX_GR`, `HX_CLICK`, `HX_REAL_NAMES` `190ef117…` (since #111, `tools/block3.py`: the gate alone sits at the top of the room, and the GR meter under the gate). Before #111: `e76a1702…`, `dff2ee81…`.
- The DSP cost [verified on unit, 2026-12-20, RAM run of a build with `HX_FX_GATE` and `HX_GATE_SC`]: the audio task's busy share of the DSP's cycles (EMUCLK from each wait's end to the next wait's start, summed at the task's wait and read over USB), one FX Loop L (141) in an otherwise empty preset, less the empty preset's share (16.29%), a 1 s reading three times. At rest and with a 220 Hz sine at −12 dBFS into the Input block (on USB 5/6) the numbers are the same to 0.002:

  | FX Loop L | over the empty preset |
  |---|---|
  | a build without the gate | 1.44% |
  | Gate Off | 1.51% |
  | Gate On, Threshold 0 dB (closed) | 1.66% |
  | Gate On, Threshold −96 dB (open on the return's noise) | 1.66% |

  So a reader's gate costs 0.22% of the DSP when On, against the 0.20% `GATE_COST` declares, and 0.07% when Off. The row without the gate is from another image (its empty preset read 15.83%). The empty preset itself reads 0.46% more on the image with the gate and the sidechain (16.29% against 15.83%): that difference is in none of the figures here and was not attributed. It may be what the two features' code around the Input block and the jack readers takes in every preset, or a difference between the two measuring images; a block's cost says nothing of it either way.
- The knobs [verified on unit, same run]: the Edit view's second page shows Gate, Thresh and Decay, and the third Trails. Gate On, Threshold −37 dB and Decay 300 ms written with `hx_ctl.py`, saved on the unit (VIEW + ACTION, Save), then preset 120 and back: read back the same.
- HX Edit 3.82 with the extra knobs [verified on unit, same run, the same build's Input Sidechain beside it; the edit buffer read with `hx_ctl.py` after HX Edit was closed]: HX Edit lists the blocks by its own models, so FX Loop L shows Send, Return, Mix and Trails and the Noise Gate Threshold, Decay and Level: no Gate, Thresh, Decay or Input SC.
  - Opening and closing it, turning Trails on in it, and dragging the Noise Gate from slot 1 to slot 2 kept every value: Gate On, −37 dB, 300 ms, and Input SC On.
  - Two more drags (the Noise Gate back before the gap it had left, then FX Loop L past it) put the knobs HX Edit does not know back at their defaults: Gate Off, −48 dB, 100 ms, and Input SC Off, while Trails kept the On set in HX Edit. So HX Edit wrote those blocks from its own copy, as it does a NAM preset ([HX_EDIT_DROPS_NAM.md](../HX_EDIT_DROPS_NAM.md)); which of the two drags did it was not told apart, and nothing was logged on the USB side. The blocks themselves stayed.
- Not yet checked on the unit: a gate build with the GR meter and Metronome together.

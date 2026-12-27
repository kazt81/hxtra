"""Adaptive Gate: a block in Dynamics > Mono, the stock Noise Gate with a second threshold, Low Thresh, that it moves to as the guitar's
volume comes down; the overall playing level is read at the Input jack (tools/patch_adaptive_gate.py, after Hold Sustain and before the
tools that add knobs). The stock Noise Gate is left as it is.
A checkbox in the web page's DSP features (WEB 'dsp': its kernel takes Block 3 and Entry 2 room, tools/block3.py) and
HX_ADAPTIVE_GATE for build.py. It reads the Input Sidechain capture (src/sharc/gate_sidechain.asm): HX_GATE_SC's when that is in the
build, else a copy of its capture code that comes with the kernel.

Nothing on the M4 side: the knobs live in the block."""
FLAG = 'HX_ADAPTIVE_GATE'
WEB = 'dsp'
ORDER = 150
PRESET_ID = 768                     # fixed for ever: presets store it (tools/patch_adaptive_gate.py takes it from here)

"""Gate adapt: Adapt on the Noise Gate block, a threshold that follows the playing level, with Input Sidechain (tools/patch_gate_adapt.py,
in tools/patch_sidechain.py's place). A checkbox in the web page's DSP features (WEB 'dsp': its code takes Block 3 room, tools/block3.py,
Input Sidechain's within it) and HX_GATE_ADAPT for build.py. Both knobs' writers reach a wrapper around the gate core
(src/sharc/gate_adapt.asm), and each Noise Gate's DSP cost rises by patch_gate_adapt.AD_COST a core.

Nothing on the M4 side: the knobs live in the block."""
FLAG = 'HX_GATE_ADAPT'
WEB = 'dsp'

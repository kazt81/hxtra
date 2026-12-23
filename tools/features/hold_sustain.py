"""Hold Sustain: the block in Pitch/Synth > Mono, which, turned on, grabs the sound just before and plays it on as 32
steady sines (tools/patch_hold_sustain.py, after the Metronome and before the tools that add knobs).
A checkbox in the web page's DSP features (WEB 'dsp': its kernel takes Block 3 and Entry 2 room, tools/block3.py) and
HX_HOLD_SUSTAIN for build.py. It fits only beside 1 NAM slot or none, so the page leaves it unticked and lists it last (ORDER).

On the M4 side, tools/patch_hold_sustain.py adds the model's tables and its name to the lists of models created off. On the HX Stomp
it also loads off and snapshots leave it alone (tools/features/blocks_off.py): the preset load would otherwise turn it on before it
has any input, so that it grabs silence while its footswitch is lit."""
FLAG = 'HX_HOLD_SUSTAIN'
WEB = 'dsp'
ORDER = 200
PRESET_ID = 382                     # fixed for ever: presets store it (tools/patch_hold_sustain.py takes it from here)

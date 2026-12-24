"""MIDI Block: Modulation > MIDI > MIDI, a block that sends a MIDI message (tools/patch_midi.py adds the model and its pass-through
kernel; this is the M4 side, src/m4/midi_block.s). Its knobs: Chan (All or 1..16), Type (CC or PC), Num (the CC or the
program number), On and Off (a CC's value as the block turns on and off). When the block turns on or off (a footswitch, Bypass
Assign, a snapshot), and when a preset loads with it, it sends a CC of Num with On or Off, or a PC of Num when it turns on;
All sends it on all 16 channels. A block just placed (in Edit, by HX Edit, or as the model browser's cursor lands on it) sends
nothing until it turns on or off: its defaults, Num 0 with On 127, would be a Bank Select. The messages go out of MIDI Out and
USB, as the stock's own MIDI does. Several MIDI blocks in a preset each send their own.

Twenty times a second, from the key task's 100 Hz tick (class-3 events, seen before the key events' post), the module looks at the
current preset's blocks; the sound passes the block unchanged. A load is the stock's {1,6}, posted by the preset change at the end
of each load that worked, a reload of the same preset too, as the Command Center hears it (a handler before that post counts it).
The boot's load posts none, and a boot after an update loads other presets before it to rebuild them: the looks send nothing until
the boot has set the stock's event callbacks, and the first look after sends the boot's preset. Every block position is looked up
after a load and once a second; the looks between take only the positions a MIDI block held. HX Edit's edit-buffer write (command
0x15) rebuilds the preset between two posts, and a lookup there can fail at a block that stays: handlers before those posts raise
and lower a flag, the looks wait meanwhile, and after the write only a block it changed sends. On the web page it is the DSP
features' "MIDI and Phones blocks" box (WEB 'dsp': its kernel takes Block 3 room, tools/block3.py), shared with the Phones block
and off by default; for build.py, HX_MIDI_BLOCK."""
FLAG = 'HX_MIDI_BLOCK'
WEB = 'dsp'

POST, POST_STOCK = 0x28db8830, bytes.fromhex('f8b5 0446')   # (event): every UI event to its listeners; push {r3-r7,lr}; mov r4,r0
LOADED_POST, GROUP_POST = 0x28df0390, 0x28df1bf4  # 0x28df02fc's last call: the post of {1,6} after a load, {1,7} after a failed one
BOOTED, SET_CALLBACKS = 0x28d96fb8, 0x28df064c   # the boot's call that sets the event callbacks, after its preset load (0x28d96f74)
WRITE_POSTS = (0x28df03e6, 0x28df0428, 0x28df040c)  # 0x28df03a8 (HX Edit's edit-buffer write): {3,0x10}, then {3,0x11} or {3,0x12}
MIDI_PID = 380                      # tools/patch_midi.py PRESET_ID


def apply(p):
    m = p.module('src/m4/midi_block.s', {'midi_block.inc': f'.equ MIDI_PID, {MIDI_PID}\n'})
    p.chain_entry(POST, POST_STOCK, before=m['midi_block_post'])
    p.chain_bl(LOADED_POST, GROUP_POST, before=m['midi_block_loaded'])
    p.chain_bl(BOOTED, SET_CALLBACKS, after=m['midi_block_booted'])
    for site in WRITE_POSTS:
        p.chain_bl(site, GROUP_POST, before=m['midi_block_write'])

"""DI Blend: a knob on path A's Output block that plays the unprocessed input under the processed sound, as a second DI, its level
in dB (Off by default), saved with the preset. It follows Output Level and goes to the Main bus (Main L/R, the phones, USB
1/2). tools/patch_diblend.py adds the knob (Entry 3 and Entry 0: slot 4 of the Output model) and the DSP code
(src/sharc/di_blend.asm: the input taken at USB out's dry channel, added to the Main bus). src/m4/di_blend.s owns the function
that sends one parameter of a node to the DSP: for path A's Output node it notes Level and the knob and sends the DI level
inside USB Input Trim (130000 + 100 * dB), which the DSP's control wrapper of the Level gains takes out again. The knob's send
still goes to the stock function, which fails it (-3, cause open: the node counts 4 values); the UI keeps a turned value only
after that failure. A preset's load applies only 2 values of path A's Output (0x28e0cc80), so db_load, at the end of its value
loops, takes the knob from the entry into the node and sends it (src/m4/di_blend.s). HX_DI_BLEND for build.py and a checkbox among
the page's DSP features (WEB 'dsp'); its DSP code takes Block 3 room (tools/block3.py). The Edit view hides the Output model's
stock select (index 2, between Level and the knob): db_view and db_info lower the Output's shown count 4 -> 3 in its block info
(the unit's Edit view takes it from 0x28e0fafc; 0x28e0ed14 and, for MIDI and assignment, 0x28e0fce4 build it too), db_map
moves the UI's index 2 to the knob's 3; db_midi (MIDI CC 75-77), db_sel (controller assignment), db_pick and db_find (two checks
against the shown count after such a map) do the same where the UI maps with code of its own. The preset keeps all 4 values."""
import struct

import patch_amp as pa
import patch_menu as pm

FLAG = 'HX_DI_BLEND'
WEB = 'dsp'

SET_PARAM = 0x28dfbc48              # (ctx, node, r2, index, [sp] flag, [sp + 4] &{u8 type, u32 value}): one value of a node to the DSP
SET_PARAM_STOCK = bytes.fromhex('2de9 f047')        # push.w {r4-r10, lr}
LOAD_END = 0x28e0d0bc               # in 0x28e0cc80 (a block's preset entry applied): where its value loops end
LOAD_END_STOCK = bytes.fromhex('ddf8 0cb0')         # ldr.w r11, [sp, #0xc]; then mov r3, r0; b 0x28e0cec0
VIEW_INFO = 0x28e0ed14              # (node, &info): a block's info for the unit's Edit view, shown count at +0x14
VIEW_INFO_STOCK = bytes.fromhex('10b5 9cb0')        # push {r4, lr}; sub sp, #0x70
BLOCK_INFO = 0x28e0fafc             # (src, &info): the same info of a block (0x28e0fe94's other nodes)
BLOCK_INFO_STOCK = bytes.fromhex('30b5 0c46')       # push {r4, r5, lr}; mov r4, r1
INFO = 0x28e0fce4                   # (r0, r1, &info): the same info of a path's Input or Output node (0x28e0fe94: MIDI, assignment)
INFO_STOCK = bytes.fromhex('70b5 1446')             # push {r4-r6, lr}; mov r4, r2
MAP = 0x28dbe830                    # (ui, &info, &out): a UI index to the parameter's index in its model, for every Edit view caller
MAP_STOCK = bytes.fromhex('2de9 f041')              # push.w {r4-r8, lr}
MIDI = 0x28d9b39a                   # in 0x28d9b120 (MIDI CC 75-77 set the Edit view's knobs): the read of the mapped parameter
MIDI_READ = 0x28e11338              # its stock target, MIDI_READ in src/m4/di_blend.s
SEL = 0x28d96030                    # (ui, shown, special, model, [sp] info words, [sp + 12] &out): controller assignment's UI map
SEL_STOCK = bytes.fromhex('f0b5 85b0')              # push {r4-r7, lr}; sub sp, #0x14
PICK = 0x28dbc47c                   # in 0x28dbc418 (the Controller Assign page's refresh): its call of SEL
FIND = 0x28dd2472                   # in 0x28dd1978 (a footswitch jumps to its assigned parameter): the resolve in its UI search
FIND_CHECK = 0x28e0f610             # its stock target, FIND_CHECK in src/m4/di_blend.s
REDRAW = 0x28dc094c                 # in 0x28dc06b0 (a parameter's new value redraws its knob): the call before its index check
REDRAW_CHECK = 0x28e0268c           # its stock target, REDRAW_CHECK in src/m4/di_blend.s
OUTPUT = 'HelixStomp_AppDSPFlowOutputMain'
OUT_PRESET = 517                    # its preset ID, OUT_PRESET in src/m4/di_blend.s
KNOB_INDEX = 3                      # the knob's parameter index (slot 4), KNOB_INDEX in src/m4/di_blend.s


def preset_id(p, name):
    """The preset ID of Entry 3's model `name` in Entry 0's Table 1."""
    A = pa.e0_device(p.segs)
    tab1 = p.u32(A.TAB1_BASE_PTRS[0])
    _, n = pa._decode_thumb_movw(p.read(A.TAB1_CNT_INSN, 4))
    e3 = p.entry(3).read(0, len(p.entry(3).data))
    name_idx = next(m['words'][2] for m in pa.parse_entry3_full(e3)['models'] if m['name'] == name)
    ids = [pid for i in range(n) for idx, pid, _, _ in [struct.unpack('<IHHI', p.read(tab1 + 12 * i, 12))] if idx == name_idx]
    assert len(ids) == 1, f'{len(ids)} Table 1 rows for {name}'
    return ids[0]


def apply(p):
    if preset_id(p, OUTPUT) != OUT_PRESET:
        raise SystemExit(f'di_blend: {OUTPUT} has preset ID {preset_id(p, OUTPUT)}, not {OUT_PRESET} (src/m4/di_blend.s)')
    hook = p.own_entry(SET_PARAM, SET_PARAM_STOCK, 'the send of one parameter of a node to the DSP')
    load = p.own_entry(LOAD_END, LOAD_END_STOCK, 'the end of the value loops of a preset entry applied to a block')
    view = p.own_entry(VIEW_INFO, VIEW_INFO_STOCK, "the Edit view's info of a block")
    block = p.own_entry(BLOCK_INFO, BLOCK_INFO_STOCK, "the info of a block")
    info = p.own_entry(INFO, INFO_STOCK, "the info of a path's Input or Output node")
    remap = p.own_entry(MAP, MAP_STOCK, "the Edit view's UI index to a parameter's index")
    sel = p.own_entry(SEL, SEL_STOCK, "controller assignment's UI index to a parameter's index")
    m = p.module('src/m4/di_blend.s')
    for owned, handler in ((hook, 'db_set'), (view, 'db_view'), (block, 'db_view'), (info, 'db_info'), (remap, 'db_map'), (sel, 'db_sel')):
        a = pm.Asm(p.next())
        a.movw_movt(12, owned.stock | 1)
        a.bw(m[handler])
        owned.to(p.add(a.bytes()))
    p.own_call(MIDI, MIDI_READ, 'the MIDI knob read of the Edit view', m['db_midi'])
    p.own_call(PICK, SEL, "the Controller Assign page's map of its knob", m['db_pick'])
    p.own_call(FIND, FIND_CHECK, "a footswitch's search for its parameter's knob", m['db_find'])
    p.own_call(REDRAW, REDRAW_CHECK, "the Edit view's redraw of a changed parameter's knob", m['db_redraw'])
    a = pm.Asm(p.next())
    a.bl(m['db_load'])                  # lr is free there: the function saved its own
    a.bw(load.stock)
    load.to(p.add(a.bytes()))

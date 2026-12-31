"""More blocks: EXTRA more block objects, bound to the SHARC's unused standard FX slots fx.5.., so a preset holds up to 8 + EXTRA
blocks (src/m4/more_blocks.s). A general kind takes objects 0..4, then an added one, then a typed one 5..7, so the typed ones stay
free for amp-class blocks and no amp evicts an effect. A serial preset (its routing byte | 0x10) runs row B after row A: row B's
slots are bound to the SHARC positions post.0..7 and the split and join members are skipped, and its Merge stays at the end. The
Lower Knob on the Output block turns a preset serial or parallel in place under stock's mute, the Merge going to the end first when
it turns serial, and a serial preset's Output is titled Serial Main L/R. A tail preset (| 0x20) runs row B's cells past the Merge
after row A's tail, on post.M..7, with its Merge (after column 4..7) pinned: the move engine, the Merge's insert, the slot model's
rebuild and the Path knob leave it where it is. The Lower Knob on the Merge turns a parallel preset tail and back in place, under
the same mute, the Merge going to the end first when row B's tail holds a block; its Merge is titled Mixer + Serial. The Edit view
and the Home view draw both rows, a serial preset as one chain and a tail preset as one past the Merge. The Upper Knob steps every
cell of both rows in a serial preset, a tail preset's in its signal's order; in a parallel one with a split, both rows' cells in
the columns row B's line is drawn through (from the Split's to the Merge's) and stock's one cell in the others. The move mode keeps
the selected block in its row. HX Edit's whole-preset write is refused while it would drop row B (a block there and two in a
column, or a serial or tail preset, and the preset written has neither), and so is its move onto a taken cell or, in a tail preset, from or to row B's tail; its preset
select is run by the UI task, as a MIDI Program Change's. Global Settings > More Blocks (0xf5), Off by default: Off, a preset with
one block a column and no serial flag steps, moves and turns as stock, while a preset that needs both rows still shows and steps
them and every preset opens and plays as saved. In every web page build. HX Stomp only: an HX Stomp XL build leaves it out
(STOMP_ONLY)."""

import patch_menu as pm
from features import Setting

FLAG = 'HX_MORE_BLOCKS'
MODULE = 'src/m4/more_blocks.s'
STOMP_ONLY = True                   # left out of HX Stomp XL builds: its hook sites are the HX Stomp's alone
TITLE = 'More Blocks'
SETTINGS = (     # a label's last line shows on top
    Setting('enabled', b'Blocks\nMore', (b'Off', b'On')),
)
EXTRA = 8           # 1..8: the SHARC has 13 standard FX slots (fx.0..fx.12) and stock binds 5

INIT_SITE, INIT_STOCK = 0x28df66f6, bytes.fromhex('cc4b 0393')          # ldr r3,[pc,#0x330]; str r3,[sp,#0xc]
ALLOC_SITE, ALLOC_STOCK = 0x28df4d36, bytes.fromhex('95f8c40a')         # ldrb.w r0,[r5,#0xac4]: the general kinds' scan
CLEAR_FN, CLEAR_STOCK = 0x28df4a98, bytes.fromhex('2de9f041')           # push.w {r4-r8,lr}
RC_BOUND, RC_BOUND_STOCK = 0x28df9b2c, bytes.fromhex('0cf1030e')        # add.w lr,ip,#3
RC_MAP, RC_MAP_STOCK = 0x28df9b38, bytes.fromhex('9c45 ccbf 9146 05eb0209')   # cmp ip,r3; ite gt; movgt sb,r2; addle.w sb,r5,r2
RC_TAIL, RC_TAIL_STOCK = 0x28df9c9a, bytes.fromhex('c0f8986a')          # str.w r6,[r0,#0xa98]
TOTAL_CALL, TOTAL_FN = 0x28dfa97c, 0x28dfa31c
LOAD_CALL, APPLY_FN = 0x28deb1d4, 0x28e024e0                            # the blocks section's apply, r2 the decoded grid image
PARAM_SITE, PARAM_FN = 0x28df35ee, 0x28da82c0                           # b.w: 0x28df35e8's tail call, every app-parameter send
SAVE_SITE, SAVE_STOCK = 0x28e0903c, bytes.fromhex('5b78 2370')         # ldrb r3,[r3,#1]; strb r3,[r4]: the export's routing byte
OUTPUT_FN, OUTPUT_STOCK = 0x28e0a2fc, bytes.fromhex('2de9f04f')        # push.w {r4-r11,lr}: the output setter
MERGE_FN, MERGE_STOCK = 0x28e09570, bytes.fromhex('2de9f04f')          # push.w {r4-r11,lr}: the Merge's insert
KNOB_SITE, KNOB_STOCK = 0x28dbff78, bytes.fromhex('092c d5d0 132c d3d0')   # cmp r4,#9; beq; cmp r4,#0x13; beq: the Lower Knob's turn
TITLE_CALL, COPY_FN = 0x28dbee34, 0x28daadb0                             # the Output's title, copied from "Output Main L/R"
MIXER_TITLE_CALL = 0x28dbed80                                            # the Merge's, from "Mixer"
INZ_CALL, INZ_FN = 0x28e0016e, 0x28df5868                               # Guitar In-Z's Auto: the first block's value
STEP_FN, STEP_STOCK = 0x28dd3b64, bytes.fromhex('f0b5 83b0')            # push {r4-r7,lr}; sub sp,#0xc: the Edit view's block step
LAYOUT_FN, LAYOUT_STOCK = 0x28dc1634, bytes.fromhex('2de9f043')         # push.w {r4-r9,lr}: the Edit view's top half layout
PICTURES_FN, PICTURES_STOCK = 0x28dc18f0, bytes.fromhex('2de9f04f')     # push.w {r4-r11,lr}: its slot pictures
EDIT_PAINT_FN, EDIT_PAINT_STOCK = 0x28dc27f8, bytes.fromhex('2de9f84f') # push.w {r3-r11,lr}: its paint
HOME_LAYOUT_FN, HOME_LAYOUT_STOCK = 0x28dc9638, bytes.fromhex('2de9f04f')   # push.w {r4-r11,lr}: the top view's layout
HOME_PICTURES_FN, HOME_PICTURES_STOCK = 0x28dc98ec, bytes.fromhex('f8b5 0446')   # push {r3-r7,lr}; mov r4,r0: its slot pictures
HOME_PAINT_FN, HOME_PAINT_STOCK = 0x28dca358, bytes.fromhex('2de9f84f') # push.w {r3-r11,lr}: its paint
MOVE_FN, MOVE_STOCK = 0x28dd3468, bytes.fromhex('2de9f04f')            # push.w {r4-r11,lr}: the move mode's step
PATH_KNOB_FN, PATH_KNOB_STOCK = 0x28dd3e2c, bytes.fromhex('2de9f04f')  # push.w {r4-r11,lr}: the move mode's Path knob
PATH_ROW_CALLS, ROW_FN = (0x28dbf4e6, 0x28dbf502), 0x28dd2a74          # the Path knob's value and position: the column's row
SET_BLOCK_FN, SET_BLOCK_STOCK = 0x28e0fba0, bytes.fromhex('2de9f043')  # push.w {r4-r9,lr}: a block set on a cell (UI, HX Edit)
HX_LOAD_CALL, LOAD_FN = 0x28e1c1c2, 0x28df03a8                         # 0x15's load of a whole preset, once gathered
HX_MOVE_CALL, MOVE_BLOCK_FN = 0x28e1c4b2, 0x28e030bc                   # 0x2b's move
HX_SELECT_CALL, SELECT_FN = 0x28e1b308, 0x28df02fc                     # 0x14's select of a stored preset, on the USB task
ENGINE_FN, ENGINE_STOCK = 0x28df781c, bytes.fromhex('2de9f04f')        # push.w {r4-r11,lr}: the move engine
NORM_CALL, NORM_FN = 0x28dd2c70, 0x28e041e0                             # the slot model's rebuild asks for the Merge past row B
SPLIT_GONE_CALLS, SPLIT_GONE_FN = (0x28df568a, 0x28df7ae2), 0x28df3f14  # the Split's removal, once row B is empty


DSP_METER = 'src/m4/dsp_meter.s'    # built before this one (same ORDER, name first): its numbers go on the row-A blocks too


def dsp_meter(p):
    """dsp_meter's number(), cost_of() and read_settings(), or 0s when the build has no DSP meter."""
    dsp = p.modules.get(DSP_METER)
    return {k: dsp[f] | 1 if dsp else 0 for k, f in (('number', 'number'), ('cost', 'cost_of'), ('settings', 'read_settings'))}


def inc(dsp, **stock):
    assert 1 <= EXTRA <= 8, 'EXTRA is 1..8: fx.5..fx.12'
    return {'more_blocks.inc': '@ more_blocks.inc - generated by tools/features/more_blocks.py\n' + f'.equ EXTRA, {EXTRA}\n' +
                               ''.join(f'.equ {k.upper()}_STOCK, {v | 1:#x}\n' for k, v in stock.items()) +
                               ''.join(f'.equ DSP_{k.upper()}, {v:#x}\n' for k, v in dsp.items())}


def detour(p, site, stock, handler, what, pad=0):
    p.expect(site, stock, what)
    p.put(site, pm.thumb_bw(site, handler) + b'\x00\xbf' * pad, what)


def apply(p):
    output = p.own_entry(OUTPUT_FN, OUTPUT_STOCK, 'block objects: the output setter refuses the Merge down in a serial preset')
    merge = p.own_entry(MERGE_FN, MERGE_STOCK, 'block objects: a serial preset keeps its Merge at the end')
    step = p.own_entry(STEP_FN, STEP_STOCK, 'block objects: the Edit view steps row A, then row B')
    move = p.own_entry(MOVE_FN, MOVE_STOCK, 'block objects: the move mode moves the selected block within its row')
    path_knob = p.own_entry(PATH_KNOB_FN, PATH_KNOB_STOCK, 'block objects: the Path knob leaves a taken cell alone')
    engine = p.own_entry(ENGINE_FN, ENGINE_STOCK, 'block objects: a tail preset\'s Merge stays where the move engine would move it')
    m = p.module(MODULE, inc=inc(dsp_meter(p), output=output.stock, merge=merge.stock, step=step.stock, move=move.stock,
                                 path_knob=path_knob.stock, engine=engine.stock))
    output.to(m['mb_output_guard'])
    merge.to(m['mb_merge'])
    step.to(m['mb_step'])
    move.to(m['mb_move'])
    path_knob.to(m['mb_path_knob'])
    engine.to(m['mb_engine'])
    p.chain_entry(SET_BLOCK_FN, SET_BLOCK_STOCK, after=m['mb_added'])
    p.own_call(HX_LOAD_CALL, LOAD_FN, 'block objects: HX Edit\'s whole-preset write refused while it would drop row B', m['mb_hx_load'])
    p.own_call(HX_MOVE_CALL, MOVE_BLOCK_FN, 'block objects: HX Edit\'s move refused onto a taken cell', m['mb_hx_move'])
    p.own_call(HX_SELECT_CALL, SELECT_FN, 'block objects: HX Edit\'s preset select run by the UI task', m['mb_hx_select'])
    for site in PATH_ROW_CALLS:
        p.own_call(site, ROW_FN, 'block objects: the Path knob shows the selected block\'s row', m['mb_path_row'])
    detour(p, INIT_SITE, INIT_STOCK, m['mb_init'], 'block objects: init binds the added ones after the looper')
    detour(p, ALLOC_SITE, ALLOC_STOCK, m['mb_alloc'], 'block objects: a general kind takes 0..4, then an added one, then 5..7')
    p.chain_entry(CLEAR_FN, CLEAR_STOCK, before=m['mb_clear'], after=m['mb_bind'])
    p.expect(RC_BOUND, RC_BOUND_STOCK, 'block objects: the resource count bound')
    p.put(RC_BOUND, bytes([0x0c, 0xf1, 3 + EXTRA, 0x0e]), 'block objects: the resource count bound, [0xac4] + 3 + EXTRA')
    # a b.w: lr holds the loop's bound, which the 26 copies of the loop tail compare with
    detour(p, RC_MAP, RC_MAP_STOCK, m['mb_rc_map'], 'block objects: the resource count turn -> object', pad=3)
    detour(p, RC_TAIL, RC_TAIL_STOCK, m['mb_rc_tail'], 'block objects: poly-pitch blocks in the added objects')
    p.chain_bl(TOTAL_CALL, TOTAL_FN, after=m['mb_total'])
    p.chain_bl(LOAD_CALL, APPLY_FN, before=m['mb_load'], after=m['mb_loaded'])
    p.own_call(NORM_CALL, NORM_FN, 'block objects: a tail preset\'s row-B tail stays past its Merge', m['mb_norm'])
    for site in SPLIT_GONE_CALLS:
        p.chain_bl(site, SPLIT_GONE_FN, after=m['mb_split_gone'])
    p.own_call(PARAM_SITE, PARAM_FN, 'block objects: splitToLower and joinToLower 0 in a serial preset or an empty span',
               m['mb_param'])
    detour(p, SAVE_SITE, SAVE_STOCK, m['mb_save'], 'block objects: the serial flag in the exported routing byte')
    detour(p, KNOB_SITE, KNOB_STOCK, m['mb_lower_knob'], 'block objects: the Lower Knob turns serial (Output) or tail (Merge)', pad=2)
    p.own_call(TITLE_CALL, COPY_FN, 'block objects: a serial preset\'s Output titled Serial Main L/R', m['mb_title'])
    p.own_call(MIXER_TITLE_CALL, COPY_FN, 'block objects: a tail preset\'s Merge titled Mixer + Serial', m['mb_mixer_title'])
    p.own_call(INZ_CALL, INZ_FN, 'block objects: In-Z Auto takes a tail preset\'s row-A tail before its row-B tail', m['mb_inz'])
    p.chain_entry(LAYOUT_FN, LAYOUT_STOCK, after=m['mb_rows'])
    p.chain_entry(PICTURES_FN, PICTURES_STOCK, after=m['mb_rows'])
    p.chain_entry(EDIT_PAINT_FN, EDIT_PAINT_STOCK, before=m['mb_rows_erase'], after=m['mb_rows_draw'])
    p.chain_entry(HOME_LAYOUT_FN, HOME_LAYOUT_STOCK, after=m['mb_home_rows'])
    p.chain_entry(HOME_PICTURES_FN, HOME_PICTURES_STOCK, after=m['mb_home_rows'])
    p.chain_entry(HOME_PAINT_FN, HOME_PAINT_STOCK, before=m['mb_home_erase'], after=m['mb_home_draw'])

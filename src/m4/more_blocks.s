@ more_blocks.s - EXTRA more block objects E[0..EXTRA-1], bound to the SHARC's unused standard FX slots fx.5.. (tools/features/more_blocks.py).
@ Stock keeps nine objects in the one path struct (general 0..4, typed 5..7 lent to effects, 8 the Looper's), so a preset holds 8
@ blocks. A general kind takes 0..4, then an added object, and only then a typed object 5..7: the typed ones stay free for the
@ amp-class kinds, so no amp has to evict an effect (stock's eviction does not send the moved block's parameters to the SHARC).
@ A serial preset (routing byte | 0x10) runs row B after row A: its eight slots are bound to the SHARC positions post.0..7
@ instead of lower.0..7, and the split and join members are skipped (splitToLower and joinToLower 0), as in a stock serial preset.
@ Row A's own blocks then never reach post.0..7: the Merge stays at the end. The Lower Knob on the Output block turns a preset
@ serial (right) or parallel (left) in place, under stock's mute: turning serial, the Merge goes to the end first; then row B's
@ blocks move to their new nodes as the clear's bind moves a kept looper. A refused send stops the switch where stock's move
@ stops, the preset keeping its mode; a load binds row B for the preset even after one.
.syntax unified
.thumb
.include "more_blocks.inc"          @ EXTRA (1..8)
.include "hxtra.inc"                @ SETTING_MORE_BLOCKS_ENABLED, HXTRA_SETTING_GET

.equ OBJ, 0x9f4                     @ a block object, as the path struct's nine
.equ FX5, 0xfef                     @ Entry 3 string 'fx.5'; fx.5 + i up to 'fx.12' (0xff6)
.equ HARNESS, 0x915                 @ HD2_AppFxHarnessMono, the alternative init selects in fx.0..fx.4
.equ BYPASS_MODE, 0x919
.equ MODEL_SLOT, 0x916
.equ IN_USE, 0x24                   @ bit 0: claimed
.equ KIND, 0x28
.equ SHELL, 0x2c
.equ CONTAINER, 0x30
.equ COST, 0x44
.equ MODEL, 0x54

.equ FIND, 0x28df3559               @ (graph, parent, type id, &handle) -> <0 when absent
.equ SELECT, 0x28df3595             @ (graph, container, alternative id, &alt, [sp] 0)
.equ ACTIVATE, 0x28df35d9           @ (graph, container, alt)
.equ FIND_PARAM, 0x28df35a1         @ (graph, node, id, &out)
.equ MEMSET, 0x28e24b79             @ (dst, byte, n)
.equ FREE, 0x28dfcee5               @ (ctx, handle, with_looper, &out, [sp] &out2): the clear's per-object free

.equ INIT_CONT, 0x28df66fb          @ init after the looper's bind and the two instructions mb_init redoes
.equ INPUT_IDS, 0x28e3db50          @ the literal of the ldr r3 the b.w took
.equ CLAIM, 0x28df4fd5              @ allocator: claim r4 (r3 its flags), return it
.equ NONE, 0x28df505f               @ allocator: return 0
.equ LEND, 0x28df5023               @ allocator: a general kind takes a free typed object 5..7
.equ RC_BODY, 0x28df9b43            @ resource count: the turn's body, sb the object
.equ RC_STORES, 0x28df9c9f          @ resource count: the stores after the first

.equ PATH, 0x2843ef18               @ the one path struct, [dsp + 0x43fc]
.equ LOWER_SLOTS, 0x9e8             @ table 2 (row B): slot k's position node at +0x14k, its disable parameter at +0xc
.equ POST_SLOTS, 0x944              @ table 3 (after the Merge): the same for post.0..7
.equ SLOT, 0x14
.equ SPLIT_TO_LOWER, 0xae8          @ app parameter handles
.equ JOIN_TO_LOWER, 0xaec
.equ SPLIT_CACHE, 0x69c             @ the last value each setter was asked for, which it does not send again
.equ JOIN_CACHE, 0x7f4
.equ APP_PARAM, 0x28da82c1          @ (root, handle, &{u8 type, u32 value}): the app-parameter send 0x28df35e8 tail-calls
.equ SAVE_CONT, 0x28e09041          @ the export after it stores the routing byte
.equ SERIAL_FLAG, 0x10              @ in the routing byte (key 0, field 0x15); stock writes 0..4 there and never reads it back
.equ SPLIT_KIND, 1                  @ the path struct's byte: 0 with no split, as with row B empty
.equ SLOT_BLOCK, 4                  @ a position slot's block object, 0 when empty
.equ SLOT_ROOT, 8                   @ a position slot's pointer to the pointer to the path, whose +0xac8 is the parameters' root
.equ SLOT_DISABLE, 0xc
.equ ROOT_ID, 0xac8
.equ BLOCK_DSP, 0x30                @ a block object's DSP handle
.equ SEND, 0x28df35e9               @ (context, root, handle, &{u8 type, u32 value}), as stock sends a slot's disable (0x28df37e2)
.equ ATTACH, 0x28df35e1             @ (context, node, DSP handle), as stock puts a block on a slot's node (0x28df3846)

.equ KNOB_NEXT, 0x28dbff81          @ the Lower Knob's turn for any other block
.equ KNOB_RETURN, 0x28dbff29        @ the turn's return
.equ PAGE_DRAW, 0x28dbfac5          @ (view, 0): the Edit view's page drawn again, the title among it, and a paint asked for
.equ MODEL_LOCK, 0x28e07845         @ (0): the block model's lock, as the Edit view's selection takes it
.equ MODEL_UNLOCK, 0x28e0785d
.equ OUTPUT_A, 9                    @ block IDs: the Output, and path B's output (the Merge)
.equ OUTPUT_B, 0x13
.equ COPY, 0x28daadb1               @ (dst, src, n): the title's copy
.equ OUTPUT_TITLE, 0x28e3a764       @ "Output Main L/R"; the same copy takes "Input USB 5/6" (0x28dbee8e)
.equ SET_SPLIT, 0x28df57f9          @ (context, path, value): splitToLower sent and cached, unless the cache holds it already
.equ SET_JOIN, 0x28df5831           @ (context, path, value): joinToLower, the same
.equ LOAD_EDIT_BUFFER, 0x28df03a9   @ (blob, length): 0x15's load, with its notices
.equ MERGE_END, 8                   @ the Merge's position after column 8 (the preset's 9); 9 takes it down, path B to its own output
.equ MUTE, 0x28dfa435               @ (context, path, 1 or 0): stock's counted mute around its load (0x28e0e602) and its Merge's
                                    @ moves (0x28df7208); the first 1 waits 11 ms (0x2af8 to 0x28e24c58), the last 0 sends it off
.equ ENGINE_CONTEXT, 0x43fc         @ the context's place in the engine, which the Merge's insert takes
.equ ENGINE_MERGE, 0xa74            @ the engine's copy of path 0's Merge: given as the block, the insert moves it and makes none
.equ SELECTED, 0x28df0281           @ (0) -> the selected block's ID
.equ PICK, 0x28df0285               @ (ID, 0): select the block, and post the change to the views
.equ SLOT_FILL, 0x28dd2b49          @ (slot model, path): the slot model read again from the block model, as the UI does after a load
.equ EDIT_TOP, 0x281282f8           @ the Edit view's top half, whose layout and slot pictures its handler sets up (0x28dc21f8)
.equ ROWS_LAYOUT, 0x28dc1635        @ (top half): its layout, and its slot pictures, each followed by mb_rows
.equ ROWS_PICTURES, 0x28dc18f1
.equ REPAINT, 0x28db8509            @ (views, page): the UI loop's paints asked for; PAGE_DRAW asks for the page's (0, 1) only
.equ EDITED_SET, 0x28d95fd5         @ (1): stock's edited mark, as an edit sets it: the E by the name, drawn again where shown
.equ SNAKE_N, 18

.equ SLOT_MODEL, 0x2812c590         @ the slot model: [+0x23] a split, [+0x27+k] row A's column k off, [+0x2f+k] row B's,
.equ SLOT_SPLIT, 0x23               @ [+0x37+k] row A's category, [+0x3f+k] row B's
.equ SLOT_SPLIT_COL, 0x21           @ the column the Split comes before, and the one the Merge comes after (7: none)
.equ SLOT_MERGE_COL, 0x22
.equ SLOT_OFF_A, 0x27
.equ SLOT_OFF_B, 0x2f
.equ SLOT_CAT_A, 0x37
.equ SLOT_CAT_B, 0x3f
.equ SLOT_PICTURES, 0x28e3a8c0      @ six per category: 0 on, +1 off; +4 selected, +2 selected while a block moves
.equ EDIT_STATE, 0x28128270         @ [+0x5c] the Edit view's mode: 1 and 2 while a block moves
.equ CAT_LOOPER, 0x12               @ its on and off come from the looper (0x28de86c0(0x28d9609c()))
.equ LOOPER_OBJ, 0x28d9609d
.equ LOOPER_ON, 0x28de86c1
.equ W_LOCK, 0x28e24971             @ the widget lock
.equ W_UNLOCK, 0x28e24ae9
.equ IMG_INIT, 0x28e24ab1           @ (widget, node)
.equ IMG_ANCHOR, 0x28e24aa9         @ (widget, 4): centred
.equ IMG_SET, 0x28e24c19            @ (widget, picture)
.equ IMG_POS, 0x28e24c69            @ (widget, x, y)
.equ IMG_SHOW, 0x28e24a99           @ (widget, visible)
.equ IMG_ERASE, 0x28e24b69          @ (fb, fb, widget)
.equ IMG_DRAW, 0x28e24a01
.equ EDIT_SLOTS, 0x4a4              @ the Edit view top half's eight slot widgets, 0x24 each
.equ IMG, 0x24
.equ NODE, 0x28
.equ NODE_DIRTY, 0x24               @ a widget is erased and drawn only while its node's byte is 1
.equ SLOT_X0, 41                    @ column k at x 41 + 34k
.equ SLOT_DX, 34
.equ ROW_A_Y, 0xb5                  @ with a split; 0xa5 without
.equ ROW_ALONE_Y, 0xa5
.equ ROW_B_Y, 0x95
.equ HOME_PICTURES, 0x28e3abdc      @ the top view's slot pictures, six per category as the Edit view's
.equ HOME_X0, 90                    @ the top view's column k at x 90 + 20k
.equ HOME_DX, 20
.equ HOME_A_Y, 0x93                 @ with a split; 0x8d without; row B at 0x85
.equ HOME_ALONE_Y, 0x8d

.equ RECT_INIT, 0x28e24989          @ (widget, node): a rectangle
.equ RECT_LAYER, 0x28e24a19         @ (widget, 6), as the stock lines
.equ RECT_COLOR, 0x28e24b99         @ (widget, 0xRRGGBB)
.equ RECT_POS, 0x28e24af1           @ (widget, x, top)
.equ RECT_SIZE, 0x28e24b29          @ (widget, w, h)
.equ RECT_SHOW, 0x28e24b01          @ (widget, visible)
.equ RECT_ERASE, 0x28e24b41         @ (fb, fb, widget)
.equ RECT_DRAW, 0x28e24b59
.equ RECT, 0x1c
.equ LINE_GREY, 0x666666
.equ EDIT_ROW_B_LINE, 0x224         @ the Edit view's row-B line (a rectangle); row A's is at +0x208, x 19..301
.equ EDIT_SPLIT_ICON, 0x290         @ the Split's and the Merge's pictures and dots
.equ EDIT_SPLIT_DOT, 0x40c
.equ EDIT_MERGE_ICON, 0x2b4
.equ EDIT_MERGE_DOT, 0x430
.equ EDIT_OUTPUT_ICON, 0x34c        @ at (0x136, 0xb5)
.equ OUTPUT_X, 0x136
.equ Z_LEFT, 22                     @ the left turn, clear of the Input's picture and B1
.equ Z_RIGHT, 299                   @ the right turn, at the end of row A's line (x 19 + 282)
.equ Z_GAP_TOP, 0xa6                @ the line between the rows: rows 0xa4..0xa5, clear of both rows' pictures
.equ ROW_A_LINE_TOP, 0xb6
.equ ROW_B_LINE_TOP, 0x96
.equ HOME_Z_LEFT, 80                @ the top view's chain: between the Input (x 72) and B1 (x 90)
.equ HOME_Z_RIGHT, 247              @ the end of row A's line
.equ HOME_A_LINE_TOP, 0x94          @ rows 0x93, 0x8c (between the rows' pictures at 0x93 and 0x85) and 0x85
.equ HOME_GAP_TOP, 0x8d
.equ HOME_B_LINE_TOP, 0x86
.equ HOME_B_Y, 0x85
.equ HOME_ROW_B_LINE, 0x3b4         @ the top view's row-B line (a rectangle); row A's is at +0x398
.equ HOME_SPLIT_ICON, 0x420         @ its Split's and Merge's pictures, and their other pictures at the same places
.equ HOME_SPLIT_ALT, 0x59c
.equ HOME_MERGE_ICON, 0x444
.equ HOME_MERGE_ALT, 0x5c0
.equ HOME_OUTPUT_ICON, 0x4dc        @ at (0xf8, 0x93)
.equ HOME_OUTPUT_X, 0xf8
.equ DSP_MODEL, 0x28449e78          @ the DSP model's pointer, as dsp_meter reads it
.equ CURSOR_PICTURE, 0x67           @ every state of an empty slot's picture
.equ METER_NO_BLOCKS, 1             @ dsp_meter's read_settings: Edit Blocks Off
.equ RECORD, 0x54                   @ the DSP model's block records: A k at k, B k at 8 + k; [+0x14] the block's node, above
.equ RECORD_NODE, 0x14              @ NODE_MAX when the cell is empty
.equ NODE_MAX, 0x4b
.equ REFUSED, 0xfffffed0            @ -304, stock's refusal
.equ UI_BUSY, 0x2812b401            @ while it is set, 0x28d9ae88 skips the request and is not posted again; MIDI asks for none (0x28d9b0e4)
.equ REQ_SETLIST, 0x281ccaf8        @ the preset the UI task's 0x28d9ae88 selects while REQ_FLAG is set; it clears the flag after
.equ REQ_PRESET, 0x281ccaf4
.equ REQ_FLAG, 0x281ccb7f
.equ REQ_EVENT, 0x281ccb84          @ 0x28d9ae88's event
.equ CRIT_ENTER, 0x28e24a91         @ () -> the state CRIT_EXIT takes back: REQ_SETLIST and REQ_PRESET are written in between
.equ CRIT_EXIT, 0x28e249a9
.equ POST, 0x28d96801               @ (event): its callback runs on the UI task
.equ SLEEP_US, 0x28e24c59           @ (microseconds)
.equ REQ_STEP, 10000
.equ REQ_TRIES, 300                 @ 3 s
.equ LAST_PRESET, 125               @ 126 presets a setlist
.equ Z_HIDDEN, 24                   @ in a desc: after the three places (x, top, w, h)
.equ Z_ROW_B, 32                    @ row B's line: its offset in the view, x, top, w, h
.equ Z_OUTPUT, 42                   @ the Output's picture: its offset, x, y

.equ ENGINE, 0x28d92a99             @ () -> the engine the UI's block requests take
.equ ENGINE_LOCK, 0x28e0eb9d        @ (engine): held by the move mode around its requests (it nests)
.equ ENGINE_UNLOCK, 0x28e0eba1
.equ BLOCK_CHECK, 0x28e0289d        @ (engine, ID, &out): HX Edit's move checks the block first
.equ BLOCK_MOVE, 0x28e030bd         @ (engine, from, to): onto an empty cell only, as it overwrites a block there
.equ BLOCK_SWAP, 0x28e03381         @ (engine, ID): ID and ID - 1 trade places, as the move mode swaps neighbours
.equ SLOT_BUSY, 0x9c                @ the slot model's byte on which the move mode does nothing
.equ ROW_STOCK, 0x28dd2a75          @ (slot model, path, column) -> 1 when row B holds a block in the column

.thumb_func
mb_init:                            @ b.w from 0x28df66f6: r4 the path, r5 the context; init's frame at sp
    push {r4-r11, lr}
    sub sp, #12                     @ [sp] SELECT's fifth argument, [sp+4] the alternative
    adr r0, e_objs_rel
    ldr r1, [r0]
    add r0, r1
    movs r1, #0
    movw r2, #EXTRA * OBJ
    ldr r3, =MEMSET
    blx r3
    adr r6, e_objs_rel
    ldr r0, [r6]
    add r6, r0
    movs r7, #0
1:  ldr r0, [r5, #0xc]
    adds r0, #4
    ldr.w r1, [r4, #0xac8]
    movw r2, #FX5
    add r2, r7
    add.w r3, r6, #CONTAINER
    ldr r12, =FIND
    blx r12
    cmp r0, #0
    blt 9f
    movs r0, #0
    str r0, [sp]
    ldr r0, [r5, #0xc]
    adds r0, #4
    ldr r1, [r6, #CONTAINER]
    movw r2, #HARNESS
    add r3, sp, #4
    ldr r12, =SELECT
    blx r12
    cmp r0, #0
    blt 9f
    ldr r0, [r5, #0xc]
    adds r0, #4
    ldr r1, [r6, #CONTAINER]
    ldr r2, [sp, #4]
    ldr r12, =ACTIVATE
    blx r12
    cmp r0, #0
    blt 9f
    movw r0, #HARNESS
    str r0, [r6, #SHELL]
    ldr r0, [r5, #0xc]
    adds r0, #4
    ldr r1, [r6, #CONTAINER]
    movw r2, #BYPASS_MODE
    add.w r3, r6, #0x4c
    ldr r12, =FIND_PARAM
    blx r12
    cmp r0, #0
    blt 9f
    ldr r0, [r5, #0xc]
    adds r0, #4
    ldr r1, [r6, #CONTAINER]
    movw r2, #MODEL_SLOT
    add.w r3, r6, #0x34
    ldr r12, =FIND
    blx r12
    cmp r0, #0
    blt 9f
    adds r7, #1
    addw r6, r6, #OBJ
    cmp r7, #EXTRA
    blo 1b
9:  adr r0, e_live
    str r7, [r0]                    @ E[0..e_live-1] are bound; a failure leaves the rest unused, and the boot goes on
    adr r0, lower_set               @ row B's own binding, bound by now, for parallel presets
    addw r1, r4, #LOWER_SLOTS
    movs r2, #8
2:  ldr r3, [r1]
    str r3, [r0], #4
    ldr r3, [r1, #0xc]
    str r3, [r0], #4
    adds r1, #SLOT
    subs r2, #1
    bne 2b
    add sp, #12
    pop {r4-r11, lr}
    ldr r3, =INPUT_IDS              @ the two instructions the b.w took: ldr r3, =0x28e3db50; str r3, [sp, #0xc]
    str r3, [sp, #0xc]
    ldr pc, =INIT_CONT

.ltorg
.balign 4
e_live:                             @ how many E objects init bound
    .word 0
e_objs_rel:                         @ e_objs from here: the code before e_objs has grown past an adr's reach
    .word e_objs - e_objs_rel

.thumb_func
mb_alloc:                           @ b.w from 0x28df4d36 (a general kind): 0..[0xac4]-1, then the added objects, then stock's lending
    ldrb.w r0, [r5, #0xac4]         @ the instruction the b.w took
    add.w r4, r5, #0xaf0
    cbz r0, 2f
1:  ldr r3, [r4, #IN_USE]
    lsls r2, r3, #31
    bpl 4f
    addw r4, r4, #OBJ
    subs r0, #1
    bne 1b
2:  adr r4, e_objs_rel
    ldr r0, [r4]
    add r4, r0
    ldr r0, e_live
3:  cbz r0, 5f
    ldr r3, [r4, #IN_USE]
    lsls r2, r3, #31
    bpl 4f
    addw r4, r4, #OBJ
    subs r0, #1
    b 3b
4:  ldr pc, =CLAIM
5:  ldr pc, =LEND

.thumb_func
mb_clear:                           @ before the clear 0x28df4a98 (r0 the context, r1 the path, r2 with_looper): frees each E block
    push {r4-r7, lr}
    sub sp, #0x1c                   @ as the clear's frame: [sp] &out2 = sp+0xf, &out = sp+0x10
    mov r6, r0
    mov r7, r2
    adr r4, e_objs_rel
    ldr r5, [r4]
    add r4, r5
    ldr r5, e_live
1:  cbz r5, 3f
    ldr r3, [r4, #IN_USE]
    lsls r3, r3, #31
    bpl 2f
    add r3, sp, #0xf
    str r3, [sp]
    ldr r1, [r4]                    @ the block's node handle
    add r3, sp, #0x10
    mov r2, r7
    mov r0, r6
    ldr r12, =FREE
    blx r12
2:  addw r4, r4, #OBJ
    subs r5, #1
    b 1b
3:  add sp, #0x1c
    pop {r4-r7, pc}

.thumb_func
mb_rc_map:                          @ b.w from 0x28df9b38, each turn k (r3) of the resource count: sb the object
    cmp r3, r12                     @ r12 [0xac4], r2 path+0xaf0+0x9f4*k, r5 0x9f4*(5-[0xac4]); lr the loop's bound: keep it
    blt 1f
    add.w r1, r12, #3
    cmp r3, r1
    bge 2f
    add.w r9, r5, r2                @ typed 5..7, as stock
    ldr pc, =RC_BODY
1:  mov r9, r2                      @ general 0..4, as stock
    ldr pc, =RC_BODY
2:  subs r1, r3, r1                 @ E[k - [0xac4] - 3]
    movw r9, #OBJ
    mul r9, r1, r9
    adr r1, e_objs_rel
    add r9, r1
    ldr r1, [r1]
    add r9, r1
    ldr pc, =RC_BODY

.equ POLY_N, 9
.thumb_func
mb_rc_tail:                         @ b.w from 0x28df9c9a: r0 the path, r3 the poly-pitch blocks of objects 0..7; adds E's to r3
    adr r1, e_objs_rel              @ r1, r2, r5, r9, r12 and lr are free here: the stores that follow end the function, which pops r5 and r9
    ldr r2, [r1]
    add r1, r2
    movs r2, #EXTRA
1:  ldr r12, [r1, #IN_USE]
    tst r12, #1
    beq 4f
    ldrb r12, [r1, #KIND]
    cmp r12, #1
    beq 2f
    sub r12, r12, #0x17
    cmp r12, #1
    bhi 4f
2:  ldr r12, [r1, #MODEL]
    adr r5, poly
    mov r9, #POLY_N
3:  ldrh lr, [r5], #2
    cmp lr, r12
    beq 5f
    subs r9, #1
    bne 3b
    b 4f
5:  adds r3, #1
4:  addw r1, r1, #OBJ
    subs r2, #1
    bne 1b
    str.w r6, [r0, #0xa98]          @ the store the b.w took
    ldr pc, =RC_STORES

.thumb_func
mb_total:                           @ after the DSP total 0x28dfa31c(path) at 0x28dfa97c: E's costs into [path+0xa88]
    ldr.w r3, [r0, #0xa88]
    adr r1, e_objs_rel
    ldr r2, [r1]
    add r1, r2
    movs r2, #EXTRA
1:  ldr r12, [r1, #IN_USE]
    tst r12, #1
    itt ne
    ldrne r12, [r1, #COST]
    addne r3, r12
    addw r1, r1, #OBJ
    subs r2, #1
    bne 1b
    str.w r3, [r0, #0xa88]
    bx lr

.thumb_func
mb_load:                            @ before the blocks section's apply (the bl at 0x28deb1d4): r2 the decoded grid image
    ldrb r3, [r2]                   @ its routing byte
    and r3, r3, #0xf0
    subs r3, #SERIAL_FLAG
    clz r3, r3
    lsrs r3, r3, #5                 @ 1 when serial
    adr r2, serial
    strb r3, [r2]
    bx lr

.ltorg

.thumb_func
mb_bind:                            @ after the clear 0x28df4a98 (r0 the context, r1 the path, r2 0 when the looper is kept): bind
    push {r4-r6, lr}                @ row B for this preset. A kept looper stays in its slot: where its slot's binding changes, it
    adr r2, context                 @ moves as stock's move 0x28df3798 moves a block; the restore 0x28df5ab8 leaves a looper that
    str r0, [r2]                    @ stays put where it is. A refused send binds row B all the same, as before the switch moved
    mov r5, r1                      @ it in place: the preset's blocks go where its routing asks, and its title, mb_param and a
    adr r2, serial                  @ save keep that routing; the looper stays where the send was refused, as stock's move leaves
    ldrb r6, [r2]                   @ a block it stops on
    mov r2, r6
    bl move_rows
    cmp r0, #0
    bge 9f
    mov r0, r6
    mov r1, r5
    bl bind_rows
    adr r0, bound
    strb r6, [r0]
9:  pop {r4-r6, pc}

move_rows:                          @ (context, path, serial) -> <0 when a send fails: row B bound, each block whose slot's binding
    push {r3-r9, lr}                @ changes moved as stock's move moves it: its old disable to 1, then the new node and its
    mov r4, r0                      @ disable to 0. A failed send stops it there, as stock's move stops (0x28df37e8, 0x28df384c)
    mov r5, r1
    mov r6, r2
    movs r7, #0
    movs r8, #0                     @ the slots moved, a bit each
1:  movs r3, #SLOT
    mla r9, r7, r3, r5
    addw r9, r9, #LOWER_SLOTS
    ldr r3, [r9, #SLOT_BLOCK]
    cbz r3, 3f
    cbz r6, 2f
    movs r3, #SLOT
    mla r2, r7, r3, r5
    addw r2, r2, #POST_SLOTS
    ldr r0, [r2]
    ldr r1, [r2, #SLOT_DISABLE]
    b 4f
2:  adr r2, lower_set
    add r2, r2, r7, lsl #3
    ldr r0, [r2]
    ldr r1, [r2, #4]
4:  ldr r2, [r9]
    cmp r0, r2
    bne 5f
    ldr r2, [r9, #SLOT_DISABLE]
    cmp r1, r2
    beq 3f
5:  mov r0, r4
    mov r1, r9
    movs r2, #1
    bl slot_disable
    cmp r0, #0
    blt 9f
    movs r3, #1
    lsls r3, r7
    orr r8, r8, r3
3:  adds r7, #1
    cmp r7, #8
    bne 1b
    mov r0, r6
    mov r1, r5
    bl bind_rows
    adr r2, bound
    strb r6, [r2]
    movs r7, #0
6:  movs r3, #1
    lsls r3, r7
    tst r8, r3
    beq 7f
    movs r3, #SLOT
    mla r9, r7, r3, r5
    addw r9, r9, #LOWER_SLOTS
    ldr r0, [r4, #0xc]
    adds r0, #4
    ldr r1, [r9]
    ldr r2, [r9, #SLOT_BLOCK]
    ldr r2, [r2, #BLOCK_DSP]
    ldr r3, =ATTACH
    blx r3
    cmp r0, #0
    blt 9f
    mov r0, r4
    mov r1, r9
    movs r2, #0
    bl slot_disable
    cmp r0, #0
    blt 9f
7:  adds r7, #1
    cmp r7, #8
    bne 6b
    movs r0, #0
9:  pop {r3-r9, pc}

slot_disable:                       @ (context, slot, value): the slot's disable parameter to value
    push {r4, lr}
    sub sp, #8
    movs r3, #1
    strb r3, [sp]
    str r2, [sp, #4]
    ldr r2, [r1, #SLOT_DISABLE]
    ldr r1, [r1, #SLOT_ROOT]
    ldr r1, [r1]
    ldr r1, [r1, #ROOT_ID]
    ldr r0, [r0, #0xc]
    adds r0, #4
    mov r3, sp
    ldr r12, =SEND
    blx r12
    add sp, #8
    pop {r4, pc}

.thumb_func
bind_rows:                          @ (serial, path): row B's eight slots to post.0..7 (serial) or lower.0..7
    push {r4, lr}
    addw r2, r1, #LOWER_SLOTS
    movs r3, #8
    cmp r0, #0
    bne 2f
    adr r4, lower_set
1:  ldr r0, [r4], #4                @ parallel: lower.k and disableLower.k, as init bound them
    str r0, [r2]
    ldr r0, [r4], #4
    str r0, [r2, #0xc]
    adds r2, #SLOT
    subs r3, #1
    bne 1b
    b 3f
2:  addw r4, r1, #POST_SLOTS
4:  ldr r0, [r4]                    @ serial: post.k and disablePost.k, which table 3 holds
    str r0, [r2]
    ldr r0, [r4, #0xc]
    str r0, [r2, #0xc]
    adds r2, #SLOT
    adds r4, #SLOT
    subs r3, #1
    bne 4b
3:  movs r3, #2                     @ neither 0 nor 1: the next split and join values are sent whatever was sent before
    strb.w r3, [r1, #SPLIT_CACHE]
    strb.w r3, [r1, #JOIN_CACHE]
    pop {r4, pc}

.thumb_func
mb_lower_knob:                      @ b.w from 0x28dbff78, the Lower Knob's turn: r4 the selected block's ID, r5 the Edit view, r7 the steps
    cmp r4, #OUTPUT_B
    beq 9f
    cmp r4, #OUTPUT_A
    beq 1f
    ldr pc, =KNOB_NEXT
1:  bl mb_ui_on                     @ More Blocks Off and a preset with one block a column: nothing, as stock
    cmp r0, #0
    beq 9f
    movs r6, #0                     @ r4..r9 are free: the return pops them
    cmp r7, #0
    beq 9f
    it gt
    movgt r6, #1                    @ right serial, left parallel
    adr r0, serial
    ldrb r0, [r0]
    cmp r0, r6
    beq 9f
    adr r0, context
    ldr r4, [r0]
    cmp r4, #0
    beq 9f                          @ no preset loaded yet
    movs r0, #0
    ldr r3, =MODEL_LOCK
    blx r3
    ldr r8, =PATH
    mov r0, r4
    mov r1, r8
    movs r2, #1
    ldr r3, =MUTE
    blx r3
    cmp r0, #0
    blt 4f
    adr r0, switched                @ past the mute something may move: the preset is marked edited at the end
    movs r1, #1
    strb r1, [r0]
    cmp r6, #0
    beq 1f                          @ parallel: the Merge stays at the end, where the serial preset had it
    ldrb.w r0, [r8, #SPLIT_KIND]
    cbz r0, 1f                      @ no split, no Merge
    movw r0, #ENGINE_CONTEXT
    subs r0, r4, r0
    addw r3, r0, #ENGINE_MERGE
    movs r1, #0
    adr r2, merge_end               @ up again if it was down, then a column at a time to the end, row B still on lower.0..7
    bl merge_stock
    cmp r0, #0
    blt 4f
1:  ldrb.w r7, [r8, #SPLIT_CACHE]   @ the values the preset asked for, before the bind clears the caches
    ldrb.w r9, [r8, #JOIN_CACHE]
    mov r0, r4
    mov r1, r8
    mov r2, r6
    bl move_rows
    adr r0, bound                   @ still the old binding when move_rows stopped before the bind
    ldrb r0, [r0]
    adr r1, serial
    strb r0, [r1]
    cmp r7, #1                      @ sent again, 0 while serial (mb_param); 2: none since the last bind, no split to send
    bhi 2f
    mov r0, r4
    mov r1, r8
    mov r2, r7
    ldr r3, =SET_SPLIT
    blx r3
2:  cmp r9, #1
    bhi 4f
    mov r0, r4
    mov r1, r8
    mov r2, r9
    ldr r3, =SET_JOIN
    blx r3
4:  mov r0, r4                      @ the mute off again on every way out
    mov r1, r8
    movs r2, #0
    ldr r3, =MUTE
    blx r3
    ldr r0, =SLOT_MODEL             @ the Split's and the Merge's columns where the switch left them
    movs r1, #0
    ldr r3, =SLOT_FILL
    blx r3
    movs r0, #0
    ldr r3, =MODEL_UNLOCK
    blx r3
    ldr r0, =EDIT_TOP               @ the rows laid out again: a serial preset as one chain, a parallel one with its Merge
    ldr r3, =ROWS_LAYOUT
    blx r3
    ldr r0, =EDIT_TOP
    ldr r3, =ROWS_PICTURES
    blx r3
    movs r0, #1                     @ and painted, as the handler asks after laying it out (0x28dc2206)
    movs r1, #0
    ldr r3, =REPAINT
    blx r3
    mov r0, r5
    movs r1, #0
    ldr r3, =PAGE_DRAW
    blx r3
    adr r0, switched
    ldrb r1, [r0]
    cbz r1, 9f
    movs r1, #0
    strb r1, [r0]
    movs r0, #1                     @ out of the model lock: the mark's relayout takes a lock of its own
    ldr r3, =EDITED_SET
    blx r3
9:  ldr pc, =KNOB_RETURN

.thumb_func
mb_title:                           @ the bl at 0x28dbee34: a title copied (dst, src, 0x11), the Output's or the Input's
    adr r12, bound
    ldrb r12, [r12]
    cmp r12, #0
    beq 9f
    ldr r12, =OUTPUT_TITLE
    cmp r1, r12
    bne 9f
    adr r1, serial_title
9:  ldr r12, =COPY
    bx r12

.thumb_func
mb_merge:                           @ the start of the Merge's insert 0x28e09570 (engine, path, &{u8 kind, u32 position}, block)
    adr r12, bound
    ldrb r12, [r12]
    cmp r12, #0
    beq 9f
    cmp r1, #0
    bne 9f
    ldrb r12, [r2]
    cmp r12, #6
    bne 1f
    ldr r12, [r2, #4]
    cmp r12, #MERGE_END
    beq 9f
1:  adr r2, merge_end               @ any other request, a column, the Merge moved down (9) or any other kind, goes to the end
9:
merge_stock:                        @ the insert itself, past mb_merge
    ldr r12, =MERGE_STOCK
    bx r12

.thumb_func
mb_step:                            @ the start of the Edit view's block step 0x28dd3b64 (slot model, path, steps, 1)
    cmp r1, #0                      @ a serial preset: Input, A1..A8, B1..B8, Output, empty cells too, wrapping at the ends; a
    bne 8f                          @ parallel one with a split: step_parallel; with no split: stock
    cmp r2, #0
    beq 8f
    push {r0-r3, lr}                @ More Blocks Off and a preset with one block a column: stock
    bl mb_ui_on
    mov r12, r0
    pop {r0-r3, lr}
    cmp r12, #0
    beq 8f
    adr r12, bound
    ldrb r12, [r12]
    cmp r12, #0
    bne 0f
    ldr r12, =PATH
    ldrb r12, [r12, #SPLIT_KIND]
    cmp r12, #0
    bne step_parallel
    b 8f
0:  push {r0-r3, r4-r6, lr}
    adr r5, snake
    movs r6, #SNAKE_N
    movs r0, #0
    ldr r3, =SELECTED
    blx r3
    movs r4, #0
2:  ldrb r3, [r5, r4]
    cmp r3, r0
    beq 3f
    adds r4, #1
    cmp r4, r6
    blo 2b
7:  pop {r0-r3, r4-r6, lr}         @ an ID outside the order: stock steps off it
8:  ldr r12, =STEP_STOCK
    bx r12
3:  ldr r2, [sp, #8]
    cmp r2, #0
    blt 4f
    adds r4, #1
    cmp r4, r6
    it eq
    moveq r4, #0
    b 5f
4:  subs r4, #1
    it mi
    submi r4, r6, #1
5:  ldrb r0, [r5, r4]
    movs r1, #0
    ldr r3, =PICK
    blx r3
    ldr r0, [sp]
    movs r3, #0xf                   @ as the stock step leaves the slot model after a selection
    strb r3, [r0, #0x20]
    movs r0, #0
    add sp, #16
    pop {r4-r6, pc}

step_parallel:                      @ stock's cells, one a column, and in the columns from the Split's to the Merge's, where row
    push {r0-r3, r4-r6, lr}         @ B's line is drawn, both rows' cells, empty ones too, row A's first
    movs r0, #0
    ldr r3, =SELECTED
    blx r3
    ldr r5, [sp]
    ldr r6, [sp, #8]
    subs r4, r0, #1
    cmp r4, #8
    bhs 2f
    ldrb r3, [r5, #SLOT_SPLIT_COL]
    cmp r4, r3
    blo 4f                          @ row A off the line: stock's own cell
    ldrb r3, [r5, #SLOT_MERGE_COL]
    cmp r4, r3
    bhi 4f
    adds r0, #10
    cmp r6, #0
    bgt 6f                          @ on: row B's cell below
    add r4, r5
    ldrb r4, [r4, #SLOT_CAT_B]
    cbz r4, 4f                      @ back with row B's cell empty: stock steps back from this one, which it shows
    movs r1, #0                     @ back: stock steps back from the row-B block it shows
    ldr r3, =PICK
    blx r3
    b 4f
2:  subs r4, r0, #11
    cmp r4, #8
    bhs 4f
    ldrb r3, [r5, #SLOT_SPLIT_COL]
    cmp r4, r3
    blo 4f
    ldrb r3, [r5, #SLOT_MERGE_COL]
    cmp r4, r3
    bhi 4f
    subs r0, #10
    cmp r6, #0
    ble 6f                          @ back: row A's cell above
    add r4, r5
    ldrb r4, [r4, #SLOT_CAT_B]
    cbnz r4, 4f                     @ on from a row-B block: stock steps on from it
    movs r1, #0                     @ on from row B's empty cell: stock steps on from row A's, which it shows
    ldr r3, =PICK
    blx r3
4:  ldm sp, {r0-r3}
    ldr r12, =STEP_STOCK
    blx r12
    mov r4, r0
    movs r0, #0
    ldr r3, =SELECTED
    blx r3
    cmp r6, #0
    bgt 5f
    subs r1, r0, #1                 @ back to row A's cell of a column on the line: row B's cell below it first
    cmp r1, #8
    bhs 7f
    ldrb r3, [r5, #SLOT_SPLIT_COL]
    cmp r1, r3
    blo 7f
    ldrb r3, [r5, #SLOT_MERGE_COL]
    cmp r1, r3
    bhi 7f
    adds r0, #10
    b 6f
5:  subs r1, r0, #11                @ on to a row-B block (on the line, as stock shows it): row A's cell above it first
    cmp r1, #8
    bhs 7f
    subs r0, #10
6:  movs r1, #0
    ldr r3, =PICK
    blx r3
    movs r3, #0xf
    strb r3, [r5, #0x20]
    movs r4, #0
7:  mov r0, r4
    add sp, #16
    pop {r4-r6, pc}

.ltorg
.balign 4
context:                            @ the clear's context, saved by the last load's bind: the graph is its +0xc
    .word 0
serial:                             @ the preset being loaded is serial (the low byte)
    .word 0
bound:                              @ row B is bound to post.0..7 (the low byte)
    .word 0
.balign 4
zero_value:
    .word 0, 0
merge_end:                          @ {kind 6, position 8}
    .word 6, MERGE_END
serial_title:                       @ 16 bytes at most with its NUL
    .asciz "Serial Main L/R"
snake:                              @ block IDs: Input, A1..A8, B1..B8, Output
    .byte 0, 1, 2, 3, 4, 5, 6, 7, 8, 11, 12, 13, 14, 15, 16, 17, 18, 9
.balign 4
lower_set:                          @ (node, disable parameter) of lower.0..7
    .space 8 * 8
switched:                           @ 1 from a switch's mute to its end (the low byte)
    .word 0

.balign 4
poly:                               @ the models 0x28df9b08 counts into [0xaa0] (Entry 3 string indices: L6SPB_PolyWham ...)
    .hword 0x60c, 0x621, 0x64f, 0x651, 0x65b, 0x661, 0x6f1, 0x702, 0x8a8

.thumb_func
mb_rows:                            @ after the Edit view's layout 0x28dc1634 and slot pictures 0x28dc18f0 (r0 the top half's view)
    push {r4-r11, lr}               @ stock shows one cell a column, row B's when it holds a block; a widget of ours shows the other
    sub sp, #4
    mov r11, r0
    movs r0, #0
    ldr r3, =SELECTED               @ before the widget lock, as the slot pictures take it
    blx r3
    str r0, [sp]
    ldr r3, =W_LOCK
    blx r3
    adr r0, row_widgets
    adr r1, row_nodes
    bl setup_rows
    ldr r3, =EDIT_STATE
    ldrb r3, [r3, #0x5c]
    subs r3, #1
    cmp r3, #1
    ite ls
    movls r9, #2
    movhi r9, #4                    @ the selected picture's offset
    ldr r8, =SLOT_MODEL
    adr r6, row_widgets
    addw r7, r11, #EDIT_SLOTS
    mov r10, #SLOT_X0
    mov r11, #SLOT_DX
    movs r4, #0
3:  movs r5, #0                     @ the selected cell in this column: 1 row A, 2 row B
    ldr r1, [sp]
    adds r0, r4, #1
    cmp r1, r0
    it eq
    moveq r5, #1
    adds r0, r4, #11
    cmp r1, r0
    it eq
    moveq r5, #2
    add r0, r8, r4
    ldrb r1, [r0, #SLOT_CAT_B]
    cbz r1, 5f
    ldrb r1, [r0, #SLOT_CAT_A]      @ row B shown by stock: ours shows row A
    cmp r5, #1
    beq 4f
    cmp r1, #0
    beq 7f
4:  ldrb r2, [r0, #SLOT_OFF_A]
    movs r3, #0
    cmp r5, #1
    it eq
    moveq r3, r9
    ldr r0, =SLOT_PICTURES
    bl picture
    ldrb r2, [r8, #SLOT_SPLIT]
    cmp r2, #0
    ite ne
    movne r2, #ROW_A_Y
    moveq r2, #ROW_ALONE_Y
    bl show_ours
    cmp r5, #1
    bne 8f
    add r0, r8, r4                  @ row A selected: stock drew row B as the selected cell
    ldrb r1, [r0, #SLOT_CAT_B]
    ldrb r2, [r0, #SLOT_OFF_B]
    movs r3, #0
    ldr r0, =SLOT_PICTURES
    bl picture
    mov r1, r0
    mov r0, r7
    ldr r3, =IMG_SET
    blx r3
    b 8f
5:  cmp r5, #2                      @ row B empty: ours shows only its cursor
    bne 7f
    movs r1, #0
    movs r2, #0
    mov r3, r9
    ldr r0, =SLOT_PICTURES
    bl picture
    movs r2, #ROW_B_Y
    bl show_ours
    add r0, r8, r4                  @ stock drew row A as the selected cell, or the cursor on an empty one
    ldrb r1, [r0, #SLOT_CAT_A]
    cbz r1, 6f
    ldrb r2, [r0, #SLOT_OFF_A]
    movs r3, #0
    ldr r0, =SLOT_PICTURES
    bl picture
    mov r1, r0
    mov r0, r7
    ldr r3, =IMG_SET
    blx r3
    b 8f
6:  mov r0, r7
    movs r1, #0
    ldr r3, =IMG_SHOW
    blx r3
    b 8f
7:  mov r0, r6
    movs r1, #0
    ldr r3, =IMG_SHOW
    blx r3
8:  adds r6, #IMG
    adds r7, #IMG
    adds r4, #1
    cmp r4, #8
    blo 3b
    sub r0, r7, #EDIT_SLOTS + 8 * IMG
    adr r1, z_lines
    adr r2, z_nodes
    adr r3, z_edit
    bl serial_lines
    ldr r3, =W_UNLOCK
    blx r3
    add sp, #4
    pop {r4-r11, pc}

serial_lines:                       @ (view, three rectangles, their nodes, desc), under the widget lock: a serial preset with a
    push {r4-r8, lr}                @ split is drawn as one chain, row A's line on down the right, back along the gap between the
    mov r4, r0                      @ rows and into row B, whose line runs on to the Output, moved down to row B; the Split's and
    mov r6, r1                      @ the Merge's pictures are hidden. Anything else leaves stock's lines, which its layout puts
    mov r8, r3                      @ back. desc: the three places, the four hidden pictures, row B's line, the Output's place
    mov r0, r1
    mov r1, r2
    mov r2, r3
    bl setup_lines
    adr r0, bound
    ldrb r5, [r0]
    ldr r0, =SLOT_MODEL
    ldrb r0, [r0, #SLOT_SPLIT]
    cmp r0, #0
    it eq
    moveq r5, #0
    movs r7, #3
1:  mov r0, r6
    mov r1, r5
    ldr r3, =RECT_SHOW
    blx r3
    adds r6, #RECT
    subs r7, #1
    bne 1b
    cbz r5, 9f
    add r6, r8, #Z_HIDDEN
    movs r7, #4
2:  ldrh r0, [r6], #2
    add r0, r4
    movs r1, #0
    ldr r3, =IMG_SHOW
    blx r3
    subs r7, #1
    bne 2b
    ldrh r0, [r8, #Z_ROW_B]         @ row B's line: x, top, w, h
    add r0, r4
    ldrh r1, [r8, #Z_ROW_B + 2]
    ldrh r2, [r8, #Z_ROW_B + 4]
    ldr r3, =RECT_POS
    blx r3
    ldrh r0, [r8, #Z_ROW_B]
    add r0, r4
    ldrh r1, [r8, #Z_ROW_B + 6]
    ldrh r2, [r8, #Z_ROW_B + 8]
    ldr r3, =RECT_SIZE
    blx r3
    ldrh r0, [r8, #Z_OUTPUT]        @ the Output: x, y
    add r0, r4
    ldrh r1, [r8, #Z_OUTPUT + 2]
    ldrh r2, [r8, #Z_OUTPUT + 4]
    ldr r3, =IMG_POS
    blx r3
9:  pop {r4-r8, pc}

setup_lines:                        @ (three rectangles, their nodes, their places): set up once, hidden
    push {r4-r7, lr}
    ldr r3, [r0, #-4]
    cbnz r3, 2f
    movs r3, #1
    str r3, [r0, #-4]
    mov r4, r0
    mov r5, r1
    mov r6, r2
    movs r7, #3
1:  mov r0, r4
    mov r1, r5
    ldr r3, =RECT_INIT
    blx r3
    mov r0, r4
    movs r1, #6
    ldr r3, =RECT_LAYER
    blx r3
    mov r0, r4
    ldr r1, =LINE_GREY
    ldr r3, =RECT_COLOR
    blx r3
    mov r0, r4                      @ placed before it is sized: no damage from (0, 0)
    ldrh r1, [r6]
    ldrh r2, [r6, #2]
    ldr r3, =RECT_POS
    blx r3
    mov r0, r4
    ldrh r1, [r6, #4]
    ldrh r2, [r6, #6]
    ldr r3, =RECT_SIZE
    blx r3
    mov r0, r4
    movs r1, #0
    ldr r3, =RECT_SHOW
    blx r3
    adds r4, #RECT
    adds r5, #NODE
    adds r6, #8
    subs r7, #1
    bne 1b
2:  pop {r4-r7, pc}


show_ours:                          @ (picture, -, y) on our widget r6 at column r4's x (r10 the first column's, r11 the step), shown
    push {r0, r2, r3, lr}           @ placed before its picture is set: a widget set up at (0, 0) and given a size first would
    mul r1, r4, r11                 @ damage everything from (0, 0) to its place when it moves there
    add r1, r10
    mov r0, r6
    ldr r3, =IMG_POS
    blx r3
    ldr r1, [sp]
    mov r0, r6
    ldr r3, =IMG_SET
    blx r3
    mov r0, r6
    movs r1, #1
    ldr r3, =IMG_SHOW
    blx r3
    pop {r0, r2, r3, pc}

picture:                            @ (pictures, category, off, selected offset) -> the slot picture, as 0x28dc18f0 and 0x28dc98ec pick it
    push {r4-r7, lr}
    mov r7, r0
    mov r4, r1
    mov r5, r2
    mov r6, r3
    cmp r4, #CAT_LOOPER
    bne 1f
    ldr r3, =LOOPER_OBJ
    blx r3
    ldr r3, =LOOPER_ON
    blx r3
    clz r5, r0
    lsrs r5, r5, #5
1:  add r4, r4, r4, lsl #1
    lsls r4, r4, #1
    cmp r5, #0
    it ne
    addne r4, #1
    add r4, r6
    ldr r0, [r7, r4, lsl #2]
    pop {r4-r7, pc}

.thumb_func
mb_rows_erase:                      @ before the Edit view top half's paint 0x28dc27f8 (fb, view): ours erased before stock draws. The
    push {r0, r1, r4, lr}           @ widget lock stays held to the end of mb_rows_draw, as stock holds it through its paint: a layout
    ldr r3, =W_LOCK                 @ from another task between our erase and our draw would hide one of ours, whose draw would then
    blx r3                          @ clear its dirty mark with its picture still on the screen
    ldr r0, [sp]
    ldr r3, =IMG_ERASE
    adr r1, row_widgets
    bl paint_rows
    ldr r0, [sp]
    ldr r3, =RECT_ERASE
    adr r1, z_lines
    bl paint_lines
    pop {r0, r1, r4, pc}

.thumb_func
mb_rows_draw:                       @ after it: ours drawn over stock's, every paint: stock's erase of a widget it moves or hides
    push {r4, lr}                   @ can blank ours, which would stay blank while nothing marks them dirty
    mov r4, r0
    adr r0, row_nodes
    movs r1, #8
    bl mark_dirty
    adr r0, z_nodes
    movs r1, #3
    bl mark_dirty
    mov r0, r4
    ldr r3, =IMG_DRAW
    adr r1, row_widgets
    bl paint_rows
    mov r0, r4
    ldr r3, =RECT_DRAW
    adr r1, z_lines
    bl paint_lines
    ldr r3, =W_UNLOCK               @ mb_rows_erase's; row_numbers takes the model's lock, outside the widget lock
    blx r3
    mov r0, r4
    bl row_numbers
    pop {r4, pc}

row_numbers:                        @ (fb): dsp_meter's numbers on the row-A blocks ours show, as it draws them on stock's slots
    push {r4-r8, lr}                @ (it draws only those: each column's row-B block when there is one); nothing without it
    sub sp, #32                     @ the eight columns' costs, -1 for none
    ldr r3, =DSP_NUMBER
    cmp r3, #0
    beq 9f
    mov r4, r0                      @ its number() takes the framebuffer in r4, its cost_of() the DSP model in r7
    ldr r7, =DSP_MODEL
    ldr r7, [r7]
    cmp r7, #0
    beq 9f
    mov r0, sp
    movs r1, #0xff
    movs r2, #32
    ldr r3, =MEMSET
    blx r3
    movs r0, #0
    ldr r3, =MODEL_LOCK             @ as dsp_meter costs its blocks: under the model's lock, not the widget lock
    blx r3
    adr r5, row_widgets
    ldr r6, =SLOT_MODEL
    movs r8, #0
1:  ldrb r0, [r5, #0x1d]            @ shown
    cbz r0, 2f
    ldr r0, [r5]
    cmp r0, #CURSOR_PICTURE
    beq 2f
    add r0, r6, r8
    ldrb r0, [r0, #SLOT_CAT_B]      @ ours shows row A's block only under a row-B one
    cbz r0, 2f
    mov r0, r8                      @ row A's block record
    ldr r3, =DSP_COST
    blx r3
    str.w r0, [sp, r8, lsl #2]
2:  adds r5, #IMG
    adds r8, #1
    cmp r8, #8
    blo 1b
    movs r0, #0
    ldr r3, =MODEL_UNLOCK
    blx r3
    ldr r3, =DSP_SETTINGS
    blx r3
    tst r0, #METER_NO_BLOCKS
    bne 9f
    ldr r3, =W_LOCK
    blx r3
    adr r5, row_widgets
    movs r8, #0
3:  ldr.w r1, [sp, r8, lsl #2]
    cmp r1, #0
    blt 4f
    adds r1, #50                    @ per cent, rounded as dsp_meter shows them
    movs r2, #100
    udiv r1, r1, r2
    mov r0, r5
    ldr r3, =DSP_NUMBER
    blx r3
4:  adds r5, #IMG
    adds r8, #1
    cmp r8, #8
    blo 3b
    ldr r3, =W_UNLOCK
    blx r3
9:  add sp, #32
    pop {r4-r8, pc}

paint_lines:                        @ (fb, three rectangles with their ready word before them, -, the widget call)
    push {r4-r7, lr}
    ldr r2, [r1, #-4]
    cbz r2, 2f
    mov r5, r0
    mov r6, r3
    mov r4, r1
    add r7, r1, #3 * RECT
    ldr r3, =W_LOCK
    blx r3
1:  mov r0, r5
    mov r1, r5
    mov r2, r4
    blx r6
    adds r4, #RECT
    cmp r4, r7
    blo 1b
    ldr r3, =W_UNLOCK
    blx r3
2:  pop {r4-r7, pc}

.thumb_func
mb_home_erase:                      @ before the top view's paint 0x28dca358 (fb, view), which paints its slots while view[9] is 0;
    push {r0, r1, r4, lr}           @ the widget lock held to the end of mb_home_draw, as the Edit view's
    ldr r3, =W_LOCK
    blx r3
    ldr r1, [sp, #4]
    ldrb r2, [r1, #9]
    cbnz r2, 9f
    ldr r0, [sp]
    ldr r3, =IMG_ERASE
    adr r1, home_widgets
    bl paint_rows
    ldr r0, [sp]
    ldr r3, =RECT_ERASE
    adr r1, home_z_lines
    bl paint_lines
9:  pop {r0, r1, r4, pc}

.thumb_func
mb_home_draw:                       @ ours drawn every paint of the slots, as the Edit view's
    push {r0, r1, r4, lr}
    ldrb r2, [r1, #9]
    cbnz r2, 9f
    adr r0, home_nodes
    movs r1, #8
    bl mark_dirty
    adr r0, home_z_nodes
    movs r1, #3
    bl mark_dirty
    ldr r0, [sp]
    ldr r3, =IMG_DRAW
    adr r1, home_widgets
    bl paint_rows
    ldr r0, [sp]
    ldr r3, =RECT_DRAW
    adr r1, home_z_lines
    bl paint_lines
9:  ldr r3, =W_UNLOCK               @ mb_home_erase's
    blx r3
    pop {r0, r1, r4, pc}

mark_dirty:                         @ (nodes, count): each node's dirty byte set, so its widget is drawn again
    movs r2, #1
1:  strb.w r2, [r0, #NODE_DIRTY]
    adds r0, #NODE
    subs r1, #1
    bne 1b
    bx lr

paint_rows:                         @ (fb, eight widgets with their ready word before them, -, the widget call)
    push {r4-r7, lr}
    ldr r2, [r1, #-4]
    cbz r2, 2f
    mov r5, r0
    mov r6, r3
    mov r4, r1
    add r7, r1, #8 * IMG
    ldr r3, =W_LOCK
    blx r3
1:  mov r0, r5
    mov r1, r5
    mov r2, r4
    blx r6
    adds r4, #IMG
    cmp r4, r7
    blo 1b
    ldr r3, =W_UNLOCK
    blx r3
2:  pop {r4-r7, pc}

setup_rows:                         @ (eight widgets, their nodes): set up once, under the widget lock; the ready word is before them
    push {r4-r6, lr}
    ldr r2, [r0, #-4]
    cbnz r2, 2f
    movs r2, #1
    str r2, [r0, #-4]
    mov r5, r0
    mov r6, r1
    movs r4, #8
1:  mov r0, r5
    mov r1, r6
    ldr r3, =IMG_INIT
    blx r3
    mov r0, r5
    movs r1, #4
    ldr r3, =IMG_ANCHOR
    blx r3
    adds r5, #IMG
    adds r6, #NODE
    subs r4, #1
    bne 1b
2:  pop {r4-r6, pc}

.thumb_func
mb_home_rows:                       @ after the top view's layout 0x28dc9638 and slot pictures 0x28dc98ec (r0 the view): row A under row B
    push {r4-r11, lr}
    mov r9, r0
    ldr r3, =W_LOCK
    blx r3
    adr r0, home_widgets
    adr r1, home_nodes
    bl setup_rows
    ldr r8, =SLOT_MODEL
    adr r6, home_widgets
    mov r10, #HOME_X0
    mov r11, #HOME_DX
    movs r4, #0
1:  add r0, r8, r4
    ldrb r1, [r0, #SLOT_CAT_B]
    cbz r1, 2f
    ldrb r1, [r0, #SLOT_CAT_A]
    cbz r1, 2f
    ldrb r2, [r0, #SLOT_OFF_A]
    movs r3, #0
    ldr r0, =HOME_PICTURES
    bl picture
    ldrb r2, [r8, #SLOT_SPLIT]
    cmp r2, #0
    ite ne
    movne r2, #HOME_A_Y
    moveq r2, #HOME_ALONE_Y
    bl show_ours
    b 3f
2:  mov r0, r6
    movs r1, #0
    ldr r3, =IMG_SHOW
    blx r3
3:  adds r6, #IMG
    adds r4, #1
    cmp r4, #8
    blo 1b
    mov r0, r9
    adr r1, home_z_lines
    adr r2, home_z_nodes
    adr r3, z_home
    bl serial_lines
    ldr r3, =W_UNLOCK
    blx r3
    pop {r4-r11, pc}

.ltorg

.thumb_func
mb_move:                            @ the start of the move mode's step 0x28dd3468 (slot model, path, steps): the selected block
    cmp r1, #0                      @ moves within its own row, trades places with a block next to it, and stops at the row's
    bne 9f                          @ ends; stock moves the column's row-B block, whichever cell is selected
    cmp r2, #0
    beq 9f
    push {r0-r3, lr}                @ More Blocks Off and a preset with one block a column: stock
    bl mb_ui_on
    mov r12, r0
    pop {r0-r3, lr}
    cmp r12, #0
    beq 9f
    push {r0-r3, r4-r8, lr}
    movs r0, #0
    ldr r3, =SELECTED
    blx r3
    mov r4, r0
    subs r5, r4, #1                 @ the column and the row's categories
    movs r6, #SLOT_CAT_A
    cmp r5, #8
    blo 1f
    subs r5, r4, #11
    movs r6, #SLOT_CAT_B
    cmp r5, #8
    blo 1f
    pop {r0-r3, r4-r8, lr}          @ not a block: stock moves the Split and the Merge
9:  ldr r12, =MOVE_STOCK
    bx r12
1:  ldr r7, [sp]
    ldrb r0, [r7, #SLOT_BUSY]
    cmp r0, #0
    bne 8f
    add r7, r6                      @ the row's categories; its off flags are 0x10 below
    ldr r2, [sp, #8]
    cmp r2, #0
    blt 2f
    cmp r5, #7
    beq 8f
    adds r8, r4, #1
    adds r6, r5, #1
    b 3f
2:  cmp r5, #0
    beq 8f
    subs r8, r4, #1
    subs r6, r5, #1
3:  ldr r3, =ENGINE                 @ r5 the column, r6 the target's, r8 the target's ID
    blx r3
    str r0, [sp, #4]
    ldr r3, =ENGINE_LOCK
    blx r3
    ldrb r0, [r7, r6]
    cbz r0, 4f
    cmp r8, r4
    ite hi
    movhi r1, r8
    movls r1, r4
    ldr r0, [sp, #4]
    ldr r3, =BLOCK_SWAP
    blx r3
    b 5f
4:  sub sp, #16
    mov r2, sp
    mov r1, r4
    ldr r0, [sp, #20]
    ldr r3, =BLOCK_CHECK
    blx r3
    add sp, #16
    cmp r0, #0
    blt 6f
    mov r2, r8
    mov r1, r4
    ldr r0, [sp, #4]
    ldr r3, =BLOCK_MOVE
    blx r3
5:  cmp r0, #0
    blt 6f
    ldrb r0, [r7, r5]               @ the slot model as the move left it, as stock updates it for the next paint
    ldrb r1, [r7, r6]
    strb r0, [r7, r6]
    strb r1, [r7, r5]
    sub r7, #0x10
    ldrb r0, [r7, r5]
    ldrb r1, [r7, r6]
    strb r0, [r7, r6]
    strb r1, [r7, r5]
    mov r0, r8
    movs r1, #0
    ldr r3, =PICK
    blx r3
6:  ldr r0, [sp, #4]
    ldr r3, =ENGINE_UNLOCK
    blx r3
8:  add sp, #16
    pop {r4-r8, pc}

.thumb_func
mb_path_knob:                       @ the start of the Path knob's turn 0x28dd3e2c (slot model, steps) in the move mode
    push {r0-r3, r4, lr}            @ with the other row's cell of the column taken, nothing: stock takes the column's row-B
    movs r0, #0                     @ block for the selected one and its move would overwrite a block
    ldr r3, =SELECTED
    blx r3
    ldr r1, [sp]
    subs r2, r0, #1
    cmp r2, #8
    bhs 1f
    add r1, r2
    ldrb r1, [r1, #SLOT_CAT_B]
    b 2f
1:  subs r2, r0, #11
    cmp r2, #8
    bhs 3f
    add r1, r2
    ldrb r1, [r1, #SLOT_CAT_A]
2:  cbz r1, 3f
    add sp, #16
    pop {r4, pc}
3:  pop {r0-r3, r4, lr}
    ldr r12, =PATH_KNOB_STOCK
    bx r12

.thumb_func
mb_path_row:                        @ the two bl to 0x28dd2a74 in the Path knob's drawing (r4 the selected ID): its own row
    subs r12, r4, #1
    cmp r12, #8
    itt lo
    movlo r0, #0
    bxlo lr
    subs r12, r4, #11
    cmp r12, #8
    itt lo
    movlo r0, #1
    bxlo lr
    ldr r12, =ROW_STOCK
    bx r12

.ltorg

.thumb_func
mb_added:                           @ after a block is set on a cell (0x28e0fba0: engine, ID, model, add), by the unit or HX Edit:
    push {r4-r7, lr}                @ a block put on row B with no split gets none, so row B is not run in a parallel preset and
    sub sp, #20                     @ is drawn on the single row. The engine's move from row A to row B makes them, as the Path
    subs r4, r1, #11                @ knob's does: the block goes to an empty row-A cell, its own column's first, and back. With
    cmp r4, #8                      @ row A full it goes to an empty row-B cell and back, which makes the split but leaves the
    bhs 9f                          @ Merge off until the preset is loaded again
    ldr r5, =PATH
    ldrb r0, [r5, #SPLIT_KIND]
    cbnz r0, 9f
    push {r1-r3}                    @ More Blocks Off and a preset with one block a column: nothing, as stock
    bl mb_ui_on
    pop {r1-r3}
    cmp r0, #0
    beq 9f
    addw r6, r5, #LOWER_SLOTS + SLOT_BLOCK
    movs r0, #SLOT
    mla r0, r4, r0, r6
    ldr r0, [r0]
    cbz r0, 9f                      @ nothing landed there
    ldr r3, =SLOT_MODEL + SLOT_CAT_A
    ldrb r0, [r3, r4]
    mov r7, r4
    cbz r0, 4f
    movs r7, #0                     @ the first empty row-A cell
1:  ldrb r0, [r3, r7]
    cbz r0, 4f
    adds r7, #1
    cmp r7, #8
    blo 1b
    movs r7, #0                     @ row A full: the first empty row-B cell other than this one
2:  cmp r7, r4
    beq 3f
    movs r0, #SLOT
    mla r0, r7, r0, r6
    ldr r0, [r0]
    cbz r0, 5f
3:  adds r7, #1
    cmp r7, #8
    blo 2b
    b 9f
4:  adds r7, #1                     @ the IDs: row A's cell
    b 6f
5:  adds r7, #11                    @ row B's cell
6:  adds r4, #11
    ldr r3, =ENGINE
    blx r3
    mov r6, r0
    ldr r3, =ENGINE_LOCK
    blx r3
    mov r1, r4
    mov r2, r7
    bl move_empty
    cmp r0, #0
    blt 8f
    mov r1, r7
    mov r2, r4
    bl move_empty
    mov r0, r4
    movs r1, #0
    ldr r3, =PICK
    blx r3
8:  mov r0, r6
    ldr r3, =ENGINE_UNLOCK
    blx r3
9:  add sp, #20
    pop {r4-r7, pc}

move_empty:                         @ (-, from, to) with r6 the engine: HX Edit's check and move, onto an empty cell
    push {r4, r5, lr}
    sub sp, #20
    mov r4, r1
    mov r5, r2
    mov r2, sp
    mov r0, r6
    ldr r3, =BLOCK_CHECK
    blx r3
    cmp r0, #0
    blt 1f
    mov r2, r5
    mov r1, r4
    mov r0, r6
    ldr r3, =BLOCK_MOVE
    blx r3
1:  add sp, #20
    pop {r4, r5, pc}

.thumb_func
mb_hx_load:                         @ the bl at 0x28e1c1c2, 0x15's load of a whole preset (blob, length): refused while it would
    push {r0, r1, r4, lr}           @ drop row B. HX Edit shows one block a column and no serial flag, and some of its drags write
    bl drops_row_b                  @ back its own copy, without the other block of a column and without the flag
    cbnz r0, 8f
    pop {r0, r1, r4, lr}
    ldr r12, =LOAD_EDIT_BUFFER
    bx r12
8:  ldr r0, =REFUSED
    add sp, #8
    pop {r4, pc}

.thumb_func
mb_hx_move:                         @ the bl at 0x28e1c4b2, HX Edit's move 0x2b (engine, from, to): refused onto a taken cell,
    push {r0-r2, lr}                @ whose block the move would overwrite; HX Edit does not see row B's blocks behind row A's
    subs r3, r2, #1
    cmp r3, #8
    blo 1f
    subs r3, r2, #11
    cmp r3, #8
    bhs 7f
    adds r3, #8
1:  mov r0, r3
    bl record_taken
    cbnz r0, 8f
7:  pop {r0-r2, lr}
    ldr r12, =BLOCK_MOVE
    bx r12
8:  ldr r0, =REFUSED
    add sp, #12
    pop {pc}

.thumb_func
mb_hx_select:                       @ the bl at 0x28e1b308, 0x14's select (setlist, preset) on the USB task: asked of the UI task,
    push {r4-r6, lr}                @ as a MIDI Program Change asks (0x28d9b09c), and waited for. Selected on the USB task within
    mov r5, r0                      @ about a minute of power-on, a stored 13- or 14-block preset (not a big one as such: 8 blocks in 7 KB did not)
    mov r6, r1                      @ hangs the unit for good; selected on the UI task it does not
    cmp r6, #LAST_PRESET            @ as MIDI's handler checks before it asks (0x28d9b0aa): the UI task hangs on preset 126
    bhi 8f
    ldr r3, =UI_BUSY
    ldrb r3, [r3]
    cbnz r3, 8f
    ldr r3, =CRIT_ENTER
    blx r3
    ldr r2, =REQ_SETLIST
    str r5, [r2]
    ldr r2, =REQ_PRESET
    str r6, [r2]
    ldr r3, =CRIT_EXIT
    blx r3
    ldr r3, =REQ_FLAG               @ set before the post: the UI task may run at once (MIDI's handler, on the UI task itself,
    movs r2, #1                     @ sets it after)
    strb r2, [r3]
    ldr r0, =REQ_EVENT
    ldr r3, =POST
    blx r3
    movw r4, #REQ_TRIES
1:  ldr r0, =REQ_STEP
    ldr r3, =SLEEP_US
    blx r3
    ldr r3, =REQ_FLAG
    ldrb r3, [r3]
    cbz r3, 2f
    subs r4, #1
    bne 1b
    ldr r3, =CRIT_ENTER             @ not done in time: taken back while busy, read and cleared with the UI task held off
    blx r3
    ldr r3, =UI_BUSY
    ldrb r3, [r3]
    cbz r3, 3f
    ldr r3, =REQ_FLAG
    movs r2, #0
    strb r2, [r3]
    ldr r3, =CRIT_EXIT
    blx r3
    b 8f
3:  ldr r3, =CRIT_EXIT
    blx r3
    ldr r0, =REQ_EVENT              @ else posted again: the callback may have run while busy was up, and the UI task may still be
    ldr r3, =POST                   @ selecting it; an event still queued is not posted twice (0x28d9680c)
    blx r3
2:  movs r0, #0
    pop {r4-r6, pc}
8:  ldr r0, =REFUSED
    pop {r4-r6, pc}

drops_row_b:                        @ -> r0 1 when row B holds a block and either a column holds two or row B is bound to post
    push {r4-r6, lr}                @ (a serial preset), from the DSP model's records under its lock (A k at k, B k at 8 + k)
    movs r4, #0
    movs r5, #0                     @ a block on row B
    movs r6, #0                     @ a column with two
1:  adds r0, r4, #8
    bl record_taken
    cbz r0, 2f
    movs r5, #1
    mov r0, r4
    bl record_taken
    orrs r6, r0
2:  adds r4, #1
    cmp r4, #8
    blo 1b
    movs r0, #0
    cbz r5, 3f
    adr r0, bound
    ldrb r0, [r0]
    orrs r0, r6
3:  pop {r4-r6, pc}

mb_ui_on:                           @ -> r0 1 when More Blocks is On, or the preset needs both rows: a block on row B and either a
    push {r4, lr}                   @ column with two or a serial preset (bound). Off, a preset with one block a column steps, moves
    movs r0, #SETTING_MORE_BLOCKS_ENABLED   @ and turns as stock; r1..r3 and r12 not kept
    movs r1, #SETTING_MORE_BLOCKS_ENABLED_MAX
    movs r2, #SETTING_MORE_BLOCKS_ENABLED_DEFAULT
    bl hxtra_setting_get
    cbnz r0, 8f
    ldr r3, =SLOT_MODEL
    movs r4, #0
    movs r2, #0                     @ a block on row B
    movs r1, #0                     @ a column with two
1:  add r12, r3, r4
    ldrb r0, [r12, #SLOT_CAT_B]
    cbz r0, 2f
    movs r2, #1
    ldrb r0, [r12, #SLOT_CAT_A]
    cbz r0, 2f
    movs r1, #1
2:  adds r4, #1
    cmp r4, #8
    blo 1b
    movs r0, #0
    cbz r2, 9f
    adr r0, bound
    ldrb r0, [r0]
    orrs r0, r1
    b 9f
8:  movs r0, #1
9:  pop {r4, pc}

HXTRA_SETTING_GET

record_taken:                       @ (record index) -> r0 1 when the DSP model's record holds a block, under the model's lock
    push {r4, lr}
    ldr r1, =DSP_MODEL
    ldr r1, [r1]
    cbz r1, 9f
    movs r2, #RECORD
    mla r4, r0, r2, r1
    movs r0, #0
    ldr r3, =MODEL_LOCK
    blx r3
    ldr r4, [r4, #RECORD_NODE]
    movs r0, #0
    ldr r3, =MODEL_UNLOCK
    blx r3
    movs r0, #0
    cmp r4, #NODE_MAX
    it ls
    movls r0, #1
    pop {r4, pc}
9:  movs r0, #0
    pop {r4, pc}

.ltorg

.thumb_func
mb_param:                           @ the b.w at 0x28df35ee, every app-parameter send: r0 the root, r1 the handle, r2 = r3 the value
    adr r12, bound
    ldrb r12, [r12]
    cmp r12, #0
    beq 9f
    ldr r12, =PATH
    ldr r12, [r12, #SPLIT_TO_LOWER]
    cmp r1, r12
    beq 1f
    ldr r12, =PATH
    ldr r12, [r12, #JOIN_TO_LOWER]
    cmp r1, r12
    bne 9f
1:  ldrb r12, [r2]                  @ serial: send 0, the value's type kept
    adr r2, zero_value
    strb r12, [r2]
    mov r12, #0
    str r12, [r2, #4]
    mov r3, r2                      @ as 0x28df35ec leaves them
9:  ldr r12, =APP_PARAM
    bx r12

.thumb_func
mb_save:                            @ b.w from 0x28e0903c, the export's routing byte: r3 the path, r4 the image
    ldrb r3, [r3, #1]
    adr r12, serial
    ldrb r12, [r12]
    cmp r12, #0
    it ne
    orrne r3, r3, #SERIAL_FLAG
    strb r3, [r4]
    ldr r12, =SAVE_CONT
    bx r12

.thumb_func
mb_output_guard:                    @ the start of the output setter 0x28e0a2fc (engine, location, value)
    adr r12, bound
    ldrb r12, [r12]
    cmp r12, #0
    beq 9f
    cmp r2, #6                      @ path B's output to Send: the Merge moved down, which a serial preset cannot have
    bne 9f
    ldr r3, [r1, #4]
    tst r3, #1
    beq 9f
    movs r0, #0                     @ refused as stock refuses a value it does not take
    bx lr
9:  ldr r12, =OUTPUT_STOCK
    bx r12

.balign 4
rows_ready:                         @ our row widgets are set up
    .word 0
row_widgets:                        @ the other row's cell of each column (image widgets)
    .space 8 * IMG
row_nodes:
    .space 8 * NODE
.balign 4
z_edit:                             @ the Edit view's chain: right turn, the line back, left turn (x, top, w, h), the hidden
    .hword Z_RIGHT, ROW_A_LINE_TOP, 2, ROW_A_LINE_TOP - Z_GAP_TOP + 2       @ pictures, row B's line, the Output
    .hword Z_LEFT, Z_GAP_TOP, Z_RIGHT + 2 - Z_LEFT, 2
    .hword Z_LEFT, Z_GAP_TOP, 2, Z_GAP_TOP - ROW_B_LINE_TOP + 2
    .hword EDIT_SPLIT_ICON, EDIT_SPLIT_DOT, EDIT_MERGE_ICON, EDIT_MERGE_DOT
    .hword EDIT_ROW_B_LINE, Z_LEFT, ROW_B_LINE_TOP, OUTPUT_X - Z_LEFT, 2
    .hword EDIT_OUTPUT_ICON, OUTPUT_X, ROW_B_Y
z_home:                             @ the top view's, 1 px lines: row A's ends at x 247 under the Output (x 72, w 176)
    .hword HOME_Z_RIGHT, HOME_A_LINE_TOP, 1, HOME_A_LINE_TOP - HOME_GAP_TOP + 1
    .hword HOME_Z_LEFT, HOME_GAP_TOP, HOME_Z_RIGHT + 1 - HOME_Z_LEFT, 1
    .hword HOME_Z_LEFT, HOME_GAP_TOP, 1, HOME_GAP_TOP - HOME_B_LINE_TOP + 1
    .hword HOME_SPLIT_ICON, HOME_SPLIT_ALT, HOME_MERGE_ICON, HOME_MERGE_ALT
    .hword HOME_ROW_B_LINE, HOME_Z_LEFT, HOME_B_LINE_TOP, HOME_OUTPUT_X - HOME_Z_LEFT, 1
    .hword HOME_OUTPUT_ICON, HOME_OUTPUT_X, HOME_B_Y
.balign 4
z_ready:
    .word 0
z_lines:
    .space 3 * RECT
z_nodes:
    .space 3 * NODE
home_z_ready:
    .word 0
home_z_lines:
    .space 3 * RECT
home_z_nodes:
    .space 3 * NODE
home_ready:                         @ the top view's row widgets are set up
    .word 0
home_widgets:
    .space 8 * IMG
home_nodes:
    .space 8 * NODE
.ltorg
.balign 4
e_objs:
    .space EXTRA * OBJ

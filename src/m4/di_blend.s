@ di_blend.s - DI Blend: the DI Blend knob on path A's Output block (slot 4, tools/patch_diblend.py) sets how loud the unprocessed
@ input plays under the processed sound on the Main bus. The DSP adds it (src/sharc/di_blend.asm); the level rides there inside
@ USB Input Trim as CODE_0DB + 100 * dB (CODE_OFF: Off), dB = the knob plus Output Level, so the DI follows Output Level. Every
@ parameter value the M4 sends to one node goes through SET_PARAM (a knob turn, a snapshot, a controller, a preset's load, which
@ sends each parameter of the block in turn). db_set owns its start: for path A's Output node it notes Level (index 1) and the
@ knob (index 3), then sends the code when it changed. Both go to the stock function first and its result goes back: the knob's
@ send fails there (-3, nothing sent; unit, 2026-12-04). Why is open: the node counts 4 values ([node+0x3c], 4 read back on the
@ unit), so not the index check; the send 0x28df35f4 or the type check after it (0x28dfbcd6) is likely, not shown. The UI needs
@ that failure: with a result of 0 it waits for the node to confirm a value that never comes, and the knob does not turn (unit,
@ 2026-12-04). A failed Level is not noted; the knob is noted whatever the stock function says. db_load (below) brings the knob in
@ with a preset, whose load applies only 2 values of the Output.
.syntax unified
.thumb
.equ PARAM_FIND, 0x28df35a1         @ (ctx, instance, name's Entry 3 string, &handle): an app parameter's handle, < 0 when it has none
.equ PARAM_SEND, 0x28df35e9         @ (ctx, instance, handle, &{u8 type, u32 value}): an app parameter to the DSP
.equ GET_VALUE, 0x28e1f845          @ (ID, &{type, value}): a Global Setting, < 0 when it has none
.equ TRIM_NAME, 4209                @ usbInGain0_1, USB Input Trim: a float the DSP's Level gains [99] and [105] take as it comes
.equ TRIM_ID, 0x99                  @ USB In 1/2 Trim (an I/O setting): its type is the one the stock sends usbInGain0_1 with
.equ OUT_A, 0x2a4                   @ [ctx] + 0x150 * path + OUT_A: the path's Output node handle (dsp 0, path A; 0x28dfd34c)
.equ APP_INSTANCE, 0xac8            @ [app + APP_INSTANCE]: the app's instance, as usb_monitor.s reads it
.equ PARAM_CTX, 0xc                 @ [ctx + PARAM_CTX] + 4: the parameter context, as SET_PARAM takes it (0x28dfbcb0)
.equ LEVEL_INDEX, 1                 @ the Output node's Level (map 58: Pan 0, Level 1, select 2)
.equ KNOB_INDEX, 3                  @ the DI Blend knob (slot 4)
.equ NODE_FIND, 0x28dfa795          @ (ctx, handle, &node): a node by its handle, < 0 when there is none
.equ MODEL_CTX, 0x43fc              @ model + MODEL_CTX: the ctx SET_PARAM takes (0x28e084bc)
.equ NODE_KIND, 5                   @ ldrb [node + NODE_KIND]: 4 or 5 for path and Output nodes, whose values sit at node + 0x48
.equ NODE_COUNT, 0x3c               @ [node + NODE_COUNT]: how many values the node has (SET_PARAM 0x28dfbca4)
.equ KNOB_SLOT, 0x48 + 0x2c * KNOB_INDEX + 4  @ node + KNOB_SLOT: the knob's {u8 type, pad, u32 value} (SET_PARAM 0x28dfbcd2)
.equ REC_COUNT, 6                   @ a preset entry's Output part: key 2 (how many values) at rec + 6, key 3 at rec + 7,
.equ REC_KNOB, 8 + 5 * KNOB_INDEX   @ value i as {u8 type, u32 value} unaligned at rec + 8 + 5 * i (parser 0x28deba00)

.thumb_func
db_set:                             @ owns SET_PARAM(ctx, node, r2, index, [sp] flag, [sp + 4] &{u8 type, u32 value}); r12 its stock
    push {r4-r8, lr}                @ the stack arguments now at sp + 24, sp + 28
    mov r4, r0
    mov r5, r1
    mov r6, r2
    mov r7, r3
    mov r8, r12
    ldr r0, [r4]
    ldr.w r0, [r0, #OUT_A]
    cmp r0, r5
    bne db_stock                    @ not path A's Output node
    cmp r7, #KNOB_INDEX
    beq db_call
    cmp r7, #LEVEL_INDEX
    bne db_stock
db_call:
    ldr r0, [sp, #24]               @ Level or the knob: the stock send first
    ldr r1, [sp, #28]
    sub sp, #8
    str r0, [sp]
    str r1, [sp, #4]
    mov r0, r4
    mov r1, r5
    mov r2, r6
    mov r3, r7
    blx r8
    add sp, #8
    mov r6, r0                      @ the stock result goes back
    cmp r7, #KNOB_INDEX
    beq db_knob
    cmp r0, #0
    blt db_done                     @ Level failed: nothing to note
    movs r7, #4                     @ db_state + 4: Level
    b db_note
db_knob:
    movs r7, #8                     @ db_state + 8: the knob, whatever the stock result (-3 on the unit, cause open)
db_note:
    ldr r1, [sp, #28]
    ldr r1, [r1, #4]
    adr r2, db_state
    str r1, [r2, r7]
    mov r0, r4
    bl db_send
    mov r0, r6
db_done:
    pop {r4-r8, pc}
db_stock:
    mov r0, r4
    mov r1, r5
    mov r2, r6
    mov r3, r7
    mov r12, r8
    pop {r4-r8, lr}
    bx r12

@ A preset's load (on the unit, HX Edit's 0x15, one block set from an entry) applies each block's entry with 0x28e0cc80
@ (model, &{u8 kind, u32 path}, rec). For an Output (kind 1) on path A it sends only the first 2 values (0x28e0d2d0: movs r3, #2;
@ the second, a Merge entry on an Output, takes min(key 2, 2) at 0x28e0d0de) and sets select from key 6, so the knob never
@ arrives: the node keeps its default and the DSP the last knob. db_load runs where both of those value loops end (0x28e0d0bc,
@ reached from the Input, Output and Merge loops alike, so it checks the kind itself), called by a bl from the owned entry with
@ the function's registers: r4 the {kind, path}, r5 the model, r6 the entry. It writes the entry's knob into the node, as
@ SET_PARAM would after a send, but without SET_PARAM: a failed send there (-3 on the unit) would end the whole preset's load.
@ The knob the node then holds (the entry's, or the default Off of a stock entry with 3 values) goes to db_send like a turn.
.thumb_func
db_load:
    push {r0-r3, r12, lr}           @ every register as it came: the function goes on at hook.stock
    ldrb r0, [r4]
    cmp r0, #1
    bne db_load_out                 @ not an Output
    ldr r0, [r4, #4]
    cmp r0, #0
    bne db_load_out                 @ not path A (dsp 0), as db_set takes it
    sub sp, #8                      @ the node at sp, ctx at sp + 4
    movw r0, #MODEL_CTX
    add r0, r5
    str r0, [sp, #4]
    ldr r1, [r0]
    ldr.w r1, [r1, #OUT_A]
    mov r2, sp
    ldr r3, =NODE_FIND
    blx r3
    cmp r0, #0
    blt db_load_done
    ldr r0, [sp]
    ldrb r1, [r0, #NODE_KIND]
    subs r1, #4
    cmp r1, #1
    bhi db_load_done                @ not a path or Output node
    ldr r1, [r0, #NODE_COUNT]
    cmp r1, #KNOB_INDEX
    bls db_load_done                @ no knob on it (a build without the slot)
    adds r0, #KNOB_SLOT
    ldrb r1, [r6, #REC_COUNT]
    cmp r1, #KNOB_INDEX + 1
    blo db_load_knob                @ an entry without the knob (stock: 3 values): the node's own value
    ldrb r1, [r6, #REC_COUNT + 1]
    cmp r1, #KNOB_INDEX + 1
    blo db_load_knob                @ the knob on the second page (key 3 <= 3): not one the UI shows
    ldrb r1, [r6, #REC_KNOB]
    ldrb r2, [r0]
    cmp r1, r2
    bne db_load_knob                @ not the knob's type
    ldrb r1, [r6, #REC_KNOB + 1]    @ the value, byte by byte: it sits unaligned
    ldrb r2, [r6, #REC_KNOB + 2]
    orr r1, r1, r2, lsl #8
    ldrb r2, [r6, #REC_KNOB + 3]
    orr r1, r1, r2, lsl #16
    ldrb r2, [r6, #REC_KNOB + 4]
    orr r1, r1, r2, lsl #24
    str r1, [r0, #4]                @ into the node: the UI, the edit buffer and a save read it there
db_load_knob:
    ldr r1, [r0, #4]
    adr r2, db_state
    str r1, [r2, #8]
    ldr r0, [sp, #4]
    bl db_send
db_load_done:
    add sp, #8
db_load_out:
    pop {r0-r3, r12, pc}

db_send:                            @ (ctx): the code for the noted Level and knob to the DSP inside USB Input Trim, if it changed
    push {r4-r7, lr}
    sub sp, #20                     @ the value {type, value} at sp, the handle at sp + 8, the trim {type, value} at sp + 12
    adr r3, db_state
    vldr s0, [r3, #8]               @ the knob, dB
    vldr s1, [r3, #12]
    vldr s2, [r3, #32]              @ CODE_OFF
    vcmp.f32 s0, s1
    vmrs APSR_nzcv, fpscr
    bls db_send_code                @ at its bottom: Off
    vldr s1, [r3, #4]
    vadd.f32 s0, s0, s1             @ + Output Level
    vldr s1, [r3, #16]
    vcmp.f32 s0, s1
    vmrs APSR_nzcv, fpscr
    it lt
    vmovlt.f32 s0, s1               @ at least DB_MIN
    vldr s1, [r3, #20]
    vcmp.f32 s0, s1
    vmrs APSR_nzcv, fpscr
    it gt
    vmovgt.f32 s0, s1               @ at most DB_MAX
    vldr s1, [r3, #24]
    vldr s2, [r3, #28]
    vmla.f32 s2, s0, s1             @ CODE_0DB + CODE_STEP * dB
db_send_code:
    vmov r7, s2
    ldr r1, [r3]
    cmp r7, r1
    beq db_send_done                @ the DSP has it
    ldr r4, [r0, #PARAM_CTX]
    adds r4, #4
    ldr r5, [r0]
    ldr.w r5, [r5, #APP_INSTANCE]
    mov r0, r4
    mov r1, r5
    movw r2, #TRIM_NAME
    add r3, sp, #8
    ldr r6, =PARAM_FIND
    blx r6                          @ looked up each time: a rebuilt app gets new handles
    cmp r0, #0
    blt db_send_done
    movs r0, #TRIM_ID
    add r1, sp, #12
    ldr r6, =GET_VALUE
    blx r6
    cmp r0, #0
    it lt
    movlt r0, #0
    it ge
    ldrge r0, [sp, #12]
    strb r0, [sp]                   @ the trim's own type (0 with no trim stored, as usb_monitor.s sends it)
    str r7, [sp, #4]
    mov r0, r4
    mov r1, r5
    ldr r2, [sp, #8]
    mov r3, sp
    ldr r6, =PARAM_SEND
    blx r6
    cmp r0, #0
    blt db_send_done
    adr r3, db_state
    str r7, [r3]                    @ sent
db_send_done:
    add sp, #20
    pop {r4-r7, pc}

@ The Edit view shows a block's knobs by UI index (page * 3 + knob), which 0x28dbe830(ui, &info, &out) turns into the parameter's
@ index in its model ({out + 4 index, out + 8 flag}) for every caller: the page loop, the knob drawer, a turn, an assignment. The
@ block info's shown count ([info + 0x14] for its first model, from the UI Model Info Table's row) bounds the UI indexes. The
@ Output model keeps its stock select at index 2 (map 58 sends it from slot 3) and the knob at index 3 (shown, saved, all: 4), so a
@ preset stores [Pan, Level, select, DI Blend] as before; only the UI skips select. db_view and db_info lower the shown count of the Output
@ model's info from 4 to 3 in every builder of that info: 0x28e0fafc(src, &info), whose info the unit's Edit view draws from, and
@ 0x28e0ed14(node, &info) (db_view: the info in r1), and 0x28e0fce4(r0, r1, &info), which 0x28e0fe94 calls for a path's Input or Output node (MIDI, the Controller Assign
@ page, a footswitch's jump: db_info). db_map moves the UI's index 2 and up past select, only where the count was lowered (an info
@ built elsewhere keeps the stock view). All run after the stock function, whose start r12 holds.
.equ OUT_PRESET, 517                @ OutputMain's preset ID (Entry 0 Table 1; tools/features/di_blend.py checks it)
.equ SELECT_INDEX, 2                @ select's index in the Output model: the UI's index 2 and up go one further
.equ INFO_SHOWN, 0x14               @ [info + INFO_SHOWN]: the first model's shown count
.equ MAP_MODEL, 0x28df0281          @ (&u8): the block's model the Edit view shows (0: the first), as 0x28dbe830 asks it

.thumb_func
db_view:                            @ owns 0x28e0ed14(node, &info): its result goes back
    push {r4, lr}
    mov r4, r1
    blx r12
    b db_info_check

.thumb_func
db_info:                            @ owns 0x28e0fce4(r0, r1, &info): its result goes back
    push {r4, lr}
    mov r4, r2
    blx r12
db_info_check:                      @ r4 the info, r0 the builder's result
    cmp r0, #0
    blt db_info_done
    ldrb r1, [r4, #1]               @ the first model's preset ID, unaligned
    ldrb r2, [r4, #2]
    orr r1, r1, r2, lsl #8
    movw r2, #OUT_PRESET
    cmp r1, r2
    bne db_info_done
    ldr r1, [r4, #INFO_SHOWN]
    cmp r1, #SELECT_INDEX + 2
    bne db_info_done                @ not the model with the knob (shown 4)
    subs r1, #1
    str r1, [r4, #INFO_SHOWN]
db_info_done:
    pop {r4, pc}

.thumb_func
db_map:                             @ owns 0x28dbe830(ui, &info, &out), which returns nothing
    push {r4, r5, r6, lr}
    mov r4, r1
    mov r5, r2
    blx r12
    mov r0, r4
    mov r1, r5
    bl db_remap
    pop {r4, r5, r6, pc}

@ The rest of the UI that turns a UI index into a parameter, each with code of its own:
@ - MIDI CC 75-77 on the base channel set the Edit view's three knobs (0x28d9b120) with an inline copy of 0x28dbe830's code, from
@   the same info, into {r2 + 4 index, r2 + 8 flag}; 0x28e11338 then reads the parameter, 0x28e0f610 resolves it and 0x28e04864
@   sets it from that struct. db_midi takes the read's call and remaps the struct first.
@ - Controller assignment (a knob touched, the Controller Assign page) keeps the knob's UI index at [view + 0x42] and maps it with
@   0x28d96030(ui, shown, special, model, [sp] info word 0 ... [sp + 12] &out), which gets the info's words, not the info: db_sel.
@ - The page's refresh (0x28dbc418) sets [view + 0x42] back to 0 if the parameter it maps is not below the info's shown count,
@   which the knob's index 3 is not: db_pick takes that map's call and counts the knob in the frame's info (read no more after).
@ - A footswitch that jumps to its assigned parameter (0x28dd1978) looks for the UI index of a parameter not below the shown count
@   with 0x28e0f610 on {kind, ui, flag} for each shown ui: db_find takes that call and remaps the struct first, so the knob's
@   index 3 is found at the UI's 2.
.equ MIDI_READ, 0x28e11339          @ (ctx, node, &param, &out, [sp] 0, [sp + 4] 0): the stock target of db_midi's call
.equ MIDI_INFO, 0x84                @ [MIDI caller's sp + MIDI_INFO]: the info 0x28e0fe94 built for the node
.equ FIND_CHECK, 0x28e0f611         @ (ctx, node, &param, 0): the stock target of db_find's call
.equ FIND_INFO, 0x2c                @ [footswitch caller's sp + FIND_INFO]: its info
.equ PICK_MAP, 0x28d96031           @ 0x28d96030 (through db_sel), the stock target of db_pick's call
.equ PICK_INFO, 0x24                @ [refresh's sp + PICK_INFO]: its info
.equ PICK_MODEL, 0x17               @ [refresh's sp + PICK_MODEL]: the model it maps (u8)

.thumb_func
db_midi:                            @ owns the bl at 0x28d9b39a: registers and stack arguments go on to MIDI_READ untouched
    push {r0, r1, r2, r3, r4, lr}
    add r0, sp, #24 + MIDI_INFO
    ldr r4, =MIDI_READ
    b db_struct

.thumb_func
db_find:                            @ owns the bl at 0x28dd2472, as db_midi
    push {r0, r1, r2, r3, r4, lr}
    add r0, sp, #24 + FIND_INFO
    ldr r4, =FIND_CHECK
db_struct:                          @ r0 the caller's info, r2 the struct, r4 the stock target; the pushed registers go back to it
    mov r1, r2
    bl db_remap
    mov r12, r4
    pop {r0, r1, r2, r3, r4, lr}
    bx r12

@ A parameter's new value redraws its knob in 0x28dc06b0 only if its index minus the page's first is below 3 and below the shown
@ count; the knob's index 3 is neither, so a turn changed the value but not the screen. Every path with flag 0 calls
@ 0x28e0268c(info words 0-2, model, [sp] &special) at 0x28dc094c and reads the index from [sp + REDRAW_INDEX] after it:
@ db_redraw writes the knob's UI index 2 there first (select's own index 2 redraws UI 2 too, which shows the knob: harmless).
.equ REDRAW_CHECK, 0x28e0268d       @ the stock target of db_redraw's call
.equ REDRAW_INDEX, 0x1c             @ [0x28dc06b0's sp + REDRAW_INDEX]: the changed parameter's index
.equ REDRAW_SHOWN, 0x54 + INFO_SHOWN @ [its sp + REDRAW_SHOWN]: the shown count of its info at sp + 0x54

.thumb_func
db_redraw:                          @ owns the bl at 0x28dc094c: registers and the stack argument go on to REDRAW_CHECK untouched
    push {r0, r1, r2, r3, r4, lr}
    cbnz r3, db_redraw_done         @ the block's second model
    ldr r4, [sp, #24 + REDRAW_SHOWN]
    cmp r4, #SELECT_INDEX + 1
    bne db_redraw_done              @ a count db_info did not lower
    ubfx r0, r0, #8, #16            @ the info's first word: the dual flag, then the first model's preset ID
    movw r4, #OUT_PRESET
    cmp r0, r4
    bne db_redraw_done
    ldr r4, [sp, #24 + REDRAW_INDEX]
    cmp r4, #SELECT_INDEX + 1
    bne db_redraw_done
    movs r4, #SELECT_INDEX
    str r4, [sp, #24 + REDRAW_INDEX]
db_redraw_done:
    ldr r12, =REDRAW_CHECK
    pop {r0, r1, r2, r3, r4, lr}
    bx r12

.thumb_func
db_sel:                           @ owns 0x28d96030(ui, shown, special, model, [sp] info word 0, [sp + 4], [sp + 8], [sp + 12] &out)
    push {r4, r5, r6, r7, r8, lr}
    mov r4, r1
    mov r5, r3
    ldr r6, [sp, #24 + 12]
    ldr r7, [sp, #24]               @ the info's first word: the dual flag, then the first model's preset ID
    sub sp, #16                     @ the stack arguments again, for the stock function
    ldrd r8, lr, [sp, #40]
    strd r8, lr, [sp]
    ldrd r8, lr, [sp, #48]
    strd r8, lr, [sp, #8]
    blx r12
    add sp, #16
    mov r0, r6
    mov r1, r4
    ubfx r2, r7, #8, #16
    mov r3, r5
    bl db_bump
    pop {r4, r5, r6, r7, r8, pc}

.thumb_func
db_pick:                            @ owns the bl at 0x28dbc47c to 0x28d96030, the refresh's stack arguments copied for it
    push {r4, r5, r6, lr}
    sub sp, #16
    ldrd r4, r5, [sp, #32]
    strd r4, r5, [sp]
    ldrd r4, r5, [sp, #40]
    strd r4, r5, [sp, #8]
    mov r6, r5                      @ &out
    ldr r12, =PICK_MAP
    blx r12
    add sp, #16
    ldrb r0, [r6, #8]
    cbnz r0, db_pick_done
    add r4, sp, #16 + PICK_INFO
    ldr r1, [r4, #INFO_SHOWN]
    ldr r0, [r6, #4]
    cmp r0, r1
    blo db_pick_done                @ below the count: the check passes as stock
    cmp r0, #SELECT_INDEX + 1
    bne db_pick_done                @ not the knob db_sel moved
    cmp r1, #SELECT_INDEX + 1
    bne db_pick_done
    ldrb r0, [r4, #1]
    ldrb r2, [r4, #2]
    orr r0, r0, r2, lsl #8
    movw r2, #OUT_PRESET
    cmp r0, r2
    bne db_pick_done
    ldrb r0, [sp, #16 + PICK_MODEL]
    cbnz r0, db_pick_done
    adds r1, #1
    str r1, [r4, #INFO_SHOWN]
db_pick_done:
    pop {r4, r5, r6, pc}

.thumb_func
db_remap:                           @ (&info, &out): out's index of the Output model one past select, where db_info lowered it
    push {r4, r5, r6, lr}
    mov r4, r0
    mov r5, r1
    ldr r0, [r4, #INFO_SHOWN]
    cmp r0, #SELECT_INDEX + 1
    bne db_remap_done               @ a count db_info did not lower
    ldrb r0, [r4, #1]
    ldrb r1, [r4, #2]
    orr r0, r0, r1, lsl #8
    movw r1, #OUT_PRESET
    cmp r0, r1
    bne db_remap_done
    sub sp, #8
    mov r0, sp
    movs r1, #0
    strb r1, [r0]
    ldr r3, =MAP_MODEL
    blx r3
    ldrb r3, [sp]
    add sp, #8
    mov r0, r5
    ldr r1, [r4, #INFO_SHOWN]
    ldrb r2, [r4, #1]
    ldrb r12, [r4, #2]
    orr r2, r2, r12, lsl #8
    bl db_bump
db_remap_done:
    pop {r4, r5, r6, pc}

.thumb_func
db_bump:                            @ (&out, shown, preset ID, model): leaf, r0-r3 and r12
    cmp r1, #SELECT_INDEX + 1
    bne db_bump_done                @ a count db_info did not lower
    movw r12, #OUT_PRESET
    cmp r2, r12
    bne db_bump_done
    cbnz r3, db_bump_done           @ the block's second model shown
    ldrb r12, [r0, #8]
    cmp r12, #0
    bne db_bump_done                @ not a parameter of the model (flag 1)
    ldr r12, [r0, #4]
    cmp r12, #SELECT_INDEX
    blo db_bump_done
    add r12, r12, #1
    str r12, [r0, #4]
db_bump_done:
    bx lr

.ltorg
.balign 4
db_state:
    .word 0                         @ +0: the code last sent (0: none yet)
    .word 0x00000000                @ +4: path A's Output Level, dB (0.0)
    .word 0xC2F00000                @ +8: the DI Blend knob, dB (-120.0: Off)
    .word 0xC2EF0000                @ +12: -119.5: the knob at or below it is Off
    .word 0xC3960000                @ +16: DB_MIN, -300.0
    .word 0x42200000                @ +20: DB_MAX, 40.0
    .word 0x42C80000                @ +24: CODE_STEP, 100.0
    .word 0x47FDE800                @ +28: CODE_0DB, 130000.0
    .word 0x47C35000                @ +32: CODE_OFF, 100000.0

@ midi_block.s - the MIDI block's messages (tools/features/midi_block.py): 20 times a second, from the key task's tick, every block
@ of the current preset whose model is the MIDI block (preset ID MIDI_PID, tools/patch_midi.py) is looked at: when one turns on or
@ off, or a preset loads with it, it sends what its knobs say on its channel (All: channels 1..16): a CC with On Value or Off Value,
@ or a PC of Number on turning on. The messages go out where the stock sends MIDI: the MIDI Out jack and USB.
@ A load is the stock's {1,6}, which the preset change 0x28df02fc posts after each load that worked, the same preset again too, as
@ the Command Center hears it: midi_block_loaded counts them, and the next look sends every MIDI block's message again. The boot's
@ load posts none, and the looks run before it, while a boot after an update loads other presets to rebuild them: the looks send
@ nothing until midi_block_booted, and the first look after it sends the boot's preset.
@ HX Edit's edit-buffer write (0x28df03a8, command 0x15) rebuilds the preset between its posts {3,0x10} and {3,0x11} or {3,0x12},
@ and a lookup there can fail (-51) at a block that stays: midi_block_write raises a flag for that time, and the looks wait and keep
@ what they knew, so after the write only a block it changed sends.
@ Every block position is looked up after a load and once a second (RESCAN); the looks between take only the positions a MIDI
@ block held, so a preset without one costs a byte compare. A block just placed sends nothing until it turns on or off.
.syntax unified
.thumb
.include "midi_block.inc"

.equ TICKS, 5                       @ 20 looks a second
.equ RESCAN, 20                     @ every position looked at once a second; the looks between take only the MIDI blocks' positions
.equ SLOTS, 40                      @ the block positions looked at: path A's and B's grids (path A's Output is 9)
.equ SENDER, 0x281252f0             @ the Command Center + 0x38: the MIDI sender's object
.equ KIND_CC, 3
.equ KIND_PC, 5
.equ UNKNOWN, 0xff                  @ a slot's state after a load: the block found there sends
.equ PLACED, 0xfe                   @ no MIDI block at the last look: one found there was just placed, and sends nothing
.equ WRITING, 5 + 2 * SLOTS          @ md_data + WRITING: 1 while HX Edit's edit-buffer write rebuilds the preset

.macro CALL fn
    ldr r12, =(\fn) | 1
    blx r12
.endm


@ midi_block_post(event): before the key events' post (0x28db8830); its class-3 events are the key task's 100 Hz tick
.thumb_func
midi_block_post:
    ldrb r1, [r0]
    cmp r1, #3
    it ne
    bxne lr
    push {r0, lr}
    bl midi_tick
    pop {r0, pc}

@ midi_block_loaded(event): before the post of 0x28df02fc's last event, in the task that loaded: {1,6} a load, {1,7} a failed one
.thumb_func
midi_block_loaded:
    ldrh r1, [r0]
    movw r2, #0x0601
    cmp r1, r2
    it ne
    bxne lr
    adr.w r0, md_data
    ldrb r1, [r0, #3]
    adds r1, #1
    strb r1, [r0, #3]
    bx lr

@ midi_block_write(event): before the posts of 0x28df03a8 (HX Edit's edit-buffer write): {3,0x10} before it rebuilds the preset
@ raises the flag; {3,0x11} after it and {3,0x12} on a failure lower it
.thumb_func
midi_block_write:
    ldrh r1, [r0]
    movw r2, #0x1003
    subs r1, r1, r2
    it ne
    movne r1, #1
    eor r1, r1, #1                  @ 1 for {3,0x10}
    adr.w r0, md_data
    strb r1, [r0, #WRITING]
    bx lr

@ midi_block_booted(): after the boot sets the stock's event callbacks (0x28d96fb8), after its preset load (0x28d96f74)
.thumb_func
midi_block_booted:
    adr.w r0, md_data
    movs r1, #1
    strb r1, [r0, #4]
    bx lr

@ midi_tick(): from the key task, 100 times a second
.thumb_func
midi_tick:
    adr.w r0, md_data
    ldrb r1, [r0, #4]
    cmp r1, #0
    it eq
    bxeq lr
    ldrb r1, [r0, #WRITING]
    cmp r1, #0
    it ne
    bxne lr                         @ no look while HX Edit's write rebuilds the preset
    ldrb r1, [r0]
    adds r1, #1
    cmp r1, #TICKS
    itt lo
    strblo r1, [r0]
    bxlo lr
    movs r1, #0
    strb r1, [r0]
    push {r3-r11, lr}               @ (r3 too: the stack stays 8-byte aligned for the calls)
    sub sp, #0x70                   @ +0 the bypass byte, +4 the value, +0x10 the block info (0x34), +0x50 the message (16)
    adr.w r11, md_data
    ldrb r0, [r11, #3]              @ the loads, once: one counted after this read makes the next look send again
    ldrb r1, [r11, #2]
    cmp r0, r1
    beq md_same
    strb r0, [r11, #2]              @ a load: every block's message again
    add r2, r11, #5
    movs r3, #UNKNOWN
    movs r1, #SLOTS
1:  strb r3, [r2], #1
    subs r1, #1
    bne 1b
    movs r3, #0
    strb r3, [r11, #1]              @ and every position looked at now
md_same:
    ldrb r0, [r11, #1]              @ looks left before the next full one
    cbz r0, md_full
    subs r0, #1
    strb r0, [r11, #1]
    movs r0, #0
    b md_count
md_full:
    movs r0, #RESCAN - 1
    strb r0, [r11, #1]
    movs r0, #1
md_count:
    str r0, [sp, #0x60]             @ 1: every position this look
    movs r4, #0                     @ the slot
md_slot:
    mov r5, r4                      @ its block position (0x28df0280's kind): every one, 0..SLOTS-1
    add r6, r11, #5
    add r6, r4                      @ its last state: 0 off, 1 on, UNKNOWN, PLACED; SLOTS on, 1 if a MIDI block was there
    ldr r0, [sp, #0x60]
    cmp r0, #0
    bne md_look
    ldrb r0, [r6, #SLOTS]
    cmp r0, #0
    beq md_next                     @ no lookups for a preset without a MIDI block until the next full look
md_look:
    add r0, sp, #0x10
    movs r1, #0
    movs r2, #0x34
    CALL 0x28e24b78
    CALL 0x28d92a98
    mov r1, r5
    add r2, sp, #0x10
    CALL 0x28e0fe94                 @ the block: its model's preset ID at +1
    cmp r0, #0
    blt md_none
    ldrb r0, [sp, #0x11]
    ldrb r1, [sp, #0x12]
    orr r0, r0, r1, lsl #8
    movw r1, #MIDI_PID
    cmp r0, r1
    bne md_none
    movs r0, #1
    strb r0, [r6, #SLOTS]
    movs r0, #UNKNOWN
    strb r0, [sp]
    CALL 0x28d92a98
    mov r1, r5
    mov r2, sp
    CALL 0x28e04514                 @ bypassed: 1; unwritten for an unknown block
    ldrb r7, [sp]
    cmp r7, #UNKNOWN
    beq md_next
    eor r7, r7, #1                  @ on: 1
    ldrb r0, [r6]
    cmp r0, r7
    beq md_next
    strb r7, [r6]
    cmp r0, #PLACED
    beq md_next                     @ a block just placed: its default Num 0 with On 127 would be a Bank Select
    mov r0, r5
    movs r1, #0
    bl md_param
    mov r8, r0                      @ Channel
    mov r0, r5
    movs r1, #1
    bl md_param
    mov r9, r0                      @ Type: 0 CC, 1 PC
    mov r0, r5
    movs r1, #2
    bl md_param
    mov r10, r0                     @ Number
    mov r0, r5
    cmp r7, #0
    ite ne
    movne r1, #3                    @ On Value
    moveq r1, #4                    @ Off Value
    bl md_param
    and r3, r0, #0x7f               @ the value
    str r3, [sp, #4]
    and r10, r10, #0x7f
    cmp r9, #0
    bne md_pc
    movs r9, #KIND_CC
    b md_kind
md_pc:
    cmp r7, #0
    beq md_next                     @ PC: nothing when the block turns off
    movs r9, #KIND_PC
md_kind:
    subs r8, #1                     @ the channel, 0..15; -1: All
    cmp r8, #15
    it gt
    movgt r8, #15
    cmp r8, #0
    ite lt
    movlt r5, #15                   @ All: channels 1..16, one message each
    movge r5, r8
    it lt
    movlt r8, #0
md_ch:
    add r0, sp, #0x50
    movs r1, #0
    str r1, [r0]
    str r1, [r0, #4]
    str r1, [r0, #8]
    str r1, [r0, #12]
    strb r9, [r0]
    strb r8, [r0, #8]
    strb r10, [r0, #9]
    ldr r3, [sp, #4]
    strb r3, [r0, #10]
    mov r1, r0
    ldr r0, =SENDER
    CALL 0x28dacf6c
    adds r8, #1
    cmp r8, r5
    ble md_ch
    b md_next
md_none:
    ldrb r0, [r11, #WRITING]
    cmp r0, #0
    bne md_next                     @ a look that began before the write: the lookup may have failed at a block that stays
    movs r0, #PLACED                @ no MIDI block here: one that comes takes its state silently
    strb r0, [r6]
    movs r0, #0
    strb r0, [r6, #SLOTS]
md_next:
    adds r4, #1
    cmp r4, #SLOTS
    blo md_slot
md_end:
    add sp, #0x70
    pop {r3-r11, pc}

@ md_param(code, index) -> the block's parameter index as a whole number (0 when it cannot be read)
md_param:
    push {r4-r6, lr}
    sub sp, #0x48                   @ +0, +4 the call's stack arguments; +8 the request (0x30); +0x38 the value {type, u32}
    mov r4, r0
    mov r5, r1
    add r0, sp, #8
    movs r1, #0
    movs r2, #0x40
    CALL 0x28e24b78
    movs r0, #0
    str r0, [sp]
    str r0, [sp, #4]
    mvn r0, #1                      @ -2: a parameter by its index
    str r0, [sp, #8]
    str r5, [sp, #12]
    CALL 0x28d92a98
    mov r1, r4
    add r2, sp, #8
    add r3, sp, #0x38
    CALL 0x28e11338
    cmp r0, #0
    blt md_param_none
    add r3, sp, #0x39               @ the value, unaligned
    ldrb r0, [r3]
    ldrb r1, [r3, #1]
    orr r0, r0, r1, lsl #8
    ldrb r1, [r3, #2]
    orr r0, r0, r1, lsl #16
    ldrb r1, [r3, #3]
    orr r0, r0, r1, lsl #24
    cmp r0, #0x10000
    blo md_param_done               @ a whole number
    lsrs r1, r0, #23                @ a float: rounded to a whole number (none here is negative or over 127)
    and r1, r1, #0xff
    rsbs r1, r1, #150               @ the shift
    ble md_param_none
    cmp r1, #24
    bgt md_param_none
    ubfx r2, r0, #0, #23
    orr r2, r2, #0x800000
    subs r1, #1
    movs r3, #1
    lsls r3, r1
    add r2, r3
    adds r1, #1
    lsr r0, r2, r1
    b md_param_done
md_param_none:
    movs r0, #0
md_param_done:
    add sp, #0x48
    pop {r4-r6, pc}

.ltorg
.align 2
md_data:                            @ +0 the tick count, +1 looks to the next full one, +2 the loads seen, +3 the loads counted,
    .byte 0, 0, 0xff, 0, 0          @ +4 booted, +5 each slot's last state, +5 + SLOTS whether a MIDI block was there, then WRITING
    .space 2 * SLOTS + 1

@ edit_keep.s - Edit Keep: the knobs HXtra adds to stock models keep their values when HX Edit writes the whole preset.
@ HX Edit writes the edit buffer whole (editor command 0x15) when a drag makes another block change places, from its own copy,
@ in which a block has only the knobs HX Edit's model list gives it: its record's first list is shorter than the model's, and the
@ load leaves the knobs past it at their defaults (docs/research/features/edit-keep.md).
@ ek_arm, before 0x15's rebuild of the preset (the call of 0x28df2038 at 0x28df03bc): for each block position of the two rows it
@ notes the block's model and the values of its first list, read one by one: as many as the block's info counts (+0x1c, the
@ count a preset holds as the first list's). The read alone does not tell where the list ends: on some blocks it gives one
@ value more, and a note one value longer than the list made a whole record look short, got a value put in, and the loader
@ then dropped the preset (docs/research/features/edit-keep.md).
@ ek_apply, before 0x28e0cc80(model, &{kind, path}, record), which applies one block's record: while armed, an effect's record
@ (type 6: the model's preset ID at +6, its values' count at +0x10, its first list's at +0x11, the values as {u8 type, u32 value}
@ from +0x12) whose first list is shorter than the one noted for the same model gets the noted values past its own put in, its
@ second list moved up, and both counts raised. Each noted block serves one record: the one whose values it holds as far as the
@ record's first list goes, so two blocks of one model keep their own values when they trade places. A record no note holds (an
@ imported or pasted preset) is left alone: a block never takes another's values.
@ ek_disarm, after that call.
@ Position independent, assembled by tools/m4asm.py.
.syntax unified
.thumb

.include "keep.inc"                 @ the stock functions, each unit's in tools/features/edit_keep.py, which asserts their bytes:
                                    @ CONTEXT () -> the block model's context
                                    @ BLOCK_INFO (context, position, &info[0x34]): < 0 for none; the model's preset ID at info + 1,
                                    @   its first list's count at info + 0x1c
                                    @ PARAM_READ (context, position, &{-2, index, u8 list}, &{u8 type, u32 value}, [sp] 0, [sp + 4] 0)
                                    @ MEMSET (dst, byte, count)
.equ FIRST, 24                      @ the most values of a first list noted: an added knob past them keeps its default
.equ NOTE, 4 + 5 * FIRST            @ a note: u16 the preset ID, u8 its first list's count, u8 used, the values
.equ NOTES, 16
.equ MOST, 48                       @ the most values a record may hold after the change (its buffer is 0x122 bytes)

.macro CALL fn
    ldr r12, =\fn
    blx r12
.endm

.thumb_func
ek_arm:
    push {r4-r11, lr}
    sub sp, #0x8c                   @ +0, +4 the reads' stack arguments; +8 the request (0x30); +0x38 the value; +0x40 the info (0x34): each pass clears 0x40 from +8, the value and the info's first 8 bytes with the request
    adr.w r4, ek_notes
    movs r5, #0                     @ the note's number
1:  cmp r5, #8                      @ positions 1..8 (row A) and 11..18 (row B)
    ite lo
    addlo r6, r5, #1
    addhs r6, r5, #3
    movs r0, #0
    strh r0, [r4]
    strb r0, [r4, #2]
    strb r0, [r4, #3]
    add r0, sp, #0x40
    movs r1, #0
    movs r2, #0x34
    CALL MEMSET
    CALL CONTEXT
    mov r1, r6
    add r2, sp, #0x40
    CALL BLOCK_INFO
    cmp r0, #0
    blt 4f
    ldrb.w r0, [sp, #0x41]
    ldrb.w r1, [sp, #0x42]
    orr r0, r0, r1, lsl #8
    strh r0, [r4]
    ldr r8, [sp, #0x5c]             @ the first list's count (info + 0x1c), read before the request's memset reaches the info
    cmp r8, #FIRST
    it hi
    movhi r8, #FIRST
    movs r7, #0                     @ the value's index
2:  cmp r7, r8
    bhs 3f
    add r0, sp, #8
    movs r1, #0
    movs r2, #0x40
    CALL MEMSET
    movs r0, #0
    str r0, [sp]
    str r0, [sp, #4]
    mvn r0, #1                      @ -2: a parameter by its index, in the first list
    str r0, [sp, #8]
    str r7, [sp, #12]
    CALL CONTEXT
    mov r1, r6
    add r2, sp, #8
    add r3, sp, #0x38
    CALL PARAM_READ
    cmp r0, #0
    blt 3f
    add r0, r7, r7, lsl #2
    adds r0, #4
    add r0, r4
    add r1, sp, #0x38
    ldr r2, [r1]                    @ the type and three bytes of the value
    str r2, [r0]
    ldrb r2, [r1, #4]
    strb r2, [r0, #4]
    adds r7, #1
    b 2b
3:  strb r7, [r4, #2]
4:  adds r4, #NOTE
    adds r5, #1
    cmp r5, #NOTES
    blo 1b
    adr.w r0, ek_armed
    movs r1, #1
    strb r1, [r0]
    add sp, #0x8c
    pop {r4-r11, pc}

.thumb_func
ek_disarm:
    adr.w r1, ek_armed
    movs r2, #0
    strb r2, [r1]
    bx lr

@ ek_apply(model, &{kind, path}, record): before 0x28e0cc80
.thumb_func
ek_apply:
    adr.w r3, ek_armed
    ldrb r3, [r3]
    cmp r3, #0
    it eq
    bxeq lr
    ldrb r3, [r2]
    cmp r3, #6
    it ne
    bxne lr
    push {r4-r8, lr}
    ldrb r0, [r2, #6]               @ the preset ID, unaligned
    ldrb r1, [r2, #7]
    orr r0, r0, r1, lsl #8
    ldrb r1, [r2, #8]
    ldrb r3, [r2, #9]
    orrs r1, r3
    bne 9f                          @ no model, or not one a note holds
    ldrb r6, [r2, #0x11]            @ the record's first list's count
    add r7, r6, r6, lsl #2          @ its bytes
    adr.w r4, ek_notes              @ an unused note of the model holding the record's values, as far as its first list goes
    movs r5, #NOTES
1:  ldrh r1, [r4]
    cmp r1, r0
    bne 2f
    ldrb r1, [r4, #3]
    cbnz r1, 2f
    ldrb r1, [r4, #2]
    cmp r1, r6
    blo 2f
    movs r1, #0
7:  cmp r1, r7
    bhs 3f
    add r3, r2, r1
    ldrb.w r12, [r3, #0x12]
    add r3, r4, r1
    ldrb r3, [r3, #4]
    adds r1, #1
    cmp r3, r12
    beq 7b
2:  adds r4, #NOTE
    subs r5, #1
    bne 1b
    b 9f
3:  movs r1, #1
    strb r1, [r4, #3]               @ used, whether it gives values or not
    ldrb r5, [r2, #0x10]            @ the record's values
    ldrb r6, [r2, #0x11]            @ its first list's
    ldrb r7, [r4, #2]               @ the noted first list's
    cmp r6, r5
    bhi 9f
    subs r8, r7, r6                 @ the values to put in
    ble 9f
    add r0, r5, r8
    cmp r0, #MOST
    bhi 9f
    add r3, r2, #0x12
    add r0, r5, r5, lsl #2
    add r0, r3                      @ the values' end
    add r1, r6, r6, lsl #2
    add r1, r3                      @ where the second list starts, and the new values go
    add r12, r8, r8, lsl #2         @ the bytes it moves up by
4:  cmp r0, r1
    bls 5f
    ldrb lr, [r0, #-1]!
    strb.w lr, [r0, r12]
    b 4b
5:  add r0, r6, r6, lsl #2
    adds r0, #4
    add r0, r4                      @ the noted values from the record's first count on
6:  ldrb lr, [r0], #1
    strb lr, [r1], #1
    subs r12, #1
    bne 6b
    add r5, r8
    strb r5, [r2, #0x10]
    strb r7, [r2, #0x11]
9:  pop {r4-r8, pc}

.ltorg
.balign 4
ek_armed:
    .byte 0
.balign 4
ek_notes:
    .space NOTE * NOTES
.balign 4

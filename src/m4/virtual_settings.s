@ virtual_settings.s - the Global Settings IDs HXtra serves itself (tools/setting_ids.py VIRTUAL, 0xcc..0xff): each value is a bit
@ field of the main-store record of a dead float ID 105..116, which the stock Globals file saves with the other 136 records.
@ tools/patch_menu.py owns GET_VALUE, the limits getter, the class function and the long-label function for virt_get, virt_limits,
@ virt_class and virt_label, and its HXtra turn and click caves enter virt_turn and virt_click. Features store through virt_set
@ (hxtra.inc's hxtra_setting_set), as the stock setter refuses these IDs. A from_default setting (FROM_DEFAULT in its width byte)
@ keeps its value less its default, modulo its values, so a field no build wrote yet reads its default; VIRT_FROM_DEFAULT assembles
@ that code only into a build that has one. The stock step moves an int whose range is wider than STEP_RANGE by range / 50 a detent
@ (0x28dfe762); VIRT_WIDE, in a build with such a setting, hands the step a STEP_RANGE window around the value instead, so every
@ setting moves one value a detent. A removed choice (REMOVED in its width byte, its numbers' mask in VIRT_REMOVED_TABLE) keeps its
@ stored number, so the choices after it keep theirs: a stored removed number reads the default, a turn steps over it, and virt_set
@ refuses it. GET_VALUE and the limits give stored numbers, as the menu paints the text and slider from them; only the turn's step
@ counts knob positions. VIRT_REMOVED assembles that code only into a build that has one. An extra value on a stock setting's knob
@ (EXTRA_COUNT of them) keeps its flag as a virtual setting on EXTRA_FLAG | the stock ID; patch_menu.py then owns the paint's reads
@ of a slot's limits and value for virt_paint_limits and virt_paint_get.
@ virt_globals wraps HX Edit's globals upload (0x56): a container the upload leaves as no int gets its record from before back.
.syntax unified
.thumb
.include "virtual.inc"
.equ RECORD, 40
.equ INT, 2
.equ ENTRY, 8                       @ a table entry: ID (2 bytes), container, first bit, bits, max, default, label index
.equ STEP_RANGE, 0x80               @ the widest int range the stock step moves one value a detent

.thumb_func
virt_get:                           @ GET_VALUE(r0 ID, r1 out): {type, value} at out
    cmp r0, #VIRT_FIRST
    blo 1f
    cmp r0, #VIRT_LAST
    bls 2f
.if EXTRA_COUNT
    tst r0, #EXTRA_FLAG             @ an extra value's flag
    bne 2f
.endif
1:  ldr r12, =GET_STOCK
    bx r12
2:  push {r4, lr}
    mov r4, r1
    bl find
    cbz r0, none
    bl value
    movs r1, #INT
    strb r1, [r4]
    str r0, [r4, #4]
    movs r0, #0
    pop {r4, pc}

.thumb_func
virt_limits:                        @ (r0 ID, r1 a 40-byte record): its value, limits and default, as a main-store record
    cmp r0, #VIRT_FIRST
    blo 1f
    cmp r0, #VIRT_LAST
    bls 2f
1:  ldr r12, =LIMITS_STOCK
    bx r12
2:  push {r4, lr}
    mov r4, r1
    bl find
    cbz r0, none
    mov r1, r4
    bl fill
    movs r0, #0
    pop {r4, pc}

none:                               @ an unused virtual ID: what the stock gives every ID it does not know
    mvn r0, #2
    pop {r4, pc}

.thumb_func
virt_class:                         @ (r0 ID, r1 out byte): 0, the main store's class, so the slider reads min and max as fill puts them
    cmp r0, #VIRT_FIRST
    blo 1f
    cmp r0, #VIRT_LAST
    bls 2f
1:  cmp r0, #0xcb
    ite ls
    ldrls r12, =CLASS_BELOW
    ldrhi r12, =CLASS_ABOVE
    bx r12
2:  push {r4, lr}
    mov r4, r1
    bl find
    cmp r0, #0
    beq none
    movs r0, #0
    strb r0, [r4]
    pop {r4, pc}

.thumb_func
virt_label:                         @ (r0 ID, r1 dst, r2 length): the long label
    cmp r0, #VIRT_FIRST
    blo 1f
    cmp r0, #VIRT_LAST
    bls 2f
1:  ldr r12, =LABEL_STOCK
    bx r12
2:  push {r4, r5, r6, lr}
    mov r5, r1
    mov r6, r2
    bl find
    cbz r0, 3f
    ldrb r1, [r0, #7]
    movs r2, #LABEL_LEN
    adr.w r3, labels
    mla r1, r1, r2, r3
    cmp r6, #LABEL_LEN
    it hi
    movhi r6, #LABEL_LEN
    mov r0, r5
    mov r2, r6
    ldr r3, =MEMCPY
    blx r3
    movs r0, #0
    pop {r4, r5, r6, pc}
3:  mvn r0, #2
    pop {r4, r5, r6, pc}

.thumb_func
virt_turn:                          @ the HXtra turn, from its cave: r0 view, r1 slot, r2 table, r3 page; r5 the delta
    push {r0-r3}
    push {r4, r6, r7, lr}
    sub sp, #64                     @ limits record at sp, current value at sp+40, stepped value at sp+48
    add.w r4, r3, r3, lsl #1
    add r4, r1
    ldrh.w r4, [r2, r4, lsl #1]
    mov r0, r4
    bl find
    movs r6, r0
.if EXTRA_COUNT
    beq.w turn_extra
.else
    beq turn_stock
.endif
    mov r1, sp
    bl fill
    movs r0, #INT
    strb r0, [sp, #40]
    ldr r7, [sp, #12]               @ fill's value
    str r7, [sp, #44]
.ifdef VIRT_WIDE
    ldrb r0, [r6, #5]
    cmp r0, #STEP_RANGE
    bls 1f
    sub.w r1, r7, #STEP_RANGE / 2   @ a wide setting: min and max a STEP_RANGE window around the value, within 0..max
    sub.w r2, r0, #STEP_RANGE
    cmp r1, r2
    it gt
    movgt r1, r2
    cmp r1, #0
    it lt
    movlt r1, #0
    str r1, [sp, #20]
    add.w r1, r1, #STEP_RANGE
    str r1, [sp, #28]
1:
.endif
.ifdef VIRT_REMOVED
    mov r0, r6
    bl removed
    str r0, [sp, #56]               @ kept past the step: sp+56 is free
    cbz r0, 4f
    mov r1, r0
    mov r0, r7
    bl to_knob                      @ the step counts knob positions: the value and max with the removed numbers left out
    str r0, [sp, #44]
    ldr r1, [sp, #56]
    ldr r0, [sp, #28]
    bl to_knob
    str r0, [sp, #28]
4:
.endif
    ldr r3, =SETTINGS_CTX
    blx r3
    sub sp, #16                     @ the step's stack arguments; the buffers above move up by 16
    add r1, sp, #64
    str r1, [sp]                    @ out
    movs r1, #0
    str r1, [sp, #4]                @ class
    movs r1, #1
    str r1, [sp, #8]                @ how: the knob's, with the shared count of encoder steps
    add r1, sp, #16
    add r2, sp, #56
    mov r3, r5
    ldr r12, =STEP_MATH
    blx r12
    add sp, #16
    cmp r0, #0
    blt turn_done
    ldrb r0, [sp, #48]
    cmp r0, #INT
    bne turn_done
    ldr r1, [sp, #52]
    ldrb r0, [r6, #5]
    cmp r1, r0
    it hi
    movhi r1, r0
.ifdef VIRT_REMOVED
    ldr r0, [sp, #56]
    cbz r0, 4f
    mov r2, r0
    mov r0, r1
    mov r1, r2
    bl to_stored
    mov r1, r0
4:
.endif
    cmp r1, r7
    beq turn_done
    mov r0, r6
    bl store
    ldr r0, [sp, #80]               @ the view
    mov r1, r4
    ldr r3, =CHANGED
    blx r3
turn_done:
    add sp, #64
    pop {r4, r6, r7, lr}
    add sp, #16
    ldr r12, =TURN_EXIT
    bx r12
turn_stock:
    add sp, #64
    pop {r4, r6, r7, lr}
    pop {r0-r3}
    ldr r12, =TURN_STUB
    bx r12
.if EXTRA_COUNT
turn_extra:                         @ a stock setting with an extra value: the knob steps over the stock values and the extra one; the
    mov r0, r4                      @ extra one sets the flag and leaves the stock value, a stock one clears it and is stored as a stock
    bl extra_value                  @ turn stores it
    movs r7, r0
    beq turn_stock
    mov r0, r4
    mov r1, sp
    ldr r3, =LIMITS_STOCK
    blx r3
    str r7, [sp, #28]               @ max: the extra value
    mov r0, r4
    add r1, sp, #40
    ldr r3, =GET_STOCK
    blx r3
    cmp r0, #0
    blt turn_stock
    ldr r0, [sp, #44]
    str r0, [sp, #56]               @ the stock value
    mov r0, r4
    bl extra_flag
    movs r6, r0
    beq turn_stock
    bl value
    cbz r0, 1f
    str r7, [sp, #44]               @ the flag set: the extra value is the current one
1:  ldr r3, =SETTINGS_CTX
    blx r3
    sub sp, #16
    add r1, sp, #64
    str r1, [sp]                    @ out
    movs r1, #0
    str r1, [sp, #4]                @ class
    movs r1, #1
    str r1, [sp, #8]                @ how
    add r1, sp, #16
    add r2, sp, #56
    mov r3, r5
    ldr r12, =STEP_MATH
    blx r12
    add sp, #16
    cmp r0, #0
    blt turn_done
    ldrb r0, [sp, #48]
    ldrb r1, [sp, #40]
    cmp r0, r1
    bne turn_done
    ldr r0, [sp, #52]
    ldr r1, [sp, #44]
    cmp r0, r1
    beq turn_done
    cmp r0, r7
    blo 2f
    mov r0, r6
    movs r1, #1
    bl store
    b 4f
2:  cmp r1, r7
    bne 3f
    mov r0, r6
    movs r1, #0
    bl store
3:  ldr r0, [sp, #52]
    ldr r1, [sp, #56]
    cmp r0, r1
    beq 4f
    ldr r3, =SETTINGS_CTX
    blx r3
    mov r1, r4
    add r2, sp, #48
    movs r3, #1
    ldr r12, =KNOB_SETTER
    blx r12
4:  ldr r0, [sp, #80]               @ the view
    mov r1, r4
    ldr r3, =CHANGED
    blx r3
    b turn_done
.endif

.thumb_func
virt_click:                         @ the HXtra click, from its cave: r0 view, r1 slot, r2 table, r3 page; r4 the view
    push {r0-r3}
    push {r5, r6, r7, lr}
    add.w r5, r3, r3, lsl #1
    add r5, r1
    ldrh.w r0, [r2, r5, lsl #1]
    bl find
    cbz r0, 1f
    ldrb r1, [r0, #6]
    bl store
    pop {r5, r6, r7, lr}
    add sp, #16
    ldr r12, =CLICK_DONE
    bx r12
1:
.if EXTRA_COUNT
    ldr r2, [sp, #24]               @ the table
    ldrh.w r6, [r2, r5, lsl #1]
    mov r0, r6
    bl extra_flag
    movs r7, r0
    beq 2f
    bl value
    cbz r0, 2f
    mov r0, r7                      @ the extra value chosen: the flag cleared, and the stock reset sets the stock default
    movs r1, #0
    bl store
    ldr r0, [sp, #16]               @ the view
    mov r1, r6
    ldr r3, =CHANGED
    blx r3
2:
.endif
    pop {r5, r6, r7, lr}
    pop {r0-r3}
    ldr r12, =CLICK_STUB
    bx r12

.thumb_func
virt_file_key:                      @ for the preset file's settings apply its cmp r11,#0x88: 'hi' skips the key's store
    sub r12, r11, #CONTAINER_FIRST
    cmp r12, #CONTAINER_COUNT
    bhs 1f
    cmp r11, #0                     @ a container: 'hi'
    bx lr
1:  cmp r11, #0x88
    bx lr

.thumb_func
virt_buffer_key:                    @ set edit buffer's settings loop, for its key's two loads: r6 the entry; a container skips its store
    ldr r3, [r6, #8]
    ldr r2, [sp, #0x1c]
    sub r12, r3, #CONTAINER_FIRST
    cmp r12, #CONTAINER_COUNT
    it lo
    addlo lr, lr, #BUFFER_KEY_SKIP
    bx lr

.equ GLOBALS_FIRST, RECORDS + CONTAINER_FIRST * RECORD + 8

.thumb_func
virt_globals:                       @ HX Edit's globals upload (r0 data, r1 length, r2 how) -> the stock handler's r0
    push {r4, r5, r6, lr}
    adr.w r4, globals_saved
    ldr r5, =GLOBALS_FIRST
    movs r3, #CONTAINER_COUNT
1:  ldrd r6, r12, [r5], #RECORD     @ each container's {type, value}, before the stock copy can overwrite it
    strd r6, r12, [r4], #8
    subs r3, #1
    bne 1b
    ldr r3, =GLOBALS_STOCK
    blx r3
    mov r6, r0
    ldr r0, =STORE_LOCK
    ldr r3, =MUTEX_LOCK
    blx r3
    adr.w r4, globals_saved
    ldr r5, =GLOBALS_FIRST
    movs r1, #CONTAINER_COUNT
    movs r2, #0
1:  ldrb r0, [r5]
    cmp r0, #INT
    beq 2f                          @ an int from the upload is kept: a backup taken under HXtra restores HXtra's settings
    ldrd r0, r3, [r4]               @ a float (a stock backup, or the reset after a failed record) gets its old record back
    ldrd r12, lr, [r5]
    cmp r0, r12
    it eq
    cmpeq r3, lr
    beq 2f
    strd r0, r3, [r5]
    movs r2, #1
2:  adds r4, #8
    adds r5, #RECORD
    subs r1, #1
    bne 1b
    cbz r2, 3f
    ldr r0, =DIRTY
    movs r1, #1
    strb r1, [r0]
3:  ldr r0, =STORE_LOCK
    ldr r3, =MUTEX_UNLOCK
    blx r3
    mov r0, r6
    pop {r4, r5, r6, pc}

.ltorg
.p2align 2
globals_saved:                      @ the containers' {type, value} from before the upload
    .space CONTAINER_COUNT * 8

.thumb_func
virt_set:                           @ (r0 ID, r1 value) -> r0 0, or -3 for an ID that is not a virtual setting: hxtra_setting_set's store
    push {r4, lr}
    mov r4, r1
    bl find
    cbz r0, 1f
    ldrb r1, [r0, #5]
    cmp r4, r1
    it ls
    movls r1, r4                    @ above max: max, where a knob would stop
.ifdef VIRT_REMOVED
    push {r0, r1}
    bl removed
    pop {r2, r3}
    lsrs r0, r3
    lsls r0, r0, #31
    bne 2f                          @ a removed choice's number: refused, nothing stored
    mov r0, r2
    mov r1, r3
.endif
    bl store
    movs r0, #0
    pop {r4, pc}
1:  mvn r0, #2
    pop {r4, pc}
.ifdef VIRT_REMOVED
2:  mvn r0, #21
    pop {r4, pc}

removed:                            @ r0 entry -> r0 the mask of its removed choices' numbers, 0 for none
    ldrb r1, [r0, #4]
    tst r1, #REMOVED
    beq 2f
    ldrh r1, [r0]
    adr.w r2, removed_table
1:  ldrh r3, [r2]
    adds r2, #4
    cmp r3, r1
    bne 1b                          @ a REMOVED setting always has a line
    ldrh r0, [r2, #-2]
    bx lr
2:  movs r0, #0
    bx lr

to_knob:                            @ r0 stored number, r1 mask -> r0 its knob position: less the removed numbers below it
    movs r2, #1
    lsls r2, r0
    subs r2, #1
    ands r1, r2
1:  cbz r1, 2f
    subs r0, #1
    subs r2, r1, #1
    ands r1, r2
    b 1b
2:  bx lr

to_stored:                          @ r0 knob position, r1 mask -> r0 its stored number: one more for each removed number at or below it
    movs r2, #0
1:  lsr.w r3, r1, r2
    cbz r3, 3f
    tst r3, #1
    beq 2f
    cmp r2, r0
    it ls
    addls r0, #1
2:  adds r2, #1
    b 1b
3:  bx lr
.endif

.if EXTRA_COUNT
.thumb_func
virt_paint_limits:                  @ the slot paint's limits (r0 ID, r1 record): a stock setting with an extra value has it as its max
    push {r4, r5, r6, lr}
    mov r4, r0
    mov r5, r1
    bl virt_limits
    mov r6, r0
    mov r0, r4
    bl extra_value
    cbz r0, 1f
    str r0, [r5, #28]
1:  mov r0, r6
    pop {r4, r5, r6, pc}

.thumb_func
virt_paint_get:                     @ the slot paint's value (r0 ID, r1 out): the extra value while its flag is set
    push {r3-r7, lr}
    mov r4, r0
    mov r5, r1
    bl virt_get
    mov r6, r0
    cmp r0, #0
    blt 1f
    mov r0, r4
    bl extra_value
    movs r7, r0
    beq 1f
    mov r0, r4
    bl extra_flag
    cbz r0, 1f
    bl value
    cbz r0, 1f
    str r7, [r5, #4]
1:  mov r0, r6
    pop {r3-r7, pc}

extra_value:                        @ r0 stock ID -> r0 its extra value, or 0 for none
    adr.w r1, extras
    movs r2, #EXTRA_COUNT
1:  ldrh r3, [r1]
    cmp r3, r0
    beq 2f
    adds r1, #4
    subs r2, #1
    bne 1b
    movs r0, #0
    bx lr
2:  ldrb r0, [r1, #2]
    bx lr

extra_flag:                         @ r0 stock ID -> r0 the table entry of its extra value's flag, or 0
    orr r0, r0, #EXTRA_FLAG
.endif
find:                               @ r0 ID -> r0 its table entry, or 0
    adr.w r1, table
    movs r2, #VIRT_COUNT
1:  ldrh r3, [r1]
    cmp r3, r0
    beq 2f
    adds r1, #ENTRY
    subs r2, #1
    bne 1b
    movs r0, #0
    bx lr
2:  mov r0, r1
    bx lr

record:                             @ r0 entry -> r0 its container's record
    ldrb r0, [r0, #2]
    movs r1, #RECORD
    ldr r2, =RECORDS
    mla r0, r0, r1, r2
    bx lr

mask:                               @ r0 entry -> r0 its field's mask, in place
    ldrb r1, [r0, #4]
.ifdef VIRT_FROM_DEFAULT
    bic r1, r1, #FROM_DEFAULT
.endif
.ifdef VIRT_REMOVED
    bic r1, r1, #REMOVED
.endif
    ldrb r2, [r0, #3]
    movs r0, #1
    lsls r0, r1                     @ a shift by 32 gives 0, so a 32-bit field's mask is all ones
    subs r0, #1
    lsls r0, r2
    bx lr

value:                              @ r0 entry -> r0 its value: the default while the container is no int (unset) or the field is above max
    push {r4, r5, r6, lr}
    mov r4, r0
    bl record
    mov r5, r0
    mov r0, r4
    bl mask
    ldrb r1, [r5, #8]
    cmp r1, #INT
    bne 1f
    ldr r1, [r5, #12]
    ands r0, r1
    ldrb r1, [r4, #3]
    lsrs r0, r1
.ifdef VIRT_REMOVED
    mov r5, r0
    mov r0, r4
    bl removed
    lsr.w r1, r0, r5
    mov r0, r5
    tst r1, #1
    bne 1f                          @ a removed choice's number: the default
.endif
    ldrb r1, [r4, #5]
    cmp r0, r1
.ifdef VIRT_FROM_DEFAULT
    bhi 1f
    ldrb r2, [r4, #4]
    tst r2, #FROM_DEFAULT
    beq 2f
    ldrb r2, [r4, #6]
    add r0, r2                      @ the field holds value - default, modulo max + 1
    cmp r0, r1
    itt hi
    subhi r0, r0, r1
    subhi r0, r0, #1
    b 2f
.else
    bls 2f
.endif
1:  ldrb r0, [r4, #6]
2:  pop {r4, r5, r6, pc}

fill:                               @ r0 entry, r1 a 40-byte record: {0, ID, {int, value}, {int, 0}, {int, max}, {int, default}}
    push {r4, r5, r6, lr}
    mov r4, r0
    mov r5, r1
    bl value
    movs r1, #0
    movs r2, #INT
    str r1, [r5]
    ldrh r3, [r4]
    str r3, [r5, #4]
    strb r2, [r5, #8]
    str r0, [r5, #12]
    strb r2, [r5, #16]
    str r1, [r5, #20]
    strb r2, [r5, #24]
    ldrb r3, [r4, #5]
    str r3, [r5, #28]
    strb r2, [r5, #32]
    ldrb r3, [r4, #6]
    str r3, [r5, #36]
    pop {r4, r5, r6, pc}

store:                              @ r0 entry, r1 value: its field set in the container, an int from then on, and the store unsaved
    push {r4, r5, r6, lr}
    mov r4, r0
    mov r5, r1
.ifdef VIRT_FROM_DEFAULT
    ldrb r1, [r4, #4]
    tst r1, #FROM_DEFAULT
    beq 3f
    ldrb r1, [r4, #6]
    subs r5, r5, r1                 @ value - default, modulo max + 1
    bpl 3f
    ldrb r1, [r4, #5]
    add r5, r1
    adds r5, #1
3:
.endif
    ldr r0, =STORE_LOCK
    ldr r3, =MUTEX_LOCK
    blx r3
    mov r0, r4
    bl record
    mov r6, r0
    ldrb r1, [r6, #8]
    cmp r1, #INT
    beq 1f
    ldrb r0, [r4, #2]
    bl defaults
    b 2f
1:  ldr r0, [r6, #12]
2:  push {r0}
    mov r0, r4
    bl mask
    pop {r1}
    bic.w r1, r1, r0
    ldrb r2, [r4, #3]
    lsl.w r3, r5, r2
    ands r3, r0
    orrs r1, r3
    str r1, [r6, #12]
    movs r1, #INT
    strb r1, [r6, #8]
    ldr r0, =DIRTY
    movs r1, #1
    strb r1, [r0]
    ldr r0, =STORE_LOCK
    ldr r3, =MUTEX_UNLOCK
    blx r3
    pop {r4, r5, r6, pc}

defaults:                           @ r0 container -> r0 every field's default in place: an unset container's starting value
    push {r4, r5}
    adr.w r1, table
    movs r2, #VIRT_COUNT
    movs r3, #0
1:  ldrb r4, [r1, #2]
    cmp r4, r0
    bne 2f
    ldrb r4, [r1, #6]
.ifdef VIRT_FROM_DEFAULT
    ldrb r5, [r1, #4]
    tst r5, #FROM_DEFAULT
    it ne
    movne r4, #0                    @ a from_default field holds its default as 0
.endif
    ldrb r5, [r1, #3]
    lsls r4, r5
    orrs r3, r4
2:  adds r1, #ENTRY
    subs r2, #1
    bne 1b
    mov r0, r3
    pop {r4, r5}
    bx lr

.ltorg
.p2align 2
table:
    VIRT_TABLE
labels:
    VIRT_LABELS
.if EXTRA_COUNT
.p2align 1
extras:
    VIRT_EXTRAS
.endif
.ifdef VIRT_REMOVED
.p2align 1
removed_table:                      @ ID, mask of its removed choices' numbers: a line for each REMOVED setting
    VIRT_REMOVED_TABLE
.endif

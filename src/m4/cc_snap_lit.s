@ cc_snap_lit.s - display only: stands in for the LED's and box's value reads, never for the reads a press acts on.
.syntax unified
.thumb
.include "cc_snap.inc"
.equ RECORDS, 0xc
.equ ENTRIES, 0x1e8                 @ 9-byte entries: the slot, then parameters 0..6; no type, which is the live slot's
.equ ENTRY, 9
.equ PRESS, 2
.equ RELEASE, 3
.equ FIRST_SNAP, 3                  @ values are bank-relative: in bank B, 3 is snapshot 4

.thumb_func
.global cs_value
cs_value:
    push {r3, r4, r5, r6, r7, lr}      @ r3 only keeps the stack 8-byte aligned
    mov r4, r0
    mov r5, r1
    ldr r3, =CC_VALUE
    blx r3
    mov r6, r0
    subs r1, r0, #FIRST_SNAP
    cmp r1, #SNAP_COUNT
    bhs cs_stock
    ldr r3, =MANAGER_GET
    blx r3
    ldrb.w r7, [r0, #SNAP_CUR]
    cmp r7, #SNAP_COUNT
    bhs cs_stock
    adds r7, #FIRST_SNAP
    mov r1, r4
    mov r2, r5
    mov r3, r7
    bl cs_calls
    cbz r0, cs_stock
    mov r6, r7
cs_stock:
    mov r0, r6
    pop {r3, r4, r5, r6, r7, pc}

cs_calls:                           @ another snapshot's entry counts: on a cycling switch the live Press is already the next one
    push {r4, r5, r6, r7, r8, lr}
    rsb r12, r2, r2, lsl #3
    add r12, r1
    add.w r12, r12, #CC_PARAMS
    ldrb.w r4, [r12, #PRESS]
    cmp r4, r3
    beq cs_yes
    ldrb.w r4, [r12, #RELEASE]
    cmp r4, r3
    beq cs_yes
    ldrb.w r4, [r0, #SNAP_SWITCHES]
    cmp r4, #MAX_SWITCHES
    it hi
    movhi r4, #MAX_SWITCHES         @ never read past a record, whatever a mid-swap count says
    addw r5, r0, #RECORDS + ENTRIES
    movs r6, #0
cs_record:
    cmp r6, #SNAP_COUNT
    bhs cs_no
    mov r8, r5
    movs r7, #0
cs_entry:
    cmp r7, r4
    bhs cs_next_record
    ldrb.w r1, [r8]
    cmp r1, r2
    bne cs_next_entry
    ldrb.w r1, [r8, #1 + PRESS]
    cmp r1, r3
    beq cs_yes
    ldrb.w r1, [r8, #1 + RELEASE]
    cmp r1, r3
    beq cs_yes
cs_next_entry:
    add r8, #ENTRY
    adds r7, #1
    b cs_entry
cs_next_record:
    addw r5, r5, #SNAP_RECORD
    adds r6, #1
    b cs_record
cs_no:
    movs r0, #0
    pop {r4, r5, r6, r7, r8, pc}
cs_yes:
    movs r0, #1
    pop {r4, r5, r6, r7, r8, pc}

.ltorg

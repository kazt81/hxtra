@ led_resend.s - LED Resend: a footswitch ring's colour that the LED I2C link dropped is sent again once there is room.
@ The LED send 0x28d9d72c(message) puts each 8-byte frame into the I2C TX buffer (0x281ced64, 80 bytes) under the TX lock, and
@ when the free bytes are fewer than the frame's it only lets the lock go: the message is dropped and nothing sends it again, so
@ the ring keeps its last colour until its next change (docs/research/features/led-resend.md). A ring colour message is
@ {0, ring 0..2, 0, R%, G%, B%}, 6 bytes.
@ lr_free owns that send's read of the free bytes (0x28d9d838) and lr_fit and lr_drop its two unlocks (0x28d9d86c after the
@ frame went in, 0x28d9d888 after a drop), so all three run inside the TX lock, with the message at r5. lr_drop keeps a dropped
@ ring colour and marks its ring; lr_fit clears the mark of a ring whose colour went in; both count the ring's messages (GEN).
@ lr_tick, after the footswitch tick (class 3, 100 Hz, in the key task, whose stack the stock LED refresh already uses), sends
@ the kept colour of the first marked ring through the same send when the buffer has ROOM free bytes. A resend that would land
@ after a newer message for its ring (GEN moved since lr_tick copied it) reads no free bytes in lr_free, so it is dropped and
@ lr_drop leaves the newer one's state alone. A dropped resend keeps its mark, for the next tick.
@ Position independent, assembled by tools/m4asm.py.
.syntax unified
.thumb

.include "resend.inc"               @ from tools/features/led_resend.py CALLED, which asserts their bytes:
                                    @ FREE (byte ring) -> its free bytes
                                    @ SEND (message): the LED I2C send
                                    @ UNLOCK (mutex)
                                    @ and TX_BUF, the I2C TX buffer's byte ring
.equ RINGS, 3
.equ MSG, 6                         @ a ring colour message's bytes; its frame in the buffer is 8
.equ ROOM, 16                       @ the free bytes a resend waits for: its own frame and one more

lr_free:                            @ owns the bl of FREE at 0x28d9d838, in the TX lock: no free bytes for a resend gone stale
    push {r4, lr}
    ldr r12, =FREE
    blx r12
    adr.w r1, lr_buf
    cmp r5, r1
    bne lr_free_done
    ldrb r2, [r5, #1]
    adr.w r3, lr_gen
    ldrb r2, [r3, r2]
    adr.w r3, lr_sent
    ldrb r3, [r3]
    cmp r2, r3
    it ne
    movne r0, #0
lr_free_done:
    pop {r4, pc}

lr_fit:                             @ owns the bl of UNLOCK at 0x28d9d86c (r0 the TX lock): the message at r5 went in
    ldrb r1, [r5]
    cbnz r1, lr_unlock
    ldrb r1, [r5, #1]
    cmp r1, #RINGS
    bhs lr_unlock
    adr.w r2, lr_pend
    movs r3, #0
    strb r3, [r2, r1]
    b lr_count

lr_drop:                            @ owns the bl of UNLOCK at 0x28d9d888 (r0 the TX lock): the message at r5 is dropped
    ldrb r1, [r5]
    cbnz r1, lr_unlock
    ldrb r1, [r5, #1]
    cmp r1, #RINGS
    bhs lr_unlock
    adr.w r2, lr_buf
    cmp r5, r2
    beq lr_unlock                   @ a resend: its ring keeps its mark and its kept colour
    adr.w r2, lr_slots
    add.w r2, r2, r1, lsl #3
    ldrb r3, [r5, #3]
    strb r3, [r2, #3]
    ldrb r3, [r5, #4]
    strb r3, [r2, #4]
    ldrb r3, [r5, #5]
    strb r3, [r2, #5]
    adr.w r2, lr_pend
    movs r3, #1
    strb r3, [r2, r1]
lr_count:
    adr.w r2, lr_gen
    ldrb r3, [r2, r1]
    adds r3, #1
    strb r3, [r2, r1]
lr_unlock:
    ldr r12, =UNLOCK
    bx r12

lr_tick:                            @ after the footswitch tick, in the key task: one marked ring's kept colour, when it fits
    push {r4, r5, r6, lr}
    adr.w r4, lr_pend
    movs r5, #0
lr_find:
    ldrb r0, [r4, r5]
    cbnz r0, lr_found
    adds r5, #1
    cmp r5, #RINGS
    blo lr_find
    b lr_done
lr_found:
    ldr r0, =TX_BUF
    ldr r12, =FREE
    blx r12
    cmp r0, #ROOM
    blo lr_done
    adr.w r3, lr_gen
    ldrb r6, [r3, r5]
    adr.w r1, lr_slots
    add.w r1, r1, r5, lsl #3
    adr.w r2, lr_buf
    movs r3, #0
    strb r3, [r2]
    strb r5, [r2, #1]
    strb r3, [r2, #2]
    ldrb r3, [r1, #3]
    strb r3, [r2, #3]
    ldrb r3, [r1, #4]
    strb r3, [r2, #4]
    ldrb r3, [r1, #5]
    strb r3, [r2, #5]
    adr.w r3, lr_gen
    ldrb r3, [r3, r5]
    cmp r3, r6
    bne lr_done                     @ a message for the ring came while copying: the next tick reads it
    adr.w r3, lr_sent
    strb r6, [r3]
    adr.w r0, lr_buf
    ldr r12, =SEND
    blx r12
lr_done:
    pop {r4, r5, r6, pc}

.ltorg
.balign 4
lr_slots:                           @ per ring, its last dropped colour message (8 bytes each; R, G, B at +3..+5)
    .space 8 * RINGS
lr_buf:                             @ the message lr_tick sends, which only it writes
    .space 8
lr_gen:                             @ per ring, a count of its colour messages that went in or were dropped
    .space 4
lr_pend:                            @ per ring, 1 while its kept colour waits to be sent again
    .space 4
lr_sent:                            @ the ring's count when lr_tick copied the resend in lr_buf
    .space 4

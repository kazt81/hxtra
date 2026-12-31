@ hang_guard.s - Hang Guard's restart: the HardFault vector and the vectors the stock app leaves on a bkpt point here. A fault,
@ or a stock assert (cpsid i; bkpt, which with no debugger becomes a HardFault even with interrupts off), then restarts the unit
@ as the stock restart does, instead of leaving it stopped until a power cycle. No stack (the fault may come from one), no calls.
@ The third fault in a row that comes within 60 s of its boot stops the unit as stock does, so a build or preset that faults at
@ every boot does not restart it for ever.
@ hg_notify_blocks: the notify builder's call of the block allocator, which would read the pool through a null message.
@ Position independent, assembled by tools/m4asm.py.
.syntax unified
.thumb

.include "guard.inc"                @ NOTIFY_BLOCKS, the unit's block allocator (HX Stomp 0x28d93b1c), from tools/features/hang_guard.py

.equ DFU_STR, 0x1001ff00            @ the bootloader's "BootIntoDfu!" (16 bytes): cleared, so the restart boots the app
.equ RESTART, 0x100000f1            @ the stock restart: two pins back to stock, a wait, the reset generator's core reset
.equ CLOCK, 0x10081008              @ the SysTick's count, 64 bits, one every 10 us, zeroed at boot
.equ EARLY, 6000000                 @ 60 s of it
.equ RECORD, 0x10010000             @ SRAM no stock code uses, kept over a restart: MAGIC, the count, ~(MAGIC + the count)
.equ MAGIC, 0x31524748              @ "HGR1"
.equ STOP_AT, 3

hg_restart:
    cpsid i
    ldr r0, =RECORD
    ldr r12, =MAGIC
    ldr r1, [r0]
    ldr r2, [r0, #4]
    ldr r3, [r0, #8]
    cmp r1, r12
    bne 1f
    add r1, r1, r2
    mvns r1, r1
    cmp r1, r3
    bne 1f
    cmp r2, #STOP_AT
    blo 2f
1:  movs r2, #0                     @ no record: a power cycle leaves these words garbled, not cleared
2:  ldr r1, =CLOCK
    ldr r3, [r1, #4]
    ldr r1, [r1]
    cbnz r3, 3f
    ldr r3, =EARLY
    cmp r1, r3
    bhs 3f
    adds r2, #1
    b 4f
3:  movs r2, #0
4:  subs r3, r2, #STOP_AT
    it eq
    moveq r2, #0                    @ after the stop, the power cycle starts a new row even if the words survive it
    str r12, [r0]
    str r2, [r0, #4]
    add r1, r12, r2
    mvns r1, r1
    str r1, [r0, #8]
    dsb
    cbz r3, stop
    ldr r0, =DFU_STR
    movs r1, #0
    str r1, [r0]
    str r1, [r0, #4]
    str r1, [r0, #8]
    str r1, [r0, #12]
    dsb
    ldr r0, =RESTART
    bx r0
stop:
    b stop                          @ as stock: interrupts off, here until a power cycle
.ltorg

.thumb_func
hg_notify_blocks:                   @ (message, bytes) -> 0x28d93b1c's result; -1 for no message, as for no block
    cbz r0, 1f                      @ the builder does not check 0x28d93884's 0 (no message free): the allocator would read address 0x40
    ldr r12, =NOTIFY_BLOCKS
    bx r12
1:  mov.w r0, #-1                   @ the builder then returns 0, its listener 2, and the fan-out keeps the event for later
    bx lr
.ltorg

.thumb_func
hg_link_send:                       @ r12 = a stock method that writes one message to the DSP: it, with the link's lock held
    push {r4-r7, lr}
    sub sp, #20                     @ four stack arguments and r3; the caller's own start at sp + 40
    mov r4, r12
    mov r5, r0
    mov r6, r1
    mov r7, r2
    str r3, [sp, #16]
    ldr r0, =LINK_LOCK              @ the stock recursive mutex, which stock takes only around its batched sends
    ldr r12, =MUTEX_LOCK
    blx r12
    ldr r3, [sp, #40]
    str r3, [sp]
    ldr r3, [sp, #44]
    str r3, [sp, #4]
    ldr r3, [sp, #48]
    str r3, [sp, #8]
    ldr r3, [sp, #52]
    str r3, [sp, #12]
    ldr r3, [sp, #16]
    mov r12, r4
    mov r4, r0                      @ 0: the lock is held (it is refused only in an interrupt)
    mov r0, r5
    mov r1, r6
    mov r2, r7
    blx r12
    mov r5, r0
    cbnz r4, 1f
    ldr r0, =LINK_LOCK
    ldr r12, =MUTEX_UNLOCK
    blx r12
1:  mov r0, r5
    add sp, #20
    pop {r4-r7, pc}
.ltorg

@ hang_guard.s - Hang Guard's restart: the HardFault vector and the vectors the stock app leaves on a bkpt point here. A fault,
@ or a stock assert (cpsid i; bkpt, which with no debugger becomes a HardFault even with interrupts off), then restarts the unit
@ as the stock restart does, instead of leaving it stopped until a power cycle. No stack (the fault may come from one), no calls.
@ The third fault in a row that comes within 60 s of its boot stops the unit as stock does, so a build or preset that faults at
@ every boot does not restart it for ever. Position independent, assembled by tools/m4asm.py.
.syntax unified
.thumb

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

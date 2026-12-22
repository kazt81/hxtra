@ dsp_watch.s - the M4 side of DSP Watch (tools/features/dsp_watch.py), a measuring build for the DSP-limit test.
@ dsp_watch_frame, before the DSP stream's receive callback (in the link task, prio 0x46, interrupts on): a whole frame (the magic
@ in word 0) whose messages stop before word 225 and whose word 240 reads 0x0D5A in its high half carries the SHARC's counters in
@ words 225..239; each window's words are read once, from its second such frame: the totals as received, the window maxima
@ (231..233, 238) as the largest since the last report. It sends nothing and waits for nothing.
@ dsp_watch_post, before the UI events' post (in the consumer task, prio 0x3c): every DW_TICKS-th class-3 event (the key task's
@ 100 Hz tick) takes a snapshot of every field into the report's CCs; the ticks after it send them, DW_PER_TICK at most each,
@ through the stock MIDI sender as midi_block.s does, and only when the sender's lock is free: a tick never waits for it. A
@ snapshot due while the last report still goes out is skipped and counted.
@ dsp_watch_idle (DW_IDLE), the idle task in place of the stock `b .`: it reads CYCCNT over and over; a read-to-read time up to
@ DW_C cycles is clean, a longer one a gap (an interrupt or another task ran), and min(time, DW_C) counts as idle. It runs on the
@ stock 0x50-byte idle stack: it pushes nothing, calls nothing and uses no FP instruction, so a preemption stacks only the basic
@ frame and PendSV's r4-r11 and flag. The clean path keeps everything in registers; a gap stores them with one stmia, and a read
@ after the store starts the next time, so the store's own time is never taken for a gap.
@ Position independent, assembled by tools/m4asm.py at build time.
.syntax unified
.thumb
.include "dsp_watch.inc"

.equ MARK, 0x0d5a                   @ word 240's high half
.equ MAGIC, 0xf00dface              @ word 0, 0xFACEF00D halfword-swapped: the stock callback drops a frame without it
.equ TAIL, 225                      @ the SHARC's words from here: a frame whose messages (from word 2) reach it is not read
.equ STALE, 256                     @ windows (about 22 s): a frame this far behind the last one noted is left
.equ SENDER, 0x281252f0             @ the MIDI sender's object (midi_block.s)
.equ SEND, 0x28dacf6c               @ (sender, message of 16 bytes); it takes LOCK itself, which is recursive
.equ LOCK, 0x281e21e0               @ the sender's mutex: a blocking lock in SEND (0x28dacf8c), no priority inheritance
.equ TRYLOCK, 0x28e24c20            @ (mutex) -> 0, or -1 when another task holds it (0x10000570)
.equ UNLOCK, 0x28e24a30             @ (mutex) (0x100005b4)
.equ KIND_CC, 3
.equ TICK, 0x10081008               @ the kernel's tick count, 100 kHz (SysTick 0x10000634)
.equ DEMCR, 0xe000edfc
.equ TRCENA, 0x01000000
.equ DWT, 0xe0001000                @ DWT_CTRL, CYCCNT at +4
.equ CYCCNTENA, 1
.equ MAXIMA, (1 << 6) | (1 << 7) | (1 << 8) | (1 << 13)    @ words 231..233 and 238, from 225

.equ RX_SEQ, 0                      @ dw_rx: word 240 of the frame RX_WORDS came from; up to RX_AGAIN in the report's order
.equ RX_FRAMES, 4                   @ marked frames since the last report
.equ RX_WORDS, 8                    @ words 225..239
.equ RX_AGAIN, 68                   @ 1: the words of the window last noted are not read yet
.equ RX_SEEN, 72                    @ word 240 of the last frame noted (0: none yet)
.equ IDLE_CYCLES, 0                 @ dw_idle: the idle task's registers, as each gap stores them (r4, r5, r6, r8, r10, r11)
.equ IDLE_CLEAN, 4
.equ IDLE_GAPS, 8
.equ IDLE_MIN, 12
.equ IDLE_MAX, 16
.equ IDLE_TAKEN, 20                 @ the reporter's request the idle task last took (stored last: a torn store keeps the old one)
.equ IDLE_ASKED, 24                 @ the reporter's request for a new least and most, written by the reporter alone
.equ REP_TICKS, 0                   @ dw_rep: class-3 events since the last snapshot
.equ REP_NEXT, 4                    @ the next CC to send, DW_CCS when none
.equ REP_NUMBER, 8                  @ reports taken
.equ REP_SKIPPED, 12                @ snapshots skipped
.equ REP_TICK, 16                   @ at the last snapshot: the kernel tick, the idle task's cycles, clean reads and gaps, CYCCNT
.equ REP_IDLE, 20
.equ REP_CLEAN, 24
.equ REP_GAPS, 28
.equ REP_CYC, 32

.if DW_F_SIDLE - DW_F_SEQ != 16 || DW_F_FRAMES != DW_F_SEQ + 1 || DW_F_LOST != DW_F_SEQ + 2
.error "seq, frames and words 225..239 must be fields in a row, as dw_rx holds them"
.endif
.if DW_F_LINK_MAXMSG - DW_F_LINK_RX != DW_LINK_WORDS - 1 || DW_F_DCYC - DW_F_IDLE != 5
.error "the link's words and the idle task's fields must be fields in a row"
.endif

.macro CALL fn
    ldr r12, =(\fn) | 1
    blx r12
.endm


@ dsp_watch_frame(link, frame): before the DSP stream's receive callback (0x28da6134); words halfword-swapped. The SHARC leaves
@ the tail alone when it fills a send buffer, so a batch of messages that reaches word 225 overwrites the counters and keeps the
@ mark: such a frame is not read. Each frame repeats its window's words until the next window. The first frame of a window may
@ be torn (the SHARC wrote the words while it went out) and is only noted; the next one gives every word, so a window's maxima
@ count once. A frame up to STALE windows behind the last one noted is a send buffer the SHARC left as it was (its guard for a
@ long message batch): its words would step the totals back, and are not read
.thumb_func
dsp_watch_frame:
    ldr.w r2, [r1, #4 * (TAIL + 15)]
    ror.w r2, r2, #16
    lsrs r3, r2, #16
    movw r12, #MARK
    cmp r3, r12
    it ne
    bxne lr
    ldr r3, [r1, #4]
    lsrs r3, r3, #16                @ word 1's low half: the messages' words
    cmp r3, #TAIL - 2
    it hi
    bxhi lr
    ldr r3, [r1]
    ldr r0, =MAGIC
    cmp r3, r0
    it ne
    bxne lr
    adr.w r0, dw_rx
    ldr r3, [r0, #RX_FRAMES]
    adds r3, #1
    it ne
    strne r3, [r0, #RX_FRAMES]      @ stops at its top
    ldr r3, [r0, #RX_SEEN]
    cmp r2, r3
    beq dw_same
    cmp.w r12, r3, lsr #16
    bne dw_window                   @ no frame noted yet
    subs r3, r2, r3
    lsls r3, r3, #16                @ its window less the last one noted, modulo 2^16, in the top half
    cmp.w r3, #-(STALE << 16)
    bhs dw_leave
dw_window:
    str r2, [r0, #RX_SEEN]
    movs r3, #1
    str r3, [r0, #RX_AGAIN]
    bx lr
dw_same:
    ldr r3, [r0, #RX_AGAIN]
    cbz r3, dw_leave
    movs r3, #0
    str r3, [r0, #RX_AGAIN]
    str r2, [r0, #RX_SEQ]
    push {r4, lr}
    adds r0, #RX_WORDS
    add.w r1, r1, #4 * TAIL
    movw r12, #MAXIMA               @ bit i: word TAIL + i is a window's maximum
    movs r2, #0
1:  ldr.w r3, [r1, r2, lsl #2]
    ror.w r3, r3, #16
    lsrs.w r12, r12, #1
    bcc 2f
    ldr.w r4, [r0, r2, lsl #2]
    cmp r3, r4
    it lo
    movlo r3, r4                    @ the larger
2:  str.w r3, [r0, r2, lsl #2]
    adds r2, #1
    cmp r2, #15
    blo 1b
    pop {r4, pc}
dw_leave:
    bx lr

@ dsp_watch_post(event): before the UI events' post (0x28db8830); its class-3 events are the key task's 100 Hz tick
.thumb_func
dsp_watch_post:
    ldrb r1, [r0]
    cmp r1, #3
    it ne
    bxne lr
    push {r4-r6, lr}
    adr.w r4, dw_rep
    ldr r0, [r4, #REP_TICKS]
    adds r0, #1
    cmp r0, #DW_TICKS
    bhs 1f
    str r0, [r4, #REP_TICKS]
    b dw_drain
1:  movs r0, #0
    str r0, [r4, #REP_TICKS]
    ldr r0, [r4, #REP_NEXT]
    cmp r0, #DW_CCS
    bhs 2f
    ldr r0, [r4, #REP_SKIPPED]      @ the last report still goes out: this snapshot is skipped
    adds r0, #1
    str r0, [r4, #REP_SKIPPED]
    b dw_drain
2:  bl dw_snapshot
    pop {r4-r6, pc}                 @ its CCs go from the next tick on
dw_drain:
    ldr r0, [r4, #REP_NEXT]
    cmp r0, #DW_CCS
    bhs 5f
    ldr r0, =LOCK                   @ held by another task: this tick's CCs go on the next one
    CALL TRYLOCK
    cmp r0, #0
    bne 5f
    movs r5, #DW_PER_TICK
3:  ldr r0, [r4, #REP_NEXT]
    cmp r0, #DW_CCS
    bhs 4f
    adds r1, r0, #1
    str r1, [r4, #REP_NEXT]
    bl dw_send
    subs r5, #1
    bne 3b
4:  ldr r0, =LOCK
    CALL UNLOCK
5:  pop {r4-r6, pc}

@ dw_send(i): the report's CC i: 0 the start, DW_CCS - 1 the end, the fields' between, on channel 16
dw_send:
    push {r4, lr}
    sub sp, #16                     @ the message
    adr.w r1, dw_ccs
    ldrb r2, [r1, r0]
    movs r3, #DW_CC_DATA
    cmp r0, #0
    it eq
    moveq r3, #DW_CC_START
    cmp r0, #DW_CCS - 1
    it eq
    moveq r3, #DW_CC_END
    movs r0, #0
    str r0, [sp]
    str r0, [sp, #4]
    str r0, [sp, #8]
    str r0, [sp, #12]
    movs r0, #KIND_CC
    strb.w r0, [sp]
    movs r0, #DW_CHANNEL
    strb.w r0, [sp, #8]
    strb.w r3, [sp, #9]
    strb.w r2, [sp, #10]
    mov r1, sp
    ldr r0, =SENDER
    CALL SEND
    add sp, #16
    pop {r4, pc}

@ dw_snapshot(): every field into dw_ccs, and the next CC to send to the start
dw_snapshot:
    push {r3-r11, lr}
    sub sp, #(4 * DW_FIELDS + 7) & ~7       @ the fields' values, in order
    mov r7, sp
    adr.w r6, dw_rep
    movs r0, #DW_VERSION
    str r0, [r7, #4 * DW_F_VERSION]
    ldr r1, =TICK
    ldr r0, [r1]
    ldr r1, [r6, #REP_TICK]
    str r0, [r6, #REP_TICK]
    subs r0, r0, r1
    str r0, [r7, #4 * DW_F_DTICK]
    adr.w r5, dw_rx                 @ the frames' words at once: the link task may not write between the copy and the resets
    add.w r4, r7, #4 * DW_F_SEQ
    mrs r12, primask
    cpsid i
    ldmia r5!, {r0-r3, r8-r11}
    stmia r4!, {r0-r3, r8-r11}
    ldmia r5!, {r0-r3, r8-r11}
    stmia r4!, {r0-r3, r8-r11}
    ldr r0, [r5]
    str r0, [r4]
    subs r5, #64
    movs r0, #0
    str r0, [r5, #RX_FRAMES]
    str r0, [r5, #RX_WORDS + 4 * 6]
    str r0, [r5, #RX_WORDS + 4 * 7]
    str r0, [r5, #RX_WORDS + 4 * 8]
    str r0, [r5, #RX_WORDS + 4 * 13]
    msr primask, r12
    ldr r0, [r7, #4 * DW_F_GMAX]
    lsrs r0, r0, #4
    str r0, [r7, #4 * DW_F_GMAX]
    ldr r0, [r7, #4 * DW_F_LMAX]
    lsrs r0, r0, #4
    str r0, [r7, #4 * DW_F_LMAX]
    ldr r0, [r7, #4 * DW_F_GLOSS]
    lsrs r0, r0, #4
    str r0, [r7, #4 * DW_F_GLOSS]
    ldr r5, =DW_LINK                @ the link's counters
    adr.w r3, dw_link
    add.w r4, r7, #4 * DW_F_LINK_RX
    movs r2, #DW_LINK_WORDS
1:  ldrb r0, [r3], #1
    ldr r0, [r5, r0]
    str r0, [r4], #4
    subs r2, #1
    bne 1b
.if DW_IDLE
    ldr r0, =DEMCR                  @ CYCCNT counts even when the idle task never runs
    ldr r1, [r0]
    orr r1, r1, #TRCENA
    str r1, [r0]
    ldr r4, =DWT
    ldr r1, [r4]
    orr r1, r1, #CYCCNTENA
    str r1, [r4]
    adr.w r5, dw_idle
    ldr r0, [r5, #IDLE_CYCLES]
    ldr r1, [r6, #REP_IDLE]
    str r0, [r6, #REP_IDLE]
    subs r0, r0, r1
    str r0, [r7, #4 * DW_F_IDLE]
    ldr r0, [r5, #IDLE_CLEAN]
    ldr r1, [r6, #REP_CLEAN]
    str r0, [r6, #REP_CLEAN]
    subs r0, r0, r1
    str r0, [r7, #4 * DW_F_CLEAN]
    ldr r0, [r5, #IDLE_GAPS]
    ldr r1, [r6, #REP_GAPS]
    str r0, [r6, #REP_GAPS]
    subs r0, r0, r1
    str r0, [r7, #4 * DW_F_GAPS]
    ldr r0, [r5, #IDLE_TAKEN]
    ldr r1, [r5, #IDLE_ASKED]
    cmp r0, r1                      @ not taken: no gap since the last report, so no clean read either
    ite eq
    ldreq r2, [r5, #IDLE_MIN]
    mvnne r2, #0                    @ none: saturates to 16383
    str r2, [r7, #4 * DW_F_CMIN]
    ite eq
    ldreq r2, [r5, #IDLE_MAX]
    movne r2, #0
    str r2, [r7, #4 * DW_F_CMAX]
    adds r1, #1
    str r1, [r5, #IDLE_ASKED]       @ a new least and most from the idle task's next gap
    ldr r0, [r4, #4]
    ldr r1, [r6, #REP_CYC]
    str r0, [r6, #REP_CYC]
    subs r0, r0, r1
    str r0, [r7, #4 * DW_F_DCYC]
.else
    movs r0, #0                     @ the stock idle task: no M4 fields
    add.w r1, r7, #4 * DW_F_IDLE
    str r0, [r1]
    str r0, [r1, #4]
    str r0, [r1, #8]
    str r0, [r1, #12]
    str r0, [r1, #16]
    str r0, [r1, #20]
.endif
    ldr r0, [r6, #REP_SKIPPED]
    str r0, [r7, #4 * DW_F_SKIPPED]
    adr.w r4, dw_fields
    adr.w r5, dw_ccs
    adds r5, #1                     @ after the start
    movs r9, #0                     @ the sum
    movs r10, #DW_FIELDS
5:  ldrb r0, [r4], #1               @ the field's CCs, and bit 4: saturated
    ldr r1, [r7], #4
    and r2, r0, #7
    tst r0, #0x10
    beq 6f
    lsls r3, r2, #3
    subs r3, r3, r2                 @ its bits
    mov.w r12, #1
    lsl.w r12, r12, r3
    sub.w r12, r12, #1
    cmp r1, r12
    it hi
    movhi r1, r12
6:  and r3, r1, #0x7f               @ 7 bits a CC, the lowest first
    strb r3, [r5], #1
    add r9, r3
    lsrs r1, r1, #7
    subs r2, #1
    bne 6b
    subs r10, #1
    bne 5b
    and r9, r9, #0x7f
    strb.w r9, [r5]                 @ the end's value
    adr.w r5, dw_ccs
    ldr r0, [r6, #REP_NUMBER]
    and r1, r0, #0x7f
    strb r1, [r5]                   @ the start's value
    adds r0, #1
    str r0, [r6, #REP_NUMBER]
    movs r0, #0
    str r0, [r6, #REP_NEXT]
    add sp, #(4 * DW_FIELDS + 7) & ~7
    pop {r3-r11, pc}

.if DW_IDLE
@ dsp_watch_idle(): the idle task's entry (the literal at 0x28dadd0c); never returns
.thumb_func
dsp_watch_idle:
    ldr r0, =DEMCR
    ldr r1, [r0]
    orr r1, r1, #TRCENA
    str r1, [r0]
    ldr r0, =DWT
    ldr r1, [r0]
    orr r1, r1, #CYCCNTENA
    str r1, [r0]
    adr.w r7, dw_idle
    ldmia r7, {r4-r6, r8, r10, r11} @ idle cycles, clean reads, gaps, the least and most clean time, the request taken
    movw r9, #DW_C
    ldr r2, [r0, #4]
.p2align 2
dw_loop:                            @ the clean path, CLEAN_INSTRUCTIONS in tools/features/dsp_watch.py: registers only
    ldr r3, [r0, #4]
    subs r1, r3, r2
    mov r2, r3
    cmp r1, r9
    bhi dw_gap
    add r4, r1
    adds r5, #1
    cmp r1, r8
    it lo
    movlo r8, r1
    cmp r1, r10
    it hi
    movhi r10, r1
    b dw_loop
dw_gap:
    add r4, r9
    adds r6, #1
    ldr r1, [r7, #IDLE_ASKED]
    cmp r1, r11
    bne dw_new
dw_store:
    stmia r7, {r4-r6, r8, r10, r11}
.p2align 2
dw_restart:                         @ the store's pass ends at this read: min(its time, C) is idle, and it is neither clean nor a
    ldr r3, [r0, #4]                @ gap. From here to dw_loop's read the code has the clean path's shape (its instructions'
    subs r1, r3, r2                 @ sizes, no memory access, one taken branch), so that time is a clean one
    mov r2, r3
    cmp r1, r9
    it hi
    movhi r1, r9
    add r4, r1
    cmp r1, r8
    it lo
    movlo r1, r1                    @ the clean path's least and most, changing nothing: kept for the shape
    cmp r1, r10
    it hi
    movhi r1, r1
    b dw_loop
dw_new:                             @ the reporter asked for a new least and most
    mov r11, r1
    mvn r8, #0
    mov.w r10, #0
    b dw_store
dw_idle_end:
.endif

.ltorg
.align 2
dw_rx:                              @ RX_SEQ, RX_FRAMES, RX_WORDS (231..233, 238: the most since the last report), RX_AGAIN, RX_SEEN
    .space 76
dw_idle:                            @ the idle task's registers at its last gap (IDLE_*), then the reporter's request
    .word 0, 0, 0, 0xffffffff, 0, 0, 0
dw_rep:                             @ the reporter's (REP_*)
    .word 0, DW_CCS, 0, 0, 0, 0, 0, 0, 0
dw_fields:                          @ a byte a field: its CCs, bit 4 saturated
    DW_FIELD_TABLE
dw_link:                            @ the link object's offset of each link field
    DW_LINK_TABLE
dw_ccs:                             @ the report's CC values: the start's, the fields', the end's
    .space DW_CCS
.align 2

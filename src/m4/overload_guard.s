@ overload_guard.s - Overload Guard's M4 side: a full-screen notice when the SHARC gives audio blocks away
@ (src/sharc/overload_guard.asm), so the player knows the glitches come from a preset past the DSP's time.
@ notice_frame, before the DSP stream's receive callback (in the link task, prio 0x46): a whole frame (the magic in word 0) whose
@ messages stop before word 252 and whose word 252 reads 0x0F5A in its high half carries the DSP side's count of blocks given
@ away in its low half (halfwords swapped, as every frame word); the last such count is kept. It sends nothing and waits for
@ nothing.
@ notice_post, before the UI events' post (in the key task, the key queue's drain): its class-3 events are the key loop's 100 Hz tick.
@ Every NT_WINDOW ticks the count's rise over the window is read: NT_DROPS or more is an overloaded window. Once the app is up
@ (the first preset loaded), an overloaded window while armed shows the Alert view (as the stock "DSP Bypass!") for NT_SHOW_CLOCK;
@ it is armed at first and again after NT_REARM windows in a row without overload. While another alert is up or asked for, the
@ notice waits, armed, for a later window.
@ The stock Alert view counts its time down by one at each tick it is handed, and ticks queued while the key task was held up (a
@ preset write) come all at once: so while the notice is the alert's text and shown less than NT_SHOW_CLOCK ago, each tick sets
@ the count to the time left by the SysTick clock.
@ Position independent, assembled by tools/m4asm.py.
.syntax unified
.thumb

.include "overload_guard.inc"       @ each unit's, from tools/features/overload_guard.py STOMP and XL, which asserts them:
                                    @ APP_UP byte: 1 once the boot's preset is loaded
                                    @ VIEW byte: the view on screen; ALERT_VIEW the Alert view
                                    @ REQUESTS the request task's bits
                                    @ ALERT () -> the Alert view's object
                                    @ ALERT_TEXT (object, line 1, line 2): the widgets keep the pointers: the lines are constants
                                    @ ALERT_TIME (object, ms)
                                    @ ALERT_SHOW (): asks the request task for the Alert view
.equ TAG, 0x0f5a                    @ word 252's high half (overload_guard.asm's TAG)
.equ MAGIC, 0xf00dface              @ word 0, 0xFACEF00D halfword-swapped: the stock callback drops a frame without it
.equ WORD, 252
.equ ALERT_ASKED, 0x80000           @ in REQUESTS: the Alert view is asked for, not drawn yet
.equ ALERT_LINE1, 0x78              @ the Alert view's line-1 text widget, whose first word is its string
.equ ALERT_LEFT, 0x128              @ ticks the Alert view has left: the stock takes one off at each tick, and closes it at 0
.equ CLOCK, 0x10081008              @ the SysTick's count (its low word), one every 10 us
.equ CLOCK_PER_TICK, 1000           @ 10 ms

.equ NT_WINDOW, 50                  @ ticks: 0.5 s
.equ NT_DROPS, 5
.equ NT_REARM, 10                   @ windows: 5 s
.equ NT_SHOW_MS, 2000
.equ NT_SHOW_CLOCK, 200000          @ 2 s

.equ D_COUNT, 0                     @ nt_data: the last count received, bit 16 set once one came
.equ D_TICKS, 4                     @ ticks into the window
.equ D_BASE, 8                      @ D_COUNT at the window's start
.equ D_QUIET, 12                    @ windows in a row without overload, up to NT_REARM: armed
.equ D_SHOWN, 16                    @ notices shown
.equ D_SINCE, 20                    @ CLOCK when the notice was shown (bit 0 set), 0 once it is not held any more
.equ D_OBJ, 24                      @ the Alert view's object

.macro CALL fn
    ldr r12, =(\fn) | 1
    blx r12
.endm


@ notice_frame(link, frame): before the DSP stream's receive callback (its pointer at 0x28da6134, XL 0x28da90b4)
.thumb_func
notice_frame:
    ldr.w r2, [r1, #4 * WORD]
    ror.w r2, r2, #16
    lsrs r3, r2, #16
    movw r12, #TAG
    cmp r3, r12
    it ne
    bxne lr
    ldr r3, [r1, #4]
    lsrs r3, r3, #16                @ word 1's low half: the messages' words, from word 2
    cmp r3, #WORD - 2
    it hi
    bxhi lr
    ldr r3, [r1]
    ldr r0, =MAGIC
    cmp r3, r0
    it ne
    bxne lr
    uxth r2, r2
    orr r2, r2, #0x10000
    adr.w r0, nt_data
    str r2, [r0, #D_COUNT]
    bx lr

@ notice_post(event): before the UI events' post (0x28db8830, XL 0x28dbb958)
.thumb_func
notice_post:
    ldrb r1, [r0]
    cmp r1, #3
    it ne
    bxne lr
    adr.w r2, nt_data
    ldr r0, [r2, #D_SINCE]
    cbz r0, 5f
    ldr r3, [r2, #D_OBJ]
    ldr r1, [r3, #ALERT_LINE1]
    adr.w r12, nt_line1
    cmp r1, r12
    bne 4f                          @ another alert took the view
    bic r0, r0, #1                  @ the clock when shown, or one tick (10 us) before
    ldr r1, =CLOCK
    ldr r1, [r1]
    subs r1, r1, r0
    ldr r12, =NT_SHOW_CLOCK
    subs r1, r12, r1
    bls 4f                          @ shown for NT_SHOW_CLOCK: the stock count ends it
    movw r12, #CLOCK_PER_TICK
    udiv r1, r1, r12
    adds r1, #1                     @ the stock takes one off this tick
    str.w r1, [r3, #ALERT_LEFT]
    b 5f
4:  movs r1, #0
    str r1, [r2, #D_SINCE]
5:  ldr r1, [r2, #D_TICKS]
    adds r1, #1
    cmp r1, #NT_WINDOW
    itt lo
    strlo r1, [r2, #D_TICKS]
    bxlo lr
    movs r1, #0
    str r1, [r2, #D_TICKS]
    ldr r0, [r2, #D_COUNT]
    ldr r3, [r2, #D_BASE]
    str r0, [r2, #D_BASE]
    tst.w r3, #0x10000
    it eq
    bxeq lr                         @ no count at the window's start
    ldr r1, =APP_UP
    ldrb r1, [r1]
    cmp r1, #0
    it eq
    bxeq lr
    subs r0, r0, r3
    uxth r0, r0                     @ the rise, modulo 2^16
    ldr r1, [r2, #D_QUIET]
    cmp r0, #NT_DROPS
    bhs 1f
    cmp r1, #NT_REARM
    it lo
    addlo r1, #1
    str r1, [r2, #D_QUIET]
    bx lr
1:  cmp r1, #NT_REARM
    itt lo
    movlo r1, #0
    strlo r1, [r2, #D_QUIET]        @ not armed: the quiet run starts again
    it lo
    bxlo lr
    ldr r1, =VIEW
    ldrb r1, [r1]
    cmp r1, #ALERT_VIEW
    it eq
    bxeq lr                         @ another alert is up: wait, armed
    ldr r1, =REQUESTS
    ldr r1, [r1]
    tst.w r1, #ALERT_ASKED
    it ne
    bxne lr
    movs r1, #0
    str r1, [r2, #D_QUIET]
    ldr r1, [r2, #D_SHOWN]
    adds r1, #1
    str r1, [r2, #D_SHOWN]
    push {r4, lr}
    CALL ALERT
    mov r4, r0
    adr.w r1, nt_line1
    adr.w r2, nt_line2
    CALL ALERT_TEXT
    mov r0, r4
    movw r1, #NT_SHOW_MS
    CALL ALERT_TIME
    CALL ALERT_SHOW
    adr.w r2, nt_data
    ldr r1, =CLOCK
    ldr r1, [r1]
    orr r1, r1, #1
    strd r1, r4, [r2, #D_SINCE]
    pop {r4, pc}

.ltorg
.balign 4
nt_data:
    .word 0, 0, 0, NT_REARM, 0, 0, 0
nt_line1:
    .asciz "DSP Overload!"
nt_line2:
    .asciz "Sound may glitch"
.balign 4

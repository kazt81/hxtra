@ hold_blink.inc - the twice-blink after a hold action, HX Stomp only; long_press.s includes it.
@ lp_blink_start (lp_event, in the task that posts events) puts the held switch's lit ring on the stock driver's blink mode, 120 ms
@ a half-period, and the LED task toggles it in the ring's own colour. lp_blink_post, after the post 0x28db8830 hands any event to
@ its listeners (the key loop's 100 Hz ticks, and any other event if those ever stop), ends it once 600 ms have passed: the ring lit
@ again and its half-period back. Nothing runs in the LED task, whose stack is 256 bytes (docs/research/m4/tempo-and-leds.md).
@ The post also runs in other tasks (USB key events), so the state moves only by ldrex/strex: whoever takes it does the work, and
@ a task that finds another one starting or ending a blink leaves it, never waits.
.equ BLINK_LEDS, 3                  @ FS1..FS3 have rings
.equ BLINK_PERIOD, 240              @ the period setter halves it: 120 LED-loop turns of about 1 ms
.equ BLINK_HALF, BLINK_PERIOD / 2
.equ BLINK_US, 600000               @ a lit ring's first flip sends lit again, then dark, lit, dark: two flashes
.equ LED_LIT, 1
.equ LED_BLINK, 2
.equ LED_MODES, 0x281f35f8          @ ring k's mode byte: 0 off, 1 lit, 2 blinking
.equ LED_HALVES, 0x281f3608         @ ring k's half-period word, in LED-loop turns
.equ LED_MODE_SET, 0x28db8261       @ (k, mode) under the driver's lock; mode 1 sends the stored colour
.equ LED_PERIOD_SET, 0x28db8139     @ (k, period): half of it stored; it resyncs every blinking ring only when ring k blinks
.equ CLOCK, 0x28da6459              @ () -> µs
.equ BS_IDLE, 0
.equ BS_ON, 1
.equ BS_BUSY, 2                     @ a task is starting or ending a blink
.equ BD_STATE, 0                    @ blink_data
.equ BD_LED, 1
.equ BD_START, 4                    @ µs
.equ BD_HALF, 8                     @ the ring's half-period before the blink

lp_blink_start:                     @ r0 footswitch 0.. whose hold action landed: its ring blinks twice, if it has one and it is lit
    cmp r0, #BLINK_LEDS
    bhs 9f
    push {r4, r5, r6, lr}
    mov r4, r0
    adr.w r5, blink_data
    bl blink_take                   @ a blink still on: that ring back first
    cbz r0, 1f
    bl blink_restore
1:  ldr r0, =LED_MODES
    ldrb r0, [r0, r4]
    cmp r0, #LED_LIT
    bne 8f
    movs r0, #BS_IDLE
    movs r1, #BS_BUSY
    bl blink_swap
    cbz r0, 8f
    strb r4, [r5, #BD_LED]
    ldr r0, =LED_HALVES
    ldr.w r0, [r0, r4, lsl #2]
    str r0, [r5, #BD_HALF]
    mov r0, r4                      @ the period first, while the ring is lit, so no other blinking ring is resynced
    movs r1, #BLINK_PERIOD
    ldr r3, =LED_PERIOD_SET
    blx r3
    mov r0, r4
    movs r1, #LED_BLINK
    ldr r3, =LED_MODE_SET
    blx r3
    ldr r3, =CLOCK
    blx r3
    str r0, [r5, #BD_START]
    dmb
    movs r0, #BS_ON
    strb r0, [r5, #BD_STATE]
8:  pop {r4, r5, r6, pc}
9:  bx lr

.thumb_func
lp_blink_post:                      @ after the post 0x28db8830 (r0 the event, any class): a blink 600 ms on ends
    adr.w r1, blink_data
    ldrb r2, [r1, #BD_STATE]
    cmp r2, #BS_ON
    it ne
    bxne lr
    push {r4, r5, r6, lr}
    mov r5, r1
    ldr r3, =CLOCK
    blx r3
    ldr r1, [r5, #BD_START]
    subs r0, r0, r1
    ldr r1, =BLINK_US
    cmp r0, r1
    blo 9f
    bl blink_take
    cbz r0, 9f
    bl blink_restore
9:  pop {r4, r5, r6, pc}

blink_take:                         @ (r5 blink_data) -> r0 1 when this task took a blink that is on, to end it
    movs r0, #BS_ON
    movs r1, #BS_BUSY

blink_swap:                         @ (r5) the state r0 -> r1 if it is r0 -> r0 1, else 0
1:  ldrexb r2, [r5]
    cmp r2, r0
    bne 2f
    strexb r3, r1, [r5]
    cmp r3, #0
    bne 1b
    dmb
    movs r0, #1
    bx lr
2:  clrex
    movs r0, #0
    bx lr

blink_restore:                      @ (r5, the state BUSY) the ring lit and its half-period back, unless stock code set them since
    push {r4, lr}
    ldrb r4, [r5, #BD_LED]
    ldr r0, =LED_MODES
    ldrb r0, [r0, r4]
    cmp r0, #LED_BLINK
    bne 1f
    mov r0, r4
    movs r1, #LED_LIT
    ldr r3, =LED_MODE_SET
    blx r3
1:  ldr r0, =LED_HALVES             @ lit now, so the LED task no longer reads it
    add.w r0, r0, r4, lsl #2
    ldr r1, [r0]
    cmp r1, #BLINK_HALF
    itt eq
    ldreq r1, [r5, #BD_HALF]
    streq r1, [r0]
    dmb
    movs r0, #BS_IDLE
    strb r0, [r5, #BD_STATE]
    pop {r4, pc}

.ltorg
.balign 4
blink_data:
    .space 12

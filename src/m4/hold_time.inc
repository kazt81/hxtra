@ hold_time.inc - Hold Time, shared by long_press.s and long_press_xl.s.
@ Hold Time: the key task posts a key's hold (type 5) once its counter passes 0xf423f µs (1 s); tools/features/long_press.py puts a bl to
@ lp_hold_cmp in place of that add and compare, so the footswitches' codes HOLD_FIRST_CODE.. (HOLD_CODES of them) pass at Hold Time and
@ every other key (touches, knobs, buttons) at the stock 1 s. Every footswitch hold follows it: the stock ones (TAP's tuner, the looper's
@ undo, a Command Center Prs/Hld) and HXtra's (Hold actions, Snapshot BankSel, Looper Stop>Ply), as all of them act on that event.
@ The includer defines HOLD_FIRST_CODE and HOLD_CODES.

.thumb_func
lp_hold_cmp:                        @ for the key task's add r0,r7; cmp r0,r8 (r4 the key, r8 the stock 1 s): flags out, r1-r3, r12 kept
    add r0, r7
    push {r1}
    sub.w r1, r4, #HOLD_FIRST_CODE
    cmp r1, #HOLD_CODES
    bhs 1f
    adr.w r1, hold_us
    ldr r1, [r1]
    b 2f
1:  mov r1, r8
2:  cmp r0, r1
    pop {r1}
    bx lr

hold_read:                          @ Hold Time noted for lp_hold_cmp, which runs in the key task and reads only that word
    push {r3, lr}
    movs r0, #SETTING_LONG_PRESS_HOLD_TIME
    movs r1, #SETTING_LONG_PRESS_HOLD_TIME_MAX
    movs r2, #SETTING_LONG_PRESS_HOLD_TIME_DEFAULT
    bl hxtra_setting_get
    adr.w r1, hold_times
    ldr.w r0, [r1, r0, lsl #2]
    adr.w r1, hold_us
    str r0, [r1]
    pop {r3, pc}

.ltorg
.balign 4
hold_us:                            @ the footswitches' hold time in µs, less 1 as the stock compare takes it; stock until hold_read
    .word 999999
hold_times:                         @ Hold Time's values 0.4 s .. 1.0 s
    .word 399999, 499999, 599999, 699999, 799999, 899999, 999999

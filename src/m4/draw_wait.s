@ draw_wait.s - HX Stomp XL: the screen buffer getter waits for the UI's copy into that buffer (tools/features/draw_wait.py, #385).
.syntax unified
.thumb
.include "draw_wait.inc"            @ DW_SEM, DW_TAKE, DW_GIVE

.thumb_func
.global draw_wait
draw_wait:                          @ after the getter takes the view lock: the copy, or a clear's fill, into the buffer has ended
    push {r4, lr}
    ldr r0, =DW_SEM
    ldr r3, =DW_TAKE
    blx r3
    ldr r0, =DW_SEM
    ldr r3, =DW_GIVE                @ given back at once: the next paint takes it as before
    blx r3
    pop {r4, pc}

.ltorg

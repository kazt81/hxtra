@ tap_fine_tune.s - Tap Fine Tune (tools/features/tap_fine_tune.py): after a tap, FS1 and FS2 step the tempo to the next whole BPM
@ down and up, and held, to the next multiple of ten, while the stock tempo panel stays up; FS3 ends it, and so does the time
@ Global Settings > MIDI/Tempo > FineTune gives (1, 2 or 4 s from the last tap or step; FS3/8s: none, but 8 s while FS3 is TAP).
@ The tap tempo core's after handler only marks a tap; everything else runs before the key events' post, from the UI task: its
@ 100 Hz ticks (class 3) and the footswitch keys (class 1, codes 12..16). A key is taken or left at its press, and every event of it
@ up to its next press goes the same way, so the stock handler, Long press and More snapshots see a press whole or not at all.
@ A taken event gets type 0, which no listener handles (the tempo panel closes on a key code above 14, so no NO_KEY code).
.syntax unified
.thumb
.include "hxtra.inc"
.include "tap_fine_tune.inc"

.equ SCREEN, 0x28128260             @ the screen shown: 0 Play
.equ PANEL, 0x28128258              @ the bottom panel shown: 1 the Play view's footswitch labels, 11 the tempo panel
.equ PLAY_PANEL, 1
.equ TEMPO_PANEL, 11
.equ TEMPO_OBJ, 0x2812d03c          @ the tempo panel: +0x60 its ticks left; every setting change puts it back to 150
.equ TEMPO_LEFT, 0x60
.equ TEMPO_TICKS, 150
.equ SHOW_TEMPO, 0x28d964e8         @ () ask the UI task for the tempo panel, as a touch of TAP does
.equ HIDE_TEMPO, 0x28d96538         @ () ask it to put back the panel under it (nothing unless the tempo panel is shown)
.equ FS_OBJ, 0x28128a80             @ the footswitch handler's object: +0x6d MIDI CC 49..53 standing in, +0x78 + k pressed,
.equ FS_STAND_IN, 0x6d              @ +0x7d + k touched (the touch's release acts while it is set; a press clears it)
.equ FS_PRESSED, 0x78
.equ FS_TOUCHED, 0x7d
.equ FS_FUNCTIONS, 0x28128a74       @ footswitch k's function at +2k: 1 TAP
.equ CC_OBJ, 0x281252b8             @ the Command Center: a Tap command's tap reaches the tap core with it in r0 (tc_fire)
.equ INPUT_OFF, 0x281f71f4          @ non-zero while the post drops key events (boot, the editor's commands)
.equ FN_TAP, 1
.equ FS1_CODE, 12
.equ EXT_CLOCK, 0x28d9685c          @ () -> non-zero while an external MIDI clock sets the tempo
.equ GET_VALUE, 0x28e1f844          @ (ID, out) -> r0 < 0 when it has none; out +4 the value
.equ SETTER, 0x28e1f8f4             @ (context, ID, {type, -, -, -, value}, how): the settings setter
.equ SETTER_CTX, 0x28e007ec
.equ MODEL, 0x28d92a98
.equ TAP_PITCH, 0x28e0f6a8          @ (model, on): around the tap's write, for Tap Tempo Pitch
.equ CLOCK, 0x28da6458              @ () -> microseconds
.equ LAST_TAP, 0x281cd078           @ the tap core's last tap (microseconds): a tap 1.71 s or more after it starts a new measure
.equ PAUSE_US, 2000000
.equ TEMPO_SELECT, 14
.equ GLOBAL_BPM, 15
.equ PRESET_BPM, 16
.equ GLOBAL, 2
.equ FLOAT, 3
.equ PRESS, 1
.equ RELEASE, 2
.equ CLICK, 3
.equ HOLD, 5
.equ FIRST_JUMP, 50                 @ ticks: a held step jumps after 0.5 s, then every 0.4 s
.equ NEXT_JUMP, 40
.equ GUARD, 40                      @ ticks after the time runs out in which a press of FS3 is dropped
.equ FS3_TAP_TIME, 800              @ ticks: FS3/8s while FS3 is TAP (it then taps and cannot end it)
.equ WAIT, 50                       @ ticks to wait for the UI task to show the tempo panel
.equ BPM_MIN, 20
.equ BPM_MAX, 240

.equ D_MODE, 0                      @ 0 off, 1 the tempo panel asked for, 2 shown
.equ D_TAPPED, 1                    @ set by a tap (any task), cleared by the tick
.equ D_GUARD, 2                     @ ticks of the guard left
.equ D_WAIT, 3
.equ D_KEYS, 4                      @ 5 bytes, footswitch k's way since its press: 0 stock, 1 taken, 2 TAP (passed, FS4/FS5's release taken)
.equ D_HELD, 10                     @ 2 bytes: FS1, FS2 held since a taken press
.equ D_TIMER, 12                    @ ticks left; 0 none
.equ D_TICKS, 16                    @ 2 halfwords: ticks FS1, FS2 have been held

.equ WAY_STOCK, 0
.equ WAY_TAKEN, 1
.equ WAY_TAP, 2
.equ WAY_DROP, 3                    @ (a press's decision only) taken with no step: the guard

.macro CALL fn
    ldr r12, =(\fn) | 1
    blx r12
.endm

@ After the tap tempo core (r0 as its caller left it): every tap, the first after a pause and one under an external clock too (the
@ tick sorts them out), but a Tap command's (r0 the Command Center): its footswitch's release would close the tempo panel at once,
@ and that release cannot be taken, as a Stomp switch's release does more in stock (momentary, Long press's click).
.thumb_func
tap_fine_tune_tap:
    ldr r1, =CC_OBJ
    cmp r0, r1
    it eq
    bxeq lr
    adr.w r1, ft_data
    movs r2, #1
    strb r2, [r1, #D_TAPPED]
    bx lr

@ Before the key events' post (a chain other features share): r0 the event {class, code, -, -, type}.
.thumb_func
tap_fine_tune_post:
    ldrb r1, [r0]
    cmp r1, #3
    beq ft_tick
    cmp r1, #1
    beq ft_key
    bx lr

@ ---------------------------------------------------------------- the tick, 100 times a second
ft_tick:
    push {r3-r7, lr}
    adr.w r4, ft_data
    ldrb r0, [r4, #D_TAPPED]
    cmp r0, #0
    beq ft_tick_mode
    movs r0, #0
    strb r0, [r4, #D_TAPPED]
    bl ft_setting
    cmp r0, #0
    beq ft_tick_mode                @ Off
    mov r5, r0
    CALL EXT_CLOCK
    cmp r0, #0
    bne ft_tick_mode                @ an external clock sets the tempo: no tap counts
    adr.w r1, ft_times
    ldrh.w r0, [r1, r5, lsl #1]
    str r0, [r4, #D_TIMER]          @ the time from this tap
    ldrb r0, [r4, #D_MODE]
    cmp r0, #0
    bne ft_tick_mode
    ldr r0, =SCREEN
    ldrb r0, [r0]
    cmp r0, #0
    bne ft_tick_mode                @ only from the Play view
    ldr r0, =PANEL
    ldrb r0, [r0]
    cmp r0, #TEMPO_PANEL
    beq ft_tick_up                  @ already up (a touch of TAP)
    cmp r0, #PLAY_PANEL
    bne ft_tick_mode
    bl ft_begin
    movs r0, #1
    strb r0, [r4, #D_MODE]
    CALL SHOW_TEMPO
    b ft_tick_mode
ft_tick_up:
    bl ft_begin
    movs r0, #2
    strb r0, [r4, #D_MODE]
ft_tick_mode:
    ldrb r0, [r4, #D_MODE]
    cmp r0, #0
    bne ft_tick_on
    ldrb r0, [r4, #D_GUARD]
    cmp r0, #0
    beq ft_tick_done
    subs r0, #1
    strb r0, [r4, #D_GUARD]
    b ft_tick_done
ft_tick_on:
    ldr r1, =SCREEN
    ldrb r1, [r1]
    cmp r1, #0
    bne ft_tick_quit                @ another screen (the tuner, the Menu, Edit)
    CALL EXT_CLOCK
    cmp r0, #0
    bne ft_tick_quit                @ an external clock took over the tempo: a step would only write the saved BPM
    ldrb r0, [r4, #D_MODE]
    ldr r1, =PANEL
    ldrb r1, [r1]
    cmp r0, #2
    beq ft_tick_shown
    cmp r1, #TEMPO_PANEL            @ asked for: shown yet?
    beq ft_tick_seen
    ldrb r0, [r4, #D_WAIT]
    adds r0, #1
    strb r0, [r4, #D_WAIT]
    cmp r0, #WAIT
    bhi ft_tick_quit
    b ft_tick_done
ft_tick_seen:
    movs r0, #2
    strb r0, [r4, #D_MODE]
    b ft_tick_alive
ft_tick_shown:
    cmp r1, #TEMPO_PANEL
    bne ft_tick_quit                @ closed: a knob, VIEW, another key
ft_tick_alive:
    ldr r1, =TEMPO_OBJ
    movs r0, #TEMPO_TICKS
    str r0, [r1, #TEMPO_LEFT]       @ kept up: its own 1.5 s never runs out while this lasts
    ldr r1, =INPUT_OFF
    ldrb r1, [r1]
    cmp r1, #0
    bne ft_tick_time                @ keys dropped for now: no held steps either
    movs r5, #0
ft_tick_hold:                       @ FS1, FS2 held: a jump to the next multiple of ten after FIRST_JUMP, then every NEXT_JUMP
    adds r1, r4, r5
    ldrb r0, [r1, #D_HELD]
    cmp r0, #0
    beq ft_tick_next
    add.w r1, r4, r5, lsl #1
    ldrh r0, [r1, #D_TICKS]
    adds r0, #1
    strh r0, [r1, #D_TICKS]
    subs r0, #FIRST_JUMP
    bmi ft_tick_next
    movs r1, #NEXT_JUMP
    udiv r2, r0, r1
    mls r0, r2, r1, r0
    cmp r0, #0
    bne ft_tick_next
    mov r0, r5
    movs r1, #1
    bl ft_step
ft_tick_next:
    adds r5, #1
    cmp r5, #2
    blo ft_tick_hold
ft_tick_time:
    ldr r0, [r4, #D_TIMER]
    cmp r0, #0
    bne ft_tick_count
    ldr r1, =FS_FUNCTIONS
    ldrb r1, [r1, #4]
    cmp r1, #FN_TAP
    bne ft_tick_done                @ FS3/8s: no time while FS3 ends it
    movw r0, #FS3_TAP_TIME
ft_tick_count:
    subs r0, #1
    str r0, [r4, #D_TIMER]
    cmp r0, #0
    bne ft_tick_done
    movs r0, #GUARD                 @ the time is out: a press of FS3 just after it meant to end it
    strb r0, [r4, #D_GUARD]
ft_tick_quit:
    bl ft_quit
ft_tick_done:
    pop {r3-r7, pc}

@ ---------------------------------------------------------------- the footswitch keys
ft_key:
    ldrb r1, [r0, #1]
    subs r1, #FS1_CODE
    cmp r1, #4
    it hi
    bxhi lr
    ldr r2, =INPUT_OFF
    ldrb r2, [r2]
    cbnz r2, ft_key_stock
    cmp r1, #3                      @ FS4, FS5: stock reads the stand-in byte for FS1..FS3 only (0x28dd1a24), so MIDI CC 52, 53
    bhs ft_key_go                   @ go the footswitch's way (as TAP their release would close the tempo panel)
    ldr r2, =FS_OBJ
    ldrb r3, [r2, #FS_STAND_IN]
    cbz r3, ft_key_go
ft_key_stock:
    ldr r3, [r0, #4]                @ MIDI CC 49..51 standing in for a footswitch, or keys dropped for now: stock, a press
    cmp r3, #PRESS                  @ recorded so, so that its release and click follow it
    it ne
    bxne lr
    adr.w r2, ft_data
    add r2, r1
    movs r3, #WAY_STOCK
    strb r3, [r2, #D_KEYS]
    bx lr
ft_key_go:
    push {r3-r7, lr}
    mov r6, r0                      @ the event
    mov r5, r1                      @ footswitch k
    adr.w r4, ft_data
    ldr r7, [r6, #4]                @ its type
    cmp r7, #PRESS
    beq ft_press
    adds r1, r4, r5
    ldrb r1, [r1, #D_KEYS]
    cmp r1, #WAY_TAKEN
    beq ft_taken
    cmp r1, #WAY_TAP
    bne ft_key_done
    cmp r7, #HOLD                   @ a TAP footswitch's hold is stock's, with the rest of its press: the tuner opens, and the
    bne ft_tap_up                   @ tick ends it on the screen it sees
    adds r1, r4, r5
    movs r0, #WAY_STOCK
    strb r0, [r1, #D_KEYS]
    b ft_key_done
ft_tap_up:                          @ FS4, FS5 as TAP: the tempo panel closes on their release, which in stock only clears
    cmp r5, #3                      @ the pressed byte: so taken, the byte cleared here
    blo ft_key_done
    cmp r7, #RELEASE
    it ne
    cmpne r7, #CLICK
    bne ft_key_done
    bl ft_drop
    ldr r1, =FS_OBJ + FS_PRESSED
    movs r0, #0
    strb r0, [r1, r5]
    b ft_key_done
ft_taken:
    bl ft_drop
    cmp r7, #RELEASE
    bne ft_key_done
    cmp r5, #2
    bhs ft_key_done
    adds r1, r4, r5
    movs r0, #0
    strb r0, [r1, #D_HELD]
    b ft_key_done
ft_press:                           @ the way of this key until its next press
    movs r0, #WAY_STOCK
    ldr r1, =SCREEN
    ldrb r1, [r1]
    cmp r1, #0
    bne ft_press_set                @ another screen: stock (the tuner closes on any footswitch)
    ldr r1, =FS_FUNCTIONS
    ldrb.w r7, [r1, r5, lsl #1]
    ldrb r1, [r4, #D_MODE]
    cmp r1, #0
    beq ft_press_guard
    cmp r7, #FN_TAP
    bne ft_press_role
    movs r0, #WAY_TAP               @ a TAP footswitch keeps tapping
    b ft_press_set
ft_press_role:
    cmp r5, #3
    bhs ft_press_set                @ FS4, FS5: stock
.if TC_ACTIVE
    CALL TC_ACTIVE                  @ a Tap command's footswitch keeps tapping
    lsrs r0, r5
    lsls r0, r0, #31
    mov.w r0, #WAY_STOCK
    bne ft_press_set
.endif
    movs r0, #WAY_TAKEN
    b ft_press_set
ft_press_guard:
    ldrb r1, [r4, #D_GUARD]
    cmp r1, #0
    beq ft_press_set
    cmp r5, #2
    bne ft_press_set
    cmp r7, #FN_TAP
    beq ft_press_set
    movs r0, #WAY_DROP
ft_press_set:
    mov r7, r0
    cmp r0, #WAY_DROP
    it eq
    moveq r0, #WAY_TAKEN
    adds r1, r4, r5
    strb r0, [r1, #D_KEYS]
    cmp r0, #WAY_TAKEN
    bne ft_key_done
    bl ft_drop
    cmp r7, #WAY_DROP
    beq ft_key_done
    cmp r5, #2
    beq ft_press_end
    adds r1, r4, r5                 @ FS1 -1, FS2 +1
    movs r0, #1
    strb r0, [r1, #D_HELD]
    add.w r1, r4, r5, lsl #1
    movs r0, #0
    strh r0, [r1, #D_TICKS]
    mov r0, r5
    movs r1, #0
    bl ft_step
    b ft_key_done
ft_press_end:                       @ FS3 ends it
    bl ft_quit
ft_key_done:
    pop {r3-r7, pc}

ft_drop:                            @ (r6 the event, r5 k): to no listener, and the touch mark cleared as a stock press clears it
    movs r0, #0
    str r0, [r6, #4]
    ldr r1, =FS_OBJ + FS_TOUCHED
    cmp r5, #3
    it lo
    strblo r0, [r1, r5]
    bx lr

ft_begin:                           @ (r4 the data) a new run: no guard left from an earlier one; and an FS4 or FS5 that is TAP and
    movs r0, #0                     @ still down (the tap that started it) has its release taken, as it would close the tempo panel
    strb r0, [r4, #D_GUARD]
    strb r0, [r4, #D_WAIT]
    movs r2, #3
1:  ldr r1, =FS_FUNCTIONS
    ldrb.w r0, [r1, r2, lsl #1]
    cmp r0, #FN_TAP
    bne 2f
    ldr r1, =FS_OBJ + FS_PRESSED
    ldrb r0, [r1, r2]
    cbz r0, 2f
    adds r1, r4, r2
    movs r0, #WAY_TAP
    strb r0, [r1, #D_KEYS]
2:  adds r2, #1
    cmp r2, #5
    blo 1b
    bx lr

ft_quit:                            @ (r4 the data): off, the tempo panel put away; the keys taken stay taken to their next press
    push {r3, lr}
    movs r0, #0
    strb r0, [r4, #D_MODE]
    strh r0, [r4, #D_HELD]
    str r0, [r4, #D_TIMER]
    CALL HIDE_TEMPO
    pop {r3, pc}

ft_setting:                         @ -> r0 FineTune: 0 Off, 1..3 1, 2, 4 s, 4 FS3/8s
    push {r3, lr}
    movs r0, #SETTING_TAP_FINE_TUNE_TIMEOUT
    movs r1, #SETTING_TAP_FINE_TUNE_TIMEOUT_MAX
    movs r2, #SETTING_TAP_FINE_TUNE_TIMEOUT_DEFAULT
    bl hxtra_setting_get
    pop {r3, pc}

@ ft_step(down 0 / up 1, jump) (r4 the data): from the BPM shown (to a tenth), the next whole BPM, or with jump the next multiple
@ of ten, within BPM_MIN..BPM_MAX, written as a tap writes it; the tap history cleared and the time restarted.
ft_step:
    push {r4-r8, lr}
    sub sp, #8
    mov r5, r0
    mov r6, r1
    CALL EXT_CLOCK
    cmp r0, #0
    bne ft_step_done                @ under an external clock the setter would write the saved BPM alone: never
    movs r0, #TEMPO_SELECT
    mov r1, sp
    CALL GET_VALUE
    cmp r0, #0
    blt ft_step_done
    ldr r0, [sp, #4]
    cmp r0, #GLOBAL
    ite eq
    moveq r7, #GLOBAL_BPM
    movne r7, #PRESET_BPM
    mov r0, r7
    mov r1, sp
    CALL GET_VALUE
    cmp r0, #0
    blt ft_step_done
    ldr r0, [sp, #4]                @ the BPM, a float
    ubfx r1, r0, #23, #8
    subs r1, #127
    cmp r1, #9
    bhi ft_step_done                @ not 1..1023
    ubfx r2, r0, #0, #23
    orr r2, r2, #0x800000
    movs r3, #10
    mul r2, r2, r3
    rsb.w r1, r1, #23
    subs r0, r1, #1
    movs r3, #1
    lsls r3, r0
    add r2, r3
    lsrs r2, r1                     @ the BPM in tenths, rounded, as the panel and BPM Display show it
    movs r3, #10
    udiv r0, r2, r3                 @ whole
    mls r1, r0, r3, r2              @ tenths left over
    cmp r6, #0
    bne ft_step_jump
    cmp r5, #0
    bne ft_step_up
    cmp r1, #0
    it eq
    subeq r0, #1                    @ down: the whole part when there is a fraction, else one less
    b ft_step_clamp
ft_step_up:
    adds r0, #1
    b ft_step_clamp
ft_step_jump:
    cmp r5, #0
    bne ft_step_up10
    cmp r1, #0
    it eq
    subeq r0, #1
    udiv r0, r0, r3
    mul r0, r0, r3
    b ft_step_clamp
ft_step_up10:
    udiv r0, r0, r3
    adds r0, #1
    mul r0, r0, r3
ft_step_clamp:
    cmp r0, #BPM_MIN
    it lt
    movlt r0, #BPM_MIN
    cmp r0, #BPM_MAX
    it gt
    movgt r0, #BPM_MAX
    clz r1, r0                      @ the whole BPM as a float: exponent p = 31 - clz, the bits below the top one as the mantissa
    rsb.w r1, r1, #31
    rsb.w r2, r1, #23
    lsl.w r2, r0, r2
    bic r2, r2, #0x800000
    add.w r1, r1, #127
    orr.w r8, r2, r1, lsl #23
    CALL MODEL
    movs r1, #1
    CALL TAP_PITCH
    CALL SETTER_CTX
    movs r1, #FLOAT
    strb r1, [sp]
    str r8, [sp, #4]
    mov r1, r7
    mov r2, sp
    movs r3, #3
    CALL SETTER
    CALL MODEL
    movs r1, #0
    CALL TAP_PITCH
    CALL CLOCK
    ldr r1, =PAUSE_US
    subs r0, r0, r1
    ldr r1, =LAST_TAP
    str r0, [r1]
    bl ft_setting
    adr.w r1, ft_times
    cmp r0, #4
    it hi
    movhi r0, #0
    ldrh.w r0, [r1, r0, lsl #1]
    str r0, [r4, #D_TIMER]
ft_step_done:
    add sp, #8
    pop {r4-r8, pc}

HXTRA_SETTING_GET

    .ltorg
    .align 2
ft_times: .hword 0, 100, 200, 400, 0    @ FineTune's time in ticks: Off, 1 s, 2 s, 4 s, FS3/8s (none; the tick sets 8 s)
    .align 2
ft_data: .space 20

@ long_press.s - long-press footswitch actions: a latching stomp footswitch 1..5 with a Hold action set, no looper and no Command
@ Center Snpsht or Looper on Prs/Hld or Tap (FS1..FS3 outside Preset and Snapshot mode, FS4/FS5 in every mode) acts on release
@ when tapped (its press is held back and replayed on the click) and runs the action when held for Hold Time (1 s by default): the
@ tuner, a press of FS4/FS5, a press of a virtual footswitch FS6..FS10, which runs its FS6..FS10 Function, or one of those
@ functions itself (Hold values 10..15): as Stomp it toggles the blocks assigned to MIDI CC 20..24
@ (Bypass Assign > MIDI In, where they read FS6..FS10 under the label FootswIn), GlobalEQ opens Global EQ, and any other function
@ runs in the stock dispatch's code, as footswitch 1..5's would. In Global EQ, any footswitch press goes Home, as one leaves the tuner.
@ MIDI CC 20..24 press FS6..FS10 once per message, whatever the value, as CC 49..53 press a latching FS1..FS5 (lp_midi_cc).
@ tools/features/long_press.py owns the footswitch event handler 0x28dd1978 and enters lp_event with the stock handler in r2.
.syntax unified
.thumb
.include "hxtra.inc"
.include "long_press.inc"
.equ PRESS, 1
.equ RELEASE, 2
.equ CLICK, 3                       @ a release before a hold, posted after the release
.equ HOLD, 5
.equ FS1_CODE, 12                   @ footswitches 1..5 are key codes 12..16
.equ TOUCHES, 3                     @ codes 9..11 are touches on footswitches 1..3
.equ TOUCHED, 0x7d                  @ the handler's object: footswitch k touched at +0x7d + k, which its touch hold needs
.equ STOMP, 2                       @ the footswitch function that toggles blocks
.equ TUNER, 0                       @ FS6..FS10 Function's value in TAP/Tunr's place; the others are function value + 1
.equ TOGGLE_EXP, 12                 @ the function that switches EXP 1/2, then toggles its blocks
.equ GLOBAL_EQ, 12                  @ FS6..FS10 Function's value after TogglEXP, HXtra's own
.equ SWITCH, 0x28dd14e1             @ the dispatch 0x28dd14a0's tbh on the function - 1; tools/features/long_press.py's SWITCH
.equ TOGGLE_EXP_BODY, 0x28dd17fd    @ its TogglEXP case past the press check; long_press.py's TOGGLE_EXP
.equ PRESSED, 0x78                  @ the handler's object: footswitch k pressed at +0x78 + k
.equ SWITCHES, 5                    @ footswitches 1..5, 4 and 5 the external pair
.equ VIRTUAL, 4                     @ Hold values 4..8 are FS6..FS10
.equ VIRTUAL_CC, 20                 @ FS6's MIDI CC; tools/features/long_press.py's VIRTUAL_CC
.equ CONTROLLERS, 0x28d9608d        @ () -> the parameter controllers; +4 their lock, 64 nodes of 0x48 bytes from +0xac
.equ MIDI_CC, 8                     @ the MIDI CC controller
.equ LABEL, 0x28dc63d1              @ (knob, text): a knob's label
.equ VIEW_IS, 0x28d96135            @ (view) -> 1 when it is the current view
.equ REQUEST_VIEW, 0x28d96321       @ (view): the UI task switches to it; ignored while 0x2812b42c+0x95a or 0x2812a05c+0x5c is set
.equ REQUEST_PANEL, 0x28d9638d      @ (panel): the view's panel
.equ HOME_VIEW, 0                   @ gPlayViewID, with panel 1, as the Home key requests it
.equ HOME_PANEL, 1
.equ TUNER_VIEW, 5                  @ gTunerViewID
.equ GLOBAL_EQ_VIEW, 6              @ gGlobalEQViewID, with panel 8, as Global Settings' Global EQ item requests it
.equ GLOBAL_EQ_PANEL, 8
.equ INFO_SIZE, 0x34                @ a block's info, as the stock press clears it; preset model ID at +1
.equ IS_LOOPER, 0x28de778d          @ (preset ID) -> 1 for the 1 Switch Looper, 504/505
.equ IS_SHUFFLING_LOOPER, 0x28de779d    @ (preset ID) -> 1 for the Shuffling Looper, 570/571 and 616/617
.equ COMMAND_CENTER, 0x28d96095     @ () -> the Command Center; footswitch k's slot is k + 6
.equ COMMAND_TYPE, 0x28de6635       @ (cc, slot) -> the slot's command type
.equ COMMAND_PARAM, 0x28de671d      @ (cc, slot, p) -> its parameter p; p 1 is Snpsht's and Looper's Behavior
.equ COMMAND_FS_SLOT, 6
.equ COMMAND_TAP, 9                 @ tools/features/tap_command.py stores Tap as type 9
.equ COMMAND_SNAPSHOT, 15
.equ COMMAND_LOOPER, 16
.equ PRESS_HOLD, 1                  @ Behavior Prs/Hld: the stock hold (0x28dd1e18) runs the slot's Release side
.equ FS_OBJ, 0x28128a80             @ the footswitch handler's object, 0x28d96114()
.equ CONTROL, 0x28dde409            @ (controllers, controller, cc, value): drives the assignments on a CC
.equ UI_BUSY, 0x28d95fbd            @ () -> nonzero while a preset loads: MIDI CC 49..53 drop their presses then (0x28d9b22e)
.equ CRIT_ENTER, 0x28e24a91         @ () -> the state CRIT_EXIT takes back
.equ CRIT_EXIT, 0x28e249a9
.equ POST, 0x28d96801               @ (item): the UI task runs its function at +8 with it, as it runs CC 49..53's (0x28d9b26a)
.equ LISTENERS, 0x281f5d8c          @ the lock the event post 0x28db8830 holds around the footswitch handler
.equ LOCK_TAKE, 0x28e249a1
.equ LOCK_GIVE, 0x28e24a31
.equ CLOSE_TUNER, 0x28d965d9        @ as MIDI CC 68 closes the tuner

.thumb_func
lp_event:                           @ r0 event {1 key, code, -, -, type}, r1 the handler's object, r2 the stock handler
    push {r4-r8, lr}
    sub sp, #8
    mov r4, r0
    mov r5, r1
    mov r6, r2
    ldrb r0, [r4]
    cmp r0, #1
    bne pass
    ldrb r7, [r4, #1]
    subs r7, #FS1_CODE
    cmp r7, #SWITCHES
    bhs touch
    adr.w r8, pending
    ldr r0, [r4, #4]
    cmp r0, #PRESS                  @ every footswitch hold starts with its press, so the key task's compare has Hold Time in time
    it eq
    bleq hold_read
    ldr r0, [r4, #4]
    bl global_eq_exit
    cmp r0, #0
    bne out
    ldr r0, [r4, #4]
    cmp r0, #PRESS
    beq press
    cmp r0, #CLICK
    beq click
    cmp r0, #HOLD
    bne pass
    ldrb.w r0, [r8, r7]
    cmp r0, #0
    beq pass
    movs r0, #0
    strb.w r0, [r8, r7]
    cmp r7, #TOUCHES                @ its touch hold, if it comes after this one, would ask "Assign block to FS?" in the Edit view
    itt lo
    addlo r1, r5, r7
    strblo r0, [r1, #TOUCHED]
    mov r0, r7
    bl action_of
    cmp r0, #1
    beq tuner
    cmp r0, #DIRECT_FIRST
    bhs direct_switch
    cmp r0, #VIRTUAL
    bhs virtual_switch
    cmp r0, #1
    bhi other_switch
    add.w r0, r7, #FS1_CODE         @ no action any more (the mode changed while held): the held-back press after all
    bl replay
    b out
other_switch:
    adds r0, #13                    @ 2 FS4, 3 FS5: codes 15, 16
    bl replay
    b blink
virtual_switch:
    subs r0, #VIRTUAL
    bl virtual_press
    cmp r0, #0
    beq out
blink:
    mov r0, r7
    bl lp_blink_start
    b out
direct_switch:
    subs r0, #DIRECT_FIRST
    adr.w r1, direct_functions
    ldrb r0, [r1, r0]
    bl run_function                 @ r1 is no footswitch here: no direct value is Stomp or TogglEXP (tests/test_long_press.py)
    cmp r0, #0
    beq out
    b blink
tuner:
    bl open_tuner
    b out
press:
    mov r0, r7
    bl action_of
    cmp r0, #0
    it ne
    movne r0, #1
    strb.w r0, [r8, r7]
    cmp r0, #0
    beq pass
    b out
click:
    ldrb.w r0, [r8, r7]
    cmp r0, #0
    beq pass
    movs r0, #0
    strb.w r0, [r8, r7]
    add.w r0, r7, #FS1_CODE
    bl replay
    b out
touch:                              @ the touch hold of a footswitch held for an action or a Global EQ exit would ask "Assign block to FS?"
    adds r7, #FS1_CODE - 9
    cmp r7, #TOUCHES
    bhs pass
    ldr r0, [r4, #4]
    cmp r0, #HOLD
    bne pass
    adr.w r8, pending
    ldrb.w r0, [r8, r7]
    cmp r0, #0
    bne out
    adr.w r8, exiting
    ldrb.w r0, [r8, r7]
    cmp r0, #0
    bne out
pass:
    mov r0, r4
    mov r1, r5
    blx r6
out:
    add sp, #8
    pop {r4-r8, pc}

replay:                             @ r0 a footswitch code: its press, then its release, through the stock handler (r5 its object, r6 it)
    push {r7, lr}
    sub sp, #8
    movs r1, #1
    strb r1, [sp]
    strb r0, [sp, #1]
    movs r1, #0
    strh r1, [sp, #2]
    movs r1, #PRESS
    str r1, [sp, #4]
    mov r0, sp
    mov r1, r5
    blx r6
    movs r1, #RELEASE
    str r1, [sp, #4]
    mov r0, sp
    mov r1, r5
    blx r6
    add sp, #8
    pop {r7, pc}

virtual_press:                      @ r0 virtual footswitch 0..4: its function, for footswitch r7 (r5 the handler's object) -> r0 1 to blink
    push {r4, lr}
    mov r4, r0
    bl virtual_function
    mov r1, r4
    pop.w {r4, lr}

run_function:                       @ r0 an FS6..FS10 Function value, r1 the virtual footswitch whose CC Stomp and TogglEXP toggle,
    push {r4, r9, r10, lr}          @ for footswitch r7 (r5 the handler's object) -> r0 1 to blink
    mov r4, r1
    cmp r0, #TUNER
    beq vp_tuner
    cmp r0, #GLOBAL_EQ
    beq vp_global_eq
    adds r0, #1
    add.w r10, r5, r7
    movs r1, #0
    strb.w r1, [r10, #PRESSED]
    cmp r0, #STOMP
    beq vp_toggle
    cmp r0, #TOGGLE_EXP
    beq vp_exp
    subs r9, r0, #1
    movs r0, #1                     @ a press, then a release: the preset and snapshot steps act on the release
    strb.w r0, [r10, #PRESSED]
    lsls r1, r7, #1
    ldr r2, =SWITCH
    mov r3, r9
    bl stock_case
    movs r0, #0
    strb.w r0, [r10, #PRESSED]
    lsls r1, r7, #1
    ldr r2, =SWITCH
    mov r3, r9
    bl stock_case
    b vp_blink
vp_exp:                             @ unpressed past its check, so its stomp tail leaves footswitch r7's blocks alone
    mov r1, r10
    ldr r2, =TOGGLE_EXP_BODY
    bl stock_case
vp_toggle:
    mov r0, r4
    bl toggle_cc
    b vp_blink
vp_global_eq:
    bl open_global_eq
vp_blink:
    movs r0, #1
    b vp_out
vp_tuner:                           @ the tuner's screen says the hold landed
    bl open_tuner
    movs r0, #0
vp_out:
    pop {r4, r9, r10, pc}

open_global_eq:                     @ as Global Settings' Global EQ item does
    push {r4, lr}
    movs r0, #TUNER_VIEW
    ldr r3, =VIEW_IS
    blx r3
    cbnz r0, open_global_eq_out     @ leaving the tuner by a view request would skip its own close
    movs r0, #GLOBAL_EQ_VIEW
    movs r4, #GLOBAL_EQ_PANEL
    b request
go_home:                            @ as the Home key does
    push {r4, lr}
    movs r0, #HOME_VIEW
    movs r4, #HOME_PANEL
request:
    ldr r3, =REQUEST_VIEW
    blx r3
    mov r0, r4
    ldr r3, =REQUEST_PANEL
    blx r3
open_global_eq_out:
    pop {r4, pc}

global_eq_exit:                     @ r0 event type, r7 footswitch 0..4 -> r0 1 when it took the event: a press in Global EQ goes Home,
    push {r4, lr}                   @ and that footswitch's events up to its release go with it
    adr.w r4, exiting
    add r4, r7
    ldrb r3, [r4]
    cbz r3, exit_press
    cmp r0, #RELEASE
    bne exit_took
    movs r3, #0
    strb r3, [r4]
    b exit_took
exit_press:
    cmp r0, #PRESS
    bne exit_pass
    movs r0, #GLOBAL_EQ_VIEW
    ldr r3, =VIEW_IS
    blx r3
    cbz r0, exit_out
    movs r3, #1
    strb r3, [r4]
    bl go_home
exit_took:
    movs r0, #1
    b exit_out
exit_pass:
    movs r0, #0
exit_out:
    pop {r4, pc}

open_tuner:                         @ as the stock hold of TAP does it
    push {r3, lr}
    movs r0, #5
    ldr r3, =0x28d96135
    blx r3
    cmp r0, #0
    bne open_tuner_out
    ldr r3, =0x28d96589
    blx r3
open_tuner_out:
    pop {r3, pc}

stock_case:                         @ r1 its r5, r2 the dispatch's code to enter, r3 its r3: run as 0x28dd14a0(r5, r7) does, back here
    push {r4, r5, r6, lr}           @ the dispatch's own frame, which its exits pop
    sub sp, #16
    mov r6, r5
    mov r4, r7
    mov r5, r1
    strd r2, r3, [sp]
    ldr r3, =0x28d9607d             @ the footswitch functions, k's at +4 + 2k
    blx r3
    add.w r0, r0, r4, lsl #1
    ldrd r12, r3, [sp]
    bx r12

toggle_cc:                          @ r0 virtual footswitch 0..4: its blocks on MIDI CC 20 + r0 go to the opposite of the first one's state
    push {r4-r8, lr}
    sub sp, #8                      @ 0 the bypass the getter writes
    mov r8, r0
    add.w r4, r0, #VIRTUAL_CC
    ldr r3, =CONTROLLERS
    blx r3
    mov r5, r0
    adds r0, r5, #4
    ldr r3, =0x28e24c01             @ the controllers' lock, as the stock MIDI In lookup 0x28ddebcc takes it
    blx r3
    mvn r6, #0                      @ the first block on the CC, -1 for none
    add.w r3, r5, #0xac
    movs r2, #64
scan:
    ldrb r1, [r3, #0x44]
    cmp r1, #0x40                   @ a free node
    beq scan_next
    ldrb r1, [r3, #0x28]
    cmp r1, #2                      @ a bypass assignment
    bne scan_next
    ldrb r1, [r3, #0x10]
    cmp r1, #MIDI_CC
    bne scan_next
    ldr r1, [r3, #0x14]
    cmp r1, r4
    bne scan_next
    ldr r6, [r3, #0x2c]
    b scanned
scan_next:
    adds r3, #0x48
    subs r2, #1
    bne scan
scanned:
    adds r0, r5, #4
    ldr r3, =0x28e24bb1
    blx r3
    movs r7, #0xff
    strb r7, [sp]
    adds r0, r6, #1
    beq stateless
    ldr r3, =0x28d92a99             @ the tone, as the stock toggle at 0x28d9489c reads a block's bypass
    blx r3
    mov r1, r6
    mov r2, sp
    ldr r3, =0x28e04515             @ (tone, block, &bypassed): takes the DSP-model lock itself; leaves it 0xff for no block
    blx r3
    ldrb r7, [sp]
stateless:
    adr r3, latched
    cmp r7, #0xff
    bne stated
    ldrb.w r7, [r3, r8]             @ no block to read (none assigned, or the DSP not ready): the last state sent, flipped
    eor r7, r7, #1
stated:
    strb.w r7, [r3, r8]             @ r7 1: they are bypassed, so turn them on
    mov r0, r5
    movs r1, #MIDI_CC
    mov r2, r4
    movs r3, #0
    cmp r7, #0
    it ne
    movtne r3, #0x3f80              @ 1.0f: on, as the stock MIDI receive sends CC values / 127.0
    ldr.w r12, =0x28dde409
    blx r12
    add sp, #8
    pop {r4-r8, pc}

virtual_function:                   @ r0 virtual footswitch 0..4 -> r0 its FS6..FS10 Function value
    adr r3, function_ids
    ldrh.w r1, [r3, r0, lsl #1]
    adr r2, function_defaults
    ldrb r2, [r2, r0]
    mov r0, r1
    movs r1, #SETTING_LONG_PRESS_FS6_FUNCTION_MAX
    b hxtra_setting_get

.thumb_func
lp_midi_cc:                         @ in place of the MIDI receive's CONTROL(controllers, 8, cc, value / 127.0), in the MIDI task: CC 20..24
    sub.w r12, r2, #VIRTUAL_CC      @ count a press of FS6..FS10 for the UI task, then drive the CC's assignments by the value unless
    cmp.w r12, #4                   @ Stomp and TogglEXP toggle them on the press
    bhi midi_drive
    push {r0-r4, lr}
    mov r4, r12
    ldr r3, =UI_BUSY
    blx r3
    cbnz r0, midi_counted
    ldr r3, =CRIT_ENTER
    blx r3
    adr r1, midi_presses
    ldrb r2, [r1, r4]
    adds r2, #1
    cmp r2, #0xff
    it ls
    strbls r2, [r1, r4]
    ldr r3, =CRIT_EXIT
    blx r3
    adr r0, midi_item
    adr r1, midi_run
    orr r1, r1, #1
    str r1, [r0, #8]
    ldr r3, =POST
    blx r3
midi_counted:
    mov r0, r4
    bl virtual_function
    adds r0, #1
    cmp r0, #STOMP
    it ne
    cmpne r0, #TOGGLE_EXP
    pop {r0-r4, lr}
    it eq
    bxeq lr
midi_drive:
    ldr.w r12, =CONTROL
    bx r12

midi_run:                           @ midi_item's function, on the UI task: the counted presses, FS6 first
    push {r4, lr}
    movs r4, #0
run_next:
    ldr r3, =CRIT_ENTER
    blx r3
    adr r1, midi_presses
    ldrb r2, [r1, r4]
    cbz r2, run_none
    subs r2, #1
    strb r2, [r1, r4]
    ldr r3, =CRIT_EXIT
    blx r3
    mov r0, r4
    bl midi_press
    b run_next
run_none:
    ldr r3, =CRIT_EXIT
    blx r3
    adds r4, #1
    cmp r4, #5
    blo run_next
    pop {r4, pc}

midi_press:                         @ r0 virtual footswitch 0..4: a press, as a hold on footswitch r0 + 1 runs it, under the listeners' lock
    push {r4-r8, lr}                @ as the footswitch handler runs; Tuner and GlobalEQ also close what they open, as CC 68 does
    mov r4, r0
    ldr r0, =LISTENERS
    ldr r3, =LOCK_TAKE
    blx r3
    ldr r5, =FS_OBJ
    mov r7, r4
    add.w r8, r5, r7
    ldrb.w r6, [r8, #PRESSED]
    mov r0, r4
    bl virtual_function
    cmp r0, #TUNER
    beq press_tuner
    cmp r0, #GLOBAL_EQ
    beq press_global_eq
    mov r1, r4
    bl run_function
press_done:
    strb.w r6, [r8, #PRESSED]       @ footswitch k's own press, which may be held, as it was
    ldr r0, =LISTENERS
    ldr r3, =LOCK_GIVE
    blx r3
    pop {r4-r8, pc}
press_tuner:
    movs r0, #TUNER_VIEW
    ldr r3, =VIEW_IS
    blx r3
    cbz r0, press_open_tuner
    ldr r3, =CLOSE_TUNER
    blx r3
    b press_done
press_open_tuner:
    bl open_tuner
    b press_done
press_global_eq:
    movs r0, #GLOBAL_EQ_VIEW
    ldr r3, =VIEW_IS
    blx r3
    cbz r0, press_open_global_eq
    bl go_home
    b press_done
press_open_global_eq:
    bl open_global_eq
    b press_done

action_of:                          @ r0 footswitch 0..4 -> r0 its Hold action (1 Tuner, 2 FS4, 3 FS5, 4..8 FS6..FS10, 10..15 a function), or 0 where the stock behaviour stays
    push {r4, r5, lr}
    sub sp, #12                     @ GET_VALUE's out, the value at +4
    mov r4, r0
    adr r3, hold_ids
    ldrh.w r0, [r3, r4, lsl #1]
    movs r1, #SETTING_LONG_PRESS_FS1_MAX
    adr r2, hold_defaults
    ldrb r2, [r2, r4]
    bl hxtra_setting_get
    movs r5, r0
    beq none
    cmp r4, #3                      @ FS4/FS5: stock sends codes 15/16 to the dispatch in every footswitch mode (0x28dd1a1e)
    bhs mode_ok
    movs r0, #21                    @ Footswitch Mode: 2 and 3 are the preset and snapshot modes
    mov r1, sp
    ldr r3, =0x28e1f845
    blx r3
    cmp r0, #0
    blt mode_ok
    ldr r0, [sp, #4]
    subs r0, #2
    cmp r0, #1
    bls none
mode_ok:
    ldr r3, =0x28128a74             @ footswitch k's function, at +2k
    ldrb.w r0, [r3, r4, lsl #1]
    cmp r0, #STOMP
    bne none
    ldr r3, =0x28d96085             @ the bypass assignment lists
    blx r3
    mov r1, r4
    ldr r3, =0x28dd83c5             @ momentary: its release toggles too, so a held-back press would break it
    blx r3
    cmp r0, #0
    bne none
    mov r0, r4
    bl command_keeps_stock
    cmp r0, #0
    bne none
    mov r0, r4
    bl hosts_looper
    cmp r0, #0
    bne none
    mov r0, r5
    b action_out
none:
    movs r0, #0
action_out:
    add sp, #12
    pop {r4, r5, pc}

command_keeps_stock:                @ r0 footswitch 0..4 -> r0 1 when its Command Center command is Snpsht or Looper on Prs/Hld, whose
    push {r4, r5, r6, lr}           @ hold is stock's own, or Tap, which taps on the press as TAP does
    adds r5, r0, #COMMAND_FS_SLOT
    ldr r3, =COMMAND_CENTER
    blx r3
    mov r4, r0
    mov r1, r5
    ldr r3, =COMMAND_TYPE
    blx r3
    cmp r0, #COMMAND_TAP
    beq command_stock
    cmp r0, #COMMAND_SNAPSHOT
    beq command_behavior
    cmp r0, #COMMAND_LOOPER
    bne command_held
command_behavior:
    mov r0, r4
    mov r1, r5
    movs r2, #1
    ldr r3, =COMMAND_PARAM
    blx r3
    cmp r0, #PRESS_HOLD
    beq command_stock
command_held:
    movs r0, #0
    pop {r4, r5, r6, pc}
command_stock:
    movs r0, #1
    pop {r4, r5, r6, pc}

hosts_looper:                       @ r0 footswitch 0..4 -> r0 1 when a looper is among its blocks: it latches on the press and holds only then
    push {r4-r7, lr}
    sub sp, #INFO_SIZE
    mov r4, r0
    movs r7, #0
    ldr r3, =0x28e24971             @ the widget lock, as the stock press walks the list under it (0x28dd10e8)
    blx r3
    ldr r3, =0x28d96085
    blx r3
    add.w r6, r0, r4, lsl #5
    adds r6, #0x20                  @ footswitch k's list head, as 0x28dd71e4 finds it
    mov r5, r6
walk:
    ldr r5, [r5]
    cmp r5, r6
    beq walked
    ldrb r0, [r5, #9]
    cmp r0, #1                      @ a block's node
    bne walk
    mov r0, sp
    movs r1, #0
    movs r2, #INFO_SIZE
    ldr r3, =0x28e24b79             @ cleared first, as the stock press does: the lookup can succeed without filling it
    blx r3
    ldr r3, =0x28d92a99
    blx r3
    ldr r1, [r5, #0xc]
    mov r2, sp
    ldr r3, =0x28e0fe95
    blx r3
    cmp r0, #0
    blt walk
    ldrh.w r0, [sp, #1]
    ldr r3, =IS_LOOPER
    blx r3
    cbnz r0, found
    ldrh.w r0, [sp, #1]
    ldr r3, =IS_SHUFFLING_LOOPER
    blx r3
    cmp r0, #0
    beq walk
found:
    movs r7, #1
walked:
    ldr r3, =0x28e24ae9
    blx r3
    mov r0, r7
    add sp, #INFO_SIZE
    pop {r4-r7, pc}

.thumb_func
lp_cc_text:                         @ after the itoa that puts a CC's digits after "CC" (r0 the CC, r1 the digits, at buffer + 2): CC 20..24 read FS6..FS10
    subs r0, #VIRTUAL_CC
    cmp r0, #4
    bhi cc_text_out
    subs r1, #2
    movs r2, #'F'
    strb r2, [r1]
    movs r2, #'S'
    strb r2, [r1, #1]
    movs r3, #0
.if VIRTUAL_FIRST == 6
    cmp r0, #4
    beq cc_text_ten
    adds r0, #'6'
    strb r0, [r1, #2]
    strb r3, [r1, #3]
    bx lr
cc_text_ten:
    movs r2, #'1'
    strb r2, [r1, #2]
    movs r2, #'0'
    strb r2, [r1, #3]
.else
    cmp r0, #10 - VIRTUAL_FIRST
    bhs cc_text_two_digits
    adds r0, #'0' + VIRTUAL_FIRST
    strb r0, [r1, #2]
    strb r3, [r1, #3]
    bx lr
cc_text_two_digits:
    movs r2, #'1'
    strb r2, [r1, #2]
    adds r0, #'0' + VIRTUAL_FIRST - 10
    strb r0, [r1, #3]
.endif
    strb r3, [r1, #4]
cc_text_out:
    bx lr

.thumb_func
lp_label_redraw:                    @ in place of Bypass Assign's redraw call of the knob label setter: its MIDI In node is in r5
    mov r2, r5
    b lp_label
.thumb_func
lp_label_refresh:                   @ the same in the knob refresh, whose node is in r4
    mov r2, r4
.thumb_func
lp_label:                           @ r0 the knob, r1 "MIDI In", r2 the MIDI In node or 0 (Off): FS6..FS10 read "FootswIn"
    cbz r2, label_out
    ldr r3, [r2, #0x14]
    subs r3, #VIRTUAL_CC
    cmp r3, #4
    bhi label_out
    adr r1, footsw_in
label_out:
    ldr r3, =LABEL
    bx r3

.ltorg
.balign 4
footsw_in:
    .asciz "FootswIn"
.balign 2
hold_ids:
    .hword SETTING_LONG_PRESS_FS1, SETTING_LONG_PRESS_FS2, SETTING_LONG_PRESS_FS3, SETTING_LONG_PRESS_FS4, SETTING_LONG_PRESS_FS5
.balign 4
hold_defaults:
    .byte SETTING_LONG_PRESS_FS1_DEFAULT, SETTING_LONG_PRESS_FS2_DEFAULT, SETTING_LONG_PRESS_FS3_DEFAULT
    .byte SETTING_LONG_PRESS_FS4_DEFAULT, SETTING_LONG_PRESS_FS5_DEFAULT
.balign 2
function_ids:
    .hword SETTING_LONG_PRESS_FS6_FUNCTION, SETTING_LONG_PRESS_FS7_FUNCTION, SETTING_LONG_PRESS_FS8_FUNCTION
    .hword SETTING_LONG_PRESS_FS9_FUNCTION, SETTING_LONG_PRESS_FS10_FUNCTION
.balign 4
direct_functions:                   @ Hold values 10..15 as FS6..FS10 Function values
    DIRECT_FUNCTIONS
.balign 4
function_defaults:
    .byte SETTING_LONG_PRESS_FS6_FUNCTION_DEFAULT, SETTING_LONG_PRESS_FS7_FUNCTION_DEFAULT, SETTING_LONG_PRESS_FS8_FUNCTION_DEFAULT
    .byte SETTING_LONG_PRESS_FS9_FUNCTION_DEFAULT, SETTING_LONG_PRESS_FS10_FUNCTION_DEFAULT
.balign 4
pending:                            @ per footswitch 0..4: its press was held back
    .space 8
latched:                            @ per virtual footswitch 0..4: 1 when the last value sent turned its blocks on
    .space 8
exiting:                            @ per footswitch 0..4: its press left Global EQ
    .space 8
midi_presses:                       @ per virtual footswitch 0..4: presses from MIDI that the UI task has yet to run
    .space 8
midi_item:                          @ the UI task's work item: next, previous (0 while not queued), function
    .space 12

.include "hold_blink.inc"
.include "hold_time.inc"

HXTRA_SETTING_GET

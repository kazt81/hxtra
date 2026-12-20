@ long_press.s - long-press footswitch actions: a latching stomp footswitch 1..5 with a Hold action set, no looper and no Command
@ Center Snpsht or Looper on Prs/Hld or Tap acts on release when tapped (its press is held back and replayed on the click) and runs
@ the action when held for Hold Time (1 s by default): the tuner, a press of FS4/FS5, the next Stomp bank, a press of a virtual
@ footswitch VFS1..VFS5, which runs its VFS1..VFS5 Function, or one of those functions itself (Hold values 10..15): as Stomp it toggles
@ the blocks assigned to MIDI CC 20..24 (Bypass Assign > MIDI In, where they read VFS1..VFS5 under the label FootswIn), GlobalEQ opens
@ Global EQ, and any other function runs in the stock dispatch's code, as footswitch 1..5's would. In Global EQ, any footswitch press
@ goes Home, as one leaves the tuner. Stomp banks B..C, which a preset has once it assigns anything to their CCs, change only a stomp
@ footswitch's tap and a hold on VFS1..VFS5: in bank b a tap of FS k toggles FS(5b+k) and the hold VFS(5b+j), virtual footswitches on
@ ten MIDI CCs per bank from CC 82 (toggle_slot), always as Stomp; the looper, momentary and Command Center checks above are bank A's.
@ FlexBnk> and MIDI CC 71's 11 move on through bank A and the banks the preset assigns a block or a parameter to, 6..8 pick bank A..C
@ in Stomp mode, and a preset load opens the bank it was saved in. In Preset and Snapshot mode, where no bank shows, the switches act
@ in bank A and FlexBnk> does nothing, held or pressed; the bank stays for Stomp and Scroll. With More snapshots built (SNAP_BANKS), in
@ Snapshot mode FS4/FS5's FlexBnk>, held or pressed, and CC 71's 11 hand the stock MIDI CC handler CC 69's SNAP_NEXT, which More
@ snapshots takes as its next bank. FS1..FS3 hold only outside Preset and Snapshot mode, FS4/FS5 in every mode but on FlexBnk>, which
@ holds in Snapshot mode with SNAP_BANKS.
@ MIDI CC 20..24 press VFS1..VFS5, and CC 82..101 the banks' switches, once per message, whatever the value, as CC 49..53 press a
@ latching FS1..FS5 (lp_midi_cc).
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
.equ TUNER, 0                       @ VFS1..VFS5 Function's value in TAP/Tunr's place; the others are function value + 1
.equ TOGGLE_EXP, 12                 @ the function that switches EXP 1/2, then toggles its blocks
.equ GLOBAL_EQ, 12                  @ VFS1..VFS5 Function's value after TogglEXP, HXtra's own
.equ SWITCH, 0x28dd14e1             @ the dispatch 0x28dd14a0's tbh on the function - 1; tools/features/long_press.py's SWITCH
.equ TOGGLE_EXP_BODY, 0x28dd17fd    @ its TogglEXP case past the press check; long_press.py's TOGGLE_EXP
.equ PRESSED, 0x78                  @ the handler's object: footswitch k pressed at +0x78 + k
.equ SWITCHES, 5                    @ footswitches 1..5, 4 and 5 the external pair
.equ VIRTUAL, 4                     @ Hold values 4..8 are VFS1..VFS5
.equ BANK_NEXT, 9                   @ Hold value 9, FlexBnk>
.equ VIRTUALS, 5                    @ VFS1..VFS5, virtual slots 0..4
.equ MIDI_SLOTS, VIRTUALS + 20      @ and the banks' 20 switches on CC 82..101, slots 5..24
.equ KIND_PARAMETER, 0              @ a controller node's kind (+0x28): a block's parameter (Controller Assign)
.equ KIND_SETTING, 1                @ a setting by its ID
.equ KIND_BYPASS, 2                 @ a block's bypass (Bypass Assign > MIDI In)
.equ FIRST, 0x40                    @ synth_node's frame: cc_first's buffer
.equ MANAGER_GET, 0x28d960a5        @ () -> the snapshot manager
.equ SNAP_RECORDS, 0xc              @ its three records, SNAP_RECORD bytes each
.equ SNAP_RECORD, 0x260
.equ SNAP_ENTRIES, 0x28             @ a record's controller entries, ENTRY bytes each: the node's index, its value, then its lit
.equ ENTRY, 7
.equ ENTRY_LIT, 6
.equ SNAP_COUNT, 0x741              @ the manager's count of controller entries
.equ SNAP_CURRENT, 0x743            @ its current snapshot
.equ SNAPSHOT_EDITS, 73             @ the setting: 0 Recall, 1 Discard
.equ VIRTUAL_CC, 20                 @ VFS1's MIDI CC; tools/features/long_press.py's VIRTUAL_CC
.equ BANK_CC, 82                    @ bank B's FS6, slot 5; ten CCs a bank (FS then VFS); tools/features/long_press.py's BANK_CC
.equ STOMP_TOGGLE, 0x28dd10c1       @ (the handler's object, k): the stock toggle of footswitch k's blocks, which lp_stomp stands in for
.equ LED_REFRESH, 0x28dd0b3d        @ (the handler's object, 0): the footswitch rings, as the handler's events call it (0x28dd26cc)
.equ HOME_GET, 0x28d960f5           @ () -> the Home view
.equ LAYOUT, 0x28dc87cd             @ (Home, 0): its labels for the Footswitch Mode, as the stomp toggle lays them out from the key task
.equ FS_FUNCTIONS, 0x28128a74       @ footswitch k's function, two bytes apart
.equ FS_STATE, 0x28d9607d           @ () -> the footswitches' state, k's function at +4 + 2k; long_press.py's FS_STATE
.equ FILL, 0x100017e9               @ (fb, x, y, w, h, colour, anchor): framebuffer y counts up from the bottom
.equ TEXT, 0x28db7aa5               @ (fb, text, length, x, y, font, colour, anchor, mode): mode 1 draws only the glyphs' pixels
.equ REDRAW, 0x28db8509             @ (full, partial): the UI repaints
.equ LATER_BANKS, 2                 @ banks B..C, ten MIDI CCs each from BANK_CC
.equ BANK_KEY, 0x67                 @ the preset file's key for the bank a preset was saved in; tools/features/long_press.py's BANK_KEY
.equ BANK_MAGIC, 0x42535848         @ "HXSB", its bin8's first four bytes read as a word
.equ BADGE_FONT, 2                  @ hx28_boldFont: fonts 0 and 4 have no E
.equ BADGE_X, 216                   @ the bank badge, a 30 px square between the preset number (to x 200) and the snapshot
.equ BADGE_Y, 205                   @ icon (from x 260), level with them (screen rows 5..34) [seen on the unit]
.equ BADGE_SIZE, 30
.equ BADGE_LINE, 2                  @ its outline
.equ BADGE_INK, 0                   @ the letter's cell bottom on the badge's: hx28_boldFont's capitals sit high in the cell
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
    cmp r0, #BANK_NEXT
    beq bank_switch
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
    bl vfs_press
    cmp r0, #0
    beq out
blink:
    mov r0, r7
    bl lp_blink_start
    b out
bank_switch:                        @ in the handler, as the stock toggle lays its labels out: at once, not on the next tick
.if SNAP_BANKS
    bl snapshot_mode                @ action_of holds FlexBnk> in Snapshot mode only for More snapshots' banks, never in Preset mode
    cbz r0, stomp_bank_switch
    bl snap_bank_next
    b out
stomp_bank_switch:
.endif
    bl bank_next                    @ no blink: the bank badge says the hold landed, as the tuner's screen does
    mov r0, r5
    bl redo_now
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

vfs_press:                          @ r0 the hold's VFS1..VFS5, 0..4: in bank A its Function, for footswitch r7 (r5 the handler's object);
    push {r4, lr}                   @ in bank b the blocks of VFS(5b+1..5b+5), slot 10b + r0, as Stomp -> r0 1 to blink
    mov r4, r0
    bl current_bank
    cbnz r0, vfs_bank
    mov r0, r4
    bl virtual_press
    pop {r4, pc}
vfs_bank:
    movs r1, #10
    mul r0, r0, r1
    add r0, r4
    bl toggle_slot
    movs r0, #1
    pop {r4, pc}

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
    bl toggle_slot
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

cc_first:                           @ r0 a MIDI CC, r1 a 16-byte buffer -> r0 the kind (KIND_*) of the assignment it shows, -1 for none: a
    push {r4-r7, lr}                @ block's bypass, else its first in the MIDI CC controller's list, whose order a preset load does not
    mov r4, r0                      @ keep newest first; the buffer gets its block (+0) and its parameter (+4: the node's +0x30, +0x34 and
    mov r7, r1                      @ +0x38), read under the controllers' lock
    ldr r3, =CONTROLLERS
    blx r3
    mov r5, r0
    adds r0, r5, #4
    ldr r3, =0x28e24c01
    blx r3
    mvn r6, #0
    movs r0, #0                     @ the CC's first other assignment, until a bypass turns up
    add.w r3, r5, #MIDI_CC * 8 + 0xc
    ldr r2, [r3]
first_next:
    cmp r2, r3
    it ne
    cmpne r2, #0
    beq first_end
    ldr r1, [r2, #0x14]
    cmp r1, r4
    bne first_skip
    ldrb r1, [r2, #0x28]
    cmp r1, #KIND_BYPASS
    beq first_found
    cmp r0, #0
    it eq
    moveq r0, r2
first_skip:
    ldr r2, [r2]
    b first_next
first_end:
    movs r2, r0
    beq first_done
first_found:
    ldrb r6, [r2, #0x28]
    ldr r1, [r2, #0x2c]
    str r1, [r7]
    ldr r1, [r2, #0x30]
    str r1, [r7, #4]
    ldr r1, [r2, #0x34]
    str r1, [r7, #8]
    ldrb r1, [r2, #0x38]
    strb r1, [r7, #12]
first_done:
    adds r0, r5, #4
    ldr r3, =0x28e24bb1
    blx r3
    mov r0, r6
    pop {r4-r7, pc}

cc_block:                           @ r0 a MIDI CC -> r0 the first block whose bypass is assigned to it (Bypass Assign > MIDI In), -1 for
    push {r4-r6, lr}                @ none, read under the controllers' lock and given back once it is released
    mov r4, r0
    ldr r3, =CONTROLLERS
    blx r3
    mov r5, r0
    adds r0, r5, #4
    ldr r3, =0x28e24c01             @ the controllers' lock, as the stock MIDI In lookup 0x28ddebcc takes it
    blx r3
    mvn r6, #0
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
    mov r0, r6
    pop {r4-r6, pc}

toggle_slot:                        @ r0 virtual slot: 0..4 VFS1..VFS5 on MIDI CC 20..24, 5..24 the banks' on CC 82..101; its blocks go to
    push {r4-r8, lr}                @ the opposite of the first one's state
    sub sp, #8                      @ 0 the bypass the getter writes
    mov r8, r0
    add.w r4, r0, #VIRTUAL_CC
    cmp r0, #VIRTUALS
    it hs
    addhs r4, #BANK_CC - VIRTUAL_CC - VIRTUALS
    mov r0, r4
    bl cc_block
    mov r6, r0
    ldr r3, =CONTROLLERS
    blx r3
    mov r5, r0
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
    cmp r7, #0xff
    bne stated
    mov r0, r8                      @ no block to read (none assigned, or the DSP not ready): the last state sent, flipped; a bank's as
    bl slot_lit                     @ its snapshot holds it
    eor r7, r0, #1
stated:
    adr r3, latched
    strb.w r7, [r3, r8]             @ r7 1: they are bypassed, so turn them on
    mov r0, r8
    bl slot_record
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

slot_lit:                           @ r0 a virtual slot -> r0 its lit, latched; a bank's is read again from the current snapshot's record
    push {r4-r6, lr}                @ after a select or a preset load, where the record holds one for its CC (Snapshot Control on)
    mov r4, r0
    adr.w r5, latched
    cmp r4, #VIRTUALS
    blo lit_out
    adr.w r1, lit_synced
    ldrb r2, [r1, r4]
    adr.w r3, lit_gen
    ldrb r3, [r3]
    cmp r2, r3
    beq lit_out
    strb r3, [r1, r4]
    ldr r3, =MANAGER_GET            @ read as the stock reads a record's byte: no lock, which the display paths may not take
    blx r3
    add.w r1, r4, #BANK_CC - VIRTUALS
    movs r2, #0
    bl next_entry
    cbz r0, lit_out
    ldrb r0, [r0, #ENTRY_LIT]
    cmp r0, #0
    it ne
    movne r0, #1
    strb r0, [r5, r4]
lit_out:
    ldrb r0, [r5, r4]
    pop {r4-r6, pc}

slot_record:                        @ r0 a virtual slot just pressed: a bank's lit into each current-record entry on its CC, as a press on
    push {r4-r7, lr}                @ a footswitch writes its node's lit there, on Snapshot Edits Recall only (the stock records the value)
    sub sp, #8
    mov r4, r0
    cmp r4, #VIRTUALS
    blo record_out
    movs r0, #SNAPSHOT_EDITS
    mov r1, sp
    ldr r3, =0x28e1f845             @ GET_VALUE
    blx r3
    cmp r0, #0
    blt record_out
    ldr r0, [sp, #4]
    cbnz r0, record_out             @ Discard: the record keeps the snapshot's
    ldr r3, =MANAGER_GET
    blx r3
    mov r5, r0
    adds r0, #4
    ldr r3, =0x28e24c01             @ the manager's lock, as the stock record writes take it
    blx r3
    adr.w r6, latched
    ldrb r6, [r6, r4]
    add.w r7, r4, #BANK_CC - VIRTUALS
    movs r2, #0
1:  mov r0, r5
    mov r1, r7
    bl next_entry
    cbz r0, 2f
    strb r6, [r0, #ENTRY_LIT]
    mov r2, r0
    b 1b
2:  adds r0, r5, #4
    ldr r3, =0x28e24bb1
    blx r3
record_out:
    add sp, #8
    pop {r4-r7, pc}

next_entry:                         @ r0 the snapshot manager, r1 a MIDI CC, r2 an entry or 0 -> r0 the next entry of the current record
    push {r4-r8, lr}                @ whose controller node is on that CC (its byte 0 is the node's index, +0x44), 0 for none
    mov r4, r0
    mov r5, r1
    ldrb.w r6, [r4, #SNAP_COUNT]
    ldrb.w r0, [r4, #SNAP_CURRENT]
    cmp r0, #2
    bhi entry_none
    mov.w r1, #SNAP_RECORD
    mla r7, r0, r1, r4
    adds r7, #SNAP_RECORDS + SNAP_ENTRIES
    movs r1, #ENTRY
    mla r8, r6, r1, r7
    cbz r2, 1f
    add.w r7, r2, #ENTRY
1:  ldr r3, =CONTROLLERS
    blx r3
    add.w r6, r0, #0xac
entry_next:
    cmp r7, r8
    bhs entry_none
    ldrb r0, [r7]
    cmp r0, #64
    bhs entry_skip
    movs r1, #0x48
    mla r1, r0, r1, r6
    ldrb r3, [r1, #0x44]
    cmp r3, #0x40
    beq entry_skip
    ldrb r3, [r1, #0x10]
    cmp r3, #MIDI_CC
    bne entry_skip
    ldr r3, [r1, #0x14]
    cmp r3, r5
    bne entry_skip
    mov r0, r7
    pop {r4-r8, pc}
entry_skip:
    adds r7, #ENTRY
    b entry_next
entry_none:
    movs r0, #0
    pop {r4-r8, pc}

.thumb_func
lp_snap_selected:                   @ after the stock snapshot select: the banks' lits are read from the new record when next asked
    adr.w r1, lit_gen
    ldrb r2, [r1]
    adds r2, #1
    strb r2, [r1]
    bx lr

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
    sub.w r12, r2, #VIRTUAL_CC      @ count a press of VFS1..VFS5 for the UI task, then drive the CC's assignments by the value unless
    cmp.w r12, #4                   @ Stomp and TogglEXP toggle them on the press; CC 82..101, the banks' switches, are always Stomp
    bls 1f
    sub.w r12, r2, #BANK_CC - VIRTUALS
    cmp.w r12, #VIRTUALS
    blo midi_drive
    cmp.w r12, #MIDI_SLOTS
    bhs midi_drive
1:  push {r0-r4, lr}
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
    movs r0, #STOMP
    cmp r4, #VIRTUALS
    bhs 2f
    mov r0, r4
    bl virtual_function
    adds r0, #1
2:  cmp r0, #STOMP
    it ne
    cmpne r0, #TOGGLE_EXP
    pop {r0-r4, lr}
    it eq
    bxeq lr
midi_drive:
    ldr.w r12, =CONTROL
    bx r12

midi_run:                           @ midi_item's function, on the UI task: the counted presses, VFS1 first, then the banks' slots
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
    cmp r4, #VIRTUALS
    bhs 1f
    bl midi_press
    b run_next
1:  bl midi_bank_press
    b run_next
run_none:
    ldr r3, =CRIT_EXIT
    blx r3
    adds r4, #1
    cmp r4, #MIDI_SLOTS
    blo run_next
    pop {r4, pc}

midi_bank_press:                    @ r0 slot 5..24: a press of a bank's FS or VFS from MIDI, as Stomp, under the listeners' lock
    push {r4, lr}
    mov r4, r0
    ldr r0, =LISTENERS
    ldr r3, =LOCK_TAKE
    blx r3
    mov r0, r4
    bl toggle_slot
    ldr r0, =LISTENERS
    ldr r3, =LOCK_GIVE
    blx r3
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

action_of:                          @ r0 footswitch 0..4 -> r0 its Hold action (1 Tuner, 2 FS4, 3 FS5, 4..8 VFS1..VFS5, 9 FlexBnk>, 10..15 a function), or 0 where the stock
                                    @ behaviour stays: a momentary footswitch, or one with a looper, keeps its stock press in bank A only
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
    blo mode_gate
    cmp r5, #BANK_NEXT              @ but FlexBnk>, which does nothing in Preset and Snapshot mode, holds only outside them
    bne mode_ok
mode_gate:
    movs r0, #21                    @ Footswitch Mode: 2 and 3 are the preset and snapshot modes
    mov r1, sp
    ldr r3, =0x28e1f845
    blx r3
    cmp r0, #0
    blt mode_ok
    ldr r0, [sp, #4]
    subs r0, #2
    cmp r0, #1
    bhi mode_ok
.if SNAP_BANKS
    bne none                        @ Preset mode; in Snapshot mode only FS4/FS5's FlexBnk>, whatever their function (they act on release)
    cmp r4, #3
    blo none
    cmp r5, #BANK_NEXT
    bne none
    b function_ok
.else
    b none
.endif
mode_ok:
    mov r0, r4
    bl flexbnk_tap                  @ FS4/FS5 on FlexBnk>: their press steps the bank, so a hold is theirs whatever the stock function
    cbnz r0, action_ok
    ldr r3, =FS_FUNCTIONS
    ldrb.w r0, [r3, r4, lsl #1]
    cmp r0, #STOMP
    bne none
    bl current_bank                 @ in bank B and on FS k presses that bank's switches: bank A's momentary and looper don't count
    cbnz r0, action_ok
function_ok:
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
action_ok:
    mov r0, r5
    b action_out
none:
    movs r0, #0
action_out:
    add sp, #12
    pop {r4, r5, pc}

flexbnk_tap:                        @ r0 footswitch 0..4 -> r0 1 when it is FS4 or FS5 with FlexBnk> on its Function
    subs r0, #3
    cmp r0, #1
    itt hi
    movhi r0, #0
    bxhi lr
    movw r1, #SETTING_LONG_PRESS_FS4_FLEXBNK
    add r0, r1
    movs r1, #SETTING_LONG_PRESS_FS4_FLEXBNK_MAX
    movs r2, #SETTING_LONG_PRESS_FS4_FLEXBNK_DEFAULT
    b hxtra_setting_get
.if SETTING_LONG_PRESS_FS5_FLEXBNK - SETTING_LONG_PRESS_FS4_FLEXBNK - 1
.err                                @ flexbnk_tap finds FS5's flag after FS4's
.endif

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
lp_stomp:                           @ in place of the dispatch's Stomp tail call of the toggle (r0 the handler's object, r1 footswitch k):
    push {r4-r6, lr}                @ a press acts in the live bank, a momentary release in the bank its press acted in. Bank A is the
    mov r4, r0                      @ stock toggle; in bank b a press toggles FS(5b+k)'s blocks (slot 10b - 5 + k), a release nothing
    mov r5, r1
    adr.w r6, press_bank
    add r3, r4, r5
    ldrb r3, [r3, #PRESSED]
    cbz r3, stomp_release
    bl current_bank
    strb r0, [r6, r5]
    cbz r0, stomp_stock
    movs r1, #10
    mul r0, r0, r1
    subs r0, #VIRTUALS
    add r0, r5
    bl toggle_slot
    movs r0, #1                     @ FS1..FS3's labels and rings show the block (lp_label_node, lp_led_node); a bank change's full
    adr.w r1, redo                  @ repaint, asked for already, stays
    strb r0, [r1]
    ldrb r2, [r1, #1]
    cbnz r2, stomp_done
    strb r0, [r1, #1]
stomp_done:
    pop {r4-r6, pc}
stomp_release:
    ldrb r0, [r6, r5]
    cbz r0, stomp_stock
    pop {r4-r6, pc}
stomp_stock:
    mov r0, r4
    mov r1, r5
    pop.w {r4-r6, lr}
    ldr r3, =STOMP_TOGGLE
    bx r3

.thumb_func
lp_functions:                       @ in place of the footswitch dispatch's call of FS_STATE (its r4 footswitch k, r6 the handler's
    push {r4-r6, lr}                @ object) -> r0 the state: FS4/FS5 on FlexBnk> get function 0, which the dispatch ignores, and
    mov r0, r4                      @ their press moves to the next bank in Stomp and Scroll mode, as the hold does, and with More
                                    @ snapshots to the next snapshot bank in Snapshot mode
    bl flexbnk_tap
    cbz r0, functions_stock
    add r3, r6, r4
    ldrb r3, [r3, #PRESSED]
    cbz r3, functions_none          @ the release
    bl hidden_mode
.if SNAP_BANKS
    cbz r0, functions_bank
    bl snapshot_mode
    cbnz r0, functions_snap
    b functions_none
functions_bank:
.else
    cbnz r0, functions_none
.endif
    bl bank_next
    mov r0, r6
    bl redo_now
functions_none:
    adr.w r0, no_function
    subs r0, #4
    sub.w r0, r0, r4, lsl #1
    pop {r4-r6, pc}
functions_stock:
    pop.w {r4-r6, lr}
    ldr r3, =FS_STATE
    bx r3
.if SNAP_BANKS
functions_snap:
    bl snap_bank_next
    b functions_none
.endif

hidden_mode:                        @ -> r0 1 in Preset and Snapshot mode (Footswitch Mode 2, 3), where no Stomp bank shows
    push {r4, lr}
    sub sp, #8                      @ GET_VALUE's out, the value at +4
    movs r0, #21
    mov r1, sp
    ldr r3, =0x28e1f845
    blx r3
    movs r4, #0
    cmp r0, #0
    blt hidden_out
    ldr r0, [sp, #4]
    subs r0, #2
    cmp r0, #1
    it ls
    movls r4, #1
hidden_out:
    mov r0, r4
    add sp, #8
    pop {r4, pc}

current_bank:                       @ -> r0 the bank the switches act in, 0 A .. 2 C: A in Preset and Snapshot mode, where none shows,
    push {r3, lr}                   @ and the live one, kept, again in Stomp and Scroll mode
    bl hidden_mode
    cbz r0, current_live
    movs r0, #0
    pop {r3, pc}
current_live:
    pop.w {r3, lr}
stored_bank:                        @ -> r0 the live bank, 0 A .. 2 C, whatever the mode: FlexBnk> steps it and a save keeps it
    adr.w r0, bank
    ldrb r0, [r0]
    bx lr

.thumb_func
lp_bank_live:                       @ -> r0 the live Stomp bank, 0 A .. 2 C: Tap command's rings blink in bank A only
    b current_bank

bank_set:                           @ r0 a bank: the live one; a change has redo_now refresh the rings, lay the Home labels out again and
    adr.w r1, bank                  @ repaint the whole screen, the bank badge with it
    ldrb r2, [r1]
    cmp r2, r0
    it eq
    bxeq lr
    strb r0, [r1]
    adr.w r1, redo
    movs r0, #1
    strb r0, [r1]
    movs r0, #2
    strb r0, [r1, #1]
    bx lr

bank_next:                          @ the next bank the preset assigns anything to (used_banks), past the last one back to A
    push {r4-r6, lr}
    bl used_banks
    mov r5, r0
    bl stored_bank
    mov r4, r0
    movs r6, #LATER_BANKS + 1
next_try:
    adds r4, #1
    cmp r4, r6
    bhs next_a
    lsr.w r0, r5, r4
    lsls r0, r0, #31
    beq next_try
    b next_set
next_a:
    movs r4, #0
next_set:
    mov r0, r4
    bl bank_set
    pop {r4-r6, pc}

.if SNAP_BANKS
snapshot_mode:                      @ -> r0 1 while Footswitch Mode (21) is Snapshot (3)
    push {r4, lr}
    sub sp, #16                     @ GET_VALUE's out, the value at +4
    movs r0, #21
    mov r1, sp
    ldr r3, =0x28e1f845
    blx r3
    cmp r0, #0
    blt snapshot_no
    ldr r0, [sp, #4]
    subs r0, #3
    clz r0, r0
    lsrs r0, r0, #5
    b snapshot_out
snapshot_no:
    movs r0, #0
snapshot_out:
    add sp, #16
    pop {r4, pc}

snap_bank_next:                     @ More snapshots' next bank, as MIDI CC 69 = SNAP_NEXT gives it from any task
    push {r4, lr}
    movs r0, #SNAP_CC
    movs r1, #SNAP_NEXT
    ldr r3, =CC_HANDLER
    blx r3
    pop {r4, pc}
.endif

used_banks:                         @ -> r0 bits 1..2 for banks B..C with a MIDI CC assignment on one of their ten CCs: a block's bypass
    push {r4-r6, lr}                @ or a parameter (Controller Assign), read under the controllers' lock as cc_block reads them
    ldr r3, =CONTROLLERS
    blx r3
    mov r5, r0
    adds r0, r5, #4
    ldr r3, =0x28e24c01
    blx r3
    movs r6, #0
    add.w r3, r5, #0xac
    movs r2, #64
used_scan:
    ldrb r1, [r3, #0x44]
    cmp r1, #0x40                   @ a free node
    beq used_next
    ldrb r1, [r3, #0x10]
    cmp r1, #MIDI_CC
    bne used_next
    ldr r1, [r3, #0x14]
    subs r1, #BANK_CC
    cmp r1, #LATER_BANKS * 10 - 1
    bhi used_next
    movs r0, #10
    udiv r1, r1, r0                 @ the bank - 1
    movs r0, #2
    lsls r0, r1
    orrs r6, r0
used_next:
    adds r3, #0x48
    subs r2, #1
    bne used_scan
    adds r0, r5, #4
    ldr r3, =0x28e24bb1
    blx r3
    mov r0, r6
    pop {r4-r6, pc}

.thumb_func
lp_loaded:                          @ before the preset parser fills the preset in: the bank its file was saved in (lp_key_found), else A;
    adr.w r1, file_bank             @ used once, so a parse with no file read before it (an HX Edit write) opens bank A. The banks'
    ldrb r0, [r1]                   @ parameters start unlit, as nothing of theirs is in the preset
    movs r2, #0
    strb r2, [r1]
    adr.w r1, latched + 5
    movs r3, #MIDI_SLOTS - VIRTUALS
1:  subs r3, #1
    strb r2, [r1, r3]
    bne 1b
    adr.w r1, lit_gen
    ldrb r3, [r1]
    adds r3, #1
    strb r3, [r1]
    b bank_set

.thumb_func
lp_parsed:                          @ after the preset parser: the banks' lits are read from the loaded records when next asked
    b lp_snap_selected

.thumb_func
lp_key_write:                       @ preset_keys.s's writer (stream): the live bank as key BANK_KEY, none in bank A; -> the keys written
    push {r4, lr}
    mov r4, r0
    bl stored_bank
    cbz r0, key_written
    adr.w r1, bank_key
    strb r0, [r1, #7]
    movs r2, #8
    ldr r0, [r4]
    ldr r3, [r4, #4]
    blx r3
    movs r0, #1
key_written:
    pop {r4, pc}

.thumb_func
lp_key_found:                       @ preset_keys.s's finder (key, data, length): the bank the file was saved in, for lp_loaded; A at START
    cmn r0, #1
    beq key_none
    cmp r0, #BANK_KEY
    it ne
    bxne lr
    cmp r2, #5
    it ne
    bxne lr
    ldr r0, [r1]
    ldr r3, =BANK_MAGIC
    cmp r0, r3
    it ne
    bxne lr
    ldrb r0, [r1, #4]
    cmp r0, #LATER_BANKS
    it hi
    bxhi lr
    b key_set
key_none:
    movs r0, #0
key_set:
    adr.w r1, file_bank
    strb r0, [r1]
    bx lr

.thumb_func
lp_cc71:                            @ in place of MIDI CC 71's VIEW_IS(5) (r0 5), the CC's value in r4, in the request task: 6..8 make
    push {r0, r4, r5, lr}           @ bank A..C live and 11 the next one, then the caller's r4 goes to 0 so it sets Stomp mode; 9 and
    subs r5, r4, #6                 @ 10 leave the value, which the caller ignores as it does 6 and up
    cmp r5, #5
    bhi cc71_view
    beq cc71_next
    cmp r5, #LATER_BANKS
    bhi cc71_view
    mov r0, r5
    bl bank_set
    b cc71_stomp
cc71_next:
.if SNAP_BANKS
    bl snapshot_mode
    cbz r0, cc71_stomp_next
    bl snap_bank_next
    b cc71_view                     @ the caller's 11 stays: it ignores 6 and up, so the mode stays Snapshot
cc71_stomp_next:
.endif
    bl bank_next
cc71_stomp:
    movs r0, #0
    str r0, [sp, #4]                @ the caller's r4, which the pop below gives back
cc71_view:
    ldr r0, [sp]
    ldr r3, =VIEW_IS
    blx r3
    add sp, #4
    pop {r4, r5, pc}

.thumb_func
lp_tick:                            @ after the footswitch tick (event, the handler's object), in the key task
    mov r0, r1
    b redo_now

redo_now:                           @ r0 the handler's object: the rings and the Home labels that redo asks for, each flag cleared before
    push {r4, lr}                   @ its refresh reads the bank; the rings wait while the tuner is open and the labels while Home is not
    mov r4, r0                      @ the view, as stock's refreshes do. After a bank change (labels flag 2) a full repaint follows the
    adr.w r0, redo                  @ layout: the badge is drawn after the top view's paint, which the layout does not ask for
    ldrb r0, [r0]
    cbz r0, tick_labels
    movs r0, #TUNER_VIEW
    ldr r3, =VIEW_IS
    blx r3
    cbnz r0, tick_labels
    adr.w r1, redo
    strb r0, [r1]
    mov r0, r4
    movs r1, #0
    ldr r3, =LED_REFRESH
    blx r3
tick_labels:
    adr.w r0, redo
    ldrb r0, [r0, #1]
    cbz r0, tick_done
    movs r0, #HOME_VIEW
    ldr r3, =VIEW_IS
    blx r3
    cbz r0, tick_done
    adr.w r1, redo
    ldrb r4, [r1, #1]
    movs r0, #0
    strb r0, [r1, #1]
    ldr r3, =HOME_GET
    blx r3
    movs r1, #0
    ldr r3, =LAYOUT
    blx r3
    cmp r4, #2
    bne tick_done
    movs r0, #1
    movs r1, #1
    ldr r3, =REDRAW
    blx r3
tick_done:
    pop {r4, pc}

.thumb_func
lp_label_node:                      @ in place of the Home label builder's 0x28dd71e4(lists, k) in its Stomp case: footswitch k's first node
    adr.w r2, label_nodes
    adr.w r3, label_synth
    b synth_node
.thumb_func
lp_touch_node:                      @ in place of the touch select's 0x28dd71e4(lists, k) (a lone touch's release): a stomp switch's touch
    ldr r2, =FS_FUNCTIONS           @ selects the block its label shows, the live bank's; other switches, and bank A, as stock
    ldrb.w r2, [r2, r1, lsl #1]
    cmp r2, #STOMP
    beq touch_stomp
    ldr r3, =0x28dd71e5
    bx r3
touch_stomp:                        @ a later bank's parameter selects nothing: the stock would open footswitch k's Controller Assign
    push {r4, lr}
    mov r4, r1
    bl lp_label_node
    cbz r0, touch_out
    adr.w r1, label_synth
    ldrb r1, [r1, r4]
    cbz r1, touch_out
    ldrb r1, [r0, #9]
    cmp r1, #1
    it ne
    movne r0, #0
touch_out:
    pop {r4, pc}
.thumb_func
lp_led_node:                        @ the same in the ring refresh's Stomp case
    adr.w r2, led_nodes
    adr.w r3, led_synth
synth_node:                         @ r0 lists, r1 k, r2 the nodes (0x38 bytes per k), r3 the per-k flags -> r0 a node: the stock's in bank A
    push {r4-r8, lr}                @ and past FS3; in bank b one for FS(5b+1+k)'s first assignment, filled as the stock assignment and
    sub sp, #0x50                   @ toggle fill theirs, or 0 for none. 0 the block's info (0x34), 0x34 its bypass, 0x35 its category;
                                    @ FIRST cc_first's buffer
    mov r4, r0
    mov r5, r1
    movs r0, #0x38
    mla r6, r0, r1, r2
    mov r7, r3
    movs r0, #0
    strb r0, [r7, r5]
    cmp r5, #3
    bhs synth_stock
    bl current_bank
    cmp r0, #0
    beq synth_stock
    movs r1, #10
    mul r0, r0, r1
    adds r0, #BANK_CC - 2 * VIRTUALS
    add r0, r5
    mov r8, r0
    add r1, sp, #FIRST
    bl cc_first
    movs r1, #1                     @ synthetic from here: the flags after read 0 (synth_flag)
    strb r1, [r7, r5]
    cmp r0, #KIND_BYPASS
    bne synth_control
    ldr.w r8, [sp, #FIRST]
    movs r0, #1                     @ a block's node
    strb r0, [r6, #9]
    str.w r8, [r6, #0xc]
    mov r0, sp
    movs r1, #0
    movs r2, #INFO_SIZE
    ldr r3, =0x28e24b79             @ cleared first, as the stock press does: the lookup can succeed without filling it
    blx r3
    ldr r3, =0x28d92a99
    blx r3
    mov r1, r8
    mov r2, sp
    ldr r3, =0x28e0fe95             @ (tone, block, &info): its model and browser entry; negative when there is none
    blx r3
    cmp r0, #0
    blt synth_none
    movs r0, #0xff
    strb r0, [sp, #0x34]
    ldr r3, =0x28d92a99
    blx r3
    mov r1, r8
    add r2, sp, #0x34
    ldr r3, =0x28e04515             @ (tone, block, &bypassed): takes the DSP-model lock itself; leaves it 0xff for no block
    blx r3
    ldrb r0, [sp, #0x34]
    clz r0, r0
    lsrs r0, r0, #5                 @ lit while on (0); unlit while bypassed or unknown
    strb r0, [r6, #0x20]
    ldr r3, =0x28d92a99
    blx r3
    mov r1, r8
    movs r2, #1
    add r3, sp, #0x35
    ldr.w r12, =0x28e0f0ed          @ (tone, block, 1, &category), as the stock toggle reads it
    blx r12
    ldrb r0, [sp, #0x35]
    ldrb r1, [r6, #0x20]
    ldr r3, =0x28db7e1d             @ (category, lit) -> its ring colour, three bytes, as the stock toggle stores it
    blx r3
    ldrh r1, [r0]
    ldrb r2, [r0, #2]
    strh.w r1, [r6, #0x21]
    strb r2, [r6, #0x23]
    add r0, sp, #0xc
    add.w r1, r6, #0x24
    movs r2, #0x11
    ldr r3, =0x28e0ee1d             @ (browser entry, name, size): its name, as the stock assignment 0x28dd8478 names a node
    blx r3
    mov r0, r6
    b synth_out
synth_control:                      @ r0 KIND_PARAMETER or KIND_SETTING, r8 the CC: a type 2 or 4 node, as the stock Controller Assign fills
    cmp r0, #KIND_SETTING           @ one on a footswitch: white, lit as toggle_slot last sent, named by the parameter or the setting
    bhi synth_none
    mov r4, r0
    cmp r0, #KIND_SETTING
    ite eq
    moveq r0, #4
    movne r0, #2
    strb r0, [r6, #9]
    ldr r0, [sp, #FIRST]
    str r0, [r6, #0xc]
    sub.w r0, r8, #BANK_CC - VIRTUALS
    bl slot_lit
    mov r1, r0
    strb r1, [r6, #0x20]
    movs r0, #0
    strb r0, [r6, #0x24]            @ no name unless the lookup gives one
    ldr r3, =0x28db7e1d             @ (0, lit) -> white, as the stock assignment and press store it
    blx r3
    ldrh r1, [r0]
    ldrb r2, [r0, #2]
    strh.w r1, [r6, #0x21]
    strb r2, [r6, #0x23]
    cmp r4, #KIND_SETTING
    beq synth_setting
    add r0, sp, #8                  @ 0x28e11338(tone, block, &parameter (0x30 bytes, name at +0x14), &5 cleared bytes, 0, 0)
    movs r1, #0
    movs r2, #0x38
    ldr r3, =0x28e24b79
    blx r3
    ldr r0, [sp, #FIRST + 4]
    str r0, [sp, #0x10]
    ldr r0, [sp, #FIRST + 8]
    str r0, [sp, #0x14]
    ldrb r0, [sp, #FIRST + 12]
    strb r0, [sp, #0x18]
    movs r0, #0
    strd r0, r0, [sp]
    ldr r3, =0x28d92a99
    blx r3
    ldr r1, [sp, #FIRST]
    add r2, sp, #0x10
    add r3, sp, #8
    ldr.w r12, =0x28e11339
    blx r12
    cmp r0, #0
    blt synth_named
    add.w r0, r6, #0x24
    add r1, sp, #0x24
    movs r2, #0x11
    ldr r3, =0x28e24c79
    blx r3
    b synth_named
synth_setting:
    ldrh.w r0, [sp, #FIRST + 4]     @ the setting's ID, the node's +0x30: 0x28d976c8(ID, name, size), as the stock assignment names a type 4
    add.w r1, r6, #0x24
    movs r2, #0x11
    ldr r3, =0x28d976c9
    blx r3
synth_named:
    mov r0, r6
    b synth_out
synth_none:
    movs r0, #0
    b synth_out
synth_stock:
    mov r0, r4
    mov r1, r5
    ldr r3, =0x28dd71e5
    blx r3
synth_out:
    add sp, #0x50
    pop {r4-r8, pc}

.thumb_func
lp_label_custom:                    @ in place of the label builder's 0x28dd7fc0(lists, k), the custom label flag: 0 for a synthetic node,
    adr.w r2, label_synth           @ which shows its own name; the Customize colour still reaches it
    ldrb r2, [r2, r1]
    cbnz r2, label_custom_none
    ldr r3, =0x28dd7fc1
    bx r3
label_custom_none:
    movs r0, #0
    bx lr

.thumb_func
lp_led_looper:                      @ in place of the ring refresh's 0x28dd7270(lists, k), 1 when footswitch k's stock first block is the
    adr.w r2, led_synth             @ looper: 0 for a synthetic node
    ldrb r2, [r2, r1]
    cbnz r2, looper_none
    ldr r3, =0x28dd7271
    bx r3
looper_none:
    movs r0, #0
    bx lr

.thumb_func
lp_led_custom:                      @ in place of the ring refresh's 0x28dd81ec(lists, k), a customised switch's colour: for a synthetic
    adr.w r2, led_synth             @ node, its lit with footswitch k's colour number, as the stock takes the first node's
    ldrb r2, [r2, r1]
    cbnz r2, custom_synth
    ldr r3, =0x28dd81ed
    bx r3
custom_synth:
    push {r4-r6, lr}
    mov r4, r0
    mov r5, r1
    adds r0, r4, #4
    ldr r3, =0x28e24c01             @ the lists' lock, as the stock takes it around the number
    blx r3
    add.w r3, r4, r5, lsl #5
    ldrb r6, [r3, #0x3c]
    adds r0, r4, #4
    ldr r3, =0x28e24bb1
    blx r3
    adr.w r0, led_nodes
    movs r1, #0x38
    mla r0, r1, r5, r0
    ldrb r1, [r0, #0x20]
    subs r6, #1
    cmp r6, #9
    bhi custom_none
    adr.w r2, custom_colours
    add.w r2, r2, r6, lsl #3
    cmp r1, #0
    ite ne
    ldrne r0, [r2]
    ldreq r0, [r2, #4]
    pop {r4-r6, pc}
custom_none:
    movs r0, #0
    pop {r4-r6, pc}

.thumb_func
lp_top_paint:                       @ after the top view's paint (framebuffer, view): the bank badge; once it is no longer wanted, the
    push {r4, lr}                   @ last one is filled black, as a repaint erases only dirty widgets
    mov r4, r0
    bl lp_badge
    adr.w r1, bank
    ldrb r2, [r1, #1]               @ a badge the paint before drew
    strb r0, [r1, #1]
    cbz r2, top_paint_out
    cbnz r0, top_paint_out
    movs r1, #BADGE_SIZE            @ r0 0: black
    bl badge_fill
top_paint_out:
    pop {r4, pc}

.thumb_func
lp_badge:                           @ r0 the framebuffer -> r0 1 when it drew the bank badge: in a preset using bank B or C, with a stomp
    push {r4-r6, lr}                @ footswitch among FS1..FS3 (Stomp and Scroll modes), the live bank's letter in a white square beside
    sub sp, #24                     @ the preset number, on black (lp_top_paint; Footswitch View's screen too). 0..19 the calls' stack
    mov r4, r0                      @ arguments, 20 the letter
    movs r6, #0
    bl used_banks
    cmp r0, #0
    beq top_paint_done
    ldr r3, =FS_FUNCTIONS
    movs r5, #0
top_paint_mode:
    ldrb.w r0, [r3, r5, lsl #1]
    cmp r0, #STOMP
    beq top_paint_draw
    adds r5, #1
    cmp r5, #3
    blo top_paint_mode
    b top_paint_done
top_paint_draw:
    bl current_bank
    adds r0, #'A'
    strh r0, [sp, #20]              @ with its NUL: the renderer draws to the NUL
    movs r0, #0
    mov r1, #BADGE_SIZE
    bl badge_fill                   @ black, the whole square
    movs r5, #0
top_paint_lines:                    @ the outline: bottom, top, left, right
    adr r3, badge_lines
    add.w r3, r3, r5, lsl #2
    ldrb r1, [r3]
    ldrb r2, [r3, #1]
    ldrb r12, [r3, #2]
    ldrb r3, [r3, #3]
    str r3, [sp]
    mvn r3, #0xff000000
    str r3, [sp, #4]
    movs r3, #0
    str r3, [sp, #8]
    mov r0, r4
    add.w r1, r1, #BADGE_X
    add.w r2, r2, #BADGE_Y
    mov r3, r12
    ldr r12, =FILL
    blx r12
    adds r5, #1
    cmp r5, #4
    blo top_paint_lines
    movs r0, #BADGE_Y + BADGE_INK
    str r0, [sp]
    movs r0, #BADGE_FONT
    str r0, [sp, #4]
    mvn r0, #0xff000000             @ white
    str r0, [sp, #8]
    movs r0, #1                     @ anchor 1: x the centre, y the bottom; mode 1: the glyphs' pixels only
    str r0, [sp, #12]
    str r0, [sp, #16]
    mov r0, r4
    add r1, sp, #20
    movs r2, #1
    movs r3, #BADGE_X + BADGE_SIZE / 2
    ldr r12, =TEXT
    blx r12
    movs r6, #1
top_paint_done:
    mov r0, r6
    add sp, #24
    pop {r4-r6, pc}

badge_fill:                         @ r0 a colour, r1 the size: a square of it at the badge (r4 the framebuffer)
    push {lr}
    sub sp, #12
    str r1, [sp]
    str r0, [sp, #4]
    movs r0, #0
    str r0, [sp, #8]                @ anchor 0: x, y the bottom left corner
    mov r0, r4
    movs r3, r1
    mov r1, #BADGE_X
    movs r2, #BADGE_Y
    ldr r12, =FILL
    blx r12
    add sp, #12
    pop {pc}

.balign 4
badge_lines:                        @ x, y (from the badge's corner), width, height of each side of the outline
    .byte 0, 0, BADGE_SIZE, BADGE_LINE
    .byte 0, BADGE_SIZE - BADGE_LINE, BADGE_SIZE, BADGE_LINE
    .byte 0, 0, BADGE_LINE, BADGE_SIZE
    .byte BADGE_SIZE - BADGE_LINE, 0, BADGE_LINE, BADGE_SIZE

.thumb_func
lp_view_cc:                         @ r0 a VFS position 0..4 -> r0 the MIDI CC of the live bank's VFS there, for Footswitch View's top row:
    push {r4, lr}                   @ CC 20 + r0 in bank A, VFS(5b+1+r0)'s in bank b (slot 10b + r0)
    mov r4, r0
    bl current_bank
    cbz r0, view_cc_a
    movs r1, #10
    mul r0, r0, r1
    add r0, r4
    adds r0, #BANK_CC - VIRTUALS
    pop {r4, pc}
view_cc_a:
    adds r0, r4, #VIRTUAL_CC
    pop {r4, pc}

.thumb_func
lp_cc_text:                         @ after the itoa that puts a CC's digits after "CC" (r0 the CC, r1 the digits, at buffer + 2): CC 20..24
    push {r4, r5, lr}               @ read VFS1..VFS5, and the CCs of banks B..C FS6..FS15 and VFS6..VFS15
    subs r4, r1, #2                 @ where "CC" starts; the longest text, VFS15, is shorter than CC127
    subs r5, r0, #VIRTUAL_CC
    cmp r5, #VIRTUALS - 1
    bhi cc_text_bank
    adds r1, r5, #1
    b cc_text_vfs
cc_text_bank:
    subs r5, r0, #BANK_CC
    bmi cc_text_out
    movs r1, #10
    cmp r5, #LATER_BANKS * 10
    bhs cc_text_out
    udiv r2, r5, r1                 @ bank b - 1
    mls r3, r2, r1, r5              @ its CC 0..9: FS(5b+1..5b+5), then VFS(5b+1..5b+5)
    adds r2, #1
    add.w r2, r2, r2, lsl #2
    adds r1, r2, r3
    cmp r3, #VIRTUALS
    bhs cc_text_bank_vfs
    adds r1, #1
    movs r0, #'F'
    strb r0, [r4]
    movs r0, #'S'
    strb r0, [r4, #1]
    adds r4, #2
    b cc_text_number
cc_text_bank_vfs:
    subs r1, #VIRTUALS - 1
cc_text_vfs:
    movs r0, #'V'
    strb r0, [r4]
    movs r0, #'F'
    strb r0, [r4, #1]
    movs r0, #'S'
    strb r0, [r4, #2]
    adds r4, #3
cc_text_number:                     @ r1 1..25 at r4, then its end
    cmp r1, #10
    blo cc_text_ones
    movs r2, #10
    udiv r0, r1, r2
    mls r1, r0, r2, r1
    adds r0, #'0'
    strb r0, [r4], #1
cc_text_ones:
    adds r1, #'0'
    strb r1, [r4]
    movs r0, #0
    strb r0, [r4, #1]
cc_text_out:
    pop {r4, r5, pc}

.thumb_func
lp_label_redraw:                    @ in place of Bypass Assign's redraw call of the knob label setter: its MIDI In node is in r5
    mov r2, r5
    b lp_label
.thumb_func
lp_label_refresh:                   @ the same in the knob refresh, whose node is in r4
    mov r2, r4
.thumb_func
lp_label:                           @ r0 the knob, r1 "MIDI In", r2 the MIDI In node or 0 (Off): the virtual footswitches read "FootswIn"
    cbz r2, label_out
    push {r0, r1, r4, lr}
    ldr r4, [r2, #0x14]
    subs r3, r4, #VIRTUAL_CC
    cmp r3, #VIRTUALS - 1
    bls label_virtual
    subs r4, #BANK_CC
    bmi label_keep
    cmp r4, #LATER_BANKS * 10
    bhs label_keep
label_virtual:
    adr.w r1, footsw_in
    str r1, [sp, #4]
label_keep:
    pop.w {r0, r1, r4, lr}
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
latched:                            @ per virtual slot 0..24 (toggle_slot): 1 when the last value sent turned its blocks on
    .space 28
lit_synced:                         @ per virtual slot 5..24: lit_gen when slot_lit last read its snapshot's record
    .space 28
lit_gen:                            @ moved on by each snapshot select and preset load
    .byte 1
.balign 4
custom_colours:                     @ 0x28dd81ec's ring colours for colour numbers 1..10, lit then unlit
    .word 0xceff6b, 0x0c1007, 0x0300ff, 0x02000c, 0x002dff, 0x000410, 0x00afd0, 0x000608, 0x00ff84, 0x000c08
    .word 0x00ff06, 0x000901, 0x80ff00, 0x060d00, 0xff3200, 0x0d0400, 0xff0032, 0x0b0003, 0x2800ff, 0x07000b
exiting:                            @ per footswitch 0..4: its press left Global EQ
    .space 8
press_bank:                         @ per footswitch 0..4: the bank its last press acted in, which a momentary release follows
    .space 8
label_synth:                        @ per footswitch 0..2: lp_label_node gave a synthetic node (lp_touch_node, lp_label_custom)
    .space 8
led_synth:                          @ the same for lp_led_node and the ring refresh (lp_led_looper, lp_led_custom)
    .space 8
label_nodes:                        @ FS1..FS3's synthetic nodes for the label builder, 0x38 bytes each, as the stock's
    .space 3 * 0x38
led_nodes:                          @ and for the ring refresh, which more than one task runs
    .space 3 * 0x38
redo:                               @ the rings, the Home labels (2: and a full repaint, after a bank change): redo_now does them; each
                                    @ only stored whole
    .byte 0, 0
bank:                               @ the live Stomp bank, 0 A .. 2 C, as current_bank reads it; then 1 while
    .byte 0, 0                      @ lp_top_paint's last paint drew the bank badge
file_bank:                          @ the bank the file being read was saved in (lp_key_found), until lp_loaded takes it; 3 spare bytes
    .byte 0, 0, 0, 0
bank_key:                           @ key BANK_KEY: a positive fixint, then bin8 of 5 bytes, "HXSB" and the bank (lp_key_write)
    .byte BANK_KEY, 0xc4, 5, 'H', 'X', 'S', 'B', 0
no_function:                        @ lp_functions' function for FS4/FS5 on FlexBnk>
    .byte 0
.balign 4
midi_presses:                       @ per virtual slot 0..24: presses from MIDI that the UI task has yet to run
    .space (MIDI_SLOTS + 3) & ~3
midi_item:                          @ the UI task's work item: next, previous (0 while not queued), function
    .space 12

.include "hold_blink.inc"
.include "hold_time.inc"

HXTRA_SETTING_GET

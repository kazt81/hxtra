@ looper_mode.s - the looper mode: in Stomp mode, a press on the footswitch of a 6 Switch Looper (preset model 152/153), or a hold of
@ a footswitch whose Hold is Looper (src/m4/long_press.s), turns the mode on, and FS1..FS3 then run the looper: FS1 records and
@ overdubs, FS2 plays and stops, FS3 undoes, and a 1 s hold of FS3 leaves the mode. A Footswitch Mode change, the tuner, a preset
@ without a 6 Switch Looper and the entering switch again leave it too. Nothing goes to the looper at entry or exit.
@ The router (lm_*) takes the footswitch events long_press.s's lp_event hands it, enters and leaves the mode and times the holds;
@ the engine (lmc_*) turns a press, a release or a hold into the stock looper verbs on the looper object, as the action table of
@ the class the looper was in at the press says, and only when nothing changed the looper since (the guards).
@ The display (lm_relabel, lm_label, lm_rings) gives FS1..FS3 the mode's Home labels and rings while it is on, and the stock ones
@ after it, also while a take or an overdub goes on; the beat of a TAP ring stops in the mode and starts again after it.
@ A 6 Switch Looper's ring is lit while its loop runs, as its stock label is, and no snapshot select turns it on or off. A preset
@ change in the mode to another preset with one turns it on, as entry does.
@ tools/features/looper_mode.py sends the stomp walk's Shuffling Looper test to lm_walk_test, the footswitch tick's listener to
@ lm_tick after the stock one, the LED refresh's looper test to lm_led_looper, the label builder's end to lm_label, the LED
@ refresh's end to lm_led_after, the footswitch handler's call after a preset load to lm_loaded, snapshot select's on/off of a
@ block to lm_select (or blocks_off.s asks lm_select_skips), the beat loop's test to lm_beat_gate, and the TAP ring's set-up and
@ the beat's start to lm_tap_led and lm_beat_on.
.syntax unified
.thumb
.equ PRESS, 1
.equ RELEASE, 2
.equ CLICK, 3                       @ a release before a hold, posted after the release
.equ HOLD, 5                        @ posted once, 1 s into a press
.equ FS3, 2
.equ SWITCHES, 5                    @ footswitches 1..5
.equ MODE_SWITCHES, 3               @ FS1..FS3 run the looper in the mode
.equ PRESSED, 0x78                  @ the handler's object: footswitch k pressed at +0x78 + k
.equ TOUCHED, 0x7d                  @ the handler's object: footswitch k touched at +0x7d + k
.equ TAP_TOUCHED, 0x70              @ the handler's object: set by a touch of the TAP footswitch
.equ SIX_SWITCH_LOOPER, 152         @ the 6 Switch Looper's preset IDs, 152 (mono) and 153 (stereo)
.equ INFO_SIZE, 0x34                @ a block's info, as the stock press clears it; preset model ID at +1
.equ FS_MODE, 21                    @ Footswitch Mode: 0 Stomp, 1 Scroll, 2 Preset, 3 Snapshot
.equ STOMP_MODE, 0
.equ TUNER_VIEW, 5                  @ gTunerViewID
.equ LOOPER, 0x28d9609d             @ () -> the looper object
.equ US, 0x28da6459                 @ () -> a microsecond clock, which wraps
.equ GET_VALUE, 0x28e1f845          @ (ID, out) -> r0 < 0 when the ID has no value; the value at out + 4
.equ VIEW_IS, 0x28d96135            @ (view) -> 1 when it is the current view
.equ HANDLER_OBJECT, 0x28d96115     @ () -> the footswitch handler's object
.equ TONE, 0x28d92a99               @ () -> the tone
.equ BLOCK_INFO, 0x28e0fe95         @ (tone, block, info) -> r0 < 0 when it finds none
.equ GET_BYPASS, 0x28e04515         @ (tone, block, &bypassed): leaves it alone when the DSP is not ready
.equ BLOCK_COLOUR, 0x28e0f0ed       @ (tone, block, 1, &colour)
.equ RING_RGB, 0x28db7e1d           @ (colour, lit) -> its RGB, a halfword and a byte, as a bypass node keeps them at +0x21
.equ SET_BYPASS, 0x28e0f885         @ (tone, block, bypassed, source)
.equ PRESET_LOOPER, 0x28e04495      @ (tone, &ref, info) -> r0 < 0 while the DSP or the model is not ready; takes the model lock
.equ REFRESH, 0x28dd0b3d            @ (object, 1): the footswitch LEDs
.equ LISTS, 0x28d96085              @ () -> the bypass assignment lists; footswitch k's head at +0x20 (k + 1)
.equ WIDGET_LOCK, 0x28e24971        @ as the stock press walks the lists under it (0x28dd10e8); recursive
.equ WIDGET_UNLOCK, 0x28e24ae9
.equ MEMSET, 0x28e24b79             @ (at, byte, n)
.equ SLEEP, 0x28e24c59              @ (microseconds)
.equ IS_SHUFFLING_LOOPER, 0x28de779d    @ (preset ID) -> 1 for the Shuffling Looper
.equ LED_LOOPER, 0x28dd7271         @ (lists, k) -> 1 when footswitch k's first node is the preset's looper
.equ FS_FUNCTIONS, 0x28dd24dd       @ (object, Footswitch Mode): the footswitch functions of that mode
.equ DSP, 0x2843ebb0                @ +8: 2 when the DSP is ready
.equ EVENT_GATE, 0x281f71f4         @ the listener post drops key events while it is set
.equ REC, 0x28de77b9                @ the looper verbs: (looper), as the 1 Switch Looper's footswitch calls them
.equ OVERDUB, 0x28de7b25            @ overdub on or off; from recording it closes the take into overdub
.equ PLAY, 0x28de7c35
.equ STOP, 0x28de7cf1
.equ PLAY_ONCE, 0x28de7da1
.equ UNDO, 0x28de7e45
.equ SPEED, 0x28de7f15              @ half speed on or off
.equ STATE, 0x56                    @ the looper: 0 stopped, 1 playing, 2 recording, 3 overdubbing, 5 play once, 6 overdub in it
.equ LOOP, 0x60                     @ a loop is recorded
.equ HALF, 0x61                     @ half speed
.equ UNDOING, 0x63                  @ an undo is under way
.equ UNDOABLE, 0x64                 @ a layer to undo
.equ SECOND, 0x68                   @ cleared with the loop, as the stock clear does (0x28d92522)
.equ DEFERRED, 0x6c                 @ the countdown of a deferred overdub, which the looper's tick posts at 0
.equ REDO, 0x6d                     @ 1: the next undo undoes, 0: it redoes
.equ MODEL, 0x7a                    @ halfword: the preset looper's model ID
.equ SIX_COLOUR, 8                  @ green for a 6 Switch Looper's ring (0x28db7e1c), not the lists' handler's white 0x17
.equ HOME, 0x28d960f5               @ () -> the Home view
.equ HOME_VIEW, 0                   @ VIEW_IS's Home
.equ LABELS, 0x28dc853d             @ (home): FS1..FS3's labels built again (0x28dc7e80 for each) under the widget lock, as the Home
.equ MODE_LAYOUT, 0x28dc87cd        @ relayout does in Stomp and Scroll mode; (home, 0) is its layout in the other modes
.equ REPAINT, 0x28db8509            @ (0, 1): the repaint request the relayout makes after the labels
.equ LABEL_X, 0x28e3ab94            @ the x of FS1..FS3's labels, words
.equ LINE1, 0x64                    @ the Home view: footswitch k's label lines and number at +0x30k, its images at +0x24k
.equ LINE2, 0xf4
.equ NUMBER, 0x1ec
.equ ICON, 0x3f4                    @ the image the label layout shows; it hides the other five
.equ LINE1_Y, 0x6e                  @ y counts up from the bottom: line 1 over line 2
.equ LINE2_Y, 0x56
.equ SET_POS, 0x28e24a69            @ (widget, x, y)
.equ SET_COLOUR, 0x28e24a29         @ (widget, 0xRRGGBB)
.equ SET_TEXT, 0x28e24bc1           @ (widget, text, length)
.equ SET_VISIBLE, 0x28e24bc9        @ (widget, visible)
.equ SET_IMAGE, 0x28e24c19          @ (image, index)
.equ IMAGE_VISIBLE, 0x28e24a99      @ (image, visible)
.equ STRLEN, 0x28daad1d
.equ BRIGHTNESS, 25                 @ LED Ring Brightness: 0 leaves an unlit ring dark
.equ RING_COLOUR, 0x28db81fd        @ (ring, 0x00BBGGRR): sent at once only to a ring in mode 1
.equ RING_MODE, 0x28db8261          @ (ring, mode): 0 dark, 1 lit in its colour, 2 blinking
.equ RING_PERIOD, 0x28db8139        @ (ring, period in ms) of a blinking ring
.equ BLINK_MS, 333                  @ the HX Stomp XL's blink of its looper footswitch in overdub
.equ SLOW_MS, 1000                  @ FS2's slow blink while the loop plays, apart from overdub's lit FS2
.equ LED_SEND_VALUE, 0x281c90a4     @ the LED send's literal, which its second instruction loads into r3
.equ LED_SEND_REST, 0x28d98f79      @ the LED send after its first two instructions
.equ RING_TX, 0x281ced64           @ the ring messages' I2C buffer: 80 bytes, 8 a message; one that does not fit is dropped
.equ RING_TX_FREE, 0x28db9a59       @ (buffer) -> its free bytes
.equ RING_ROOM, 32                  @ a ring's colour, period and mode, and one message from another writer
.equ ROOM_TRIES, 10                 @ reads of the free bytes, ROOM_US apart, before the footswitch tick is left to write the rings
.equ ROOM_US, 1000
.equ BEAT_TEST, 0x28d96839          @ () -> the byte the beat loop tests at 0x28d9be2c: 0 turns nothing
.equ THIS_PASS, 0x281cd070          @ the beat loop: the clock at this pass, then at the last turn
.equ LAST_TURN, 0x281cd074

@ lm_data
.equ ON, 0                          @ 1 in the mode
.equ REQ, 1                         @ 0, or footswitch k + 1 that asked for the mode
.equ OWN, 2                         @ per footswitch 0..4: its press, as the mode took it (FREE, DOWN, ENTERING, CLICKWAIT and flags)
.equ LEFT, 7                        @ 1 after an exit by the FS3 hold, for 2 s: FS3's holds are taken
.equ REQ_BLOCK, 8                   @ the 6 Switch Looper's block from the walk; 0 for Hold = Looper
.equ T_PRESS, 12                    @ per footswitch 0..2: when the mode took its press
.equ T_LEFT, 24                     @ when the mode ended
.equ T_LAST, 28                     @ when the mode took the last press of FS1..FS3
.equ MODE_AT_ENTRY, 32
.equ LAST_K, 33                     @ the footswitch of T_LAST
.equ MISSING, 34                    @ 1 while the DSP is ready and the preset's looper is no 6 Switch Looper
.equ EXIT_REASON, 35
.equ T_MISS, 36                     @ when MISSING was set
.equ T_REQ, 40                      @ when REQ was set
.equ PREV_S, 44                     @ the looper's state and LOOP as the engine last saw them
.equ PREV_LOOP, 45
.equ UNDO_ST, 46                    @ 0 no undo under way, 1 one for less than 3 s, 2 one for longer
.equ ENTRY_K, 49                    @ the footswitch that entered
.equ CLS, 50                        @ per footswitch 0..2: the class at its press
.equ IGN, 53                        @ per footswitch 0..2: a guard ignored its press
.equ PLAYED, 56                     @ FS2's press started playback
.equ SEQ, 57                        @ counts the engine's verbs and every other change of the state or LOOP
.equ SEQ_K, 58                      @ per footswitch 0..2: SEQ right after its press's action
.equ ONCE_ARMED, 61                 @ T_ONCE_END holds
.equ LOADED, 62                     @ a preset change loaded in the mode: the tick turns its 6 Switch Looper on
.equ GATE_SEEN, 63                  @ EVENT_GATE at the last tick
.equ T_REC, 64                      @ when the take started
.equ T_ONCE_END, 68                 @ when play once ended by itself
.equ T_UNDO, 72                     @ when the undo started
.equ LAST_KEY, 76                   @ the labels: the display key last laid out; 0xffffffff for none
.equ RING_KEY, 80                   @ the rings: the ring key last written; 0xff for none
.equ RESEND, 81                     @ the rings: write them again at the next tick
.equ RESEND_NEXT, 2                 @ RESEND's value when the rings found no room in the I2C buffer: not again in this tick
.equ BEAT_SEEN, 82                  @ the rings: ON as the beat task last saw it
.equ RUN_SEEN, 83                   @ 1 while a 6 Switch Looper's loop ran at the last tick that saw one; 0 at boot
.equ T_LOADED, 84                   @ when LOADED was set
.equ DATA_SIZE, 88

.equ FREE, 0                        @ OWN: the press is not the mode's
.equ DOWN, 1                        @ the mode took the press
.equ ENTERING, 2                    @ the press that entered
.equ CLICKWAIT, 3                   @ released; its click is still to come
.equ STATE_MASK, 3
.equ HELD1, 0x20                    @ its 1 s hold came
.equ MUTED, 0x40                    @ EVENT_GATE was set while it was down: its release may be lost
.equ FIRED2, 0x80                   @ its 2 s hold fired

.equ BY_FS3, 1                      @ EXIT_REASON
.equ BY_MODE, 2
.equ BY_TUNER, 3
.equ NO_SIX, 4
.equ SAME_SWITCH, 5

.equ C_E, 0                         @ the classes: empty, recording, playing, overdubbing, stopped with a loop, play once, overdub
.equ C_R, 1                         @ in play once, and any other state
.equ C_P, 2
.equ C_O, 3
.equ C_S, 4
.equ C_Q, 5
.equ C_QO, 6
.equ C_X, 7
.equ CLASSES, 8

.equ A_REC, 1                       @ the actions of the tables
.equ A_OVERDUB, 2
.equ A_PLAY, 3                      @ Play, and PLAYED
.equ A_STOP, 4
.equ A_PLAY_ONCE, 5
.equ A_UNDO_IF, 6                   @ Undo when there is a layer to undo
.equ A_UNDO, 7
.equ A_SPEED, 8
.equ A_DISCARD, 9                   @ Stop, then the loop cleared as the stock clear does: the take is dropped unheard
.equ A_QO_UNDO, 10                  @ overdub off, 5 ms, Undo: as the stock Undo from overdubbing does

.equ CROSS_US, 50000                @ a press of another footswitch within this is ignored
.equ TAKE_US, 250000                @ FS2 and FS3 do nothing this early in a take
.equ ONCE_US, 300000                @ FS1 does not record over a loop whose play once ended this recently
.equ DISCARD_US, 500000             @ FS3 drops a take only when released within this
.equ GAP_US, 5000
.equ MISSING_US, 500000
.equ REQ_US, 500000                 @ Hold = Looper waits this long for the preset's looper
.equ LOADED_US, 500000              @ after a preset change the tick asks this long for its looper
.equ HOLD2_US, 2000000
.equ LEFT_US, 2000000
.equ UNDO_US, 3000000

.equ TX_REC, 1                      @ the label texts, by their record in texts
.equ TX_DUB, 2
.equ TX_DUB_OFF, 3
.equ TX_NEW_REC, 4
.equ TX_PLAY, 5
.equ TX_STOP, 6
.equ TX_DISCARD, 7
.equ TX_ONCE, 8
.equ TX_EXIT, 9
.equ TX_TO_HALF, 10                 @ then TX_TO_FULL: the speed a 2 s hold gives
.equ TX_FULL_SPEED, 12              @ then TX_HALF_SPEED: the speed it plays at
.equ TX_UNDO, 14                    @ white, then grey
.equ TX_REDO, 16                    @ white, then grey
.equ S_TOGGLE, 0x20                 @ TX_TO_HALF or TX_TO_FULL by the speed
.equ S_STATUS, 0x21                 @ TX_FULL_SPEED or TX_HALF_SPEED by the speed
.equ S_UNDO, 0x22                   @ TX_UNDO or TX_REDO, grey without a layer to undo or while an undo is under way
.equ RED, 0xff0000                  @ the label colours, 0xRRGGBB: red as the TAP label's, orange and green as the Reverb and Delay
.equ ORANGE, 0xff5a18               @ categories' labels (0x28e2815c)
.equ GREEN, 0x43ff40
.equ WHITE, 0xffffff
.equ YELLOW, 0xffd200
.equ GREY, 0x808080

.equ LK_RED, 0                      @ the looks of a footswitch: its icon and its ring, by looks
.equ LK_ORANGE, 1
.equ LK_RED_OFF, 2
.equ LK_ORANGE_OFF, 3
.equ LK_WHITE_OFF, 4
.equ LK_GREEN, 5
.equ LK_GREEN_OFF, 6
.equ LK_WHITE, 7
.equ LK_GREEN_SLOW, 8
.equ LK_UNDO, 9                     @ LK_WHITE while an undo is under way for less than 3 s, else LK_WHITE_OFF
.equ DIM, 0                         @ a look's ring: its colour's dim word, dark with LED Ring Brightness 0
.equ LIT, 1
.equ BLINK, 2
.equ BLINK_SLOW, 3
.equ RC_WHITE, 0                    @ a look's ring colour, by ring_words
.equ RC_RED, 1
.equ RC_ORANGE, 2
.equ RC_GREEN, 3

@ The router: on the key task under the listener lock.

.thumb_func
lm_event:                           @ r0 event {1, code, -, -, type}, r1 the handler's object, r2 footswitch 0..4 -> r0 1 when taken
    push {r4-r8, lr}
    adr.w r4, lm_data
    mov r6, r2
    ldr r7, [r0, #4]
    bl now
    mov r8, r0
    ldrb r0, [r4, #ON]
    cmp r0, #0
    beq ev_off
    mov r0, r8
    bl lmc_tick
    mov r0, r8
    movs r1, #0
    bl exit_test
    cmp r0, #0
    beq ev_on
    bl lm_exit
    b ev_off
ev_on:
    cmp r6, #MODE_SWITCHES
    bhs ev_on_fs45
    adds r5, r4, r6
    ldrb r0, [r5, #OWN]
    and r1, r0, #STATE_MASK
    cmp r7, #PRESS
    beq on_press
    cmp r7, #RELEASE
    beq on_release
    cmp r7, #CLICK
    beq on_click
    cmp r7, #HOLD
    beq on_hold
    cmp r1, #DOWN
    beq ev_take
    cmp r1, #CLICKWAIT
    beq ev_take
    b ev_on_pass
on_press:                           @ any press: a fresh one (a lost release leaves its press down)
    movs r0, #DOWN
    strb r0, [r5, #OWN]
    add.w r0, r4, r6, lsl #2
    str.w r8, [r0, #T_PRESS]
    mov r0, r6
    mov r1, r8
    bl lmc_press
    str.w r8, [r4, #T_LAST]
    strb r6, [r4, #LAST_K]
    b ev_take
on_release:
    cmp r1, #CLICKWAIT
    beq ev_take
    cmp r1, #DOWN
    bne ev_on_pass                  @ a press from before the entry, or the entering one, whose pressed byte the stock release clears
    tst r0, #MUTED | FIRED2
    bne released
    add.w r2, r4, r6, lsl #2
    ldr r2, [r2, #T_PRESS]
    sub.w r2, r8, r2
    mov r0, r6
    mov r1, r8
    bl lmc_release
released:
    movs r0, #CLICKWAIT
    strb r0, [r5, #OWN]
    b ev_take
on_click:
    cmp r1, #FREE
    beq ev_on_pass
    movs r2, #FREE
    strb r2, [r5, #OWN]
    cmp r1, #ENTERING
    beq ev_on_pass
    b ev_take
on_hold:
    cmp r1, #DOWN
    bne on_hold_other
    orr r0, r0, #HELD1
    strb r0, [r5, #OWN]
    tst r0, #MUTED
    bne ev_take
    cmp r6, #FS3
    bne on_hold_engine
    movs r0, #BY_FS3                @ the router's: whatever the guards said of the press
    bl lm_exit
    b ev_take
on_hold_engine:
    mov r0, r6
    bl lmc_hold1
    b ev_take
on_hold_other:
    cmp r1, #FREE                   @ CLICKWAIT and ENTERING take it: the entering press never leaves or runs a hold action
    beq ev_on_pass
ev_take:
    bl relabel
    movs r0, #1
    b ev_out
ev_on_pass:
    bl relabel
ev_pass:
    movs r0, #0
    b ev_out
ev_on_fs45:                         @ FS4 and FS5 pass; a press of theirs in the mode is never the entering one, so its hold passes
    cmp r7, #PRESS                  @ after an exit too
    bne ev_pass
    adds r5, r4, r6
    movs r0, #FREE
    strb r0, [r5, #OWN]
    b ev_pass
ev_off:                             @ the mode is off: the rest of each press it took is taken
    adds r5, r4, r6
    ldrb r0, [r5, #OWN]
    and r1, r0, #STATE_MASK
    cmp r1, #ENTERING
    beq off_entering
    cmp r1, #FREE
    beq off_free
    cmp r7, #PRESS
    beq off_reset
    cmp r7, #RELEASE
    beq off_release
    cmp r7, #CLICK
    bne ev_took
    movs r0, #FREE
    strb r0, [r5, #OWN]
    b ev_took
off_release:
    movs r0, #CLICKWAIT
    strb r0, [r5, #OWN]
    b ev_took
off_entering:
    cmp r7, #HOLD
    beq ev_took
    cmp r7, #PRESS
    beq off_reset
    cmp r7, #CLICK
    bne ev_pass
off_reset:
    movs r0, #FREE
    strb r0, [r5, #OWN]
    b ev_pass
off_free:                           @ FS3's holds for 2 s after an exit by its hold, so no tuner opens from TAP
    cmp r7, #HOLD
    bne ev_pass
    cmp r6, #FS3
    bne ev_pass
    ldrb r0, [r4, #LEFT]
    cmp r0, #0
    beq ev_pass
    ldr r0, [r4, #T_LEFT]
    sub.w r0, r8, r0
    ldr r1, =LEFT_US
    cmp r0, r1
    bhs ev_pass
ev_took:
    movs r0, #1
ev_out:
    pop {r4-r8, pc}

.thumb_func
lm_touch:                           @ r0 footswitch 0..2, r1 the touch event -> r0 1 in the mode: no "Assign block to FS?", no touched flag
    adr.w r0, lm_data
    ldrb r0, [r0, #ON]
    bx lr

.thumb_func
lm_hold:                            @ r0 footswitch 0..4, r1 the handler's object: Hold = Looper asks for the mode
    push {r4, lr}
    adr.w r4, lm_data
    adds r0, #1
    strb r0, [r4, #REQ]
    movs r0, #0
    str r0, [r4, #REQ_BLOCK]
    bl now
    str r0, [r4, #T_REQ]
    pop {r4, pc}

.thumb_func
lm_has_six:                         @ -> r0 1 when the DSP is ready and the preset's looper is a 6 Switch Looper; takes no lock
    push {r3, lr}
    ldr r3, =LOOPER
    blx r3
    pop {r3, lr}
    b six_ready

.thumb_func
lm_settle:                          @ r0 the handler's object: the entry an event or the walk asked for
    push {r4, r5, r6, lr}
    adr.w r4, lm_data
    ldrb r5, [r4, #REQ]
    cbz r5, settle_out
    movs r1, #0
    strb r1, [r4, #REQ]
    subs r1, r5, #1
    ldr r2, [r4, #REQ_BLOCK]
    bl lm_enter
    cbz r0, settle_out
    strb r5, [r4, #REQ]             @ the preset's looper is not known yet: the tick asks again
settle_out:
    pop {r4, r5, r6, pc}

.thumb_func
lm_walk_test:                       @ in place of the walk's 0x28de779c(r0 preset ID): r4 the node, r9 the object, k at [sp, #0xf]
    subs.w r1, r0, #SIX_SWITCH_LOOPER
    cmp r1, #1
    bhi walk_stock
    ldrb.w r1, [sp, #0xf]
    add.w r2, r9, r1
    ldrb.w r2, [r2, #PRESSED]
    cbz r2, walk_out                @ a momentary footswitch's release walks too, unpressed
    push {r4, r5, r6, lr}
    ldr r5, [r4, #0xc]
    adr.w r4, lm_data
    adds r1, #1
    strb r1, [r4, #REQ]
    str r5, [r4, #REQ_BLOCK]
    bl now
    str r0, [r4, #T_REQ]
    pop {r4, r5, r6, lr}
walk_out:
    movs r0, #0                     @ no Shuffling Looper: the walk goes on as for any other press of a 6 Switch Looper
    bx lr
walk_stock:
    ldr.w r12, =IS_SHUFFLING_LOOPER
    bx r12

lm_enter:                           @ r0 the handler's object, r1 footswitch 0..4, r2 the block or 0 -> r0 1 to ask again at the tick
    push {r4-r8, lr}
    sub sp, #INFO_SIZE + 12         @ the info, the ref at +INFO_SIZE, the bypass byte at +INFO_SIZE + 4
    adr.w r4, lm_data
    mov r5, r0
    mov r6, r1
    mov r7, r2
    ldrb r0, [r4, #ON]
    cmp r0, #0
    beq enter_off
    movs r0, #SAME_SWITCH
    bl lm_exit
    b enter_drop
enter_off:
    bl fs_mode
    cmp r0, #STOMP_MODE
    bne enter_drop
    bl tuner_shown
    cmp r0, #0
    bne enter_drop
    cmp r7, #0
    beq enter_hold
    mov r0, sp
    movs r1, #0
    movs r2, #INFO_SIZE
    ldr r3, =MEMSET
    blx r3
    ldr r3, =TONE
    blx r3
    mov r1, r7
    mov r2, sp
    ldr r3, =BLOCK_INFO
    blx r3
    cmp r0, #0
    blt enter_drop
    ldrh.w r0, [sp, #1]
    subs r0, #SIX_SWITCH_LOOPER
    cmp r0, #1
    bhi enter_drop
    b enter_block
enter_hold:
    add r0, sp, #INFO_SIZE
    bl lm_confirm
    cmp r0, #0
    bgt enter_found
    beq enter_drop
    bl now
    ldr r1, [r4, #T_REQ]
    subs r0, r0, r1
    ldr r1, =REQ_US
    cmp r0, r1
    ite lo
    movlo r0, #1
    movhs r0, #0
    b enter_out
enter_found:
    ldr r7, [sp, #INFO_SIZE]
enter_block:
    movs r0, #0xff
    strb r0, [sp, #INFO_SIZE + 4]
    ldr r3, =TONE
    blx r3
    mov r1, r7
    add r2, sp, #INFO_SIZE + 4
    ldr r3, =GET_BYPASS
    blx r3
    ldrb r0, [sp, #INFO_SIZE + 4]
    cmp r0, #1
    bne enter_on
    mov r0, r5
    mov r1, r7
    bl lm_turn_on
enter_on:
    movs r0, #1
    strb r0, [r4, #ON]
    movs r0, #0
    strb r0, [r4, #MODE_AT_ENTRY]
    strb r0, [r4, #LEFT]
    strb r0, [r4, #MISSING]
    strb r0, [r4, #LOADED]
    strb r6, [r4, #ENTRY_K]
    strb r0, [r5, #TAP_TOUCHED]
    strb r0, [r5, #TOUCHED]
    strb r0, [r5, #TOUCHED + 1]
    strb r0, [r5, #TOUCHED + 2]
    adds r1, r4, r6
    movs r0, #ENTERING
    strb r0, [r1, #OWN]
    bl now
    bl lmc_enter
    mov.w r0, #-1
    str r0, [r4, #LAST_KEY]
    movs r0, #0xff
    strb r0, [r4, #RING_KEY]
    bl lm_relabel
enter_drop:
    movs r0, #0
enter_out:
    add sp, #INFO_SIZE + 12
    pop {r4-r8, pc}

lm_turn_on:                         @ r0 the handler's object, r1 the 6 Switch Looper's block: on, lit on its footswitches, as a press
    push {r4-r8, lr}                @ toggles a block (0x28dd11bc), with the listener lock then the widget lock held as there
    sub sp, #8                      @ the colour byte
    mov r8, r0
    mov r7, r1
    ldr r3, =WIDGET_LOCK
    blx r3
    ldr r3, =LISTS
    blx r3
    add.w r6, r0, #0x20
    add.w r5, r6, #0x20 * SWITCHES
turn_list:
    mov r4, r6
turn_node:
    ldr r4, [r4]
    cmp r4, r6
    beq turn_next
    ldrb r0, [r4, #9]
    cmp r0, #1                      @ a block's node
    bne turn_node
    ldr r0, [r4, #0xc]
    cmp r0, r7
    bne turn_node
    ldrb r0, [r4, #0x20]            @ lit
    cmp r0, #0
    bne turn_node
    movs r0, #1
    strb r0, [r4, #0x20]
    movs r0, #0
    strb r0, [sp]
    ldr r3, =TONE
    blx r3
    mov r1, r7
    movs r2, #1
    mov r3, sp
    ldr.w r12, =BLOCK_COLOUR
    blx r12
    ldrb r0, [sp]
    movs r1, #1
    ldr r3, =RING_RGB
    blx r3
    ldrh r1, [r0]
    ldrb r2, [r0, #2]
    strh.w r1, [r4, #0x21]
    strb r2, [r4, #0x23]
    b turn_node
turn_next:
    adds r6, #0x20
    cmp r6, r5
    blo turn_list
    ldr r3, =TONE
    blx r3
    mov r1, r7
    movs r2, #0
    movs r3, #1
    ldr.w r12, =SET_BYPASS
    blx r12
    ldr r3, =WIDGET_UNLOCK
    blx r3
    bl tuner_shown
    cbnz r0, turned
    mov r0, r8
    movs r1, #1
    ldr r3, =REFRESH
    blx r3
turned:
    add sp, #8
    pop {r4-r8, pc}

lm_exit:                            @ r0 why: the mode ends; nothing goes to the looper, and its block stays on
    push {r4, r5, r6, lr}
    adr.w r4, lm_data
    mov r5, r0
    movs r0, #0
    strb r0, [r4, #ON]
    strb r0, [r4, #MISSING]
    strb r5, [r4, #EXIT_REASON]
    cmp r5, #BY_FS3
    ite eq
    moveq r0, #1
    movne r0, #0
    strb r0, [r4, #LEFT]
    bl now
    str r0, [r4, #T_LEFT]
    bl lmc_exit
    bl lm_relabel
    movs r0, #0xff
    strb r0, [r4, #RING_KEY]
    movs r0, #0
    strb r0, [r4, #RESEND]
    bl tuner_shown
    cbnz r0, exited
    ldr r3, =HANDLER_OBJECT
    blx r3
    movs r1, #1
    ldr r3, =REFRESH
    blx r3
exited:
    pop {r4, r5, r6, pc}

.thumb_func
lm_tick:                            @ r0 the tick event, r1 the handler's object: after the stock footswitch tick, about every 10 ms
    push {r1, lr}
    mov r0, r1
    bl six_ring
    pop {r1, lr}
    adr.w r2, lm_data
    ldrh r3, [r2, #ON]              @ ON and REQ
    cbnz r3, tick_busy
    ldrb r3, [r2, #LEFT]
    cbnz r3, tick_busy
    bx lr
tick_busy:
    push {r4-r8, lr}
    mov r4, r2
    mov r5, r1
    bl now
    mov r8, r0
    ldrb r0, [r4, #REQ]
    cbz r0, tick_mode
    mov r0, r5
    bl lm_settle
tick_mode:
    ldrb r0, [r4, #ON]
    cmp r0, #0
    beq tick_off
    mov r0, r8
    bl lmc_tick
    ldr r0, =EVENT_GATE
    ldrb r0, [r0]
    strb r0, [r4, #GATE_SEEN]
    cbz r0, tick_exit
    movs r1, #0
tick_mute:
    adds r2, r4, r1
    ldrb r3, [r2, #OWN]
    and r0, r3, #STATE_MASK
    cmp r0, #DOWN
    bne tick_muted
    orr r3, r3, #MUTED
    strb r3, [r2, #OWN]
tick_muted:
    adds r1, #1
    cmp r1, #MODE_SWITCHES
    blo tick_mute
tick_exit:
    mov r0, r8
    movs r1, #1
    bl exit_test
    cmp r0, #0
    beq tick_loaded
    bl lm_exit
    b tick_label
tick_loaded:
    ldrb r0, [r4, #LOADED]
    cbz r0, tick_holds
    mov r0, r5
    mov r1, r8
    bl loaded_on
tick_holds:                         @ the 2 s holds: a press still down that had its 1 s hold
    movs r6, #0
tick_hold:
    adds r7, r4, r6
    ldrb r0, [r7, #OWN]
    and r1, r0, #STATE_MASK | HELD1 | MUTED | FIRED2
    cmp r1, #DOWN | HELD1
    bne tick_next
    add.w r1, r4, r6, lsl #2
    ldr r1, [r1, #T_PRESS]
    sub.w r1, r8, r1
    ldr r2, =HOLD2_US
    cmp r1, r2
    blo tick_next
    orr r0, r0, #FIRED2
    strb r0, [r7, #OWN]
    mov r0, r6
    bl lmc_hold2
tick_next:
    adds r6, #1
    cmp r6, #MODE_SWITCHES
    blo tick_hold
    b tick_label
tick_off:
    ldrb r0, [r4, #LEFT]
    cbz r0, tick_label
    ldr r0, [r4, #T_LEFT]
    sub.w r0, r8, r0
    ldr r1, =LEFT_US
    cmp r0, r1
    itt hs
    movhs r0, #0
    strbhs r0, [r4, #LEFT]
tick_label:
    bl relabel
    ldrb r0, [r4, #ON]
    cbz r0, tick_out
    ldrb r0, [r4, #RESEND]
    cbz r0, tick_out
    cmp r0, #RESEND_NEXT
    bne tick_rings
    movs r0, #1
    strb r0, [r4, #RESEND]
    b tick_out
tick_rings:
    movs r0, #0
    bl lm_rings
tick_out:
    pop {r4-r8, pc}

six_ring:                           @ r0 the handler's object: one LED refresh when a 6 Switch Looper's loop starts or stops, which
    push {r4, lr}                   @ no stock refresh follows outside a select, a load or a footswitch event (MIDI, play once)
    mov r4, r0
    ldr r3, =LOOPER
    blx r3
    ldrh r1, [r0, #MODEL]
    subs r1, #SIX_SWITCH_LOOPER
    cmp r1, #1
    bhi six_ring_out
    ldrb r1, [r0, #STATE]
    cmp r1, #0
    it ne
    movne r1, #1
    adr.w r2, lm_data
    ldrb r3, [r2, #RUN_SEEN]
    cmp r1, r3
    beq six_ring_out
    push {r1, r2}
    bl tuner_shown
    pop {r1, r2}
    cbnz r0, six_ring_out           @ seen again after the tuner closes
    strb r1, [r2, #RUN_SEEN]
    mov r0, r4
    movs r1, #0
    ldr r3, =REFRESH
    blx r3
six_ring_out:
    pop {r4, pc}

exit_test:                          @ r0 now, r1 1 from the tick -> r0 why the mode ends now, or 0
    push {r4-r7, lr}
    sub sp, #12                     @ the ref lm_confirm writes
    adr.w r4, lm_data
    mov r5, r0
    mov r6, r1
    bl fs_mode
    ldrb r1, [r4, #MODE_AT_ENTRY]
    cmp r0, r1
    bne exit_mode
    bl tuner_shown
    cmp r0, #0
    bne exit_tuner
    ldr r3, =LOOPER
    blx r3
    ldr r1, =DSP
    ldrb r1, [r1, #8]
    cmp r1, #2
    bne exit_present                @ a preset loading: no verdict
    ldrh r1, [r0, #MODEL]
    subs r1, #SIX_SWITCH_LOOPER
    cmp r1, #1
    bls exit_present
    ldrb r0, [r4, #MISSING]
    cmp r0, #0
    bne exit_missing
    movs r0, #1
    strb r0, [r4, #MISSING]
    str r5, [r4, #T_MISS]
    b exit_none
exit_missing:                       @ 0.5 s without one, then the model itself, from the tick only: it takes the model lock
    cmp r6, #0
    beq exit_none
    ldr r0, [r4, #T_MISS]
    subs r0, r5, r0
    ldr r1, =MISSING_US
    cmp r0, r1
    blo exit_none
    mov r0, sp
    bl lm_confirm
    cmp r0, #0
    beq exit_no_six
    blt exit_none
exit_present:
    movs r0, #0
    strb r0, [r4, #MISSING]
    b exit_out
exit_mode:
    movs r0, #BY_MODE
    b exit_out
exit_tuner:
    movs r0, #BY_TUNER
    b exit_out
exit_no_six:
    movs r0, #NO_SIX
    b exit_out
exit_none:
    movs r0, #0
exit_out:
    add sp, #12
    pop {r4-r7, pc}

loaded_on:                          @ r0 the handler's object, r1 now: after a preset change in the mode, its 6 Switch Looper on as
    push {r4-r7, lr}                @ entry turns it on; asked again while the lookup is unknown, up to LOADED_US
    sub sp, #12                     @ the ref lm_confirm writes, the bypass byte at +4
    adr.w r4, lm_data
    mov r5, r0
    mov r6, r1
    mov r0, sp
    bl lm_confirm
    cmp r0, #0
    blt loaded_wait
    mov r7, r0
    movs r0, #0
    strb r0, [r4, #LOADED]
    cbz r7, loaded_out              @ no 6 Switch Looper: the exit test leaves the mode
    movs r0, #0xff
    strb r0, [sp, #4]
    ldr r3, =TONE
    blx r3
    ldr r1, [sp]
    add r2, sp, #4
    ldr r3, =GET_BYPASS
    blx r3
    ldrb r0, [sp, #4]
    cmp r0, #1
    bne loaded_out
    mov r0, r5
    ldr r1, [sp]
    bl lm_turn_on
    b loaded_out
loaded_wait:
    ldr r0, [r4, #T_LOADED]
    subs r0, r6, r0
    ldr r1, =LOADED_US
    cmp r0, r1
    blo loaded_out
    movs r0, #0
    strb r0, [r4, #LOADED]
loaded_out:
    add sp, #12
    pop {r4-r7, pc}

lm_confirm:                         @ r0 where the ref goes -> r0 1 when the preset's looper is a 6 Switch Looper (its block in the
    push {r4, r5, lr}               @ ref), 0 when it is not, -1 while the DSP or the model is not ready; takes the model lock
    sub sp, #INFO_SIZE
    mov r4, r0
    mov r0, sp
    movs r1, #0
    movs r2, #INFO_SIZE
    ldr r3, =MEMSET
    blx r3
    ldr r3, =TONE
    blx r3
    mov r1, r4
    mov r2, sp
    ldr r3, =PRESET_LOOPER
    blx r3
    cmp r0, #0
    blt confirm_unknown
    ldrh.w r0, [sp, #1]
    subs r0, #SIX_SWITCH_LOOPER
    cmp r0, #1
    ite ls
    movls r0, #1
    movhi r0, #0
    b confirm_out
confirm_unknown:
    mov.w r0, #-1
confirm_out:
    add sp, #INFO_SIZE
    pop {r4, r5, pc}

relabel:                            @ the labels again when the display key changed
    push {r4, lr}
    bl lm_key
    adr.w r1, lm_data
    ldr r1, [r1, #LAST_KEY]
    cmp r0, r1
    beq relabelled
    bl lm_relabel
relabelled:
    pop {r4, pc}

.ltorg

@ The engine: called by the router.

lmc_enter:                          @ r0 now: the engine at entry; nothing goes to the looper
    push {r4, r5, r6, lr}
    adr.w r4, lm_data
    mov r5, r0
    movs r0, #0
    movs r1, #CLS
lmc_clear:                          @ CLS, IGN, PLAYED, SEQ_K, ONCE_ARMED; SEQ goes on counting
    cmp r1, #SEQ
    it ne
    strbne r0, [r4, r1]
    adds r1, #1
    cmp r1, #ONCE_ARMED + 1
    blo lmc_clear
    ldr r3, =LOOPER
    blx r3
    ldrb r1, [r0, #STATE]
    strb r1, [r4, #PREV_S]
    ldrb r1, [r0, #LOOP]
    strb r1, [r4, #PREV_LOOP]
    ldrb r1, [r0, #UNDOING]
    cmp r1, #0
    it ne
    movne r1, #1
    strb r1, [r4, #UNDO_ST]
    str r5, [r4, #T_UNDO]
    ldr r1, =TAKE_US
    subs r1, r5, r1
    str r1, [r4, #T_REC]
    pop {r4, r5, r6, pc}

lmc_tick:                           @ r0 now: whatever changed the looper besides the engine
    push {r4, r5, r6, lr}
    adr.w r4, lm_data
    mov r5, r0
    ldr r3, =LOOPER
    blx r3
    mov r6, r0
    ldrb r0, [r6, #STATE]
    ldrb r1, [r6, #LOOP]
    ldrb r2, [r4, #PREV_S]
    ldrb r3, [r4, #PREV_LOOP]
    cmp r0, r2
    bne seen_change
    cmp r1, r3
    beq seen_undo
seen_change:
    ldrb.w r12, [r4, #SEQ]
    add.w r12, r12, #1
    strb.w r12, [r4, #SEQ]
    cbnz r0, seen_take
    subs r2, #5                     @ from play once (5, 6) to stopped: it ended by itself
    cmp r2, #1
    bhi seen_take
    str r5, [r4, #T_ONCE_END]
    movs r2, #1
    strb r2, [r4, #ONCE_ARMED]
seen_take:
    cmp r0, #2
    it eq
    streq r5, [r4, #T_REC]          @ a take the mode's FS1 did not start
    strb r0, [r4, #PREV_S]
    strb r1, [r4, #PREV_LOOP]
seen_undo:
    ldrb r0, [r6, #UNDOING]
    ldrb r1, [r4, #UNDO_ST]
    cbnz r0, seen_undoing
    strb r0, [r4, #UNDO_ST]
    b seen_once
seen_undoing:
    cbnz r1, seen_undo_cap
    movs r1, #1
    strb r1, [r4, #UNDO_ST]
    str r5, [r4, #T_UNDO]
    b seen_once
seen_undo_cap:
    cmp r1, #1
    bne seen_once
    ldr r0, [r4, #T_UNDO]
    subs r0, r5, r0
    ldr r2, =UNDO_US
    cmp r0, r2
    itt hs
    movhs r1, #2
    strbhs r1, [r4, #UNDO_ST]
seen_once:
    ldrb r0, [r4, #ONCE_ARMED]
    cbz r0, seen_out
    ldr r0, [r4, #T_ONCE_END]
    subs r0, r5, r0
    ldr r1, =ONCE_US
    cmp r0, r1
    itt hs
    movhs r0, #0
    strbhs r0, [r4, #ONCE_ARMED]
seen_out:
    pop {r4, r5, r6, pc}

lmc_press:                          @ r0 footswitch 0..2, r1 now: a press the mode took
    push {r4-r8, lr}
    adr.w r4, lm_data
    mov r5, r0
    mov r6, r1
    adds r7, r4, r5
    movs r0, #1
    strb r0, [r7, #IGN]             @ ignored unless every guard lets it through
    ldr r3, =LOOPER
    blx r3
    mov r8, r0
    bl six_ready
    cmp r0, #0
    beq press_out                   @ no 6 Switch Looper (yet)
    ldrb r0, [r4, #LAST_K]
    cmp r0, r5
    beq press_class
    ldr r0, [r4, #T_LAST]
    subs r0, r6, r0
    ldr r1, =CROSS_US
    cmp r0, r1
    blo press_out                   @ two footswitches at once
press_class:
    mov r0, r8
    bl class_of
    strb r0, [r7, #CLS]
    cmp r5, #1
    itt eq
    moveq r1, #0
    strbeq r1, [r4, #PLAYED]
    cmp r0, #C_R
    bne press_once
    cmp r5, #0
    beq press_once
    ldr r1, [r4, #T_REC]
    subs r1, r6, r1
    ldr r2, =TAKE_US
    cmp r1, r2
    blo press_out                   @ FS2 and FS3 this early in a take
press_once:
    cmp r0, #C_S
    bne press_undo
    cmp r5, #0
    bne press_undo
    ldrb r1, [r4, #ONCE_ARMED]
    cbz r1, press_undo
    ldr r1, [r4, #T_ONCE_END]
    subs r1, r6, r1
    ldr r2, =ONCE_US
    cmp r1, r2
    blo press_out                   @ FS1 just as play once ended: a late press, not a new take
press_undo:
    cmp r5, #FS3
    bne press_act
    ldrb r1, [r4, #UNDO_ST]
    cmp r1, #1
    beq press_out
press_act:
    movs r1, #0
    strb r1, [r7, #IGN]
    adr.w r1, press_actions
    add.w r1, r1, r5, lsl #3
    ldrb r0, [r1, r0]
    mov r1, r6
    bl act
    ldrb r0, [r4, #SEQ]
    strb r0, [r7, #SEQ_K]
press_out:
    pop {r4-r8, pc}

lmc_release:                        @ r0 footswitch 0..2, r1 now, r2 how long it was down: the release of a press the mode took
    push {r4-r8, lr}
    adr.w r4, lm_data
    mov r5, r0
    mov r6, r1
    mov r8, r2
    adds r7, r4, r5
    ldrb r0, [r7, #IGN]
    cbnz r0, release_out
    mov r0, r5
    bl same
    cmp r0, #0
    blt release_out
    cmp r5, #FS3
    bne release_act
    ldrb r1, [r4, #UNDO_ST]
    cmp r1, #1
    beq release_out                 @ no undo while one is under way
    cmp r0, #C_R
    bne release_act
    ldr r1, =DISCARD_US
    cmp r8, r1
    bhs release_out
release_act:
    adr.w r1, release_actions
    add.w r1, r1, r5, lsl #3
    ldrb r0, [r1, r0]
    mov r1, r6
    bl act
release_out:
    pop {r4-r8, pc}

lmc_hold1:                          @ r0 footswitch 0..1: its 1 s hold; FS2's plays once after its own press started playback
    push {r4, lr}
    adr.w r4, lm_data
    cmp r0, #1
    bne hold1_out
    ldrb r1, [r4, #IGN + 1]
    cbnz r1, hold1_out
    ldrb r1, [r4, #PLAYED]
    cbz r1, hold1_out
    ldrb r1, [r4, #SEQ]
    ldrb r2, [r4, #SEQ_K + 1]
    cmp r1, r2
    bne hold1_out
    ldr r3, =LOOPER
    blx r3
    ldrb r0, [r0, #STATE]
    cmp r0, #1                      @ playing: never play once while recording
    bne hold1_out
    bl now
    mov r1, r0
    movs r0, #A_PLAY_ONCE
    bl act
hold1_out:
    pop {r4, pc}

lmc_hold2:                          @ r0 footswitch 0..2: its 2 s hold, from the tick
    push {r4, r5, r6, lr}
    adr.w r4, lm_data
    mov r5, r0
    adds r1, r4, r0
    ldrb r1, [r1, #IGN]
    cbnz r1, hold2_out
    bl same
    cmp r0, #0
    blt hold2_out
    adr.w r1, hold2_actions
    add.w r1, r1, r5, lsl #3
    ldrb r6, [r1, r0]
    bl now
    mov r1, r0
    mov r0, r6
    bl act
hold2_out:
    pop {r4, r5, r6, pc}

lmc_exit:                           @ the engine at exit; nothing goes to the looper
    adr.w r0, lm_data
    movs r1, #0
    strb r1, [r0, #PLAYED]
    strb r1, [r0, #IGN]
    strb r1, [r0, #IGN + 1]
    strb r1, [r0, #IGN + 2]
    bx lr

same:                               @ r0 footswitch 0..2 -> r0 the looper's class, when it and SEQ are as right after the press, else -1
    push {r4, lr}
    adr.w r4, lm_data
    add r4, r0
    ldr r3, =LOOPER
    blx r3
    bl class_of
    ldrb r1, [r4, #CLS]
    cmp r0, r1
    bne not_same
    adr.w r1, lm_data
    ldrb r1, [r1, #SEQ]
    ldrb r2, [r4, #SEQ_K]
    cmp r1, r2
    beq same_out
not_same:
    mov.w r0, #-1
same_out:
    pop {r4, pc}

act:                                @ r0 an action (0 none), r1 now
    push {r4, r5, r6, lr}
    adr.w r4, lm_data
    mov r5, r1
    cmp r0, #A_REC
    beq act_rec
    cmp r0, #A_OVERDUB
    beq act_overdub
    cmp r0, #A_PLAY
    beq act_play
    cmp r0, #A_STOP
    beq act_stop
    cmp r0, #A_PLAY_ONCE
    beq act_once
    cmp r0, #A_UNDO_IF
    beq act_undo_if
    cmp r0, #A_UNDO
    beq act_undo
    cmp r0, #A_SPEED
    beq act_speed
    cmp r0, #A_DISCARD
    beq act_discard
    cmp r0, #A_QO_UNDO
    beq act_qo_undo
    b act_out
act_rec:
    str r5, [r4, #T_REC]
    ldr r0, =REC
    b act_verb
act_overdub:
    ldr r0, =OVERDUB
    b act_verb
act_play:
    movs r0, #1
    strb r0, [r4, #PLAYED]
    ldr r0, =PLAY
    b act_verb
act_stop:
    ldr r0, =STOP
    b act_verb
act_once:
    ldr r0, =PLAY_ONCE
    b act_verb
act_speed:
    ldr r0, =SPEED
    b act_verb
act_undo_if:
    ldr r3, =LOOPER
    blx r3
    ldrb r0, [r0, #UNDOABLE]
    cmp r0, #0
    beq act_out
act_undo:
    ldr r0, =UNDO
    b act_verb
act_qo_undo:
    ldr r0, =OVERDUB
    mov r1, r5
    bl lmc_verb
    ldr r0, =GAP_US
    ldr r3, =SLEEP
    blx r3
    ldr r0, =UNDO
    b act_verb
act_discard:
    ldr r0, =STOP
    mov r1, r5
    bl lmc_verb
    ldr r3, =LOOPER
    blx r3
    movs r1, #0
    strb r1, [r0, #LOOP]
    strb r1, [r0, #SECOND]
    strb r1, [r0, #UNDOABLE]
    strb r1, [r4, #PREV_LOOP]
    b act_out
act_verb:
    mov r1, r5
    bl lmc_verb
act_out:
    pop {r4, r5, r6, pc}

lmc_verb:                           @ r0 a looper verb, r1 now: the verb on the looper, as the engine's own change
    push {r4-r7, lr}
    sub sp, #4
    adr.w r4, lm_data
    mov r6, r0
    mov r7, r1
    ldr r3, =LOOPER
    blx r3
    mov r5, r0
    movs r1, #0
    strb r1, [r5, #DEFERRED]        @ an overdub a 1 Switch Looper release deferred must not start later
    blx r6
    ldrb r0, [r4, #SEQ]
    adds r0, #1
    strb r0, [r4, #SEQ]
    ldrb r0, [r5, #STATE]
    strb r0, [r4, #PREV_S]
    ldrb r0, [r5, #LOOP]
    strb r0, [r4, #PREV_LOOP]
    ldr r0, =UNDO
    cmp r6, r0
    bne verb_out
    ldrb r0, [r5, #UNDOING]
    cmp r0, #1
    bne verb_out
    strb r0, [r4, #UNDO_ST]
    str r7, [r4, #T_UNDO]
verb_out:
    add sp, #4
    pop {r4-r7, pc}

class_of:                           @ r0 the looper -> r0 its class
    ldrb r1, [r0, #STATE]
    cbnz r1, class_state
    ldrb r1, [r0, #LOOP]
    cmp r1, #0
    ite eq
    moveq r0, #C_E
    movne r0, #C_S
    bx lr
class_state:
    cmp r1, #6
    bhi class_other
    adr.w r2, classes
    ldrb r0, [r2, r1]
    bx lr
class_other:
    movs r0, #C_X
    bx lr

six_ready:                          @ r0 the looper -> r0 1 when the DSP is ready and the preset's looper is a 6 Switch Looper
    ldr r1, =DSP
    ldrb r1, [r1, #8]
    cmp r1, #2
    bne six_not
    ldrh r1, [r0, #MODEL]
    subs r1, #SIX_SWITCH_LOOPER
    cmp r1, #1
    bhi six_not
    movs r0, #1
    bx lr
six_not:
    movs r0, #0
    bx lr

fs_mode:                            @ -> r0 Footswitch Mode, 0xff when it has no value
    push {r4, lr}
    sub sp, #16
    movs r0, #FS_MODE
    mov r1, sp
    ldr r3, =GET_VALUE
    blx r3
    cmp r0, #0
    ite ge
    ldrge r0, [sp, #4]
    movlt r0, #0xff
    add sp, #16
    pop {r4, pc}

tuner_shown:                        @ -> r0 1 while the tuner shows
    movs r0, #TUNER_VIEW
    ldr r3, =VIEW_IS
    bx r3

now:                                @ -> r0 the microsecond clock
    ldr r3, =US
    bx r3

lm_key:                             @ -> r0 the display key: ON, class << 4, half speed << 7, (UNDO_ST = 1) << 8,
    push {r4, r5, r6, lr}           @ a layer to undo << 9, undo or redo << 10
    adr.w r4, lm_data
    ldr r3, =LOOPER
    blx r3
    mov r5, r0
    bl class_of
    lsls r6, r0, #4
    ldrb r0, [r4, #ON]
    orrs r6, r0
    ldrb r0, [r5, #HALF]
    cmp r0, #0
    it ne
    orrne r6, r6, #1 << 7
    ldrb r0, [r4, #UNDO_ST]
    cmp r0, #1
    it eq
    orreq r6, r6, #1 << 8
    ldrb r0, [r5, #UNDOABLE]
    cmp r0, #0
    it ne
    orrne r6, r6, #1 << 9
    ldrb r0, [r5, #REDO]
    cmp r0, #0
    it ne
    orrne r6, r6, #1 << 10
    mov r0, r6
    pop {r4, r5, r6, pc}

.ltorg
.balign 4
classes:                            @ by the looper's state 0..6; 0 is E or S by LOOP
    .byte C_E, C_P, C_R, C_O, C_X, C_Q, C_QO
.balign 4
press_actions:                      @ per footswitch, by class E, R, P, O, S, Q, QO, X
    .byte A_REC, A_OVERDUB, 0, A_OVERDUB, A_REC, 0, A_OVERDUB, 0
    .byte 0, A_PLAY, A_STOP, A_STOP, A_PLAY, A_STOP, A_STOP, 0
    .byte 0, 0, 0, 0, 0, 0, 0, 0
release_actions:                    @ when the class and SEQ are as at the press; FS3's discard only within DISCARD_US
    .byte 0, 0, A_OVERDUB, 0, 0, A_OVERDUB, 0, 0
    .byte 0, 0, 0, 0, 0, 0, 0, 0
    .byte 0, A_DISCARD, A_UNDO_IF, A_UNDO, A_UNDO_IF, A_UNDO_IF, A_QO_UNDO, 0
hold2_actions:                      @ the same, at 2 s
    .byte 0, 0, A_SPEED, 0, 0, A_SPEED, 0, 0
    .byte A_SPEED, 0, 0, 0, 0, 0, 0, 0
    .byte 0, 0, 0, 0, 0, 0, 0, 0
.balign 4
lm_data:                            @ zero at boot: the mode off, no press taken
    .space DATA_SIZE
lm_quiet:                           @ refreshes between lm_led_before and lm_led_after, on any task: bpm sends nothing to FS1..FS3
    .word 0                         @ while it is not 0

@ The display.

.thumb_func
lm_led_looper:                      @ in place of the LED refresh's 0x28dd7270(lists, k): a 6 Switch Looper's ring is a stomp's,
    push {r4, r5, r6, lr}           @ lit while the loop runs in the looper colour, as the lists' handler sets the preset looper's
    mov r4, r0                      @ node after a select or a load (0x28dd9774); here at every refresh
    mov r5, r1
    ldr r3, =LED_LOOPER
    blx r3
    cmp r0, #1
    bne led_out
    ldr r3, =LOOPER
    blx r3
    ldrh r1, [r0, #MODEL]
    subs r1, #SIX_SWITCH_LOOPER
    cmp r1, #1
    bhi led_looper
    ldrb r1, [r0, #STATE]
    cmp r1, #0
    it ne
    movne r1, #1
    add.w r4, r4, r5, lsl #5
    ldr r4, [r4, #0x20]             @ footswitch k's first node, the 6 Switch Looper's
    strb r1, [r4, #0x20]
    movs r0, #SIX_COLOUR
    ldr r3, =RING_RGB
    blx r3
    ldrh r1, [r0]
    ldrb r2, [r0, #2]
    strh.w r1, [r4, #0x21]
    strb r2, [r4, #0x23]
    movs r0, #0
    b led_out
led_looper:
    movs r0, #1
led_out:
    pop {r4, r5, r6, pc}

.thumb_func
lm_loaded:                          @ in place of the footswitch handler's 0x28dd24dc(object, mode) once a preset change has loaded
    adr.w r2, lm_data               @ ({1, 6}, 0x28dd2658): in the mode the next tick turns the preset's 6 Switch Looper on
    ldrb r3, [r2, #ON]
    cbz r3, loaded_stock
    push {r0, r1, r4, lr}
    mov r4, r2
    movs r0, #1
    strb r0, [r4, #LOADED]
    bl now
    str r0, [r4, #T_LOADED]
    pop {r0, r1, r4, lr}
loaded_stock:
    ldr.w r12, =FS_FUNCTIONS
    bx r12

.thumb_func
lm_select_skips:                    @ r1 the slot, as snapshot select calls 0x28e0f884(tone, slot, bypassed, 4) at 0x28de30ac
    push {r4, lr}                   @ -> r0 1 when the call must not run: no select turns a 6 Switch Looper on or off
    sub sp, #INFO_SIZE
    mov r4, r1
    mov r0, sp
    movs r1, #0
    movs r2, #INFO_SIZE
    ldr r3, =MEMSET
    blx r3
    ldr r3, =TONE
    blx r3
    mov r1, r4
    mov r2, sp
    ldr r3, =BLOCK_INFO
    blx r3
    cmp r0, #0
    blt skips_none
    ldrh.w r0, [sp, #1]
    subs r0, #SIX_SWITCH_LOOPER
    cmp r0, #1
    ite ls
    movls r0, #1
    movhi r0, #0
    b skips_out
skips_none:
    movs r0, #0
skips_out:
    add sp, #INFO_SIZE
    pop {r4, pc}

.thumb_func
lm_select:                          @ in place of snapshot select's 0x28e0f884(tone, slot, bypassed, 4) at 0x28de30ac in a build
    push {r0-r4, lr}                @ without blocks_off, which asks lm_select_skips itself
    bl lm_select_skips
    mov r4, r0
    pop {r0-r3}
    cbnz r4, select_kept
    pop {r4, lr}
    ldr.w r12, =SET_BYPASS
    bx r12
select_kept:
    movs r0, #0                     @ done: select goes on to the next slot
    pop {r4, pc}

.thumb_func
lm_relabel:                         @ FS1..FS3's Home labels laid out again as the Home relayout does (0x28dc8cf2), for the display
    push {r4, r5, r6, lr}           @ key, which it stores first; in the mode the rings too
    adr.w r4, lm_data
    bl lm_key
    str r0, [r4, #LAST_KEY]
    ldr r3, =HOME
    blx r3
    mov r5, r0
    bl fs_mode
    cmp r0, #1
    bhi relabel_other
    mov r0, r5
    ldr r3, =LABELS
    blx r3
    b relabel_paint
relabel_other:                      @ under the widget lock, as the walk lays it out (0x28dd12fc): its Preset and Snapshot layouts
    ldr r3, =WIDGET_LOCK            @ take none themselves
    blx r3
    mov r0, r5
    movs r1, #0
    ldr r3, =MODE_LAYOUT
    blx r3
    ldr r3, =WIDGET_UNLOCK
    blx r3
relabel_paint:
    movs r0, #HOME_VIEW
    ldr r3, =VIEW_IS
    blx r3
    cbz r0, relabel_rings
    movs r0, #0
    movs r1, #1
    ldr r3, =REPAINT
    blx r3
relabel_rings:
    ldrb r0, [r4, #ON]
    cbz r0, relabel_out
    movs r0, #0
    bl lm_rings
relabel_out:
    pop {r4, r5, r6, pc}

.thumb_func
lm_label:                           @ r0 the Home view, r1 footswitch k: after the label builder 0x28dc7e80(home, k), under the widget
    cmp r1, #MODE_SWITCHES          @ lock: in the mode, the mode's label
    bhs label_none
    adr.w r2, lm_data
    ldrb r3, [r2, #ON]
    cbnz r3, label_busy
label_none:
    bx lr
label_busy:
    push {r4-r10, lr}
    mov r4, r2
    mov r5, r0
    mov r6, r1
    add.w r8, r6, r6, lsl #1
    add.w r8, r5, r8, lsl #4        @ the Home view + 0x30k
    ldr r3, =LOOPER
    blx r3
    mov r7, r0
    bl fs_mode
    ldrb r1, [r4, #MODE_AT_ENTRY]
    cmp r0, r1
    bne label_out
label_mode:
    add.w r0, r8, #NUMBER
    movs r1, #0
    ldr r3, =SET_VISIBLE
    blx r3
    mov r0, r8
    mov r1, r6
    bl label_place
    mov r0, r7
    bl class_of
    mov r10, r0
    add.w r0, r0, r0, lsl #1
    add r0, r6
    adr.w r9, class_texts
    add.w r9, r9, r0, lsl #1
    ldrb r0, [r9]
    mov r1, r7
    bl label_text
    mov r1, r0
    add.w r0, r8, #LINE1
    bl label_line
    ldrb r0, [r9, #1]
    mov r1, r7
    bl label_text
    mov r1, r0
    add.w r0, r8, #LINE2
    bl label_line
    mov r0, r10
    mov r1, r6
    bl look_of
    ldrh r7, [r0]
    movs r0, #0x24
    mla r9, r0, r6, r5              @ the Home view + 0x24k
    add.w r0, r9, #ICON
    mov r1, r7
    ldr r3, =SET_IMAGE
    blx r3
    add.w r0, r9, #ICON
    movs r1, #1
    ldr r3, =IMAGE_VISIBLE
    blx r3
    adr.w r10, other_images
label_image:
    ldrh r0, [r10], #2
    cbz r0, label_out
    add r0, r9
    movs r1, #0
    ldr r3, =IMAGE_VISIBLE
    blx r3
    b label_image
label_out:
    pop {r4-r10, pc}

label_place:                        @ r0 the Home view + 0x30k, r1 footswitch k: both lines where the builder puts two
    push {r4, r5, r6, lr}
    mov r4, r0
    ldr r0, =LABEL_X
    ldr.w r5, [r0, r1, lsl #2]
    add.w r0, r4, #LINE1
    mov r1, r5
    movs r2, #LINE1_Y
    ldr r3, =SET_POS
    blx r3
    add.w r0, r4, #LINE2
    mov r1, r5
    movs r2, #LINE2_Y
    ldr r3, =SET_POS
    blx r3
    pop {r4, r5, r6, pc}

label_line:                         @ r0 a label line, r1 its text's record or 0: shown in the record's colour, or hidden
    push {r4, r5, r6, lr}
    mov r4, r0
    adds r5, r1, #4
    cbnz r1, line_show
    ldr r3, =SET_VISIBLE
    blx r3
    b line_out
line_show:
    ldr r1, [r1]
    ldr r3, =SET_COLOUR
    blx r3
    mov r0, r5
    ldr r3, =STRLEN
    blx r3
    mov r2, r0
    mov r1, r5
    mov r0, r4
    ldr r3, =SET_TEXT
    blx r3
    mov r0, r4
    movs r1, #1
    ldr r3, =SET_VISIBLE
    blx r3
line_out:
    pop {r4, r5, r6, pc}

label_text:                         @ r0 a label's entry (TX_*, S_* or 0), r1 the looper -> r0 its text's record, or 0 for none
    cmp r0, #S_TOGGLE
    blo text_record
    ldrb r2, [r1, #HALF]
    cmp r2, #0
    it ne
    movne r2, #1
    cmp r0, #S_STATUS
    itt lo
    addlo r0, r2, #TX_TO_HALF
    blo text_record
    itt eq
    addeq r0, r2, #TX_FULL_SPEED
    beq text_record
    ldrb r2, [r1, #REDO]
    cmp r2, #0
    ite ne
    movne r0, #TX_UNDO
    moveq r0, #TX_REDO
    ldrb r2, [r1, #UNDOABLE]
    cbz r2, text_grey
    adr.w r2, lm_data
    ldrb r2, [r2, #UNDO_ST]
    cmp r2, #1
    bne text_record
text_grey:
    adds r0, #1
text_record:
    cbz r0, text_out
    adr.w r2, texts
    add.w r0, r2, r0, lsl #4
    subs r0, #16
text_out:
    bx lr

look_of:                            @ r0 the class, r1 footswitch 0..2 -> r0 its look's record: icon, ring colour, ring
    add.w r0, r0, r0, lsl #1
    add r0, r1
    adr.w r2, class_looks
    ldrb r0, [r2, r0]
    cmp r0, #LK_UNDO
    bne look_record
    adr.w r2, lm_data
    ldrb r2, [r2, #UNDO_ST]
    cmp r2, #1
    ite eq
    moveq r0, #LK_WHITE
    movne r0, #LK_WHITE_OFF
look_record:
    adr.w r2, looks
    add.w r0, r2, r0, lsl #2
    bx lr

.thumb_func
lm_rings:                           @ r0 1 to write even an unchanged ring key: in the mode, FS1..FS3's rings as their icons, on the
    push {r4-r8, lr}                @ key task
    sub sp, #16                     @ LED Ring Brightness's value
    adr.w r4, lm_data
    mov r5, r0
    ldrb r0, [r4, #ON]
    cmp r0, #0
    beq rings_out
    bl fs_mode
    ldrb r1, [r4, #MODE_AT_ENTRY]
    cmp r0, r1
    bne rings_out
    bl tuner_shown
    cmp r0, #0
    bne rings_out
    ldr r3, =LOOPER
    blx r3
    bl class_of
    mov r6, r0
    ldrb r0, [r4, #UNDO_ST]
    cmp r0, #1
    it eq
    orreq r6, r6, #CLASSES          @ the ring key: the class, and an undo under way for less than 3 s
    cbnz r5, rings_write
    ldrb r0, [r4, #RESEND]
    cbnz r0, rings_write
    ldrb r0, [r4, #RING_KEY]
    cmp r0, r6
    beq rings_out
rings_write:
    movs r0, #0
    strb r0, [r4, #RESEND]          @ before the writes: a RESEND the beat task sets during them writes them once more
    movs r0, #BRIGHTNESS
    mov r1, sp
    ldr r3, =GET_VALUE
    blx r3
    cmp r0, #0
    ite ge
    ldrge r5, [sp, #4]
    movlt r5, #1
    cmp r5, #0
    it ne
    movne r5, #1                    @ the mode of a dim ring: 1, or 0 (dark) as the stock refresh leaves an unlit ring
    movs r7, #0
rings_ring:
    bl rings_room
    cmp r0, #0
    beq rings_later
    and r0, r6, #CLASSES - 1
    mov r1, r7
    bl look_of
    mov r8, r0
    ldrb r1, [r8, #2]
    adr.w r2, ring_words
    add.w r2, r2, r1, lsl #3
    ldrb r0, [r8, #3]
    cmp r0, #DIM
    ite eq
    ldreq r1, [r2, #4]
    ldrne r1, [r2]
    mov r0, r7
    ldr r3, =RING_COLOUR
    blx r3
    ldrb r0, [r8, #3]
    movw r1, #BLINK_MS
    cmp r0, #BLINK
    beq rings_blink
    movw r1, #SLOW_MS
    cmp r0, #BLINK_SLOW
    bne rings_steady
rings_blink:
    mov r0, r7
    ldr r3, =RING_PERIOD
    blx r3
    movs r1, #2
    b rings_mode
rings_steady:
    cmp r0, #LIT
    ite eq
    moveq r1, #1
    movne r1, r5
rings_mode:
    mov r0, r7
    ldr r3, =RING_MODE
    blx r3
    adds r7, #1
    cmp r7, #MODE_SWITCHES
    blo rings_ring
    strb r6, [r4, #RING_KEY]
    b rings_out
rings_later:
    movs r0, #RESEND_NEXT
    strb r0, [r4, #RESEND]
rings_out:
    add sp, #16
    pop {r4-r8, pc}

rings_room:                         @ -> r0 1 once the I2C buffer has room for a ring's messages, 0 if it did not within ROOM_TRIES
    push {r4, lr}
    movs r4, #ROOM_TRIES
room_read:
    ldr r0, =RING_TX
    ldr r3, =RING_TX_FREE
    blx r3
    cmp r0, #RING_ROOM
    bhs room_yes
    subs r4, #1
    beq room_no
    ldr r0, =ROOM_US
    ldr r3, =SLEEP
    blx r3
    b room_read
room_yes:
    movs r0, #1
    pop {r4, pc}
room_no:
    movs r0, #0
    pop {r4, pc}

.thumb_func
lm_ledsend:                         @ owns the LED send 0x28d98f74 (LED, colour) only in a build without bpm, whose own hook on it
    push {lr}                       @ holds FS1..FS3 the same way: nothing to them while lm_quiet
    cmp r0, #2
    bhi ledsend_on
    adr.w r3, lm_quiet
    ldrb r3, [r3]
    cbz r3, ledsend_on
    pop {pc}
ledsend_on:
    ldr r3, =LED_SEND_VALUE
    ldr r12, =LED_SEND_REST
    bx r12

.thumb_func
lm_led_before:                      @ before every LED refresh 0x28dd0b3c: where lm_rings would write, the refresh's FS1..FS3 stay
    push {r4, lr}                   @ unsent (bpm), so they neither show for a moment nor fill the 10-message I2C buffer
    adr.w r4, lm_data
    ldrb r0, [r4, #ON]
    cbz r0, before_out
    bl fs_mode
    ldrb r1, [r4, #MODE_AT_ENTRY]
    cmp r0, r1
    bne before_out
    bl tuner_shown
    cbnz r0, before_out
    movs r0, #1
    bl quiet_add
before_out:
    pop {r4, pc}

quiet_add:                          @ r0 1 or -1: lm_quiet changed under the exclusive monitor, as two tasks can refresh at once;
    adr.w r1, lm_quiet              @ never below 0
quiet_try:
    ldrex r2, [r1]
    adds r3, r2, r0
    it mi
    movmi r3, #0
    strex r2, r3, [r1]
    cmp r2, #0
    bne quiet_try
    bx lr

.thumb_func
lm_led_after:                       @ r0 the handler's object, r1 the flag: after every LED refresh 0x28dd0b3c; in the mode the rings
    push {r3, lr}                   @ again over the refresh's
    mov r0, #-1
    bl quiet_add
    pop {r3, lr}
    adr.w r2, lm_data
    ldrb r2, [r2, #ON]
    cbnz r2, led_after_on
    bx lr
led_after_on:
    movs r0, #1
    b lm_rings

@ The beat: on any task, one byte of lm_data read and no lock.

.thumb_func
lm_beat_gate:                       @ in place of the beat loop's BEAT_TEST() (0x28d9be2c), on the beat task: in the mode no turn of
    adr.w r3, lm_data               @ the beat, and the last turn follows the clock, so the beat goes on half a period after the mode
    ldrb r0, [r3, #ON]
    cbnz r0, gate_on
    strb r0, [r3, #BEAT_SEEN]
    ldr r3, =BEAT_TEST
    bx r3
gate_on:
    ldrb r0, [r3, #BEAT_SEEN]
    cbnz r0, gate_seen
    movs r0, #1
    strb r0, [r3, #BEAT_SEEN]
    strb r0, [r3, #RESEND]          @ a pass that turned before it may have lit ring 2 over the mode's: the tick writes them again
gate_seen:
    ldr r3, =THIS_PASS
    ldr r0, [r3]
    str r0, [r3, #LAST_TURN - THIS_PASS]
    movs r0, #0
    bx lr

.thumb_func
lm_tap_led:                         @ in place of 0x28dd0ab8(object, k), the TAP ring's set-up, r12 its moved start
.thumb_func
lm_beat_on:                         @ in place of 0x28d9bf2c(), which starts the beat and lights ring 2, r12 its moved start: neither
    adr.w r3, lm_data               @ runs in the mode
    ldrb r3, [r3, #ON]
    cbnz r3, guard_on
    bx r12
guard_on:
    bx lr

.ltorg
.balign 4
texts:                              @ per text, 16 bytes: its colour, then the text
    .word RED
    .asciz "REC"
    .org texts + 16, 0
    .word ORANGE
    .asciz "DUB"
    .org texts + 32, 0
    .word ORANGE
    .asciz "DUB OFF"
    .org texts + 48, 0
    .word RED
    .asciz "NEW REC"
    .org texts + 64, 0
    .word GREEN
    .asciz "PLAY"
    .org texts + 80, 0
    .word WHITE
    .asciz "STOP"
    .org texts + 96, 0
    .word RED
    .asciz "DISCARD"
    .org texts + 112, 0
    .word GREY
    .asciz "ONCE"
    .org texts + 128, 0
    .word GREY
    .asciz "EXIT"
    .org texts + 144, 0
    .word WHITE
    .asciz "FULL>1/2"
    .org texts + 160, 0
    .word YELLOW
    .asciz "1/2>FULL"
    .org texts + 176, 0
    .word GREY
    .asciz "FULL SPD"
    .org texts + 192, 0
    .word YELLOW
    .asciz "1/2 SPD"
    .org texts + 208, 0
    .word WHITE
    .asciz "UNDO"
    .org texts + 224, 0
    .word GREY
    .asciz "UNDO"
    .org texts + 240, 0
    .word WHITE
    .asciz "REDO"
    .org texts + 256, 0
    .word GREY
    .asciz "REDO"
    .org texts + 272, 0
class_texts:                        @ per class E, R, P, O, S, Q, QO, X, per footswitch 0..2: line 1 (a press), line 2 (a hold)
    .byte TX_REC, 0, 0, S_TOGGLE, 0, TX_EXIT
    .byte TX_DUB, S_STATUS, TX_PLAY, TX_ONCE, TX_DISCARD, TX_EXIT
    .byte TX_DUB, S_TOGGLE, TX_STOP, 0, S_UNDO, TX_EXIT
    .byte TX_DUB_OFF, S_STATUS, TX_STOP, 0, S_UNDO, TX_EXIT
    .byte TX_NEW_REC, S_STATUS, TX_PLAY, TX_ONCE, S_UNDO, TX_EXIT
    .byte TX_DUB, S_TOGGLE, TX_STOP, 0, S_UNDO, TX_EXIT
    .byte TX_DUB_OFF, S_STATUS, TX_STOP, 0, S_UNDO, TX_EXIT
    .byte 0, S_STATUS, 0, 0, 0, TX_EXIT
class_looks:                        @ per class, per footswitch 0..2
    .byte LK_RED_OFF, LK_WHITE_OFF, LK_UNDO
    .byte LK_RED, LK_GREEN_OFF, LK_RED_OFF
    .byte LK_ORANGE_OFF, LK_GREEN_SLOW, LK_UNDO
    .byte LK_ORANGE, LK_GREEN, LK_UNDO
    .byte LK_RED_OFF, LK_GREEN_OFF, LK_UNDO
    .byte LK_ORANGE_OFF, LK_GREEN_SLOW, LK_UNDO
    .byte LK_ORANGE, LK_GREEN, LK_UNDO
    .byte LK_WHITE_OFF, LK_WHITE_OFF, LK_UNDO
.balign 4
looks:                              @ per look: its icon (an image index), its ring's colour (in ring_words) and how it shows
    .hword 0x78                     @ Icon_SwitchRed
    .byte RC_RED, LIT
    .hword 0x1ca                    @ Icon_SwitchDarkOrange
    .byte RC_ORANGE, BLINK
    .hword 0x9c                     @ Icon_SwitchRedOff
    .byte RC_RED, DIM
    .hword 0x1e0                    @ Icon_SwitchDarkOrangeOff
    .byte RC_ORANGE, DIM
    .hword 0x76                     @ Icon_SwitchWhiteOff
    .byte RC_WHITE, DIM
    .hword 0x1b6                    @ Icon_SwitchGreen
    .byte RC_GREEN, LIT
    .hword 0x1fb                    @ Icon_SwitchGreenOff
    .byte RC_GREEN, DIM
    .hword 0x115                    @ Icon_SwitchWhite
    .byte RC_WHITE, LIT
    .hword 0x1b6                    @ Icon_SwitchGreen
    .byte RC_GREEN, BLINK_SLOW
ring_words:                         @ per ring colour, the LED palette's (0x28dd8030) lit and dim words, 0x00BBGGRR
    .word 0xceff6b, 0x0c1007        @ White
    .word 0x0300ff, 0x02000c        @ Red
    .word 0x002dff, 0x000410        @ DarkOrange
    .word 0x00ff06, 0x000901        @ Green
other_images:                       @ the images the label layout hides, from the Home view + 0x24k, then 0
    .hword 0x2b0, 0x31c, 0x388, 0x460, 0x4cc, 0

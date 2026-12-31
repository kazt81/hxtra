@ more_snapshots.s - snapshots 4 to 9: two more banks on the snapshot footswitches. Bank A (snapshots 1-3), bank B (4-6) and bank
@ C (7-9) share the snapshot manager's three 0x260-byte records; the two banks not live wait in snaps_shadow and snaps_spare (SPARE
@ says which one is there), and a cross swaps the manager's with the target's and recalls the footswitch's snapshot through the
@ stock select. Snapshot BankSel picks how the footswitches cross: Hold (the default) holds back their presses and selects on the
@ click, in the bank a hold of FS1 (A), FS2 (B) or FS3 (C) points them at, which only a hold, their own select and a preset load
@ change; Tap flips between A and B on the lit one pressed again. A preset saved in bank B or C opens there: keys 0x64 and 0x66
@ mark it, and the load's end crosses once (snaps_load_end). tools/features/more_snapshots.py places the hooks.
@ A cross, and the reads that decide one, run under the DSP model's lock D, which stock select and HX Edit's Get edit buffer take
@ (the serializer in between), and so do every serializer here and keys 0x64's and 0x66's writers: none interleaves with a cross,
@ whichever task runs it. A select under that D holds back its posts to the editor (snaps_quiet), so none waits for a free event
@ block there.
.syntax unified
.thumb
.include "hxtra.inc"
.equ SELECT, 0x28de2f91             @ (manager, index): recalls a snapshot; its hook (snaps_selecting) runs first
.equ RESELECT, 103                  @ Reselect Snapshot: 0 the lit one recalls itself, else it goes back to PREV
.equ RECORD_INIT, 0x28de14b5        @ (manager, record, name): a record's defaults; takes the manager's lock itself
.equ RECORD_COPY, 0x28de12d5        @ (manager, to, from, 0): a record's sound as select's fill copies it; no lock, no valid byte
.equ LOCK, 0x28e24c01
.equ UNLOCK, 0x28e24bb1
.equ MEMCPY, 0x28e24c79
.equ MEMSET, 0x28e24b79
.equ REC, 0x260                     @ a snapshot record
.equ RECS, 0xc                      @ record 0, in the manager
.equ COLOUR, 0x254                  @ in a record: its colour, 0 the default
.equ NAME, 0x255                    @ its name
.equ VALID, 0x24b                   @ set once the snapshot holds a sound: select fills a record without it from the one left
.equ RENAMED, 0x24c                 @ set once it has a name of its own: the label shows the name, not a camera
.equ CUR, 0x743                     @ the current snapshot
.equ PREV, 0x744                    @ the one before it
.equ BUSY, 0x9a9                    @ set while select must not run; select returns 0 then
.equ MANAGER, 0x2812c630
.equ CUR_GET, 0x28de3751            @ (manager) -> the current snapshot: the stock reads the layout hooks stand in for
.equ COLOUR_GET, 0x28de2f81         @ (manager, k) -> record k's colour
.equ NAME_GET, 0x28de3865           @ (manager, k) -> record k's name
.equ RENAMED_GET, 0x28de3875        @ (manager, k) -> 1 when record k is renamed
.equ ICON, 0x2812ade8               @ the top view's snapshot icon (image widget): a camera, its number in a circle
.equ LABELS, 0x2812a4bc             @ the Home view's footswitch labels in Snapshot mode: the same cameras, 0x24 bytes apart
.equ LIST_CAMERA, 0x2812ba9c        @ the preset list's Knob 2 snapshot (its view 0x2812b42c + 0x670): the same cameras again
.equ LIST_CC_TEXTS, 0x28e3b658      @ the list's "CC69:000".."CC69:002" under it, 12 bytes apart, by the current snapshot
.equ TEXT_SET, 0x28e24bc1           @ (text widget, text, length): copies the text
.equ NUMBER_TEXT, 0x28daaf6d        @ (n, buffer): n in decimal
.equ FS_FUNCTIONS, 0x28128a74       @ each footswitch's function, two bytes apart
.equ FN_SNAPSHOT, 14                @ snapshot k for footswitch k: Snapshot mode; other modes keep stale cameras in LABELS
.equ WIDGET_LOCK, 0x28e24971
.equ WIDGET_UNLOCK, 0x28e24ae9
.equ REDRAW, 0x28db8509             @ (full, partial): the UI repaints; the layout code ends with (0, 1)
.equ FILL, 0x100017e9               @ (fb, x, y, w, h, colour, anchor)
.equ TEXT, 0x28db7aa5               @ (fb, text, length, x, y, font, colour, anchor, mode): mode 1 draws only the glyphs' pixels
.equ CONTROLLERS, 0x741             @ snapshot controllers: 7-byte entries at a record's +0x28, keyed by their first byte
.equ SWITCHES, 0x742                @ footswitch entries: 9 bytes at +0x1e8, keyed by their first byte
.equ FILE_KEY, 0x64                 @ bank B's key in the preset file (src/m4/preset_keys.s); stock uses 0..12
.equ FILE_KEY_C, 0x66               @ bank C's (0x65 is Preset LED Color's)
.equ FILE_LEN, 8 + 3 * REC          @ each one's bin16: "HX6B" or "HX9C", version, 3 spare, the three records
.equ STAGED, 3 * REC                @ snaps_staged, from snaps_shadow
.equ SPARE_AT, 6 * REC              @ snaps_spare, from snaps_shadow
.equ STAGED_C, 9 * REC              @ snaps_staged_c, from snaps_shadow
.equ DARK, 0x101010                 @ the digit on a lit camera's white circle; black would be the renderer's transparent
.equ MADE_B, 1                      @ in snaps_data: bank B is made since the preset loaded (bank A always is)
.equ SAVING, 2                      @ in snaps_data: a serializer has bank A in the manager while this bank (B or C) is the one heard
.equ VIEW, 4                       @ in snaps_data: the bank the snapshot footswitches select in on Hold, 0 A, 1 B or 2 C
.equ WRAP, 5                        @ in snaps_data: the select on its way is a next or previous past the bank's end
.equ VALUE, 2                       @ in WRAP instead: the select on its way is CC 69's value, 0..7 or 10..13
.equ STEP, 3                        @ in WRAP instead: a footswitch next or previous within the bank
.equ RELAYOUT, 7                    @ in snaps_data: the Home view's labels are to be laid out again; only ever stored whole
.equ PREV9, 8                       @ in snaps_data: the snapshot before the current one, bank * 3 + index, across the banks
.equ NONE, 0xff                     @ in PREV9: none since the preset loaded; from the layout's current snapshot reads: none lit
.equ SELECTED_BLOCK, 0x28df0281     @ the stock call the event hook stands in for: (out) -> the selected block
.equ PRESS, 1                       @ a key event's types
.equ CLICK, 3                       @ a release before a hold, posted after the release
.equ HOLD, 5                        @ after Hold Time
.equ FS1_CODE, 12                   @ codes 12..14 are footswitches 1..3 (9..11 touches on their caps)
.equ PENDING, 0x4f                  @ the handler's object: a press waits for its 30-tick timer
.equ PENDING_FS, 0x50               @ the footswitch it is (a word)
.equ IMMEDIATE, 0x6d                @ set while MIDI CC 49..53 press a footswitch: the press dispatches at once
.equ PRESSED, 0x78                  @ footswitch k pressed at +0x78 + k
.equ LISTS_GET, 0x28d96085          @ () -> the footswitch lists
.equ FS_LEARNING, 0x28dd87a1        @ (lists) -> set while Bypass Assign's learn waits for a footswitch
.equ CONTROLLERS_GET, 0x28d9608d    @ () -> the controllers
.equ CC_LEARNING, 0x28dde9ed        @ (controllers) -> set while Bypass Assign's or Controller Assign's learn waits
.equ FS_MODE, 0x15                  @ setting 21, Footswitch Mode
.equ SNAPSHOT_MODE, 3
.equ HOLD_SEL, 0                    @ Snapshot BankSel's Hold; 1 is Tap
.equ VIEW_IS, 0x28d96135            @ (view) -> 1 when it is the current view
.equ HOME_VIEW, 0
.equ TUNER_VIEW, 5
.equ HOME_GET, 0x28d960f5           @ () -> the Home view
.equ LAYOUT, 0x28dc87cd             @ (Home, 0): its labels for the Footswitch Mode, as the stomp toggle lays them out from the key task
.equ ENGINE_GET, 0x28d92a99         @ () -> the DSP index D's calls take (0 on the unit), as select (0x28de2fc6) and Get edit buffer pass it
.equ DSP_LOCK, 0x28e07845           @ (engine): D, the recursive ROM mutex at [DSP_MODEL] + 8 (0x28e1c56a in Get edit buffer)
.equ DSP_UNLOCK, 0x28e0785d         @ (engine): D let go once (0x28e1c5be)
.equ DSP_MODEL, 0x28449e78          @ the DSP model, 0 until the boot makes it: D's lock would write at address 8 then
.equ DSP_HELD, 9                    @ in snaps_data: 1 while snaps_saving holds D for its serializer, for snaps_saved to let it go
.equ HELD, 10                       @ in snaps_data: how many times the module holds D; only the task holding D writes it
.equ REPOST, 11                     @ in snaps_data: a select under the module's D had its post of 0x2102 held back
.equ LEDS, 12                       @ in snaps_data: the footswitch rings are to be refreshed (snaps_tick); only ever stored whole
.equ MADE_C, 16                     @ in snaps_data: bank C is made since the preset loaded
.equ SPARE, 17                      @ in snaps_data: the bank in snaps_spare; the other one not live is in snaps_shadow
.equ FILE_C, 18                     @ in snaps_data: bank C read from a file, waiting in snaps_staged_c (byte 6: bank B)
.equ MARKED, 24                     @ in snaps_data, a halfword per bank (A, B, C): Command Center slots 0..10 whose footswitch entries
                                    @ stock removed from the live bank since that bank last matched it (a new type, a copy, a restore)
.equ SLOTS, 11                      @ footswitch entries in a record, and the Command Center slots they can key
.equ INSTANT_SEND, 0x28de62dd       @ select's Command Center sends, for a slot whose values differ in the new snapshot: Instant,
.equ HOTKEY_SEND, 0x28de58f5        @ Hotkey,
.equ COMMAND_FIRE, 0x28de5cd5       @ NoteOn through the fire function,
.equ TOGGLE_SEND, 0x28de5869        @ and CC Togl's CC
.equ CC_VALUE_PATH, 0x28d9b63b      @ CC 69's select of the value (the manager getter, then select(manager, value))
.equ CC_OUT, 0x28d9b225             @ CC 69's exit for a value it ignores
.equ OPEN, 13                       @ in snaps_data: the bank (1 B, 2 C) the file being read was saved in, or the set edit buffer being
                                    @ read keeps live, PARSED once its parse went through with no select of 1..3 asked for during the
                                    @ load after it, or ASKED + 3..8 the snapshot
                                    @ (bank * 3 + index) CC 69 asked for during the load, for snaps_load_end; 0 otherwise
.equ PARSED, 4                      @ in OPEN, with the file's bank
.equ ASKED, 0x10                    @ in OPEN, with the snapshot
.equ MARK, 9                        @ in snaps_file_head and snaps_file_head_c: their first spare byte, the bank live at the save
.equ CC69_POST, 0x28df0685          @ (index): the event the MIDI task sends out as CC 69 = index (0x28d958f6); select's last call
.equ CROSSING, 14                   @ in snaps_data: while snaps_cross's select runs, 1 + the bank it selects in; byte 0 is still
                                    @ the bank being left
.equ EVENT_POST, 0x28d99821         @ (event, data): an event for the editor's notify listener; waits for a free block
.equ COLOUR_EV, 0x44119             @ the event stock's colour setter posts, the data the snapshot's index
.equ QUIET, 0x28d99729              @ (1 or 0): one more or one less (not below 0) on stock's count 0x281caa8c, which while above 0
                                    @ drops the editor's event posts 0x28d99820 and 0x28d99888, the ones that wait for a free block
.equ SELECTED, 0x28d99889           @ (): the editor's event 0x2102, which select posts last, after it lets D go (0x28de32d8)
.equ LED_REFRESH, 0x28dd0b3d        @ (the handler's object, 0): the footswitch rings, as the handler's events call it (0x28dd26cc)
.equ NODES, 0xc0                    @ in the footswitch lists: 5 footswitches' 8 nodes each, 0x38 bytes apart
.equ NODE, 0x38
.equ NODE_KIND, 9                   @ in a node: 1 a block's bypass
.equ NODE_BLOCK, 0xc
.equ NODE_LIT, 0x20                 @ lit, then the ring's colour in the next 3 bytes; the stomp toggle flips it, a save writes it
.equ BLOCK_STATE, 0x28e04515        @ (engine, block, out): out 1 when the block is bypassed, 0 when on, unwritten for no such block
.equ BLOCK_COLOUR, 0x28e0f0ed       @ (engine, block, 1, out): the block's ring colour, as the lists' block notice reads it
.equ RING_COLOUR, 0x28db7e1d        @ (colour, lit) -> the ring's 3 bytes

@ ---- USB: HX Edit's editor service gets command CMD (tools/usb_commands.py), the snapshot banks ----
@ Request params nil (or a map without 0x5c): read. {0x5c: n 0..8}: select snapshot n + 1 as MIDI CC 69 selects it (a cross, making
@ its bank, when n is in another bank). {0x5c: n, 0x6d: name}: rename snapshot n + 1 (10 characters kept, "" back to the default) in
@ the record that holds it, the manager's (through the stock rename, as HX Edit's) or the one where its bank waits (snaps_slot).
@ {0x5c: n, 0x5d: colour 0..11}: set snapshot n + 1's colour the same way (through the stock setter of HX Edit's command 0x62, or the
@ waiting record's byte); with 0x6d too, both. A rename or a colour selects nothing. Either way the reply's result is {0: bank B
@ exists, 1: the live bank 0 A, 1 B or 2 C, 2: the current snapshot 0..8, 3: [9 names, "" when not renamed or its bank not made],
@ 4: [9 colours, 0 the default or its bank not made], 5: bank C exists}; a build without bank C sends no key 5.
@ One colour for each name: an editor sends 0x5d only when key 4 is such a list, however many snapshots a build has.
.include "usb.inc"
.equ USB_REGISTER, 0x28e165f1       @ (command, &{first, then, 0}): the editor service's command table
.equ USB_NO_PARAMS, 0x28e19205      @ () -> 0: the commands' second step, unused
.equ USB_REPLY, 0x28e15b31          @ (stream, seq, status, result, [sp] its bytes): a whole reply
.equ SNAP_RENAME, 0x28de3889        @ (manager, index, name): the stock rename (HX Edit's 0x28e1c040): named, 10 characters, an event
.equ SNAP_UNNAME, 0x28de38c9        @ (manager, index): the stock default name again
.equ UI_1, 0x28d9615d               @ the three calls HX Edit's rename makes after it
.equ UI_2, 0x28d961dd
.equ UI_3, 0x28d9625d
.equ SNAP_COLOUR, 0x28de2f55        @ (manager, index, colour): the stock setter (HX Edit's 0x28e1c064): the byte, an event
.equ COLOURS, 12                    @ 0..11, what the unit's colour menu and HX Edit's command 0x62 take
.equ STRNCPY, 0x28daadb1            @ (dst, src, n): zero-filled
.equ NAME_LEN, 10

snaps_usb_register:                 @ after the editor registers its commands at boot: CMD too
    push {r4, lr}
    sub sp, #16
    adr.w r0, snaps_usb_cmd
    orr r0, r0, #1
    ldr r1, =USB_NO_PARAMS
    movs r2, #0
    str r0, [sp, #4]
    str r1, [sp, #8]
    str r2, [sp, #12]
    movs r0, #CMD
    add r1, sp, #4
    ldr r3, =USB_REGISTER
    blx r3
    add sp, #16
    pop {r4, pc}

snaps_usb_cmd:                      @ r0 the editor's stream, r1 the request {+0 bytes, +4 count, +8 the params' offset, +0xc seq}
    push {r4-r11, lr}
    sub sp, #20                     @ [sp] the reply's bytes, [sp, #4] the name, 11 bytes, [sp, #16] the colour
    mov r4, r0
    mov r5, r1
    ldr r6, [r5]
    ldr r7, [r5, #4]
    add r7, r6                      @ the end
    ldr r0, [r5, #8]
    add r6, r0                      @ the params
    mvn r8, #0                      @ the snapshot: none
    movs r9, #0                     @ the name
    movs r10, #0                    @ its bytes
    mvn r0, #0
    str r0, [sp, #16]               @ the colour: none
    cmp r6, r7
    bhs 8f                          @ no params: read
    ldrb r0, [r6], #1
    cmp r0, #0xc0
    beq 8f                          @ nil: read
    and r1, r0, #0xf0
    cmp r1, #0x80
    bne 9f
    and r11, r0, #0xf               @ the map's entries
1:  cmp r11, #0
    beq 7f
    cmp r6, r7
    bhs 9f
    ldrb r3, [r6], #1               @ a key: a positive fixint
    cmp r3, #0x80
    bhs 9f
    cmp r6, r7
    bhs 9f
    ldrb r0, [r6], #1
    cmp r0, #0x80
    blo 4f                          @ a positive fixint
    cmp r0, #0xcc
    bne 2f
    cmp r6, r7
    bhs 9f
    ldrb r0, [r6], #1               @ a uint8
    b 4f
2:  and r1, r0, #0xe0
    cmp r1, #0xa0
    bne 3f
    and r1, r0, #0x1f               @ a fixstr
    b 5f
3:  cmp r0, #0xd9                   @ a str8
    it ne
    cmpne r0, #0xc4                 @ or a bin8
    bne 9f
    cmp r6, r7
    bhs 9f
    ldrb r1, [r6], #1
    b 5f
4:  cmp r3, #0x5c
    it eq
    moveq r8, r0
    cmp r3, #0x5d
    it eq
    streq r0, [sp, #16]
    b 6f
5:  cmp r3, #0x5d
    beq 9f                          @ a colour that is not a number
    add r2, r6, r1
    cmp r2, r7
    bhi 9f
    cmp r3, #0x6d
    itt eq
    moveq r9, r6
    moveq r10, r1
    mov r6, r2
6:  sub r11, r11, #1
    b 1b
7:  cmn r8, #1
    bne 71f
    cmp r9, #0
    bne 9f                          @ a name without a snapshot
    ldr r0, [sp, #16]
    cmn r0, #1
    bne 9f                          @ or a colour without one
    b 8f
71: cmp r8, #9
    bhs 9f                          @ not 0..8
    ldr r0, [sp, #16]
    cmn r0, #1
    beq 73f
    cmp r0, #COLOURS
    bhs 9f                          @ refused before a rename beside it is made
73: cmp r9, #0
    bne 72f
    cmn r0, #1
    bne 74f
    ldr r0, =MANAGER                @ select, as CC 69's value does
    mov r1, r8
    adr.w r2, snaps_data
    bl snaps_value
    b 8f
72: cmp r10, #NAME_LEN
    it hi
    movhi r10, #NAME_LEN
    add r0, sp, #4
    mov r1, r9
    mov r2, r10
    ldr r3, =MEMCPY
    blx r3
    add r0, sp, #4
    movs r1, #0
    strb r1, [r0, r10]
    mov r0, r8
    add r1, sp, #4
    mov r2, r10
    bl snaps_usb_rename
    cmp r0, #0
    bne 9f
    ldr r0, [sp, #16]
    cmn r0, #1
    beq 8f
74: ldr r1, [sp, #16]
    mov r0, r8
    bl snaps_usb_colour
    cmp r0, #0
    bne 9f
8:  bl snaps_usb_pack
    str r0, [sp]
    mov r0, r4
    ldrh r1, [r5, #0xc]
    movs r2, #0
    adr.w r3, snaps_usbbuf
    ldr r12, =USB_REPLY
    blx r12
    b 0f
9:  mvn r0, #2                      @ the editor's error reply
0:  add sp, #20
    pop {r4-r11, pc}

snaps_post:                         @ (event, snapshot index): the event stock's write of a record posts, the index its data
    push {r1, lr}
    mov r1, sp
    ldr r3, =EVENT_POST
    blx r3
    pop {r1, pc}

snaps_usb_rename:                   @ (n 0..8, name, its bytes) -> 0, or 1 for a snapshot of a bank the preset doesn't have
    push {r4-r10, lr}
    mov r4, r1
    mov r6, r2
    mov r1, r0
    bl snaps_split
    mov r5, r1                      @ its index
    mov r8, r3                      @ its bank
    adr.w r7, snaps_data
    bl snaps_dsp_lock               @ under D no cross swaps the banks while this decides and writes
    mov r9, r0
    ldrb r0, [r7]
    cmp r0, r8
    bne 3f
    mov r0, r9                      @ the live bank: as HX Edit renames, without D (the rename posts to the editor)
    bl snaps_dsp_unlock
    ldr r0, =MANAGER
    mov r1, r5
    cbz r6, 1f
    mov r2, r4
    ldr r3, =SNAP_RENAME
    blx r3
    b 2f
1:  ldr r3, =SNAP_UNNAME
    blx r3
2:  ldr r3, =UI_1
    blx r3
    ldr r3, =UI_2
    blx r3
    ldr r3, =UI_3
    blx r3
    movs r0, #0
    pop {r4-r10, pc}
3:  mov r0, r8                      @ a bank not live, where it waits (snaps_slot), once made (bank A always is)
    bl snaps_made
    cbz r0, 6f
    mov r0, r8
    bl snaps_slot
    mov.w r1, #REC
    mla r5, r5, r1, r0
    cmp r6, #0
    ite ne
    movne r0, #1
    moveq r0, #0
    strb.w r0, [r5, #RENAMED]       @ "" keeps the text, unnamed: the cameras show, and the read gives ""
    cbz r6, 7f
    addw r0, r5, #NAME
    mov r1, r4
    movs r2, #NAME_LEN
    ldr r3, =STRNCPY
    blx r3
7:  movs r10, #0
    b 8f
6:  movs r10, #1
8:  mov r0, r9
    bl snaps_dsp_unlock
    mov r0, r10
    pop {r4-r10, pc}

snaps_usb_colour:                   @ (n 0..8, colour 0..11) -> 0, or 1 as snaps_usb_rename. The rings and the labels again
    push {r4-r10, lr}               @ (snaps_tick): neither the setter's event nor HX Edit's UI calls redraw a ring
    mov r4, r1
    mov r1, r0
    bl snaps_split
    mov r5, r1                      @ its index
    mov r8, r3                      @ its bank
    adr.w r7, snaps_data
    bl snaps_dsp_lock               @ under D no cross swaps the banks while this decides and writes
    mov r9, r0
    ldrb r0, [r7]
    cmp r0, r8
    bne 3f
    movs r0, #1                     @ the live bank, still under D: the stock setter with its post held back (QUIET), as
    ldr r3, =QUIET                  @ snaps_quiet does for select
    blx r3
    ldr r0, =MANAGER
    mov r1, r5
    mov r2, r4
    ldr r3, =SNAP_COLOUR
    blx r3
    movs r0, #0
    ldr r3, =QUIET
    blx r3
    mov r0, r9
    bl snaps_dsp_unlock
    ldr r0, =COLOUR_EV
    mov r1, r5
    bl snaps_post
    ldr r3, =UI_1                   @ the two calls HX Edit's command 0x62 makes after it
    blx r3
    ldr r3, =UI_3
    blx r3
    b 7f
3:  mov r0, r8                      @ a bank not live, where it waits (snaps_slot), once made (bank A always is)
    bl snaps_made
    cbz r0, 6f
    mov r0, r8
    bl snaps_slot
    mov.w r1, #REC
    mla r5, r5, r1, r0
    strb.w r4, [r5, #COLOUR]
    mov r0, r9
    bl snaps_dsp_unlock
7:  movs r0, #1                     @ the footswitches may show any bank (Hold)
    strb r0, [r7, #LEDS]
    strb r0, [r7, #RELAYOUT]
    movs r0, #0
    pop {r4-r10, pc}
6:  mov r0, r9
    bl snaps_dsp_unlock
    movs r0, #1
    pop {r4-r10, pc}

snaps_usb_pack:                     @ -> r0 the bytes of snaps_usbbuf: the reply's map, read under D (no cross or serializer between)
    push {r4-r10, lr}
    sub sp, #16                     @ the nine colours, gathered as the names are
    bl snaps_dsp_lock
    mov r10, r0
    adr.w r4, snaps_usbbuf
    adr.w r7, snaps_data
    ldr r8, =MANAGER
    movs r0, #0x86                  @ fixmap, 6
    strb r0, [r4], #1
    movs r0, #1                     @ 0: bank B exists
    movs r1, #0
    bl snaps_usb_made
    movs r0, #1
    strb r0, [r4], #1
    ldrb r0, [r7]
    strb r0, [r4], #1
    movs r0, #2
    strb r0, [r4], #1
    ldrb r0, [r7]
    add.w r0, r0, r0, lsl #1
    ldrb.w r1, [r8, #CUR]
    add r0, r1
    strb r0, [r4], #1
    movs r0, #3
    strb r0, [r4], #1
    movs r0, #0x99                  @ fixarray, 9
    strb r0, [r4], #1
    movs r5, #0
1:  mov r1, r5                      @ snapshot r5's index and bank
    bl snaps_split
    mov.w r2, #REC
    mul r1, r1, r2
    ldrb r2, [r7]
    cmp r3, r2
    bne 2f
    add.w r6, r8, #RECS             @ the live bank: the manager's
    add r6, r1
    b 3f
2:  mov r0, r3                      @ a bank not live, where it waits (snaps_slot), or none when it is not made
    bl snaps_made
    mov r6, r0
    cbz r0, 3f
    mov r0, r3
    bl snaps_slot
    add.w r6, r0, r1
3:  movs r0, #0                     @ its colour
    cbz r6, 31f
    ldrb.w r0, [r6, #COLOUR]
    cmp r0, #0x7f
    it hi
    movhi r0, #0                    @ a byte from a file that is no positive fixint
31: mov r1, sp
    strb r0, [r1, r5]
    movs r9, #0                     @ the name's bytes
    cbz r6, 5f
    ldrb.w r0, [r6, #RENAMED]
    cbz r0, 5f
    addw r6, r6, #NAME
4:  cmp r9, #NAME_LEN
    beq 5f
    ldrb r0, [r6, r9]
    cbz r0, 5f
    add r9, r9, #1
    b 4b
5:  orr r0, r9, #0xa0               @ fixstr
    strb r0, [r4], #1
    mov r0, r4
    mov r1, r6
    mov r2, r9
    cmp r9, #0
    beq 6f
    ldr r3, =MEMCPY
    blx r3
6:  add r4, r9
    adds r5, #1
    cmp r5, #9
    bne 1b
    movs r0, #4                     @ 4: the nine colours
    strb r0, [r4], #1
    movs r0, #0x99                  @ fixarray, 9
    strb r0, [r4], #1
    mov r0, r4
    mov r1, sp
    movs r2, #9
    ldr r3, =MEMCPY
    blx r3
    adds r4, #9
    movs r0, #2                     @ 5: bank C exists
    movs r1, #5
    bl snaps_usb_made
    mov r0, r10
    bl snaps_dsp_unlock
    adr.w r0, snaps_usbbuf
    subs r0, r4, r0
    add sp, #16
    pop {r4-r10, pc}

snaps_usb_made:                     @ (bank, key; r4 where the reply goes on) the key, then whether the bank is made, as a bool
    strb r1, [r4], #1
    push {r3, lr}
    bl snaps_made
    pop {r3, lr}
    cmp r0, #0
    ite ne
    movne r0, #0xc3                 @ true
    moveq r0, #0xc2                 @ false
    strb r0, [r4], #1
    bx lr

.ltorg
.balign 4
snaps_usbbuf:                       @ the bank command's reply, 121 bytes at most: the map's byte, keys 0..2 (6), the names
    .space 0x7c                     @ (2 + 9 x 11), the colours (2 + 9) and key 5 (2)

snaps_select:                       @ the footswitch functions' call of select (manager, index): snapshot k, next and previous
    adr.w r2, snaps_data
    ldrb r3, [r2, #WRAP]
    cmp r3, #STEP
    beq snaps_step
    cmp r3, #0
    bne snaps_wrap
    cmp r1, #2
    bhi snaps_stock
    push {r0, r1, r2, lr}
    bl snaps_hold_sel
    mov r3, r0
    pop {r0, r1, r2, lr}
    cbnz r3, snaps_held
    adr.w r12, snaps_tap            @ Tap: decided under D
    b snaps_locked
snaps_stock:
    ldr r12, =SELECT
    bx r12
snaps_held:                         @ Hold: snapshot k's press selects nothing; its click does (snaps_click)
    movs r0, #0
    bx lr

snaps_tap:                          @ (manager, index) on Tap, under D: the lit one flips the bank, another is stock select
    adr.w r2, snaps_data
    ldrb r3, [r2]                   @ the footswitches on the live bank, where a switch to Hold then finds them
    strb r3, [r2, #VIEW]
    ldrb.w r2, [r0, #CUR]
    cmp r2, r1
    bne snaps_quiet
    ldrb.w r2, [r0, #BUSY]
    cmp r2, #0
    beq snaps_flip
    b snaps_quiet

snaps_locked:                       @ (manager, index; r12 a routine of them ending in select or snaps_cross) -> its result: the
    push {r0, r1, r4, lr}           @ routine under D, so what it reads (bytes 0 and 1, CUR, BUSY) is no serializer's flip to
    bl snaps_dsp_lock               @ bank A, and what it decides runs before the next serializer
    mov r4, r0
    ldm sp, {r0, r1}
    orr r12, r12, #1
    blx r12
    str r0, [sp]
    mov r0, r4
    bl snaps_dsp_unlock_post
    pop {r0, r1, r4, pc}

snaps_dsp_lock:                     @ () -> r0 1 with D taken, 0 before the boot makes the DSP model (no lock); keeps r1-r3 and r12
    push {r1, r2, r3, r4, r12, lr}
    ldr r0, =DSP_MODEL
    ldr r0, [r0]
    cbz r0, snaps_dsp_lock_done
    ldr r3, =ENGINE_GET
    blx r3
    ldr r3, =DSP_LOCK
    blx r3
    adr.w r1, snaps_data
    ldrb r0, [r1, #HELD]
    adds r0, #1
    strb r0, [r1, #HELD]
    movs r0, #1
snaps_dsp_lock_done:
    pop {r1, r2, r3, r4, r12, pc}

snaps_dsp_unlock:                   @ (r0 what snaps_dsp_lock returned): D let go if it was taken; keeps r1-r3 and r12
    cbz r0, snaps_dsp_unlock_none
    push {r1, r2, r3, r4, r12, lr}
    adr.w r1, snaps_data
    ldrb r0, [r1, #HELD]
    subs r0, #1
    strb r0, [r1, #HELD]
    ldr r3, =ENGINE_GET
    blx r3
    ldr r3, =DSP_UNLOCK
    blx r3
    pop {r1, r2, r3, r4, r12, pc}
snaps_dsp_unlock_none:
    bx lr

snaps_dsp_unlock_post:              @ (r0 what snaps_dsp_lock returned): D let go, then the post of 0x2102 a select under it held
    push {r4, lr}                   @ back, so the editor hears of the select once, from outside D, as select itself posts it
    adr.w r3, snaps_data
    ldrb r4, [r3, #REPOST]
    movs r2, #0
    strb r2, [r3, #REPOST]
    bl snaps_dsp_unlock
    cbz r4, snaps_dsp_unlock_post_done
    ldr r3, =SELECTED
    blx r3
snaps_dsp_unlock_post_done:
    pop {r4, pc}

snaps_quiet:                        @ (manager, index) -> select's result: every select under the module's D, with stock's count
    adr.w r2, snaps_data            @ up around it (QUIET), as select puts it up around its own copy of an unused record
    ldrb r3, [r2, #HELD]            @ (0x28de3296..0x28de32c4): no post of select's waits for a free event block while the module
    cmp r3, #0                      @ holds D. Before the boot makes the DSP model the module holds none: stock select as is
    beq snaps_stock
    push {r4, r5, r6, lr}
    mov r4, r0
    mov r5, r1
    movs r0, #1
    ldr r3, =QUIET
    blx r3
    mov r0, r4
    mov r1, r5
    ldr r3, =SELECT
    blx r3
    mov r6, r0
    movs r0, #0
    ldr r3, =QUIET
    blx r3
    adr.w r2, snaps_data
    ldrb r3, [r2, #SAVING]
    cbnz r3, snaps_quiet_done       @ a serializer's flip, which the editor is not told of
    ldrb.w r3, [r4, #BUSY]
    cbnz r3, snaps_quiet_done       @ refused: only a load sets BUSY, under D, so select found it set
    cmp r6, #0
    blt snaps_quiet_done            @ failed before its post (0x28de3272, 0x28de36d0, 0x28de371a)
    movs r3, #1
    strb r3, [r2, #REPOST]
snaps_quiet_done:
    mov r0, r6
    pop {r4, r5, r6, pc}

snaps_step:                         @ (manager, index, snaps_data) a next or previous within the bank: stock
    movs r3, #0
    strb r3, [r2, #WRAP]
    b snaps_stock

snaps_action_select:                @ the snapshot action's call of select (manager, index): Hold, stock (the lit one does what
    push {r0, r1, r2, lr}           @ Reselect Snapshot says, within the bank); Tap, as a press
    bl snaps_hold_sel
    mov r3, r0
    pop {r0, r1, r2, lr}
    cmp r3, #0
    bne snaps_stock
    b snaps_select

snaps_cc_select:                    @ MIDI CC 69's call of select (manager, index): stock, bar a value 0..7 or 10..13 or a next or
                                    @ previous past the bank's end
    adr.w r2, snaps_data
    ldrb r3, [r2, #WRAP]
    cmp r3, #VALUE
    beq snaps_value
    cmp r3, #STEP
    beq snaps_step
    cmp r3, #0
    beq snaps_stock

snaps_wrap:                        @ (manager, index, snaps_data): the first or last of the next bank this preset has
    movs r3, #0
    strb r3, [r2, #WRAP]
    adr.w r12, snaps_wrap_locked
    b snaps_locked
snaps_wrap_locked:                  @ (manager, index), under D: index 0 a next, to the next bank made, 2 a previous, to the one
    cmp r1, #2                      @ before it, of the banks the footswitches reach (A, B and C on Hold, A and B on Tap); with
    bhi snaps_quiet                 @ none, stock select, which wraps within the bank
    push {r0, r1, r5, lr}
    bl snaps_hold_sel
    adds r5, r0, #2                 @ the banks reached
    adr.w r0, snaps_data
    ldrb r3, [r0]
    movs r2, #2                     @ the two other banks, in turn
snaps_wrap_next:
    ldr r1, [sp, #4]
    cmp r1, #0
    ite eq
    addeq r3, #1
    addne r3, #2
    cmp r3, #3
    it hs
    subhs r3, #3
    cmp r3, r5
    bhs snaps_wrap_skip
    mov r0, r3
    bl snaps_made
    cbnz r0, snaps_wrap_found
snaps_wrap_skip:
    subs r2, #1
    bne snaps_wrap_next
    pop {r0, r1, r5, lr}
    b snaps_quiet
snaps_wrap_found:
    pop {r0, r1, r5, lr}
snaps_cc_cross:                     @ (manager, index, -, bank)
    ldrb.w r2, [r0, #BUSY]
    cmp r2, #0
    bne snaps_quiet
    ldrb.w r2, [r0, #CUR]
    b snaps_cross

snaps_value:                        @ (manager, value, snaps_data): CC 69's value from any bank
    movs r3, #0
    strb r3, [r2, #WRAP]
    adr.w r12, snaps_value_locked
    b snaps_locked
snaps_value_locked:                 @ (manager, value), under D: 0..7 snapshots 1..8 and 10 snapshot 9, in their bank; 11..13 point the
    cmp r1, #11                     @ footswitches at bank A, B or C on Hold, as a hold does, and select nothing
    bhs snaps_value_view
    cmp r1, #10
    it eq
    moveq r1, #8
    push {r0, lr}
    bl snaps_split
    pop {r0, lr}
    adr.w r2, snaps_data
    ldrb r2, [r2]
    cmp r2, r3
    beq snaps_quiet                 @ the live bank's: stock select
    b snaps_cc_cross
snaps_value_view:
    push {r1, lr}
    bl snaps_hold_sel
    pop {r1, lr}
    cbz r0, snaps_value_none        @ Tap: the footswitches select in the live bank
    subs r1, #11
    cmp r1, #2
    bhi snaps_value_none
    adr.w r2, snaps_data
    ldrb r3, [r2, #VIEW]
    cmp r3, r1
    beq snaps_value_none
    strb r1, [r2, #VIEW]
    movs r3, #1                     @ the rings and the labels from the key task (snaps_tick): CC 69 runs in the request task
    strb r3, [r2, #LEDS]
    strb r3, [r2, #RELAYOUT]
snaps_value_none:
    movs r0, #0
    bx lr

snaps_split:                        @ (-, n) -> r1 n's index in its bank, r3 the bank; keeps r0 and r2
    movs r3, #0
snaps_split_more:
    cmp r1, #3
    it lo
    bxlo lr
    subs r1, #3
    adds r3, #1
    b snaps_split_more

snaps_made:                         @ (bank) -> r0 non-zero when it is made since the preset loaded (bank A always is); keeps r1-r3
    cbz r0, snaps_made_a
    adr.w r12, snaps_data
    cmp r0, #1
    ite eq
    ldrbeq.w r0, [r12, #MADE_B]
    ldrbne.w r0, [r12, #MADE_C]
    bx lr
snaps_made_a:
    movs r0, #1
    bx lr

snaps_slot:                         @ (bank) -> r0 where that bank's records wait while it is not live; keeps r1 and r12
    adr.w r2, snaps_data
    ldrb r2, [r2, #SPARE]
    cmp r0, r2
    adr.w r0, snaps_temp
    add.w r0, r0, #REC              @ snaps_shadow, past snaps_temp: an adr reaches snaps_temp from further
    it eq
    addeq.w r0, r0, #SPARE_AT
    bx lr

snaps_cc_more:                      @ in place of CC 69's cmp r1, #9 and its branch out for any other value (r1 the value): 9 back to
    cmp r1, #9                      @ its previous; 10..13 to the value's select, which snaps_cc_value marks; others out, as stock
    it eq
    bxeq lr
    sub.w r3, r1, #10
    cmp r3, #3
    ite ls
    ldrls r3, =CC_VALUE_PATH
    ldrhi r3, =CC_OUT
    bx r3

snaps_next_cur:                    @ in place of footswitch next's read of the current snapshot (manager): marks a wrap past a bank,
    ldrb.w r0, [r0, #CUR]           @ else a step, so snaps_select tells it from a press of snapshot k
    cmp r0, #2
    beq snaps_mark
    b snaps_mark_step

snaps_prev_cur:                     @ in place of footswitch previous's read: marks a wrap past a bank's first, else a step
    ldrb.w r0, [r0, #CUR]
    cmp r0, #0
    beq snaps_mark
snaps_mark_step:
    movs r2, #STEP
    b snaps_mark_as

snaps_cc_value:                     @ in place of CC 69's manager getter before its select of the value: marks it
    ldr r0, =MANAGER
    movs r2, #VALUE
    b snaps_mark_as

snaps_cc_wrap:                      @ in place of CC 69's manager getter where next leaves 3 or previous leaves 1: marks the wrap
    ldr r0, =MANAGER
snaps_mark:
    movs r2, #1
snaps_mark_as:
    adr.w r1, snaps_data
    strb r2, [r1, #WRAP]
    bx lr

snaps_flip:                         @ the lit one again on Tap: bank B from bank A, else bank A; then select(index) from the record
    adr.w r3, snaps_data            @ the sound came from
    ldrb r3, [r3]
    cmp r3, #0
    ite eq
    moveq r3, #1
    movne r3, #0
snaps_flip_to:                      @ (manager, index, -, bank): a cross to the same index in that bank
    mov r2, r1
snaps_cross:                        @ (manager, index, the index being left, the bank to go to): under D from the bank's making to
    push {r3-r11, lr}               @ byte 0's change, then the manager lock around the swap, so D before it, as select takes them
    mov r4, r0
    mov r5, r1
    mov r11, r2
    bl snaps_dsp_lock
    mov r8, r0
    adr.w r6, snaps_data
    ldr r0, [sp]                    @ the bank
    bl snaps_made
    cbnz r0, snaps_ready
    ldr r0, [sp]                    @ not made since the preset loaded: three default records, which snaps_own gives a sound
    bl snaps_slot
    mov r10, r0
    movs r1, #0
    movw r2, #3 * REC
    ldr r3, =MEMSET
    blx r3
    movs r7, #0
snaps_init:
    mov.w r2, #REC
    mla r1, r2, r7, r10
    ldr r2, [sp]                    @ named SNAPSHOT 4..6 or 7..9
    add.w r2, r2, r2, lsl #1
    add r2, r7
    subs r2, #3
    adr.w r3, snaps_names
    add.w r2, r3, r2, lsl #4
    mov r0, r4
    ldr r3, =RECORD_INIT
    blx r3
    adds r7, #1
    cmp r7, #3
    bne snaps_init
    ldr r0, [sp]
    cmp r0, #1
    ite eq
    moveq r1, #MADE_B
    movne r1, #MADE_C
    movs r0, #1
    strb r0, [r6, r1]
snaps_ready:
    add.w r0, r4, #4
    ldr r3, =LOCK
    blx r3
    ldr r0, [sp]
    bl snaps_slot
    mov r10, r0                     @ where the bank waits, and where the bank left will
    ldr r1, [sp]
    cbz r1, snaps_owned
    bl snaps_own
snaps_owned:
    ldrb r1, [r6, #SPARE]
    ldr r0, [sp]
    cmp r0, r1
    itt eq
    ldrbeq r1, [r6]
    strbeq r1, [r6, #SPARE]
    mov r1, r10
    bl snaps_swap
    mov r1, r10
    ldr r2, [sp]                    @ the bank coming in
    bl snaps_match
    cmp r5, #0                      @ j, another index: its record stands in for the old one while select runs
    ite eq
    moveq r7, #1
    movne r7, #0
    mov r0, r7
    bl snaps_record
    mov r9, r0
    adr.w r0, snaps_temp
    mov r1, r9
    bl snaps_copy
    mov.w r2, #REC                  @ the record just swapped out holds the sound being left, with its edits
    mla r1, r2, r11, r10
    mov r0, r9
    bl snaps_copy
    strb.w r7, [r4, #CUR]           @ so select sees a change from j: it diffs, or copies into an unused record, from there
    add.w r0, r4, #4
    ldr r3, =UNLOCK
    blx r3
    ldr r0, [sp]                    @ the bank coming in, for select's CC 69 out
    adds r0, #1
    strb r0, [r6, #CROSSING]
    mov r0, r4
    mov r1, r5
    bl snaps_quiet
    mov r10, r0
    movs r0, #0
    strb r0, [r6, #CROSSING]
    add.w r0, r4, #4
    ldr r3, =LOCK
    blx r3
    mov r0, r9
    adr.w r1, snaps_temp
    bl snaps_copy
    strb.w r5, [r4, #PREV]          @ the previous snapshot is the new one: the one before it is in the bank left
    ldrb r0, [r6]
    add.w r1, r0, r0, lsl #1
    add r1, r11
    strb r1, [r6, #PREV9]           @ and PREV9 the snapshot left, where select's hook stored j
    ldr r0, [sp]
    strb r0, [r6]
    cbnz r0, snaps_flipped
    movs r1, #7                     @ back in bank A: the top icon (bit 0), the labels (bit 1) and the preset list's (bit 2) redrawn
    strb r1, [r6, #3]
snaps_flipped:
    add.w r0, r4, #4
    ldr r3, =UNLOCK
    blx r3
    mov r0, r8
    bl snaps_dsp_unlock
    bl snaps_hold_sel
    cbnz r0, snaps_crossed
    ldrb r0, [r6]                   @ Tap: the footswitches follow the live bank, where a switch to Hold then finds them
    strb r0, [r6, #VIEW]
snaps_crossed:
    movs r0, #1                     @ the rings and the labels again once the cross is whole (snaps_tick): select's own, from
    strb r0, [r6, #LEDS]            @ another task, may have read the records and banks halfway
    strb r0, [r6, #RELAYOUT]
    movs r0, #0
    movs r1, #1
    ldr r3, =REDRAW
    blx r3
    mov r0, r10
    pop {r3-r11, pc}

snaps_loaded:                       @ before the preset parser fills the records: bank A, and banks B and C from the file or anew;
    push {r4, lr}                   @ the footswitches on bank A, no previous snapshot
    adr.w r0, snaps_armed           @ a press made before the load selects nothing in it
    movs r1, #0
    str r1, [r0]
    adr.w r0, snaps_data
    ldrb r4, [r0, #VIEW]
    strb r1, [r0, #VIEW]
    strh r1, [r0, #MARKED]          @ all banks come from the file, matched as saved
    strh r1, [r0, #MARKED + 2]
    strh r1, [r0, #MARKED + 4]
    movs r1, #NONE
    strb r1, [r0, #PREV9]
    movs r1, #2                     @ bank C waits in snaps_spare, bank B in snaps_shadow
    strb r1, [r0, #SPARE]
    ldrb r1, [r0]
    cmp r1, #0
    it ne
    movne r1, #7
    lsls r1, r1, #24                @ bank B or C was live: the cameras must be drawn again (byte 3, bits 0..2)
    str r1, [r0]
    ldrb r1, [r0, #FILE_C]
    strb r1, [r0, #MADE_C]
    cbz r1, snaps_loaded_b
    movs r2, #0                     @ the file's bank C, read with its section 10
    strb r2, [r0, #FILE_C]
    adr.w r0, snaps_shadow
    add.w r1, r0, #STAGED_C
    add.w r0, r0, #SPARE_AT
    movw r2, #3 * REC
    ldr r3, =MEMCPY
    blx r3
    adr.w r0, snaps_data
snaps_loaded_b:
    ldrb r1, [r0, #6]
    cbz r1, snaps_loaded_done
    movs r2, #0                     @ the file's bank B
    strb r2, [r0, #6]
    movs r2, #1
    strb r2, [r0, #MADE_B]
    adr.w r0, snaps_shadow
    add.w r1, r0, #STAGED
    movw r2, #3 * REC
    ldr r3, =MEMCPY
    blx r3
snaps_loaded_done:                  @ stock lays the labels out after the load; the tick does too if Hold had them off bank A
    cbz r4, snaps_loaded_out
    bl snaps_hold_sel
    cbz r0, snaps_loaded_out
    adr.w r0, snaps_data
    movs r1, #1
    strb r1, [r0, #LEDS]
    strb r1, [r0, #RELAYOUT]
snaps_loaded_out:
    pop {r4, pc}

snaps_parsed:                       @ before the call that follows the parser in a preset change's load, which it reaches only when
    adr.w r0, snaps_data            @ the parse went through (0x28deb86c): a file saved in bank B or C is to open there
    ldrb r1, [r0, #OPEN]
    subs r2, r1, #1
    cmp r2, #1
    it ls
    orrls r1, r1, #PARSED
    strb r1, [r0, #OPEN]
    bx lr

snaps_load_pending:                 @ before the load's select of a snapshot asked for while it ran (0x28deb8a0, MIDI CC 69's value):
    adr.w r0, snaps_data            @ 0..2 select 1..3, which win over the file's bank; select does nothing for a value above 2, so
    cmp r1, #10                     @ 3..7 and 10 are kept for the load's end, which crosses to 4..9; for the others (8 and 9 next
    beq snaps_load_pending_nine     @ and previous, 11..13 a bank for the footswitches) the mark stands
    cmp r1, #7
    bhi snaps_load_pending_done
    cmp r1, #3
    bhs snaps_load_pending_asked
    movs r1, #0
    b snaps_load_pending_store
snaps_load_pending_nine:
    movs r1, #8
snaps_load_pending_asked:
    orr r1, r1, #ASKED
snaps_load_pending_store:
    strb r1, [r0, #OPEN]
snaps_load_pending_done:
    bx lr

snaps_load_end:                     @ after a preset change's whole load (0x28df2360), under its D: a file saved in bank B or C, its
    push {r4-r8, lr}                @ parse through, crosses to that bank on the current snapshot as the lit one tapped would, or CC
    adr.w r4, snaps_data            @ 69's 3..7 or 10 asked for during the load to that snapshot of bank B or C (made anew if the file
    ldrb r0, [r4, #OPEN]            @ has none); the footswitches on that bank, the previous snapshot still none. Select's 0x2102
    movs r1, #0                     @ goes out as every cross's, once the module lets D go, the load's D still held, as stock's own
    strb r1, [r4, #OPEN]            @ select in the load posts it (0x28deb8a0)
    ldrb r1, [r4]
    cbnz r1, snaps_load_end_out
    tst r0, #ASKED
    bne snaps_load_end_asked
    tst r0, #PARSED
    beq snaps_load_end_out
    and r5, r0, #3
    mov r0, r5
    bl snaps_made
    cbz r0, snaps_load_end_out
    ldr r0, =MANAGER
    ldrb.w r6, [r0, #CUR]
    b snaps_load_end_cross
snaps_load_end_asked:
    and r1, r0, #0xf
    bl snaps_split
    mov r5, r3
    mov r6, r1
snaps_load_end_cross:
    bl snaps_dsp_lock
    mov r8, r0
    ldr r0, =MANAGER
    mov r1, r6
    mov r2, r5
    bl snaps_cross_now
    strb r5, [r4, #VIEW]
    mov r0, r8
    bl snaps_dsp_unlock_post
snaps_load_end_out:
    pop {r4-r8, pc}

snaps_buffer_start:                 @ before set edit buffer's call of 0x28df1fa4 in 0x28df2038, under its D: OPEN is this buffer's,
    adr.w r0, snaps_data            @ from pk_buffer's START and key 0x64 or its KEEP, or none when the buffer has no snapshots to parse
    movs r1, #0
    strb r1, [r0, #OPEN]
    bx lr

snaps_buffer_end:                   @ after it, still under its D, r4 its result as the chain keeps it: a buffer that went through and
    adr.w r0, snaps_data            @ opens in bank B or C (KEEP with that bank live, or key 0x64 marked) crosses there, as a load's
    ldrb r1, [r0, #OPEN]            @ end does
    cmp r4, #0
    it lt
    movlt r1, #0
    subs r2, r1, #1
    cmp r2, #1
    it ls
    orrls r1, r1, #PARSED
    strb r1, [r0, #OPEN]
    b snaps_load_end

snaps_match:                        @ (r4 the manager, the outgoing bank's records, the incoming bank) after a swap: the incoming
    add.w r0, r4, #RECS             @ bank's controller entries as the outgoing bank's, which were live, wherever their keys differ
                                    @ (an assignment made meanwhile); its footswitch entries in the live bank's order, by key
                                    @ (snaps_match_switches), with the incoming bank's marks
snaps_match_bank:                   @ (to, from: three records each, the bank whose marks apply; r4 the manager): to in step with
    push {r4-r10, lr}               @ from, the live bank; that bank's marks cleared
    adr.w r10, snaps_data
    add.w r10, r10, r2, lsl #1
    ldrh.w r9, [r10, #MARKED]
    ldrb.w r7, [r4, #CONTROLLERS]
    cmp r7, #64
    it hi
    movhi r7, #64
    ldrb.w r8, [r4, #SWITCHES]
    cmp.w r8, #SLOTS
    it hi
    movhi.w r8, #SLOTS
    mov r4, r0
    mov r5, r1
    movs r6, #3
snaps_match_record:
    add.w r0, r4, #0x28
    add.w r1, r5, #0x28
    mov r2, r7
    movs r3, #7
    bl snaps_match_entries
    add.w r0, r4, #0x1e8
    add.w r1, r5, #0x1e8
    mov r2, r8
    mov r3, r9
    bl snaps_match_switches
    add.w r4, r4, #REC
    add.w r5, r5, #REC
    subs r6, #1
    bne snaps_match_record
    movs r1, #0
    strh.w r1, [r10, #MARKED]       @ that bank is in step with the live one now: nothing in it is stale
    pop {r4-r10, pc}

snaps_match_switches:               @ (to, from, count, marked): to's footswitch entries in from's order: from's entry i's key
    push {r4-r11, lr}               @ found in to, where its slot is not marked, keeps to's entry (its values for its snapshot);
    mov r4, r0                      @ a key not in to, or marked, takes from's; past count, to's own stay
    mov r5, r1
    mov r6, r2
    mov r7, r3
    adr.w r8, snaps_temp
    movs r9, #0
snaps_switch:
    add.w r10, r9, r9, lsl #3
    add.w r1, r4, r10
    cmp r9, r6
    bhs snaps_switch_take
    add.w r1, r5, r10
    ldrb r0, [r1]
    cmp r0, #SLOTS
    bhs snaps_switch_take
    lsr.w r2, r7, r0
    tst r2, #1
    bne snaps_switch_take
    movs r11, #0
snaps_switch_find:
    add.w r2, r11, r11, lsl #3
    ldrb r3, [r4, r2]
    cmp r3, r0
    beq snaps_switch_found
    add.w r11, r11, #1
    cmp.w r11, #SLOTS
    bne snaps_switch_find
    b snaps_switch_take
snaps_switch_found:
    add.w r1, r4, r2
snaps_switch_take:
    add.w r0, r8, r10
    movs r2, #9
snaps_switch_byte:
    ldrb r3, [r1], #1
    strb r3, [r0], #1
    subs r2, #1
    bne snaps_switch_byte
    add.w r9, r9, #1
    cmp.w r9, #SLOTS
    bne snaps_switch
    mov r0, r4
    mov r1, r8
    movs r2, #9 * SLOTS
    ldr r3, =MEMCPY
    blx r3
    pop {r4-r11, pc}

snaps_removing:                     @ before stock removes a slot's footswitch entries from the manager's records (manager, slot):
    cmp r1, #SLOTS                  @ the banks not live still have the old ones
    it hs
    bxhs lr
    movs r2, #1
    lsls r2, r1
    adr.w r0, snaps_data
    ldrh r3, [r0, #MARKED]
    orrs r3, r2
    strh r3, [r0, #MARKED]
    ldrh r3, [r0, #MARKED + 2]
    orrs r3, r2
    strh r3, [r0, #MARKED + 2]
    ldrh r3, [r0, #MARKED + 4]
    orrs r3, r2
    strh r3, [r0, #MARKED + 4]
    ldrb r2, [r0]                   @ the live bank keeps none
    add.w r0, r0, r2, lsl #1
    movs r3, #0
    strh r3, [r0, #MARKED]
    bx lr

snaps_send_instant:                 @ in place of select's Command Center sends: none while a serializer's flips run (SAVING), so
    ldr r12, =INSTANT_SEND          @ a save or HX Edit's read in bank B sends nothing; stock's otherwise, with select's r0..r3
    b snaps_send
snaps_send_hotkey:
    ldr r12, =HOTKEY_SEND
    b snaps_send
snaps_send_fire:
    ldr r12, =COMMAND_FIRE
    b snaps_send
snaps_send_toggle:
    ldr r12, =TOGGLE_SEND
snaps_send:
    push {r0, r1}
    adr.w r0, snaps_data
    ldrb r1, [r0, #SAVING]
    cmp r1, #0
    pop {r0, r1}
    it eq
    bxeq r12
    bx lr

snaps_cc69_out:                     @ select's CC 69 out (index): the value CC 69 in takes, 3..5 for 4..6, 6 and 7 for 7 and 8, 10
    adr.w r1, snaps_data            @ for 9 (8 is next); a save's flips send none
    ldrb r2, [r1, #SAVING]
    cbnz r2, snaps_cc69_out_none
    ldrb r2, [r1]
    ldrb r3, [r1, #CROSSING]
    cbz r3, snaps_cc69_out_bank
    subs r2, r3, #1
snaps_cc69_out_bank:
    add.w r2, r2, r2, lsl #1
    add r0, r2
    cmp r0, #8
    it eq
    moveq r0, #10
    ldr r12, =CC69_POST
    bx r12
snaps_cc69_out_none:
    bx lr

snaps_match_entries:                @ (to, from, count, size): entry i from from where its first byte differs
    cbz r2, snaps_matched
    push {r4, r5}
snaps_match_entry:
    ldrb r4, [r0]
    ldrb r5, [r1]
    cmp r4, r5
    beq snaps_match_next
    movs r4, #0
snaps_match_byte:
    ldrb r5, [r1, r4]
    strb r5, [r0, r4]
    adds r4, #1
    cmp r4, r3
    bne snaps_match_byte
snaps_match_next:
    add r0, r3
    add r1, r3
    subs r2, #1
    bne snaps_match_entry
    pop {r4, r5}
snaps_matched:
    bx lr

.thumb_func
.global snaps_key_write
snaps_key_write:                    @ preset_keys.s's writer for key 0x64 (stream): bank B after the map; -> the keys written
    movs r1, #1
    adr.w r2, snaps_file_head
    b snaps_key_bank
.thumb_func
.global snaps_key_write_c
snaps_key_write_c:                  @ and for key 0x66: bank C
    movs r1, #2
    adr.w r2, snaps_file_head_c
snaps_key_bank:                     @ (stream, bank, its key's head) -> 1 with the bank written, 0 for a bank this preset has not
    push {r4, r5, r6, r7, r8, lr}   @ made (a stock file). Under D from its read of byte 0 to its last write: the serializer before
    mov r4, r0                      @ it has let D go, and a cross must not swap the records it copies
    mov r6, r1
    mov r7, r2
    bl snaps_dsp_lock
    mov r8, r0
    ldr r5, =MANAGER + RECS         @ the bank live: the manager's records
    adr.w r0, snaps_data
    ldrb r0, [r0]
    cmp r0, r6
    beq snaps_key_put
    mov r0, r6
    bl snaps_made
    cbz r0, snaps_key_skip
    mov r0, r6
    bl snaps_slot
    mov r5, r0
snaps_key_put:
    mov r1, r7
    movs r2, #12
    bl snaps_file_put
    mov r1, r5
    movw r2, #3 * REC
    bl snaps_file_put
    movs r7, #1
    b snaps_key_written
snaps_key_skip:
    movs r7, #0
snaps_key_written:
    mov r0, r8
    bl snaps_dsp_unlock
    mov r0, r7
    pop {r4, r5, r6, r7, r8, pc}

snaps_file_put:                     @ (r4 the stream, r1 bytes, r2 length): the stream's write(context, bytes, length)
    ldr r0, [r4]
    ldr r3, [r4, #4]
    bx r3

.thumb_func
.global snaps_key_found
snaps_key_found:                    @ preset_keys.s's finder for key 0x64 (key, data, length): "HX6B", version 1, into snaps_staged
    push {r4, r5, r6, lr}
    movs r6, #6
    adr.w r4, snaps_file_head
    mov.w r5, #STAGED
    b snaps_key_check
.thumb_func
.global snaps_key_found_c
snaps_key_found_c:                  @ and for key 0x66: "HX9C", version 1, into snaps_staged_c
    push {r4, r5, r6, lr}
    movs r6, #FILE_C
    adr.w r4, snaps_file_head_c
    movw r5, #STAGED_C
snaps_key_check:                    @ (key, data, length; r4 the key's head, r5 where it is staged from snaps_shadow, r6 its byte in
    adr.w r3, snaps_data            @ snaps_data, set once it is staged)
    cmn r0, #1                      @ START: a file is being read
    ittt eq
    moveq r0, #0
    strbeq r0, [r3, r6]
    strbeq r0, [r3, #OPEN]
    beq snaps_key_none
    cmn r0, #2                      @ KEEP: a set edit buffer (0x15) without our keys, which its parse would leave without the bank
    beq snaps_key_keep
    ldrb.w r12, [r4]
    cmp r0, r12
    bne snaps_key_none
    movw r0, #FILE_LEN
    cmp r2, r0
    bne snaps_key_none
    adds r4, #4                     @ its magic and version
    movs r2, #0
snaps_key_head_byte:
    ldrb r0, [r1, r2]
    ldrb.w r12, [r4, r2]
    cmp r0, r12
    bne snaps_key_none
    adds r2, #1
    cmp r2, #5
    bne snaps_key_head_byte
    ldrb r2, [r1, #5]               @ the mark: the bank live at the save, 1 B or 2 C; an older file's 0, and any value a later one
    subs r0, r2, #1                 @ may add, open in A
    cmp r0, #1
    it ls
    strbls r2, [r3, #OPEN]
    adds r1, #8
    adr.w r0, snaps_shadow
    add r0, r5
    movw r2, #3 * REC
    ldr r3, =MEMCPY
    blx r3
    adr.w r3, snaps_data
    movs r1, #1
    strb r1, [r3, r6]
snaps_key_none:
    pop {r4, r5, r6, pc}
snaps_key_keep:                     @ (r5 where the bank is staged from snaps_shadow, r6 its byte) the bank as the preset has it now,
    bl snaps_dsp_lock               @ staged as a file's would be, for snaps_loaded; under D, so no cross swaps the records it copies
    mov r4, r0
    subs r0, r6, #6
    ite eq
    moveq r0, #1                    @ the bank: B for byte 6, else C
    movne r0, #2
    adr.w r3, snaps_data
    ldrb r2, [r3]
    strb r2, [r3, #OPEN]            @ the live bank: the buffer goes back to it (snaps_buffer_end)
    cmp r0, r2
    ldr r1, =MANAGER + RECS         @ live: the manager's records
    beq snaps_key_keep_copy
    mov r2, r0
    bl snaps_made
    cbz r0, snaps_key_keep_done     @ not made: the preset has none
    mov r0, r2
    bl snaps_slot                   @ else where it waits
    mov r1, r0
snaps_key_keep_copy:
    adr.w r0, snaps_shadow
    add r0, r5
    movw r2, #3 * REC
    ldr r3, =MEMCPY
    blx r3
    adr.w r3, snaps_data
    movs r0, #1
    strb r0, [r3, r6]
snaps_key_keep_done:
    mov r0, r4
    bl snaps_dsp_unlock
    pop {r4, r5, r6, pc}

snaps_paint:                        @ after the top view's paint (framebuffer, view): the live bank's number over its snapshot icon's
    movs r1, #1
    adr.w r2, snaps_top
    adr.w r3, snaps_data
    ldrb r3, [r3]
    b snaps_cameras_paint

snaps_list_paint:                   @ after the preset list's paint (framebuffer, view): the live bank's number over Knob 2's icon
    movs r1, #4
    adr.w r2, snaps_list
    adr.w r3, snaps_data
    ldrb r3, [r3]
    b snaps_cameras_paint

snaps_home_paint:                   @ after the Home view's paint (framebuffer, view): over its footswitch labels', for the bank shown
    ldr r3, =FS_FUNCTIONS
    ldrb r3, [r3]
    cmp r3, #FN_SNAPSHOT
    it ne
    bxne lr
    mov r12, lr
    bl snaps_viewed
    mov lr, r12
    adr.w r2, snaps_data
    cmp r3, #0
    ite eq
    ldrbeq r3, [r2]                 @ the live bank
    ldrbne r3, [r2, #VIEW]          @ the bank the footswitches select in
    movs r1, #2
    adr.w r2, snaps_labels

snaps_cameras_paint:                @ r0 the framebuffer, r1 this paint's bit in byte 3, r2 its cameras, ending in 0, r3 the bank
    push {r3-r9, lr}
    mov r4, r0
    mov r5, r1
    mov r6, r2
    mov r9, r3
    adr.w r7, snaps_data
    ldrb r1, [r7, #3]
    tst r1, r5
    it eq
    cmpeq r9, #0
    beq snaps_cameras_done
    ldr r3, =WIDGET_LOCK
    blx r3
    movs r8, #0
    ldrb r0, [r7, #3]
    tst r0, r5
    beq snaps_cameras_draw
    bic r0, r0, r5
    strb r0, [r7, #3]
    movs r8, #1
    mov r0, r6
snaps_cameras_dirty:
    ldr r1, [r0], #4
    cbz r1, snaps_cameras_draw
    ldrb r2, [r1, #0x1d]            @ a hidden one is a renamed snapshot's: its erase would black out the name over it
    cmp r2, #0
    beq snaps_cameras_dirty
    ldr r1, [r1, #0x20]             @ its node: the paint draws it only while the node's byte 0x24 is set
    movs r2, #1
    strb.w r2, [r1, #0x24]
    b snaps_cameras_dirty
snaps_cameras_draw:
    cmp.w r9, #0
    beq snaps_cameras_unlock
snaps_cameras_each:
    ldr r0, [r6], #4
    cbz r0, snaps_cameras_unlock
    bl snaps_camera
    b snaps_cameras_each
snaps_cameras_unlock:
    ldr r3, =WIDGET_UNLOCK
    blx r3
    cmp.w r8, #0
    beq snaps_cameras_done
    movs r0, #0                     @ the stock cameras are drawn on the next paint
    movs r1, #1
    ldr r3, =REDRAW
    blx r3
snaps_cameras_done:
    pop {r3-r9, pc}

snaps_camera:                       @ (camera, r4 the framebuffer, r9 the bank): 4..9 over a visible stock camera's 1..3, where its
    push {r4-r7, lr}                @ image puts it
    sub sp, #28                     @ 0..16 the stack arguments, 20 the digit
    mov r5, r0
    ldrb r0, [r5, #0x1d]            @ visible
    cmp r0, #0
    beq snaps_camera_done
    ldr r0, [r5]                    @ its image
    adr.w r1, snaps_images
    movs r6, #0
snaps_camera_find:
    ldrh.w r2, [r1, r6, lsl #1]
    cmp r2, r0
    beq snaps_camera_found
    adds r6, #1
    cmp r6, #9
    bne snaps_camera_find
    b snaps_camera_done
snaps_camera_found:
    movs r1, #3
    udiv r7, r6, r1                 @ its style: 0 white, 1 red, 2 lit
    mls r6, r7, r1, r6
    mla r6, r9, r1, r6
    adds r6, #'1'
    strh r6, [sp, #20]              @ with its NUL: the renderer draws to the NUL, using the length only to spot 0 or 1
    ldrb r0, [r5, #0x1c]            @ the anchor: column (x at the left, centre, right) and row (y at the bottom, middle, top)
    udiv r2, r0, r1
    mls r1, r2, r1, r0
    ldr r3, [r5, #0x14]
    mul r1, r1, r3
    ldr r0, [r5, #0xc]
    sub.w r6, r0, r1, lsr #1        @ the camera's left
    ldr r3, [r5, #0x18]
    mul r2, r2, r3
    ldr r0, [r5, #0x10]
    sub.w r5, r0, r2, lsr #1        @ and bottom; its digit's rows are 6..26, inside the circle at 16..42 across [verified offline]
    movs r0, #22
    str r0, [sp]
    movs r0, #0
    cmp r7, #2
    it eq
    mvneq r0, #0xff000000           @ a lit camera's circle is white
    str r0, [sp, #4]
    movs r0, #0
    str r0, [sp, #8]                @ anchor 0: x, y the bottom left corner
    mov r0, r4
    add.w r1, r6, #22
    add.w r2, r5, #6
    movs r3, #16
    ldr r12, =FILL
    blx r12
    adds r0, r5, #1                 @ hx28_boldFont's digits ink rows 5..25 of the cell
    str r0, [sp]
    movs r0, #2
    str r0, [sp, #4]
    ldr r0, =DARK
    cmp r7, #2
    it ne
    mvnne r0, #0xff000000
    str r0, [sp, #8]
    movs r0, #1                     @ anchor 1: x the centre, y the bottom; mode 1: the glyphs' pixels only
    str r0, [sp, #12]
    str r0, [sp, #16]
    mov r0, r4
    add r1, sp, #20
    movs r2, #1
    add.w r3, r6, #29
    ldr r12, =TEXT
    blx r12
snaps_camera_done:
    add sp, #28
    pop {r4-r7, pc}

snaps_saving:                       @ before a preset serializer: D until snaps_saved, so no cross runs while it reads the records;
    push {r3, lr}                   @ in bank B or C, bank A live, as a load takes the blocks' live values for its snapshot, and
    bl snaps_dsp_lock               @ SAVING, the bank to come back to, from before this flip until after the flip back
    adr.w r1, snaps_data
    strb r0, [r1, #DSP_HELD]
    ldrb r2, [r1]
    adr.w r3, snaps_file_head       @ the bank this serializer's file opens in, for keys 0x64's and 0x66's writers after it
    strb r2, [r3, #MARK]
    adr.w r3, snaps_file_head_c
    strb r2, [r3, #MARK]
    cbz r2, snaps_saving_a
    strb r2, [r1, #SAVING]
    ldr r0, =MANAGER
    movs r1, #0
    bl snaps_flip_now
    bl snaps_lights
snaps_saving_a:                     @ bank A live: the banks made that wait are written as they are, so each one is in step with A
    push {r4-r6, lr}                @ first, as a cross to it would bring it; else a slot reassigned meanwhile keeps its old entry
    ldr r4, =MANAGER                @ there after a reload, which clears the marks. The bank the save comes back to was live: its
    add.w r0, r4, #4                @ cross back matches it. The manager's lock after D, as a cross takes them
    ldr r3, =LOCK
    blx r3
    movs r5, #1
snaps_saving_bank:
    adr.w r0, snaps_data
    ldrb r0, [r0, #SAVING]
    cmp r0, r5
    beq snaps_saving_next
    mov r0, r5
    bl snaps_made
    cbz r0, snaps_saving_next
    mov r0, r5
    bl snaps_slot
    add.w r1, r4, #RECS
    mov r2, r5
    bl snaps_match_bank
snaps_saving_next:
    adds r5, #1
    cmp r5, #3
    bne snaps_saving_bank
    add.w r0, r4, #4
    ldr r3, =UNLOCK
    blx r3
    pop {r4-r6, lr}
snaps_saving_done:
    pop {r3, pc}

snaps_saved:                        @ after it: bank B or C again, then D let go; keeps r4 and r5, the serializer's result in its chain
    push {r3, lr}
    adr.w r1, snaps_data
    ldrb r2, [r1, #SAVING]
    cbz r2, snaps_saved_done
    ldr r0, =MANAGER
    mov r1, r2
    bl snaps_flip_now
    bl snaps_lights
    adr.w r1, snaps_data
    movs r2, #0
    strb r2, [r1, #SAVING]
snaps_saved_done:
    ldrb r0, [r1, #DSP_HELD]
    movs r2, #0
    strb r2, [r1, #DSP_HELD]
    bl snaps_dsp_unlock
    pop {r3, pc}

.balign 4
snaps_data:                         @ 0 the live bank, 1 MADE_B, 2 SAVING, 3 cameras to redraw, 4 VIEW, 5 WRAP, 6 bank B read from
    .byte 0, 0, 0, 0, 0, 0, 0, 0    @ a file, 7 RELAYOUT, 8 PREV9, 9 DSP_HELD, 10 HELD, 11 REPOST, 12 LEDS, 13 OPEN, 14 CROSSING,
    .byte NONE, 0, 0, 0, 0, 0, 0, 0 @ 15 spare, 16 MADE_C, 17 SPARE, 18 FILE_C, 19..23 spare, 24..29 MARKED (A, B, C), 30..31 spare
    .byte 0, 2, 0, 0, 0, 0, 0, 0
    .byte 0, 0, 0, 0, 0, 0, 0, 0

snaps_lights:                       @ after a serializer's flip: each block's footswitch ring as its state now. The footswitch lists
    push {r4-r7, lr}                @ hear of a block select switched only once D is let go (0x28ddb116 sets lit and colour from the
    sub sp, #12                     @ state), so the serializer would write the bank left's rings with the bank live's blocks
    ldr r3, =LISTS_GET
    blx r3
    add.w r4, r0, #NODES
    add.w r7, r4, #40 * NODE
snaps_lights1:
    ldrb r0, [r4, #NODE_KIND]
    cmp r0, #1
    bne snaps_lights_next
    movs r5, #0xff
    strb r5, [sp, #4]
    ldr r3, =ENGINE_GET
    blx r3
    ldr r1, [r4, #NODE_BLOCK]
    add r2, sp, #4
    ldr r3, =BLOCK_STATE
    blx r3
    ldrb r5, [sp, #4]
    cmp r5, #1
    bhi snaps_lights_next           @ still 0xff: a block the DSP model doesn't have
    clz r5, r5
    lsrs r5, r5, #5
    movs r0, #0
    str r0, [sp, #8]
    ldr r3, =ENGINE_GET
    blx r3
    ldr r1, [r4, #NODE_BLOCK]
    movs r2, #1
    add r3, sp, #8
    ldr r12, =BLOCK_COLOUR
    blx r12
    ldrb r0, [sp, #8]
    mov r1, r5
    ldr r3, =RING_COLOUR
    blx r3
    strb r5, [r4, #NODE_LIT]
    ldrh r1, [r0]
    ldrb r2, [r0, #2]
    strh r1, [r4, #NODE_LIT + 1]
    strb r2, [r4, #NODE_LIT + 3]
snaps_lights_next:
    adds r4, #NODE
    cmp r4, r7
    bne snaps_lights1
    add sp, #12
    pop {r4-r7, pc}

snaps_flip_now:                    @ (manager, bank): a cross to it on the current snapshot; select allowed for it, as the load path
    mov r2, r1                      @ allows its own
    ldrb.w r1, [r0, #CUR]
snaps_cross_now:                    @ (manager, index, bank): the same for a cross to index in that bank
    push {r3-r7, lr}
    mov r4, r0
    mov r3, r2                      @ the bank, for snaps_cross
    ldrb.w r6, [r4, #BUSY]
    ldrb.w r5, [r4, #PREV]
    adr.w r7, snaps_data
    ldrb r7, [r7, #PREV9]
    movs r2, #0
    strb.w r2, [r4, #BUSY]
    ldrb.w r2, [r4, #CUR]           @ the index being left
    bl snaps_cross
    strb.w r5, [r4, #PREV]          @ the save's two flips leave the previous snapshot as it was, in both forms, and so does a load
    adr.w r0, snaps_data
    strb r7, [r0, #PREV9]
    strb.w r6, [r4, #BUSY]
    pop {r3-r7, pc}

snaps_swap:                         @ (r4 the manager, a bank's records waiting) the manager's three records and those trade places
    push {r4-r6, lr}
    add.w r4, r4, #RECS
    mov r5, r1
    movs r6, #3
snaps_swap1:
    adr.w r0, snaps_temp
    mov r1, r4
    bl snaps_copy
    mov r0, r4
    mov r1, r5
    bl snaps_copy
    mov r0, r5
    adr.w r1, snaps_temp
    bl snaps_copy
    add.w r4, r4, #REC
    add.w r5, r5, #REC
    subs r6, #1
    bne snaps_swap1
    pop {r4-r6, pc}

snaps_record:                       @ (index) -> its record in the manager (r4)
    mov.w r1, #REC
    mla r0, r0, r1, r4
    adds r0, #RECS
    bx lr

snaps_copy:                         @ (to, from): a record
    mov.w r2, #REC
    ldr r3, =MEMCPY
    bx r3

snaps_own:                          @ (r0 the records of the bank coming in, waiting; r4 the manager, r6 snaps_data) each unmarked one
    push {r4-r8, lr}                @ gets bank A's sound at its index, marked: else select refills it from the one left each visit
    mov r5, r0
    ldrb r0, [r6]
    cbz r0, snaps_own_live
    movs r0, #0                     @ bank A waits
    bl snaps_slot
    mov r6, r0
    b snaps_own_from
snaps_own_live:
    add.w r6, r4, #RECS
snaps_own_from:
    ldr.w r8, =RECORD_COPY
    movs r7, #3
snaps_own_record:
    ldrb.w r0, [r5, #VALID]
    cbnz r0, snaps_own_next
    mov r0, r4
    mov r1, r5
    mov r2, r6
    movs r3, #0
    blx r8
    movs r0, #1
    strb.w r0, [r5, #VALID]
snaps_own_next:
    add.w r5, r5, #REC
    add.w r6, r6, #REC
    subs r7, #1
    bne snaps_own_record
    pop {r4-r8, pc}

snaps_event:                        @ in place of the footswitch event handler's call of the selected block's getter (out), which every
    push {r3-r7, lr}                @ event reaches, r4 the event {1 key, code, -, -, type} and r5 the handler's object: the getter's
    ldr r3, =SELECTED_BLOCK         @ result, after FS1..3's presses, clicks and holds
    blx r3
    mov r6, r0
    ldrb r0, [r4]
    cmp r0, #1
    bne snaps_event_done
    ldrb r7, [r4, #1]
    subs r7, #FS1_CODE
    cmp r7, #3
    bhs snaps_event_done            @ footswitch k (r7)
    ldr r0, [r4, #4]
    cmp r0, #PRESS
    beq snaps_press
    cmp r0, #CLICK
    it ne
    cmpne r0, #HOLD
    bne snaps_event_done
    adr.w r1, snaps_armed
    ldrb r0, [r1, r7]
    cmp r0, #0
    beq snaps_event_done
    movs r0, #0
    strb r0, [r1, r7]
    mov r0, r7
    bl snaps_gate
    cmp r0, #0
    beq snaps_event_done
    ldr r1, [r4, #4]
    mov r0, r7
    cmp r1, #HOLD
    beq snaps_key_hold
    bl snaps_click
    b snaps_event_done
snaps_key_hold:
    bl snaps_hold
    b snaps_event_done
snaps_press:                        @ armed while it is a lone press, as stock reads the same state next (0x28dd1a24..0x28dd1a5a)
    adr.w r1, snaps_armed
    movs r0, #0
    strb r0, [r1, r7]
    mov r0, r7
    bl snaps_gate
    cmp r0, #0
    beq snaps_event_done
    bl snaps_learning
    cmp r0, #0
    bne snaps_event_done
    ldrb r0, [r5, #IMMEDIATE]
    cbnz r0, snaps_press_now
    ldrb r0, [r5, #PENDING]
    cbz r0, snaps_arm
    ldr r0, [r5, #PENDING_FS]
    cmp r0, r7
    beq snaps_arm                   @ the same switch again inside its window: stock dispatches it once, while held
    cmp r0, #3
    bhs snaps_arm
    adds r1, r5, r0
    ldrb r1, [r1, #PRESSED]
    cbz r1, snaps_arm               @ the other was let go inside its window and selected on its click: this is no combo
    adr.w r1, snaps_armed           @ another switch held inside its window: stock switches to Preset mode (FS1+FS2, FS2+FS3)
    movs r2, #0                     @ or drops both (FS1+FS3), so neither selects
    strb r2, [r1, r0]
    b snaps_event_done
snaps_arm:
    adr.w r1, snaps_armed
    movs r0, #1
    strb r0, [r1, r7]
    b snaps_event_done
snaps_press_now:                    @ MIDI CC 49..51: a tap on the press, when stock dispatches it, whatever posts its release
    mov r0, r7
    bl snaps_click
snaps_event_done:
    mov r0, r6
    pop {r3-r7, pc}

snaps_learning:                     @ () -> r0 non-zero while a learn waits: the dispatch then gives the press to it and selects
    push {r3, lr}                   @ nothing (0x28dd14a8..0x28dd14be)
    ldr r3, =LISTS_GET
    blx r3
    ldr r3, =FS_LEARNING
    blx r3
    cbnz r0, snaps_learning_done
    ldr r3, =CONTROLLERS_GET
    blx r3
    ldr r3, =CC_LEARNING
    blx r3
snaps_learning_done:
    pop {r3, pc}

snaps_gate:                         @ (k) -> r0 1 when footswitch k selects snapshot k (Snapshot mode), Snapshot BankSel is Hold, and
    push {r4, lr}                   @ the tuner is not open (a press there only leaves it)
    ldr r1, =FS_FUNCTIONS
    ldrb.w r1, [r1, r0, lsl #1]
    cmp r1, #FN_SNAPSHOT
    bne snaps_gate_no
    movs r0, #TUNER_VIEW
    ldr r3, =VIEW_IS
    blx r3
    cmp r0, #0
    bne snaps_gate_no
    movs r0, #FS_MODE
    movs r1, #SNAPSHOT_MODE
    movs r2, #0
    bl hxtra_setting_get
    cmp r0, #SNAPSHOT_MODE
    bne snaps_gate_no
    bl snaps_hold_sel
    pop {r4, pc}
snaps_gate_no:
    movs r0, #0
    pop {r4, pc}

snaps_hold_sel:                     @ () -> r0 1 when Snapshot BankSel is Hold, which a unit that never stored it reads
    push {r3, lr}
    movs r0, #SETTING_MORE_SNAPSHOTS_BANK_SWITCH
    movs r1, #SETTING_MORE_SNAPSHOTS_BANK_SWITCH_MAX
    movs r2, #SETTING_MORE_SNAPSHOTS_BANK_SWITCH_DEFAULT
    bl hxtra_setting_get
    cmp r0, #HOLD_SEL
    ite eq
    moveq r0, #1
    movne r0, #0
    pop {r3, pc}

snaps_click:                        @ (k) a click of footswitch k in Hold mode: snapshot k of the bank the footswitches select in; in
    push {r4, r5, r6, lr}           @ the live bank stock select, bar the lit one going back to another bank; then the footswitches
    mov r5, r0                      @ select in the bank now live. Under D throughout: a serializer waits for it, and it for one
    bl snaps_dsp_lock
    mov r6, r0
    adr.w r0, snaps_data
    ldrb r0, [r0, #SAVING]
    cmp r0, #0
    bne snaps_click_shown           @ a serializer's flip: byte 0 is not the bank heard, and the records are the ones it reads
    ldr r4, =MANAGER
    ldrb.w r0, [r4, #BUSY]
    cbnz r0, snaps_click_stock      @ select refuses it
    bl snaps_viewed
    mov r1, r5
    cbz r3, snaps_click_live
    adr.w r3, snaps_data
    ldrb r3, [r3, #VIEW]
    b snaps_click_cross
snaps_click_live:
    ldrb.w r0, [r4, #CUR]
    cmp r0, r5
    bne snaps_click_stock
    bl snaps_back
    cbz r0, snaps_click_stock
snaps_click_cross:                  @ r1 the index, r3 the bank, not the live one
    mov r0, r4
    ldrb.w r2, [r4, #CUR]
    bl snaps_cross
    b snaps_click_done
snaps_click_stock:
    mov r0, r4
    mov r1, r5
    bl snaps_quiet
snaps_click_done:
    adr.w r0, snaps_data
    ldrb r1, [r0]
    ldrb r2, [r0, #VIEW]
    cmp r1, r2
    beq snaps_click_shown
    strb r1, [r0, #VIEW]
    movs r1, #1                     @ refreshed and laid out by snaps_tick, in the key task: CC 49..51 click from the request task
    strb r1, [r0, #LEDS]
    strb r1, [r0, #RELAYOUT]
snaps_click_shown:
    mov r0, r6
    bl snaps_dsp_unlock_post
    pop {r4, r5, r6, pc}

snaps_back:                         @ -> r0 1, r1 its index and r3 its bank when Reselect Snapshot goes back and the previous snapshot
    push {r4, lr}                   @ is in another bank, else r0 0 (stock select goes back within the bank, to PREV)
    movs r0, #RESELECT
    mvn r1, #0
    movs r2, #0
    bl hxtra_setting_get
    cbz r0, snaps_back_done
    adr.w r2, snaps_data
    ldrb r1, [r2, #PREV9]
    movs r0, #0
    cmp r1, #8
    bhi snaps_back_done             @ none since the preset loaded
    bl snaps_split
    ldrb r4, [r2]
    cmp r3, r4
    it ne
    movne r0, #1
snaps_back_done:
    pop {r4, pc}

snaps_hold:                         @ (k) a hold of footswitch k in Hold mode: FS1 points the footswitches at bank A, FS2 at
    adr.w r1, snaps_data            @ bank B, FS3 at bank C; the labels and the rings (on the next tick) show that bank, none lit
                                    @ unless it is the live one
    ldrb r2, [r1, #VIEW]
    cmp r0, r2
    it eq
    bxeq lr
    strb r0, [r1, #VIEW]
    movs r2, #1
    strb r2, [r1, #LEDS]
    b snaps_relayout

snaps_viewed:                       @ -> r3 0 while the footswitches select in the live bank (on Tap, which ignores VIEW, or VIEW the
    push {r0, r1, r12, lr}          @ live bank), else 1 with VIEW's records waiting (snaps_slot), 2 with VIEW not made yet (its
    bl snaps_hold_sel               @ defaults); keeps r0, r1 and r12
    movs r3, #0
    cbz r0, snaps_viewed_done
    adr.w r2, snaps_data
    ldrb r0, [r2, #VIEW]
    ldrb r1, [r2]
    cmp r0, r1
    beq snaps_viewed_done
    bl snaps_made
    movs r3, #1
    cbnz r0, snaps_viewed_done
    movs r3, #2
snaps_viewed_done:
    pop {r0, r1, r12, pc}

snaps_tick:                         @ after the footswitch tick (event, the handler's object), in the key task: a refresh of the
    push {r4, lr}                   @ rings and a layout that are due; both wait between a serializer's flips, whose flip back asks
    mov r4, r1                      @ again, and the rings while the tuner is open, as stock's refreshes do (0x28dd26be)
    adr.w r0, snaps_data
    ldrb r1, [r0, #SAVING]
    cbnz r1, snaps_tick_done
    ldrb r0, [r0, #LEDS]
    cbz r0, snaps_tick_labels
    movs r0, #TUNER_VIEW
    ldr r3, =VIEW_IS
    blx r3
    cbnz r0, snaps_tick_labels
    adr.w r1, snaps_data
    strb r0, [r1, #LEDS]            @ cleared before the refresh reads the banks, so a change during it refreshes again
    mov r0, r4
    movs r1, #0
    ldr r3, =LED_REFRESH
    blx r3
snaps_tick_labels:
    adr.w r0, snaps_data
    ldrb r0, [r0, #RELAYOUT]
    cbz r0, snaps_tick_done
    bl snaps_relayout
snaps_tick_done:
    pop {r4, pc}

snaps_relayout:                     @ the Home view's labels laid out again: at once when it is the current view, else by snaps_tick
    push {r4, lr}
    adr.w r4, snaps_data
    movs r0, #HOME_VIEW
    ldr r3, =VIEW_IS
    blx r3
    eor r0, r0, #1
    strb r0, [r4, #RELAYOUT]        @ cleared before the layout reads the banks, so a change during it lays out again
    cbnz r0, snaps_relayout_done
    ldr r3, =HOME_GET
    blx r3
    movs r1, #0
    ldr r3, =LAYOUT
    blx r3
snaps_relayout_done:
    pop {r4, pc}

snaps_selecting:                    @ before every select (manager, index), in any task: the snapshot it leaves, as PREV9, when it
    ldrb.w r2, [r0, #BUSY]          @ leaves one (snaps_cross puts its own after its select)
    cmp r1, #2
    it ls
    cmpls r2, #0
    bne snaps_selecting_done        @ select refuses it, or does nothing for an index above 2
    ldrb.w r2, [r0, #CUR]
    cmp r2, r1
    bne snaps_left
    ldrb.w r3, [r0, #PREV]
    cmp r3, r2
    beq snaps_selecting_done        @ the lit one, with no other to go back to
    push {r2, lr}
    movs r0, #RESELECT
    mvn r1, #0
    movs r2, #0
    bl hxtra_setting_get
    mov r3, r0
    pop {r2, lr}
    cbz r3, snaps_selecting_done    @ Reselect Snapshot: it recalls itself
snaps_left:
    adr.w r0, snaps_data
    ldrb r1, [r0]
    ldrb r3, [r0, #SAVING]
    orrs r1, r3                     @ bank B or C heard, while a serializer has bank A in the manager: byte 0 is 0 or SAVING then
    add.w r1, r1, r1, lsl #1
    add r1, r2
    strb r1, [r0, #PREV9]
snaps_selecting_done:
    bx lr

snaps_layout_cur:                   @ in place of the Snapshot-mode label layout's and ring refresh's reads of the current snapshot
    mov r12, lr                     @ (manager): none lit while the footswitches select in another bank
    bl snaps_viewed
    mov lr, r12
    cbnz r3, snaps_layout_none
    ldr r3, =CUR_GET
    bx r3
snaps_layout_none:
    movs r0, #NONE
    bx lr

snaps_layout_colour:                @ in place of their reads of snapshot k's colour (manager, k): the bank's the footswitches
    mov r12, lr                     @ select in; the default for a bank not made yet
    bl snaps_viewed
    mov lr, r12
    cbnz r3, snaps_layout_colour_other
    ldr r3, =COLOUR_GET
    bx r3
snaps_layout_colour_other:
    movs r0, #0
    cmp r3, #1
    it ne
    bxne lr
    bl snaps_viewed_record
    mov lr, r12
    ldrb.w r0, [r0, #COLOUR]
    bx lr

snaps_layout_name:                  @ in place of its read of snapshot k's name (manager, k): the bank's the footswitches select
    mov r12, lr                     @ in; SNAPSHOT 4..6 or 7..9 for a bank not made yet
    bl snaps_viewed
    mov lr, r12
    cbnz r3, snaps_layout_name_other
    ldr r3, =NAME_GET
    bx r3
snaps_layout_name_other:
    cmp r3, #1
    bne snaps_layout_name_default
    bl snaps_viewed_record
    mov lr, r12
    addw r0, r0, #NAME
    bx lr
snaps_layout_name_default:
    adr.w r0, snaps_data
    ldrb r0, [r0, #VIEW]
    add.w r0, r0, r0, lsl #1
    add r0, r1
    subs r0, #3
    adr.w r2, snaps_names
    add.w r0, r2, r0, lsl #4
    bx lr

snaps_layout_renamed:               @ in place of its test for a renamed snapshot k (manager, k): the bank's the footswitches select
    mov r12, lr                     @ in; none for a bank not made yet
    bl snaps_viewed
    mov lr, r12
    cbnz r3, snaps_layout_renamed_other
    ldr r3, =RENAMED_GET
    bx r3
snaps_layout_renamed_other:
    movs r0, #0
    cmp r3, #1
    it ne
    bxne lr
    bl snaps_viewed_record
    mov lr, r12
    ldrb.w r0, [r0, #RENAMED]
    cmp r0, #0
    it ne
    movne r0, #1
    bx lr

snaps_list_cc:                      @ in place of the preset list's Knob 2 CC 69 text (widget, text, length): 3..5 in bank B,
    adr.w r3, snaps_data            @ 6, 7 and 10 in bank C
    ldrb r3, [r3]
    cbz r3, snaps_list_cc_stock
    ldr r12, =LIST_CC_TEXTS
    sub.w r12, r1, r12
    cmp.w r12, #24
    bhi snaps_list_cc_stock
    subs r3, #1
    add.w r3, r3, r3, lsl #3
    add.w r12, r12, r3, lsl #2      @ bank C's three texts after bank B's
    adr.w r1, snaps_cc_texts
    add r1, r12
snaps_list_cc_stock:
    ldr r3, =TEXT_SET
    bx r3

snaps_clear_number:                 @ in place of Clear Snapshot Name's number (k + 1, buffer): SNAPSHOT 4..6 in bank B, 7..9 in C
    adr.w r2, snaps_data
    ldrb r2, [r2]
    add.w r2, r2, r2, lsl #1
    add r0, r2
    ldr r2, =NUMBER_TEXT
    bx r2

snaps_viewed_record:                @ (-, k) -> r0 record k of the bank the footswitches select in, where it waits; keeps r1 and r12
    push {r1, lr}
    adr.w r0, snaps_data
    ldrb r0, [r0, #VIEW]
    bl snaps_slot
    pop {r1, lr}
    mov.w r2, #REC
    mla r0, r1, r2, r0
    bx lr

HXTRA_SETTING_GET

.ltorg
.balign 4
snaps_top:
    .word ICON, 0
snaps_labels:
    .word LABELS, LABELS + 0x24, LABELS + 0x48, 0
snaps_list:
    .word LIST_CAMERA, 0
snaps_images:                       @ the stock cameras by style, then number: Icon_Snapshot1..3, 1Red..3Red, 1Sel..3Sel
    .hword 0x1a0, 0x71, 0x10f, 0x156, 0x105, 0x4f, 0x13, 0x202, 0x12a
.balign 4
snaps_names:                        @ banks B's and C's default names, 16 bytes apart
    .ascii "SNAPSHOT 4"
    .space 6
    .ascii "SNAPSHOT 5"
    .space 6
    .ascii "SNAPSHOT 6"
    .space 6
    .ascii "SNAPSHOT 7"
    .space 6
    .ascii "SNAPSHOT 8"
    .space 6
    .ascii "SNAPSHOT 9"
    .space 6
snaps_cc_texts:                     @ the preset list's CC 69 values for snapshots 4..9, 12 bytes apart as stock's
    .ascii "CC69:003"
    .space 4
    .ascii "CC69:004"
    .space 4
    .ascii "CC69:005"
    .space 4
    .ascii "CC69:006"
    .space 4
    .ascii "CC69:007"
    .space 4
    .ascii "CC69:010"
    .space 4
snaps_file_head:                    @ key 0x64, bin16 of FILE_LEN (big-endian), "HX6B", version 1, 3 spare
    .byte FILE_KEY, 0xc5, FILE_LEN >> 8, FILE_LEN & 0xff, 'H', 'X', '6', 'B', 1, 0, 0, 0
snaps_file_head_c:                  @ key 0x66, the same with "HX9C"
    .byte FILE_KEY_C, 0xc5, FILE_LEN >> 8, FILE_LEN & 0xff, 'H', 'X', '9', 'C', 1, 0, 0, 0
snaps_armed:                        @ per footswitch 0..2: a lone press made in Snapshot mode on Hold, its click or hold still to come
    .space 4
snaps_temp:                         @ right before snaps_shadow, which snaps_slot reaches as snaps_temp + REC
    .space REC
snaps_shadow:                       @ a bank not live: three records as the manager's
    .space 3 * REC
snaps_staged:                       @ bank B as read from a preset file, until the preset's snapshots are parsed
    .space 3 * REC
snaps_spare:                        @ the other bank not live (SPARE)
    .space 3 * REC
snaps_staged_c:                     @ bank C as read from a preset file
    .space 3 * REC

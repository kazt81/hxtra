@ more_snapshots_xl.s - the HX Stomp XL's snapshots 5 to 8: pressing the lit snapshot footswitch again flips between bank A
@ (snapshots 1-4) and bank B (5-8). The snapshot manager holds four 0x278-byte records; the other bank waits in snaps_shadow, and a
@ flip swaps the two and recalls the same footswitch's snapshot through the stock select. tools/features/more_snapshots.py places
@ the hooks; src/m4/more_snapshots.s is the HX Stomp's.
.syntax unified
.thumb
.include "snapshots.inc"
.equ SELECT, SNAP_SELECT            @ (manager, index): recalls a snapshot
.equ RECORD_INIT, SNAP_RECORD_INIT  @ (manager, record, name): a record's defaults; takes the manager's lock itself
.equ REC, SNAP_RECORD               @ a snapshot record
.equ NATIVE, SNAP_NATIVE
.equ EXTRA, SNAP_EXTRA
.equ RECS, 0xc                      @ record 0, in the manager
.equ CUR, SNAP_CUR                  @ the current snapshot
.equ PREV, SNAP_PREV                @ the one before it
.equ BUSY, SNAP_BUSY                @ set while select must not run; select returns 0 then
.equ REDRAW, SNAP_REDRAW            @ (first list, second list): Play is on the first (0x281f5d7c), so (1, 0), as stock's label update
.equ VIEW_IS, SNAP_VIEW_IS
.equ PLAY_VIEW, 8
.equ PLAY_GET, SNAP_PLAY_GET
.equ TILES, SNAP_TILES              @ (Play): the tile layout stock runs on a select's event
.equ FILE_KEY, 0x64                 @ bank B's key in the preset file (src/m4/preset_keys.s); stock uses 0..12
.equ FILE_LEN, 8 + EXTRA * REC      @ its bin16: extension header plus extra records
.equ WRAP, 5                        @ in snaps_data: the select on its way is a next or previous past the bank's end
.equ VALUE, 2                       @ in WRAP instead: the select on its way is CC 69's value, 0..7
.equ SAVING, 2                      @ in snaps_data: a serializer has bank A in the manager while bank B is the one heard
.equ ASKED, 3                       @ in snaps_data: a select ran since this load's parse, the load's own of a snapshot asked
                                    @ for meanwhile, which wins over the file's mark
.equ OPEN, 7                        @ in snaps_data: 1 the file being read was saved in bank B, for snaps_xl_load_finish
.equ RELAYOUT, 10                   @ in snaps_data: Play's tiles are due a layout (snaps_xl_tick)
.equ MARK, 9                        @ in snaps_file_head: key 0x64's first spare byte, 1 when the save flipped from bank B
.equ MARKED, 8                      @ in snaps_data, a halfword: Command Center slots whose footswitch entries stock removed
                                    @ from the live bank since the bank not live last matched it (a new type, a copy, a restore)
.equ CONTROLLERS, SNAP_CONTROLLERS  @ snapshot controllers: 7-byte entries at a record's +0x28, keyed by their first byte
.equ SWITCHES, SNAP_SWITCHES        @ footswitch entries: 9 bytes at +0x1e8, keyed by their first byte, the Command Center slot
.equ SLOTS, SNAP_SLOTS              @ footswitch entries in a record, and the Command Center slots they can key

snaps_select:                       @ a footswitch press's call of select (manager, index)
    adr.w r2, snaps_data
    ldrb r3, [r2, #WRAP]
    cbz r3, snaps_select_normal
    b.w snaps_wrap
snaps_select_normal:
    cmp r1, #NATIVE - 1
    bhi snaps_stock
    ldrb.w r2, [r0, #CUR]
    cmp r2, r1
    bne snaps_stock
    ldrb.w r2, [r0, #BUSY]
    cbnz r2, snaps_stock
    b.w snaps_flip
snaps_stock:
    ldr r12, =SELECT
    bx r12

.thumb_func
snaps_xl_button:                    @ XL Snapshot-mode button (manager, physical index): keep the mode handler's frame intact
    push {r4-r7, lr}
    sub sp, #4
    mov r4, r0
    mov r5, r1
    cmp r5, #NATIVE - 1
    bhi snaps_xl_button_stock
    adr.w r2, snaps_data
    ldrb r6, [r2]
    mov r0, r4
    mov r1, r5
    bl snaps_select
    adr.w r2, snaps_data
    ldrb r3, [r2]
    cmp r3, r6
    beq snaps_xl_button_done
    movs r3, #1
    strb r3, [r2, #4]
    b snaps_xl_button_done
snaps_xl_button_stock:
    mov r0, r4
    mov r1, r5
    ldr r3, =SELECT
    blx r3
snaps_xl_button_done:
    add sp, #4
    pop {r4-r7, pc}

.thumb_func
snaps_xl_mode_branch:              @ setting 67's stock fallback would leave Snapshot mode after a bank-flip button press
    adr.w r1, snaps_data
    ldrb.w r12, [r1, #4]
    movs r2, #0
    strb r2, [r1, #4]
    cmp r3, #0
    bne snaps_xl_mode_return
    cmp r12, r2
    bne snaps_xl_mode_return
    ldr r12, =0x28dd9891
    bx r12
snaps_xl_mode_return:
    ldr r12, =0x28dd952f
    bx r12

snaps_cc_select:                    @ MIDI CC 69's call of select (manager, index): stock, bar a value 0..7 or a next or previous past the bank's end
    adr.w r2, snaps_data
    ldrb r3, [r2, #WRAP]
    cmp r3, #VALUE
    beq snaps_value
    cmp r3, #0
    beq snaps_stock

snaps_wrap:                        @ (manager, index, snaps_data): the other bank's first or last, if this preset has a bank B
    movs r3, #0
    strb r3, [r2, #WRAP]
    ldrb r3, [r2, #1]
    cmp r3, #0
    beq snaps_stock
    cmp r1, #NATIVE - 1
    bhi snaps_stock
snaps_cc_cross:
    ldrb.w r3, [r0, #BUSY]
    cmp r3, #0
    bne snaps_stock
    ldrb.w r2, [r0, #CUR]
    b snaps_cross

snaps_value:                        @ (manager, value, snaps_data): 0..3 snapshots 1..4 and 4..7 snapshots 5..8, from either bank
    movs r3, #0
    strb r3, [r2, #WRAP]
    ldrb r3, [r2]
    cmp r1, #NATIVE
    itt hs
    subhs r1, #NATIVE
    eorhs r3, r3, #1                @ r3 set: the value's bank is not the live one
    cmp r3, #0
    beq snaps_stock
    b snaps_cc_cross

snaps_next_cur:                    @ in place of footswitch next's read of the current snapshot (manager): marks a wrap past 4 or 8
    ldrb.w r0, [r0, #CUR]
    cmp r0, #NATIVE - 1
    beq snaps_mark
    bx lr

snaps_prev_cur:                     @ in place of footswitch previous's read: marks a wrap past 1 or 5
    ldrb.w r0, [r0, #CUR]
    cbz r0, snaps_mark
    bx lr

snaps_mark:
    movs r2, #1
    adr.w r1, snaps_data
    strb r2, [r1, #WRAP]
    bx lr

snaps_flip:                         @ the lit one again: the other bank, then select(index) from the record the sound came from
    mov r2, r1
snaps_cross:                        @ (manager, index, the index being left)
    push {r3-r11, lr}
    mov r4, r0
    mov r5, r1
    mov r11, r2
    adr.w r6, snaps_data
    ldrb r0, [r6, #1]
    cbnz r0, snaps_ready
    adr.w r0, snaps_shadow          @ bank B since the preset loaded: four default records, which select fills from the sound
    movs r1, #0
    movw r2, #EXTRA * REC
    bl snaps_zero_n
    movs r7, #0
snaps_init:
    adr.w r1, snaps_shadow
    mov.w r2, #REC
    mla r1, r2, r7, r1
    adr.w r2, snaps_names
    add.w r2, r2, r7, lsl #4
    mov r0, r4
    ldr r3, =RECORD_INIT
    blx r3
    adds r7, #1
    cmp r7, #EXTRA
    bne snaps_init
    movs r0, #1
    strb r0, [r6, #1]
snaps_ready:
    bl snaps_swap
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
    adr.w r1, snaps_shadow          @ the record just swapped out holds the sound being left, with its edits
    mov.w r2, #REC
    mla r1, r2, r11, r1
    mov r0, r9
    bl snaps_copy
    ldrb.w r8, [r4, #PREV]
    strb.w r7, [r4, #CUR]           @ so select sees a change from j: it diffs, or copies into an unused record, from there
    ldrb r0, [r6]
    eor r0, r0, #1
    strb r0, [r6]
    mov r0, r4
    mov r1, r5
    ldr r3, =SELECT
    blx r3
    mov r10, r0
    mov r0, r9
    adr.w r1, snaps_temp
    bl snaps_copy
    strb.w r8, [r4, #PREV]
    movs r0, #1
    strb r0, [r6, #RELAYOUT]        @ select's own layout may have drawn tile j from the stand-in record
    movs r1, #0
    ldr r3, =REDRAW
    blx r3
    mov r0, r10
    pop {r3-r11, pc}

snaps_xl_tick:                      @ after the footswitch tick: Play's tiles once a cross is whole, none between a save's flips
    push {r4, lr}
    adr.w r4, snaps_data
    ldrb r0, [r4, #SAVING]
    cbnz r0, snaps_xl_tick_done
    ldrb r0, [r4, #RELAYOUT]
    cbz r0, snaps_xl_tick_done
    movs r0, #PLAY_VIEW
    ldr r3, =VIEW_IS
    blx r3
    eor r0, r0, #1
    strb r0, [r4, #RELAYOUT]        @ cleared before the layout reads the records, so a cross during it lays out again
    cbnz r0, snaps_xl_tick_done
    ldr r3, =PLAY_GET
    blx r3
    ldr r3, =TILES
    blx r3
    movs r0, #1
    movs r1, #0
    ldr r3, =REDRAW
    blx r3
snaps_xl_tick_done:
    pop {r4, pc}

snaps_loaded:                       @ before the preset parser fills the records: bank A, and bank B from the file or anew
    adr.w r0, snaps_data
    movs r1, #0
    strb r1, [r0]
    strb r1, [r0, #1]
    strh r1, [r0, #MARKED]          @ both banks come from the file, matched as saved
    ldrb r1, [r0, #6]
    cbnz r1, snaps_loaded_b
    bx lr
snaps_loaded_b:                     @ the file's bank B, read with its section 10
    movs r2, #0
    strb r2, [r0, #6]
    movs r2, #1
    strb r2, [r0, #1]
    adr.w r0, snaps_shadow
    add.w r1, r0, #EXTRA * REC
    movw r2, #EXTRA * REC
    b snaps_copy_n

.thumb_func
.global snaps_key_write
snaps_key_write:                    @ preset_keys.s's writer (stream): bank B after the map, as key 0x64; -> the keys written
    push {r4, r5, r6, lr}
    mov r4, r0
    ldr r3, =SNAP_MANAGER_GET
    blx r3
    add.w r5, r0, #RECS
    adr.w r6, snaps_data
    ldrb r0, [r6]
    cbnz r0, snaps_key_put
    ldrb r0, [r6, #1]
    cbz r0, snaps_key_written       @ no bank B for this preset: a stock file
    adr.w r5, snaps_shadow
snaps_key_put:
    ldrb r0, [r6, #SAVING]          @ a writer outside a save's flips (HX Edit's read) writes 0
    adr.w r1, snaps_file_head
    strb r0, [r1, #MARK]
    movs r2, #12
    bl snaps_file_put
    mov r1, r5
    movw r2, #EXTRA * REC
    bl snaps_file_put
    movs r0, #1
snaps_key_written:
    pop {r4, r5, r6, pc}

snaps_file_put:                     @ (r4 the stream, r1 bytes, r2 length): the stream's write(context, bytes, length)
    ldr r0, [r4]
    ldr r3, [r4, #4]
    bx r3

.thumb_func
.global snaps_key_found
snaps_key_found:                    @ preset_keys.s's finder (key, data, length): key 0x64, "HX6B", version 1, into snaps_staged
    adr.w r3, snaps_data
    cmp r0, #FILE_KEY
    beq snaps_key_ours
    cmn r0, #1                      @ START: a file is being read
    ittt eq
    moveq r0, #0
    strbeq r0, [r3, #6]
    strbeq r0, [r3, #OPEN]
    bx lr
snaps_key_ours:
    movw r0, #FILE_LEN
    cmp r2, r0
    it ne
    bxne lr
    push {r4, r5, r6, lr}
    mov r6, r3
    adr.w r4, snaps_file_head + 4
    movs r3, #0
snaps_key_head_byte:
    ldrb r2, [r1, r3]
    ldrb r5, [r4, r3]
    cmp r2, r5
    bne snaps_key_none
    adds r3, #1
    cmp r3, #5
    bne snaps_key_head_byte
    ldrb r2, [r1, #5]               @ the mark: 1 saved in bank B; an older file's 0, and any value a later one may add, open in A
    cmp r2, #1
    it ne
    movne r2, #0
    strb r2, [r6, #OPEN]
    adds r1, #8
    adr.w r0, snaps_shadow
    add.w r0, r0, #EXTRA * REC
    movw r2, #EXTRA * REC
    bl snaps_copy_n
    movs r1, #1
    strb r1, [r6, #6]
snaps_key_none:
    pop {r4, r5, r6, pc}

snaps_saving:                       @ before a preset serializer: bank A live, as a load takes the blocks' live values for its snapshot
    push {r3, lr}
    ldr r3, =SNAP_MANAGER_GET
    blx r3
    pop {r3, lr}
    adr.w r1, snaps_data
    ldrb r2, [r1]
    cbz r2, snaps_saving_a
    movs r2, #1
    strb r2, [r1, #SAVING]
    b snaps_flip_now
snaps_saving_a:                     @ bank A live: bank B, waiting, is written as it is, so in step with A first, as a flip would
    ldrb r2, [r1, #1]               @ bring it; else a slot reassigned in A keeps B's old entry after a reload, which clears MARKED
    cbz r2, snaps_none
    push {r4, lr}
    mov r4, r0
    adr.w r0, snaps_shadow
    add.w r1, r4, #RECS
    bl snaps_match_bank
    pop {r4, pc}
snaps_none:
    bx lr

snaps_saved:                        @ after it: bank B again, SAVING kept through the flip back so its select sends nothing
    adr.w r1, snaps_data
    ldrb r2, [r1, #SAVING]
    cmp r2, #0
    it eq
    bxeq lr
    push {r3, lr}
    ldr r3, =SNAP_MANAGER_GET
    blx r3
    bl snaps_flip_now
    adr.w r1, snaps_data
    movs r2, #0
    strb r2, [r1, #SAVING]
    pop {r3, pc}

snaps_flip_now:                     @ (manager): a flip on the current snapshot; select allowed for it, as the load path allows its own
    push {r4-r6, lr}
    mov r4, r0
    ldrb.w r6, [r4, #BUSY]
    movs r1, #0
    strb.w r1, [r4, #BUSY]
    ldrb.w r1, [r4, #CUR]
    bl snaps_flip
    strb.w r6, [r4, #BUSY]
    pop {r4-r6, pc}

.thumb_func
snaps_xl_parsing:                   @ before a load's parse, even one that fails: no stale bank to flip into; key 0x64 waits for the end
    adr.w r0, snaps_data
    movs r1, #0
    strb r1, [r0]
    strb r1, [r0, #1]
    strb r1, [r0, #4]
    strb r1, [r0, #WRAP]
    strb r1, [r0, #ASKED]
    strh r1, [r0, #MARKED]
    bx lr

.thumb_func
snaps_xl_load_finish:               @ XL preset-load epilogue: commit a staged extra bank only on success
    cmp r0, #0
    blt snaps_xl_load_failed
    push {r0, lr}
    bl snaps_loaded
    bl snaps_xl_open_saved
    pop {r0, lr}
snaps_xl_load_return:
    pop.w {r4-r8, pc}
snaps_xl_load_failed:
    adr.w r1, snaps_data
    movs r2, #0
    strb r2, [r1, #OPEN]
    b snaps_xl_load_return

snaps_xl_open_saved:                @ after a load's commit: a file saved in bank B crosses to it once, as the lit one tapped would,
    adr.w r1, snaps_data            @ unless a snapshot asked for during the load was selected at its end
    ldrb r0, [r1, #OPEN]
    movs r2, #0
    strb r2, [r1, #OPEN]
    cmp r0, #1
    bne snaps_open_none
    ldrb r0, [r1, #ASKED]
    ldrb r2, [r1]
    orrs r0, r2
    bne snaps_open_none
    ldrb r0, [r1, #1]
    cbz r0, snaps_open_none
    push {r3, lr}
    ldr r3, =SNAP_MANAGER_GET
    blx r3
    pop {r3, lr}
    b snaps_flip_now
snaps_open_none:
    bx lr

.thumb_func
snaps_xl_cc69:                      @ the XL CC handler: values 0..7 select, 8/9 step, other values stay stock
    push {r0-r7, lr}
    sub sp, #12
    mov r4, r1
    cmp r4, #9
    bhi snaps_xl_cc_stock
    bl snaps_xl_action
    b snaps_xl_cc_done

.thumb_func
snaps_xl_action:
    push {r4-r7, lr}
    sub sp, #4
    mov r4, r1
    ldr r3, =SNAP_MANAGER_GET
    blx r3
    mov r5, r0
    cmp r4, #8
    blo snaps_xl_cc_value
    ldrb r6, [r5, #CUR]
    adr.w r3, snaps_data
    ldrb r7, [r3]
    cmp r7, #0
    it ne
    addne r6, #NATIVE
    cmp r4, #8
    bne snaps_xl_cc_previous
    adds r6, #1
    cmp r6, #2 * NATIVE
    it hs
    movhs r6, #0
    b snaps_xl_cc_step
snaps_xl_cc_previous:
    cbnz r6, snaps_xl_cc_previous_nonzero
    movs r6, #2 * NATIVE - 1
    b snaps_xl_cc_step
snaps_xl_cc_previous_nonzero:
    subs r6, #1
snaps_xl_cc_step:
    lsrs r2, r6, #2
    cmp r2, r7
    ite ne
    movne r2, #1
    moveq r2, #0
    adr.w r3, snaps_data
    strb r2, [r3, #WRAP]
    and r1, r6, #NATIVE - 1
    mov r0, r5
    bl snaps_cc_select
    b snaps_xl_action_done
snaps_xl_cc_value:
    adr.w r3, snaps_data
    ldrb r2, [r3, #1]
    cmp r4, #NATIVE
    blo snaps_xl_cc_value_ready
    cbnz r2, snaps_xl_cc_value_ready
    ldrb r1, [r5, #CUR]
    mov r0, r5
    bl snaps_select
snaps_xl_cc_value_ready:
    adr.w r3, snaps_data
    movs r2, #VALUE
    strb r2, [r3, #WRAP]
    mov r0, r5
    mov r1, r4
    bl snaps_cc_select
snaps_xl_action_done:
    add sp, #4
    pop {r4-r7, pc}
snaps_xl_cc_done:
    add sp, #12
    pop {r0-r7, lr}
    ldr r12, =SNAP_CC_DONE
    bx r12
snaps_xl_cc_stock:
    add sp, #12
    pop {r0-r7, lr}
    cmp r1, #3
    ite ls
    ldrls r12, =SNAP_CC_DIRECT
    ldrhi r12, =SNAP_CC_REMAINDER
    bx r12

.thumb_func
snaps_xl_play_set:                  @ (widget, original image): substitute the matching 5..8 tile while bank B is live
    push {r2, lr}
    bl snaps_xl_play_image
    pop {r2, lr}
    ldr r12, =0x28e2ade1
    bx r12

.thumb_func
snaps_xl_play_lookup_medium:        @ the Medium tiles' lookup, from r2's table
    ldr.w r1, [r2, r6, lsl #2]
    b snaps_xl_play_looked_up

.thumb_func
snaps_xl_play_lookup:              @ the stock indexed image lookup, then the same bank-B substitution
    ldr.w r1, [r3, r6, lsl #2]
snaps_xl_play_looked_up:
    push {r0, r2, r3, r12, lr}
    sub sp, #4
    bl snaps_xl_play_image
    add sp, #4
    pop {r0, r2, r3, r12, pc}

snaps_xl_play_image:
    adr.w r2, snaps_data
    ldrb r2, [r2]
    cbz r2, snaps_xl_play_done
    adr.w r2, snaps_xl_play_originals
    movs r3, #0
snaps_xl_play_find:
    ldrh.w r12, [r2, r3, lsl #1]
    cmp r1, r12
    beq snaps_xl_play_match
    adds r3, #1
    cmp r3, #24
    bne snaps_xl_play_find
snaps_xl_play_done:
    bx lr
snaps_xl_play_match:
    adr.w r2, snaps_xl_play_variants
    ldrh.w r1, [r2, r3, lsl #1]
    bx lr
.balign 4
snaps_xl_play_originals:
    XL_PLAY_ORIGINALS
snaps_xl_play_variants:
    XL_PLAY_VARIANTS

snaps_swap:                         @ the manager's four records and snaps_shadow trade places (r4 the manager)
    push {r4-r6, lr}
    add.w r4, r4, #RECS
    adr.w r5, snaps_shadow
    movs r6, #EXTRA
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

snaps_match:                        @ (r4 the manager) after a swap: the incoming bank's controller entries as the outgoing bank's,
    add.w r0, r4, #RECS             @ which were live, wherever their keys differ (an assignment made meanwhile); its footswitch
    adr.w r1, snaps_shadow          @ entries in the live bank's order, by key (snaps_match_switches)
snaps_match_bank:                   @ (to, from: four records each; r4 the manager): to in step with from, the live bank
    push {r4-r9, lr}
    ldrb.w r7, [r4, #CONTROLLERS]
    cmp r7, #64
    it hi
    movhi r7, #64
    ldrb.w r8, [r4, #SWITCHES]
    cmp.w r8, #SLOTS
    it hi
    movhi.w r8, #SLOTS
    adr.w r2, snaps_data
    ldrh.w r9, [r2, #MARKED]
    mov r4, r0
    mov r5, r1
    movs r6, #NATIVE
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
    adr.w r0, snaps_data
    movs r1, #0
    strh r1, [r0, #MARKED]          @ the bank going out was live: nothing in it is stale
    pop {r4-r9, pc}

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
    movs r2, #9 * SLOTS
snaps_switch_back:
    ldrb r3, [r8], #1
    strb r3, [r4], #1
    subs r2, #1
    bne snaps_switch_back
    pop {r4-r11, pc}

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
snaps_removing:                     @ before stock removes a slot's footswitch entries from the manager's records (manager, slot):
    cmp r1, #SLOTS                  @ the bank not live still has the old ones
    it hs
    bxhs lr
    movs r2, #1
    lsls r2, r1
    adr.w r0, snaps_data
    ldrh r3, [r0, #MARKED]
    orrs r3, r2
    strh r3, [r0, #MARKED]
    bx lr

.thumb_func
snaps_send_instant:                 @ in place of select's Command Center sends: none while a serializer's flips run (SAVING), so
    ldr r12, =SNAP_INSTANT_SEND     @ a save or HX Edit's read in bank B sends nothing; stock's otherwise, with select's r0..r3
    b snaps_send
.thumb_func
snaps_send_hotkey:
    ldr r12, =SNAP_HOTKEY_SEND
    b snaps_send
.thumb_func
snaps_send_fire:
    ldr r12, =SNAP_FIRE_SEND
    b snaps_send
.thumb_func
snaps_send_toggle:
    ldr r12, =SNAP_TOGGLE_SEND
snaps_send:
    push {r0, r1}
    adr.w r0, snaps_data
    ldrb r1, [r0, #SAVING]
    cmp r1, #0
    pop {r0, r1}
    it eq
    bxeq r12
    bx lr

.thumb_func
snaps_cc69_out:                     @ select's CC 69 out (index): 5..8 send 4..7 as CC 69 in takes them; a save's flips send none
    adr.w r1, snaps_data
    movs r2, #1                     @ every select that ran reaches here; a load holds select off but for its pending one
    strb r2, [r1, #ASKED]
    ldrb r2, [r1, #SAVING]
    cbnz r2, snaps_cc69_out_none
    ldrb r2, [r1]                   @ byte 0 already names the bank snaps_cross selects in
    movs r3, #NATIVE
    mla r0, r2, r3, r0
    ldr r12, =SNAP_CC69_POST
    bx r12
snaps_cc69_out_none:
    bx lr

snaps_record:                       @ (index) -> its record in the manager (r4)
    mov.w r1, #REC
    mla r0, r0, r1, r4
    adds r0, #RECS
    bx lr

snaps_copy:                         @ (to, from): a record
    mov.w r2, #REC
snaps_copy_n:                       @ (to, from, byte length), aligned to words
    lsrs r2, #2
    cbz r2, snaps_copy_done
snaps_copy_word:
    ldr r3, [r1], #4
    str r3, [r0], #4
    subs r2, #1
    bne snaps_copy_word
snaps_copy_done:
    bx lr

snaps_zero_n:                       @ (address, value, byte length), used for the zeroed bank shadow
    lsrs r2, #2
    movs r3, #0
snaps_zero_word:
    str r3, [r0], #4
    subs r2, #1
    bne snaps_zero_word
    bx lr

.ltorg
.balign 4
.balign 4
snaps_names:                        @ bank B's default names, 16 bytes apart
    .ascii "SNAPSHOT 5"
    .space 6
    .ascii "SNAPSHOT 6"
    .space 6
    .ascii "SNAPSHOT 7"
    .space 6
    .ascii "SNAPSHOT 8"
    .space 6
snaps_file_head:                    @ key 0x64, bin16 of FILE_LEN (big-endian), "HX6B", version 1, 3 spare
    .byte FILE_KEY, 0xc5, FILE_LEN >> 8, FILE_LEN & 0xff, 'H', 'X', '8', 'B', 1, 0, 0, 0
snaps_data:                         @ 0 bank B live, 1 snaps_shadow holds bank B, 2 flipped to bank A for a save, 3 ASKED,
    .word 0, 0, 0                   @ 4 XL mode guard, 5 WRAP, 6 bank B read from a file, 7 OPEN, 8..9 MARKED, 10 RELAYOUT, 11 spare
snaps_temp:
    .space REC
snaps_shadow:                       @ the bank not live: four records as the manager's
    .space EXTRA * REC
snaps_staged:                       @ bank B as read from a preset file, until the preset's snapshots are parsed
    .space EXTRA * REC

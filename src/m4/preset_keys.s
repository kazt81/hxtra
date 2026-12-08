@ preset_keys.s - the preset file's extra keys: each feature's data after the stock map, under a key of its own. tools/patch_menu.py
@ add_preset_keys() owns the sites and lists the features' handlers in preset_keys.inc, in ORDER. A writer (stream) writes its key
@ with the stream's write and returns how many keys it wrote; a finder (key, data, length) gets every key read back, and first START,
@ before each read of a file. HX Edit's set edit buffer (0x15) passes them too: START and its keys when it carries any, else KEEP.
.syntax unified
.thumb
.include "preset_keys.inc"          @ PK_WRITERS, PK_FINDERS
.equ NAMES, 12                      @ the last stock key, an array of strings: section 10 starts with it when there
.equ START, -1
.equ KEEP, -2                       @ a set edit buffer without any of our keys: keep what the preset has now

.thumb_func
.global pk_serialize
pk_serialize:                       @ in place of the preset file's serializer call (stream, toc): then each feature's keys
    push {r3-r7, lr}
    mov r4, r0
    PK_BEFORE
    ldr r3, =SERIALIZE
    blx r3
    mov r6, r0
    PK_AFTER
    movs r5, #0
    adr.w r7, pk_writers
pk_serialize_each:
    adr.w r3, pk_writers_end
    cmp r7, r3
    beq pk_serialize_done
    ldr r3, [r7], #4
    mov r0, r4
    blx r3
    add r5, r0
    b pk_serialize_each
pk_serialize_done:
    adr.w r0, pk_count
    strb r5, [r0]
    mov r0, r6
    pop {r3-r7, pc}

.thumb_func
.global pk_toc
pk_toc:                             @ in place of the TOC's second write (stream, toc): then the map's count, counting our keys
    push {r3-r7, lr}
    mov r4, r0
    ldr r3, =TOC_WRITE
    blx r3
    mov r6, r0
    adr.w r5, pk_count
    ldrb r7, [r5]
    cbz r7, pk_toc_done
    movs r0, #0
    strb r0, [r5]
    ldr r3, =PRESET
    blx r3
    movs r1, #1
    ldr r3, =PRESET_FLAG
    blx r3
    adds r0, #9                     @ as the serializer counts its keys (0x28dead0e)
    orr r0, r0, #0x80
    add r0, r7
    strb r0, [r5, #1]
    adds r1, r5, #1
    movs r2, #1
    ldr r0, [r4]
    ldr r3, [r4, #4]
    blx r3
pk_toc_done:
    mov r0, r6
    pop {r3-r7, pc}

.thumb_func
.global pk_section
pk_section:                         @ in place of the load's read of section 10 (file, 10, 0, buffer, max on the stack)
    push {r3-r7, lr}
    sub sp, #8
    ldr r12, [sp, #32]
    str.w r12, [sp]
    mov r4, r3
    ldr r12, =SECTION_READ
    blx r12
    mov r5, r0
    mov.w r0, #START
    bl pk_found
    cmp r5, #0
    ble pk_section_done
    mov r0, r4
    add.w r1, r4, r5
    movs r2, #1
    bl pk_scan
pk_section_done:
    mov r0, r5
    add sp, #8
    pop {r3-r7, pc}

.thumb_func
.global pk_buffer
pk_buffer:                          @ in place of set edit buffer's call of the snapshot parser (manager, data, length, 0), its data
    push {r4-r8, lr}                @ from key 10 to the buffer's end: our keys first, as a file's load gives them before the parser
    mov r4, r0
    mov r5, r1
    mov r6, r2
    mov r7, r3
    mov r0, r1
    add.w r1, r5, r6
    ldrb r3, [r0]
    cmp r3, #10                     @ the TOC's offset is key 10's own byte
    it eq
    addeq r0, #1
    bl pk_skip
    cbz r0, pk_buffer_keep
    mov r8, r0                      @ where a file's section 10 would start
    add.w r1, r5, r6
    movs r2, #0
    bl pk_scan
    cbz r0, pk_buffer_keep
    mov.w r0, #START
    bl pk_found
    mov r0, r8
    add.w r1, r5, r6
    movs r2, #1
    bl pk_scan
    b pk_buffer_parse
pk_buffer_keep:
    mvn r0, #-KEEP - 1
    bl pk_found
pk_buffer_parse:
    mov r0, r4
    mov r1, r5
    mov r2, r6
    mov r3, r7
    ldr r12, =BUFFER_PARSE
    blx r12
    pop {r4-r8, pc}

pk_skip:                            @ (p, end) -> r0 past the MessagePack value at p, 0 if it is not one or runs past end; keeps r1
    push {r4, lr}
    movs r2, #1                     @ values still to pass
pk_skip_next:
    cmp r2, #0
    beq pk_skip_done
    cmp r0, r1
    bhs pk_skip_fail
    ldrb r3, [r0], #1
    subs r2, #1
    cmp r3, #0x80                   @ positive fixint
    blo pk_skip_next
    cmp r3, #0xe0                   @ negative fixint
    bhs pk_skip_next
    cmp r3, #0x90
    bhs pk_skip_fixarray
    and r3, r3, #0x0f               @ fixmap
    add.w r2, r2, r3, lsl #1
    b pk_skip_next
pk_skip_fixarray:
    cmp r3, #0xa0
    bhs pk_skip_fixstr
    and r3, r3, #0x0f
    add r2, r3
    b pk_skip_next
pk_skip_fixstr:
    cmp r3, #0xc0
    bhs pk_skip_tag
    and r3, r3, #0x1f
    b pk_skip_data
pk_skip_tag:                        @ 0xc0..0xdf: {bytes after the tag and any length, length bytes | kind << 4}
    sub.w r3, r3, #0xc0
    adr.w r12, pk_skip_table
    add.w r12, r12, r3, lsl #1
    ldrb r4, [r12, #1]
    ldrb r12, [r12]
    and r3, r4, #0x0f
    lsrs r4, r4, #4
    cmp r4, #3
    beq pk_skip_fail
    subs r3, #1                     @ the length, big-endian, of 0, 1, 2 or 4 bytes
    bmi pk_skip_fixed
    push {r12}
    movs r12, #0
pk_skip_len_byte:
    cmp r0, r1
    bhs pk_skip_len_fail
    lsl.w r12, r12, #8
    push {r4}
    ldrb r4, [r0], #1
    orr r12, r12, r4
    pop {r4}
    subs r3, #1
    bpl pk_skip_len_byte
    mov r3, r12
    pop {r12}
    add r0, r12                     @ the bytes after the length (ext's type)
    cmp r4, #0
    beq pk_skip_data
    subs r12, r1, r0                @ a count: never more than the bytes left, each value taking one at least
    bcc pk_skip_fail
    cmp r3, r12
    bhi pk_skip_fail
    cmp r4, #2
    it eq
    lsleq r3, r3, #1
    add r2, r3
    b pk_skip_next
pk_skip_fixed:
    mov r3, r12
pk_skip_data:                       @ r3 bytes of data
    subs r12, r1, r0
    bcc pk_skip_fail
    cmp r3, r12
    bhi pk_skip_fail
    add r0, r3
    b pk_skip_next
pk_skip_len_fail:
    pop {r12}
pk_skip_fail:
    movs r0, #0
    pop {r4, pc}
pk_skip_done:
    cmp r0, r1
    it hi
    movhi r0, #0
    pop {r4, pc}

pk_scan:                            @ (p, end, deliver) -> r0 the keys from p on: key 12's names, if p starts with them, then each
    push {r4-r8, lr}                @ key a positive fixint with a bin8 or bin16, to the end or the first that is not; to each
    mov r6, r0                      @ finder when deliver is set
    mov r7, r1
    mov r8, r2
    movs r4, #0
    ldrb r2, [r6]
    cmp r2, #NAMES
    bne pk_scan_keys
    ldrb r2, [r6, #1]               @ key 12: an array of strings
    cmp r2, #0xdc
    bne pk_scan_fixarray
    ldrb r3, [r6, #2]
    ldrb r2, [r6, #3]
    orr.w r3, r2, r3, lsl #8
    adds r6, #4
    b pk_scan_names
pk_scan_fixarray:
    and r3, r2, #0xf0
    cmp r3, #0x90
    bne pk_scan_done
    and r3, r2, #0x0f
    adds r6, #2
pk_scan_names:
    cbz r3, pk_scan_keys
    cmp r6, r7
    bhs pk_scan_done
    ldrb r2, [r6]
    and r1, r2, #0xe0
    cmp r1, #0xa0
    bne pk_scan_str8
    and r2, r2, #0x1f
    adds r6, #1
    add r6, r2
    b pk_scan_name_done
pk_scan_str8:
    cmp r2, #0xd9
    bne pk_scan_str16
    ldrb r2, [r6, #1]
    adds r6, #2
    add r6, r2
    b pk_scan_name_done
pk_scan_str16:
    cmp r2, #0xda
    bne pk_scan_nil
    ldrb r2, [r6, #1]
    ldrb r1, [r6, #2]
    orr.w r2, r1, r2, lsl #8
    adds r6, #3
    add r6, r2
    b pk_scan_name_done
pk_scan_nil:
    cmp r2, #0xc0
    bne pk_scan_done
    adds r6, #1
pk_scan_name_done:
    subs r3, #1
    b pk_scan_names
pk_scan_keys:
    adds r1, r6, #3
    cmp r1, r7
    bhi pk_scan_done
    ldrb r0, [r6]
    cmp r0, #0x80
    bhs pk_scan_done
    ldrb r2, [r6, #1]
    cmp r2, #0xc4
    bne pk_scan_bin16
    ldrb r2, [r6, #2]
    b pk_scan_key
pk_scan_bin16:
    cmp r2, #0xc5
    bne pk_scan_done
    adds r1, r6, #4
    cmp r1, r7
    bhi pk_scan_done
    ldrb r2, [r6, #2]
    ldrb r3, [r6, #3]
    orr.w r2, r3, r2, lsl #8
pk_scan_key:                        @ r0 the key, r1 its data, r2 its length
    adds r6, r1, r2
    cmp r6, r7
    bhi pk_scan_done
    adds r4, #1
    cmp r8, #0
    beq pk_scan_keys
    bl pk_found
    b pk_scan_keys
pk_scan_done:
    mov r0, r4
    pop {r4-r8, pc}

pk_found:                           @ (key, data, length) to each feature's finder
    push {r4-r8, lr}
    mov r4, r0
    mov r5, r1
    mov r6, r2
    adr.w r7, pk_finders
pk_found_each:
    adr.w r3, pk_finders_end
    cmp r7, r3
    beq pk_found_done
    ldr r3, [r7], #4
    mov r0, r4
    mov r1, r5
    mov r2, r6
    blx r3
    b pk_found_each
pk_found_done:
    pop {r4-r8, pc}

.ltorg
pk_skip_table:                      @ by tag 0xc0..0xdf: bytes after (the length and) the tag, then length bytes | kind << 4; kind 0
    .byte 0, 0x00, 0, 0x30          @ data, 1 an array's count, 2 a map's, 3 not MessagePack. nil, (never used)
    .byte 0, 0x00, 0, 0x00          @ false, true
    .byte 0, 0x01, 0, 0x02, 0, 0x04 @ bin8, bin16, bin32
    .byte 1, 0x01, 1, 0x02, 1, 0x04 @ ext8, ext16, ext32: a type byte after the length
    .byte 4, 0x00, 8, 0x00          @ float32, float64
    .byte 1, 0x00, 2, 0x00, 4, 0x00, 8, 0x00   @ uint8..uint64
    .byte 1, 0x00, 2, 0x00, 4, 0x00, 8, 0x00   @ int8..int64
    .byte 2, 0x00, 3, 0x00, 5, 0x00, 9, 0x00, 17, 0x00   @ fixext1..fixext16, their type byte included
    .byte 0, 0x01, 0, 0x02, 0, 0x04 @ str8, str16, str32
    .byte 0, 0x12, 0, 0x14          @ array16, array32
    .byte 0, 0x22, 0, 0x24          @ map16, map32
.balign 4
pk_writers:
    PK_WRITERS
pk_writers_end:
pk_finders:
    PK_FINDERS
pk_finders_end:
pk_count:                           @ 0 the keys the last serialize wrote, until the TOC counts them; 1 the map's new count
    .word 0

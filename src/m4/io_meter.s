@ io_meter.s - I/O Meters: the DSP's input and Main output peaks (frame words 219..224) as two 16-segment meters on Home and in Edit,
@ and I/O Number: their K-weighted momentary loudness (BS.1770, 400 ms) in LUFS, Live or the loudest of the last 10 s.
.syntax unified
.thumb
.include "io.inc"
.include "numbox.inc"                @ numbox.s: the boxes the numbers draw into
.include "hxtra.inc"
.equ REDRAW, 0x28db8509
.equ LIST_A, 0x281f35b8
.equ LIST_B, 0x281f3d2c
.equ HOME, 0x2812a05c
.equ EDIT_A, 0x28128270             @ the Edit view's bottom half, in list A
.equ EDIT_B, 0x281282f8             @ its top half, in list B
.equ V_HOME, 1                      @ views as the setting's bits: Off 0, Home 1, Edit 2, Both 3
.equ V_EDIT, 2
.equ SEGS, 16
.equ SAVE, SEG_W * EDIT_H * 2       @ saved bytes a segment: the Edit view's are the taller
.equ MS, 0                          @ io_data: ms since boot, by the LED task's tick
.equ LASTREQ, 4                     @ MS at the last look for a repaint
.equ SEQ, 8                         @ word 219 of the last window taken
.equ HEARD, 12                      @ MS at that window
.equ W, 16                          @ windows the frame handler put in ring
.equ R, 20                          @ windows the tick took from it
.equ LVL, 24                        @ input, output: the bar in 1/256 segments
.equ WANT, 48                       @ input bar | output's << 16; 32..47 free
.equ MODE, 52                       @ the setting, as the last paint read it
.equ DRAWN, 56                      @ what the last paint drew: WANT | bit 31, 0 for nothing
.equ VIEW, 64                       @ the view that drew it, bit 8 for the narrow Edit bars; HELD is 60
.equ NMODE, 68                      @ I/O Number as the last paint read it: Off 0, Live 1, Max 10s 2
.equ KW, 72                         @ W when the loudness was last worked out
.equ PRESET, 76                     @ the current preset (setlist << 16 | slot): a change starts the 10 s max again
.equ LASTQ, 80                      @ W / 4 (100 ms) the max ring last took the loudness at
.equ SLOT, 84                       @ the max ring's next slot
.equ NQ, 88                         @ W / 4 at the last number paint: the tick asks for a repaint every 100 ms
.equ LIVE, 92                       @ input, output: the momentary loudness in tenths of a LU, NONE for nothing
.equ GEO, 100                       @ bytes: pitch, segment width, input's x, output's x of the bars the last paint drew
.equ NONE, -32768
.equ SLOTS, 100                     @ 100 ms slots: 10 s

.thumb_func
io_frame:                           @ r1 the frame, before the DSP stream's receive callback
    push {r0-r6, lr}
    ldr.w r0, [r1, #IO_WORD]
    ldr.w r2, [r1, #IO_WORD + 4]
    ldr.w r3, [r1, #IO_WORD + 8]
    ldr.w r4, [r1, #IO_WORD + 12]
    eors r4, r0
    eors r4, r2
    eors r4, r3
    ldr.w r5, [r1, #IO_WORD + 16]
    eors r4, r5
    ldr.w r5, [r1, #IO_WORD + 20]
    eors r4, r5
    bne 9f                          @ sent half written, or not the DSP's words
    ror r0, r0, #16                 @ the M4 sees each word's halfwords swapped
    lsrs r4, r0, #24
    cmp r4, #IO_TAG
    bne 9f
    adr.w r5, io_data
    ldr r4, [r5, #SEQ]
    cmp r0, r4
    beq 9f                          @ frames repeat a window's words until the next
    str r0, [r5, #SEQ]
    ldr r4, [r5, #MS]
    str r4, [r5, #HEARD]
    ldr r4, [r5, #W]
    and r6, r4, #7
    adr.w r1, ring
    add.w r1, r1, r6, lsl #3
    ror r2, r2, #16
    ror r3, r3, #16
    str r2, [r1]
    str r3, [r1, #4]
    and r6, r4, #15
    adr.w r1, ksum
    add.w r1, r1, r6, lsl #3
    ldr r6, [sp, #4]                @ the frame
    ldr.w r2, [r6, #IO_WORD + 20]   @ input's sum, then output's
    ldr.w r3, [r6, #IO_WORD + 16]
    ror r2, r2, #16
    ror r3, r3, #16
    str r2, [r1]
    str r3, [r1, #4]
    adds r4, #1
    str r4, [r5, #W]                @ after the entry: the tick reads up to W, so nothing needs a lock
9:  pop {r0-r6, pc}

.thumb_func
io_tick:                            @ after the LED task's 1 ms sleep: its stack is 256 B, so no setting read here (MODE comes from paint)
    push {r4-r8, lr}
    adr.w r4, io_data
    ldr r0, [r4, #MS]
    adds r0, #1
    str r0, [r4, #MS]
    ldr r1, [r4, #LASTREQ]
    subs r1, r0, r1
    cmp r1, #REQUEST_MS
    blo 9f
    str r0, [r4, #LASTREQ]
    movs r5, #0                     @ the windows' peaks since the last tick: input, output
    movs r6, #0
    ldr r0, [r4, #R]
    ldr r1, [r4, #W]
    adr.w r2, ring
1:  cmp r0, r1
    beq 2f
    and r3, r0, #7
    add.w r3, r2, r3, lsl #3
    ldr r7, [r3]
    cmp r7, r5
    it hi
    movhi r5, r7                    @ |x| float bits order as the magnitudes do
    ldr r7, [r3, #4]
    cmp r7, r6
    it hi
    movhi r6, r7
    adds r0, #1
    b 1b
2:  str r0, [r4, #R]
    ldr r0, [r4, #MS]
    ldr r1, [r4, #HEARD]
    subs r7, r0, r1                 @ ms since the last window
    mov r0, r5
    movs r1, #0
    bl meter
    mov r5, r0
    mov r0, r6
    movs r1, #4
    bl meter
    orr.w r5, r5, r0, lsl #16
    str r5, [r4, #WANT]
    ldr r0, [r4, #HELD]
    cbnz r0, 9f                     @ Footswitch View's screen: a paint under it shows half drawn
    bl current
    cbz r0, 9f
    bl target
    ldr r1, [r4, #DRAWN]
    cmp r0, r1
    bne 8f
    cbz r0, 9f                      @ nothing shows in this view
    ldr r0, [r4, #NMODE]
    cbz r0, 9f
    ldr r0, [r4, #W]
    ldr r1, [r4, #NQ]
    cmp.w r1, r0, lsr #2
    beq 9f                          @ the number shows: a repaint each 100 ms
8:  movs r0, #0
    movs r1, #1
    ldr r3, =REDRAW
    blx r3
9:  pop {r4-r8, pc}

meter:                              @ r0 a peak, r1 0 input or 4 output, r4 io_data, r7 ms since a window -> r0 the bar
    push {r5, r6, lr}
    add r5, r4, r1
    cmp r7, #STALE_MS
    bge 8f
    adr.w r3, thresholds
    movs r6, #0
1:  ldr.w r2, [r3, r6, lsl #2]
    cmp r0, r2
    blo 2f
    adds r6, #1
    cmp r6, #SEGS
    bne 1b
2:  ldr r0, [r5, #LVL]              @ r6 the segments the peak reaches
    subs r0, #DECAY_Q8
    it mi
    movmi r0, #0
    lsls r2, r6, #8
    cmp r2, r0
    it hi
    movhi r0, r2                    @ the bar rises at once, falls at DECAY_Q8 a request
    str r0, [r5, #LVL]
    adds r0, #255
    lsrs r0, r0, #8
    pop {r5, r6, pc}
8:  movs r0, #0                     @ no window lately: dark
    str r0, [r5, #LVL]
    pop {r5, r6, pc}

current:                            @ -> r0 the view showing: V_HOME, V_EDIT or 0
    push {r4, lr}
    ldr r0, =LIST_A
    bl painted
    ldr r1, =HOME
    cmp r0, r1
    beq 1f
    ldr r1, =EDIT_A
    cmp r0, r1
    bne 0f
    ldr r0, =LIST_B
    bl painted
    ldr r1, =EDIT_B
    cmp r0, r1
    bne 0f
    movs r0, #V_EDIT
    pop {r4, pc}
1:  movs r0, #V_HOME
    pop {r4, pc}
0:  movs r0, #0
    pop {r4, pc}

painted:                            @ r0 a view list's head -> r0 the view of its first active node, 0 for none or no paint
    ldr r0, [r0]
1:  cbz r0, 3f
    ldr r1, [r0]
    lsls r1, r1, #31
    bmi 2f
    ldr r0, [r0, #0x14]
    b 1b
2:  ldr r1, [r0, #4]
    cmp r1, #0
    ite ne
    ldrne r0, [r0, #0xc]
    moveq r0, #0
3:  bx lr

target:                             @ r0 a view -> r0 what a paint draws there: WANT with bit 31, or 0 for nothing
    adr.w r2, io_data
    ldr r1, [r2, #MODE]
    tst r1, r0
    beq 0f
.if GR_SHOWN
    ldr r1, =GR_DRAWN
    ldr r1, [r1]
    cbz r1, 2f
    tst r1, #0x10
    bne 0f                          @ GR's Number or Show dB box at the middle line's end: the I/O display gives way
    cmp r0, #V_EDIT
    bne 2f
    tst r1, #0xff00
    beq 0f                          @ Edit: GR's lights on the middle line reach the numbers' rows
2:  cmp r0, #V_HOME
    bne 1f
    ldr r1, =GR_SHOWN
    ldr r1, [r1]
    cbz r1, 1f
    ldr r1, =GR_LAYOUT
    ldr r1, [r1]
    tst r1, #0xff00
    bne 1f                          @ GR away from Middle
    ubfx r1, r1, #24, #7
    cmp r1, #YIELD_FROM
    bhs 0f                          @ GR's Middle band covers Home's meter rows: the meters give way
.endif
1:  ldr r0, [r2, #WANT]
    orr r0, r0, #0x80000000
    bx lr
0:  movs r0, #0
    bx lr

.thumb_func
io_home:                            @ r0 the framebuffer, after the Home paint
    adr.w r2, io_data
    movs r1, #0
    str r1, [r2, #HELD]             @ Footswitch View sets it again after each paint under its screen
    movs r1, #V_HOME
    b paint
.thumb_func
io_edit_params:                     @ r0 the framebuffer, r1 the view, after the generic paint of list A's views
    ldr r2, =EDIT_A
    cmp r1, r2
    it ne
    bxne lr
.thumb_func
io_edit_top:                        @ r0 the framebuffer, after the Edit view top half's paint
    movs r1, #V_EDIT
paint:                              @ r0 the framebuffer, r1 the view
    push {r4-r11, lr}
    mov r11, r0
    mov r6, r1
    movs r0, #SETTING_IO_METER_SHOW     @ only Global Settings changes it, and coming back from there repaints
    movs r1, #SETTING_IO_METER_SHOW_MAX
    movs r2, #SETTING_IO_METER_SHOW_DEFAULT
    bl hxtra_setting_get
    adr.w r10, io_data
    str r0, [r10, #MODE]
    movs r0, #SETTING_IO_METER_NUMBER
    movs r1, #SETTING_IO_METER_NUMBER_MAX
    movs r2, #SETTING_IO_METER_NUMBER_DEFAULT
    bl hxtra_setting_get
    str r0, [r10, #NMODE]
    ldr r1, =GEO_BARS
    mov r2, r6
    cmp r6, #V_EDIT
    bne 2f
    cbz r0, 2f
    ldr r1, =GEO_NARROW             @ Edit's numbers sit on the bars' rows, so the bars narrow
    orr r2, r6, #0x100
2:  str r1, [r10, #GEO]
    ldr r0, [r10, #VIEW]
    cmp r2, r0
    beq 1f
    str r2, [r10, #VIEW]            @ a change of view or of bars repainted the whole screen: the old pixels and saves are gone
.if NUMBOX_DRAW
    bl forget
.endif
    movs r0, #0
    str r0, [r10, #DRAWN]
    adr.w r1, eprev
    movs r2, #SEGS
2:  str r0, [r1], #4
    subs r2, #1
    bne 2b
1:  movs r7, #0
    cmp r6, #V_EDIT
    bne 3f
    bl current
    cmp r0, #V_EDIT
    bne 4f                          @ list B paints the Edit top half under another list A view
3:  mov r0, r6
    bl target
    mov r7, r0
4:  bl draw
    str r7, [r10, #DRAWN]
    cbz r7, 5f
    ldr r0, [r10, #NMODE]
    cbz r0, 5f
    bl number
5:
.if NUMBOX_DRAW
    bl boxes
.endif
    pop {r4-r11, pc}

draw:                               @ r7 the state (0: nothing), r6 the view, r11 the framebuffer
    push {r6, lr}                   @ r6 is the pixel below; the boxes need the view after
    mov r8, #HOME_ROW
    mov r9, #HOME_H
    cmp r6, #V_HOME
    beq 1f
    mov r8, #EDIT_ROW
    mov r9, #EDIT_H
1:  movs r4, #0                     @ meter * 16 + segment
seg:
    movs r3, #0
    cmp r7, #0
    beq have
    lsrs r0, r4, #4
    lsls r0, r0, #4
    lsr.w r1, r7, r0
    and r2, r1, #0x1f               @ the bar
    and r0, r4, #15
    movw r3, #UNLIT
    cmp r0, r2
    bhs have
    adr.w r3, colours
    ldrh.w r3, [r3, r0, lsl #1]
have:
    adr.w r0, eprev
    add.w r0, r0, r4, lsl #1
    ldrh r2, [r0]                   @ the colour this segment is drawn in, 0 for none
    strh r3, [r0]
    orrs.w r1, r2, r3
    beq next
    and r1, r4, #15
    ldrb.w r0, [r10, #GEO]
    muls r1, r0, r1
    cmp r4, #SEGS
    ite lo
    ldrblo.w r0, [r10, #GEO + 2]
    ldrbhs.w r0, [r10, #GEO + 3]
    add r1, r0
    adr.w r12, esave
    movs r0, #SAVE
    mla r12, r4, r0, r12
    ldrb.w r5, [r10, #GEO + 1]
col:                                @ the framebuffer is column-major and bottom-up: pixel (x, y) at fb + 2 * (240 x + y)
    movs r0, #240
    mla r0, r1, r0, r8
    add.w r0, r11, r0, lsl #1
    mov lr, r9
pix:
    ldrh r6, [r0]
    cbnz r3, put
    cmp r6, r2                      @ restore only what is still ours: a stock paint may have drawn here since
    itt eq
    ldrheq r6, [r12]
    strheq r6, [r0]
    b pnext
put:
    cbz r2, keep                    @ newly drawn: save every pixel it covers
    cmp r6, r2
    beq cover                       @ else only those a stock paint drew since
keep:
    strh r6, [r12]
cover:
    strh r3, [r0]
pnext:
    adds r0, #2
    add.w r12, r12, #2
    subs.w lr, lr, #1
    bne pix
    adds r1, #1
    subs r5, #1
    bne col
next:
    adds r4, #1
    cmp r4, #2 * SEGS
    bne seg
    pop {r6, pc}

number:                             @ r10 io_data, from the paint: the loudness each new window, the 10 s max, the texts
    push {r4-r8, lr}
    sub sp, #16
    ldr r4, [r10, #W]
    lsrs r0, r4, #2
    str r0, [r10, #NQ]
    ldr r0, [r10, #MS]
    ldr r1, [r10, #HEARD]
    subs r0, r0, r1
    cmp r0, #STALE_MS
    bge 7f                          @ no window lately (signed: a window may land between the loads): nothing shows, the max starts again
    mov r0, sp
    ldr r3, =CUR_REF
    blx r3
    ldr r0, [sp]
    ldr r1, [sp, #4]
    orr.w r0, r1, r0, lsl #16
    ldr r1, [r10, #PRESET]
    cmp r0, r1
    beq 1f
    str r0, [r10, #PRESET]
    bl clear
1:  ldr r0, [r10, #KW]
    cmp r0, r4
    beq 6f
    str r4, [r10, #KW]
    movs r0, #0
    bl loud
    str r0, [r10, #LIVE]
    movs r0, #1
    bl loud
    str r0, [r10, #LIVE + 4]
    ldr r6, [r10, #LASTQ]
    lsrs r7, r4, #2
    str r7, [r10, #LASTQ]
    subs r6, r7, r6                 @ 100 ms steps since the ring last took it: each takes the loudness now
    cmp r6, #SLOTS
    it hi
    movhi r6, #SLOTS
    cbz r6, 6f
    ldr r5, [r10, #SLOT]
    adr.w r8, maxring
    ldr r2, [r10, #LIVE]
    ldr r3, [r10, #LIVE + 4]
2:  add.w r1, r8, r5, lsl #2
    strh r2, [r1]
    strh r3, [r1, #2]
    adds r5, #1
    cmp r5, #SLOTS
    it eq
    moveq r5, #0
    subs r6, #1
    bne 2b
    str r5, [r10, #SLOT]
6:  movs r5, #0
3:  add r0, r10, #LIVE
    ldr.w r0, [r0, r5, lsl #2]
    ldr r1, [r10, #NMODE]
    cmp r1, #1
    beq 4f
    adr.w r1, maxring               @ Max 10s: the loudest slot
    add.w r1, r1, r5, lsl #1
    movs r2, #SLOTS
5:  ldrsh r3, [r1], #4
    cmp r3, r0
    it gt
    movgt r0, r3
    subs r2, #1
    bne 5b
4:  adr.w r1, ntext
    add.w r1, r1, r5, lsl #3
    bl text
    adds r5, #1
    cmp r5, #2
    bne 3b
    add sp, #16
    pop {r4-r8, pc}
7:  str r4, [r10, #KW]
    movw r0, #0x8000
    sxth r0, r0
    str r0, [r10, #LIVE]
    str r0, [r10, #LIVE + 4]
    bl clear
    b 6b

clear:                              @ r10 io_data, r4 W: the windows and every max slot to nothing; the current 100 ms is taken next
    mvns r0, r4
    str r0, [r10, #KW]              @ and the loudness worked out again from the emptied windows
    lsrs r0, r4, #2
    subs r0, #1
    str r0, [r10, #LASTQ]
    movs r0, #0
    str r0, [r10, #SLOT]
    adr.w r1, maxring
    movw r0, #0x8000
    orr r0, r0, r0, lsl #16
    movs r2, #SLOTS
1:  str r0, [r1], #4
    subs r2, #1
    bne 1b
    adr.w r1, ksum                  @ the last 400 ms are the old preset's or from before a gap
    movs r0, #0
    movs r2, #32
2:  str r0, [r1], #4
    subs r2, #1
    bne 2b
    bx lr

loud:                               @ r0 0 input, 1 output -> r0 the last 16 windows' (400 ms) loudness in tenths of a LU, or NONE
    adr.w r1, ksum
    add.w r1, r1, r0, lsl #2
    movs r2, #0
    vmov s0, r2
    movs r2, #16
1:  vldr s1, [r1]
    vadd.f32 s0, s0, s1
    adds r1, #8
    subs r2, #1
    bne 1b
    vmov r0, s0
    cmp r0, #0
    ble 9f                          @ silence (or no sum yet)
    lsrs r1, r0, #23
    cmp r1, #255
    beq 9f
    subs r1, #127                   @ log2 of the sum: the exponent, and log2 of the mantissa by a cubic (within 0.004 dB)
    bfc r0, #23, #9
    orr r0, r0, #0x3f800000
    vmov s1, r0
    vmov.f32 s2, #1.0
    vsub.f32 s1, s1, s2
    adr.w r2, lg
    vldr s2, [r2, #12]
    vldr s3, [r2, #8]
    vmla.f32 s3, s2, s1
    vldr s2, [r2, #4]
    vmla.f32 s2, s3, s1
    vldr s3, [r2]
    vmla.f32 s3, s2, s1
    vmov s2, r1
    vcvt.f32.s32 s2, s2
    vadd.f32 s3, s3, s2
    vldr s2, [r2, #16]
    vldr s0, [r2, #20]
    vmla.f32 s0, s3, s2
    vcvtr.s32.f32 s0, s0
    vmov r0, s0
    cmn r0, #700
    blt 9f                          @ below -70 LUFS: --.-
    movw r1, #999
    cmp r0, r1
    it gt
    movgt r0, r1
    bx lr
9:  movw r0, #0x8000
    sxth r0, r0
    bx lr

text:                               @ r0 tenths or NONE, r1 8 bytes -> "-14.2", "3.0" or "--.-", 0-terminated
    cmn r0, #32768
    bne 1f
    ldr r0, =0x2d2e2d2d             @ "--.-"
    str r0, [r1]
    movs r0, #0
    strb r0, [r1, #4]
    bx lr
1:  cmp r0, #0
    itt lt
    movlt r2, #'-'
    strblt r2, [r1], #1
    it lt
    neglt r0, r0
    movs r2, #10
    udiv r3, r0, r2
    mls r0, r3, r2, r0              @ r0 the tenths digit, r3 whole LU
    cmp r3, #10
    blo 2f
    udiv r12, r3, r2
    mls r3, r12, r2, r3
    add r12, #'0'
    strb r12, [r1], #1
2:  add r3, #'0'
    strb r3, [r1], #1
    movs r2, #'.'
    strb r2, [r1], #1
    add r0, #'0'
    strb r0, [r1], #1
    movs r2, #0
    strb r2, [r1]
    bx lr

.if NUMBOX_DRAW
boxes:                              @ r6 the view, r7 what the bars drew, r10 io_data, r11 the framebuffer: each number into its box
    push {r4, r5, r8, lr}           @ (numbox.s), or the box given back
    movs r4, #0
1:  bl boxat
    mov r5, r0
    ldr r0, [r10, #NMODE]
    cmp r0, #0
    beq 4f
    cmp r7, #0
    beq 4f
.if EXP_BUILT
    cmp r6, #V_HOME
    bne 6f
    cmp r4, #0
    ite eq
    moveq r0, #SETTING_EXP_DISPLAY_LEFT
    movne r0, #SETTING_EXP_DISPLAY_RIGHT
    movs r1, #SETTING_EXP_DISPLAY_LEFT_MAX
    movs r2, #SETTING_EXP_DISPLAY_LEFT_DEFAULT
    bl hxtra_setting_get
    cmp r0, #0
    bne 4f                          @ that side's EXP readout shows on Home: the number gives way
6:
.endif
.if GR_SHOWN
    ldr r0, =GR_DRAWN
    ldr r0, [r0]
    ubfx r0, r0, #8, #8
    cmp r4, #0
    ite eq
    moveq r1, #2
    movne r1, #4
    cmp r0, r1
    beq 4f                          @ GR's lights run up this side's edge (Left: input, Right: output): the number gives way
.endif
    cmp r6, #V_HOME
    ite eq
    moveq r8, #NUM_HOME_ROW
    movne r8, #NUM_EDIT_ROW
    ldr r0, [r5, #NB_ROW]
    cmp r0, r8
    beq 2f
    mov r0, r5                      @ another view's place: give back the old one first
    mov r1, r11
    ldr r3, =NUMBOX_GIVE
    blx r3
    str r8, [r5, #NB_ROW]
    add r0, r8, #NUM_H - 1
    str r0, [r5, #NB_TOP]
    adr.w r0, nplace
    movs r1, #12
    mla r0, r4, r1, r0
    ldm r0, {r1, r2, r3}
    str r1, [r5, #NB_X]
    str r2, [r5, #NB_TX]
    str r3, [r5, #NB_ANCHOR]
2:  adr.w r2, ntext
    add.w r2, r2, r4, lsl #3
    movs r3, #0
3:  ldrb r0, [r2, r3]
    cbz r0, 7f
    adds r3, #1
    b 3b
7:  mov r0, r5
    mov r1, r11
    ldr r12, =NUMBOX_DRAW
    blx r12
    b 5f
4:  mov r0, r5
    mov r1, r11
    ldr r3, =NUMBOX_GIVE
    blx r3
5:  adds r4, #1
    cmp r4, #2
    bne 1b
    pop {r4, r5, r8, pc}

forget:                             @ both boxes not drawn: a full repaint took what they covered
    push {r4, lr}
    movs r4, #0
    bl boxat
    movs r1, #0
    str r1, [r0]
    movs r4, #1
    bl boxat
    movs r1, #0
    str r1, [r0]
    pop {r4, pc}

boxat:                              @ r4 0 input, 1 output -> r0 its box
    adr.w r0, ntext
    ldr r1, =nbox - ntext
    add r0, r1
    movw r1, #NUM_SIZE
    mla r0, r4, r1, r0
    bx lr

.balign 4
nplace:                             @ each box's x, text x and anchor: input, output
    .word NUM_X_IN, NUM_TX_IN, NUM_AN_IN, NUM_X_OUT, NUM_TX_OUT, NUM_AN_OUT
.endif

HXTRA_SETTING_GET

.ltorg
.balign 4
thresholds:                         @ segment k from -75 + 5 k dBFS: the float bits of its linear peak
    THRESHOLDS
colours:
    COLOURS
.balign 4
lg:                                 @ log2(1 + t) ~ LG0 + LG1 t + LG2 t^2 + LG3 t^3; 100 log10(2), tenths of a LU an octave;
    .word LG0, LG1, LG2, LG3, TENTHS, OFFSET    @ 10 (10 log10(b0^2 / 19200) - 0.691): the shelf's b0, 400 ms at 48 kHz, BS.1770's offset
io_data:
    .space 104
ksum:                               @ 16 windows' K-weighted sums: input, output (float bits)
    .space 128
maxring:                            @ 100 ms slots of the loudness in tenths: input, output (halfwords)
    .space 4 * SLOTS
ntext:                              @ the texts: input, output
    .space 16
ring:                               @ 8 windows: input and output peaks
    .space 64
eprev:                              @ the colour each segment is drawn in
    .space 4 * SEGS
esave:                              @ the pixels under each segment
    .space 2 * SEGS * SAVE
.balign 4
nbox:                               @ numbox.s's boxes, input's then output's
    NUMBOX NUM_W, NUM_H
    NUMBOX NUM_W, NUM_H

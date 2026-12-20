@ numbox.s - a text in the stock knob values' font drawn into a box of the framebuffer, which gives back what it covered.
@ Shared by GR Meter's Number and Show dB (gr.s) and the I/O meters' numbers; tools/numbox.py builds it once and gives callers numbox.inc.
@ A box (the caller's): +0 drawn, +4 x, +8 bottom row, +12 w, +16 h, +20 text x, +24 text top row, +28 anchor, +32 font, +36 colour,
@ +40 made, the text widget at +0x2c and its node at +0x5c, then from +0x84 what the box covered and what it drew, 2 * w * h bytes each.
@ Called from the UI paint task, after a paint; numbox_draw takes the widget lock as the stock paint does. HX Stomp only.
@ The box's black (NB_BLACK) and an off-white text are colours no stock paint uses, so a repaint under the box always reads as a change.
.syntax unified
.thumb
.include "numbox_calls.inc"

.thumb_func
.global numbox_give
numbox_give:                        @ r0 a box, r1 the framebuffer: give back what it covered, where the screen still shows what it drew
    movs r2, #0
    b boxpass

.thumb_func
.global numbox_draw
numbox_draw:                        @ r0 a box, r1 the framebuffer, r2 the text, r3 its length: the text in the box
    push {r4-r7, lr}
    mov r4, r0
    mov r5, r1
    mov r6, r2
    mov r7, r3
    movs r2, #1
    bl boxpass
    ldr r3, =NB_CALL_WIDGET_LOCK
    blx r3
    ldr r0, [r4, #NB_MADE]
    cbnz r0, made
    movs r0, #1
    str r0, [r4, #NB_MADE]
    add.w r0, r4, #NB_WIDGET
    add.w r1, r4, #NB_NODE
    ldr r3, =NB_CALL_TEXT_INIT      @ init(widget, node)
    blx r3
    add.w r0, r4, #NB_WIDGET
    ldr r1, [r4, #NB_FONT]
    ldr r3, =NB_CALL_TEXT_FONT
    blx r3
    add.w r0, r4, #NB_WIDGET
    ldr r1, [r4, #NB_COLOUR]
    ldr r3, =NB_CALL_TEXT_COLOR
    blx r3
made:
    add.w r0, r4, #NB_WIDGET
    ldr r1, [r4, #NB_TX]
    ldr r2, [r4, #NB_TOP]
    ldr r3, =NB_CALL_TEXT_POS
    blx r3
    add.w r0, r4, #NB_WIDGET
    ldr r1, [r4, #NB_ANCHOR]
    ldr r3, =NB_CALL_TEXT_ANCHOR
    blx r3
    add.w r0, r4, #NB_WIDGET
    mov r1, r6
    mov r2, r7
    ldr r3, =NB_CALL_TEXT_SET
    blx r3
    add.w r0, r4, #NB_WIDGET
    movs r1, #1
    ldr r3, =NB_CALL_TEXT_VISIBLE   @ marks it dirty, so the draw draws
    blx r3
    mov r0, r5
    mov r1, r5
    add.w r2, r4, #NB_WIDGET
    ldr r3, =NB_CALL_TEXT_DRAW      @ draw(fb, fb, widget), never its erase: that blacks what was under it for good
    blx r3
    ldr r3, =NB_CALL_WIDGET_UNLOCK
    blx r3
    mov r0, r4
    mov r1, r5
    movs r2, #2
    bl boxpass
    pop {r4-r7, pc}

boxpass:                            @ r0 a box, r1 the framebuffer, r2 the pass: 0 give back what it covered and forget it, 1 take what
    push {r4-r9, lr}                @ the screen shows under it, since a stock paint, and blank it, 2 keep what was drawn into it
    mov r9, r0
    ldr r8, [r9, #NB_DRAWN]
    cmp r2, #0
    it eq
    cmpeq r8, #0
    beq xout                        @ nothing to give back
    ldr r3, [r9, #NB_X]
    ldr r4, [r9, #NB_ROW]
    movs r5, #240
    mla r3, r3, r5, r4
    add.w r3, r1, r3, lsl #1        @ the bottom left pixel: column-major, bottom-up
    ldr r4, [r9, #NB_W]             @ columns
    ldr r5, [r9, #NB_H]
    add.w r6, r9, #NB_SAVE          @ what was under it
    mul r7, r4, r5
    add.w r7, r6, r7, lsl #1        @ what it drew
xcol:
    mov r1, r3
    mov r12, r5
xrow:
    ldrh r0, [r1]
    ldrh lr, [r7]
    cmp r2, #1
    beq xtake
    bhi xkeep
    cmp r0, lr                      @ give back only what is still ours
    itt eq
    ldrheq r0, [r6]
    strheq r0, [r1]
    b xnext
xtake:
    cmp r8, #0
    beq xsave                       @ newly drawn: all of it
    cmp r0, lr
    beq xblank
xsave:
    strh r0, [r6]
xblank:
    movs r0, #0
    strh r0, [r1]
    b xnext
xkeep:
    cbnz r0, xkept
    movs r0, #NB_BLACK
    strh r0, [r1]
xkept:
    strh r0, [r7]
xnext:
    adds r1, #2
    adds r6, #2
    adds r7, #2
    subs.w r12, r12, #1
    bne xrow
    add.w r3, r3, #480
    subs r4, #1
    bne xcol
    cmp r2, #2
    ite eq
    moveq r0, #1
    movne r0, #0
    cmp r2, #1
    it ne
    strne r0, [r9, #NB_DRAWN]       @ 0 given back, 1 drawn; a take leaves it as it was until the keep
xout:
    pop {r4-r9, pc}

.ltorg

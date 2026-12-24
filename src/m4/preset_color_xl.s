.syntax unified
.thumb
.include "xl_preset_color.inc"

.macro call_stock target
    ldr r12, =\target
    blx r12
.endm

.thumb_func
.global preset_ring_xl
preset_ring_xl:
    push {r0, r1, r4, lr}
    ldr r3, =PRESET_LIT
    blx r3
    adr r1, ring_colors
    ldr r1, [r1, r0, lsl #2]
    str r1, [sp, #4]
    pop {r0, r1, r4, lr}
    ldr r3, =0x28dbb309
    bx r3

.thumb_func
.global preset_icon_xl
preset_icon_xl:
    push {r0, r1, r4, lr}
    ldr r3, =PRESET_LIT
    blx r3
    adr r1, selected_icons
    ldr r2, [sp, #4]
    movw r3, #0x221
    cmp r2, r3
    it eq
    addeq r1, #20
    ldrh.w r1, [r1, r0, lsl #1]
    str r1, [sp, #4]
    pop {r0, r1, r4, lr}
    ldr r3, =0x28e2ade1
    bx r3

.thumb_func
.global preset_ring_dim_xl
preset_ring_dim_xl:
    it eq
    bxeq lr
    ldrb r1, [sp, #2]
    push {r4, r5, r6, lr}
    mov r4, r0
    mov r0, r1
    bl .Lfile_color
    cbz r0, ring_off
    subs r0, #1
    adr r1, dim_leds
    ldr r5, [r1, r0, lsl #2]
    mov r0, r4
    mov r1, r5
    call_stock 0x28dbb309
    movs r1, #1
    b ring_mode
ring_off:
    movs r1, #0
ring_mode:
    mov r0, r4
    call_stock 0x28dbb36d
    pop {r4, r5, r6, lr}
    ldr r12, =0x28dd8a59
    bx r12

.thumb_func
.global preset_icon_dim_xl
preset_icon_dim_xl:
    push {r0, r1, r4, lr}
    mov r0, r7
    bl .Lfile_color
    cbz r0, dim_icon_ready
    adr r1, dim_icons
    ldr r2, [sp, #4]
    movw r3, #0x152
    cmp r2, r3
    it eq
    addeq r1, #20
    subs r0, #1
    ldrh.w r1, [r1, r0, lsl #1]
    str r1, [sp, #4]
dim_icon_ready:
    pop {r0, r1, r4, lr}
    ldr r3, =0x28e2ade1
    bx r3

.Lfile_color:
    cmp r0, #127
    bhi invalid_slot
    push {r4-r6, lr}
    sub sp, #0x1c8
    mov r4, r0
    mov r0, sp
    call_stock 0x28df6289
    str r4, [sp, #4]
    mov r0, sp
    add r1, sp, #8
    call_stock 0x28df6671
    add r6, sp, #0x40
    ldr r0, [sp, #8]
    add r1, sp, #12
    mov r2, r6
    call_stock 0x28df57ed
    movs r5, #0
    mov r0, r6
    call_stock 0x28df60a5
    cmp r0, #0
    blt file_done
    add.w r0, r6, #0x18
    call_stock 0x28dad345
    cmp r0, #70
    blt file_close
    subs r1, r0, #8
    add.w r0, r6, #0x18
    movs r2, #0
    call_stock 0x28dad231
    cmp r0, #0
    blt file_close
    add.w r0, r6, #0x18
    add r1, sp, #0x2c
    movs r2, #8
    call_stock 0x28dad1c1
    cmp r0, #8
    bne file_close
    ldr r0, [sp, #0x2c]
    ldr r1, =0x4805c465
    cmp r0, r1
    bne file_close
    ldr r0, [sp, #0x30]
    bic r1, r0, #0xff000000
    ldr r2, =0x00435058
    cmp r1, r2
    bne file_close
    lsrs r0, r0, #24
    cmp r0, #10
    it ls
    movls r5, r0
file_close:
    mov r0, r6
    call_stock 0x28df5e19
file_done:
    mov r0, r5
    add sp, #0x1c8
    pop {r4-r6, pc}
invalid_slot:
    movs r0, #0
    bx lr

.thumb_func
.global preset_paint_xl
preset_paint_xl:                    @ after the Play paint, r1 the view: a colour no tile build has drawn yet goes on the current preset's tile
    push {r4-r8, lr}
    mov r4, r1
    ldrb r0, [r4, #3]
    cmp r0, #0
    bne paint_done
    ldr r3, =PRESET_LIT
    blx r3
    mov r8, r0
    adr r1, painted_color
    ldrb r0, [r1]
    cmp r0, r8
    beq paint_done
    call_stock 0x28d98cb5
    ldrb r0, [r0, #0x41]
    cmp r0, #0
    bne paint_done                  @ a bank pending: the build when it lands draws the colour, so try again then
    adr r1, painted_color
    strb r8, [r1]
    call_stock 0x28df62a9
    mov r6, r0
    call_stock 0x28d98c0d
    add r5, r0, #4
    ldr r2, =0x28e411ec             @ each tile's place in the bank, 0xff for none
    movs r7, #0
paint_find_tile:
    ldrb r0, [r5, r7, lsl #1]
    cmp r0, #13
    bne paint_next_tile
    ldrb r0, [r2, r7]
    and r1, r6, #3
    cmp r0, r1
    beq paint_tile
paint_next_tile:
    adds r7, #1
    cmp r7, #6
    blo paint_find_tile
    b paint_done
paint_tile:                         @ only the current preset's switch: before its build, the one being left still looks selected
    ldr r1, =0x281f561c
    ldrb r1, [r1, r7]
    cmp r1, #1
    bne paint_image
    adr r1, ring_colors
    ldr r1, [r1, r8, lsl #2]
    mov r0, r7
    call_stock 0x28dbb309
paint_image:
    movs r0, #0x24
    mla r0, r0, r7, r4
    ldr r3, [r0, #0x60]
    adr r1, selected_icons
    movs r2, #0
paint_find_icon:
    ldrh.w r0, [r1, r2, lsl #1]
    cmp r3, r0
    beq paint_icon_found
    adds r2, #1
    cmp r2, #20
    blo paint_find_icon
    b paint_done                    @ not drawn selected yet: the build to come draws it in this colour
paint_icon_found:
    cmp r2, #10
    ite lo
    movlo r2, r8
    addhs r2, r8, #10
    ldrh.w r0, [r1, r2, lsl #1]
    cmp r3, r0
    beq paint_done                  @ set_image blits at once, so setting a built tile's image again covers its texts
    call_stock 0x28e2ad41
    mov r0, r4
    mov r1, r7
    mov r2, r6
    call_stock 0x28dcb6ed           @ the stock tile build: the image through preset_icon_xl, then the texts over it
    call_stock 0x28e2adf1
paint_done:
    pop {r4-r8, pc}

.ltorg
.balign 4
ring_colors:
    .word 0x0300ff, 0x002dff, 0x00afd0, 0x00ff84, 0x00ff06
    .word 0x80ff00, 0xff3200, 0xff0032, 0x2800ff, 0xceff6b
dim_leds:
    .word 0x02000c, 0x000410, 0x000608, 0x000c08, 0x000901
    .word 0x060d00, 0x0d0400, 0x0b0003, 0x07000b, 0x0c1007
selected_icons:
    XL_SELECTED_IDS
dim_icons:
    XL_DIM_IDS
painted_color:
    .byte 0xff

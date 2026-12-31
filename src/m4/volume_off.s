@ volume_off.s - Global Settings > Ins/Outs > Volume Controls with a third value, Off: the VOLUME knob does nothing and the phones
@ and Main play at unity (tools/features/volume_off.py). This Volume Controls is a virtual setting in the stock one's slot (REPLACES):
@ Phones and Main+HP set the stock Volume Controls as its knob would, Off sets it to Phones, with which the app holds Main at 0 dB.
@ The two sends of the knob's level (I/O setting 0x9d, masterVolume: 0..1, 1.0 is 0 dB), the knob's and the boot's, come through
@ vo_level, which keeps the level and sends 1.0 instead while this is Off and the stock setting is Phones (HX Edit setting Main+HP
@ ends Off before any repaint). Entering Off sends 1.0; leaving it sends the knob's last level.
.syntax unified
.thumb
.include "hxtra.inc"
.include "vol.inc"                  @ GET_VALUE, SETTER_CONTEXT, SETTER of the unit's firmware; VO_LOCK, and with it the mutex calls
.equ STOCK_ID, 0x9c                 @ the stock Volume Controls: 1 Phones, 2 Main+HP
.equ STOCK_PHONES, 1
.equ STOCK_MAIN_HP, 2
.equ LEVEL_ID, 0x9d                 @ the knob's level, a float
.equ FLOAT_TYPE, 3
.equ UNITY, 0x3f800000              @ 1.0f: the knob fully up, 0 dB
.equ PHONES_V, 0                    @ this setting: 0 Phones, 1 Main+HP, 2 Off
.equ MAIN_HP_V, 1
.equ OFF_V, 2
.equ UNSEEN, 0xff

.thumb_func
vo_level:                           @ instead of the setter (context, 0x9d, &{type, value}, source) at the knob's level sends
    push {r0-r3, r4, lr}
    ldr r0, [r2, #4]
    adr r1, vo_knob
    str r0, [r1]
    movs r0, #1
    strb r0, [r1, #5]               @ a level seen
    bl vo_is_off
    cbz r0, 1f
    ldr r2, [sp, #8]
    mov.w r1, #UNITY
    str r1, [r2, #4]
1:  pop {r0-r3, r4, lr}
    ldr r12, =SETTER
    bx r12

.thumb_func
vo_changed:                         @ after the Global Settings slot repaint (view, ID): a turn of this setting
    cmp r1, #SETTING_VOLUME_OFF_CONTROLS
    it ne
    bxne lr
    b vo_sync

.thumb_func
vo_page:                            @ after the Global Settings page repaint: a click's reset to the default comes this way
    b vo_sync

vo_sync:                            @ the stock Volume Controls kept in step. A turn of this one sets it; otherwise it sets this one (the
    push {r4, r5, r6, lr}           @ first paint, a change from HX Edit): Main+HP is Main+HP, Phones is Phones unless this is Off
    sub sp, #8
.if VO_LOCK
    adr.w r0, vo_lock               @ one task at a time: the UI task's paints and the editor task's writes (Editor extras'
    ldr r3, =MUTEX_LOCK             @ 0x19) both come here, and each reads vo_seen, acts on it and writes it
    blx r3
.endif
    bl vo_setting
    mov r4, r0
    movs r0, #STOCK_ID
    mov r1, sp
    ldr r3, =GET_VALUE
    blx r3
    cmp r0, #0
    blt vo_sync_done                @ no value: nothing to keep in step
    ldr r5, [sp, #4]
    adr r6, vo_seen
    ldrb r0, [r6]
    cmp r0, #UNSEEN
    beq vo_sync_stock
    cmp r0, r4
    beq vo_sync_stock
    cmp r4, #MAIN_HP_V              @ this one turned: the stock follows, Off as Phones
    ite eq
    moveq r1, #STOCK_MAIN_HP
    movne r1, #STOCK_PHONES
    cmp r1, r5
    beq vo_sync_level
    str r1, [sp, #4]
    bl vo_set_stock
    b vo_sync_level
vo_sync_stock:                      @ the stock decides
    strb r4, [r6]                   @ the value before: the first paint's, or the one last kept
    mov r1, r4
    cmp r5, #STOCK_MAIN_HP
    bne 1f
    movs r1, #MAIN_HP_V
    b 2f
1:  cmp r4, #OFF_V
    it ne
    movne r1, #PHONES_V
2:  cmp r1, r4
    beq vo_sync_level
    mov r4, r1
    movs r0, #SETTING_VOLUME_OFF_CONTROLS
    bl hxtra_setting_set
vo_sync_level:                      @ the level for a change into or out of Off: unity, or the knob's again
    ldrb r0, [r6]
    strb r4, [r6]
    cmp r0, r4
    beq vo_sync_done                @ in step, as the boot's send had it
    cmp r4, #OFF_V
    beq vo_sync_unity
    cmp r0, #OFF_V
    bne vo_sync_done
    ldrb r0, [r6, #1]
    cbz r0, vo_sync_done            @ no level seen: nothing to go back to
    adr r1, vo_knob
    ldr r0, [r1]
    bl vo_send
    b vo_sync_done
vo_sync_unity:
    mov.w r0, #UNITY
    bl vo_send
vo_sync_done:
.if VO_LOCK
    adr.w r0, vo_lock
    ldr r3, =MUTEX_UNLOCK
    blx r3
.endif
    add sp, #8
    pop {r4, r5, r6, pc}

vo_set_stock:                       @ (-, -; the record {type, value} at the caller's sp): the stock Volume Controls, as its knob writes it
    push {r4, lr}
    add r4, sp, #8                  @ the caller's record: past this push
    ldr r3, =SETTER_CONTEXT
    blx r3
    movs r1, #STOCK_ID
    mov r2, r4
    movs r3, #1
    ldr r12, =SETTER
    blx r12
    pop {r4, pc}

vo_send:                            @ (r0 a float's bits): the knob's level to the DSP, as the knob sends it, past vo_level
    push {r4, lr}
    sub sp, #8
    movs r1, #FLOAT_TYPE
    strb r1, [sp]
    str r0, [sp, #4]
    ldr r3, =SETTER_CONTEXT
    blx r3
    movs r1, #LEVEL_ID
    mov r2, sp
    movs r3, #0
    ldr r12, =SETTER
    blx r12
    add sp, #8
    pop {r4, pc}

vo_is_off:                          @ -> r0 1 when this is Off and the stock setting is Phones, else 0
    push {r4, lr}
    sub sp, #8
    bl vo_setting
    cmp r0, #OFF_V
    bne 1f
    movs r0, #STOCK_ID
    mov r1, sp
    ldr r3, =GET_VALUE
    blx r3
    cmp r0, #0
    blt 1f
    ldr r0, [sp, #4]
    cmp r0, #STOCK_PHONES
    bne 1f
    movs r0, #1
    b 2f
1:  movs r0, #0
2:  add sp, #8
    pop {r4, pc}

vo_setting:                         @ -> r0 this setting, 0..its max
    movs r0, #SETTING_VOLUME_OFF_CONTROLS
    movs r1, #SETTING_VOLUME_OFF_CONTROLS_MAX
    movs r2, #SETTING_VOLUME_OFF_CONTROLS_DEFAULT
    b hxtra_setting_get

HXTRA_SETTING_GET
HXTRA_SETTING_SET
.ltorg
.balign 4
.if VO_LOCK
vo_lock:                            @ vo_sync's own mutex, the ROM's kind: {owner task, count}, free while both are 0. Not the
    .word 0, 0                      @ settings store's: the stock setter drops that one before its change notice takes the DSP
.endif                              @ model's lock, and holding it across the setter here would take the two in the other order
vo_knob:                            @ the knob's last level, a float's bits
    .word 0
vo_seen:                            @ this setting as last kept in step, then whether vo_knob holds a level
    .byte UNSEEN, 0
.balign 4

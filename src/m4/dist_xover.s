@ dist_xover.s - Global Setting Auto-Gain (tools/features/dist_xover.py): the distortions' Mix knob without its auto gain (Off, the
@ default: the stock block's level) or with it (On). The setting rides to the DSP inside USB Input Trim as the code word
@ trim + 1000 * (40 + on), clear of USB monitoring's and the Phones block's K 1..30 and DI Blend's band, which the DSP takes
@ off again (src/sharc/dist_xover.asm, tools/patch_autogain.py) and posts to the mixers; the plain trim follows, so the app's last
@ value is never a code word the I/O init could copy into USB In 1/2 Trim. It goes after each send of path A's destination (an
@ app's rebuild, a preset's load, a routing change), after USB monitoring's sends, and at once when the setting turns.
.syntax unified
.thumb
.include "hxtra.inc"
.equ PARAM_FIND, 0x28df35a1         @ (ctx, instance, name's Entry 3 string, &handle): an app parameter's handle, < 0 when it has none
.equ PARAM_SEND, 0x28df35e9         @ (ctx, instance, handle, &{u8 type, u32 value}): an app parameter to the DSP
.equ GET_VALUE, 0x28e1f845          @ (ID, &{type, value}): a Global Setting, < 0 when it has none
.equ TRIM_NAME, 4209                @ usbInGain0_1, USB Input Trim: a float the DSP's Level gains [99] and [105] take as it comes
.equ TRIM_ID, 0x99                  @ its Global Setting, USB In 1/2 Trim
.equ STEP, 1000                     @ trim + STEP * K, as dist_xover.asm and usb_monitor.asm split it
.equ K_OFF, 40                      @ K of Off; On is K_OFF + 1
.equ APP_SIZE, 0x6484               @ an app's size in the array at [ctx]

.thumb_func
ag_sent:                            @ after 0x28df5760(ctx, app, path, value) at an app's rebuild: path A's send
    cmp r2, #0
    it ne
    bxne lr
    b ag_send

.thumb_func
ag_routed:                          @ after 0x28e002a8(ctx, path, dsp, value), which sends a path's destination of the app at [ctx] + APP_SIZE * dsp
    cmp r1, #0
    it ne
    bxne lr
    ldr r1, [r0]
    movw r3, #APP_SIZE
    mla r1, r3, r2, r1
    b ag_send

.thumb_func
ag_changed:                         @ after the Global Settings slot repaint CHANGED(view, ID): a turn of this setting
    cmp r1, #SETTING_DIST_XOVER_AUTO_GAIN
    it ne
    bxne lr
    b ag_again

.thumb_func
ag_page:                            @ after the Global Settings page repaint: a click's reset to the default comes this way
    push {r3, lr}
    bl ag_setting
    adr r1, ag_last
    ldrb r1, [r1, #4]
    subs r1, #1
    cmp r0, r1
    pop {r3, lr}
    it eq
    bxeq lr
    b ag_again

ag_again:                           @ the setting to app 0 of the context the last send used; none before the first send
    adr r1, ag_last
    ldr r0, [r1]
    cmp r0, #0
    it eq
    bxeq lr
    ldr r1, [r0]
    b ag_send

ag_send:                            @ (ctx, app): the setting to the DSP inside USB Input Trim
    push {r4-r7, lr}
    sub sp, #20                     @ the value {type, value} at sp, the handle at sp + 8, the trim {type, value} at sp + 12
    adr r2, ag_last
    str r0, [r2]
    ldr r4, [r0, #0xc]
    adds r4, #4                     @ the parameter context, as 0x28df5760 takes it
    ldr.w r5, [r1, #0xac8]          @ the app's instance
    mov r0, r4
    mov r1, r5
    movw r2, #TRIM_NAME
    add r3, sp, #8
    ldr r6, =PARAM_FIND
    blx r6                          @ looked up each time: a rebuilt app gets new handles
    cmp r0, #0
    blt ag_send_done
    movs r0, #TRIM_ID
    add r1, sp, #12
    ldr r6, =GET_VALUE
    blx r6
    cmp r0, #0
    bge ag_send_trim
    movs r0, #0                     @ no trim stored: 0 dB, a float 0
    str r0, [sp, #12]
    str r0, [sp, #16]
ag_send_trim:
    bl ag_setting
    adr r1, ag_last
    adds r2, r0, #1
    strb r2, [r1, #4]               @ what went, + 1
    adds r0, #K_OFF
    movw r1, #STEP
    muls r0, r1, r0
    vmov s0, r0
    vcvt.f32.s32 s0, s0
    vldr s1, [sp, #16]
    vadd.f32 s0, s0, s1
    bl ag_param                     @ the code word
    vldr s0, [sp, #16]
    bl ag_param                     @ then the trim alone
ag_send_done:
    add sp, #20
    pop {r4-r7, pc}

ag_param:                           @ (s0 the value): usbInGain0_1 to the DSP with the trim's own type; r4, r5 and the frame as ag_send's
    push {r7, lr}
    add r7, sp, #8                  @ ag_send's sp
    vstr s0, [r7, #4]
    ldr r1, [r7, #12]
    strb r1, [r7]
    mov r0, r4
    mov r1, r5
    ldr r2, [r7, #8]
    mov r3, r7
    ldr r6, =PARAM_SEND
    blx r6
    pop {r7, pc}

ag_setting:                         @ -> r0 the setting: 0 Off, 1 On
    push {r3, lr}
    movs r0, #SETTING_DIST_XOVER_AUTO_GAIN
    movs r1, #SETTING_DIST_XOVER_AUTO_GAIN_MAX
    movs r2, #SETTING_DIST_XOVER_AUTO_GAIN_DEFAULT
    bl hxtra_setting_get
    pop {r3, pc}

HXTRA_SETTING_GET

.ltorg
.balign 4
ag_last:                            @ the context the last send used (word 0), the setting it sent + 1 (byte 4; 0: none yet)
    .word 0
    .word 0

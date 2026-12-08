@ usb_monitor.s - Path A Out: where path A's Output block goes. Send/USB and USB Only send it to the Send bus instead of Main L/R:
@ the Send jacks and USB 3/4 to the computer, so a DAW can monitor the processed sound while Main and the phones play only what it
@ sends back on USB 1/2. USB Only also silences the Send jacks: the setting rides to the DSP inside USB Input Trim, sent after each
@ send of path A's destination as trim + 1000 * (mode + 1), which the DSP splits again (src/sharc/usb_monitor.asm, its mode word;
@ tools/patch_usbmon.py). Main+Snd keeps path A on Main; the DSP adds Main into the Send jacks (src/sharc/main_send.asm). The swap happens where the destination goes to the DSP, so every preset follows the setting.
@ USB In 3/4 Trim is the stock I/O setting 0xa2, which has no app parameter on the HX Stomp: after each I/O init its record takes
@ USB In 1/2 Trim's limits, and its stock setters' sends go to USB Input Trim instead, as the trim in dB + 1000 * 30: a code word
@ as the mode's is, which the DSP tells from the mode word by its 30, above every K a mode word carries (usb_monitor.asm's CTRL_80,
@ or with the Phones block phones_block.asm's, which hands it to usb_monitor.asm's CTRL_T34); um_mode sends it again just before the mode
@ word, 0 dB too, so that after a preset's load the mode word is the last value usbInGain0_1 got.
.syntax unified
.thumb
.include "hxtra.inc"
.include "usb_monitor.inc"            @ UM_PHONES in a build with the Phones block (tools/features/usb_monitor.py)
.equ ENGINE, 0x28d92a99             @ () -> the engine the UI's block calls take
.equ SET_OUTPUT, 0x28e03c69         @ (engine, grid position, value): an Output block's destination, as when Path B's merge moves
.equ PARAM_FIND, 0x28df35a1         @ (ctx, instance, name's Entry 3 string, &handle): an app parameter's handle, < 0 when it has none
.equ PARAM_SEND, 0x28df35e9         @ (ctx, instance, handle, &{u8 type, u32 value}): an app parameter to the DSP
.equ GET_VALUE, 0x28e1f845          @ (ID, &{type, value}): a Global Setting, < 0 when it has none
.equ TRIM_NAME, 4209                @ usbInGain0_1, USB Input Trim: a float the DSP's Level gains [99] and [105] take as it comes
.equ TRIM_ID, 0x99                  @ its Global Setting, USB In 1/2 Trim (an I/O setting): GET_VALUE gives what the stock last sent
.equ CODE_STEP, 1000                @ trim + CODE_STEP * (mode + 1): above any trim, as usb_monitor.asm splits it; with the Phones
                                    @ block, trim + CODE_STEP * K, K = mode + 1 + 5 * H, as phones_block.asm splits it
.equ CODE_MIN, 500                  @ above it USB Input Trim carries a code word, as both CTRL_80s read it
.equ T34_CODE, 30                   @ trim + CODE_STEP * T34_CODE: USB In 3/4 Trim's word, 29940..30018, 0 dB 30000.0 exactly
.equ PHONES_SEND, 1                 @ the Phones block's Phones Monitor: 0 Main L/R, 1 Send, 2 HP Block, 3 Dry, 4 Input
.equ OUTPUT_A, 9                    @ path A's Output block's grid position
.equ MAIN, 1
.equ SEND, 6
.equ FLOAT, 3                       @ a setting's type: a float
.equ IO_STORE, 0x2845e98c           @ the I/O settings' records from ID 0x96, 0x2c bytes: key +0, type +4, value +8, limits +0xc..+0x2b
.equ TRIM_RECORD, IO_STORE + 0x2c * (TRIM_ID - 0x96)
.equ T34_RECORD, IO_STORE + 0x2c * (SETTING_USB_MONITOR_USB34_TRIM - 0x96)
.equ LIMITS, 0xc                    @ the app parameter's record, 32 bytes: the step's range and steps, the default, the handle at +0x1c
.equ HANDLE, 0x1c
.equ STORE_LOCK, 0x2845ee88         @ the settings stores' mutex: it nests, as the I/O reset 0x28e1fe98 holds it around the setters'
.equ MUTEX_LOCK, 0x28e24c01
.equ MUTEX_UNLOCK, 0x28e24bb1
.equ STEP_SET, 0x28e1f459           @ (ctx, ID, &{type, value}, how): the setter of a knob's step, as the I/O reset 0x28e1fe98 calls it
.equ T34_MIN, 0xc2700000            @ -60.0f and 18.0f, USB In 1/2 Trim's limits
.equ T34_MAX, 0x41900000

.thumb_func
um_send:                            @ owns 0x28df5760(ctx, app, path, value), which sends a path's destination to the DSP; r12 its stock
    push {r4-r8, lr}
    mov r4, r0
    mov r5, r1
    mov r6, r2
    mov r7, r3
    mov r8, r12
    cbnz r6, um_send_call           @ path B: as it came
    cmp r7, #MAIN
    bne um_send_note
    bl um_wanted
    mov r7, r0
um_send_note:
    adr r1, um_sent
    strb r7, [r1]
um_send_call:
    mov r0, r4
    mov r1, r5
    mov r2, r6
    mov r3, r7
    blx r8
    cbnz r6, um_send_done
    cmp r0, #0
    blt um_send_done                @ the stock send gave up before reading the app: so does the mode
    mov r7, r0                      @ the stock send's result
.ifdef UM_PHONES
    adr r1, um_ctx
    strd r4, r5, [r1]               @ for um_resend: the trim's handle is found only with this send's context and app
.endif
    mov r0, r4
    mov r1, r5
    bl um_mode
    mov r0, r7
um_send_done:
    pop {r4-r8, pc}

um_mode:                            @ (ctx, app): USB In 3/4 Trim, then the setting, to the DSP inside USB Input Trim
    push {r4-r7, lr}
    sub sp, #20                     @ the value {type, value} at sp, the handle at sp + 8, the trim {type, value} at sp + 12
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
    blt um_mode_done
    movs r0, #SETTING_USB_MONITOR_USB34_TRIM
    mov r1, sp
    ldr r6, =GET_VALUE
    blx r6
    cmp r0, #0
    blt um_mode_word                @ none stored: the mode word alone
    ldrb r0, [sp]                   @ GET_VALUE writes the type's byte alone
    vldr s0, [sp, #4]
    bl um_t34_db
    mov r0, r4
    mov r1, r5
    ldr r2, [sp, #8]
    bl um_t34_send                  @ first: the mode word goes last
um_mode_word:
    movs r0, #TRIM_ID
    add r1, sp, #12
    ldr r6, =GET_VALUE
    blx r6
    cmp r0, #0
    bge um_mode_trim
    movs r0, #0                     @ no trim stored: 0 dB, a float 0
    str r0, [sp, #12]
    str r0, [sp, #16]
um_mode_trim:
    bl um_setting
    adr r1, um_sent
    strb r0, [r1, #1]
    adds r0, #1
.ifdef UM_PHONES
    mov r7, r0                      @ with the Phones block, its mode in the same word: K = U + 5 * H (phones_block.asm)
    movs r0, #SETTING_PHONES_BLOCK_MONITOR
    movs r1, #SETTING_PHONES_BLOCK_MONITOR_MAX
    movs r2, #SETTING_PHONES_BLOCK_MONITOR_DEFAULT
    bl hxtra_setting_get
    cmp r0, #PHONES_SEND            @ H: 1 for Main L/R and Send, else the value
    it lo
    movlo r0, #PHONES_SEND
    movs r1, #5
    muls r0, r1, r0
    add r0, r7
.endif
    movw r1, #CODE_STEP
    muls r0, r1, r0
    vmov s0, r0
    vcvt.f32.s32 s0, s0
    vldr s1, [sp, #16]
    vadd.f32 s0, s0, s1
    vstr s0, [sp, #4]
    ldr r1, [sp, #12]
    strb r1, [sp]                   @ the trim's own type
    mov r0, r4
    mov r1, r5
    ldr r2, [sp, #8]
    mov r3, sp
    ldr r6, =PARAM_SEND
    blx r6
um_mode_done:
    add sp, #20
    pop {r4-r7, pc}

.thumb_func
um_io_send_r4:                      @ the click's reset 0x28e1fb7c sends with the ID in r4
    mov r12, r4
    b um_io_send
.thumb_func
um_io_send_r5:                      @ the step's setter 0x28e1f458 and the setter 0x28e1f8f4 send with the ID in r5
    mov r12, r5
um_io_send:                         @ owns their PARAM_SEND(ctx, instance, handle, &{type, value}) of an I/O setting, r12 the ID
    cmp r12, #SETTING_USB_MONITOR_USB34_TRIM
    beq 1f
    ldr r12, =PARAM_SEND
    bx r12
1:  push {r4-r6, lr}
    mov r4, r0
    mov r5, r1
    mov r6, r3
    ldrb r0, [r6]
    vldr s0, [r6, #4]
    bl um_t34_db
    movs r0, #FLOAT
    strb r0, [r6]                   @ the setter stores what it sent from here
    vstr s0, [r6, #4]
    ldr r2, =TRIM_RECORD
    ldr r2, [r2, #HANDLE]
    cbz r2, 2f                      @ no app parameter: the init found none for USB In 1/2 Trim either
    mov r0, r4
    mov r1, r5
    bl um_t34_send
2:  movs r0, #0                     @ sent or not, the setter stores it and tells the menu and HX Edit
    pop {r4-r6, pc}

um_t34_send:                        @ (ctx, instance, handle, s0 the trim in dB) -> PARAM_SEND's result: the USB In 3/4 Trim word
    push {r3, lr}
    sub sp, #8
    movw r3, #CODE_STEP * T34_CODE
    vmov s1, r3
    vcvt.f32.s32 s1, s1
    vadd.f32 s0, s0, s1
    movs r3, #FLOAT
    str r3, [sp]
    vstr s0, [sp, #4]
    mov r3, sp
    ldr r12, =PARAM_SEND
    blx r12
    add sp, #8
    pop {r3, pc}

um_t34_db:                          @ (r0 type, s0 value) -> s0 USB In 3/4 Trim in dB: a float within its limits, else 0 dB
    cmp r0, #FLOAT
    bne 1f
    vcmp.f32 s0, s0
    vmrs APSR_nzcv, fpscr
    bvs 1f                          @ a NaN
    ldr r0, =T34_MIN
    vmov s1, r0
    vcmp.f32 s0, s1
    vmrs APSR_nzcv, fpscr
    it lt
    vmovlt.f32 s0, s1
    ldr r0, =T34_MAX
    vmov s1, r0
    vcmp.f32 s0, s1
    vmrs APSR_nzcv, fpscr
    it gt
    vmovgt.f32 s0, s1
    bx lr
1:  movs r0, #0
    vmov s0, r0
    bx lr

.thumb_func
um_io_init_save:                    @ before the I/O store's init 0x28e20368: USB In 1/2 Trim's {type, value}, for um_io_init
    push {r4, lr}
    ldr r0, =STORE_LOCK
    ldr r3, =MUTEX_LOCK
    blx r3
    ldr r0, =TRIM_RECORD
    ldr r2, [r0, #4]
    ldr r3, [r0, #8]
    adr r1, um_trim_saved
    stm r1, {r2, r3}
    ldr r0, =STORE_LOCK
    ldr r3, =MUTEX_UNLOCK
    blx r3
    pop {r4, pc}

.thumb_func
um_io_init:                         @ after the I/O store's init 0x28e20368: USB In 1/2 Trim never keeps a code word from it, and
                                    @ USB In 3/4 Trim's record takes USB In 1/2 Trim's limits
    push {r4-r6, lr}
    ldr r0, =STORE_LOCK
    ldr r3, =MUTEX_LOCK
    blx r3
    ldr r0, =TRIM_RECORD
    ldrb r1, [r0, #4]
    cmp r1, #FLOAT
    bne 2f
    vldr s0, [r0, #8]
    movw r1, #CODE_MIN
    vmov s1, r1
    vcvt.f32.s32 s1, s1
    vcmp.f32 s0, s1
    vmrs APSR_nzcv, fpscr
    ble 2f                          @ a trim (or a NaN)
    adr r1, um_trim_saved           @ a code word the init copied from the app's usbInGain0_1
    ldm r1, {r2, r3}
    uxtb r1, r2
    cmp r1, #FLOAT
    bne 3f
    vmov s0, r3
    vcmp.f32 s0, s1
    vmrs APSR_nzcv, fpscr
    it gt
    movgt r3, #0                    @ a code word before the init too: 0 dB
3:  str r2, [r0, #4]
    str r3, [r0, #8]
2:  ldr r1, [r0]
    movw r2, #TRIM_NAME
    cmp r1, r2
    bne 1f                          @ the init stopped before USB In 1/2 Trim: its limits are not there
    ldr r1, =T34_RECORD
    adds r0, #LIMITS
    adds r1, #LIMITS
    ldm r0!, {r2-r5}
    stm r1!, {r2-r5}
    ldm r0!, {r2-r5}
    stm r1!, {r2-r5}
    ldr r1, =T34_RECORD
    movs r2, #0
    str r2, [r1, #HANDLE]           @ USB In 1/2 Trim's handle would send its setters' value to the 1/2 trim: um_io_send sends it
    ldrb r3, [r1, #4]
    cmp r3, #FLOAT
    beq 1f
    movs r3, #FLOAT                 @ the boot's record is all 0: 0 dB
    strb r3, [r1, #4]
    str r2, [r1, #8]
1:  ldr r0, =STORE_LOCK
    ldr r3, =MUTEX_UNLOCK
    blx r3
    pop {r4-r6, pc}

.thumb_func
um_io_reset:                        @ after the Global Settings reset's I/O step 0x28e1fe98(ctx), which leaves 0xa2: 0 dB, sent
    push {r4, lr}
    sub sp, #8
    movs r2, #FLOAT
    movs r3, #0
    strd r2, r3, [sp]
    movs r1, #SETTING_USB_MONITOR_USB34_TRIM
    mov r2, sp
    ldr r12, =STEP_SET
    blx r12
    add sp, #8
    pop {r4, pc}

.thumb_func
um_changed:                         @ after the Global Settings slot repaint CHANGED(view, ID): a turn of this setting
    cmp r1, #SETTING_USB_MONITOR_PATH_A
    it ne
    bxne lr
    b um_apply

.thumb_func
um_page:                            @ after the Global Settings page repaint: a click's reset to the default comes this way
    b um_apply

um_apply:                           @ sends path A's destination again when it is Main or Send and the setting wants another, or another mode
    push {r4, r5, r6, lr}
    adr r1, um_sent
    ldrb r4, [r1]
    ldrb r5, [r1, #1]
    cmp r4, #MAIN
    it ne
    cmpne r4, #SEND
    bne um_apply_done               @ unsent, or path A's Output is off
    bl um_wanted
    mov r6, r0
    bl um_setting
    cmp r6, r4
    it eq
    cmpeq r0, r5
    beq um_apply_done
    ldr r3, =ENGINE
    blx r3
    movs r1, #OUTPUT_A
    movs r2, #MAIN                  @ um_send swaps it for what the setting wants, then sends the mode
    ldr r3, =SET_OUTPUT
    blx r3
um_apply_done:
    pop {r4, r5, r6, pc}

.ifdef UM_PHONES
.thumb_func
um_resend:                          @ the code word again, as a turn of the Phones block's Phones Monitor asks (src/m4/phones_block.s), with
    adr r12, um_ctx                 @ the last path A send's context and app; path A's destination is left as the preset has it
    ldrd r0, r1, [r12]
    cmp r0, #0
    it eq
    bxeq lr                         @ no send yet: the boot's carries it
    b um_mode
.endif

um_wanted:                          @ -> r0 path A's destination for a preset's Main: SEND for Send/USB and USB Only, else MAIN (Main+Snd too)
    push {r3, lr}
    bl um_setting
    subs r0, #1
    cmp r0, #1
    ite ls
    movls r0, #SEND
    movhi r0, #MAIN
    pop {r3, pc}

um_setting:                         @ -> r0 the setting, 0..its max
    push {r3, lr}
    movs r0, #SETTING_USB_MONITOR_PATH_A
    movs r1, #SETTING_USB_MONITOR_PATH_A_MAX
    movs r2, #SETTING_USB_MONITOR_PATH_A_DEFAULT
    bl hxtra_setting_get
    pop {r3, pc}

HXTRA_SETTING_GET

.ltorg
um_sent:                            @ what um_send last sent for path A: its destination in byte 0, the mode in byte 1
    .word 0xffff
um_trim_saved:                      @ USB In 1/2 Trim's {type, value} before the last I/O init
    .space 8
.ifdef UM_PHONES
um_ctx:                             @ the last path A send's context and app
    .word 0, 0
.endif

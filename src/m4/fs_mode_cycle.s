@ fs_mode_cycle.s - FS Mode> / <FS Mode and MIDI CC 71's 4 and 5 step the footswitch mode past the modes FS Mode Cycle leaves out
.syntax unified
.thumb
.include "hxtra.inc"

.equ FS_MODE, 0x15
.equ LAST_MODE, 3
.equ NO_MODE, 0xff
.equ VALUE, 4

.thumb_func
.global fs_mode_cycle_step
fs_mode_cycle_step:                 @ before the setter (context, FS_MODE, &{2, mode}, how), which has not written the step yet
    push {r4, r5, r6, lr}
    mov r4, r2
    movs r0, #SETTING_FS_MODE_CYCLE_SKIP
    movs r1, #SETTING_FS_MODE_CYCLE_SKIP_MAX
    movs r2, #SETTING_FS_MODE_CYCLE_SKIP_DEFAULT
    bl hxtra_setting_get
    cbz r0, fmc_done
    mov r5, r0
    movs r0, #FS_MODE
    movs r1, #LAST_MODE
    movs r2, #NO_MODE
    bl hxtra_setting_get
    cmp r0, #LAST_MODE
    bhi fmc_done
    ldr r1, [r4, #VALUE]
    subs r1, r1, r0
    and r1, r1, #LAST_MODE
    cmp r1, #1
    beq fmc_walk
    cmp r1, #LAST_MODE
    bne fmc_done
fmc_walk:
    movs r2, #LAST_MODE + 1
fmc_next:
    adds r0, r0, r1
    and r0, r0, #LAST_MODE
    lsr.w r3, r5, r0
    lsls r3, r3, #31
    beq fmc_found
    subs r2, #1
    bne fmc_next
    b fmc_done
fmc_found:
    str r0, [r4, #VALUE]
fmc_done:
    pop {r4, r5, r6, pc}

HXTRA_SETTING_GET

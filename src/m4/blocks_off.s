@ blocks_off.s - the Metronome and Hold Sustain load off and are left alone by snapshots: a preset saved with one of them on comes
@ up with the block off and its footswitch unlit, as a press that turned it off would leave them; snapshot select leaves its on/off
@ as it is; and its menu shows no Snapshot Bypass, as the Output block's. tools/features/blocks_off.py hooks the handlers.
.syntax unified
.thumb
.include "blocks_off.inc"           @ BLOCKS_OFF_COUNT and BLOCKS_OFF_IDS: the blocks' preset model IDs (tools/features/blocks_off.py)
                                    @ and LM_SELECT_SKIPS, the looper mode's lm_select_skips, or 0 in a build without it
.equ GRAPH, 0x28d92a99              @ () -> the block graph, as the footswitch toggle passes it
.equ MEMSET, 0x28e24b79             @ (p, value, n)
.equ BLOCK_INFO, 0x28e0fe95         @ (graph, block, &info[0x34]): the preset model ID at info + 1; an unknown block leaves it
.equ BYPASSED, 0x28e04515           @ (graph, block, &byte): 1 when bypassed; an unknown block leaves it
.equ COLOUR, 0x28e0f0ed             @ (graph, block, 1, &byte): the block's LED colour
.equ RGB, 0x28db7e1d                @ (colour, lit) -> its {r, g, b}
.equ SET_BYPASS, 0x28e0f885         @ (graph, block, bypassed, source) -> <0 on error
.equ IS_OUTPUT, 0x28e0f9bd          @ (block, flag) -> 1 for the Output block
.equ REC_FX, 6                      @ a block record's type for an effect
.equ REC_ID, 6                      @ in a block record: its model's preset model ID, unaligned
.equ REC_ON, 0xf                    @ in a block record: on (1) or off (0)
.equ NODE_TYPE, 9                   @ in a footswitch node: 1 when it turns a block on and off
.equ NODE_BLOCK, 0xc
.equ NODE_LIT, 0x20
.equ NODE_RGB, 0x21
.equ INFO, 0x34

.thumb_func
blocks_off_rec_off:                 @ before a preset load applies a block record (engine, location, record)
    ldrb r3, [r2]
    cmp r3, #REC_FX
    bne 1f
    push {r2, lr}
    ldr.w r0, [r2, #REC_ID]
    bl listed
    pop {r2, lr}
    cbz r0, 1f
    movs r3, #0
    strb r3, [r2, #REC_ON]
1:  bx lr

.thumb_func
blocks_off_fs_unlit:                @ before a preset load puts a footswitch node in its list (list, node)
    ldrb r3, [r1, #NODE_TYPE]
    cmp r3, #1
    bne 9f
    ldrb.w r3, [r1, #NODE_LIT]
    cmp r3, #0
    beq 9f
    push {r4, lr}
    sub sp, #8                      @ a byte at sp
    mov r4, r1
    ldr r0, [r4, #NODE_BLOCK]
    bl listed_block
    cbz r0, 8f
    movs r3, #0
    strb r3, [sp]
    ldr r3, =GRAPH
    blx r3
    mov r2, sp
    ldr r1, [r4, #NODE_BLOCK]
    ldr r3, =BYPASSED
    blx r3
    cmp r0, #0
    blt 8f
    ldrb r3, [sp]
    cbz r3, 8f                      @ the block is on: the LED as saved
    movs r3, #0
    strb.w r3, [r4, #NODE_LIT]
    ldr r3, =GRAPH
    blx r3
    mov r3, sp
    movs r2, #1
    ldr r1, [r4, #NODE_BLOCK]
    ldr r12, =COLOUR
    blx r12
    ldrb r0, [sp]
    movs r1, #0
    ldr r3, =RGB
    blx r3
    ldrh r3, [r0]
    ldrb r2, [r0, #2]
    strb.w r2, [r4, #NODE_RGB + 2]
    strh.w r3, [r4, #NODE_RGB]
8:  add sp, #8
    pop {r4, pc}
9:  bx lr

.thumb_func
blocks_off_select:                  @ in place of snapshot select's call of SET_BYPASS (graph, block, bypassed, source)
    push {r0-r4, lr}
.if LM_SELECT_SKIPS
    ldr r3, =LM_SELECT_SKIPS        @ (graph, block) -> 1 for a block no select sets: a 6 Switch Looper
    blx r3
    mov r4, r0
    ldm sp, {r0-r3}
    cbnz r4, 2f
.endif
    mov r0, r1
    bl listed_block
    mov r4, r0
2:  pop {r0-r3}
    cbnz r4, 1f
    pop {r4, lr}
    ldr pc, =SET_BYPASS
1:  movs r0, #0                     @ done: select goes on to the next slot
    pop {r4, pc}

.thumb_func
blocks_off_hidden:                  @ in place of IS_OUTPUT (block, flag) in the paint and the turn of the Snapshot Bypass item
    push {r4, lr}
    mov r4, r0
    ldr r3, =IS_OUTPUT
    blx r3
    cbnz r0, 1f
    mov r0, r4
    bl listed_block
1:  pop {r4, pc}

.thumb_func
listed_block:                       @ (block) -> 1 when its model is one of the blocks', else 0 (for an unknown block too)
    push {r4, lr}
    sub sp, #INFO + 4
    mov r4, r0
    mov r0, sp
    movs r1, #0
    movs r2, #INFO
    ldr r3, =MEMSET
    blx r3
    ldr r3, =GRAPH
    blx r3
    mov r2, sp
    mov r1, r4
    ldr r3, =BLOCK_INFO
    blx r3
    cmp r0, #0
    blt 1f
    ldr.w r0, [sp, #1]
    bl listed
    b 2f
1:  movs r0, #0
2:  add sp, #INFO + 4
    pop {r4, pc}

.thumb_func
listed:                             @ (preset model ID) -> 1 when it is one of the blocks', else 0
    adr r1, ids
    movs r2, #BLOCKS_OFF_COUNT
1:  ldr r3, [r1], #4
    cmp r0, r3
    beq 2f
    subs r2, #1
    bne 1b
    movs r0, #0
    bx lr
2:  movs r0, #1
    bx lr
.ltorg
.balign 4
ids:
    BLOCKS_OFF_IDS

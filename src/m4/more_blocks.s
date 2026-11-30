@ more_blocks.s - EXTRA more block objects E[0..EXTRA-1], bound to the SHARC's unused standard FX slots fx.5.. (tools/features/more_blocks.py).
@ Stock keeps nine objects in the one path struct (general 0..4, typed 5..7 lent to effects, 8 the Looper's), so a preset holds 8
@ blocks. A general kind takes 0..4, then an added object, and only then a typed object 5..7: the typed ones stay free for the
@ amp-class kinds, so no amp has to evict an effect (stock's eviction does not send the moved block's parameters to the SHARC).
.syntax unified
.thumb
.include "more_blocks.inc"          @ EXTRA (1..8)

.equ OBJ, 0x9f4                     @ a block object, as the path struct's nine
.equ FX5, 0xfef                     @ Entry 3 string 'fx.5'; fx.5 + i up to 'fx.12' (0xff6)
.equ HARNESS, 0x915                 @ HD2_AppFxHarnessMono, the alternative init selects in fx.0..fx.4
.equ BYPASS_MODE, 0x919
.equ MODEL_SLOT, 0x916
.equ IN_USE, 0x24                   @ bit 0: claimed
.equ KIND, 0x28
.equ SHELL, 0x2c
.equ CONTAINER, 0x30
.equ COST, 0x44
.equ MODEL, 0x54

.equ FIND, 0x28df3559               @ (graph, parent, type id, &handle) -> <0 when absent
.equ SELECT, 0x28df3595             @ (graph, container, alternative id, &alt, [sp] 0)
.equ ACTIVATE, 0x28df35d9           @ (graph, container, alt)
.equ FIND_PARAM, 0x28df35a1         @ (graph, node, id, &out)
.equ MEMSET, 0x28e24b79             @ (dst, byte, n)
.equ FREE, 0x28dfcee5               @ (ctx, handle, with_looper, &out, [sp] &out2): the clear's per-object free

.equ INIT_CONT, 0x28df66fb          @ init after the looper's bind and the two instructions mb_init redoes
.equ INPUT_IDS, 0x28e3db50          @ the literal of the ldr r3 the b.w took
.equ CLAIM, 0x28df4fd5              @ allocator: claim r4 (r3 its flags), return it
.equ NONE, 0x28df505f               @ allocator: return 0
.equ LEND, 0x28df5023               @ allocator: a general kind takes a free typed object 5..7
.equ RC_BODY, 0x28df9b43            @ resource count: the turn's body, sb the object
.equ RC_STORES, 0x28df9c9f          @ resource count: the stores after the first

.thumb_func
mb_init:                            @ b.w from 0x28df66f6: r4 the path, r5 the context; init's frame at sp
    push {r4-r11, lr}
    sub sp, #12                     @ [sp] SELECT's fifth argument, [sp+4] the alternative
    adr r0, e_objs
    movs r1, #0
    movw r2, #EXTRA * OBJ
    ldr r3, =MEMSET
    blx r3
    adr r6, e_objs
    movs r7, #0
1:  ldr r0, [r5, #0xc]
    adds r0, #4
    ldr.w r1, [r4, #0xac8]
    movw r2, #FX5
    add r2, r7
    add.w r3, r6, #CONTAINER
    ldr r12, =FIND
    blx r12
    cmp r0, #0
    blt 9f
    movs r0, #0
    str r0, [sp]
    ldr r0, [r5, #0xc]
    adds r0, #4
    ldr r1, [r6, #CONTAINER]
    movw r2, #HARNESS
    add r3, sp, #4
    ldr r12, =SELECT
    blx r12
    cmp r0, #0
    blt 9f
    ldr r0, [r5, #0xc]
    adds r0, #4
    ldr r1, [r6, #CONTAINER]
    ldr r2, [sp, #4]
    ldr r12, =ACTIVATE
    blx r12
    cmp r0, #0
    blt 9f
    movw r0, #HARNESS
    str r0, [r6, #SHELL]
    ldr r0, [r5, #0xc]
    adds r0, #4
    ldr r1, [r6, #CONTAINER]
    movw r2, #BYPASS_MODE
    add.w r3, r6, #0x4c
    ldr r12, =FIND_PARAM
    blx r12
    cmp r0, #0
    blt 9f
    ldr r0, [r5, #0xc]
    adds r0, #4
    ldr r1, [r6, #CONTAINER]
    movw r2, #MODEL_SLOT
    add.w r3, r6, #0x34
    ldr r12, =FIND
    blx r12
    cmp r0, #0
    blt 9f
    adds r7, #1
    addw r6, r6, #OBJ
    cmp r7, #EXTRA
    blo 1b
9:  adr r0, e_live
    str r7, [r0]                    @ E[0..e_live-1] are bound; a failure leaves the rest unused, and the boot goes on
    add sp, #12
    pop {r4-r11, lr}
    ldr r3, =INPUT_IDS              @ the two instructions the b.w took: ldr r3, =0x28e3db50; str r3, [sp, #0xc]
    str r3, [sp, #0xc]
    ldr pc, =INIT_CONT

.thumb_func
mb_alloc:                           @ b.w from 0x28df4d36 (a general kind): 0..[0xac4]-1, then the added objects, then stock's lending
    ldrb.w r0, [r5, #0xac4]         @ the instruction the b.w took
    add.w r4, r5, #0xaf0
    cbz r0, 2f
1:  ldr r3, [r4, #IN_USE]
    lsls r2, r3, #31
    bpl 4f
    addw r4, r4, #OBJ
    subs r0, #1
    bne 1b
2:  adr r4, e_objs
    ldr r0, e_live
3:  cbz r0, 5f
    ldr r3, [r4, #IN_USE]
    lsls r2, r3, #31
    bpl 4f
    addw r4, r4, #OBJ
    subs r0, #1
    b 3b
4:  ldr pc, =CLAIM
5:  ldr pc, =LEND

.thumb_func
mb_clear:                           @ before the clear 0x28df4a98 (r0 the context, r1 the path, r2 with_looper): frees each E block
    push {r4-r7, lr}
    sub sp, #0x1c                   @ as the clear's frame: [sp] &out2 = sp+0xf, &out = sp+0x10
    mov r6, r0
    mov r7, r2
    adr r4, e_objs
    ldr r5, e_live
1:  cbz r5, 3f
    ldr r3, [r4, #IN_USE]
    lsls r3, r3, #31
    bpl 2f
    add r3, sp, #0xf
    str r3, [sp]
    ldr r1, [r4]                    @ the block's node handle
    add r3, sp, #0x10
    mov r2, r7
    mov r0, r6
    ldr r12, =FREE
    blx r12
2:  addw r4, r4, #OBJ
    subs r5, #1
    b 1b
3:  add sp, #0x1c
    pop {r4-r7, pc}

.thumb_func
mb_rc_map:                          @ b.w from 0x28df9b38, each turn k (r3) of the resource count: sb the object
    cmp r3, r12                     @ r12 [0xac4], r2 path+0xaf0+0x9f4*k, r5 0x9f4*(5-[0xac4]); lr the loop's bound: keep it
    blt 1f
    add.w r1, r12, #3
    cmp r3, r1
    bge 2f
    add.w r9, r5, r2                @ typed 5..7, as stock
    ldr pc, =RC_BODY
1:  mov r9, r2                      @ general 0..4, as stock
    ldr pc, =RC_BODY
2:  subs r1, r3, r1                 @ E[k - [0xac4] - 3]
    movw r9, #OBJ
    mul r9, r1, r9
    adr r1, e_objs
    add r9, r1
    ldr pc, =RC_BODY

.equ POLY_N, 9
.thumb_func
mb_rc_tail:                         @ b.w from 0x28df9c9a: r0 the path, r3 the poly-pitch blocks of objects 0..7; adds E's to r3
    adr r1, e_objs                  @ r1, r2, r5, r9, r12 and lr are free here: the stores that follow end the function, which pops r5 and r9
    movs r2, #EXTRA
1:  ldr r12, [r1, #IN_USE]
    tst r12, #1
    beq 4f
    ldrb r12, [r1, #KIND]
    cmp r12, #1
    beq 2f
    sub r12, r12, #0x17
    cmp r12, #1
    bhi 4f
2:  ldr r12, [r1, #MODEL]
    adr r5, poly
    mov r9, #POLY_N
3:  ldrh lr, [r5], #2
    cmp lr, r12
    beq 5f
    subs r9, #1
    bne 3b
    b 4f
5:  adds r3, #1
4:  addw r1, r1, #OBJ
    subs r2, #1
    bne 1b
    str.w r6, [r0, #0xa98]          @ the store the b.w took
    ldr pc, =RC_STORES

.thumb_func
mb_total:                           @ after the DSP total 0x28dfa31c(path) at 0x28dfa97c: E's costs into [path+0xa88]
    ldr.w r3, [r0, #0xa88]
    adr r1, e_objs
    movs r2, #EXTRA
1:  ldr r12, [r1, #IN_USE]
    tst r12, #1
    itt ne
    ldrne r12, [r1, #COST]
    addne r3, r12
    addw r1, r1, #OBJ
    subs r2, #1
    bne 1b
    str.w r3, [r0, #0xa88]
    bx lr

.balign 4
poly:                               @ the models 0x28df9b08 counts into [0xaa0] (Entry 3 string indices: L6SPB_PolyWham ...)
    .hword 0x60c, 0x621, 0x64f, 0x651, 0x65b, 0x661, 0x6f1, 0x702, 0x8a8
.balign 4
e_live:                             @ how many E objects init bound
    .word 0
.ltorg
.balign 4
e_objs:
    .space EXTRA * OBJ

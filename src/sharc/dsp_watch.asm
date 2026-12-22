// dsp_watch.asm - DSP Watch's SHARC side: counts the audio blocks the DSP loses and times each block's processing, and writes
// the counts into the tail of the outgoing SPI frames, where the M4 (src/m4/dsp_watch.s) reads them. A measuring build only.
// tools/patch_dspwatch.py places it in Block 3 (DW_DM_BASE, DW_PM_BASE) and points three kinds of stock instruction at it:
//   - dw_rel: the tail of each of the 8 SPORT handlers (0x8caa5 + 17n), reached once all 8 have come in: the release, where
//     the audio task's semaphore is posted. It runs in the secondary registers with STS pushed and no nesting, and goes on to
//     the C interrupt dispatcher GATHER, which keeps its stack in the secondary I7 and its frame in I6 (M7 -1): it uses
//     only R2 and R4, which GATHER and the function it runs write before they read.
//   - dw_ent: the graph executor's entry (0x8cb20, its context save call), right after the audio task's CJUMP: R0, R1 and R2
//     are the caller's scratch there, and the save keeps every register the C caller expects back.
//   - dw_exit: the executor's exit (0x8cb33, its return), after its context restore: it uses only the C scratch registers
//     R0, R1, R2, R4, R8, R12, I4 and I12 and returns as the executor does.
// g is a block's graph time (dw_exit's EMUCLK less dw_ent's), L the time from the latest release dw_ent saw to the exit:
// EMUCLK differences are unsigned, right across its wrap (about 9.5 s). Every 16th exit times 8 DDR2 reads with interrupts
// off; every 256th (a window, about 85 ms) writes frame words 225..240 of both frames and starts the window's figures anew.

.equ SEM,        0xc5b3c                // the audio task's semaphore: its count, which a post saturates at 1 (0x8eb15)
.equ TAKES,      0xc5b52                // the stock count of the audio task's loops, low word (0x176408)
.equ FRAME0,     0xc4cc5                // the first outgoing SPI frame (0xc3eb6), 0 until the link is set up (0x175e91)
.equ FRAME_STEP, 0xc4cc7                // the second's distance from the first (0x100, from 0x608463)
.equ GATHER,     0x8ea57                // the C interrupt dispatcher the SPORT handlers end in
.equ GATHER_FN,  0x1760d1               // what it runs once the gather is complete: the post of SEM
.equ SAVE,       0x8c6f9                // the executor's context save
.equ ENT_NEXT,   0x8cb21                // the executor's next instruction after it
.equ SD_WIN,     0x327ff0               // 8 words of DDR2 bank 0 nothing uses, past NAM's table and below Heap 4: read only
.equ IDLE_PCT,   0xc2fd5                // the stock idle task's idle %, a float, rewritten every 3e7 idle cycles (0x173799)
.equ THOUSAND,   0x447a0000             // 1000.0
.equ P,          150000                 // a block's period in cycles: 16 samples at 48 kHz, 450 MHz
.equ G80,        120000                 // 0.80 P
.equ G90,        135000                 // 0.90 P
.equ G95,        142500                 // 0.95 P
.equ IRPTEN,     0x1000                 // MODE1: interrupts on
.equ TAIL,       225                    // the frame words written: TAIL..TAIL + 15, past I/O Meters' 224, below GR's 250
.equ MARK,       0x0D5A0000             // word 240: MARK | the window's number

.section dm DW_DM_BASE
DW_LOST:       .space 1                 // frame word 225: posts lost, the semaphore's count already 1
DW_REL_N:      .space 1                 // 226: releases (227 is TAKES)
DW_RUNS:       .space 1                 // 228: graph runs (exits)
DW_BEHIND_IN:  .space 1                 // 229: entries with the next block already released
DW_BEHIND_OUT: .space 1                 // 230: exits with the next block already released
DW_GMAX:       .space 1                 // 231: the window's largest g
DW_LMAX:       .space 1                 // 232: the window's largest L
DW_GLOSS:      .space 1                 // 233: the window's largest g of an exit that saw a lost post since the last
DW_G80:        .space 4                 // 234..237: exits with g at least 0.80, 0.90, 0.95 and 1.00 P
DW_SDMAX:      .space 1                 // 238: the window's longest DDR2 read time
DW_SDSUM:      .space 1                 // the sum of the window's 16 (frame word 239 is IDLE_PCT x 1000)
DW_REL_T:      .space 1                 // EMUCLK at the latest release
DW_ENT_T:      .space 1                 // EMUCLK at the entry
DW_ENT_REL:    .space 1                 // DW_REL_T at the entry
DW_SEEN:       .space 1                 // DW_LOST at the last exit

.section pm DW_PM_BASE

dw_rel:
    R2 = DM(SEM);                       // before the post: a count of 1 means this post is lost
    R4 = DM(DW_LOST);
    R2 = PASS R2;
    IF NE R4 = R4 + 1;
    DM(DW_LOST) = R4;
    R4 = DM(DW_REL_N);
    R4 = R4 + 1;
    DM(DW_REL_N) = R4;
    R4 = EMUCLK;
    JUMP GATHER (DB);
    DM(DW_REL_T) = R4;
    I12 = GATHER_FN;                    // the stock tail's

dw_ent:
    R0 = EMUCLK;
    R1 = DM(DW_REL_T);
    DM(DW_ENT_T) = R0;
    DM(DW_ENT_REL) = R1;
    R0 = DM(SEM);
    R1 = DM(DW_BEHIND_IN);
    R0 = PASS R0;
    CALL SAVE (DB);
    IF NE R1 = R1 + 1;
    DM(DW_BEHIND_IN) = R1;
    JUMP ENT_NEXT;

dw_exit:
    R0 = EMUCLK;
    R1 = DM(DW_ENT_T);
    R2 = R0 - R1;                       // g
    R1 = DM(DW_ENT_REL);
    R0 = R0 - R1;                       // L
    R1 = DM(DW_LMAX);
    COMPU(R0, R1);
    IF GE R1 = PASS R0;
    DM(DW_LMAX) = R1;
    R1 = DM(DW_GMAX);
    COMPU(R2, R1);
    IF GE R1 = PASS R2;
    DM(DW_GMAX) = R1;
    R4 = DM(DW_RUNS);                   // R4: the runs, to the end
    R4 = R4 + 1;
    DM(DW_RUNS) = R4;
    R0 = DM(SEM);
    R1 = DM(DW_BEHIND_OUT);
    R0 = PASS R0;
    IF NE R1 = R1 + 1;
    DM(DW_BEHIND_OUT) = R1;
    R0 = DM(DW_LOST);
    R1 = DM(DW_SEEN);
    COMP(R0, R1);
    IF NE JUMP dx_loss;
dx_thr:
    R1 = G80;
    COMPU(R2, R1);
    IF GE JUMP dx_slow;
dx_cnt:
    R0 = FEXT R4 BY 0:4;
    IF NOT SZ JUMP dx_ret (DB);
    I12 = DM(M7, I6);                   // the executor's return, as its own
    NOP;

    R8 = MODE1;                         // every 16th: 8 DDR2 reads, timed with interrupts off
    BIT CLR MODE1 IRPTEN;
    NOP;
    R0 = EMUCLK;
    R1 = DM(SD_WIN + 0);
    R1 = DM(SD_WIN + 1);
    R1 = DM(SD_WIN + 2);
    R1 = DM(SD_WIN + 3);
    R1 = DM(SD_WIN + 4);
    R1 = DM(SD_WIN + 5);
    R1 = DM(SD_WIN + 6);
    R1 = DM(SD_WIN + 7);
    R1 = PASS R1;                       // the last read has come in
    R1 = EMUCLK;
    MODE1 = R8;
    R1 = R1 - R0;
    R0 = DM(DW_SDMAX);
    COMPU(R1, R0);
    IF GE R0 = PASS R1;
    DM(DW_SDMAX) = R0;
    R0 = DM(DW_SDSUM);
    R0 = R0 + R1;
    DM(DW_SDSUM) = R0;
    R0 = FEXT R4 BY 4:4;
    IF NOT SZ JUMP dx_ret;

    R0 = DM(FRAME0);                    // every 256th: the frames, then a new window
    R0 = PASS R0;
    IF EQ JUMP dx_new;                  // 0: no link yet (DM(TAIL, 0) is an IOP register)
    R12 = FEXT R4 BY 8:16;
    R1 = MARK;
    R12 = R12 OR R1;
    R8 = MODE1;
    BIT CLR MODE1 IRPTEN;
    NOP;
    CALL dx_frame;
    R1 = DM(FRAME_STEP);
    R0 = R0 + R1;
    CALL dx_frame;
    MODE1 = R8;
dx_new:
    R0 = 0;
    DM(DW_GMAX) = R0;
    DM(DW_LMAX) = R0;
    DM(DW_GLOSS) = R0;
    DM(DW_SDMAX) = R0;
    DM(DW_SDSUM) = R0;
dx_ret:
    JUMP (M14, I12) (DB);
    NOP;
    RFRAME;

dx_loss:                                // a post lost since the last exit: this g counts for DW_GLOSS
    DM(DW_SEEN) = R0;
    R1 = DM(DW_GLOSS);
    COMPU(R2, R1);
    IF GE R1 = PASS R2;
    JUMP dx_thr (DB);
    DM(DW_GLOSS) = R1;
    NOP;

dx_slow:                                // g at least 0.80 P: count it at each threshold it reaches
    R0 = DM(DW_G80 + 0);
    R0 = R0 + 1;
    DM(DW_G80 + 0) = R0;
    R1 = G90;
    COMPU(R2, R1);
    IF LT JUMP dx_cnt;
    R0 = DM(DW_G80 + 1);
    R0 = R0 + 1;
    DM(DW_G80 + 1) = R0;
    R1 = G95;
    COMPU(R2, R1);
    IF LT JUMP dx_cnt;
    R0 = DM(DW_G80 + 2);
    R0 = R0 + 1;
    DM(DW_G80 + 2) = R0;
    R1 = P;
    COMPU(R2, R1);
    IF LT JUMP dx_cnt;
    R0 = DM(DW_G80 + 3);
    R0 = R0 + 1;
    JUMP dx_cnt (DB);
    DM(DW_G80 + 3) = R0;
    NOP;

dx_frame:                               // the frame at R0: its words TAIL..TAIL + 15, unless its payload (word 1's low half,
    I4 = R0;                            // from word 2) reaches them; uses R1, R2. A later refill can still put a long payload
                                        // over them and leave word 240, so the M4 must check word 1 as well
    R1 = DM(1, I4);
    R1 = FEXT R1 BY 0:16;
    R2 = TAIL - 2;
    COMP(R1, R2);
    IF GT RTS;
    R1 = DM(DW_LOST);
    DM(TAIL + 0, I4) = R1;
    R1 = DM(DW_REL_N);
    DM(TAIL + 1, I4) = R1;
    R1 = DM(TAKES);
    DM(TAIL + 2, I4) = R1;
    R1 = DM(DW_RUNS);
    DM(TAIL + 3, I4) = R1;
    R1 = DM(DW_BEHIND_IN);
    DM(TAIL + 4, I4) = R1;
    R1 = DM(DW_BEHIND_OUT);
    DM(TAIL + 5, I4) = R1;
    R1 = DM(DW_GMAX);
    DM(TAIL + 6, I4) = R1;
    R1 = DM(DW_LMAX);
    DM(TAIL + 7, I4) = R1;
    R1 = DM(DW_GLOSS);
    DM(TAIL + 8, I4) = R1;
    R1 = DM(DW_G80 + 0);
    DM(TAIL + 9, I4) = R1;
    R1 = DM(DW_G80 + 1);
    DM(TAIL + 10, I4) = R1;
    R1 = DM(DW_G80 + 2);
    DM(TAIL + 11, I4) = R1;
    R1 = DM(DW_G80 + 3);
    DM(TAIL + 12, I4) = R1;
    R1 = DM(DW_SDMAX);
    DM(TAIL + 13, I4) = R1;
    R1 = DM(IDLE_PCT);
    R2 = THOUSAND;
    F1 = F1 * F2;
    R1 = FIX F1;
    DM(TAIL + 14, I4) = R1;
    DM(TAIL + 15, I4) = R12;            // the marker last
    RTS;

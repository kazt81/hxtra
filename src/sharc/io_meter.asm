// io_meter.asm - the I/O meters' DSP side: input and Main output sample peaks and K-weighted sums of squares (ITU-R BS.1770),
// sent to the M4 (docs/research/features/io-meters.md). tools/patch_iometer.py puts the K filter's KW_ constants in front.

.equ PEYEN,   0x200000
.equ BDCST9,  0x400000
.equ NEXT_2AAC, 0x8ce11                 // what USB out's writer entered before (stock process code by default)
.equ NEXT_2390, 0x8da6a                 // the meter's
.equ NEXT_261A, 0x8d88a                 // the stereo bus reader's
.equ DRY_CH,  5                         // USB out's channel 5 runs only in the I/O composite, right before the Input block's meters
.equ UNARMED, -8                        // IO_ARM at the Main bus: path B's channel 5 (first) leaves it -3, path A's makes it 2
.equ MAIN_BUS, 2
.equ BLOCK,   16
.equ WINDOW,  75                        // blocks a window: 1200 samples, 25 ms, so 16 make the 400 ms of momentary loudness
.equ TX_BASE, 0xc4cc5                   // the send buffers: DM(TX_BASE) + k * DM(TX_STRIDE), k = 0 or 1
.equ TX_STRIDE, 0xc4cc7
.equ MAGIC,   0xFACEF00D                // a send buffer's first word (the M4 sees its halfwords swapped, as GR's marker)
.equ TAG,     0x4E000000                // bit 24 clear: BCLR keeps it the tag when the count wraps

.section dm IO_DM_BASE
IO_ARM:   .word UNARMED                  // path A's Input block meters still to come (none at 0 or below)
IO_IN:    .space 1                      // the window's peaks as |x| float bits
IO_OUT:   .space 1
IO_N:     .space 1                      // blocks into the window
IO_SEQ:   .word TAG                     // TAG over the window count: word 219
IO_I0:    .space 1
IO_I2:    .space 1
IO_SAVE:  .space 19                     // the wrappers' 0..7, kw's 8..18 (R0..R2 the wrappers keep)
IO_K:     .space 20                     // per channel (input L, R, output L, R): w1, w2, s1, s2, the window's sum of squares

.section pm IO_PM_BASE
ENTRY_2AAC:                             // I0 the instance, DM(0, I0) its channel
    DM(IO_SAVE + 0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;
    NOP;
    DM(IO_SAVE + 1) = R0;
    DM(IO_SAVE + 2) = R1;
    R0 = DM(0, I0);
    R1 = DRY_CH;
    COMP(R0, R1);
    IF NE JUMP a_out;
    R0 = DM(IO_ARM);
    R0 = R0 + R1;                       // + DRY_CH: path B's Input composite runs first and must not feed the meters
    DM(IO_ARM) = R0;
a_out:
    R0 = DM(IO_SAVE + 1);
    R1 = DM(IO_SAVE + 2);
    MODE1 = DM(IO_SAVE + 0);
    NOP;
    JUMP NEXT_2AAC;

ENTRY_2390:                             // I1 the meter's 16 samples
    DM(IO_SAVE + 0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;
    NOP;
    DM(IO_SAVE + 1) = R0;
    R0 = DM(IO_ARM);
    R0 = R0 - 1;
    IF LT JUMP m_none;                  // nothing armed (0 or below): path B's meters, or any other block's
    DM(IO_ARM) = R0;
    DM(IO_SAVE + 2) = R1;
    DM(IO_SAVE + 3) = R2;
    DM(IO_SAVE + 4) = I4;
    DM(IO_SAVE + 5) = L4;
    L4 = 0;
    I4 = I1;
    R1 = DM(IO_IN);
    LCNTR = BLOCK, DO m_peak UNTIL LCE;
      R2 = DM(I4, 1);
      R2 = BCLR R2 BY 31;
m_peak: R1 = MAX(R1, R2);
    DM(IO_IN) = R1;
    I4 = I1;
    R0 = FEXT R0 BY 0:1;                // 1 for L, 0 for R even had no Main bus reset the arm: its state at IO_K + 5 * (1 - R0)
    R1 = R0 + R0;
    R1 = R1 + R1;
    R1 = R1 + R0;
    R2 = IO_K + 5;
    R2 = R2 - R1;
    DM(IO_SAVE + 6) = I5;
    I5 = R2;
    CALL kw;
    I5 = DM(IO_SAVE + 6);
    R1 = DM(IO_SAVE + 2);
    R2 = DM(IO_SAVE + 3);
    I4 = DM(IO_SAVE + 4);
    L4 = DM(IO_SAVE + 5);
m_none:
    R0 = DM(IO_SAVE + 1);
    MODE1 = DM(IO_SAVE + 0);
    NOP;
    JUMP NEXT_2390;

ENTRY_261A:                             // I0 the instance (DM(0, I0) its bus), I2 its 2 x 16 output words
    DM(IO_I0) = I0;
    DM(IO_I2) = I2;
    CALL NEXT_261A;
    DM(IO_SAVE + 0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;
    NOP;
    DM(IO_SAVE + 1) = R0;
    DM(IO_SAVE + 2) = R1;
    DM(IO_SAVE + 3) = R2;
    DM(IO_SAVE + 4) = I4;
    DM(IO_SAVE + 5) = L4;
    I4 = DM(IO_I0);
    R0 = DM(0, I4);
    R1 = MAIN_BUS;
    COMP(R0, R1);
    IF NE JUMP b_out;
    R0 = UNARMED;
    DM(IO_ARM) = R0;                    // an arm no meter took must not catch a later meter
    L4 = 0;
    I4 = DM(IO_I2);
    R1 = DM(IO_OUT);
    LCNTR = 2 * BLOCK, DO b_peak UNTIL LCE;
      R2 = DM(I4, 1);
      R2 = BCLR R2 BY 31;
b_peak: R1 = MAX(R1, R2);
    DM(IO_OUT) = R1;
    DM(IO_SAVE + 6) = I5;
    I4 = DM(IO_I2);                     // L in words 0..15, R in 16..31
    I5 = IO_K + 10;
    CALL kw;
    I5 = IO_K + 15;
    CALL kw;
    I5 = DM(IO_SAVE + 6);
    R0 = DM(IO_N);
    R0 = R0 + 1;
    DM(IO_N) = R0;
    R1 = WINDOW;
    COMP(R0, R1);
    IF LT JUMP b_out;
    DM(IO_SAVE + 6) = R3;
    DM(IO_SAVE + 7) = R4;
    DM(IO_SAVE + 8) = R5;
    DM(IO_SAVE + 9) = R6;
    F5 = DM(IO_K + 14);                 // output's sum: L + R
    F3 = DM(IO_K + 19);
    F5 = F5 + F3;
    F6 = DM(IO_K + 4);                  // input's
    F3 = DM(IO_K + 9);
    F6 = F6 + F3;
    R0 = DM(IO_SEQ);
    R0 = R0 + 1;
    R0 = BCLR R0 BY 24;
    DM(IO_SEQ) = R0;
    R1 = DM(IO_IN);
    R2 = DM(IO_OUT);
    I4 = DM(TX_BASE);
    LCNTR = 2, DO b_frame UNTIL LCE;    // words 220..222 first, 219 last: a frame sent half written fails the M4's check
      R4 = DM(0, I4);
      R3 = MAGIC;
      COMP(R4, R3);
      IF NE JUMP b_next;                // not a frame: the pointer is not what dsp-link.md found
      DM(220, I4) = R1;
      DM(221, I4) = R2;
      DM(223, I4) = R5;
      DM(224, I4) = R6;
      R3 = R0 XOR R1;
      R3 = R3 XOR R2;
      R3 = R3 XOR R5;
      R3 = R3 XOR R6;
      DM(222, I4) = R3;
      DM(219, I4) = R0;
b_next:
      R4 = I4;
      R3 = DM(TX_STRIDE);
      R4 = R4 + R3;
b_frame: I4 = R4;
    R0 = 0;
    DM(IO_N) = R0;
    DM(IO_IN) = R0;
    DM(IO_OUT) = R0;
    DM(IO_K + 4) = R0;
    DM(IO_K + 9) = R0;
    DM(IO_K + 14) = R0;
    DM(IO_K + 19) = R0;
    R3 = DM(IO_SAVE + 6);
    R4 = DM(IO_SAVE + 7);
    R5 = DM(IO_SAVE + 8);
    R6 = DM(IO_SAVE + 9);
b_out:
    R0 = DM(IO_SAVE + 1);
    R1 = DM(IO_SAVE + 2);
    R2 = DM(IO_SAVE + 3);
    I4 = DM(IO_SAVE + 4);
    L4 = DM(IO_SAVE + 5);
    MODE1 = DM(IO_SAVE + 0);
    NOP;
    RTS;

kw:                                     // I4 16 samples, left past them; I5 a channel's state; inside a wrapper's save of MODE1, R0..R2, I4, L4
    DM(IO_SAVE + 8) = R3;
    DM(IO_SAVE + 9) = R5;
    DM(IO_SAVE + 10) = R6;
    DM(IO_SAVE + 11) = R7;
    DM(IO_SAVE + 12) = R8;
    DM(IO_SAVE + 13) = R9;
    DM(IO_SAVE + 14) = R10;
    DM(IO_SAVE + 15) = R11;
    DM(IO_SAVE + 16) = R12;
    DM(IO_SAVE + 17) = R13;
    DM(IO_SAVE + 18) = R14;
    R8 = KW_NA1;                        // the shelf over b0 (the M4 adds b0 squared back): w = x - a1 w1 - a2 w2, y = x + G1 w1 + G2 w2
    R9 = KW_NA2;
    R10 = KW_G1;
    R11 = KW_G2;
    R12 = KW_NC1;                       // the high-pass, transposed so its state stays near the signal's size: v = y + s1,
    R13 = KW_NC2;                       // s1 = s2 - 2 y - c1 v, s2 = y - c2 v
    F2 = DM(0, I5);
    F3 = DM(1, I5);
    F6 = DM(2, I5);
    F7 = DM(3, I5);
    F14 = DM(4, I5);
    LCNTR = BLOCK, DO k_loop UNTIL LCE;
      F0 = DM(I4, 1);
      F1 = F2 * F10;
      F5 = F0 + F1;
      F1 = F3 * F11;
      F5 = F5 + F1;
      F1 = F2 * F8;
      F0 = F0 + F1;
      F1 = F3 * F9;
      F3 = PASS F2;
      F2 = F0 + F1;
      F0 = F5 + F6;
      F1 = F0 * F12;
      F6 = F7 - F5;
      F6 = F6 - F5;
      F6 = F6 + F1;
      F1 = F0 * F13;
      F7 = F5 + F1;
      F0 = F0 * F0;
k_loop: F14 = F14 + F0;
    DM(0, I5) = F2;
    DM(1, I5) = F3;
    DM(2, I5) = F6;
    DM(3, I5) = F7;
    DM(4, I5) = F14;
    R3 = DM(IO_SAVE + 8);
    R5 = DM(IO_SAVE + 9);
    R6 = DM(IO_SAVE + 10);
    R7 = DM(IO_SAVE + 11);
    R8 = DM(IO_SAVE + 12);
    R9 = DM(IO_SAVE + 13);
    R10 = DM(IO_SAVE + 14);
    R11 = DM(IO_SAVE + 15);
    R12 = DM(IO_SAVE + 16);
    R13 = DM(IO_SAVE + 17);
    R14 = DM(IO_SAVE + 18);
    RTS;

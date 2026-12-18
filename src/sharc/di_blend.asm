// di_blend.asm - DI Blend: the unprocessed input added to the Main bus, as a second DI under the processed sound.
// Capture: USB out's writer, primitive 0x2aac, with channel 5 (USB 6, the dry input to the computer) runs only in the I/O
// composite 0x600000, before the Input block's meters, primitive 0x2390, on L and R; it arms them, and they leave (L + R) / 2,
// the input the mono path takes, in DB_CAP: whether a cable is plugged in or not, whatever input is selected.
// Add: the stereo bus reader, primitive 0x261a, with bus 2 (the Main bus, one instance in the app, before USB 1/2, Global EQ,
// Main and the phones) runs its stock code, then adds DB_GAIN * DB_CAP into both halves of the 32 words it wrote at I2
// (L: 16 samples, R: 16 samples), once for each capture.
// The wrappers hand on to NEXT_2AAC and NEXT_2390, what the registry held before (tools/patch_diblend.py: stock or an earlier
// feature's wrapper), so they chain with the Phones block's, USB monitoring's and Gate Sidechain's. DB_GAIN is linear; 0 is Off.
// The I/O composite runs for path B's Input and then path A's (root members 0 and 26), so each arms a capture and path A's,
// the last before the add, is the one added.
// Path A Out (USB monitoring's mode word, @MODE_WORD@; DB_NOMODE, always 0, in a build without it): Send/USB and USB Only take path A
// off Main, so the DI is added only while the mode is Main L/R (0) or Main+Snd (3), whose Send copy carries it too.
// Level: the Level gain 0x80's control function, outermost (after USB monitoring's and the Phones block's, NEXT_CTRL_80),
// takes the DI level from USB Input Trim (usbInGain0_1, pid 1 of the app's [99] and [105]): the M4 sends
// CODE_0DB + 100 * dB (src/m4/di_blend.s), and every value from BAND_LO to BAND_HI is ours alone. Below CODE_OFF is Off
// (DB_GAIN 0), else DB_GAIN = 10^(dB / 20) = 2^y, y = (v - CODE_0DB) * K: 2^n with n = TRUNC y by the exponent bits, times
// 2^f, f = y - n in (-1, 1), by its Taylor series to f^7 (relative error below 3e-6, 0.00003 dB). None of the band goes on: the
// stock function would set the gains to it as a Level in dB. Everything else goes on to NEXT_CTRL_80 as it came.
// tools/patch_diblend.py places it in Block 3 (DB_DM_BASE, DB_PM_BASE).

.equ PEYEN,   0x200000
.equ BDCST9,  0x400000
.equ NEXT_2AAC, 0x8ce11                 // what USB out's writer entered before (stock process code by default)
.equ NEXT_2390, 0x8da6a                 // the meter's
.equ ORIG_261A, 0x8d88a                 // the stereo bus reader's stock process code
.equ NEXT_CTRL_80, 0x60f3e2             // the Level gain's control function before ours: the Phones block's, USB monitoring's or stock
.equ GAIN_PID, 1
.equ BAND_LO,  0x47C34FC0               // 99999.5: above every other field on the trim (USB In 3/4 Trim's K 30: 30000 + dB)
.equ BAND_HI,  0x4802DC20               // 134000.5: +40 dB
.equ CODE_OFF, 0x47C35040               // 100000.5: below it Off (-300 dB)
.equ CODE_0DB, 0x47FDE800               // 130000.0: 0 dB
.equ K,        0x3AD9B4B5               // log2(10) / 20 / 100: y per code step
.equ C1,       0x3F317218               // ln(2)^k / k!
.equ C2,       0x3E75FDF0
.equ C3,       0x3D635847
.equ C4,       0x3C1D955B
.equ C5,       0x3AAEC3FF
.equ C6,       0x39218489
.equ C7,       0x377FE5FE
.equ ONE,      0x3F800000
.equ EXP_BIAS, 127
.equ DB_CH,   5                         // USB out's channel 5: USB 6, the dry input, only in the I/O composite
.equ MAIN_BUS, 2                        // the stereo bus the Output block's 0x25e8 feeds for Main
.equ HALF,    0x3F000000
.equ BLOCK,   16                        // samples a call

.section dm DB_DM_BASE
DB_GAIN:  .word GAIN_INIT               // linear, 0 = Off
DB_ARM:   .space 1                      // the Input block's meters still to come: 2 (L), 1 (R)
DB_SEQ:   .space 1                      // whole captures so far
DB_USED:  .space 1                      // DB_SEQ at the last add
DB_I0:    .space 1
DB_I2:    .space 1
DB_SAVE:  .space 9
DB_CAP:   .space 16
DB_NOMODE: .space 1                     // Main L/R: the mode word of a build without USB monitoring

.section pm DB_PM_BASE
ENTRY_2AAC:                             // I0 the instance, DM(0, I0) its channel
    DM(DB_SAVE + 0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;
    NOP;
    DM(DB_SAVE + 1) = R0;
    DM(DB_SAVE + 2) = R1;
    R0 = DM(0, I0);
    R1 = DB_CH;
    COMP(R0, R1);
    IF NE JUMP a_out;
    R0 = 2;
    DM(DB_ARM) = R0;
a_out:
    R0 = DM(DB_SAVE + 1);
    R1 = DM(DB_SAVE + 2);
    MODE1 = DM(DB_SAVE + 0);
    NOP;
    JUMP NEXT_2AAC;

ENTRY_2390:                             // I1 the meter's 16 samples
    DM(DB_SAVE + 0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;
    NOP;
    DM(DB_SAVE + 1) = R0;
    R0 = DM(DB_ARM);
    R0 = PASS R0;
    IF EQ JUMP m_none;
    DM(DB_SAVE + 2) = R1;
    DM(DB_SAVE + 3) = R2;
    DM(DB_SAVE + 4) = R3;
    DM(DB_SAVE + 5) = I4;
    DM(DB_SAVE + 6) = I5;
    DM(DB_SAVE + 7) = L4;
    DM(DB_SAVE + 8) = L5;
    L4 = 0;
    L5 = 0;
    R1 = R0 - 1;
    DM(DB_ARM) = R1;
    I4 = I1;
    I5 = DB_CAP;
    R3 = HALF;
    R1 = 1;
    COMP(R0, R1);
    IF EQ JUMP m_r;
    LCNTR = BLOCK, DO m_l UNTIL LCE;    // L: half of it
      F1 = DM(I4, 1);
      F1 = F1 * F3;
m_l:  DM(I5, 1) = F1;
    JUMP m_out;
m_r:
    LCNTR = BLOCK, DO m_rl UNTIL LCE;   // R: plus half of it, and the capture is whole
      F1 = DM(I4, 1);
      F1 = F1 * F3;
      F2 = DM(0, I5);
      F1 = F1 + F2;
m_rl: DM(I5, 1) = F1;
    R1 = DM(DB_SEQ);
    R1 = R1 + 1;
    DM(DB_SEQ) = R1;
m_out:
    R1 = DM(DB_SAVE + 2);
    R2 = DM(DB_SAVE + 3);
    R3 = DM(DB_SAVE + 4);
    I4 = DM(DB_SAVE + 5);
    I5 = DM(DB_SAVE + 6);
    L4 = DM(DB_SAVE + 7);
    L5 = DM(DB_SAVE + 8);
m_none:
    R0 = DM(DB_SAVE + 1);
    MODE1 = DM(DB_SAVE + 0);
    NOP;
    JUMP NEXT_2390;

ENTRY_261A:                             // I0 the instance (DM(0, I0) its bus), I2 its 2 x 16 output words
    DM(DB_I0) = I0;
    DM(DB_I2) = I2;
    CALL ORIG_261A;
    DM(DB_SAVE + 0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;
    NOP;
    DM(DB_SAVE + 1) = R0;
    DM(DB_SAVE + 2) = R1;
    DM(DB_SAVE + 3) = R2;
    DM(DB_SAVE + 4) = R3;
    DM(DB_SAVE + 5) = I4;
    DM(DB_SAVE + 6) = I5;
    DM(DB_SAVE + 7) = L4;
    DM(DB_SAVE + 8) = L5;
    I4 = DM(DB_I0);
    R0 = DM(0, I4);
    R1 = MAIN_BUS;
    COMP(R0, R1);
    IF NE JUMP b_out;                   // the phones' bus: as stock
    R0 = 0;
    DM(DB_ARM) = R0;                    // an arm the meters didn't take must not catch a later meter
    R0 = DM(DB_SEQ);
    R1 = DM(DB_USED);
    COMP(R0, R1);
    IF EQ JUMP b_out;                   // no capture since the last add
    DM(DB_USED) = R0;
    F3 = DM(DB_GAIN);
    R3 = PASS R3;
    IF EQ JUMP b_out;                   // Off
    R0 = DM(@MODE_WORD@);
    R0 = R0 - 1;                        // Send/USB 1 and USB Only 2 -> 0, 1
    R1 = 1;
    COMPU(R0, R1);
    IF LE JUMP b_out;                   // path A on Send/USB or USB Only, not on Main
    L4 = 0;
    L5 = 0;
    I4 = DB_CAP;
    I5 = DM(DB_I2);
    LCNTR = BLOCK, DO b_l UNTIL LCE;    // L half
      F1 = DM(I4, 1);
      F1 = F1 * F3;
      F2 = DM(0, I5);
      F2 = F2 + F1;
b_l:  DM(I5, 1) = F2;
    I4 = DB_CAP;
    LCNTR = BLOCK, DO b_r UNTIL LCE;    // R half
      F1 = DM(I4, 1);
      F1 = F1 * F3;
      F2 = DM(0, I5);
      F2 = F2 + F1;
b_r:  DM(I5, 1) = F2;
b_out:
    R0 = DM(DB_SAVE + 1);
    R1 = DM(DB_SAVE + 2);
    R2 = DM(DB_SAVE + 3);
    R3 = DM(DB_SAVE + 4);
    I4 = DM(DB_SAVE + 5);
    I5 = DM(DB_SAVE + 6);
    L4 = DM(DB_SAVE + 7);
    L5 = DM(DB_SAVE + 8);
    MODE1 = DM(DB_SAVE + 0);
    NOP;
    RTS;

CTRL_80:                                // (pid R4, the value at R8, the gain's state R12): a C function, scratch R0-R2 R4 R8 R12 I4
    R2 = GAIN_PID;
    COMP(R4, R2);
    IF NE JUMP NEXT_CTRL_80;
    I4 = R8;
    R0 = DM(0, I4);
    R2 = BAND_LO;
    COMP(F0, F2);
    IF LT JUMP NEXT_CTRL_80;
    R2 = BAND_HI;
    COMP(F0, F2);
    IF GT JUMP NEXT_CTRL_80;
    R1 = 0;
    R2 = CODE_OFF;
    COMP(F0, F2);
    IF LT JUMP c_set;                   // Off
    R2 = CODE_0DB;
    F0 = F0 - F2;
    R2 = K;
    F0 = F0 * F2;                       // y
    R1 = TRUNC F0;                      // n
    F2 = FLOAT R1;
    F0 = F0 - F2;                       // f
    R4 = C7;
    R8 = C6;
    F4 = F4 * F0;
    F4 = F4 + F8;
    R8 = C5;
    F4 = F4 * F0;
    F4 = F4 + F8;
    R8 = C4;
    F4 = F4 * F0;
    F4 = F4 + F8;
    R8 = C3;
    F4 = F4 * F0;
    F4 = F4 + F8;
    R8 = C2;
    F4 = F4 * F0;
    F4 = F4 + F8;
    R8 = C1;
    F4 = F4 * F0;
    F4 = F4 + F8;
    R8 = ONE;
    F4 = F4 * F0;
    F4 = F4 + F8;                       // 2^f
    R2 = EXP_BIAS;
    R1 = R1 + R2;
    R1 = LSHIFT R1 BY 23;               // 2^n
    F1 = F4 * F1;
c_set:
    DM(DB_GAIN) = R1;
    R0 = 0;
    I12 = DM(M7, I6);
    JUMP (M14, I12) (DB);
    NOP;
    RFRAME;

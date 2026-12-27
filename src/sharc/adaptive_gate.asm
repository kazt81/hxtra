// adaptive_gate.asm - the Adaptive Gate block's kernel (HX_ADAPTIVE_GATE): the stock Noise Gate's law, its threshold moved once a
// block between Threshold (full volume) and Low Thresh (volume down) by the overall playing level at the Input jack.
// A primitive called once per 16-sample block with I0 the instance's DM block, I1 the input and I2 the output (the mono FX host).
// Knobs (the generic store puts pid p in DM(p, I0)): DM(5) Threshold dB, DM(6) Low Thresh dB, DM(7) Follow 0..1, DM(8) Decay s,
// DM(9) Level dB, DM(10) Input SC 0/1.
// The Input jack comes from the Input Sidechain capture: @SC_CAP@ holds the Input block's (L + R) / 2 of this pass, @SC_SEQ@ counts
// whole captures and @SC_ARM@ is the meters' arm (gate_sidechain.asm's, or this file's copy of its capture routines; tools/
// patch_adaptive_gate.py fills them in). The level law is desk/level.py's (tau 1 s, onset peaks, update while the jack's envelope
// is at or over Low Thresh, the first 1 s of updates rising at once, the reference the highest level and never under -30 dBFS).

.equ PEYEN,   0x200000
.equ BDCST9,  0x400000
.equ RND32,   0x10000
.equ TRUNC,   0x8000
.equ K_TS,    5
.equ K_TW,    6
.equ K_LF,    7
.equ K_DECAY, 8
.equ K_LEVEL, 9
.equ K_SC,    10
.equ S_INIT,  16                        // 0 until the first call has set the state
.equ S_SEEN,  17                        // @SC_SEQ@ at the last call
.equ S_ENV,   18                        // the gate's envelope
.equ S_EJ,    19                        // the Input jack's envelope
.equ S_HOLD,  20                        // the onset detector's peak hold, dB
.equ S_NOTE,  21                        // the last note's peak, dB
.equ S_SINCE, 22                        // blocks since its onset, at most NOTE
.equ S_L,     23                        // the overall level, dB
.equ S_R,     24                        // the reference, dB
.equ S_MEAS,  25                        // 0 until the level's first update
.equ S_WARM,  26                        // updates left that rise at once
.equ S_GL,    27                        // the Level gain
.equ S_FRESH, 28                        // this call's capture is new (not 0)
.equ C_SAVE,  100
.equ NOTE,    90                        // 30 ms
.equ WARM,    3000                      // 1 s

.section pm AG_PM_BASE

CUSTOM_AMP_ENTRY:
    DM(C_SAVE + 0, I0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9 | TRUNC;
    NOP;
    BIT SET MODE1 RND32;
    DM(C_SAVE + 1, I0) = R0;
    DM(C_SAVE + 2, I0) = R1;
    DM(C_SAVE + 3, I0) = R2;
    DM(C_SAVE + 4, I0) = R3;
    DM(C_SAVE + 5, I0) = R4;
    DM(C_SAVE + 6, I0) = R5;
    DM(C_SAVE + 7, I0) = R6;
    DM(C_SAVE + 8, I0) = R7;
    DM(C_SAVE + 9, I0) = R8;
    DM(C_SAVE + 10, I0) = R9;
    DM(C_SAVE + 11, I0) = R10;
    DM(C_SAVE + 12, I0) = R11;
    DM(C_SAVE + 13, I0) = R12;
    DM(C_SAVE + 14, I0) = R13;
    DM(C_SAVE + 15, I0) = R14;
    DM(C_SAVE + 16, I0) = R15;
    R0 = I4;
    DM(C_SAVE + 17, I0) = R0;
    R0 = I5;
    DM(C_SAVE + 18, I0) = R0;
    R0 = I6;
    DM(C_SAVE + 19, I0) = R0;
    R0 = L4;
    DM(C_SAVE + 20, I0) = R0;
    R0 = L5;
    DM(C_SAVE + 21, I0) = R0;
    R0 = L6;
    DM(C_SAVE + 22, I0) = R0;
    L4 = 0;
    L5 = 0;
    L6 = 0;

    R0 = DM(S_INIT, I0);
    R0 = PASS R0;
    IF NE JUMP ag_go;
    F1 = -200.0;
    DM(S_HOLD, I0) = F1;
    DM(S_NOTE, I0) = F1;
    R1 = NOTE;
    DM(S_SINCE, I0) = R1;
    F1 = -30.0;
    DM(S_R, I0) = F1;
    R1 = DM(@SC_SEQ@);                  // a capture from before the block was made is not read
    DM(S_SEEN, I0) = R1;
    R1 = 1;
    DM(S_INIT, I0) = R1;
ag_go:
    R0 = DM(@SC_SEQ@);
    R1 = DM(S_SEEN, I0);
    DM(S_SEEN, I0) = R0;
    R0 = R0 - R1;
    DM(S_FRESH, I0) = R0;
    IF EQ JUMP ag_strength;

    I4 = @SC_CAP@;
    F1 = 0.0;
    LCNTR = 16, DO ag_pk UNTIL LCE;
      F2 = DM(I4, 1);
      F2 = ABS F2;
ag_pk: F1 = MAX(F1, F2);
    F2 = 1.0E-12;
    F0 = MAX(F1, F2);
    CALL ag_log2;
    F1 = 6.020599913279624;
    F0 = F0 * F1;                       // P, the block's peak in dB
    F1 = DM(S_HOLD, I0);
    F2 = 3.0;
    F2 = F1 + F2;
    R3 = DM(S_SINCE, I0);
    R4 = NOTE;
    COMP(F0, F2);
    IF LT JUMP ag_in_note;
    DM(S_NOTE, I0) = F0;                // an onset
    R3 = 0;
    JUMP ag_since;
ag_in_note:
    COMP(R3, R4);
    IF GE JUMP ag_since;
    F2 = DM(S_NOTE, I0);
    F2 = MAX(F2, F0);
    DM(S_NOTE, I0) = F2;
ag_since:
    R3 = R3 + 1;
    R3 = MIN(R3, R4);
    DM(S_SINCE, I0) = R3;
    F2 = 0.01;                          // 30 dB/s
    F1 = F1 - F2;
    F1 = MAX(F1, F0);
    DM(S_HOLD, I0) = F1;

    F0 = DM(K_TW, I0);
    F1 = 0.16609640474436813;
    F0 = F0 * F1;
    CALL ag_exp2;
    F1 = DM(S_EJ, I0);
    COMP(F1, F0);
    IF LT JUMP ag_strength;             // the jack under Low Thresh: the level holds
    F0 = DM(S_NOTE, I0);
    R1 = DM(S_MEAS, I0);
    R1 = PASS R1;
    IF NE JUMP ag_update;
    R1 = WARM;
    DM(S_WARM, I0) = R1;
    R1 = 1;
    DM(S_MEAS, I0) = R1;
    JUMP ag_set;
ag_update:
    F1 = DM(S_L, I0);
    F2 = F0 - F1;
    F3 = 0.00033327778;                 // 1 - exp(-16 / 48000)
    F2 = F2 * F3;
    F2 = F1 + F2;
    R4 = DM(S_WARM, I0);
    R4 = PASS R4;
    IF EQ JUMP ag_moved;
    R4 = R4 - 1;
    DM(S_WARM, I0) = R4;
    COMP(F0, F1);
    IF GT F2 = PASS F0;
ag_moved:
    F0 = PASS F2;
ag_set:
    DM(S_L, I0) = F0;
    F1 = DM(S_R, I0);
    F1 = MAX(F1, F0);
    DM(S_R, I0) = F1;

ag_strength:
    F12 = DM(K_TS, I0);
    R0 = DM(S_MEAS, I0);
    R0 = PASS R0;
    IF EQ JUMP ag_teff;
    F4 = DM(K_LF, I0);
    F4 = PASS F4;
    IF LE JUMP ag_teff;
    F13 = DM(K_TW, I0);
    F0 = F12 - F13;                     // W
    IF LE JUMP ag_teff;
    F14 = PASS F0;
    CALL ag_recip;
    F5 = DM(S_R, I0);
    F6 = DM(S_L, I0);
    F5 = F5 - F6;
    F6 = 0.0;
    F5 = MAX(F5, F6);                   // d
    F5 = F5 * F4;
    F5 = F5 * F0;
    F6 = 1.0;
    F5 = MIN(F5, F6);                   // u
    F7 = F5 * F5;
    F5 = F5 + F5;
    F0 = 3.0;
    F5 = F0 - F5;
    F7 = F7 * F5;
    F7 = F6 - F7;                       // strength = 1 - (3u^2 - 2u^3)
    F7 = F7 * F14;
    F12 = F13 + F7;
ag_teff:
    F0 = -0.16609640474436813;
    F0 = F12 * F0;
    CALL ag_exp2;
    F12 = PASS F0;                      // 1 / threshold

    F0 = DM(K_DECAY, I0);
    F1 = 0.01;
    F0 = MAX(F0, F1);
    CALL ag_recip;
    F1 = 0.00013089969389957472;        // 2 pi / 48000
    F0 = F0 * F1;                       // y; 1 - r = 1 - exp(-y) = y (1 - y/2 (1 - y/3 (1 - y/4)))
    F2 = 1.0;
    F1 = 0.25;
    F3 = F0 * F1;
    F3 = F2 - F3;
    F1 = 0.3333333333333333;
    F4 = F0 * F1;
    F3 = F3 * F4;
    F3 = F2 - F3;
    F1 = 0.5;
    F4 = F0 * F1;
    F3 = F3 * F4;
    F3 = F2 - F3;
    F3 = F3 * F0;
    F14 = F2 - F3;                      // r

    F0 = DM(K_LEVEL, I0);
    F1 = 0.16609640474436813;
    F0 = F0 * F1;
    CALL ag_exp2;
    R15 = 0x3F7F62B7;                   // the core's rise coefficient and the Level gain's
    F5 = F0 * F15;
    F5 = F0 - F5;
    F7 = DM(S_GL, I0);
    F6 = F15 * F7;

    I4 = I1;
    I5 = I1;
    I6 = I2;
    R0 = DM(S_FRESH, I0);
    R0 = PASS R0;
    IF EQ JUMP ag_core;
    R0 = DM(K_SC, I0);
    R0 = PASS R0;
    IF EQ JUMP ag_core;
    I5 = @SC_CAP@;
ag_core:
    F0 = DM(S_ENV, I0);
    F13 = 1.0;
    LCNTR = 16, DO ag_c UNTIL LCE;
      F1 = DM(I5, 1);
      F1 = ABS F1;
      F2 = F0 * F12;
      F2 = CLIP F2 BY F13;
      F3 = F2 + F2;
      F2 = F2 * F2;
      F3 = F3 - F2;
      F8 = DM(I4, 1);
      F8 = F8 * F3;
      F8 = F8 * F7;
      DM(I6, 1) = F8;
      F9 = F15 * F7;
      F7 = F6 + F5;
      F6 = PASS F9;
      F3 = PASS F14;
      F2 = F0 - F1;
      IF LT F3 = PASS F15;
      F2 = F2 * F3;
ag_c: F0 = F2 + F1;
    DM(S_ENV, I0) = F0;
    DM(S_GL, I0) = F7;

    R0 = DM(S_FRESH, I0);
    R0 = PASS R0;
    IF EQ JUMP ag_out;
    I5 = @SC_CAP@;
    F0 = DM(S_EJ, I0);
    LCNTR = 16, DO ag_j UNTIL LCE;
      F1 = DM(I5, 1);
      F1 = ABS F1;
      F3 = PASS F14;
      F2 = F0 - F1;
      IF LT F3 = PASS F15;
      F2 = F2 * F3;
ag_j: F0 = F2 + F1;
    DM(S_EJ, I0) = F0;

ag_out:
    R0 = 0;
    DM(@SC_ARM@) = R0;                  // an arm the Input block's meters did not take
    R0 = DM(C_SAVE + 17, I0);
    I4 = R0;
    R0 = DM(C_SAVE + 18, I0);
    I5 = R0;
    R0 = DM(C_SAVE + 19, I0);
    I6 = R0;
    R0 = DM(C_SAVE + 20, I0);
    L4 = R0;
    R0 = DM(C_SAVE + 21, I0);
    L5 = R0;
    R0 = DM(C_SAVE + 22, I0);
    L6 = R0;
    R0 = DM(C_SAVE + 1, I0);
    R1 = DM(C_SAVE + 2, I0);
    R2 = DM(C_SAVE + 3, I0);
    R3 = DM(C_SAVE + 4, I0);
    R4 = DM(C_SAVE + 5, I0);
    R5 = DM(C_SAVE + 6, I0);
    R6 = DM(C_SAVE + 7, I0);
    R7 = DM(C_SAVE + 8, I0);
    R8 = DM(C_SAVE + 9, I0);
    R9 = DM(C_SAVE + 10, I0);
    R10 = DM(C_SAVE + 11, I0);
    R11 = DM(C_SAVE + 12, I0);
    R12 = DM(C_SAVE + 13, I0);
    R13 = DM(C_SAVE + 14, I0);
    R14 = DM(C_SAVE + 15, I0);
    R15 = DM(C_SAVE + 16, I0);
    MODE1 = DM(C_SAVE + 0, I0);
    NOP;
    RTS (LR);

// ag_recip: F0 = 1 / F0 (F0 not 0): RECIPS's seed and two Newton steps. Changes F1, F8 and F9.
ag_recip:
    F8 = RECIPS F0;
    F9 = 2.0;
    F1 = F0 * F8;
    F1 = F9 - F1;
    F8 = F8 * F1;
    F1 = F0 * F8;
    F1 = F9 - F1;
    F0 = F8 * F1;
    RTS;

// ag_exp2: F0 = 2^F0 (|F0| < 126): 2^n e^(f ln 2), n the nearest integer, its series to f^6. Changes R1 and F8-F11.
ag_exp2:
    R1 = FIX F0;
    F8 = FLOAT R1;
    F8 = F0 - F8;
    F9 = 0.6931471805599453;
    F8 = F8 * F9;
    F10 = 0.001388888888888889;
    F11 = 0.008333333333333333;
    F10 = F10 * F8;
    F10 = F10 + F11;
    F11 = 0.041666666666666664;
    F10 = F10 * F8;
    F10 = F10 + F11;
    F11 = 0.16666666666666666;
    F10 = F10 * F8;
    F10 = F10 + F11;
    F11 = 0.5;
    F10 = F10 * F8;
    F10 = F10 + F11;
    F11 = 1.0;
    F10 = F10 * F8;
    F10 = F10 + F11;
    F10 = F10 * F8;
    F10 = F10 + F11;
    F0 = SCALB F10 BY R1;
    RTS;

// ag_log2: F0 = log2 F0 (F0 > 0): the exponent, then the mantissa m in [1/sqrt 2, sqrt 2) by 2 atanh((m - 1)/(m + 1)) / ln 2,
// its series to u^9. Changes R2, R3, F0, F1 and F8-F11.
ag_log2:
    R2 = LOGB F0;
    R3 = -R2;
    F0 = SCALB F0 BY R3;
    F8 = 1.4142135623730951;
    COMP(F0, F8);
    IF LE JUMP ag_lg_m;
    F8 = 0.5;
    F0 = F0 * F8;
    R2 = R2 + 1;
ag_lg_m:
    F8 = 1.0;
    F11 = F0 - F8;
    F0 = F0 + F8;
    CALL ag_recip;
    F0 = F0 * F11;
    F9 = F0 * F0;
    F10 = 0.1111111111111111;
    F11 = 0.14285714285714285;
    F10 = F10 * F9;
    F10 = F10 + F11;
    F11 = 0.2;
    F10 = F10 * F9;
    F10 = F10 + F11;
    F11 = 0.3333333333333333;
    F10 = F10 * F9;
    F10 = F10 + F11;
    F11 = 1.0;
    F10 = F10 * F9;
    F10 = F10 + F11;
    F0 = F0 * F10;
    F8 = 2.8853900817779268;
    F0 = F0 * F8;
    F8 = FLOAT R2;
    F0 = F0 + F8;
    RTS;

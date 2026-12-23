// gate_adapt.asm - Adapt on the Noise Gate block: its gate's threshold follows the playing level, with Input Sidechain.
// The gate core, primitive 0x2720, gates the 16 samples at I1 by the key at I1 + 16 into I2: each sample its envelope env
// (PM(0, I8)) follows |key|, and the gain is x (2 - x), x = min(env / threshold, 1), DM(0, I0) holding 1 / threshold (the
// Threshold knob's, written by the core's control function). This wraps the core as gate_sidechain.asm does, with that file's
// capture of the Input block (ENTRY_2A94, ENTRY_2390, which tools/patch_gate_adapt.py appends), and the control function takes
// two knobs into the table by core instance: Input Sidechain (pid SC_PID) and Adapt (pid SC_PID + 1, 0..1). Before a core with
// Adapt over 0 runs a block:
//   pk   = the block's peak of the key it runs on, at most 3
//   lev  = max(lev * FALL, pk)                          the playing level: up at once, down 60 dB a second
//   Teff = max(the knob's threshold, lev * Adapt / 4)   12 dB under the level at 100 %, 15 dB at 70 %
//   k    = min(env / Teff, 1), and 1 when pk >= 3 Teff; at 1 env is set to Teff: no wait after a loud note, a clear pick opens
//   1 / threshold = (c + (1 - c) min(3 k^2, 1)) / Teff, c = (1 - Adapt)^2: the stock curve to 4.8 dB under Teff, steeper below
// and after the block the knob's 1 / threshold goes back, unless the control function wrote one meanwhile. Env is written only
// at the clamp: RECIPS's 8-bit seed in a round trip each block would move it. Adapt 0 leaves the core as stock.
// A core's init (INIT_2720, then the stock one) drops the entry of its state: a core made where a Noise Gate was, the Input
// block's, which never gets the knobs, runs as stock, not with the gone Noise Gate's Adapt.
// tools/patch_gate_adapt.py places it in Block 3 (SC_DM_BASE, SC_PM_BASE), and CTRL_2720 where gate_sidechain.asm's goes
// (SC_CTRL_PM, tools/block3.py STOCK_PM): at most 56 instructions there.

.equ PEYEN,   0x200000
.equ BDCST9,  0x400000
.equ ORIG,    0x8e8f2                   // the gate core's stock process code
.equ ORIG_2A94, 0x8cdbb                 // the jack reader's
.equ ORIG_2390, 0x8da6a                 // the meter's
.equ HALF,    0x3F000000
.equ ORIG_CTRL_2720, 0x614b8b           // and its stock control function (compiled C, VISA code in DDR2)
.equ ORIG_INIT_2720, 0x614c71           // and its stock init function, which reads the core's I0 at DM(0, R4) too
.equ SC_PID,  100                       // Input Sidechain (0 or 1); SC_PID + 1 Adapt (0..1)
.equ N_INST,  16                        // cores tracked: eight stereo Noise Gates
.equ ENT,     6                         // an entry: state, Input Sidechain, Adapt, last call's tick, captures seen, the level
.equ BLOCK,   16                        // samples a call
.equ FALL,    0x3F7F6945                // 10^(-60 / 20 * 16 / 48000): the level falls 60 dB a second

.section dm SC_DM_BASE
SC_SAVE:  .space 9                      // MODE1, the knob's 1 / threshold, what the core gets (ENTRY_2720); I4, I5, L4, L5 at 4, 5, 7, 8 (ENTRY_2390)
SC_ARM:   .space 1                      // the Input block's meters still to come: 2 (L), 1 (R)
SC_TICK:  .space 1                      // calls of any tracked core: entries' ages, for reuse
SC_SEQ:   .space 1                      // captures so far
SC_CTMP:  .space 1
SC_CPID:  .space 1                      // the knob the control function takes: 0 Input Sidechain, 1 Adapt
SC_INIT_MODE: .space 1
SC_INIT_L4: .space 1
SC_CAP:   .space 16
SC_TAB:   .space N_INST * ENT
SC_END:   .space ENT + 1                // the search's sentinel entry, and the word it reads past it

.section pm SC_CTRL_PM
CTRL_2720:                              // (pid R4, the value at R8, the core's state R12): a C function
    R1 = SC_PID;
    R2 = R4 - R1;
    R1 = 1;
    COMPU(R2, R1);
    IF GT JUMP ORIG_CTRL_2720;
    DM(SC_CPID) = R2;
    I4 = R8;
    R8 = DM(0, I4);
    I4 = R12;
    R0 = DM(0, I4);
    I4 = SC_TAB;
    R2 = N_INST;
c_find:                                 // counted, as the process code may move the sentinel under it
    R1 = DM(0, I4);
    COMP(R1, R0);
    IF EQ JUMP c_set;
    MODIFY(I4, ENT);
    R2 = R2 - 1;
    IF NE JUMP c_find;
    DM(SC_CTMP) = R0;                   // a new core: the entry idle longest
    R0 = DM(SC_TICK);
    R4 = 0;
    I4 = SC_TAB;
    R12 = I4;
    R2 = N_INST;
c_old:
    R1 = DM(0, I4);
    R1 = PASS R1;
    IF EQ JUMP c_new;                   // a free one
    R1 = DM(3, I4);
    R1 = R0 - R1;
    COMPU(R1, R4);
    IF LE JUMP c_next;
    R4 = PASS R1;
    R12 = I4;
c_next:
    MODIFY(I4, ENT);
    R2 = R2 - 1;
    IF NE JUMP c_old;
    I4 = R12;
c_new:
    R1 = DM(SC_CTMP);
    DM(0, I4) = R1;
    DM(3, I4) = R0;
    R1 = DM(SC_SEQ);
    DM(4, I4) = R1;
    R1 = 0;                             // not the last owner's knobs and level
    DM(1, I4) = R1;
    DM(2, I4) = R1;
    DM(5, I4) = R1;
c_set:
    R1 = DM(SC_CPID);
    R2 = I4;
    R1 = R1 + R2;
    I4 = R1;
    DM(1, I4) = R8;
    R0 = 0;
    I12 = DM(M7, I6);
    JUMP (M14, I12) (DB);
    NOP;
    RFRAME;

.section pm SC_PM_BASE
ENTRY_2720:                             // the core sets R0..R15 before it reads them
    DM(SC_SAVE + 0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;
    R4 = DM(0, I0);
    DM(SC_SAVE + 1) = R4;
    DM(SC_SAVE + 2) = R4;
    R8 = I4;
    R9 = I5;
    R10 = M4;
    R11 = L4;
    R12 = L5;
    L4 = 0;
    L5 = 0;
    R0 = I0;
    DM(SC_END) = R0;
    I4 = SC_TAB;
    M4 = ENT;
    R1 = DM(I4, M4);
a_find:
    COMP(R1, R0), R1 = DM(I4, M4);
    IF NE JUMP a_find;
    MODIFY(I4, -2 * ENT);
    R3 = I4;
    R2 = SC_END;
    COMP(R3, R2);
    IF EQ JUMP a_out;                   // no knob writes seen: as stock
    R2 = 0;                             // a Noise Gate: meters still armed for didn't run; the peak from 0
    DM(SC_ARM) = R2;
    R1 = DM(SC_TICK);
    R1 = R1 + 1;
    DM(SC_TICK) = R1;
    DM(3, I4) = R1;
    R1 = DM(1, I4);
    R7 = DM(2, I4);
    R0 = R1 OR R7;
    IF EQ JUMP a_still;                 // both knobs at 0: as stock
    I5 = I1;
    MODIFY(I5, BLOCK);                  // its key
    R1 = PASS R1;
    IF EQ JUMP a_own;                   // Input Sidechain Off
    R1 = DM(SC_SEQ);
    R6 = DM(4, I4);
    COMP(R1, R6), DM(4, I4) = R1;
    I4 = SC_CAP;
    IF NE JUMP a_key;                   // the input's block, else (nothing captured since its last block) its own key
a_own:
    I4 = I5;
a_key:                                  // the key into place, its peak in F2
    F1 = DM(I4, 1);
    LCNTR = BLOCK, DO a_k UNTIL LCE;
      F0 = ABS F1, DM(I5, 1) = F1;
a_k:  F2 = MAX(F2, F0), F1 = DM(I4, 1);
    I4 = R3;
    F7 = PASS F7;
    IF EQ JUMP a_still;                 // Adapt 0: the stock law
    R6 = 3.0;
    F2 = CLIP F2 BY F6, F3 = DM(5, I4);
    R1 = FALL;
    F3 = F3 * F1;
    F3 = MAX(F3, F2);                   // the level
    R1 = 0.25;
    F1 = F1 * F7, DM(5, I4) = F3;
    F3 = F3 * F1, F5 = PM(0, I8);
    F3 = F3 * F4;
    R1 = 1.0;
    F3 = MAX(F3, F1);                   // Teff over the knob's threshold, 1 at least
    F3 = RECIPS F3;
    F3 = F3 * F4;                       // 1 / Teff
    F5 = F5 * F3;
    F2 = F2 * F3;
    COMP(F2, F6);
    IF GE F5 = PASS F1;                 // a clear pick
    COMP(F5, F1);
    IF LT JUMP a_curve;                 // under Teff: env runs on
    F5 = PASS F1;
    F0 = RECIPS F3;
    PM(0, I8) = F0;                     // env at Teff
a_curve:
    F5 = F5 * F5;
    F5 = F5 * F6;
    F5 = MIN(F5, F1);
    F7 = F1 - F7;
    F7 = F7 * F7;
    F1 = F1 - F7;
    F5 = F5 * F1;
    F5 = F5 + F7;                       // c + (1 - c) min(3 k^2, 1)
    F5 = F5 * F3;
    R0 = DM(0, I0);
    COMP(R0, R4);
    IF NE JUMP a_out;                   // the control function wrote one since: this block as it says
    DM(0, I0) = F5;
    DM(SC_SAVE + 2) = F5;
    JUMP a_out;
a_still:                                // Adapt 0: the level starts from silence when it is turned up
    R0 = 0;
    DM(5, I4) = R0;
a_out:
    I4 = R8;
    I5 = R9;
    M4 = R10;
    L4 = R11;
    L5 = R12;
    MODE1 = DM(SC_SAVE + 0);
    NOP;
    CALL ORIG;
    DM(SC_SAVE + 0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;
    R0 = DM(SC_SAVE + 2);
    R1 = DM(0, I0);
    COMP(R0, R1);
    R0 = DM(SC_SAVE + 1);
    IF EQ DM(0, I0) = R0;               // the knob's back, unless the control function wrote one during the block
    MODE1 = DM(SC_SAVE + 0);
    NOP;
    RTS (LR);                           // as the core returns

INIT_2720:                              // a core made where another was: not that one's knobs and level
    DM(SC_INIT_MODE) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;
    NOP;
    DM(SC_INIT_L4) = L4;
    L4 = 0;
    I4 = R4;
    R0 = DM(0, I4);
    I4 = SC_TAB;
    R2 = N_INST;
    R3 = 0;
i_find:
    R1 = DM(0, I4);
    COMP(R1, R0);
    IF EQ DM(0, I4) = R3;
    MODIFY(I4, ENT);
    R2 = R2 - 1;
    IF NE JUMP i_find;
    L4 = DM(SC_INIT_L4);
    MODE1 = DM(SC_INIT_MODE);
    NOP;
    JUMP ORIG_INIT_2720;

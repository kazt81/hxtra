// usb_monitor.asm - Path A Out's output modes in the DSP (issues #81, #93, #133) and USB In 3/4 Trim: the Level gain 0x80's control
//   function reads USB Input Trim (usbInGain0_1, pid 1 of the app's [99] and [105]): a value above CODE_MIN is a field K (its
//   thousands, rounded) and a dB (the rest), which the M4 sends as dB + 1000 * K (src/m4/usb_monitor.s): K 1..4 is the mode
//   (K - 1), kept in USB_MODE (0..3), with USB In 1/2 Trim, handed on to the stock function; K 30 is USB In 3/4 Trim (virtual
//   setting 0xf6), its dB held to -60..+18: its gain - 1 goes to T_TGT, made by the stock powf as the stock function makes a Level's
//   gain, and nothing to the stock function; while the stock flag IMMEDIATE is set, the smoothed gains T_D take it at once too,
//   as the stock function sets a Level's gain; any other K goes nowhere: the stock function would take it for a Level of
//   thousands of dB, which its powf makes a gain of 0. Every other value and pid goes to the stock function as it came. In a
//   build with the Phones block its CTRL_80 takes 0x80's control function instead and hands K 30 to CTRL_T34 here
//   (src/sharc/phones_block.asm), and CTRL_80 here is left out up to CTRL_T34 (tools/patch_usbmon.py without(), block3.BESIDE).
//   main_send.asm, appended to it, wraps the writers; its Send writer's wrapper applies T_D.
// USB_MODE is the one mode word every output-writer wrapper reads (DECISIONS.md, "Output modes share one mode word").
// tools/patch_usbmon.py places it in Block 3 (UM_DM_BASE, UM_PM_BASE).
.equ PEYEN,   0x200000
.equ BDCST9,  0x400000
.equ ORIG_CTRL_80, 0x60f3e2             // the Level gain's stock control function (compiled C, VISA code in DDR2)
.equ POWF, 0x8c5fd                      // the stock powf(R4, R8) -> F0 (ISA, C ABI) the stock control function makes a Level with
.equ GAIN_PID, 1
.equ CODE_MIN, 0x43FA0000               // 500.0: no Level or trim comes near it (tests/test_usb34_trim.py scans the stock maps)
.equ THOUSANDTH, 0x3A83126F             // 0.001
.equ HALF, 0x3F000000                   // 0.5
.equ THOUSAND, 0x447A0000               // 1000.0
.equ MODE_MAX, 3                        // 0 Main L/R, 1 Send/USB, 2 USB Only, 3 Main+Snd
.equ USB_ONLY, 2
.equ BLOCK,   16                        // samples a call
.equ T34_K, 30                          // USB In 3/4 Trim's field: above phones_block.asm's K_MAX (tests/test_usb34_trim.py)
.equ T34_ZERO, 0x46EA6000               // 30000.0: its 0 dB
.equ T34_MIN, 0xC2700000                // -60.0
.equ T34_MAX, 0x41900000                // 18.0
.equ IMMEDIATE, 0xc4cf5                 // the stock flag the stock function reads through 0x17637c: set, a Level lands at once
.equ TWENTIETH, 0x3D4CCCCD              // 0.05, the stock function's
.equ TEN, 0x41200000
.equ ONE, 0x3F800000
.equ DECAY, 0x3F7F62B7                  // the stock Level gain's one-pole coefficient
.equ SNAP, 0x38800000                   // 2^-14: past where the float32 recursion stalls short of its target

.section dm UM_DM_BASE
USB_MODE: .space 1
U_ZERO:   .space BLOCK                  // a silent input
T_TGT:    .space 1                      // USB In 3/4 Trim's gain - 1 (0: 0 dB)
T_D:      .space 2                      // Send L's and R's smoothed gain - 1

.section pm UM_PM_BASE
CTRL_80:                                // (pid R4, the value at R8, the gain's state R12): a C function
    R2 = GAIN_PID;
    COMP(R4, R2);
    IF NE JUMP ORIG_CTRL_80;
    I4 = R8;
    R0 = DM(0, I4);
    R2 = CODE_MIN;
    COMP(F0, F2);
    IF LE JUMP ORIG_CTRL_80;
    R2 = THOUSANDTH;
    F1 = F0 * F2;
    R2 = HALF;
    F1 = F1 + F2;
    R1 = TRUNC F1;                      // K
    R2 = T34_K;
    COMP(R1, R2);
    IF EQ JUMP CTRL_T34;
    R1 = R1 - 1;
    R2 = MODE_MAX;
    COMPU(R1, R2);
    IF GT JUMP c_ret;                   // no field of ours, and no Level either
    DM(USB_MODE) = R1;
    R1 = R1 + 1;
    F1 = FLOAT R1;
    R2 = THOUSAND;
    F1 = F1 * F2;
    F0 = F0 - F1;
    DM(0, I4) = R0;                     // the trim alone
    JUMP ORIG_CTRL_80;
CTRL_T34:                               // (F0 the K 30 word) the target; with IMMEDIATE set, both sides' smoothed gain too
    R2 = T34_ZERO;
    F0 = F0 - F2;
    R2 = T34_MIN;
    F0 = MAX(F0, F2);
    R2 = T34_MAX;
    F0 = MIN(F0, F2);
    R2 = TWENTIETH;
    F8 = F0 * F2;
    R4 = TEN;
    CJUMP POWF (DB);
    DM(I7, M7) = R2;
    DM(I7, M7) = PC;
    R1 = ONE;
    F0 = F0 - F1;
    DM(T_TGT) = R0;
    R1 = DM(IMMEDIATE);
    R1 = PASS R1;
    IF EQ JUMP c_ret;
    DM(T_D + 0) = R0;
    DM(T_D + 1) = R0;
c_ret:                                  // the stock function's C return
    I12 = DM(M7, I6);
    JUMP (M14, I12) (DB);
    NOP;
    RFRAME;

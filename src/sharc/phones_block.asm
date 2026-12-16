// phones_block.asm - Phones Monitor = HP Block, Dry or Input (tools/features/phones_block.py): the phones carry only what Phones blocks
// (phones_send.asm) send them, the guitar jacks as USB 5/6 has them, or path A's Input block after its noise gate, through the
// Volume knob as stock; Main, Send and USB stay as they are. Four stock primitives are wrapped (tools/patch_phones.py):
//   the Level gain 0x80: its process notes each call's instance and input. The phones' two gains are the root graph's members 132
//   and 133 (0x80, in place on the buffers the phones' writers read), run just before the writers. While PH_MODE is on, the gain
//   whose instance is a phones gain gets the Phones bus for its channel in its buffer first, so the knob's gain applies to it.
//   Its control function takes the modes from USB Input Trim (pid 1 of the app's [99] and [105]): the M4 sends
//   trim + 1000 * K, K = U + 5 * H, U = USB monitoring's mode + 1 (1..4; 0 in a build without it) and H = PH_MODE + 1 (1..4).
//   USB monitoring's alone sends K = U (src/m4/usb_monitor.s), the Phones block's alone K = 5 * H (src/m4/phones_block.s); with
//   both, usb_monitor.s sends the whole K. So a value above CODE_MIN with K 1..24 is ours: PH_MODE = H - 1 when H, USB
//   monitoring's mode word (@USB_MODE@, usb_monitor.asm's USB_MODE; a word of ours without it) = U - 1 when U, and the trim goes on
//   to the stock function. K 30 is USB In 3/4 Trim's word, which usb_monitor.asm's CTRL_T34 reads (@T34@; without USB monitoring
//   nothing sends it). Any other K reaches nothing: the stock function would take it for a Level of thousands of dB, which its
//   powf makes a gain of 0. This replaces usb_monitor.asm's CTRL_80 in a build with both (tools/patch_usbmon.py leaves 0x80 alone).
//   the phones' writer 0x2aab: it learns its channel's gain instance (the 0x80 call of the last two whose output is its input).
//   The phones' gain empties its channel of the bus as it takes it (the blocks run after the writers in the root graph, so a
//   clear by the writer threw each block's send away before the gain saw it: verified on the unit, test14/15); the writer
//   empties it only while nobody takes it. It calls the stock writer (USB monitoring leaves 0x2aab alone).
//   USB out's writer 0x2aac: its channels 4 and 5 (USB 5/6) run only in the Input blocks (root members 0, path B, and 26, path
//   A), ahead of the phones' gains in the same block: in Dry their input, the guitar jacks, fills the bus's channels 0 and 1. USB
//   6 arms the next two calls of the ramped gain 0x2338, the Input block's own output (root composite 0x600008 after it: its right
//   buffer, then its left), which in Input fill the bus's channels 1 and 0; path A's come last, so they are what the phones get.
//   Then on to @NEXT_2AAC@: main_send.asm's wrapper in a build with USB monitoring (tools/patch_usbmon.py leaves 0x2aac to us).
// PH_DM_BASE, PH_PM_BASE: tools/patch_phones.py.
.equ PEYEN,   0x200000
.equ BDCST9,  0x400000
.equ ORIG_80, 0x8d7f5                   // the Level gain's stock process code
.equ ORIG_CTRL_80, 0x60f3e2             // and its control function (compiled C, VISA code in DDR2)
.equ ORIG_2AAB, 0x8ce30                 // the phones' writer's stock process code (port 7, SPORT6 A)
.equ GAIN_PID, 1
.equ CODE_MIN, 0x43FA0000               // 500.0: no Level or trim comes near it (usb_monitor.asm's)
.equ STEP_INV, 0x3A83126F               // 1 / 1000
.equ HALF, 0x3F000000
.equ STEP, 0x447A0000                   // 1000.0
.equ ORIG_2AAC, 0x8ce11                 // USB out's writer's stock process code
.equ ORIG_2338, 0x8d7cb                 // the ramped gain's stock process code
.equ K_MAX, 24                          // U 4 + 5 * H 4
.equ T34_K, 30                          // USB In 3/4 Trim's field (usb_monitor.asm's), above K_MAX
.equ H_STEP, 5
.equ DRY_CH, 4                          // USB out's channel for USB 5
.equ M_DRY, 2                           // PH_MODE: 1 HP Block, 2 Dry, 3 Input
.equ M_INPUT, 3
.equ BLOCK,   16

.section dm PH_DM_BASE
PH_MODE:  .space 1                      // nonzero: the phones carry the Phones bus (1 HP Block, 2 Dry, 3 Input)
PH_GAIN:  .space 2                      // each phones channel's gain instance (its I0), 0 until learnt
G_LAST:   .space 4                      // the last two gain calls: I0, I2, then the one before
G_SAVE:   .space 12
W_I1:     .space 1
W_SAVE:   .space 12
C_K:      .space 1
C_SINK:   .space 1                      // USB monitoring's mode, in a build without it
P_ARM:    .space 1                      // the ramped gain's calls left to take: 2 after USB 6
X_SAVE:   .space 7
PH_BUS:   .space 2 * BLOCK              // channel 0 then channel 1: what the Phones blocks send this block

.section pm PH_PM_BASE
ENTRY_80:                               // the Level gain's process: I0 its instance, I1 its input, I2 its output
    DM(G_SAVE + 0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;
    NOP;
    DM(G_SAVE + 1) = R0;
    DM(G_SAVE + 2) = R1;
    R0 = DM(G_LAST + 0);
    DM(G_LAST + 2) = R0;
    R0 = DM(G_LAST + 1);
    DM(G_LAST + 3) = R0;
    R0 = I0;
    DM(G_LAST + 0) = R0;
    R1 = I2;
    DM(G_LAST + 1) = R1;                // its output: what a writer reads
    R1 = DM(PH_MODE);
    R1 = PASS R1;
    IF EQ JUMP g_out;
    R1 = DM(PH_GAIN + 0);
    COMP(R0, R1);
    IF EQ JUMP g_ch0;
    R1 = DM(PH_GAIN + 1);
    COMP(R0, R1);
    IF NE JUMP g_out;
    R0 = PH_BUS + BLOCK;
    JUMP g_copy;
g_ch0:
    R0 = PH_BUS;
g_copy:
    DM(G_SAVE + 3) = I4;
    DM(G_SAVE + 4) = L4;
    DM(G_SAVE + 5) = I5;
    DM(G_SAVE + 6) = L5;
    I4 = R0;
    R1 = I1;
    I5 = R1;
    L4 = 0;
    L5 = 0;
    R1 = 0;
    LCNTR = BLOCK, DO g_l UNTIL LCE;    // the bus's channel taken, and emptied: whenever the blocks run in the graph
      R0 = DM(0, I4);                   // (after the writers, as the root list has them), what they sent since is here
      DM(I4, 1) = R1;
g_l:  DM(I5, 1) = R0;
    I4 = DM(G_SAVE + 3);
    L4 = DM(G_SAVE + 4);
    I5 = DM(G_SAVE + 5);
    L5 = DM(G_SAVE + 6);
g_out:
    R0 = DM(G_SAVE + 1);
    R1 = DM(G_SAVE + 2);
    MODE1 = DM(G_SAVE + 0);
    NOP;
    JUMP ORIG_80;

CTRL_80:                                // (pid R4, the value at R8, the gain's state R12): a C function. Its own code changes
    R2 = GAIN_PID;                      // R0, R1, R2 and I4, and R4, R8 and R12 go on to the stock function; K 30 goes on to
    COMP(R4, R2);                       // @T34@, which sets R4 and R8 and C-calls the stock powf (any C scratch register)
    IF NE JUMP ORIG_CTRL_80;
    I4 = R8;
    R0 = DM(0, I4);
    R2 = CODE_MIN;
    COMP(F0, F2);
    IF LE JUMP ORIG_CTRL_80;
    R2 = STEP_INV;
    F1 = F0 * F2;
    R2 = HALF;
    F1 = F1 + F2;
    R1 = TRUNC F1;                      // K
    R2 = T34_K;
    COMP(R1, R2);
    IF EQ JUMP @T34@;                   // F0 the word, as usb_monitor.asm's own CTRL_80 hands it on
    R2 = K_MAX;
    COMPU(R1, R2);
    IF GT JUMP c_ret;                   // no code of ours, and no Level either
    DM(C_K) = R1;
    F2 = FLOAT R1;
    R1 = STEP;
    F2 = F2 * F1;
    F0 = F0 - F2;
    DM(0, I4) = R0;                     // the trim alone
    R1 = DM(C_K);
    R0 = H_STEP;
    COMP(R1, R0);
    IF LT JUMP c_usb;                   // H 0: USB monitoring's alone
    R2 = -1;
c_h:
    R1 = R1 - R0;
    R2 = R2 + 1;
    COMP(R1, R0);
    IF GE JUMP c_h;
    DM(PH_MODE) = R2;                   // H - 1
c_usb:
    R1 = PASS R1;                       // U
    IF EQ JUMP ORIG_CTRL_80;
    R2 = 1;
    R1 = R1 - R2;
    DM(@USB_MODE@) = R1;
    JUMP ORIG_CTRL_80;
c_ret:                                  // the stock function's C return
    I12 = DM(M7, I6);
    JUMP (M14, I12) (DB);
    NOP;
    RFRAME;

ENTRY_2AAB:                             // the phones' writer: I0 its instance (DM(0, I0) its channel), I1 its 16-sample input
    DM(W_I1) = I1;
    DM(W_SAVE + 0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;
    NOP;
    DM(W_SAVE + 1) = R0;
    DM(W_SAVE + 2) = R1;
    DM(W_SAVE + 3) = R2;
    DM(W_SAVE + 4) = I4;
    DM(W_SAVE + 5) = L4;
    R2 = DM(0, I0);
    R1 = 1;
    R2 = R2 AND R1;                     // the channel
    R0 = I1;
    R1 = DM(G_LAST + 1);
    COMP(R0, R1);
    IF NE JUMP w_older;
    R1 = DM(G_LAST + 0);
    JUMP w_keep;
w_older:
    R1 = DM(G_LAST + 3);
    COMP(R0, R1);
    IF NE JUMP w_call;
    R1 = DM(G_LAST + 2);
w_keep:
    R0 = PH_GAIN;
    R0 = R0 + R2;
    I4 = R0;
    L4 = 0;
    DM(0, I4) = R1;                     // this channel's gain
w_call:
    R0 = DM(W_SAVE + 1);
    R1 = DM(W_SAVE + 2);
    R2 = DM(W_SAVE + 3);
    I4 = DM(W_SAVE + 4);
    L4 = DM(W_SAVE + 5);
    MODE1 = DM(W_SAVE + 0);
    NOP;
    I1 = DM(W_I1);
    CALL ORIG_2AAB;
    DM(W_SAVE + 0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;
    NOP;
    DM(W_SAVE + 1) = R0;
    DM(W_SAVE + 2) = R1;
    DM(W_SAVE + 3) = R2;
    DM(W_SAVE + 4) = I4;
    DM(W_SAVE + 5) = L4;
    R0 = DM(0, I0);
    R1 = 1;
    R0 = R0 AND R1;
    R1 = DM(PH_MODE);                   // nobody takes the bus (mode off, or this channel's gain not found yet): empty it
    R1 = PASS R1;
    IF EQ JUMP w_clear;
    R1 = PH_GAIN;
    R1 = R1 + R0;
    I4 = R1;
    L4 = 0;
    R1 = DM(0, I4);
    R1 = PASS R1;
    IF NE JUMP w_kept;
w_clear:
    R0 = LSHIFT R0 BY 4;
    R1 = PH_BUS;
    R0 = R0 + R1;
    I4 = R0;
    L4 = 0;
    R1 = 0;
    LCNTR = BLOCK, DO w_z UNTIL LCE;
w_z:  DM(I4, 1) = R1;
w_kept:
    R0 = DM(W_SAVE + 1);
    R1 = DM(W_SAVE + 2);
    R2 = DM(W_SAVE + 3);
    I4 = DM(W_SAVE + 4);
    L4 = DM(W_SAVE + 5);
    MODE1 = DM(W_SAVE + 0);
    NOP;
    I1 = DM(W_I1);
    RTS;

ENTRY_2AAC:                             // USB out's writer: I0 its instance (DM(0, I0) its channel), I1 its 16-sample input
    DM(X_SAVE + 0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;
    NOP;
    DM(X_SAVE + 1) = R0;
    DM(X_SAVE + 2) = R1;
    R0 = DM(0, I0);
    R1 = DRY_CH;
    R0 = R0 - R1;                       // 0 USB 5, 1 USB 6
    R1 = 1;
    COMPU(R0, R1);
    IF GT JUMP x_out;                   // not the Input block's
    IF LT JUMP x_dry;
    R1 = 2;
    DM(P_ARM) = R1;
x_dry:
    R1 = M_DRY;
    CALL cap;
x_out:
    R0 = DM(X_SAVE + 1);
    R1 = DM(X_SAVE + 2);
    MODE1 = DM(X_SAVE + 0);
    NOP;
    JUMP @NEXT_2AAC@;

ENTRY_2338:                             // the ramped gain: I0 its instance, I1 its 16-sample input, I2 its output
    DM(X_SAVE + 0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;
    NOP;
    DM(X_SAVE + 1) = R0;
    DM(X_SAVE + 2) = R1;
    R0 = DM(P_ARM);
    R0 = PASS R0;
    IF EQ JUMP q_out;
    R0 = R0 - 1;                        // 1 the right buffer, then 0 the left
    DM(P_ARM) = R0;
    R1 = M_INPUT;
    CALL cap;
q_out:
    R0 = DM(X_SAVE + 1);
    R1 = DM(X_SAVE + 2);
    MODE1 = DM(X_SAVE + 0);
    NOP;
    JUMP ORIG_2338;

cap:                                    // (R0 the bus's channel, R1 the mode it is for): in that mode, I1's 16 samples into it
    DM(X_SAVE + 3) = R2;
    R2 = DM(PH_MODE);
    COMP(R1, R2);
    R2 = DM(X_SAVE + 3);
    IF NE RTS;
    DM(X_SAVE + 3) = I4;
    DM(X_SAVE + 4) = L4;
    DM(X_SAVE + 5) = I5;
    DM(X_SAVE + 6) = L5;
    R0 = LSHIFT R0 BY 4;
    R1 = PH_BUS;
    R0 = R0 + R1;
    I5 = R0;
    R1 = I1;
    I4 = R1;
    L4 = 0;
    L5 = 0;
    LCNTR = BLOCK, DO c_l UNTIL LCE;
      R0 = DM(I4, 1);
c_l:  DM(I5, 1) = R0;
    I4 = DM(X_SAVE + 3);
    L4 = DM(X_SAVE + 4);
    I5 = DM(X_SAVE + 5);
    L5 = DM(X_SAVE + 6);
    RTS;

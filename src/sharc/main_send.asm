// main_send.asm - the writers' wrappers for Path A Out's USB Only (issue #81) and Main+Snd (issues #93, #133), and USB In 3/4
// Trim. USB out's writer 0x2aac runs first among the output writers in a block: it keeps its USB 1/2 input, the Main bus before
// Global EQ, the USB 1/2 playback and the Volume knob (docs/research/sharc/usb-routing.md), and while USB_MODE is MAIN_SEND adds it
// to USB 3/4. The Send jacks' writer 0x2aaa, later in the same block, first adds (gain - 1) * USB 3/4 into its input in place (USB 3
// or 4 is at I1 + 16: root buffers 8 and 11), the gain usb_monitor.asm's T_D, smoothed toward T_TGT as the stock Level gain's
// process 0x8d7f5 smooths it, so the phones on Send, which read that input later, get the trim too; then it writes silence while
// USB_MODE is USB_ONLY, and while it is MAIN_SEND gets its input with that copy added, side for side (Send ch s takes USB ch s, as a
// path's Output on Send would): a front-of-house feed on the Send jacks, and USB 3/4 carrying what they do, as stock.
// tools/patch_usbmon.py appends it to usb_monitor.asm, whose USB_MODE, U_ZERO, T_TGT, T_D and .equs it uses, with its data and
// code right after usb_monitor.asm's (SM_DM_BASE, SM_PM_BASE).
.equ ORIG_2AAA, 0x8ce36                 // the Send jacks' writer: stock process code (port 6, SPORT4 B)
.equ ORIG_2AAC, 0x8ce11                 // USB out's writer: stock process code
.equ USB3, 2                            // USB out's channel for USB 3
.equ MAIN_SEND, 3

.section dm SM_DM_BASE
S_I1:     .space 1
S_SAVE:   .space 11
S_IN:     .space 1                      // the input the stock writer gets
S_SUM:    .space 17                     // an input with USB 1 or 2 added (the stock writers read 18 words: the last is S_USB12's)
S_USB12:  .space 32                     // USB 1 and 2's input this block

.section pm SM_PM_BASE
ENTRY_2AAA:                             // I0 the instance (DM(0, I0) its channel: Send L is 0), I1 its 16-sample input
    DM(S_I1) = I1;
    DM(S_SAVE + 0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;
    NOP;
    DM(S_SAVE + 1) = R0;
    DM(S_SAVE + 2) = R1;
    DM(S_SAVE + 3) = R2;
    DM(S_SAVE + 4) = R4;
    DM(S_SAVE + 5) = I4;
    DM(S_SAVE + 9) = R8;
    DM(S_SAVE + 10) = R13;
    R0 = DM(0, I0);                     // 0 Send L (USB 3 at I1 + 16), 1 Send R (USB 4)
    R1 = T_D;
    R0 = R0 + R1;
    I4 = R0;
    R8 = DM(T_TGT);
    R4 = DM(0, I4);
    R0 = R4 OR R8;
    IF EQ JUMP t_out;                   // 0 dB and settled: the input as it came
    L1 = 0;
    R1 = DECAY;
    F13 = F1 * F8;
    F8 = F1 * F4, F13 = F8 - F13;       // (1 - a) * target
    LCNTR = BLOCK, DO t_l UNTIL LCE;    // 0x8d7f5's recursion: the gain steps every other sample
      F0 = DM(16, I1);                  // not read ahead: after Send R's USB 4 (buffer 11) the root's buffers end
      F0 = F0 * F4, F2 = DM(0, I1);
      F2 = F2 + F0;
t_l:  F8 = F1 * F4, F4 = F8 + F13, DM(I1, 1) = F2;
    R0 = DM(T_TGT);
    F2 = ABS (F4 - F0);
    R1 = SNAP;
    COMP(F2, F1);
    IF LT F4 = PASS F0;                 // close enough: the target itself, so 0 dB skips again
    DM(0, I4) = R4;
    I1 = DM(S_I1);
t_out:
    R2 = DM(S_SAVE + 3);
    R4 = DM(S_SAVE + 4);
    I4 = DM(S_SAVE + 5);
    R8 = DM(S_SAVE + 9);
    R13 = DM(S_SAVE + 10);
    R0 = DM(USB_MODE);
    R1 = USB_ONLY;
    COMP(R0, R1);
    IF NE JUMP a_foh;
    I1 = U_ZERO;
    JUMP a_call;
a_foh:
    R1 = MAIN_SEND;
    COMP(R0, R1);
    IF NE JUMP a_call;
    DM(S_SAVE + 5) = I4;
    DM(S_SAVE + 6) = L4;
    DM(S_SAVE + 7) = I5;
    DM(S_SAVE + 8) = L5;
    L1 = 0;
    L4 = 0;
    L5 = 0;
    R0 = DM(0, I0);
    R1 = 1;
    R0 = R0 AND R1;
    R0 = LSHIFT R0 BY 4;
    R1 = S_USB12;
    R0 = R0 + R1;
    I4 = R0;                            // USB 1 for Send L, USB 2 for Send R
    I5 = S_SUM;
    LCNTR = 16, DO a_l UNTIL LCE;
      F0 = DM(I1, 1);
      F1 = DM(I4, 1);
      F0 = F0 + F1;
a_l:  DM(I5, 1) = F0;
    I1 = S_SUM;
    I4 = DM(S_SAVE + 5);
    L4 = DM(S_SAVE + 6);
    I5 = DM(S_SAVE + 7);
    L5 = DM(S_SAVE + 8);
a_call:
    R0 = DM(S_SAVE + 1);
    R1 = DM(S_SAVE + 2);
    MODE1 = DM(S_SAVE + 0);
    NOP;
    CALL ORIG_2AAA;
    I1 = DM(S_I1);
    RTS;

ENTRY_2AAC:                             // I0 the instance (DM(0, I0) its channel: USB n is n - 1), I1 its 16-sample input
    DM(S_I1) = I1;
    DM(S_IN) = I1;
    DM(S_SAVE + 0) = MODE1;
    BIT CLR MODE1 PEYEN | BDCST9;
    NOP;
    DM(S_SAVE + 1) = R0;
    DM(S_SAVE + 2) = R1;
    DM(S_SAVE + 3) = R2;
    DM(S_SAVE + 5) = I4;
    DM(S_SAVE + 6) = L4;
    DM(S_SAVE + 7) = I5;
    DM(S_SAVE + 8) = L5;
    L1 = 0;
    L4 = 0;
    L5 = 0;
    R0 = DM(0, I0);
    R1 = 1;
    COMPU(R0, R1);
    IF GT JUMP u_add;
    R0 = LSHIFT R0 BY 4;                // USB 1 or 2: kept in every mode, so a switch to Main+Snd never adds a stale block
    R1 = S_USB12;
    R0 = R0 + R1;
    I4 = R0;
    LCNTR = 16, DO u_k UNTIL LCE;
      R0 = DM(I1, 1);
u_k:  DM(I4, 1) = R0;
    JUMP u_call;
u_add:
    R1 = USB3;
    R0 = R0 - R1;                       // 0 USB 3, 1 USB 4
    R1 = 1;
    COMPU(R0, R1);
    IF GT JUMP u_call;
    R1 = DM(USB_MODE);
    R2 = MAIN_SEND;
    COMP(R1, R2);
    IF NE JUMP u_call;
    R0 = LSHIFT R0 BY 4;
    R1 = S_USB12;
    R0 = R0 + R1;
    I4 = R0;                            // USB 1 for USB 3, USB 2 for USB 4
    I5 = S_SUM;
    LCNTR = 16, DO u_l UNTIL LCE;
      F0 = DM(I1, 1);
      F1 = DM(I4, 1);
      F0 = F0 + F1;
u_l:  DM(I5, 1) = F0;
    R0 = S_SUM;
    DM(S_IN) = R0;
u_call:
    R0 = DM(S_SAVE + 1);
    R1 = DM(S_SAVE + 2);
    R2 = DM(S_SAVE + 3);
    I4 = DM(S_SAVE + 5);
    L4 = DM(S_SAVE + 6);
    I5 = DM(S_SAVE + 7);
    L5 = DM(S_SAVE + 8);
    MODE1 = DM(S_SAVE + 0);
    NOP;
    I1 = DM(S_IN);
    CALL ORIG_2AAC;
    I1 = DM(S_I1);
    RTS;

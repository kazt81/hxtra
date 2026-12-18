// dist_xover.asm - Global Setting Auto-Gain (the distortions' Mix knob, tools/patch_dist.py AG_KEY) in the DSP, around two stock
// functions:
//   the Level gain 0x80's control function takes the setting from USB Input Trim (usbInGain0_1, pid 1 of the app's [99] and
//   [105]): the M4 sends the code word trim + 1000 * K, K 40 Off or 41 On (src/m4/dist_xover.s); any other word (a plain trim,
//   USB monitoring's and the Phones block's K 1..30, DI Blend's band) goes on to the next control function unchanged, and
//   ours goes on as the trim alone. Each time it posts AG_VAL (1.0 On, 0 Off) on the message key (1, KEY_ID, 1): every map
//   node op 0x2 with that key (each auto mixer's wet gain) puts it on its output.
//   Map op 0x2's init: while On, a new reader of that key gets AG_VAL posted, so a block loaded or added later starts right
//   once the message task delivers it (not pushed during the init: the readers behind the node are not set up yet); a
//   reader holds 0, Off, until a post.
// Calls into the stock C functions (post, init) follow the compiled callers: CJUMP, old I6 and return - 1 pushed;
// docs/research/sharc/model-blobs.md, Messages between DSP code and parameter maps.
// tools/patch_autogain.py places it in Block 3 (AG_DM_BASE, AG_PM_BASE) and sets NEXT_CTRL_80.
.equ NEXT_CTRL_80, 0x60f3e2             // the control function before ours: another wrapper or the stock one
.equ ORIG_INIT_2, 0x617242              // map op 0x2's stock init (node R4, 3 R8, data R12): subscribes to its key
.equ POST, 0x1786ca                     // post(id R4, R8, word R12, 3 stack words): a message on key (1, R4, R8)
.equ GAIN_PID, 1
.equ CODE_MIN, 0x43FA0000               // 500.0: a code word, as usb_monitor.asm's CODE_MIN
.equ THOUSANDTH, 0x3A83126F             // 0.001
.equ HALF, 0x3F000000                   // 0.5
.equ THOUSAND, 0x447A0000               // 1000.0
.equ K_OFF, 40                          // K of Off; On is K_OFF + 1
.equ ONE, 0x3F800000                    // 1.0
.equ KEY0, 1                            // the key (1, KEY_ID, 1), as patch_dist.AG_KEY
.equ KEY_ID, 201
.equ KEY2, 1

.section dm AG_DM_BASE
AG_VAL:   .space 1                      // 1.0 while On, 0 while Off: what the readers hold
AG_SAVE:  .space 3

.section pm AG_PM_BASE
CTRL_80:                                // (pid R4, the value at R8, the gain's state R12): a C function
    R2 = GAIN_PID;
    COMP(R4, R2);
    IF NE JUMP NEXT_CTRL_80;
    I4 = R8;
    R0 = DM(0, I4);
    R2 = CODE_MIN;
    COMP(F0, F2);
    IF LE JUMP NEXT_CTRL_80;
    R2 = THOUSANDTH;
    F1 = F0 * F2;
    R2 = HALF;
    F1 = F1 + F2;
    R1 = TRUNC F1;                      // K
    R2 = K_OFF;
    R1 = R1 - R2;                       // on
    R2 = 1;
    COMPU(R1, R2);
    IF GT JUMP NEXT_CTRL_80;            // no code of ours: as it came
    DM(AG_SAVE) = R1;
    R2 = K_OFF;
    R1 = R1 + R2;
    F1 = FLOAT R1;
    R2 = THOUSAND;
    F1 = F1 * F2;
    F0 = F0 - F1;
    DM(0, I4) = R0;                     // the trim alone
    R1 = DM(AG_SAVE);
    R2 = ONE;
    R0 = 0;
    R1 = PASS R1;
    IF NE R0 = PASS R2;
    DM(AG_VAL) = R0;                    // posted each time, changed or not: the M4 sends it after each rebuild
    DM(AG_SAVE + 0) = R4;
    DM(AG_SAVE + 1) = R8;
    DM(AG_SAVE + 2) = R12;
    R12 = PASS R0;
    R4 = KEY_ID;
    R8 = KEY2;
    R2 = 0;
    MODIFY(I7, M7);
    DM(I7, M7) = R2;
    DM(I7, M7) = R2;
    DM(I7, M7) = R2;
    CJUMP POST (DB);
    DM(I7, M7) = R2;
    DM(I7, M7) = c_back - 1;
c_back:
    MODIFY(I7, 4);
    R4 = DM(AG_SAVE + 0);
    R8 = DM(AG_SAVE + 1);
    R12 = DM(AG_SAVE + 2);
    JUMP NEXT_CTRL_80;

INIT_2:                                 // (node R4, R8, data R12): a C function, as map op 0x2's init
    MODIFY(I7, -2);
    DM(-2, I6) = R4;
    DM(-3, I6) = R12;
    CJUMP ORIG_INIT_2 (DB);
    DM(I7, M7) = R2;
    DM(I7, M7) = i_back - 1;
i_back:
    R0 = PASS R0;
    IF LT JUMP i_out;                   // the stock init failed
    I4 = DM(-3, I6);
    R2 = DM(0, I4);
    R1 = KEY0;
    COMP(R2, R1);
    IF NE JUMP i_out;
    R2 = DM(1, I4);
    R1 = KEY_ID;
    COMP(R2, R1);
    IF NE JUMP i_out;
    R2 = DM(2, I4);
    R1 = KEY2;
    COMP(R2, R1);
    IF NE JUMP i_out;
    R2 = DM(AG_VAL);
    R2 = PASS R2;
    IF EQ JUMP i_out;                   // Off: the reader's 0 stands
    DM(-3, I6) = R0;                    // On: post it, as the control function does. Not a push (0x178ef2): it runs the readers' handlers,
    R12 = PASS R2;                      // and during the map's init they are not set up yet (crashed the unit, RAM test 1)
    R4 = KEY_ID;
    R8 = KEY2;
    R2 = 0;
    MODIFY(I7, M7);
    DM(I7, M7) = R2;
    DM(I7, M7) = R2;
    DM(I7, M7) = R2;
    CJUMP POST (DB);
    DM(I7, M7) = R2;
    DM(I7, M7) = p_back - 1;
p_back:
    MODIFY(I7, 4);
    R0 = DM(-3, I6);
i_out:
    I12 = DM(M7, I6);
    JUMP (M14, I12) (DB);
    NOP;
    RFRAME;

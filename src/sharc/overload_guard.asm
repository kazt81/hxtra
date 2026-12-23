// overload_guard.asm - Overload Guard's DSP side: the audio task's wait for its semaphore, in place of the stock one (the CJUMP at VISA 0x1763a7,
// which tools/patch_overload.py points here). Past 100% load the stock audio task never sleeps and every task under it starves,
// the link to the M4 among them. This wait drops a block whenever the tasks under it are owed time, so the link keeps going.
// AY_B is a bucket of cycles: what the lower tasks got while this task slept, less 1/16 of the time it was busy. At 0 or less,
// with a third task ready (audio and idle always are), the release just taken is dropped and the task sleeps again. Each drop
// is counted, and the count goes to the M4 (src/m4/overload_guard.s) in word WORD of both outgoing SPI frames.
.equ SEM,        0xc5b3c                // the audio task's semaphore
.equ READY,      0xc75ed                // the RTOS's ready list: head {first, last}; a node is TCB + 2
.equ WAIT,       0x8eaf4                // the stock wait
.equ WAIT_RET,   0x8eb11                // the stock wait's own return
.equ WORKER_Q,   0xc4d18                // its own address while nobody waits on the FFT worker's semaphore 0xc4d15
.equ SHARE,      -4                     // the lower tasks are owed 1/16 of the time the audio task is busy
.equ BMAX,       1280000                // 128 blocks' worth: what a healthy load fills it to
.equ BSERVED,    160000                 // 16 blocks' worth: at least this once nobody waits any more
.equ FRAME0,     0xc4cc5                // the first outgoing SPI frame, 0 until the link is set up
.equ FRAME_STEP, 0xc4cc7                // the second's distance from the first
.equ WORD,       252                    // the frame word the count goes in, under the trailer's 255
.equ TAG,        0x0F5A0000             // word WORD: TAG | the count's low 16 bits
.equ IRPTEN,     0x1000                 // MODE1: interrupts on

.section dm AY_DM_BASE
AY_T:   .space 1                        // EMUCLK when the wait began
AY_L:   .space 1                        // and when the last one ended
AY_F:   .space 1                        // DM(WORKER_Q) when the wait began
AY_B:   .space 1                        // needs no boot value: clamped above, and reset whenever nobody waits
AY_N:   .space 1                        // blocks dropped

.section pm AY_PM_BASE
ay_wait:
    R0 = EMUCLK;
    DM(AY_T) = R0;
    R1 = DM(WORKER_Q);
    DM(AY_F) = R1;
    R4 = SEM;
    CJUMP WAIT (DB);
    DM(I7, M7) = R2;
    DM(I7, M7) = PC;
    R0 = EMUCLK;
    R1 = DM(AY_T);
    R2 = DM(AY_L);
    DM(AY_L) = R0;
    R0 = R0 - R1;                       // the cycles the lower tasks had
    R2 = R1 - R2;                       // the cycles this task was busy before
    R1 = DM(AY_F);
    R8 = WORKER_Q;
    COMP(R1, R8);
    IF EQ R0 = R0 - R0;                 // the FFT worker was at work: the time was its own
    R2 = LSHIFT R2 BY SHARE;
    R0 = R0 - R2;
    R1 = DM(AY_B);
    R0 = R0 + R1;
    R1 = BMAX;
    R0 = MIN(R0, R1);
    I4 = DM(READY);
    I4 = DM(M5, I4);
    R2 = DM(M5, I4);                    // the list's third entry, or its head: audio and idle only
    R1 = BSERVED;
    R1 = MAX(R0, R1);
    R8 = READY;
    COMP(R2, R8);
    IF EQ R0 = PASS R1;
    DM(AY_B) = R0;
    R0 = PASS R0;
    IF GT JUMP WAIT_RET;                // run this block
    R0 = DM(AY_N);                      // drop it
    R0 = R0 + 1;
    DM(AY_N) = R0;
    R1 = DM(FRAME0);
    R1 = PASS R1;
    IF EQ JUMP ay_sleep;                // no link yet: word WORD of address 0 is an IOP register
    R0 = FEXT R0 BY 0:16;
    R2 = TAG;
    R0 = R0 OR R2;
    R8 = MODE1;
    BIT CLR MODE1 IRPTEN;               // no refill between the length check and the write
    NOP;
    CALL ay_frame;
    R2 = DM(FRAME_STEP);
    R1 = R1 + R2;
    CALL ay_frame;
    MODE1 = R8;
ay_sleep:
    JUMP ay_wait (DB);
    R0 = 0;
    DM(SEM) = R0;                       // a later release already counted is dropped too: sleep to the next one

ay_frame:                               // the frame at R1: word WORD = R0, unless its payload (word 1's low half, from word 2)
    I4 = R1;                            // reaches it; uses R2, R4, I4
    R2 = DM(1, I4);
    R2 = FEXT R2 BY 0:16;
    R4 = WORD - 2;
    COMP(R2, R4);
    IF GT RTS;
    DM(WORD, I4) = R0;
    RTS;

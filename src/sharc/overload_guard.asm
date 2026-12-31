// overload_guard.asm - Overload Guard's DSP side: the audio task's wait for its semaphore, in place of the stock one (the CJUMP at VISA 0x1763a7,
// which tools/patch_overload.py points here). Past 100% load the stock audio task never sleeps and every task under it starves,
// the link to the M4 among them. This wait drops a block whenever the tasks under it are owed time, so the link keeps going.
// AY_B is a bucket of cycles: what the lower tasks got while this task slept, less 1/16 of the time it was busy. At 0 or less,
// with a third task ready (audio and idle always are), the release just taken is dropped and the task sleeps again. Each drop
// is counted, and the count goes to the M4 (src/m4/overload_guard.s) in word WORD of both outgoing SPI frames.
// A block is dropped only while the link task has messages from the M4 that it has not taken: the link's receive callback
// counts its free receive buffers, and fewer than the most ever seen means some are held. With all of them free the block
// runs, so a load just past 100% sounds nearly as stock does until the M4 sends something.
// A dropped block's time is the sleep to the next release: a whole block when the task had waited for this one, the rest
// of a block when it runs more than a block late and its wait returned at once. And what a message asks for (its answer, a
// preset to apply) is done by tasks under the audio task after the link task has taken it, with the count back at its most.
// So a block dropped for the tasks under this one leaves the bucket LATCH + FILL in debt, and with the debt past LATCH the
// next block is dropped too, whatever the count says: until nobody waits any more (the bucket is put back to BSERVED: the
// work is done), or the sleeps have paid FILL, 3 blocks and a little. A whole first block is followed by 3 more at most, a
// short one by 3 or 4. While messages stay held (other work of the tasks under this one before the link task's), each
// block puts the debt back and is dropped: every block until they are taken, where the bucket alone gave one in about 17.
// Nothing held and somebody waiting, the block runs and the bucket is put back to 0, as before; but one such block in NET is
// dropped for them without any message: the one whose wait ended with EMUCLK's bits NET_AT.. all 0, which no memory has to
// count. That keeps the DSP's own timers and what they send going when the M4 has gone quiet: the quiet DSP is what left a
// preset written later waiting for seconds (issue 441).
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
.equ RX_ARG,     0xc4cc9                // the receive callback's argument: the link's state, 0 until the link is set up
.equ RX_FREE,    24                     // there: the count the callback takes 1 off for each message it queues (0x173c6a)
.equ TAG,        0x0F5A0000             // word WORD: TAG | the count's low 16 bits
.equ LATCH,      0x40000                // cycles of debt from which a block is dropped whatever the count says: far past
//                                         the share of the blocks between two waits
.equ FILL,       460000                 // cycles of sleep that end the debt: 3 blocks (150,000 each) and 10,000, so that
//                                         the third whole block after a whole one is still dropped
.equ NET_BITS,   9                      // NET is 512: of the blocks with somebody waiting and nothing held, one in NET goes
.equ NET_AT,     4                      // EMUCLK's bits NET_AT.. are read: a wait ends on a cycle that differs block by block
.equ IRPTEN,     0x1000                 // MODE1: interrupts on

.section dm AY_DM_BASE
AY_T:   .space 1                        // EMUCLK when the wait began
AY_L:   .space 1                        // and when the last one ended
AY_F:   .space 1                        // DM(WORKER_Q) when the wait began
AY_B:   .space 1                        // needs no boot value: clamped above, and reset whenever nobody waits
AY_N:   .space 1                        // blocks dropped
AY_M:   .space 1                        // the most free receive buffers seen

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
    R1 = -LATCH;
    COMP(R0, R1);
    IF LT JUMP ay_drop;                 // in debt past LATCH: somebody still waits after the blocks dropped just before
    R1 = DM(RX_ARG);                    // the bucket is empty and somebody waits: has the link task messages to take?
    R1 = PASS R1;
    IF EQ JUMP ay_drop;                 // no link yet: nothing to read
    I4 = R1;
    R0 = DM(RX_FREE, I4);               // the receive buffers the link's callback has left
    R2 = DM(AY_M);
    R2 = MAX(R0, R2);
    DM(AY_M) = R2;                      // the most ever seen: all of them
    COMP(R0, R2);
    IF LT JUMP ay_fill;                 // some hold messages from the M4 that the link task has not taken
    R0 = DM(AY_L);                      // EMUCLK when this wait ended
    R0 = FEXT R0 BY NET_AT:NET_BITS;
    IF SZ JUMP ay_fill;                 // none held, somebody waiting: one such block in NET goes to them all the same
    DM(AY_B) = M5;                      // none held: run the block; 0, so no debt builds up while nothing is dropped
    JUMP WAIT_RET;
ay_fill:
    R0 = -(LATCH + FILL);
    DM(AY_B) = R0;
ay_drop:
    R0 = DM(AY_N);                      // drop it
    R0 = R0 + 1;
    DM(AY_N) = R0;
    R1 = DM(FRAME0);
    R1 = PASS R1;
    IF EQ JUMP ay_sleep;                // no link yet: word WORD of address 0 is an IOP register
    R0 = FEXT R0 BY 0:16;
    R2 = TAG;
    R0 = R0 OR R2;
    M4 = WORD;
    R4 = WORD - 2;
    CALL ay_put;
ay_sleep:
    JUMP ay_wait (DB);
    R0 = 0;
    DM(SEM) = R0;                       // a later release already counted is dropped too: sleep to the next one

ay_put:                                 // word M4 of both frames = R0, each unless its payload (word 1's low half, from word 2)
    R8 = MODE1;                         // reaches it: R4 is M4 - 2, R1 the first frame (DM(FRAME0), not 0); uses R1, R2, R8, I4
    BIT CLR MODE1 IRPTEN;               // no refill between the length check and the write
    NOP;
    CALL ay_frame;
    R2 = DM(FRAME_STEP);
    R1 = R1 + R2;
    CALL ay_frame;
    MODE1 = R8;
    RTS;

ay_frame:
    I4 = R1;
    R2 = DM(1, I4);
    R2 = FEXT R2 BY 0:16;
    COMP(R2, R4);
    IF GT RTS;
    DM(M4, I4) = R0;
    RTS;

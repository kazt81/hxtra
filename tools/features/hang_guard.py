"""Hang Guard: a full key queue no longer stops the unit until a power cycle; the event that did not fit is dropped. In every
build, no setting: it changes no sound and no screen.

Every UI event goes through the key queue's put (0x28db88fc): the key loop's tick every 10 ms, the footswitches, the knobs
and USB input; only the key task, the queue's drain, takes them out, and hands each to the UI's listeners (0x28db8830). When the
key task does not come back for 10 s (a listener waiting on a preset write while the DSP is past its time; a test build that
holds it in a sleep) the queue's 1000 events fill, and the stock put, having let the queue's lock go, stops at a bkpt
(0x28db89ac). With no debugger the HardFault handler returns to that bkpt for ever, and the unit answers nothing over USB
until a power cycle. A nop there makes the put return as it does after an event that fit (docs/research/features/hang-guard.md).

The HX Stomp XL's put is the same code at other addresses, so each unit's stop is a fixed address in its layout, and the build
fails if the stock bytes there are not the stop's.

A preset selected over USB (HX Edit's 0x14) loads in the request task, whose stack is 4 KB (0x28124210, made at 0x28d969a8).
A load soon after power-on can take a deeper branch that waits on a lock; on the unit it needed 4116 bytes, so the task wrote
below its stack, the scheduler's check of the stack's bottom word stopped at its bkpt, and the unit answered nothing until a
power cycle. The task's stack is moved to STACK bytes in the code cave (the task-create call's base literal and size), the
same on both units (docs/research/features/hang-guard.md).

Other stops end in the same loop: a fault, or one of the stock asserts (cpsid i; bkpt) such as the scheduler's check of a task's
stack. src/m4/hang_guard.s restarts the unit instead, as the stock restart does: the build points the HardFault vector and every
vector left on the stock bkpt; b . at it. The third fault in a row within 60 s of its boot (by the SysTick's count) stops the unit
as stock does, so a build or preset that faults at every boot does not restart it for ever (docs/research/features/hang-guard.md).

The notify service builds each message to HX Edit with a message from its pool and a block for its bytes (0x28e13914). A message is
given back only once the host reads it, and the builder does not check for none: with every message waiting, its block allocator
reads the pool through address 0, and the lock it takes there is unaligned, which faults (the hang hx_ctl saw at its 31st preset
write when it did not read notify; with the restart above, a restart on a snapshot select). The builder's call of the allocator
goes through hg_notify_blocks, which answers no message as stock answers no block: the listener returns 2, and the event is kept
to be sent later.

The M4 sends the DSP each message through one of 28 methods (the class at 0x28e390d4), which write its header and its data to the
link's stream in two or more writes; the stream's write (0x28dabd9c) lets its own lock go while it copies and while it waits for
room. Stock holds the link's lock (0x281d3440, a recursive mutex) only around its batched sends, so a task's message can land inside
another's: storing an IR writes 8208 bytes at once, over 8 ms in which the audio engine's messages of a preset that is still loading
fall in the middle. The DSP then reads data as a command, answers -43 (no such command), and the M4's receive task stops at an
assert (0x28da7b98): a hang on stock, a restart with the restart above. Every method that writes goes through hg_link_send, which
takes that lock around the whole message."""
import struct
import types

import patch_menu as pm

XL_PORTED = True

# stop: bkpt #0 in the key queue's put (HX Stomp 0x28db88fc, HX Stomp XL 0x28dbba24). stack_lit, stack_size: in the request task's creation
# (HX Stomp 0x28d969a8, HX Stomp XL 0x28d9964c), the literal of its stack's base and the mov.w r3 of its size, before the call of the task-create function.
# bkpt: the stock handler (bkpt #0; b .) of the vectors the app does not use
# notify_call: the notify builder's (HX Stomp 0x28e13914, HX Stomp XL 0x28e19d3c) bl of the block allocator notify_blocks
# link_table, link_code, link_offsets: the DSP link's class and its methods (see LINK_OFFSETS); link_lock: the link's recursive mutex;
# mutex: the lock and unlock its batched sends call (HX Stomp 0x28da7cb4, HX Stomp XL 0x28daac0c)
# the DSP link's class: 28 methods, one for each message, by their offset from link_code; 14 reads a message and 21 holds the stream
LINK_METHODS, LINK_NO_WRITE = 28, (14, 21)
LINK_OFFSETS = (0x14c, 0x16c, 0x190, 0x2c8, 0x458, 0x49c, 0x660, 0x6bc, 0x350, 0x410, 0x774, 0x390, 0x4e0, 0x200, 0x018, 0x288,
                0x3d0, 0x718, 0x310, 0x608, 0x248, 0x00c, 0x1d8, 0x1b0, 0x528, 0x5b8, 0x570, 0x7d0)
STOMP = types.SimpleNamespace(stop=0x28db89ac, stack_lit=0x28d96a58, stack_base=0x28124210, stack_size=0x28d969c4, bkpt=0x28d92641,
                              notify_call=0x28e13932, notify_blocks=0x28d93b1c,
                              link_table=0x28e390d4, link_code=0x28da7000, link_offsets=LINK_OFFSETS, link_lock=0x281d3440,
                              mutex=(0x28e24c00, 0x28e24bb0))
XL = types.SimpleNamespace(stop=0x28dbbad4, stack_lit=0x28d996fc, stack_base=0x28124298, stack_size=0x28d99668, bkpt=0x28d94ded,
                           notify_call=0x28e19d5a, notify_blocks=0x28d962cc,
                           link_table=0x28e3f520, link_code=0x28da9f54, link_lock=0x281d46b0, mutex=(0x28e2ae80, 0x28e2aef8),
                           link_offsets=tuple(o + 4 if o >= 0x200 else o for o in LINK_OFFSETS))   # from 0x200 on, 4 bytes on
STOP = STOMP.stop
NOP = bytes.fromhex('00bf')
STOCK = bytes.fromhex('00be 0bb0 f0bd')            # bkpt #0; add sp, #0x2c; pop {r4-r7, pc}
STACK = 0x2000
STACK_MOV = {0x1000: bytes.fromhex('4ff48053'), 0x1800: bytes.fromhex('4ff4c053'), 0x2000: bytes.fromhex('4ff40053')}   # mov.w r3
MODULE = 'src/m4/hang_guard.s'
VECTORS, VECTORS_END = 0x10000008, 0x100000e4      # the RAM vector table from NMI (VTOR 0x10000000), both units
HARDFAULT, STOCK_HARDFAULT = 0x1000000c, 0x100009e5
BKPT = bytes.fromhex('00be fee7')                  # bkpt #0; b .
RESTART, STOCK_RESTART = 0x100000f0, bytes.fromhex('0948 0a49 0022 4262')     # the stock restart: ldr r0; ldr r1; movs r2, #0
NOTIFY_BLOCKS = bytes.fromhex('044b 1b68 5a1c 02d0')    # ldr r3, =the event pool's bitmap; ldr r3, [r3]; adds r2, r3, #1; beq
SYSTICK, SYSTICK_HANDLER, CLOCK_LIT, CLOCK = 0x1000003c, 0x10000635, 0x100006b8, 0x10081008   # the handler counts at CLOCK


def layout_of(p):
    return XL if getattr(p, 'layout', pm.STOMP_MENU).base == pm.XL_MENU.base else STOMP


def apply(p):
    u = layout_of(p)
    p.expect(u.stop, STOCK, "the key queue's stop")
    p.put(u.stop, NOP, "the key queue's stop")
    p.expect(u.stack_lit, struct.pack('<I', u.stack_base), "the request task's stack")
    p.expect(u.stack_size, STACK_MOV[0x1000], "the request task's stack size")
    base = (p.add(bytes(STACK + 4)) + 7) & ~7      # the cave's add aligns from the cave's start, which is only word aligned
    p.put(u.stack_lit, struct.pack('<I', base), "the request task's stack")
    p.put(u.stack_size, STACK_MOV[STACK], "the request task's stack size")
    p.expect(u.bkpt & ~1, BKPT, "the unused vectors' bkpt")
    p.expect(HARDFAULT, struct.pack('<I', STOCK_HARDFAULT), 'the HardFault vector')
    p.expect(RESTART, STOCK_RESTART, 'the stock restart')
    p.expect(SYSTICK, struct.pack('<I', SYSTICK_HANDLER), 'the SysTick vector')
    p.expect(CLOCK_LIT, struct.pack('<I', CLOCK), "the SysTick's count")
    p.expect(u.notify_blocks & ~1, NOTIFY_BLOCKS, 'the block allocator')
    m = p.module(MODULE, inc={'guard.inc': f'.equ NOTIFY_BLOCKS, {u.notify_blocks | 1:#x}\n.equ LINK_LOCK, {u.link_lock:#x}\n'
                                             f'.equ MUTEX_LOCK, {u.mutex[0] | 1:#x}\n.equ MUTEX_UNLOCK, {u.mutex[1] | 1:#x}\n'})
    for i in range(LINK_METHODS):
        if i in LINK_NO_WRITE:
            continue
        method = p.u32(u.link_table + 4 * i)
        p.expect(u.link_table + 4 * i, struct.pack('<I', u.link_code + u.link_offsets[i] | 1), "the DSP link's methods")
        a = pm.Asm(p.next())
        a.movw_movt(12, method)
        code = a.bytes()
        stub = p.add(code + pm.thumb_bw(p.next() + len(code), m['hg_link_send']))
        p.put(u.link_table + 4 * i, struct.pack('<I', stub | 1), "the DSP link's methods")
    p.own_call(u.notify_call, u.notify_blocks, "the notify builder's block allocation", m['hg_notify_blocks'])
    restart = struct.pack('<I', m['hg_restart'] | 1)
    for va in range(VECTORS, VECTORS_END, 4):
        if va == HARDFAULT or p.u32(va) == u.bkpt:
            p.put(va, restart, 'a fault vector')

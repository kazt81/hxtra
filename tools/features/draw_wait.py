"""Draw Wait (HX Stomp XL): the Command Center no longer opens over what the screen showed before it, such as the Play view's
preset number, name, BPM, beat dot and snapshot camera (#385). In every HX Stomp XL build, no setting; the HX Stomp's image is
unchanged.

The XL's UI task (0x28dbb0e4) paints into one of three buffers and shows it, then starts a DMA copy of it into the next buffer
(0x28da4294 at 0x28dbb1cc) and lets the view lock go; the copy's end gives the semaphore SEM (0x28dbb0d8). The next paint
(0x28dbb14c) and the screen clear (0x28dbb67c) take SEM before they write. The buffer getter GETTER, which the Command Center
view's show (0x28dc10da), the Tuner's (0x28d942e8, 0x28d9440a) and Global EQ's (0x28d9c972, 0x28d9c9d4) draw through, takes
only the view lock. The Command Center's show draws its own background that way: a 320x240 black rectangle, its top line, its
divider and three images. When a paint ended just before it opened, the copy was still running and wrote the previous screen
over that black, column by column. Stock Play hardly repaints under the Menu; HXtra's BPM dot and Breathing Line repaint it
several times a second, so one Command Center open in about ten caught a copy. src/m4/draw_wait.s waits for SEM after the
getter's lock (docs/research/features/draw-wait.md)."""
import types

XL_PORTED = True
XL_ONLY = True                      # the HX Stomp's getter is not looked up
MODULE = 'src/m4/draw_wait.s'

XL = types.SimpleNamespace(
    getter=0x28dbb600,              # () -> the buffer the next paint draws into, under the view lock
    getter_stock=bytes.fromhex('08b5 0548'),    # push {r3, lr}; ldr r0, =the view lock
    lock_call=0x28dbb604, lock=0x28e2af30,      # its bl to the view lock's take
    view_lock_literal=0x28dbb618, view_lock=0x281f5d80,
    sem=0x281f5248, take=0x28e2ad29, give=0x28e2ad61)


def draw_wait_inc(profile):
    return ''.join(f'.equ {name}, {value:#x}\n' for name, value in (
        ('DW_SEM', profile.sem), ('DW_TAKE', profile.take), ('DW_GIVE', profile.give)))


def apply(p):
    p.expect(XL.getter, XL.getter_stock, 'the XL screen buffer getter')
    p.expect(XL.view_lock_literal, XL.view_lock.to_bytes(4, 'little'), "the XL screen buffer getter's view lock")
    m = p.module(MODULE, inc={'draw_wait.inc': draw_wait_inc(XL)})
    p.chain_bl(XL.lock_call, XL.lock, after=m['draw_wait'])

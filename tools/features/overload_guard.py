"""Overload Guard: past 100% DSP load the sound glitches, but the unit keeps answering and comes back once the load drops; the
screen says why for 2 s, "DSP Overload!" / "Sound may glitch". The web page builds it always, as the I/O meters (no box, no
setting); HX_OVERLOAD_GUARD for build.py.

The DSP side (tools/patch_overload.py, src/sharc/overload_guard.asm) gives an audio block away when the tasks under the audio
task are owed time and the link task has messages from the M4 to take, and the blocks right after it while somebody still waits,
so a write gets through the link and is applied at once, and counts the blocks in frame word 252. src/m4/overload_guard.s reads
that count before the DSP stream's receive callback, and the 100 Hz tick before the UI events' post: a rise of 5 or more in half a
second shows the stock Alert view once, and again only after 5 s without one (docs/research/features/overload-guard.md)."""
from features import gr

FLAG = 'HX_OVERLOAD_GUARD'
STOMP_ONLY = True                   # left out of HX Stomp XL builds: its audio task's wait and Alert view are not looked up
MODULE = 'src/m4/overload_guard.s'

RX_CB_LIT, RX_CB = gr.RX_CB_LIT, gr.RX_CB
POST, POST_STOCK = 0x28db8830, bytes.fromhex('f8b5 0446')   # (event): every UI event to its listeners; push {r3-r7,lr}; mov r4,r0
# The Alert view's calls and fields the module reads (stock "DSP Bypass!"): (address, first bytes, what)
ALERT = ((0x28d960b4, '0048 7047 7440 1228', "the Alert view's object (0x28124074)"),
         (0x28dcf7ac, 'f8b5 0446 00f1 7807', "the Alert view's text: line 1's widget at +0x78, whose first word is the string"),
         (0x28dcf7ec, '034b a3fb 0131 c908 c0f8 2811', "the Alert view's time: ms / 10 at +0x128"),
         (0x28d96448, '10b5', "the Alert view's request"))


def apply(p):
    for at, stock, what in ALERT:
        p.expect(at, bytes.fromhex(stock), what)
    m = p.module(MODULE)
    p.chain_ptr(RX_CB_LIT, RX_CB, before=m['notice_frame'])
    p.chain_entry(POST, POST_STOCK, before=m['notice_post'])

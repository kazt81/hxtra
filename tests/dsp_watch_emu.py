"""dsp_watch_emu - src/m4/dsp_watch.s in tests/m4emu.py, for tests/test_dsp_watch_m4.py and tests/test_dsp_watch_rx.py: DSP frames,
the key task's ticks, the link's counters, the kernel tick, CYCCNT and DEMCR (memory-mapped I/O), the stock MIDI sender and its
lock's try-lock and unlock."""
import struct
from types import SimpleNamespace

from features import dsp_watch as dw

CODE = 0x28e60000
FRAME = 0x28e80000
EVENT = 0x28e81000
LINK_ARG = dw.LINK
SEND, SENDER = 0x28dacf6c, 0x281252f0
LOCK, TRYLOCK, UNLOCK = 0x281e21e0, 0x28e24c20, 0x28e24a30
TICK = 0x10081008
KERNEL_RAM = (0x10080000, 0x10000)
DEMCR, TRCENA = 0xe000edfc, 0x01000000
DWT, CYCCNTENA = 0xe0001000, 1
TAIL = 225                                                                               # src/m4/dsp_watch.s TAIL
MARK_WORD = TAIL + 15
TAIL_WORDS = tuple(f[0] for f in dw.FIELDS[dw.index('lost'):dw.index('sidle') + 1])     # words 225..239
RX_WORDS = ('seq', 'frames') + TAIL_WORDS + ('again', 'seen')                            # dw_rx, as dsp_watch.s lays it out
IDLE_WORDS = ('cycles', 'clean', 'gaps', 'min', 'max', 'taken', 'asked')     # dw_idle, as dsp_watch.s lays it out
REP_WORDS = ('ticks', 'next', 'number', 'skipped', 'tick', 'idle', 'clean', 'gaps', 'cyc')


def rot16(u):
    """A word as the M4 reads it from a frame: halfwords swapped."""
    return ((u << 16) | (u >> 16)) & 0xffffffff


def frame(words, window=0, mark=0x0d5a, payload=0, magic=0xfacef00d):
    """A frame's 256 words as the M4 sees them: words {index: value}, word 240 = mark << 16 | window, and a batch of payload
    message words from word 2 written over them (each 0x7e7e0000 + its index), as the SHARC's send callback fills a buffer: word 0
    the magic, word 1 the count in its low half, the trailer at 255."""
    w = [0] * 256
    w[0], w[255] = rot16(magic), rot16(0xd00fecaf)
    for i, v in words.items():
        w[i] = rot16(v)
    w[MARK_WORD] = rot16((mark << 16) | (window & 0xffff))
    w[1] = rot16((0x05 << 24) | (0x03 << 16) | payload)
    for i in range(2, 2 + payload):
        w[i] = rot16(0x7e7e0000 + i)
    return w


class Watch:
    """The module at CODE; sent: (channel 1..16, control, value) of each message the MIDI sender got."""

    def __init__(self, m4emu, idle=True, c=dw.IDLE_C_DEFAULT):
        self.code, self.sym = m4emu.assemble(dw.MODULE, [], {}, inc=dw.inc(idle, c))
        self.m4emu = m4emu
        self.m = m4emu.M4(self.code, CODE)
        self.m.map(*KERNEL_RAM)
        self.cyccnt, self.demcr, self.dwt_ctrl = 0, 0, 0x40000000
        self.io = []                # (register, 'r' or 'w') of each DEMCR, DWT_CTRL and CYCCNT access
        self.m.uc.mmio_map(DWT, 0x1000, self._dwt_read, None, self._dwt_write, None)
        self.m.uc.mmio_map(DEMCR & ~0xfff, 0x1000, self._scs_read, None, self._scs_write, None)
        self.sent = []
        self.m.stub(SEND, self._send)
        self.lock_free = True       # the try-lock's answer
        self.held = 0               # the lock as the module took it: try-locks that worked less unlocks
        self.m.stub(TRYLOCK, self._trylock)
        self.m.stub(UNLOCK, self._unlock)
        self.script = None          # CYCCNT's reads in turn, for run_idle
        self.last_window = 0

    def _dwt_read(self, uc, offset, size, data):
        self.io.append(('CYCCNT' if offset == 4 else f'DWT+{offset:#x}', 'r'))
        if offset == 4 and self.script is not None:
            return self.script.pop(0) if self.script else self.cyccnt
        return self.cyccnt if offset == 4 else self.dwt_ctrl if offset == 0 else 0

    def _dwt_write(self, uc, offset, size, value, data):
        self.io.append((f'DWT+{offset:#x}', 'w'))
        if offset == 0:
            self.dwt_ctrl = value

    def _scs_read(self, uc, offset, size, data):
        self.io.append((f'SCS+{offset:#x}', 'r'))
        return self.demcr if offset == DEMCR & 0xfff else 0

    def _scs_write(self, uc, offset, size, value, data):
        self.io.append((f'SCS+{offset:#x}', 'w'))
        if offset == DEMCR & 0xfff:
            self.demcr = value

    def _trylock(self, m):
        assert m.reg('r0') == LOCK
        m.reg('r0', 0 if self.lock_free else -1)
        self.held += self.lock_free

    def _unlock(self, m):
        assert m.reg('r0') == LOCK and self.held == 1, 'an unlock of the lock the drain took'
        self.held -= 1

    def _send(self, m):
        assert m.reg('r0') == SENDER and self.held == 1, 'a send under the lock'

        msg = m.read(m.reg('r1'), 16)
        assert msg[0] == 3 and msg[1:8] == bytes(7) and msg[11:] == bytes(5), msg.hex()
        self.sent.append((msg[8] + 1, msg[9], msg[10]))

    def at(self, sym, k=0):
        return CODE + self.sym[sym] + 4 * k

    def word(self, sym, k=0, value=None):
        return self.m.u32(self.at(sym, k), value)

    def rx(self, name=None, value=None):
        """dw_rx's words by name (RX_WORDS): all of them, or one, set or read."""
        if name is None:
            return {n: self.word('dw_rx', i) for i, n in enumerate(RX_WORDS)}
        return self.word('dw_rx', RX_WORDS.index(name), value)

    def idle(self, **values):
        """dw_idle's words (IDLE_WORDS), set or read."""
        for name, v in values.items():
            self.word('dw_idle', IDLE_WORDS.index(name), v)
        return {name: self.word('dw_idle', i) for i, name in enumerate(IDLE_WORDS)}

    def rep(self, name, value=None):
        return self.word('dw_rep', REP_WORDS.index(name), value)

    def link(self, **counters):
        """The link object's counters by field name (link_rx .. link_maxmsg)."""
        names = [f[0] for f in dw.FIELDS[dw.index('link_rx'):dw.index('link_maxmsg') + 1]]
        for name, v in counters.items():
            self.m.u32(dw.LINK + dw.LINK_OFFSETS[names.index(name)], v)

    def kernel_tick(self, value):
        self.m.u32(TICK, value)

    def frame(self, words, window, mark=0x0d5a, **kw):
        """dsp_watch_frame(link, frame) on one frame of these words in this window (kw: frame()'s payload, magic)."""
        self.last_window = window
        self.m.write(FRAME, struct.pack('<256I', *frame(words, window, mark, **kw)))
        self.m.call(CODE + self.sym['dsp_watch_frame'], LINK_ARG, FRAME)

    def window(self, words, window=None):
        """A window's first two frames, as the link brings them (by default the window after the last frame's)."""
        window = self.last_window + 1 if window is None else window
        self.frame(words, window)
        self.frame(words, window)

    def tick(self, n=1, cls=3):
        """n events of class cls through dsp_watch_post; the messages sent meanwhile."""
        before = len(self.sent)
        for _ in range(n):
            self.m.write(EVENT, bytes([cls, 0, 0, 0, 0, 0, 0, 0]))
            self.m.call(CODE + self.sym['dsp_watch_post'], EVENT)
        return self.sent[before:]

    def snapshot(self):
        """Ticks up to the next snapshot (none of them may leave a report half sent)."""
        while True:
            self.tick()
            if self.rep('next') == 0:
                return

    def report(self):
        """The CCs of the next report: (channel, control, value) of each, ticked out to its end."""
        self.snapshot()
        sent = []
        while self.rep('next') < dw.REPORT_CCS:
            sent += self.tick()
        return sent

    def run_idle(self, deltas, start=0x1000, stack=0x28f00000):
        """The idle task from its entry with SP at stack, CYCCNT reading start, then start + each delta in turn: deltas are the
        times between CYCCNT's reads, dw_loop's and dw_restart's (after a gap's read, the next delta is the store's pass). It runs
        up to dw_loop's read once every value is taken -> (registers, writes, reads): the loop's registers by what they hold, and
        each RAM write (n, address, size, value) and read (n, address), n the CYCCNT reads before it (the entry's is 1)."""
        import unicorn
        uc = self.m.uc
        values = [start]
        for d in deltas:
            values.append((values[-1] + d) & 0xffffffff)
        self.script = list(values)
        writes, loads = [], []

        def top(uc, addr, size, data):
            if not self.script:
                uc.emu_stop()
        loop = CODE + self.sym['dw_loop']
        hooks = [uc.hook_add(unicorn.UC_HOOK_CODE, top, begin=loop, end=loop),
                 uc.hook_add(unicorn.UC_HOOK_MEM_WRITE, lambda uc, a, addr, size, v, d: writes.append(
                     (len(values) - len(self.script), addr, size, v))),
                 uc.hook_add(unicorn.UC_HOOK_MEM_READ, lambda uc, a, addr, size, v, d: loads.append(
                     (len(values) - len(self.script), addr)))]
        self.m.reg('sp', stack)
        self.m.stray = None
        reads = len(self.io)
        try:
            uc.emu_start((CODE + self.sym['dsp_watch_idle']) | 1, self.m4emu.RETURN, count=200 * (len(deltas) + 2))
        finally:
            for h in hooks:
                uc.hook_del(h)
            self.script = None
        assert self.m.stray is None, f'ran {self.m.stray:#x}'
        taken = sum(1 for r in self.io[reads:] if r == ('CYCCNT', 'r'))
        assert taken == len(values), f'{taken} CYCCNT reads for {len(values)} values: a gap\'s store pass needs its delta'
        assert self.m.reg('pc') == loop, 'stopped at dw_loop\'s read'
        regs = {name: self.m.reg(r) for name, r in (('cycles', 'r4'), ('clean', 'r5'), ('gaps', 'r6'), ('min', 'r8'),
                                                    ('c', 'r9'), ('max', 'r10'), ('taken', 'r11'), ('sp', 'sp'))}
        return regs, writes, loads


def messages(sent, t0=0, step=10_000_000):
    """(time_ns, a mido-like message) of each (channel, control, value), step ns apart."""
    return [(t0 + i * step, SimpleNamespace(type='control_change', channel=ch - 1, control=cc, value=v))
            for i, (ch, cc, v) in enumerate(sent)]

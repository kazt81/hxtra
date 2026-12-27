"""tools/features/led_resend.py: the LED I2C send (0x28d9d72c) of the built image, with src/m4/led_resend.s where the build put it,
run in unicorn against a TX buffer whose free bytes each test sets. A ring colour that did not fit is sent again by the footswitch
tick once there is room, unless a newer colour for that ring went in or was dropped after it."""
import functools

import pytest

import features
import patch_menu as pm
import setting_ids
from features import led_resend as lr
from firmware import menu_entry0, reader, stock_e0

pytestmark = pytest.mark.firmware

MODS = features.load()
IDS = setting_ids.by_name()
SEND = lr.CALLED[1][1]
SEND_END = 0x28d9d8b0                           # the send, with its literals
LENGTH, LENGTH_END = 0x28d9cfe0, 0x28d9d01c     # a message's length, with its literal
FREE, UNLOCK = lr.CALLED[0][1], lr.CALLED[2][1]
LOCK, WRITE, GIVE, FAIL = 0x28e249a0, 0x28db9b20, 0x28e24960, 0x28e24864
DRIVER = 0x281ceb40                             # the send's state: ready flags at +0 and +1
MSG = 0x28600000


@functools.lru_cache(maxsize=None)
def built():
    """(the built Entry 0, the module's address) with the default features."""
    seen = {}
    real = pm.Patch.module

    def module(self, path, inc=None):
        seen[path] = real(self, path, inc)
        return seen[path]
    pm.Patch.module = module
    try:
        e0 = menu_entry0(stock_e0(), None, {})[0]
    finally:
        pm.Patch.module = real
    return e0, seen[lr.MODULE].va


class Link:
    """The built send and the module in unicorn: free is the TX buffer's free bytes (free_of(m), when set, decides per call)."""

    def __init__(self, m4emu):
        e0, self.va = built()
        read = reader(e0)
        code, self.sym = m4emu.assemble(lr.MODULE, MODS, IDS, inc=lr.resend_inc())
        assert read(self.va, len(code)) == code, 'the build placed the module as assembled'
        self.m = m = m4emu.M4(code, self.va)
        m.load(SEND, read(SEND, SEND_END - SEND))
        m.load(LENGTH, read(LENGTH, LENGTH_END - LENGTH))
        m.write(DRIVER, bytes([1, 1]))
        self.free, self.free_of, self.frame = 80, None, b''
        m.stub(FREE, lambda m: m.reg('r0', self.free_of(m) if self.free_of else self.free))
        m.stub(WRITE, self.write)
        m.stub(LOCK)
        m.stub(UNLOCK)
        m.stub(GIVE)
        m.stub(FAIL, lambda m: pytest.fail('the send reported an error'))

    def write(self, m):
        self.frame += m.read(m.reg('r1'), m.reg('r2'))
        m.reg('r0', m.reg('r2'))

    def addr(self, sym):
        return self.va + self.sym[sym]

    def send(self, ring, rgb, kind=0, free=None):
        """The send of {kind, ring, 0, R, G, B} with free bytes in the buffer -> the frames that went in."""
        if free is not None:
            self.free = free
        self.m.write(MSG, bytes([kind, ring, 0, *rgb, 0, 0]))
        return self.run(SEND, MSG)

    def tick(self, free=None):
        if free is not None:
            self.free = free
        return self.run(self.addr('lr_tick'), 0x28610000, 0x28620000)

    def run(self, fn, *args):
        self.frame = b''
        self.m.call(fn, *args)
        frame, self.frame = self.frame, b''
        return frame[2:] if frame else None   # the message, after the frame's length and checksum bytes

    def pend(self):
        return list(self.m.read(self.addr('lr_pend'), 3))


@pytest.fixture
def link(m4emu):
    return Link(m4emu)


def test_every_hx_stomp_build_has_it():
    assert lr.STOMP_ONLY and not getattr(lr, 'XL_PORTED', False)
    assert features.name(lr) in [features.name(m) for m in features.load() if getattr(m, 'FLAG', None) is None]


def test_the_sends_three_calls_go_to_the_module(m4emu):
    e0, va = built()
    code, sym = m4emu.assemble(lr.MODULE, MODS, IDS, inc=lr.resend_inc())
    read = reader(e0)
    for site, handler in ((lr.FREE_CALL, 'lr_free'), (lr.FIT_UNLOCK, 'lr_fit'), (lr.DROP_UNLOCK, 'lr_drop')):
        assert read(site, 4) == pm.bl(site, va + sym[handler])
    stock, built_send = reader(stock_e0())(SEND, SEND_END - SEND), read(SEND, SEND_END - SEND)
    changed = [SEND + i for i in range(len(stock)) if stock[i] != built_send[i]]
    assert {a & ~3 for a in changed} <= {lr.FREE_CALL, lr.FIT_UNLOCK, lr.DROP_UNLOCK}, 'the rest of the send is stock'


def test_a_colour_that_fits_is_sent_once(link):
    assert link.send(1, (10, 20, 30)) == bytes([0, 1, 0, 10, 20, 30])
    assert link.pend() == [0, 0, 0]
    assert link.tick() is None


def test_a_dropped_colour_is_sent_again_when_there_is_room(link):
    assert link.send(1, (10, 20, 30), free=7) is None
    assert link.pend() == [0, 1, 0]
    assert link.tick(free=15) is None, 'a resend waits for room for itself and one more message'
    assert link.tick(free=80) == bytes([0, 1, 0, 10, 20, 30])
    assert link.pend() == [0, 0, 0]
    assert link.tick() is None


def test_a_newer_colour_that_fits_cancels_the_resend(link):
    link.send(1, (10, 20, 30), free=7)
    assert link.send(1, (0, 0, 0), free=80) == bytes([0, 1, 0, 0, 0, 0])
    assert link.tick() is None


def test_the_last_dropped_colour_is_the_one_sent_again(link):
    link.send(1, (10, 20, 30), free=7)
    link.send(1, (40, 50, 60), free=7)
    assert link.tick(free=80) == bytes([0, 1, 0, 40, 50, 60])


def test_each_ring_keeps_its_own_and_a_tick_sends_one(link):
    link.send(0, (1, 2, 3), free=7)
    link.send(2, (4, 5, 6), free=7)
    assert link.pend() == [1, 0, 1]
    assert link.tick(free=80) == bytes([0, 0, 0, 1, 2, 3])
    assert link.tick() == bytes([0, 2, 0, 4, 5, 6])
    assert link.pend() == [0, 0, 0]


def test_a_dropped_resend_keeps_its_mark(link):
    link.send(1, (10, 20, 30), free=7)
    link.free_of = lambda m: 7 if m.reg('r5') == link.addr('lr_buf') else 80
    assert link.tick() is None
    assert link.pend() == [0, 1, 0]
    link.free_of = None
    assert link.tick(free=80) == bytes([0, 1, 0, 10, 20, 30])


def test_a_resend_gone_stale_reads_no_room(link):
    """lr_free in the send of lr_buf: when the ring's count moved after lr_tick copied it, no free bytes, so it drops."""
    link.send(1, (10, 20, 30), free=7)
    buf, gen, sent = link.addr('lr_buf'), link.addr('lr_gen'), link.addr('lr_sent')
    link.m.write(buf, bytes([0, 1, 0, 10, 20, 30]))
    link.m.u8(sent, link.m.read(gen + 1, 1)[0])
    link.free = 80
    assert link.m.call(link.addr('lr_free'), lr.TX_BUF, regs={'r5': buf}) == 80
    link.m.u8(sent, link.m.read(gen + 1, 1)[0] - 1)
    assert link.m.call(link.addr('lr_free'), lr.TX_BUF, regs={'r5': buf}) == 0
    assert link.m.call(link.addr('lr_free'), lr.TX_BUF, regs={'r5': MSG}) == 80, 'any other message reads the buffer as it is'


@pytest.mark.parametrize('kind, ring', [(0, 3), (1, 0)])
def test_other_messages_are_left_alone(link, kind, ring):
    """Ring 3 and the controller's other messages (kind 1) are dropped as stock drops them: nothing keeps or resends them."""
    rgb = (10, 20, 30) if kind == 0 else (0, 0, 0)
    link.m.write(MSG, bytes([kind, ring if kind == 0 else 0, 0, *rgb, 0, 0]))
    link.free = 1
    link.run(SEND, MSG)
    assert link.pend() == [0, 0, 0]
    assert link.tick(free=80) is None


def test_the_tick_is_chained_after_the_footswitch_tick(monkeypatch):
    seen, modules = {}, {}
    real_finish, real_module = pm.Patch.finish_chains, pm.Patch.module

    def finish(self):
        seen.update({site: (c[0], c[1], list(c[2]), list(c[3])) for site, c in self.chains.items()})
        return real_finish(self)

    def module(self, path, inc=None):
        modules[path] = real_module(self, path, inc)
        return modules[path]
    monkeypatch.setattr(pm.Patch, 'finish_chains', finish)
    monkeypatch.setattr(pm.Patch, 'module', module)
    menu_entry0(stock_e0(), None, {})
    kind, original, before, after = seen[lr.TICK_LIT]
    assert (kind, original, before) == ('ptr', lr.TICK, []) and modules[lr.MODULE]['lr_tick'] in after


def test_the_called_functions_and_the_buffer_have_their_stock_bytes():
    read = reader(stock_e0())
    for _, va, stock, _ in lr.CALLED:
        assert read(va, len(bytes.fromhex(stock))) == bytes.fromhex(stock)
    assert int.from_bytes(read(lr.TX_BUF_LIT, 4), 'little') == lr.TX_BUF
    for site, fn in ((lr.FREE_CALL, FREE), (lr.FIT_UNLOCK, UNLOCK), (lr.DROP_UNLOCK, UNLOCK)):
        assert read(site, 4) == pm.bl(site, fn)

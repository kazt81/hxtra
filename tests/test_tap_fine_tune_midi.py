"""MIDI CC 53 standing in for a TAP FS5 while Tap Fine Tune runs, against the physical FS5. In unicorn: the every-feature Entry 0
booted to Home (test_fs_xl_ids's Unit); CC 53 through the stock work item 0x28d9ae88 and key post 0x28db90ec, the built post
0x28db8830 and its chain, the stock footswitch handler, tap core and the tempo panel's key listener and tick. Only the UI task's
handling of the panel requests (bits 0x10 and 0x20 of 0x2812d27c) is modelled (Rig.ui)."""
import struct

import pytest

import setting_ids
from test_fs_xl_ids import MODS, RECORD, RECORDS, Unit, every_feature

pytestmark = pytest.mark.firmware

SCREEN, PANEL, REQUESTS = 0x28128260, 0x28128258, 0x2812d27c
TEMPO_OBJ, TEMPO_FN = 0x2812d03c, 0x28dcc8d0          # the tempo panel, its show/hide (r0 0, r1 show, r2 the panel)
FS_FUNCTIONS = 0x28128a74
CC_WORK, KEY_POST = 0x28d9ae88, 0x28db90ec             # the CC 49..53 work item; (code, down) -> PRESS / RELEASE, CLICK
RING, RING_WRITE = 0x281ccab0, 0x281ccaf1
POST, WALK_CALL = 0x28db8830, 0x28db8852
TAP_CORE, TEMPO_KEYS, FS_HANDLER = 0x28d9bfa8, 0x28d912cc, 0x28dd1978
RESET = 0x28e20328
UI_QUEUE, UI_WAKE = 0x28124208, 0x28128264          # the UI task's message list {next, prev} and the requests' wake-up node
GET_VALUE = 0x28e1f844
EVENT, OUT = 0x28f40000, 0x28f45000
FS5 = 16
SNAPSHOT, STOMP = 3, 0                              # Footswitch Mode (setting 0x15)
FOUR_S = 3                                          # Tempo FineTune 4 s
NAMES = {1: 'PRESS', 2: 'RELEASE', 3: 'CLICK', 5: 'HOLD', 0: 'type 0'}
# the tempo panel's paints and their veneers (display only): stubbed; the node registration before them runs
PAINTS = (0x28e24970, 0x28dc5660, 0x28dc6688, 0x28dc6064, 0x28dc5ee8, 0x28dc6598, 0x28dc6658, 0x28dc6028, 0x28dc5a6c, 0x28dc5a48,
          0x28dc5f94, 0x28dc5f3c, 0x28dc5f20, 0x28dc5efc, 0x28dc63d0, 0x28dc6454, 0x28dc6568, 0x28d91248, 0x28e24ae8, 0x28db8508,
          0x28d911a8)


@pytest.fixture(scope='module')
def image():
    return every_feature(MODS)


class Rig:
    def __init__(self, m4emu, image, mode, ui_first=True):
        self.u = u = Unit(m4emu, image)
        u.boot()
        assert u.failure is None, u.report()
        self.m = m = u.m
        self.ft = image[1]['src/m4/tap_fine_tune.s']
        self.ui_first = ui_first
        self.log, self.taps, self.now = [], 0, 'set-up'
        assert u.call('reset', RESET) < 0x80000000
        for fn in PAINTS:
            m.stub(fn, lambda m: m.reg('r0', 0))
        self.record(111, FOUR_S << 12)                   # Tempo FineTune: container 111 bits 12..15
        self.record(0x15, mode)
        m.u8(FS_FUNCTIONS + 2 * 4, 1)                    # FS5 TAP
        m.u8(FS_FUNCTIONS + 2 * 3, 9)                    # FS4 not TAP
        m.u8(SCREEN, 0)
        m.u8(PANEL, 1)
        self.empty_ui_queue()
        uc, const = m.uc, m4emu.unicorn
        uc.hook_add(const.UC_HOOK_CODE, self._walk, begin=WALK_CALL, end=WALK_CALL)
        uc.hook_add(const.UC_HOOK_CODE, self._tap, begin=TAP_CORE, end=TAP_CORE)
        uc.hook_add(const.UC_HOOK_CODE, self._quit, begin=self.ft['ft_quit'], end=self.ft['ft_quit'])
        assert self.value(setting_ids.by_name()['tap_fine_tune.timeout']) == FOUR_S
        assert self.value(0x15) == mode

    def record(self, pid, value):
        self.m.write(RECORDS + RECORD * pid + 8, struct.pack('<BxxxI', 2, value))

    def value(self, pid):
        assert self.m.call(GET_VALUE, pid, OUT) == 0, f'setting {pid:#x}'
        return self.m.u32(OUT + 4)

    def _walk(self, uc, addr, size, _):
        ev = self.m.read(self.m.reg('r0'), 8)
        if ev[0] == 1:
            cb = self.m.reg('r3') & ~1
            who = {TEMPO_KEYS: 'tempo panel', FS_HANDLER: 'footswitch handler'}.get(cb, hex(cb))
            self.log.append((self.now, who, NAMES.get(ev[4], ev[4])))

    def _tap(self, uc, addr, size, _):
        self.taps += 1
        self.log.append((self.now, 'tap'))

    def _quit(self, uc, addr, size, _):
        self.log.append((self.now, 'ft_quit'))

    def state(self):
        """Fine Tune's mode, the shown panel and whether the tempo panel listens for keys."""
        return self.m.read(self.ft['ft_data'], 1)[0], self.m.read(PANEL, 1)[0], TEMPO_OBJ + 8 in self.u.members(1)

    def tempo_panel_saw(self):
        return [e for e in self.log if e[1] == 'tempo panel' and e[2] in ('RELEASE', 'CLICK')]

    def empty_ui_queue(self):
        self.m.write(UI_QUEUE, struct.pack('<2I', UI_QUEUE, UI_QUEUE))
        self.m.write(UI_WAKE, struct.pack('<2I', 0, 0))

    def ui(self):
        """The UI task's handling of the panel requests: 0x20 puts back the panel under the tempo panel when it shows, 0x10 shows
        the tempo panel over the Play view's labels; each through the panel's own show/hide 0x28dcc8d0."""
        m = self.m
        if m.u32(UI_QUEUE) == UI_WAKE:
            self.empty_ui_queue()
        req = m.u32(REQUESTS)
        if req & 0x20:
            m.u32(REQUESTS, m.u32(REQUESTS) & ~0x20)
            if m.read(PANEL, 1)[0] == 11:
                self.u.call('tempo panel hidden', TEMPO_FN, 0, 0, TEMPO_OBJ)
                m.u8(PANEL, 1)
        if req & 0x10:
            m.u32(REQUESTS, m.u32(REQUESTS) & ~0x10)
            if m.read(PANEL, 1)[0] == 1:
                self.u.call('tempo panel shown', TEMPO_FN, 0, 1, TEMPO_OBJ)
                m.u8(PANEL, 11)

    def tick(self, n=1):
        for _ in range(n):
            if self.ui_first:
                self.ui()
            self.now = 'tick'
            self.m.write(EVENT, bytes([3, 0, 0, 0, 0, 0, 0, 0]))
            self.u.call('a tick', POST, EVENT)
            assert self.u.failure is None, self.u.report()
            if not self.ui_first:
                self.ui()

    def cc(self, code, value, label):
        """A MIDI CC 49..53 message as the MIDI task's producer 0x28d9b22e queues it, then the UI's work item 0x28d9ae88."""
        m = self.m
        w = m.read(RING_WRITE, 1)[0]
        m.write(RING + 2 * w, bytes([code, value]))
        m.u8(RING_WRITE, (w + 1) & 0x1f)
        self.now = label
        self.u.call('the CC work item', CC_WORK)
        assert self.u.failure is None, self.u.report()

    def key(self, code, down, label):
        """A physical footswitch: the stock key post 0x28db90ec(code, down), the stand-in byte clear."""
        self.now = label
        self.u.call('a key', KEY_POST, code, int(down))
        assert self.u.failure is None, self.u.report()


@pytest.fixture
def rig(m4emu, image, monkeypatch):
    monkeypatch.setattr(m4emu, 'STEPS', 20_000_000)
    return lambda mode, ui_first=True: Rig(m4emu, image, mode, ui_first)


@pytest.mark.parametrize('mode', (SNAPSHOT, STOMP), ids=('snapshot', 'stomp'))
def test_physical_fs5_taps_keep_fine_tune(rig, mode):
    r = rig(mode)
    r.tick(3)
    for n in range(1, 4):
        r.key(FS5, True, f'FS5 {n} down')
        r.tick(12)
        r.key(FS5, False, f'FS5 {n} up')
        r.tick(28)
        assert r.state() == (2, 11, True), (n, r.log)
    assert r.taps == 3
    assert r.tempo_panel_saw() == []


@pytest.mark.parametrize('ui_first', (True, False), ids=('requests-before-tick', 'requests-after-tick'))
@pytest.mark.parametrize('mode', (SNAPSHOT, STOMP), ids=('snapshot', 'stomp'))
def test_cc_53_taps_keep_fine_tune(rig, mode, ui_first):
    """Every second CC 53 ended it while CC 52 and 53 went to stock whole: its release closed the tempo panel."""
    r = rig(mode, ui_first)
    r.tick(3)
    states = []
    for n in range(1, 4):
        r.cc(FS5, 127, f'CC 53 {n}')
        r.tick(40)
        states.append(r.state())
    assert r.taps == 3, r.log
    assert states == [(2, 11, True)] * 3, r.log
    assert r.tempo_panel_saw() == []

"""Overload Guard's DSP side: src/sharc/overload_guard.asm in ssim on the stock wait it calls, and tools/patch_overload.py on the stock
image; its M4 side's hooks in a build (src/m4/overload_guard.s itself: tests/test_overload_notice.py)."""
from types import SimpleNamespace as N

import pytest

import block3
import l6ia
import patch_overload as po
import sasm
import ssim
import visa_dis
from features import overload_guard as og
import patch_menu as pm
from firmware import menu_entry0, stock, stock_e0

pytestmark = pytest.mark.firmware

DM_AT, PM_AT = 0xe7000, 0xe5000
EMU, MODE1 = sasm.UREG_CODE['EMUCLK'], sasm.UREG_CODE['MODE1']
I6, I7, M5, M6, M7, M13, M14 = 0x16, 0x17, 0x25, 0x26, 0x27, 0x2d, 0x2e
IRPTEN = 0x1000
SEM, READY, WORKER_Q = 0xc5b3c, 0xc75ed, 0xc4d18
FRAME0, FRAME_STEP = 0xc4cc5, 0xc4cc7
F0, STEP = 0xc3eb6, 0x100
TAG = po.TAG << 16
RUN, SLEEP = 0xd0001, 0x8ebf0           # the audio task's code after its wait; the RTOS's reschedule
KEEP = (3, 5, 6, 7, 9, 10, 11, 13, 14, 15, 0x10, 0x11, 0x12, 0x13, 0x15, 0x18, 0x19)


class Clock(ssim.Sim):
    """EMUCLK one cycle an instruction; overload_guard.asm's own writes logged with MODE1 as they were."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.log = []

    def step(self):
        r = super().step()
        self.u[EMU] = (self.u[EMU] + 1) & 0xFFFFFFFF
        return r

    def wr(self, a, v):
        if PM_AT <= self.pc < PM_AT + 0x100:
            self.log.append((a, v, self.u[MODE1]))
        super().wr(a, v)


def entry2(l6):
    e = l6ia.parse(l6)[2]
    return l6[e['payload_off']:e['payload_off'] + e['payload_len']]


@pytest.fixture(scope='module')
def image():
    return visa_dis.parse_entry2(entry2(stock()))


def wait(image, bucket, third=True, worker_busy=False, frame0=F0, lengths=(10, 10)):
    """(sim, symbols) after ay_wait called with the semaphore's count at 1: stopped where the audio task runs, or sleeps."""
    secs, syms = po.assembled(DM_AT, PM_AT)
    s = Clock(hle={RUN: lambda c: False, SLEEP: lambda c: False})
    s.load(secs)
    for lo, hi in ((0x8eaf4, 0x8eb15), (0x8eb67, 0x8eb7e), (0x8ecd0, 0x8ecd8)):
        s.load([N(kind='pm', addr=lo, words=[image.pm[a] for a in range(lo, hi)])])
    for k in KEEP:
        s.u[k] = 0x9000 + k
    s.u[M5], s.u[M6], s.u[M7], s.u[M13], s.u[M14], s.u[MODE1] = 0, 1, 0xFFFFFFFF, 0, 1, IRPTEN
    s.u[EMU] = 2_000_000
    s.wr(syms['AY_L'], 1_850_000)
    s.wr(SEM, 1), s.wr(SEM + 1, 1), s.wr(0xc75ef, 0xc4cf8), s.wr(0xc4cf8, 0x5a)
    s.wr(WORKER_Q, WORKER_Q if worker_busy else 0xc4d06)
    s.wr(READY, 0xc4cfa), s.wr(0xc4cfa, 0xc7660), s.wr(0xc7660, 0xc1002 if third else READY), s.wr(0xc1002, READY)
    s.wr(syms['AY_B'], bucket & 0xFFFFFFFF)
    s.wr(FRAME0, frame0), s.wr(FRAME_STEP, STEP)
    for k, n in enumerate(lengths):
        s.wr(F0 + k * STEP + 1, 0x12340000 | n)
        s.wr(F0 + k * STEP + po.WORD, 0)
    s.u[I7], s.u[I6] = 0xc8000, 0xc8010
    s.wr(0xc8010, 0xc8020)
    s.u[2] = s.u[I6]                    # the audio task's CJUMP: its frame and return
    s.u[I6] = s.u[I7]
    s.wr(s.u[I7], s.u[2])
    s.u[I7] -= 1
    s.wr(s.u[I7], RUN - 1)
    s.u[I7] -= 1
    s.log.clear()
    s.pc = syms['AY_WAIT']
    for _ in range(3000):
        if not s.step():
            return s, syms
    raise AssertionError('ay_wait did not return or sleep')


def signed(v):
    return v - ((v >> 31) << 32)


def test_runs_with_a_full_bucket(image):
    s, syms = wait(image, 1_280_000)
    assert s.pc == RUN
    assert (s.u[I7], s.u[I6], s.u[MODE1]) == (0xc8000, 0xc8010, IRPTEN)
    assert [k for k in KEEP if s.u[k] != 0x9000 + k] == []
    assert s.rd(syms['AY_N']) == 0
    assert not [a for a, _, _ in s.log if F0 <= a < F0 + 2 * STEP]


def test_drops_counts_and_tells_the_m4(image):
    s, syms = wait(image, 5)
    assert s.pc == SLEEP
    assert s.rd(syms['AY_N']) == 1
    assert s.rd(SEM) == 0
    for k in range(2):
        assert s.rd(F0 + k * STEP + po.WORD) == TAG | 1
    frames = [k for k, (a, _, _) in enumerate(s.log) if F0 <= a < F0 + 2 * STEP]
    assert len(frames) == 2 and all(not s.log[k][2] & IRPTEN for k in frames)
    again = [k for k, (a, _, _) in enumerate(s.log) if a == syms['AY_T']]
    assert len(again) == 2 and again[1] > frames[-1] and s.log[again[1]][2] & IRPTEN


def test_no_link_no_write(image):
    s, syms = wait(image, 5, frame0=0)
    assert s.pc == SLEEP
    assert s.rd(syms['AY_N']) == 1
    assert not [a for a, _, _ in s.log if a < 0x100]


def test_long_payload_keeps_its_words(image):
    s, _ = wait(image, 5, lengths=(251, 250))
    assert s.rd(F0 + po.WORD) == 0
    assert s.rd(F0 + STEP + po.WORD) == TAG | 1


def test_nobody_waiting_resets_the_bucket(image):
    s, syms = wait(image, -7, third=False)
    assert s.pc == RUN
    assert signed(s.rd(syms['AY_B'])) == 160_000
    assert s.rd(syms['AY_N']) == 0


def test_worker_time_is_not_credited(image):
    s, syms = wait(image, 5, worker_busy=True)
    assert s.pc == SLEEP
    assert s.rd(syms['AY_N']) == 1


def test_patch_puts_the_code_where_block3_places_it_and_calls_it(monkeypatch):
    monkeypatch.setenv(block3.VAR, '0')
    out = po.patch_dsp(stock(), log=lambda *a: None)
    img = visa_dis.parse_entry2(entry2(out))
    secs, syms = po.assembled(*po.dsp_place())
    assert (img.sw[po.HOOK] << 16 | img.sw[po.HOOK + 1]) == syms['AY_WAIT']
    for sec in secs:
        mem = img.pm if sec.kind == 'pm' else img.dm        # all-zero data loads as a zero fill, which parse_entry2 leaves out
        assert [mem.get(sec.addr + k, 0) for k in range(len(sec.words))] == list(sec.words)
    with pytest.raises(SystemExit, match='patched already'):
        po.patch_dsp(out, log=lambda *a: None)


def test_its_size_is_what_block3_counts():
    assert block3.size(po.FLAG) == po.dsp_size() == (5, 63)


def test_the_notice_goes_before_the_receive_callback_and_the_post(monkeypatch):
    seen, modules = {}, {}
    real_finish, real_module = pm.Patch.finish_chains, pm.Patch.module

    def finish(self):
        seen.update({site: (c[0], c[1], list(c[2]), list(c[4])) for site, c in self.chains.items()})
        return real_finish(self)

    def module(self, path, inc=None):
        modules[path] = real_module(self, path, inc)
        return modules[path]
    monkeypatch.setattr(pm.Patch, 'finish_chains', finish)
    monkeypatch.setattr(pm.Patch, 'module', module)
    menu_entry0(stock_e0(), None, {og.FLAG: '1'})
    m = modules[og.MODULE]
    assert seen[og.RX_CB_LIT] == ('ptr', og.RX_CB, [m['notice_frame']], ['overload_guard'])
    assert seen[og.POST] == ('entry', og.POST_STOCK, [m['notice_post']], ['overload_guard'])

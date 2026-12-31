"""Overload Guard's DSP side: src/sharc/overload_guard.asm in ssim on the stock wait it calls, and tools/patch_overload.py on the stock
image; its M4 side's hooks in a build (src/m4/overload_guard.s itself: tests/test_overload_notice.py)."""
import os
from types import SimpleNamespace as N

import pytest

import block3
import features
import l6ia
import patch_amp as pa
import patch_overload as po
import sasm
import ssim
import visa_dis
from features import overload_guard as og
import patch_menu as pm
from firmware import branch_target, menu_entry0, reader, stock, stock_e0

pytestmark = pytest.mark.firmware

DM_AT, PM_AT = 0xe7000, 0xe5000
EMU, MODE1 = sasm.UREG_CODE['EMUCLK'], sasm.UREG_CODE['MODE1']
I6, I7, M5, M6, M7, M13, M14 = 0x16, 0x17, 0x25, 0x26, 0x27, 0x2d, 0x2e
IRPTEN = 0x1000
SEM, READY, WORKER_Q = 0xc5b3c, 0xc75ed, 0xc4d18
FRAME0, FRAME_STEP = 0xc4cc5, 0xc4cc7
F0, STEP = 0xc3eb6, 0x100
RX_ARG, RX_FREE, LINK = 0xc4cc9, 24, 0xc3c00
TAG = po.TAG << 16
LATCH, FILL = 0x40000, 460_000          # overload_guard.asm's own: the debt from which a block is dropped whatever the count
#                                         says, the cycles of sleep that end the debt (3 blocks and a little);
NET_AT, NET_BITS = 4, 9                 # and the bits of EMUCLK that are 0 at the end of the wait of the one block in 512
#                                         dropped with somebody waiting and nothing held
DEBT = LATCH + FILL
BLOCK, BSERVED = 150_000, 160_000       # a block's cycles (16 samples at 450 MHz), and the bucket's floor once nobody waits
RUN, SLEEP = 0xd0001, 0x8ebf0           # the audio task's code after its wait; the RTOS's reschedule
WAIT = 0x8eaf4                          # the stock wait
KEEP = (3, 5, 6, 7, 9, 10, 11, 13, 14, 15, 0x10, 0x11, 0x12, 0x13, 0x15, 0x18, 0x19)


class Clock(ssim.Sim):
    """EMUCLK one cycle an instruction; overload_guard.asm's own writes logged with MODE1 as they were."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.log, self.own, self.sleep = [], 0, 0

    def step(self):
        self.own += PM_AT <= self.pc < PM_AT + 0x100
        if self.pc == WAIT and self.sleep:      # the stock wait: the cycles the audio task sleeps in it, once
            self.u[EMU], self.sleep = (self.u[EMU] + self.sleep) & 0xFFFFFFFF, 0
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


def wait(image, bucket, third=True, worker_busy=False, frame0=F0, lengths=(10, 10), free=7, most=8, link=LINK,
         busy=BLOCK, slept=0, emu=2_000_000):
    """(sim, symbols) after ay_wait called with the semaphore's count at 1: stopped where the audio task runs, or sleeps.
    free: the link's free receive buffers now; most: the most the guard has seen. By default one holds a message.
    busy: the cycles the audio task was busy before this wait; slept: the cycles it sleeps in it; emu: EMUCLK when it
    begins (the default's wait ends on a cycle that is not the net's)."""
    secs, syms = po.assembled(DM_AT, PM_AT)
    s = Clock(hle={RUN: lambda c: False, SLEEP: lambda c: False})
    s.load(secs)
    for lo, hi in ((0x8eaf4, 0x8eb15), (0x8eb67, 0x8eb7e), (0x8ecd0, 0x8ecd8)):
        s.load([N(kind='pm', addr=lo, words=[image.pm[a] for a in range(lo, hi)])])
    for k in KEEP:
        s.u[k] = 0x9000 + k
    s.u[M5], s.u[M6], s.u[M7], s.u[M13], s.u[M14], s.u[MODE1] = 0, 1, 0xFFFFFFFF, 0, 1, IRPTEN
    s.u[EMU], s.sleep = emu & 0xFFFFFFFF, slept
    s.wr(syms['AY_L'], (emu - busy) & 0xFFFFFFFF)
    s.wr(SEM, 1), s.wr(SEM + 1, 1), s.wr(0xc75ef, 0xc4cf8), s.wr(0xc4cf8, 0x5a)
    s.wr(WORKER_Q, WORKER_Q if worker_busy else 0xc4d06)
    s.wr(READY, 0xc4cfa), s.wr(0xc4cfa, 0xc7660), s.wr(0xc7660, 0xc1002 if third else READY), s.wr(0xc1002, READY)
    s.wr(syms['AY_B'], bucket & 0xFFFFFFFF)
    s.wr(FRAME0, frame0), s.wr(FRAME_STEP, STEP)
    for k, n in enumerate(lengths):
        s.wr(F0 + k * STEP + 1, 0x12340000 | n)
        s.wr(F0 + k * STEP + po.WORD, 0)
    s.wr(RX_ARG, link), s.wr(LINK + RX_FREE, free)
    s.wr(syms['AY_M'], most)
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


def test_all_receive_buffers_free_runs_the_block_and_leaves_no_debt(image):
    s, syms = wait(image, 5, free=8)
    assert s.pc == RUN
    assert (s.u[I7], s.u[I6], s.u[MODE1]) == (0xc8000, 0xc8010, IRPTEN)
    assert [k for k in KEEP if s.u[k] != 0x9000 + k] == []
    assert (s.rd(syms['AY_N']), s.rd(syms['AY_B']), s.rd(syms['AY_M'])) == (0, 0, 8)
    assert not [a for a, _, _ in s.log if F0 <= a < F0 + 2 * STEP]


@pytest.mark.parametrize('free', [7, 1, 0])
def test_a_held_receive_buffer_drops_the_block_and_leaves_the_debt(image, free):
    src = open(po.ASM).read()
    assert f'.equ LATCH,      {LATCH:#x} ' in src and f'.equ FILL,       {FILL} ' in src and 'R0 = -(LATCH + FILL);' in src
    assert f'.equ NET_BITS,   {NET_BITS} ' in src and f'.equ NET_AT,     {NET_AT} ' in src
    s, syms = wait(image, 5, free=free)
    assert s.pc == SLEEP
    assert (s.rd(syms['AY_N']), s.rd(syms['AY_M']), signed(s.rd(syms['AY_B']))) == (1, 8, -DEBT)


def net_block(emu):
    """Whether a wait that ended at EMUCLK emu is the net's: bits NET_AT.. all 0."""
    return emu >> NET_AT & ((1 << NET_BITS) - 1) == 0


def passes(image, bucket, free, n, busy, slept, third=True, dropped=0, emu=2_000_000):
    """What n waits in a row do, the bucket and EMUCLK carried from one to the next: 'D' a block dropped, 'R' one run, and
    the bucket at the end and the waits' ends that were the net's. busy is (after a block that ran, after one dropped) and
    slept (after a block that ran, after the first block dropped in a row, after a later one): a dropped block's wait begins
    at once and sleeps to the next release, which is a whole block away from the second on. dropped: the blocks dropped in a
    row before the first wait."""
    out, nets = '', []
    for k in range(n):
        s, syms = wait(image, bucket, free=free, busy=busy[dropped > 0], slept=slept[min(dropped, 2)], third=third,
                       emu=emu + busy[dropped > 0])
        dropped = dropped + 1 if s.pc == SLEEP else 0
        out += 'D' if dropped else 'R'
        bucket, emu = signed(s.rd(syms['AY_B'])), s.rd(syms['AY_L'])
        nets += [k] * net_block(emu)
    return out, bucket, nets


def after_a_drop(image, slept, free=8, third=True):
    """The wait after a block dropped for the tasks under the audio task, the dropped block's sleep `slept` cycles."""
    return wait(image, -DEBT, free=free, third=third, busy=60, slept=slept)


WHOLE = BLOCK - 100                     # the sleep of a block dropped by a task that had waited for it


def test_somebody_still_waiting_after_a_dropped_block_gets_three_more(image):
    """The work the message asked for, with all receive buffers free again: each whole block of sleep pays 150,000 cycles of
    FILL, so 3 more blocks go after the first, and then the blocks run with the bucket at 0 again."""
    seq, bucket, _ = passes(image, -DEBT, 8, 8, busy=(BLOCK, 60), slept=(0, WHOLE, WHOLE), dropped=1)
    assert seq == 'DDDRRRRR' and bucket == 0


@pytest.mark.parametrize('part, more', [(0.02, 4), (0.5, 3), (0.85, 3)])
def test_a_short_first_sleep_is_made_up_for(image, part, more):
    """The task runs more than a block late, and the first dropped block's sleep was only the rest of a block: 3 whole
    blocks follow, 4 when it was next to nothing."""
    s, syms = after_a_drop(image, int(part * BLOCK))
    assert s.pc == SLEEP and s.rd(syms['AY_N']) == 1 and -DEBT < signed(s.rd(syms['AY_B'])) < -LATCH
    seq, bucket, _ = passes(image, signed(s.rd(syms['AY_B'])), 8, 6, busy=(BLOCK, 60), slept=(0, WHOLE, WHOLE), dropped=2)
    assert seq == 'D' * (more - 1) + 'R' * (7 - more) and bucket == 0


def test_the_debt_ends_when_nobody_waits(image):
    """The work is done: the bucket is put back to its floor, and the next one to wait has that much before a block goes."""
    s, syms = after_a_drop(image, BLOCK // 10, third=False)
    assert s.pc == RUN and signed(s.rd(syms['AY_B'])) == BSERVED and s.rd(syms['AY_N']) == 0


def test_a_held_message_past_latch_is_dropped_without_reading_the_count(image):
    s, syms = wait(image, -DEBT, free=7, most=0, busy=60, slept=BLOCK // 10)
    assert s.pc == SLEEP and (s.rd(syms['AY_N']), s.rd(syms['AY_M'])) == (1, 0)
    assert -DEBT < signed(s.rd(syms['AY_B'])) < -LATCH


def test_messages_held_block_after_block_drop_every_block_until_they_are_taken(image):
    """The link task does not get to its messages in the dropped blocks (work of other tasks under the audio task before it):
    when the sleeps have paid one debt the count puts the next, so every block goes until the count is back at its most;
    before the debt it was one block in about 17, and what waited behind that work waited 17 times as long. Taken, the debt
    that was left is paid as any other: 3 more blocks after its first while somebody still waits, none once nobody does."""
    whole = (0, WHOLE, WHOLE)
    seq, bucket, _ = passes(image, 5, 7, 13, busy=(BLOCK * 103 // 100, 60), slept=whole)
    assert seq == 'D' * 13 and bucket == -DEBT, 'the 13th is the first of a debt: 1, 5, 9, 13'
    seq, _, nets = passes(image, bucket, 8, 20, busy=(BLOCK * 103 // 100, 60), slept=whole, dropped=13)
    assert seq == 'DDD' + 'R' * 17 and not nets
    s, syms = wait(image, bucket, free=8, third=False, busy=60, slept=WHOLE)
    assert s.pc == RUN and signed(s.rd(syms['AY_B'])) == BSERVED


def net_emu(image, slept=0, **kw):
    """An EMUCLK at the start of a wait that ends on one of the net's cycles."""
    s, syms = wait(image, 5, free=8, slept=slept, **kw)
    return 2_000_000 - (s.rd(syms['AY_L']) & ((1 << NET_AT + NET_BITS) - 1))


def test_somebody_waiting_with_nothing_held_gets_one_block_in_512(image):
    """Nothing from the M4, and a task under the audio task ready block after block at 103%: the block whose wait ends with
    EMUCLK's bits 4..12 at 0 is dropped, one in 512 as the waits' ends differ from block to block; the whole block of sleep
    pays its debt, so the next ones run."""
    s, syms = wait(image, 5, free=8, emu=net_emu(image))
    assert net_block(s.rd(syms['AY_L']))
    assert s.pc == SLEEP and (s.rd(syms['AY_N']), signed(s.rd(syms['AY_B']))) == (1, -DEBT)
    for off in (1 << NET_AT, -1, 5 << NET_AT + 3):
        s, syms = wait(image, 5, free=8, emu=net_emu(image) + off)
        assert s.pc == RUN and (s.rd(syms['AY_N']), s.rd(syms['AY_B'])) == (0, 0)
    total = 0
    for busy in (BLOCK * 103 // 100 + 37, BLOCK * 104 // 100 + 5, BLOCK * 109 // 100 + 11):    # each a fixed step of EMUCLK
        seq, _, nets = passes(image, 5, 8, 1024, busy=(busy, 60), slept=(0, WHOLE, WHOLE))
        drops = [k for k, c in enumerate(seq) if c == 'D']
        assert [k for k in drops if k - 1 not in drops] == nets, 'the net\'s blocks, each with the 3 after it, and no other'
        assert len(drops) == 4 * len(nets)
        total += len(nets)
    assert 3 <= total <= 12, 'about one in 512 of 3,072'


def test_the_net_s_block_is_followed_like_a_held_message_s(image):
    """Somebody still waiting after the net's block gets the next ones too, as after a held message; nobody waiting ends it."""
    busy = BLOCK * 109 // 100
    seq, _, _ = passes(image, 5, 8, 7, busy=(busy, 60), slept=(0, BLOCK // 4, WHOLE), emu=net_emu(image, busy=busy) - busy)
    assert seq == 'DDDDRRR'
    s, syms = after_a_drop(image, BLOCK // 4, third=False)
    assert s.pc == RUN


def test_the_net_needs_somebody_waiting_and_an_empty_bucket(image):
    s, syms = wait(image, 5, free=8, third=False, emu=net_emu(image))
    assert s.pc == RUN and s.rd(syms['AY_N']) == 0 and signed(s.rd(syms['AY_B'])) == BSERVED
    s, syms = wait(image, 1_280_000, free=8, emu=net_emu(image))
    assert s.pc == RUN and s.rd(syms['AY_N']) == 0


def test_under_its_share_of_sleep_nothing_is_dropped_whoever_waits(image):
    """At 91% the tasks under the audio task have 9% of each block, more than the 1/16 they are owed: the bucket fills, with
    a message held and somebody waiting all the while, and no pending block is counted."""
    seq, bucket, _ = passes(image, 5, 7, 300, busy=(BLOCK * 91 // 100, 60), slept=(BLOCK * 9 // 100, BLOCK, BLOCK))
    assert seq == 'R' * 300 and bucket == 1_280_000


def test_a_block_that_runs_on_its_bucket_reads_no_count(image):
    s, syms = wait(image, 1_280_000, free=7, most=0)
    assert s.pc == RUN and s.rd(syms['AY_M']) == 0


def test_the_most_free_buffers_seen_is_learned(image):
    s, syms = wait(image, 5, free=8, most=0)                    # first look: nothing known yet, so nothing held
    assert s.pc == RUN and s.rd(syms['AY_M']) == 8
    s, syms = wait(image, 5, free=9, most=8)
    assert s.pc == RUN and s.rd(syms['AY_M']) == 9


def test_no_link_yet_drops_as_before(image):
    s, syms = wait(image, 5, free=8, link=0)
    assert s.pc == SLEEP and s.rd(syms['AY_N']) == 1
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


def test_one_routine_writes_the_word_to_both_frames(image):
    """ay_put takes the word's index in M4: each frame checked and written on its own, with interrupts off."""
    src = po.asm_src(DM_AT, PM_AT)
    assert src.count('CALL ay_put;') == 1 and src.count('DM(M4, I4) = R0;') == 1
    s, _ = wait(image, -500_000, lengths=(po.WORD - 1, po.WORD - 2))
    assert [s.rd(F0 + k * STEP + po.WORD) for k in range(2)] == [0, TAG | 1]
    assert all(not m & IRPTEN for a, _, m in s.log if F0 <= a < F0 + 2 * STEP)


def test_a_block_that_runs_takes_few_instructions(image):
    """overload_guard.asm's own instructions in a block that runs, the bucket full (counted in ssim, not measured on a unit)."""
    assert wait(image, 1_280_000)[0].own == 35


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
    assert block3.size(po.FLAG) == po.dsp_size() == (6, 86)


def chains_of(monkeypatch, build):
    """(the chains, the module and its .inc files) of the guard in build()."""
    seen, modules = {}, {}
    real_finish, real_module = pm.Patch.finish_chains, pm.Patch.module

    def finish(self):
        seen.update({site: (c[0], c[1], list(c[2]), list(c[4])) for site, c in self.chains.items()})
        return real_finish(self)

    def module(self, path, inc=None):
        modules[path] = (real_module(self, path, inc), inc)
        return modules[path][0]
    monkeypatch.setattr(pm.Patch, 'finish_chains', finish)
    monkeypatch.setattr(pm.Patch, 'module', module)
    build()
    return (seen, *modules[og.MODULE])


def test_the_notice_goes_before_the_receive_callback_and_the_post(monkeypatch):
    seen, m, inc = chains_of(monkeypatch, lambda: menu_entry0(stock_e0(), None, {og.FLAG: '1'}))
    assert seen[og.RX_CB_LIT] == ('ptr', og.RX_CB, [m['notice_frame']], ['overload_guard'])
    assert seen[og.POST] == ('entry', og.POST_STOCK, [m['notice_post']], ['overload_guard'])
    assert inc == {'overload_guard.inc': og.guard_inc(og.STOMP)}


def xl_stock():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    return pa.load_l6ia_from_any(path)[0]


def test_the_xl_notice_goes_before_its_receive_callback_and_post(monkeypatch):
    archive = xl_stock()
    seen, m, inc = chains_of(monkeypatch, lambda: pm.menu_entries(lambda n: pa.get_entry_swapped(archive, n), features.load(),
                                                                   {og.FLAG: '1'}, None, layout=pm.XL_MENU))
    assert (og.XL.rx_cb_lit, og.XL.post) == (0x28da90b4, 0x28dbb958)
    assert seen[og.XL.rx_cb_lit] == ('ptr', og.RX_CB, [m['notice_frame']], ['overload_guard'])
    kind, original, before, owners = seen[og.XL.post]                # every XL build's PAGE mode handler after it
    assert (kind, original, before[0], owners) == ('entry', og.POST_STOCK, m['notice_post'], ['overload_guard', 'xl_page_mode'])
    assert inc == {'overload_guard.inc': og.guard_inc(og.XL)}


def test_the_xl_build_has_the_guard():
    archive = xl_stock()
    entries, on = pm.menu_entries(lambda n: pa.get_entry_swapped(archive, n), features.load(), {og.FLAG: '1'}, None,
                                  layout=pm.XL_MENU)
    assert 'overload_guard' in {features.name(f) for f in on} and not hasattr(og, 'STOMP_ONLY') and og.XL_PORTED


@pytest.mark.parametrize('unit', ['stomp', 'xl'])
def test_each_units_stock_is_what_the_module_reads(unit):
    """The stock "DSP Bypass!" / "Analog Bypass!" alert sets the Alert view's text and time on the getter's object and sets the
    request task's bit, as the notice does; the view's tick listener counts +0x128 down; the DSP stream's receive callback and the
    UI events' post are the module's hooks."""
    if unit == 'stomp':
        profile, e0, bypass = og.STOMP, stock_e0(), 0x28d94b4e
        count_down = 0x28dcf764
    else:
        profile, e0, bypass = og.XL, pa.get_entry_swapped(xl_stock(), 0), 0x28d968fe
        count_down = 0x28dd5214
    read = reader(e0)
    u32 = lambda va: int.from_bytes(read(va, 4), 'little')
    for at, stock_bytes, what in og.stock(profile):
        assert read(at, len(stock_bytes)) == stock_bytes, what
    obj_lit = ((bypass + 2 + 4) & ~3) + 4 * read(bypass + 2, 1)[0]          # ldr r0, [pc, #imm8 * 4] after the strings' ldr r1
    assert u32(obj_lit) == profile.alert_obj
    assert branch_target(bypass + 4, read(bypass + 4, 4)) == profile.alert_text
    assert branch_target(bypass + 12, read(bypass + 12, 4)) == profile.alert_time
    requests_lit = ((bypass + 0x14 + 4) & ~3) + 4 * read(bypass + 0x14, 1)[0]        # ldr r2, =requests; ldr; orr; str
    assert u32(requests_lit) == profile.requests and read(bypass + 0x18, 4) == bytes.fromhex('43f4 0023')
    assert read(count_down, 12) == bytes.fromhex('d1f8 2831 1bb1 013b c1f8 2831')   # ldr.w r3, [r1, #0x128]; cbz; subs; str.w
    assert u32(profile.rx_cb_lit) == og.RX_CB and read(profile.post, 4) == og.POST_STOCK


def test_the_dsp_side_is_the_same_on_the_xl():
    """The XL's stock Entry 2 is the HX Stomp's, so patch_overload.py gives it the same bytes."""
    xl = xl_stock()
    assert entry2(xl) == entry2(stock())
    assert entry2(po.patch_dsp(xl, log=lambda *a: None)) == entry2(po.patch_dsp(stock(), log=lambda *a: None))

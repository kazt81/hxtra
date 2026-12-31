"""src/m4/overload_guard.s in unicorn: the count overload_guard.asm sends in frame word 252, when the Alert view comes up, and how
long it stays: 2 s by the SysTick clock, however many ticks arrive meanwhile. Each test runs with the HX Stomp's addresses and
with the HX Stomp XL's (tools/features/overload_guard.py STOMP and XL)."""
from types import SimpleNamespace as N

import pytest

import features
import patch_menu as pm
import setting_ids
from features import overload_guard as og

MODS = features.load()
IDS = setting_ids.by_name()

CODE, FRAME, EVENT, LINK = 0x28e60000, 0x28600000, 0x28610000, 0x281e1030
# Each unit's app-up byte, view byte (and the Alert view's number), request bits, the Alert view's calls and its object
UNITS = {'stomp': N(profile=og.STOMP, layout=pm.STOMP_MENU, app_up=0x28128a6d, view=0x28128260, alert_view=7,
                    requests=0x2812d27c, alert=0x28d960b4, alert_text=0x28dcf7ac, alert_time=0x28dcf7ec,
                    alert_show=0x28d96448, obj=0x28124074),
         'xl': N(profile=og.XL, layout=pm.XL_MENU, app_up=0x28128d65, view=0x28128558, alert_view=6,
                 requests=0x2812e3a4, alert=0x28d98c44, alert_text=0x28dd525c, alert_time=0x28dd529c,
                 alert_show=0x28d9905c, obj=0x281240fc)}
CLOCK = 0x10081008                  # the SysTick count (10 us)
MAGIC = 0xf00dface                  # word 0 as the M4 reads it
TAG, WORD, WINDOW, REARM = 0x0f5a, 252, 50, 10


def swapped(w):
    """A SHARC word as the M4 reads it from a frame."""
    return ((w << 16) | (w >> 16)) & 0xffffffff


@pytest.fixture(params=sorted(UNITS))
def unit(request):
    return UNITS[request.param]


class Notice:
    def __init__(self, m4emu, unit):
        self.u = unit
        self.line1, self.left = unit.obj + 0x78, unit.obj + 0x128     # the alert's line-1 string; its ticks left
        code, self.sym = m4emu.assemble('src/m4/overload_guard.s', MODS, IDS, layout=unit.layout,
                                        inc={'overload_guard.inc': og.guard_inc(unit.profile)})
        self.m = m4emu.M4(code, CODE)
        self.m.map(0x10080000, 0x10000)
        self.m.stub(unit.alert, lambda m: m.reg('r0', unit.obj))
        self.m.stub(unit.alert_text, lambda m: m.u32(self.line1, m.reg('r1')))      # the widget keeps the string's pointer
        self.m.stub(unit.alert_time, lambda m: m.u32(self.left, m.reg('r1') // 10))
        self.m.stub(unit.alert_show)
        self.clock = 0x12345670
        self.m.u32(CLOCK, self.clock)
        self.m.u8(unit.app_up, 1)
        self.m.u8(unit.view, 0)
        self.m.u32(unit.requests, 0)
        self.count = 0

    def frame(self, count, tag=TAG, words=10, magic=MAGIC):
        self.m.u32(FRAME, magic)
        self.m.u32(FRAME + 4, swapped(words))
        self.m.u32(FRAME + 4 * WORD, swapped((tag << 16) | (count & 0xffff)))
        self.m.call(CODE + self.sym['notice_frame'], LINK, FRAME)

    def ticks(self, n, kind=3, us=10000):
        """n events of the kind, us apart; a class-3 tick then counts the alert down, as the stock post's listener does."""
        self.m.u8(EVENT, kind)
        for _ in range(n):
            self.m.call(CODE + self.sym['notice_post'], EVENT)
            if kind == 3 and self.m.u32(self.left):
                self.m.u32(self.left, self.m.u32(self.left) - 1)
            self.clock = (self.clock + us // 10) & 0xffffffff
            self.m.u32(CLOCK, self.clock)

    def window(self, rise):
        """One window whose count rises by rise (the first window only notes its start)."""
        self.count += rise
        self.frame(self.count)
        self.ticks(WINDOW)

    def kept(self):
        return self.m.u32(CODE + self.sym['nt_data'])

    def shown(self):
        return len(self.m.calls(self.u.alert_show))

    def string(self, va):
        s = self.m.read(va, 32)
        return s[:s.index(b'\0')].decode()


@pytest.fixture
def n(m4emu, unit):
    n = Notice(m4emu, unit)
    n.window(0)
    return n


def test_a_frame_with_the_word_keeps_its_count(m4emu, unit):
    n = Notice(m4emu, unit)
    n.frame(0x1234)
    assert n.kept() == 0x11234


@pytest.mark.parametrize('bad', [dict(tag=0x0d5a), dict(words=WORD - 1), dict(magic=0)])
def test_other_frames_are_left(m4emu, unit, bad):
    n = Notice(m4emu, unit)
    n.frame(7)
    n.frame(0x1234, **bad)
    assert n.kept() == 0x10007


def test_an_overloaded_window_shows_the_notice_once(n):
    n.window(5)
    assert n.shown() == 1
    (obj, line1, line2, _), = n.m.calls(n.u.alert_text)
    assert obj == n.u.obj and (n.string(line1), n.string(line2)) == ('DSP Overload!', 'Sound may glitch')
    assert [c[:2] for c in n.m.calls(n.u.alert_time)] == [(n.u.obj, 2000)]
    for _ in range(20):
        n.window(50)
    assert n.shown() == 1


def test_four_blocks_a_window_show_nothing(n):
    for _ in range(5):
        n.window(4)
    assert n.shown() == 0


def test_it_shows_again_after_five_quiet_seconds(n):
    n.window(5)
    for _ in range(REARM - 1):
        n.window(0)
    n.window(5)
    assert n.shown() == 1             # 4.5 s quiet: the quiet run starts again
    for _ in range(REARM):
        n.window(0)
    n.window(9)
    assert n.shown() == 2


def test_nothing_before_the_app_is_up(n):
    n.m.u8(n.u.app_up, 0)
    for _ in range(3):
        n.window(30)
    assert n.shown() == 0
    n.m.u8(n.u.app_up, 1)
    n.window(30)
    assert n.shown() == 1             # still armed


@pytest.mark.parametrize('busy', ['view', 'asked'])
def test_it_waits_while_another_alert_is_up(n, busy):
    if busy == 'view':
        n.m.u8(n.u.view, n.u.alert_view)
    else:
        n.m.u32(n.u.requests, 0x80000)
    n.window(10)
    n.window(10)
    assert n.shown() == 0
    n.m.u8(n.u.view, 0)
    n.m.u32(n.u.requests, 0)
    n.window(10)
    assert n.shown() == 1


def test_the_count_wraps(m4emu, unit):
    n = Notice(m4emu, unit)
    n.count = 0xfffe
    n.window(0)
    n.window(4)                       # 0xfffe -> 0x0002
    assert n.shown() == 0
    n.window(5)
    assert n.shown() == 1


def test_only_the_100_hz_tick_counts(n):
    n.count += 5
    n.frame(n.count)
    n.ticks(WINDOW * 3, kind=1)
    assert n.shown() == 0
    n.ticks(WINDOW)
    assert n.shown() == 1


def test_no_frame_yet_shows_nothing(m4emu, unit):
    n = Notice(m4emu, unit)
    n.ticks(WINDOW * 4)
    assert n.shown() == 0


def up_for(n, burst=0):
    """Ticks (10 ms apart after the first burst ones, which come at once) until the shown notice's count runs out."""
    n.ticks(burst, us=0)
    t = 0
    while n.m.u32(n.left):
        n.ticks(1)
        t += 1
        assert t < 1000
    return t


def show(n):
    n.count += 5
    n.frame(n.count)
    n.ticks(WINDOW - 1)
    n.ticks(1, us=0)
    assert n.shown() == 1


def test_the_notice_stays_two_seconds(n):
    show(n)
    assert 198 <= up_for(n) <= 201


def test_a_burst_of_queued_ticks_does_not_cut_it_short(n):
    """A preset write held the key task: 250 ticks come at once right after the notice. Stock, the count is gone at once."""
    show(n)
    assert 198 <= up_for(n, burst=250) <= 201


def test_another_alert_in_the_view_is_left_to_its_own_time(n):
    show(n)
    n.m.u32(n.line1, 0x28700000)       # another alert's text
    n.m.u32(n.left, 300)
    n.ticks(10)
    assert n.m.u32(n.left) == 290
    assert n.m.u32(CODE + n.sym['nt_data'] + 20) == 0


def test_the_clock_wraps(m4emu, unit):
    n = Notice(m4emu, unit)
    n.clock = 0xffffff00
    n.m.u32(CLOCK, n.clock)
    n.window(0)
    show(n)
    assert 198 <= up_for(n, burst=100) <= 201


def test_the_profiles_name_each_units_addresses(unit):
    p = unit.profile
    assert (p.app_up, p.view, p.alert_view, p.requests) == (unit.app_up, unit.view, unit.alert_view, unit.requests)
    assert (p.alert, p.alert_text, p.alert_time, p.alert_show, p.alert_obj) == (
        unit.alert, unit.alert_text, unit.alert_time, unit.alert_show, unit.obj)

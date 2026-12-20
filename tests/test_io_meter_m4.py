"""src/m4/io_meter.s in unicorn. The frame handler takes a new window (words 219..224: tag and count, input peak, output peak,
the XOR of the others, output's and input's K-weighted sums, each with its halfwords swapped) into a ring and the sums into a
16-window history; the LED task's 1 ms tick turns the ring into bars every 25 ms, rising at
once and falling 30 dB/s, with no peak hold, dark after 250 ms without a window, and asks for a repaint when what the view
showing would draw differs from what was drawn; the paints read the setting, draw the segments into the framebuffer and put back
what they covered. With I/O Number on, the paint also works out the 400 ms loudness and the loudest 100 ms of the last 10 s
into the texts. The tick runs on the LED task's 256 B stack, so it reads no setting and stays shallow."""
import struct

import pytest

import features
import numbox
import patch_menu as pm
import setting_ids
from features import gr, io_meter as io

MODS = features.load()
IDS = setting_ids.by_name()
MODULE, FRAME = 0x28e60000, 0x28e80000
FB = 0x28d1ce98                     # framebuffer 0: 320 columns of 240 pixels, bottom-up
NODES, GRDATA = 0x28f10000, 0x28f20000
GIVE, DRAW = 0x28f30000, 0x28f30100     # stand-ins for numbox.s's entries
REDRAW = 0x28db8508
LIST_A, LIST_B = 0x281f35b8, 0x281f3d2c
HOME, EDIT_A, EDIT_B, OTHER = 0x2812a05c, 0x28128270, 0x281282f8, 0x28128000
OFF, V_HOME, V_EDIT, BOTH = 0, 1, 2, 3
LIVE_N, MAX_N = 1, 2                # I/O Number's values
MS, LASTREQ, SEQ, HEARD, W, R, LVL, WANT, MODE, DRAWN, HELD, VIEW = (
    0, 4, 8, 12, 16, 20, 24, 48, 52, 56, io.HELD, 64)
NMODE, NQ = 68, 88
STACK_TOP = 0x28f00000              # tests/m4emu.py's
# The tick's own frames at most (24 B, then meter's 12), the stock REDRAW's 40 B under it: 64 B, so the LED task's worst stays the
# stock LED send's 120 B (docs/research/features/io-meters.md, Stack)
TICK_STACK = 36
_code = {}


def f2u(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


def rot16(u):
    return ((u << 16) | (u >> 16)) & 0xffffffff


def bars(peak):
    """The segments a peak lights."""
    return sum(f2u(abs(peak)) >= io.threshold(d) for d in io.DB)


class IO:
    def __init__(self, m4emu, mode=BOTH, number=OFF):
        if 'io' not in _code:
            _code['io'] = m4emu.assemble(io.MODULE, MODS, IDS, inc=io.inc({'data': GRDATA}, True, {'numbox_give': GIVE, 'numbox_draw': DRAW}))
        code, self.sym = _code['io']
        self.m = m4emu.M4(code, MODULE)
        self.mode, self.number, self.seq, self.preset, self.exp = mode, number, 0, (0, 2), [0, 0]
        self.m.stub(pm.STOMP_MENU.get, self.get_value)
        self.m.stub(REDRAW)
        self.m.stub(io.CUR_REF, self.cur_ref)
        self.m.stub(GIVE)
        self.m.stub(DRAW)
        self.data(MODE, mode)                   # as the last paint read it
        self.data(NMODE, number)
        self.background = bytes((0x80 | (k * 7) & 0x7f) if k & 1 else (k * 13) & 0xff for k in range(320 * 240 * 2))
        self.m.write(FB, self.background)       # every pixel's high bit set: none is one of the meters' colours
        self.views(HOME)

    def get_value(self, m):
        value = {IDS['io_meter.show']: self.mode, IDS['io_meter.number']: self.number,
                 IDS['exp_display.left']: self.exp[0], IDS['exp_display.right']: self.exp[1]}[m.reg('r0')]
        m.u32(m.reg('r1') + 4, value)
        m.reg('r0', 0)

    def cur_ref(self, m):
        m.u32(m.reg('r0'), self.preset[0])
        m.u32(m.reg('r0') + 4, self.preset[1])

    def views(self, a, b=EDIT_B):
        """List A's first active node shows view a, list B's view b; an inactive node and a node without a paint come first."""
        for k, (head, view) in enumerate(((LIST_A, a), (LIST_B, b))):
            n = NODES + 0x100 * k
            self.m.write(n, struct.pack('<6I', 0, 1, 0, 0x99, 0, n + 0x20))              # inactive
            self.m.write(n + 0x20, struct.pack('<6I', 1, 1, 0, view, 0, 0))
            self.m.u32(head, n)

    def data(self, off, value=None):
        return self.m.u32(MODULE + self.sym['io_data'] + off, value)

    def frame(self, pin, pout, seq=None, tag=io.TAG, bad=False, sums=(0.0, 0.0)):
        """A window: peaks, and sums (input, output) of K-weighted squares."""
        self.seq += 1
        w219 = tag << 24 | (self.seq if seq is None else seq)
        w220, w221, w223, w224 = f2u(abs(pin)), f2u(abs(pout)), f2u(sums[1]), f2u(sums[0])
        w222 = w219 ^ w220 ^ w221 ^ w223 ^ w224 ^ (1 if bad else 0)
        words = [rot16(w) for w in (w219, w220, w221, w222, w223, w224)]
        self.m.write(FRAME, struct.pack('<256I', *([0] * 219 + words + [0] * 31)))
        self.m.reg('r2', 0x2222)
        self.m.reg('r3', 0x3333)
        r0 = self.m.call(MODULE + self.sym['io_frame'], 0x1111, FRAME)
        assert (r0, self.m.reg('r1'), self.m.reg('r2'), self.m.reg('r3')) == (0x1111, FRAME, 0x2222, 0x3333), 'r0..r3 for the stock'

    def tick(self):
        self.m.call(MODULE + self.sym['io_tick'])

    def tick_stack(self):
        """Bytes of stack one tick used, by the words it changed under the stack top."""
        mark = b'\xa5' * 1024
        self.m.write(STACK_TOP - 1024, mark)
        self.tick()
        used = self.m.read(STACK_TOP - 1024, 1024)
        return 1024 - next(k for k in range(0, 1024, 4) if used[k:k + 4] != mark[:4])

    def request(self):
        """Ticks up to the next look at the windows, 25 ms after the last."""
        self.data(MS, self.data(LASTREQ) + io.REQUEST_MS - 1)
        self.tick()

    def redraws(self):
        return [regs[:2] for regs in self.m.calls(REDRAW)]

    def want(self):
        w = self.data(WANT)
        return [w & 0xff, w >> 16 & 0xff]

    def paint(self, view):
        if view == V_HOME:
            self.m.call(MODULE + self.sym['io_home'], FB)
        elif view == V_EDIT:
            self.m.call(MODULE + self.sym['io_edit_top'], FB)
        else:
            self.m.call(MODULE + self.sym['io_edit_params'], FB, view)

    def text(self, side):
        """I/O Number's text: 0 input, 1 output."""
        raw = self.m.read(MODULE + self.sym['ntext'] + 8 * side, 8)
        return raw[:raw.index(0)].decode()

    def box(self, side):
        return MODULE + self.sym['nbox'] + side * numbox.size(*io.NUM_BOX)

    def boxes(self):
        """Since the last clear: ('give', side) and ('draw', side, text) as the paint called numbox.s."""
        out = []
        for at, (r0, r1, r2, r3) in self.m.log:
            if at in (GIVE, DRAW):
                side = [self.box(0), self.box(1)].index(r0)
                assert r1 == FB
                out.append(('give', side) if at == GIVE else ('draw', side, self.m.read(r2, r3).decode()))
                if at == DRAW:
                    assert self.m.read(r2 + r3, 1) == b'\0', 'the text ends at len'
        self.m.log.clear()
        return out

    def px(self, x, y):
        return struct.unpack('<H', self.m.read(FB + 2 * (240 * x + y), 2))[0]

    def screen(self):
        return self.m.read(FB, 320 * 240 * 2)


def drawn(background, view, state, narrow=False):
    """The screen io_meter.s draws over background: state [input's bar, output's] or None for nothing; narrow: Edit's bars
    beside I/O Number."""
    out = bytearray(background)
    if state is None:
        return bytes(out)
    row, h = io.HOME_ROWS if view == V_HOME else io.EDIT_ROWS
    seg_w, pitch, xs = io.NARROW if narrow else (io.SEG_W, io.PITCH, io.X)
    for x0, bar in zip(xs, state):
        for k in range(io.SEGMENTS):
            c = io.rgb565(io.colour(k)) if k < bar else io.rgb565(io.UNLIT)
            for x in range(x0 + pitch * k, x0 + pitch * k + seg_w):
                for y in range(row, row + h):
                    struct.pack_into('<H', out, 2 * (240 * x + y), c)
    return bytes(out)


@pytest.fixture
def u(m4emu):
    return IO(m4emu)


# The frame handler

def test_a_new_window_goes_into_the_ring(u):
    u.frame(0.5, 0.25)
    ring = MODULE + u.sym['ring']
    assert u.data(W) == 1 and (u.m.u32(ring), u.m.u32(ring + 4)) == (f2u(0.5), f2u(0.25))
    assert u.data(SEQ) == io.TAG << 24 | 1


@pytest.mark.parametrize('kw', [dict(bad=True), dict(tag=0x6B), dict(tag=0)], ids=['xor', 'gr-tag', 'no-tag'])
def test_other_words_are_left(u, kw):
    u.frame(0.5, 0.25, **kw)
    assert u.data(W) == 0


def test_a_repeated_window_is_taken_once(u):
    u.frame(0.5, 0.25, seq=7)
    u.frame(0.5, 0.25, seq=7)
    assert u.data(W) == 1
    u.frame(0.5, 0.25, seq=8)
    assert u.data(W) == 2


def test_the_frame_notes_when_it_came(u):
    u.data(MS, 1234)
    u.frame(0.5, 0.25)
    assert u.data(HEARD) == 1234


# The tick: bars, decay, the dark

def test_the_tick_looks_every_25_ms(u):
    u.frame(0.5, 0.25)
    for _ in range(io.REQUEST_MS - 1):
        u.tick()
    assert u.data(R) == 0
    u.tick()
    assert u.data(R) == 1


def test_the_tick_reads_no_setting_and_stays_shallow(u):
    u.mode = OFF
    deepest = 0
    for k in range(80):
        u.frame(1.0 if k % 8 == 0 else 0.01, 0.5)
        u.data(MS, u.data(LASTREQ) + io.REQUEST_MS - 1)
        deepest = max(deepest, u.tick_stack())
        if k % 3 == 0:
            u.data(DRAWN, 0)                    # asks for a repaint again, so the deepest branch runs
    assert u.m.calls(pm.STOMP_MENU.get) == [], 'the setting is read by the paint, on the UI task'
    assert u.data(MODE) == BOTH, 'the tick keeps what the last paint read'
    assert u.redraws(), 'the repaint branch ran'
    assert deepest <= TICK_STACK


def test_the_paint_reads_the_settings(u):
    u.mode, u.number = V_EDIT, MAX_N
    u.paint(V_HOME)
    assert [r[0] for r in u.m.calls(pm.STOMP_MENU.get)] == [IDS['io_meter.show'], IDS['io_meter.number']]
    assert (u.data(MODE), u.data(NMODE)) == (V_EDIT, MAX_N)
    assert u.screen() == u.background, 'Home is not where they show'


@pytest.mark.parametrize('pin, pout', [(10 ** (-19.5 / 20), 1.0), (0.0, 10 ** (-74 / 20)), (1e-6, 0.3)])
def test_bars_are_the_segments_the_peaks_reach(u, pin, pout):
    u.frame(pin, pout)
    u.request()
    assert u.want() == [bars(pin), bars(pout)]
    assert (bars(10 ** (-19.5 / 20)), bars(1.0), bars(10 ** (-74 / 20))) == (12, 16, 1)


def test_the_loudest_window_since_the_last_look(u):
    u.frame(0.1, 0.9)
    u.frame(0.9, 0.1)
    u.frame(0.2, 0.2)
    u.request()
    assert u.want() == [bars(0.9)] * 2


def test_bars_fall_at_30_db_a_second(u):
    u.frame(10 ** (-19.5 / 20), 0.0)
    u.request()
    for n in range(1, 61):
        u.frame(0.0, 0.0)
        u.request()
        lvl = max(0, 12 * 256 - io.DECAY_Q8 * n)
        assert u.want()[0] == (lvl + 255) // 256, n


def test_a_louder_window_lifts_the_bar_at_once(u):
    u.frame(10 ** (-40 / 20), 0.0)
    u.request()
    u.frame(10 ** (-10 / 20), 0.0)
    u.request()
    assert u.want()[0] == bars(10 ** (-10 / 20))


def test_no_window_for_250_ms_darkens_the_meters(u):
    u.frame(0.5, 0.5)
    u.request()
    for n in range(1, io.STALE_MS // io.REQUEST_MS - 1):      # the window came 25 ms before the first look
        u.request()
        assert u.want()[0] > 0, n
    u.request()
    assert u.want() == [0, 0]


# The repaint

def test_a_change_asks_for_a_repaint_and_the_paint_answers_it(u):
    u.frame(0.5, 0.5)
    u.request()
    assert u.redraws() == [(0, 1)]
    u.paint(V_HOME)
    u.frame(0.5, 0.5)
    u.request()
    assert u.redraws() == [(0, 1)], 'drawn as it is: no repaint'


def test_no_repaint_while_footswitch_view_holds(u):
    u.data(HELD, 1)
    u.frame(0.5, 0.5)
    u.request()
    assert u.redraws() == []
    u.paint(V_HOME)
    assert u.data(HELD) == 0, 'the Home paint lets go'


@pytest.mark.parametrize('mode, a, want', [(OFF, HOME, False), (V_EDIT, HOME, False), (V_HOME, HOME, True), (V_HOME, EDIT_A, False),
                                           (V_EDIT, EDIT_A, True), (BOTH, OTHER, False)])
def test_a_repaint_only_where_the_setting_shows_them(m4emu, mode, a, want):
    u = IO(m4emu, mode)
    u.views(a)
    u.frame(0.5, 0.5)
    u.request()
    assert u.redraws() == ([(0, 1)] if want else [])


def test_turning_them_off_takes_them_away_at_the_next_paint(u):
    """Only Global Settings changes the setting, and the way back to Home repaints it."""
    u.frame(0.5, 0.5)
    u.request()
    u.paint(V_HOME)
    u.mode = OFF
    u.paint(V_HOME)
    assert u.screen() == u.background
    u.frame(0.25, 0.25)
    u.request()
    assert u.redraws() == [(0, 1)], 'nothing to draw: no repaint'


# The paint

def test_home_draws_both_meters_between_the_labels_and_the_divider(u):
    u.frame(10 ** (-19.5 / 20), 1.0)
    u.request()
    u.paint(V_HOME)
    assert u.screen() == drawn(u.background, V_HOME, [12, 16])
    assert u.px(io.X[0], io.HOME_ROWS[0]) == io.rgb565(io.GREEN) and u.px(io.X[1] + 15 * io.PITCH, 111) == io.rgb565(io.RED)


def test_no_segment_above_a_falling_bar_is_lit(u):
    """No peak hold: as a bar falls, every segment from it up is unlit, so no dark segment ever sits under a lit one."""
    u.frame(10 ** (-19.5 / 20), 1.0)
    u.request()
    u.paint(V_HOME)
    for n in range(1, 40):
        u.frame(0.0, 0.0)
        u.request()
        u.paint(V_HOME)
        bars_now = u.want()
        assert u.screen() == drawn(u.background, V_HOME, bars_now), n
        for x0, bar in zip(io.X, bars_now):
            lit = [u.px(x0 + k * io.PITCH, io.HOME_ROWS[0]) != io.rgb565(io.UNLIT) for k in range(io.SEGMENTS)]
            assert lit == [k < bar for k in range(io.SEGMENTS)], n


def test_a_falling_bar_and_off_put_back_what_was_there(u):
    for peak in (1.0, 10 ** (-30 / 20)):
        u.frame(peak, peak)
        u.data(LVL, 0)
        u.data(LVL + 4, 0)
        u.request()
        u.paint(V_HOME)
    assert u.screen() == drawn(u.background, V_HOME, [10, 10])
    u.mode = OFF
    u.paint(V_HOME)
    assert u.screen() == u.background


def test_what_a_stock_paint_drew_since_stays_and_is_put_back(u):
    """A pixel the stock paint drew over a segment since: an Off paint keeps it; a paint that draws the segment again saves it, so
    the next Off paint puts it back rather than the older pixel."""
    u.frame(1.0, 1.0)
    u.request()
    u.paint(V_HOME)
    x, y = io.X[0] + 2, io.HOME_ROWS[0] + 1
    at = FB + 2 * (240 * x + y)
    u.m.write(at, struct.pack('<H', 0x8421))
    u.paint(V_HOME)
    assert u.px(x, y) == io.rgb565(io.GREEN)
    u.mode = OFF
    u.paint(V_HOME)
    want = bytearray(u.background)
    want[at - FB: at - FB + 2] = struct.pack('<H', 0x8421)
    assert u.screen() == bytes(want)


def test_an_off_paint_keeps_a_stock_pixel_drawn_over_a_segment(u):
    u.frame(1.0, 1.0)
    u.request()
    u.paint(V_HOME)
    x, y = io.X[1] + 5 * io.PITCH, io.HOME_ROWS[0]
    at = FB + 2 * (240 * x + y)
    u.m.write(at, struct.pack('<H', 0x8001))
    u.mode = OFF
    u.paint(V_HOME)
    want = bytearray(u.background)
    want[at - FB: at - FB + 2] = struct.pack('<H', 0x8001)
    assert u.screen() == bytes(want)


def test_edit_draws_over_the_gr_band(u):
    u.views(EDIT_A)
    u.frame(0.5, 0.05)
    u.request()
    u.paint(V_EDIT)
    want = drawn(u.background, V_EDIT, [bars(0.5), bars(0.05)])
    assert u.screen() == want
    u.paint(EDIT_A)
    assert u.screen() == want, 'the bottom half paints it again the same'


def test_edit_params_paints_only_for_the_edit_view(u):
    u.views(EDIT_A)
    u.frame(0.5, 0.5)
    u.request()
    u.paint(OTHER)
    assert u.screen() == u.background


def test_the_top_half_under_another_view_draws_nothing(u):
    u.views(OTHER)
    u.frame(0.5, 0.5)
    u.request()
    u.paint(V_EDIT)
    assert u.screen() == u.background


def test_a_change_of_view_leaves_the_old_views_pixels(u):
    """The stock paints the whole screen on a change of view: Home's meters are gone, and Edit must not put back their pixels."""
    u.frame(0.5, 0.5)
    u.request()
    u.paint(V_HOME)
    fresh = bytes(b ^ 0x01 if k & 1 == 0 else b for k, b in enumerate(u.background))
    u.m.write(FB, fresh)
    u.views(EDIT_A)
    u.paint(V_EDIT)
    assert u.screen() == drawn(fresh, V_EDIT, [bars(0.5)] * 2)


@pytest.mark.parametrize('shown, layout, yields', [
    (1, 15 << 24, True), (1, 20 << 24, True), (1, 10 << 24, False), (1, 20 << 24 | 1 << 8, False), (0, 20 << 24, False)],
    ids=['middle-L', 'middle-XL', 'middle-M', 'top-XL', 'hidden'])
def test_home_gives_way_to_a_gr_middle_band_over_its_rows(u, shown, layout, yields):
    u.m.u32(GRDATA + gr.SHOWN, shown)
    u.m.u32(GRDATA + gr.LAYOUT, layout)
    u.frame(0.5, 0.5)
    u.request()
    u.paint(V_HOME)
    home = u.screen()
    assert home == (u.background if yields else drawn(u.background, V_HOME, [bars(0.5)] * 2))
    u.views(EDIT_A)
    u.paint(V_EDIT)
    assert u.screen() == drawn(home, V_EDIT, [bars(0.5)] * 2), 'Edit goes by what GR drew there, here nothing'


# I/O Number

def tenths(text):
    return None if text == '--.-' else round(float(text) * 10)


def fmt(t):
    return '--.-' if t is None else f'{t / 10:.1f}'


def windows(u, sums, n=1):
    for _ in range(n):
        u.frame(0.5, 0.5, sums=sums)


def first(u):
    """The first paint: it takes the preset in, so it starts from empty windows and an empty 10 s."""
    assert shown(u) == ('--.-', '--.-')


def shown(u, view=V_HOME):
    u.request()
    u.paint(view)
    return u.text(0), u.text(1)


def test_live_is_the_last_16_windows(m4emu):
    """400 ms: the 16 latest windows' sums, each side's, as BS.1770's momentary loudness."""
    u = IO(m4emu, number=LIVE_N)
    first(u)
    windows(u, (50.0, 5.0), 4)              # older than 16 windows: left out
    for k in range(16):
        windows(u, (1.0 + k, 0.25 * k))
    want = io.loudness(sum(1.0 + k for k in range(16)), sum(0.25 * k for k in range(16)))
    got = shown(u)
    assert [abs(tenths(g) - w) <= 1 for g, w in zip(got, want)] == [True, True]
    assert all(fmt(tenths(g)) == g for g in got), 'one decimal, a minus only below 0'


@pytest.mark.parametrize('total, text', [(0.0, '--.-'), (1e-9, '--.-')])
def test_silence_and_below_minus_70_read_dashes(m4emu, total, text):
    u = IO(m4emu, number=LIVE_N)
    first(u)
    windows(u, (total / 16, total / 16), 16)
    assert shown(u) == (text, text)


@pytest.mark.parametrize('lufs', [-14.2, -0.5, -23.0, 3.0])
def test_the_text(m4emu, lufs):
    """A sum that reads lufs: the M4's log2 is within 0.004 dB, so the text is BS.1770's to the tenth."""
    u = IO(m4emu, number=LIVE_N)
    first(u)
    total = 10 ** ((lufs + 0.691) / 10) * 16 * io.WINDOW / io.SHELF[0] ** 2
    windows(u, (total / 16, total / 16), 16)
    assert shown(u) == (fmt(round(lufs * 10)),) * 2


def test_max_10s_keeps_the_loudest_100_ms_for_10_s(m4emu):
    u = IO(m4emu, number=MAX_N)
    first(u)
    loud, quiet = (4.0, 4.0), (0.01, 0.01)
    windows(u, loud, 16)
    top = shown(u)
    for _ in range(98):                     # 9.8 s more of quiet, a paint each 100 ms
        windows(u, quiet, 4)
        assert shown(u) == top
    for _ in range(6):                      # past 10 s: the loud slot and the three 100 ms that still held loud windows
        windows(u, quiet, 4)
        shown(u)
    assert shown(u) == (fmt(io.loudness(16 * 0.01, 16 * 0.01)[0]),) * 2, 'past 10 s the loud slots are gone'


def test_max_10s_starts_again_on_a_preset_change(m4emu):
    """The paint after the change drops the old preset's last 400 ms too, so none of it reaches the new 10 s."""
    u = IO(m4emu, number=MAX_N)
    first(u)
    windows(u, (4.0, 4.0), 16)
    loud = shown(u)
    u.preset = (0, 3)
    assert shown(u) == ('--.-', '--.-')
    quiet = (fmt(io.loudness(16 * 0.01, 16 * 0.01)[0]),) * 2
    for _ in range(4):                      # a paint each 100 ms, as the tick asks
        windows(u, (0.01, 0.01), 4)
        got = shown(u)
        assert got != loud
    assert got == quiet


def test_live_after_a_gap_leaves_out_the_windows_before_it(m4emu):
    u = IO(m4emu, number=LIVE_N)
    first(u)
    windows(u, (4.0, 4.0), 16)
    shown(u)
    u.data(MS, u.data(HEARD) + io.STALE_MS)
    u.data(LASTREQ, u.data(MS))
    u.paint(V_HOME)
    windows(u, (0.01, 0.01), 4)
    assert shown(u) == (fmt(io.loudness(4 * 0.01, 4 * 0.01)[0]),) * 2, '4 new windows, none from before the gap'


def test_a_window_between_the_two_loads_is_not_stale(m4emu):
    """MS read, then a frame stores HEARD = MS + 1 from the next tick: MS - HEARD is -1, which is not 250 ms or more."""
    u = IO(m4emu, number=LIVE_N)
    first(u)
    windows(u, (4.0, 4.0), 16)
    want = shown(u)
    u.data(HEARD, u.data(MS) + 1)
    u.paint(V_HOME)
    assert (u.text(0), u.text(1)) == want


def test_no_window_for_250_ms_reads_dashes_and_starts_the_max_again(m4emu):
    u = IO(m4emu, number=MAX_N)
    first(u)
    windows(u, (4.0, 4.0), 16)
    shown(u)
    u.data(MS, u.data(HEARD) + io.STALE_MS)
    u.data(LASTREQ, u.data(MS))             # the tick's clock goes on from there
    u.paint(V_HOME)
    assert (u.text(0), u.text(1)) == ('--.-', '--.-')
    windows(u, (0.01, 0.01), 16)
    assert shown(u) == (fmt(io.loudness(16 * 0.01, 16 * 0.01)[0]),) * 2


def test_off_works_nothing_out(u):
    windows(u, (4.0, 4.0), 16)
    u.request()
    u.paint(V_HOME)
    assert u.m.calls(io.CUR_REF) == [] and u.text(0) == ''


def test_the_tick_asks_for_a_repaint_each_100_ms_while_the_number_shows(m4emu):
    u = IO(m4emu, number=LIVE_N)
    u.frame(0.5, 0.5)
    u.request()
    u.paint(V_HOME)
    assert u.data(NQ) == 0
    for _ in range(2):                      # windows 2 and 3: the bars as drawn, the same 100 ms
        u.frame(0.5, 0.5)
        u.request()
    assert u.redraws() == [(0, 1)]
    u.frame(0.5, 0.5)                       # window 4: the next 100 ms
    u.request()
    assert u.redraws() == [(0, 1), (0, 1)]
    u.data(NMODE, OFF)
    for _ in range(8):
        u.frame(0.5, 0.5)
        u.request()
    assert u.redraws() == [(0, 1), (0, 1)], 'Off: only the bars ask'


@pytest.mark.parametrize('number, narrow', [(OFF, False), (LIVE_N, True), (MAX_N, True)])
def test_edit_bars_narrow_only_beside_the_number(m4emu, number, narrow):
    u = IO(m4emu, number=number)
    u.views(EDIT_A)
    u.frame(1.0, 1.0)
    u.request()
    u.paint(V_EDIT)
    assert u.screen() == drawn(u.background, V_EDIT, [16, 16], narrow)


def test_home_bars_stay_wide_beside_the_number(m4emu):
    u = IO(m4emu, number=LIVE_N)
    u.frame(1.0, 1.0)
    u.request()
    u.paint(V_HOME)
    assert u.screen() == drawn(u.background, V_HOME, [16, 16])


def test_turning_the_number_on_redraws_edit_from_its_own_paint(m4emu):
    """Global Settings changes it, and the stock repaints the whole Edit view on the way back: the wide bars' saves are dropped."""
    u = IO(m4emu)
    u.views(EDIT_A)
    u.frame(1.0, 1.0)
    u.request()
    u.paint(V_EDIT)
    u.m.write(FB, u.background)
    u.number = LIVE_N
    u.paint(V_EDIT)
    assert u.screen() == drawn(u.background, V_EDIT, [16, 16], True)


# The number boxes (numbox.s)

def test_the_box_headers_are_numbox_s():
    assert numbox.size(*io.NUM_BOX) % 4 == 0 and io.NUM_TEXT == ((0, 6), (320, 8))


def test_the_numbers_draw_into_their_boxes_on_home(m4emu):
    u = IO(m4emu, number=LIVE_N)
    windows(u, (4.0, 0.5), 16)
    u.request()
    u.m.log.clear()
    u.paint(V_HOME)
    assert u.boxes() == [('give', 0), ('draw', 0, u.text(0)), ('give', 1), ('draw', 1, u.text(1))], 'a new place: given back first'
    for side, x in enumerate(io.NUM_X):
        head = struct.unpack('<11I', u.m.read(u.box(side), 44))
        assert head[1:] == (x, io.NUM_ROWS[0], *io.NUM_BOX, io.NUM_TEXT[side][0], io.NUM_ROWS[0] + io.NUM_BOX[1] - 1,
                            io.NUM_TEXT[side][1], numbox.FONT, numbox.TEXT, 0), 'the off-white text of every number box'
    u.paint(V_HOME)
    assert u.boxes() == [('draw', 0, u.text(0)), ('draw', 1, u.text(1))], 'every paint draws, in place'


def test_edit_moves_the_boxes_onto_the_bars_rows(m4emu):
    u = IO(m4emu, number=LIVE_N)
    windows(u, (4.0, 0.5), 16)
    u.request()
    u.paint(V_HOME)
    u.m.u32(u.box(0), 1)                    # numbox.s marked them drawn
    u.m.u32(u.box(1), 1)
    u.views(EDIT_A)
    u.m.log.clear()
    u.paint(V_EDIT)
    assert u.m.u32(u.box(0)) == 0 and u.m.u32(u.box(1)) == 0, 'a change of view forgets what they covered'
    assert u.boxes() == [('give', 0), ('draw', 0, u.text(0)), ('give', 1), ('draw', 1, u.text(1))]
    assert [u.m.u32(u.box(k) + numbox.FIELDS['ROW']) for k in (0, 1)] == [io.NUM_ROWS[1]] * 2


@pytest.mark.parametrize('number, mode, view', [(OFF, BOTH, V_HOME), (LIVE_N, V_EDIT, V_HOME), (MAX_N, V_HOME, V_EDIT)],
                         ids=['number-off', 'meters-not-on-home', 'meters-not-in-edit'])
def test_the_boxes_are_given_back_where_no_number_shows(m4emu, number, mode, view):
    u = IO(m4emu, mode, number)
    if view == V_EDIT:
        u.views(EDIT_A)
    windows(u, (4.0, 0.5), 16)
    u.request()
    u.m.log.clear()
    u.paint(view)
    assert u.boxes() == [('give', 0), ('give', 1)]


@pytest.mark.parametrize('side', [0, 1], ids=['left-input', 'right-output'])
def test_on_home_a_number_gives_way_to_its_sides_exp_readout(m4emu, side):
    u = IO(m4emu, number=LIVE_N)
    windows(u, (4.0, 0.5), 16)
    u.request()
    u.paint(V_HOME)
    u.boxes()
    u.exp[side] = 1                         # EXP 1 on that side
    u.paint(V_HOME)
    other = 1 - side
    calls = u.boxes()
    assert ('give', side) in calls and not any(c[:2] == ('draw', side) for c in calls)
    assert ('draw', other, u.text(other)) in calls
    u.exp[side] = 0
    u.paint(V_HOME)
    assert ('draw', side, u.text(side)) in u.boxes(), 'back when the readout is off'


def test_the_edit_view_shows_both_numbers_whatever_the_exp_readouts(m4emu):
    u = IO(m4emu, number=LIVE_N)
    u.exp = [1, 2]
    u.views(EDIT_A)
    windows(u, (4.0, 0.5), 16)
    u.request()
    u.paint(V_EDIT)
    assert [c[:2] for c in u.boxes() if c[0] == 'draw'] == [('draw', 0), ('draw', 1)]


# GR Meter's lights and box (gr.s's data + 48, the layout it drew on this screen this paint)

def gr_drew(u, position=0, box=False, size=15):
    u.m.u32(GRDATA + io.GR_DRAWN_AT, 1 << 31 | size << 24 | position << 8 | (0x10 if box else 0) | 5)


@pytest.mark.parametrize('view, position, box, yields', [
    (V_HOME, 0, True, True), (V_HOME, 1, True, True), (V_HOME, 2, True, True), (V_EDIT, 0, True, True), (V_EDIT, 4, True, True),
    (V_EDIT, 0, False, True), (V_EDIT, 1, False, False), (V_EDIT, 3, False, False), (V_HOME, 1, False, False)],
    ids=['home-box-middle', 'home-box-top', 'home-box-left', 'edit-box-middle', 'edit-box-right', 'edit-middle-lights',
         'edit-top-lights', 'edit-bottom-lights', 'home-top-lights'])
def test_the_io_display_gives_way_to_grs_box_and_edits_middle_lights(m4emu, view, position, box, yields):
    u = IO(m4emu, number=LIVE_N)
    if view == V_EDIT:
        u.views(EDIT_A)
    gr_drew(u, position, box)
    windows(u, (4.0, 0.5), 16)
    u.request()
    u.m.log.clear()
    u.paint(view)
    if yields:
        assert u.screen() == u.background and u.boxes() == [('give', 0), ('give', 1)]
    else:
        assert u.screen() == drawn(u.background, view, [bars(0.5)] * 2, narrow=view == V_EDIT)
        assert [c[:2] for c in u.boxes() if c[0] == 'draw'] == [('draw', 0), ('draw', 1)]


@pytest.mark.parametrize('view', [V_HOME, V_EDIT])
@pytest.mark.parametrize('position, side', [(2, 0), (4, 1)], ids=['left-input', 'right-output'])
def test_a_number_gives_way_to_grs_lights_up_its_edge(m4emu, view, position, side):
    u = IO(m4emu, number=LIVE_N)
    if view == V_EDIT:
        u.views(EDIT_A)
    gr_drew(u, position, size=20)
    windows(u, (4.0, 0.5), 16)
    u.request()
    u.m.log.clear()
    u.paint(view)
    calls = u.boxes()
    assert ('give', side) in calls and ('draw', 1 - side, u.text(1 - side)) in calls
    assert u.screen() == drawn(u.background, view, [bars(0.5)] * 2, narrow=view == V_EDIT), 'the bars stay: the lights are x < 20, x >= 300'
    gr_drew(u, 1)
    u.paint(view)
    assert ('draw', side, u.text(side)) in u.boxes(), 'back once GR moves away'

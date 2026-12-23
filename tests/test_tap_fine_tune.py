"""tools/features/tap_fine_tune.py and src/m4/tap_fine_tune.s: a tap's mark, the tick that starts and ends Fine Tune and keeps the
tempo panel up, the footswitch keys it takes (FS1 -1, FS2 +1, held jumps, FS3 out, the guard, TAP footswitches tapping on and their holds left
to the tuner), the
step's arithmetic from the BPM shown, run in unicorn against stubbed firmware; and the firmware and menu it builds."""
import struct

import pytest

import features
import patch_menu as pm
import setting_ids
from features import tap_fine_tune as ft
from firmware import branch_target, built

MODS = features.load()
IDS = setting_ids.by_name()
CODE, EVENT, TC = 0x28e60000, 0x28f40000, 0x28e70000
SCREEN, PANEL, TEMPO_LEFT = 0x28128260, 0x28128258, 0x2812d03c + 0x60
FS_OBJ, FS_FUNCTIONS, LAST_TAP = 0x28128a80, 0x28128a74, 0x281cd078
GET_VALUE, SETTER, SETTER_CTX, MODEL, TAP_PITCH = 0x28e1f844, 0x28e1f8f4, 0x28e007ec, 0x28d92a98, 0x28e0f6a8
EXT_CLOCK, CLOCK, SHOW, HIDE = 0x28d9685c, 0x28da6458, 0x28d964e8, 0x28d96538
SETTING = IDS['tap_fine_tune.timeout']
PRESS, RELEASE, CLICK, HOLD = 1, 2, 3, 5
FS1, FS2, FS3, FS4, FS5 = 12, 13, 14, 15, 16
OFF, S1, S2, S4, FS3_8S = range(5)
NOW = 50_000_000


def bits(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


def value(b):
    return struct.unpack('<f', struct.pack('<I', b))[0]


class Tune:
    def __init__(self, m4emu, setting=S4, bpm=117.3, select=1, tc=0):
        inc = {'tap_fine_tune.inc': f'.equ TC_ACTIVE, {TC | 1:#x}\n'}
        code, self.sym = m4emu.assemble('src/m4/tap_fine_tune.s', MODS, IDS, inc=inc)
        self.m = m4emu.M4(code, CODE)
        self.setting, self.select, self.ext, self.tc = setting, select, 0, tc
        self.bpms = {15: bits(bpm), 16: bits(bpm)}
        self.writes, self.shows, self.hides, self.pitch = [], 0, 0, []
        self.m.stub(GET_VALUE, self._get)
        self.m.stub(SETTER, self._set)
        self.m.stub(SETTER_CTX, lambda m: m.reg('r0', 0x28777000))
        self.m.stub(MODEL, lambda m: m.reg('r0', 0x28777100))
        self.m.stub(TAP_PITCH, lambda m: self.pitch.append(m.reg('r1')))
        self.m.stub(EXT_CLOCK, lambda m: m.reg('r0', self.ext))
        self.m.stub(CLOCK, lambda m: m.reg('r0', NOW))
        self.m.stub(SHOW, self._show)
        self.m.stub(HIDE, self._hide)
        self.m.stub(TC, lambda m: m.reg('r0', self.tc))
        self.m.u8(SCREEN, 0)
        self.m.u8(PANEL, 1)
        for k in range(5):
            self.m.u8(FS_FUNCTIONS + 2 * k, 2)     # Stomp, or Snapshot k: anything but TAP

    def _get(self, m):
        pid, out = m.reg('r0'), m.reg('r1')
        val = {14: self.select, SETTING: self.setting, **self.bpms}.get(pid)
        if val is None:
            m.reg('r0', -3)
            return
        m.u32(out + 4, val)
        m.reg('r0', 0)

    def _set(self, m):
        rec = m.reg('r2')
        assert m.read(rec, 1)[0] == 3 and m.reg('r3') == 3
        self.bpms[m.reg('r1')] = m.u32(rec + 4)
        self.writes.append((m.reg('r1'), round(value(m.u32(rec + 4)), 3)))

    def _show(self, m):
        self.shows += 1

    def _hide(self, m):
        self.hides += 1
        m.u8(PANEL, 1)

    def tap(self, r0=64, r1=0x7f):
        """The tap core's after handler with its caller's r0, r1: MIDI CC 64 (64, the value) by default."""
        self.m.call(CODE + self.sym['tap_fine_tune_tap'], r0, r1, 0, 0)

    def tick(self, n=1):
        for _ in range(n):
            self.m.write(EVENT, bytes([3, 0, 0, 0]) + struct.pack('<I', 0))
            self.m.call(CODE + self.sym['tap_fine_tune_post'], EVENT)

    def key(self, code, kind):
        """The event's type after the handler: 0 when it was taken."""
        self.m.write(EVENT, bytes([1, code, 0, 0]) + struct.pack('<I', kind))
        self.m.call(CODE + self.sym['tap_fine_tune_post'], EVENT)
        return self.m.u32(EVENT + 4)

    def mode(self):
        return self.m.read(CODE + self.sym['ft_data'], 1)[0]

    def stand_in(self, code, kind):
        """An event MIDI CC 49..53 posts: 0x28d9ae88 sets the stand-in byte around 0x28db90ec's post (0x28d9af04, 0x28d9aee0)."""
        self.m.u8(FS_OBJ + 0x6d, 1)
        got = self.key(code, kind)
        self.m.u8(FS_OBJ + 0x6d, 0)
        return got

    def midi(self, code, kinds=(PRESS, RELEASE, CLICK)):
        """A latching switch's message: PRESS, RELEASE and CLICK back to back (0x28d9af2c..0x28d9af38), each run past the stock
        listeners (listen)."""
        return [self.listen(code, kind, self.stand_in(code, kind)) for kind in kinds]

    def listen(self, code, kind, got):
        """The stock listeners on an event that passed (got == kind): the footswitch handler sets and clears the pressed byte and a
        TAP press taps (r0 its function slot); the tempo panel's listener 0x28d912cc closes the panel on a release with a code
        above 14 or out of the mask 0x4e26 (the UI task's put-back modelled at once)."""
        k = code - FS1
        if got == PRESS:
            self.m.u8(FS_OBJ + 0x78 + k, 1)
            if self.m.read(FS_FUNCTIONS + 2 * k, 1)[0] == 1:
                self.tap(FS_FUNCTIONS - 4 + 2 * k, 0)
        elif got == RELEASE:
            self.m.u8(FS_OBJ + 0x78 + k, 0)
            if self.m.read(PANEL, 1)[0] == 11 and (code > 14 or not 0x4e26 >> code & 1):
                self.m.u8(PANEL, 1)
        return got

    def start(self):
        """A tap, the UI task showing the panel, and the tick that sees it."""
        self.tap()
        self.start_ticks()

    def start_ticks(self):
        """After a tap: the tick that asks for the panel, the UI task showing it, and the tick that sees it."""
        self.tick()
        assert self.shows == 1 and self.mode() == 1
        self.m.u8(PANEL, 11)
        self.tick()
        assert self.mode() == 2


def test_a_tap_starts_it_and_the_panel_stays_up(m4emu):
    t = Tune(m4emu)
    t.start()
    t.m.u32(TEMPO_LEFT, 3)
    t.tick()
    assert t.m.u32(TEMPO_LEFT) == 150, 'the panel kept up past its own 1.5 s'


@pytest.mark.parametrize('why', ('off', 'clock', 'edit', 'labels'))
def test_no_start(m4emu, why):
    """Off, an external clock, another screen (Edit), or another bottom panel: a tap starts nothing."""
    t = Tune(m4emu, setting=OFF if why == 'off' else S4)
    t.ext = int(why == 'clock')
    t.m.u8(SCREEN, 1 if why == 'edit' else 0)
    t.m.u8(PANEL, 2 if why == 'labels' else 1)
    t.tap()
    t.tick()
    assert t.shows == 0 and t.mode() == 0
    assert t.key(FS1, PRESS) == PRESS, 'and the footswitches stay stock'


def test_a_tap_with_the_panel_up_takes_it(m4emu):
    t = Tune(m4emu)
    t.m.u8(PANEL, 11)
    t.tap()
    t.tick()
    assert t.shows == 0 and t.mode() == 2


@pytest.mark.parametrize('bpm, key, want', [
    (117.3, FS1, 117.0), (117.3, FS2, 118.0), (117.0, FS1, 116.0), (117.0, FS2, 118.0),
    (99.96, FS2, 101.0), (99.96, FS1, 99.0), (99.94, FS2, 100.0), (99.94, FS1, 99.0),
    (20.0, FS1, 20.0), (20.4, FS1, 20.0), (240.0, FS2, 240.0), (239.9, FS2, 240.0), (40.0, FS1, 39.0)])
def test_a_step_from_the_bpm_shown(m4emu, bpm, key, want):
    """From the BPM to a tenth (99.96 shows 100.0): FS1 to the whole BPM below, FS2 above, within 20..240; the event taken."""
    t = Tune(m4emu, bpm=bpm)
    t.start()
    assert t.key(key, PRESS) == 0
    assert t.writes == [(16, want)]
    assert t.pitch == [1, 0], 'as a tap writes it, for Tap Tempo Pitch'
    assert t.m.u32(LAST_TAP) == NOW - 2_000_000, 'the next tap starts a new measure'


@pytest.mark.parametrize('select, pid', ((0, 16), (1, 16), (2, 15)))
def test_tempo_select_picks_the_bpm(m4emu, select, pid):
    """Global BPM read and written when Tempo Select is Global, else Preset BPM, as the tap does."""
    t = Tune(m4emu, select=select)
    t.bpms[31 - pid] = bits(80.0)               # the other one: not read
    t.start()
    t.key(FS2, PRESS)
    assert t.writes == [(pid, 118.0)]


def test_a_taken_key_stays_taken_to_its_next_press(m4emu):
    """Press, hold, release and click of a taken key all go to no listener, and the touch mark is cleared as a stock press does."""
    t = Tune(m4emu)
    t.start()
    t.m.u8(FS_OBJ + 0x7d + 1, 1)
    assert t.key(FS2, PRESS) == 0
    assert t.m.read(FS_OBJ + 0x7d + 1, 1)[0] == 0
    for kind in (RELEASE, CLICK):
        assert t.key(FS2, kind) == 0
    assert len(t.writes) == 1


def test_held_it_jumps_by_tens(m4emu):
    """117.0, FS1 held: 116 at once, 110 after 0.5 s, 100 after 0.9 s; the release stops it."""
    t = Tune(m4emu, bpm=117.0)
    t.start()
    t.key(FS1, PRESS)
    t.tick(49)
    assert [w for _, w in t.writes] == [116.0]
    t.tick(1)
    assert [w for _, w in t.writes] == [116.0, 110.0]
    t.tick(40)
    assert [w for _, w in t.writes] == [116.0, 110.0, 100.0]
    t.key(FS1, HOLD)
    t.key(FS1, RELEASE)
    t.tick(100)
    assert [w for _, w in t.writes] == [116.0, 110.0, 100.0]


def test_held_up(m4emu):
    t = Tune(m4emu, bpm=117.3)
    t.start()
    t.key(FS2, PRESS)
    t.tick(90)
    assert [w for _, w in t.writes] == [118.0, 120.0, 130.0]


def test_fs3_ends_it(m4emu):
    """FS3 out: its press and what follows it to no listener, the panel put away; the next FS3 is stock again."""
    t = Tune(m4emu)
    t.start()
    assert t.key(FS3, PRESS) == 0 and t.mode() == 0 and t.hides == 1
    assert t.key(FS3, RELEASE) == 0 and t.key(FS3, CLICK) == 0
    assert t.key(FS3, PRESS) == PRESS and t.key(FS1, PRESS) == PRESS
    assert t.writes == []


def test_the_time_runs_out_and_the_guard_drops_fs3(m4emu):
    """2 s from the last tap or step; then a press of FS3 within 0.4 s is dropped, one after it is stock."""
    t = Tune(m4emu, setting=S2)
    t.start()
    t.tick(150)
    t.key(FS2, PRESS)                           # a step restarts the time
    t.key(FS2, RELEASE)
    t.tick(199)
    assert t.mode() == 2
    t.tick(1)
    assert t.mode() == 0 and t.hides == 1
    t.tick(10)
    assert t.key(FS3, PRESS) == 0, 'within the guard: dropped'
    assert t.key(FS3, RELEASE) == 0
    assert t.key(FS1, PRESS) == PRESS, 'the guard is for FS3 alone'
    t.tick(30)
    assert t.key(FS3, PRESS) == PRESS


def test_a_tap_restarts_the_time(m4emu):
    t = Tune(m4emu, setting=S2)
    t.start()
    t.tick(150)
    t.tap()
    t.tick(150)
    assert t.mode() == 2


@pytest.mark.parametrize('setting, ticks', ((S1, 100), (S2, 200), (S4, 400)))
def test_the_times(m4emu, setting, ticks):
    """1, 2 and 4 s from the tick that sees the panel."""
    t = Tune(m4emu, setting=setting)
    t.start()
    t.tick(ticks - 2)
    assert t.mode() == 2
    t.tick()
    assert t.mode() == 0


def test_fs3_8s_has_no_time_while_fs3_ends_it(m4emu):
    t = Tune(m4emu, setting=FS3_8S)
    t.start()
    t.tick(3000)
    assert t.mode() == 2
    t.key(FS3, PRESS)
    assert t.mode() == 0


def test_fs3_8s_is_8_s_while_fs3_is_tap(m4emu):
    """FS3 as TAP cannot end it, so FS3/8s runs out 8 s from the last tap or step, as a time does."""
    t = Tune(m4emu, setting=FS3_8S)
    t.m.u8(FS_FUNCTIONS + 4, 1)
    t.start()
    t.tick(500)
    t.key(FS2, PRESS)
    t.key(FS2, RELEASE)
    t.tick(799)
    assert t.mode() == 2
    t.tick()
    assert t.mode() == 0 and t.hides == 1


def test_fs3_8s_turns_to_8_s_when_fs3_becomes_tap(m4emu):
    """FS3 made TAP while it is on (MIDI CC 71 to Stomp mode): 8 s from the next tick, not on for good."""
    t = Tune(m4emu, setting=FS3_8S)
    t.start()
    t.tick(1000)
    t.m.u8(FS_FUNCTIONS + 4, 1)
    t.tick(799)
    assert t.mode() == 2
    t.tick()
    assert t.mode() == 0


def test_fs3_as_tap_keeps_tapping_and_its_hold_opens_the_tuner(m4emu):
    """Stomp and Scroll: FS3 is TAP. Its press, release and click go on to stock (it taps), and so do its hold and the release
    after it: the tuner opens, and the tick that sees it ends Fine Tune."""
    t = Tune(m4emu)
    t.m.u8(FS_FUNCTIONS + 4, 1)
    t.start()
    assert t.key(FS3, PRESS) == PRESS and t.key(FS3, RELEASE) == RELEASE and t.key(FS3, CLICK) == CLICK
    assert t.mode() == 2
    assert t.key(FS3, PRESS) == PRESS
    assert t.key(FS3, HOLD) == HOLD and t.mode() == 2 and t.hides == 0
    assert t.key(FS3, RELEASE) == RELEASE
    t.m.u8(SCREEN, 5)
    t.tick()
    assert t.mode() == 0


def test_fs4_as_tap_hold_opens_the_tuner(m4emu):
    """FS4 as TAP pressed while it is on: a short press's release is taken (above), but a hold is stock's with its release, which
    stock clears the pressed byte on."""
    t = Tune(m4emu)
    t.m.u8(FS_FUNCTIONS + 6, 1)
    t.start()
    assert t.key(FS4, PRESS) == PRESS
    t.m.u8(FS_OBJ + 0x78 + 3, 1)
    assert t.key(FS4, HOLD) == HOLD and t.mode() == 2
    assert t.key(FS4, RELEASE) == RELEASE and t.m.read(FS_OBJ + 0x78 + 3, 1)[0] == 1


def test_fs4_as_tap_keeps_tapping_without_closing_the_panel(m4emu):
    """FS4 as TAP: its press taps; its release (which in stock only clears the pressed byte, and would close the panel) is taken
    and the byte cleared here."""
    t = Tune(m4emu)
    t.m.u8(FS_FUNCTIONS + 6, 1)
    t.start()
    assert t.key(FS4, PRESS) == PRESS
    t.m.u8(FS_OBJ + 0x78 + 3, 1)                # the stock press set it
    assert t.key(FS4, RELEASE) == 0 and t.m.read(FS_OBJ + 0x78 + 3, 1)[0] == 0
    assert t.mode() == 2


def test_fs4_not_tap_stays_stock(m4emu):
    t = Tune(m4emu)
    t.start()
    assert t.key(FS4, PRESS) == PRESS and t.key(FS4, RELEASE) == RELEASE


def test_a_tap_command_footswitch_keeps_tapping(m4emu):
    t = Tune(m4emu, tc=0b001)
    t.start()
    assert t.key(FS1, PRESS) == PRESS and t.key(FS2, PRESS) == 0
    assert [w for _, w in t.writes] == [118.0]


def test_a_press_from_before_stays_stock(m4emu):
    """FS1 pressed before it started: its release and click still go to stock."""
    t = Tune(m4emu)
    assert t.key(FS1, PRESS) == PRESS
    t.start()
    assert t.key(FS1, RELEASE) == RELEASE and t.key(FS1, CLICK) == CLICK
    assert t.writes == []


@pytest.mark.parametrize('code, function', ((FS1, 2), (FS2, 2), (FS3, 2), (FS3, 1)))
def test_a_midi_stand_in_stays_stock(m4emu, code, function):
    """MIDI CC 49..51 stand in for FS1..FS3: press, release and click go to stock, a TAP FS3 too (its release is in the tempo
    panel's mask, so it stays up)."""
    t = Tune(m4emu)
    t.m.u8(FS_FUNCTIONS + 2 * (code - 12), function)
    t.start()
    assert t.midi(code) == [PRESS, RELEASE, CLICK]
    assert t.writes == []


@pytest.mark.parametrize('how', ('screen', 'panel'))
def test_leaving_ends_it(m4emu, how):
    """Another screen (the tuner, the Menu) or the panel closed (a knob, VIEW, another key): off, with no guard."""
    t = Tune(m4emu)
    t.start()
    if how == 'screen':
        t.m.u8(SCREEN, 5)
        assert t.key(FS1, PRESS) == PRESS, 'the tuner closes on any footswitch, as stock'
    else:
        t.m.u8(PANEL, 1)
    t.tick()
    assert t.mode() == 0 and t.hides == 1
    t.m.u8(SCREEN, 0)
    assert t.key(FS3, PRESS) == PRESS


def test_the_panel_never_shown_ends_it(m4emu):
    t = Tune(m4emu)
    t.tap()
    t.tick(52)
    assert t.mode() == 0


def test_a_tap_command_tap_starts_nothing(m4emu):
    """A Tap command's tap reaches the tap core with the Command Center in r0 (tc_fire): its footswitch's release would close the
    panel, so it does not start Fine Tune; the TAP footswitch's (r0 its function slot) does."""
    t = Tune(m4emu)
    t.tap(0x281252b8, 6)
    t.tick()
    assert t.shows == 0 and t.mode() == 0
    t.tap(FS_FUNCTIONS - 4 + 2 * 2, 0)
    t.tick()
    assert t.shows == 1


def test_an_external_clock_that_starts_ends_it(m4emu):
    """A clock that starts while it is on: the next tick ends it (no guard), and a step before that writes nothing."""
    t = Tune(m4emu, setting=FS3_8S)
    t.start()
    t.ext = 1
    assert t.key(FS2, PRESS) == 0 and t.writes == []
    t.key(FS2, RELEASE)
    t.tick()
    assert t.mode() == 0 and t.hides == 1
    assert t.key(FS3, PRESS) == PRESS


def test_a_new_run_clears_the_guard(m4emu):
    """Out of time, then a tap within the guard starts a new run, which FS3 ends: the next FS3 is stock (the guard is only for the
    press just after the time ran out)."""
    t = Tune(m4emu, setting=S2)
    t.start()
    t.tick(200)
    assert t.mode() == 0
    t.tap()
    t.tick()
    t.m.u8(PANEL, 11)
    t.tick()
    assert t.mode() == 2
    assert t.key(FS3, PRESS) == 0 and t.mode() == 0
    t.key(FS3, RELEASE)
    t.tick(5)
    assert t.key(FS3, PRESS) == PRESS


def test_the_guard_leaves_a_tap_fs3(m4emu):
    """FS3 as TAP: a press just after the time ran out taps (and starts it again), it is not dropped."""
    t = Tune(m4emu, setting=S2)
    t.m.u8(FS_FUNCTIONS + 4, 1)
    t.start()
    t.tick(200)
    assert t.mode() == 0
    assert t.key(FS3, PRESS) == PRESS


def test_fs4_tap_that_starts_it_has_its_release_taken(m4emu):
    """The FS4 TAP press that starts it was stock (it was off), but its release would close the panel: the run's start takes it."""
    t = Tune(m4emu)
    t.m.u8(FS_FUNCTIONS + 6, 1)
    assert t.key(FS4, PRESS) == PRESS
    t.m.u8(FS_OBJ + 0x78 + 3, 1)                # the stock press set it, and tapped
    t.tap(FS_FUNCTIONS - 4 + 2 * 3, 0)
    t.tick()
    assert t.key(FS4, RELEASE) == 0 and t.m.read(FS_OBJ + 0x78 + 3, 1)[0] == 0
    t.m.u8(PANEL, 11)
    t.tick()
    assert t.mode() == 2


def test_fs4_tap_that_starts_it_held_opens_the_tuner(m4emu):
    """The FS4 TAP press that starts it, held to the tuner (TAP/Tunr from Play): the hold and the release after it go to stock."""
    t = Tune(m4emu)
    t.m.u8(FS_FUNCTIONS + 6, 1)
    assert t.key(FS4, PRESS) == PRESS
    t.m.u8(FS_OBJ + 0x78 + 3, 1)
    t.tap(FS_FUNCTIONS - 4 + 2 * 3, 0)
    t.start_ticks()
    assert t.key(FS4, HOLD) == HOLD and t.hides == 0
    assert t.key(FS4, RELEASE) == RELEASE and t.m.read(FS_OBJ + 0x78 + 3, 1)[0] == 1
    t.m.u8(SCREEN, 5)
    t.tick()
    assert t.mode() == 0


def test_keys_dropped_by_the_post_stay_stock(m4emu):
    """While the post drops key events (0x281f71f4: boot, the editor's commands): a press is left to stock with all that follows
    it, and a held step waits."""
    t = Tune(m4emu, bpm=117.0)
    t.start()
    t.key(FS1, PRESS)
    t.m.u8(0x281f71f4, 1)
    t.tick(100)
    assert [w for _, w in t.writes] == [116.0]
    assert t.key(FS2, PRESS) == PRESS and t.key(FS2, RELEASE) == RELEASE
    t.m.u8(0x281f71f4, 0)


def test_a_stand_in_press_is_recorded_as_stock(m4emu):
    """A press MIDI CC 49..51 stands in for leaves the key stock up to its next press, even after a taken one."""
    t = Tune(m4emu)
    t.start()
    assert t.key(FS1, PRESS) == 0
    t.key(FS1, RELEASE)
    t.m.u8(FS_OBJ + 0x6d, 1)
    assert t.key(FS1, PRESS) == PRESS
    t.m.u8(FS_OBJ + 0x6d, 0)
    assert t.key(FS1, RELEASE) == RELEASE and t.key(FS1, CLICK) == CLICK


def test_a_press_while_the_panel_is_asked_for(m4emu):
    """A press after the tap but before the UI task shows the panel is taken and steps; its held jumps count once it is shown."""
    t = Tune(m4emu, bpm=117.0)
    t.tap()
    t.tick()
    assert t.key(FS1, PRESS) == 0 and [w for _, w in t.writes] == [116.0]
    t.tick(30)
    t.m.u8(PANEL, 11)
    t.tick(50)
    assert [w for _, w in t.writes] == [116.0, 110.0]


@pytest.mark.parametrize('bpm, key, end', ((21.0, FS1, 20.0), (239.0, FS2, 240.0)))
def test_held_jumps_stop_at_the_ends(m4emu, bpm, key, end):
    t = Tune(m4emu, bpm=bpm)
    t.start()
    t.key(key, PRESS)
    t.tick(200)
    got = [w for _, w in t.writes]
    assert got[-1] == end and all(20.0 <= w <= 240.0 for w in got)


def test_fs1_and_fs2_held_together(m4emu):
    """Both held: each steps at its press and jumps on its own count, FS1's before FS2's in a tick (the last one wins)."""
    t = Tune(m4emu, bpm=117.0)
    t.start()
    t.key(FS1, PRESS)
    t.key(FS2, PRESS)
    t.tick(50)
    assert [w for _, w in t.writes] == [116.0, 117.0, 110.0, 120.0]


def test_setting_and_order():
    assert [s.key for s in ft.SETTINGS] == ['timeout'] and ft.SETTINGS[0].values == (b'Off', b'1 s', b'2 s', b'4 s', b'FS3/8s')
    assert ft.SETTINGS[0].default == 0, 'off by default: the stock tap'
    order = [features.name(m) for m in MODS]
    assert order.index('tap_command') < order.index('tap_fine_tune') < order.index('footswitch_view')
    assert order.index('screen_mirror') < order.index('tap_fine_tune'), 'the mirror logs the events before they are taken'


def page_table(read, cat, site='lookup'):
    """The table a built dispatch cave loads for cat: its movw/movt after the cmp/beq for cat."""
    cave = branch_target(pm.SITES[site][0], read(pm.SITES[site][0], 4))
    code = read(cave, 64)
    at = next(i for i in range(0, 60, 2) if code[i:i + 2] == bytes([cat, 0x28 + pm.SITES[site][1]]))
    target = at + 2 + 4 + 2 * code[at + 2] + 2
    lo, hi = struct.unpack_from('<2I', code, target)
    imm = lambda w: ((w >> 16 & 0xff) | (w >> 28 & 7) << 8 | (w >> 10 & 1) << 11 | (w & 0xf) << 12)
    return imm(lo) | imm(hi) << 16


@pytest.mark.firmware
def test_firmware():
    """The post and the tap core each get a chain with the module's handler; FineTune takes MIDI/Tempo's first empty slot (page 4,
    beside Snapshot CC Send), at every category dispatch, and MIDI/Tempo keeps its four pages."""
    read, on = built({'HX_TAP_FINE_TUNE': '1', 'HX_BPM': '1', 'HX_CC_TAP': '1', 'HX_FOOTSWITCH_VIEW': '1'})
    assert 'tap_fine_tune' in on
    for site in (ft.POST, ft.TAP_CORE):
        assert branch_target(site, read(site, 4)) is not None, f'{site:#x} not hooked'
    stock_ids = (9, 10, 13, 76, 14, 15, 11, 12, 77, 135)
    for site in pm.SITES:
        assert struct.unpack('<12H', read(page_table(read, 4, site), 24)) == stock_ids + (SETTING, pm.EMPTY_SLOT), site
    pages = struct.unpack('<I', read(pm.ARRAYS['pages'][1][0], 4))[0]
    assert struct.unpack('<6I', read(pages, 24))[4] == 4


@pytest.mark.parametrize('code', (FS4, FS5))
def test_midi_cc_52_53_tap_on_as_fs4_fs5(m4emu, code):
    """MIDI CC 52/53 on a TAP FS4/FS5 go the footswitch's way (stock reads the stand-in byte for codes 12..14 only, 0x28dd1a24): the
    press taps, the release and click are taken and the pressed byte cleared, so every message keeps the panel up."""
    t = Tune(m4emu)
    t.m.u8(FS_FUNCTIONS + 2 * (code - FS1), 1)
    t.start()
    for _ in range(3):
        assert t.midi(code) == [PRESS, 0, 0]
        assert t.m.read(FS_OBJ + 0x78 + code - FS1, 1)[0] == 0
        t.tick(3)
        assert t.mode() == 2


@pytest.mark.parametrize('midi', (True, False))
def test_every_tap_of_fs5_keeps_it(m4emu, midi):
    """Only FS5 taps, from off: each tap starts it or keeps it, by MIDI CC 53 as by the footswitch."""
    t = Tune(m4emu)
    t.m.u8(FS_FUNCTIONS + 8, 1)
    modes = []
    for _ in range(5):
        if midi:
            t.midi(FS5)
        else:
            t.listen(FS5, PRESS, t.key(FS5, PRESS))
            t.tick(10)
            t.listen(FS5, RELEASE, t.key(FS5, RELEASE))
            t.key(FS5, CLICK)
        t.tick()
        if t.mode() == 1:
            t.m.u8(PANEL, 11)
            t.tick()
        modes.append(t.mode())
        t.tick(20)
    assert modes == [2] * 5


def test_midi_cc_53_that_starts_it(m4emu):
    """Off: CC 53's three events all go to stock (it taps; the panel is not up for its release to close), and the tick starts it;
    the release came before the tick, so no WAY_TAP is left over."""
    t = Tune(m4emu)
    t.m.u8(FS_FUNCTIONS + 8, 1)
    assert t.midi(FS5) == [PRESS, RELEASE, CLICK]
    t.start_ticks()
    assert t.midi(FS5) == [PRESS, 0, 0] and t.mode() == 2


def test_midi_cc_53_momentary(m4emu):
    """A preset that makes FS5 momentary: 127 posts the PRESS alone and 0 the RELEASE and CLICK later, which are taken; an on-value
    held to a HOLD (0x28db911a..0x28db91dc) is stock's with the release after it, so the tuner opens as from the footswitch."""
    t = Tune(m4emu)
    t.m.u8(FS_FUNCTIONS + 8, 1)
    t.start()
    assert t.midi(FS5, (PRESS,)) == [PRESS]
    t.tick(20)
    assert t.midi(FS5, (RELEASE, CLICK)) == [0, 0] and t.mode() == 2
    assert t.midi(FS5, (PRESS, HOLD, RELEASE)) == [PRESS, HOLD, RELEASE]


def test_midi_cc_53_momentary_press_that_starts_it(m4emu):
    """Momentary, off: the PRESS taps, the run's start finds the pressed byte set and takes the RELEASE that comes later."""
    t = Tune(m4emu)
    t.m.u8(FS_FUNCTIONS + 8, 1)
    assert t.midi(FS5, (PRESS,)) == [PRESS]
    t.start_ticks()
    assert t.midi(FS5, (RELEASE, CLICK)) == [0, 0]
    t.tick(3)
    assert t.mode() == 2


@pytest.mark.parametrize('code', (FS4, FS5))
def test_midi_cc_52_53_not_tap_stay_stock(m4emu, code):
    """FS4/FS5 not TAP: stock, as the footswitch; the release closes the panel, which ends it."""
    t = Tune(m4emu)
    t.start()
    assert t.midi(code) == [PRESS, RELEASE, CLICK]
    t.tick()
    assert t.mode() == 0


def test_midi_cc_53_while_keys_are_dropped(m4emu):
    """The post drops key events (0x281f71f4): a stand-in is left to stock as before, whatever the footswitch."""
    t = Tune(m4emu)
    t.m.u8(FS_FUNCTIONS + 8, 1)
    t.start()
    t.m.u8(0x281f71f4, 1)
    assert [t.stand_in(FS5, kind) for kind in (PRESS, RELEASE, CLICK)] == [PRESS, RELEASE, CLICK]
    t.m.u8(0x281f71f4, 0)

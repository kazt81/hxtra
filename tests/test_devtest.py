"""tools/hx_devtest.py: reading the screen's text as Vision gives it, where the UI is, the footswitch mode, dialling a setting, taps on
the clock, and a run's results and clean-up, against a fake mirror session and a fake OCR."""
import json
import os
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

import hx_devtest as dt
import hx_mirror as hm

# What Vision read on the unit (2026-11-13), as (text, x, y, w, h) in screen pixels
HOME = [('97', 0, 3, 20, 14), ('007', 114, 3, 90, 34), ('BAS:Studio Jazz®', 17, 43, 270, 30), ('TUBEDI SMILEY EQ', 15, 143, 190, 18),
        ('TАP/', 240, 131, 50, 18), ('TUNER', 234, 154, 60, 18)]
EDIT = [('007 BAS:Studio Jaz31/75', 6, 6, 300, 16), ('MXR 10-Band EQ', 42, 127, 200, 20), ('0.0dB', 24, 160, 50, 16),
        ('+0.1dB', 233, 160, 60, 16), ('31.25Hz', 8, 205, 70, 16)]
MENU = [('007', 114, 3, 90, 34), ('BAS:Studio Jazz®', 17, 43, 270, 30), ('Menu', 40, 130, 70, 22), ('Global', 22, 190, 60, 18),
        ('Settings', 118, 215, 80, 18)]


def ocr_reply(lines):
    """lines as (text, x, y, w, h), and its words' (text, x, y, w, h) after them where a test needs them."""
    def box(x, y, w, h):
        return [x / hm.W, y / hm.H, w / hm.W, h / hm.H]
    return json.dumps({'lines': [{'text': t, 'conf': 1, 'box': box(*b[:4]),
                                  'words': [{'text': wt, 'box': box(*wb)} for wt, *wb in b[4:]]} for t, *b in lines]})


class FakeOcr:
    """ocr_mac: answers each picture with the next screen's lines (the last one again and again)."""

    def __init__(self, *screens):
        self.screens, self.asked = list(screens), []
        self.stdin, self.stdout = self, self

    def write(self, path):
        self.asked.append(path.strip())

    def flush(self):
        pass

    def readline(self):
        return ocr_reply(self.screens.pop(0) if len(self.screens) > 1 else self.screens[0]) + '\n'

    def close(self):
        pass


class FakeSession:
    """An hx_mirror.Session: a frame each wait, the controls' requests logged with their times."""

    def __init__(self, img=None, modified=(False,)):
        self.frames, self.last, self.events, self.leds = 0, img if img is not None else np.zeros((hm.H, hm.W, 3), np.uint8), [], []
        self.lock = threading.RLock()
        self.sent, self.selected, self.modified = [], [], list(modified)
        self.ctl = self

    def wait(self, seconds):
        self.frames += 1

    def send_events(self, blob):
        self.sent.append((time.monotonic(), self.lock._is_owned(), bytes(blob)))

    def current(self):
        m = self.modified.pop(0) if len(self.modified) > 1 else self.modified[0]
        return {'setlist': 0, 'preset': 7, 'raw': {'117': m}}

    def select(self, preset, setlist):
        self.selected.append((setlist, preset))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def unit(*screens, **kw):
    return dt.Unit(FakeSession(**kw), FakeOcr(*screens))


def test_text_is_compared_as_vision_reads_it():
    assert dt.norm('TАP/') == 'tap/', 'a Cyrillic A'
    assert dt.norm('BAS:Studio Jazz®') == dt.norm('BAS:Studio Jazz#') == 'bas:studiojazz', 'the edited marker'
    assert dt.named('00: Metronome', 'Metronome') and dt.named('≥ Deluxe Comp', 'Deluxe Comp')
    assert not dt.named('Amp+Cab', 'Amp') and not dt.named('1x12 Mesa', 'Mesa')
    assert dt.named('ull1 Metronome', 'Metronome') and dt.named('ull • Gain', 'Gain'), "Volume/Pan's bars icon"
    assert dt.named('ııl| • Gain', 'Gain'), 'the bars icon read with dotless i'
    assert not dt.named('Preamp', 'Amp') and not dt.named('Pull Gain', 'Gain')


@pytest.mark.parametrize('text, ok', [('0.7 s', True), ('0.7 $', True), ('1.0 s', True), ('0.4s', True), ('0.3 s', False),
                                      ('1.1 s', False), ('0.7', False), ('0.7 ss', False), ('10.7 s', False)])
def test_hold_time_reads_as_its_digits_then_one_glyph_for_the_unit(text, ok):
    """Vision read Hold Time's 0.7 s as 0.7 $ on a unit: the unit's place counts, not its glyph."""
    assert bool(dt.HOLD_TIME_VALUE.fullmatch(dt.norm(text))) == ok


def test_lines_are_in_screen_pixels_and_found_by_text_pattern_and_region():
    u = unit(EDIT)
    ln = u.find('mxr 10-band')
    assert ln.text == 'MXR 10-Band EQ' and ln.box == pytest.approx((42, 127, 200, 20))
    assert u.find(dt.re.compile(r'\d+/75')).x == pytest.approx(6), 'n/75 merged into the title line'
    assert u.find('+0.1dB', (0, 150, 107, 36)) is None and u.find('+0.1dB', (214, 150, 106, 36))


def test_home_is_the_large_preset_number_without_the_menu():
    assert unit(HOME).at_home()
    assert not unit(EDIT).at_home() and not unit(MENU).at_home()


@pytest.mark.parametrize('number', ['007', '007 B', '07B', '07BA', '100 • 07B', '120 • 007 E'])
def test_home_takes_bank_numbers_the_bpm_before_and_the_stomp_bank_letter_after(number):
    assert unit([('97', 0, 3, 20, 14), (number, 114, 3, 120, 34)] + HOME[2:]).at_home()


@pytest.mark.parametrize('line', ['41A New Preset', '1007', 'BAS:Studio Jazz'])
def test_home_is_not_a_large_line_that_only_holds_a_number(line):
    assert not unit([(line, 6, 3, 300, 34)] + HOME[2:]).at_home()


def test_home_takes_the_number_word_when_vision_reads_the_badge_as_a_mark():
    """'•01A [': the badge's letter read as a bracket; the number is a word of its own."""
    line = ('•01A [', 69, 2, 120, 37, ('•01A', 69, 2, 70, 37), ('[', 170, 2, 10, 37))
    assert unit([('99', 0, 3, 20, 23), line] + HOME[2:]).at_home()



def test_home_takes_an_o_beside_the_numbers_digits_as_0():
    """'•O1A': the BPM display's dot and the 0 beside it read as one word, the 0 as the letter O."""
    line = ('•O1A', 69, 0, 70, 37, ('•O1A', 69, 0, 70, 37))
    assert unit([('99', 0, 4, 20, 23), line] + HOME[2:]).at_home()
    assert not unit([('BAS:Studio Jazz', 6, 3, 300, 34)] + HOME[2:]).at_home()


def test_home_takes_the_number_word_with_the_badge_letter_after_the_bpm_and_its_dot():
    """'99 0 39CA' (all-in 1211): the BPM display, its dot read as 0, and the number with the bank badge's letter joined to it."""
    line = ('99 0 39CA', 0, 2, 250, 37, ('99', 0, 4, 20, 23), ('0', 40, 2, 20, 37), ('39CA', 114, 2, 120, 37))
    assert unit([line] + HOME[2:]).at_home()

def test_the_edit_views_title_is_not_home_even_word_by_word():
    title = ('01A FX:Stereo Swirl', 0, 6, 300, 26, ('01A', 0, 6, 40, 26), ('FX:Stereo', 50, 6, 120, 26), ('Swirl', 180, 6, 80, 26))
    assert not unit([title] + HOME[2:]).at_home()


def badge_frame(letter_pixel):
    img = np.zeros((hm.H, hm.W, 3), np.uint8)
    img[5:35, 216:246] = 255
    img[7:33, 218:244] = 0
    img[10 + letter_pixel, 225] = 255
    return img


def test_the_bank_badge_is_its_inside_while_its_white_outline_shows():
    u = unit(HOME)
    a, b = u.pixels((219, 8, 24, 24), badge_frame(0)), dt.bank_badge(u, badge_frame(5))
    assert dt.bank_badge(u, np.zeros((hm.H, hm.W, 3), np.uint8)) is None
    assert (dt.bank_badge(u, badge_frame(0)) == a).all() and (b != a).any()


def test_see_waits_and_fails_with_what_was_on_the_screen():
    u = unit(EDIT, EDIT, HOME)
    assert u.see('tuner').text == 'TUNER'
    with pytest.raises(dt.Fail, match='MXR 10-Band EQ'):
        unit(EDIT).see('tuner', timeout=0)


def test_a_value_is_the_line_above_its_knob_or_read_enlarged():
    u = unit(EDIT)
    assert u.value(1) == '0.0dB' and u.value(3) == '+0.1dB'
    u = unit(EDIT, [('1', 10, 20, 8, 30)])
    assert u.value(2) == '1', 'a lone character: read again enlarged'
    assert u.ocr.asked[-1].endswith('zoom.png')


class Dial(dt.Unit):
    """A setting of values whose knob steps a value a click."""

    def __init__(self, values, at):
        super().__init__(FakeSession(), FakeOcr(HOME))
        self.values, self.at, self.turns = values, at, []

    def value(self, knob):
        return self.values[self.at]

    def turn(self, name, clicks, settle=0):
        self.turns.append(clicks)
        self.at = max(0, min(len(self.values) - 1, self.at + clicks))


def test_dial_turns_toward_the_value_and_returns_the_one_before():
    d = Dial(('Off', 'Steady', 'Breathe', 'Cylon'), 3)
    assert d.dial(2, 'Steady', d.values) == 'Cylon' and d.turns == [-1, -1]
    assert d.dial(2, 'Cylon', d.values) == 'Steady' and d.turns[2:] == [1, 1]
    with pytest.raises(dt.Fail, match='not one of'):
        d.dial(2, 'Off', ('Red', 'Green'))


def test_taps_go_on_the_clock_with_no_frame_between():
    u = unit(HOME)
    dt.taps(u, 'fs3', 600)
    presses = [(t, owned) for t, owned, blob in u.s.sent if blob[4] == 1]
    assert len(presses) == 4 and all(owned for _, owned in presses), 'the session lock held: no frame fetched'
    gaps = np.diff([t for t, _ in presses])
    assert gaps == pytest.approx([0.1] * 3, abs=0.02)
    assert u.s.sent[1][2] == bytes([1, 14, 0, 0, 2, 0, 0, 0, 1, 14, 0, 0, 3, 0, 0, 0])


def test_the_knob_below_a_point_on_the_screen():
    assert [dt.knob_under(x) for x in (0, 106, 107, 213, 214, 319)] == ['knob1', 'knob1', 'knob2', 'knob2', 'knob3', 'knob3']


def test_every_case_has_a_name_and_a_description():
    names = [n for n, _, _ in dt.CASES]
    assert len(names) == len(set(names)) and all(what for _, what, _ in dt.CASES)
    assert {'harness', 'bpm', 'tap_color', 'breathing_line', 'dsp_meter', 'real_names', 'tuner', 'long_press', 'more_snapshots',
            'more_snapshots_c', 'more_snapshots_tap', 'metronome', 'metronome_bypass', 'nam', 'gr', 'global_eq',
            'preset_color', 'cc_snap_lit', 'hold_blink'} <= set(names)


def test_teal_is_the_volume_blocks_ring_lit_or_dim_and_not_white_or_grey():
    assert dt.teal(0xb5ce3c) and dt.teal(0x5d6621), 'the Metronome colours as 0xBBGGRR, lit and dim'
    assert not dt.teal(0xffffff) and not dt.teal(0x808080) and not dt.teal(0x0300ff) and not dt.teal(0)


def test_a_ring_is_waited_for_until_it_is_wanted():
    u = unit(HOME)
    seen = iter([[(0xffffff, 1)] * 3, [(0xffffff, 1)] * 3, [(0xb5ce3c, 1)] * 3])
    u.leds = lambda: next(seen)
    assert dt.ring(u, 1, want=lambda c, mode: dt.teal(c)) == (0xb5ce3c, 1)
    u.leds = lambda: [(0xffffff, 1)] * 3
    assert dt.ring(u, 0, timeout=0, want=lambda c, mode: dt.teal(c)) == (0xffffff, 1), 'the last one when time is up'


# Global Settings > Footswitches: FS1..FS3 Hold on one page (FS1 Hold's value reads VFS1), VFS1..VFS3 Function on a later one
HOLD_PAGE = [('Footswitches', 100, 120, 120, 20), ('VFS1', 30, 160, 40, 16), ('VFS2', 136, 160, 40, 16), ('VFS3', 242, 160, 40, 16),
             ('Function', 15, 200, 80, 16), ('FS1 Hold', 15, 218, 80, 16), ('FS2 Hold', 121, 218, 80, 16)]
FUNCTION_PAGE = [('Footswitches', 100, 120, 120, 20), ('Stomp V1', 20, 160, 70, 16), ('Function', 121, 200, 80, 16),
                 ('VFS1', 30, 218, 40, 16), ('VFS2', 136, 218, 40, 16), ('VFS3', 242, 218, 40, 16)]


def test_a_knob_is_found_by_its_label_not_by_a_value_that_reads_the_same():
    u = unit(HOLD_PAGE, HOLD_PAGE, FUNCTION_PAGE)
    assert dt.label_knob(u, 'FS2 Hold') == 2
    assert dt.label_knob(u, 'VFS1') == 1, 'FS1 Hold\'s value VFS1 is not the label'
    page_right = hm.STOMP['page_right']['press'][1]
    assert [blob[1] for _, _, blob in u.s.sent] == [page_right, page_right], 'one page right: PAGE▶ pressed, then released'
    with pytest.raises(dt.Fail, match='no knob labelled'):
        dt.label_knob(unit(HOLD_PAGE), 'FS9')


# Global Settings > Footswitches with Long Press: VFS3 Function (value Stomp V3) comes before the stock FS3 Function
FS3_PAGE = [('Footswitches', 100, 120, 120, 20), ('Stomp V3', 20, 160, 70, 16), ('TAP/Tunr', 126, 160, 70, 16),
            ('Function', 15, 200, 80, 16), ('VFS3', 30, 218, 40, 16), ('Function', 121, 200, 80, 16), ('FS3', 146, 218, 30, 16)]


def test_fs3_function_is_found_by_its_label_not_by_vfs3_function_before_it():
    assert dt.label_knob(unit(FS3_PAGE), dt.FS3_FUNCTION) == 2
    merged = FS3_PAGE[:3] + [('Function VFS3', 15, 205, 90, 16), ('Function FS3', 121, 205, 90, 16)]
    assert dt.label_knob(unit(merged), dt.FS3_FUNCTION) == 2, 'its two lines read as one'


class Pages(dt.Unit):
    """A Global Settings section's pages, opened on page at: PAGE▶ and PAGE◀ move a page, and stop at the last and the first
    (wrap: go round)."""

    def __init__(self, pages, at, wrap):
        super().__init__(FakeSession(), FakeOcr(HOME))
        self.pages, self.at, self.wrap = pages, at, wrap

    def press(self, name, settle=0):
        at, n = self.at + {'page_right': 1, 'page_left': -1}[name], len(self.pages)
        self.at = at % n if self.wrap else max(0, min(n - 1, at))

    def read(self, img=None):
        return dt.lines_of(json.loads(ocr_reply(self.pages[self.at])))


@pytest.mark.parametrize('wrap', [False, True], ids=['stops', 'wraps'])
@pytest.mark.parametrize('n', [7, 9])
def test_the_first_page_is_found_from_any_page_of_a_section_of_up_to_nine(n, wrap):
    """A search that did not look after its last press missed FS3 Function on page 1 from the later pages of 7."""
    pages = [FS3_PAGE] + [HOLD_PAGE] * (n - 1)
    for at in range(n):
        assert dt.label_knob(Pages(pages, at, wrap), dt.FS3_FUNCTION) == 2, f'from page {at + 1} of {n}'
        u = Pages(pages, at, wrap)
        u.page_to('TAP/Tunr')
        assert u.at == 0, f'page_to from page {at + 1} of {n}'


def test_a_foot_hold_touches_with_the_press_and_holds_both():
    u = unit(HOME)
    looked = []
    dt.foot_hold(u, 'fs1', look=lambda: looked.append(len(u.s.sent)))
    events = [[(b[i], b[i + 1], b[i + 4]) for i in range(0, len(b), 8)] for _, _, b in u.s.sent]
    assert events == [[(1, 9, 1), (1, 12, 1)], [(1, 9, 5), (1, 12, 5)], [(1, 12, 2), (1, 9, 2)]], 'touch code 9, press code 12'
    assert looked == [2], 'looked at the screen right after the holds'


def test_a_foot_tap_touches_with_the_press_and_lets_go_with_the_release():
    u = unit(HOME)
    dt.foot_tap(u, 'fs2')
    events = [[(b[i], b[i + 1], b[i + 4]) for i in range(0, len(b), 8)] for _, _, b in u.s.sent]
    assert events == [[(1, 10, 1), (1, 13, 1)], [(1, 13, 2), (1, 13, 3), (1, 10, 2)]], 'touch code 10, press code 13'


def test_a_foot_tap_uses_xl_event_codes():
    session = FakeSession()
    session.link = SimpleNamespace(dev=SimpleNamespace(idProduct=0x4253))
    unit = dt.Unit(session, FakeOcr(HOME))
    dt.foot_tap(unit, 'fs2')
    events = [[(blob[index], blob[index + 1], blob[index + 4]) for index in range(0, len(blob), 8)]
              for _, _, blob in session.sent]
    assert events == [[(1, 10, 1), (1, 18, 1)], [(1, 18, 2), (1, 18, 3), (1, 10, 2)]], 'XL touch code 10, press code 18'


def test_a_foot_hold_uses_xl_event_codes():
    session = FakeSession()
    session.link = SimpleNamespace(dev=SimpleNamespace(idProduct=0x4253))
    unit = dt.Unit(session, FakeOcr(HOME))
    dt.foot_hold(unit, 'fs4')
    events = [[(blob[index], blob[index + 1], blob[index + 4]) for index in range(0, len(blob), 8)]
              for _, _, blob in session.sent]
    assert events == [[(1, 12, 1), (1, 20, 1)], [(1, 12, 5), (1, 20, 5)], [(1, 20, 2), (1, 12, 2)]]


def test_a_run_reports_each_case_saves_a_failures_screen_and_reloads_the_preset_it_found(tmp_path, monkeypatch):
    s = FakeSession(modified=(False, True))
    monkeypatch.setattr(dt, 'OUT', str(tmp_path))
    monkeypatch.setattr(hm, 'Session', lambda **kw: s)

    real = dt.Unit
    monkeypatch.setattr(dt, 'Unit', lambda session: real(session, FakeOcr(HOME)))

    def bad(u):
        raise dt.Fail('the dot is missing')

    def skip(u):
        raise dt.Skip('no TAP')
    monkeypatch.setattr(dt, 'CASES', [('good', '', lambda u: None), ('bad', '', bad), ('skip', '', skip)])
    results = dt.run()
    assert [(r['case'], r['status'], r['why']) for r in results] == [('good', 'PASS', ''), ('bad', 'FAIL', 'the dot is missing'),
                                                                     ('skip', 'SKIP', 'no TAP')]
    assert (tmp_path / 'bad.png').exists() and not (tmp_path / 'good.png').exists()
    assert json.load(open(tmp_path / 'report.json')) == results
    assert s.selected == [(0, 7)], 'the preset was saved when the run began and edited by its end: loaded again'


def test_a_failures_screen_is_the_one_it_failed_on_not_the_one_after_its_clean_up(tmp_path, monkeypatch):
    s = FakeSession()
    monkeypatch.setattr(dt, 'OUT', str(tmp_path))
    monkeypatch.setattr(hm, 'Session', lambda **kw: s)
    real = dt.Unit
    monkeypatch.setattr(dt, 'Unit', lambda session: real(session, FakeOcr(HOME)))
    failed_on = np.full((hm.H, hm.W, 3), 200, np.uint8)

    def bad(u):
        s.last = failed_on
        try:
            raise dt.Fail('the camera icon did not change')
        finally:
            s.last = np.zeros((hm.H, hm.W, 3), np.uint8)
    monkeypatch.setattr(dt, 'CASES', [('bad', '', bad)])
    dt.run()
    assert (tmp_path / 'bad.png').read_bytes() == hm.png(failed_on, dt.SCALE)


def test_cases_that_add_blocks_skip_on_a_preset_with_unsaved_changes():
    u = unit(HOME, modified=(True,))
    u.start = u.saved()
    with pytest.raises(dt.Skip, match='unsaved changes'):
        u.preset()
    u = unit(HOME)
    u.start = u.saved()
    assert u.preset() == (0, 7)


def test_cc_snap_lit_skips_before_it_renames_or_selects_on_a_preset_with_unsaved_changes():
    u = unit(HOME, modified=(True,))
    u.start = u.saved()
    u.s.ctl.snap_select = u.s.ctl.snap_rename = lambda *a: pytest.fail('the case changed the preset before it could reload it')
    with pytest.raises(dt.Skip, match='unsaved changes'):
        dict((n, fn) for n, _, fn in dt.CASES)['cc_snap_lit'](u)


def test_list_and_unknown_cases(capsys):
    assert dt.main(['--list']) == 0
    assert 'more_snapshots' in capsys.readouterr().out
    with pytest.raises(SystemExit, match='no case nope'):
        dt.main(['--only', 'nope'])


class Modes(dt.Unit):
    """Home in footswitch mode Stomp, Scroll, Preset or Snapshot (0..3), PAGE◀ and PAGE▶ stepping it; a TAP label in the modes taps."""

    def __init__(self, mode, taps=(0, 1), session=None):
        super().__init__(session or FakeSession(), FakeOcr(HOME))
        self.mode, self.taps = mode, taps

    def press(self, name, settle=0):
        self.mode = (self.mode + {'page_right': 1, 'page_left': -1}.get(name, 0)) % 4

    def read(self, img=None):
        return dt.lines_of(json.loads(ocr_reply(HOME if self.mode in self.taps else HOME[:3])))


@pytest.mark.parametrize('taps', [(0, 1), (0,)], ids=['scroll-taps', 'scroll-no-tap'])
@pytest.mark.parametrize('start', range(4))
def test_stomp_mode_is_found_from_any_mode_and_the_mode_found_put_back(start, taps, monkeypatch):
    monkeypatch.setattr(dt, 'MODE_WAIT', 0)
    u = Modes(start, taps)
    steps = u.stomp_mode()
    assert u.mode == 0 and steps == -start % 4
    u.mode = 3                                  # a case left it in Snapshot mode
    u.restore_mode(steps)
    assert u.mode == start


def test_with_no_tap_label_in_any_mode_stomp_mode_fails_where_it_began(monkeypatch):
    monkeypatch.setattr(dt, 'MODE_WAIT', 0)
    u = Modes(2, taps=())
    with pytest.raises(dt.Fail, match='no TAP/TUNER'):
        u.stomp_mode()
    assert u.mode == 2


def test_the_tap_label_is_not_a_block_or_preset_named_tape():
    assert [bool(dt.TAP.search(dt.norm(t))) for t in ('TАP/', 'TUNER', 'TAP/TUNER', 'Tape Echo', 'Tape')] == [True, True, True,
                                                                                                          False, False]


def test_a_run_puts_home_in_stomp_mode_for_each_case_and_back_after(tmp_path, monkeypatch):
    s = FakeSession()
    monkeypatch.setattr(dt, 'OUT', str(tmp_path))
    monkeypatch.setattr(dt, 'MODE_WAIT', 0)
    monkeypatch.setattr(hm, 'Session', lambda **kw: s)
    units, modes = [], []
    monkeypatch.setattr(dt, 'Unit', lambda session: units.append(Modes(3, session=session)) or units[-1])

    def lost(u):
        modes.append(u.mode)
        u.press('page_left')
        raise dt.Fail('the camera did not change')
    monkeypatch.setattr(dt, 'CASES', [('a', '', lambda u: modes.append(u.mode)), ('lost', '', lost),
                                      ('b', '', lambda u: modes.append(u.mode))])
    assert [r['status'] for r in dt.run()] == ['PASS', 'FAIL', 'PASS']
    assert modes == [0, 0, 0], 'Stomp mode for each case, again after one failed in another mode'
    assert units[0].mode == 3, 'Snapshot mode, as the run found it'


def test_stomp_banks_skips_when_the_run_found_no_stomp_mode():
    u = unit(HOME)
    u.in_stomp = False
    with pytest.raises(dt.Skip, match=r'Stomp and Scroll.*--ram'):
        dt.t_stomp_banks(u)


class Fs3Modes(Modes):
    """Modes whose TAP label shows in Stomp and Scroll mode only while FS3 Function is TAP/Tunr (tap_label False: never)."""

    def __init__(self, mode, fs3, tap_label=True):
        super().__init__(mode, taps=())
        self.fs3, self.tap_label, self.dialled = fs3, tap_label, []
        self.in_stomp, self.ram = False, True

    def read(self, img=None):
        self.taps = (0, 1) if self.tap_label and self.fs3 == 'TAP/Tunr' else ()
        return super().read(img)

    def global_settings(self, section):
        assert section == 'Footswitches'

    def dial(self, knob, want, values, steps=None):
        assert values == dt.FS3_FUNCTIONS and want in values
        self.dialled.append(want)
        was, self.fs3 = self.fs3, want
        return was


@pytest.fixture
def fs3_case(monkeypatch):
    """The knobs label_knob was asked for, and (footswitch mode, FS3 Function) each time the case's checks ran."""
    monkeypatch.setattr(dt, 'MODE_WAIT', 0)
    knobs, seen = [], []
    monkeypatch.setattr(dt, 'label_knob', lambda u, label: knobs.append(label) or 1)
    monkeypatch.setattr(dt, 'stomp_banks', lambda u: seen.append((u.mode, u.fs3)))
    return knobs, seen


@pytest.mark.parametrize('start', range(4))
def test_stomp_banks_in_a_ram_run_puts_tap_on_fs3_to_find_stomp_mode_and_both_back_after(start, fs3_case):
    knobs, seen = fs3_case
    u = Fs3Modes(start, 'Stomp 3')
    dt.t_stomp_banks(u)
    assert seen == [(0, 'TAP/Tunr')], 'the checks ran in Stomp mode, found by the TAP label on FS3'
    assert (u.mode, u.fs3) == (start, 'Stomp 3') and knobs == [dt.FS3_FUNCTION, dt.FS3_FUNCTION]


def test_stomp_banks_puts_fs3_function_and_the_mode_back_when_its_checks_fail(fs3_case, monkeypatch):
    def fail(u):
        u.press('page_left')
        raise dt.Fail('the badge did not change')
    monkeypatch.setattr(dt, 'stomp_banks', fail)
    u = Fs3Modes(2, 'PresetUp')
    with pytest.raises(dt.Fail, match='badge'):
        dt.t_stomp_banks(u)
    assert (u.mode, u.fs3) == (2, 'PresetUp')


def test_stomp_banks_puts_fs3_function_back_when_even_tap_on_fs3_shows_no_label(fs3_case):
    _, seen = fs3_case
    u = Fs3Modes(1, 'Stomp 3', tap_label=False)
    with pytest.raises(dt.Fail, match='no TAP/TUNER'):
        dt.t_stomp_banks(u)
    assert not seen and (u.mode, u.fs3) == (1, 'Stomp 3') and u.dialled == ['TAP/Tunr', 'Stomp 3']


def test_stomp_banks_says_fs3_function_was_left_and_how_its_checks_ended_when_it_cannot_put_it_back(monkeypatch):
    monkeypatch.setattr(dt, 'MODE_WAIT', 0)
    found = iter([1])

    def knob(u, label):
        if next(found, None) is None:
            raise dt.Fail(f'no knob labelled {label!r}')
        return 1

    def skip(u):
        raise dt.Skip('no block with a MIDI In')
    monkeypatch.setattr(dt, 'label_knob', knob)
    monkeypatch.setattr(dt, 'stomp_banks', skip)
    u = Fs3Modes(1, 'Stomp 3')
    with pytest.raises(dt.Fail, match=r'FS3 Function not put back to Stomp 3: no knob labelled .*\(after Skip: no block with a MIDI In\)'):
        dt.t_stomp_banks(u)
    assert (u.mode, u.fs3) == (1, 'TAP/Tunr'), 'the mode back, FS3 Function left as the message says'


def test_stomp_banks_leaves_fs3_function_alone_when_the_run_found_stomp_mode(fs3_case):
    knobs, seen = fs3_case
    u = Fs3Modes(0, 'TAP/Tunr')
    u.in_stomp = True
    dt.t_stomp_banks(u)
    assert seen == [(0, 'TAP/Tunr')] and not knobs and not u.dialled


def test_the_ram_switch_reaches_the_cases(tmp_path, monkeypatch):
    monkeypatch.setattr(dt, 'OUT', str(tmp_path))
    monkeypatch.setattr(dt, 'MODE_WAIT', 0)
    monkeypatch.setattr(hm, 'Session', lambda **kw: FakeSession())
    monkeypatch.setattr(dt, 'Unit', lambda session: Modes(0, session=session))
    rams = []
    monkeypatch.setattr(dt, 'CASES', [('a', '', lambda u: rams.append(u.ram))])
    assert dt.main(['--ram']) == 0 and dt.main([]) == 0
    assert rams == [True, False]


# Global Settings > Displays, page 1: LED Ring Brightness, then Tap LED Color in the stock Tap Tempo LED's slot (REPLACES = 26)
DISPLAYS = [('Displays', 120, 118, 80, 20), ('5', 45, 160, 10, 16), ('Rainbow', 140, 160, 70, 16), ('LED Ring', 20, 200, 70, 16),
            ('Brightness', 15, 218, 80, 16), ('Tap LED', 130, 200, 60, 16), ('Color', 135, 218, 50, 16)]


def test_tap_led_color_is_found_by_its_label_on_knob_2():
    assert dt.label_knob(unit(DISPLAYS), dt.TAP_LED) == 2
    merged = DISPLAYS[:5] + [('Tap LED Color', 120, 205, 90, 16)]
    assert dt.label_knob(unit(merged), dt.TAP_LED) == 2, 'its two lines read as one'
    assert dt.tap_colours()[-3:] == ('Rainbow', 'Random', 'Off')


class Displays(Dial):
    """Global Settings > Displays with Tap LED Color, its value stepped a click at a time; the TAP ring (FS3) follows it."""

    def __init__(self, value, page=DISPLAYS):
        super().__init__(dt.tap_colours(), dt.tap_colours().index(value))
        self.ocr, self.knobs, self.went = FakeOcr(page), [], []

    def turn(self, name, clicks, settle=0):
        self.knobs.append(name)
        super().turn(name, clicks)

    def global_settings(self, section):
        self.went.append(section)

    def home(self):
        self.went.append('home')

    def leds(self):
        return [(0, 0), (0, 0), (0x00ff06 if self.values[self.at] == 'Green' else 0x0300ff, 2)]


def test_tap_color_dials_the_knob_labelled_tap_led_and_puts_the_value_back(monkeypatch):
    monkeypatch.setattr(dt, 'tap_footswitch', lambda u: 'fs3')
    u = Displays('Off')
    dt.t_tap_color(u)
    assert set(u.knobs) == {'knob2'} and u.values[u.at] == 'Off'


def test_a_changing_tap_ring_is_held_on_red_for_the_case_and_put_back_after_a_failure():
    u = Displays('Rainbow')
    seen = []
    with pytest.raises(dt.Fail):
        with dt.steady_tap(u):
            seen.append(u.values[u.at])
            raise dt.Fail('leaving Global EQ changed the rings')
    assert seen == ['Red'] and u.values[u.at] == 'Rainbow' and set(u.knobs) == {'knob2'}
    assert u.went == ['Displays', 'home', 'Displays', 'home']


def test_a_fixed_tap_colour_or_none_is_left_alone():
    u = Displays('Green')
    with dt.steady_tap(u):
        pass
    assert u.knobs == [] and u.values[u.at] == 'Green' and u.went == ['Displays', 'home']
    u = Displays('Random', page=DISPLAYS[:5])
    with dt.steady_tap(u):
        pass
    assert u.knobs == [] and u.went == ['Displays', 'home'], 'a build without Tap LED Color'


def test_the_dsp_total_is_read_through_the_small_fonts_misreads():
    assert dt.meter_total("Ч5/'75") == 45 and dt.meter_total('007 BAS:Studio Jaz31/75') == 31
    assert dt.meter_total('Amp 2 31/75') == 31, 'a title ending in a digit'
    assert dt.meter_total('99/75') is None and dt.meter_total('MXR 10-Band EQ') is None
    assert dt.meter_total("0,'75") == 0 and dt.meter_total('12|75') == 12, 'the slash read as a comma or a bar'


EDIT_MISREAD = [('007 BAS:Studio Jaz', 6, 6, 250, 16), ("Ч5/'75", 270, 6, 46, 12)] + EDIT[1:]
EDIT_NO_TOTAL = [('007 BAS:Studio Jaz', 6, 6, 250, 16)] + EDIT[1:]


def test_dsp_meter_takes_a_misread_total_and_reads_the_corner_enlarged_when_the_screen_misses_it():
    u = unit(HOME, EDIT_MISREAD, HOME)
    dt.t_dsp_meter(u)
    assert not any(a.endswith('zoom.png') for a in u.ocr.asked)
    u = unit(HOME, EDIT_NO_TOTAL, [("Ч5/'75", 12, 12, 40, 14)], HOME)
    dt.t_dsp_meter(u)
    assert u.ocr.asked[2].endswith('zoom.png')
    with pytest.raises(dt.Fail, match='no n/75'):
        dt.t_dsp_meter(unit(HOME, *[EDIT_NO_TOTAL] * 6, HOME))


# What Vision read on the unit (2026-11-30), neighbouring knobs' values or labels joined into one line, with its words' boxes
DISPLAYS_JOINED = [('Global Settings', 5, 2, 188, 32), ('Displays', 41, 127, 106, 28),
                   ('Dim/Brt Rainbow', 12, 159, 192, 19, ('Dim/Brt', 12, 159, 95, 19), ('Rainbow', 109, 159, 95, 19)),
                   ('LED', 34, 196, 38, 18), ('Tap LED', 119, 195, 83, 22, ('Tap', 119, 195, 40, 22), ('LED', 162, 195, 40, 22)),
                   ('Rings', 24, 217, 58, 21), ('Color', 132, 217, 55, 18)]
FOOTSWITCHES_JOINED = [('Global Settings', 5, 2, 188, 32), ('Footswitches', 36, 127, 175, 24),
                       ('Stomp 9 Stomp 10', 11, 160, 196, 20, ('Stomp', 11, 160, 68, 20), ('9', 81, 160, 10, 20),
                        ('Stomp', 106, 160, 75, 20), ('10', 183, 160, 23, 20)),
                       ('Hold', 245, 159, 44, 19), ('FS9', 34, 196, 39, 18), ('FS10', 136, 196, 48, 18),
                       ('Snapshot', 217, 195, 102, 22),
                       ('Function Function BankSel', 8, 216, 302, 18, ('Function', 8, 216, 99, 18),
                        ('Function', 109, 216, 110, 18), ('BankSel', 222, 216, 88, 18))]


def test_joined_values_are_read_by_each_words_own_column():
    u = unit(FOOTSWITCHES_JOINED)
    assert [u.value(k) for k in (1, 2, 3)] == ['Stomp 9', 'Stomp 10', 'Hold']
    u = unit(DISPLAYS_JOINED)
    assert [u.value(k) for k in (1, 2)] == ['Dim/Brt', 'Rainbow']
    assert not any(a.endswith('zoom.png') for a in u.ocr.asked)


def test_a_label_in_a_joined_line_is_under_its_own_knob():
    assert dt.label_knob(unit(FOOTSWITCHES_JOINED), 'BankSel') == 3, 'not knob 2, under the joined line\'s centre'
    assert dt.label_knob(unit(FOOTSWITCHES_JOINED), 'FS10') == 2
    assert dt.label_knob(unit(DISPLAYS_JOINED), dt.TAP_LED) == 2


def test_a_rainbow_tap_ring_read_from_a_joined_line_is_held_on_red():
    u = unit(DISPLAYS_JOINED)
    dialled = []
    u.global_settings = lambda section: None
    u.home = lambda: None
    u.dial = lambda knob, want, values: dialled.append((knob, want)) or 'Rainbow'
    with dt.steady_tap(u):
        pass
    assert dialled == [(2, 'Red'), (2, 'Rainbow')], 'global_eq compares the rings with the TAP ring steady'


class Counts(Dial):
    """A setting whose value steps every 4 knob counts, as Tap LED Color's does."""

    def __init__(self, values, at):
        super().__init__(values, at * 4)

    def value(self, knob):
        return self.values[self.at // 4]

    def turn(self, name, clicks, settle=0):
        self.turns.append(clicks)
        self.at = max(0, min(4 * len(self.values) - 1, self.at + clicks))


def test_dial_goes_the_whole_way_at_4_counts_a_value():
    d = Counts(dt.tap_colours(), 0)
    assert d.dial(2, 'Rainbow', d.values) == 'Red' and len(d.turns) == 40


def test_a_tap_ring_held_on_red_is_put_back_when_the_dial_fails():
    u = Displays('Rainbow')
    dial = u.dial

    def fails(knob, want, values):
        if want == 'Red':
            u.at = 0
            raise dt.Fail('knob 2 did not reach Red')
        return dial(knob, want, values)
    u.dial = fails
    with pytest.raises(dt.Fail, match='did not reach'):
        with dt.steady_tap(u):
            pass
    assert u.values[u.at] == 'Rainbow'


def test_the_dsp_total_is_also_read_dark_on_light(monkeypatch):
    drawn = []
    png = hm.png
    monkeypatch.setattr(hm, 'png', lambda img, scale=1: drawn.append((img, scale)) or png(img, scale))
    u = unit(HOME, EDIT_NO_TOTAL, [('22/75', 12, 12, 40, 14)], HOME)
    dt.t_dsp_meter(u)
    img, scale = drawn[2]
    assert u.ocr.asked[2].endswith('zoom.png') and scale == 2 and img.min() == 255, 'the black screen drawn white'


def test_global_eq_compares_every_ring_but_the_tap_rings_tempo_blink():
    u = unit(HOME)
    u.leds = lambda: [(0xcf006b, 0), (0xcf006b, 0), (0x0300ff, 1)]
    assert dt.other_rings(u, 2) == [(0xcf006b, 0), (0xcf006b, 0)]
    assert dt.other_rings(u, None) == u.leds()


# The model browser in Volume/Pan, in its Mono and in Category on the HX Stomp (2026-11-30): what Vision read, and each list
# line's name (no icons) as lit pixels with its top left, in tests/data/devtest_browser.npz
VOLUME_PAN = [('Volume/Pan', 33, 7, 179, 23), ('11/15', 277, 8, 42, 11), ('• Мono', 0, 46, 132, 30),
              ('Stereo', 49, 90, 97, 22), ('• Metronome', 37, 129, 169, 23)]
MONO = [('Volume/Pan', 42, 7, 170, 23), ('.Ill • Volume Pedal', 7, 48, 222, 23), ('ııl| • Gain', 6, 88, 111, 26),
        ('1115', 277, 8, 42, 12)]


def browser(name):
    """A frame of the model browser's names: 'mono' (Mono selected, in Volume/Pan), 'gain' (Gain selected, in Mono) or 'ir'
    (IR selected, in Category)."""
    img = np.zeros((hm.H, hm.W, 3), np.uint8)
    with np.load(os.path.join(os.path.dirname(__file__), 'data', 'devtest_browser.npz')) as f:
        for i, (x, y) in enumerate(f[name + '_at']):
            lit = f[f'{name}{i}']
            img[y:y + lit.shape[0], x:x + lit.shape[1]] = lit[:, :, None] * 255
    return img


def test_the_browsers_cursor_is_its_bold_line_not_the_line_with_the_most_ink():
    assert dt.named(unit(VOLUME_PAN, img=browser('mono')).cursor().text, 'Mono'), 'a short bold Mono, a long Metronome'
    assert dt.named(unit(MONO, img=browser('gain')).cursor().text, 'Gain')


# Category with IR selected on an all-features build (2026-11-30): Vision left the bold IR out of the whole screen's read
CATEGORY = [('Category', 43, 8, 121, 25), ('Amp+Cab', 58, 44, 125, 32), ('Amp', 56, 86, 62, 31), ('Preamp', 57, 126, 102, 28),
            ('Cab', 58, 166, 50, 25), ('11/15', 277, 8, 42, 11)]


def test_the_browsers_rows_are_found_by_their_pixels():
    img = browser('ir')
    rows = dt.name_rows(img)
    assert [r.y for r in rows] == [47, 88, 128, 167, 208]
    assert [dt.stroke(img, r) for r in rows] == [2, 2, 2, 2, 4]


def test_a_bold_row_vision_leaves_out_is_read_alone():
    u = unit(CATEGORY, [('IR', 60, 14, 40, 30)], img=browser('ir'))
    ln = u.cursor()
    assert ln.text == 'IR' and ln.y == 208
    assert u.ocr.asked == [u.shot, os.path.join(dt.OUT, 'zoom.png')]


def test_an_icon_vision_reads_as_a_line_of_its_own_is_not_the_cursor():
    icon = ('￾ı||', 4, 50, 26, 20)                      # as Volume/Pan's bars icon read on the unit (2026-12-01)
    u = unit([VOLUME_PAN[0], icon, ('Mono', 47, 46, 86, 30)] + VOLUME_PAN[3:], img=browser('mono'))
    assert u.cursor().text == 'Mono'
    u = unit([VOLUME_PAN[0], icon] + VOLUME_PAN[3:], [('Mono', 60, 14, 86, 30)], img=browser('mono'))
    assert u.cursor().text == 'Mono' and u.ocr.asked[-1] == os.path.join(dt.OUT, 'zoom.png')


def test_the_cursor_is_read_again_while_the_frame_has_no_one_bold_row():
    plain = browser('ir')
    plain[200:] = 0
    u = unit(VOLUME_PAN, img=browser('mono'))
    frames = iter([plain, browser('mono')])
    u.frame = lambda: next(frames)
    assert dt.named(u.cursor().text, 'Mono')
    with pytest.raises(dt.Fail, match='no one bold line'):
        unit(CATEGORY, img=plain).cursor()
    with pytest.raises(dt.Fail, match='no list'):
        unit(CATEGORY).cursor()


def test_with_neither_read_holding_the_bold_row_the_cursor_fails():
    with pytest.raises(dt.Fail, match='no one bold line'):
        unit(CATEGORY, [], img=browser('ir')).cursor()


class LateFlip(FakeSession):
    """Snapshot mode, FS2 lit: each footswitch tap flips the camera icon's number late frames after it, or never (late None)."""

    def __init__(self, late):
        super().__init__()
        self.leds, self.late, self.due = [(0, [(0xff, 0), (0xff, 1), (0, 0)])], late, None

    def tap(self):
        if self.late is not None:
            self.due = self.frames + self.late

    def wait(self, seconds):
        super().wait(seconds)
        if self.due is not None and self.frames >= self.due:
            self.last = self.last.copy()
            self.last[0:40, 262:320] = 255 - self.last[0:40, 262:320]
            self.due = None


def flips(u):
    dt.snapshot_flips(u, lambda fs, unchanged: dt.foot_tap(u, fs), lambda fs: dt.foot_tap(u, fs))


def test_a_snapshot_flip_drawn_late_is_waited_for(monkeypatch):
    monkeypatch.setattr(dt, 'foot_tap', lambda u, fs, settle=0: u.s.tap())
    flips(dt.Unit(LateFlip(late=12), FakeOcr(HOME)))


def test_a_snapshot_flip_that_never_comes_fails(monkeypatch):
    monkeypatch.setattr(dt, 'foot_tap', lambda u, fs, settle=0: u.s.tap())
    monkeypatch.setattr(dt, 'FLIP_WAIT', 0.05)
    with pytest.raises(dt.Fail, match='fs2 did not select in the other bank'):
        flips(dt.Unit(LateFlip(late=None), FakeOcr(HOME)))


def test_the_lit_snapshot_footswitch_is_the_bright_ring_not_the_first_dim_one(monkeypatch):
    """Snapshot mode reports every ring with mode 1, the unlit ones dimmed (as read with snapshot 3 live on the unit)."""
    monkeypatch.setattr(dt, 'foot_tap', lambda u, fs, settle=0: u.s.tap())
    monkeypatch.setattr(dt, 'FLIP_WAIT', 0.05)
    s = LateFlip(late=None)
    s.leds = [(0, [(0x0d0400, 1), (0x02000c, 1), (0x00ff06, 1)])]
    with pytest.raises(dt.Fail, match='fs3 did not select'):
        flips(dt.Unit(s, FakeOcr(HOME)))


class Banks(FakeSession):
    """Snapshot mode, FS2 lit, on Hold: a hold points the footswitches at its bank (FS3's at bank B when c_is_b), and a tap draws
    that bank's number in the camera icon."""

    def __init__(self, c_is_b=False):
        super().__init__()
        self.leds, self.view = [(0, [(0xff, 0), (0xff, 1), (0, 0)])], 0
        self.banks, self.home = {'fs1': 0, 'fs2': 1, 'fs3': 1 if c_is_b else 2}, self.last[0:40, 262:320].copy()

    def hold(self, fs):
        self.view = self.banks[fs]

    def tap(self):
        self.last = self.last.copy()
        self.last[0:40, 262:320] = self.home if self.view == 0 else 40 * self.view


@pytest.mark.parametrize('c_is_b', [False, True])
def test_bank_c_flips_tells_bank_c_from_bank_b(monkeypatch, c_is_b):
    monkeypatch.setattr(dt, 'foot_tap', lambda u, fs, settle=0: u.s.tap())
    monkeypatch.setattr(dt, 'foot_hold', lambda u, fs, settle=0: u.s.hold(fs))
    monkeypatch.setattr(dt, 'FLIP_WAIT', 0.05)
    u = dt.Unit(Banks(c_is_b), FakeOcr(HOME))
    if c_is_b:
        with pytest.raises(dt.Fail, match='fs2 did not select in 7..9'):
            dt.bank_c_flips(u)
    else:
        dt.bank_c_flips(u)

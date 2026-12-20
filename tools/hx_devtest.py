#!/usr/bin/env python3
"""hx_devtest.py - an automated test of each HXtra feature on the HX Stomp, pressing its controls over USB and reading its screen.

It tests the build already running on the unit and never boots, flashes or restarts it. Boot a build with the features to test and
HX_SCREEN_MIRROR=1 HX_USB_INPUT=1 (hxboot), close HX Edit, put the unit on its Home screen (the run puts it in Stomp footswitch
mode, and back in the mode it found at the end), then:

  hx_devtest.py                     # every case
  hx_devtest.py --only bpm,tuner    # by case name
  hx_devtest.py --list
  hx_devtest.py --record devtest    # also records the run (build/recordings/devtest.mov, as hx_mirror.py view --record)

Each case starts and ends on the Home screen and puts back every setting it changes; nothing is saved to the unit. A failed case
saves the screen as it was when the check failed as build/devtest/<case>.png, and the run its results as
build/devtest/report.json. Exit status 0 when nothing failed. macOS only: the screen is read with Vision (tools/mac/ocr_mac.swift,
built into build/ocr_mac on first use).
"""
import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
import time
import traceback

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hx_input  # noqa: E402
import hx_mirror as hm  # noqa: E402

ROOT = hm.ROOT
OCR_SRC = os.path.join(ROOT, 'tools', 'mac', 'ocr_mac.swift')
OCR = os.path.join(ROOT, 'build', 'ocr_mac')
OUT = os.path.join(ROOT, 'build', 'devtest')
SCALE = 2                           # Vision reads the screen's small fonts better at twice its size
SETTLE = 0.4                        # after a control, for the UI to redraw
LOOKALIKE = str.maketrans('АВСЕНКМОРТХаеорсху®#', 'ABCEHKMOPTXaeopcxy  ')   # Vision's Cyrillic reads of Latin capitals
DIGITS = str.maketrans('ЧчЗзбОо', '4433600')      # Vision's Cyrillic reads of the DSP meter's small digits
TAP = re.compile(r'^(tap[/|il1]?(tuner)?|tuner)$')    # the TAP/TUNER label's lines, not a block or preset named Tape
TAP_LABELS = (0, 130, 320, 60)      # Home's footswitch labels
TAP_LED = re.compile(r'tapled(color)?$')            # Tap LED Color's label, its lines read apart or as one
HOLD_TIME_VALUE = re.compile(r'(0\.[4-9]|1\.0)\S')  # Hold Time 0.4 s .. 1.0 s: digits, then any one glyph (Vision may misread the s)
MODE_WAIT = 1.0                     # for the TAP label after a footswitch mode change
FS_COLUMNS, FS_ROWS = (54, 162, 270), (113, 197)       # Footswitch View's tiles' middles
METER = (262, 2, 58, 22)            # the Edit view's Small DSP total, right-aligned at x 316
BOLD = 3                            # the model browser's selected line has 4 px strokes, the others 2 px
NAMES = (40, 280)                   # the browser's names: right of the icons, left of the arrow and the scroll bar
FLIP_WAIT = 2.0                     # for the camera icon after a snapshot footswitch: a bank flip may draw late
CAMERA = (262, 0, 58, 40)           # the snapshot's number in the camera icon, which Vision does not read
LIT = 0x80                          # a lit ring's brightest channel; Snapshot mode reports the others dimmed, mode 1 too


class Fail(AssertionError):
    """A failed check, with the screen as it was when raised (screen), before the case's clean-up moves on."""
    session = None                  # run()'s

    def __init__(self, *args):
        super().__init__(*args)
        last = Fail.session.last if Fail.session else None
        self.screen = None if last is None else last.copy()


class Skip(Exception):
    pass


def norm(text):
    """text as compared: Vision's lookalikes in Latin, case and spacing ignored."""
    return re.sub(r'\s+', '', text.translate(LOOKALIKE)).lower()


class Line:
    """A line of text on the screen: its box in screen pixels (x, y, w, h) from the top left, and its words as Lines."""

    def __init__(self, text, box, words=()):
        self.text, self.box, self.words = text, box, list(words)
        self.x, self.y, self.w, self.h = box

    @property
    def cx(self):
        return self.x + self.w / 2

    def __repr__(self):
        return f'{self.text!r}@({self.x:.0f},{self.y:.0f})'


def lines_of(found):
    """Lines from ocr_mac's reply, in screen pixels."""
    def px(b):
        return b[0] * hm.W, b[1] * hm.H, b[2] * hm.W, b[3] * hm.H
    return [Line(x['text'], px(x['box']), [Line(w['text'], px(w['box'])) for w in x.get('words', ())]) for x in found['lines']]


def columns(lines):
    """lines split at the knobs' three columns by their words' own boxes: Vision may read neighbouring knobs' values or labels as
    one line (Stomp 9 Stomp 10), whose centre is under the wrong knob."""
    out = []
    for ln in lines:
        by = {}
        for w in ln.words or [ln]:
            by.setdefault(knob_under(w.cx), []).append(w)
        if len(by) == 1:
            out.append(ln)
            continue
        for ws in by.values():
            x, y = min(w.x for w in ws), min(w.y for w in ws)
            out.append(Line(' '.join(w.text for w in ws), (x, y, max(w.x + w.w for w in ws) - x, max(w.y + w.h for w in ws) - y), ws))
    return out


class Unit:
    """The running HX Stomp: its screen (frames and text), its controls and the way round its menus."""

    def __init__(self, session, ocr=None):
        self.s = session
        self.input = hx_input.Input(session.ctl)
        self.ocr = ocr or subprocess.Popen([hm.build_tool(OCR_SRC, OCR)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        os.makedirs(OUT, exist_ok=True)
        self.shot = os.path.join(OUT, 'screen.png')
        self.start = None
        self.in_stomp = None                # True when the run found Stomp footswitch mode and left Home in it, False when not
        self.ram = False                    # a RAM boot: Global Settings a case changes live in SDRAM only

    # -- the screen

    def frame(self):
        """A frame taken after this call: the screen as RGB rows."""
        n = self.s.frames
        end = time.monotonic() + 3
        while self.s.frames <= n + 1:
            if time.monotonic() > end:
                raise Fail('no frame from the unit for 3 s')
            self.s.wait(0.02)
        return self.s.last

    def read(self, img=None):
        """The text on the screen, as Lines."""
        img = self.frame() if img is None else img
        with open(self.shot, 'wb') as f:
            f.write(hm.png(img, SCALE))
        self.ocr.stdin.write(self.shot + '\n')
        self.ocr.stdin.flush()
        return lines_of(json.loads(self.ocr.stdout.readline()))

    def zoom(self, region, scale=6, pad=12, invert=False):
        """The text in region (x, y, w, h), read enlarged on a black margin, or dark on light with invert: Vision misses a lone
        character at the screen's size."""
        x, y, w, h = region
        img = np.zeros((h + 2 * pad, w + 2 * pad, 3), np.uint8)
        img[pad:pad + h, pad:pad + w] = self.frame()[y:y + h, x:x + w]
        if invert:
            img = 255 - img
        path = os.path.join(OUT, 'zoom.png')
        with open(path, 'wb') as f:
            f.write(hm.png(img, scale))
        self.ocr.stdin.write(path + '\n')
        self.ocr.stdin.flush()
        return ' '.join(x['text'] for x in json.loads(self.ocr.stdout.readline())['lines'])

    def find(self, text, region=None, lines=None):
        """The first line holding text (a string, or a compiled pattern matched on the normalised line) within region (x, y, w, h)."""
        for ln in lines if lines is not None else self.read():
            if region and not (region[0] <= ln.cx <= region[0] + region[2] and region[1] <= ln.y + ln.h / 2 <= region[1] + region[3]):
                continue
            if (text.search(norm(ln.text)) if isinstance(text, re.Pattern) else norm(text) in norm(ln.text)):
                return ln
        return None

    def see(self, text, region=None, timeout=3.0, what=None):
        """Waits for text on the screen; returns its Line."""
        end = time.monotonic() + timeout
        while True:
            lines = self.read()
            ln = self.find(text, region, lines)
            if ln:
                return ln
            if time.monotonic() > end:
                raise Fail(f'{what or text!r} not on the screen; it shows {lines}')

    def gone(self, text, region=None, timeout=3.0):
        end = time.monotonic() + timeout
        while self.find(text, region):
            if time.monotonic() > end:
                raise Fail(f'{text!r} still on the screen')

    def pixels(self, region, img=None):
        """The RGB pixels of region (x, y, w, h) of a frame."""
        x, y, w, h = region
        return (self.frame() if img is None else img)[y:y + h, x:x + w].astype(int)

    def leds(self):
        """The footswitch rings now: [(0xBBGGRR, mode)] for FS1..FS3."""
        self.frame()
        return self.s.leds[-1][1] if self.s.leds else None

    # -- the controls

    def press(self, name, settle=SETTLE):
        self.input.press(name)
        self.s.wait(settle)

    def hold(self, name, seconds=1.5, settle=SETTLE):
        self.input.hold(name, seconds)
        self.s.wait(settle)

    def turn(self, name, clicks, settle=SETTLE):
        self.input.turn(name, clicks)
        self.s.wait(settle)

    def both_pages(self, settle=SETTLE):
        """PAGE◀ and PAGE▶ at once: the Menu."""
        self.press('page_left+page_right', settle)

    # -- where the UI is

    def at_home(self, lines=None, img=None):
        """The Home screen: the preset number large at the top (041, or 11B in bank numbering; then the Stomp bank's letter when
        Vision reads the badge with it, and the BPM before it on the same line), the Menu's panel not over the bottom half, and not
        Footswitch View's screen, which shows the preset number too."""
        img = self.frame() if img is None else img
        lines = self.read(img) if lines is None else lines
        number = re.compile(r'(?<![a-z0-9])(\d{3}|\d{2}[a-d])[a-e]?$')
        word = re.compile(r'[^a-z0-9]*(\d{3}|\d{2}[a-d])[a-e]?')    # the number as a word: the badge may read as [, | or its letter
        digits = lambda t: re.sub(r'o(?=\d)|(?<=\d)o', '0', norm(t))     # a 0 beside the BPM display's dot reads as O
        big = any(ln.y < 40 and (ln.h > 24 and number.search(digits(ln.text)) or
                                 ln.h > 30 and any(word.fullmatch(digits(w.text)) for w in ln.words)) for ln in lines)
        return big and not self.find('menu', (0, 120, 160, 30), lines) and not self.footswitches(img)

    def footswitches(self, img=None):
        """Footswitch View's screen: two rows of three filled tiles (screen y 74..153 and 158..237, x 2, 110, 218, 104 wide) on
        black, so the 4-pixel gaps between them are black from top to bottom and every tile's middle is not."""
        img = self.frame() if img is None else img
        gaps = [self.pixels((x, 76, 2, 160), img) for x in (107, 215)] + [self.pixels((4, 154, 312, 3), img)]
        middles = [self.pixels((x - 2, y - 2, 4, 4), img) for y in FS_ROWS for x in FS_COLUMNS]
        return all(g.max() < 24 for g in gaps) and all(m.max() >= 24 for m in middles)

    def home(self):
        """Back to the Home screen from the Edit view, the Menu, Global Settings or the tuner."""
        for _ in range(4):
            if self.at_home():
                return
            self.press('view', settle=0.6)
        raise Fail('could not get back to the Home screen')

    def global_settings(self, section):
        """Opens Global Settings at section (its title as the screen shows it)."""
        self.home()
        self.both_pages()
        self.see('menu', (0, 120, 160, 30), what='the Menu')
        tiles = (0, 150, 320, 90)                   # Vision reads a tile's two lines apart: "Global", "Settings"
        for _ in range(3):
            if self.find('settings', tiles):
                break
            self.press('page_right')
        else:
            raise Fail('no Global Settings in the Menu')
        ln = self.see('settings', tiles)
        self.press(knob_under(ln.cx), settle=0.6)
        self.see('global settings', (0, 0, 320, 40))
        self.section(section)

    def section(self, title, steps=16):
        """Steps Global Settings' sections (knob code 3) to title, rightward, wrapping."""
        for _ in range(steps):
            if self.find(title, (0, 115, 320, 35)):
                return
            self.turn('knob4', 1)
        raise Fail(f'no Global Settings section {title!r}')

    def page_until(self, look, steps=8):
        """look()'s first answer that is not None or empty, paging right and then left up to steps presses each way and looking
        after every press: from any page of a section of up to steps + 1 pages, whether PAGE▶ wraps at the last page or not."""
        for way in [None] + ['page_right'] * steps + ['page_left'] * steps:
            if way:
                self.press(way)
            found = look()
            if found:
                return found
        return None

    def page_to(self, label, steps=8):
        """Pages within a section to the page that has label."""
        if not self.page_until(lambda: self.find(label, (0, 150, 320, 90)), steps):
            raise Fail(f'no page with {label!r}')

    def value(self, knob):
        """The value shown above knob 1..3's label, as text."""
        x0 = (knob - 1) * hm.W // 3
        lines = self.read()
        vals = [ln for ln in columns(lines) if x0 <= ln.cx < x0 + hm.W / 3 and 150 <= ln.y + ln.h / 2 <= 185]
        text = vals[0].text if vals else self.zoom((x0, 150, hm.W // 3, 36))
        if not text:
            raise Fail(f'no value above knob {knob}; the screen shows {lines}')
        return text

    def dial(self, knob, want, values, steps=None):
        """Turns knob 1..3 a click at a time until its value reads want, values being the setting's values in order; returns the
        value it had."""
        before = self.value(knob)
        for _ in range(steps or 4 * len(values) + 4):      # a value may take 4 knob counts (Tap LED Color does)
            now = self.value(knob)
            if norm(now) == norm(want):
                return before
            try:
                way = 1 if [norm(v) for v in values].index(norm(want)) > [norm(v) for v in values].index(norm(now)) else -1
            except ValueError:
                raise Fail(f'knob {knob} reads {now!r}, not one of {values}') from None
            self.turn(f'knob{knob}', way, settle=0.25)
        raise Fail(f'knob {knob} did not reach {want!r}')

    # -- blocks and the model browser (knob code 4: its press opens the browser; a turn there changes the block at once)

    def cursor(self, tries=3):
        """The model browser's selected line: the row drawn bold, told by its strokes' width, not its ink (a short bold Mono has
        less ink than a long Metronome), and its text as Vision reads the screen, or that row alone enlarged. Read again while
        the frame shows no one bold row."""
        for _ in range(tries):
            img = self.frame()
            rows = name_rows(img)
            if not rows:
                raise Fail('no list on the screen')
            bold = [r for r in rows if stroke(img, r) >= BOLD]
            if len(bold) != 1:
                continue
            _, y, _, h = bold[0].box
            # Vision may read a row's icon as a line of its own, left of the names
            got = [ln for ln in self.read(img) if y <= ln.y + ln.h / 2 <= y + h and NAMES[0] <= ln.cx < NAMES[1]]
            if got:
                return got[0]
            # Vision drops a short name on the whole screen (IR) but reads it alone
            text = self.zoom((NAMES[0], max(0, y - 2), NAMES[1] - NAMES[0], h + 4))
            if text:
                return Line(text, bold[0].box)
        raise Fail(f'no one bold line in the model browser; it shows {self.read(img)}')

    def browse(self, *path):
        """In the model browser, down to each name in path in turn and into it; the last one is the model, chosen."""
        for name in path:
            for _ in range(40):
                if named(self.cursor().text, name):
                    break
                self.turn('knob5', 1, settle=0.3)
            else:
                raise Fail(f'no {name!r} in the model browser')
            self.press('knob5', settle=0.8)

    def empty_slot(self):
        """The Edit view, on an empty block."""
        self.home()
        self.press('view', settle=0.6)
        for _ in range(12):
            if self.find('none', (0, 115, 320, 30)):
                return
            self.turn('knob4', 1, settle=0.4)
        raise Fail('no empty block in this preset')

    def tap_shown(self):
        """A TAP/TUNER footswitch label on Home: Stomp mode, or Scroll, which also taps."""
        try:
            self.see(TAP, TAP_LABELS, timeout=MODE_WAIT)
            return True
        except Fail:
            return False

    def stomp_mode(self):
        """Home in Stomp footswitch mode, told by its TAP label: PAGE◀ and PAGE▶ step Stomp, Scroll, Preset, Snapshot round, so
        PAGE◀ takes Stomp to Snapshot, which has none, and Scroll to Stomp, and Stomp is the first with one PAGE▶ from a mode
        without. Returns the PAGE▶ steps from the mode it was in to Stomp, 0..3."""
        self.home()
        if self.tap_shown():
            self.press('page_left', settle=0.6)
            if self.tap_shown():
                return 3
            self.press('page_right', settle=0.6)
            return 0
        for n in range(1, 5):
            self.press('page_right', settle=0.6)
            if n < 4 and self.tap_shown():
                return n
        raise Fail('no TAP/TUNER footswitch label in any footswitch mode, so none can be told as Stomp mode')

    def restore_mode(self, steps):
        """Back to the footswitch mode stomp_mode found, steps PAGE▶ steps short of Stomp."""
        self.stomp_mode()
        for _ in range(-steps % 4):
            self.press('page_right', settle=0.6)

    def saved(self):
        """(setlist, preset) of the preset loaded if it has no unsaved changes, else None."""
        cur = self.s.ctl.current()
        return None if cur['raw'].get('117') else (cur['setlist'], cur['preset'])

    def preset(self):
        """(setlist, preset) of the preset the run began on, which had no unsaved changes: a case that adds blocks loads it again
        after, which also undoes what the cases before it left in the edit buffer (snapshots 4..9, a snapshot's tempo)."""
        if self.start is None:
            raise Skip('the preset had unsaved changes when the run began, which loading it again would lose')
        return self.start

    def reload(self, at):
        """Loads preset at again, as saved: every change since is gone."""
        self.s.ctl.select(at[1], at[0])
        self.s.wait(0.5)
        self.home()


def named(text, name):
    """A browser line is name: whole, so Amp is not Amp+Cab, after the icon's bullet and the model's DSP share as Vision reads
    them ('• ', '00: '), and Volume/Pan's bars icon ('ull •', 'ull1 ', 'ııl| •')."""
    t, n = norm(text), norm(name)
    return t.endswith(n) and len(t) - len(n) <= 5 and all(not c.isalpha() or c in 'uliı' for c in t[:len(t) - len(n)])


def name_rows(img):
    """The model browser's rows below its title, as Lines with no text: each band of lit pixels in the names' columns."""
    lit = img[40:, NAMES[0]:NAMES[1]].max(axis=2) > 100
    ys = np.nonzero(lit.any(axis=1))[0]
    out = []
    for band in np.split(ys, np.nonzero(np.diff(ys) > 3)[0] + 1) if ys.size else ():
        xs = np.nonzero(lit[band[0]:band[-1] + 1].any(axis=0))[0]
        out.append(Line('', (NAMES[0] + xs[0], 40 + band[0], xs[-1] - xs[0] + 1, band[-1] - band[0] + 1)))
    return out


def stroke(img, ln):
    """The width of ln's strokes in img: the median run of lit pixels across its box's rows."""
    x, y, w, h = (max(0, int(v)) for v in ln.box)
    lit = np.pad(img[y:y + h, x:x + w].max(axis=2) > 100, ((0, 0), (1, 1))).astype(np.int8)
    edges = np.diff(lit, axis=1)
    runs = np.nonzero(edges == -1)[1] - np.nonzero(edges == 1)[1]
    return float(np.median(runs)) if runs.size else 0.0


def knob_under(x):
    """The knob below the screen at x."""
    return f'knob{min(3, int(x // (hm.W / 3)) + 1)}'


# -- the cases: each takes a Unit, starts and ends on the Home screen, and raises Fail or Skip

CASES = []


def case(name, what):
    def add(fn):
        CASES.append((name, what, fn))
        return fn
    return add


def tap_footswitch(u):
    """The footswitch whose Home label is TAP/TUNER."""
    ln = u.see(TAP, TAP_LABELS, what='a TAP/TUNER footswitch label (Stomp footswitch mode)')
    return f'fs{int(ln.cx // (hm.W / 3)) + 1}'


@case('harness', 'frames come, and an injected VIEW press reaches the UI and its event log')
def t_harness(u):
    u.home()
    seen = len(u.s.events)
    u.press('view', settle=0.6)
    got = [e for _, e in u.s.events[seen:] if e[0] == 1 and e[1] == 5]
    if [e[4] for e in got] != [1, 2, 3]:
        raise Fail(f'VIEW gave events {got}')
    if u.at_home():
        raise Fail('VIEW did not leave the Home screen')
    u.home()


@case('footswitch_view', 'Footswitch View: VIEW goes Home -> Edit -> the Footswitches screen -> Home')
def t_footswitch_view(u):
    u.home()
    u.press('view', settle=0.6)                 # Edit
    u.press('view', settle=0.8)
    if not u.footswitches():
        raise Fail(f'no Footswitches screen after VIEW in the Edit view; it shows {u.read()}')
    u.press('view', settle=0.8)
    if not u.at_home():
        raise Fail(f'VIEW on the Footswitches screen did not go Home; it shows {u.read()}')


def taps(u, fs, bpm, n=4):
    """n taps of fs at bpm, each press sent on the clock, with no frame fetched meanwhile: a frame holds a request up ~70 ms."""
    with u.s.lock:
        t0 = time.monotonic() + 0.1
        for k in range(n):
            time.sleep(max(0.0, t0 + k * 60 / bpm - time.monotonic()))
            u.input.send(u.input.key(fs, hx_input.PRESS))
            time.sleep(0.03)
            u.input.send(u.input.key(fs, hx_input.RELEASE), u.input.key(fs, hx_input.RELEASED))
    u.s.wait(0.6)


def tempo(u, region):
    """The tempo the Home screen shows at the top left, or 0."""
    ln = u.find(re.compile(r'^\d{2,3}'), region)
    return int(re.match(r'\d+', norm(ln.text)).group()) if ln else 0


@case('bpm', 'BPM Display: the tempo at the top left of Home follows taps; Font Size Off hides it')
def t_bpm(u):
    u.home()
    region = (0, 0, 70, 30)
    ln = u.see(re.compile(r'^(\d{2,3}|--)'), region, what='the tempo at the top left')
    tap = tap_footswitch(u)
    old = int(re.match(r'\d+', ln.text).group()) if re.match(r'\d+', ln.text) else None
    taps(u, tap, 120)
    end = time.monotonic() + 3
    while not 115 <= tempo(u, region) <= 125:
        if time.monotonic() > end:
            raise Fail(f'the tempo reads {tempo(u, region)} after taps 0.5 s apart, not about 120')
    if old:
        taps(u, tap, old)
    font = ('XL', 'L', 'M', 'S', 'Off')
    u.global_settings('BPM Display')
    was = u.dial(1, 'Off', font)
    u.home()
    try:
        u.gone(re.compile(r'^\d{2,3}'), region)
    finally:
        u.global_settings('BPM Display')
        u.dial(1, was, font)
        u.home()


@case('tap_color', 'Tap LED Color: the TAP ring takes the colour picked in Global Settings > Displays')
def t_tap_color(u):
    u.home()
    k = int(tap_footswitch(u)[2]) - 1
    if k > 2:
        raise Skip('TAP is on FS4/FS5, which have no ring')
    colours = tap_colours()
    u.global_settings('Displays')
    was = u.dial(label_knob(u, TAP_LED), 'Green', colours)
    try:
        u.home()
        end = time.monotonic() + 3
        while True:
            c, _ = u.leds()[k]
            r, g, b = c & 0xff, c >> 8 & 0xff, c >> 16
            if g > 2 * max(r, b):
                break
            if time.monotonic() > end:
                raise Fail(f'the TAP ring is {c:06x} (0xBBGGRR), not green')
            u.s.wait(0.1)
    finally:
        u.global_settings('Displays')
        u.dial(label_knob(u, TAP_LED), was, colours)
        u.home()


@case('breathing_line', 'Breathing Line: the Home divider moves; Type Off stills it')
def t_breathing_line(u):
    u.home()
    row = (0, 118, 320, 6)

    def moving():
        a = u.pixels(row)
        u.s.wait(0.5)
        return np.abs(u.pixels(row) - a).sum() > 0
    if not moving():
        raise Fail('the divider does not change in 0.5 s')
    types = ('Off', 'Steady', 'Breathe', 'Cylon', 'Comet', 'Heart', 'Sparkle')
    u.global_settings('Breathing Line')
    was = u.dial(2, 'Off', types)
    try:
        u.home()
        u.s.wait(0.5)
        if moving():
            raise Fail('the divider still moves with Type Off')
    finally:
        u.global_settings('Breathing Line')
        u.dial(2, was, types)
        u.home()


def meter_total(text):
    """The n of the DSP total's n/75 in text as Vision reads the small font (Ч5/'75 for 45/75, 0,'75 for 0/75), or None: Cyrillic
    lookalikes as digits, stray marks dropped, the slash read as a comma or a bar, and n no more than 75."""
    m = re.search(r'(\d{1,2})[/,|\\]75(?!\d)', re.sub(r'[\s\'`‘’".:;]', '', text.translate(DIGITS)))
    return int(m.group(1)) if m and int(m.group(1)) <= 75 else None


@case('dsp_meter', 'DSP usage display: the Edit view shows the blocks\' total out of 75 at the top right')
def t_dsp_meter(u):
    u.home()
    u.press('view', settle=0.6)
    try:
        for _ in range(3):
            texts = [ln.text for ln in u.read()]        # Vision reads it on the title's line
            for scale in (2, 3):                        # dark on light: Vision reads 22/75 in the small font as zer15
                if not any(meter_total(t) is not None for t in texts):
                    texts.append(u.zoom(METER, scale, invert=True))
            if not any(meter_total(t) is not None for t in texts):
                texts.append(u.zoom(METER))
            if any(meter_total(t) is not None for t in texts):
                return
        raise Fail(f'no n/75 in the Edit view; it reads {texts}')
    finally:
        u.home()


@case('real_names', 'Real block names: no block in the preset shows a stock title that real names replaces')
def t_real_names(u):
    from features import real_names

    def known(title, among):                # Vision reads the block's icon as a first letter and may cut the title's end
        t = norm(re.sub(r'^\W*\w?\W+(?=\w{3})', '', title)) if re.match(r'^\W*\w?\s', title) else norm(title)
        return len(t) >= 6 and any(a.startswith(t) or t.startswith(a) for a in among)
    stock = [norm(t) for t, r in real_names.BY_TITLE.items() if norm(t) != norm(r)]
    real = [norm(t) for t in real_names.BY_TITLE.values()]
    u.home()
    u.press('view', settle=0.6)
    titles = []
    try:
        for _ in range(8):
            lines = [ln for ln in u.read() if 115 <= ln.y <= 140 and ln.h > 14]     # the title, below the blocks' DSP shares
            titles += [ln.text for ln in lines[:1]]
            u.turn('knob4', 1)
    finally:
        u.home()
    bad = [t for t in titles if known(t, stock) and not known(t, real)]
    if bad:
        raise Fail(f'stock titles shown: {bad}')
    if not any(known(t, real) for t in titles):
        raise Skip(f'no renamed model in this preset (titles {sorted(set(titles))})')


@case('tuner', 'Tuner settings: the tuner\'s third page has Activate, Lock and Notes')
def t_tuner(u):
    u.home()
    u.hold(tap_footswitch(u), 1.3, settle=0.8)
    try:
        for _ in range(4):
            if u.find('activate'):
                break
            u.press('page_right')
        u.see('activate', what='the tuner page with Activate')
        u.see('lock')
        u.see('notes')
    finally:
        u.home()


@case('long_press', 'Long press: Footswitches has FS1..FS5 Hold Function, VFS1..VFS5 Function and Hold Time')
def t_long_press(u):
    u.global_settings('Footswitches')
    try:
        u.page_to(hold_label(1))
        u.page_to('VFS1')
        knob = label_knob(u, re.compile(r'^(hold|holdtime|timehold)$'))
        if not HOLD_TIME_VALUE.fullmatch(norm(u.value(knob))):
            raise Fail(f'Hold Time reads {u.value(knob)!r}')
    finally:
        u.home()


def foot_hold(u, fs, seconds=1.5, look=None, settle=SETTLE):
    """fs held as a foot holds it, its touch sensor with the press and both their holds after 1 s (hx_input.hold sends no touch);
    look() runs just after the holds."""
    i = u.input
    i.send(i.key(fs, hx_input.PRESS, 'touch'), i.key(fs, hx_input.PRESS))
    u.s.wait(hx_input.HOLD_S)
    i.send(i.key(fs, hx_input.HOLD, 'touch'), i.key(fs, hx_input.HOLD))
    if look:
        look()
    u.s.wait(max(0.0, seconds - hx_input.HOLD_S))
    i.send(i.key(fs, hx_input.RELEASE), i.key(fs, hx_input.RELEASE, 'touch'))
    u.s.wait(settle)


def foot_tap(u, fs, settle=SETTLE):
    """fs tapped as a foot taps it, its touch sensor with the press and let go with the release (hx_input.press sends no touch)."""
    i = u.input
    i.send(i.key(fs, hx_input.PRESS, 'touch'), i.key(fs, hx_input.PRESS))
    u.s.wait(hx_input.CLICK_S)
    i.send(i.key(fs, hx_input.RELEASE), i.key(fs, hx_input.RELEASED), i.key(fs, hx_input.RELEASE, 'touch'))
    u.s.wait(settle)


def hold_label(n):
    """FS n Hold's label line, normalised: Vision reads FS1's 1 as T, I, l or | (FSTHold)."""
    return re.compile(rf'fs{"[1til|]" if n == 1 else n}hold$')


def label_knob(u, label, steps=8):
    """Pages a Global Settings section to the knob labelled label (a string, or a compiled pattern matched on the normalised line),
    matched on the label's last line so a value that reads the same (FS1 Hold's VFS1) is not it; returns the knob's number."""
    want = label if isinstance(label, re.Pattern) else re.compile(re.escape(norm(label)) + '$')
    ln = u.page_until(lambda: u.find(want, (0, 186, 320, 54), columns(u.read())), steps)
    if not ln:
        raise Fail(f'no knob labelled {label!r}')
    return int(knob_under(ln.cx)[4])


def tap_colours():
    from features import tap_color
    return tuple(v.decode() for v in tap_color.SETTINGS[0].values)


@contextlib.contextmanager
def steady_tap(u):
    """Tap LED Color on Red for the with block when it is Rainbow or Random, which change the TAP ring's colour each beat, and back
    after; a build without it has the stock ring."""
    u.global_settings('Displays')
    try:
        knob = label_knob(u, TAP_LED)
    except Fail:
        knob = None
    colours = tap_colours()
    was = u.value(knob) if knob else None
    was = was if was and norm(was) in ('rainbow', 'random') else None
    try:
        if was:
            u.dial(knob, 'Red', colours)
        u.home()
        yield
    finally:
        if was:
            u.global_settings('Displays')
            u.dial(label_knob(u, TAP_LED), was, colours)
            u.home()


def steadied(fn):
    """A case run with the TAP ring on one colour (steady_tap), for a case that compares the rings."""
    def run(u):
        with steady_tap(u):
            fn(u)
    return run


def own_value(u, knob):
    """Knob 1..3's value read from its own third of the screen, enlarged: Vision may read neighbouring values as one line."""
    x0 = (knob - 1) * hm.W // 3
    return u.zoom((x0, 150, hm.W // 3, 36))


def step_to(u, knob, want, way, steps=16):
    """Turns knob 1..3 a value at a time in direction way until it reads want: an int setting steps once every 4 counts, and a turn
    of many counts in one event steps fewer times."""
    for _ in range(steps):
        if norm(own_value(u, knob)) == norm(want):
            return
        for _ in range(4):
            u.turn(f'knob{knob}', way, settle=0)
        u.s.wait(SETTLE)
    raise Fail(f'knob {knob} did not reach {want!r}; it reads {own_value(u, knob)!r}')


def other_rings(u, tap):
    """The rings now but TAP's (its index, or None), which blinks with the tempo whatever its colour."""
    return [r for k, r in enumerate(u.leds()) if k != tap]


def until_home(u, timeout=3.0):
    end = time.monotonic() + timeout
    while not u.at_home():
        if time.monotonic() > end:
            raise Fail(f'not back on the Home screen; it shows {u.read()}')


@case('global_eq', 'Long press GlobalEQ: a hold opens Global EQ with no "Assign block to FS?" and any footswitch press goes Home, '
                   'toggling nothing; a touch alone still asks')
@steadied
def t_global_eq(u):
    from features import long_press
    holds = [v.decode() for v in long_press.HOLDS[0].choices]
    u.home()
    tap = u.find(TAP, TAP_LABELS)               # a hold of TAP opens the tuner, so the case holds another footswitch
    tap = int(tap.cx // (hm.W / 3)) if tap else None
    fs = next(f'fs{k}' for k in (1, 2, 3) if k - 1 != tap)
    u.global_settings('Footswitches')
    knob = label_knob(u, hold_label(int(fs[2])))
    hold_was = u.dial(knob, 'VFS1', holds)
    fn = label_knob(u, 'VFS1')
    fn_was = own_value(u, fn)
    try:
        step_to(u, fn, 'GlobalEQ', 1)
        for leave in ('fs1', 'fs2', 'fs3'):
            u.home()
            rings = other_rings(u, tap)
            foot_hold(u, fs)
            u.see('global eq', what=f'Global EQ after a hold of {fs}')
            u.press(leave, settle=0.6)
            until_home(u)
            if other_rings(u, tap) != rings:
                raise Fail(f'leaving Global EQ with {leave} changed the rings: {rings} -> {other_rings(u, tap)}')
        u.press('view', settle=0.6)
        i = u.input
        for _ in range(8):                      # the stock prompt is only for a block a footswitch can take: not Input or Output
            i.send(i.key(fs, hx_input.PRESS, 'touch'))
            u.s.wait(hx_input.HOLD_S)
            i.send(i.key(fs, hx_input.HOLD, 'touch'))
            try:
                u.see('assign', timeout=1.5)
                asked = True
            except Fail:
                asked = False
            i.send(i.key(fs, hx_input.RELEASE, 'touch'))
            if asked:
                break
            u.turn('knob4', 1, settle=0.6)
        else:
            raise Skip(f'a touch alone on {fs} asks nothing on any block, so the Edit view check would prove nothing '
                       '(Global EQ opened and every footswitch left it)')
        u.gone('assign', timeout=8)
        flashed = []

        def look():                             # the prompt showed for a frame or two before Global EQ replaced it
            for _ in range(3):
                flashed.extend(filter(None, [u.find('assign')]))
        foot_hold(u, fs, look=look)
        if flashed:
            raise Fail(f'a hold of {fs} in the Edit view showed {flashed[0].text!r}')
        u.see('global eq', what=f'Global EQ after a hold of {fs} in the Edit view')
        u.press(fs, settle=0.6)
        until_home(u)
    finally:
        u.home()
        u.global_settings('Footswitches')
        u.dial(label_knob(u, hold_label(int(fs[2]))), hold_was, holds)
        fn = label_knob(u, 'VFS1')
        if norm(fn_was) == norm(long_press.FUNCTIONS[0].values[1].decode()):
            u.press(f'knob{fn}', settle=0.6)    # a knob press resets to the default, Stomp V1
        else:
            step_to(u, fn, fn_was, -1)
        u.home()


def bank_badge(u, img=None):
    """The Stomp bank badge right of the preset number (screen x 216..245, y 5..34: long press's BADGE_X, BADGE_Y and BADGE_SIZE):
    the pixels inside it while its white outline shows, else None. Vision rarely reads its lone letter."""
    img = u.frame() if img is None else img
    if all(u.pixels((x, 5, 2, 30), img).min() >= 128 for x in (216, 244)):
        return u.pixels((219, 8, 24, 24), img)
    return None


def until_badge(u, want, timeout=3.0):
    """Waits for want(the badge's inside, or None) to hold; returns the badge's inside."""
    end = time.monotonic() + timeout
    while True:
        now = bank_badge(u)
        if want(now):
            return now
        if time.monotonic() > end:
            raise Fail('the bank badge ' + ('is not shown' if now is None else 'did not change as expected'))


def assign_bank_b(u):
    """Puts a block of the loaded preset on bank B's first CC, unsaved, so that FlexBnk> has a bank to visit (it visits bank A and
    the banks a preset assigns anything to). Turning the block's Bypass Assign > MIDI In on in the Menu adds its MIDI CC node
    (the preset's controller list 8), and a whole-preset write moves that node to long press's BANK_CC."""
    import hx_ctl
    from features import long_press
    c = u.s.ctl
    midi_in = re.compile(r'midiin|footswin')
    for b in hx_ctl.summarize(c.get_preset()[1]):
        obj = 10 * b['path'] + b['slot'] + 1
        u.home()
        with u.s.lock:                  # the raw editor service: its calls bypass the frames' lock unless taken here
            c.ed.request(0x4e, {0x62: obj, 0x1a: 0})
        u.s.wait(0.5)
        try:
            u.press('view', settle=0.8)
            u.both_pages()
            u.see('menu', (0, 120, 160, 30), what='the Menu')
            tiles = (0, 150, 320, 90)
            for _ in range(3):
                if u.find('bypass', tiles):
                    break
                u.press('page_right')
            u.press(knob_under(u.see('bypass', tiles, what='the Bypass Assign tile in the Menu').cx), settle=0.6)
            u.page_to(midi_in)
            knob = knob_under(u.see(midi_in, (0, 185, 320, 55), what="Bypass Assign's MIDI In knob").cx)
        except Fail:
            continue                    # a block with no Bypass Assign, or a looper's, which has no MIDI In
        for _ in range(6):
            if norm(u.value(int(knob[4]))) != 'off':
                break
            u.turn(knob, 1, settle=0.4)
        if not re.fullmatch(r'v?fs\d+|cc\d+', norm(u.value(int(knob[4])))):
            u.home()                    # not MIDI In's knob after all (a wah's reads Heel Down): its change goes with the reload
            continue
        u.home()
        magic, sec = c.get_preset()
        nodes = [n for n in sec[4][8] or () if n[1].get(5) == obj]
        if not nodes:
            raise Fail(f'no MIDI CC node for block {obj} after its MIDI In was turned on')
        nodes[0][1][1] = long_press.BANK_CC
        c.set_preset_blob(hx_ctl.encode_preset(magic, sec, like=c.get_preset_blob()))
        u.s.wait(1.0)
        u.home()
        return obj
    raise Skip('the preset has no block whose Bypass Assign has a MIDI In, to put on bank B')


FS3_FUNCTIONS = ('TAP/Tunr', 'Stomp 3', 'Bank Up', 'Bank Dn', 'PresetUp', 'PresetDn', 'SnpshtUp', 'SnpshtDn', 'FS Mode>', '<FS Mode',
                 'AllBypas', 'TogglEXP')
FS3_FUNCTION = re.compile(r'(?:^|function)fs3$')  # FS3 Function's label, not Long Press's VFS3 Function before it


@contextlib.contextmanager
def tap_on_fs3(u):
    """Home in Stomp footswitch mode for the with block on a unit whose footswitch modes show no TAP/TUNER label: TAP/Tunr on FS3
    Function, so that stomp_mode finds Stomp mode by its label, and FS3 Function and the footswitch mode back after. RAM runs only,
    as a run stopped inside the block would leave the setting changed."""
    u.global_settings('Footswitches')
    was = u.dial(label_knob(u, FS3_FUNCTION), FS3_FUNCTIONS[0], FS3_FUNCTIONS)
    steps, ended = None, None
    try:
        steps = u.stomp_mode()
        yield
    except BaseException as e:
        ended = e
        raise
    finally:
        try:
            if steps is not None:
                u.restore_mode(steps)
            u.global_settings('Footswitches')
            u.dial(label_knob(u, FS3_FUNCTION), was, FS3_FUNCTIONS)
            u.home()
        except Fail as e:
            after = f' (after {type(ended).__name__}: {ended})' if ended else ''
            raise Fail(f'FS3 Function not put back to {was}: {e}{after}') from ended


@case('stomp_banks', 'Stomp banks: a preset with nothing on bank B or C shows no bank badge; with a block of the preset put on '
                     'bank B (unsaved), bank A\'s badge shows right of the preset number, a hold on FlexBnk> changes its letter, and a '
                     'second hold brings bank A back')
def t_stomp_banks(u):
    if u.in_stomp is not False:
        return stomp_banks(u)
    if not u.ram:
        raise Skip('the run found no Stomp footswitch mode (no TAP/TUNER label), and the badge shows only in Stomp and Scroll '
                   'modes, with a stomp switch among FS1..FS3; a RAM run (--ram) puts TAP/Tunr on FS3 Function to find it')
    with tap_on_fs3(u):
        stomp_banks(u)


def uses_banks(u):
    """Whether the loaded preset assigns anything to a later bank's CCs (MIDI CC nodes, the preset's controller list 8)."""
    from features import long_press
    _, sec = u.s.ctl.get_preset()
    return any(long_press.BANK_CC <= n[1].get(1, -1) < long_press.BANK_CC + 20 for n in sec[4][8] or ())


def stomp_banks(u):
    from features import long_press
    holds = [v.decode() for v in long_press.VALUES]
    at = u.preset()                            # loaded again after the case, which drops its bank B assignment
    u.home()
    tap = u.find(TAP, TAP_LABELS)               # a hold of TAP opens the tuner, so the case holds another footswitch
    tap = int(tap.cx // (hm.W / 3)) if tap else None
    fs = next(f'fs{k}' for k in (1, 2, 3) if k - 1 != tap)
    u.global_settings('Footswitches')
    hold_was = u.dial(label_knob(u, hold_label(int(fs[2]))), 'FlexBnk>', holds)
    try:
        u.home()
        if not uses_banks(u) and bank_badge(u) is not None:
            raise Fail('a bank badge shows in a preset with nothing on bank B or C')
        assign_bank_b(u)
        bank_a = until_badge(u, lambda b: b is not None)
        foot_hold(u, fs)
        until_badge(u, lambda b: b is not None and (b != bank_a).any())
        foot_hold(u, fs)
        until_badge(u, lambda b: b is not None and not (b != bank_a).any())
    finally:
        u.reload(at)
        u.global_settings('Footswitches')
        u.dial(label_knob(u, hold_label(int(fs[2]))), hold_was, holds)
        u.home()


@case('hold_blink', 'Long press blink: a hold that presses VFS1 puts the held footswitch\'s ring on the blink mode, then gives it '
                    'back lit within a second')
def t_hold_blink(u):
    from features import long_press
    holds = [v.decode() for v in long_press.HOLDS[0].choices]
    stomp = long_press.FUNCTIONS[0].values[1].decode()
    u.home()
    tap = u.find(TAP, TAP_LABELS)               # a hold of TAP opens the tuner, so the case holds another footswitch
    tap = int(tap.cx // (hm.W / 3)) if tap else None
    fs = next(f'fs{k}' for k in (1, 2, 3) if k - 1 != tap)
    k = int(fs[2]) - 1
    u.global_settings('Footswitches')
    hold_was = u.dial(label_knob(u, hold_label(int(fs[2]))), 'VFS1', holds)
    fn = label_knob(u, 'VFS1')
    fn_was = own_value(u, fn)
    try:
        if norm(fn_was) != norm(stomp):
            u.press(f'knob{fn}', settle=0.6)    # a knob press resets to the default, Stomp V1
        u.home()
        for _ in range(2):                      # twice, so the blocks on VFS1 end as they were
            before = u.leds()[k]
            if before[1] != 1:
                raise Skip(f'{fs}\'s ring is not lit ({before}), so it has nothing to blink')
            seen = []

            def look():
                end = time.monotonic() + 1.0
                while time.monotonic() < end:
                    seen.append(u.leds()[k][1])
            foot_hold(u, fs, seconds=1.3, look=look)
            if 2 not in seen:
                raise Fail(f'{fs}\'s ring never took the blink mode in {len(seen)} frames: modes {seen}')
            after = u.leds()[k]
            if after != before:
                raise Fail(f'{fs}\'s ring is {after} after the blink, {before} before')
    finally:
        u.home()
        u.global_settings('Footswitches')
        u.dial(label_knob(u, hold_label(int(fs[2]))), hold_was, holds)
        if norm(fn_was) != norm(stomp):
            step_to(u, label_knob(u, 'VFS1'), fn_was, -1)
        u.home()


@case('preset_color', 'Preset LED Color: in Preset footswitch mode the current preset\'s ring takes the colour picked in '
      'Displays, and follows a change made there')
@steadied
def t_preset_color(u):
    colours = ('Red', 'DkOrange', 'LtOrange', 'Yellow', 'Green', 'Teal', 'Blue', 'Violet', 'Pink', 'White')
    green = lambda c, mode: mode == 1 and (c >> 8 & 0xff) > 2 * max(c & 0xff, c >> 16)
    blue = lambda c, mode: mode == 1 and (c >> 16) > 2 * max(c & 0xff, c >> 8 & 0xff)
    u.global_settings('Displays')
    u.page_to('Preset')
    was = u.dial(1, 'Green', colours)
    u.home()
    presses, k = 0, None
    try:
        for _ in range(4):                      # PAGE◀ steps the footswitch mode; Preset mode lights one ring, the current preset's
            lit = [i for i, (c, mode) in enumerate(u.leds()) if mode]
            if len(lit) == 1 and green(*u.leds()[lit[0]]):
                k = lit[0]
                break
            u.press('page_left', settle=0.6)
            presses += 1
        if k is None:
            raise Fail(f'no footswitch mode lit one green ring: {u.leds()}')
        u.global_settings('Displays')
        u.page_to('Preset')
        u.dial(1, 'Blue', colours)
        u.home()
        c, _ = ring(u, k, want=blue)
        if not blue(c, 1):
            raise Fail(f'after Preset LED Color went to Blue, FS{k + 1}\'s ring is {c:06x} (0xBBGGRR)')
    finally:
        u.global_settings('Displays')
        u.page_to('Preset')
        u.dial(1, was, colours)
        u.home()
        for _ in range(presses):
            u.press('page_right', settle=0.6)


def within_flip_wait(ok):
    """Whether ok() comes true within FLIP_WAIT."""
    end = time.monotonic() + FLIP_WAIT
    while not ok():
        if time.monotonic() > end:
            return False
    return True


def snapshot_flips(u, there, back):
    """In Snapshot footswitch mode, with fs the lit footswitch and unchanged() true while the camera icon's number is as it was:
    there(fs, unchanged) must change the number, then back(fs) must bring it back."""
    u.home()
    u.press('page_left', settle=0.6)            # the footswitch mode, from Stomp to Snapshot
    try:
        lit = [k for k, (c, mode) in enumerate(u.leds()) if mode and max(c >> s & 0xff for s in (0, 8, 16)) >= LIT]
        if not lit:
            raise Fail(f'no lit snapshot footswitch: {u.leds()}')
        fs = f'fs{lit[0] + 1}'
        a = u.pixels(CAMERA)

        def unchanged():
            return np.array_equal(u.pixels(CAMERA), a)
        there(fs, unchanged)
        if not within_flip_wait(lambda: not unchanged()):
            raise Fail(f'the camera icon did not change: {fs} did not select in the other bank')
        back(fs)
        if not within_flip_wait(unchanged):
            raise Fail(f'{fs} did not bring snapshots 1..3 back')
    finally:
        u.press('page_right', settle=0.6)
        u.home()


@case('more_snapshots', 'More snapshots: in Snapshot mode, FS2 held then the lit footswitch tapped is 4..6; FS1 held and a tap, back')
def t_more_snapshots(u):
    def there(fs, unchanged):
        foot_hold(u, 'fs2', settle=0.6)         # Snapshot BankSel on Hold: the footswitches select in 4..6
        if not unchanged():
            raise Fail('the camera icon changed when FS2 was held: a hold changes no snapshot')
        foot_tap(u, fs, settle=0.6)

    def back(fs):
        foot_hold(u, 'fs1', settle=1.5)         # in 4..6: the footswitches stay on 1..3 until the tap, not just after the hold
        foot_tap(u, fs, settle=0.6)
    sel = ('Hold', 'Tap')
    u.global_settings('Footswitches')
    was = u.dial(label_knob(u, 'BankSel'), 'Hold', sel)
    try:
        snapshot_flips(u, there, back)
    finally:
        u.global_settings('Footswitches')
        u.dial(label_knob(u, 'BankSel'), was, sel)
        u.home()


@case('more_snapshots_c', 'More snapshots: in Snapshot mode, FS3 held then the lit footswitch tapped is 7..9; FS1 held and a tap, '
      'back')
def t_more_snapshots_c(u):
    sel = ('Hold', 'Tap')
    u.global_settings('Footswitches')
    was = u.dial(label_knob(u, 'BankSel'), 'Hold', sel)
    try:
        bank_c_flips(u)
    finally:
        u.global_settings('Footswitches')
        u.dial(label_knob(u, 'BankSel'), was, sel)
        u.home()


def bank_c_flips(u):
    """On Hold, in Snapshot mode: FS2 held and the lit footswitch tapped draws 4..6 in the camera icon; FS3 held and a tap then
    draws a number unlike 4..6's and 1..3's, so a bank C taken for bank B fails; FS1 held and a tap, back to 1..3."""
    def there(fs, unchanged):
        foot_hold(u, 'fs2', settle=0.6)
        foot_tap(u, fs, settle=0.6)
        if not within_flip_wait(lambda: not unchanged()):
            raise Fail(f'the camera icon did not change: {fs} did not select in 4..6 after FS2 was held')
        b = u.pixels(CAMERA)
        foot_hold(u, 'fs3', settle=0.6)         # Snapshot BankSel on Hold: the footswitches select in 7..9
        if not np.array_equal(u.pixels(CAMERA), b):
            raise Fail('the camera icon changed when FS3 was held: a hold changes no snapshot')
        foot_tap(u, fs, settle=0.6)
        if not within_flip_wait(lambda: not np.array_equal(u.pixels(CAMERA), b)):
            raise Fail(f'the camera icon kept 4..6: {fs} did not select in 7..9 after FS3 was held')

    def back(fs):
        foot_hold(u, 'fs1', settle=1.5)
        foot_tap(u, fs, settle=0.6)
    snapshot_flips(u, there, back)


@case('more_snapshots_tap', 'More snapshots, Snapshot BankSel on Tap: in Snapshot mode the lit footswitch again flips to 4..6 '
      'and back')
def t_more_snapshots_tap(u):
    sel = ('Hold', 'Tap')
    u.global_settings('Footswitches')
    was = u.dial(label_knob(u, 'BankSel'), 'Tap', sel)
    try:
        snapshot_flips(u, lambda fs, unchanged: foot_tap(u, fs, settle=0.6), lambda fs: foot_tap(u, fs, settle=0.6))
    finally:
        u.global_settings('Footswitches')
        u.dial(label_knob(u, 'BankSel'), was, sel)
        u.home()


LIT_NAMES = ('Alpha', 'Bravo', 'Charlie', 'Delta', 'Echo', 'Foxtrot')    # snapshots 1..6, named so Vision reads FS1's label
LIT_CALLS = (1, 2, 0)               # the bank's snapshot each one's FS1 Press calls: 1 -> 2 -> 3 -> 1
FS1_LABEL = (0, 130, 106, 60)       # Home's FS1 label column
SLOT_TITLE = (0, 118, 320, 34)      # the Command Center's selected slot, "Instant 1" .. "Footswitch 5", "EXP 1"
COMMAND = re.compile(r'^(com-?)?mand$')    # the Command knob's label, drawn on two lines, "Com-" and "mand"


def turn_to(u, knob, want, steps=40):
    """Turns knob 1..3 a click at a time until its value matches want (a compiled pattern on the normalised value), right first,
    then left: a Command Center value takes about 3 clicks."""
    for way in (1, -1):
        for _ in range(steps):
            if want.search(norm(u.value(knob))):
                return
            u.turn(f'knob{knob}', way, settle=0.3)
    raise Fail(f'knob {knob} never read {want.pattern!r}; it reads {u.value(knob)!r}')


def command_center_fs1(u):
    """The Menu's Command Center on its Footswitch 1 slot, the Upper Knob a slot a click (a single many-click turn stalled the run)."""
    u.home()
    u.both_pages()
    u.see('menu', (0, 120, 160, 30), what='the Menu')
    tiles = (0, 150, 320, 90)
    for _ in range(3):
        if u.find('command', tiles):
            break
        u.press('page_right')
    else:
        raise Fail('no Command Center in the Menu')
    u.press(knob_under(u.see('command', tiles).cx), settle=0.6)
    want = re.compile(r'footswitch1$')
    for way in (1, -1):
        for _ in range(16):
            if u.find(want, SLOT_TITLE):
                return
            u.turn('knob4', way, settle=0.3)
    raise Fail(f'no Footswitch 1 slot in the Command Center; it shows {u.read()}')


def set_fs1_snapshot(u, n):
    """In the snapshot playing, FS1's Command Center command becomes Snpsht with Press calling the bank's snapshot n (1..3)."""
    command_center_fs1(u)
    turn_to(u, label_knob(u, COMMAND), re.compile(r'snpsht'))
    turn_to(u, label_knob(u, 'Press'), re.compile(rf'snap{n}$'))
    u.home()


@case('cc_snap_lit', 'Lit Snapshot Switches: FS1 with a Command Center Snpsht cycling 1 -> 2 -> 3 shows the snapshot playing on '
      'its label, in 1..3 and in 4..6')
def t_cc_snap_lit(u):
    start = u.preset()                  # the Command Center, the names and bank B all go with a reload of the saved preset
    ctl = u.s.ctl
    try:
        for bank in (0, 3):
            for i in range(bank, bank + 3):
                ctl.snap_select(i)      # 3 makes bank B
                ctl.snap_rename(i, LIT_NAMES[i])
                u.s.wait(0.5)
                set_fs1_snapshot(u, LIT_CALLS[i - bank] + 1)
            ctl.snap_select(bank)
            u.s.wait(0.5)
            u.home()
            i = bank
            for _ in range(4):
                u.see(LIT_NAMES[i], FS1_LABEL, what=f'{LIT_NAMES[i]} (snapshot {i + 1}, playing) on FS1\'s label')
                nxt = bank + LIT_CALLS[i - bank]
                if u.find(LIT_NAMES[nxt], FS1_LABEL):
                    raise Fail(f'FS1\'s label shows {LIT_NAMES[nxt]}, the snapshot its press calls, as stock does')
                foot_tap(u, 'fs1', settle=0.8)
                now = ctl.snap_banks()['current']
                if now != nxt:
                    raise Fail(f'FS1 selected snapshot {now + 1}, not {nxt + 1}: the press must work as stock')
                i = nxt
    finally:
        u.reload(start)


@case('metronome', 'Metronome: Volume/Pan > Metronome > Metronome adds the block, Time 1/4, Level -14.0 dB, Accent Off')
def t_metronome(u):
    at = u.preset()
    try:
        u.empty_slot()
        u.press('knob5', settle=0.8)
        u.browse('Volume/Pan', 'Metronome', 'Metronome')
        u.see('metronome', (0, 115, 320, 30), what='the Metronome block in the Edit view')
        for knob, want in ((1, '1/4'), (2, '-14.0dB'), (3, 'Off')):
            if norm(u.value(knob)) != norm(want):
                raise Fail(f'knob {knob} reads {u.value(knob)!r}, not {want!r}')
    finally:
        u.reload(at)


def teal(c):
    """A ring colour (0xBBGGRR) is the Volume blocks' teal, lit or dim: green and blue well above red. White and grey are not."""
    r, g, b = c & 0xff, c >> 8 & 0xff, c >> 16
    return min(g, b) > 2 * r and max(g, b) >= 0x10


def ring(u, k, timeout=3.0, want=None):
    """FS k+1's ring (colour, mode), waiting up to timeout for one want(colour, mode) accepts."""
    end = time.monotonic() + timeout
    while True:
        c, mode = u.leds()[k]
        if want is None or want(c, mode) or time.monotonic() > end:
            return c, mode
        u.s.wait(0.1)


@case('metronome_bypass', 'Metronome in Bypass Assign: MIDI In shows and moves off Off, the footswitch knob leaves None, and the '
      'footswitch\'s ring is teal and toggles the block')
def t_metronome_bypass(u):
    at = u.preset()
    try:
        u.empty_slot()
        u.press('knob5', settle=0.8)
        u.browse('Volume/Pan', 'Metronome', 'Metronome')
        u.see('metronome', (0, 115, 320, 30), what='the Metronome block in the Edit view')
        u.both_pages()
        u.see('menu', (0, 120, 160, 30), what='the Menu')
        tiles = (0, 150, 320, 90)
        for _ in range(3):
            if u.find('bypass', tiles):
                break
            u.press('page_right')
        ln = u.see('bypass', tiles, what='the Bypass Assign tile in the Menu')
        u.press(knob_under(ln.cx), settle=0.6)
        u.page_to('switch')                     # page 1 has Switch, page 2 MIDI In
        none = u.see('none', (0, 150, 320, 36), what='the footswitch knob on None')
        fk = int(knob_under(none.cx)[4])
        fs = ''
        for _ in range(6):                      # a count at a time: knob counts are finer than a value
            u.turn(f'knob{fk}', 1, settle=0.3)
            fs = norm(u.value(fk))
            if fs != 'none':
                break
        m = re.fullmatch(r'fs([1-5])', re.sub(r'(?<=^fs)[tli|]$', '1', fs))     # Vision reads FS1 as FST
        if not m:
            raise Fail(f'the footswitch knob reads {fs!r}, not FS1..FS5')
        midi_in = re.compile(r'midiin|footswin')
        u.page_to(midi_in)
        mk = int(knob_under(u.see(midi_in, (0, 185, 320, 55), what='Bypass Assign\'s MIDI In knob').cx)[4])
        for _ in range(6):
            u.turn(f'knob{mk}', 1, settle=0.3)
            if norm(u.value(mk)) != 'off':
                break
        else:
            raise Fail('MIDI In stays on Off')
        u.home()
        k = int(m.group(1)) - 1
        if k > 2:
            raise Skip(f'the Metronome took FS{k + 1}, which has no ring')
        c, mode = ring(u, k, want=lambda c, mode: teal(c))
        if not teal(c):
            raise Fail(f'FS{k + 1}\'s ring is {c:06x} (0xBBGGRR), not teal')
        u.press(f'fs{k + 1}', settle=0.6)
        toggled = ring(u, k, want=lambda c2, m2: (c2, m2) != (c, mode))
        if toggled == (c, mode):
            raise Fail(f'FS{k + 1} did not toggle the Metronome: its ring stayed {c:06x}, mode {mode}')
        u.press(f'fs{k + 1}', settle=0.6)
        u.press('page_left', settle=0.6)        # Snapshot mode and back to Stomp: the rings are drawn again
        u.press('page_right', settle=0.6)
        c, _ = ring(u, k, want=lambda c, mode: teal(c))
        if not teal(c):
            raise Fail(f'after a footswitch mode round trip FS{k + 1}\'s ring is {c:06x}, not teal')
    finally:
        u.reload(at)


@case('nam','NAM A2 Lite: Amp > NAM > NAM A2 Lite adds the block; its Model knob reads a whole number')
def t_nam(u):
    at = u.preset()
    try:
        u.empty_slot()
        u.press('knob5', settle=0.8)
        u.browse('Amp', 'NAM', 'NAM A2 Lite')
        u.page_to('Model')
        model = ''
        for _ in range(40):                     # to two digits: Vision does not read a lone one
            model = u.zoom((0, 150, hm.W // 3, 36))
            if len(norm(model)) >= 2:
                break
            u.turn('knob1', 1, settle=0.3)
        if not re.fullmatch(r'\d{2,3}', norm(model)):
            raise Fail(f'Model reads {model!r}, not a whole number')
    finally:
        u.reload(at)


@case('gr', 'GR meter: Dynamics > Mono > Deluxe Comp has Mtr Pos (Middle), Mtr Dir (Normal) and the meter\'s size knob')
def t_gr(u):
    at = u.preset()
    try:
        u.empty_slot()
        u.press('knob5', settle=0.8)
        u.browse('Dynamics', 'Mono', 'Deluxe Comp')
        u.page_to('Mtr Pos')
        for knob, want in ((2, 'Middle'), (3, 'Normal')):
            if norm(u.value(knob)) != norm(want):
                raise Fail(f'knob {knob} reads {u.value(knob)!r}, not {want!r}')
        u.page_to(re.compile(r'mtr(thk|size)'))
    finally:
        u.reload(at)


VOLUME_CONTROLS = re.compile(r'volume(controls)?$')
VOLUME_VALUES = ('Phones', 'Main+HP', 'Off')


@case('volume_off', 'Volume Off: Ins/Outs > Volume Controls reads Phones, Main+HP or Off and turns to each')
def t_volume_off(u):
    u.global_settings('Ins/Outs')
    knob = label_knob(u, VOLUME_CONTROLS)
    was = u.dial(knob, 'Off', VOLUME_VALUES)
    try:
        for want in VOLUME_VALUES:
            u.dial(knob, want, VOLUME_VALUES)
    finally:
        u.dial(knob, was, VOLUME_VALUES)
        u.home()


def run(names=None, record=None, stop=False, ram=False):
    results = []
    with hm.Session(window=False, record=record, render=False) as s:
        Fail.session = s
        u = Unit(s)
        s.wait(0.5)
        u.start = u.saved()
        try:
            mode = u.stomp_mode()
        except Fail as e:
            mode = None
            os.write(1, f'WARN  {"footswitch mode":16s} {e}\n'.encode())
        u.in_stomp = mode is not None
        u.ram = ram
        try:
            for name, what, fn in CASES:
                if names and name not in names:
                    continue
                t0 = time.monotonic()
                try:
                    fn(u)
                    status, why = 'PASS', ''
                except Skip as e:
                    status, why = 'SKIP', str(e)
                except Exception as e:  # noqa: BLE001 (every failure is reported, the run goes on)
                    status, why = 'FAIL', str(e) if isinstance(e, Fail) else traceback.format_exc(limit=3)
                    shot = e.screen if isinstance(e, Fail) and e.screen is not None else s.last
                    with open(os.path.join(OUT, f'{name}.png'), 'wb') as f:
                        f.write(hm.png(shot, SCALE))
                    try:
                        u.home()
                        if mode is not None:
                            u.stomp_mode()      # a case that failed in another footswitch mode
                    except Fail:
                        pass
                results.append({'case': name, 'status': status, 'why': why, 'seconds': round(time.monotonic() - t0, 1)})
                os.write(1, f'{status}  {name:16s} {why}\n'.encode())
                if stop and status == 'FAIL':
                    break
        finally:
            if mode is not None:
                try:
                    u.restore_mode(mode)
                except Fail as e:
                    os.write(1, f'WARN  {"footswitch mode":16s} not put back: {e}\n'.encode())
        if u.start and not u.saved():
            u.reload(u.start)                   # the preset as saved, as the run found it
        u.ocr.stdin.close()
        Fail.session = None
    with open(os.path.join(OUT, 'report.json'), 'w') as f:
        json.dump(results, f, indent=1)
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description='Test each HXtra feature on the running HX Stomp (HX_SCREEN_MIRROR=1 HX_USB_INPUT=1).')
    ap.add_argument('--only', help='cases, comma-separated')
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--record', help='record the run as build/recordings/<name>.mov')
    ap.add_argument('-x', '--stop', action='store_true', help='stop at the first failure')
    ap.add_argument('--ram', action='store_true', help='the unit runs a RAM boot: a case may change a Global Setting it needs '
                    'set up, which a stopped run would leave changed')
    args = ap.parse_args(argv)
    if args.list:
        for name, what, _ in CASES:
            print(f'{name:16s} {what}')
        return 0
    names = set(args.only.split(',')) if args.only else None
    unknown = (names or set()) - {n for n, _, _ in CASES}
    if unknown:
        sys.exit(f'hx_devtest: no case {", ".join(sorted(unknown))}')
    record = os.path.join(hm.RECORDINGS, args.record + '.mov') if args.record and os.sep not in args.record else args.record
    results = run(names, record, args.stop, args.ram)
    failed = [r['case'] for r in results if r['status'] == 'FAIL']
    print(f'{len(results) - len(failed)} of {len(results)} passed or skipped' + (f'; failed: {", ".join(failed)}' if failed else ''))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())

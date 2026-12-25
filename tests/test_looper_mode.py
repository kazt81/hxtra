"""tools/features/looper_mode.py and src/m4/looper_mode.s: the router (entry, the events the mode takes, exit) and the engine (the
layout's actions and guards) run in unicorn behind long_press.s's lp_event, against a fake stock handler whose press walks the
bypass lists through lm_walk_test, and stubbed looper verbs that move the looper's bytes as the stock ones do; the browser lists
and the firmware it builds."""
import os
import struct
import types

import pytest

import features
import image_store
import patch_amp as pa
import patch_menu as pm
import setting_ids
from features import blocks_off, bpm, long_press, looper_mode
from firmware import assert_virtual, branch_target, built, built_e0, reader, stock_e0, stock_entry
from test_long_press import (CLICK, EVENT, FS_MODE, GUARD, HOLD, HOME_VIEW, LISTS, NODES, OBJ, PRESS, RELEASE, STOCK, TONE,
                             TONE_OF, TOUCHED, TUNER_VIEW, Handler)

MODS = features.load()
IDS = setting_ids.by_name()
ON = ('long_press', 'looper_mode')
LM_CODE = 0x28e70000
WALKER = 0x28710000                 # the fake walk alone, for lm_walk_test's own tests
L = 0x281298dc                      # the looper object
DSP_STATE, GATE = 0x2843ebb0 + 8, 0x281f71f4
LOOPER_OF, US, OBJECT_OF, SLEEP = 0x28d9609c, 0x28da6458, 0x28d96114, 0x28e24c58
PRESET_LOOPER, BLOCK_COLOUR, RING_RGB, SET_BYPASS = 0x28e04494, 0x28e0f0ec, 0x28db7e1c, 0x28e0f884
REFRESH, LED_LOOPER, FS_FUNCTIONS = 0x28dd0b3c, 0x28dd7270, 0x28dd24dc
RGB = 0x28650000
VERBS = {0x28de77b8: 'rec', 0x28de7b24: 'overdub', 0x28de7c34: 'play', 0x28de7cf0: 'stop', 0x28de7da0: 'once',
         0x28de7e44: 'undo', 0x28de7f14: 'speed'}
STATE, LOOP, HALF, UNDOING, UNDOABLE, SECOND, DEFERRED, REDO, MODEL = 0x56, 0x60, 0x61, 0x63, 0x64, 0x68, 0x6c, 0x6d, 0x7a
WALKED = (152, 153, 570, 571, 616, 617)     # the preset IDs whose node the stock walk tests with the Shuffling Looper test
SIX, OTHER = 0x5006, 0x5007         # blocks: a 6 Switch Looper, another
LOOPER_VALUE = long_press.LOOPER_VALUE
MS = 1000
# the fake stock handler: push.w {r4, r5, r9, lr}; sub sp, #16; next: cbz r5, done; blx r3; tested: b next; done: add sp, #16;
# pop.w {r4, r5, r9, pc}. At next the test sets r5 and, for a walk test, r0, r3, r4, r9 and [sp, #0xf] as the walk has them.
FAKE_WALK = bytes.fromhex('2de93042 84b0 0db1 9847 fce7 04b0 bde83082')
NEXT, TESTED = 6, 10
# lm_data
D_ON, D_REQ, D_OWN, D_LEFT, D_REQ_BLOCK, D_EXIT_REASON, D_T_REQ, D_UNDO_ST, D_ENTRY_K, D_SEQ = (
    0, 1, 2, 7, 8, 35, 40, 46, 49, 57)
D_LAST_KEY, D_RING_KEY, D_RESEND, D_BEAT_SEEN, D_RUN_SEEN, D_LOADED = 76, 80, 81, 82, 83, 62
# the display: the Home view and its label widgets, the setters, the rings
HOME_OF, HOME = 0x28d960f4, 0x2812a0c8
LABELS, MODE_LAYOUT, REPAINT, BUILDER = 0x28dc853c, 0x28dc87cc, 0x28db8508, 0x28dc7e80
SETTERS = {0x28e24a68: 'pos', 0x28e24a28: 'colour', 0x28e24bc8: 'visible', 0x28e24c18: 'image', 0x28e24a98: 'shown'}
SET_TEXT, STRLEN = 0x28e24bc0, 0x28daad1c
LABEL_X, XS = 0x28e3ab94, (53, 160, 267)
LINE1, LINE2, NUMBER, ICON, IMAGES = 0x64, 0xf4, 0x1ec, 0x3f4, (0x2b0, 0x31c, 0x388, 0x460, 0x4cc)
RING_COLOUR, RING_MODE, RING_PERIOD = 0x28db81fc, 0x28db8260, 0x28db8138
RING_TX, RING_TX_FREE = 0x281ced64, 0x28db9a58
BEAT_TEST, THIS_PASS, LAST_TURN = 0x28d96838, 0x281cd070, 0x281cd074
BRIGHTNESS = 25
BUILT = 0x28e7e000                  # the label builder's chain cave
RED, ORANGE, GREEN, WHITE, YELLOW, GREY = 0xff0000, 0xff5a18, 0x43ff40, 0xffffff, 0xffd200, 0x808080
FREE, DOWN, ENTERING, CLICKWAIT, HELD1, MUTED = 0, 1, 2, 3, 0x20, 0x40
BY_FS3, BY_MODE, BY_TUNER, NO_SIX, SAME_SWITCH = 1, 2, 3, 4, 5
# class: (the looper's state, LOOP)
CLASSES = {'E': (0, 0), 'S': (0, 1), 'R': (2, 1), 'P': (1, 1), 'O': (3, 1), 'Q': (5, 1), 'QO': (6, 1), 'X': (4, 1)}


class Mode(Handler):
    """lp_event in a build with the looper mode: what reaches the stock handler, the verbs the looper got and the LED refreshes."""
    STAND_INS = True                # the verbs: stand-ins that log their name (StockVerbs runs the stock ones)

    def assemble(self, m4emu):
        self.lm_code, self.lm = m4emu.assemble(looper_mode.MODULE, MODS, IDS, on=ON)
        return m4emu.assemble('src/m4/long_press.s', MODS, IDS, on=ON, inc={
            'long_press.inc': long_press.long_press_inc(looper=pm.Module(LM_CODE, self.lm))})

    def __init__(self, m4emu):
        super().__init__(m4emu)
        import unicorn
        self.m.load(LM_CODE, self.lm_code)
        self.m.load(STOCK, FAKE_WALK)
        self.m.load(WALKER, FAKE_WALK)
        for base in (STOCK, WALKER):
            self.m.uc.hook_add(unicorn.UC_HOOK_CODE, self._next, begin=base + NEXT, end=base + NEXT)
            self.m.uc.hook_add(unicorn.UC_HOOK_CODE, self._tested, begin=base + TESTED, end=base + TESTED)
        self.t, self.verbs, self.refuse, self.refreshes, self.confirms = 1_000_000_000, [], set(), [], 0
        self.pending, self.walked, self.walk_sees = [], [], {}     # walk tests to run, their results; block -> the ID the walk sees
        self.tuner_closes = True        # a press while the tuner shows closes it and does nothing else
        self.preset = (0, 152, SIX)     # the preset looper lookup: its return, the model at info + 1, the ref
        self.led = 0
        self.m.stub(US, lambda m: m.reg('r0', self.t))
        self.m.stub(LOOPER_OF, lambda m: m.reg('r0', L))
        self.m.stub(OBJECT_OF, lambda m: m.reg('r0', OBJ))
        if self.STAND_INS:
            for at, name in VERBS.items():
                self.m.stub(at, lambda m, name=name: self._verb(m, name))
        self.while_sleep = None         # run in the sleep, as another task would
        self.m.stub(SLEEP, self._sleep)
        self.m.stub(PRESET_LOOPER, self._preset_looper)
        self.m.stub(BLOCK_COLOUR, lambda m: m.u8(m.reg('r3'), 9))
        self.m.write(RGB, bytes([0x11, 0x22, 0x33]))
        self.m.stub(RING_RGB, lambda m: (self.order.append(('rgb', m.reg('r0'), m.reg('r1'))), m.reg('r0', RGB)))
        self.set_result = 0
        self.m.stub(SET_BYPASS, lambda m: (self.order.append(('set', m.reg('r1'), m.reg('r2'), m.reg('r3'))),
                                           m.reg('r0', self.set_result & 0xffffffff)))
        self.m.stub(REFRESH, self._refresh)
        self.m.stub(LED_LOOPER, lambda m: m.reg('r0', self.led))
        self.m.stub(FS_FUNCTIONS)
        self.ui, self.leds, self.refreshed_at = [], [], []
        self.m.stub(HOME_OF, lambda m: m.reg('r0', HOME))
        labels = pm.Asm(LABELS)         # the label layout: the builder, through its chain cave, for k = 0, 1, 2
        labels.h(0xb510, 0x4604)        # push {r4, lr}; mov r4, r0
        for k in range(3):
            labels.h(0x4620, 0x2100 | k)    # mov r0, r4; movs r1, #k
            labels.bl(BUILT)
        labels.h(0xbd10)                # pop {r4, pc}
        self.m.stub(LABELS, lambda m: self.ui.append(('labels', m.reg('r0'))), code=labels.bytes())
        self.m.load(BUILT, pm.chain_cave(BUILT, BUILDER, [], [LM_CODE + self.lm['lm_label']]))
        self.m.stub(BUILDER, lambda m: self.ui.append(('build', m.reg('r0'), m.reg('r1'))))
        self.m.stub(MODE_LAYOUT, lambda m: (self.ui.append(('layout', m.reg('r0'), m.reg('r1'))), self.order.append(('layout',))))
        self.m.stub(REPAINT, lambda m: self.ui.append(('repaint', m.reg('r0'), m.reg('r1'))))
        for at, name in SETTERS.items():
            self.m.stub(at, lambda m, name=name: self.ui.append(
                (name, m.reg('r0') - HOME, m.reg('r1'), m.reg('r2')) if name == 'pos' else (name, m.reg('r0') - HOME, m.reg('r1'))))
        self.m.stub(SET_TEXT, lambda m: self.ui.append(('text', m.reg('r0') - HOME, m.read(m.reg('r1'), m.reg('r2')).decode())))
        self.m.stub(STRLEN, lambda m: m.reg('r0', m.read(m.reg('r0'), 64).index(b'\0')))
        self.m.write(LABEL_X, struct.pack('<3I', *XS))
        self.while_led = None
        for at, name in ((RING_COLOUR, 'colour'), (RING_MODE, 'mode'), (RING_PERIOD, 'period')):
            self.m.stub(at, lambda m, name=name: self._led(name, m))
        self.m.stub(BEAT_TEST, lambda m: m.reg('r0', 1))
        self.tx_free = 80               # the ring messages' I2C buffer's free bytes: a number, or one per read
        self.m.stub(RING_TX_FREE, self._tx_free)
        self.settings[BRIGHTNESS] = 1
        self.dsp(True)
        self.model(152)
        self.looper('E')

    def _tx_free(self, m):
        assert m.reg('r0') == RING_TX
        m.reg('r0', self.tx_free.pop(0) if isinstance(self.tx_free, list) else self.tx_free)

    def _led(self, name, m):
        self.leds.append((name, m.reg('r0'), m.reg('r1')))
        if self.while_led:
            self.while_led()

    def _refresh(self, m):
        self.refreshes.append((m.reg('r0'), m.reg('r1'), self.data(D_ON)))
        self.refreshed_at.append(len(self.leds))

    def _sleep(self, m):
        self.verbs.append(('sleep', m.reg('r0')))
        if self.while_sleep:
            self.while_sleep()

    def _verb(self, m, name):
        assert m.reg('r0') == L
        assert self.l8(DEFERRED) == 0, 'every verb clears the deferred overdub first'
        self.verbs.append(name)
        s, loop = self.l8(STATE), self.l8(LOOP)
        if name in self.refuse:
            return
        if name == 'rec' and s == 0:
            self.l8(UNDOABLE, 0), self.l8(LOOP, 1), self.l8(REDO, 1), self.l8(STATE, 2)
        elif name == 'overdub' and s in (1, 2, 3, 5, 6):
            self.l8(UNDOABLE, 1), self.l8(REDO, 1), self.l8(STATE, {1: 3, 2: 3, 3: 1, 5: 6, 6: 5}[s])
        elif name == 'play' and (s in (2, 3, 5, 6) or (s == 0 and loop)):
            self.l8(STATE, 1)
        elif name == 'stop':
            self.l8(STATE, 0)
        elif name == 'once' and (s in (1, 2, 3, 5) or (s == 0 and loop)):
            self.l8(STATE, 6 if s == 3 else 5)
        elif name == 'undo':
            if self.l8(UNDOABLE) and s in (0, 1, 3, 5):
                self.l8(STATE, 1 if s == 3 else s), self.l8(UNDOING, 1)
            self.l8(REDO, self.l8(REDO) ^ 1)
        elif name == 'speed':
            self.l8(HALF, self.l8(HALF) ^ 1)

    def _preset_looper(self, m):
        self.confirms += 1
        ret, model, ref = self.preset
        if ret >= 0:
            m.write(m.reg('r2') + 1, struct.pack('<H', model))
            m.u32(m.reg('r1'), ref)
        m.reg('r0', ret)

    def _stock(self, m):
        super()._stock(m)
        _, code, kind = self.seen[-1]
        k = code - 12
        if 0 <= k < 5 and kind == PRESS:
            if self.view == TUNER_VIEW and self.tuner_closes:
                self.view = HOME_VIEW
                return
            m.u8(OBJ + 0x78 + k, 1)
            self.pending += self.walks(k)
        elif 0 <= k < 5 and kind == RELEASE:
            m.u8(OBJ + 0x78 + k, 0)
        elif 0 <= code - 9 < 3 and kind == PRESS and not m.read(OBJ + 0x78 + code - 9, 1)[0]:
            m.u8(OBJ + TOUCHED + code - 9, 1)

    def walks(self, k):
        """(preset ID, k, node) of each node of footswitch k's list the stock walk tests."""
        head, out = 0x28128b4c + 0x20 * (k + 1), []
        node = self.m.u32(head)
        while node != head:
            block = self.m.u32(node + 0xc)
            model = self.walk_sees.get(block, self.models.get(block))
            if self.m.read(node + 9, 1)[0] == 1 and model in WALKED:
                out.append((model, k, node))
            node = self.m.u32(node)
        return out

    def _next(self, uc, addr, size, data):
        if not self.pending:
            self.m.reg('r5', 0)
            return
        model, k, node = self.pending.pop(0)
        self.m.u8(self.m.reg('sp') + 0xf, k)
        for r, v in (('r0', model), ('r3', LM_CODE + self.lm['lm_walk_test'] | 1), ('r4', node), ('r9', OBJ), ('r5', 1)):
            self.m.reg(r, v)

    def _tested(self, uc, addr, size, data):
        self.walked.append(self.m.reg('r0'))

    def walk(self, k, model, pressed=True):
        """lm_walk_test as the walk calls it for footswitch k's first node, of a block with preset ID model -> its r0s."""
        self.blocks(k, (1, OTHER))
        self.m.u8(OBJ + 0x78 + k, int(pressed))
        self.pending, self.walked = [(model, k, NODES + 0x400 * k)], []
        self.m.call(WALKER)
        return self.walked

    def data(self, off, value=None):
        at = LM_CODE + self.lm['lm_data'] + off
        if value is None:
            return self.m.read(at, 1)[0]
        self.m.u8(at, value)

    def l8(self, off, value=None):
        if value is None:
            return self.m.read(L + off, 1)[0]
        self.m.u8(L + off, value)

    def looper(self, cls, undoable=None):
        s, loop = CLASSES[cls]
        self.l8(STATE, s)
        self.l8(LOOP, loop)
        if undoable is not None:
            self.l8(UNDOABLE, undoable)

    def model(self, pid):
        self.m.write(L + MODEL, struct.pack('<H', pid))

    def dsp(self, ready):
        self.m.u8(DSP_STATE, 2 if ready else 1)

    def after(self, us):
        self.t += us

    def tick(self):
        self.m.call(LM_CODE + self.lm['lm_tick'], EVENT, OBJ)

    def six_on(self, k, block=SIX, off=True):
        """A 6 Switch Looper's block on footswitch k, off unless off is False."""
        self.blocks(k, (1, block))
        self.models[block] = 152
        self.bypassed[block] = int(off)

    def enter(self, k=1):
        """Into the mode by a press of a 6 Switch Looper on footswitch k (FS2), its release and click; then 1 s on."""
        self.six_on(k)
        self.run((12 + k, PRESS), (12 + k, RELEASE), (12 + k, CLICK))
        assert self.data(D_ON) == 1
        self.verbs.clear()
        self.after(1_000 * MS)

    def own(self, k):
        return self.data(D_OWN + k)

    def call(self, sym, *args):
        return self.m.call(LM_CODE + self.lm[sym], *args)

    def widgets(self):
        """Each label widget's state the setters left: {offset from the Home view: {setter: its last value}}."""
        w = {}
        for call in self.ui:
            if call[0] in ('pos', 'colour', 'text', 'visible', 'image', 'shown'):
                w.setdefault(call[1], {})[call[0]] = call[2:] if call[0] == 'pos' else call[2]
        return w

    def label(self, k):
        """Footswitch k's label as the setters left it: (line 1, line 2, icon), a line (text, colour) or None when hidden."""
        w = self.widgets()

        def line(off):
            x = w.get(off + 0x30 * k, {})
            return (x['text'], x['colour']) if x.get('visible') else None
        icon = w.get(ICON + 0x24 * k, {})
        return line(LINE1), line(LINE2), icon.get('image') if icon.get('shown') else None

    def relabel(self):
        self.ui.clear()
        self.leds.clear()
        self.call('lm_relabel')

    def steps(self, k, *steps):
        """Footswitch k's events and ticks: (press | release | click | hold | tick, microseconds from now)."""
        start = self.t
        kinds = {'press': PRESS, 'release': RELEASE, 'click': CLICK, 'hold': HOLD}
        for step, when in steps:
            self.t = start + when
            if step == 'tick':
                self.tick()
            else:
                self.event(12 + k, kinds[step])


@pytest.fixture
def mode(m4emu):
    return Mode(m4emu)


# The router

@pytest.mark.parametrize('model, result', [(570, 1), (571, 1), (616, 1), (617, 1), (181, 0), (504, 0)])
def test_walk_test_hands_other_ids_to_the_stock_shuffling_test(mode, model, result):
    assert mode.walk(1, model) == [result], 'back in the walk with its answer'
    assert mode.m.calls(0x28de779c)[-1][0] == model
    assert mode.data(D_REQ) == 0


@pytest.mark.parametrize('model', [152, 153])
def test_a_pressed_6sl_asks_for_the_mode_with_its_switch_and_block_and_falls_through(mode, model):
    assert mode.walk(3, model) == [0], 'no Shuffling Looper: the walk goes on as stock, past the toggle'
    assert (mode.data(D_REQ), mode.m.u32(LM_CODE + mode.lm['lm_data'] + D_REQ_BLOCK)) == (4, OTHER)
    assert mode.m.u32(LM_CODE + mode.lm['lm_data'] + D_T_REQ) == mode.t


def test_a_momentary_release_walk_asks_for_nothing(mode):
    assert mode.walk(3, 152, pressed=False) == [0]
    assert mode.data(D_REQ) == 0


def test_entry_turns_an_off_block_on_lit_on_every_footswitch_under_the_widget_lock(mode):
    mode.six_on(1)
    mode.blocks(4, (1, OTHER), (1, SIX))
    mode.order.clear()
    seen, _ = mode.run((13, PRESS))
    assert seen == [(13, PRESS)] and mode.walked == [0]
    assert mode.data(D_ON) == 1 and mode.data(D_REQ) == 0 and mode.data(D_ENTRY_K) == 1
    turned = [o for o in mode.order if o[0] in ('wlock', 'wunlock', 'set', 'rgb')]
    assert turned == [('wlock',), ('rgb', 9, 1), ('rgb', 9, 1), ('set', SIX, 0, 1), ('wunlock',)]
    for k, i in ((1, 0), (4, 1)):
        assert mode.m.read(NODES + 0x400 * k + 0x40 * i + 0x20, 4) == bytes([1, 0x11, 0x22, 0x33])
    assert mode.m.read(NODES + 0x400 * 4 + 0x20, 1) == b'\0', 'another block on the footswitch stays as it was'
    assert mode.refreshes == [(OBJ, 1, 0)], 'the LEDs refresh once, before the mode is on'
    assert mode.verbs == [] and mode.own(1) == ENTERING


def test_entry_leaves_an_on_block_alone(mode):
    mode.six_on(1, off=False)
    mode.run((13, PRESS))
    assert mode.data(D_ON) == 1
    assert not [o for o in mode.order if o[0] in ('set', 'wlock', 'rgb')] and mode.refreshes == []


def test_entry_clears_the_touched_flags(mode):
    mode.six_on(1)
    for off in (0x70, TOUCHED, TOUCHED + 1, TOUCHED + 2):
        mode.m.u8(OBJ + off, 1)
    mode.run((13, PRESS))
    assert mode.m.read(OBJ + TOUCHED, 3) == bytes(3) and mode.m.read(OBJ + 0x70, 1) == b'\0'


@pytest.mark.parametrize('why', ['tuner', 'scroll', 'preset', 'snapshot', 'no info', 'not a 6sl'])
def test_no_entry_with_the_tuner_outside_stomp_mode_or_when_the_block_is_no_6sl(mode, why):
    mode.six_on(1)
    if why == 'tuner':
        mode.view, mode.tuner_closes = TUNER_VIEW, False
    elif why == 'no info':
        mode.info_fails.add(SIX)
    elif why == 'not a 6sl':
        mode.models[SIX], mode.walk_sees[SIX] = 504, 152
    else:
        mode.settings[FS_MODE] = {'scroll': 1, 'preset': 2, 'snapshot': 3}[why]
    mode.run((13, PRESS))
    assert mode.walked == [0]
    assert mode.data(D_ON) == 0 and mode.data(D_REQ) == 0 and mode.refreshes == []


def hold_entry(mode, k=0):
    mode.six_on(1)
    mode.hold_action(k + 1, LOOPER_VALUE)
    return mode.run((12 + k, PRESS), (12 + k, HOLD))


def test_hold_looper_enters_at_the_hold_and_its_release_and_click_pass(mode):
    seen, tuner = hold_entry(mode)
    assert seen == [] and tuner == 0, 'the press is held back as for any Hold action'
    assert mode.data(D_ON) == 1 and mode.own(0) == ENTERING and mode.data(D_ENTRY_K) == 0
    assert mode.confirms == 1 and [o for o in mode.order if o[0] == 'set'] == [('set', SIX, 0, 1)]
    seen, _ = mode.run((12, RELEASE), (12, CLICK))
    assert seen == [(12, RELEASE), (12, CLICK)], 'as after any Hold action: its held-back press is never replayed'
    assert mode.own(0) == FREE


@pytest.mark.parametrize('unknown', [-0x2c, -0x133])
def test_hold_looper_asks_again_while_the_preset_looper_is_unknown(mode, unknown):
    mode.preset = (unknown, 0, 0)
    hold_entry(mode)
    assert mode.data(D_ON) == 0 and mode.data(D_REQ) == 1
    mode.after(499 * MS)
    mode.tick()
    assert mode.data(D_ON) == 0 and mode.data(D_REQ) == 1
    mode.preset = (0, 152, SIX)
    mode.tick()
    assert mode.data(D_ON) == 1 and mode.data(D_REQ) == 0


def test_hold_looper_drops_the_request_after_0_5_s_unknown(mode):
    mode.preset = (-0x2c, 0, 0)
    hold_entry(mode)
    mode.after(501 * MS)
    mode.tick()
    assert mode.data(D_ON) == 0 and mode.data(D_REQ) == 0


def test_hold_looper_does_not_enter_when_the_lookup_finds_another_looper(mode):
    mode.preset = (0, 504, OTHER)
    hold_entry(mode)
    assert mode.data(D_ON) == 0 and mode.data(D_REQ) == 0


@pytest.mark.parametrize('why', ['no 6sl', 'no looper', 'shuffling', 'dsp', 'scroll', 'preset', 'snapshot'])
def test_hold_looper_acts_as_off_without_a_6sl_or_outside_stomp_mode(mode, why):
    mode.hold_action(1, LOOPER_VALUE)
    if why in ('no 6sl', 'no looper', 'shuffling'):
        mode.model({'no 6sl': 504, 'no looper': 0xffff, 'shuffling': 570}[why])
    elif why == 'dsp':
        mode.dsp(False)
    else:
        mode.settings[FS_MODE] = {'scroll': 1, 'preset': 2, 'snapshot': 3}[why]
    seen, tuner = mode.run((12, PRESS), (12, HOLD), (12, RELEASE), (12, CLICK))
    assert seen == [(12, PRESS), (12, HOLD), (12, RELEASE), (12, CLICK)] and tuner == 0
    assert mode.data(D_ON) == 0 and mode.data(D_REQ) == 0


def test_the_value_between_fs10_and_looper_acts_as_off(mode):
    mode.six_on(1)
    mode.hold_action(1, LOOPER_VALUE - 1)
    seen, _ = mode.run((12, PRESS), (12, HOLD), (12, RELEASE), (12, CLICK))
    assert seen == [(12, PRESS), (12, HOLD), (12, RELEASE), (12, CLICK)] and mode.data(D_ON) == 0


@pytest.mark.parametrize('tenth', [False, True], ids=['nine values', 'a tenth value'])
def test_each_hold_value_decodes_to_its_action(m4emu, monkeypatch, tenth):
    """Off, Tuner, FS4, FS5 and FS6..FS10 act as without the mode, the filler at 9 as Off, and 10 enters the mode. With a tenth value
    (one added after FS10, at 9) the filler is gone and Looper is still 10."""
    if tenth:
        monkeypatch.setattr(long_press, 'VALUES', long_press.VALUES + (b'Next',))
    mode = Mode(m4emu)
    mode.six_on(1, off=False)
    events = [(12, PRESS), (12, HOLD), (12, RELEASE), (12, CLICK)]
    after_hold = [(12, RELEASE), (12, CLICK)]
    want = {0: (events, 0), 1: (after_hold, 1), 2: ([(15, PRESS), (15, RELEASE)] + after_hold, 0),
            3: ([(16, PRESS), (16, RELEASE)] + after_hold, 0), **{v: (after_hold, 0) for v in range(4, 9)}}
    if not tenth:
        want[9] = (events, 0)
    for value, outcome in want.items():
        mode.hold_action(1, value)
        mode.order.clear()
        assert mode.run(*events) == outcome, f'value {value}'
        controls = [o[3] for o in mode.order if o[0] == 'control']
        assert controls == ([20 + value - 4] if 4 <= value < 9 else []), f'value {value}: FS6..FS10 send CC 20..24'
        assert mode.data(D_ON) == 0 and mode.data(D_REQ) == 0
    mode.hold_action(1, LOOPER_VALUE)
    assert mode.run(*events) == (after_hold, 0) and mode.data(D_ON) == 1


@pytest.mark.parametrize('fs_mode', [1, 2, 3])
def test_a_hold_request_outside_stomp_mode_enters_nothing(mode, fs_mode):
    """lm_enter checks the Footswitch Mode itself, whatever asked for the entry."""
    mode.six_on(1)
    mode.settings[FS_MODE] = fs_mode
    mode.call('lm_hold', 0, OBJ)
    assert mode.data(D_REQ) == 1
    mode.call('lm_settle', OBJ)
    assert mode.data(D_ON) == 0 and mode.data(D_REQ) == 0 and mode.order == [] and mode.confirms == 0


def test_a_footswitch_with_a_6sl_is_never_held_back_for_its_hold(mode):
    mode.six_on(0)
    mode.hold_action(1, 4)          # FS6
    seen, _ = mode.run((12, PRESS))
    assert seen == [(12, PRESS)] and mode.data(D_ON) == 1


@pytest.mark.parametrize('kind', [PRESS, RELEASE, CLICK, HOLD])
def test_fs1_to_fs3_and_their_touches_never_reach_long_press_or_stock_in_the_mode(mode, kind):
    mode.enter()
    mode.hold_action(1, 1)          # Tuner
    seen, _ = mode.run((12, PRESS), (13, PRESS), (14, PRESS))
    assert seen == []
    codes = (12, 13, 9, 10, 11) if kind == HOLD else (12, 13, 14, 9, 10, 11)     # FS3's hold leaves
    seen, tuner = mode.run(*[(code, kind) for code in codes])
    assert seen == [] and tuner == 0 and mode.data(D_ON) == 1
    assert mode.m.read(OBJ + TOUCHED, 3) == bytes(3)


def test_fs4_and_fs5_pass_in_the_mode(mode):
    mode.enter()
    events = [(15, PRESS), (15, RELEASE), (15, CLICK), (16, PRESS), (16, HOLD), (16, RELEASE)]
    seen, _ = mode.run(*events)
    assert seen == events and mode.data(D_ON) == 1


def test_the_entering_press_passes_but_its_hold_is_taken(mode):
    mode.six_on(1)
    seen, tuner = mode.run((13, PRESS), (13, HOLD), (13, RELEASE), (13, CLICK))
    assert seen == [(13, PRESS), (13, RELEASE), (13, CLICK)] and tuner == 0 and mode.data(D_ON) == 1
    assert mode.m.read(OBJ + 0x78 + 1, 1) == b'\0', 'the stock release clears its pressed byte'


def test_a_press_from_before_the_entry_releases_and_clicks_through_long_press(mode):
    mode.hold_action(1, 4)          # FS1 held back for its Hold = FS6
    mode.six_on(1)
    mode.run((12, PRESS), (13, PRESS))
    assert mode.data(D_ON) == 1
    seen, _ = mode.run((12, RELEASE), (12, CLICK))
    assert seen == [(12, RELEASE), (12, PRESS), (12, RELEASE)], 'long press replays its held-back press on the click'


def test_a_press_from_before_the_entry_holds_through_long_press(mode):
    mode.hold_action(1, 2)          # FS1 held back for its Hold = FS4
    mode.six_on(1)
    mode.run((12, PRESS), (13, PRESS))
    assert mode.data(D_ON) == 1 and mode.own(0) == FREE
    seen, _ = mode.run((12, HOLD), (12, RELEASE), (12, CLICK))
    assert seen == [(15, PRESS), (15, RELEASE), (12, RELEASE), (12, CLICK)] and mode.verbs == []


def test_a_press_while_down_starts_afresh(mode):
    mode.enter()
    mode.looper('P')
    mode.tick()
    mode.steps(0, ('press', 0), ('press', 300 * MS), ('release', 600 * MS))
    assert mode.verbs == ['overdub'] and mode.own(0) == CLICKWAIT


def test_the_event_gate_marks_a_press_muted_so_neither_its_release_nor_its_2_s_hold_acts(mode):
    mode.enter()
    mode.looper('P')
    mode.tick()
    mode.steps(0, ('press', 0))
    mode.m.u8(GATE, 1)
    mode.tick()
    mode.m.u8(GATE, 0)
    assert mode.own(0) == DOWN | MUTED
    mode.steps(0, ('hold', 1000 * MS), ('tick', 2100 * MS), ('release', 2200 * MS))
    assert mode.verbs == []


def test_the_2_s_hold_needs_the_1_s_hold_fires_once_and_not_after_the_release(mode):
    mode.enter()
    mode.looper('P')
    mode.tick()
    mode.steps(0, ('press', 0), ('tick', 2100 * MS))
    assert mode.verbs == [], 'no 1 s hold came'
    mode.steps(0, ('press', 0), ('hold', 1000 * MS), ('tick', 1999 * MS), ('tick', 2000 * MS), ('tick', 2500 * MS),
               ('release', 2600 * MS), ('click', 2600 * MS))
    assert mode.verbs == ['speed']
    mode.verbs.clear()
    mode.steps(0, ('press', 0), ('hold', 1000 * MS), ('release', 1500 * MS), ('tick', 2100 * MS))
    assert mode.verbs == ['overdub'], 'released before 2 s: its release acts, no hold'


def test_a_press_with_the_tuner_shown_leaves_and_reaches_stock(mode):
    mode.enter()
    mode.view = TUNER_VIEW
    mode.refreshes.clear()
    seen, _ = mode.run((12, PRESS))
    assert seen == [(12, PRESS)] and mode.view == HOME_VIEW and mode.verbs == []
    assert mode.data(D_ON) == 0 and mode.data(D_EXIT_REASON) == BY_TUNER
    assert mode.refreshes == [], 'no refresh while the tuner shows'


def test_a_mode_change_leaves_at_the_next_event_before_any_verb(mode):
    mode.enter()
    mode.settings[FS_MODE] = 3
    seen, _ = mode.run((12, PRESS))
    assert seen == [(12, PRESS)] and mode.verbs == []
    assert mode.data(D_ON) == 0 and mode.data(D_EXIT_REASON) == BY_MODE and mode.data(D_LEFT) == 0


def test_a_mode_change_leaves_at_the_tick_and_fs3_holds_pass_after(mode):
    mode.enter()
    mode.settings[FS_MODE] = 1
    mode.tick()
    assert mode.data(D_ON) == 0 and mode.data(D_EXIT_REASON) == BY_MODE
    seen, _ = mode.run((14, PRESS), (14, HOLD))
    assert seen == [(14, PRESS), (14, HOLD)]


def test_a_preset_without_a_6sl_leaves_after_0_5_s_and_the_lookup(mode):
    mode.enter()
    mode.model(504)
    mode.preset = (0, 504, OTHER)
    mode.tick()
    mode.after(499 * MS)
    mode.tick()
    assert mode.data(D_ON) == 1 and mode.confirms == 0
    mode.after(2 * MS)
    mode.tick()
    assert mode.data(D_ON) == 0 and mode.data(D_EXIT_REASON) == NO_SIX and mode.confirms == 1


def test_no_verdict_while_the_dsp_is_not_ready_or_the_lookup_is_unknown(mode):
    mode.enter()
    mode.model(504)
    mode.dsp(False)
    for _ in range(3):
        mode.tick()
        mode.after(400 * MS)
    assert mode.data(D_ON) == 1 and mode.confirms == 0
    mode.dsp(True)
    mode.preset = (-0x133, 0, 0)
    mode.tick()
    mode.after(600 * MS)
    mode.tick()
    mode.tick()
    assert mode.data(D_ON) == 1 and mode.confirms == 2
    mode.preset = (0, 504, OTHER)
    mode.tick()
    assert mode.data(D_ON) == 0 and mode.data(D_EXIT_REASON) == NO_SIX


def test_a_preset_with_the_other_6sl_stays(mode):
    mode.enter()
    mode.model(153)
    mode.after(600 * MS)
    mode.tick()
    assert mode.data(D_ON) == 1 and mode.confirms == 0


NEW_SIX = 0x5008                    # the 6 Switch Looper's block in the preset loaded


def loaded(mode, off, model=152, ref=NEW_SIX, lookup=0):
    """A preset change has loaded: its looper and lookup, its 6 Switch Looper's block on FS4 off or on, and the footswitch
    handler's call after it ({1, 6}, 0x28dd2658)."""
    mode.blocks(3, (1, ref))
    mode.m.u8(NODES + 0x400 * 3 + 0x20, 0)
    mode.models[ref] = model
    mode.bypassed[ref] = int(off)
    mode.model(model)
    mode.preset = (lookup, model, ref)
    mode.order.clear()
    mode.refreshes.clear()
    mode.confirms = 0
    mode.m.log.clear()
    mode.call('lm_loaded', OBJ, 0)
    assert [c[:2] for c in mode.m.calls(FS_FUNCTIONS)] == [(OBJ, 0)], 'the stock call, with its arguments'


def test_a_preset_change_in_the_mode_turns_its_6sl_stored_off_on_once(mode):
    mode.enter()
    loaded(mode, off=True)
    assert mode.data(D_LOADED) == 1 and mode.order == [] and mode.confirms == 0, 'nothing before the tick'
    mode.tick()
    turned = [o for o in mode.order if o[0] in ('wlock', 'wunlock', 'set', 'rgb')]
    assert turned == [('wlock',), ('rgb', 9, 1), ('set', NEW_SIX, 0, 1), ('wunlock',)]
    assert mode.m.read(NODES + 0x400 * 3 + 0x20, 4) == bytes([1, 0x11, 0x22, 0x33])
    assert mode.refreshes == [(OBJ, 1, 1)] and mode.confirms == 1 and mode.data(D_ON) == 1
    mode.order.clear()
    for _ in range(3):
        mode.after(100 * MS)
        mode.tick()
    assert mode.order == [] and mode.refreshes == [(OBJ, 1, 1)] and mode.confirms == 1, 'once'


def test_a_preset_change_in_the_mode_leaves_a_6sl_stored_on_alone(mode):
    mode.enter()
    loaded(mode, off=False)
    mode.tick()
    mode.tick()
    assert [o for o in mode.order if o[0] in ('wlock', 'set', 'rgb')] == [] and mode.refreshes == []
    assert mode.data(D_LOADED) == 0 and mode.confirms == 1 and mode.data(D_ON) == 1


def test_a_preset_change_outside_the_mode_turns_nothing_on(mode):
    loaded(mode, off=True)
    assert mode.data(D_LOADED) == 0
    mode.tick()
    mode.after(600 * MS)
    mode.tick()
    assert mode.order == [] and mode.refreshes == [] and mode.confirms == 0


@pytest.mark.parametrize('unknown', [-0x2c, -0x133])
def test_after_a_preset_change_the_tick_asks_again_while_the_lookup_is_unknown(mode, unknown):
    mode.enter()
    loaded(mode, off=True, lookup=unknown)
    for _ in range(4):
        mode.tick()
        mode.after(120 * MS)
    assert mode.data(D_LOADED) == 1 and mode.confirms == 4 and mode.order == []
    mode.preset = (0, 152, NEW_SIX)
    mode.tick()
    assert ('set', NEW_SIX, 0, 1) in mode.order and mode.data(D_LOADED) == 0


def test_after_a_preset_change_the_tick_stops_asking_after_0_5_s(mode):
    mode.enter()
    loaded(mode, off=True, lookup=-0x2c)
    mode.after(499 * MS)
    mode.tick()
    assert mode.data(D_LOADED) == 1
    mode.after(2 * MS)
    mode.tick()
    assert mode.data(D_LOADED) == 0
    mode.preset = (0, 152, NEW_SIX)
    mode.tick()
    assert mode.order == [] and mode.data(D_ON) == 1


def test_a_preset_change_to_one_without_a_6sl_turns_nothing_on_and_leaves(mode):
    mode.enter()
    loaded(mode, off=True, model=504, ref=OTHER)
    assert mode.data(D_LOADED) == 1
    mode.tick()
    assert mode.data(D_LOADED) == 0 and [o for o in mode.order if o[0] in ('set', 'wlock')] == []
    mode.after(501 * MS)
    mode.tick()
    assert mode.data(D_ON) == 0 and mode.data(D_EXIT_REASON) == NO_SIX
    assert [o for o in mode.order if o[0] in ('set', 'wlock')] == []


def test_a_new_entry_drops_a_pending_preset_change(mode):
    mode.enter()
    loaded(mode, off=True, lookup=-0x2c)
    assert mode.data(D_LOADED) == 1
    mode.call('lm_exit', BY_TUNER)
    assert mode.data(D_ON) == 0
    mode.enter()
    assert mode.data(D_LOADED) == 0


def test_presses_without_a_6sl_are_taken_with_no_verb_and_no_lookup(mode):
    mode.enter()
    mode.model(504)
    seen, _ = mode.run((12, PRESS), (12, RELEASE), (12, CLICK), (13, PRESS))
    assert seen == [] and mode.verbs == [] and mode.confirms == 0


def test_the_fs3_hold_leaves_and_takes_fs3_holds_for_2_s(mode):
    mode.enter()
    mode.refreshes.clear()
    mode.steps(2, ('press', 0), ('hold', 1000 * MS))
    assert mode.data(D_ON) == 0 and mode.data(D_EXIT_REASON) == BY_FS3 and mode.data(D_LEFT) == 1
    assert mode.refreshes == [(OBJ, 1, 0)] and mode.verbs == []
    seen, _ = mode.run((14, RELEASE), (14, CLICK))
    assert seen == [], 'the rest of the press that left is taken'
    mode.after(1990 * MS)
    seen, tuner = mode.run((14, PRESS), (14, HOLD))
    assert seen == [(14, PRESS)] and tuner == 0
    mode.after(20 * MS)
    mode.tick()
    assert mode.data(D_LEFT) == 0
    seen, _ = mode.run((14, RELEASE), (14, CLICK), (14, PRESS), (14, HOLD))
    assert seen == [(14, RELEASE), (14, CLICK), (14, PRESS), (14, HOLD)]


def test_the_fs3_hold_leaves_even_when_its_press_was_ignored(mode):
    mode.enter()
    mode.model(504)
    mode.steps(2, ('press', 0), ('hold', 1000 * MS))
    assert mode.data(D_ON) == 0 and mode.data(D_EXIT_REASON) == BY_FS3


@pytest.mark.parametrize('k', [1, 3], ids=['by FS2', 'by FS4'])
def test_leaving_sends_nothing_and_the_take_goes_on(mode, k):
    mode.enter(k)
    mode.steps(0, ('press', 0))
    assert mode.verbs == ['rec']
    mode.verbs.clear()
    mode.steps(2, ('press', 500 * MS), ('hold', 1500 * MS))
    assert mode.data(D_ON) == 0 and mode.verbs == []
    mode.tick()
    assert mode.verbs == [] and mode.l8(STATE) == 2


def test_after_a_mode_change_exit_the_stock_pressed_bytes_are_clean(mode):
    """The presses the mode took never reached the stock handler, and their releases and clicks do not either, so its pressed bytes
    and more snapshots (which arms a footswitch inside it, on a press it sees) hold nothing from them."""
    mode.enter()
    mode.steps(0, ('press', 0))
    mode.steps(1, ('press', 100 * MS))
    mode.settings[FS_MODE] = 3
    mode.tick()
    assert mode.data(D_ON) == 0 and mode.data(D_EXIT_REASON) == BY_MODE
    assert mode.m.read(OBJ + 0x78, 3) == bytes(3)
    seen, _ = mode.run((12, RELEASE), (12, CLICK), (13, RELEASE), (13, CLICK))
    assert seen == [] and mode.m.read(OBJ + 0x78, 3) == bytes(3)
    seen, _ = mode.run((14, PRESS), (14, HOLD))
    assert seen == [(14, PRESS), (14, HOLD)], 'FS3 holds are not taken after a mode change'


def test_a_held_press_keeps_its_release_and_click_after_the_mode_ends(mode):
    mode.enter()
    mode.steps(0, ('press', 0))
    mode.settings[FS_MODE] = 1
    seen, _ = mode.run((12, HOLD), (12, RELEASE), (12, CLICK), (12, PRESS))
    assert seen == [(12, PRESS)] and mode.verbs == ['rec'] and mode.own(0) == FREE


@pytest.mark.parametrize('how', ['6sl', 'hold'])
def test_the_entering_switch_again_leaves_without_taking_fs3_holds(mode, how):
    if how == '6sl':
        mode.six_on(3)
        mode.run((15, PRESS), (15, RELEASE), (15, CLICK))
        assert mode.data(D_ON) == 1
        mode.run((15, PRESS))
    else:
        mode.six_on(1, off=False)
        mode.hold_action(4, LOOPER_VALUE)
        mode.run((15, PRESS), (15, HOLD), (15, RELEASE), (15, CLICK))
        assert mode.data(D_ON) == 1
        mode.run((15, PRESS), (15, HOLD))
    assert mode.data(D_ON) == 0 and mode.data(D_EXIT_REASON) == SAME_SWITCH and mode.data(D_LEFT) == 0
    seen, _ = mode.run((14, PRESS), (14, HOLD))
    assert seen == [(14, PRESS), (14, HOLD)]


def test_an_fs4_press_in_the_mode_holds_as_stock_after_the_exit_by_the_entering_switch(mode):
    """A press of FS4 or FS5 in the mode is never the entering one: the entry left FS4's ENTERING, and the press clears it."""
    mode.six_on(3)
    mode.run((15, PRESS), (15, RELEASE), (15, CLICK))
    assert mode.data(D_ON) == 1 and mode.own(3) == ENTERING
    seen, _ = mode.run((15, PRESS))
    assert seen == [(15, PRESS)] and mode.data(D_EXIT_REASON) == SAME_SWITCH and mode.own(3) == FREE
    seen, _ = mode.run((15, HOLD), (15, RELEASE), (15, CLICK))
    assert seen == [(15, HOLD), (15, RELEASE), (15, CLICK)]


def test_an_fs4_hold_in_the_mode_acts_after_an_fs3_exit_while_it_is_down(mode):
    """Entered by FS4's Hold = Looper; FS4 pressed again in the mode and held while FS3's hold leaves: FS4's hold is its Hold
    action, which enters again."""
    mode.six_on(1, off=False)
    mode.hold_action(4, LOOPER_VALUE)
    mode.run((15, PRESS), (15, HOLD), (15, RELEASE), (15, CLICK))
    assert mode.data(D_ON) == 1 and mode.data(D_ENTRY_K) == 3
    mode.after(1000 * MS)
    mode.run((15, PRESS))
    mode.steps(2, ('press', 0), ('hold', 1000 * MS))
    assert mode.data(D_ON) == 0 and mode.data(D_EXIT_REASON) == BY_FS3
    mode.run((15, HOLD))
    assert mode.data(D_ON) == 1 and mode.data(D_ENTRY_K) == 3


def test_the_idle_tick_does_nothing(mode):
    mode.tick()
    assert mode.refreshes == [] and mode.verbs == [] and mode.m.calls(US) == []


# The engine

ROWS = [   # class, footswitch, how (press | release | hold1 | hold2 | released after so many ms), a layer to undo, the verbs
    ('E', 0, 'press', 0, ['rec']), ('E', 1, 'press', 0, []), ('E', 1, 'hold2', 0, ['speed']), ('E', 2, 'release', 0, []),
    ('R', 0, 'press', 1, ['overdub']), ('R', 1, 'press', 1, ['play']), ('R', 1, 'hold1', 1, ['play', 'once']),
    ('R', 2, 300, 1, ['stop']), ('R', 2, 700, 1, []),
    ('P', 0, 'press', 1, []), ('P', 0, 'release', 1, ['overdub']), ('P', 0, 'hold2', 1, ['speed']),
    ('P', 1, 'press', 1, ['stop']), ('P', 1, 'hold1', 1, ['stop']), ('P', 2, 'release', 1, ['undo']), ('P', 2, 'release', 0, []),
    ('O', 0, 'press', 1, ['overdub']), ('O', 0, 'hold2', 1, ['overdub']), ('O', 1, 'press', 1, ['stop']),
    ('O', 2, 'release', 1, ['undo']),
    ('S', 0, 'press', 1, ['rec']), ('S', 1, 'press', 1, ['play']), ('S', 1, 'hold1', 1, ['play', 'once']),
    ('S', 2, 'release', 1, ['undo']), ('S', 2, 'release', 0, []),
    ('Q', 0, 'press', 1, []), ('Q', 0, 'release', 1, ['overdub']), ('Q', 0, 'hold2', 1, ['speed']), ('Q', 1, 'press', 1, ['stop']),
    ('Q', 2, 'release', 1, ['undo']),
    ('QO', 0, 'press', 1, ['overdub']), ('QO', 1, 'press', 1, ['stop']),
    ('QO', 2, 'release', 1, ['overdub', ('sleep', 5000), 'undo']),
    ('X', 0, 'release', 1, []), ('X', 1, 'press', 1, []), ('X', 1, 'hold2', 1, []), ('X', 2, 'release', 1, []),
]


@pytest.mark.parametrize('cls, k, how, undoable, verbs', ROWS)
def test_the_action_table(mode, cls, k, how, undoable, verbs):
    mode.enter()
    mode.looper(cls, undoable)
    mode.tick()
    mode.after(1000 * MS)
    if how == 'press':
        mode.steps(k, ('press', 0))
    elif how == 'release':
        mode.steps(k, ('press', 0), ('release', 200 * MS), ('click', 200 * MS))
    elif how == 'hold1':
        mode.steps(k, ('press', 0), ('hold', 1000 * MS), ('tick', 1010 * MS))
    elif how == 'hold2':
        mode.steps(k, ('press', 0), ('hold', 1000 * MS), ('tick', 2010 * MS), ('release', 2100 * MS))
    else:
        mode.steps(k, ('press', 0), ('release', how * MS))
    assert mode.verbs == verbs


QO_UNDO = ['overdub', ('sleep', 5000), 'undo']
# Layout G per class and footswitch: the verbs of a press; of a press released after 200 ms; of a press held 1 s and released at
# 1.1 s; of a press held 2 s (the tick at 2.01 s) and released at 2.1 s. FS3's 1 s hold leaves the mode.
LAYOUT_G = {
    ('E', 0): (['rec'],) * 4, ('E', 1): ([], [], [], ['speed']), ('E', 2): ([],) * 4,
    ('R', 0): (['overdub'],) * 4, ('R', 1): (['play'], ['play'], ['play', 'once'], ['play', 'once']),
    ('R', 2): ([], ['stop'], [], []),
    ('P', 0): ([], ['overdub'], ['overdub'], ['speed']), ('P', 1): (['stop'],) * 4, ('P', 2): ([], ['undo'], [], []),
    ('O', 0): (['overdub'],) * 4, ('O', 1): (['stop'],) * 4, ('O', 2): ([], ['undo'], [], []),
    ('S', 0): (['rec'],) * 4, ('S', 1): (['play'], ['play'], ['play', 'once'], ['play', 'once']),
    ('S', 2): ([], ['undo'], [], []),
    ('Q', 0): ([], ['overdub'], ['overdub'], ['speed']), ('Q', 1): (['stop'],) * 4, ('Q', 2): ([], ['undo'], [], []),
    ('QO', 0): (['overdub'],) * 4, ('QO', 1): (['stop'],) * 4, ('QO', 2): ([], QO_UNDO, [], []),
    ('X', 0): ([],) * 4, ('X', 1): ([],) * 4, ('X', 2): ([],) * 4,
}
HOWS = {'press': [('press', 0)], 'release': [('press', 0), ('release', 200), ('click', 200)],
        '1 s': [('press', 0), ('hold', 1000), ('tick', 1010), ('release', 1100), ('click', 1100)],
        '2 s': [('press', 0), ('hold', 1000), ('tick', 2010), ('release', 2100), ('click', 2100)]}


@pytest.mark.parametrize('how', list(HOWS))
@pytest.mark.parametrize('cls, k', list(LAYOUT_G), ids=[f'{c}-FS{k + 1}' for c, k in LAYOUT_G])
def test_layout_g(mode, cls, k, how):
    """Each class, footswitch and event, with a deferred overdub armed before every step: each verb finds it zeroed (the stand-ins
    assert it), the second verb of the QO undo too."""
    mode.enter()
    mode.looper(cls, 1)
    mode.tick()
    mode.after(1000 * MS)
    mode.while_sleep = lambda: mode.l8(DEFERRED, 3)
    start = mode.t
    for step, ms in HOWS[how]:
        mode.l8(DEFERRED, 3)
        mode.t = start + ms * MS
        if step == 'tick':
            mode.tick()
        else:
            mode.event(12 + k, {'press': PRESS, 'release': RELEASE, 'click': CLICK, 'hold': HOLD}[step])
    assert mode.verbs == LAYOUT_G[cls, k][list(HOWS).index(how)]
    left = k == 2 and how in ('1 s', '2 s')
    assert (mode.data(D_ON), mode.data(D_EXIT_REASON)) == ((0, BY_FS3) if left else (1, 0))


@pytest.mark.parametrize('how, verbs', [('release', ['overdub']), ('2 s', ['speed'])])
def test_q_counts_as_playing_for_fs1_release_and_2_s_speed(mode, how, verbs):
    mode.enter()
    mode.looper('Q', 1)
    mode.tick()
    mode.after(1000 * MS)
    mode.steps(0, *[(step, ms * MS) for step, ms in HOWS[how]])
    assert mode.verbs == verbs and mode.l8(STATE) == (6 if how == 'release' else 5)


def test_no_verb_while_the_dsp_is_not_ready(mode):
    mode.enter()
    mode.looper('P', 1)
    mode.tick()
    mode.after(1000 * MS)
    mode.dsp(False)
    mode.steps(1, ('press', 0))
    mode.steps(0, ('press', 100 * MS), ('release', 200 * MS))
    mode.dsp(True)
    mode.steps(2, ('press', 300 * MS), ('release', 400 * MS))
    assert mode.verbs == ['undo'], 'G-ready reads the DSP at each press'


def test_an_undo_that_starts_after_the_press_stops_its_release(mode):
    """G-undo is read again at the release."""
    mode.enter()
    mode.looper('P', 1)
    mode.tick()
    mode.after(1000 * MS)
    mode.steps(2, ('press', 0))
    mode.l8(UNDOING, 1)             # a MIDI Undo
    mode.tick()
    assert mode.data(D_UNDO_ST) == 1
    mode.steps(2, ('release', 100 * MS))
    assert mode.verbs == []


def test_fs3_drops_a_take_so_nothing_plays_it(mode):
    mode.enter()
    mode.looper('R', 1)
    mode.l8(SECOND, 1)
    mode.tick()
    mode.after(1000 * MS)
    mode.steps(2, ('press', 0), ('release', 100 * MS))
    assert mode.verbs == ['stop'] and (mode.l8(STATE), mode.l8(LOOP), mode.l8(SECOND), mode.l8(UNDOABLE)) == (0, 0, 0, 0)
    mode.after(1000 * MS)
    mode.steps(1, ('press', 0))
    assert mode.verbs == ['stop'], 'empty again: FS2 does nothing'


@pytest.mark.parametrize('released, verbs', [(499, ['stop']), (501, []), (999, [])])
def test_fs3_drops_a_take_only_when_released_within_0_5_s(mode, released, verbs):
    mode.enter()
    mode.looper('R')
    mode.tick()
    mode.after(1000 * MS)
    mode.steps(2, ('press', 0), ('release', released * MS))
    assert mode.verbs == verbs


@pytest.mark.parametrize('gap, verbs', [(49, []), (51, ['stop'])])
def test_a_second_footswitch_within_50_ms_is_ignored(mode, gap, verbs):
    mode.enter()
    mode.looper('P')
    mode.tick()
    mode.steps(0, ('press', 0))
    mode.steps(1, ('press', gap * MS))
    assert mode.verbs == verbs


@pytest.mark.parametrize('k, gap, verbs', [(1, 249, ['rec']), (1, 251, ['rec', 'play']), (2, 249, ['rec']), (2, 251, ['rec', 'stop'])],
                         ids=['FS2-249', 'FS2-251', 'FS3-249', 'FS3-251'])
def test_fs2_and_fs3_do_nothing_in_the_first_250_ms_of_a_take(mode, k, gap, verbs):
    """FS3's press that early is ignored, so its release within 0.5 s does not drop the take."""
    mode.enter()
    mode.steps(0, ('press', 0), ('release', 100 * MS), ('click', 100 * MS))
    mode.steps(k, ('press', (gap - 100) * MS), *([('release', gap * MS)] if k == 2 else []))
    assert mode.verbs == verbs


@pytest.mark.parametrize('gap, verbs', [(299, []), (301, ['rec'])])
def test_fs1_does_not_record_within_300_ms_of_the_end_of_play_once(mode, gap, verbs):
    mode.enter()
    mode.looper('Q')
    mode.tick()
    mode.after(1000 * MS)
    mode.looper('S')                # play once ended by itself
    mode.tick()
    mode.steps(0, ('press', gap * MS))
    assert mode.verbs == verbs


def test_the_end_of_play_once_counts_at_the_press_that_sees_it(mode):
    mode.enter()
    mode.looper('Q')
    mode.tick()
    mode.after(1000 * MS)
    mode.looper('S')
    mode.steps(0, ('press', 0))
    assert mode.verbs == []


@pytest.mark.parametrize('wait, verbs', [(2990, []), (3010, ['undo'])])
def test_no_undo_while_one_is_under_way_for_up_to_3_s(mode, wait, verbs):
    mode.enter()
    mode.looper('P', 1)
    mode.l8(UNDOING, 1)
    mode.tick()
    assert mode.data(D_UNDO_ST) == 1
    mode.after(wait * MS)
    mode.tick()
    mode.steps(2, ('press', 0), ('release', 100 * MS))
    assert mode.verbs == verbs


def test_an_undo_marks_one_under_way(mode):
    mode.enter()
    mode.looper('P', 1)
    mode.tick()
    mode.steps(2, ('press', 0), ('release', 100 * MS))
    assert mode.verbs == ['undo'] and mode.data(D_UNDO_ST) == 1
    mode.steps(2, ('press', 200 * MS), ('release', 300 * MS))
    assert mode.verbs == ['undo']


@pytest.mark.parametrize('change', ['once ended', 'length limit', 'midi stop', 'other footswitch'])
def test_a_release_acts_only_when_nothing_changed_the_looper_since_its_press(mode, change):
    mode.enter()
    mode.looper({'once ended': 'Q', 'length limit': 'R'}.get(change, 'P'))
    mode.tick()
    mode.after(1000 * MS)
    k = 2 if change == 'length limit' else 0
    mode.steps(k, ('press', 0))
    if change == 'once ended':
        mode.looper('S')
    elif change == 'length limit':
        mode.l8(STATE, 1)           # the take closed by itself
    elif change == 'midi stop':
        mode.l8(STATE, 0)
    else:
        mode.steps(1, ('press', 100 * MS))
    mode.steps(k, ('release', 200 * MS))
    assert mode.verbs == (['stop'] if change == 'other footswitch' else [])


def test_fs2_plays_once_only_after_its_own_play_with_nothing_in_between(mode):
    mode.enter()
    mode.looper('S')
    mode.tick()
    mode.after(1000 * MS)
    mode.steps(1, ('press', 0), ('hold', 1000 * MS))
    assert mode.verbs == ['play', 'once']
    mode.verbs.clear()
    mode.looper('S')
    mode.tick()
    mode.after(1000 * MS)
    mode.steps(1, ('press', 0))
    mode.l8(STATE, 0)               # a MIDI Stop, then a MIDI Play
    mode.tick()
    mode.l8(STATE, 1)
    mode.steps(1, ('hold', 1000 * MS))
    assert mode.verbs == ['play']


def test_fs2_never_plays_once_while_recording(mode):
    mode.enter()
    mode.looper('R')
    mode.tick()
    mode.after(1000 * MS)
    mode.refuse.add('play')         # the stock Play leaves the take recording
    mode.steps(1, ('press', 0), ('hold', 1000 * MS))
    assert mode.verbs == ['play']


def test_every_verb_zeroes_the_deferred_overdub(mode):
    mode.enter()
    mode.l8(DEFERRED, 5)
    mode.steps(0, ('press', 0))
    assert mode.verbs == ['rec'] and mode.l8(DEFERRED) == 0


def test_seq_counts_the_engines_verbs_and_every_other_change(mode):
    mode.enter()
    seq = mode.data(D_SEQ)
    mode.looper('P')
    mode.tick()
    assert mode.data(D_SEQ) == (seq + 1) & 0xff
    mode.tick()
    assert mode.data(D_SEQ) == (seq + 1) & 0xff
    mode.steps(1, ('press', 0))
    assert mode.verbs == ['stop'] and mode.data(D_SEQ) == (seq + 2) & 0xff


def test_a_cc_verb_inside_the_qo_undo_gap(mode):
    """A MIDI Play in the 5 ms between the QO undo's two verbs (with the looper's MIDI out off) runs between them, as the looper's
    MIDI dispatch (0x28de8570) takes no lock the mode holds. The engine's own two verbs move SEQ, so FS1's release, pending from a
    press in P, does nothing though the class is P again. lmc_verb reads the looper's state after each verb, so the CC's change is
    not counted a second time."""
    mode.enter()
    mode.looper('P', 1)
    mode.tick()
    mode.after(1000 * MS)
    mode.steps(0, ('press', 0))     # FS1 in P: its release would overdub
    mode.looper('QO', 1)            # a MIDI Overdub and Play Once while FS1 is down
    mode.while_sleep = lambda: (mode.verbs.append('cc play'), mode.l8(STATE, 1))
    seq = mode.data(D_SEQ)
    mode.steps(2, ('press', 100 * MS), ('release', 200 * MS))
    assert mode.verbs == ['overdub', ('sleep', 5000), 'cc play', 'undo']
    assert mode.data(D_SEQ) == (seq + 3) & 0xff, 'the change seen at the press, and the two verbs'
    mode.tick()
    assert mode.data(D_SEQ) == (seq + 3) & 0xff
    mode.steps(0, ('release', 300 * MS))
    assert mode.verbs[-1] == 'undo' and (mode.l8(STATE), mode.l8(LOOP)) == CLASSES['P']


# The stock verbs

VERBS_CODE = (0x28de77b8, 0x28de7fa8)   # Rec .. half speed's end
SEND, MIDI_OUT, MIDI_SETTING = 0x28de72b8, 0x28d9bcbc, 9
REC_CALLS = (0x28e043c8, 0x28e01ac8, 0x28e04354)    # the Rec's calls about the model's record (0x28e01ac8: 0 for 152, 153)
ECHO = 0x6e                         # set when a verb sends its CC to MIDI out; the MIDI dispatch acts on no looper while it is set
DISPATCH, DISPATCH_END = 0x28de8570, 0x28de86c0
DISPATCH_READY, LOOPERS_HEAD, LOOPER_NODE = 0x28df2874, 0x282185cc, 0x28660000
DISPATCH_EXITS = (0x28d9625c, 0x28d9615c, 0x28d961dc)
MIDI_PLAY = 1                       # the dispatch's action for Play


class StockVerbs(Mode):
    """Mode with the stock Entry 0's looper verbs in place of the stand-ins: what each sends the looper (0x28de72b8) is logged as
    ('n', n). Setting 9 reads as type 2, so each verb also sends its CC to MIDI out (logged) and sets [L+0x6e]."""
    STAND_INS = False

    def __init__(self, m4emu):
        super().__init__(m4emu)
        read = reader(stock_e0())
        lo, hi = VERBS_CODE
        self.m.load(lo, read(lo, hi - lo))
        self.m.stub(SEND, lambda m: self.verbs.append(('n', m.reg('r0'))))
        self.midi = []                  # (CC, value) of each MIDI out message
        self.m.stub(MIDI_OUT, lambda m: self.midi.append(tuple(m.read(m.reg('r0') + 9, 2))))
        for at in REC_CALLS:
            self.m.stub(at, lambda m: m.reg('r0', 0))
        self.settings[MIDI_SETTING] = 1
        self.m.load(DISPATCH, read(DISPATCH, DISPATCH_END - DISPATCH))
        self.m.stub(DISPATCH_READY, lambda m: m.reg('r0', 1))
        for at in DISPATCH_EXITS:
            self.m.stub(at)
        self.m.u32(LOOPERS_HEAD, LOOPER_NODE)       # the looper list: L alone
        self.m.u32(LOOPER_NODE, LOOPERS_HEAD)
        self.m.u32(LOOPER_NODE + 8, L)

    def dispatch(self, action):
        """The looper's MIDI dispatch of a CC's action (0 Stop, 1 Play, 2 Rec, 3 Overdub, ..., 9 Undo)."""
        self.m.call(DISPATCH, action)


@pytest.fixture
def stock_verbs(m4emu):
    return StockVerbs(m4emu)


def stock_class(sv, cls, half=0):
    sv.enter()
    sv.looper(cls, 1)
    sv.l8(SECOND, 1)
    sv.l8(HALF, half)
    sv.tick()
    sv.after(1000 * MS)


@pytest.mark.firmware
def test_the_qo_undo_sends_overdub_off_waits_5_ms_and_undoes(stock_verbs):
    stock_class(stock_verbs, 'QO')
    stock_verbs.steps(2, ('press', 0), ('release', 100 * MS))
    assert stock_verbs.verbs == [('n', 5), ('sleep', 5000), ('n', 12)]
    assert (stock_verbs.l8(STATE), stock_verbs.l8(UNDOING), stock_verbs.data(D_UNDO_ST)) == (5, 1, 1)


@pytest.mark.firmware
def test_the_discard_stops_and_clears_so_no_verb_plays_the_take(stock_verbs):
    stock_class(stock_verbs, 'R')
    stock_verbs.steps(2, ('press', 0), ('release', 100 * MS))
    assert stock_verbs.verbs == [('n', 0)]
    assert [stock_verbs.l8(off) for off in (STATE, LOOP, UNDOABLE, SECOND)] == [0, 0, 0, 0]
    stock_verbs.verbs.clear()
    for verb in (0x28de7c34, 0x28de7da0, 0x28de7e44):       # Play, Play Once, Undo
        stock_verbs.m.call(verb, L)
    assert stock_verbs.verbs == [] and stock_verbs.l8(STATE) == 0


@pytest.mark.firmware
def test_fs1_in_a_take_closes_it_into_an_overdub(stock_verbs):
    stock_class(stock_verbs, 'R')
    stock_verbs.steps(0, ('press', 0))
    assert stock_verbs.verbs == [('n', 2), ('sleep', 5000), ('n', 4)] and stock_verbs.l8(STATE) == 3


@pytest.mark.firmware
@pytest.mark.parametrize('cls', ['E', 'S'])
def test_rec_keeps_the_half_speed(stock_verbs, cls):
    stock_class(stock_verbs, cls, half=1)
    stock_verbs.steps(0, ('press', 0))
    assert stock_verbs.verbs == [('n', 3)] and (stock_verbs.l8(STATE), stock_verbs.l8(HALF)) == (2, 1)


@pytest.mark.firmware
def test_fs2_plays_then_its_hold_plays_once(stock_verbs):
    stock_class(stock_verbs, 'S')
    stock_verbs.steps(1, ('press', 0), ('hold', 1000 * MS))
    assert stock_verbs.verbs == [('n', 2), ('n', 10)] and stock_verbs.l8(STATE) == 5


@pytest.mark.firmware
def test_stop_in_an_overdub_keeps_the_loop(stock_verbs):
    stock_class(stock_verbs, 'O')
    stock_verbs.steps(1, ('press', 0))
    assert stock_verbs.verbs == [('n', 0), ('n', 5)] and (stock_verbs.l8(STATE), stock_verbs.l8(LOOP)) == (0, 1)


@pytest.mark.firmware
def test_the_2_s_hold_toggles_the_speed(stock_verbs):
    stock_class(stock_verbs, 'E')
    for half, n, value in ((1, 6, 127), (0, 7, 0)):
        stock_verbs.verbs.clear()
        stock_verbs.midi.clear()
        stock_verbs.steps(1, ('press', 0), ('hold', 1000 * MS), ('tick', 2010 * MS), ('release', 2100 * MS))
        stock_verbs.after(3000 * MS)
        assert stock_verbs.verbs == [('n', n)] and stock_verbs.midi == [(66, value)] and stock_verbs.l8(HALF) == half


@pytest.mark.firmware
def test_midi_out_echo_guard_skips_a_cc_after_a_mode_verb(stock_verbs):
    """A verb that sent its CC to MIDI out leaves [L+0x6e] set; the looper's MIDI dispatch then leaves every looper alone."""
    stock_verbs.enter()
    stock_verbs.steps(0, ('press', 0))
    assert stock_verbs.verbs == [('n', 3)] and stock_verbs.midi == [(60, 127)] and stock_verbs.l8(ECHO) == 1
    stock_verbs.verbs.clear()
    stock_verbs.dispatch(MIDI_PLAY)
    assert stock_verbs.verbs == [] and stock_verbs.l8(STATE) == 2
    stock_verbs.l8(ECHO, 0)
    stock_verbs.dispatch(MIDI_PLAY)
    assert stock_verbs.verbs == [('n', 2)] and stock_verbs.l8(STATE) == 1


# The 6 Switch Looper's ring

@pytest.mark.parametrize('stock, model, result', [(1, 152, 0), (1, 153, 0), (1, 504, 1), (0, 152, 0), (0, 504, 0)])
def test_the_led_refresh_draws_a_6sl_ring_as_a_stomps(mode, stock, model, result):
    mode.led = stock
    mode.model(model)
    assert mode.m.call(LM_CODE + mode.lm['lm_led_looper'], 0x28128b4c, 2) == result
    assert mode.m.calls(LED_LOOPER)[-1][:2] == (0x28128b4c, 2)


SIX_COLOUR = 8                      # green, colour 8 of 0x28db7e1c: lit 0x00ff06, dim 0x000901


def six_first(mode, off, lit, k=2):
    """Footswitch k's first node, a 6 Switch Looper's, its block off or on, lit as the last writer left it, its RGB its own."""
    mode.led = 1
    mode.six_on(k, off=bool(off))
    node = NODES + 0x400 * k
    mode.m.write(node + 0x20, bytes([lit, 0x44, 0x55, 0x66]))
    return node


@pytest.mark.parametrize('writer', ['block event', 'looper', 'none'])
@pytest.mark.parametrize('off', [0, 1], ids=['on', 'off'])
@pytest.mark.parametrize('cls', ['E', 'S', 'R', 'P', 'O', 'Q', 'QO'])
def test_outside_the_mode_a_6sl_ring_is_lit_while_the_loop_runs(mode, cls, off, writer):
    """Whatever wrote the node last: a block's on/off event (lit while the block is on, 0x28ddb65c), the lists' handler after a
    select or a load (lit while the loop runs, 0x28dd9774), or nothing since the entry (lit)."""
    running = int(CLASSES[cls][0] != 0)
    node = six_first(mode, off, {'block event': 1 - off, 'looper': running, 'none': 1}[writer])
    mode.looper(cls)
    mode.order.clear()
    assert mode.call('lm_led_looper', LISTS, 2) == 0, 'drawn as a stomp\'s'
    assert mode.m.read(node + 0x20, 4) == bytes([running, 0x11, 0x22, 0x33])
    assert [o for o in mode.order if o[0] in ('get', 'rgb')] == [('rgb', SIX_COLOUR, running)], 'green, lit while it runs'
    assert mode.data(D_ON) == 0 and mode.refreshes == [] and not [o for o in mode.order if o[0] in ('set', 'wlock')]


def test_a_6sl_ring_follows_the_loop_from_one_refresh_to_the_next(mode):
    node = six_first(mode, 0, 0)
    for cls, lit in (('E', 0), ('R', 1), ('P', 1), ('S', 0), ('Q', 1), ('S', 0)):
        mode.looper(cls)
        mode.call('lm_led_looper', LISTS, 2)
        assert mode.m.read(node + 0x20, 1)[0] == lit, cls


def test_after_an_exit_with_a_loop_playing_the_6sl_ring_is_lit(mode):
    mode.enter()
    node = NODES + 0x400 * 1
    mode.m.write(node + 0x20, bytes([0, 0x44, 0x55, 0x66]))
    mode.looper('P')
    mode.refreshes.clear()
    mode.call('lm_exit', BY_FS3)
    assert mode.data(D_ON) == 0 and mode.refreshes == [(OBJ, 1, 0)], 'the exit\'s refresh, after the mode'
    mode.led = 1
    assert mode.call('lm_led_looper', LISTS, 1) == 0 and mode.m.read(node + 0x20, 4) == bytes([1, 0x11, 0x22, 0x33])


def ticks(mode, *steps):
    """Each step a looper class (or a model ID, an int) set before one tick -> the LED refreshes of each tick."""
    seen = []
    for step in steps:
        if isinstance(step, int):
            mode.model(step)
        else:
            mode.looper(step)
        mode.refreshes.clear()
        mode.tick()
        seen.append(mode.refreshes[:])
    return seen


def test_at_boot_with_the_loop_stopped_the_tick_refreshes_nothing(mode):
    assert mode.data(D_RUN_SEEN) == 0 and ticks(mode, 'E', 'S', 'E') == [[], [], []]


@pytest.mark.parametrize('model', [152, 153])
def test_a_6sl_loop_that_starts_or_stops_without_a_select_gets_one_refresh(mode, model):
    """MIDI CC 60..62 and play once's end change the loop with no stock refresh after them."""
    mode.model(model)
    one = [(OBJ, 0, 0)]
    assert ticks(mode, 'R', 'R', 'P', 'O', 'S', 'S', 'Q', 'E', 'QO', 'X', 'E') == [
        one, [], [], [], one, [], one, one, one, [], one]
    assert mode.data(D_RUN_SEEN) == 0


def test_in_the_mode_the_tick_refreshes_once_when_the_loop_starts(mode):
    mode.enter()
    mode.refreshes.clear()
    mode.looper('R')
    mode.tick()
    mode.tick()
    assert [r for r in mode.refreshes if r[1] == 0] == [(OBJ, 0, 1)] and mode.data(D_RUN_SEEN) == 1


@pytest.mark.parametrize('model', [504, 505, 570, 616, 0], ids=['1sl', '1sl stereo', 'shuffling', 'shuffling 2', 'none'])
def test_no_refresh_for_any_other_looper_or_none(mode, model):
    mode.model(model)
    assert ticks(mode, 'R', 'P', 'S', 'Q', 'E') == [[]] * 5 and mode.data(D_RUN_SEEN) == 0


def test_none_while_the_tuner_shows_then_one_after_it_closes(mode):
    mode.view = TUNER_VIEW
    assert ticks(mode, 'R', 'P') == [[], []] and mode.data(D_RUN_SEEN) == 0
    mode.view = HOME_VIEW
    assert ticks(mode, 'P', 'P') == [[(OBJ, 0, 0)], []]


def test_a_preset_change_through_another_looper_gives_one_refresh_at_most(mode):
    """Another looper's loop leaves RUN_SEEN as the 6 Switch Looper's last tick saw it."""
    assert ticks(mode, 'P', 504, 'S', 'P', 152, 'S') == [[(OBJ, 0, 0)], [], [], [], [], [(OBJ, 0, 0)]]


@pytest.mark.parametrize('stock, model', [(0, 152), (0, 504), (1, 504), (1, 505), (1, 570), (1, 616)],
                         ids=['stomp', 'stomp, 1sl', '1sl', '1sl stereo', 'shuffling', 'shuffling 2'])
def test_other_rings_stay_stock(mode, stock, model):
    node = six_first(mode, 1, 1)
    mode.led = stock
    mode.model(model)
    mode.looper('S')
    mode.order.clear()
    assert mode.call('lm_led_looper', LISTS, 2) == stock
    assert mode.m.read(node + 0x20, 4) == bytes([1, 0x44, 0x55, 0x66]) and not [o for o in mode.order if o[0] in ('get', 'rgb')]


# Snapshot select's on/off of a block (lm_select, and lm_select_skips for blocks_off)

def select(mode, block, bypassed, result=0x77):
    """lm_select as select calls it at 0x28de30ac -> (r0, the set-bypass calls, the info lookups (block, info cleared))."""
    mode.set_result = result
    mode.order.clear()
    r0 = mode.call('lm_select', TONE, block, bypassed, 4)
    return r0, [o[1:] for o in mode.order if o[0] == 'set'], [o[1:] for o in mode.order if o[0] == 'info']


@pytest.mark.parametrize('model', [152, 153])
@pytest.mark.parametrize('bypassed', [1, 0], ids=['off', 'on'])
@pytest.mark.parametrize('in_mode', [False, True], ids=['outside', 'in the mode'])
def test_select_never_sets_a_6sl(mode, in_mode, bypassed, model):
    if in_mode:
        mode.enter()
    mode.models[NEW_SIX] = model
    assert select(mode, NEW_SIX, bypassed) == (0, [], [(NEW_SIX, True)]), 'done: select goes on to the next slot'
    assert mode.call('lm_select_skips', TONE, NEW_SIX, bypassed) == 1
    assert mode.data(D_ON) == int(in_mode)


@pytest.mark.parametrize('result', [0, 0x77, -0x2c])
@pytest.mark.parametrize('in_mode', [False, True], ids=['outside', 'in the mode'])
def test_select_sets_a_1sl_and_every_other_block_as_stock(mode, in_mode, result):
    if in_mode:
        mode.enter()
    mode.models.update({OTHER: 504, 0x500a: 505, 0x500b: 570, 0x500c: 181})
    mode.info_fails = {0x5009}
    for block in (OTHER, 0x500a, 0x500b, 0x500c, 0x5009, 0x500d):     # the lookup fails for 0x5009, finds nothing for 0x500d
        for bypassed in (1, 0):
            assert select(mode, block, bypassed, result) == (result & 0xffffffff, [(block, bypassed, 4)], [(block, True)])
            assert mode.call('lm_select_skips', TONE, block, bypassed) == 0


# The labels

LABELS_OF = {   # per class: FS1, FS2, FS3 as (line 1, line 2, icon), a line (text, colour); at full speed, [6d] 1 and a layer to undo
    'E': ((('REC', RED), None, 0x9c), (None, ('FULL>1/2', WHITE), 0x76), (None, ('EXIT', GREY), 0x76)),
    'R': ((('DUB', ORANGE), ('FULL SPD', GREY), 0x78), (('PLAY', GREEN), ('ONCE', GREY), 0x1fb),
          (('DISCARD', RED), ('EXIT', GREY), 0x9c)),
    'P': ((('DUB', ORANGE), ('FULL>1/2', WHITE), 0x1e0), (('STOP', WHITE), None, 0x1b6), (('UNDO', WHITE), ('EXIT', GREY), 0x76)),
    'O': ((('DUB OFF', ORANGE), ('FULL SPD', GREY), 0x1ca), (('STOP', WHITE), None, 0x1b6),
          (('UNDO', WHITE), ('EXIT', GREY), 0x76)),
    'S': ((('NEW REC', RED), ('FULL SPD', GREY), 0x9c), (('PLAY', GREEN), ('ONCE', GREY), 0x1fb),
          (('UNDO', WHITE), ('EXIT', GREY), 0x76)),
    'X': ((None, ('FULL SPD', GREY), 0x76), (None, None, 0x76), (None, ('EXIT', GREY), 0x76)),
}
LABELS_OF['Q'], LABELS_OF['QO'] = LABELS_OF['P'], LABELS_OF['O']
SPEEDS = {'FULL>1/2': WHITE, '1/2>FULL': YELLOW, 'FULL SPD': GREY, '1/2 SPD': YELLOW}
TEXTS = (('REC', RED), ('DUB', ORANGE), ('DUB OFF', ORANGE), ('NEW REC', RED), ('PLAY', GREEN), ('STOP', WHITE),
         ('DISCARD', RED), ('ONCE', GREY), ('EXIT', GREY), ('FULL>1/2', WHITE), ('1/2>FULL', YELLOW), ('FULL SPD', GREY),
         ('1/2 SPD', YELLOW), ('UNDO', WHITE), ('UNDO', GREY), ('REDO', WHITE), ('REDO', GREY))
CATEGORIES = 0x28e2815c             # the block categories' records, 0x2c bytes: name, short name, the label colour at +28


def labelled(mode, cls, undo_st=0, half=0, six_d=1, undoable=1):
    mode.enter()
    mode.looper(cls, undoable)
    mode.l8(HALF, half)
    mode.l8(REDO, six_d)
    mode.data(D_UNDO_ST, undo_st)
    mode.relabel()


@pytest.mark.parametrize('cls', list(CLASSES))
def test_each_class_labels_fs1_to_fs3(mode, cls):
    labelled(mode, cls)
    w = mode.widgets()
    for k in range(3):
        assert mode.label(k) == LABELS_OF[cls][k], f'FS{k + 1}'
        assert w[NUMBER + 0x30 * k]['visible'] == 0, 'no number'
        assert (w[LINE1 + 0x30 * k]['pos'], w[LINE2 + 0x30 * k]['pos']) == ((XS[k], 0x6e), (XS[k], 0x56))
        assert all(w[at + 0x24 * k]['shown'] == 0 for at in IMAGES), 'no other image'
    assert [c[1:] for c in mode.ui if c[0] == 'build'] == [(HOME, k) for k in range(3)], 'after the stock builder'


@pytest.mark.parametrize('half', [0, 1])
@pytest.mark.parametrize('cls', list(CLASSES))
def test_the_speed_shows_exactly_once_in_every_class(mode, cls, half):
    labelled(mode, cls, half=half)
    shown = [line for k in range(3) for line in mode.label(k)[:2] if line and line[0] in SPEEDS]
    assert len(shown) == 1
    (text, colour), = shown
    assert colour == SPEEDS[text] and text.startswith('1/2') == bool(half)


@pytest.mark.parametrize('six_d, undoable, undo_st, shown, icon', [
    (1, 1, 0, ('UNDO', WHITE), 0x76), (0, 1, 0, ('REDO', WHITE), 0x76), (1, 0, 0, ('UNDO', GREY), 0x76),
    (0, 0, 0, ('REDO', GREY), 0x76), (1, 1, 1, ('UNDO', GREY), 0x115), (0, 1, 1, ('REDO', GREY), 0x115),
    (1, 1, 2, ('UNDO', WHITE), 0x76)])
def test_fs3_shows_undo_or_redo_grey_without_a_layer_or_during_an_undo(mode, six_d, undoable, undo_st, shown, icon):
    labelled(mode, 'P', undo_st, six_d=six_d, undoable=undoable)
    assert mode.label(2) == (shown, ('EXIT', GREY), icon)


@pytest.mark.parametrize('fs_mode', [0, 1])
@pytest.mark.parametrize('state', [2, 3, 6])
def test_out_of_the_mode_the_labels_stay_stock_while_a_take_goes_on(mode, state, fs_mode):
    mode.settings[FS_MODE] = fs_mode
    mode.looper('R')
    mode.l8(STATE, state)
    for k in range(3):
        mode.call('lm_label', HOME, k)
    assert mode.widgets() == {}


def test_an_exit_in_a_take_lays_the_stock_labels_out(mode):
    mode.enter()
    mode.steps(0, ('press', 0))
    mode.ui.clear()
    mode.steps(2, ('press', 500 * MS), ('hold', 1500 * MS))
    assert mode.data(D_ON) == 0 and mode.l8(STATE) == 2
    assert ('labels', HOME) in mode.ui
    assert [mode.label(k) for k in range(3)] == [(None, None, None)] * 3, 'nothing written over the stock labels'


@pytest.mark.parametrize('view, repaint', [(HOME_VIEW, True), (TUNER_VIEW, False), (6, False)])
def test_a_relabel_asks_for_a_repaint_only_on_home(mode, view, repaint):
    mode.enter()
    mode.view = view
    mode.relabel()
    assert ('labels', HOME) in mode.ui and (('repaint', 0, 1) in mode.ui) == repaint


@pytest.mark.parametrize('fs_mode', [0, 1, 2, 3])
def test_labels_are_laid_out_as_the_home_relayout_does(mode, fs_mode):
    """In Preset and Snapshot mode under the widget lock, as the walk lays them out (0x28dd12fc): those layouts take no lock."""
    mode.settings[FS_MODE] = fs_mode
    mode.order.clear()
    mode.relabel()
    if fs_mode <= 1:
        assert mode.ui[:4] == [('labels', HOME)] + [('build', HOME, k) for k in range(3)]
        assert mode.order == [], 'the label layout takes the lock itself'
    else:
        assert mode.ui[0] == ('layout', HOME, 0) and not [c for c in mode.ui if c[0] in ('labels', 'build')]
        assert mode.order == [('wlock',), ('layout',), ('wunlock',)]
    assert mode.ui[-1] == ('repaint', 0, 1) and mode.leds == [], 'no ring outside the mode'


def test_the_labels_change_only_with_the_display_key(mode):
    mode.enter()
    mode.looper('P', undoable=1)
    mode.tick()
    for _ in range(50):
        mode.ui.clear()
        mode.after(10 * MS)
        mode.tick()
        assert mode.ui == []
    for off, value in ((HALF, 1), (REDO, 1), (UNDOABLE, 0)):
        mode.l8(off, value)
        mode.tick()
        assert mode.ui[0] == ('labels', HOME)
        mode.ui.clear()
        mode.tick()
        assert mode.ui == []


@pytest.mark.firmware
def test_every_label_text_fits_its_column(mode):
    """The mode's texts, in the font of the labels (font 1), against the 0x6a px column they get: no fitter needed."""
    e7, font = stock_entry(7), b'hx21_regularFont'
    _, table = image_store.font(e7, font)
    spacing = struct.unpack_from('<I', e7, image_store.record(e7, font) + 20)[0]
    at = mode.lm['texts']
    records = [struct.unpack_from('<I12s', mode.lm_code, at + 16 * i) for i in range(len(TEXTS))]
    assert [(t.split(b'\0')[0].decode(), c) for c, t in records] == list(TEXTS)
    for text, _ in TEXTS:
        width = sum(image_store.glyph(e7, table, ord(c))[1] for c in text) + spacing * (len(text) - 1)
        assert width <= 0x6a, text


@pytest.mark.firmware
def test_the_icons_are_the_stock_switch_icons(mode):
    names = image_store.names(stock_entry(7))
    looks = [struct.unpack_from('<HBB', mode.lm_code, mode.lm['looks'] + 4 * i) for i in range(len(ICON_RINGS) + 1)]
    assert looks.pop() == (0x1b6, 3, 3), 'playing: the Green icon, its ring a slow green blink'
    for icon, colour, style in looks:
        ring_colour, ring_style = ICON_RINGS[icon]
        assert (colour, style) == (('white', 'red', 'orange', 'green').index(ring_colour), ('dim', 'lit', 'blink').index(ring_style))
        name = 'Switch' + {'orange': 'DarkOrange'}.get(ring_colour, ring_colour.title()) + ('Off' if ring_style == 'dim' else '')
        assert names[icon] == f'Icon_{name}'.encode()


@pytest.mark.firmware
def test_orange_and_green_are_the_reverb_and_delay_label_colours():
    read = reader(stock_e0())
    for index, name, colour in ((8, b'Delay', GREEN), (9, b'Reverb', ORANGE)):
        record = read(CATEGORIES + 0x2c * index, 0x2c)
        assert record.split(b'\0')[0] == name and struct.unpack_from('<I', record, 28)[0] == colour


# The rings

RING_WORDS = {'white': (0xceff6b, 0x0c1007), 'red': (0x0300ff, 0x02000c), 'orange': (0x002dff, 0x000410),
              'green': (0x00ff06, 0x000901)}      # lit, dim; 0x00BBGGRR
PALETTE, PALETTE_INDEX = 0x28dd8030, {'white': 1, 'red': 2, 'orange': 3, 'green': 6}
RINGS = {   # per class: FS1, FS2, FS3 as (colour, lit | dim | blink | slow); FS3 None: white, lit while an undo is under way for < 3 s
    'E': (('red', 'dim'), ('white', 'dim'), None),
    'R': (('red', 'lit'), ('green', 'dim'), ('red', 'dim')),
    'P': (('orange', 'dim'), ('green', 'slow'), None),
    'O': (('orange', 'blink'), ('green', 'lit'), None),
    'S': (('red', 'dim'), ('green', 'dim'), None),
    'Q': (('orange', 'dim'), ('green', 'slow'), None),
    'QO': (('orange', 'blink'), ('green', 'lit'), None),
    'X': (('white', 'dim'), ('white', 'dim'), None),
}
ICON_RINGS = {0x78: ('red', 'lit'), 0x1ca: ('orange', 'blink'), 0x9c: ('red', 'dim'), 0x1e0: ('orange', 'dim'),
              0x76: ('white', 'dim'), 0x1b6: ('green', 'lit'), 0x1fb: ('green', 'dim'), 0x115: ('white', 'lit')}
CLASS_NUMBERS = ('E', 'R', 'P', 'O', 'S', 'Q', 'QO', 'X')    # the module's
FAKE_REFRESH, AFTER_CAVE = 0x28e7f000, 0x28e7f100


def ring_log(cls, undo_st=0, bright=1, rings=None):
    out = []
    for k, ring in enumerate(rings or RINGS[cls]):
        colour, style = ring or ('white', 'lit' if undo_st == 1 else 'dim')
        lit, dim = RING_WORDS[colour]
        if style == 'lit':
            out += [('colour', k, lit), ('mode', k, 1)]
        elif style in ('blink', 'slow'):
            out += [('colour', k, lit), ('period', k, 333 if style == 'blink' else 1000), ('mode', k, 2)]
        else:
            out += [('colour', k, dim), ('mode', k, bright)]
    return out


def rings(mode, cls, undo_st=0):
    mode.enter()
    mode.looper(cls)
    mode.data(D_UNDO_ST, undo_st)
    mode.leds.clear()
    mode.call('lm_rings', 1)
    return mode.leds


@pytest.mark.parametrize('undo_st', [0, 1, 2])
@pytest.mark.parametrize('cls', list(CLASSES))
def test_each_class_lights_the_rings_as_its_icons(mode, cls, undo_st):
    assert rings(mode, cls, undo_st) == ring_log(cls, undo_st)
    assert mode.data(D_RING_KEY) == CLASS_NUMBERS.index(cls) | (8 if undo_st == 1 else 0)
    mode.relabel()
    icons = [ICON_RINGS[mode.label(k)[2]] for k in range(3)]
    if cls in ('P', 'Q'):
        icons[1] = ('green', 'slow')        # playing: the lit Green icon, its ring a slow blink (owner 2026-12-25)
    assert ring_log(cls, rings=icons) == ring_log(cls, undo_st)


@pytest.mark.parametrize('brightness, dim_mode', [(0, 0), (1, 1), (100, 1), (None, 1)])
@pytest.mark.parametrize('cls', ['R', 'O'])
def test_dim_rings_go_dark_with_led_ring_brightness_off(mode, cls, brightness, dim_mode):
    if brightness is None:
        del mode.settings[BRIGHTNESS]
    else:
        mode.settings[BRIGHTNESS] = brightness
    assert rings(mode, cls) == ring_log(cls, bright=dim_mode)


@pytest.mark.parametrize('cls', ['O', 'QO'])
def test_overdub_blinks_fs1_with_the_xl_period(mode, cls):
    leds = rings(mode, cls)
    assert leds[:3] == [('colour', 0, RING_WORDS['orange'][0]), ('period', 0, 333), ('mode', 0, 2)]
    assert [x for x in leds[3:] if x[0] == 'period' or x == ('mode', x[1], 2)] == []


@pytest.mark.firmware
def test_ring_words_are_the_stock_palette(m4emu, mode):
    m = m4emu.M4(reader(stock_e0())(PALETTE, 0x100), PALETTE)
    words = struct.unpack_from('<8I', mode.lm_code, mode.lm['ring_words'])
    for i, colour in enumerate(('white', 'red', 'orange', 'green')):
        stock = tuple(m.call(PALETTE, 0, PALETTE_INDEX[colour], lit) & 0xffffff for lit in (1, 0))
        assert stock == words[2 * i:2 * i + 2] == RING_WORDS[colour], colour


def test_rings_are_written_only_when_the_ring_key_changes(mode):
    mode.enter()
    mode.looper('P', undoable=1)
    mode.tick()
    assert mode.leds[-len(ring_log('P')):] == ring_log('P')
    mode.leds.clear()
    for _ in range(100):
        mode.after(10 * MS)
        mode.tick()
    assert mode.leds == []
    mode.looper('O')
    mode.tick()
    mode.tick()
    assert mode.leds == ring_log('O'), 'three rings, once'
    mode.leds.clear()
    for off, value in ((HALF, 1), (REDO, 1), (UNDOABLE, 0)):
        mode.ui.clear()
        mode.l8(off, value)
        mode.tick()
        assert ('labels', HOME) in mode.ui and mode.leds == []
    mode.l8(UNDOING, 1)
    mode.tick()
    assert mode.data(D_UNDO_ST) == 1 and mode.leds == ring_log('O', 1)
    mode.leds.clear()
    mode.after(3010 * MS)
    mode.tick()
    mode.tick()
    assert mode.data(D_UNDO_ST) == 2 and mode.leds == ring_log('O', 2)


def test_each_ring_waits_for_room_in_the_i2c_buffer_and_the_tick_writes_them_when_none_came(mode):
    """A ring message that does not fit is dropped (0x28d9d886): each ring waits, 1 ms apart, until 4 messages fit."""
    mode.enter()
    mode.looper('P', undoable=1)
    mode.tick()
    mode.leds.clear()
    mode.verbs.clear()
    mode.tx_free = [24, 31, 32] + [80] * 2
    mode.looper('O')
    mode.tick()
    assert mode.leds == ring_log('O') and mode.verbs == [('sleep', 1000)] * 2
    mode.leds.clear()
    mode.verbs.clear()
    mode.tx_free = [80] + [16] * 10
    mode.looper('P')
    mode.tick()
    assert mode.leds == [e for e in ring_log('P') if e[1] == 0], 'FS1 only: FS2 found no room in 10 reads'
    assert mode.verbs == [('sleep', 1000)] * 9 and mode.data(D_RESEND) == 1, 'not again in the same tick'
    mode.leds.clear()
    mode.tx_free = 80
    mode.tick()
    assert mode.leds == ring_log('P') and mode.data(D_RESEND) == 0
    mode.leds.clear()
    mode.tick()
    assert mode.leds == []


@pytest.mark.parametrize('why', ['off', 'scroll', 'preset', 'tuner'])
def test_no_ring_write_outside_the_mode_in_another_mode_or_in_the_tuner(mode, why):
    if why != 'off':
        mode.enter()
    mode.settings[FS_MODE] = {'scroll': 1, 'preset': 2}.get(why, 0)
    mode.view = TUNER_VIEW if why == 'tuner' else HOME_VIEW
    mode.leds.clear()
    mode.call('lm_rings', 1)
    mode.call('lm_led_after', OBJ, 1)
    mode.data(D_RESEND, 1)
    mode.call('lm_rings', 0)
    assert mode.leds == []


@pytest.mark.parametrize('why', [None, 'off', 'scroll', 'tuner'])
def test_a_refresh_in_the_mode_holds_its_ring_sends_until_the_mode_writes_them(mode, why):
    """lm_quiet, which bpm reads at each send to FS1..FS3: set before the refresh only where lm_rings writes after it."""
    if why != 'off':
        mode.enter()
    mode.settings[FS_MODE] = 1 if why == 'scroll' else 0
    mode.view = TUNER_VIEW if why == 'tuner' else HOME_VIEW
    quiet = LM_CODE + mode.lm['lm_quiet']
    mode.call('lm_led_before', OBJ, 1)
    assert mode.m.read(quiet, 1)[0] == (why is None)
    mode.leds.clear()
    mode.call('lm_led_after', OBJ, 1)
    assert mode.m.read(quiet, 1)[0] == 0 and bool(mode.leds) == (why is None)


def test_overlapping_refreshes_keep_the_rings_quiet_until_the_last_ends(mode):
    """Two tasks can refresh at once: lm_quiet counts them, so the first to end does not let the other's FS1..FS3 out."""
    quiet = LM_CODE + mode.lm['lm_quiet']
    mode.enter()
    mode.call('lm_led_before', OBJ, 1)
    mode.call('lm_led_before', OBJ, 1)
    mode.leds.clear()
    mode.call('lm_led_after', OBJ, 1)
    assert struct.unpack('<I', mode.m.read(quiet, 4))[0] == 1 and mode.leds, 'still quiet, though the first wrote its rings'
    mode.call('lm_led_after', OBJ, 1)
    assert struct.unpack('<I', mode.m.read(quiet, 4))[0] == 0
    mode.call('lm_led_after', OBJ, 1)
    assert struct.unpack('<I', mode.m.read(quiet, 4))[0] == 0, 'never below 0'


@pytest.mark.parametrize('quiet', [0, 1])
def test_without_bpm_the_mode_holds_fs1_to_fs3_sends_while_quiet(mode, quiet):
    """lm_ledsend, on the LED send in a build without bpm: the stock send's rest with its literal in r3, or nothing."""
    rest = bpm.LED_SEND + 4
    mode.m.stub(rest, code=struct.pack('<H', 0xbd00))             # the rest of the send ends with the moved push's pop {pc}
    mode.m.write(LM_CODE + mode.lm['lm_quiet'], bytes([quiet]))
    for led in range(4):
        mode.m.log.clear()
        mode.call('lm_ledsend', led, 0x80ff00)
        sent = mode.m.calls(rest)
        assert len(sent) == (led == 3 or not quiet)
        assert all(regs[:2] == (led, 0x80ff00) and regs[3] == bpm.LED_SEND_LIT_VALUE for regs in sent)


def test_the_after_hook_rewrites_every_ring_after_each_refresh_in_the_mode(mode):
    """lm_led_after behind the refresh's chain stub, which hands back the refresh's r0 and r1."""
    mode.m.load(FAKE_REFRESH, bytes.fromhex('5a20 a521 7047'))     # movs r0, #0x5a; movs r1, #0xa5; bx lr
    mode.m.load(AFTER_CAVE, pm.chain_cave(AFTER_CAVE, FAKE_REFRESH, [], [LM_CODE + mode.lm['lm_led_after']]))
    mode.enter()
    mode.looper('R')
    mode.tick()
    for _ in range(2):
        mode.leds.clear()
        assert (mode.m.call(AFTER_CAVE, OBJ, 1), mode.m.reg('r1')) == (0x5a, 0xa5)
        assert mode.leds == ring_log('R'), 'the same ring key, written again'
    mode.steps(2, ('press', 0), ('hold', 1000 * MS))
    assert mode.data(D_ON) == 0
    mode.leds.clear()
    assert mode.m.call(AFTER_CAVE, OBJ, 1) == 0x5a and mode.leds == []


def test_resend_once_after_the_beat_first_sees_the_mode(mode):
    mode.m.u32(THIS_PASS, 5_000_000)
    mode.m.u32(LAST_TURN, 4_000_000)
    assert mode.call('lm_beat_gate') == 1 and mode.m.calls(BEAT_TEST), 'off: the stock test'
    assert mode.data(D_BEAT_SEEN) == 0 and mode.m.u32(LAST_TURN) == 4_000_000
    mode.enter()
    mode.leds.clear()
    assert mode.call('lm_beat_gate') == 0 and mode.m.u32(LAST_TURN) == 5_000_000, 'no turn, the last turn now'
    assert (mode.data(D_BEAT_SEEN), mode.data(D_RESEND)) == (1, 1)
    mode.data(D_RESEND, 0)
    mode.m.log.clear()
    mode.call('lm_beat_gate')
    assert mode.data(D_RESEND) == 0 and not mode.m.calls(BEAT_TEST), 'only the first gated pass'
    mode.data(D_RESEND, 1)
    mode.tick()
    assert mode.leds == ring_log('E') and mode.data(D_RESEND) == 0
    mode.leds.clear()
    mode.tick()
    assert mode.leds == []
    mode.while_led = lambda: mode.data(D_RESEND, 1) if len(mode.leds) == 1 else None
    mode.data(D_RESEND, 1)
    mode.tick()
    assert mode.leds == ring_log('E') and mode.data(D_RESEND) == 1, 'a RESEND during the writes stays'
    mode.while_led = None
    mode.leds.clear()
    mode.tick()
    assert mode.leds == ring_log('E') and mode.data(D_RESEND) == 0
    mode.leds.clear()
    mode.tick()
    assert mode.leds == []


def test_entry_writes_the_rings_after_the_turn_on_refresh(mode):
    mode.six_on(1)
    mode.run((13, PRESS))
    assert mode.data(D_ON) == 1
    assert mode.refreshes == [(OBJ, 1, 0)] and mode.refreshed_at == [0], 'the refresh first, with ON 0'
    assert mode.leds == ring_log('E') and mode.data(D_RING_KEY) == 0


@pytest.mark.parametrize('tuner', [False, True])
def test_exit_refreshes_with_flag_1_after_on_is_cleared_and_not_in_the_tuner(mode, tuner):
    mode.enter()
    mode.refreshes.clear()
    mode.leds.clear()
    mode.data(D_RESEND, 1)
    mode.view = TUNER_VIEW if tuner else HOME_VIEW
    mode.call('lm_exit', BY_TUNER if tuner else BY_FS3)
    assert mode.refreshes == ([] if tuner else [(OBJ, 1, 0)]) and mode.leds == []
    assert (mode.data(D_RING_KEY), mode.data(D_RESEND)) == (0xff, 0)


# The beat and the TAP ring, the built Entry 0 in unicorn

BEAT_LOOP, BEAT_LOOP_END, BEAT_PASS = 0x28d9bdfc, 0x28d9bef8, 0x28d9be22   # the beat loop, from its clock read; its literals
BEAT_ENABLE, BEAT_PERIOD, BEAT_PHASE = 0x281ccc48, 0x281ccc44, 0x281ccc49
FS_STATE_OF, EXTERNAL_CLOCK, SET_BEAT_PERIOD, TEMPO_OF = 0x28d9607c, 0x28d9685c, 0x28d9bef8, 0x28e04aa0
TAP_RED = 0x28e280b0                # the TAP ring's colour word
FS_STATE = 0x28600000               # a fake: FS3's function at +8
TAP_OBJ = 0x28610000
RAM_LO = 0x28000000
TEMPO_MESSAGE = (0x28dd25d8, 0x28dd27b0)     # the tempo settings' message handler, to the next function


def movw_movt(code):
    """(rd, value) of a movw, movt pair."""
    rd, lo = pa._decode_thumb_movw(code[:4])
    _, hi = pa._decode_thumb_movw(struct.pack('<H', struct.unpack_from('<H', code, 4)[0] & ~0x80) + code[6:8])
    return rd, hi << 16 | lo


class Built:
    """The Entry 0 a looper mode build makes, in unicorn: its segments, its code cave and the stock code a test runs, with the
    firmware that code calls stubbed."""

    def __init__(self, m4emu, *spans):
        self.m4emu = m4emu
        e0 = built_e0({'HX_LOOPER_MODE': '1', 'HX_LONG_PRESS': '1'})
        self.read = read = reader(e0)
        code, self.sym = m4emu.assemble(looper_mode.MODULE, MODS, IDS, on=ON)
        self.at = branch_target(looper_mode.BEAT_CALL, read(looper_mode.BEAT_CALL, 4)) - self.sym['lm_beat_gate']
        assert read(self.at, len(code)) == code
        self.m = m = m4emu.M4(b'', m4emu.RETURN)
        for _, poff, slen, dst, _ in pa._parse_e0_segments(e0):
            if dst >= RAM_LO:
                m.write(dst, e0[poff:poff + slen])
        stock_end = pa._parse_e0_segments(stock_e0())[6]
        _, _, slen, dst, _ = pa._parse_e0_segments(e0)[6]
        cave = stock_end[3] + stock_end[2]
        m.load(cave, read(cave, dst + slen - cave))
        for lo, hi in spans:
            m.load(lo, read(lo, hi - lo))
        self.now = 1_000_000_000
        m.stub(US, lambda m: m.reg('r0', self.now))
        m.stub(BEAT_TEST, lambda m: m.reg('r0', 1))
        m.stub(FS_STATE_OF, lambda m: m.reg('r0', FS_STATE))
        m.u8(FS_STATE + 8, 1)
        m.stub(EXTERNAL_CLOCK, lambda m: m.reg('r0', 0))
        m.stub(SLEEP, code=pm.thumb_bw(SLEEP, m4emu.RETURN))     # a beat loop pass ends at its sleep
        for at in (RING_COLOUR, RING_MODE, RING_PERIOD, SET_BEAT_PERIOD):
            m.stub(at)
        m.u8(BEAT_ENABLE, 1)
        m.u32(BEAT_PERIOD, 500)

    def on(self, value):
        self.m.u8(self.at + self.sym['lm_data'] + D_ON, value)

    def leds(self):
        return [(at, regs[:2]) for at, regs in self.m.log if at in (RING_COLOUR, RING_MODE, RING_PERIOD)]

    def beat_pass(self):
        """One pass of the beat loop, from its clock read to its sleep, with the registers its start sets."""
        m = self.m
        m.log.clear()
        for r, v in (('r5', LAST_TURN), ('r6', THIS_PASS), ('r8', BEAT_ENABLE), ('r9', 0x10624dd3), ('r10', BEAT_PERIOD),
                     ('r11', BEAT_PHASE), ('sp', self.m4emu.STACK_TOP)):
            m.reg(r, v)
        m.stray = None
        m.uc.emu_start(BEAT_PASS | 1, self.m4emu.RETURN, count=10_000)
        assert m.stray is None and m.reg('pc') == self.m4emu.RETURN


@pytest.mark.firmware
def test_a_gated_beat_pass_turns_nothing_and_holds_the_last_turn(m4emu):
    b = Built(m4emu, (BEAT_LOOP, BEAT_LOOP_END))
    red = b.m.u32(TAP_RED)
    b.on(1)
    b.m.u32(LAST_TURN, b.now - 400_000)
    b.beat_pass()
    assert b.leds() == [] and not b.m.calls(BEAT_TEST)
    assert b.m.u32(LAST_TURN) == b.m.u32(THIS_PASS) == b.now
    b.on(0)
    b.m.u32(LAST_TURN, b.now - 400_000)
    b.beat_pass()
    assert b.leds() == [(RING_COLOUR, (2, red)), (RING_MODE, (2, 1))]
    assert b.m.u32(LAST_TURN) == b.now - 400_000 + 250_000, 'half a period on'


@pytest.mark.firmware
def test_after_the_mode_the_beat_resumes_half_a_period_later_without_a_burst(m4emu):
    b = Built(m4emu, (BEAT_LOOP, BEAT_LOOP_END))
    b.on(1)
    start = b.now
    for ms in range(0, 10_001, 100):
        b.now = start + ms * MS
        b.beat_pass()
        assert b.leds() == []
    b.on(0)
    turns = []
    for ms in range(1, 1001):
        b.now = start + 10_000 * MS + ms * MS
        b.beat_pass()
        if b.leds():
            turns.append(ms)
    assert turns == [251, 501, 751]


@pytest.mark.firmware
def test_tap_led_set_up_does_nothing_in_the_mode(m4emu):
    b = Built(m4emu, (looper_mode.TAP_LED, looper_mode.TAP_LED + 0x84), (looper_mode.BEAT_ON, looper_mode.BEAT_ON + 0x60))
    b.m.stub(GUARD, lambda m: m.reg('r0', 0))

    def tempo(m):                   # Tempo: a float, 120 BPM
        m.write(m.reg('r1'), b'\x03' + struct.pack('<f', 120.0))
    b.m.stub(TEMPO_OF, tempo)
    b.m.stub(TONE_OF, lambda m: m.reg('r0', TONE))
    b.m.stub(pm.GET_VALUE, lambda m: (m.write(m.reg('r1'), struct.pack('<II', 1, 1)), m.reg('r0', 0)))
    b.on(1)
    b.m.u8(BEAT_ENABLE, 0)
    b.m.log.clear()
    b.m.call(looper_mode.TAP_LED, TAP_OBJ, 2)
    assert b.m.log == [] and b.m.read(BEAT_ENABLE, 1) == b'\0'
    b.on(0)
    b.m.call(looper_mode.TAP_LED, TAP_OBJ, 2)
    assert b.m.calls(SET_BEAT_PERIOD)[0][0] == 500, 'the period at 120 BPM'
    assert b.leds() == [(RING_COLOUR, (2, b.m.u32(TAP_RED))), (RING_MODE, (2, 1))] and b.m.read(BEAT_ENABLE, 1) == b'\1'


@pytest.mark.firmware
def test_beat_on_does_nothing_in_the_mode(m4emu):
    b = Built(m4emu, (looper_mode.BEAT_ON, looper_mode.BEAT_ON + 0x60))
    b.m.stub(GUARD, lambda m: m.reg('r0', 0))
    b.m.u8(BEAT_ENABLE, 0)
    b.on(1)
    b.m.log.clear()
    b.m.call(looper_mode.BEAT_ON)
    assert b.m.log == [] and b.m.read(BEAT_ENABLE, 1) == b'\0'
    b.on(0)
    b.m.call(looper_mode.BEAT_ON)
    assert b.leds() == [(RING_COLOUR, (2, b.m.u32(TAP_RED))), (RING_MODE, (2, 1))] and b.m.read(BEAT_ENABLE, 1) == b'\1'


@pytest.mark.firmware
def test_a_tempo_message_reaches_ring_2_only_through_the_guarded_set_up():
    """The tempo settings' message (IDs 14..16, 0x28dd25d8..0x28dd27b0) sets a TAP ring up by a call of 0x28dd0ab8, whose start the
    mode owns, and calls no ring setter itself."""
    read = reader(stock_e0())
    start, end = TEMPO_MESSAGE
    calls = setting_ids.bl_targets(struct.unpack(f'<{(end - start) // 2}H', read(start, end - start)), start)
    assert not set(calls.values()) & {RING_COLOUR, RING_MODE, RING_PERIOD}
    assert [start + 2 * i for i, target in calls.items() if target == looper_mode.TAP_LED] == [0x28dd27a6]
    assert read(0x28dd0b0e, 4) == pm.bl(0x28dd0b0e, looper_mode.BEAT_ON), 'the set-up starts the beat'


@pytest.mark.firmware
def test_the_build_hooks_the_labels_the_rings_and_the_beat(m4emu):
    b = Built(m4emu)
    read, stock = b.read, reader(stock_e0())
    for fn, prologue, before, after in ((looper_mode.LABEL_BUILDER, looper_mode.LABEL_BUILDER_STOCK, [], ['lm_label']),
                                        (looper_mode.LED_REFRESH, looper_mode.LED_REFRESH_STOCK, ['lm_led_before'],
                                         ['lm_led_after'])):
        assert stock(fn, 4) == prologue
        stub = branch_target(fn, read(fn, 4))
        tramp = stub - 8
        assert read(tramp, 8) == prologue + pm.thumb_bw(tramp + 4, fn + 4)
        want = pm.chain_cave(stub, tramp, [b.at + b.sym[h] for h in before], [b.at + b.sym[h] for h in after])
        assert read(stub, len(want)) == want
    for fn, prologue, name in ((looper_mode.TAP_LED, looper_mode.TAP_LED_STOCK, 'lm_tap_led'),
                               (looper_mode.BEAT_ON, looper_mode.BEAT_ON_STOCK, 'lm_beat_on')):
        assert stock(fn, 4) == prologue
        veneer = branch_target(fn, read(fn, 4))
        rd, moved = movw_movt(read(veneer, 8))
        assert rd == 12 and moved & 1 and read(moved - 1, 8) == prologue + pm.thumb_bw(moved + 3, fn + 4), 'the stock start'
        assert branch_target(veneer + 8, read(veneer + 8, 4)) == b.at + b.sym[name]
    assert stock(bpm.LED_SEND, 4) == bpm.LED_SEND_STOCK
    assert branch_target(bpm.LED_SEND, read(bpm.LED_SEND, 4)) == b.at + b.sym['lm_ledsend'], 'a build without bpm'
    assert stock(looper_mode.BEAT_CALL, 4) == pm.bl(looper_mode.BEAT_CALL, looper_mode.BEAT_TEST)
    assert read(looper_mode.BEAT_CALL, 4) == pm.bl(looper_mode.BEAT_CALL, b.at + b.sym['lm_beat_gate'])


@pytest.mark.firmware
@pytest.mark.parametrize('order', [10, 30])
@pytest.mark.parametrize('site, take', [
    (looper_mode.TAP_LED, lambda p: p.own_entry(looper_mode.TAP_LED, looper_mode.TAP_LED_STOCK, 'its own hook', p.add(b'\x70\x47'))),
    (looper_mode.BEAT_ON, lambda p: p.own_entry(looper_mode.BEAT_ON, looper_mode.BEAT_ON_STOCK, 'its own hook', p.add(b'\x70\x47'))),
    (looper_mode.BEAT_CALL, lambda p: p.own_call(looper_mode.BEAT_CALL, looper_mode.BEAT_TEST, 'its own call', p.add(b'\x70\x47'))),
    (looper_mode.WALK_TEST, lambda p: p.own_call(looper_mode.WALK_TEST, looper_mode.SHUFFLING_TEST, 'its own call',
                                                 p.add(b'\x70\x47'))),
    (looper_mode.LED_CALL, lambda p: p.own_call(looper_mode.LED_CALL, looper_mode.LED_LOOPER, 'its own call', p.add(b'\x70\x47'))),
    (looper_mode.LOAD_CALL, lambda p: p.own_call(looper_mode.LOAD_CALL, looper_mode.FS_FUNCTIONS, 'its own call',
                                                 p.add(b'\x70\x47'))),
    (looper_mode.SELECT_SITE, lambda p: p.own_call(looper_mode.SELECT_SITE, looper_mode.SET_BYPASS, 'its own call',
                                                   p.add(b'\x70\x47'))),
], ids=['tap led', 'beat on', 'beat test', 'walk test', 'led test', 'load call', 'select call'])
def test_a_second_owner_of_a_hook_fails_the_build(order, site, take):
    clash = types.SimpleNamespace(__name__='features.clash', ORDER=order, apply=take)
    mods = sorted(MODS + [clash], key=lambda f: (getattr(f, 'ORDER', 100), features.name(f)))
    with pytest.raises(SystemExit, match=f'both own {site:#x}'):
        built({'HX_LOOPER_MODE': '1', 'HX_LONG_PRESS': '1'}, mods)


# The feature, the lists and the build

XL_ITEMS = {   # the HX Stomp XL 3.80.0's 6 Switch Looper items in its lists 72 (mono) and 73 (stereo)
    72: '160000006d0f0000ffffffff98003620537769746368204c6f6f70657200000000000000000000000100000000000000',
    73: '16000000850f0000ffffffff99003620537769746368204c6f6f70657200000000000000000000000100000000000000',
}


def test_the_feature_needs_no_settings_and_comes_before_long_press():
    assert (looper_mode.FLAG, looper_mode.STOMP_ONLY, looper_mode.MENU) == ('HX_LOOPER_MODE', True, False)
    assert not hasattr(looper_mode, 'SETTINGS')
    order = [features.name(m) for m in MODS]
    assert order.index('looper_mode') < order.index('long_press')


@pytest.mark.firmware
def test_the_6sl_items_are_the_xls_and_follow_the_stock_items():
    read, on = built({'HX_LOOPER_MODE': '1', 'HX_LONG_PRESS': '1'})
    assert on == ['looper_mode', 'long_press', 'splash']
    stock = reader(stock_e0())
    A = pa.e0_device(pa._parse_e0_segments(stock_e0()))
    for idx in (72, 73):
        items = struct.unpack('<I', read(A.BLIST_PTR_TAB + 4 * idx, 4))[0]
        assert struct.unpack('<I', read(A.BLIST_CNT_TAB + 4 * idx, 4))[0] == 3
        assert read(items, 2 * looper_mode.ITEM) == stock(looper_mode.LISTS[idx][0], 2 * looper_mode.ITEM)
        assert read(items + 2 * looper_mode.ITEM, looper_mode.ITEM) == bytes.fromhex(XL_ITEMS[idx])


PIDMAP, BMAP = 0x2843dea8, 0x28449e7c      # preset ID -> name index; preset ID -> its browser item
BUILD_BMAP, KIND_OF, RECORD, ROM_MEMSET = 0x28e078fc, 0x28e07674, 0x28e099c4, 0x10001328
SCRATCH = 0x28f80000


def model_lookup(m4emu, e0):
    """The stock model lookup of Entry 0 e0 in unicorn, set up as at boot: the preset ID to name map and Table 1 sorted by name (done
    here as 0x28e01c20 does), then the browser map 0x28e078fc over e0's browser lists. -> lookup(pid): (its browser item, the
    block-kind lookup 0x28e07674's result and kind, the DSP-record builder 0x28e099c4's result, the record)."""
    segs = pa._parse_e0_segments(e0)
    A = pa.e0_device(segs)
    m = m4emu.M4(b'', m4emu.RETURN)
    for _, poff, slen, dst, _ in segs:
        if dst >= RAM_LO:
            m.write(dst, e0[poff:poff + slen])
    _, _, slen, dst, _ = segs[6]
    m.load(dst, m.read(dst, slen))
    m.stub(ROM_MEMSET, lambda m: m.write(m.reg('r0'), bytes([m.reg('r1') & 0xff]) * m.reg('r2')))
    table1 = m.u32(A.TAB1_BASE_PTRS[0])
    _, n = pa._decode_thumb_movw(m.read(A.TAB1_CNT_INSN, 4))
    rows = [m.read(table1 + 12 * i, 12) for i in range(n)]
    m.write(PIDMAP, b'\xff' * 0xd04)
    for row in rows:
        name, pid = struct.unpack_from('<IH', row)
        if pid <= 0x340:
            m.u32(PIDMAP + 4 * pid, name)
    m.write(table1, b''.join(sorted(rows, key=lambda row: struct.unpack_from('<I', row)[0])))
    assert m.call(BUILD_BMAP) == 0

    def signed(v):
        return v - (1 << 32) if v & 0x80000000 else v

    def lookup(pid):
        m.write(SCRATCH, b'\0' + struct.pack('<Ii', pid, -1) + bytes(7))
        m.write(SCRATCH + 0x20, b'\xee')
        kind_of = signed(m.call(KIND_OF, SCRATCH, SCRATCH + 0x20))
        m.write(SCRATCH + 0x100, bytes(0x60))
        record = signed(m.call(RECORD, SCRATCH, SCRATCH + 0x100))
        return m.u32(BMAP + 4 * pid), kind_of, m.read(SCRATCH + 0x20, 1)[0], record, m.read(SCRATCH + 0x100, 0x50)
    return lookup


@pytest.mark.firmware
def test_the_stock_model_lookup_finds_the_6sl_in_its_list(m4emu):
    """A preset holding a model no browser list has loads without its blocks (-302). With the build, the browser map has the 6 Switch
    Looper's item, the kind lookup gives the looper kind, and the record builder takes the category, list and index (+0x14, +0x15,
    +0x18) the category scan 0x28e01800 finds (through 0x28e09940): category 18, its list's place in it, index 2."""
    e0 = built_e0({'HX_LOOPER_MODE': '1', 'HX_LONG_PRESS': '1'})
    A = pa.e0_device(pa._parse_e0_segments(e0))
    built_lookup, stock_lookup = model_lookup(m4emu, e0), model_lookup(m4emu, stock_e0())
    for idx, (_, (one, _), _, _, pid, _) in looper_mode.LISTS.items():
        items = struct.unpack('<I', reader(e0)(A.BLIST_PTR_TAB + 4 * idx, 4))[0]
        item, kind_of, kind, record, rec = built_lookup(pid)
        assert (item, kind_of, kind, record) == (items + 2 * looper_mode.ITEM, 0, looper_mode.LOOPER_KIND, 0)
        assert (rec[0x14], rec[0x15], struct.unpack_from('<I', rec, 0x18)[0]) == (looper_mode.LOOPER_CATEGORY, idx % 4, 2)
        assert struct.unpack_from('<IH', rec, 4)[0] == looper_mode.LISTS[idx][3], 'its name index'
        item, kind_of, _, record, rec = built_lookup(one)
        assert (item, kind_of, record, rec[0x14], rec[0x15], rec[0x18]) == (items, 0, 0, looper_mode.LOOPER_CATEGORY, idx % 4, 0)
        assert stock_lookup(pid)[:2] == (0, -21) and stock_lookup(pid)[3] == -302


@pytest.mark.firmware
def test_the_stock_checks_hold_on_the_stock_image():
    read = reader(stock_e0())
    for at, stock, what in looper_mode.STOCK_CHECKS:
        assert read(at, len(stock) // 2) == bytes.fromhex(stock), what


@pytest.mark.firmware
@pytest.mark.parametrize('snapshots', [False, True])
def test_the_tick_chain_runs_lm_tick_first(m4emu, snapshots):
    """The footswitch tick's chain: the stock tick, then lm_tick, then more snapshots' snaps_tick when it is built."""
    flags = {'HX_LOOPER_MODE': '1', 'HX_LONG_PRESS': '1', **({'HX_MORE_SNAPSHOTS': '1'} if snapshots else {})}
    read = reader(built_e0(flags))
    _, sym = m4emu.assemble(looper_mode.MODULE, MODS, IDS, on=ON)
    at = branch_target(looper_mode.BEAT_CALL, read(looper_mode.BEAT_CALL, 4)) - sym['lm_beat_gate']
    stub = struct.unpack('<I', read(looper_mode.TICK_LIT, 4))[0] & ~1
    tick = pm.Asm(stub + 6)
    tick.movw_movt(12, looper_mode.TICK)
    assert read(stub + 6, 8) == tick.bytes(), 'the stock tick first'
    after, calls = stub + 2 + 4 + 8 + 6, []    # past push; ldm; movw, movt r12; blx r12, mov r4, mov r5 (pm.chain_cave)
    while read(after, 4) == bytes.fromhex('9de8 0f00'):     # ldm sp, {r0-r3}; bl handler
        calls.append(branch_target(after + 4, read(after + 4, 4)))
        after += 8
    assert calls[0] == at + sym['lm_tick'] and len(calls) == 1 + snapshots


@pytest.mark.firmware
def test_the_build_owns_the_walk_test_the_led_test_the_load_call_and_the_select_call_and_chains_the_tick(m4emu):
    e0 = built_e0({'HX_LOOPER_MODE': '1', 'HX_LONG_PRESS': '1', 'HX_MORE_SNAPSHOTS': '1'})
    read, stock = reader(e0), reader(stock_e0())
    _, sym = m4emu.assemble(looper_mode.MODULE, MODS, IDS, on=ON)
    at = branch_target(looper_mode.BEAT_CALL, read(looper_mode.BEAT_CALL, 4)) - sym['lm_beat_gate']
    for site, target, handler in ((looper_mode.WALK_TEST, looper_mode.SHUFFLING_TEST, 'lm_walk_test'),
                                  (looper_mode.LED_CALL, looper_mode.LED_LOOPER, 'lm_led_looper'),
                                  (looper_mode.LOAD_CALL, looper_mode.FS_FUNCTIONS, 'lm_loaded'),
                                  (looper_mode.SELECT_SITE, looper_mode.SET_BYPASS, 'lm_select')):
        assert stock(site, 4) == pm.bl(site, target)
        assert branch_target(site, read(site, 4)) == at + sym[handler]
    assert read(looper_mode.TICK_LIT, 4) != stock(looper_mode.TICK_LIT, 4)
    for setting in long_press.settings_with(ON)[:5]:
        assert_virtual(e0, long_press, setting)


@pytest.mark.firmware
@pytest.mark.parametrize('flag', ['HX_CLICK', 'HX_HOLD_SUSTAIN'])
def test_with_blocks_off_the_select_call_stays_its_and_asks_the_mode_first(m4emu, monkeypatch, flag):
    seen, real = {}, pm.Patch.module

    def module(self, path, inc=None):
        seen[path] = inc
        return real(self, path, inc)

    monkeypatch.setattr(pm.Patch, 'module', module)
    read, on = built({'HX_LOOPER_MODE': '1', 'HX_LONG_PRESS': '1', flag: '1'})
    assert on.index('looper_mode') < on.index('blocks_off'), 'the mode is built first, so blocks_off knows its address'
    lm_code, lm_sym = m4emu.assemble(looper_mode.MODULE, MODS, IDS, on=ON)
    lm_at = branch_target(looper_mode.BEAT_CALL, read(looper_mode.BEAT_CALL, 4)) - lm_sym['lm_beat_gate']
    assert read(lm_at, len(lm_code)) == lm_code
    ids = [blocks_off.PRESET_IDS[flag]]
    assert seen[blocks_off.MODULE] == {'blocks_off.inc': blocks_off.inc(ids, lm_at + lm_sym['lm_select_skips'])}
    code, sym = m4emu.assemble(blocks_off.MODULE, MODS, IDS, inc=seen[blocks_off.MODULE])
    at = branch_target(looper_mode.SELECT_SITE, read(looper_mode.SELECT_SITE, 4)) - sym['blocks_off_select']
    assert read(at, len(code)) == code
    assert struct.pack('<I', (lm_at + lm_sym['lm_select_skips']) | 1) in code, 'its literal of lm_select_skips'


@pytest.mark.firmware
def test_the_build_needs_long_press():
    with pytest.raises(SystemExit, match='looper_mode: HX_LOOPER_MODE needs HX_LONG_PRESS'):
        built({'HX_LOOPER_MODE': '1'})


@pytest.mark.firmware
def test_without_the_flag_the_lists_and_the_calls_stay_stock():
    read, on = built({'HX_LONG_PRESS': '1'})
    stock = reader(stock_e0())
    assert 'looper_mode' not in on
    for site in (looper_mode.WALK_TEST, looper_mode.LED_CALL, looper_mode.LOAD_CALL, looper_mode.SELECT_SITE, looper_mode.TICK_LIT,
                 0x28e3e12c, 0x28e3e25c, looper_mode.LABEL_BUILDER, looper_mode.LED_REFRESH, looper_mode.BEAT_CALL,
                 looper_mode.TAP_LED, looper_mode.BEAT_ON):
        assert read(site, 8) == stock(site, 8)


@pytest.mark.firmware
def test_builds_with_the_footswitch_features():
    _, on = built({f: '1' for f in ('HX_LOOPER_MODE', 'HX_LONG_PRESS', 'HX_LOOPER', 'HX_MORE_SNAPSHOTS', 'HX_TAP_COLOR', 'HX_BPM',
                                    'HX_PRESET_COLOR', 'HX_CC_TAP', 'HX_FOOTSWITCH_VIEW', 'HX_LABEL_COLOR')})
    assert on.index('looper_mode') < on.index('bpm') < on.index('long_press')


@pytest.mark.firmware
def test_left_out_of_the_xl():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    _, on = pm.menu_entries(lambda n: pa.get_entry_swapped(archive, n), MODS, {'HX_LOOPER_MODE': '1', 'HX_LONG_PRESS': '1'}, IDS,
                            layout=pm.XL_MENU)
    assert 'looper_mode' not in [features.name(m) for m in on] and 'long_press' in [features.name(m) for m in on]

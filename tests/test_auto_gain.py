"""Global Setting Auto-Gain, tools/features/dist_xover.py and src/m4/dist_xover.s: the handlers in unicorn (the setting sent inside
USB Input Trim as the code word trim + 1000 * (40 + on), then the plain trim, after path A's send at an app's rebuild and after a
routing change, again on a turn of the setting and on a page repaint that changed it), and the firmware it builds (its section,
the virtual setting, the hooks)."""
import struct

import pytest

import features
import setting_ids
from features import dist_xover as ag
from firmware import assert_virtual, branch_target, built, built_e0

MODS = features.load()
IDS = setting_ids.by_name()
ID = IDS['dist_xover.auto_gain']
MOD = 0x28e60000
GET_VALUE = 0x28e1f844
PARAM_FIND, PARAM_SEND = 0x28df35a0, 0x28df35e8
TRIM_NAME, TRIM_ID, TRIM_TYPE = 4209, 0x99, 1       # usbInGain0_1, USB In 1/2 Trim, a stand-in for its store's type
DATA = 0x30000000                           # a context, its app array and its parameter context
CTX, APPS, PCTX, INST, HANDLE = DATA, DATA + 0x100, DATA + 0x10000, 0x7777, 0x5150
APP_SIZE = 0x6484
_code = {}


class Gain:
    """dist_xover.s in tests/m4emu.py's M4: GET_VALUE answers self.value (None: unset) and self.trim; the sends logged."""

    def __init__(self, m4emu):
        if 'ag' not in _code:
            _code['ag'] = m4emu.assemble('src/m4/dist_xover.s', MODS, IDS)
        code, self.sym = _code['ag']
        self.m = m4emu.M4(code, MOD)
        self.value, self.trim, self.has_param, self.sent = None, -12.5, True, []
        self.m.stub(GET_VALUE, self.get_value)
        self.m.stub(PARAM_FIND, self.find)
        self.m.stub(PARAM_SEND, self.param)
        self.m.map(DATA, 0x20000)
        self.m.u32(CTX, APPS)
        self.m.u32(CTX + 0xc, PCTX - 4)
        for k in range(2):
            self.m.u32(APPS + APP_SIZE * k + 0xac8, INST + k)

    def find(self, m):
        assert (m.reg('r0'), m.reg('r2')) == (PCTX, TRIM_NAME), 'USB Input Trim, usbInGain0_1'
        if self.has_param:
            m.u32(m.reg('r3'), HANDLE)
        m.reg('r0', 0 if self.has_param else -3)

    def param(self, m):
        assert (m.reg('r0'), m.reg('r2')) == (PCTX, HANDLE)
        kind, value = struct.unpack('<Bxxxf', m.read(m.reg('r3'), 8))
        k = round(value / 1000) if value > 500 else None
        self.sent.append((m.reg('r1') - INST, kind, None if k is None else k - 40, value - 1000 * (k or 0)))

    def get_value(self, m):
        if m.reg('r0') == TRIM_ID:
            if self.trim is None:
                m.reg('r0', -1)
            else:
                m.write(m.reg('r1'), struct.pack('<If', TRIM_TYPE, self.trim))
                m.reg('r0', 0)
            return
        assert m.reg('r0') == ID
        if self.value is None:
            m.reg('r0', -1)
        else:
            m.write(m.reg('r1'), struct.pack('<II', 2, self.value))
            m.reg('r0', 0)

    def run(self, sym, *args):
        """The sends (app index, trim type, on or None for the plain trim, trim) a handler made."""
        before = len(self.sent)
        self.m.call(MOD + self.sym[sym], *args)
        return self.sent[before:]


@pytest.fixture
def gain(m4emu):
    return Gain(m4emu)


def sends(app, on, trim=-12.5, kind=TRIM_TYPE):
    """The code word with the setting, then the plain trim."""
    return [(app, kind, on, pytest.approx(trim)), (app, kind, None, pytest.approx(trim))]


def test_feature_setting():
    s, = ag.SETTINGS
    assert ag.FLAG == 'HX_DIST_XOVER' and ag.WEB == 'dsp' and ag.TITLE == 'Distortion'
    assert s.values == (b'Off', b'On') and s.default == 0, 'Off by default: the stock level until a player turns it on'
    top, bottom = s.label.split(b'\n')
    assert len(top) <= 8 and len(bottom) <= 9
    assert (ID, 111, 8, 2) in [(v, c, b, n) for v, c, b, n, who, _ in setting_ids.VIRTUAL if who == 'dist_xover.auto_gain']


@pytest.mark.parametrize('value, on', [(None, 0), (0, 0), (1, 1)])
def test_path_a_at_a_rebuild_sends_the_setting_then_the_trim(gain, value, on):
    gain.value = value
    assert gain.run('ag_sent', CTX, APPS, 0, 1) == sends(0, on)
    assert gain.run('ag_sent', CTX, APPS, 1, 0) == [], 'path B: nothing'


@pytest.mark.parametrize('dsp', [0, 1])
def test_a_routing_change_of_path_a_sends_it_to_that_app(gain, dsp):
    gain.value = 1
    assert gain.run('ag_routed', CTX, 0, dsp, 1) == sends(dsp, 1)
    assert gain.run('ag_routed', CTX, 1, dsp, 1) == []


@pytest.mark.parametrize('trim', [-60.0, 0.0, 12.0])
def test_the_last_value_is_the_plain_trim(gain, trim):
    # the I/O init copies the app's last usbInGain0_1 into USB In 1/2 Trim; without USB monitoring's guard a code word would land there
    gain.trim, gain.value = trim, 1
    sent = gain.run('ag_sent', CTX, APPS, 0, 1)
    assert sent == sends(0, 1, trim) and sent[-1][2] is None


def test_no_trim_stored_sends_0_db(gain):
    gain.trim = None
    assert gain.run('ag_sent', CTX, APPS, 0, 1) == sends(0, 0, 0.0, 0), 'type 0, as USB monitoring sends it'


def test_no_trim_parameter_sends_nothing(gain):
    gain.has_param = False
    assert gain.run('ag_sent', CTX, APPS, 0, 1) == []


def test_a_turn_sends_again_after_the_first_send(gain):
    assert gain.run('ag_changed', 0x3333, ID) == [], 'no context yet'
    gain.run('ag_sent', CTX, APPS, 0, 1)
    gain.value = 1
    assert gain.run('ag_changed', 0x3333, ID) == sends(0, 1)
    assert gain.run('ag_changed', 0x3333, ID + 1) == [], 'another setting'


def test_a_page_repaint_sends_only_a_change(gain):
    assert gain.run('ag_page', 0x3333) == []
    gain.run('ag_sent', CTX, APPS, 0, 1)
    assert gain.run('ag_page', 0x3333) == []
    gain.value = 1
    assert gain.run('ag_page', 0x3333) == sends(0, 1)
    assert gain.run('ag_page', 0x3333) == []
    gain.value = 0
    assert gain.run('ag_page', 0x3333) == sends(0, 0)


def test_off_unless_asked_for():
    assert ag not in features.enabled(MODS, {})
    assert ag in features.enabled(MODS, {'HX_DIST_XOVER': '1'})


@pytest.mark.firmware
@pytest.mark.parametrize('env', [{'HX_DIST_XOVER': '1'}, {'HX_DIST_XOVER': '1', 'HX_USB_MONITOR': '1'},
                                 {'HX_DIST_XOVER': '1', 'HX_USB_MONITOR': '1', 'HX_PHONES_BLOCK': '1'}])
def test_firmware(env):
    read, on = built(env, MODS)
    assert 'dist_xover' in on
    for fn, stock in ((ag.ROUTE, ag.ROUTE_STOCK), (ag.CHANGED, ag.CHANGED_STOCK), (ag.PAGE, ag.PAGE_STOCK)):
        assert read(fn, 4) != stock, f'{fn:#x} is chained'
        assert branch_target(fn, read(fn, 4)) > fn, f'{fn:#x} branches to its chain'
    assert branch_target(ag.REBUILD_SEND_A, read(ag.REBUILD_SEND_A, 4)) != ag.SEND_FN, 'path A\'s rebuild send is chained'
    assert branch_target(0x28dffcee, read(0x28dffcee, 4)) == ag.SEND_FN, 'path B\'s is not'
    assert_virtual(built_e0(env, MODS), ag, ag.SETTINGS[0])

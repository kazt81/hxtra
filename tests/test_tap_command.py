"""tools/features/tap_command.py and src/m4/tap_command.s: the handlers in unicorn (a Tap command taps and any other fires as stock,
the Command knob's places and turns on an FS slot, which rings blink, the stock beat kept going and its turns, the period from the
BPM), the stock code and tables they rely on (type 9 is complete and inert on stock, the FS list, the beat's sites), and the firmware
it builds."""
import hashlib
import os
import struct

import pytest

import features
import patch_amp as pa
import patch_menu as pm
import setting_ids
from features import tap_color as tc, tap_command as cmd
from firmware import branch_target, built, menu_entry0, reader, stock_e0

MODS = features.load()
IDS = setting_ids.by_name()
MOD = 0x28e60000
TAP_LED, TAP_LED_AGAIN = 0x28e70000, 0x28e70100
CC = 0x281252b8
CC_TYPES = CC + 0x74
FS_FUNCTIONS, FS_STATE_OBJ = 0x28128a74, 0x28128a70
TAP_CORE, GET_VALUE, EXT_CLOCK, LED_COLOUR = 0x28d9bfa8, 0x28e1f844, 0x28d9685c, 0x28db81fc
STRCPY, NODE = 0x28daad94, 0x28700000
FS_OBJ, FS_NODE, FS_LISTS, NODES = 0x28d96084, 0x28dd7218, 0x28128a80, 0x28700100     # node k at NODES + 0x40k
RED, BLUE, RED_WORD, BLUE_WORD = 0x28e280b0, 0x28e280ac, 0x0300ff, 0xff3200
BEAT_PERIOD, BEAT_ON = 0x281ccc44, 0x281ccc48
TAP_FN, STOMP = 1, 2
LP_BANK = 0x28f70000                # long press's lp_bank_live, a stub here: the live Stomp bank, 0 A
FS_LIST = (0, 1, 2, 4, 5, 6, 12, 9, 14, 15, 16)          # None .. Hotkey, Tap, Preset, Snapshot, Looper
STOCK_FS_LIST = (0, 1, 2, 4, 5, 6, 12, 14, 15, 16)
_code = {}


def tap_inc(colour):
    led, again = (TAP_LED | 1, TAP_LED_AGAIN | 1) if colour else (0, 0)
    return f'.equ TAP_LED, {led:#x}\n.equ TAP_LED_AGAIN, {again:#x}\n'


class Tap:
    """tap_command.s in tests/m4emu.py's M4, built with Tap LED Color or without. self.values answers GET_VALUE by ID (missing:
    unset); self.ext is the external clock flag; self.stock what the stock place and turn return. The stubs log their calls."""

    def __init__(self, m4emu, colour=False, profile=cmd.STOMP, lp_bank=False):
        self.profile = profile
        key = (colour, profile is cmd.XL, lp_bank)
        if key not in _code:
            inc = cmd.command_inc(profile, LP_BANK | 1 if lp_bank else 0)
            _code[key] = m4emu.assemble(cmd.MODULE, MODS, IDS, inc={'tap.inc': tap_inc(colour), 'tap_command.inc': inc},
                                        layout=profile.layout)
        code, self.sym = _code[key]
        self.m = m4emu.M4(code, MOD)
        self.bank = 0
        if lp_bank:
            self.m.stub(LP_BANK, lambda m: m.reg('r0', self.bank))
        self.values, self.ext, self.stock = {26: 1, 14: 0, 16: 120.0}, 0, 0
        for fn in (profile.fire, profile.tap_core, profile.led_colour, profile.led_mode, TAP_LED, TAP_LED_AGAIN):
            self.m.stub(fn)
        self.m.stub(profile.strcpy, lambda m: m.write(m.reg('r0'), m.read(m.reg('r1'), 16).split(b'\0')[0] + b'\0'))
        self.nodes = set(range(profile.footswitches))
        self.m.stub(profile.fs_object, lambda m: m.reg('r0', FS_LISTS))
        self.m.stub(profile.fs_node, lambda m: m.reg('r0', NODES + 0x40 * m.reg('r1') if m.reg('r1') in self.nodes else 0))
        self.m.write(NODES, bytes(0x40 * profile.footswitches))
        for fn in (profile.choice, profile.step, profile.node_name):
            self.m.stub(fn, lambda m: m.reg('r0', self.stock))
        self.m.stub(profile.fs_state, lambda m: m.reg('r0', FS_STATE_OBJ))
        self.m.stub(profile.external, lambda m: m.reg('r0', self.ext))
        self.m.stub(profile.get, self._get)
        self.m.u32(profile.red, RED_WORD)
        self.m.u32(profile.blue, BLUE_WORD)
        dedicated = 2 if profile is cmd.STOMP else profile.footswitches - 1
        self.footswitches((TAP_FN if k == dedicated else STOMP for k in range(profile.footswitches)),
                          (0,) * profile.footswitches)

    def _get(self, m):
        pid, out = m.reg('r0'), m.reg('r1')
        if pid not in self.values:
            return m.reg('r0', -1)
        v = self.values[pid]
        m.write(out + 4, struct.pack('<f', v) if isinstance(v, float) else struct.pack('<I', v))
        m.reg('r0', 0)

    def footswitches(self, functions, types):
        functions, types = tuple(functions), tuple(types)
        for k, (f, t) in enumerate(zip(functions, types)):
            self.m.write(self.profile.function_slots + 2 * k, bytes([f, 0]))
            self.m.u8(self.profile.cc + 0x74 + 6 + k, t)
        dedicated_index = 2 if self.profile is cmd.STOMP else self.profile.footswitches - 1
        self.m.u8(FS_STATE_OBJ + self.profile.dedicated_tap, functions[dedicated_index])

    def call(self, sym, *args):
        self.m.log.clear()
        return self.m.call(MOD + self.sym[sym], *args)

    def calls(self, *fns):
        return [(f, regs) for f, regs in self.m.log if f in fns]

    def leds(self):
        return [(f, regs[:2]) for f, regs in self.m.log
            if f in (self.profile.led_colour, self.profile.led_mode, TAP_LED, TAP_LED_AGAIN)]


@pytest.fixture
def tap(m4emu):
    return Tap(m4emu)


@pytest.fixture
def coloured(m4emu):
    return Tap(m4emu, colour=True)


@pytest.fixture
def xl_tap(m4emu):
    return Tap(m4emu, profile=cmd.XL)


def test_feature_has_no_settings_and_runs_after_tap_color():
    assert not hasattr(cmd, 'SETTINGS') and cmd.MENU is False
    assert cmd.ORDER > getattr(tc, 'ORDER', 100)


def test_xl_tap_command_hooks_cover_all_assignable_slots(xl_tap):
    for slot in range(6, 14):
        xl_tap.m.u8(xl_tap.profile.cc + 0x74 + slot, 9)
        xl_tap.call('tc_fire', xl_tap.profile.cc, slot, 1, 0)
        assert xl_tap.calls(xl_tap.profile.tap_core, xl_tap.profile.fire)[-1][0] == xl_tap.profile.tap_core


@pytest.mark.parametrize('slot', [0, 5, 14, 15])
def test_xl_a_type_9_outside_the_fs_slots_fires_as_stock(xl_tap, slot):
    xl_tap.m.u8(xl_tap.profile.cc + 0x74 + slot, 9)
    xl_tap.call('tc_fire', xl_tap.profile.cc, slot, 1, 0)
    assert xl_tap.calls(xl_tap.profile.tap_core, xl_tap.profile.fire) == [(xl_tap.profile.fire, (xl_tap.profile.cc, slot, 1, 0))]


@pytest.mark.firmware
def test_xl_build_installs_all_tap_command_hooks_and_tables():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    load = lambda n: pa.get_entry_swapped(archive, n)
    entries, enabled = pm.menu_entries(load, MODS, {cmd.FLAG: '1', tc.FLAG: '1', 'HX_BPM': '1'}, IDS,
                                       layout=pm.XL_MENU)
    assert cmd in enabled and tc in enabled and 'bpm' in {features.name(feature) for feature in enabled}
    read, stock = reader(entries[0]), reader(load(0))
    for site, original, _ in cmd.XL.hook_calls:
        assert read(site, 4) != stock(site, 4), hex(site)
    assert read(cmd.XL.names + 8 * cmd.TAP, 8) == b'Tap\0\0\0\0\0'
    assert read(cmd.XL.counts + cmd.TAP, 1) == b'\x01'
    assert all(read(cmd.XL.choices + 4 * slot, 4) == (cmd.XL.choice_count + 1).to_bytes(4, 'little')
               for slot in cmd.XL.slots)


def test_xl_tap_commands_light_six_rings_but_not_over_dedicated_tap(xl_tap):
    xl_tap.footswitches((STOMP,) * 7 + (TAP_FN,), (9, 9, 9, 9, 9, 9, 0, 0))
    assert xl_tap.call('tc_active') == 0b111111
    xl_tap.call('tc_on')
    assert xl_tap.leds() == []

    xl_tap.footswitches((STOMP,) * 8, (9, 9, 0, 0, 0, 0, 0, 0))
    xl_tap.call('tc_on')
    assert xl_tap.leds() == [(xl_tap.profile.led_colour, (0, RED_WORD)), (xl_tap.profile.led_mode, (0, 1)),
                             (xl_tap.profile.led_colour, (1, RED_WORD)), (xl_tap.profile.led_mode, (1, 1))]

    xl_tap.m.log.clear()
    xl_tap.footswitches((STOMP,) * 7 + (TAP_FN,), (9, 9, 0, 0, 0, 0, 0, 0))
    xl_tap.call('tc_sync_on', xl_tap.profile.dedicated_ring, 1)
    assert xl_tap.leds()[:2] == [(xl_tap.profile.led_mode, (xl_tap.profile.dedicated_ring, 1)),
                                  (xl_tap.profile.led_colour, (0, RED_WORD))]


@pytest.mark.parametrize('handler', ['tc_refresh', 'tc_tempo'])
@pytest.mark.parametrize('dedicated, fs3, runs', [(TAP_FN, STOMP, False), (STOMP, TAP_FN, True)])
def test_xl_the_tempo_follows_the_dedicated_tap_not_fs3(xl_tap, handler, dedicated, fs3, runs):
    xl_tap.m.stub(xl_tap.profile.refresh_next)
    functions = [STOMP] * xl_tap.profile.footswitches
    functions[2], functions[-1] = fs3, dedicated
    xl_tap.footswitches(functions, (9,) + (0,) * (xl_tap.profile.footswitches - 1))
    xl_tap.m.u32(xl_tap.profile.beat_period, 1234)
    xl_tap.m.u8(xl_tap.profile.beat_on, 0)
    xl_tap.call(handler)
    assert xl_tap.m.u32(xl_tap.profile.beat_period) == (500 if runs else 1234)
    assert xl_tap.m.read(xl_tap.profile.beat_on, 1) == (b'\x01' if runs else b'\x00')
    if handler == 'tc_refresh':
        assert xl_tap.m.log[-1][0] == xl_tap.profile.refresh_next


def test_xl_a_tempo_change_after_the_first_ring_goes_to_stock(xl_tap):
    xl_tap.footswitches((STOMP,) * xl_tap.profile.footswitches, (9,) + (0,) * (xl_tap.profile.footswitches - 1))
    xl_tap.m.u32(xl_tap.profile.beat_period, 1234)
    assert xl_tap.call('tc_setting') == FS_STATE_OBJ, 'call() enters with r4 = 0x1004, a later ring'
    assert xl_tap.m.u32(xl_tap.profile.beat_period) == 1234
    assert xl_tap.calls(xl_tap.profile.get) == []


@pytest.mark.parametrize('slot', range(6, 11))
def test_a_tap_command_taps_and_fires_nothing(tap, slot):
    tap.m.u8(CC_TYPES + slot, 9)
    tap.call('tc_fire', CC, slot, 1, 0)
    assert [f for f, _ in tap.calls(TAP_CORE, cmd.FIRE)] == [TAP_CORE]


@pytest.mark.parametrize('k', range(5))
def test_a_tap_leaves_its_command_shown_on(tap, k):
    tap.m.u8(CC_TYPES + 6 + k, 9)
    tap.call('tc_fire', CC, 6 + k, 0, 0)
    assert tap.m.read(NODES + 0x40 * k + 0x20, 1) == b'\x01', 'the toggle flipped it off; the label stays lit'
    assert [regs[:2] for _, regs in tap.calls(FS_NODE)] == [(FS_LISTS, k)]


def test_a_refresh_shows_every_stomp_tap_command_on(tap):
    tap.footswitches((STOMP, STOMP, TAP_FN, STOMP, 6), (9, 0, 9, 9, 9))
    tap.nodes = {0, 2, 4}
    tap.call('tc_refresh')
    assert [tap.m.read(NODES + 0x40 * k + 0x20, 1)[0] for k in range(5)] == [1, 0, 0, 0, 0], \
        'FS1 only: FS3 is TAP, FS4 has no node, FS5 is not a Stomp switch'


@pytest.mark.parametrize('ctype', [0, 1, 2, 4, 5, 6, 12, 14, 15, 16])
def test_every_other_command_fires_as_stock_with_its_arguments(tap, ctype):
    tap.m.u8(CC_TYPES + 8, ctype)
    tap.call('tc_fire', CC, 8, 0, 1)
    assert tap.calls(TAP_CORE, cmd.FIRE) == [(cmd.FIRE, (CC, 8, 0, 1))]


def test_a_tap_sets_the_beat_going_for_a_tap_ring(tap):
    tap.footswitches((STOMP,) * 5, (9, 0, 0, 0, 0))
    tap.m.u8(CC_TYPES + 6, 9)
    tap.call('tc_fire', CC, 6, 1, 0)
    assert tap.m.u32(BEAT_PERIOD) == 500 and tap.m.read(BEAT_ON, 1) == b'\x01'


def test_a_tap_command_gets_a_footswitch_node_named_tap(tap):
    tap.m.write(NODE, bytes(0x40))
    assert tap.call('tc_node', NODE, 9) == 1
    assert tap.m.read(NODE + 0x24, 4) == b'Tap\0'
    assert not tap.calls(cmd.NODE_NAME)


@pytest.mark.parametrize('ctype', [1, 2, 7, 13, 16])
def test_every_other_type_is_named_as_stock(tap, ctype):
    tap.stock = 1
    assert tap.call('tc_node', NODE, ctype) == 1
    assert tap.calls(cmd.NODE_NAME, STRCPY) == [(cmd.NODE_NAME, (NODE, ctype, 0, 0))]


@pytest.mark.parametrize('slot', range(6, 11))
def test_tap_has_its_own_place_on_an_fs_slots_knob(tap, slot):
    assert tap.call('tc_choice', CC, slot, 9) == 7
    assert not tap.calls(cmd.CHOICE)


@pytest.mark.parametrize('stock, ours', [(0, 0), (6, 6), (7, 8), (8, 9), (9, 10)])
def test_preset_snapshot_and_looper_move_one_place_up(tap, stock, ours):
    tap.stock = stock
    assert tap.call('tc_choice', CC, 7, 14) == ours


@pytest.mark.parametrize('slot', [0, 5, 11, 12])
def test_instant_and_exp_slots_keep_the_stock_places(tap, slot):
    tap.stock = 3
    assert tap.call('tc_choice', CC, slot, 9) == 3
    assert tap.calls(cmd.CHOICE) == [(cmd.CHOICE, (CC, slot, 9, 0))]


@pytest.mark.parametrize('i', range(len(FS_LIST)))
def test_the_command_knob_steps_along_the_fs_list_and_stops_at_its_ends(tap, i):
    t = FS_LIST[i]
    assert tap.call('tc_step', CC, 8, t, 1) == FS_LIST[min(i + 1, len(FS_LIST) - 1)]
    assert tap.call('tc_step', CC, 8, t, 2) == FS_LIST[min(i + 1, len(FS_LIST) - 1)], 'one place a call, as stock'
    assert tap.call('tc_step', CC, 8, t, -1 & 0xffffffff) == FS_LIST[max(i - 1, 0)]
    assert not tap.calls(cmd.STEP)


@pytest.mark.parametrize('t', [3, 7, 13, 17, 21])
def test_a_type_not_on_the_fs_list_steps_as_none(tap, t):
    assert tap.call('tc_step', CC, 6, t, 1) == 1
    assert tap.call('tc_step', CC, 6, t, -1 & 0xffffffff) == 0


@pytest.mark.parametrize('slot', [0, 5, 11, 12])
def test_instant_and_exp_slots_step_as_stock(tap, slot):
    tap.stock = 18
    assert tap.call('tc_step', CC, slot, 0, 1) == 18
    assert tap.calls(cmd.STEP) == [(cmd.STEP, (CC, slot, 0, 1))]


@pytest.mark.parametrize('functions, types, rings', [
    ((STOMP, STOMP, TAP_FN), (9, 0, 0), 0b001),
    ((STOMP, STOMP, STOMP), (9, 9, 9), 0b111),
    ((STOMP, STOMP, STOMP), (0, 9, 1), 0b010),
    ((5, 6, TAP_FN), (9, 9, 9), 0b000),          # Scroll mode's FS1/FS2, and FS3 TAP: not Stomp switches
    ((13, 13, 13), (9, 9, 9), 0b000),            # Preset mode
    ((14, 14, 14), (9, 9, 9), 0b000),            # Snapshot mode
])
def test_only_stomp_switches_with_a_tap_command_blink(tap, functions, types, rings):
    tap.footswitches(functions + (STOMP, STOMP), types + (9, 9))
    assert tap.call('tc_active') == rings


def test_the_beat_runs_as_stock_while_fs3_is_tap(tap):
    tap.footswitches((STOMP, STOMP, TAP_FN, STOMP, STOMP), (9, 0, 0, 0, 0))
    assert tap.call('tc_running') == FS_STATE_OBJ


def test_the_beat_stops_as_stock_without_a_tap_ring(tap):
    tap.footswitches((STOMP,) * 5, (0, 0, 0, 9, 9))
    assert tap.call('tc_running') == FS_STATE_OBJ


def test_a_tap_ring_keeps_the_beat_running(tap):
    tap.footswitches((STOMP,) * 5, (0, 9, 0, 0, 0))
    state = tap.call('tc_running')
    assert state != FS_STATE_OBJ and tap.m.read(state + 8, 1) == b'\x01', 'FS3 reads TAP'


def test_the_turn_on_lights_each_tap_ring_red_and_hands_back_the_real_state(tap):
    tap.footswitches((STOMP,) * 5, (9, 0, 9, 0, 0))
    assert tap.call('tc_on') == FS_STATE_OBJ
    assert tap.leds() == [(LED_COLOUR, (0, RED_WORD)), (cmd.LED_MODE, (0, 1)), (LED_COLOUR, (2, RED_WORD)), (cmd.LED_MODE, (2, 1))]


def test_external_clock_lights_them_blue(tap):
    tap.ext = 1
    tap.footswitches((STOMP,) * 5, (0, 9, 0, 0, 0))
    tap.call('tc_on')
    assert tap.leds() == [(LED_COLOUR, (1, BLUE_WORD)), (cmd.LED_MODE, (1, 1))]


def test_without_a_tap_ring_the_turn_on_lights_nothing(tap):
    assert tap.call('tc_on') == FS_STATE_OBJ
    assert tap.leds() == []


def test_with_tap_led_color_the_first_ring_moves_its_colour_on(coloured):
    coloured.footswitches((STOMP,) * 5, (9, 9, 0, 0, 0))
    coloured.call('tc_on')
    assert coloured.leds() == [(TAP_LED, (0, RED_WORD)), (cmd.LED_MODE, (0, 1)), (TAP_LED_AGAIN, (1, RED_WORD)),
                               (cmd.LED_MODE, (1, 1))]


def test_with_fs3_tap_its_own_turn_moves_the_colour_on(coloured):
    coloured.footswitches((STOMP, STOMP, TAP_FN, STOMP, STOMP), (9, 0, 0, 0, 0))
    coloured.call('tc_on')
    assert coloured.leds() == [(TAP_LED_AGAIN, (0, RED_WORD)), (cmd.LED_MODE, (0, 1))]


def test_the_turn_off_turns_off_fs3_only_when_it_is_tap(tap):
    tap.footswitches((STOMP,) * 5, (9, 0, 0, 0, 0))
    tap.call('tc_off', 2, 0)
    assert tap.leds() == [(cmd.LED_MODE, (0, 0))]
    tap.footswitches((STOMP, STOMP, TAP_FN, STOMP, STOMP), (0, 9, 0, 0, 0))
    tap.call('tc_off', 2, 0)
    assert tap.leds() == [(cmd.LED_MODE, (2, 0)), (cmd.LED_MODE, (1, 0))]


@pytest.mark.parametrize('handler', ['tc_refresh', 'tc_setting'])
@pytest.mark.parametrize('bpm', [40.0, 60.0, 97.3, 120.0, 133.0, 240.0, 1.0, 1000.0])
def test_the_refresh_and_a_tempo_change_set_the_period_as_stock_works_it_out(tap, bpm, handler):
    tap.footswitches((STOMP,) * 5, (0, 0, 9, 0, 0))
    tap.values.update({14: 2, 15: bpm, 16: 333.0})
    assert tap.call(handler) == FS_STATE_OBJ
    assert abs(tap.m.u32(BEAT_PERIOD) - int(60000 / bpm)) <= 1
    assert tap.m.read(BEAT_ON, 1) == b'\x01'


@pytest.mark.parametrize('select, bpm', [(0, 16), (1, 16), (2, 15)])
def test_tempo_select_picks_the_bpm_setting_as_stock(tap, select, bpm):
    tap.footswitches((STOMP,) * 5, (9, 0, 0, 0, 0))
    tap.values.update({14: select, 15: 60.0, 16: 120.0})
    tap.call('tc_refresh')
    assert tap.m.u32(BEAT_PERIOD) == {15: 1000, 16: 500}[bpm]


@pytest.mark.parametrize('handler', ['tc_refresh', 'tc_setting'])
@pytest.mark.parametrize('case', ['fs3 tap', 'no tap ring', 'tap led off', 'tap led unset', 'no tempo', 'tempo too fast'])
def test_the_refresh_and_a_tempo_change_leave_the_period_alone(tap, case, handler):
    tap.footswitches((STOMP,) * 5, (9, 0, 0, 0, 0))
    if case == 'fs3 tap':
        tap.footswitches((STOMP, STOMP, TAP_FN, STOMP, STOMP), (9, 0, 0, 0, 0))
    elif case == 'no tap ring':
        tap.footswitches((STOMP,) * 5, (0, 0, 0, 9, 9))
    elif case == 'tap led off':
        tap.values[26] = 0
    elif case == 'tap led unset':
        del tap.values[26]
    elif case == 'no tempo':
        del tap.values[16]
    else:
        tap.values[16] = 2048.0
    tap.m.u32(BEAT_PERIOD, 1234)
    tap.m.u8(BEAT_ON, 1)
    tap.call(handler)
    assert tap.m.u32(BEAT_PERIOD) == 1234
    assert tap.m.read(BEAT_ON, 1) == (b'\x00' if case == 'tap led off' else b'\x01'), 'only Tap Tempo LED Off stops the beat'


def test_module_list_is_the_stock_fs_list_with_tap_after_hotkey(tap):
    sym = tap.sym
    code = _code[(False, False, False)][0]
    assert tuple(code[sym['tc_list']:sym['tc_list'] + len(FS_LIST)]) == FS_LIST
    assert tuple(t for t in FS_LIST if t != 9) == STOCK_FS_LIST


def stock_code(m4emu, start, end):
    read = reader(stock_e0())
    m = m4emu.M4(read(start, end - start), start)
    m.write(0x28e3d1a0, read(0x28e3d1a0, 0x140))            # the FS and Instant lists
    return m


@pytest.mark.firmware
def test_the_stock_fs_list_and_its_places():
    read = reader(stock_e0())
    assert tuple(read(0x28e3d1a9, 9)) == STOCK_FS_LIST[1:]
    assert read(0x28e3d1b2, 2) == b'\0\0', 'the list cannot grow where it is: a string follows'
    assert [struct.unpack('<I', read(cmd.CHOICES + 4 * s, 4))[0] for s in range(13)] == [6] * 6 + [10] * 5 + [2] * 2
    assert stock_e0().count(struct.pack('<I', cmd.CHOICES)) == 1, 'only 0x28de57bc reads the places'


@pytest.mark.firmware
def test_stock_knob_code_matches_what_the_handlers_assume(m4emu):
    m = stock_code(m4emu, 0x28de6400, 0x28de6640)
    for i, t in enumerate(STOCK_FS_LIST):
        nxt, prev = STOCK_FS_LIST[min(i + 1, 9)], STOCK_FS_LIST[max(i - 1, 0)]
        assert [m.call(cmd.STEP, CC, 7, t, d & 0xffffffff) for d in (-1, 1, 2)] == [prev, nxt, nxt]
    assert m.call(cmd.STEP, CC, 7, 9, 1) == 1, 'an unknown type steps as None'
    m = stock_code(m4emu, 0x28de57d0, 0x28de5868)
    assert [m.call(cmd.CHOICE, CC, 7, t) for t in STOCK_FS_LIST] == list(range(10))
    assert m.call(cmd.CHOICE, CC, 7, 9) == 0, 'stock firmware shows Tap as None'
    read = reader(stock_e0())
    assert read(0x28dbd72c, 4) == bytes.fromhex('1028 bed1'), 'cmp r0, #0x10; bne: the turn stops at Looper, the last FS place'


@pytest.mark.firmware
def test_type_9_is_complete_and_inert_in_stock(m4emu):
    read = reader(stock_e0())
    assert read(cmd.NAMES + 8 * 9, 8) == b'CV Out\0\0'
    assert read(cmd.COUNTS + 9, 1) == bytes([2])
    assert tuple(read(0x28e3d10c + 7 * 9, 7)) == (0, 18, 22, 22, 22, 22, 0), 'Command, CV Value'
    m = stock_code(m4emu, 0x28de5cd4, 0x28de5ee0)
    m.u8(CC_TYPES + 7, 9)
    for state in (0, 1):
        m.log.clear()
        m.call(cmd.FIRE, CC, 7, state, 0)
        assert m.log == [], 'type 9 fires nothing, pressed or released'


@pytest.mark.firmware
def test_stock_gives_type_9_no_footswitch_node(m4emu):
    m = stock_code(m4emu, 0x28dd568c, 0x28dd5750)
    m.stub(STRCPY)
    named = {t: m.call(cmd.NODE_NAME, NODE, t) for t in range(1, 17)}
    assert [t for t, ok in named.items() if not ok] == [7, 8, 9, 10, 11, 13], 'Ext Amp, CV and Instant Hotkey get none'


@pytest.mark.firmware
def test_stock_call_sites_and_their_arguments():
    read = reader(stock_e0())
    assert read(cmd.FIRE_CALL, 4) == pm.bl(cmd.FIRE_CALL, cmd.FIRE)
    assert read(cmd.FIRE_CALL - 8, 8) == bytes.fromhex('019a 0346 3946 5046'), 'r0 the Command Center, r1 the slot, r2 the state, r3 momentary'
    for site in cmd.CHOICE_CALLS:
        assert read(site, 4) == pm.bl(site, cmd.CHOICE)
    for site in cmd.NODE_CALLS:
        assert read(site, 4) == pm.bl(site, cmd.NODE_NAME)
    assert read(cmd.STEP_CALL, 4) == pm.bl(cmd.STEP_CALL, cmd.STEP)
    for site in cmd.BEAT_RUN_CALLS + (cmd.BEAT_ON_CALL, cmd.REFRESH_CALL, cmd.SETTING_CALL):
        assert read(site, 4) == pm.bl(site, cmd.FS_STATE)
        assert read(site + 4, 2) in (bytes.fromhex('037a'), bytes.fromhex('00eb')), 'ldrb r3, [r0, #8], or add.w r0, r0, r4, lsl #1'
    assert read(cmd.BEAT_OFF_CALL - 4, 8) == bytes.fromhex('0021 0220') + pm.bl(cmd.BEAT_OFF_CALL, cmd.LED_MODE)
    assert read(0x28de36b6, 4) == pm.bl(0x28de36b6, cmd.FIRE), "snapshot recall's fire stays stock"


@pytest.mark.firmware
def test_a_tempo_setting_change_resets_only_a_tap_footswitchs_beat_on_stock():
    read = reader(stock_e0())
    assert read(0x28dd2708, 6) == bytes.fromhex('6379 0399 192b'), 'cmp r3, #0x19: a setting change event'
    assert struct.unpack('<3I', read(0x28dd272c, 12)) == (cmd.SETTING_CALL - 1,) * 3, 'settings 14, 15 and 16 go to the loop'
    assert read(cmd.SETTING_CALL - 2, 2) == bytes.fromhex('0024'), 'movs r4, #0: from footswitch 1'
    assert read(cmd.SETTING_CALL + 0xc, 2) == bytes.fromhex('012b'), 'cmp r3, #1: TAP'
    assert read(0x28dd27a6, 4) == pm.bl(0x28dd27a6, 0x28dd0ab8), "only then the TAP ring's beat setup"


@pytest.mark.firmware
def test_build_sends_every_site_to_the_module(m4emu):
    read, on = built({'HX_CC_TAP': '1'})
    code, sym = m4emu.assemble(cmd.MODULE, MODS, IDS,
                               inc={'tap.inc': tap_inc(False), 'tap_command.inc': cmd.command_inc(cmd.STOMP)})
    assert 'tap_command' in on and 'tap_color' not in on
    module = branch_target(cmd.FIRE_CALL, read(cmd.FIRE_CALL, 4)) - sym['tc_fire']
    assert read(module, len(code)) == code
    sites = {cmd.STEP_CALL: 'tc_step', cmd.BEAT_ON_CALL: 'tc_on', cmd.BEAT_OFF_CALL: 'tc_off', cmd.REFRESH_CALL: 'tc_refresh',
             cmd.SETTING_CALL: 'tc_setting',
             **{s: 'tc_choice' for s in cmd.CHOICE_CALLS}, **{s: 'tc_running' for s in cmd.BEAT_RUN_CALLS},
             **{s: 'tc_node' for s in cmd.NODE_CALLS}}
    for site, handler in sites.items():
        assert branch_target(site, read(site, 4)) == module + sym[handler], hex(site)
    assert [struct.unpack('<I', read(cmd.CHOICES + 4 * s, 4))[0] for s in range(13)] == [6] * 6 + [11] * 5 + [2] * 2
    assert read(cmd.NAMES + 8 * 9, 8) == b'Tap\0\0\0\0\0' and read(cmd.COUNTS + 9, 1) == b'\x01'


@pytest.mark.firmware
def test_with_tap_led_color_the_rings_take_its_handlers(m4emu, monkeypatch):
    seen, real = {}, pm.Patch.module

    def module(self, path, inc=None):
        sym = real(self, path, inc)
        seen[path] = ({k: sym[k] for k in sym.symbols}, inc)
        return sym

    monkeypatch.setattr(pm.Patch, 'module', module)
    built({'HX_CC_TAP': '1', 'HX_TAP_COLOR': '1'})
    tsym, _ = seen[tc.MODULE]
    _, inc = seen[cmd.MODULE]
    assert inc['tap.inc'] == f'.equ TAP_LED, {tsym["tap_led"] | 1:#x}\n.equ TAP_LED_AGAIN, {tsym["tap_led_again"] | 1:#x}\n'


@pytest.mark.firmware
def test_without_the_flag_the_sites_stay_stock():
    read, on = built({})
    assert 'tap_command' not in on
    assert read(cmd.FIRE_CALL, 4) == pm.bl(cmd.FIRE_CALL, cmd.FIRE)
    assert read(cmd.NAMES + 8 * 9, 8) == b'CV Out\0\0'


@pytest.mark.firmware
def test_builds_alongside_every_other_feature():
    env = {f: '1' for m in MODS for f in features.flags(m)}
    _, on = built(env)
    assert {'tap_command', 'tap_color', 'bpm', 'long_press', 'metronome', 'preset_color', 'tuner'} <= set(on)


# HX Stomp Entry 0 with Tap Command as before the XL port: its XL code sits under .if XL_TAP_COMMAND, so re-pin only on purpose
STOMP_E0_MD5 = {
    ('HX_CC_TAP',): '76ed4566893b2ab11535bf705e5e1283',
    ('HX_CC_TAP', 'HX_TAP_COLOR'): '2d427397969c31e7b400728214801aa1',
}


@pytest.mark.firmware
@pytest.mark.parametrize('flags', STOMP_E0_MD5)
def test_the_xl_port_leaves_the_hx_stomp_entry_0_unchanged(flags):
    new, _ = menu_entry0(stock_e0(), MODS, {f: '1' for f in flags}, IDS)
    assert hashlib.md5(new).hexdigest() == STOMP_E0_MD5[flags]


@pytest.mark.parametrize('bank, rings', [(0, 0b111), (1, 0b000), (4, 0b000)])
def test_with_long_press_only_bank_a_blinks_its_tap_rings(m4emu, bank, rings):
    """In Stomp bank B and on, FS1..FS3 press that bank's switches: their rings show its blocks, not the tempo."""
    tap = Tap(m4emu, lp_bank=True)
    tap.footswitches((STOMP,) * 5, (9,) * 5)
    tap.bank = bank
    assert tap.call('tc_active') == rings


@pytest.mark.parametrize('bank, shown', [(0, [1, 1, 1, 1, 1]), (2, [0, 0, 0, 0, 0])])
def test_with_long_press_a_refresh_shows_tap_commands_on_in_bank_a_only(m4emu, bank, shown):
    tap = Tap(m4emu, lp_bank=True)
    tap.footswitches((STOMP,) * 5, (9,) * 5)
    tap.bank = bank
    tap.call('tc_refresh')
    assert [tap.m.read(NODES + 0x40 * k + 0x20, 1)[0] for k in range(5)] == shown


@pytest.mark.firmware
def test_with_long_press_the_tap_command_reads_the_live_bank_through_long_press(m4emu):
    """Built with Long press, tap_command holds lp_bank_live's address (as LP_BANK, with its Thumb bit)."""
    from features import long_press
    from firmware import branch_target, built, built_e0
    env = {'HX_CC_TAP': '1', 'HX_LONG_PRESS': '1'}
    e0 = bytes(built_e0(env))
    _, sym = m4emu.assemble('src/m4/long_press.s', MODS, IDS, inc={'long_press.inc': long_press.long_press_inc(False)})
    read, _ = built(env)
    module = branch_target(long_press.STOMP_TAIL, read(long_press.STOMP_TAIL, 4)) - sym['lp_stomp']
    assert struct.pack('<I', (module + sym['lp_bank_live']) | 1) in e0

"""tools/features/cc_snap_lit.py and src/m4/cc_snap_lit.s: the Snapshot command's value reads in unicorn (a cycling switch and a
Press/Release switch show the playing snapshot, any other read stays stock), on both units' layouts, and the firmware it builds."""
import os

import pytest

import features
import m4cache
import patch_amp as pa
import patch_menu as pm
import setting_ids
from features import cc_snap_lit as cs
from features import splash
from firmware import branch_target, built, reader

MODS = features.load()
IDS = setting_ids.by_name()
MOD = 0x28e60000
CC, MANAGER = 0x30000000, 0x30001000
FS1 = 6                             # Command Center slot of FS1
PRESS, RELEASE = 2, 3
NONE, NEXT, PREV = 0, 1, 2
_code = {}


def snap(n):
    """The Press/Release value of snapshot n (1-based, in the live bank)."""
    return n + 2


class Unit:
    def __init__(self, m4emu, profile):
        if profile.record not in _code:
            layout = pm.XL_MENU if profile is cs.XL else pm.STOMP_MENU
            _code[profile.record] = m4emu.assemble(cs.MODULE, MODS, IDS, inc={'cc_snap.inc': cs.cc_snap_inc(profile)},
                                                   layout=layout)
        code, self.sym = _code[profile.record]
        self.p = profile
        self.m = m4emu.M4(code, MOD)
        self.m.map(CC, 0x1000)
        self.m.map(MANAGER, 0x1000)
        self.m.stub(profile.cc_value, self.cc_value)
        self.m.stub(profile.manager_get, lambda m: m.reg('r0', MANAGER))
        self.entries = {}           # record -> [(slot, press, release)]

    def cc_value(self, m):
        m.reg('r0', m.read(m.reg('r0') + 7 * m.reg('r1') + m.reg('r2') + self.p.cc_params, 1)[0])

    def live(self, slot, press, release=NONE, behavior=0):
        self.m.write(CC + slot * 7 + self.p.cc_params + 1, bytes((behavior, press, release)))

    def entry(self, record, slot, press, release=NONE):
        self.entries.setdefault(record, []).append((slot, press, release))
        n = max(len(e) for e in self.entries.values())
        self.m.u8(MANAGER + self.p.switches, n)
        at = MANAGER + 0xc + record * self.p.record + 0x1e8 + 9 * (len(self.entries[record]) - 1)
        self.m.write(at, bytes((slot, 0, 0, press, release, 0, 0, 0, 0)))

    def playing(self, n):
        self.m.u8(MANAGER + self.p.cur, n - 1)

    def read(self, slot=FS1, param=PRESS):
        return self.m.call(MOD + self.sym['cs_value'], CC, slot, param)


@pytest.fixture(params=['stomp', 'xl'])
def unit(m4emu, request):
    return Unit(m4emu, cs.STOMP if request.param == 'stomp' else cs.XL)


def test_every_page_build_has_it():
    assert cs.FLAG in m4cache.web_flags() and cs.XL_PORTED
    assert not hasattr(cs, 'SETTINGS'), 'no setting: it is the way snapshots show'


def test_a_cycling_switch_shows_the_playing_snapshot(unit):
    cycle = {1: 2, 2: 3, 3: 1}      # FS1 in snapshot n calls cycle[n]
    for n, to in cycle.items():
        unit.entry(n - 1, FS1, snap(to))
    for n, to in cycle.items():
        unit.playing(n)
        unit.live(FS1, snap(to))
        assert unit.read() == snap(n), f'snapshot {n} plays and FS1 called it'


def test_a_switch_that_never_calls_the_playing_snapshot_stays_stock(unit):
    for record in range(3):
        unit.entry(record, FS1, snap(2))
    unit.live(FS1, snap(2))
    unit.playing(3)
    assert unit.read() == snap(2), 'dimmed on the snapshot it calls'
    unit.playing(2)
    assert unit.read() == snap(2)


def test_press_and_release_both_count(unit):
    unit.live(FS1, snap(1), snap(2))            # Prs/Rel with no entries, as #341 asks
    unit.playing(2)
    assert unit.read(param=PRESS) == snap(2)
    unit.playing(3)
    assert unit.read(param=PRESS) == snap(1)


def test_the_release_fallback_read_follows_too(unit):
    unit.live(FS1, NONE, snap(1))
    unit.entry(0, FS1, NONE, snap(1))
    unit.entry(1, FS1, NONE, snap(3))
    unit.playing(3)
    assert unit.read(param=RELEASE) == snap(3)
    assert unit.read(param=PRESS) == NONE, 'None stays None, so stock goes on to read Release'


@pytest.mark.parametrize('value', [NONE, NEXT, PREV])
def test_none_next_and_previous_stay_stock(unit, value):
    unit.live(FS1, value)
    unit.entry(0, FS1, snap(1))
    unit.playing(1)
    assert unit.read() == value


def test_a_value_past_the_snapshots_stays_stock(unit):
    past = snap(unit.p.count + 1)
    unit.live(FS1, past, snap(1))
    unit.playing(1)
    assert unit.read() == past


def test_another_switchs_entries_do_not_count(unit):
    unit.live(FS1, snap(2))
    unit.entry(0, FS1 + 1, snap(1))
    unit.entry(0, FS1, snap(2))
    unit.playing(1)
    assert unit.read() == snap(2)


def test_no_current_snapshot_stays_stock(unit):
    unit.live(FS1, snap(1), snap(2))
    unit.m.u8(MANAGER + unit.p.cur, 0xff)
    assert unit.read() == snap(1)


def test_a_bad_count_reads_no_further_than_a_record(unit):
    unit.live(FS1, snap(2))
    unit.m.u8(MANAGER + unit.p.switches, 0xff)
    beyond = MANAGER + 0xc + 0x1e8 + 9 * unit.p.max_switches
    unit.m.write(beyond, bytes((FS1, 15, 0, snap(1), snap(1))))
    unit.playing(1)
    assert unit.read() == snap(2)


def test_every_record_of_the_live_bank_counts(unit):
    last = unit.p.count
    unit.live(FS1, snap(1))
    unit.entry(last - 1, FS1, snap(last))
    unit.playing(last)
    assert unit.read() == snap(last)


def test_a_cycling_switch_in_bank_b_follows_the_bank_heard(unit):
    for n, to in {1: 2, 2: 3, 3: 1}.items():
        unit.entry(n - 1, FS1, snap(to))
    unit.entries.clear()
    bank_b = {1: 3, 2: 1, 3: 2}     # More Snapshots swaps bank B's records into the manager; its values are bank-relative
    for n, to in bank_b.items():
        unit.entry(n - 1, FS1, snap(to))
    for n, to in bank_b.items():
        unit.playing(n)
        unit.live(FS1, snap(to))
        assert unit.read() == snap(n), f'snapshot {n + 3} plays and FS1 called it'


def test_only_the_bank_heard_counts(unit):
    unit.entry(0, FS1, snap(2))     # bank A called 2 here; bank B's records, now live, never do
    unit.entries.clear()
    unit.entry(0, FS1, snap(3))
    unit.live(FS1, snap(3))
    unit.playing(2)
    assert unit.read() == snap(3)


def test_the_reads_are_display_ones():
    for profile in (cs.STOMP, cs.XL):
        assert [p for _, p, _ in profile.reads] == [PRESS, RELEASE, PRESS, RELEASE]
        assert profile.max_switches * 9 + 0x1e8 <= profile.record


# The getter's other stock callers (the Looper branch, the knobs, the hold, the press, the editor and the serializers) stay stock
OTHER_READS = {
    cs.STOMP.cc_value: (0x28dbcf6e, 0x28dbd30e, 0x28dc7390, 0x28dc743a, 0x28dc75ce, 0x28dd0754, 0x28dd0786, 0x28dd0842,
                        0x28dd131a, 0x28dd1e42, 0x28dd1f1a, 0x28dd51b0, 0x28dd556e, 0x28dd5596, 0x28dd62c0, 0x28dd62d0,
                        0x28e1b92a, 0x28e1d09c),
    cs.XL.cc_value: (0x28dc0012, 0x28dc03b2, 0x28dcc2da, 0x28dcc2fe, 0x28dcc378, 0x28dd8238, 0x28dd829e, 0x28dd841c,
                     0x28dd90e6, 0x28dda2fe, 0x28dda47c, 0x28dddc3a, 0x28ddefb0, 0x28ddefc0, 0x28e21d92, 0x28e234ec),
}


@pytest.mark.firmware
def test_firmware():
    read, on = built({cs.FLAG: '1'}, MODS)
    assert 'cc_snap_lit' in on
    targets = {branch_target(site, read(site, 4)) for site, _, _ in cs.STOMP.reads}
    assert len(targets) == 1 and cs.STOMP.cc_value not in targets, 'all four reads go to cs_value'
    for site in OTHER_READS[cs.STOMP.cc_value]:
        assert branch_target(site, read(site, 4)) == cs.STOMP.cc_value, f'{site:#x} stays stock'


@pytest.mark.firmware
def test_more_snapshots_and_footswitch_view_leave_the_reads_to_it():
    read, on = built({cs.FLAG: '1', 'HX_MORE_SNAPSHOTS': '1', 'HX_FOOTSWITCH_VIEW': '1'}, MODS)
    assert {'cc_snap_lit', 'more_snapshots', 'footswitch_view'} <= set(on)
    assert len({branch_target(site, read(site, 4)) for site, _, _ in cs.STOMP.reads}) == 1


@pytest.mark.firmware
def test_footswitch_view_tiles_copy_the_label_lines_it_changes():
    """The stock label (0x28dc7288) writes footswitch k's text to home + 0x64 + 0x30k, the lines Footswitch View's tiles copy."""
    read = reader(pa.get_entry_swapped(pa.load_l6ia_from_any(os.environ['HX_STOMP_HXF'])[0], 0))
    assert read(0x28dc732e, 4) == bytes.fromhex('05f16407')        # add.w r7, r5, #0x64; r5 = 0x30k
    view = open(os.path.join(pm.ROOT, 'src/m4/footswitch_view.s')).read()
    assert '.equ HOME, 0x2812a05c' in view and 'ldr r6, =HOME + 0x64' in view


@pytest.mark.firmware
def test_without_the_flag_the_reads_stay_stock():
    read, on = built({}, MODS)
    assert 'cc_snap_lit' not in on
    for site, _, _ in cs.STOMP.reads:
        assert read(site, 4) == pm.bl(site, cs.STOMP.cc_value)


@pytest.mark.firmware
def test_xl_build_sends_the_reads_to_the_module():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    load = lambda n: pa.get_entry_swapped(archive, n)
    stock_read = reader(load(0))
    for site, param, _ in cs.XL.reads:
        assert stock_read(site, 4) == pm.bl(site, cs.XL.cc_value)
        assert stock_read(site - 4, 2) == bytes((param, 0x22))
    entries, on = pm.menu_entries(load, [cs, splash], {cs.FLAG: '1'}, IDS, layout=pm.XL_MENU)
    assert cs in on
    read = reader(entries[0])
    targets = {branch_target(site, read(site, 4)) for site, _, _ in cs.XL.reads}
    assert len(targets) == 1 and cs.XL.cc_value not in targets
    for site in OTHER_READS[cs.XL.cc_value]:
        assert branch_target(site, read(site, 4)) == cs.XL.cc_value, f'{site:#x} stays stock'

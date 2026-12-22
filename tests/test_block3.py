"""tools/block3.py: the Block 3 room NAM A2 Lite's slots leave, what each DSP feature costs of it, and where each one goes; the
same in Entry 2."""
import ast
import itertools
from pathlib import Path

import pytest

import block3
import features
import m4cache
import nam_multi

ROOT = Path(__file__).resolve().parent.parent
ALL = [f for f, _ in block3.FEATURES]
EVERY = [f for f in ALL if f not in block3.OFF_PAGE]      # the web page's


def env_of(flags, slots=None):
    return {f: '1' for f in flags} | ({block3.VAR: str(slots)} if slots is not None else {})


def ranges(flag, env):
    """[start, end) normal words of the feature's data and code."""
    n_dm, n_pm = block3.size(flag, block3.BESIDE.get(flag) in block3.on(env))
    dm, pm = block3.place(flag, env)
    return (dm, dm + n_dm), (block3.nw(pm), block3.nw(pm + n_pm + (n_pm & 1)))


def overlap(a, b):
    return a[0] < b[1] and b[0] < a[1]


def test_layout_is_that_of_the_kernel_build_py_builds():
    tree = ast.parse((ROOT / 'build.py').read_text())
    kernel = next(ast.literal_eval(n.value) for n in tree.body
                  if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', None) == 'KERNEL')
    for slots in (3, 2):
        with nam_multi.flags(kernel['HX_Stomp'][1:]):
            _, built = nam_multi.build(slots)
        lay = block3.layout(slots)
        assert (lay.n_code, lay.n_cold, lay.cold_pm, lay.b3_to) == (built.n_code, built.n_cold, built.cold_pm, built.b3_to)
    assert block3.layout(3).cold_pm != nam_multi.layout([]).cold_pm      # build.py's flags change the cold code


def test_room_grows_as_nam_slots_go():
    words = [block3.words(s) for s in block3.SLOTS]
    assert block3.SLOTS == (3, 2, 1, 0) and words == sorted(words)
    assert words[:2] == [512, 2528]
    lo, hi = block3.room(0)
    assert lo == nam_multi.B3 and hi <= nam_multi.COLD_END


def test_room_is_clear_of_the_kernel():
    for slots in (3, 2, 1):
        lo, hi = block3.room(slots)
        lay = block3.layout(slots)
        assert lo == lay.b3_to and hi == lay.cold_nw
        assert not any(overlap((lo, hi), c) for c in lay.claims())


def test_room_ends_at_an_even_instruction():
    for slots in block3.SLOTS:
        hi = block3.room(slots)[1]
        assert block3.nw(block3.pm_at(hi)) == hi and block3.pm_at(hi) % 2 == 0


def test_costs_are_whole_instruction_pairs():
    assert {f: block3.cost(f) for f in ALL} == {'HX_CLICK': 213, 'HX_FX_GATE': 291, 'HX_GR': 732, 'HX_USB_MONITOR': 375,
                                                      'HX_GATE_SC': 249, 'HX_MIDI_BLOCK': 45, 'HX_PHONES_BLOCK': 570,
                                                      'HX_HOLD_SUSTAIN': 6441, 'HX_DIST_XOVER': 147, 'HX_DI_BLEND': 306,
                                                      'HX_IO_METER': 363, 'HX_DSP_WATCH': 279}
    for f in ALL:
        n_dm, n_pm = block3.size(f)
        assert block3.cost(f) % 3 == 0 and block3.cost(f) >= n_dm + n_pm * 3 // 2


@pytest.mark.parametrize('slots', block3.SLOTS)
def test_every_selection_that_fits_places_clear_of_each_other_and_inside_the_room(slots):
    lo, hi = block3.room(slots)
    for n in range(len(EVERY) + 1):
        for on in itertools.combinations(EVERY, n):
            env = env_of(on, slots)
            if not block3.fits(slots, on):
                with pytest.raises(SystemExit, match=f'{slots} NAM slots leave'):
                    block3.slots(env)
                continue
            got = [r for f in on for r in ranges(f, env)]
            assert all(lo <= a and b <= hi for a, b in got)
            assert not any(overlap(a, b) for a, b in itertools.combinations(got, 2))
            assert hi - min((a for a, _ in got), default=hi) <= sum(block3.cost(f, on) for f in on)


def test_features_pack_down_from_the_top_in_order():
    env = env_of(EVERY, 0)
    click, gate, gr, usb, sc, midi, phones, hold, dist, di, io = (ranges(f, env) for f in EVERY)
    assert click[1][1] == block3.room(0)[1]
    assert sc[0][1] <= sc[1][0] <= sc[1][1] <= usb[0][0]
    assert usb[0][1] <= usb[1][0] <= usb[1][1] <= gr[0][0]
    assert gr[0][1] <= gr[1][0] <= gr[1][1] <= gate[0][0] <= gate[1][1] <= click[1][0]
    assert midi[1][1] <= sc[1][0]                       # code only: the pass-through keeps nothing
    assert phones[0][1] <= sc[0][0] and phones[1][1] <= midi[1][0]
    assert hold[0][1] <= hold[1][0] <= hold[1][1] <= phones[0][0]
    assert dist[0][1] <= dist[1][0] <= dist[1][1] <= hold[0][0]
    assert di[0][1] <= di[1][0] <= di[1][1] <= dist[0][0]
    assert io[0][1] <= io[1][0] <= io[1][1] <= di[0][0]
    measuring = [f for f in ALL if f != 'HX_IO_METER']        # DSP Watch is not built with the I/O meters
    last, watch = (ranges(f, env_of(measuring, 0)) for f in (EVERY[-1], 'HX_DSP_WATCH'))
    assert watch[0][1] <= watch[1][0] <= watch[1][1] <= last[0][0]


def test_a_measuring_build_moves_no_page_feature():
    on = env_of(EVERY, 0)
    assert all(ranges(f, on) == ranges(f, on | {'HX_DSP_WATCH': '1'}) for f in EVERY)


def test_a_feature_keeps_its_place_whatever_comes_after_it():
    # the Metronome's kernel and the gate where #105 put them: under NAM's cold code, beside three slots
    env = env_of(['HX_CLICK', 'HX_FX_GATE'], 3)
    assert block3.place('HX_CLICK', env)[1] == 0xe5386 and block3.place('HX_FX_GATE', env) == (0xe7c26, 0xe52ee)
    assert block3.place('HX_FX_GATE', env | {'HX_GR': '1', block3.VAR: '2'}) == (0xe7c26, 0xe52ee)


def test_slots_unset_is_the_most_that_fit():
    assert block3.slots({}) == 3
    assert block3.slots(env_of(['HX_CLICK', 'HX_FX_GATE'])) == 3
    assert block3.slots(env_of(['HX_GR'])) == 2
    no_io = [f for f in EVERY if f != 'HX_IO_METER']
    assert block3.slots(env_of([f for f in no_io if f not in ('HX_HOLD_SUSTAIN', 'HX_DIST_XOVER', 'HX_DI_BLEND')])) == 2
    assert block3.slots(env_of([f for f in no_io if f not in ('HX_HOLD_SUSTAIN', 'HX_DI_BLEND')])) == 1     # Auto-Gain's 147 words more
    assert block3.slots(env_of([f for f in no_io if f not in ('HX_HOLD_SUSTAIN', 'HX_DIST_XOVER')])) == 1   # DI Blend's 306 more
    assert block3.slots(env_of([f for f in no_io if f != 'HX_HOLD_SUSTAIN'])) == 1
    assert block3.slots(env_of(['HX_IO_METER'])) == 3
    assert block3.slots(env_of([f for f in EVERY if f not in ('HX_HOLD_SUSTAIN', 'HX_DIST_XOVER', 'HX_DI_BLEND')])) == 1  # its 363 more
    assert block3.slots(env_of([f for f in EVERY if f != 'HX_HOLD_SUSTAIN'])) == 0
    assert block3.slots(env_of(['HX_HOLD_SUSTAIN'])) == 1
    assert block3.slots(env_of(['HX_HOLD_SUSTAIN', 'HX_GR'])) == 0
    assert block3.cost('HX_HOLD_SUSTAIN') + block3.cost('HX_GR') <= block3.words(1)    # Block 3 has room beside 1 slot,
    assert block3.entry2(1, ['HX_HOLD_SUSTAIN', 'HX_GR']) > block3.ENTRY2_MAX          # Entry 2 not
    assert block3.slots(env_of(EVERY)) == 0
    assert block3.slots(env_of(['HX_DSP_WATCH'])) == 3


def test_slots_count_entry2_as_well(monkeypatch):
    monkeypatch.setitem(block3.ENTRY2, 'HX_CLICK', 20000)
    monkeypatch.setitem(block3.ENTRY2, 'HX_FX_GATE', 20000)
    assert block3.slots(env_of(['HX_CLICK'])) == 0
    assert not block3.fits(1, ['HX_CLICK']) and block3.fits(0, ['HX_CLICK'])
    with pytest.raises(SystemExit, match='HX_CLICK take 20000 bytes of Entry 2; 3 NAM slots leave 12028'):
        block3.slots(env_of(['HX_CLICK'], 3))
    with pytest.raises(SystemExit, match=r'HX_CLICK \+ HX_FX_GATE take 40000 bytes of Entry 2, more than it has \(33640\)'):
        block3.slots(env_of(['HX_CLICK', 'HX_FX_GATE']))


def test_slots_set_is_checked():
    assert block3.slots(env_of(EVERY, 0)) == 0
    with pytest.raises(SystemExit, match='HX_NAM_SLOTS is one of 3, 2, 1, 0'):
        block3.slots({block3.VAR: '4'})
    with pytest.raises(SystemExit, match='HX_GR take 732 words of Block 3; 3 NAM slots leave 512'):
        block3.slots(env_of(['HX_GR'], 3))


def test_usb_monitoring_beside_the_phones_block_leaves_out_ctrl_80():
    """The Phones block's Level gain control function takes USB monitoring's mode, so usb_monitor.asm's CTRL_80 (28 instructions)
    is never installed beside it: not placed, not counted. Its CTRL_T34 stays: the Phones block's CTRL_80 jumps there for K 30."""
    usb, phones = 'HX_USB_MONITOR', 'HX_PHONES_BLOCK'
    assert block3.BESIDE == {usb: phones}
    assert block3.size(usb) == (82, 194) and block3.size(usb, True) == (82, 166)
    assert block3.cost(usb) == 375 and block3.cost(usb, [usb, phones]) == block3.cost(usb, [phones]) == 333
    assert block3.cost(usb, [usb, 'HX_MIDI_BLOCK']) == 375 and block3.cost(phones, [usb, phones]) == block3.cost(phones)
    env = env_of([usb, phones], 2)
    (dm, pm), (dm1, pm1) = block3.place(usb, env), block3.place(usb, env_of([usb], 2))
    assert (dm - dm1, pm - pm1) == (42, 28), 'its code 28 instructions shorter, from the top of the room down'
    assert block3.place(phones, env)[0] + block3.cost(phones) <= dm
    assert block3.room(2)[1] - block3.place(phones, env)[0] <= 333 + block3.cost(phones)


def test_fits_counts_what_beside_saves(monkeypatch):
    both = ['HX_USB_MONITOR', 'HX_PHONES_BLOCK']
    monkeypatch.setattr(block3, 'words', {3: 333 + block3.cost('HX_PHONES_BLOCK')}.get)
    monkeypatch.setitem(block3.ENTRY2_BASE, 3, 0)
    assert block3.fits(3, both) and not block3.fits(3, both + ['HX_MIDI_BLOCK'])
    monkeypatch.setattr(block3, 'BESIDE', {})
    assert not block3.fits(3, both)


def test_features_are_the_web_pages_dsp_features():
    # each a box of its own, built with one (WEB_WITH: the Phones block with the MIDI block's), or in every build (the I/O meters)
    assert sorted(EVERY) == sorted(m4cache.with_riders(m4cache.web_dsp()) + m4cache.web_always())
    assert m4cache.web_always() == ['HX_IO_METER']


def test_off_page_features_are_the_measuring_builds():
    # a DSP feature that is not on the page is a feature with WEB False, last in FEATURES
    off = {m4cache.switch(m) for m in features.load() if getattr(m, 'WEB', True) is False}
    assert block3.OFF_PAGE and set(block3.OFF_PAGE) <= off
    assert ALL[-len(block3.OFF_PAGE):] == list(block3.OFF_PAGE)


def test_build_py_kernel_takes_the_slot_count():
    assert block3.kernel('HX_Stomp', 3) == ['tools/sharc/nam_multi.py', '--mid-sweep']
    assert block3.kernel('HX_Stomp', 1)[-2:] == ['--slots', '1']


# ---- whole builds with each slot count, pinned as tests/test_firmware.py pins the default one

SLOTS_BUILT_MD5 = {
    'HX_NAM_SLOTS=1 HX_GR HX_CLICK HX_FX_GATE': 'c0ad6cdb940a055c82780a73c02bbb39',
    'HX_NAM_SLOTS=0 HX_GR HX_CLICK HX_FX_GATE HX_REAL_NAMES': '22d8427a94edc1756df2892668fda2ba',     # no NAM A2 Lite: no kernel, patch_menu.py on the stock image
    'HX_NAM_SLOTS=0 HX_GR HX_FX_GATE': '26e444415cb6b0f12077617b567ae1d4',               # no add-model before patch_comp: its strings grow at the tail
    'HX_NAM_SLOTS=0 HX_GR HX_GATE_SC': '7747687c48a10e3a452284cd9c1ca5ab',
    'HX_NAM_SLOTS=0 HX_FX_GATE HX_GATE_SC': 'd6d445f8020270d62d5dcaf086121d89',      # patch_sidechain.py's strings, after patch_gate.py's
}


def build(tmp_path, flags):
    """build.py's stdout and its .hxf with flags on ('VAR=value' ones set to their value) and no other HX_ variable."""
    import os
    import subprocess
    import sys
    stock = os.environ.get('HX_STOMP_HXF')
    if not stock:
        pytest.skip('HX_STOMP_HXF is not set')
    out = tmp_path / 'slots.hxf'
    env = {k: v for k, v in os.environ.items() if not k.startswith('HX_') or k == 'HX_STOMP_HXF'}
    env.update(f.split('=', 1) if '=' in f else (f, '1') for f in flags.split())
    r = subprocess.run([sys.executable, str(ROOT / 'build.py'), stock, '-o', str(out), '--no-check', '--work', str(tmp_path / 'work')],
                       capture_output=True, text=True, cwd=ROOT, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout, out


def entry2_of(hxf, flags):
    """(Entry 2's bytes in the .hxf, block3.entry2's for the build flags describe)."""
    import patch_amp as pa
    ent = pa.l6ia.parse(pa.load_l6ia_from_any(str(hxf))[0])[2]
    on = flags.split()
    return ent['payload_len'], block3.entry2(int(on[0].split('=')[1]), [f for f in on[1:] if f in block3.ENTRY2])


@pytest.mark.firmware
@pytest.mark.parametrize('flags', SLOTS_BUILT_MD5)
def test_slots_build(tmp_path, flags):
    import hashlib
    stdout, out = build(tmp_path, flags)
    slots = flags.split()[0].split('=')[1]
    assert f'NAM slots: {slots}\n' in stdout and 'ALL OK' in stdout and ' size 0x' in stdout
    assert ('tools/sharc/nam_multi.py' in stdout) == (slots != '0')
    assert ('NAM A2 Lite' in stdout) == (slots != '0')
    assert hashlib.md5(out.read_bytes()).hexdigest() == SLOTS_BUILT_MD5[flags]
    got, want = entry2_of(out, flags)
    assert got == want, f'Entry 2 is {got} bytes, block3.entry2 says {want}: test_entry2_build names the number to update'


# ---- Entry 2: the bytes the DSP features add to the boot stream, against its 512 KiB partition

ENTRY2_LEFT = 28            # the worst case's room: a change that takes some of it changes this on purpose
WORST = (1, ['HX_FX_GATE', 'HX_USB_MONITOR', 'HX_HOLD_SUSTAIN'])


def test_entry2_has_every_features_bytes():
    assert list(block3.ENTRY2) == ALL and sorted(block3.ENTRY2_BASE) == sorted(block3.SLOTS)
    assert all(n > 0 for n in block3.ENTRY2.values())


def test_entry2_counts_what_usb_monitoring_leaves_out_beside_the_phones_block():
    both = ['HX_USB_MONITOR', 'HX_PHONES_BLOCK']
    assert block3.entry2(2, both) == (block3.entry2(2, both[:1]) + block3.entry2(2, both[1:]) - block3.ENTRY2_BASE[2]
                                      - block3.ENTRY2_SHARED)


def test_every_selection_that_fits_fits_entry2():
    n, slots, flags = block3.entry2_worst()
    print(f'Entry 2: {block3.ENTRY2_MAX - n} of {block3.ENTRY2_MAX} bytes left ({slots} NAM slots, {" + ".join(flags)})')
    assert n <= block3.ENTRY2_MAX, f'{" + ".join(flags)} beside {slots} NAM slots take {n} bytes of Entry 2\'s {block3.ENTRY2_MAX}'
    assert block3.ENTRY2_MAX - n == ENTRY2_LEFT, \
        f'update ENTRY2_LEFT in tests/test_block3.py and the Entry 2 row of docs/resource-limits.md to {block3.ENTRY2_MAX - n:,}'
    assert (slots, list(flags)) == WORST
    assert not set(flags) & set(block3.OFF_PAGE)


def test_fits_refuses_a_selection_entry2_has_no_room_for():
    assert sum(block3.cost(f) for f in ['HX_HOLD_SUSTAIN', 'HX_GR']) <= block3.words(1)
    assert not block3.fits(1, ['HX_HOLD_SUSTAIN', 'HX_GR']) and block3.fits(0, ['HX_HOLD_SUSTAIN', 'HX_GR'])


def test_resource_limits_states_entry2s_room():
    row = next(r for r in (ROOT / 'docs' / 'resource-limits.md').read_text().splitlines() if r.startswith('| Entry 2 partition'))
    assert f'**{ENTRY2_LEFT:,} B**' in row, f'the Entry 2 row of docs/resource-limits.md should read **{ENTRY2_LEFT:,} B**'
    nam = block3.ENTRY2_MAX - block3.ENTRY2_BASE[3]
    assert f'{nam:,} B' in row, f'the Entry 2 row of docs/resource-limits.md should give 3 NAM slots alone {nam:,} B'


# each feature alone, the measuring one too (with no NAM, the quickest build: its bytes are the same beside any slot count),
# every page feature but Distortion Mix, DI Blend and the I/O meters beside 2 slots, every one but the I/O meters beside 1, the
# I/O meters beside every other but the Phones block at 1 (with it they need 584 B more Entry 2 than 1 slot leaves), and the
# worst case
ENTRY2_BUILDS = ([f'HX_NAM_SLOTS=0 {f}' for f in ALL]
                 + [f'HX_NAM_SLOTS=2 {" ".join(f for f in EVERY if f not in ("HX_HOLD_SUSTAIN", "HX_DIST_XOVER", "HX_DI_BLEND", "HX_IO_METER"))}']
                 + [f'HX_NAM_SLOTS=1 {" ".join(f for f in EVERY if f not in ("HX_HOLD_SUSTAIN", "HX_IO_METER"))}']
                 + [f'HX_NAM_SLOTS=1 {" ".join(f for f in EVERY if f not in ("HX_HOLD_SUSTAIN", "HX_PHONES_BLOCK"))}']
                 + [f'HX_NAM_SLOTS={WORST[0]} {" ".join(WORST[1])}'])


@pytest.mark.firmware
@pytest.mark.parametrize('flags', ENTRY2_BUILDS)
def test_entry2_build(tmp_path, flags):
    _, out = build(tmp_path, flags)
    got, want = entry2_of(out, flags)
    print(f'Entry 2: {got} bytes, {block3.ENTRY2_MAX - got} left')
    on = flags.split()[1:]
    if len(on) == 1:
        fix = f"block3.ENTRY2['{on[0]}'] to {got - block3.ENTRY2_BASE[0]}"
    else:       # the single-feature builds checked each feature's bytes
        fix = f'block3.ENTRY2_SHARED to {block3.ENTRY2_SHARED + want - got} (once every single-feature build passes)'
    assert got == want, f'Entry 2 is {got} bytes, block3.entry2 says {want}: update {fix}'

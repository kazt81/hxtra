"""src/m4/edit_keep.s in unicorn: what it notes of the edit buffer's blocks before HX Edit's whole-preset write, and what it puts
into a block's record as the stock loader applies it; its hooks in a build, on the HX Stomp and the HX Stomp XL."""
import functools
import os
import re
import struct

import pytest

import features
import patch_amp as pa
import patch_menu as pm
import setting_ids
from features import edit_keep as ek
from firmware import branch_target, reader, stock_e0, stock_entry

MODS = features.load()
IDS = setting_ids.by_name()

CODE, RECORD, KIND, MODEL = 0x28e60000, 0x28600000, 0x28610000, 0x28449000
FLOAT, BOOL = 3, 1
FX_LOOP, NOISE_GATE = 141, 123
EQU = dict(re.findall(r'^\.equ (\w+), (\d+)', open(os.path.join(pm.ROOT, ek.MODULE)).read(), re.M))
FIRST, MOST = int(EQU['FIRST']), int(EQU['MOST'])


def value(kind, v):
    """A record's value: {u8 type, u32 value}."""
    return bytes([kind]) + (struct.pack('<f', v) if kind == FLOAT else struct.pack('<I', int(v)))


def values(*vs):
    return [value(BOOL if isinstance(v, bool) else FLOAT, v) for v in vs]


class Blocks:
    """The block model, stubbed: blocks is {position: (preset ID, the first list's values)}, or with a third item, the values
    the read gives past that list (seen on a unit: one more, on a block with a second list)."""

    def __init__(self, blocks):
        self.blocks = blocks
        self.read = []                  # (position, index) of each value read
        self.counts = {}                # {position: the info's count}, where it is not the list's

    def stub(self, m, profile):
        """Stubs at the unit's addresses in m for the functions the module calls; returns the addresses, in keep.inc's order."""
        context, block_info, param_read, memset = called = [va for _, va, _, _ in profile.called]
        m.stub(context, lambda m: m.reg('r0', 0x1234))
        m.stub(memset, lambda m: m.write(m.reg('r0'), bytes([m.reg('r1') & 0xff]) * m.reg('r2')))
        m.stub(block_info, self.info)
        m.stub(param_read, self.param)
        return called

    def info(self, m):
        block = self.blocks.get(m.reg('r1'))
        if block is None:
            return m.reg('r0', -1)
        m.write(m.reg('r2') + 1, struct.pack('<H', block[0]))
        m.write(m.reg('r2') + 0x1c, struct.pack('<I', self.counts.get(m.reg('r1'), len(block[1]))))    # the first list's, as a preset holds it
        m.reg('r0', 0)

    def param(self, m):
        request = m.reg('r2')
        assert m.u32(request) == 0xfffffffe and m.read(request + 8, 1) == b'\0', 'a parameter by its index, in the first list'
        assert m.stack_args(2) == [0, 0]
        block = self.blocks[m.reg('r1')]
        vals = block[1] + (block[2] if len(block) > 2 else [])
        index = m.u32(request + 4)
        self.read.append((m.reg('r1'), index))
        if index >= len(vals):
            return m.reg('r0', -3)
        m.write(m.reg('r3'), vals[index])
        m.reg('r0', 0)


class Keep(Blocks):
    """edit_keep.s with the block model stubbed; profile, the unit whose functions keep.inc names (the stubs sit at its
    addresses)."""

    def __init__(self, m4emu, blocks, profile=ek.STOMP):
        super().__init__(blocks)
        code, self.sym = m4emu.assemble('src/m4/edit_keep.s', MODS, IDS, inc=ek.keep_inc(profile))
        self.m = m4emu.M4(code, CODE)
        _, self.block_info, self.param_read, _ = self.stub(self.m, profile)

    def arm(self):
        self.m.call(CODE + self.sym['ek_arm'])

    def disarm(self):
        self.m.call(CODE + self.sym['ek_disarm'])

    def apply(self, pid, first, vals, kind=6):
        """The record of a block (its values, the first `first` of them its first list) after ek_apply: (count, first, values)."""
        body = b''.join(vals)
        self.m.write(RECORD, bytes([kind]) + bytes(5) + struct.pack('<I', pid & 0xffffffff) + bytes(6)
                     + bytes([len(vals), first]) + body + b'\xee' * (0x122 - 0x12 - len(body)))
        self.m.call(CODE + self.sym['ek_apply'], MODEL, KIND, RECORD)
        raw = self.m.read(RECORD, 0x122)
        assert raw[:0x10] == bytes([kind]) + bytes(5) + struct.pack('<I', pid & 0xffffffff) + bytes(6), 'the record\'s head is kept'
        n = raw[0x10]
        assert raw[0x12 + 5 * n:] == b'\xee' * (0x122 - 0x12 - 5 * n), 'nothing past the values is written'
        return n, raw[0x11], [raw[0x12 + 5 * i: 0x17 + 5 * i] for i in range(n)]


LOOP = values(0.0, 0.0, 1.0, True, -37.0, 0.3)          # Send, Return, Mix, Gate, Thresh, Decay; Trails is its second list
GATE = values(-41.0, 0.25, 0.0, True)                   # Threshold, Decay, Level, Input SC
TRAILS = values(False)


@pytest.fixture
def keep(m4emu):
    k = Keep(m4emu, {1: (FX_LOOP, LOOP), 2: (NOISE_GATE, GATE)})
    k.arm()
    return k


def test_hx_edits_fx_loop_gets_the_gates_knobs_before_its_second_list(keep):
    theirs = values(0.0, 0.0, 1.0) + values(True)       # Send, Return, Mix; Trails turned on in HX Edit
    assert keep.apply(FX_LOOP, 3, theirs) == (7, 6, LOOP + values(True))


def test_hx_edits_noise_gate_gets_input_sc(keep):
    assert keep.apply(NOISE_GATE, 3, values(-41.0, 0.25, 0.0)) == (4, 4, GATE)


def test_a_record_no_note_holds_is_left_alone(keep):
    """An imported or pasted preset keeps the defaults the load gives it, and the note still serves its own block."""
    theirs = values(-12.0, 0.25, 0.0)
    assert keep.apply(NOISE_GATE, 3, theirs) == (3, 3, theirs)
    theirs = values(-6.0, 0.0, 1.0) + TRAILS
    assert keep.apply(FX_LOOP, 3, theirs) == (4, 3, theirs)
    assert keep.apply(NOISE_GATE, 3, values(-41.0, 0.25, 0.0)) == (4, 4, GATE)


def test_a_record_with_every_knob_is_left_alone(keep):
    theirs = values(-6.0, 0.5, 1.0, False)
    assert keep.apply(NOISE_GATE, 4, theirs) == (4, 4, theirs)


def test_nothing_without_the_whole_preset_write(m4emu):
    k = Keep(m4emu, {1: (NOISE_GATE, GATE)})
    theirs = values(-41.0, 0.25, 0.0)
    assert k.apply(NOISE_GATE, 3, theirs) == (3, 3, theirs)
    k.arm()
    k.disarm()
    assert k.apply(NOISE_GATE, 3, theirs) == (3, 3, theirs)


def test_only_an_effects_record_of_a_model_that_was_there(keep):
    theirs = values(-41.0, 0.25, 0.0)
    assert keep.apply(NOISE_GATE, 3, theirs, kind=1) == (3, 3, theirs)
    assert keep.apply(122, 3, theirs) == (3, 3, theirs)
    assert keep.apply(-1, 3, theirs) == (3, 3, theirs)


def test_a_noted_block_serves_one_record(keep):
    assert keep.apply(NOISE_GATE, 3, values(-41.0, 0.25, 0.0))[0] == 4
    theirs = values(-41.0, 0.25, 0.0)
    assert keep.apply(NOISE_GATE, 3, theirs) == (3, 3, theirs)


def test_two_blocks_of_a_model_that_trade_places_keep_their_own(m4emu):
    first, second = values(-41.0, 0.25, 0.0, True), values(-20.0, 0.5, 0.0, False)
    k = Keep(m4emu, {1: (NOISE_GATE, first), 2: (NOISE_GATE, second)})
    k.arm()
    assert k.apply(NOISE_GATE, 3, second[:3]) == (4, 4, second)
    assert k.apply(NOISE_GATE, 3, first[:3]) == (4, 4, first)


def test_both_rows_positions_are_noted_and_an_empty_one_is_not(m4emu):
    k = Keep(m4emu, {8: (FX_LOOP, LOOP), 11: (NOISE_GATE, GATE), 18: (NOISE_GATE, values(-20.0, 0.5, 0.0, False))})
    k.arm()
    assert sorted(regs[1] for regs in k.m.calls(k.block_info)) == list(range(1, 9)) + list(range(11, 19))
    assert k.apply(FX_LOOP, 3, values(0.0, 0.0, 1.0) + TRAILS) == (7, 6, LOOP + TRAILS)
    assert k.apply(NOISE_GATE, 3, values(-20.0, 0.5, 0.0)) == (4, 4, values(-20.0, 0.5, 0.0, False))


def test_a_second_write_notes_the_blocks_again(keep):
    keep.apply(NOISE_GATE, 3, values(-41.0, 0.25, 0.0))
    keep.blocks = {5: (NOISE_GATE, values(-9.0, 0.1, 0.0, False))}
    keep.arm()
    assert keep.apply(NOISE_GATE, 3, values(-9.0, 0.1, 0.0)) == (4, 4, values(-9.0, 0.1, 0.0, False))
    theirs = values(0.0, 0.0, 1.0) + TRAILS
    assert keep.apply(FX_LOOP, 3, theirs) == (4, 3, theirs)


def test_a_record_that_would_grow_past_its_buffer_is_left_alone(m4emu):
    k = Keep(m4emu, {1: (NOISE_GATE, values(*[float(i) for i in range(24)]))})
    k.arm()
    theirs = values(*[float(i) for i in range(40)])
    assert k.apply(NOISE_GATE, 3, theirs) == (40, 3, theirs)


def test_a_note_holds_the_first_list_up_to_its_cap(m4emu):
    long = values(*[float(i) for i in range(30)])
    k = Keep(m4emu, {1: (NOISE_GATE, long)})
    k.arm()
    assert len([r for r in k.m.calls(k.param_read) if r[1] == 1]) == FIRST
    assert k.apply(NOISE_GATE, 20, long[:20]) == (FIRST, FIRST, long[:FIRST])


DELAY = values(0.375, 0.48, True, 0.28, 0.2, 0.0, 1.0, 0.272, 0.1, 3.0, 5.0, True)     # a delay's twelve; Trails is its second list
DELAY_ID = 86


@pytest.mark.parametrize('profile', [ek.STOMP, ek.XL], ids=['HX Stomp', 'HX Stomp XL'])
def test_a_read_that_goes_on_past_the_first_list_is_not_noted(m4emu, profile):
    """A unit's own preset written back whole (2026-12-22): the read gave a delay's thirteenth value, the record's twelve looked
    short, one was put in, and the loader dropped the whole preset."""
    k = Keep(m4emu, {13: (DELAY_ID, DELAY, values(False))}, profile)
    k.arm()
    assert k.read == [(13, i) for i in range(12)], 'as many reads as the info counts'
    theirs = DELAY + values(False)
    assert k.apply(DELAY_ID, 12, theirs) == (13, 12, theirs)


@pytest.mark.parametrize('profile', [ek.STOMP, ek.XL], ids=['HX Stomp', 'HX Stomp XL'])
def test_the_added_knobs_are_kept_where_the_read_goes_on_too(m4emu, profile):
    k = Keep(m4emu, {4: (FX_LOOP, LOOP, TRAILS), 5: (DELAY_ID, DELAY, values(False))}, profile)
    k.arm()
    assert k.apply(FX_LOOP, 3, values(0.0, 0.0, 1.0) + values(True)) == (7, 6, LOOP + values(True))
    theirs = DELAY + values(True)
    assert k.apply(DELAY_ID, 12, theirs) == (13, 12, theirs)


@pytest.mark.parametrize('profile', [ek.STOMP, ek.XL], ids=['HX Stomp', 'HX Stomp XL'])
def test_a_read_that_fails_before_the_infos_count_ends_the_note(m4emu, profile):
    k = Keep(m4emu, {1: (NOISE_GATE, GATE)}, profile)
    k.counts[1] = 9
    k.arm()
    assert k.read == [(1, i) for i in range(5)]
    assert k.apply(NOISE_GATE, 3, values(-41.0, 0.25, 0.0)) == (4, 4, GATE)


@pytest.mark.parametrize('extra, grows', [(MOST - FIRST, True), (MOST - FIRST + 1, False)])
def test_a_record_grows_to_its_most_values_and_no_further(m4emu, extra, grows):
    note = values(*[float(i) for i in range(FIRST)])
    k = Keep(m4emu, {1: (NOISE_GATE, note)})
    k.arm()
    second = values(*[100.0 + i for i in range(extra)])
    theirs = note[:3] + second
    want = (MOST, FIRST, note + second) if grows else (len(theirs), 3, theirs)
    assert k.apply(NOISE_GATE, 3, theirs) == want


@pytest.mark.firmware
def test_every_added_knob_is_last_in_its_models_first_list():
    """ek_apply adds the noted values past the record's own: HX Edit's record holds the stock list, so the knobs the FX Loop
    gate, Input SC and GR add must follow it, with nothing after them, as build.py's steps leave them."""
    import patch_click
    import patch_comp as pc
    import patch_gate as pg
    import patch_sidechain as sc
    from test_gate import QUIET, entries, stock_l6ia, ui_counts
    stock = stock_l6ia()
    added, _ = patch_click.add_click(stock, **QUIET)
    out = pc.patch_comp(sc.patch_sidechain(pg.patch_gate(added, **QUIET), **QUIET), **QUIET)
    before, after = entries(stock)[0], entries(out)[0]
    knobs = [(pg.MODELS, [k[0] for k in pg.KNOBS]), (sc.MODELS, [sc.KNOB]),
             ([m for m, _ in pc.COMP_MODELS], [k[0] for k in pc.GR_KNOBS])]
    for models, names in knobs:
        for model in models:
            old, new = pa.find_model(before, model)['params'], pa.find_model(after, model)
            n = len(old) + len(names)
            assert [(p['name'], p['slot']) for p in new['params']] == [(p['name'], p['slot']) for p in old] + \
                [(name, len(old) + 1 + k) for k, name in enumerate(names)], model
            assert ui_counts(out, new['words'][2]) == (n, n, n), model


def test_the_xl_module_calls_the_xl_functions_and_keeps_the_knobs(m4emu):
    """The same module with the HX Stomp XL's keep.inc: its stubs sit at the XL's addresses alone, and it notes and fills in as
    on the HX Stomp."""
    k = Keep(m4emu, {1: (FX_LOOP, LOOP), 12: (NOISE_GATE, GATE)}, ek.XL)
    k.arm()
    assert sorted(regs[1] for regs in k.m.calls(k.block_info)) == list(range(1, 9)) + list(range(11, 19))
    assert k.apply(FX_LOOP, 3, values(0.0, 0.0, 1.0) + TRAILS) == (7, 6, LOOP + TRAILS)
    assert k.apply(NOISE_GATE, 3, values(-41.0, 0.25, 0.0)) == (4, 4, GATE)
    k.disarm()
    theirs = values(-41.0, 0.25, 0.0)
    assert k.apply(NOISE_GATE, 3, theirs) == (3, 3, theirs)


@functools.lru_cache(maxsize=None)
def _archive(path):
    return pa.load_l6ia_from_any(path)[0]


def xl_load():
    """load(n): the stock HX Stomp XL's entry n, swapped; skips the test when HX_STOMP_XL_HXF is not set."""
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    return lambda n: pa.get_entry_swapped(_archive(path), n)


UNITS = {'HX Stomp': ek.STOMP, 'HX Stomp XL': ek.XL}


def stock_load(unit):
    """load(n) of the unit's stock file: each skips the test when its variable is not set."""
    return xl_load() if unit == 'HX Stomp XL' else stock_entry


def build(unit, load):
    """Every feature with no switch, built on the unit's stock entries load(n)."""
    return pm.menu_entries(load, None, {}, layout=pm.XL_MENU if unit == 'HX Stomp XL' else pm.STOMP_MENU)


@pytest.mark.firmware
@pytest.mark.parametrize('unit', UNITS)
def test_its_hooks_go_before_the_rebuild_and_the_loader(monkeypatch, unit):
    seen, modules, incs = {}, {}, {}
    real_finish, real_module = pm.Patch.finish_chains, pm.Patch.module

    def finish(self):
        seen.update({site: (c[0], c[1], list(c[2]), list(c[3])) for site, c in self.chains.items()})
        return real_finish(self)

    def module(self, path, inc=None):
        modules[path], incs[path] = real_module(self, path, inc), inc
        return modules[path]
    monkeypatch.setattr(pm.Patch, 'finish_chains', finish)
    monkeypatch.setattr(pm.Patch, 'module', module)
    load, profile = stock_load(unit), UNITS[unit]
    _, on = build(unit, load)
    assert ek in on
    m = modules[ek.MODULE]
    assert incs[ek.MODULE] == ek.keep_inc(profile), "the unit's functions"
    assert seen[profile.rebuild_call] == ('bl', profile.rebuild, [m['ek_arm']], [m['ek_disarm']])
    assert seen[profile.apply] == ('entry', ek.APPLY_STOCK, [m['ek_apply']], [])


def test_the_called_functions_are_written_once_with_their_stock_bytes():
    """The module has no address of its own: keep.inc carries the unit's called, each with bytes the build asserts."""
    src = open(os.path.join(pm.ROOT, ek.MODULE)).read()
    assert '.include "keep.inc"' in src and not re.search(r'^\.equ \w+, 0x(28|10)[0-9a-f]{6}\b', src, re.M)
    assert ek.keep_inc() == ek.keep_inc(ek.STOMP)
    for profile in UNITS.values():
        assert [n for n, _, _, _ in profile.called] == ['CONTEXT', 'BLOCK_INFO', 'PARAM_READ', 'MEMSET']
        assert ek.keep_inc(profile)['keep.inc'].splitlines()[1:] == [f'.equ {n}, {va | 1:#x}' for n, va, _, _ in profile.called]
        assert all(stock for _, _, stock, _ in profile.called)
    stomp = {'CONTEXT': '7cf074b8', 'BLOCK_INFO': 'f0b5064697b0', 'PARAM_READ': '2de9f04385b0', 'MEMSET': '5ff800f029130010'}
    assert {n: stock.replace(' ', '') for n, _, stock, _ in ek.STOMP.called} == stomp
    assert {n: stock.replace(' ', '') for n, _, stock, _ in ek.XL.called} == dict(stomp, CONTEXT='7ff0b0be')    # b.w 0x28e14fac


@pytest.mark.firmware
@pytest.mark.parametrize('unit', UNITS)
def test_the_stock_file_has_those_bytes_and_a_build_without_them_stops(monkeypatch, unit):
    load, profile = stock_load(unit), UNITS[unit]
    read = reader(load(0))
    assert read(profile.apply, len(ek.APPLY_STOCK)) == ek.APPLY_STOCK
    called = profile.called
    for _, va, stock, _ in called:
        assert read(va, len(bytes.fromhex(stock))) == bytes.fromhex(stock)
    for k, (name, va, stock, what) in enumerate(called):
        wrong = called[:k] + ((name, va, 'ffff' + stock.replace(' ', '')[4:], what),) + called[k + 1:]
        monkeypatch.setattr(profile, 'called', wrong)
        with pytest.raises(SystemExit, match='is not at its stock address'):
            build(unit, load)


# Editor command 0x15's registration stub, whose literal at +0x20 is its deferred word, and the parse that word calls at +0x3a,
# on each unit (docs/research/m4/usb-editor.md)
REGISTER_0x15 = {'HX Stomp': (0x28e1e40c, 0x28df03a8), 'HX Stomp XL': (0x28e24838, 0x28df63e4)}
PARSE_LEN, REBUILD_LEN, APPLY_LEN = 0x88, 0x28, 0x5c0       # the code compared, up to each function's end or its first literal


def same_but_calls(read_a, a, read_b, b, n):
    """The n bytes of code at a (one image, read_a) and at b (the other): equal instruction for instruction, but that a bl or b.w
    may reach another address. Returns [(its target in a, in b)] of each such call."""
    calls, k = [], 0
    while k < n:
        first_a, second_a, first_b, second_b = struct.unpack('<HH', read_a(a + k, 4)) + struct.unpack('<HH', read_b(b + k, 4))
        if first_a >> 11 not in (0x1d, 0x1e, 0x1f):
            assert first_a == first_b, hex(a + k)
            k += 2
            continue
        if first_a >> 11 == 0x1e and second_a & 0x9000 == 0x9000:      # bl (T1) or b.w (T4)
            assert first_b >> 11 == 0x1e and second_b & 0xd000 == second_a & 0xd000, hex(a + k)
            calls.append((branch_target(a + k, read_a(a + k, 4)), branch_target(b + k, read_b(b + k, 4))))
        else:
            assert read_a(a + k, 4) == read_b(b + k, 4), hex(a + k)
        k += 4
    return calls


@pytest.mark.firmware
def test_the_xl_functions_are_the_hx_stomps_at_other_addresses():
    """The XL's addresses in the feature: its 0x15 registration's deferred word calls its parse, which calls the rebuild at the
    HX Stomp's place; the parse, the rebuild, the record apply, the block info and the parameter read are the HX Stomp's code but
    for where their calls go, and those calls pair the HX Stomp's CONTEXT and MEMSET with the XL's."""
    stomp, xl = reader(stock_e0()), reader(xl_load()(0))
    for unit, read in (('HX Stomp', stomp), ('HX Stomp XL', xl)):
        stub, parse = REGISTER_0x15[unit]
        assert read(stub + 0xc, 2) == bytes.fromhex('1520'), 'movs r0, #0x15'
        deferred = struct.unpack('<I', read(stub + 0x20, 4))[0] & ~1
        assert branch_target(deferred + 0x3a, read(deferred + 0x3a, 4)) == parse
        assert parse + 0x14 == UNITS[unit].rebuild_call
    pairs = set()
    for a, b, n in ((REGISTER_0x15['HX Stomp'][1], REGISTER_0x15['HX Stomp XL'][1], PARSE_LEN),
                    (ek.STOMP.rebuild, ek.XL.rebuild, REBUILD_LEN), (ek.STOMP.apply, ek.XL.apply, APPLY_LEN)):
        pairs.update(same_but_calls(stomp, a, xl, b, n))
    assert (ek.STOMP.rebuild, ek.XL.rebuild) in pairs
    (_, context, _, _), (_, info, _, _), (_, param, _, _), (_, memset, _, _) = ek.STOMP.called
    (_, xl_context, _, _), (_, xl_info, _, _), (_, xl_param, _, _), (_, xl_memset, _, _) = ek.XL.called
    assert {(context, xl_context), (memset, xl_memset)} <= pairs
    same_but_calls(stomp, info, xl, xl_info, 0xf4)
    same_but_calls(stomp, param, xl, xl_param, 0x78)


XL_CALLBACKS_SET = 0x28df7c48                   # (group) -> nonzero once the boot has set its callback, as the HX Stomp's 0x28df1b34
POP_R4_R11_PC = bytes.fromhex('bde8f08f')       # pop.w {r4-r11, pc}: the record apply past its moved push, returning


@pytest.mark.firmware
def test_the_xl_builds_parse_arms_it_around_the_rebuild_and_its_apply_fills_a_record(m4emu, monkeypatch):
    """The built HX Stomp XL Entry 0 in unicorn: its 0x15 parse notes the blocks and arms Edit Keep while the rebuild runs, and
    disarms it after; armed, its record apply puts the noted values into HX Edit's shorter record before the stock code runs."""
    modules, real_module = {}, pm.Patch.module

    def module(self, path, inc=None):
        modules[path] = real_module(self, path, inc)
        return modules[path]
    monkeypatch.setattr(pm.Patch, 'module', module)
    load = xl_load()
    e0 = build('HX Stomp XL', load)[0][0]
    read, mod = reader(e0), modules[ek.MODULE]
    parse = REGISTER_0x15['HX Stomp XL'][1]
    stock_end = pa._parse_e0_segments(load(0))[6]
    _, _, slen, dst, _ = pa._parse_e0_segments(e0)[6]
    cave = stock_end[3] + stock_end[2]
    m = m4emu.M4(read(parse, PARSE_LEN), parse)
    m.load(cave, read(cave, dst + slen - cave))
    m.stub(XL_CALLBACKS_SET, lambda m: m.reg('r0', 0))
    _, block_info, _, _ = Blocks({3: (NOISE_GATE, GATE)}).stub(m, ek.XL)
    armed = []
    m.stub(ek.XL.rebuild, lambda m: (armed.append(m.read(mod['ek_armed'], 1)[0]), m.reg('r0', 0)))
    assert m.call(parse, 0x28a00000, 0x100) == 0
    assert armed == [1] and m.read(mod['ek_armed'], 1) == b'\0', 'armed while the rebuild runs, disarmed after'
    assert sorted(regs[1] for regs in m.calls(block_info)) == list(range(1, 9)) + list(range(11, 19))

    seen = []
    m.load(ek.XL.apply, read(ek.XL.apply, len(ek.APPLY_STOCK)))        # the built b.w to its chain
    m.stub(ek.XL.apply + len(ek.APPLY_STOCK), lambda m: seen.append(m.read(m.reg('r2'), 0x12 + 5 * 4)), POP_R4_R11_PC)
    theirs = b''.join(values(-41.0, 0.25, 0.0))
    m.write(RECORD, bytes([6]) + bytes(5) + struct.pack('<I', NOISE_GATE) + bytes(6) + bytes([3, 3]) + theirs + bytes(0x100))
    m.write(mod['ek_armed'], b'\1')                 # as during the rebuild
    m.call(ek.XL.apply, MODEL, KIND, RECORD)
    assert seen == [bytes([6]) + bytes(5) + struct.pack('<I', NOISE_GATE) + bytes(6) + bytes([4, 4]) + b''.join(GATE)]

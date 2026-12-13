"""tools/block3.py STOCK_PM: the GR meter's fc_slot and Input Sidechain's CTRL_2720 in the stock process code of primitives no stock
graph runs (0x100, and 0x105 and 0x104 back to back), out of Block 3's room. That the code there is dead in the stock file, that
each routine fits, that the build writes it there once and points nothing else at it."""
import hashlib
import os
import re

import pytest

import block3
import kit_patch_amp as kit
import patch_amp as pa
import patch_comp as pc
import patch_sidechain as sc
import sasm
import visa_dis

ROUTINE = {'HX_GR': (pc, 'fc_slot'), 'HX_GATE_SC': (sc, 'CTRL_2720')}
PRIMS = {0x100: (0x2000a0, 0x8cfdc), 0x105: (0x200550, 0x8e938), 0x104: (0x200558, 0x8e959)}   # registry row, process code
QUIET = dict(log=lambda *_: None)


def sections(flag):
    """(sections, symbols) of the feature's DSP code where block3 places it."""
    tool, _ = ROUTINE[flag]
    return sasm.assemble(tool.dsp_asm(*tool.dsp_place()), os.path.basename(tool.ASM))


def ranges():
    return [(at, at + n) for at, n, _ in block3.STOCK_PM.values()]


def inside(a):
    return any(lo <= a < hi for lo, hi in ranges())


# ---- the placement

def test_the_ranges_are_the_three_primitives_process_code_back_to_back():
    assert sorted(ranges()) == [(0x8cfdc, 0x8d002), (0x8e938, 0x8e971)]
    assert {p for p, _ in kit.UNUSED_SHARC_PRIMS} >= set(PRIMS)
    assert {r for p, r in kit.UNUSED_SHARC_PRIMS if p in PRIMS} == {r for r, _ in PRIMS.values()}
    assert all(inside(proc) for _, proc in PRIMS.values())


@pytest.mark.parametrize('flag', block3.STOCK_PM)
def test_the_routine_alone_goes_there_and_fits(flag):
    at, n, _ = block3.STOCK_PM[flag]
    secs, syms = sections(flag)
    there = [s for s in secs if s.kind == 'pm' and s.addr == at]
    assert len(there) == 1 and syms[ROUTINE[flag][1].upper()] == at
    assert len(there[0].words) + (len(there[0].words) & 1) <= n, 'an odd count loads a NOP after it'
    tool, name = ROUTINE[flag]
    tail = open(tool.ASM).read().split(f'\n{name}:')[1]
    assert '.section' not in tail, 'the routine is the last of its file'
    assert {k for k, v in syms.items() if at <= v < at + n} == {name.upper()} | {s.upper() for s in re.findall(r'^(\w+):', tail, re.M)}


@pytest.mark.parametrize('flag', block3.STOCK_PM)
def test_the_room_counts_the_rest(flag):
    secs, _ = sections(flag)
    at = block3.stock_pm(flag)
    assert block3.size(flag) == tuple(sum(len(s.words) for s in secs if s.kind == k and s.addr != at) for k in ('dm', 'pm'))
    assert all(s.addr != at for s in secs if s.kind == 'dm')


def test_block3s_room_gains_126_words():
    assert {f: block3.cost(f) for f in block3.STOCK_PM} == {'HX_GR': 732, 'HX_GATE_SC': 249}     # 783 and 324 in Block 3 alone


@pytest.mark.parametrize('flag', block3.STOCK_PM)
def test_the_routine_never_runs_on_into_what_follows(flag):
    """It ends in a return or a jump (a delayed one two instructions before its end), so the stock code after it, or the NOP an odd
    count adds, never runs."""
    at, n, _ = block3.STOCK_PM[flag]
    secs, _ = sections(flag)
    words = next(s for s in secs if s.kind == 'pm' and s.addr == at).words
    text = [visa_dis.isa_text(w, at + k) for k, w in enumerate(words)]
    assert re.match(r'(RTS|JUMP)(?!.*\(DB)', text[-1]) or re.match(r'(RTS|JUMP).*\(DB', text[-3]), text[-3:]


def test_check_stock_pm_refuses_a_routine_too_long(monkeypatch):
    secs, _ = sections('HX_GATE_SC')
    monkeypatch.setitem(block3.STOCK_PM, 'HX_GATE_SC', (block3.stock_pm('HX_GATE_SC'), 48, '0' * 64))
    with pytest.raises(SystemExit, match='which holds 48'):
        block3.check_stock_pm('HX_GATE_SC', b'', secs)


# ---- the stock file

def stock_l6ia():
    stock = os.environ.get('HX_STOMP_HXF')
    if not stock:
        pytest.skip('HX_STOMP_HXF is not set')
    return pa.load_l6ia_from_any(stock)[0]


def entry2(data):
    e = pa.l6ia.parse(data)[2]
    return data[e['payload_off']: e['payload_off'] + e['payload_len']]


@pytest.mark.firmware
def test_the_stock_code_is_what_block3_hashed():
    img = visa_dis.parse_entry2(entry2(stock_l6ia()))
    for at, n, sha in block3.STOCK_PM.values():
        assert hashlib.sha256(b''.join(img.pm[a].to_bytes(6, 'little') for a in range(at, at + n))).hexdigest() == sha


@pytest.mark.firmware
def test_no_stock_graph_runs_the_three_primitives():
    """Blob 0's root graph and composites, all 863 model node trees, Entry 6's graphs."""
    used = kit.stock_prims_in_use(stock_l6ia())
    assert not set(PRIMS) & used
    assert {0x2720, 0x271a, 0x80, 0x238f} <= used


@pytest.mark.firmware
def test_only_their_registry_rows_point_into_the_ranges():
    """No branch, call, loop end or immediate in the ISA or VISA code, and no data word but the three rows' process addresses."""
    img = visa_dis.parse_entry2(entry2(stock_l6ia()))
    rows = {r + 5: proc for r, proc in PRIMS.values()}
    assert {a: w for a, w in img.dm.items() if inside(w)} == rows
    for r, proc in PRIMS.values():
        assert img.dm[r + 4] >= 0x600000, 'its control function is elsewhere: VISA in DDR2'
    num = re.compile(r'0x[0-9a-f]+', re.I)
    for a, w in img.pm.items():
        if not inside(a):
            assert not any(inside(int(h, 16)) for h in num.findall(visa_dis.isa_text(w, a) or '')), hex(a)
    for a in sorted(img.sw):
        if a - 1 not in img.sw:
            for ins in visa_dis.disasm(img.sw, a, a + 0x100000):
                assert not any(inside(int(h, 16)) for h in num.findall(ins.text)), hex(ins.addr)


@pytest.mark.firmware
def test_no_code_falls_into_the_ranges():
    """What precedes each range ends in a return whose delay slots, if any, end right before it."""
    img = visa_dis.parse_entry2(entry2(stock_l6ia()))
    for lo, _ in ranges():
        before = [visa_dis.isa_text(img.pm[a], a) for a in range(lo - 3, lo)]
        assert before[2].startswith('RTS (LR)') or before[0].startswith('RTS (DB'), before


@pytest.mark.firmware
@pytest.mark.parametrize('flag', block3.STOCK_PM)
def test_the_build_writes_it_there_once(flag):
    tool, name = ROUTINE[flag]
    data = stock_l6ia()
    new = tool.patch_dsp(data, **QUIET)
    secs, syms = sections(flag)
    at, n, _ = block3.STOCK_PM[flag]
    words = next(s for s in secs if s.kind == 'pm' and s.addr == at).words
    img = visa_dis.parse_entry2(entry2(new))
    assert [img.pm[a] for a in range(at, at + len(words))] == list(words)
    with pytest.raises(SystemExit, match='not the stock code there'):
        tool.patch_dsp(new, **QUIET)


@pytest.mark.firmware
def test_the_control_function_is_the_moved_one():
    img = visa_dis.parse_entry2(entry2(sc.patch_dsp(stock_l6ia(), **QUIET)))
    row = next(a for a in range(0x200000, 0x200610, 8) if img.dm[a] == sc.CORE)
    assert (img.dm[row + 4], img.dm[row + 5]) == (block3.stock_pm('HX_GATE_SC'), sections('HX_GATE_SC')[1]['ENTRY_2720'])


def test_gr_calls_reach_the_moved_fc_slot():
    secs, _ = sections('HX_GR')
    text = [visa_dis.isa_text(w, s.addr + k) for s in secs if s.kind == 'pm' for k, w in enumerate(s.words)]
    at = block3.stock_pm('HX_GR')
    assert text.count(f'CALL {at:#x}') == open(pc.ASM).read().count('CALL fc_slot;') == 2
    assert not [x for x in text if f'{at:#x}' in x and x != f'CALL {at:#x}']

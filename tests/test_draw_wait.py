"""tools/features/draw_wait.py: the HX Stomp XL screen buffer getter waits for the UI's copy into that buffer (#385). Its handler
runs in unicorn; the stock and built getters run from the XL image, with the view lock and the semaphore stubbed."""
import os
import struct

import pytest

import features
import patch_amp as pa
import patch_menu as pm
import setting_ids
from features import draw_wait as dw
from firmware import branch_target, built, reader

MODS = features.load()
IDS = setting_ids.by_name()
MOD = 0x28e60000
FRAMEBUFFER = 0x28d1f650            # the XL's first screen buffer; the next paint's is this + 0x25800 * [0x281f5244]
BUFFER_INDEX = 0x281f5244


def test_handler_takes_then_gives_the_copy_semaphore(m4emu):
    code, symbols = m4emu.assemble(dw.MODULE, MODS, IDS, inc={'draw_wait.inc': dw.draw_wait_inc(dw.XL)}, layout=pm.XL_MENU)
    machine = m4emu.M4(code, MOD)
    aligned = []
    for fn in (dw.XL.take, dw.XL.give):
        machine.stub(fn, lambda m: aligned.append(m.reg('sp') % 8 == 0))
    machine.call(MOD + symbols['draw_wait'], dw.XL.view_lock)
    assert [(fn, regs[0]) for fn, regs in machine.log] == [(dw.XL.take & ~1, dw.XL.sem), (dw.XL.give & ~1, dw.XL.sem)]
    assert aligned == [True, True]


def test_every_xl_build_has_it():
    assert getattr(dw, 'FLAG', None) is None and dw.XL_PORTED and dw.XL_ONLY and not hasattr(dw, 'SETTINGS')
    assert 'tools/features/draw_wait.py' in open(os.path.join(pm.ROOT, 'web/firmware-worker.js')).read()
    assert f'"{dw.MODULE}"' in open(os.path.join(pm.ROOT, 'web/firmware-worker.js')).read()


def xl_stock():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    return lambda index: pa.get_entry_swapped(archive, index)


@pytest.mark.firmware
def test_stock_xl_copy_and_command_center_are_as_the_fix_reads_them():
    """The paint task starts its copy after each paint and its end gives the semaphore; the paint and the clear take it, the
    getter does not, and the Command Center's show draws a full-screen rectangle through the getter."""
    read = reader(xl_stock()(0))
    u32 = lambda va: struct.unpack('<I', read(va, 4))[0]
    assert branch_target(0x28dbb1cc, read(0x28dbb1cc, 4)) == 0x28da4294, "the paint task's copy start"
    assert read(0x28dbb0d8, 2) == bytes.fromhex('0148') and u32(0x28dbb0e0) == dw.XL.sem, "the copy's end gives the semaphore"
    assert branch_target(0x28dbb0da, read(0x28dbb0da, 4)) == dw.XL.give & ~1
    assert branch_target(0x28dbb14c, read(0x28dbb14c, 4)) == dw.XL.take & ~1 and u32(0x28dbb228) == dw.XL.sem, 'the paint takes it'
    assert branch_target(0x28dbb688, read(0x28dbb688, 4)) == dw.XL.take & ~1 and u32(0x28dbb6b0) == dw.XL.sem, 'the clear takes it'
    assert read(dw.XL.getter, 4) == dw.XL.getter_stock and u32(dw.XL.view_lock_literal) == dw.XL.view_lock
    assert branch_target(dw.XL.lock_call, read(dw.XL.lock_call, 4)) == dw.XL.lock
    assert branch_target(0x28dc10da, read(0x28dc10da, 4)) == dw.XL.getter, "the Command Center show's getter call"
    assert read(0x28dc1236, 6) == bytes.fromhex('4ff4a072 f023'), 'its first rectangle is 320 (0x140) by 240 (0xf0)'


CC_CALLBACK = 0x28dc1029            # the Command Center view's show/hide callback; its show draws through the getter
GETTER_CALLS = {0x28d942e8: 0x28d9432e, 0x28d9440a: 0x28d9444e, 0x28d9c972: 0x28d9c994, 0x28d9c9d4: 0x28d9c9f6,
                0x28dc10da: 0x28dc1130}     # each stock call of the getter -> its release's call: Tuner, Global EQ, Command Center
RELEASE, RECT, IMAGE = 0x28dbb624, 0x28e2ae10, 0x28e2b000


def code_segment(e0):
    hdr, poff, slen, va, _ = pa._parse_e0_segments(e0)[6]
    return va, e0[poff:poff + slen]


def bl_calls(e0, targets, lo=0, hi=1 << 32):
    """{site: target} of every bl in Entry 0's code segment, from lo to hi, to one of targets."""
    va, code = code_segment(e0)
    out = {}
    for o in range(0, len(code) - 3, 2):
        h1, h2 = struct.unpack('<2H', code[o:o + 4])
        if h1 >> 11 == 0x1e and h2 >> 14 == 3 and h2 >> 12 & 1 and lo <= va + o < hi:
            target = branch_target(va + o, code[o:o + 4])
            if target in targets:
                out[va + o] = target
    return out


@pytest.mark.firmware
def test_no_paint_draws_through_the_getter():
    """Only the five show draws call the getter, each closed by the release, and nothing holds its address for an indirect call."""
    e0 = xl_stock()(0)
    _, code = code_segment(e0)
    calls = bl_calls(e0, {dw.XL.getter, RELEASE})
    assert sorted(site for site, target in calls.items() if target == dw.XL.getter) == sorted(GETTER_CALLS)
    assert sorted(site for site, target in calls.items() if target == RELEASE) == sorted(GETTER_CALLS.values())
    assert all(0 < release - site < 0x80 for site, release in GETTER_CALLS.items())
    assert all(code[o:o + 4] != struct.pack('<I', dw.XL.getter | 1) for o in range(0, len(code) - 3, 4))
    read = reader(e0)
    assert struct.unpack('<2I', read(0x28d99adc, 8)) == (CC_CALLBACK, 0x28dc0fc1), "the Command Center view's callback beside its paint"
    assert CC_CALLBACK & ~1 < 0x28dc10da < 0x28dc1130


@pytest.mark.firmware
def test_command_center_draws_only_between_the_getter_and_its_release():
    """Every CPU draw of the Command Center's show uses the buffer the getter returned, so the getter's wait comes first."""
    calls = bl_calls(xl_stock()(0), {dw.XL.getter, RELEASE, RECT, IMAGE}, CC_CALLBACK & ~1, 0x28dc1134)
    assert calls == {0x28dc10da: dw.XL.getter, 0x28dc10ec: RECT, 0x28dc10f8: RECT, 0x28dc1104: RECT,
                     0x28dc1110: IMAGE, 0x28dc111c: IMAGE, 0x28dc1128: IMAGE, 0x28dc1130: RELEASE}


def getter_calls(m4emu, e0):
    hdr, poff, slen, va, _ = pa._parse_e0_segments(e0)[6]
    machine = m4emu.M4(e0[poff:poff + slen], va)
    for fn in (dw.XL.lock, dw.XL.take, dw.XL.give):
        machine.stub(fn)
    machine.u32(BUFFER_INDEX, 1)
    assert machine.call(dw.XL.getter) == FRAMEBUFFER + 0x25800
    return [(fn, regs[0]) for fn, regs in machine.log]


@pytest.mark.firmware
def test_the_hx_stomp_build_leaves_it_out():
    assert 'draw_wait' not in built({})[1]


@pytest.mark.firmware
def test_stock_getter_draws_while_the_copy_may_run(m4emu):
    assert getter_calls(m4emu, xl_stock()(0)) == [(dw.XL.lock, dw.XL.view_lock)]


@pytest.mark.firmware
def test_built_getter_waits_for_the_copy_under_the_view_lock(m4emu):
    load = xl_stock()
    entries, enabled = pm.menu_entries(load, [dw], {}, IDS, layout=pm.XL_MENU)
    assert dw in enabled
    assert getter_calls(m4emu, entries[0]) == [
        (dw.XL.lock, dw.XL.view_lock), (dw.XL.take & ~1, dw.XL.sem), (dw.XL.give & ~1, dw.XL.sem)]


@pytest.mark.firmware
def test_screen_mirror_still_finds_the_getters_framebuffer():
    """The mirror expects the stock buffer base in the getter's literal pool; the chain's bl sits before it and changes no literal."""
    load = xl_stock()
    entries, enabled = pm.menu_entries(load, MODS, {'HX_SCREEN_MIRROR': '1'}, IDS, layout=pm.XL_MENU)
    assert {'draw_wait', 'screen_mirror'} <= {features.name(m) for m in enabled}
    stock, read = reader(load(0)), reader(entries[0])
    assert read(0x28dbb5fc, 4) == stock(0x28dbb5fc, 4) and read(0x28dbb618, 12) == stock(0x28dbb618, 12)
    assert read(dw.XL.getter, 4) == dw.XL.getter_stock and read(dw.XL.lock_call, 4) != stock(dw.XL.lock_call, 4)

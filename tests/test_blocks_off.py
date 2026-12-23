"""tools/features/blocks_off.py and src/m4/blocks_off.s: the Metronome and Hold Sustain load off and snapshots leave them alone.
The handlers in unicorn for each set of blocks built in (a block record of one saved on reads off, any other record as saved; a lit
footswitch node of an off one goes unlit in the stock unlit colour, any other node as saved; snapshot select leaves one as it is
and sets any other; the Snapshot Bypass item is hidden for one and for the Output block); the chained ones before the stock call
through patch_menu's chain; the stock code they follow; the firmware they build; and the web page's cache, which builds the module
with either block."""
import os
import struct
import types

import pytest

import features
import l6ia
import m4asm
import m4cache
import patch_amp as pa
import patch_click
import patch_hold_sustain as phs
import patch_menu as pm
import setting_ids
from features import blocks_off as feature, bpm, hold_sustain, metronome
from firmware import branch_target, built, reader, stock, stock_e0

MODS = features.load()
IDS = setting_ids.by_name()
MOD, CHAIN = 0x28e60000, 0x28e61000
REC, NODE, LIST, RGBS = 0x28700000, 0x28700400, 0x28700800, 0x28700c00
GRAPH, MEMSET, BLOCK_INFO, BYPASSED, COLOUR, RGB = 0x28d92a98, 0x28e24b78, 0x28e0fe94, 0x28e04514, 0x28e0f0ec, 0x28db7e1c
GRAPH_OBJ, HANDLE, LED_COLOUR = 0x28a00000, 7, 8
LIT, UNLIT = b'\x06\xff\x00', b'\x01\x09\x00'
CLICK, HOLD, MIDI = 181, 382, 380
SETS = {'HX_CLICK': (CLICK,), 'HX_HOLD_SUSTAIN': (HOLD,), 'both': (CLICK, HOLD)}
_code = {}


class Handlers:
    """blocks_off.s, built with the preset model IDs ids, in tests/m4emu.py's M4. self.blocks: block handle -> (preset model ID,
    on); a handle not in it is unknown, as stock BLOCK_INFO and BYPASSED leave their output unwritten for one (info_fails:
    BLOCK_INFO returns -1 instead). Each lookup records whether its output was clear when it was called."""

    def __init__(self, m4emu, ids, xl=False):
        self.addresses = feature.XL_ADDRESSES if xl else feature.STOMP_ADDRESSES
        key = ids, xl
        if key not in _code:
            _code[key] = m4emu.assemble(feature.MODULE, MODS, IDS,
                                        inc={'blocks_off.inc': feature.inc(list(ids)),
                                             'blocks_off_addresses.inc': feature.addresses_inc(self.addresses)})
        code, self.sym = _code[key]
        self.m = m = m4emu.M4(code, MOD)
        self.ids = ids
        self.blocks, self.info_fails, self.bypassed_fails = {HANDLE: (ids[0], False)}, False, False
        self.slot_known = True          # False: BYPASSED finds no slot for the block, writes nothing and returns 0, as stock
        self.clear = []                 # (lookup, its output all 0 when called)
        self.set_result, self.output = 0x77, 0      # what SET_BYPASS and IS_OUTPUT return
        m.stub(self.addresses['GRAPH'], lambda m: m.reg('r0', GRAPH_OBJ))
        m.stub(self.addresses['MEMSET'], lambda m: m.write(m.reg('r0'), bytes([m.reg('r1') & 0xff]) * m.reg('r2')))
        m.stub(self.addresses['BLOCK_INFO'], self._info)
        m.stub(self.addresses['BYPASSED'], self._bypassed)
        m.stub(self.addresses['COLOUR'], lambda m: (m.u8(m.reg('r3'), LED_COLOUR), m.reg('r0', 0)))
        m.stub(self.addresses['RGB'], lambda m: m.reg('r0', RGBS + 4 * m.reg('r1')))
        m.stub(self.addresses['SET_BYPASS'], lambda m: m.reg('r0', self.set_result))
        m.stub(self.addresses['IS_OUTPUT'], lambda m: m.reg('r0', self.output))
        m.write(RGBS, UNLIT + b'\0' + LIT + b'\0')
        m.write(m4emu.STACK_TOP - 0x400, b'\xb5' * 0x400)     # a stale stack, which a lookup's output must not keep

    def _info(self, m):
        block, info = m.reg('r1'), m.reg('r2')
        self.clear.append(('info', m.read(info, 0x34) == bytes(0x34)))
        if block in self.blocks:
            m.write(info + 1, struct.pack('<I', self.blocks[block][0] & 0xffffffff))
        m.reg('r0', -1 if self.info_fails else 0)

    def _bypassed(self, m):
        self.clear.append(('bypassed', m.read(m.reg('r2'), 1) == b'\0'))
        if m.reg('r1') in self.blocks and self.slot_known:
            m.u8(m.reg('r2'), int(not self.blocks[m.reg('r1')][1]))
        m.reg('r0', -1 if self.bypassed_fails else 0)

    def call(self, sym, *args):
        self.m.log.clear()
        return self.m.call(MOD + self.sym[sym], *args)

    def record(self, typ, pid, on):
        rec = bytearray(0x122)
        rec[0], rec[0xf] = typ, on
        struct.pack_into('<I', rec, 6, pid & 0xffffffff)
        self.m.write(REC, rec)
        return bytes(rec)

    def node(self, typ=1, lit=1, block=HANDLE):
        node = bytearray(0x38)
        node[9], node[0x20], node[0x21:0x24] = typ, lit, LIT if lit else UNLIT
        struct.pack_into('<I', node, 0xc, block)
        self.m.write(NODE, node)
        return bytes(node)


@pytest.fixture(params=[(ids, False) for ids in SETS.values()] + [((CLICK,), True)])
def bo(request, m4emu):
    return Handlers(m4emu, *request.param)


def others(ids):
    """Preset model IDs that are not among ids: the other block's, the MIDI block's 380 (the old Hold Sustain's), neighbours, and
    one that is an ID in its low 16 bits only (the ID is a whole u32)."""
    return [pid for pid in (CLICK, HOLD, MIDI, CLICK + 1, HOLD - 1, 0, 0x10000 + ids[0], -1) if pid not in ids]


def other_blocks(ids):
    """(blocks, info_fails) of a slot that is none of ids: another model's, an unknown block, and one whose lookup fails."""
    return [({HANDLE: (pid, False)}, False) for pid in others(ids)] + [({}, False), ({HANDLE: (ids[0], False)}, True)]


def test_the_ids_are_the_blocks_own():
    assert feature.PRESET_IDS == {'HX_CLICK': patch_click.PRESET_ID, 'HX_HOLD_SUSTAIN': phs.PRESET_ID}
    assert (patch_click.PRESET_ID, phs.PRESET_ID, hold_sustain.PRESET_ID) == (CLICK, HOLD, HOLD)
    assert MIDI not in feature.PRESET_IDS.values()
    assert feature.FLAG == tuple(feature.PRESET_IDS) and not hasattr(feature, 'WEB')


def test_the_inc_lists_the_ids():
    assert feature.inc([CLICK, HOLD]) == '.equ BLOCKS_OFF_COUNT, 2\n.macro BLOCKS_OFF_IDS\n    .word 181, 382\n.endm\n'
    with pytest.raises(SystemExit, match='no block'):
        feature.inc([])


# ---- loaded off

def test_a_listed_record_saved_on_reads_off(bo):
    for pid in bo.ids:
        rec = bo.record(6, pid, 1)
        bo.call('blocks_off_rec_off', 0x28a00000, 0x28c00000, REC)
        assert bo.m.read(REC, len(rec)) == rec[:0xf] + b'\0' + rec[0x10:]


def test_any_other_record_reads_as_saved(bo):
    for typ, pid, on in [(6, bo.ids[0], 0), (7, bo.ids[0], 1), (8, bo.ids[-1], 1)] + [(6, pid, 1) for pid in others(bo.ids)]:
        rec = bo.record(typ, pid, on)
        bo.call('blocks_off_rec_off', 0x28a00000, 0x28c00000, REC)
        assert bo.m.read(REC, len(rec)) == rec, (typ, pid)


def test_a_lit_footswitch_of_an_off_listed_block_goes_unlit_as_a_press_leaves_it(bo):
    for pid in bo.ids:
        bo.blocks, bo.clear = {HANDLE: (pid, False)}, []
        node = bo.node()
        bo.call('blocks_off_fs_unlit', LIST, NODE)
        assert bo.m.read(NODE, len(node)) == node[:0x20] + b'\0' + UNLIT + node[0x24:]
        assert [r[:2] for r in bo.m.calls(bo.addresses['BLOCK_INFO'])] == [
            r[:2] for r in bo.m.calls(bo.addresses['BYPASSED'])] == [(GRAPH_OBJ, HANDLE)]
        assert [r[:3] for r in bo.m.calls(bo.addresses['COLOUR'])] == [(GRAPH_OBJ, HANDLE, 1)]
        assert [r[:2] for r in bo.m.calls(bo.addresses['RGB'])] == [(LED_COLOUR, 0)]
        assert bo.clear == [('info', True), ('bypassed', True)], 'each output cleared first, as the stock toggle clears it'


@pytest.mark.parametrize('case', ['on', 'other', 'unknown', 'info fails', 'bypassed fails', 'no slot'])
def test_any_other_lit_block_footswitch_stays_as_saved(bo, case):
    pid = bo.ids[0]
    if case == 'on':
        bo.blocks = {HANDLE: (pid, True)}
    elif case == 'other':
        bo.blocks = {HANDLE: (others(bo.ids)[0], False)}
    elif case == 'unknown':                         # the lookups write nothing and return 0
        bo.blocks = {}
    else:
        bo.info_fails, bo.bypassed_fails, bo.slot_known = case == 'info fails', case == 'bypassed fails', case != 'no slot'
    node = bo.node()
    bo.call('blocks_off_fs_unlit', LIST, NODE)
    assert bo.m.read(NODE, len(node)) == node and not bo.m.calls(bo.addresses['RGB'])


@pytest.mark.parametrize('typ, lit', [(2, 1), (1, 0)])
def test_a_command_node_or_an_unlit_one_is_left_without_a_call(bo, typ, lit):
    node = bo.node(typ, lit)
    bo.call('blocks_off_fs_unlit', LIST, NODE)
    assert bo.m.read(NODE, len(node)) == node and not bo.m.log


@pytest.mark.parametrize('sym, original, args', [('blocks_off_rec_off', feature.APPLY_RECORD, (0x28a00000, 0x28c00000, REC)),
                                                 ('blocks_off_fs_unlit', feature.LIST_ADD, (LIST, NODE))])
def test_each_runs_before_the_stock_call_which_gets_its_arguments(bo, sym, original, args):
    bo.record(6, bo.ids[-1], 1)
    bo.blocks = {HANDLE: (bo.ids[-1], False)}
    bo.node()
    seen = []
    bo.m.stub(original, lambda m: (seen.append((m.reg('r0'), m.reg('r1'), m.reg('r2'), m.read(REC + 0xf, 1)[0],
                                                 m.read(NODE + 0x20, 1)[0])), m.reg('r0', 0x77)))
    bo.m.load(CHAIN, pm.chain_cave(CHAIN, original, [MOD + bo.sym[sym]], []))
    assert bo.m.call(CHAIN, *args) == 0x77
    (r0, r1, r2, on, lit), = seen
    assert (r0, r1) == args[:2] and (len(args) < 3 or r2 == args[2])
    assert (on, lit) == ((0, 1) if sym == 'blocks_off_rec_off' else (1, 0))


# ---- snapshot select

def select(bo, result=0x77):
    """blocks_off_select as select calls it, SET_BYPASS stubbed to return result: (r0, SET_BYPASS's calls)."""
    bo.set_result = result
    r0 = bo.call('blocks_off_select', GRAPH_OBJ, HANDLE, 1, 4)
    return r0, [r[:4] for r in bo.m.calls(bo.addresses['SET_BYPASS'])]


def test_select_leaves_a_listed_block_alone(bo):
    for pid in bo.ids:
        for on in (False, True):
            bo.blocks, bo.clear = {HANDLE: (pid, on)}, []
            assert select(bo) == (0, []), 'done, for select to go on to the next slot'
            assert [r[:2] for r in bo.m.calls(bo.addresses['BLOCK_INFO'])] == [(GRAPH_OBJ, HANDLE)] and bo.clear == [('info', True)]


@pytest.mark.parametrize('result', [0, 0x77, -0x2c & 0xffffffff])
def test_select_sets_any_other_block_with_its_arguments_and_result(bo, result):
    for bo.blocks, bo.info_fails in other_blocks(bo.ids):
        assert select(bo, result) == (result, [(GRAPH_OBJ, HANDLE, 1, 4)])


# ---- the Snapshot Bypass item

def hidden(bo, output):
    """blocks_off_hidden as the paint and the turn call IS_OUTPUT (block, flag), the stock answering output: (r0, its calls)."""
    bo.output = output
    r0 = bo.call('blocks_off_hidden', HANDLE, 1)
    return r0, [r[:2] for r in bo.m.calls(bo.addresses['IS_OUTPUT'])]


def test_a_listed_block_hides_the_item(bo):
    for pid in bo.ids:
        bo.blocks = {HANDLE: (pid, False)}
        assert hidden(bo, 0) == (1, [(HANDLE, 1)])


def test_the_output_hides_it_as_stock_and_any_other_block_shows_it(bo):
    assert hidden(bo, 1) == (1, [(HANDLE, 1)]) and not bo.m.calls(bo.addresses['BLOCK_INFO'])
    for bo.blocks, bo.info_fails in other_blocks(bo.ids):
        assert hidden(bo, 0) == (0, [(HANDLE, 1)])


# ---- the stock code

def imm16(hw):
    """(opcode, rd, imm16) of a Thumb-2 movw or movt."""
    h1, h2 = struct.unpack('<2H', hw)
    return h1 & 0xfbf0, h2 >> 8 & 0xf, (h1 & 0xf) << 12 | (h1 >> 10 & 1) << 11 | (h2 >> 12 & 7) << 8 | h2 & 0xff


@pytest.mark.firmware
def test_the_load_handlers_follow_the_stock_code():
    """A preset load's record apply keeps the record in r6: its model's preset ID a u32 at +6, its on at +0xf (read once, for
    the final on/off). The stock footswitch toggle clears a 0x34-byte info, looks the node's block (+0xc) up, takes its colour
    and lit (+0x20) and stores the RGB at +0x21..0x23, through the functions blocks_off.s calls; its type is at +9."""
    read = reader(stock_e0())
    assert read(0x28e0cc92, 2) == bytes.fromhex('1646'), 'mov r6, r2'
    assert read(0x28e0ced4, 4) == bytes.fromhex('d6f80630'), 'ldr.w r3, [r6, #6]'
    assert read(0x28e0d364, 2) == bytes.fromhex('f27b'), 'ldrb r2, [r6, #0xf]'
    assert read(0x28dd113e, 2) == bytes.fromhex('637a'), 'ldrb r3, [r4, #9]'
    assert read(0x28dd1190, 4) == bytes.fromhex('0021 3422'), 'movs r1, #0; movs r2, #0x34'
    for at, fn in ((0x28dd1196, MEMSET), (0x28dd119a, GRAPH), (0x28dd11a2, BLOCK_INFO), (0x28dd11bc, GRAPH), (0x28dd11c8, COLOUR),
                   (0x28dd11de, RGB)):
        assert branch_target(at, read(at, 4)) == fn
    assert read(0x28dd119e, 2) == bytes.fromhex('e168'), 'ldr r1, [r4, #0xc]'
    assert read(0x28dd11cc, 4) == bytes.fromhex('94f82010'), 'ldrb.w r1, [r4, #0x20]'
    assert read(0x28dd11e2, 12) == bytes.fromhex('0388 8278 84f82320 a4f82130'), 'the RGB into +0x21..0x23'


@pytest.fixture(params=['stomp', 'xl'])
def stock_machine(request, m4emu):
    unit = request.param
    if unit == 'stomp':
        e0 = stock_e0()
    else:
        path = os.environ.get('HX_STOMP_XL_HXF')
        if not path:
            pytest.skip('HX_STOMP_XL_HXF is not set')
        e0 = pa.get_entry_swapped(pa.load_l6ia_from_any(path)[0], 0)
    m = m4emu.M4(b'', m4emu.RETURN)
    for _, offset, size, address, _ in pa._parse_e0_segments(e0):
        if size and any(base <= address and address + size <= base + length for base, length in (m4emu.RAM, m4emu.ROM)):
            m.load(address, e0[offset:offset + size])
    m.reg('sp', m4emu.STACK_TOP)
    return unit, m


@pytest.mark.firmware
@pytest.mark.parametrize('kind', ['ordinary', 'input-output'])
def test_stock_block_info_writers_fit_the_buffer(stock_machine, m4emu, kind):
    """Run the two stock output builders, including their ROM memset. Only the model metadata lookups are stubbed."""
    unit, m = stock_machine
    ordinary, input_output, find_model, read_metadata = {
        'stomp': (0x28e0fafc, 0x28e0fce4, 0x28e01d30, 0x28de8f28),
        'xl': (0x28e15f24, 0x28e1610c, 0x28e07e50, 0x28deef68),
    }[unit]
    primary, secondary = 0x12340000 | CLICK, 0x56780000 | HOLD
    keys = {CLICK: 0x1357, HOLD: 0x2468}
    m.write(REC, bytes(0x50))
    m.write(NODE, bytes(0x50))
    m.u8(REC, 1)
    m.u32(REC + 0xc, primary)
    m.u32(REC + 0x10, secondary)
    m.u32(NODE + 0xc, secondary)

    def metadata(m):
        m.write(m.reg('r1'), struct.pack('<5I', 0, 0, 1, 2, m.reg('r0')))
        m.reg('r0', 0)

    m.stub(find_model, lambda m: (m.u32(m.reg('r1'), keys[m.reg('r0')]), m.reg('r0', 0)))
    m.stub(read_metadata, metadata)

    info_size = 0x34
    info = sum(m4emu.RAM) - info_size
    m.write(info - 4, b'\xa5' * (info_size + 4))
    if kind == 'ordinary':
        assert m.call(ordinary, REC, info) == 0
    else:
        assert m.call(input_output, REC, NODE, info) == 0
    assert [(address, regs[0]) for address, regs in m.log] == [
        (find_model, CLICK), (read_metadata, keys[CLICK]),
        (find_model, HOLD), (read_metadata, keys[HOLD])]
    lookup_calls, metadata_calls = m.calls(find_model), m.calls(read_metadata)
    assert lookup_calls[0][1] == lookup_calls[1][1]
    assert all(call[1] == lookup_calls[0][1] + 4 for call in metadata_calls)
    assert m.read(info - 4, 4) == b'\xa5' * 4
    assert struct.unpack('<II', m.read(info + 1, 8)) == (primary, secondary)
    assert m.read(info + 9, 3) == bytes(3)
    assert (m.u32(info + 0x1c), m.u32(info + 0x30)) == (keys[CLICK], keys[HOLD])


@pytest.mark.firmware
def test_stock_rgb_caller_copies_three_bytes_from_return_pointer(stock_machine):
    unit, m = stock_machine
    call = {'stomp': 0x28dd11de, 'xl': 0x28dd9154}[unit]
    volume_category = 0x0e
    for lit, rgb in ((0, b'\x00\x0d\x06'), (1, b'\x00\xff\x80')):
        m.write(NODE + 0x20, b'\xa5' * 5)
        m.reg('r0', volume_category)
        m.reg('r1', lit)
        m.reg('r4', NODE)
        m.uc.emu_start(call | 1, call + 16, count=100)
        assert m.stray is None and m.reg('pc') == call + 16
        assert m.read(m.reg('r0'), 3) == rgb
        assert m.read(NODE + 0x20, 5) == b'\xa5' + rgb + b'\xa5'


@pytest.mark.firmware
def test_select_sets_each_slot_through_the_one_call_it_hooks():
    """Select's loop over the 20 slots (r6) skips one whose Snapshot Bypass flag (manager +0x72c) is 0 and one whose live state
    is the record's, then sets it with SET_BYPASS (graph, slot, record != 0, 4) and stops on a negative result. SET_BYPASS has one
    other caller, the footswitch toggle."""
    e0 = stock_e0()
    read = reader(e0)
    assert read(0x28de304a, 4) == bytes.fromhex('04f22b79'), 'addw r9, r4, #0x72b'
    assert read(0x28de30c2, 8) == bytes.fromhex('19f8013f 002b f5d0'), 'ldrb r3, [r9, #1]!; cmp r3, #0; beq: the flag'
    assert branch_target(0x28de309a, read(0x28de309a, 4)) == GRAPH
    assert read(0x28de309e, 12) == bytes.fromhex('98f80020 003a 18bf 0122 0423'), 'r2 = record != 0, r3 = 4'
    assert read(0x28de30aa, 2) == bytes.fromhex('3146'), 'mov r1, r6'
    assert read(feature.SELECT_SITE, 4) == pm.bl(feature.SELECT_SITE, feature.SET_BYPASS)
    assert read(0x28de30b0, 6) == bytes.fromhex('051e c0f2de80'), 'subs r5, r0, #0; blt.w: an error ends select'
    _, poff, slen, dst, _ = pa._parse_e0_segments(e0)[6]
    code = e0[poff:poff + slen]
    calls = [dst + i for i in range(0, len(code) - 3, 2) if code[i + 1] & 0xf8 == 0xf0 and code[i + 3] & 0xd0 == 0xd0
             and branch_target(dst + i, code[i:i + 4]) == feature.SET_BYPASS]
    assert calls == [0x28dd1200, feature.SELECT_SITE]


@pytest.mark.firmware
def test_the_hidden_item_is_the_snapshot_bypass_of_knob_3():
    """The menu paint's case for Knob 3 of page 2 (0x28dbf1f8) hides the item (0x28dc6598(2, 0) at 0x28dbf210) for an empty slot,
    the Input and, at the hooked call, the Output; else it paints 'Bypass\\nSnapshot' and the slot's flag (manager +0x72c). The turn
    (0x28dbfee8) takes that knob in ACTION mode on page 1 (0x28dc010c) and leaves for the same blocks before the flag's setter
    (0x28de2f08). Both hooked calls pass (block, flag) to IS_OUTPUT and branch on its result to the hide or the leave."""
    read = reader(stock_e0())
    assert read(0x28dbf1f8, 8) == bytes.fromhex('ddf84930 0133 07d0'), 'ldr.w r3, [sp, #0x49]; adds r3, #1; beq 0x28dbf210'
    assert read(0x28dbf20c, 4) == bytes.fromhex('00f0d680'), 'beq.w 0x28dbf3bc: the one way to the hooked call'
    assert read(0x28dbf210, 4) == bytes.fromhex('0021 0220') and branch_target(0x28dbf214, read(0x28dbf214, 4)) == 0x28dc6598
    assert read(0x28dbf41c, 2) == bytes.fromhex('5e49'), 'ldr r1, [pc, #0x178]: the label'
    assert read(struct.unpack('<I', read(0x28dbf598, 4))[0], 16) == b'Bypass\nSnapshot\0'
    assert read(0x28dbf42e, 4) == bytes.fromhex('90f82c37'), 'ldrb.w r3, [r0, #0x72c]: its value'
    assert read(0x28dbff0c, 12) == bytes.fromhex('95f85c80 b8f1010f 00f0fa80'), 'ACTION mode: to 0x28dc010c'
    assert read(0x28dc0116, 16) == bytes.fromhex('03eb4303 052b 3ff704af c3f10503 9942'), 'knob 5 - 3 * page: Knob 3 of page 1'
    assert branch_target(0x28dc01ae, read(0x28dc01ae, 4)) == 0x28de2f08
    for site, args, then in ((0x28dbf3c2, '9df80a10 2046', '0028 7ff422af'), (0x28dc0178, '9df80910 3046', '0028 7ff4d3ae')):
        assert read(site - 6, 6) == bytes.fromhex(args), 'ldrb.w r1, [sp, #flag]; mov r0, block'
        assert read(site, 4) == pm.bl(site, feature.IS_OUTPUT)
        assert read(site + 4, 6) == bytes.fromhex(then), 'cmp r0, #0; bne.w: hidden, or left'
    assert read(0x28e0f9bc, 8) == bytes.fromhex('0928 03d0 1328 03d0'), 'IS_OUTPUT: block 9, or 19 with the flag'


# ---- the firmware it builds

@pytest.mark.firmware
@pytest.mark.parametrize('flags', SETS)
def test_the_build_hooks_each_handler_with_the_blocks_built_in(m4emu, monkeypatch, flags):
    seen, real = {}, pm.Patch.module

    def module(self, path, inc=None):
        seen[path] = inc
        return real(self, path, inc)

    monkeypatch.setattr(pm.Patch, 'module', module)
    env = {f: '1' for f in feature.FLAG if flags in (f, 'both')}
    stock_read = reader(stock_e0())
    read, on = built(env)
    ids = SETS[flags]
    assert 'blocks_off' in on and seen[feature.MODULE] == {
        'blocks_off.inc': feature.inc(list(ids)), 'blocks_off_addresses.inc': feature.addresses_inc(feature.STOMP_ADDRESSES)}
    code, sym = m4emu.assemble(feature.MODULE, MODS, IDS, inc=seen[feature.MODULE])
    module_at = branch_target(feature.SELECT_SITE, read(feature.SELECT_SITE, 4)) - sym['blocks_off_select']
    assert read(module_at, len(code)) == code
    for site in feature.HIDE_SITES:
        assert stock_read(site, 4) == pm.bl(site, feature.IS_OUTPUT)
        assert branch_target(site, read(site, 4)) == module_at + sym['blocks_off_hidden']
    for site, original, handler in ((feature.APPLY_SITE, feature.APPLY_RECORD, 'blocks_off_rec_off'),
                                    (feature.FS_ADD_SITE, feature.LIST_ADD, 'blocks_off_fs_unlit')):
        assert stock_read(site, 4) == pm.bl(site, original)
        stub = branch_target(site, read(site, 4))
        assert branch_target(stub + 6, read(stub + 6, 4)) == module_at + sym[handler]    # push, ldm, then the one before handler
        lo, hi = imm16(read(stub + 14, 4)), imm16(read(stub + 18, 4))                   # ldm, then the original into r12
        assert (lo[:2], hi[:2]) == ((0xf240, 12), (0xf2c0, 12)) and hi[2] << 16 | lo[2] == original | 1


@pytest.mark.firmware
def test_without_either_block_every_site_stays_stock():
    read, on = built({'HX_MIDI_BLOCK': '1'})
    stock_read = reader(stock_e0())
    assert 'blocks_off' not in on
    for site in (feature.APPLY_SITE, feature.FS_ADD_SITE, feature.SELECT_SITE, *feature.HIDE_SITES):
        assert read(site, 4) == stock_read(site, 4)


# ---- the web page

def test_the_page_offers_no_switch_of_its_own_for_it(monkeypatch):
    """Its FLAG's switches stay the Metronome's and Hold Sustain's DSP boxes, once each, and the page's combinations are those it
    would offer without the module."""
    assert m4cache.switch(feature) is None
    assert m4cache.web_dsp().count('HX_CLICK') == m4cache.web_dsp().count('HX_HOLD_SUSTAIN') == 1
    assert not set(feature.FLAG) & set(m4cache.web_flags() + m4cache.web_options() + sum(m4cache.web_with().values(), []))
    every = m4cache.combos()
    without = [m for m in features.load() if m is not feature]
    monkeypatch.setattr(features, 'load', lambda: without)
    assert m4cache.combos() == every


@pytest.mark.parametrize('attr, value', [('WEB', 'dsp'), ('WEB', 'opt-in'), ('WEB', True), ('WEB_WITH', 'HX_MIDI_BLOCK')])
def test_a_feature_on_several_switches_with_a_place_on_the_page_is_refused(monkeypatch, attr, value):
    """The page would leave it out with no box and no build of its own, so m4cache stops instead."""
    other = types.ModuleType('features.other')
    other.FLAG = feature.FLAG
    setattr(other, attr, value)
    with pytest.raises(SystemExit, match='other is on with any of HX_CLICK, HX_HOLD_SUSTAIN'):
        m4cache.switch(other)
    monkeypatch.setattr(features, 'load', lambda: MODS + [other])
    for listing in (m4cache.web_flags, m4cache.web_options, m4cache.web_dsp, m4cache.web_with):
        with pytest.raises(SystemExit, match='takes no WEB or WEB_WITH'):
            listing()


def test_the_page_offers_combinations_with_each_set_of_its_blocks():
    keys = {frozenset(c) & set(feature.FLAG) for c in m4cache.combos()}
    assert {frozenset({'HX_CLICK'}), frozenset({'HX_HOLD_SUSTAIN'}), frozenset(feature.FLAG), frozenset()} <= keys


@pytest.mark.firmware
def test_the_cache_holds_the_module_for_each_set_of_its_blocks(monkeypatch):
    """m4cache.modules, as make runs it for each combination: one with the Metronome alone, Hold Sustain alone and both keeps the
    module built with those blocks' IDs, each under a key of its own."""
    stock()
    assembled, real = {}, m4asm.assemble_module

    def assemble(src, include=()):
        if src.endswith(feature.MODULE):
            assembled[m4asm.key(src, include)] = open(os.path.join(include[0], 'blocks_off.inc')).read()
        return real(src, include)

    monkeypatch.delenv(m4asm.CACHE, raising=False)
    monkeypatch.setattr(m4asm, 'assemble_module', assemble)
    out = {}
    for flags in (['HX_CLICK'], ['HX_HOLD_SUSTAIN'], ['HX_CLICK', 'HX_HOLD_SUSTAIN']):
        m4cache.modules(os.environ['HX_STOMP_HXF'], m4cache.web_flags() + flags + [m4cache.slots_flag(0)], nam=False, out=out)
    assert sorted(assembled.values()) == sorted(feature.inc(list(ids)) for ids in SETS.values())
    assert set(assembled) <= set(out)


@pytest.mark.firmware
def test_xl_builds_metronome_load_and_snapshot_handlers(m4emu):
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    entries, enabled = pm.menu_entries(lambda index: pa.get_entry_swapped(archive, index), MODS, {'HX_CLICK': '1'}, IDS,
                                       layout=pm.XL_MENU)
    names = {features.name(m) for m in enabled}
    assert 'metronome' in names and 'blocks_off' in names
    stock_read, read = reader(pa.get_entry_swapped(archive, 0)), reader(entries[0])
    code, symbols = m4emu.assemble(feature.MODULE, MODS, IDS, inc={
        'blocks_off.inc': feature.inc([CLICK]), 'blocks_off_addresses.inc': feature.addresses_inc(feature.XL_ADDRESSES)})
    module_at = branch_target(feature.XL_SELECT_SITE, read(feature.XL_SELECT_SITE, 4)) - symbols['blocks_off_select']
    assert read(module_at, len(code)) == code
    assert stock_read(feature.XL_SELECT_SITE, 4) == pm.bl(feature.XL_SELECT_SITE, feature.XL_SET_BYPASS)
    for site in feature.XL_HIDE_SITES:
        assert stock_read(site, 4) == pm.bl(site, feature.XL_IS_OUTPUT)
        assert branch_target(site, read(site, 4)) == module_at + symbols['blocks_off_hidden']
    for site, original, handler in ((feature.XL_APPLY_SITE, feature.XL_APPLY_RECORD, 'blocks_off_rec_off'),
                                    (feature.XL_FS_ADD_SITE, feature.XL_LIST_ADD, 'blocks_off_fs_unlit')):
        assert stock_read(site, 4) == pm.bl(site, original)
        stub = branch_target(site, read(site, 4))
        assert branch_target(stub + 6, read(stub + 6, 4)) == module_at + symbols[handler]
        lo, hi = imm16(read(stub + 14, 4)), imm16(read(stub + 18, 4))
        assert (lo[:2], hi[:2]) == ((0xf240, 12), (0xf2c0, 12)) and hi[2] << 16 | lo[2] == original | 1
    _, sites = patch_click.created_off(l6ia.rebuild_archive(archive, entries)[0], 0x1086, log=lambda *a: None)
    assert len(sites) == 2


@pytest.mark.firmware
@pytest.mark.parametrize('tap_led, ring_is_tap, expected_ring_rgb', [
    pytest.param(0, True, (0, 0, 0), id='tap-off'),
    pytest.param(1, True, (255, 0, 0), id='tap-on'),
    pytest.param(0, False, (0, 13, 6), id='tap-off-non-tap-function'),
])
def test_xl_inserted_node_rgb_and_manual_led_packets(m4emu, tap_led, ring_is_tap, expected_ring_rgb):
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    entries, _ = pm.menu_entries(lambda n: pa.get_entry_swapped(archive, n), MODS,
                                 {'HX_BPM': '1', 'HX_CLICK': '1'}, IDS, layout=pm.XL_MENU)
    e0 = entries[0]
    read = reader(e0)
    m = m4emu.M4(b'', m4emu.RETURN)
    for _, offset, size, address, _ in pa._parse_e0_segments(e0):
        if size and any(base <= address and address + size <= base + length for base, length in (m4emu.RAM, m4emu.ROM)):
            m.load(address, e0[offset:offset + size])

    addresses = feature.XL_ADDRESSES
    m.stub(addresses['GRAPH'], lambda m: m.reg('r0', GRAPH_OBJ))
    m.stub(addresses['BLOCK_INFO'], lambda m: (m.u32(m.reg('r2') + 1, CLICK), m.reg('r0', 0)))
    m.stub(addresses['BYPASSED'], lambda m: (m.u8(m.reg('r2'), 1), m.reg('r0', 0)))
    m.stub(addresses['COLOUR'], lambda m: m.u8(m.reg('r3'), metronome.METRONOME))
    m.stub(feature.XL_LIST_ADD)
    m.u8(NODE + 9, 1)
    m.u32(NODE + 0xc, HANDLE)
    m.write(NODE + 0x20, b'\x01\x00\xff\x80')
    site = feature.XL_FS_ADD_SITE
    m.call(branch_target(site, read(site, 4)), LIST, NODE)
    (list_ptr, inserted, _, _), = m.calls(feature.XL_LIST_ADD)
    assert (list_ptr, inserted) == (LIST, NODE)
    assert m.read(inserted + 0x20, 4) == b'\x00\x00\x0d\x06'

    packets = []
    m.stub(0x28da06a8, lambda m: packets.append(m.read(m.reg('r0'), 6)))
    xl = bpm.XL
    m.write(xl.led_send_literal_value, b'\x01\x01')
    m.u8(xl.fs_functions, 1 if ring_is_tap else 7)

    def get_tap_led(m):
        m.write(m.reg('r1'), struct.pack('<II', 1, tap_led))
        m.reg('r0', 0)

    m.stub(xl.get, get_tap_led)
    site, _ = xl.tap_reads[0]
    m.call(branch_target(site, read(site, 4)), 26, REC)
    assert m.u32(REC + 4) == 1
    node_rgb = int.from_bytes(m.read(inserted + 0x21, 3), 'little')
    m.call(xl.led_send, xl.ring_id, 0xff if ring_is_tap else node_rgb)
    m.call(xl.led_send, 1, node_rgb)

    def stock_packet(ring, rgb):
        """XL sender at 0x28d9bc64 writes [0, ring, 0, R, G, B], scaling each channel to 0..100."""
        return bytes((0, ring, 0, *(100 * channel // 255 for channel in rgb)))

    assert packets == [stock_packet(7, expected_ring_rgb), stock_packet(1, (0, 13, 6))]


@pytest.mark.firmware
def test_xl_stock_load_and_snapshot_contracts():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    read = reader(pa.get_entry_swapped(pa.load_l6ia_from_any(path)[0], 0))
    for address, expected in (
        (0x28e130ba, '1646'), (0x28e132fc, 'd6f80630'), (0x28e1378c, 'f27b'),
        (0x28e14bf6, '321951462846'), (0x28de37d8, '394640460b93'),
        (0x28dde89a, '99f80930'), (0x28dde8ac, 'c9f80c30'), (0x28dde8c4, '89f82030'),
        (0x28dde8e0, 'a9f82230'), (0x28dde8e8, '89f82130'),
        (0x28de8eda, '98f80020003a18bf012204233146'), (0x28de8eec, '051ec0f2de80'),
        (0x28dc24ac, '9df80a102046'), (0x28dc3262, '9df809103046'),
        (0x28e0a824, 'f0b583b004460f461646'), (0x28e162bc, 'f0b5064697b008460c461546'),
        (0x28e2afb8, '5ff800f029130010'),
        # COLOUR keeps r3 as its out pointer; RGB picks a colour's pair by r0 and its lit one by r1, as the HX Stomp's do
        (0x28e15514, '2de9f0411e4684b005460c469046'),
        (0x28dbaf14, '0438122841d8dfe800f0221c1c34282e101010100a0a1616163a0a0a0a001e4b1e48002908bf18467047'),
    ):
        assert read(address, len(bytes.fromhex(expected))) == bytes.fromhex(expected), hex(address)
    assert branch_target(0x28de8ed6, read(0x28de8ed6, 4)) == feature.XL_ADDRESSES['GRAPH']


@pytest.mark.firmware
@pytest.mark.parametrize('flags', [{}, {'HX_HOLD_SUSTAIN': '1'}])
def test_xl_without_metronome_leaves_the_sites_stock(flags):
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    stock_read = reader(pa.get_entry_swapped(archive, 0))
    entries, _ = pm.menu_entries(lambda index: pa.get_entry_swapped(archive, index), MODS, flags, IDS, layout=pm.XL_MENU)
    read = reader(entries[0])
    for site in (feature.XL_APPLY_SITE, feature.XL_FS_ADD_SITE, feature.XL_SELECT_SITE, *feature.XL_HIDE_SITES):
        assert read(site, 4) == stock_read(site, 4)

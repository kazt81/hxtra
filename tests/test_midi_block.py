"""tools/features/midi_block.py, src/m4/midi_block.s and tools/patch_midi.py: the look at the preset's blocks in unicorn (a MIDI block
turning on or off sends its CC, a PC goes only on turning on, All sends on 16 channels, each load sends again, the same preset's
too, HX Edit's edit-buffer write sends only what it changed, a block just placed sends nothing until it turns, other blocks and
other events are left alone) and the firmware it builds (the posts' chains, the stock edit-buffer write around its rebuild, the
model)."""
import hashlib
import os
import struct
import subprocess
import sys
from pathlib import Path

import pytest

import features
import patch_amp as pa
import setting_ids
import patch_menu as pm
import patch_midi
from features import midi_block as mb
from firmware import branch_target, built, built_e0, reader, stock_e0

ROOT = Path(__file__).resolve().parent.parent
MODS = features.load()
IDS = setting_ids.by_name()
CODE = 0x28e60000
MEMSET, ENGINE, BLOCK, BYPASS, PARAM, SEND = 0x28e24b78, 0x28d92a98, 0x28e0fe94, 0x28e04514, 0x28e11338, 0x28dacf6c
SENDER = 0x281252f0
NUMBER_TEXT, NAME_TEXT = 0x2812aae0 + 0x30, 0x2812aae0 + 0x8c     # the Play view's text widgets: a pointer to their text
TEXTS = 0x28f40000
EVENT = 0x28f41000
GROUP_EVENT = 0x28f42000            # 0x28df02fc's 0x14-byte event: {group, code, 0, 0, setlist, preset, 0...}
KNOBS = ('channel', 'type', 'number', 'on', 'off')
WRITING = 5 + 2 * 40                # midi_block.s: md_data + WRITING, 1 while HX Edit's edit-buffer write rebuilds the preset


def assemble(m4emu):
    return m4emu.assemble('src/m4/midi_block.s', MODS, IDS, inc={'midi_block.inc': f'.equ MIDI_PID, {mb.MIDI_PID}\n'})


class Unit:
    """midi_block.s with a fake preset: blocks {position: (preset ID, on, {knob: value})}."""

    def __init__(self, m4emu, booted=True):
        code, self.sym = assemble(m4emu)
        self.m = m4emu.M4(code, CODE)
        self.blocks, self.sent, self.rebuilding = {}, [], False
        self.texts(b'01A', b'Clean')
        self.m.stub(MEMSET, self.memset)
        self.m.stub(ENGINE, lambda m: m.reg('r0', 0x2844adcc))
        self.m.stub(BLOCK, self.block)
        self.m.stub(BYPASS, self.bypass)
        self.m.stub(PARAM, self.param)
        self.m.stub(SEND, self.send)
        if booted:
            self.boot()

    def boot(self):
        """The boot has set the stock's event callbacks (0x28d96fb8, chain_bl after-handler)."""
        self.m.call(CODE + self.sym['midi_block_booted'])

    def texts(self, number, name):
        """The Play view's number and name, as a load's redraw or the knob's and the hold-scroll's preview writes them."""
        self.m.write(TEXTS, number + b'\0')
        self.m.write(TEXTS + 0x40, name + b'\0')
        self.m.u32(NUMBER_TEXT, TEXTS)
        self.m.u32(NAME_TEXT, TEXTS + 0x40)

    def post(self, group, code, preset=0):
        """The post at 0x28df0390 (chain_bl before-handler): r0 = the event on 0x28df02fc's stack."""
        self.m.write(GROUP_EVENT, struct.pack('<BBHII8x', group, code, 0, 0, preset))
        self.m.call(CODE + self.sym['midi_block_loaded'], GROUP_EVENT)

    def load(self, preset=0):
        """A load that worked, the stock's {1,6}."""
        self.post(1, 6, preset)

    def edit_write(self, code):
        """A post of 0x28df03a8, HX Edit's edit-buffer write (chain_bl before-handler): {3,0x10} before its rebuild, {3,0x11}
        after it, {3,0x12} on a failure."""
        self.m.write(GROUP_EVENT, struct.pack('<BB18x', 3, code))
        self.m.call(CODE + self.sym['midi_block_write'], GROUP_EVENT)

    def memset(self, m):
        m.write(m.reg('r0'), bytes([m.reg('r1') & 0xff]) * m.reg('r2'))

    def block(self, m):
        if self.rebuilding:                 # the unit's lookup during 0x28df2038's rebuild, at a block that stays
            if self.rebuilding == 'starts':     # the write began in another task while this look ran: its {3,0x10}, then the rebuild
                m.write(CODE + self.sym['md_data'] + WRITING, b'\1')
            m.reg('r0', -51)
            return
        b = self.blocks.get(m.reg('r1'))
        if b is None:
            m.reg('r0', -1)
            return
        m.write(m.reg('r2') + 1, struct.pack('<H', b[0]))
        m.reg('r0', 0)

    def bypass(self, m):
        b = self.blocks.get(m.reg('r1'))
        if b:
            m.write(m.reg('r2'), bytes([0 if b[1] else 1]))
        m.reg('r0', 0)

    def param(self, m):
        req = struct.unpack('<iI', m.read(m.reg('r2'), 8))
        assert req[0] == -2, 'a parameter by its index'
        value = self.blocks[m.reg('r1')][2][KNOBS[req[1]]]
        m.write(m.reg('r3'), bytes([2]) + struct.pack('<I', value))
        m.reg('r0', 0)

    def send(self, m):
        assert m.reg('r0') == SENDER
        msg = m.read(m.reg('r1'), 12)
        self.sent.append((msg[0], msg[8] + 1, msg[9], msg[10]))

    def ticks(self, n=5):
        """n of the key task's ticks (5 make one look) -> the messages sent [(kind, channel, d1, d2)]."""
        self.sent = []
        for _ in range(n):
            self.m.write(EVENT, bytes([3, 0, 0, 0, 0, 0, 0, 0]))
            self.m.call(CODE + self.sym['midi_block_post'], EVENT)
        return self.sent


def knobs(channel=1, type=0, number=20, on=127, off=0):
    return dict(channel=channel, type=type, number=number, on=on, off=off)


CC, PC = 3, 5


def test_cc_on_load_and_on_each_turn(m4emu):
    u = Unit(m4emu)
    u.blocks[3] = [mb.MIDI_PID, True, knobs(channel=2, number=64, on=100, off=5)]
    assert u.ticks() == [(CC, 2, 64, 100)], 'the preset loads with it on'
    assert u.ticks() == [], 'nothing while it stays on'
    u.blocks[3][1] = False
    assert u.ticks() == [(CC, 2, 64, 5)]
    u.blocks[3][1] = True
    assert u.ticks() == [(CC, 2, 64, 100)]


def test_nothing_until_the_boot_has_set_the_callbacks(m4emu):
    u = Unit(m4emu, booted=False)
    u.blocks[3] = [mb.MIDI_PID, True, knobs(number=20, on=127)]     # a preset an update's Rebuilding pass loads
    assert u.ticks(5 * RESCAN) == []
    u.blocks[3] = [mb.MIDI_PID, True, knobs(number=64, on=90)]      # the boot's preset, which posts no {1,6}: on at the same position
    assert u.ticks(5 * RESCAN) == []
    u.boot()
    assert u.ticks() == [(CC, 1, 64, 90)], 'the first look after the boot sends its preset'
    assert u.ticks(5 * RESCAN) == []


def test_looks_five_ticks_apart(m4emu):
    u = Unit(m4emu)
    u.blocks[0] = [mb.MIDI_PID, True, knobs()]
    assert u.ticks(4) == []
    assert u.ticks(1) == [(CC, 1, 20, 127)]


def test_pc_only_on_turning_on(m4emu):
    u = Unit(m4emu)
    u.blocks[12] = [mb.MIDI_PID, False, knobs(type=1, number=7)]
    assert u.ticks() == []
    u.blocks[12][1] = True
    assert u.ticks() == [(PC, 1, 7, 127)]
    u.blocks[12][1] = False
    assert u.ticks() == []


def test_all_channels(m4emu):
    u = Unit(m4emu)
    u.blocks[5] = [mb.MIDI_PID, True, knobs(channel=0, number=1, on=9)]
    assert u.ticks() == [(CC, c, 1, 9) for c in range(1, 17)]


def test_a_new_preset_sends_again(m4emu):
    u = Unit(m4emu)
    u.blocks[5] = [mb.MIDI_PID, True, knobs()]
    assert len(u.ticks()) == 1
    u.texts(b'01B', b'Lead')
    u.load(1)
    assert u.ticks() == [(CC, 1, 20, 127)]
    assert u.ticks() == [], 'once'


def test_reloading_the_same_preset_sends_again(m4emu):
    u = Unit(m4emu)
    u.blocks[3] = [mb.MIDI_PID, True, knobs(number=64, on=100)]
    u.blocks[8] = [mb.MIDI_PID, False, knobs(number=65)]
    assert len(u.ticks()) == 2
    u.load()                            # Preset mode's footswitch of the current preset: the same texts, the same states
    assert u.ticks() == [(CC, 1, 64, 100), (CC, 1, 65, 0)]


def test_a_failed_load_and_other_events_send_nothing(m4emu):
    u = Unit(m4emu)
    u.blocks[3] = [mb.MIDI_PID, True, knobs()]
    u.ticks()
    for group, code in ((1, 5), (1, 7), (1, 8), (3, 0x11), (2, 0x0d), (6, 1)):   # only {1,6} counts; of these only {1,7}, a failed
        u.post(group, code)                                                     # load, reaches the hook (test_firmware pins it)
    assert u.ticks(5 * RESCAN) == [], 'not even at the next full look'


def test_an_edit_buffer_write_sends_nothing_it_left_alone(m4emu):
    u = Unit(m4emu)
    u.blocks[3] = [mb.MIDI_PID, True, knobs()]
    u.blocks[8] = [mb.MIDI_PID, False, knobs(number=21)]
    assert len(u.ticks()) == 2
    u.edit_write(0x10)
    u.rebuilding = True
    u.m.log.clear()
    assert u.ticks(5 * RESCAN) == [] and not u.m.calls(BLOCK), 'no look while it rebuilds'
    u.rebuilding = False
    u.edit_write(0x11)
    assert u.ticks(5 * RESCAN) == [], 'the same blocks, the same states: not even at the next full look'


def test_an_edit_buffer_write_sends_what_it_changed(m4emu):
    u = Unit(m4emu)
    u.blocks[3] = [mb.MIDI_PID, True, knobs()]
    u.blocks[8] = [mb.MIDI_PID, True, knobs(number=21)]
    assert len(u.ticks()) == 2
    u.edit_write(0x10)
    u.blocks[3][1] = False
    del u.blocks[8]
    u.blocks[12] = [mb.MIDI_PID, True, knobs(number=22)]
    u.edit_write(0x11)
    assert u.ticks() == [(CC, 1, 20, 0)], 'the next look: the block it turned off; the removed one sends nothing'
    assert u.ticks(5 * RESCAN) == [], 'the added one neither: it was just placed'
    u.blocks[12][1] = False
    assert u.ticks() == [(CC, 1, 22, 0)], 'it sends once it turns'


def test_a_failed_edit_buffer_write_lowers_the_flag_too(m4emu):
    u = Unit(m4emu)
    u.blocks[3] = [mb.MIDI_PID, True, knobs()]
    u.ticks()
    u.edit_write(0x10)
    u.blocks[3][1] = False
    assert u.ticks(5 * RESCAN) == []
    u.edit_write(0x12)
    assert u.ticks() == [(CC, 1, 20, 0)]


def test_a_look_under_way_when_the_write_begins_keeps_what_it_knew(m4emu):
    u = Unit(m4emu)
    u.blocks[3] = [mb.MIDI_PID, True, knobs()]
    u.blocks[8] = [mb.MIDI_PID, True, knobs(number=21)]
    assert len(u.ticks()) == 2
    u.rebuilding = 'starts'
    assert u.ticks() == []
    u.rebuilding = False
    u.edit_write(0x11)
    assert u.ticks(5 * RESCAN) == []


def test_a_text_change_alone_sends_nothing(m4emu):
    u = Unit(m4emu)
    u.blocks[3] = [mb.MIDI_PID, True, knobs(on=90)]
    u.ticks()
    u.texts(b'02B', b'Lead')            # the knob's preview of another preset, some 150 ms before its load
    assert u.ticks(5 * RESCAN) == []
    u.blocks[3][2]['on'] = 30           # the load: another preset's MIDI block at the same position, on too
    u.load(5)
    assert u.ticks() == [(CC, 1, 20, 30)], 'the new preset\'s, after its load'


def test_loads_between_two_looks_send_once(m4emu):
    u = Unit(m4emu)
    u.blocks[3] = [mb.MIDI_PID, True, knobs()]
    u.ticks()
    u.load(1)
    u.load(2)
    assert u.ticks() == [(CC, 1, 20, 127)]
    assert u.ticks(5 * RESCAN) == []


def test_other_blocks_and_events_are_left_alone(m4emu):
    u = Unit(m4emu)
    u.blocks[1] = [181, True, knobs()]
    assert u.ticks() == []
    before = len(u.m.calls(BLOCK))
    for _ in range(10):
        u.m.write(EVENT, bytes([1, 5, 0, 0, 1, 0, 0, 0]))
        u.m.call(CODE + u.sym['midi_block_post'], EVENT)
    assert len(u.m.calls(BLOCK)) == before, 'a key event is not a tick'


def test_several_blocks_each_send(m4emu):
    u = Unit(m4emu)
    u.blocks[2] = [mb.MIDI_PID, True, knobs(number=1)]
    u.blocks[9 + 22] = [mb.MIDI_PID, False, knobs(number=2)]
    assert u.ticks() == [(CC, 1, 1, 127), (CC, 1, 2, 0)]


RESCAN = 20                         # midi_block.s: a full look once a second, at 20 looks a second


def looked_at(u, looks=1):
    """The block positions looked up over looks looks."""
    u.m.log.clear()
    u.ticks(5 * looks)
    return [regs[1] for regs in u.m.calls(BLOCK)]


def test_a_preset_without_a_midi_block_costs_no_lookups_between_full_looks(m4emu):
    u = Unit(m4emu)
    u.blocks[1] = [181, True, knobs()]
    assert looked_at(u) == list(range(40)), 'the first look takes every position'
    assert looked_at(u, RESCAN - 1) == [], 'then nothing until the next full look'
    assert looked_at(u) == list(range(40))


def test_between_full_looks_only_the_midi_blocks_are_looked_at(m4emu):
    u = Unit(m4emu)
    u.blocks[3] = [mb.MIDI_PID, True, knobs()]
    u.blocks[7] = [181, True, knobs()]
    looked_at(u)
    assert looked_at(u, 3) == [3, 3, 3]
    u.blocks[3][1] = False
    assert u.ticks() == [(CC, 1, 20, 0)], 'a turn still sends at the next look'


DEFAULTS = {name: p['default_word'] for name, p in zip(KNOBS, patch_midi.PARAMS)}


def test_a_block_placed_sends_nothing_until_it_turns(m4emu):
    """#328: the model browser places the block as its cursor lands on it, with Num 0 and On 127: a Bank Select (CC 0) of 127."""
    assert DEFAULTS == knobs(number=0, on=127, off=0)
    u = Unit(m4emu)
    looked_at(u)
    u.blocks[12] = [mb.MIDI_PID, True, dict(DEFAULTS)]
    assert u.ticks(5 * RESCAN) == [], 'not at the next full look, nor the looks after'
    assert looked_at(u) == [12], 'yet looked at as a MIDI block'
    u.blocks[12][2]['number'] = 9
    u.blocks[12][1] = False
    assert u.ticks() == [(CC, 1, 9, 0)]
    u.blocks[12][1] = True
    assert u.ticks() == [(CC, 1, 9, 127)]


def test_the_browser_passing_over_the_model_sends_nothing(m4emu):
    u = Unit(m4emu)
    looked_at(u)
    for _ in range(3):                  # the cursor onto MIDI, off to the next model, and back
        u.blocks[12] = [mb.MIDI_PID, True, dict(DEFAULTS)]
        assert u.ticks(5 * RESCAN) == []
        u.blocks[12] = [181, True, dict(DEFAULTS)]
        assert u.ticks(5 * RESCAN) == []


def test_a_block_placed_sends_when_a_preset_loads_with_it(m4emu):
    u = Unit(m4emu)
    looked_at(u)
    u.blocks[12] = [mb.MIDI_PID, True, knobs(number=9)]
    assert u.ticks(5 * RESCAN) == []
    u.load()                            # saved, then loaded again
    assert u.ticks() == [(CC, 1, 9, 127)]


def test_a_block_removed_is_no_longer_looked_at(m4emu):
    u = Unit(m4emu)
    u.blocks[4] = [mb.MIDI_PID, True, knobs()]
    looked_at(u)
    del u.blocks[4]
    assert looked_at(u) == [4]
    assert looked_at(u) == []


def test_a_new_preset_looks_everywhere_at_once(m4emu):
    u = Unit(m4emu)
    u.blocks[4] = [mb.MIDI_PID, True, knobs()]
    looked_at(u)
    del u.blocks[4]
    u.blocks[30] = [mb.MIDI_PID, True, knobs(number=5)]
    u.load(4)
    assert u.ticks() == [(CC, 1, 5, 127)], 'the next look, not a second later'


def test_preset_id_matches_the_model():
    assert mb.MIDI_PID == patch_midi.PRESET_ID


def test_off_unless_asked_for():
    assert mb not in features.enabled(MODS, {})
    assert mb in features.enabled(MODS, {'HX_MIDI_BLOCK': '1'})


@pytest.mark.firmware
def test_firmware(m4emu):
    read, on = built({'HX_MIDI_BLOCK': '1'}, MODS)
    assert 'midi_block' in on
    assert read(mb.POST, 4) != mb.POST_STOCK and branch_target(mb.POST, read(mb.POST, 4)) > mb.POST
    code, sym = assemble(m4emu)
    stub = branch_target(mb.LOADED_POST, read(mb.LOADED_POST, 4))
    module_at = branch_target(stub + 6, read(stub + 6, 4)) - sym['midi_block_loaded']     # push, ldm, then the before handler
    assert read(module_at, len(code)) == code
    for site, original, before, after in ((mb.LOADED_POST, mb.GROUP_POST, ['midi_block_loaded'], []),
                                          (mb.BOOTED, mb.SET_CALLBACKS, [], ['midi_block_booted']),
                                          *((w, mb.GROUP_POST, ['midi_block_write'], []) for w in mb.WRITE_POSTS)):
        stub = branch_target(site, read(site, 4))
        cave = pm.chain_cave(stub, original, [module_at + sym[h] for h in before], [module_at + sym[h] for h in after])
        assert read(site, 4) == pm.bl(site, stub) and read(stub, len(cave)) == cave, hex(site)


EDIT_WRITE, EDIT_WRITE_END = 0x28df03a8, 0x28df0430      # (blob, length): command 0x15's load of the edit buffer, in the stock app
CALLBACKS_SET, REBUILD = 0x28df1b34, 0x28df2038         # (group) -> nonzero once the boot has set its callback; (blob, length) -> < 0 failed


def no_blocks_for_edit_keep(m):
    """Edit Keep, in every HX Stomp build, reads each block position before the rebuild: here every position is empty."""
    m.stub(ENGINE, lambda m: m.reg('r0', 0x1234))
    m.stub(BLOCK, lambda m: m.reg('r0', -1))


@pytest.mark.firmware
@pytest.mark.parametrize('callbacks, post, rebuilt, posted', [
    (1, 0, 0, [0x1003, 0x1103]),
    (1, 0, -1, [0x1003, 0x1203]),
    (1, -1, None, [0x1003, 0x1203]),        # the {3,0x10} post failed: no rebuild
    (0, 0, 0, []),
])
def test_the_edit_buffer_write_raises_the_flag_around_its_rebuild(m4emu, callbacks, post, rebuilt, posted):
    """The stock 0x28df03a8 of the build run in unicorn, whoever calls it: 1 while 0x28df2038 rebuilds, 0 once it returns."""
    e0 = built_e0({'HX_MIDI_BLOCK': '1'}, MODS)
    read = reader(e0)
    m = m4emu.M4(read(EDIT_WRITE, EDIT_WRITE_END - EDIT_WRITE), EDIT_WRITE)
    stock_end = pa._parse_e0_segments(stock_e0())[6]
    _, _, slen, dst, _ = pa._parse_e0_segments(e0)[6]
    cave = stock_end[3] + stock_end[2]
    m.load(cave, read(cave, dst + slen - cave))
    code, sym = assemble(m4emu)
    stub = branch_target(mb.LOADED_POST, read(mb.LOADED_POST, 4))
    flag = branch_target(stub + 6, read(stub + 6, 4)) - sym['midi_block_loaded'] + sym['md_data'] + WRITING
    seen, events = [], []
    m.stub(CALLBACKS_SET, lambda m: m.reg('r0', callbacks))
    m.stub(MEMSET, lambda m: m.write(m.reg('r0'), bytes([m.reg('r1') & 0xff]) * m.reg('r2')))
    no_blocks_for_edit_keep(m)
    m.stub(mb.GROUP_POST, lambda m: (events.append(struct.unpack('<H', m.read(m.reg('r0'), 2))[0]), m.reg('r0', post)))
    m.stub(REBUILD, lambda m: (seen.append(m.read(flag, 1)[0]), m.reg('r0', rebuilt)))
    m.call(EDIT_WRITE, 0x28a00000, 0x100)
    assert events == posted
    assert seen == ([] if rebuilt is None else [1 if callbacks else 0]), 'raised while it rebuilds'
    assert m.read(flag, 1)[0] == 0, 'lowered once it returns'


@pytest.mark.firmware
@pytest.mark.parametrize('callbacks', [1, 0])
def test_hx_edits_load_through_more_blocks_raises_the_flag_too(m4emu, callbacks):
    """With More Blocks built in too, 0x15's load goes through its mb_hx_load, which passes a load that keeps row B to the stock
    0x28df03a8: the hooks in it hold the MIDI block's looks while the preset is rebuilt."""
    from features import more_blocks
    e0 = built_e0({'HX_MIDI_BLOCK': '1', 'HX_MORE_BLOCKS': '1'}, MODS)
    read = reader(e0)
    m = m4emu.M4(read(EDIT_WRITE, EDIT_WRITE_END - EDIT_WRITE), EDIT_WRITE)
    stock_end = pa._parse_e0_segments(stock_e0())[6]
    _, _, slen, dst, _ = pa._parse_e0_segments(e0)[6]
    cave = stock_end[3] + stock_end[2]
    m.load(cave, read(cave, dst + slen - cave))
    code, sym = assemble(m4emu)
    stub = branch_target(mb.LOADED_POST, read(mb.LOADED_POST, 4))
    flag = branch_target(stub + 6, read(stub + 6, 4)) - sym['midi_block_loaded'] + sym['md_data'] + WRITING
    seen = []
    m.stub(CALLBACKS_SET, lambda m: m.reg('r0', callbacks))
    m.stub(MEMSET, lambda m: m.write(m.reg('r0'), bytes([m.reg('r1') & 0xff]) * m.reg('r2')))
    no_blocks_for_edit_keep(m)
    m.stub(mb.GROUP_POST, lambda m: m.reg('r0', 0))
    m.stub(REBUILD, lambda m: (seen.append(m.read(flag, 1)[0]), m.reg('r0', 0)))
    hx_load = branch_target(more_blocks.HX_LOAD_CALL, read(more_blocks.HX_LOAD_CALL, 4))
    assert cave <= hx_load < dst + slen, '0x15\'s load call goes to More Blocks'
    m.call(hx_load, 0x28a00000, 0x100)
    assert seen == [callbacks], 'raised while it rebuilds'
    assert m.read(flag, 1)[0] == 0, 'lowered once it returns'


MIDI_BUILT_MD5 = {
    'HX_MIDI_BLOCK': '397403fc8f3f3dbf33969dd06a0bc5bb',
    'HX_MIDI_BLOCK HX_CLICK HX_FX_GATE HX_GATE_SC HX_GR HX_USB_MONITOR HX_NAM_SLOTS=1': 'c1c5318a254aa2823be46196b7eb6e6b',  # beside every DSP option
}


@pytest.mark.firmware
@pytest.mark.parametrize('flags', MIDI_BUILT_MD5)
def test_midi_build(tmp_path, flags):
    """build.py with the MIDI block: ALL OK (Entry 3 within E3_MAX on the final image) and the image pinned."""
    stock = os.environ.get('HX_STOMP_HXF')
    if not stock:
        pytest.skip('HX_STOMP_HXF is not set')
    out = tmp_path / 'midi.hxf'
    env = {k: v for k, v in os.environ.items() if not k.startswith('HX_') or k == 'HX_STOMP_HXF'}
    env |= dict(f.split('=') if '=' in f else (f, '1') for f in flags.split())
    r = subprocess.run([sys.executable, str(ROOT / 'build.py'), stock, '-o', str(out), '--no-check', '--work', str(tmp_path / 'work')],
                       capture_output=True, text=True, cwd=ROOT, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert 'ALL OK' in r.stdout and 'strings and model table back home' in r.stdout
    assert hashlib.md5(out.read_bytes()).hexdigest() == MIDI_BUILT_MD5[flags]

"""tools/features/footswitch_view.py and src/m4/footswitch_view.s: VIEW's cycle (Play -> Edit -> Footswitches -> Play) run in
unicorn against the key events' post, the Play view's reactivation, the screen's tiles against a fake Play view and controllers,
and the firmware it builds."""
import struct

import pytest

import features
import setting_ids
import kit_patch_amp as kit
from features import footswitch_view as fv
from firmware import branch_target, built, built_e0

MODS = features.load()
IDS = setting_ids.by_name()
CODE, EVENT, INFO, HOLD = 0x28e60000, 0x28f40000, 0x28f50000, 0x28f60000
SCREEN = 0x28128260
REQUEST_VIEW = 0x28d96320
LOCK, UNLOCK, REPAINT = 0x28e249a0, 0x28e24a30, 0x28db8508
TOP_HANDLER, HOME_HANDLER = 0x28dca554, 0x28dc9128
PRESS, RELEASE = 1, 2
VIEW, NO_KEY = 5, 0xff


class View:
    def __init__(self, m4emu, modules=None):
        inc = (f'.equ TAB1_BASE_PTR, {INFO:#x}\n.equ TAB1_CNT_INSN, {INFO + 4:#x}\n'
               f'.equ TAB2_BASE_PTR, {INFO + 8:#x}\n.equ TAB2_CNT_INSN, {INFO + 12:#x}\n.equ LP_VIEW_CC, 0\n.equ LP_BADGE, 0\n'
               + fv.holds_inc(modules or {}))
        code, self.sym = m4emu.assemble('src/m4/footswitch_view.s', MODS, IDS, inc={'footswitch_view.inc': inc})
        self.m = m4emu.M4(code, CODE)
        self.requests, self.handlers = [], []
        self.m.stub(REQUEST_VIEW, lambda m: self.requests.append(m.reg('r0')))
        for fn in (LOCK, UNLOCK, REPAINT):
            self.m.stub(fn)
        self.m.stub(TOP_HANDLER, lambda m: self.handlers.append(('top', m.reg('r1'))))
        self.m.stub(HOME_HANDLER, lambda m: self.handlers.append(('home', m.reg('r1'))))

    def post(self, screen, code, kind):
        self.m.u8(SCREEN, screen)
        self.m.write(EVENT, bytes([1, code, 0, 0]) + struct.pack('<I', kind))
        self.m.call(CODE + self.sym['footswitch_view_post'], EVENT)
        return self.m.read(EVENT, 2)[1]         # the key code the stock post then sees

    def shown(self):
        return self.m.read(CODE + self.sym['state'], 4)[1]


def test_view_cycle(m4emu):
    """VIEW in Edit arms the screen and goes on to the stock (which shows Play, and the screen over it); VIEW on the screen is taken
    (its press and everything to its release become NO_KEY), asks for the Play view and has the view controller reactivate it."""
    v = View(m4emu)
    assert v.post(1, VIEW, PRESS) == VIEW and v.m.read(CODE + v.sym['state'], 1)[0] == 1       # armed, passed on
    v.m.write(CODE + v.sym['state'], bytes([0, 1, 0, 0]))                                     # the paint showed it
    assert v.post(0, VIEW, PRESS) == NO_KEY and v.requests == [0] and v.shown() == 0
    assert v.post(0, VIEW, 3) == NO_KEY                                                # swallowed until its release
    assert v.post(0, VIEW, RELEASE) == NO_KEY
    assert v.post(0, VIEW, PRESS) == VIEW                                              # in Play, screen off: stock
    v.m.call(CODE + v.sym['footswitch_view_controller'])
    assert v.handlers == [('top', 0), ('home', 0), ('top', 1), ('home', 1)]           # Play deactivated, then activated
    v.handlers.clear()
    v.m.call(CODE + v.sym['footswitch_view_controller'])
    assert v.handlers == []                                                            # once


def test_another_screen_turns_it_off(m4emu):
    """Leaving Play another way (the tuner, the Menu): the next event while that screen is up (a tick, say) clears the screen, so the
    return to Play shows Play; in Play, events leave it on."""
    v = View(m4emu)
    v.m.write(CODE + v.sym['state'], bytes([0, 1, 0, 0]))
    v.m.u8(SCREEN, 0)
    v.m.write(EVENT, bytes([3, 0, 0, 0, 0, 0, 0, 0]))
    v.m.call(CODE + v.sym['footswitch_view_post'], EVENT)
    assert v.shown() == 1
    v.m.u8(SCREEN, 4)
    v.m.call(CODE + v.sym['footswitch_view_post'], EVENT)
    assert v.shown() == 0


def test_holds_the_play_views_animators_while_shown(m4emu):
    """hold_animators writes each animator's 'not visible' state where the modules built before it keep it; the paint calls it only
    while the screen shows."""
    data = {path: {sym: HOLD + 0x100 * k} for k, (_, path, sym, _) in enumerate(fv.HOLDS)}
    line, shown, sides, held, io = (data[path][sym] + offset for _, path, sym, offset in fv.HOLDS)
    v = View(m4emu, data)
    for at in (line, shown, sides, held, io):
        v.m.write(at, b'\2\2\2\2')
    v.m.u8(SCREEN, 0)
    v.m.write(CODE + v.sym['state'], bytes([0, 0, 0, 0]))
    v.m.call(CODE + v.sym['footswitch_view_paint'], 0)
    assert all(v.m.read(at, 4) == b'\2\2\2\2' for at in (line, shown, sides, held, io)), 'not while the screen is off'
    v.m.call(CODE + v.sym['hold_animators'])
    assert v.m.u32(line) == 0xffffffff, 'the breathing line: past HOME_GONE_MS'
    assert v.m.read(shown, 4) == b'\0\2\2\2', 'the BPM display: its shown byte only'
    assert v.m.u32(sides) == 0, 'the EXP display: no sides'
    assert v.m.u32(held) == 1, 'the GR meter: held'
    assert v.m.u32(io) == 1, 'the I/O meters: held'


def test_holds_nothing_without_the_animators():
    assert fv.holds_inc({}) == ''.join(f'.equ {name}, 0x0\n' for name, _, _, _ in fv.HOLDS)


def test_paints_after_every_other_play_view_painter():
    """More Snapshots' paints (and Real block names' Table 2) come first: ORDER after them."""
    order = [features.name(m) for m in MODS]
    assert order.index('footswitch_view') > max(order.index(n) for n in ('more_snapshots', 'real_names', 'long_press'))
    assert getattr(fv, 'WEB', True) is True, 'in every web build: it takes no DSP'


def tables(v, models):
    """Table 1 and Table 2 in memory, as the tables' pointer literals and count movws point at them: models [(preset ID, name,
    category)], each with its name index."""
    t1, t2 = INFO + 0x100, INFO + 0x1000
    for k, (pid, name, cat) in enumerate(models):
        v.m.write(t1 + 12 * k, struct.pack('<IHHI', 0x1000 + k, pid, 0, 10))
        row = bytearray(44)                                             # Table 2 in another order than Table 1
        row[4:20] = name.ljust(16, b'\0')
        row[0x15] = cat
        struct.pack_into('<I', row, 0, 0x1000 + k)
        v.m.write(t2 + 44 * (len(models) - 1 - k), bytes(row))
    v.m.u32(INFO, t1)
    v.m.write(INFO + 4, kit._encode_thumb_movw(3, len(models)))
    v.m.u32(INFO + 8, t2)
    v.m.write(INFO + 12, kit._encode_thumb_movw(1, len(models)))


def test_a_blocks_row_comes_from_the_tables_at_run_time(m4emu):
    """model_row: a preset ID through Table 1 to its Table 2 row, wherever the tables are and however many rows they have, so a
    model added after the menu step (the Metronome 181, the MIDI block 380, the Phones block 381) has its name and category."""
    v = View(m4emu)
    models = [(7, b'Scream 808', 2), (181, b'Metronome', 0x19), (380, b'MIDI', 5), (381, b'Phones', 5), (300 + 2 ** 9, b'X', 1)]
    tables(v, models)
    for pid, name, cat in models:
        row = v.m.call(CODE + v.sym['model_row'], pid)
        assert row and v.m.read(row + 4, 16).rstrip(b'\0') == name and v.m.read(row + 0x15, 1)[0] == cat
    assert v.m.call(CODE + v.sym['model_row'], 999) == 0


@pytest.mark.parametrize('n', (0, 1, 0x1ff, 0x340, 0xffff))
def test_movw_imm(m4emu, n):
    v = View(m4emu)
    for rd in (0, 3, 9):
        v.m.write(INFO, kit._encode_thumb_movw(rd, n))
        assert v.m.call(CODE + v.sym['movw_imm'], INFO) == n


def test_other_keys_pass(m4emu):
    v = View(m4emu)
    v.m.write(CODE + v.sym['state'], bytes([0, 1, 0, 0]))
    for code in (0, 1, 2, 6):
        assert v.post(0, code, PRESS) == code
    assert v.requests == []


FB0, FB_BYTES, FB_NEXT, LCD, SLEEP = 0x28d1ce98, 0x25800, 0x281f322c, 0x40008000, 0x28e24c58
UPBASE, UPCURR = LCD + 0x10, LCD + 0x2c


def fb(k):
    return FB0 + FB_BYTES * k


def frame(m4emu, state, index, panel, lcd=True):
    """footswitch_view_frame with the screen's state bytes and the UI loop about to paint buffer index; panel: the LCD's (UPBASE,
    UPCURR) at the start and after each sleep (the last one stays). -> the sleeps it took (us)."""
    v = View(m4emu)
    if lcd:
        v.m.map(LCD, 0x1000)
    v.m.write(CODE + v.sym['state'], bytes(state))
    v.m.u32(FB_NEXT, index)
    later, sleeps = iter(panel[1:]), []

    def show(at):
        v.m.u32(UPBASE, at[0])
        v.m.u32(UPCURR, at[1])

    def sleep(m):
        sleeps.append(m.reg('r0'))
        show(next(later, panel[-1]))
    if lcd:
        show(panel[0])
    v.m.stub(SLEEP, sleep)
    v.m.call(CODE + v.sym['footswitch_view_frame'], 0x281f3230)
    return sleeps


SHOWN, ARMED = (0, 1, 0, 0), (1, 0, 0, 0)


@pytest.mark.parametrize('state', [SHOWN, ARMED])
def test_the_screen_waits_while_the_panel_reads_the_buffer_painted_next(m4emu, state):
    """The UI loop shows a buffer without waiting for the panel to take it: paints close together reach the one it still reads,
    and the screen's black fill and redraw would show half drawn there (the right side, which the panel reads last). It waits."""
    assert frame(m4emu, state, 1, [(fb(0), fb(1) + 0x9000), (fb(0), fb(1) + 0x20000), (fb(0), fb(0) + 0x100)]) == [500, 500]


def test_the_screen_waits_while_the_panel_is_still_to_take_that_buffer(m4emu):
    """UPBASE is taken at the panel's next frame: the buffer as UPBASE, even with UPCURR past its end, is read next."""
    assert frame(m4emu, SHOWN, 2, [(fb(2), fb(2) + FB_BYTES), (fb(0), fb(2) + 0x10), (fb(0), fb(0) + 0x10)]) == [500, 500]


@pytest.mark.parametrize('index, upcurr', [(1, fb(0) + 0x5000), (1, fb(2)), (2, fb(2) - 2), (0, fb(1) + FB_BYTES - 2)])
def test_no_wait_while_the_panel_reads_another_buffer(m4emu, index, upcurr):
    assert frame(m4emu, SHOWN, index, [(fb((index + 2) % 3), upcurr)]) == []


def test_other_screens_never_wait_nor_read_the_panel(m4emu):
    """Without the screen the handler returns at once: the LCD is not even mapped here."""
    assert frame(m4emu, (0, 0, 0, 0), 1, [(fb(1), fb(1))], lcd=False) == []


def test_the_wait_gives_up_after_about_three_panel_frames(m4emu):
    sleeps = frame(m4emu, SHOWN, 0, [(fb(2), fb(0) + 0x100)])
    assert len(sleeps) == 99 and sum(sleeps) < 50_000


HOME, LISTS_GET, GET_VALUE, FILL, TEXT = 0x2812a05c, 0x28d96084, 0x28e1f844, 0x100017e8, 0x28db7aa4
LISTS, NODE, TEXTS, FB = 0x28f70000, 0x28f71000, 0x28f72000, 0x28f73000
FS_MODE = 21


class Tile(View):
    """command_tile for footswitch k (tile k + 3): the Play view's label lines (line 1 hidden, the number line), the footswitch
    lists with a first node, Footswitch Mode; what it fills and writes."""

    def __init__(self, m4emu):
        super().__init__(m4emu)
        self.mode, self.fills, self.texts = None, [], []
        self.m.stub(GET_VALUE, self._get_value)
        self.m.stub(LISTS_GET, lambda m: m.reg('r0', LISTS))
        self.m.stub(FILL, lambda m: self.fills.append(m.u32(m.reg('sp') + 4)))
        self.m.stub(TEXT, lambda m: self.texts.append(m.read(m.reg('r1'), m.reg('r2'))))

    def _get_value(self, m):
        assert m.reg('r0') == FS_MODE
        if self.mode is None:
            m.reg('r0', -1)
            return
        m.u32(m.reg('r1') + 4, self.mode)
        m.reg('r0', 0)

    def line(self, at, text, visible, colour):
        """A text widget at at: its text (kept at TEXTS + its offset in Home), visible byte and colour."""
        self.m.write(TEXTS + at - HOME, text + b'\0')
        self.m.u32(at, TEXTS + at - HOME)
        self.m.u8(at + 0x2a, visible)
        self.m.u32(at + 0x1c, colour)

    def run(self, k, kind, name, number=b''):
        line1 = HOME + 0x64 + 0x30 * k
        self.line(line1, b'', 0, 0x00ff00)
        self.line(HOME + 0x1ec + 0x30 * k, number, int(bool(number)), 0xff0000)
        head = LISTS + 0x20 + 0x20 * k
        if kind is None:
            self.m.u32(head, head)
        else:
            self.m.u32(head, NODE)
            self.m.u32(NODE, head)
            self.m.u8(NODE + 9, kind)
            self.m.write(NODE + 0x24, name + b'\0')
        self.fills.clear()
        self.texts.clear()
        self.m.reg('r11', FB)
        return self.m.call(CODE + self.sym['command_tile'], k + 3, line1)


@pytest.fixture
def tile(m4emu):
    return Tile(m4emu)


@pytest.mark.parametrize('mode', [None, 0, 1])
def test_a_command_tile_shows_the_preset_number_the_play_view_shows(tile, mode):
    """A Preset command on a preset hides line 1 and shows the number line (0x28dc74ba..0x28dc74d4): the tile takes the number,
    in the number line's colour. Stomp and Scroll modes, and a Footswitch Mode never stored (Stomp)."""
    tile.mode = mode
    assert tile.run(1, 3, b'Preset', number=b'12A') == 1
    assert tile.texts == [b'12A'] and tile.fills == [0xff0000]


def test_a_command_tile_shows_the_command_name_where_the_play_view_shows_an_icon(tile):
    """A Looper, or a Snpsht on an unnamed snapshot, hides both lines for an icon: the tile takes the node's label, on the icons'
    grey rather than the hidden line 1's colour, which stays whatever it showed before (a block's category on the unit)."""
    tile.mode = 0
    assert tile.run(2, 3, b'Looper') == 1
    assert tile.texts == [b'Looper'] and tile.fills == [0x646464]


@pytest.mark.parametrize('mode', [2, 3])
def test_preset_and_snapshot_modes_keep_the_empty_tile(tile, mode):
    """Their labels come from their own layouts (a camera in Snapshot mode hides line 1 too), not from the footswitch's nodes."""
    tile.mode = mode
    assert tile.run(0, 3, b'Looper') == 0 and not tile.fills and not tile.texts


@pytest.mark.parametrize('kind', [None, 1, 2])
def test_a_footswitch_without_a_command_first_keeps_the_empty_tile(tile, kind):
    tile.mode = 0
    assert tile.run(0, kind, b'Boss SD-1') == 0 and not tile.fills and not tile.texts


def test_the_play_views_number_line_follows_its_label_lines():
    """The label code (0x28dc7288) puts footswitch k's number line at Home + 0x1ec + 0x30k, its two lines at + 0x64 and + 0xf4
    (r7 = 0x30k), and shows the number line only for a Preset command on a preset."""
    from firmware import reader, stock_e0
    read = reader(stock_e0())
    assert read(0x28dc7492, 4) == bytes.fromhex('07f5f678'), 'add.w r8, r7, #0x1ec'
    assert read(0x28dc74ba, 4) == bytes.fromhex('07f16400'), 'add.w r0, r7, #0x64'
    assert read(0x28dc74c2, 2) == bytes.fromhex('f437'), 'adds r7, #0xf4'


@pytest.mark.firmware
def test_the_ui_loop_paints_the_buffer_the_frame_wait_reads():
    """The UI loop (0x28db7fd8): it waits for the copy (0x28e24978 on the semaphore 0x281f3230) at FRAME_WAIT, then paints buffer
    FB0 + 0x25800 * [FB_NEXT]; a shown buffer goes to UPBASE (0x28d9f9a2) later, from the display task, at the LCD's base update."""
    from firmware import reader, stock_e0
    read = reader(stock_e0())
    assert branch_target(fv.FRAME_WAIT, read(fv.FRAME_WAIT, 4)) == fv.SEM_TAKE
    assert read(0x28db803e, 2) == bytes.fromhex('3748') and read(0x28db811c, 4) == struct.pack('<I', 0x281f3230)
    assert read(0x28db809c, 12) == bytes.fromhex('3368224a4ff4163000fb0320'), 'ldr r3,[r6]; ldr r2,=FB0; mla r0,0x25800,r3,r2'
    assert read(0x28db8110, 4) == struct.pack('<I', FB_NEXT) and read(0x28db8128, 4) == struct.pack('<I', FB0)
    assert read(0x28d9f9a2, 2) == bytes.fromhex('1861') and read(0x28d9f9b0, 4) == struct.pack('<I', LCD), 'str r0, [r3, #0x10]'


@pytest.mark.firmware
def test_firmware():
    """The post and the view controller each get a chain whose before handler is the module's; both Play paints chain to its paint."""
    read, on = built({'HX_FOOTSWITCH_VIEW': '1'})
    assert 'footswitch_view' in on
    for site in (fv.POST, fv.CONTROLLER):
        assert branch_target(site, read(site, 4)) is not None, f'{site:#x} not hooked'
    for lit, stock in ((fv.TOP_PAINT_LIT, fv.TOP_PAINT), (fv.HOME_PAINT_LIT, fv.HOME_PAINT)):
        assert struct.unpack('<I', read(lit, 4))[0] != stock
    assert branch_target(fv.FRAME_WAIT, read(fv.FRAME_WAIT, 4)) != fv.SEM_TAKE, 'the UI loop\'s copy wait chains to the frame wait'


def test_with_long_press_the_virtual_tiles_scan_the_cc_it_gives(m4emu):
    """LP_VIEW_CC (Long press's lp_view_cc): the CC of the live Stomp bank's VFS at each top-row position; a CC with no block
    leaves the tile empty."""
    view_cc, controllers, record = 0x28e50000, 0x28480000, 0x28f60000
    inc = (f'.equ TAB1_BASE_PTR, {INFO:#x}\n.equ TAB1_CNT_INSN, {INFO + 4:#x}\n'
           f'.equ TAB2_BASE_PTR, {INFO + 8:#x}\n.equ TAB2_CNT_INSN, {INFO + 12:#x}\n.equ LP_VIEW_CC, {view_cc | 1:#x}\n.equ LP_BADGE, 0\n'
           + fv.holds_inc({}))
    code, sym = m4emu.assemble('src/m4/footswitch_view.s', MODS, IDS, inc={'footswitch_view.inc': inc})
    m = m4emu.M4(code, CODE)
    asked = []
    m.stub(view_cc, lambda m: (asked.append(m.reg('r0')), m.reg('r0', 87 + m.reg('r0'))))
    m.stub(0x28d9608c, lambda m: m.reg('r0', controllers))
    for fn in (0x28e24c00, 0x28e24bb0):
        m.stub(fn)
    for i in range(64):
        m.u8(controllers + 0xac + 0x48 * i + 0x44, 0x40)
    for i in range(3):
        m.write(record, b'\xff' * 32)
        m.call(CODE + sym['virtual_tile'], i, record)
        assert m.u32(record + 0x1c) == 0
    assert asked == [0, 1, 2]


@pytest.mark.firmware
def test_with_long_press_the_screen_reads_the_live_bank_through_long_press(m4emu):
    """Built with Long press, the module holds lp_view_cc's and lp_badge's addresses (as LP_VIEW_CC and LP_BADGE, called with
    their Thumb bit): the top row follows the live Stomp bank and the screen shows the bank badge."""
    from features import long_press
    e0 = built_e0({'HX_FOOTSWITCH_VIEW': '1', 'HX_LONG_PRESS': '1'})
    _, sym = m4emu.assemble('src/m4/long_press.s', MODS, setting_ids.by_name(),
                            inc={'long_press.inc': long_press.long_press_inc()})
    read, _ = built({'HX_FOOTSWITCH_VIEW': '1', 'HX_LONG_PRESS': '1'})
    module = branch_target(long_press.STOMP_TAIL, read(long_press.STOMP_TAIL, 4)) - sym['lp_stomp']
    for name in ('lp_view_cc', 'lp_badge'):
        assert struct.pack('<I', (module + sym[name]) | 1) in bytes(e0), f'{name} not referenced'


PANEL, MENU = 0x28128258, 3


def test_the_menu_turns_it_off(m4emu):
    """PAGE◀ + PAGE▶ shows the Menu in the Play view's bottom half's place with the view still Play (0x28128260 0, the panel
    0x28128258 3): the next event clears the screen, as on another screen; VIEW then goes to the stock, back to Play. The Play view's
    own panel (1) leaves it on."""
    v = View(m4emu)
    v.m.write(CODE + v.sym['state'], bytes([0, 1, 0, 0]))
    v.m.u8(SCREEN, 0)
    v.m.u8(PANEL, 1)
    v.m.write(EVENT, bytes([3, 0, 0, 0, 0, 0, 0, 0]))
    v.m.call(CODE + v.sym['footswitch_view_post'], EVENT)
    assert v.shown() == 1
    v.m.u8(PANEL, MENU)
    v.m.call(CODE + v.sym['footswitch_view_post'], EVENT)
    assert v.shown() == 0
    v.m.write(CODE + v.sym['state'], bytes([0, 1, 0, 0]))
    assert v.post(0, VIEW, PRESS) == VIEW and v.requests == [] and v.shown() == 0


@pytest.mark.parametrize('state', [SHOWN, ARMED])
def test_the_paint_never_covers_the_menu(m4emu, state):
    """The Menu's first paint comes straight after the view controller, before any event reaches the post: the paint sees the Menu
    itself, draws nothing (no lock, no fill: neither is stubbed here) and turns the screen off, holding no animator."""
    data = {path: {sym: HOLD + 0x100 * k} for k, (_, path, sym, _) in enumerate(fv.HOLDS)}
    holds = [data[path][sym] + offset for _, path, sym, offset in fv.HOLDS]
    v = View(m4emu, data)
    for at in holds:
        v.m.write(at, b'\2\2\2\2')
    v.m.u8(SCREEN, 0)
    v.m.u8(PANEL, MENU)
    v.m.write(CODE + v.sym['state'], bytes(state))
    v.m.call(CODE + v.sym['footswitch_view_paint'], FB)
    assert v.m.read(CODE + v.sym['state'], 2) == b'\0\0', 'neither armed nor shown'
    assert all(v.m.read(at, 4) == b'\2\2\2\2' for at in holds)


@pytest.mark.firmware
def test_the_menu_is_panel_3_with_the_view_left_play():
    """Stock: the chord listener 0x28d95b94 asks for request bit 0x4 (0x28d95c52); the view controller then puts the Menu (panel
    table 0x28e2505c row 3, handle 0x28129988) in list A and stores 3 in the panel byte (0x28d940c6), the view byte untouched; the
    Menu's show handler clears the next framebuffer (0x28db8554, from 0x28dce62c), so it comes up clean once the paint stays off."""
    from firmware import reader, stock_e0
    read = reader(stock_e0())
    assert read(0x28d95c52, 4) == bytes.fromhex('43f00403'), 'orr r3, r3, #0x4'
    assert read(0x28e2505c + 4 * MENU, 4) == struct.pack('<I', 0x28129988)
    assert read(0x28d94250, 4) == struct.pack('<I', 0x28129988), 'the literal of ldr.w r10 at 0x28d94094'
    assert read(0x28d94224, 4) == struct.pack('<I', PANEL), 'the literal of ldr r6 at 0x28d940ae'
    assert read(0x28d940c6, 4) == bytes.fromhex('03233370'), 'movs r3, #3; strb r3, [r6]'
    assert branch_target(0x28dce62c, read(0x28dce62c, 4)) == 0x28db8554

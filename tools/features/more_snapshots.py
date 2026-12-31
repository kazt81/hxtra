"""More snapshots: two more banks of snapshots, 4-6 and 7-9, on the three snapshot footswitches (src/m4/more_snapshots.s). With
Snapshot BankSel on Hold (the default), holding FS1 for 1 s points the footswitches at snapshots 1-3, FS2 at 4-6 and FS3 at 7-9, a
tap selects on its release, and they stay on that bank until a hold, a tap or a preset load moves them, no label or ring lit while it
is not the bank heard; the lit one with Reselect Snapshot set to go back goes back across the banks too. On Tap, pressing the lit
snapshot footswitch again flips between 1-3 and 4-6. In 4-9 the snapshot icon at the top right and the footswitch labels show the
number. The next and previous snapshot footswitches and MIDI CC 69 run through the banks a preset has, of those the footswitches
reach: 1-9 on Hold, 1-6 on Tap (on Hold next on 3 goes to 4, next on 6 to 7, or to 1 without a bank C). MIDI CC 69's values 0..7 select
snapshots 1..8 and 10 snapshot 9, from any bank, and on Hold 11, 12 and 13 point the footswitches at 1-3, 4-6 or 7-9. In 4-9 the
preset list's Knob 2 shows the number and the CC 69 value that selects it, so they are renamed there as 1-3 are, and a cleared name is
SNAPSHOT 4..9. MIDI out's CC 69 sends the value CC 69 in takes, 3..5 for 4..6, 6 and 7 for 7 and 8, 10 for 9, and a save in bank B or
C sends none. On the HX Stomp XL (src/m4/more_snapshots_xl.s) the lit snapshot footswitch pressed again flips between 1-4 and 5-8,
and 5-8 send 4..7."""
import usb_commands
import struct
import types

import image_store
import patch_menu as pm
from features import Setting

FLAG = 'HX_MORE_SNAPSHOTS'
MENU = 'Footswitches'
# Hold: a 1 s hold of FS1, FS2 or FS3 picks the bank the snapshot footswitches select in, and a tap selects on its release; Tap: the
# lit one again flips between banks A and B, as before the setting (both in src/m4/more_snapshots.s)
SETTINGS = (Setting('bank_switch', b'BankSel\nSnapshot', (b'Hold', b'Tap')),)
XL_ORDER = 99                       # before Long Press, which reads its XL module data
XL_PORTED = True
XL_SETTINGS = ()
MODULE = 'src/m4/more_snapshots.s'
XL_MODULE = 'src/m4/more_snapshots_xl.s'
REGISTER_ALL_CALL, REGISTER_ALL = 0x28d96adc, 0x28e1661c       # the boot's call of the editor's command registrations (Stomp)

SELECT = 0x28de2f90                 # (manager, index): recalls a snapshot; chained before, for the snapshot it leaves
SELECT_STOCK = bytes.fromhex('2de9 f04f')                         # push.w {r4-r11,lr}
# The tail call of select (b.w) the footswitch functions reach (0x28dd14a0: 14 snapshot k for footswitch k, as Snapshot mode sets
# them [verified on unit], and 7, 8 next and previous), and the snapshot action's (0x28de59a8: the Command Center's snapshot k)
FS_SELECT_CALL, ACTION_SELECT_CALL = 0x28dd1640, 0x28de59d8
# Footswitch next and previous (the dispatch's cases 7 and 8) read the current snapshot at these calls of 0x28de3750, then wrap it in 0..2
NEXT_CUR, PREV_CUR, CUR_GET = 0x28dd1628, 0x28dd16dc, 0x28de3750
# MIDI CC 69 (0x28d9b120): its calls of the manager getter only where 8 (next) wraps 2 to 0 and 9 (previous) 0 to 2, and its select
CC_WRAP_CALLS, MANAGER_GET, CC_SELECT = (0x28d9b676, 0x28d9b6d8), 0x28d960a4, 0x28d9b5de
# CC 69's cmp r1, #2 before its select of the value: #7 sends 3..7 there too, which stock ignores; that path alone calls the manager
# getter at CC_VALUE_CALL, as next and previous within a bank select 0..2 through the same tail call
CC_RANGE, CC_RANGE_STOCK, CC_RANGE_NINE, CC_VALUE_CALL = 0x28d9b5a2, bytes.fromhex('0229'), bytes.fromhex('0729'), 0x28d9b63a
# CC 69's cmp r1, #9 and its bne.w out for any value but 8 and 9 (cmp r1, #9; bne.w 0x28d9b224): a bl to snaps_cc_more and a nop,
# which sends 10..13 to the value's select too and the rest where they went
CC_MORE, CC_MORE_STOCK = 0x28d9b5aa, bytes.fromhex('0929 7ff4 3aae')
PARSE, PARSE_STOCK = 0x28de42c4, bytes.fromhex('2de9 f04f')     # the preset's snapshots into the manager; push.w {r4-r11,lr}
# A preset change's load (0x28df22f8, under D): its one call of the section loop 0x28df2234 (whose loop 0x28deb4e8 has the file's
# parser call at 0x28deb862), the loop's call after a parse that went through, and its select of a snapshot asked for while the load
# ran (manager +0x9aa and +0x9ab, from 0x28d9baca); a preset saved in bank B or C crosses there once the whole load is done
LOAD_CALL, LOAD = 0x28df2360, 0x28df2234
PARSED_CALL, PARSED = 0x28deb86c, 0x28df3400
PENDING_SELECT_CALL = 0x28deb8a0
# Set edit buffer (0x15, 0x28df03a8 -> 0x28df2038, which takes D around its one call of 0x28df1fa4 -> 0x28deb1f4, whose parser call
# is the preset file engine's pk_buffer): a buffer that kept the bank B live goes back to it there, once the call returns
BUFFER_CALL, BUFFER = 0x28df204c, 0x28df1fa4
# The preset serializers: each copies the blocks, with their live values, then calls the snapshot writer 0x28de3c9c; a load takes the
# live values as its current snapshot's. 0x28dea8c4 (push.w {r4-r8,lr}) is the one a save on the unit took [verified on unit],
# 0x28deacf4 (push.w {r4-r11,lr}) the other save path's and HX Edit's (0x28e1c5b2). They are the writer's only callers.
SERIALIZERS = ((0x28dea8c4, bytes.fromhex('2de9 f041')), (0x28deacf4, bytes.fromhex('2de9 f04f')))
FILE_KEY, FILE_KEY_C = 0x64, 0x66     # banks B's and C's keys in the preset file, through tools/patch_menu.py's preset keys
TOP_PAINT_LIT, TOP_PAINT = 0x28d96d90, 0x28dca359              # the top view's paint (preset number, name, snapshot icon), as registered
HOME_PAINT_LIT, HOME_PAINT = 0x28d96e28, 0x28dc8d39            # the Home view's paint (footswitch labels), as registered
# The footswitch event handler 0x28dd1978's call of the selected block's getter, which every event reaches with the event in r4 and the
# handler's object in r5 (long press's own_entry takes only the handler's first 4 bytes, and its stock trampoline comes back before it)
EVENT_CALL, SELECTED_BLOCK = 0x28dd1986, 0x28df0280
# The footswitch tick (fspv-tick, class 3, in the key task), as registered: it lays the labels out after a move between the banks or a
# click that moves the footswitches' bank, from any task (CC 69 and CC 49..51 come from the request task, where select's own layout
# may run before the move is whole), after a hold away from Home, and after a preset load that takes Hold's footswitches back to bank A
TICK_LIT, TICK = 0x28dd2944, 0x28dd1015
# The Snapshot-mode label layout (0x28dc87cc's loop at 0x28dc89d4 and its coloured path at 0x28dc8c2c): its reads of the current
# snapshot, and of snapshot k's colour (record +0x254), name (+0x255) and renamed flag (+0x24c)
LAYOUT_CUR_CALLS = (0x28dc8a02, 0x28dc8a16, 0x28dc8a60, 0x28dc8c42)
LAYOUT_COLOUR_CALLS, COLOUR_GET = (0x28dc89e6, 0x28dc89f4, 0x28dc8c38), 0x28de2f80
LAYOUT_NAME_CALL, NAME_GET = 0x28dc8a2c, 0x28de3864
LAYOUT_RENAMED_CALL, RENAMED_GET = 0x28dc8a3e, 0x28de3874
# The footswitch LED refresh 0x28dd0b3c's Snapshot case (function 14, 0x28dd0bae): its read of the current snapshot, and its read of
# a snapshot's colour for a ring that is not the current one (the current one's, 0x28dd0daa, is the live bank's)
LED_REFRESH, LED_CUR_CALL, LED_COLOUR_CALL = 0x28dd0b3c, 0x28dd0bb2, 0x28dd0bc2
# The preset list's paint (Upper Knob press on Home, view 0x2812b42c), as registered
LIST_PAINT_LIT, LIST_PAINT = 0x28d96e0c, 0x28dd0095
# Its knob update 0x28dcfa3c's call that sets Knob 2's text, "CC69:000".."CC69:002" by the current snapshot
LIST_CC_CALL, TEXT_SET = 0x28dcfb44, 0x28e24bc0
# Clear Snapshot Name 0x28de38c8(manager, k)'s call that writes k + 1 into the default name "SNAPSHOT n"
CLEAR_NUMBER_CALL, NUMBER_TEXT = 0x28de38e6, 0x28daaf6c
# Select's last call, every recall's: it posts event {2, 0x0d, index}, which the MIDI task sends out as CC 69 = index (0x28d958f6)
CC69_OUT_CALL, CC69_POST = 0x28de32de, 0x28df0684
XL_CC69_OUT_CALL, XL_CC69_POST = 0x28de911a, 0x28df66c0
XL = types.SimpleNamespace(record=0x278, native=4, extra=4, cur=0xa03, prev=0xa04, busy=0xc81,
                           manager_get=0x28d98c35, select=0x28de8dcd, record_init=0x28de718d, redraw=0x28dbb631,
                           cc_done=0x28d9e055, cc_direct=0x28d9e4e7, cc_remainder=0x28d9e397,
                           cc_range=0x28d9e390, cc_range_stock=bytes.fromhex('032940f2a880'),
                           # the selects that go through snaps_select, which flips the bank for the current snapshot
                           select_sites=(
                               (0x28e2243a, 0x28de8dcc),    # HX Edit's snapshot select (editor command 0x58): can flip
                               (0x28dd5940, 0x28de8dcc),    # a step under panel 12 (0x28dd580c): the next or previous only, never flips
                           ),
                           # the Command Center's SNAP (0x28deb86c) and Next/Prev (0x28deb890) stay stock, as on the HX Stomp
                           cc_snap_sites=((0x28deb86c, 0x28de8dcc), (0x28deb890, 0x28de8dcc)),
                           recall_sites=(
                               (0x28dd2008, 0x28de8dcc),    # after a paste onto the current snapshot: stock, a recall, never a flip
                               (0x28dc43be, 0x28de8dcc),    # after the snapshot reset: stock, a recall, never a flip
                           ),
                           # 64 controller entries of 7 bytes at a record's +0x28 and 14 footswitch entries of 9 at +0x1e8 (the
                           # add path's mark at +0x266 follows them), with the manager's counts of each
                           controllers=0xa01, switches=0xa02, slots=14,
                           remove=(0x28de89d0, bytes.fromhex('2de9f04f')),
                           # select (0x28de8dcc) is the HX Stomp's 0x28de2f90 moved by 0x5e3c, the same four sends with it
                           sends=((0x28de93da, 0x28dec2dc, 'snaps_send_instant'), (0x28de94ae, 0x28deb788, 'snaps_send_hotkey'),
                                  (0x28de94f2, 0x28debb5c, 'snaps_send_fire'), (0x28de9506, 0x28deb6fc, 'snaps_send_toggle')),
                           snapshot_button=(0x28dd987c, 0x28de8dcc),
                           snapshot_mode_branch=(0x28dd988c, bytes.fromhex('7ff44fae'), 0x28dd952e, 0x28dd9890),
                           next_cur=(0x28dd992a, 0x28de958c), prev_cur=(0x28dd975a, 0x28de958c),
                           load_finish_sites=((0x28df183e, bytes.fromhex('bde8f081')),
                                              (0x28df1880, bytes.fromhex('bde8f081'))),
                           # 0x15's parse (0x28df138a) stays stock: the XL's 0x16 read gives the live bank, which a write-back restores
                           parse_call=(0x28df189a, 0x28dea140),
                           # one flip for the save's two writers: its first writer call, and the save lock's release both paths reach
                           save_first=(0x28df877a, 0x28df8174), save_unlock=(0x28df878e, 0x28e2aef8),
                           # a load that converts the file rewrites it here, its first writer bracketed as every writer once was
                           convert_first=(0x28df8392, 0x28df8174))
# 0x28dca844 and 0x28dca876: Snapshot mode's blink tick (0x28dca644), whose second phase sets the lit tile again
XL_PLAY_SET_CALLS = tuple((site, 0x28e2ade0) for site in (
    0x28dca844, 0x28dca876, 0x28dd5532, 0x28dca91c, 0x28dca93c, 0x28dca94c, 0x28dca95e,
    0x28dca96c, 0x28dca97a, 0x28dca986, 0x28dca992, 0x28dcf3d4, 0x28dcf3f4,
    0x28dcf404, 0x28dcf416, 0x28dcf424, 0x28dcf432, 0x28dcf43e, 0x28dcf44a))
# The XL snapshot cameras' layouts, Play's header 0x28dca8f0(view, index) and Pedal Edit Select's (view 10) 0x28dcf39c, set by
# snapshot event {2, 0x0d, index}, whose index CC 69 out makes 4..7 in bank B: their cmp r4, #3; bhi skipped it and left a stale
# 1..4. and.w r4, r4, #3 takes the bank's place, whose camera the tile sets above turn to 5..8 while bank B is live
XL_CAMERA_INDEX = (0x28dca904, 0x28dcf3bc)
XL_CAMERA_INDEX_STOCK, XL_CAMERA_INDEX_ANY = bytes.fromhex('032c 0bd8'), bytes.fromhex('04f0 0304')
XL_PLAY_LOOKUP = (0x28dcbae8, bytes.fromhex('53f82610'))
XL_PLAY_LOOKUP_MEDIUM = (0x28dcbcd0, bytes.fromhex('52f82610'))   # the same tile's Medium tables: ldr.w r1, [r2, r6, lsl #2]
# The XL footswitch tick (fspv-tick, registered at 0x28ddb258), as TICK_LIT: Play's tiles again after a cross, as 0x28ddadb0 at 0x28ddae3a
XL_TICK_LIT, XL_TICK = 0x28ddb360, 0x28dd7c39
XL_VIEW_IS, XL_PLAY_GET, XL_TILES = 0x28d98ce5, 0x28d98c65, 0x28dcc4b5
XL_PLAY_STYLE_NAMES = (
    (b'Play_Snapshot1', b'Play_Snapshot2', b'Play_Snapshot3', b'Play_Snapshot4', 19017, 65535),
    (b'Play_Snapshot1Medium', b'Play_Snapshot2Medium', b'Play_Snapshot3Medium', b'Play_Snapshot4Medium', 19017, 65535),
    (b'Play_Snapshot1Sel', b'Play_Snapshot2Sel', b'Play_Snapshot3Sel', b'Play_Snapshot4Sel', 65535, 0),
    (b'Play_Snapshot1SelMedium', b'Play_Snapshot2SelMedium', b'Play_Snapshot3SelMedium', b'Play_Snapshot4SelMedium', 65535, 0),
    (b'Icon_Snapshot1', b'Icon_Snapshot2', b'Icon_Snapshot3', b'Icon_Snapshot4', 0, 65535),
    (b'Icon_Snapshot1Red', b'Icon_Snapshot2Red', b'Icon_Snapshot3Red', b'Icon_Snapshot4Red', 0, 65535),
)


def snapshots_inc(play_originals=(), play_variants=()):
    values = {'SNAP_RECORD': XL.record, 'SNAP_NATIVE': XL.native, 'SNAP_EXTRA': XL.extra,
              'SNAP_CUR': XL.cur, 'SNAP_PREV': XL.prev, 'SNAP_BUSY': XL.busy,
              'SNAP_MANAGER_GET': XL.manager_get, 'SNAP_SELECT': XL.select,
              'SNAP_RECORD_INIT': XL.record_init, 'SNAP_REDRAW': XL.redraw,
              'SNAP_VIEW_IS': XL_VIEW_IS, 'SNAP_PLAY_GET': XL_PLAY_GET, 'SNAP_TILES': XL_TILES,
              'SNAP_CC_DONE': XL.cc_done, 'SNAP_CC_DIRECT': XL.cc_direct, 'SNAP_CC_REMAINDER': XL.cc_remainder,
              'SNAP_CONTROLLERS': XL.controllers, 'SNAP_SWITCHES': XL.switches, 'SNAP_SLOTS': XL.slots,
              'SNAP_CC69_POST': XL_CC69_POST | 1,
              **{f'SNAP_{handler[11:].upper()}_SEND': target | 1 for _, target, handler in XL.sends}}
    text = ''.join(f'.equ {name}, {value:#x}\n' for name, value in values.items())
    play_originals = play_originals or (0,) * 24
    play_variants = play_variants or (0,) * 24
    for name, indexes in (('XL_PLAY_ORIGINALS', play_originals), ('XL_PLAY_VARIANTS', play_variants)):
        words = '\n'.join('    .hword ' + ', '.join(f'{index:#x}' for index in indexes[i:i + 8])
                          for i in range(0, len(indexes), 8))
        text += f'.macro {name}\n{words}\n.endm\n'
    return text


def xl_play_tiles(e7, e8):
    """Return 5–8 XL Play tile variants and their original-image to appended-image map."""
    names = image_store.names(e7)
    _, glyph_table = image_store.font(e7, b'hx28_boldFont')
    first_item = struct.unpack_from('<I', e8, 8)[0]
    first_record = struct.unpack_from('<I', e7, 0x18)[0]
    items, records, originals, variants = [], [], [], []

    def rows(image):
        words = struct.unpack_from(f'<{image.width * image.height}H', e8, image.offset)
        return [[words[x * image.height + image.height - 1 - y] for x in range(image.width)]
                for y in range(image.height)]

    for stock_names in XL_PLAY_STYLE_NAMES:
        background, ink = stock_names[-2:]
        indices = [names.index(name) for name in stock_names[:4]]
        source, compare = (image_store.image_at(e7, e8, index) for index in indices[:2])
        assert (source.width, source.height, source.bpp) == (compare.width, compare.height, 16)
        base_rows, compare_rows = rows(source), rows(compare)
        changed = [(x, y) for y in range(source.height) for x in range(source.width)
                   if base_rows[y][x] != compare_rows[y][x]]
        top, bottom = min(y for _, y in changed), max(y for _, y in changed) + 1
        left, right = min(x for x, _ in changed), max(x for x, _ in changed) + 1
        assert (bottom - top, right - left) == (21, 13)
        assert set(base_rows[y][x] for x, y in changed) == {background, ink}

        for digit, original in zip('5678', indices):
            height, width, glyph_item = image_store.glyph(e7, glyph_table, ord(digit))
            offset, length = image_store.item(e8, glyph_item)
            glyph_words = struct.unpack_from(f'<{width * height}H', e8, offset)
            glyph_rows = [[glyph_words[x * height + height - 1 - y] for x in range(width)] for y in range(height)]
            lit_pixels = [(x, y) for y in range(height) for x in range(width) if glyph_rows[y][x]]
            gy0, gy1 = min(y for _, y in lit_pixels), max(y for _, y in lit_pixels) + 1
            gx0, gx1 = min(x for x, _ in lit_pixels), max(x for x, _ in lit_pixels) + 1
            mask = [[bool(glyph_rows[y][x]) for x in range(gx0, gx1)] for y in range(gy0, gy1)]
            assert len(mask) <= 21 and len(mask[0]) <= 15
            picture = [row[:] for row in base_rows]
            for y in range(top, bottom):
                for x in range(left, right):
                    picture[y][x] = background
            y0 = top + (bottom - top - len(mask)) // 2
            x0 = left + (right - left - len(mask[0])) // 2
            for y, row in enumerate(mask):
                for x, active in enumerate(row):
                    if active:
                        picture[y0 + y][x0 + x] = ink
            pixels = b''.join(struct.pack('<H', picture[y][x])
                              for x in range(source.width) for y in range(source.height - 1, -1, -1))
            item_index = first_item + len(items)
            items.append(pixels)
            record_offset = image_store.record_at(e7, original)
            record = bytearray(e7[record_offset:record_offset + image_store.RECORD])
            for word in (2, 3, 9):
                struct.pack_into('<I', record, word * 4, item_index)
            variants.append(first_record + len(records))
            records.append(bytes(record))
            originals.append(original)
    return items, records, tuple(originals), tuple(variants)



# Stock's removal of a Command Center slot's footswitch entries from the manager's three records (manager, slot), which a new type
# (0x28de67e4), a slot's copy (0x28de4fc0) and a restore (0x28de6c00) call before they add the slot's new entries
REMOVE, REMOVE_STOCK = 0x28de2ba4, bytes.fromhex('2de9 f04f')     # push.w {r4-r11,lr}
# Select's Command Center sends, for a slot whose values or state differ in the new snapshot: Instant (0x28de62dc), Hotkey
# (0x28de58f4), NoteOn through the fire function (0x28de5cd4) and CC Togl's CC (0x28de5868); each is followed by the loop's b
SENDS = ((0x28de359e, 0x28de62dc, 'snaps_send_instant'), (0x28de3672, 0x28de58f4, 'snaps_send_hotkey'),
         (0x28de36b6, 0x28de5cd4, 'snaps_send_fire'), (0x28de36ca, 0x28de5868, 'snaps_send_toggle'))

def apply_xl(p):
    e7, e8 = p.entry(7), p.entry(8)
    items, records, play_originals, _ = xl_play_tiles(e7.data, e8.data)
    item_indices = [e8.add_item(item) for item in items]
    play_variants = []
    for record, item_index in zip(records, item_indices):
        record = bytearray(record)
        for word in (2, 3, 9):
            struct.pack_into('<I', record, word * 4, item_index)
        play_variants.append(e7.add_record(record))
    m = p.module(XL_MODULE, inc={'snapshots.inc': snapshots_inc(play_originals, play_variants)})
    p.preset_key(FILE_KEY, m['snaps_key_write'], m['snaps_key_found'])
    for site, stock in XL.load_finish_sites:
        p.own_entry(site, stock, 'the XL preset-load snapshot state', m['snaps_xl_load_finish'])
    p.chain_bl(*XL.parse_call, before=m['snaps_xl_parsing'])
    p.chain_bl(*XL.save_first, before=m['snaps_saving'])
    p.chain_bl(*XL.save_unlock, before=m['snaps_saved'])
    p.chain_bl(*XL.convert_first, before=m['snaps_saving'], after=m['snaps_saved'])
    for site, stock in XL.select_sites:
        p.own_call(site, stock, 'the XL native snapshot selection', m['snaps_select'])
    site, stock = XL.snapshot_button
    p.own_call(site, stock, 'the XL Snapshot-mode button selection', m['snaps_xl_button'])
    site, stock, _, _ = XL.snapshot_mode_branch
    p.expect(site, stock, 'the XL Snapshot-mode switch fallback')
    p.put(site, pm.thumb_bw(site, m['snaps_xl_mode_branch']), 'the XL Snapshot-mode switch fallback')
    p.own_call(XL.next_cur[0], XL.next_cur[1], 'XL footswitch next current snapshot', m['snaps_next_cur'])
    p.own_call(XL.prev_cur[0], XL.prev_cur[1], 'XL footswitch previous current snapshot', m['snaps_prev_cur'])
    p.expect(XL.cc_range, XL.cc_range_stock, 'the XL MIDI CC 69 snapshot range')
    p.put(XL.cc_range, pm.thumb_bw(XL.cc_range, m['snaps_xl_cc69']) + bytes.fromhex('00bf'), 'the XL MIDI CC 69 snapshot range')
    for site, stock in XL_PLAY_SET_CALLS:
        p.own_call(site, stock, 'the XL Play snapshot tile image', m['snaps_xl_play_set'])
    fn, stock = XL.remove
    p.chain_entry(fn, stock, before=m['snaps_removing'])
    for site, stock, handler in XL.sends:
        p.own_call(site, stock, f"the XL select's Command Center send at {site:#x}", m[handler])
    p.own_call(XL_CC69_OUT_CALL, XL_CC69_POST, "the XL select's MIDI CC 69 out", m['snaps_cc69_out'])
    for (site, stock), handler in ((XL_PLAY_LOOKUP, 'snaps_xl_play_lookup'), (XL_PLAY_LOOKUP_MEDIUM, 'snaps_xl_play_lookup_medium')):
        p.expect(site, stock, 'the XL Play snapshot tile lookup')
        p.put(site, pm.bl(site, m[handler]), 'the XL Play snapshot tile lookup')
    for site in XL_CAMERA_INDEX:
        p.expect(site, XL_CAMERA_INDEX_STOCK, "an XL snapshot camera's index check")
        p.put(site, XL_CAMERA_INDEX_ANY, "an XL snapshot camera's index, 4..7 in bank B")
    p.chain_ptr(XL_TICK_LIT, XL_TICK, after=m['snaps_xl_tick'])


def apply(p):
    if getattr(p, 'layout', pm.STOMP_MENU).base == pm.XL_MENU.base:
        return apply_xl(p)
    m = p.module(MODULE, inc={'usb.inc': usb_commands.inc('more_snapshots')})
    p.chain_bl(REGISTER_ALL_CALL, REGISTER_ALL, after=m['snaps_usb_register'])
    p.own_call(FS_SELECT_CALL, SELECT, "the footswitch functions' call of select", m['snaps_select'])
    p.own_call(ACTION_SELECT_CALL, SELECT, "the snapshot action's call of select", m['snaps_action_select'])
    p.own_call(NEXT_CUR, CUR_GET, "footswitch next's read of the current snapshot", m['snaps_next_cur'])
    p.own_call(PREV_CUR, CUR_GET, "footswitch previous's read of the current snapshot", m['snaps_prev_cur'])
    for site in CC_WRAP_CALLS:
        p.own_call(site, MANAGER_GET, f"MIDI CC 69's call of the manager getter at {site:#x}, where it wraps", m['snaps_cc_wrap'])
    p.own_call(CC_SELECT, SELECT, "MIDI CC 69's call of select", m['snaps_cc_select'])
    p.own_call(CC_VALUE_CALL, MANAGER_GET, "MIDI CC 69's call of the manager getter before its select of the value", m['snaps_cc_value'])
    p.expect(CC_RANGE, CC_RANGE_STOCK, "MIDI CC 69's range of snapshot values")
    p.put(CC_RANGE, CC_RANGE_NINE, "MIDI CC 69's values 3..7, snapshots 4..8")
    p.expect(CC_MORE, CC_MORE_STOCK, "MIDI CC 69's test for previous and its way out")
    p.put(CC_MORE, pm.bl(CC_MORE, m['snaps_cc_more']) + bytes.fromhex('00bf'), "MIDI CC 69's values 10..13")
    p.chain_entry(SELECT, SELECT_STOCK, before=m['snaps_selecting'])
    p.chain_entry(PARSE, PARSE_STOCK, before=m['snaps_loaded'])
    p.chain_bl(PARSED_CALL, PARSED, before=m['snaps_parsed'])
    p.chain_bl(PENDING_SELECT_CALL, SELECT, before=m['snaps_load_pending'])
    p.chain_bl(LOAD_CALL, LOAD, after=m['snaps_load_end'])
    p.chain_bl(BUFFER_CALL, BUFFER, before=m['snaps_buffer_start'], after=m['snaps_buffer_end'])
    p.preset_key(FILE_KEY, m['snaps_key_write'], m['snaps_key_found'])
    p.preset_key(FILE_KEY_C, m['snaps_key_write_c'], m['snaps_key_found_c'])
    for fn, stock in SERIALIZERS:
        p.chain_entry(fn, stock, before=m['snaps_saving'], after=m['snaps_saved'])
    p.chain_entry(REMOVE, REMOVE_STOCK, before=m['snaps_removing'])
    for site, stock, handler in SENDS:
        p.own_call(site, stock, f"select's Command Center send at {site:#x}", m[handler])
    p.own_call(CC69_OUT_CALL, CC69_POST, "select's MIDI CC 69 out", m['snaps_cc69_out'])
    p.chain_ptr(TOP_PAINT_LIT, TOP_PAINT, after=m['snaps_paint'])
    p.chain_ptr(HOME_PAINT_LIT, HOME_PAINT, after=m['snaps_home_paint'])
    p.own_call(EVENT_CALL, SELECTED_BLOCK, "the footswitch event handler's call of the selected block's getter", m['snaps_event'])
    p.chain_ptr(TICK_LIT, TICK, after=m['snaps_tick'])
    for site in LAYOUT_CUR_CALLS:
        p.own_call(site, CUR_GET, f"the Snapshot-mode label layout's read of the current snapshot at {site:#x}", m['snaps_layout_cur'])
    for site in LAYOUT_COLOUR_CALLS:
        p.own_call(site, COLOUR_GET, f"the Snapshot-mode label layout's read of a snapshot's colour at {site:#x}",
                   m['snaps_layout_colour'])
    p.own_call(LAYOUT_NAME_CALL, NAME_GET, "the Snapshot-mode label layout's read of a snapshot's name", m['snaps_layout_name'])
    p.own_call(LAYOUT_RENAMED_CALL, RENAMED_GET, "the Snapshot-mode label layout's test for a renamed snapshot",
               m['snaps_layout_renamed'])
    p.own_call(LED_CUR_CALL, CUR_GET, "the footswitch LED refresh's read of the current snapshot", m['snaps_layout_cur'])
    p.own_call(LED_COLOUR_CALL, COLOUR_GET, "the footswitch LED refresh's read of an unlit snapshot's colour",
               m['snaps_layout_colour'])
    p.chain_ptr(LIST_PAINT_LIT, LIST_PAINT, after=m['snaps_list_paint'])
    p.own_call(LIST_CC_CALL, TEXT_SET, "the preset list's Knob 2 CC 69 text", m['snaps_list_cc'])
    p.own_call(CLEAR_NUMBER_CALL, NUMBER_TEXT, "Clear Snapshot Name's number for the default name", m['snaps_clear_number'])

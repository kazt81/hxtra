"""Looper mode: in Stomp mode, a press on the footswitch of a 6 Switch Looper, or a hold of a footswitch whose Hold is Looper (Long
Press), turns FS1..FS3 into the looper's footswitches (src/m4/looper_mode.s): FS1 records and overdubs, FS2 plays and stops, FS3
undoes, and a 1 s hold of FS3 leaves the mode. A Footswitch Mode change, the tuner, a preset without a 6 Switch Looper and the
entering footswitch again leave it too. The 6 Switch Looper is the HX Stomp XL's looper; the HX Stomp runs it (models 152 and 153)
but its browser lists leave it out, so a preset holding it loads empty. The build adds it to the two looper lists, after their
stock items. In the mode FS1..FS3's Home labels and rings show the looper's state, and a TAP ring's beat stops until the mode
ends. Needs HX_LONG_PRESS, whose footswitch event handler hands each event to the mode first. The design:
docs/research/features/looper-mode.md."""
import struct

from features.real_names import strings
import patch_amp as pa
import patch_menu as pm

FLAG = 'HX_LOOPER_MODE'
TITLE = 'Looper Mode'
MODULE = 'src/m4/looper_mode.s'
ORDER = 15                          # before bpm, which reads its lm_data, and long_press, which calls its entry points
STOMP_ONLY = True                   # left out of HX Stomp XL builds: the XL has its own Looper footswitch mode
MENU = False
WEB = False

# The stomp walk's Shuffling Looper test (preset ID) -> 1, the call it makes for a looper that is not the 1 Switch Looper; a 6 Switch
# Looper's press asks for the mode there and falls through as stock, which toggles nothing.
WALK_TEST, SHUFFLING_TEST = 0x28dd13c2, 0x28de779c
# The footswitch tick listener (class 3, one per key scan pass, about every 10 ms), shared with more_snapshots.
TICK_LIT, TICK = 0x28dd2944, 0x28dd1015
# The LED refresh's looper test (lists, k) -> 1 when footswitch k's first node is the preset's looper, whose ring the refresh draws
# only for the 1 Switch and Shuffling Loopers: a 6 Switch Looper's ring is drawn as a stomp's instead, its node lit while the loop
# runs.
LED_CALL, LED_LOOPER = 0x28dd0ca0, 0x28dd7270
# The footswitch handler's call once a preset change has loaded ({1, 6}): in the mode the next tick turns the new preset's 6 Switch
# Looper on.
LOAD_CALL, FS_FUNCTIONS = 0x28dd2658, 0x28dd24dc
# Snapshot select's on/off of a block (tone, slot, bypassed, 4): lm_select leaves a 6 Switch Looper as it is. blocks_off owns the
# call when it is built, and asks lm_select_skips first.
SELECT_SITE, SET_BYPASS = 0x28de30ac, 0x28e0f884
# The Home label builder (home, k), under the widget lock: in the mode lm_label writes FS1..FS3's labels over what it built.
LABEL_BUILDER, LABEL_BUILDER_STOCK = 0x28dc7e80, bytes.fromhex('2de9 f047')    # push.w {r4-r10,lr}
# The footswitch LED refresh (object, flag): in the mode lm_led_before holds its FS1..FS3 sends (bpm) and lm_led_after writes
# FS1..FS3's rings over what it kept.
LED_REFRESH, LED_REFRESH_STOCK = 0x28dd0b3c, bytes.fromhex('2de9 f04f')        # push.w {r4-r11,lr}
# The beat loop's (0x28d9bdfc) test before a turn, owned: in the mode lm_beat_gate answers 0, so ring 2 never turns.
BEAT_CALL, BEAT_TEST = 0x28d9be2c, 0x28d96838
# The TAP ring's set-up (object, k), from the LED refresh's TAP case and a tempo setting's change, and the beat's start, from a tap
# and the set-up: owned, as in the mode neither runs.
TAP_LED, TAP_LED_STOCK = 0x28dd0ab8, bytes.fromhex('30b5 0546')               # push {r4,r5,lr}; mov r5,r0
BEAT_ON, BEAT_ON_STOCK = 0x28d9bf2c, bytes.fromhex('08b5 0520')               # push {r3,lr}; movs r0,#5
# The first bytes of every stock function src/m4/looper_mode.s calls, the getters', the DSP state's and the beat loop's clocks'
# literals, and the labels' x.
STOCK_CHECKS = (
    (0x28de77b8, 'f0b5d0f8', 'the looper\'s Rec'),
    (0x28de7b24, '10b5d0f8', 'the looper\'s Overdub'),
    (0x28de7c34, '10b5d0f8', 'the looper\'s Play'),
    (0x28de7cf0, '30b5d0f8', 'the looper\'s Stop'),
    (0x28de7da0, '10b590f8', 'the looper\'s Play Once'),
    (0x28de7e44, '30b590f8', 'the looper\'s Undo'),
    (0x28de7f14, '30b590f8', 'the looper\'s half speed'),
    (0x28d9609c, '00487047dc981228', 'the looper object getter'),
    (0x28d96114, '00487047808a1228', 'the footswitch handler\'s object getter'),
    (0x28d96084, '004870474c8b1228', 'the bypass assignment lists getter'),
    (0x28d960f4, '004870475ca01228', 'the Home view getter'),
    (0x28da6458, '0120fdf7a7b9', 'the microsecond clock'),
    (0x28d96134, '034b1b78', 'the view test'),
    (0x28d92a98, '7cf074b8', 'the tone getter'),
    (0x28e0fe94, 'f0b50646', 'the block info lookup'),
    (0x28e04514, 'f0b583b0', 'the block bypass getter'),
    (0x28e0f0ec, '2de9f041', 'the block colour getter'),
    (0x28db7e1c, '04381228', 'the ring RGB of a colour'),
    (0x28e0f884, '2de9f043', 'the block bypass setter'),
    (0x28e04494, 'f0b597b0', 'the preset looper lookup'),
    (0x28e04510, 'b0eb4328', 'the preset looper lookup\'s DSP state'),
    (0x28dd24dc, '30b585b0', 'the footswitch functions of a Footswitch Mode'),
    (0x28dd0b3c, '2de9f04f', 'the footswitch LED refresh'),
    (0x28dc853c, '10b50446', 'the Home label layout'),
    (0x28db8508, '70b50e4e', 'the repaint request'),
    (0x28db81fc, '10b582b0', 'the ring colour setter'),
    (0x28db8260, '022816d8', 'the ring mode setter'),
    (0x28db8138, '022800d9', 'the ring blink period setter'),
    (0x28db9a58, '4368d0e90520', 'the stream free bytes'),
    (0x28d9d8a8, '64ed1c28', 'the ring message send\'s I2C buffer'),
    (0x28e24970, '5ff800f0', 'the widget lock'),
    (0x28e24ae8, '5ff800f0', 'the widget unlock'),
    (0x28e24b78, '5ff800f0', 'memset'),
    (0x28e24c58, '5ff800f0', 'the sleep'),
    (0x28db96ec, 'f4711f28', 'the key event gate'),
    (0x28dc87cc, '2de9f04f', 'the Home layout of the Footswitch Mode'),
    (0x28e3ab94, '35000000a00000000b010000', 'the x of the footswitch labels'),
    (0x28e24a68, '5ff800f0', 'the widget position setter'),
    (0x28e24a28, '5ff800f0', 'the widget colour setter'),
    (0x28e24bc0, '5ff800f0', 'the widget text setter'),
    (0x28e24bc8, '5ff800f0', 'the widget visibility setter'),
    (0x28e24c18, '5ff800f0', 'the image setter'),
    (0x28e24a98, '5ff800f0', 'the image visibility setter'),
    (0x28daad1c, '58b10378', 'strlen'),
    (0x28d96838, '014b1878', 'the beat loop\'s test'),
    (0x28d9bed8, '70d01c2874d01c28', 'the beat loop\'s clocks: this pass, the last turn'),
)

ITEM = 48                           # a browser item: kind, name index, cab, preset ID (u16), its text (26 bytes), then (1, 0)
LOOPER_KIND = 0x16
LOOPER_CATEGORY = 18
# list index: (the stock list, the preset IDs of its items, the 1 Switch Looper's name index, then the 6 Switch Looper's name index,
# preset ID and Entry 3 name), mono then stereo
LISTS = {
    4 * LOOPER_CATEGORY + 0: (0x28014004, (504, 616), 0xf88, 0xf6d, 152, 'HD2_LooperMono'),
    4 * LOOPER_CATEGORY + 1: (0x28014064, (505, 617), 0xf89, 0xf85, 153, 'HD2_LooperStereo'),
}
SIX_NAME = b'6 Switch Looper'


def check_item(item, ni, pid):
    kind, name, cab, model = struct.unpack_from('<IIiH', item)
    if (kind, name, cab, model) != (LOOPER_KIND, ni, -1, pid) or struct.unpack_from('<2I', item, 40) != (1, 0):
        raise SystemExit(f'looper_mode: the browser item of model {pid} is not the stock one: {item.hex()}')


def six_item(one, ni, pid):
    """The 6 Switch Looper's item: the 1 Switch Looper's, with its name index, preset ID and text."""
    return one[:4] + struct.pack('<I', ni) + one[8:12] + struct.pack('<H', pid) + SIX_NAME.ljust(26, b'\0') + one[40:]


def add_lists(p):
    """The 6 Switch Looper after the stock items of the two looper lists, which move to the code cave."""
    A = pa.e0_device(p.segs)
    names = strings(p.entry(3).read(0, len(p.entry(3).data)))
    tab1 = p.u32(A.TAB1_BASE_PTRS[0])
    _, rows = pa._decode_thumb_movw(p.read(A.TAB1_CNT_INSN, 4))
    table1 = {struct.unpack_from('<IH', p.read(tab1 + 12 * i, 6)) for i in range(rows)}
    listed = set()
    for idx in range(pa.E0_BLIST_SLOTS):
        items, count = p.u32(A.BLIST_PTR_TAB + 4 * idx), p.u32(A.BLIST_CNT_TAB + 4 * idx)
        listed |= {p.u16(items + ITEM * k + 12) for k in range(count if items else 0)}
    for idx, (stock, pids, one_ni, ni, pid, model) in LISTS.items():
        p.expect(A.BLIST_PTR_TAB + 4 * idx, struct.pack('<I', stock), f'the pointer of browser list {idx}')
        p.expect(A.BLIST_CNT_TAB + 4 * idx, struct.pack('<I', len(pids)), f'the count of browser list {idx}')
        old = p.read(stock, ITEM * len(pids))
        if tuple(struct.unpack_from('<H', old, ITEM * k + 12)[0] for k in range(len(pids))) != pids:
            raise SystemExit(f'looper_mode: browser list {idx} does not hold {pids}')
        check_item(old[:ITEM], one_ni, pids[0])
        if names[ni] != model or (ni, pid) not in table1 or pid in listed:
            raise SystemExit(f'looper_mode: model {pid} ({model}) is not as on stock 3.80.0')
        at = p.add(old + six_item(old[:ITEM], ni, pid))
        p.put(A.BLIST_PTR_TAB + 4 * idx, struct.pack('<I', at), f'the pointer of browser list {idx}')
        p.put(A.BLIST_CNT_TAB + 4 * idx, struct.pack('<I', len(pids) + 1), f'the count of browser list {idx}')


def apply(p):
    if 'long_press' not in p.values:
        raise SystemExit('looper_mode: HX_LOOPER_MODE needs HX_LONG_PRESS')
    tap_led = p.own_entry(TAP_LED, TAP_LED_STOCK, 'the TAP ring\'s set-up')
    beat_on = p.own_entry(BEAT_ON, BEAT_ON_STOCK, 'the beat\'s start')
    m = p.module(MODULE)
    p.own_call(WALK_TEST, SHUFFLING_TEST, 'the stomp walk\'s Shuffling Looper test', m['lm_walk_test'])
    p.chain_ptr(TICK_LIT, TICK, after=m['lm_tick'])
    p.own_call(LED_CALL, LED_LOOPER, 'the LED refresh\'s looper test', m['lm_led_looper'])
    p.own_call(LOAD_CALL, FS_FUNCTIONS, 'the footswitch handler\'s call after a preset load', m['lm_loaded'])
    if 'blocks_off' not in p.values:
        p.own_call(SELECT_SITE, SET_BYPASS, "snapshot select's on/off of a block", m['lm_select'])
    p.chain_entry(LABEL_BUILDER, LABEL_BUILDER_STOCK, after=m['lm_label'])
    p.chain_entry(LED_REFRESH, LED_REFRESH_STOCK, before=m['lm_led_before'], after=m['lm_led_after'])
    if 'bpm' not in p.values:          # bpm's hook on the LED send reads lm_quiet; without bpm this one does
        from features import bpm
        if p.u32(bpm.LED_SEND_LIT) != bpm.LED_SEND_LIT_VALUE:
            raise SystemExit('patch-menu: the LED send does not load its stock literal')
        p.own_entry(bpm.LED_SEND, bpm.LED_SEND_STOCK, 'the LED send', m['lm_ledsend'])
    p.own_call(BEAT_CALL, BEAT_TEST, 'the beat loop\'s test before a turn', m['lm_beat_gate'])
    for hook, handler in ((tap_led, 'lm_tap_led'), (beat_on, 'lm_beat_on')):
        a = pm.Asm(p.next())
        a.movw_movt(12, hook.stock | 1)
        a.bw(m[handler])
        hook.to(p.add(a.bytes()))
    for address, stock, what in STOCK_CHECKS:
        p.expect(address, bytes.fromhex(stock), what)
    add_lists(p)

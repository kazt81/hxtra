"""Long press: holding a stomp footswitch 1..5 (FS1..FS3 outside Preset and Snapshot mode, FS4/FS5 in every mode) for Hold
Time (1 s by default) opens the tuner, presses FS4/FS5, presses a virtual footswitch VFS1..VFS5, runs PresetUp, PresetDn, SnpshtUp,
SnpshtDn, FS Mode> or GlobalEQ itself or moves to the next Stomp bank; a tap still toggles its blocks, on release
(src/m4/long_press.s). VFS1..VFS5 Function give each virtual footswitch a stock footswitch function; as Stomp it toggles the blocks
assigned to MIDI CC 20..24, and GlobalEQ opens Global EQ. A MIDI CC 20..24 message presses VFS1..VFS5 once, whatever its value,
and a CC 82..101 message presses the banks' switch on it. Hold Time sets when every footswitch hold fires, stock ones too; a hold
action that lands blinks the held switch's lit ring twice (src/m4/hold_blink.inc), but FlexBnk>, whose bank badge and labels show
it. Stomp banks B and C come with no setting, in a preset that assigns anything to their CCs: in bank B a tap of FS1..FS5 toggles
FS6..FS10 (MIDI CC 82..86) and a hold set to VFS1..VFS5 toggles VFS6..VFS10 (CC 87..91), and bank C has FS11..FS15 and
VFS11..VFS15 (CC 92..101). FS4/FS5 Function get FlexBnk> after TogglEXP: a press then moves to the next bank as the hold does, in
Stomp and Scroll mode, the only modes where FS4/FS5 hold on FlexBnk>."""
from dataclasses import replace

from features import Extra, Setting, more_snapshots
import patch_menu as pm

FLAG = 'HX_LONG_PRESS'
MENU = 'Footswitches'
XL_ORDER = 100                      # after More Snapshots, whose XL module data it reads
XL_PORTED = True
MODULE = 'src/m4/long_press.s'
XL_MODULE = 'src/m4/long_press_xl.s'
FLEXBNK = b'FlexBnk>'
# Hold values 10..15 run these VFS1..VFS5 Function values without a virtual footswitch.
DIRECT = (b'PresetUp', b'PresetDn', b'SnpshtUp', b'SnpshtDn', b'FS Mode>', b'GlobalEQ')
VALUES = (b'Off', b'Tuner', b'FS4', b'FS5', b'VFS1', b'VFS2', b'VFS3', b'VFS4', b'VFS5', FLEXBNK) + DIRECT
FS1_CODE = 12                       # footswitches 1..5 are key codes 12..16
VIRTUAL_CC = 20                     # VFS1..VFS5 are MIDI CC 20..24 (undefined in the MIDI spec), as Bypass Assign > MIDI In sets them
BANK_CC = 82                        # banks B..C: ten CCs each from here, FS(5b+1)..FS(5b+5) then VFS(5b+1)..VFS(5b+5) for bank b = 1..2
# FS1..FS5 Hold default to VFS1..VFS5 (values 4..8): virtual settings read their default until first set. FlexBnk> (9) came later.
HOLDS = tuple(Setting(f'fs{n}', f'Function\nFS{n} Hold'.encode(), VALUES, default=n + 3) for n in (1, 2, 3, 4, 5))
# FS3..FS5 Function's values with Tuner for TAP/Tunr, as a hold has no use for a tap; from Stomp on, value v is function v + 1 of the
# stock dispatch 0x28dd14a0. Stomp, the default, toggles CC 20..24. GlobalEQ comes last, so stored values keep their meaning.
FUNCTIONS = tuple(Setting(f'fs{n}_function', f'Function\nVFS{n - 5}'.encode(),
                          (b'Tuner', f'Stomp V{n - 5}'.encode(), b'Bank Up', b'Bank Dn', b'PresetUp', b'PresetDn', b'SnpshtUp', b'SnpshtDn',
                           b'FS Mode>', b'<FS Mode', b'AllBypas', b'TogglEXP', b'GlobalEQ'), default=1) for n in (6, 7, 8, 9, 10))
# Every footswitch hold, stock and HXtra's, fires at this time (the key task's compare); last, so the other settings keep their pages.
# from_default: a unit that already stored container 108 reads 1.0 s, the stock time, not 0.4 s.
HOLD_TIME = Setting('hold_time', b'Time\nHold', (b'0.4 s', b'0.5 s', b'0.6 s', b'0.7 s', b'0.8 s', b'0.9 s', b'1.0 s'), default=6,
                    from_default=True)
SETTINGS = HOLDS + FUNCTIONS + (HOLD_TIME,)
# FS4 and FS5 Function (stock IDs 98 and 99, TAP/Tunr .. TogglEXP, 0..11): FlexBnk> after TogglEXP, which keeps the stock value
EXTRAS = tuple(Extra(f'fs{n}_flexbnk', 94 + n, 11, FLEXBNK) for n in (4, 5))
XL_HOLD_VALUES = (b'Off', b'Tuner', b'FS9', b'FS10', b'FS11', b'FS12', b'FS13', b'FS4', b'FS5')
XL_FUNCTION_VALUES = (b'Tuner', b'Stomp', b'SnpshtUp', b'SnpshtDn', b'GlobalEQ', b'PresetUp', b'PresetDn', b'Bank Up',
                      b'Bank Dn', b'AllBypas', b'TogglEXP', b'FS Mode>', b'<FS Mode')
XL_HOLDS = tuple(replace(setting, values=XL_HOLD_VALUES, default=0) for setting in HOLDS) + tuple(
    Setting(f'fs{n}_hold', f'Function\nFS{n} Hold'.encode(), XL_HOLD_VALUES, default=0) for n in (6, 7, 8))
XL_FUNCTIONS = tuple(replace(setting, label=f'Function\nFS{n}'.encode(), values=XL_FUNCTION_VALUES)
                     for n, setting in zip((9, 10, 11, 12, 13), FUNCTIONS))
XL_SETTINGS = XL_HOLDS + XL_FUNCTIONS + (HOLD_TIME,)

# The footswitch event handler (event, object): owned, as a held-back press means not running it for that event.
HANDLER, HANDLER_STOCK = 0x28dd1978, bytes.fromhex('2de9 f043')    # push.w {r4-r9,lr}
# Bypass Assign > MIDI In: the first step up from Off is CC 4 (movs r2,#4); it lands on VFS1's CC instead, and CC 4..19 stay below it.
MIDI_IN_FIRST, MIDI_IN_FIRST_STOCK = 0x28dbc2b4, bytes.fromhex('0422')
# A CC shows as "CC" then the digits itoa writes; after it, CC 20..24 read VFS1..VFS5. Bypass Assign's redraw and knob refresh, and
# Controller Assign's CC# (a parameter on CC 20 follows VFS1 too). The Command Center's CCs are ones it sends, so they keep their numbers.
ITOA, CC_TEXT_CALLS = 0x28daaf6c, (0x28dbb6b2, 0x28dbbcd6, 0x28d8ff4c)
# A virtual footswitch's function runs in the stock dispatch's own code (src/m4/long_press.s enters it at these addresses), so the
# hooks other features put in it hold: its switch on the function byte, and TogglEXP's body past its press check.
SWITCH, SWITCH_STOCK = 0x28dd14d2, bytes.fromhex('00eb4400 6500 0379 013b 0d2b f4d8 dfe8 13f0 b000 2e00 bb00 3b00 6500 7c00 9300 ed00 0701 2201 3101 4201')
TOGGLE_EXP, TOGGLE_EXP_STOCK = 0x28dd17fc, bytes.fromhex('c5f7 4cf8 0228 40d0')
# The MIDI receive 0x28d9b89c drives CC 4..31's assignments by the value / 127.0 here; lp_midi_cc counts CC 20..24 as presses of
# VFS1..VFS5 for the UI task, as CC 49..53 are counted for FS1..FS5, and drives them only when their function is not Stomp or TogglEXP.
MIDI_DRIVE_CALL, CONTROL = 0x28d9b91a, 0x28dde408
# Bypass Assign's redraw and knob refresh label the MIDI In knob "MIDI In" just after its text; on the virtual footswitches it reads FootswIn.
LABEL = 0x28dc63d0
LABEL_CALLS = ((0x28dbb6c2, 'lp_label_redraw'), (0x28dbbce6, 'lp_label_refresh'))
# The footswitch dispatch's read of the functions, its r4 footswitch k and r6 the handler's object: FS4/FS5 on FlexBnk> act there
FUNCTIONS_CALL, FS_STATE = 0x28dd14ce, 0x28d9607c
# Stomp banks. The footswitch dispatch's Stomp case ends in a tail call (b.w) of the stock toggle (object, k), for a press and for a
# momentary release; nothing else calls the toggle. MIDI CC 71 tests for an open tuner with its value in r4, before it ignores 6 and up.
STOMP_TAIL, STOMP_TOGGLE = 0x28dd1556, 0x28dd10c0
CC71_VIEW_CALL, VIEW_IS = 0x28d9b1dc, 0x28d96134
# The preset parser, before which a load goes back to bank A (More Snapshots chains it too), and the footswitch tick (fspv-tick, in the
# key task), as registered, after which a bank change refreshes the rings and lays the Home labels out
PARSE, PARSE_STOCK = 0x28de42c4, bytes.fromhex('2de9 f04f')     # push.w {r4-r11,lr}
TICK_LIT, TICK = 0x28dd2944, 0x28dd1015
# Snapshot select, after which a bank's parameters take their lit from the new record (src/m4/long_press.s slot_lit)
SELECT_STOCK = bytes.fromhex('2de9 f04f')       # push.w {r4-r11,lr}
BANK_KEY = 0x67                     # the bank a preset was saved in, in its file, through tools/patch_menu.py's preset keys (none in A)
# In a later bank FS1..FS3's labels and rings show the bank's assignments: the Home label builder 0x28dc7e80's Stomp case and the
# ring refresh 0x28dd0b3c's read footswitch k's first node, and the ring's looper test, each (lists, k); a synthetic node in a later
# bank, and 0 for the looper test after it
FIRST_NODE, LOOPER_FIRST = 0x28dd71e4, 0x28dd7270
# A lone touch's release in the footswitch handler reads footswitch k's first node and selects its block (Stomp Select): in bank B
# and on, the block its label shows
TOUCH_SELECT = 0x28dd210c
# The top view's paint (preset number, name, snapshot icon), as registered: after it, the bank badge beside the preset number
TOP_PAINT_LIT, TOP_PAINT = 0x28d96d90, 0x28dca359
# A customised switch (Customize, Command Center or Bypass Assign) keeps its colour in every bank; its label only in bank A, as a later
# bank's switch shows its own assignment's name. The ring's colour for it takes footswitch k's own first node's lit (0x28dd8216), so in
# a later bank it takes the synthetic node's instead.
CUSTOM_RING, CUSTOM_LABEL = 0x28dd81ec, 0x28dd7fc0
DISPLAY_CALLS = ((0x28dc802e, FIRST_NODE, 'lp_label_node', "the Home label builder's read of a footswitch's first node"),
                 (0x28dc80be, CUSTOM_LABEL, 'lp_label_custom', "the Home label builder's custom label flag"),
                 (0x28dd0c70, FIRST_NODE, 'lp_led_node', "the ring refresh's read of a footswitch's first node"),
                 (0x28dd0ca0, LOOPER_FIRST, 'lp_led_looper', "the ring refresh's looper test"),
                 (0x28dd0d80, CUSTOM_RING, 'lp_led_custom', "the ring refresh's colour of a customised switch"))
# The key task's hold compare (add r0,r7; cmp r0,r8 with r8 0xf423f, 1 s): a bl to lp_hold_cmp, so footswitch codes 12..16 use Hold Time.
HOLD_CMP, HOLD_CMP_STOCK, HOLD_LIMIT = 0x28db8c66, bytes.fromhex('38444045'), 0x28db8ed0

XL_HANDLER, XL_HANDLER_STOCK = 0x28dd9c08, bytes.fromhex('2de9f043')
# The blink after a hold action ends in an after handler on the post of every UI event, which the 100 Hz ticks pass through too.
POST, POST_STOCK = 0x28db8830, bytes.fromhex('f8b5 0446')     # push {r3-r7,lr}; mov r4,r0, as footswitch_view chains it
BLINK_CHECKS = (
    (0x28db8e74, '04a8 0323 adf81030 fff73efd 42f21070 6bf0e8fe', "the key loop's class-3 tick, then its 10 ms sleep: 100 Hz"),
    (0x28db8138, '0228 00d9 7047 2de9f047', 'the ring period setter'),
    (0x28db81e8, '08361f28 f8351f28', "the ring period setter's half-period and mode stores"),
    (0x28db8260, '0228 16d8 0329', 'the ring mode setter'),
    (0x28db82e4, 'f8351f28', "the ring mode setter's mode store"),
    (0x28db7f2c, 'baf1020f 0bd0', "the LED task's toggle of a blinking ring"),
    (0x28da6458, '0120 fdf7a7b9', 'the µs clock'),
)
# The XL key task's hold compare, the same instructions as the HX Stomp's; its footswitches are codes 17..26.
XL_HOLD_CMP, XL_HOLD_LIMIT, XL_FS1_CODE = 0x28dbbd8e, 0x28dbbff8, 17
XL_LISTENER = 0x28ddb358
XL_MIDI_IN_FIRST, XL_MIDI_IN_STOCK = 0x28dbf358, bytes.fromhex('042225f0c5fe')
XL_ASSIGNMENT_CALLS = (
    (0x28dbe73e, 0x28dadf08, 'the XL Bypass Assign CC label'),
    (0x28dbed7a, 0x28dadf08, 'the XL Bypass Assign CC refresh label'),
    (0x28d926fc, 0x28dadf08, 'the XL Controller Assign CC label'),
    (0x28dbe74e, 0x28dc9510, 'the XL Bypass Assign redraw label'),
    (0x28dbed8a, 0x28dc9510, 'the XL Bypass Assign refresh label'),
)
XL_STOCK_CHECKS = (
    (0x28dd3fbe, '0520c4f794ff072002b0bde81040c4f7bebf'),
    (0x28dd54ca, '0820c3f70efdbde808400020c3f739bd'),
    (0x28dd96e6, '1cf0cdfd0499013100208029'),
    (0x28dd98f4, '1cf0c6fc049b013b'),
    (0x28dd9620, '96f84d10012914d0'),
    (0x28dd9686, '96f84d30012b00f0e181'),
    (0x28dd970c, 'bff7e4fe00287ff40caf0120'),
    (0x28dd9a14, 'bff778fd02283ad00220'),
    (0x28dd9ab8, '802be428902be428'),
    (0x28dd9300, '10b580f84d10'),
    (0x28dd99ac, '062302aa15214cf0b5f9'),
)


def hold_time_inc(first_code, codes):
    return f'.equ HOLD_FIRST_CODE, {first_code}\n.equ HOLD_CODES, {codes}\n'


def long_press_inc(snap_banks=False):
    """long_press.inc: DIRECT_FIRST and DIRECT_FUNCTIONS for Hold values 10..15, and Hold Time's footswitch codes; SNAP_BANKS 1
    when More snapshots is in the build, so FlexBnk> also steps its snapshot banks."""
    functions = ', '.join(str(FUNCTIONS[0].values.index(v)) for v in DIRECT)
    return (f'.equ DIRECT_FIRST, {VALUES.index(DIRECT[0])}\n.macro DIRECT_FUNCTIONS\n    .byte {functions}\n.endm\n'
            f'.equ SNAP_BANKS, {int(bool(snap_banks))}\n.equ CC_HANDLER, {CC_HANDLER | 1:#x}\n.equ SNAP_CC, {SNAP_CC}\n'
            f'.equ SNAP_NEXT, {SNAP_NEXT}\n'
            + hold_time_inc(FS1_CODE, 5))


def apply_hold_time(p, m, cmp_site=HOLD_CMP, limit=HOLD_LIMIT):
    p.expect(cmp_site, HOLD_CMP_STOCK, 'the key task\'s hold compare')
    p.expect(limit, (0xf423f).to_bytes(4, 'little'), 'the key task\'s 1 s hold limit')
    p.put(cmp_site, pm.bl(cmp_site, m['lp_hold_cmp']), 'the key task\'s hold compare')


def xl_long_press_inc(snapshot_cc69=0):
    return f'.equ XL_SNAP_CC69, {(snapshot_cc69 | 1) if snapshot_cc69 else 0:#x}\n' + hold_time_inc(XL_FS1_CODE, 10)


def apply_xl(p):
    snapshot = p.modules.get(more_snapshots.XL_MODULE)
    snapshot_cc69 = snapshot['snaps_xl_action'] if snapshot else 0
    module = p.module(XL_MODULE, inc={
        'long_press_xl.inc': xl_long_press_inc(snapshot_cc69)})
    for address, stock in XL_STOCK_CHECKS:
        p.expect(address, bytes.fromhex(stock), 'an XL footswitch function')
    p.expect(XL_LISTENER, (XL_HANDLER | 1).to_bytes(4, 'little'), 'the XL footswitch event listener')
    p.own_entry(XL_HANDLER, XL_HANDLER_STOCK, 'the XL footswitch event handler', module['xl_hold_event'])
    p.expect(XL_MIDI_IN_FIRST, XL_MIDI_IN_STOCK, 'the XL MIDI In knob first CC')
    p.put(XL_MIDI_IN_FIRST, bytes.fromhex('1422'), 'the XL virtual footswitch CC range')
    for site, stock, what in XL_ASSIGNMENT_CALLS:
        symbol = 'vfs_cc_text' if stock == 0x28dadf08 else 'vfs_label_redraw'
        if site == 0x28dbed8a:
            symbol = 'vfs_label_refresh'
        p.own_call(site, stock, what, module[symbol])
    apply_hold_time(p, module, XL_HOLD_CMP, XL_HOLD_LIMIT)


# The stock MIDI CC handler (r0 the CC, r1 the value): in Snapshot mode, FS4/FS5 Hold = FlexBnk> and CC 71's 11 call it with CC 69's
# SNAP_NEXT, which More snapshots takes as "the footswitches to the next bank in use"; the stock CC 69 ignores the value.
CC_HANDLER, SNAP_CC, SNAP_NEXT = 0x28d9b120, 69, 14


def apply(p):
    if getattr(p, 'layout', pm.STOMP_MENU).base == pm.XL_MENU.base:
        return apply_xl(p)
    hook = p.own_entry(HANDLER, HANDLER_STOCK, 'the footswitch event handler')
    m = p.module(MODULE, inc={'long_press.inc': long_press_inc('more_snapshots' in p.values)})
    p.expect(SWITCH, SWITCH_STOCK, 'the footswitch dispatch\'s switch on the function')
    p.expect(TOGGLE_EXP, TOGGLE_EXP_STOCK, 'the footswitch dispatch\'s TogglEXP')
    p.expect(MIDI_IN_FIRST, MIDI_IN_FIRST_STOCK, 'the MIDI In knob\'s first CC')
    p.put(MIDI_IN_FIRST, bytes([VIRTUAL_CC, 0x22]), 'the MIDI In knob\'s first CC')
    for site in CC_TEXT_CALLS:
        p.chain_bl(site, ITOA, after=m['lp_cc_text'])
    for site, handler in LABEL_CALLS:
        p.own_call(site, LABEL, 'the MIDI In knob\'s label', m[handler])
    p.own_call(STOMP_TAIL, STOMP_TOGGLE, "the footswitch dispatch's Stomp tail call of the toggle", m['lp_stomp'])
    p.own_call(FUNCTIONS_CALL, FS_STATE, "the footswitch dispatch's read of the functions", m['lp_functions'])
    p.own_call(CC71_VIEW_CALL, VIEW_IS, "MIDI CC 71's test for an open tuner", m['lp_cc71'])
    p.chain_entry(PARSE, PARSE_STOCK, before=m['lp_loaded'], after=m['lp_parsed'])
    p.chain_entry(more_snapshots.SELECT, SELECT_STOCK, after=m['lp_snap_selected'])
    p.preset_key(BANK_KEY, m['lp_key_write'], m['lp_key_found'])
    p.chain_ptr(TICK_LIT, TICK, after=m['lp_tick'])
    for site, stock, handler, what in DISPLAY_CALLS:
        p.own_call(site, stock, what, m[handler])
    p.own_call(TOUCH_SELECT, FIRST_NODE, "a touch's select of footswitch k's first block", m['lp_touch_node'])
    p.chain_ptr(TOP_PAINT_LIT, TOP_PAINT, after=m['lp_top_paint'])
    apply_hold_time(p, m)
    for site, stock, what in BLINK_CHECKS:
        p.expect(site, bytes.fromhex(stock), what)
    p.chain_entry(POST, POST_STOCK, after=m['lp_blink_post'])
    p.own_call(MIDI_DRIVE_CALL, CONTROL, 'the MIDI receive\'s drive of a CC\'s assignments', m['lp_midi_cc'])
    a = pm.Asm(p.next())
    a.movw_movt(2, hook.stock | 1)
    a.bw(m['lp_event'])
    hook.to(p.add(a.bytes()))

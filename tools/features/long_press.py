"""Long press: holding a stomp footswitch 1..5 (FS1..FS3 outside Preset and Snapshot mode, FS4/FS5 in every mode) for Hold
Time (1 s by default) opens the tuner, presses FS4/FS5, presses a virtual footswitch FS6..FS10 or runs PresetUp, PresetDn,
SnpshtUp, SnpshtDn, FS Mode> or GlobalEQ itself; a tap still toggles its blocks, on release (src/m4/long_press.s). FS6..FS10
Function give each virtual footswitch a stock footswitch function; as Stomp it toggles the blocks assigned to MIDI CC 20..24,
and GlobalEQ opens Global EQ. A MIDI CC 20..24 message presses FS6..FS10 once, whatever its value. Hold Time sets when every
footswitch hold fires, stock ones too; a hold action that lands blinks the held switch's lit ring twice (src/m4/hold_blink.inc)."""
from dataclasses import replace

from features import Setting, more_snapshots
import patch_menu as pm

FLAG = 'HX_LONG_PRESS'
MENU = 'Footswitches'
XL_ORDER = 100                      # after More Snapshots, whose XL module data it reads
XL_PORTED = True
MODULE = 'src/m4/long_press.s'
XL_MODULE = 'src/m4/long_press_xl.s'
# Hold values 10..15 run these FS6..FS10 Function values without a virtual footswitch. 9 stays unused: a unit may hold it from a
# build with Stomp banks, where it is FlexBnk>.
DIRECT = (b'PresetUp', b'PresetDn', b'SnpshtUp', b'SnpshtDn', b'FS Mode>', b'GlobalEQ')
VALUES = (b'Off', b'Tuner', b'FS4', b'FS5', b'FS6', b'FS7', b'FS8', b'FS9', b'FS10', None) + DIRECT
FS1_CODE = 12                       # footswitches 1..5 are key codes 12..16
VIRTUAL_CC = 20                     # FS6..FS10 are MIDI CC 20..24 (undefined in the MIDI spec), as Bypass Assign > MIDI In sets them
# FS1..FS5 Hold default to FS6..FS10 (values 4..8): virtual settings read their default until first set.
HOLDS = tuple(Setting(f'fs{n}', f'Function\nFS{n} Hold'.encode(), VALUES, default=n + 3) for n in (1, 2, 3, 4, 5))
# FS3..FS5 Function's values with Tuner for TAP/Tunr, as a hold has no use for a tap; from Stomp on, value v is function v + 1 of the
# stock dispatch 0x28dd14a0. Stomp, the default, toggles CC 20..24. GlobalEQ comes last, so stored values keep their meaning.
FUNCTIONS = tuple(Setting(f'fs{n}_function', f'Function\nFS{n}'.encode(),
                          (b'Tuner', f'Stomp {n}'.encode(), b'Bank Up', b'Bank Dn', b'PresetUp', b'PresetDn', b'SnpshtUp', b'SnpshtDn',
                           b'FS Mode>', b'<FS Mode', b'AllBypas', b'TogglEXP', b'GlobalEQ'), default=1) for n in (6, 7, 8, 9, 10))
# Every footswitch hold, stock and HXtra's, fires at this time (the key task's compare); last, so the other settings keep their pages.
# from_default: a unit that already stored container 108 reads 1.0 s, the stock time, not 0.4 s.
HOLD_TIME = Setting('hold_time', b'Time\nHold', (b'0.4 s', b'0.5 s', b'0.6 s', b'0.7 s', b'0.8 s', b'0.9 s', b'1.0 s'), default=6,
                    from_default=True)
SETTINGS = HOLDS + FUNCTIONS + (HOLD_TIME,)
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
# Bypass Assign > MIDI In: the first step up from Off is CC 4 (movs r2,#4); it lands on FS6's CC instead, and CC 4..19 stay below it.
MIDI_IN_FIRST, MIDI_IN_FIRST_STOCK = 0x28dbc2b4, bytes.fromhex('0422')
# A CC shows as "CC" then the digits itoa writes; after it, CC 20..24 read FS6..FS10. Bypass Assign's redraw and knob refresh, and
# Controller Assign's CC# (a parameter on CC 20 follows FS6 too). The Command Center's CCs are ones it sends, so they keep their numbers.
ITOA, CC_TEXT_CALLS = 0x28daaf6c, (0x28dbb6b2, 0x28dbbcd6, 0x28d8ff4c)
# A virtual footswitch's function runs in the stock dispatch's own code (src/m4/long_press.s enters it at these addresses), so the
# hooks other features put in it hold: its switch on the function byte, and TogglEXP's body past its press check.
SWITCH, SWITCH_STOCK = 0x28dd14d2, bytes.fromhex('00eb4400 6500 0379 013b 0d2b f4d8 dfe8 13f0 b000 2e00 bb00 3b00 6500 7c00 9300 ed00 0701 2201 3101 4201')
TOGGLE_EXP, TOGGLE_EXP_STOCK = 0x28dd17fc, bytes.fromhex('c5f7 4cf8 0228 40d0')
# The MIDI receive 0x28d9b89c drives CC 4..31's assignments by the value / 127.0 here; lp_midi_cc counts CC 20..24 as presses of
# FS6..FS10 for the UI task, as CC 49..53 are counted for FS1..FS5, and drives them only when their function is not Stomp or TogglEXP.
MIDI_DRIVE_CALL, CONTROL = 0x28d9b91a, 0x28dde408
# Bypass Assign's redraw and knob refresh label the MIDI In knob "MIDI In" just after its text; on FS6..FS10 the label reads FootswIn.
LABEL = 0x28dc63d0
LABEL_CALLS = ((0x28dbb6c2, 'lp_label_redraw'), (0x28dbbce6, 'lp_label_refresh'))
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
# The Command Center getters command_keeps_stock calls: the object, a slot's type at cc + 0x74 + slot, parameter p at
# cc + 0x84 + 7 * slot + p.
XL_COMMAND_CENTER, XL_COMMAND_TYPE, XL_COMMAND_PARAM = 0x28d98c24, 0x28dec634, 0x28dec71c
XL_COMMAND_CHECKS = (
    (XL_COMMAND_CENTER, '0048 7047 40531228', 'the XL Command Center getter'),
    (XL_COMMAND_TYPE, '0144 91f87400 7047', 'the XL Command Center type getter'),
    (XL_COMMAND_PARAM, 'c1ebc101 0844 1044 90f88400 7047', 'the XL Command Center parameter getter'),
)


def hold_time_inc(first_code, codes):
    return f'.equ HOLD_FIRST_CODE, {first_code}\n.equ HOLD_CODES, {codes}\n'


def long_press_inc(layout=pm.STOMP_MENU):
    first = 9 if layout.base == pm.XL_MENU.base else 6
    functions = ', '.join(str(FUNCTIONS[0].values.index(v)) for v in DIRECT)
    return (f'.equ VIRTUAL_FIRST, {first}\n.equ DIRECT_FIRST, {VALUES.index(DIRECT[0])}\n'
            f'.macro DIRECT_FUNCTIONS\n    .byte {functions}\n.endm\n' + hold_time_inc(FS1_CODE, 5))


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
    for address, stock, what in XL_COMMAND_CHECKS:
        p.expect(address, bytes.fromhex(stock), what)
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


def apply(p):
    if getattr(p, 'layout', pm.STOMP_MENU).base == pm.XL_MENU.base:
        return apply_xl(p)
    hook = p.own_entry(HANDLER, HANDLER_STOCK, 'the footswitch event handler')
    m = p.module(MODULE, inc={'long_press.inc': long_press_inc(getattr(p, 'layout', pm.STOMP_MENU))})
    p.expect(SWITCH, SWITCH_STOCK, 'the footswitch dispatch\'s switch on the function')
    p.expect(TOGGLE_EXP, TOGGLE_EXP_STOCK, 'the footswitch dispatch\'s TogglEXP')
    p.expect(MIDI_IN_FIRST, MIDI_IN_FIRST_STOCK, 'the MIDI In knob\'s first CC')
    p.put(MIDI_IN_FIRST, bytes([VIRTUAL_CC, 0x22]), 'the MIDI In knob\'s first CC')
    for site in CC_TEXT_CALLS:
        p.chain_bl(site, ITOA, after=m['lp_cc_text'])
    for site, handler in LABEL_CALLS:
        p.own_call(site, LABEL, 'the MIDI In knob\'s label', m[handler])
    apply_hold_time(p, m)
    for site, stock, what in BLINK_CHECKS:
        p.expect(site, bytes.fromhex(stock), what)
    p.chain_entry(POST, POST_STOCK, after=m['lp_blink_post'])
    p.own_call(MIDI_DRIVE_CALL, CONTROL, 'the MIDI receive\'s drive of a CC\'s assignments', m['lp_midi_cc'])
    a = pm.Asm(p.next())
    a.movw_movt(2, hook.stock | 1)
    a.bw(m['lp_event'])
    hook.to(p.add(a.bytes()))

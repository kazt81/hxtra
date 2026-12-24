"""Blocks off: the blocks that make a sound of their own, the Metronome (tools/patch_click.py) and Hold Sustain
(tools/patch_hold_sustain.py), load off and are left alone by snapshots (src/m4/blocks_off.s). On with either block's switch, for
the blocks built in: their preset model IDs go to the module as blocks_off.inc.

A preset saved with one of them on comes up with it off and its footswitch unlit, as a press that turned it off would leave them:
the Metronome would otherwise click from the moment the preset loads, and Hold Sustain grab before it has any input. Each
footswitch node keeps its light with its own block, as the stock press does, so a footswitch that also turns other blocks on or
switches a parameter comes up with them out of step with it. Snapshot select leaves the block's on/off as it is, whatever the
slot's Snapshot Bypass flag says, and the block's menu (ACTION, page 2) has no Snapshot Bypass on Knob 3, as the Output block's
has none. Each block's own code makes it start off when added (tools/features/metronome.py, tools/patch_hold_sustain.py).

On the HX Stomp XL the Metronome follows the same rules."""
from features import hold_sustain
import patch_menu as pm

FLAG = ('HX_CLICK', 'HX_HOLD_SUSTAIN')
MODULE = 'src/m4/blocks_off.s'
XL_PORTED = True
PRESET_IDS = {'HX_CLICK': 181,                              # tools/patch_click.py PRESET_ID
              'HX_HOLD_SUSTAIN': hold_sustain.PRESET_ID}    # never 380, the MIDI block's

APPLY_SITE, APPLY_RECORD = 0x28e0e7d4, 0x28e0cc80   # a preset load applying each block record (0x28e0e5d0)
FS_ADD_SITE, LIST_ADD = 0x28dddb18, 0x28db9cc4      # its footswitch section putting each node it loaded in its list (0x28ddd720)
SELECT_SITE, SET_BYPASS = 0x28de30ac, 0x28e0f884    # snapshot select (0x28de2f90) setting a block's on/off to its record's
# the block menu's Snapshot Bypass (ACTION, page 2, Knob 3), hidden for the Output block: its paint (0x28dbf0a0) and its turn
# (0x28dbfee8) each ask IS_OUTPUT at one call of their own
HIDE_SITES, IS_OUTPUT = (0x28dbf3c2, 0x28dc0178), 0x28e0f9bc
XL_APPLY_SITE, XL_APPLY_RECORD = 0x28e14bfc, 0x28e130a8
XL_FS_ADD_SITE, XL_LIST_ADD = 0x28de37de, 0x28dbce44
XL_SELECT_SITE, XL_SET_BYPASS = 0x28de8ee8, 0x28e15cac
XL_HIDE_SITES, XL_IS_OUTPUT = (0x28dc24b2, 0x28dc3268), 0x28e15de4
STOMP_ADDRESSES = {'GRAPH': 0x28d92a98, 'MEMSET': 0x28e24b78, 'BLOCK_INFO': 0x28e0fe94,
                   'BYPASSED': 0x28e04514, 'COLOUR': 0x28e0f0ec, 'RGB': 0x28db7e1c,
                   'SET_BYPASS': SET_BYPASS, 'IS_OUTPUT': IS_OUTPUT}
XL_ADDRESSES = {'GRAPH': 0x28d95248, 'MEMSET': 0x28e2afb8, 'BLOCK_INFO': 0x28e162bc,
                'BYPASSED': 0x28e0a824, 'COLOUR': 0x28e15514, 'RGB': 0x28dbaf14,
                'SET_BYPASS': XL_SET_BYPASS, 'IS_OUTPUT': XL_IS_OUTPUT}


def inc(ids):
    """blocks_off.inc: BLOCKS_OFF_COUNT and the macro BLOCKS_OFF_IDS, the preset model IDs ids as words."""
    if not ids:
        raise SystemExit('blocks_off: no block to keep off')
    return f'.equ BLOCKS_OFF_COUNT, {len(ids)}\n.macro BLOCKS_OFF_IDS\n    .word {", ".join(map(str, ids))}\n.endm\n'


def addresses_inc(addresses):
    return ''.join(f'.equ {name}, {address | 1:#x}\n' for name, address in addresses.items())


def apply(p):
    xl = getattr(p, 'layout', pm.STOMP_MENU).base == pm.XL_MENU.base
    if xl and not p.input('HX_CLICK'):
        return
    addresses = XL_ADDRESSES if xl else STOMP_ADDRESSES
    ids = [pid for flag, pid in PRESET_IDS.items() if p.input(flag) and (not xl or flag == 'HX_CLICK')]
    m = p.module(MODULE, inc={'blocks_off.inc': inc(ids), 'blocks_off_addresses.inc': addresses_inc(addresses)})
    apply_site, apply_record = (XL_APPLY_SITE, XL_APPLY_RECORD) if xl else (APPLY_SITE, APPLY_RECORD)
    fs_site, list_add = (XL_FS_ADD_SITE, XL_LIST_ADD) if xl else (FS_ADD_SITE, LIST_ADD)
    select_site, set_bypass = (XL_SELECT_SITE, XL_SET_BYPASS) if xl else (SELECT_SITE, SET_BYPASS)
    hide_sites, is_output = (XL_HIDE_SITES, XL_IS_OUTPUT) if xl else (HIDE_SITES, IS_OUTPUT)
    p.chain_bl(apply_site, apply_record, before=m['blocks_off_rec_off'])
    p.chain_bl(fs_site, list_add, before=m['blocks_off_fs_unlit'])
    p.own_call(select_site, set_bypass, "snapshot select's on/off of a block", m['blocks_off_select'])
    for site in hide_sites:
        p.own_call(site, is_output, f"the Snapshot Bypass item's Output test at {site:#x}", m['blocks_off_hidden'])

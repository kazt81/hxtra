"""Blocks off: the blocks that make a sound of their own, the Metronome (tools/patch_click.py) and Hold Sustain
(tools/patch_hold_sustain.py), load off and are left alone by snapshots (src/m4/blocks_off.s). On with either block's switch, for
the blocks built in: their preset model IDs go to the module as blocks_off.inc.

A preset saved with one of them on comes up with it off and its footswitch unlit, as a press that turned it off would leave them:
the Metronome would otherwise click from the moment the preset loads, and Hold Sustain grab before it has any input. Each
footswitch node keeps its light with its own block, as the stock press does, so a footswitch that also turns other blocks on or
switches a parameter comes up with them out of step with it. Snapshot select leaves the block's on/off as it is, whatever the
slot's Snapshot Bypass flag says, and the block's menu (ACTION, page 2) has no Snapshot Bypass on Knob 3, as the Output block's
has none. Each block's own code makes it start off when added (tools/features/metronome.py, tools/patch_hold_sustain.py).

HX Stomp only: an HX Stomp XL build leaves it out (STOMP_ONLY), and its Metronome starts on and follows snapshots."""
from features import hold_sustain, looper_mode

FLAG = ('HX_CLICK', 'HX_HOLD_SUSTAIN')
MODULE = 'src/m4/blocks_off.s'
STOMP_ONLY = True                   # left out of HX Stomp XL builds: its hook sites are the HX Stomp's alone
PRESET_IDS = {'HX_CLICK': 181,                              # tools/patch_click.py PRESET_ID
              'HX_HOLD_SUSTAIN': hold_sustain.PRESET_ID}    # never 380, the MIDI block's

APPLY_SITE, APPLY_RECORD = 0x28e0e7d4, 0x28e0cc80   # a preset load applying each block record (0x28e0e5d0)
FS_ADD_SITE, LIST_ADD = 0x28dddb18, 0x28db9cc4      # its footswitch section putting each node it loaded in its list (0x28ddd720)
SELECT_SITE, SET_BYPASS = 0x28de30ac, 0x28e0f884    # snapshot select (0x28de2f90) setting a block's on/off to its record's
# the block menu's Snapshot Bypass (ACTION, page 2, Knob 3), hidden for the Output block: its paint (0x28dbf0a0) and its turn
# (0x28dbfee8) each ask IS_OUTPUT at one call of their own
HIDE_SITES, IS_OUTPUT = (0x28dbf3c2, 0x28dc0178), 0x28e0f9bc


def inc(ids, skips=0):
    """blocks_off.inc: BLOCKS_OFF_COUNT and the macro BLOCKS_OFF_IDS, the preset model IDs ids as words, and LM_SELECT_SKIPS, the
    looper mode's lm_select_skips (skips), or 0 in a build without it."""
    if not ids:
        raise SystemExit('blocks_off: no block to keep off')
    return (f'.equ BLOCKS_OFF_COUNT, {len(ids)}\n.macro BLOCKS_OFF_IDS\n    .word {", ".join(map(str, ids))}\n.endm\n'
            f'.equ LM_SELECT_SKIPS, {(skips | 1) if skips else 0:#x}\n')


def apply(p):
    looper = p.modules.get(looper_mode.MODULE)     # with the looper mode no select sets a 6 Switch Looper
    m = p.module(MODULE, inc={'blocks_off.inc': inc([pid for flag, pid in PRESET_IDS.items() if p.input(flag)],
                                                    looper['lm_select_skips'] if looper else 0)})
    p.chain_bl(APPLY_SITE, APPLY_RECORD, before=m['blocks_off_rec_off'])
    p.chain_bl(FS_ADD_SITE, LIST_ADD, before=m['blocks_off_fs_unlit'])
    p.own_call(SELECT_SITE, SET_BYPASS, "snapshot select's on/off of a block", m['blocks_off_select'])
    for site in HIDE_SITES:
        p.own_call(site, IS_OUTPUT, f"the Snapshot Bypass item's Output test at {site:#x}", m['blocks_off_hidden'])

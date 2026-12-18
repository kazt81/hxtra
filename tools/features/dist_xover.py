"""Distortion Mix: Frequency, Mode and Mix on the mono distortions, core and legacy (tools/patch_dist.py, after every step that
adds a model and before the GR knobs; docs/research/features/distortion-mix.md, docs/research/sharc/cores/teemah.md). The drive
hears the input above Frequency; Mix fades from the clean input (0 %) to the stock block (100 %), full range (Mode Full) or
below Frequency (Mode Xover); the defaults (Frequency Off, Mix 100 %) sound as the stock block. Obsidian 7000 and Minotaur,
which mix clean paths of their own, get Frequency and Mode only; Kinky Boost, Vital Boost, Regal Bass DI and the stereo
distortions stay stock (patch_dist.SKIP); Xenomorph Fuzz only without NAM A2 Lite (HX_NAM_SLOTS=0), which takes its place
otherwise. Each changed model's DSP cost rises by patch_dist.COST.

Global Settings > Distortion > Auto-Gain, Off (the default) or On: On lowers the drive of the models with a measured gain step
(patch_dist.MIX_DELTAS) by as much as it adds, so Mix keeps an even loudness; Off leaves the stock level. src/m4/dist_xover.s
sends it inside USB Input Trim as the code word trim + 1000 * (40 + on), then the plain trim, after each send of path A's
destination and at once when the setting turns; tools/patch_autogain.py's src/sharc/dist_xover.asm takes the word, posts the
setting on patch_dist.AG_KEY to every auto mixer, and hands every other word on unchanged. A box among the page's DSP features
(WEB 'dsp': the DSP code takes Block 3 room, tools/block3.py) and HX_DIST_XOVER for build.py. Label Color reads HX_DIST_XOVER for
the distortions' stock knob counts."""
from features import Setting

FLAG = 'HX_DIST_XOVER'
WEB = 'dsp'
TITLE = 'Distortion'
SETTINGS = (     # a label's last line shows on top
    Setting('auto_gain', b'Dist Mix\nAuto-Gain', (b'Off', b'On')),
)

SEND_FN = 0x28df5760                # (ctx, app, path, value): a path's destination to the DSP (USB Monitor owns its start)
REBUILD_SEND_A = 0x28dffcc4         # an app's rebuild: bl SEND_FN for path A (path B's follows at 0x28dffcee)
ROUTE = 0x28e002a8                  # (ctx, path, dsp, value): a path's destination of app dsp, checked, then on to SEND_FN
ROUTE_STOCK = bytes.fromhex('41f6ff4c')             # movw r12, #0x1cff
CHANGED = 0x28dceb30                # (view, ID): the Global Settings slot repaint after a change, stock or virtual
CHANGED_STOCK = bytes.fromhex('70b5 1029')          # push {r4-r6, lr}; cmp r1, #0x10
PAGE = 0x28dce854                   # (view): the Global Settings page repaint, as after a click's reset
PAGE_STOCK = bytes.fromhex('2de9 f047')             # push.w {r4-r10, lr}


def apply(p):
    m = p.module('src/m4/dist_xover.s')
    p.chain_bl(REBUILD_SEND_A, SEND_FN, after=m['ag_sent'])
    p.chain_entry(ROUTE, ROUTE_STOCK, after=m['ag_routed'])
    p.chain_entry(CHANGED, CHANGED_STOCK, after=m['ag_changed'])
    p.chain_entry(PAGE, PAGE_STOCK, after=m['ag_page'])

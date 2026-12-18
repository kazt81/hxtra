"""Lit cycling snapshots (issue #341): a Stomp-mode footswitch whose Command Center Snapshot command calls the snapshot that is
playing shows that snapshot on its LED and box, lit in its colour, as a snapshot switch does. A switch whose Snapshot value differs
per snapshot (FS1 calling 2 in snapshot 1, 3 in 2 and 1 in 3) cycles, and stock shows the snapshot it will call next, dimmed. A
switch with a snapshot on Press and another on Release (Prs/Rel, Prs/Hld) stock shows lit only for the Press one.

"Calls" means the switch's live Press or Release, or its entry in any snapshot of the bank playing, names that snapshot. Otherwise
the switch looks as stock: the snapshot its press calls, dimmed. Display only: the reads a press, a hold, HX Edit or a save make
stay stock (src/m4/cc_snap_lit.s stands in for the four value reads of the LED refresh and the Home label alone)."""
import types

import patch_menu as pm

FLAG = 'HX_CC_SNAP_LIT'
XL_PORTED = True
MODULE = 'src/m4/cc_snap_lit.s'

# Only the Snapshot case's display reads (Release is read when Press is 0); the press, editor and serializers keep their own calls
STOMP = types.SimpleNamespace(
    cc_value=0x28de671c, manager_get=0x28d960a4, cc_params=0x81, record=0x260, count=3, switches=0x742, cur=0x743, max_switches=11,
    reads=((0x28dd06f4, 2, 'the footswitch LED'), (0x28dd082c, 3, 'the footswitch LED'),
           (0x28dc72bc, 2, 'the Home footswitch label'), (0x28dc75dc, 3, 'the Home footswitch label')))
XL = types.SimpleNamespace(
    cc_value=0x28dec71c, manager_get=0x28d98c34, cc_params=0x84, record=0x278, count=4, switches=0xa02, cur=0xa03, max_switches=14,
    reads=((0x28dd81c6, 2, 'the footswitch LED'), (0x28dd8402, 3, 'the footswitch LED'),
           (0x28dcc324, 2, 'the Home footswitch label'), (0x28dcc386, 3, 'the Home footswitch label')))


def profile_of(p):
    return XL if getattr(p, 'layout', pm.STOMP_MENU).base == pm.XL_MENU.base else STOMP


def cc_snap_inc(profile):
    return ''.join(f'.equ {name}, {value:#x}\n' for name, value in (
        ('CC_VALUE', profile.cc_value | 1), ('MANAGER_GET', profile.manager_get | 1), ('CC_PARAMS', profile.cc_params),
        ('SNAP_RECORD', profile.record), ('SNAP_COUNT', profile.count), ('SNAP_SWITCHES', profile.switches),
        ('SNAP_CUR', profile.cur), ('MAX_SWITCHES', profile.max_switches)))


def apply(p):
    profile = profile_of(p)
    m = p.module(MODULE, inc={'cc_snap.inc': cc_snap_inc(profile)})
    for site, param, what in profile.reads:
        if bytes((param, 0x22)) not in p.read(site - 4, 4):
            raise SystemExit(f'patch-menu: the call at {site:#x} does not read parameter {param} of {what}')
        p.own_call(site, profile.cc_value, f"{what}'s Snapshot value read", m['cs_value'])

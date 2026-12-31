"""Volume Off: Global Settings > Ins/Outs > Volume Controls with a third value, Off, with which the VOLUME knob does nothing and the
phones and Main both play at unity (0 dB, the knob fully up). Paired with Phones Monitor it makes the HX Stomp a signal splitter
with no block (issue #191). M4 only (src/m4/volume_off.s): the DSP gets only stock values.

Volume Controls here is a virtual setting in the stock one's slot (REPLACES its ID 0x9c, masterVolSelect: 1 Phones, 2 Main+HP),
with Phones, Main+HP and Off. Off sets the stock setting to Phones, with which the app holds Main's gains at 0 dB, and every send
of the knob's level (I/O setting 0x9d, masterVolume: 0..1, 1.0 is 0 dB) becomes 1.0 while it is Off: the knob's own and the
boot's, which reads the knob after the Globals are loaded (docs/research/features/volume-off.md). Leaving Off sends the knob's
last level again. In every build: it takes no DSP room."""
import types

import patch_menu as pm
from features import Setting

FLAG = 'HX_VOLUME_OFF'
MENU = 'Ins/Outs'
REPLACES = 0x9c                     # Volume Controls (masterVolSelect): Off is Phones there
XL_PORTED = True
MODULE = 'src/m4/volume_off.s'
SETTINGS = (
    Setting('controls', b'Controls\nVolume', (b'Phones', b'Main+HP', b'Off'), default=1),
)
XL_SETTINGS = SETTINGS

# The two sends of the knob's level through the stock setter (context, 0x9d, &{3, float}, source): the VOLUME knob's handler
# (its pointer at 0x28d96d84) and the boot's, with the knob's position, after the settings init. The boot's earlier mute
# (0.0 at 0x28d96abc) stays stock.
STOMP = types.SimpleNamespace(layout=pm.STOMP_MENU, level_calls=((0x28d93dac, 'the VOLUME knob'),
                                                                 (0x28d96f54, "the boot's knob level")), shift=0)
XL = types.SimpleNamespace(layout=pm.XL_MENU, level_calls=((0x28d9655c, 'the VOLUME knob'),
                                                           (0x28d99c48, "the boot's knob level")), shift=pm.XL_MENU_SHIFT)
LEVEL_ID = 0x9d
# Global Settings' repaint of a changed slot (view, ID) and of a page (view), as after a click's reset
CHANGED, CHANGED_STOCK = 0x28dceb30, bytes.fromhex('70b5 1029')         # push {r4-r6, lr}; cmp r1, #0x10
PAGE, PAGE_STOCK = 0x28dce854, bytes.fromhex('2de9 f047')               # push.w {r4-r10, lr}
MOVS_R1_LEVEL = bytes.fromhex('9d21')                                   # movs r1, #0x9d


def profile_of(p):
    return XL if getattr(p, 'layout', pm.STOMP_MENU).base == pm.XL_MENU.base else STOMP


def vol_inc(profile, lock=False):
    """vol.inc. lock: vo_sync takes a mutex of its own, the ROM's recursive one, for a build where it runs on two tasks."""
    values = [('GET_VALUE', profile.layout.get | 1), ('SETTER_CONTEXT', profile.layout.context | 1),
              ('SETTER', profile.layout.setter | 1), ('VO_LOCK', int(lock))]
    if lock:
        values += [(name, profile.layout.virtual_addresses[name]) for name in ('MUTEX_LOCK', 'MUTEX_UNLOCK')]
    return ''.join(f'.equ {name}, {value:#x}\n' for name, value in values)


def apply(p):
    profile = profile_of(p)
    lock = 'editor_extras' in p.values              # its write over USB runs vo_sync on the editor's task
    m = p.module(MODULE, inc={'vol.inc': vol_inc(profile, lock)})
    for site, what in profile.level_calls:
        if MOVS_R1_LEVEL not in p.read(site - 4, 4):
            raise SystemExit(f'patch-menu: {what} at {site:#x} does not send setting {LEVEL_ID:#x}')
        p.own_call(site, profile.layout.setter, f'{what} level send', m['vo_level'])
    p.chain_entry(CHANGED + profile.shift, CHANGED_STOCK, after=m['vo_changed'])
    p.chain_entry(PAGE + profile.shift, PAGE_STOCK, after=m['vo_page'])

"""FS Mode Cycle: Global Settings > Footswitches > FS Mode Cycle leaves footswitch modes out of what FS Mode> / <FS Mode and MIDI
CC 71's 4 and 5 step through (src/m4/fs_mode_cycle.s); StScPrSn, the default, is stock. PAGE◀ / PAGE▶ and every write of a given
mode (CC 71's 0..3, Bank Up / Bank Dn) stay stock, so a mode left out is still reached that way. HX Stomp only."""
import patch_menu as pm
from features import Setting

FLAG = 'HX_FS_MODE_CYCLE'
MENU = 'Footswitches'
ORDER = 150                         # after long_press, looper and more_snapshots, so their Footswitches settings keep their slots
MODULE = 'src/m4/fs_mode_cycle.s'
MODES = (b'St', b'Sc', b'Pr', b'Sn')
SETTINGS = (Setting('skip', b'Cycle\nFS Mode', tuple(b''.join(b'--' if mask >> mode & 1 else name for mode, name in enumerate(MODES))
                                                     for mask in range((1 << len(MODES)) - 1))),)

# Each step's setter call and the stock code before it: the handler takes the direction from the mode read, plus or minus one
# (3 -> 0, 0 -> 3), in the record {2, mode} the call is given.
STEPS = (
    (0x28dd1722, 'the FS Mode> / <FS Mode step', (
        # FS Mode>: ldr r3,[sp,#4]; cmp r3,#3; ite ne; addne r3,#1; moveq r3,#0; then both: movs r2,#2; str r3,[sp,#0xc];
        # strb.w r2,[sp,#8]; bl SETTER_CONTEXT; movs r3,#6; add r2,sp,#8; movs r1,#0x15
        (0x28dd1706, '019b 032b 14bf 0133 0023 0222 0393 8df8 0820 2ff0 68f8 0623 02aa 1521'),
        (0x28dd173c, '019b 002b 7bd0 013b e4e7'),     # <FS Mode: ldr r3,[sp,#4]; cmp r3,#0; beq 0x28dd183a; subs r3,#1; b 0x28dd1710
        (0x28dd183a, '0323 68e7'))),                    # movs r3,#3; b 0x28dd1710
    (0x28d9b21c, "MIDI CC 71's step", (
        # 5: ldr r3,[sp,#0x58]; cmp r3,#0; beq.w 0x28d9b68e; subs r3,#1; then both: movs r2,#2; str r3,[sp,#0x88];
        # strb.w r2,[sp,#0x84]; bl SETTER_CONTEXT; movs r3,#6; add r2,sp,#0x84; movs r1,#0x15
        (0x28d9b200, '169b 002b 00f0 4382 013b 0222 2293 8df8 8420 65f0 ebfa 0623 21aa 1521'),
        # 4: ldr r3,[sp,#0x58]; cmp r3,#3; ite ne; addne r3,#1; moveq r3,#0; b 0x28d9b20a; then 5's 0 -> 3: movs r3,#3; b 0x28d9b20a
        (0x28d9b682, '169b 032b 14bf 0133 0023 bde5 0323 bbe5'))),
)


def apply(p):
    m = p.module(MODULE)
    for site, what, stock in STEPS:
        for at, code in stock:
            p.expect(at, bytes.fromhex(code), what)
        p.chain_bl(site, pm.SETTER, before=m['fs_mode_cycle_step'])

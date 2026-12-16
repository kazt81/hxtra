"""Save Fix: a preset saved on the unit or from HX Edit no longer comes back one byte short and unreadable. In every build, no
setting: it changes no sound and no screen.

Before every save (HX Edit's Save and Save As, editor commands 0x45..0x47; the unit's own save) the stock 0x28de3924 copies the
live value of each of the current snapshot's controllers into the snapshot's record: a block parameter's through 0x28e0477c, a
setting's through 0x28e1f844 and the conversion 0x28e0f9d4. Both reads have returns that write nothing (0x28e0477c when it cannot
resolve the parameter or the model is not ready, 0x28e1f844 for an ID it does not keep), and 0x28de3924 stores their result
anyway, so the record gets what its stack held. The value writer 0x28de90f0 writes nothing for a type it does not know and the
snapshot writer does not look, so the 0x93 array of that controller holds two items, not three, and every byte after it moves
by one. Seen with HX Edit on a preset with two NAM blocks: 8 saves of 9 one byte short; tests/test_save_fix.py runs the stock
code. src/m4/save_fix.s sets both results to nil before the read, which a failed read leaves: what the unit's own save wrote
there when its stack happened to hold a zero.

The two calls are found in the image by the instructions around them, so the HX Stomp XL build gets the fix where its code is the
same; on the HX Stomp the finds must be the addresses below. Where the XL's code differs, the build says so and leaves it out."""
import re
import struct
import sys

import patch_menu as pm

MODULE = 'src/m4/save_fix.s'
XL_PORTED = True

# Stock HX Stomp 3.80: 0x28de3924's two reads (disassembly of the stock file), and the instructions that find them on any unit
VALUE_CALL, READ_VALUE = 0x28de3b3c, 0x28e0477c     # (model, block, param, &out at sp + 0x18): a block parameter's live value
SETTING_CALL, READ_SETTING = 0x28de39f6, 0x28e1f844  # (id, &value at sp + 0x30): a setting's value, converted after it
VALUE_AROUND = re.compile(rb'\xf9\x6a\x06\xab\x07\xf1\x30\x02(?=....)', re.S)  # ldr r1,[r7,#0x2c]; add r3,sp,#0x18; add.w r2,r7,#0x30; bl
SETTING_AROUND = re.compile(rb'\x0c\xa9\x38\x8e(?=....\x06\xa9\x0c\xa8)', re.S)  # add r1,sp,#0x30; ldrh r0,[r7,#0x30]; bl; add r1,sp,#0x18; add r0,sp,#0x30
GAP = VALUE_CALL - SETTING_CALL                     # both in the same function: the same distance on a unit whose code is the same


def branch_target(at, hw):
    """The target of the bl hw (4 bytes) at at."""
    h1, h2 = struct.unpack('<2H', hw)
    s, j1, j2 = (h1 >> 10) & 1, (h2 >> 13) & 1, (h2 >> 11) & 1
    off = (s << 24) | ((~(j1 ^ s) & 1) << 23) | ((~(j2 ^ s) & 1) << 22) | ((h1 & 0x3ff) << 12) | ((h2 & 0x7ff) << 1)
    return at + 4 + off - ((1 << 25) if s else 0)


def find(p):
    """{VALUE_CALL, READ_VALUE, SETTING_CALL, READ_SETTING} as this image has them, or None when its code is not the same."""
    _, _, slen, dst, _ = p.segs[6]
    code = p.read(dst, slen)

    def one(pattern, skip):
        hits = [m.start() for m in pattern.finditer(code) if m.start() % 2 == 0]
        if len(hits) != 1:
            return None
        site = dst + hits[0] + skip
        return site, branch_target(site, p.read(site, 4))
    value, setting = one(VALUE_AROUND, 8), one(SETTING_AROUND, 4)
    if value is None or setting is None or value[0] - setting[0] != GAP:
        return None
    return value + setting


def apply(p):
    found = find(p)
    if p.layout.base == pm.STOMP_MENU.base:
        assert found == (VALUE_CALL, READ_VALUE, SETTING_CALL, READ_SETTING), f'save_fix: the HX Stomp reads are not where they were: {found}'
    elif found is None:
        print('save_fix: this unit\'s save code differs from the HX Stomp\'s; left out', file=sys.stderr)
        return
    value_call, read_value, setting_call, read_setting = found
    m = p.module(MODULE)
    p.chain_bl(value_call, read_value, before=m['save_fix_value'])
    p.chain_bl(setting_call, read_setting, before=m['save_fix_setting'])

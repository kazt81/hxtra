#!/usr/bin/env python3
"""patch_autogain.py - Global Setting Auto-Gain in the DSP: the distortions' Mix knob without (Off, the default) or with its auto gain.

usage: patch_autogain.py <in .hxf | L6IA> <out .hxf | L6IA> [--donor stock.hxf]

The M4 (tools/features/dist_xover.py) sends the setting inside USB Input Trim, the app parameter usbInGain0_1 that reaches the
Level gains [99] and [105] (0x80, pid 1) unchanged: the code word trim + 1000 * K, K 40 Off or 41 On, apart from USB
monitoring's and the Phones block's K 1..30 (tools/patch_usbmon.py, tools/patch_phones.py) and DI Blend's band. The auto mixers
of tools/patch_dist.py read the setting in a map node op 0x2 on the message key patch_dist.AG_KEY
(docs/research/sharc/model-blobs.md, Messages between DSP code and parameter maps).
  Entry 2: src/sharc/dist_xover.asm in Block 3 where tools/block3.py places it; 0x80's control function, outermost (it calls
           whatever wrapper was there), takes its code word off, posts 1.0 (On) or 0 (Off) on the key each time and hands the
           trim on, and every other word unchanged; map op 0x2's init posts the value again for a new reader while On
           (delivered after the map is built).
Run it after tools/patch_usbmon.py and tools/patch_phones.py: it wraps whatever control function 0x80 has by then. Another
wrapper may wrap it in turn, as each passes on the words it does not own.
"""
import argparse
import os
import struct

import block3
import nam_multi
import patch_amp as pa
import patch_dist

ASM = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src', 'sharc', 'dist_xover.asm')
FLAG = 'HX_DIST_XOVER'
GAIN, GAIN_CTRL = 0x80, 0x60f3e2        # the Level gain and its stock control function
OP_RECV, RECV_INIT = 0x2, 0x617242      # map op 0x2 (a message reader) and its stock init
REGISTRY = 0x200000                     # Entry 2's registry: 8-word rows, the id first; a primitive's control function word 4,
                                        # its process code (a map op's init) word 5
STEP, K_OFF = 1000.0, 40                 # the M4 sends trim + STEP * K, K K_OFF (Off) or K_OFF + 1 (On)
HEAD = 384                              # Entry 2's first LDR block, in words
# words of data after an LDR block's 3 header words, by tag (patch_amp.wrap_primitive's table)
DATA = {5: lambda c: ((c + 1) & ~1) * 3 // 2, 4: lambda c: c, 3: lambda c: (c + 1) // 2, 6: lambda c: c * 2, 10: lambda c: c,
        9: lambda c: c}


def dsp_asm(dm, pm, next_ctrl=GAIN_CTRL):
    """dist_xover.asm with its data at dm, its code at pm, handing 0x80's calls on to next_ctrl."""
    src = open(ASM).read().replace('AG_DM_BASE', f'{dm:#x}').replace('AG_PM_BASE', f'{pm:#x}')
    old = f'.equ NEXT_CTRL_80, {GAIN_CTRL:#x}'
    assert old in src
    key = f'.equ KEY0, {patch_dist.AG_KEY[0]}', f'.equ KEY_ID, {patch_dist.AG_KEY[1]}', f'.equ KEY2, {patch_dist.AG_KEY[2]}'
    assert all(k in src for k in key), 'dist_xover.asm\'s key is patch_dist.AG_KEY'
    return src.replace(old, f'.equ NEXT_CTRL_80, {next_ctrl:#x}')


def dsp_size():
    """(data words, instructions) of dist_xover.asm."""
    secs, _ = pa.sasm.assemble(dsp_asm(nam_multi.B3, nam_multi.NW3), 'dist_xover.asm')
    pm = [s for s in secs if s.kind == 'pm']
    return sum(len(s.words) for s in secs if s.kind == 'dm'), max(s.addr + len(s.words) for s in pm) - min(s.addr for s in pm)


def dsp_place():
    """(DM base, PM base) of dist_xover.asm (tools/block3.py)."""
    return block3.place(FLAG)


def ldr_blocks(e2_raw):
    """(Entry 2's words, its LDR blocks before FINAL_INIT as (tag, count, address, word offset of the data))."""
    w = struct.unpack('<%dI' % (len(e2_raw) // 4), e2_raw)
    i, out = HEAD, []
    while i + 3 <= len(w) and w[i] != 0:
        tag, cnt, addr = w[i:i + 3]
        out.append((tag, cnt, addr, i + 3))
        i += 3 + DATA.get(tag, lambda c: 0)(cnt)
    return w, out


def registry_row(e2_raw, rid):
    """(address, its 8 words) of id rid's registry row as it boots: the stock table, then any later 8-word block on the row
    (tools/patch_usbmon.py's wrap_primitive), the last one winning as the loader writes them in order."""
    w, blocks = ldr_blocks(e2_raw)
    row = None
    for tag, cnt, addr, at in blocks:
        if tag == 4 and addr == REGISTRY:
            for k in range(0, cnt, 8):
                if w[at + k] == rid:
                    row = REGISTRY + k, list(w[at + k: at + k + 8])
                    break
    if row is None:
        raise SystemExit(f'{rid:#x} is not in the registry')
    for tag, cnt, addr, at in blocks:
        if tag == 4 and cnt == 8 and addr == row[0]:
            row = addr, list(w[at: at + 8])
    return row


def patch_dsp(l6ia_bytes, log=print):
    """Entry 2: the DSP code at dsp_place(); 0x80's control function and map op 0x2's init entering it."""
    entries = pa.l6ia.parse(l6ia_bytes)
    e2 = l6ia_bytes[entries[2]['payload_off']: entries[2]['payload_off'] + entries[2]['payload_len']]
    g_addr, g_row = registry_row(e2, GAIN)
    r_addr, r_row = registry_row(e2, OP_RECV)
    if r_row[5] != RECV_INIT:
        raise SystemExit(f'map op 0x2: init {r_row[5]:#x}, not {RECV_INIT:#x}')
    dm, pm = dsp_place()
    secs, syms = pa.sasm.assemble(dsp_asm(dm, pm, g_row[4]), 'dist_xover.asm')
    if g_row[4] == syms['CTRL_80']:
        raise SystemExit('0x80\'s control function is ours already')
    ldr = []
    for sec in secs:
        ldr += (pa.pack_init_l48 if sec.kind == 'pm' else pa.pack_init_l32)(sec.addr, sec.words)
        log(f"[+] Entry 2: Auto-Gain {len(sec.words)} {'instructions' if sec.kind == 'pm' else 'words'} @ {sec.kind.upper()} {sec.addr:#x}")
    log(f"[+] Entry 2: 0x80's control function now {syms['CTRL_80']:#x}, which hands on to {g_row[4]:#x}")
    ldr += pa.pack_init_l32(g_addr, g_row[:4] + [syms['CTRL_80']] + g_row[5:])
    log(f"[+] Entry 2: map op 0x2's init now {syms['INIT_2']:#x}, which calls {RECV_INIT:#x}")
    ldr += pa.pack_init_l32(r_addr, r_row[:5] + [syms['INIT_2']] + r_row[6:])
    log(f"[+] Entry 2: the setting's word is DM {syms['AG_VAL']:#x}")
    new, _, _ = pa.l6ia.rebuild_archive(l6ia_bytes, {2: pa.l6ia.swap32(pa.inject_sharc_ldr_blocks(e2, ldr))})
    return new


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input', help='.hxf or L6IA')
    ap.add_argument('output')
    ap.add_argument('--donor', help='Stock .hxf of the unit, when input is a raw L6IA and output a .hxf')
    a = ap.parse_args()
    data, is_hxf = pa.load_l6ia_from_any(a.input)
    pa.save_l6ia_to_any(patch_dsp(data), a.output, donor_hxf=a.input if is_hxf else a.donor)
    print(f'[+] Wrote {a.output}')


if __name__ == '__main__':
    main()

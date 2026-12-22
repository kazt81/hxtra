#!/usr/bin/env python3
"""patch_dspwatch.py - DSP Watch's SHARC side (tools/features/dsp_watch.py): counters of the audio blocks the DSP loses and
of each block's processing time, sent to the M4 in the outgoing SPI frames. A measuring build: HX Stomp only, never on the web
page or in a release.

usage: patch_dspwatch.py <in .hxf | L6IA> <out .hxf | L6IA> [--donor stock.hxf]

Run last (build.py runs it after tools/patch_comp.py for HX_DSP_WATCH=1 builds). Entry 2 gets src/sharc/dsp_watch.asm in
Block 3 where tools/block3.py places it, and HOOKS: stock instructions that now jump into it, each an LDR block of two
instructions, the hook's jump and the stock instruction after it unchanged:
  - the tail of each of the 8 SPORT handlers (I12 = 0x1760d1, before its jump to the C interrupt dispatcher): dw_rel;
  - the graph executor's entry (its context save call): dw_ent;
  - the executor's exit (its return's first instruction): dw_exit.
Every stock instruction the code takes over, jumps to or runs beside (STOCK), and the VISA code that gives the DM words it reads
their meaning (VISA), is checked against its SHA-256 in the stock file first, so a build of another firmware, or with another
tool's patch there, stops.
"""
import argparse
import hashlib
import os

import block3
import patch_amp as pa
import nam_multi

FLAG = 'HX_DSP_WATCH'
ASM = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src', 'sharc', 'dsp_watch.asm')
TAIL = 224                          # dsp_watch.asm's: frame words TAIL..TAIL + 15
TAIL_WORDS = 16
FRAME_LAST = 254                    # a frame's last word under its trailer (255); 0xc40b6, past the second frame, is a task's TCB
# {address: (dsp_watch.asm's symbol, the two stock instructions there)}: the first becomes JUMP symbol, the second stays
HOOKS = {**{0x8caa5 + 17 * n: ('DW_REL', (0x0f1c001760d1, 0x063e0008ea57)) for n in range(8)},  # I12 = 0x1760d1; JUMP 0x8ea57;
         0x8cb20: ('DW_ENT', (0x06be0008c6f9, 0x1147000c6cc9)),     # CALL 0x8c6f9; DM(0xc6cc9) = B7;
         0x8cb33: ('DW_EXIT', (0x4dfe0e000000, 0x083f34000000))}    # I12 = DM(M7,I6); JUMP (M14,I12) (DB);
# (PM address, instructions, their SHA-256 in the stock file): the SPORT handlers and the graph executor, the C interrupt
# dispatcher, the executor's context save and restore, the semaphore post's count
STOCK = ((0x8ca98, 159, '48347c81b5e59208281909856386c4c0f4bf595382004c9ba47b9a94392e7674'),
         (0x8ea57, 44, '7cae233f4c28d3e208062bcd185a21616387f461047b5395bc079662e014b0af'),
         (0x8c6f9, 166, 'c426283e9c170c6992a636a5a71c8c99ab69e2ea0cfadb005341ccc9e52d4e39'),
         (0x8eb15, 8, '52e8709c9c859d302cee36430eae2f1488dcdfbdf57db3a0b87ad7e88996610d'))
# (short-word address, parcels, their SHA-256): the outgoing frames' setup, which stores FRAME0 and FRAME_STEP, and its only
# call, which gives them 0xc3eb6 and 0x100 (so the second frame's word FRAME_LAST is 0xc40b4), the post of the audio task's
# semaphore (SEM), its loop count (TAKES), the audio task's call of the graph executor, the idle task's store of IDLE_PCT and
# the load reply that reads it as 100.0 less a float
VISA = ((0x175e91, 18, '54e2fabd8e937e874d9647553190bbbd2e1b64aede20e61ef6058f8e5842d41e'),
        (0x608460, 15, '38f044c90c6220c41d62a80268f10562678a7e60d2e61603a3dd10f8e92fcf3a'),
        (0x176394, 10, '92b33f1e54a733a7fd6b34a5e668025ec6991bfd1c23a5b72fd0fb56d34c8413'),
        (0x176408, 10, '3067e95d49f4c4ccbe637ab238d98c62efaf81a10d70c4ef10d39db30b06727d'),
        (0x176463, 13, '201b3a240dd493fbb1f2754e263a4f7e92ba4c88f47d645263bd394cf76308b6'),
        (0x173780, 31, '0af4a3f946b7a363212f444e30e645557de53fe1545410b2097bfac15fb299d2'),
        (0x1774f2, 12, 'a8ab5e3e24bd12d86b020e190b32de5d3046d7151c91914c1216067a2cdfb837'))
JUMP = 0x063e00000000               # JUMP <24-bit address>, as the stock's own (0x8caa6)


def dsp_asm(dm, pm):
    """dsp_watch.asm with its data at dm and its code at pm."""
    return open(ASM).read().replace('DW_DM_BASE', f'{dm:#x}').replace('DW_PM_BASE', f'{pm:#x}')


def assembled(dm=nam_multi.B3, pm=nam_multi.NW3):
    return pa.sasm.assemble(dsp_asm(dm, pm), 'dsp_watch.asm')


def dsp_size():
    """(data words, instructions) of dsp_watch.asm."""
    secs, _ = assembled()
    return tuple(sum(len(s.words) for s in secs if s.kind == k) for k in ('dm', 'pm'))


def dsp_place():
    """(DM base, PM base) of dsp_watch.asm (tools/block3.py)."""
    return block3.place(FLAG)


def check_stock(pm, sw):
    """Fails unless the PM image pm and the VISA one sw (visa_dis.Image's) have the stock code STOCK, VISA and HOOKS name."""
    for mem, width, what, ranges in ((pm, 6, 'PM', STOCK), (sw, 2, 'VISA', VISA)):
        for at, n, sha in ranges:
            if hashlib.sha256(b''.join(mem.get(a, 0).to_bytes(width, 'little') for a in range(at, at + n))).hexdigest() != sha:
                raise SystemExit(f'{FLAG}: {what} {at:#x}..{at + n:#x} is not the stock code (patched already, or not stock)')
    for at, (_, words) in HOOKS.items():
        got = (pm.get(at), pm.get(at + 1))
        if got != words:
            raise SystemExit(f'{FLAG}: PM {at:#x} holds {got[0]:#014x} {got[1]:#014x}, not the stock '
                             f'{words[0]:#014x} {words[1]:#014x}')


def hook_blocks(syms):
    """The LDR blocks of HOOKS: at each address, JUMP to its symbol, then the stock instruction after it."""
    out = []
    for at, (sym, words) in HOOKS.items():
        assert syms[sym] < 1 << 24
        out += pa.pack_init_l48(at, [JUMP | syms[sym], words[1]])
    return out


def ldr_blocks(e2_raw, log=print):
    """The LDR blocks of dsp_watch.asm at dsp_place() and of HOOKS, after checking Entry 2's raw payload e2_raw."""
    import visa_dis
    assert TAIL + TAIL_WORDS - 1 <= FRAME_LAST
    img = visa_dis.parse_entry2(e2_raw)
    check_stock(img.pm, img.sw)
    dm, pm = dsp_place()
    secs, syms = pa.sasm.assemble(dsp_asm(dm, pm), 'dsp_watch.asm')
    assert syms['TAIL'] == TAIL
    ldr = []
    for sec in secs:
        ldr += (pa.pack_init_l48 if sec.kind == 'pm' else pa.pack_init_l32)(sec.addr, sec.words)
        what = 'instructions' if sec.kind == 'pm' else 'words'
        log(f"[+] Entry 2: DSP Watch {len(sec.words)} {what} @ {sec.kind.upper()} {sec.addr:#x}")
    ldr += hook_blocks(syms)
    log(f"[+] Entry 2: the SPORT handlers' tails ({', '.join(f'{a:#x}' for a, (s, _) in HOOKS.items() if s == 'DW_REL')}) "
        f"jump to {syms['DW_REL']:#x}, the graph executor's entry and exit to {syms['DW_ENT']:#x} and {syms['DW_EXIT']:#x}")
    return ldr


def patch_dsp(l6ia_bytes, log=print):
    entries = pa.l6ia.parse(l6ia_bytes)
    e2 = l6ia_bytes[entries[2]['payload_off']: entries[2]['payload_off'] + entries[2]['payload_len']]
    e2 = pa.inject_sharc_ldr_blocks(e2, ldr_blocks(e2, log))
    new, _, _ = pa.l6ia.rebuild_archive(l6ia_bytes, {2: pa.l6ia.swap32(e2)})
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

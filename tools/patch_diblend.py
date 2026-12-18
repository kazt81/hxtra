#!/usr/bin/env python3
"""patch_diblend.py - DI Blend in the DSP: the unprocessed input added to the Main bus (docs/research/features/di-blend.md).

usage: patch_diblend.py <in .hxf | L6IA> <out .hxf | L6IA> [--donor stock.hxf]

The M4 (src/m4/di_blend.s, tools/features/di_blend.py) sends the DI level, the DI Blend knob plus Output Level in dB, inside
USB Input Trim as 130000 + 100 * dB (100000: Off).
  Entry 2: src/sharc/di_blend.asm in Block 3 where tools/block3.py places it; USB out's writer 0x2aac arms the Input block's
           meters 0x2390, which capture (L + R) / 2, and the stereo bus reader 0x261a adds DB_GAIN times that to the Main bus;
           0x80's control function, outermost, takes the code into DB_GAIN and hands nothing of it on.
           The process entries of 0x2aac and 0x2390 and 0x80's control function hand on to what the registry holds when this
           step runs (stock, or the Phones block's, USB monitoring's and Gate Sidechain's wrappers: registry_row), so build.py
           runs it after tools/patch_phones.py, tools/patch_sidechain.py and tools/patch_usbmon.py. 0x80's control function must
           be outermost: USB monitoring's and the Phones block's take every value above 500 they don't know and send it nowhere.
           The add follows Path A Out: with USB monitoring it reads its mode word and adds nothing while path A is off Main.
  Entry 3, Entry 0: the DI Blend knob on the Output block (patch_knob): slot 4, -120..+12 dB (KNOB_MAX), default Off (-120),
           shown and saved.
"""
import argparse
import os
import struct

import block3
import nam_multi
import patch_amp as pa
import patch_comp
import patch_usbmon

ASM = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src', 'sharc', 'di_blend.asm')
FLAG = 'HX_DI_BLEND'
USB_OUT, USB_OUT_PROC = 0x2aac, 0x8ce11  # USB out's writer and its stock process code
METER, METER_PROC = 0x2390, 0x8da6a     # the meter and its stock process code
BUS, BUS_PROC = 0x261a, 0x8d88a         # the stereo bus reader and its stock process code
GAIN, GAIN_CTRL = 0x80, 0x60f3e2        # the Level gain and its stock control function (patch_usbmon, patch_phones)
REGISTRY = 0x200000                     # the primitive registry's DM address: 8 words a row, the id first
MODEL = 'HelixStomp_AppDSPFlowOutputMain'  # Output A (Main); blob 1's map 58 writes slots 1 Pan, 2 Level, 3 select
KNOB_SRC = ('HD2_SendMono1', 'DryThru')  # float -120..+6 dB, displayType db, "Dry Thru"
OFF_DB = -120.0
KNOB_MAX = 12.0                         # Dry Thru's +6 dB top raised; the M4 clamps the sum with Output Level at +40
KNOB_NAME, KNOB_LABEL = 'DIBlend', 'DI Blend'  # Entry 3 strings: the parameter (and its state, + 'State'), its display name


def gain_word(db):
    """DB_GAIN's word for db (None: Off)."""
    return 0 if db is None else pa.f2u(10.0 ** (db / 20.0))


def dsp_asm(dm, pm, next_2aac=USB_OUT_PROC, next_2390=METER_PROC, db=None, next_ctrl=GAIN_CTRL, mode=None):
    """di_blend.asm with its data at dm, its code at pm, handing 0x2aac's, 0x2390's and 0x80's control calls on to next_2aac,
    next_2390 and next_ctrl; db: DB_GAIN's start value (None: Off); mode: USB monitoring's mode word (None: a word of its own, 0)."""
    src = (open(ASM).read().replace('DB_DM_BASE', f'{dm:#x}').replace('DB_PM_BASE', f'{pm:#x}')
           .replace('@MODE_WORD@', 'DB_NOMODE' if mode is None else f'{mode:#x}'))
    for name, old, new in (('NEXT_2AAC', USB_OUT_PROC, next_2aac), ('NEXT_2390', METER_PROC, next_2390),
                           ('NEXT_CTRL_80', GAIN_CTRL, next_ctrl)):
        line = f'.equ {name}, {old:#x}'
        assert line in src, line
        src = src.replace(line, f'.equ {name}, {new:#x}')
    return src.replace('GAIN_INIT', f'{gain_word(db):#x}')


def dsp_size():
    """(data words, instructions) of di_blend.asm."""
    secs, _ = pa.sasm.assemble(dsp_asm(nam_multi.B3, nam_multi.NW3), 'di_blend.asm')
    pm = [s for s in secs if s.kind == 'pm']
    return sum(len(s.words) for s in secs if s.kind == 'dm'), max(s.addr + len(s.words) for s in pm) - min(s.addr for s in pm)


def dsp_place():
    """(DM base, PM base) of di_blend.asm (tools/block3.py)."""
    return block3.place(FLAG)


def mode_word(env=os.environ):
    """USB monitoring's mode word in a build with it, else None."""
    return patch_usbmon.mode_word(env) if env.get(patch_usbmon.FLAG) else None


def ldr_blocks(e2_raw):
    """(Entry 2's words, [(tag, count, address, word index of its payload)] of its LDR blocks in load order), as
    pa.wrap_primitive walks them."""
    w = struct.unpack('<%dI' % (len(e2_raw) // 4), e2_raw)
    out, i = [], 384
    while i + 3 <= len(w):
        tag, cnt, addr = w[i:i + 3]
        if tag == 0:
            break
        out.append((tag, cnt, addr, i + 3))
        i += 3 + {5: ((cnt + 1) & ~1) * 3 // 2, 4: cnt, 3: (cnt + 1) // 2, 6: cnt * 2, 10: cnt, 9: cnt}.get(tag, 0)
    return w, out


def registry_row(e2_raw, rid):
    """(address, its 8 words) of id rid's registry row as it boots: the stock table's, then the last later 8-word block on
    the row (pa.wrap_primitive's), as the loader writes them in order."""
    w, blocks = ldr_blocks(e2_raw)
    row = next(((REGISTRY + k, list(w[at + k: at + k + 8])) for tag, cnt, addr, at in blocks
                if tag == 4 and addr == REGISTRY for k in range(0, cnt, 8) if w[at + k] == rid), None)
    if row is None:
        raise SystemExit(f'{rid:#x} is not in the registry')
    for tag, cnt, addr, at in blocks:
        if tag == 4 and cnt == 8 and addr == row[0]:
            row = addr, list(w[at: at + 8])
    return row


def patch_dsp(l6ia_bytes, db=None, log=print):
    """Entry 2: the DSP code at dsp_place(); the process entries of 0x2aac, 0x2390 and 0x261a and 0x80's control function
    entering it."""
    entries = pa.l6ia.parse(l6ia_bytes)
    e2 = l6ia_bytes[entries[2]['payload_off']: entries[2]['payload_off'] + entries[2]['payload_len']]
    rows = {rid: registry_row(e2, rid) for rid in (USB_OUT, METER, BUS, GAIN)}
    if rows[BUS][1][5] != BUS_PROC:
        raise SystemExit(f'0x261a: process {rows[BUS][1][5]:#x}, not {BUS_PROC:#x}')
    dm, pm = dsp_place()
    mode = mode_word()
    secs, syms = pa.sasm.assemble(dsp_asm(dm, pm, rows[USB_OUT][1][5], rows[METER][1][5], db, rows[GAIN][1][4], mode),
                                  'di_blend.asm')
    log(f"[+] Entry 2: DI Blend reads Path A Out's mode at DM {mode:#x}" if mode is not None else
        "[+] Entry 2: DI Blend without USB monitoring: path A is always on Main")
    ldr = []
    for sec in secs:
        ldr += (pa.pack_init_l48 if sec.kind == 'pm' else pa.pack_init_l32)(sec.addr, sec.words)
        log(f"[+] Entry 2: DI Blend {len(sec.words)} {'instructions' if sec.kind == 'pm' else 'words'} @ {sec.kind.upper()} {sec.addr:#x}")
    for rid, entry in ((USB_OUT, 'ENTRY_2AAC'), (METER, 'ENTRY_2390'), (BUS, 'ENTRY_261A')):
        addr, row = rows[rid]
        if row[5] == syms[entry]:
            raise SystemExit(f'{rid:#x}: entered by DI Blend already')
        log(f"[+] Entry 2: {rid:#x} now enters {syms[entry]:#x}, which hands on to {row[5]:#x}")
        ldr += pa.pack_init_l32(addr, row[:5] + [syms[entry]] + row[6:])
    addr, row = rows[GAIN]
    if row[4] == syms['CTRL_80']:
        raise SystemExit("0x80's control function is DI Blend's already")
    log(f"[+] Entry 2: 0x80's control function now {syms['CTRL_80']:#x}, which hands on to {row[4]:#x}")
    ldr += pa.pack_init_l32(addr, row[:4] + [syms['CTRL_80']] + row[5:])
    new, _, _ = pa.l6ia.rebuild_archive(l6ia_bytes, {2: pa.l6ia.swap32(pa.inject_sharc_ldr_blocks(e2, ldr))})
    return new


def e0_set_counts(e0, name_idx, old, new):
    """Entry 0 with the model's UI Model Info Table row (bytes 24..35: parameters shown, saved in a preset, all) changed
    from `old` to `new`."""
    e0 = bytearray(e0)
    segs = pa._parse_e0_segments(e0)
    A = pa.e0_device(segs)
    fo = lambda va, ln=4: pa._e0_vaddr_to_foff(segs, va, ln)
    tab = struct.unpack_from('<I', e0, fo(A.TAB2_BASE_PTR))[0]
    _, cnt = pa._decode_thumb_movw(e0[fo(A.TAB2_CNT_INSN): fo(A.TAB2_CNT_INSN) + 4])
    rows = [tab + 44 * i for i in range(cnt) if struct.unpack_from('<I', e0, fo(tab + 44 * i))[0] == name_idx]
    assert len(rows) == 1, f'{len(rows)} rows for string {name_idx} in the UI Model Info Table'
    r = fo(rows[0] + 24, 12)
    assert struct.unpack_from('<3I', e0, r) == tuple(old), f'row counts {struct.unpack_from("<3I", e0, r)}, not {old}'
    struct.pack_into('<3I', e0, r, *new)
    return bytes(e0)


def e3_set_meta(e3, model_name, values):
    """Entry 3 with the model's meta records `values` ({key: string}) pointing at those strings, which Entry 3 has."""
    e3 = bytearray(e3)
    _, _, _, S = patch_comp.e3_strings(e3)
    info = pa.parse_entry3_full(bytes(e3))
    m = pa.find_model(info, model_name)
    assert sum(x['words'][1] == m['words'][1] for x in info['models']) == 1, f'{model_name} shares its meta'
    recs = {key: off for off, key, *_ in m['meta_recs']}
    for key, val in values.items():
        struct.pack_into('<I', e3, recs[key] + 8, S[val])
    return bytes(e3)


def e3_add_param(e3, model_name, src_model, src_param, default, top=None):
    """(Entry 3, new slot): a copy of src_model's float parameter src_param (record and meta shared) appended to model_name's
    parameters and states, its default (and top) changed; the model's parameter and state tables rewritten past the end."""
    e3 = bytearray(e3)
    info = pa.parse_entry3_full(bytes(e3))
    m, src = pa.find_model(info, model_name), pa.find_model(info, src_model)
    d = list(m['words'])
    n_par, n_st = d[7], d[6]
    assert n_par == n_st and [p['slot'] for p in m['params']] == list(range(1, n_par + 1)), \
        f'{model_name}: parameters and states are not one per slot 1..{n_par}'
    k = [p['name'] for p in src['params']].index(src_param)
    prec = list(struct.unpack_from('<8I', e3, src['words'][11] + 32 * k))
    srec = list(struct.unpack_from('<5I', e3, src['words'][10] + 20 * k))
    assert prec[3] == 3 and srec[3] == 3 and srec[4] == k, f'{src_model}.{src_param} is not a float of state {k}'
    prec[4], prec[7] = n_par + 1, pa.f2u(default)
    if top is not None:
        prec[6] = pa.f2u(top)
    srec[4] = n_st
    e3 += bytes((-len(e3)) % 4)
    d[10] = len(e3)
    e3 += bytes(e3[m['words'][10]: m['words'][10] + 20 * n_st]) + struct.pack('<5I', *srec)
    d[11] = len(e3)
    e3 += bytes(e3[m['words'][11]: m['words'][11] + 32 * n_par]) + struct.pack('<8I', *prec)
    d[6], d[7] = n_st + 1, n_par + 1
    struct.pack_into('<14I', e3, m['off'], *d)
    struct.pack_into('<I', e3, 8, len(e3))
    return bytes(e3), n_par + 1


def patch_knob(l6ia_bytes, log=print):
    """Entry 3 and Entry 0 with the DI Blend knob on the Output block: slot 4, after the `select` blob 1's map 58 keeps at
    slot 3, a copy of Send's Dry Thru (-120..KNOB_MAX dB, default Off at -120) named KNOB_NAME (its state KNOB_NAME + 'State'),
    shown as KNOB_LABEL; Entry 0's counts (4, 4, 4) and the model's displayParamCount and presetParamCount 4, so a preset keeps
    it. The M4 hides select from the UI (tools/features/di_blend.py)."""
    e0, e3 = pa.get_entry_swapped(l6ia_bytes, 0), pa.get_entry_swapped(l6ia_bytes, 3)
    m = pa.find_model(pa.parse_entry3_full(e3), MODEL)
    assert [p['name'] for p in m['params']] == ['pan', 'gain', 'select'], m['params']
    assert m['meta']['displayParamCount'] == m['meta']['presetParamCount'] == '2', m['meta']
    name_idx = m['words'][2]
    e3, S = patch_comp.e3_add_strings(e3, [KNOB_NAME, KNOB_NAME + 'State', KNOB_LABEL])
    e3, slot = e3_add_param(e3, MODEL, *KNOB_SRC, OFF_DB, top=KNOB_MAX)
    assert slot == 4
    e3 = bytearray(e3)
    m = pa.find_model(pa.parse_entry3_full(bytes(e3)), MODEL)
    pr, sr = m['words'][11] + 32 * 3, m['words'][10] + 20 * 3
    prec, srec = list(struct.unpack_from('<8I', e3, pr)), list(struct.unpack_from('<5I', e3, sr))
    meta = [list(struct.unpack_from('<3I', e3, prec[1] + 12 * k)) for k in range(prec[0])]
    assert [t[0] for t in meta].count(S['displayName']) == 1, meta
    for t in meta:
        if t[0] == S['displayName']:
            t[2] = S[KNOB_LABEL]
    e3 += bytes((-len(e3)) % 4)
    prec[1], prec[2], srec[2] = len(e3), S[KNOB_NAME], S[KNOB_NAME + 'State']
    e3 += b''.join(struct.pack('<3I', *t) for t in meta)
    struct.pack_into('<8I', e3, pr, *prec)
    struct.pack_into('<5I', e3, sr, *srec)
    struct.pack_into('<I', e3, 8, len(e3))
    if len(e3) > pa.E3_MAX:
        raise SystemExit(f'Entry 3 would be {len(e3):#x} bytes; its partition holds {pa.E3_MAX:#x}')
    e0 = e0_set_counts(e0, name_idx, (2, 2, 3), (4, 4, 4))
    e3 = e3_set_meta(bytes(e3), MODEL, {'displayParamCount': '4', 'presetParamCount': '4'})
    log(f"[+] {MODEL}: slot 4 {KNOB_LABEL} ({OFF_DB:g}..{KNOB_MAX:+g} dB), Entry 0 counts (2, 2, 3) -> (4, 4, 4), "
        f"Entry 3 displayParamCount/presetParamCount 4")
    new, _, _ = pa.l6ia.rebuild_archive(l6ia_bytes, {0: e0, 3: e3})
    return new


def patch(l6ia_bytes, log=print):
    """The feature: the DSP code (patch_dsp) and the DI Blend knob (patch_knob)."""
    return patch_knob(patch_dsp(l6ia_bytes, log=log), log=log)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input', help='.hxf or L6IA')
    ap.add_argument('output')
    ap.add_argument('--donor', help='Stock .hxf of the unit, when input is a raw L6IA and output a .hxf')
    a = ap.parse_args()
    data, is_hxf = pa.load_l6ia_from_any(a.input)
    pa.save_l6ia_to_any(patch(data), a.output, donor_hxf=a.input if is_hxf else a.donor)
    print(f'[+] Wrote {a.output}')


if __name__ == '__main__':
    main()

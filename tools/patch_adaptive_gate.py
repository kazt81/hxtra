#!/usr/bin/env python3
"""patch_adaptive_gate.py - the Adaptive Gate block: the stock Noise Gate's law with a second threshold, Low Thresh, that the gate
moves to as the overall playing level at the Input jack comes down (the guitar's volume).

usage: patch_adaptive_gate.py <in .hxf | L6IA> <out .hxf | L6IA> [--donor stock.hxf]

Run after tools/patch_hold_sustain.py and before tools/patch_midi.py, tools/patch_phones.py and the tools that add knobs (build.py
does it for HX_ADAPTIVE_GATE=1 builds). It adds:
  - the model Dynamics > Mono > Adaptive Gate (Entries 0, 3, 4; preset ID 768): the Noise Gate's records with the knobs Threshold,
    Low Thresh, Follow, Decay, Level and Input SC (pids 5..10), on a copy of the mono effect host whose one member is the primitive
    PRIM. The stock Noise Gate is not changed;
  - the kernel src/sharc/adaptive_gate.asm (Entry 2), in Block 3 where tools/block3.py places it, as the primitive's process
    function. It reads the Input Sidechain capture: gate_sidechain.asm's when HX_GATE_SC is in the build (tools/patch_sidechain.py
    puts it in later, at the place tools/block3.py gives it), else a copy of its jack reader's and meter's routines, which comes
    with the kernel and enters the registry rows of 0x2a94 and 0x2390, handing on to what they ran before.
Entry 3's string section then goes back to its stock place (patch_comp.e3_add_strings), unless HX_MIDI_BLOCK or HX_PHONES_BLOCK
follows: their add-model moves it home (tools/patch_hold_sustain.py has the reason).
"""
import argparse
import os
import re
import struct
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
sys.path.insert(0, os.path.join(SCRIPT_DIR, 'sharc'))

import block3
import kit_patch_amp as kit
from features import adaptive_gate as feature
import l6ia
import nam_multi
import patch_amp as pa
import patch_comp
import patch_diblend
import patch_sidechain as sc

FLAG = feature.FLAG
ASM = os.path.join(SCRIPT_DIR, '..', 'src', 'sharc', 'adaptive_gate.asm')
NAME, DISPLAY = 'HD2_GateAdaptiveGateMono', 'Adaptive Gate'
PRESET_ID = feature.PRESET_ID
DSP_COST = 150                      # the stock Noise Gate's [hypothesis: the unit's measure decides it]
CLONE = 'HD2_GateNoiseGateMono'
CATEGORY = 3                        # Dynamics
HOST = 'HD2_VolPanVolMono'
PRIM = (0x2392, 0x200120)           # UNUSED_SHARC_PRIMS' sixth: fx_block.free_prim() hands out 0x100 and 0x838 before it
REGISTRY = (0x611e90, 0, 0x611ef4, 0x611ddd)
CAPTURE = {sc.JACK: 'ENTRY_2A94', sc.METER: 'ENTRY_2390'}    # gate_sidechain.asm's routines, by the primitive each enters
SHARED = ('SC_SEQ', 'SC_CAP', 'SC_ARM')
DB = [('displayType', 'db')]
# (slot, name, pid, type, min, max, default, meta) by display order; Threshold, Decay and Level are the Noise Gate's records.
PARAMS = ((1, 'Threshold', 5, 3, -96.0, 0.0, -48.0, DB + [('displayNameShort', 'Thresh')]),
          (2, 'LowThresh', 6, 3, -96.0, 0.0, -72.0, [('displayName', 'Low Thresh'), ('displayNameShort', 'Low Thr')] + DB),
          (3, 'Follow', 7, 3, 0.0, 1.0, 0.0, [('taper', 'linear'), ('displayType', 'percent')]),
          (4, 'Decay', 8, 3, 0.01, 1.0, 0.5, [('displayType', 'time'), ('units', 'sec')]),
          (5, 'Level', 9, 3, -60.0, 6.0, 0.0, DB),
          (6, sc.KNOB, 10, 1, 0, 0, 1, list(sc.META.items())))


def word(ty, v):
    return kit.f2u(v) if ty == 3 else int(v) & 0xffffffff


def gate_params():
    """PARAMS as the kit's add_model_entry3 and add_model_entry4 take them (kit.nam_params' form)."""
    out = []
    for slot, name, pid, ty, mn, mx, dflt, meta in PARAMS:
        raw = [0, 0, 0, ty, slot, word(ty, mn), word(ty, mx), word(ty, dflt)]
        out.append({'slot': slot, 'pid': pid, 'name': name, 'type': ty, 'op': kit.NAM_INPUT_OP[ty], 'raw': raw,
                    'meta': [(k, 7, v) for k, v in meta], 'state': name + 'State', 'default_word': raw[7]})
    return out


def routine(src, label):
    """The lines of src's routine at label, up to the next routine's label (capitals, as local labels are not) or section."""
    lines = src.split('\n')
    i = next(k for k, s in enumerate(lines) if s.startswith(label + ':'))
    j = next((k for k in range(i + 1, len(lines)) if re.match(r'[A-Z][A-Z0-9_]*:|\.section', lines[k])), len(lines))
    return '\n'.join(lines[i:j]).rstrip() + '\n'


def dsp_asm(dm, pm, shared=None, nxt=None):
    """adaptive_gate.asm with its code at pm. shared: gate_sidechain.asm's {SC_SEQ, SC_CAP, SC_ARM} addresses; else its own capture,
    its data at dm and gate_sidechain.asm's jack reader and meter routines after the kernel, handing on to nxt {primitive: process
    function} (the stock ones by default)."""
    src = open(ASM).read().replace('AG_PM_BASE', f'{pm:#x}')
    if shared is not None:
        for k in SHARED:
            src = src.replace(f'@{k}@', f'{shared[k]:#x}')
        return src
    nxt = nxt or {sc.JACK: sc.JACK_ORIG, sc.METER: sc.METER_ORIG}
    for k in SHARED:
        src = src.replace(f'@{k}@', k)
    own = open(sc.ASM).read()
    data = (f'.equ HALF, 0x3F000000\n.equ BLOCK, 16\n.equ ORIG_2A94, {nxt[sc.JACK]:#x}\n.equ ORIG_2390, {nxt[sc.METER]:#x}\n'
            f'.section dm {dm:#x}\nSC_SAVE: .space 9\nSC_ARM: .space 1\nSC_SEQ: .space 1\nSC_CAP: .space 16\n')
    return data + src + '\n' + ''.join(routine(own, CAPTURE[p]) for p in (sc.JACK, sc.METER))


def assembled(dm=nam_multi.B3, pm=nam_multi.NW3, shared=None, nxt=None):
    return pa.sasm.assemble(dsp_asm(dm, pm, shared, nxt), 'adaptive_gate.asm')


def dsp_size(beside=False):
    """(data words, instructions) of adaptive_gate.asm; beside, with HX_GATE_SC's capture (block3.BESIDE)."""
    secs, _ = assembled(shared=dict.fromkeys(SHARED, nam_multi.B3) if beside else None)
    return tuple(sum(len(s.words) for s in secs if s.kind == k) for k in ('dm', 'pm'))


def instance():
    return {'dm_words': 0x91, 'pm_words': 0x0d, 'sdram_words': 0}


def dsp_place(env=os.environ):
    """(DM base, PM base) of adaptive_gate.asm (tools/block3.py)."""
    return block3.place(FLAG, env)


def shared_capture(env=os.environ):
    """gate_sidechain.asm's {SC_SEQ, SC_CAP, SC_ARM} addresses in the build env describes, or None without HX_GATE_SC."""
    if not env.get(sc.FLAG):
        return None
    _, syms = pa.sasm.assemble(sc.dsp_asm(*block3.place(sc.FLAG, env)), 'gate_sidechain.asm')
    return {k: syms[k] for k in SHARED}


def kernel_ldr(e2_raw, env=os.environ, log=print):
    """The LDR blocks of adaptive_gate.asm at dsp_place(), of the primitive's registry row, its process function the kernel's
    CUSTOM_AMP_ENTRY, and without HX_GATE_SC of the rows of 0x2a94 and 0x2390 entering the kernel's copy of the capture."""
    dm, pm = dsp_place(env)
    shared = shared_capture(env)
    rows = {} if shared else {p: patch_diblend.registry_row(e2_raw, p) for p in CAPTURE}
    secs, syms = pa.sasm.assemble(dsp_asm(dm, pm, shared, {p: row[5] for p, (_, row) in rows.items()}),
                                  'adaptive_gate.asm')
    ldr = []
    for sec in secs:
        ldr += (pa.pack_init_l48 if sec.kind == 'pm' else pa.pack_init_l32)(sec.addr, sec.words)
        log(f"[+] Entry 2: Adaptive Gate {len(sec.words)} {'instructions' if sec.kind == 'pm' else 'words'} "
            f"@ {sec.kind.upper()} {sec.addr:#x}")
    entry = syms['CUSTOM_AMP_ENTRY']
    ldr += pa.pack_init_l32(PRIM[1], [PRIM[0], *REGISTRY, entry, 0x91, 0x0d])
    log(f"[+] Entry 2: primitive {PRIM[0]:#06x} @ {PRIM[1]:#x} -> kernel {entry:#x}")
    if shared:
        log(f"[+] Entry 2: Adaptive Gate reads Input Sidechain's capture at DM {shared['SC_CAP']:#x}")
    for p, (addr, row) in rows.items():
        if row[5] == syms[CAPTURE[p]]:
            raise SystemExit(f'{p:#x}: entered by the Adaptive Gate already')
        log(f"[+] Entry 2: {p:#x} now enters {syms[CAPTURE[p]]:#x}, which hands on to {row[5]:#x}")
        ldr += pa.pack_init_l32(addr, row[:5] + [syms[CAPTURE[p]]] + row[6:])
    return ldr, entry


def add_adaptive_gate(l6ia_bytes, env=os.environ, log=print, home=True):
    """The Adaptive Gate model and its kernel; home=False leaves Entry 3's strings and model table at the tail for the next
    add-model. Returns (new l6ia bytes, info dict)."""
    e0 = kit.get_entry_swapped(l6ia_bytes, 0)
    e3 = kit.get_entry_swapped(l6ia_bytes, 3)
    e4 = kit.get_entry_swapped(l6ia_bytes, 4)
    info = kit.parse_entry3_full(e3)
    if any(m['name'] == NAME for m in info['models']):
        raise SystemExit(f'{NAME} is already in this image')
    assert PRIM[0] not in kit.stock_prims_in_use(l6ia_bytes), f'primitive {PRIM[0]:#x} is in use'
    src = kit.find_model(info, CLONE)
    params = gate_params()

    hm = kit.find_model(info, HOST)
    w4 = struct.unpack('<%dI' % (len(e4) // 4), e4)
    width = kit.FX_HOST_COMPOSITES[kit.entry4_blob.top_type(kit.entry4_blob.blob(w4, hm['blob_index']))]
    assert width == 1
    kit.fx_source_check(e0, src, CATEGORY, width)
    new_e4, blob, comp = kit.add_model_entry4(e4, hm['blob_index'], params, PRIM[0], instance(), fx=True)
    log(f"[+] Entry 4: Adaptive Gate blob {blob} on composite {comp:#x} (primitive {PRIM[0]:#06x})")

    new_e3, model_id, _ = kit.add_model_entry3(e3, src, NAME, DISPLAY, blob, params, drop_meta=kit.FX_MODEL_META_DROP)
    m = kit.parse_entry3_full(new_e3)['models'][model_id]
    assert [(p['name'], p['slot'], p['type']) for p in m['params']] == [(p['name'], p['slot'], p['type']) for p in params]
    orphans = kit.pmap_slots_without_param(new_e4, blob, m['params'])
    assert not orphans, orphans
    if home:
        new_e3, _ = patch_comp.e3_add_strings(new_e3, [], home=True)
    log(f"[+] Entry 3: {NAME} ({DISPLAY}) = model {model_id}, blob {blob}; {len(new_e3):#x} bytes")

    new_e0, pid, cost, _ = kit.add_model_entry0(
        e0, src['words'][2], m['words'][2], DISPLAY, preset_id=PRESET_ID, dsp_cost=DSP_COST, n_params=len(params), fx=True)
    log(f"[+] Entry 0: preset_id {pid}, dsp_cost {cost}, Dynamics > Mono")

    entries = l6ia.parse(l6ia_bytes)
    e2_raw = l6ia_bytes[entries[2]['payload_off']: entries[2]['payload_off'] + entries[2]['payload_len']]
    e2_raw, _ = kit.expand_sharc_blob0_buffer(e2_raw)
    ldr, entry = kernel_ldr(e2_raw, env, log)
    e2_raw = pa.inject_sharc_ldr_blocks(e2_raw, ldr)
    out, _, _ = l6ia.rebuild_archive(l6ia_bytes, {0: bytes(new_e0), 2: l6ia.swap32(e2_raw), 3: new_e3, 4: new_e4})
    return out, {'model_id': model_id, 'blob': blob, 'composite': comp, 'preset_id': pid, 'entry': entry,
                 'place': dsp_place(env), 'params': params}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input')
    ap.add_argument('output')
    ap.add_argument('--donor', help='Stock .hxf of the unit, when input is a raw L6IA and output a .hxf')
    args = ap.parse_args()
    l6ia_bytes, is_hxf = kit.load_l6ia_from_any(args.input)
    out, _ = add_adaptive_gate(l6ia_bytes, home=not (os.environ.get('HX_MIDI_BLOCK') or os.environ.get('HX_PHONES_BLOCK')))
    kit.save_l6ia_to_any(out, args.output, donor_hxf=args.input if is_hxf else args.donor)
    print(f"[+] Wrote {args.output}")


if __name__ == '__main__':
    main()

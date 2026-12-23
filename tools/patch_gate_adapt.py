#!/usr/bin/env python3
"""patch_gate_adapt.py - Adapt on the Noise Gate block: its threshold follows the playing level, with Input Sidechain.

usage: patch_gate_adapt.py <in .hxf | L6IA> <out .hxf | L6IA> [--donor stock.hxf]

The Noise Gate (mono and stereo) gets two knobs after its own: Input Sidechain, as tools/patch_sidechain.py gives it, and Adapt
(0..100 %, 0 by default: the stock gate). Turned up, the gate's threshold follows what is played, Adapt / 4 of the playing level
(15 dB under it at 70 %), never under the Threshold knob, and below it the gate cuts more steeply than stock; after a loud note it
starts closing at once, and a clear pick opens it at once (src/sharc/gate_adapt.asm has the law). So the knob sets the floor for
silence, and loud playing gets a tighter gate. Input Sidechain comes with it, so its knob keeps its slot in every build that has
Adapt. gate_adapt.asm wraps the gate core, primitive 0x2720, in place of gate_sidechain.asm's ENTRY_2720 and CTRL_2720, with that
file's jack reader and meter wrappers (ENTRY_2A94, ENTRY_2390) appended:
  Entry 2: gate_adapt.asm in Block 3 where tools/block3.py places it (dsp_place), but for its control function CTRL_2720, which goes
           where gate_sidechain.asm's does (block3.STOCK_PM); 0x2720's process, control and init functions and the process
           functions of 0x2a94 and 0x2390 entering it.
  Entry 4: each Noise Gate blob gets both knobs' input nodes, root defaults and writers to each of its cores as pids SC_PID and
           SC_PID + 1.
  Entry 3: Input Sidechain's records, as tools/patch_sidechain.py makes them, and Adapt's, the Megaphone's Mix (0..1, in percent).
  Entry 0: each Noise Gate's UI Model Info Table row counts both knobs, and its Static Model Table cost rises by AD_COST a core.
build.py runs it in tools/patch_sidechain.py's place, after tools/patch_gate.py and before tools/patch_comp.py.
"""
import argparse
import os
import re
import struct

import block3
import patch_amp as pa
import patch_comp as pc
import patch_gate as pg
import patch_sidechain as sc
import nam_multi

FLAG = 'HX_GATE_ADAPT'
ASM = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src', 'sharc', 'gate_adapt.asm')
CAPTURE = ('ENTRY_2A94', 'ENTRY_2390')  # gate_sidechain.asm's routines this takes as they are
KNOB = 'Adapt'
MIX_SRC = ('HD2_DistMegaphoneMono', 'Mix')     # float 0..1, shown in percent
META = {'taper': 'linear', 'displayType': 'percent'}
AD_PID = sc.SC_PID + 1              # gate_adapt.asm's: Adapt
ORIG_INIT = 0x614c71                # the gate core's stock init function, which INIT_2720 enters first
AD_COST = 20                        # a core: 130 instructions over the core's 132 in ssim, ~200 cycles [hypothesis: cycles not measured]


def routine(src, label):
    """The lines of src's routine at label, up to the next routine's label (capitals, as local labels are not) or section."""
    lines = src.split('\n')
    i = next(k for k, s in enumerate(lines) if s.startswith(label + ':'))
    j = next((k for k in range(i + 1, len(lines)) if re.match(r'[A-Z][A-Z0-9_]*:|\.section', lines[k])), len(lines))
    return '\n'.join(lines[i:j]).rstrip() + '\n'


def dsp_asm(dm, pm):
    """gate_adapt.asm with its data at dm and its code at pm, CTRL_2720 at block3.STOCK_PM's, gate_sidechain.asm's CAPTURE after it."""
    own = open(sc.ASM).read()
    return (open(ASM).read().replace('SC_DM_BASE', f'{dm:#x}').replace('SC_PM_BASE', f'{pm:#x}')
            .replace('SC_CTRL_PM', f'{block3.stock_pm(sc.FLAG):#x}') + '\n' + '\n'.join(routine(own, r) for r in CAPTURE))


def dsp_size():
    """(data words, instructions) of gate_adapt.asm in Block 3."""
    secs, _ = pa.sasm.assemble(dsp_asm(nam_multi.B3, nam_multi.NW3), 'gate_adapt.asm')
    return block3.in_room(sc.FLAG, secs)


def dsp_place():
    """(DM base, PM base) of gate_adapt.asm (tools/block3.py)."""
    return block3.place(FLAG)


def patch_dsp(l6ia_bytes, log=print):
    """Entry 2: gate_adapt.asm at dsp_place(), and the core's process, control and init functions and the jack reader's and the
    meter's process functions entering it."""
    dm, pm = dsp_place()
    secs, syms = pa.sasm.assemble(dsp_asm(dm, pm), 'gate_adapt.asm')
    entries = pa.l6ia.parse(l6ia_bytes)
    e2 = l6ia_bytes[entries[2]['payload_off']: entries[2]['payload_off'] + entries[2]['payload_len']]
    block3.check_stock_pm(sc.FLAG, e2, secs)
    ldr = []
    for sec in secs:
        ldr += (pa.pack_init_l48 if sec.kind == 'pm' else pa.pack_init_l32)(sec.addr, sec.words)
        log(f"[+] Entry 2: adaptive gate {len(sec.words)} {'instructions' if sec.kind == 'pm' else 'words'} "
            f"@ {sec.kind.upper()} {sec.addr:#x}")
    core = pa.wrap_primitive(e2, f'{sc.CORE:#x}:{sc.ORIG:#x}', syms['ENTRY_2720'], (sc.ORIG_CTRL, syms['CTRL_2720']))
    assert core[0:2] == [4, 8] and core[4] == ORIG_INIT
    core[4] = syms['INIT_2720']
    ldr += core
    ldr += pa.wrap_primitive(e2, f'{sc.JACK:#x}:{sc.JACK_ORIG:#x}', syms['ENTRY_2A94'])
    ldr += pa.wrap_primitive(e2, f'{sc.METER:#x}:{sc.METER_ORIG:#x}', syms['ENTRY_2390'])
    new, _, _ = pa.l6ia.rebuild_archive(l6ia_bytes, {2: pa.l6ia.swap32(pa.inject_sharc_ldr_blocks(e2, ldr))})
    return new


def knob_records(info):
    """Both knobs as patch_gate.e3_add_gate takes them: Input Sidechain's, then Adapt's (MIX_SRC's record, default 0)."""
    src = next(p for p in pa.find_model(info, MIX_SRC[0])['params'] if p['name'] == MIX_SRC[1])
    return [sc.knob_record(info), (KNOB, None, dict(src, default=0.0, meta=dict(META)))]


def patch_adapt(l6ia_bytes, models=sc.MODELS, log=print):
    e0 = pa.get_entry_swapped(l6ia_bytes, 0)
    e3 = pa.get_entry_swapped(l6ia_bytes, 3)
    e4 = pa.get_entry_swapped(l6ia_bytes, 4)
    before, before_e3 = pa.parse_entry3_full(e3), e3
    knobs = knob_records(before)
    e3, S = pc.e3_add_strings(e3, [s for name, _, _ in knobs for s in (name, name + 'State')] +
                              [s for _, _, src in knobs for kv in src['meta'].items() for s in kv])
    assert pc.models_view(before) == pc.models_view(pa.parse_entry3_full(e3)), 'the string section move changed a model'
    assert pc.slot_lists(before_e3) == pc.slot_lists(e3), 'the string section move changed a slot list'
    defaults = [(name, None, src['default'], src['type']) for name, _, src in knobs]
    b0 = pa.entry4_blob.blob(struct.unpack('<%dI' % (len(e4) // 4), e4), 0)
    for name in models:
        m = pa.find_model(pa.parse_entry3_full(e3), name)
        b = pa.entry4_blob.blob(struct.unpack('<%dI' % (len(e4) // 4), e4), m['blob_index'])
        cores = sc.core_slots(b0, pa.entry4_blob.top_type(b))
        e3, first, old = pg.e3_add_gate(e3, name, S, knobs)
        e4 = pc.e4_replace_blob(e4, m['blob_index'], pg.blob_add_gate(b, first, cores, defaults, pid=sc.SC_PID))
        e0 = pc.e0_set_param_counts(e0, m['words'][2], old, old + len(knobs))
        e0, cost = pg.e0_add_cost(e0, m['words'][2], AD_COST * len(cores))
        chk = pa.parse_entry3_full(e3)['models'][m['idx']]
        assert [p['slot'] for p in chk['params']] == list(range(1, old + 1 + len(knobs)))
        assert not pa.pmap_slots_without_param(e4, m['blob_index'], chk['params'])
        log(f"[+] {name}: Input Sidechain and Adapt on slots {first}..{first + 1} to {len(cores)} core(s), "
            f"DSP cost {cost} -> {cost + AD_COST * len(cores)}")
    new, _, _ = pa.l6ia.rebuild_archive(l6ia_bytes, {0: e0, 3: e3, 4: e4})
    return new


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input', help='.hxf or L6IA')
    ap.add_argument('output')
    ap.add_argument('--donor', help='Stock .hxf of the unit, when input is a raw L6IA and output a .hxf')
    a = ap.parse_args()
    data, is_hxf = pa.load_l6ia_from_any(a.input)
    pa.save_l6ia_to_any(patch_adapt(patch_dsp(data)), a.output, donor_hxf=a.input if is_hxf else a.donor)
    print(f'[+] Wrote {a.output}')


if __name__ == '__main__':
    main()

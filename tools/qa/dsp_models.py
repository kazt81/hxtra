#!/usr/bin/env python3
"""dsp_models.py - every model's preset block from your own stock firmware, for tools/qa/dsp_sweep.py.

    HX_STOMP_HXF=/path/to/HX_Stomp_v3.80.0_0x103966115.hxf python tools/qa/dsp_models.py [OUT]

OUT (default build/dsp-models, dsp_sweep.py's MODELS_DIR) gets three files, all read from the .hxf HX_STOMP_HXF names and
nothing else: no firmware table is kept in this repository.
- models.json: each Entry 0 Table 1 model (its preset ID pid, name, declared cost), its browser items' kinds, and whether
  hx_ctl.set_model builds it today with a block layout the firmware's tables agree with, with no kind given (nokind: the
  kind and values of a factory preset's block) and with its browser kind given (withkind);
- records.json: the block for each model from the firmware tables alone (Entry 0 Table 2, the browser lists, Entry 3's
  parameters at their defaults; a WithPan cab as the dual cab of two of itself, its only browser item), its knob ranges,
  and what it counts against in a preset (amps and preamps, legacy cab units, cab and IR units, the looper);
- hidden.json: the same for the models the HX Stomp's browser does not list but a preset can hold, loopers left out, with
  their kind as HIDDEN_KIND gives it. The unit empties its edit buffer on 577, 586, 587 and 606 (seen on one unit).

Every factory preset block is made again from its model, kind and second model, and its layout (kind, IDs, counts, value
types) compared: main() prints how many agree.
"""
import collections
import copy
import json
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools')]
import hx_ctl  # noqa: E402
import kit_patch_amp as kit  # noqa: E402

OUT = os.path.join(ROOT, 'build', 'dsp-models')
EXTRA_KINDS = {8, 9, 15, 16}        # factory blocks of these kinds carry one value past presetParamCount
PY_TYPE = {1: bool, 2: int, 3: float}
NOT_A_SLOT = {'input', 'output', 'split', 'join'}
HELIX_PORTS = re.compile(r'HD2_(FXLoop|Send|Return)(Mono[34]|Stereo3_4)$')
HALF_KIND = {33: 31, 32: 31, 18: 15, 16: 15}          # the cab half's layout: new cab (no extra) or legacy (+mic)
UNSEEN_EXTRA = {2, 3, 6, 10, 13, 19, 20, 21, 26, 29}   # kinds with no factory block: their extra value is not checked
LOOPER = 22
# The kinds of the models with no HX Stomp browser item (their nearest listed sibling's; the XL lists the 6 Switch Looper)
HIDDEN_KIND = {
    'HD2_LooperMono': (LOOPER, 'the XL browser item'), 'HD2_LooperStereo': (LOOPER, 'the XL browser item'),
    'HD2_CompressorTransientShaperMono': (1, 'dynamics'),
    'HD2_CompressorTransientShaperStereo': (1, 'dynamics'),
    'HD2_DelayVintageDigitalMono': (8, 'delay (Vintage Digital V2 is listed)'),
    'HD2_DelayVintageDigitalStereo': (8, 'delay (Vintage Digital V2 is listed)'),
    'HD2_PreampLine62204Mod': (17, 'preamp'),
    'HD2_ReverbDlxRoomStereo': (8, 'reverb'),
    'ShufflingDelayMono_Victoria': (8, 'delay, as the firmware lays it out (12 values and trails)'),
    'ShufflingDelayStereo_Victoria': (8, 'delay, as the firmware lays it out (12 values and trails)'),
    'ShufflingLooperMono_Victoria': (LOOPER, 'looper'),
    'ShufflingLooperStereo_Victoria': (LOOPER, 'looper'),
    'L6SPB_12String': (24, 'pitch, as Poly Pitch (a guess)'),
    'L6SPB_PolyBassWham': (1, 'as its browser sibling Poly Wham (a guess)'),
    'L6SPB_InfSustain': (24, 'pitch, as Poly Sustain'),
}


def say(*a):
    os.write(2, (' '.join(str(x) for x in a) + '\n').encode())


# ---- the firmware's tables ------------------------------------------------------------------------------------------
def tables(hxf):
    """Entry 0 Table 1, Table 2 and the browser lists, Entry 3's models and Entry 12's factory block lists of the .hxf."""
    l6, _ = kit.load_l6ia_from_any(hxf)
    e0 = bytes(kit.get_entry_swapped(l6, 0))
    e3 = bytes(kit.get_entry_swapped(l6, 3))
    segs = kit._parse_e0_segments(e0)
    A = kit.e0_device(segs)

    def vr(va, n):
        fo = kit._e0_vaddr_to_foff(segs, va, n)
        return e0[fo:fo + n]

    def vu32(va):
        return struct.unpack('<I', vr(va, 4))[0]

    info = kit.parse_entry3_full(e3)
    t1a = vu32(A.TAB1_BASE_PTRS[0])
    _, t1n = kit._decode_thumb_movw(vr(A.TAB1_CNT_INSN, 4))
    t1 = [struct.unpack('<IHHI', vr(t1a + 12 * i, 12)) for i in range(t1n)]
    t2a = vu32(A.TAB2_BASE_PTR)
    _, t2n = kit._decode_thumb_movw(vr(A.TAB2_CNT_INSN, 4))
    t2 = [vr(t2a + 44 * i, 44) for i in range(t2n)]
    blists = {}
    for idx in range(kit.E0_BLIST_SLOTS):
        lp, lc = vu32(A.BLIST_PTR_TAB + 4 * idx), vu32(A.BLIST_CNT_TAB + 4 * idx)
        if not lp or not lc:
            continue
        items = []
        for k in range(lc):
            it = vr(lp + 48 * k, 48)
            btype, m_idx, c_idx, _ = struct.unpack_from('<IIiH', it, 0)
            items.append(dict(kind=btype, ni=m_idx, ci=c_idx))
        blists[(idx // 4, idx % 4)] = items
    models = []
    for m in info['models']:
        models.append(dict(ni=m['words'][2], name=m['name'], meta=m['meta'],
                           params=[dict(name=p['name'], type=p['type'], min=p['min'], max=p['max'], default=p['default'],
                                        raw=struct.unpack_from('<5I3i', e3, p['off'])) for p in m['params']]))
    return dict(t1=t1, t2=t2, blists=blists, models=models, strings=info['strings'],
                factory=hx_ctl._factory_block_lists(hxf))


class FW:
    """A model's block layout from the firmware alone, by preset ID."""

    def __init__(self, d):
        self.d = d
        S = d['strings']
        self.t1 = {r[1]: dict(ni=r[0], name=S[r[0]], cost=r[3]) for r in d['t1']}
        self.pid_of_ni = {r[0]: r[1] for r in d['t1']}
        self.t2 = {struct.unpack_from('<I', r, 0)[0]: r for r in d['t2']}
        self.e3 = {m['ni']: m for m in d['models']}
        self.items = collections.defaultdict(list)      # pid -> [(kind, second pid or None)]
        for its in d['blists'].values():
            for it in its:
                second = self.pid_of_ni[it['ci']] if it['ci'] != -1 else None
                self.items[self.pid_of_ni[it['ni']]].append((it['kind'], second))

    def counts(self, pid):
        """displayParamCount, presetParamCount, all."""
        return struct.unpack_from('<3I', self.t2[self.t1[pid]['ni']], 24)

    def t2cat(self, pid):
        r = self.t2[self.t1[pid]['ni']]
        return r[21], r[22]

    def params(self, pid):
        return self.e3[self.t1[pid]['ni']]['params']

    def single_kinds(self, pid):
        return sorted({k for k, sec in self.items.get(pid, ()) if sec is None})

    def pair_kinds(self, pid):
        return sorted({k for k, sec in self.items.get(pid, ()) if sec is not None})

    def expected(self, pid, kind):
        """(n values, key 3, [python type per stored value]) for a single-model block of this kind."""
        _, ppc, _ = self.counts(pid)
        types = [PY_TYPE.get(p['type']) for p in self.params(pid)[:ppc]]
        if kind in EXTRA_KINDS:
            types.append(int if kind in (15, 16) else bool)
        return ppc + (kind in EXTRA_KINDS), ppc, types

    def check_body(self, pid, body, kind=None):
        """[] when a single-model block body matches the firmware's layout, else the reasons."""
        kind = body[9] if kind is None else kind
        n, k3, types = self.expected(pid, kind)
        v = body[11]
        why = []
        if v[2] != len(v[4]):
            why.append('key2 %d != len %d' % (v[2], len(v[4])))
        if len(v[4]) != n:
            why.append('len %d != expected %d' % (len(v[4]), n))
        if v[3] != k3:
            why.append('key3 %d != %d' % (v[3], k3))
        for i, (x, t) in enumerate(zip(v[4], types)):
            if t is None:
                why.append('param %d has type %s' % (i, self.params(pid)[i]['type']))
            elif (t is float and isinstance(x, bool) or t is not float and type(x) is not t) \
                    and not (t is float and isinstance(x, int) and not isinstance(x, bool)):
                why.append('value %d %r is not %s' % (i, x, t.__name__))
        return why

    def ranges(self, pid, kind):
        """[(name, type, min, max, default)] of the stored values, the extra value last."""
        _, ppc, _ = self.counts(pid)
        out = []
        for p in self.params(pid)[:ppc]:
            t = p['type']
            if t == 3:
                out.append((p['name'], 'float', p['min'], p['max'], p['default']))
            elif t == 2:
                mn, mx, df = p['raw'][5:8]
                out.append((p['name'], 'int', mn, mx, df))
            elif t == 1:
                out.append((p['name'], 'bool', 0, 1, int(p['raw'][7] != 0)))
            else:
                out.append((p['name'], 'type%d' % t, None, None, None))
        if kind in (8, 9):
            out.append(('(extra: trails)', 'bool', 0, 1, 0))
        elif kind in (15, 16):
            out.append(('(extra: mic)', 'int', 0, 15, 0))
        return out

    def body(self, pid, kind, values=None, second=None, enabled=True):
        """A preset block body (type-6 record) for model pid of this kind, second its cab half's model."""
        vals = values if values is not None else values_from(self.ranges(pid, kind))
        b = {24: {23: second is not None, 25: pid, 26: second if second is not None else -1}, 9: kind, 10: bool(enabled),
             11: {2: len(vals), 3: self.counts(pid)[1], 4: vals}, 12: {2: 0, 3: 0, 4: []}}
        if second is not None:
            hv = values_from(self.ranges(second, HALF_KIND[kind]))
            b[12] = {2: len(hv), 3: self.counts(second)[1], 4: hv}
        return b

    def record(self, pid, kind, second=None):
        """The grid entry {19: type, 20: body}: a looper a type-7 record {8: pid, 9: 22, 10: on, 7: values}, any other
        block type 6."""
        if kind == LOOPER:
            vals = values_from(self.ranges(pid, kind))
            return {19: 7, 20: {8: pid, 9: LOOPER, 10: True, 7: {2: len(vals), 3: self.counts(pid)[1], 4: vals}}}
        return {19: 6, 20: self.body(pid, kind, second=second)}


def values_from(rs, pick='default'):
    vals = []
    for _, t, mn, mx, df in rs:
        v = {'default': df, 'min': mn, 'max': mx}[pick]
        vals.append(bool(v) if t == 'bool' else int(v) if t == 'int' else float(v))
    return vals


def counts_against(kind):
    """What a block of this kind counts against in a preset: the firmware takes at most 2 amps and preamps, 2 legacy cab
    units, 2 cab and IR units (a dual cab 2) and 1 looper."""
    return dict(amps={17: 1, 18: 1, 33: 1}.get(kind, 0), legacy_cab_units={15: 1, 16: 2, 18: 1}.get(kind, 0),
                cab_ir_units={19: 1, 31: 1, 33: 1, 20: 2, 21: 2, 32: 2}.get(kind, 0), looper=int(kind == LOOPER))


def shape(b):
    """What must match between two bodies: kinds, IDs, counts and value types."""
    def ty(v):
        return 'b' if isinstance(v, bool) else 'i' if isinstance(v, int) else 'f'
    return (b[9], b[24][23], b[24][25], b[24][26], b[11][2], b[11][3], tuple(map(ty, b[11][4])),
            b[12][2], b[12][3], tuple(map(ty, b[12][4])))


def check_factory(F):
    """Counter {shape equal: n} of every factory block made again from its model, kind and second model."""
    c = collections.Counter()
    for bl in F.d['factory']:
        for e in bl:
            fb = e.get(20) if isinstance(e, dict) else None
            if isinstance(fb, dict) and isinstance(fb.get(24), dict):
                g = F.body(fb[24][25], fb[9], second=fb[24][26] if fb[24][23] else None)
                c[shape(g) == shape(fb)] += 1
    return c


# ---- the three files -----------------------------------------------------------------------------------------------
def route(F, pid):
    name = F.t1[pid]['name']
    sk, pairs = F.single_kinds(pid), F.pair_kinds(pid)
    if F.e3[F.t1[pid]['ni']]['meta'].get('category') in NOT_A_SLOT:
        return dict(route='not-a-slot-block', kind=None)
    if HELIX_PORTS.match(name):
        return dict(route='hidden-helix-port', kind=None)      # FX Loop, Send, Return 3/4: the HX Stomp has no such port
    if sk:
        return dict(route='browser-single', kind=sk[0], second=None)
    if pairs:                                                   # a WithPan cab: only as a dual cab of two of itself
        return dict(route='browser-dual-only', kind=pairs[0], second=pid)
    return dict(route='no-browser-item', kind=None, second=None)


def records(F):
    rows = []
    for pid in sorted(F.t1):
        r = route(F, pid)
        r.update(pid=pid, name=F.t1[pid]['name'], cost=F.t1[pid]['cost'])
        if r['kind'] is not None:
            r['record'] = F.record(pid, r['kind'], second=r.get('second'))
            r['extra_unverified'] = r['kind'] in UNSEEN_EXTRA
            r['ranges'] = F.ranges(pid, r['kind'])
            r['counts_against'] = counts_against(r['kind'])
        rows.append(r)
    return rows


def hidden(F):
    rows = []
    for pid in sorted(F.t1):
        name = F.t1[pid]['name']
        if route(F, pid)['route'] != 'no-browser-item' or name not in HIDDEN_KIND:
            continue
        kind, why = HIDDEN_KIND[name]
        if kind == LOOPER:
            continue
        rows.append({'pid': pid, 'name': name, 'cost': F.t1[pid]['cost'], 'route': 'hidden', 'kind': kind,
                     'kind_note': why, 'record': F.record(pid, kind), 'counts_against': counts_against(kind)})
    return rows


def models(F):
    empty = copy.deepcopy(F.d['factory'][0])
    for i in hx_ctl.PATH_A_SLOTS + hx_ctl.PATH_B_SLOTS:
        empty[i] = {19: hx_ctl.EMPTY_TYPE, 20: None}
    in_factory = set()
    for bl in F.d['factory']:
        for e in bl:
            b = e.get(20) if isinstance(e, dict) else None
            if isinstance(b, dict) and isinstance(b.get(24), dict) and b[24].get(26, -1) == -1:
                in_factory.add(b[24].get(25))

    def built(pid, kind=None):
        sec = {0: {22: copy.deepcopy(empty)}}
        try:
            hx_ctl.set_model(sec, 0, 0, pid, kind=kind, clear_after=True, clear_path_b=True)
        except hx_ctl.HxError as e:
            return None, str(e)
        body = hx_ctl.blocks(sec)[1][20]
        two = bool(body[24][23])
        src = 'cab-template' if two else 'factory' if pid in in_factory else \
            'known' if pid in hx_ctl.KNOWN_KIND or pid in hx_ctl.KNOWN_PARAMS else 'kind_params'
        why = [] if two else F.check_body(pid, body)
        return dict(kind=body[9], src=src, two_model=two, second=body[24][26], ok=not why, why=why), None

    rows = []
    for pid in sorted(F.t1):
        sk = F.single_kinds(pid)
        r = dict(pid=pid, name=F.t1[pid]['name'], cost=F.t1[pid]['cost'], browser_single_kinds=sk,
                 browser_pair_kinds=F.pair_kinds(pid), t2cat=F.t2cat(pid), counts=F.counts(pid))
        r['nokind'], err = built(pid)
        if err:
            r['nokind_err'] = err
        r['withkind'] = None
        if sk:
            r['withkind'], err = built(pid, kind=sk[0])
            if err:
                r['withkind_err'] = err
        rows.append(r)
    return rows


def write(out, hxf):
    F = FW(tables(hxf))
    os.makedirs(out, exist_ok=True)
    files = {'models.json': models(F), 'records.json': records(F), 'hidden.json': hidden(F)}
    for name, rows in files.items():
        with open(os.path.join(out, name), 'w') as f:
            json.dump(rows, f, indent=1, default=str)
    return F, files


def main(argv=None):
    out = (argv if argv is not None else sys.argv[1:])[:1] or [OUT]
    hxf = os.environ.get('HX_STOMP_HXF')
    if not hxf or not os.path.exists(hxf):
        sys.exit('set HX_STOMP_HXF to your stock HX Stomp 3.80.0 .hxf')
    F, files = write(out[0], hxf)
    say('factory blocks made again from the firmware tables, layout equal:', dict(check_factory(F)))
    say(dict(collections.Counter(r['route'] for r in files['records.json'])), f'hidden {len(files["hidden.json"])}')
    say(f'wrote {", ".join(files)} in {out[0]}')


if __name__ == '__main__':
    main()

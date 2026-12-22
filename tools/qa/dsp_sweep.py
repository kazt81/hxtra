#!/usr/bin/env python3
"""dsp_sweep.py - what blocks really cost, k copies at a time, on an HX Stomp running a DSP Watch build (HX_DSP_WATCH=1).

    export HX_STOMP_HXF=/path/to/HX_Stomp_v3.80.0_0x103966115.hxf                         # your own stock firmware
    python tools/qa/dsp_models.py                                                          # build/dsp-models; no unit
    python tools/qa/dsp_sweep.py plan OUT [--set a|cabs|a+cabs] [--models 238,248,...]     # OUT/plan.json; no unit
    python tools/qa/dsp_sweep.py run OUT --boot LABEL [--minutes 45]
    python tools/qa/dsp_sweep.py report OUT                                                # OUT/results.json, .md
    python tools/qa/dsp_sweep.py tw OUT --boot LABEL [--sweep SWEEP_OUT] [--levels 95,97,98.5] [--rewrites 9]
    python tools/qa/dsp_costs.py COSTS.csv OUT [OUT ...] [--his HIS.csv]                  # a cost a model, rule D

The unit is the one HX Stomp on USB (tools/qa/hx_unit.py), running the build from RAM (tools/hxf_ram.py) or installed, its
Input and outputs on USB; build/soak_mac must be built (tools/qa/soak_run.py). LABEL names the unit's boot: give a new one
after each reboot, as a boot takes about MAX_WRITES preset writes.

A point is a preset written into preset SLOT's edit buffer (tools/qa/dsp_hold.py: that preset as the unit holds it, its
Input on USB 5/6): a Gain at 0 dB at path A's first position, then k copies of one model, path B and the positions after
cleared. The base point is the Gain alone.
A whole-preset point (plan --presets FILE: [{id, blocks, limit, load_limit, predicted, note}], blocks a grid in
hx_ctl.to_json form) writes its grid in place of the base's; it stops the run past its own limits and is not a base.
probe {model, k} makes it measure a model the table lacks (k copies: per_copy_max and load_per_copy from the run's last
base); uses {model: copies} and assumed {model: points a copy} move its prediction by what an earlier probe of each
model measured over the assumed cost; it is skipped where that passes max_predicted (default its limit).
A knob point (plan points with values and knobs: plan --knobs) writes its k copies with the values list values in place
of the model's own, for the cost at a knob setting (knobs names it: min, max); its copies are planned at no less than
the estimate a copy, as another setting of the model may cost more than the points measured before, and its cost row
says its knobs.
plan: per model, k so the copies add about TARGET points by the estimate EST x the declared cost (Table 1 / 100), within
the model's limit (LIMIT; LIMIT_TIGHT for a cab or a pitch block) and the firmware's per-preset counters (USES_MAX); a
k=1 point first when k > 1 and a copy is estimated at LINEAR_MIN points or more (Δ(k)/k against Δ(1)). Every point is
built once offline, so a model set_model cannot place fails here and not on the unit.
run: one Soak (tools/qa/soak_run.py) for the whole run, playing OUT/signal.f32 at LEVEL 1: PHASES, PHASE_S each, looped
(pluck: a synthesized plucked string, not a guitar). The plan's points go in order, each written in a short hx_ctl
session inside the Soak (audio and MIDI keep running; the unit's reports bunch while the session is open), then held for
one loop from the first phase edge SETTLE s after the session. Reports are placed at their snapshot by the unit's tick
(snapped), as those held back by the session come bunched after it. A base point opens the run, follows every BASE_EVERY
points and closes it. Each point appends a line to OUT/points.jsonl (one write each, but a skipped point); a rerun goes
on with the first plan point not there (a point that stopped a run only with --redo). A run stops at the first lost
block in any report since the last point, a report gap, a write that fails or reads back other blocks, a point whose
steady maximum passes its limit, MAX_WRITES writes in the boot (--boot labels it; counted from points.jsonl and
tw.jsonl; the unit has passed 41 a boot) or --minutes; OUT/runs.jsonl gets its record however it ends. Before each write
the point's load is predicted from the last base and the model's cost (measured if a point has it, else the estimate);
the plan's k drops only while the prediction passes the limit, so every write goes from and to a preset under it.
report: per point and phase the median and max of the per-second graph maximum (gmax, % of a block); the base's per
phase (the base points before and after it in the run); each model's cost a copy per phase, its worst phase, its tail
(max - median, beyond the base's) and the write's transient (the highest report from the preset's going to the unit to
the hold, against the higher of this point's and the last point's steady max); the lost blocks; the ladder's combos
against the sum of the costs; and, for 1 to 16 blocks, the heaviest preset the 9000 cap admits from the models measured
(an upper bound).
tw: where a preset write starts to stop the unit (writes started over 100% stopped the M4, one into 93% did not). Path A
as tools/qa/dsp_hold.py's ladder, without a Gain: the four springs, then up to four light blocks (TW_FILL) chosen by the
sweep's sine costs (SWEEP_OUT/results.json, SWEEP_OUT OUT unless given) so the per-second gmax max comes to each level
in turn; a 751 Hz sine at -12 dBFS. At each level the preset is written once (again, once, when its max lands more than
TW_TOLERANCE off), then written again --rewrites times, each held TW_HOLD s: the write's highest report and lost blocks,
the hold's, whether the reports kept coming and the unit answered. Stops at the first write the unit stops answering in
(it then stays stopped until a power cycle), at lost blocks in any report since the last write (the level reaches past
100%), or when soak_mac ends (that is not the unit). It refuses to start when the boot's writes (OUT's and SWEEP_OUT's
points.jsonl and tw.jsonl) leave too few for its levels. Each write a line in OUT/tw.jsonl.
Nothing is saved: the stored preset in SLOT stays as it was.
"""
import argparse
import copy
import itertools
import json
import math
import os
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools')]
import dsp_hold as st  # noqa: E402
import hx_ctl  # noqa: E402

MODELS_DIR = os.environ.get('HX_DSP_MODELS') or os.path.join(ROOT, 'build', 'dsp-models')   # tools/qa/dsp_models.py's
MODELS = os.path.join(MODELS_DIR, 'models.json')
RECORDS = os.path.join(MODELS_DIR, 'records.json')     # firmware-default blocks
HIDDEN = os.path.join(MODELS_DIR, 'hidden.json')       # no browser item
RATE = 48000
PHASE_S = 10
PHASES = ('silence', 'sine', 'noise-12', 'noise-3', 'pluck')
LOOP_S = PHASE_S * len(PHASES)
REPORT_S = 1.1              # a report covers about the second before its first CC came (dtick ~105k of a ~100 kHz timer)
DTICK_HZ = 100000
TAIL_S = 1.5                # waited after a point's hold for its last reports
DTICK_LAG = 15_000_000      # its snapshot to its first CC's coming, the unit's MIDI flowing (the next 10 ms tick)
MARGIN_S = 0.3              # around a report's span, for MIDI latency and the unit's audio latency
SETTLE = 3.0
REPORT_GAP = 15.0           # soak_run's report gap: an hx_ctl session holds the unit's MIDI back for its few seconds
BASE_EVERY = 8
MAX_WRITES = 38
TARGET = 8.0
EST = 1.5
LINEAR_MIN = 3.0
LIMIT = 85.0
LIMIT_TIGHT = 75.0
KMAX = 7                    # path A's 8 positions, the Gain in the first
USES = ('amps', 'legacy_cab_units', 'cab_ir_units', 'looper')   # the firmware's per-preset counters (dsp_models); a dual
USES_MAX = (2, 2, 2, 1)     # cab takes two units. The unit keeps an empty edit buffer on a preset over one of them
IO_KINDS = frozenset((*range(2, 8), *range(9, 15), *range(25, 30)))   # Send, Return, FX Loop: four FX Loop 1 were refused
HEAVY = 2000                # a declared cost from which one copy is enough
CAB = 31
CAP_BLOCKS = 7500           # 9000 - 1500: what the stock cap leaves the blocks (the meter's 75)
BASE_PCT = 22.0             # the Gain-only preset's per-second gmax, measured 21.4-22.6
# The models docs/research/STOCK_BITEXACT_OPT.md's two cost sweeps measured more than 25% above their declared cost (15 in
# the first, 23 in the second), less six cabs the first did not name: 29 models, 711 and 795 the two cabs the second named.
SET_A = (238, 248, 393, 167, 179, 295, 182, 183, 296, 299, 85, 348, 404, 489, 98, 388, 501, 120, 124, 129, 269,
         493, 76, 81, 389, 391, 132, 711, 795)
PLAN = 'plan.json'
TW = 'tw.jsonl'
POINTS = 'points.jsonl'
RUNS = 'runs.jsonl'
SIGNAL = 'signal.f32'


def say(*a):
    os.write(2, (' '.join(str(x) for x in a) + '\n').encode())


def pct(gmax):
    return gmax * 16 / st.P * 100


# ---- the plan -----------------------------------------------------------------------------------------------------
def model_table(path=MODELS, records=RECORDS, hidden=HIDDEN):
    """{model ID: {name, cost, kind, params}} of every placeable model (tools/qa/dsp_models.py's files), kind None where
    set_model finds it alone in the factory presets (not as an amp with its cab, which would measure the cab too). params: the firmware's default values where set_model's own values do not
    fit the model's layout (another model's knobs of the same kind; the unit empties some of those presets), else None.
    record (and by_record): the firmware-default grid entry, written whole, of a model set_model cannot place (an IR, a
    WithPan cab that is only a dual cab's half) and of a model the browser does not list (hidden, its kind guessed)."""
    fw, uses, recs = {}, {}, {}
    if not os.path.exists(path):
        sys.exit(f'no {path}: run tools/qa/dsp_models.py first (it reads your stock firmware, HX_STOMP_HXF)')
    if records and os.path.exists(records):
        for r in json.load(open(records)):
            uses[r['pid']] = (tuple((r.get('counts_against') or {}).get(u, 0) for u in USES), r.get('kind'),
                              2 if r.get('second') is not None else 1)
            if r.get('record'):
                recs[r['pid']] = r['record']
            b = (r.get('record') or {}).get('20')
            if r.get('route') == 'browser-single' and b and '11' in b:   # loopers are another record type
                fw[r['pid']] = b['11']['4']
    out = {}
    for r in json.load(open(path)):
        kinds = r.get('browser_single_kinds') or []
        nk = r.get('nokind')
        kind = None if nk and nk.get('ok') and not nk.get('two_model') else (kinds[0] if kinds else None)
        fits = kind is None or (r.get('withkind') or {}).get('ok', True)
        u, k, halves = uses.get(r['pid'], ((0,) * len(USES), None, 1))
        out[r['pid']] = {'name': r['name'], 'cost': r['cost'], 'kind': kind, 'kinds': kinds,
                         'params': None if fits else fw.get(r['pid']), 'uses': u, 'io': k in IO_KINDS, 'halves': halves}
        if r['pid'] in recs and not set_model_places(r['pid'], out[r['pid']]):
            out[r['pid']].update(record=int_keys(recs[r['pid']]), by_record=True)
    for h in (json.load(open(hidden)) if hidden and os.path.exists(hidden) else ()):
        if h['pid'] in out:
            out[h['pid']].update(kind=h['kind'], record=int_keys(h['record']), by_record=True, hidden=True,
                                 uses=tuple(h['counts_against'].get(u, 0) for u in USES))
    return out


def int_keys(x):
    """A record read back from JSON with its map keys as ints again (the preset's msgpack maps have int keys)."""
    if isinstance(x, dict):
        return {int(k) if isinstance(k, str) and k.isdigit() else k: int_keys(v) for k, v in x.items()}
    if isinstance(x, list):
        return [int_keys(v) for v in x]
    return x


_PLACES = {}


def set_model_places(mid, m):
    """Whether set_model can put one copy of mid into a point's preset (True without the stock firmware to look in)."""
    if not os.path.exists(hx_ctl.FACTORY_PRESETS):
        return True
    key = (mid, m['kind'], repr(m.get('params')), hx_ctl.FACTORY_PRESETS)
    if key not in _PLACES:
        _, sec = st.base()
        try:
            hx_ctl.set_model(sec, 0, 1, mid, kind=m['kind'], params=m.get('params'), clear_after=True, clear_path_b=True)
            _PLACES[key] = True
        except hx_ctl.HxError:
            _PLACES[key] = False
    return _PLACES[key]


def params_of(m):
    return 'record' if m.get('by_record') else 'firmware' if m.get('params') else 'set_model'


def made_as_now(p, models):
    """A point record written with the values this table would write now (a base point always)."""
    mid = p.get('model')
    return mid is None or mid not in models or p.get('params', 'set_model') == params_of(models[mid])


def is_cab(m):
    return CAB in m['kinds']


def limit_of(m):
    return LIMIT_TIGHT if is_cab(m) or 'Pitch' in m['name'] or 'Poly' in m['name'] else LIMIT


def kmax_of(m):
    if m['cost'] >= HEAVY:
        return 1
    if m.get('io'):
        return 1
    return min([KMAX] + [most // n for n, most in zip(m.get('uses', ()), USES_MAX) if n])


def estimate(m):
    """Points a copy, by the declared cost: EST x cost / 100 (the ladder's blocks measured up to 1.31 x)."""
    return EST * m['cost'] / 100


def choose_k(m, base=BASE_PCT, per_copy=None):
    """Copies of m: about TARGET points, within kmax_of and with base + k x per copy (the estimate unless given) within
    limit_of; at least 1, and 0 when even one copy would pass it."""
    r = per_copy if per_copy is not None else estimate(m)
    k = max(1, min(kmax_of(m), math.ceil(TARGET / r) if r > 0 else kmax_of(m)))
    while k > 0 and base + k * r > limit_of(m):
        k -= 1
    return k


def points_of(mid, m, linear=True, one=False):
    """The plan points of model mid; one: a single copy, even where the estimate passes the limit (the run keeps it)."""
    if one:
        return [{'id': f'{mid}x1', 'model': mid, 'k': 1, 'one': True}]
    k = choose_k(m)
    pts = []
    if linear and k > 1 and estimate(m) >= LINEAR_MIN:
        pts.append({'id': f'{mid}x1', 'model': mid, 'k': 1})
    if k > 0:
        pts.append({'id': f'{mid}x{k}', 'model': mid, 'k': k})
    return pts


def build(models, mid, k, values=None):
    """(magic, sections) of a point: the Gain, then k copies of model mid (none: the base); values: each copy's values list
    in place of the model's own (a record keeps its count of values past its knobs)."""
    magic, sec = st.base()
    hx_ctl.set_model(sec, 0, 0, st.GAIN, kind=1, params=[0.0], clear_after=k == 0, clear_path_b=True)
    m = models.get(mid, {})
    for pos in range(1, k + 1):
        if m.get('by_record'):
            rec = copy.deepcopy(m['record'])
            if values is not None:
                v = rec[20][11]
                rec[20][11] = {2: len(values), 3: len(values) - (v[2] - v[3]), 4: list(values)}
            hx_ctl.put_block(sec, 0, pos, rec, clear_after=pos == k, clear_path_b=True)
        else:
            hx_ctl.set_model(sec, 0, pos, mid, kind=m['kind'], params=m.get('params') if values is None else list(values),
                             clear_after=pos == k, clear_path_b=True)
    return magic, sec


def expected(mid, k):
    return [st.GAIN] + [mid] * k


def build_blocks(blocks):
    """(magic, sections) of a whole-preset point: the base with its grid replaced by blocks (hx_ctl.to_json form)."""
    magic, sec = st.base()
    sec[0][22] = hx_ctl.from_json(blocks)
    return magic, sec


def read_back_of(sec):
    """The model IDs put reads back from a preset with sections sec."""
    return [b[24][25] for b in (e.get(20) for e in hx_ctl.blocks(sec)) if isinstance(b, dict) and isinstance(b.get(24), dict)]


def knob_ends(stock, built, values):
    """{min, max: a values list} for a block whose values list is values and whose stored values are stock (the stock
    firmware's dsp_models.FW.ranges for its model and kind; built: the same from the build under test, None when it adds
    none): each stock knob at its end (a bool off at min, on at max), each value the build adds at its default (its
    knobs left at their stock sound) and a value past the knobs (a delay's trails, a legacy cab's mic) as values has it."""
    if len(values) != len(stock):
        raise ValueError(f'{len(values)} values for {len(stock)} stored values')
    own = {r[0]: v for r, v in zip(stock, values) if r[0].startswith('(extra')}
    knobs = [r for r in stock if not r[0].startswith('(extra')]
    out = {}
    for end in ('min', 'max'):
        vals = []
        for i, (name, t, mn, mx, df) in enumerate(built or stock):
            if name in own:
                vals.append(own[name])
                continue
            if t not in ('float', 'int', 'bool'):
                raise ValueError(f'{name} has {t}')
            at_end = i < len(knobs) and knobs[i][0] == name
            v = (mx if end == 'max' else mn) if at_end else df
            vals.append(bool(v) if t == 'bool' else int(v) if t == 'int' else float(v))
        out[end] = vals
    return out


def knob_points(ids, models, stock_fw, built_fw=None, one=()):
    """(points, unplaced): per model of ids, a knob point at each end of its knobs (knob_ends), k copies as choose_k gives
    them (one where the estimate passes the limit for one, as plan's one). stock_fw, built_fw: dsp_models.FW of the stock
    firmware and of the build under test (None: the build adds no knob)."""
    pts, bad = [], {}
    for mid in ids:
        m = models[mid]
        if m.get('halves', 1) > 1:
            bad[mid] = 'a dual cab: its values set one half only'
            continue
        k = choose_k(m) or (1 if mid in one else 0)
        if k == 0:
            bad[mid] = 'one copy predicted over the limit'
            continue
        try:
            _, sec = build(models, mid, 1)
            b = hx_ctl.blocks(sec)[hx_ctl.slot_index(0, 1)][20]
            kind = b[9]
            pair = knob_ends(stock_fw.ranges(mid, kind), built_fw.ranges(mid, kind) if built_fw is not None else None,
                             b[11][4])
            for end, vals in pair.items():
                magic, sec = build(models, mid, k, vals)
                hx_ctl.encode_preset(magic, sec)
                pts.append({'id': f'{mid}x{k}-{end}', 'model': mid, 'k': k, 'knobs': end, 'values': vals,
                            'name': m['name'], 'cost': m['cost'], 'kind': m['kind'], 'block_kind': kind,
                            'limit': limit_of(m), 'est': round(estimate(m), 2),
                            'predicted': round(BASE_PCT + k * estimate(m), 1), **({'one': True} if mid in one else {})})
        except (KeyError, ValueError, hx_ctl.HxError) as e:
            bad[mid] = f'{type(e).__name__}: {e}'
            pts = [p for p in pts if p['model'] != mid]
    return pts, bad


def plan(out, ids, models, linear_for=None, one=(), presets=(), knobs=None):
    """OUT/plan.json; knobs (stock_fw, built_fw): knob points (knob_points) in place of the plain ones."""
    pts, bad, none = [], {}, []
    if knobs is not None:
        pts, bad = knob_points(ids, models, *knobs, one=one)
        ids = ()
    for mid in ids:
        m = models[mid]
        got = points_of(mid, m, linear=linear_for is None or mid in linear_for, one=mid in one)
        if not got:
            none.append(mid)
        for p in got:
            try:
                magic, sec = build(models, mid, p['k'])
                hx_ctl.encode_preset(magic, sec)
            except Exception as e:   # a model set_model cannot place
                bad[mid] = f'{type(e).__name__}: {e}'
                break
            p.update(name=m['name'], cost=m['cost'], kind=m['kind'], limit=limit_of(m), est=round(estimate(m), 2),
                     predicted=round(BASE_PCT + p['k'] * estimate(m), 1))
            pts.append(p)
    for q in presets:
        try:
            magic, sec = build_blocks(q['blocks'])
            hx_ctl.encode_preset(magic, sec)
        except Exception as e:
            bad[q['id']] = f'{type(e).__name__}: {e}'
            continue
        pts.append({'limit': LIMIT, 'load_limit': LIMIT, **q, 'expect': read_back_of(sec)})
    os.makedirs(out, exist_ok=True)
    doc = {'phases': PHASES, 'phase_s': PHASE_S, 'points': pts, 'unplaced': bad, 'over_the_limit': none}
    json.dump(doc, open(os.path.join(out, PLAN), 'w'), indent=1)
    return doc


# ---- the signal ---------------------------------------------------------------------------------------------------
def pluck(freq, secs, decay=0.996, bright=0.6, seed=0):
    """A plucked string (Karplus-Strong): noise in a delay line of one period, averaged each pass."""
    import numpy as np
    rng = np.random.default_rng(seed)
    n = int(round(RATE / freq))
    total = int(secs * RATE)
    y = np.zeros(total + 2 * n)
    burst = rng.uniform(-1, 1, n)
    burst = np.convolve(burst, [bright, 1 - bright], mode='same')          # a softer pick
    y[:n] = burst - burst.mean()
    for k in range(1, (total + n) // n + 1):
        prev = y[(k - 1) * n - 1:k * n] if k > 1 else np.concatenate([[0.0], y[:n]])
        seg = 0.5 * decay * (prev[1:] + prev[:-1])
        y[k * n:k * n + n] = seg[:len(y[k * n:k * n + n])]
    return y[:total]


NOTE = {f'{n}{o}': 440.0 * 2 ** ((i - 9) / 12 + o - 4) for o in range(2, 6)
        for i, n in enumerate('C C# D D# E F F# G G# A A# B'.split())}
PLUCK_PART = ((('C3', 'G3', 'B3', 'E4', 'G4'), 0.5), (('A2', 'E3', 'G3', 'C4', 'E4'), 9.0))     # Cmaj7, Am7: strums
PLUCK_MELODY = ((3.2, 'E5'), (3.7, 'D5'), (4.2, 'B4'), (4.7, 'C5'), (5.4, 'G4'), (6.0, 'A4'), (6.6, 'B4'), (7.4, 'D5'),
                (11.6, 'C5'), (12.1, 'B4'), (12.6, 'A4'), (13.1, 'E5'), (13.8, 'D5'), (14.4, 'C5'), (15.0, 'A4'))
PLUCK_S = 21.0


def plucked_part():
    """PLUCK_S of plucked strings, mono float32 at RATE, peak 0.3: two strummed chords and a melody over them."""
    import numpy as np
    x = np.zeros(int(PLUCK_S * RATE))

    def add(t, freq, secs, gain, seed):
        y = pluck(freq, secs, seed=seed) * gain
        a = int(t * RATE)
        x[a:a + len(y)] += y[:len(x) - a]
    for c, (chord, at) in enumerate(PLUCK_PART):
        for k, n in enumerate(chord):
            add(at + 0.03 * k, NOTE[n], 4.0, 0.22, 10 * c + k)              # a strum, low to high
    for k, (t, n) in enumerate(PLUCK_MELODY):
        add(t, NOTE[n], 1.6, 0.35, 20 + k)
    return (x * (0.3 / np.abs(x).max())).astype('<f4')


def make_signal(path):
    """PHASES, PHASE_S each, mono float32 at RATE: silence; a 751 Hz sine at -12 dBFS; fixed-seed white noise at -12 dBFS
    and at -3 dBFS (peaks); the plucked part's first PHASE_S, its peak at -6 dBFS."""
    import numpy as np
    n = PHASE_S * RATE
    t = np.arange(n) / RATE
    rng = np.random.default_rng(1)
    g = plucked_part()[:n].astype(np.float64)
    g = np.pad(g, (0, n - len(g))) * (10 ** (-6 / 20) / max(np.max(np.abs(g)), 1e-9))
    x = np.concatenate([np.zeros(n), 10 ** (-12 / 20) * np.sin(2 * np.pi * 751 * t),
                        10 ** (-12 / 20) * rng.uniform(-1, 1, n), 10 ** (-3 / 20) * rng.uniform(-1, 1, n), g])
    x.astype('<f4').tofile(path)
    return path


# ---- where the signal is ------------------------------------------------------------------------------------------
class Anchors:
    """soak_mac's anchors (events.jsonl: the recorded frame at a host time), read as they come. The played frame is the
    recorded one within a buffer: the duplex unit's input and output callbacks start together and count the same frames."""

    def __init__(self, folder):
        self.path = os.path.join(folder, 'events.jsonl')
        self.at, self.pos, self.rate = [], 0, None

    def read(self):
        if not os.path.exists(self.path):
            return self
        with open(self.path) as f:
            f.seek(self.pos)
            for line in f:
                if not line.endswith('\n'):
                    break
                self.pos += len(line.encode())
                e = json.loads(line)
                if e.get('ev') == 'start':
                    self.rate = e.get('rate')
                elif e.get('ev') == 'anchor':
                    self.at.append((e['t'], e['frame']))
        return self

    def frame(self, t_ns):
        """The frame played at host time t_ns, from the last anchor before it (the first one before any)."""
        if not self.at:
            return None
        lo, hi = 0, len(self.at)
        while lo < hi:
            mid = (lo + hi) // 2
            if self.at[mid][0] <= t_ns:
                lo = mid + 1
            else:
                hi = mid
        t, f = self.at[max(lo - 1, 0)]
        return f + (t_ns - t) * RATE / 1e9


def phase_of(frame):
    """(phase index, seconds into it) of a played frame."""
    s = (frame / RATE) % LOOP_S
    return int(s // PHASE_S), s % PHASE_S


def report_phase(anchors, t_ns):
    """The phase a report that came at t_ns covers whole (with MARGIN_S on both sides), else None."""
    a = anchors.frame(t_ns - int((REPORT_S + MARGIN_S) * 1e9))
    b = anchors.frame(t_ns + int(MARGIN_S * 1e9))
    if a is None or b is None or b - a >= PHASE_S * RATE:
        return None
    pa, pb = phase_of(a)[0], phase_of(b)[0]
    return pa if pa == pb else None


def next_edge(anchors, t_ns):
    """The host time of the first phase edge at or after t_ns."""
    f = anchors.frame(t_ns)
    into = (f / RATE) % PHASE_S
    return t_ns + int((PHASE_S - into) % PHASE_S * 1e9)


# ---- a point's numbers --------------------------------------------------------------------------------------------
def lost_of(r):
    return (r.get('delta') or {}).get('lost', 0)


def snapped(reports, t_from):
    """[(snapshot time, span in ns, report)] of the reports from the last one that came at or before t_from (the unit's MIDI
    flowing: a report comes DTICK_LAG after its snapshot) on: the later ones placed by their dtick (the unit's 100 kHz tick
    since the last report), as reports held back by an hx_ctl session come bunched after it. A report the decoder dropped
    (delta number > 1) adds its span as the next one's."""
    rs = sorted(reports, key=lambda r: r['time_ns'])
    i = max((j for j, r in enumerate(rs) if r['time_ns'] <= t_from), default=0)
    out, t = [], None
    for r in rs[i:]:
        span = int(r.get('dtick', DTICK_HZ) / DTICK_HZ * 1e9)
        if t is None:
            t = r['time_ns'] - DTICK_LAG
        else:
            missed = max(0, ((r.get('delta') or {}).get('number', 1) or 1) - 1)
            t += span * (1 + missed)
        out.append((t, span, r))
    return out


def point_stats(reports, anchors, t_write, t_set, t_hold, t_end, t_cut):
    """From the reports (unit-reports.jsonl lines), by snapshot time (snapped): the write's (reports whose snapshot falls
    from t_set, when the preset went to the unit, to the hold: their highest gmax and lost blocks) and the hold's (per phase:
    n, median and max of gmax %; all phases' median and max; lost blocks); lost_all, the lost blocks of every report that came
    after t_cut (the last point's numbers), so none falls between windows."""
    sn = snapped(reports, t_write)
    w = [r for t, _, r in sn if t_set < t <= t_hold]
    h = [(t, r) for t, span, r in sn if t - span >= t_hold and t <= t_end]
    per = {name: [] for name in PHASES}
    load = {name: [] for name in PHASES}
    for t, r in h:
        p = report_phase(anchors, t)
        if p is not None:
            per[PHASES[p]].append(pct(r['gmax']))
            if 'sidle' in r:
                load[PHASES[p]].append(100 - r['sidle'] / 1000)
    allg = [pct(r['gmax']) for _, r in h]
    phases = {k: {'n': len(v), 'median': round(statistics.median(v), 2) if v else None,
                  'max': round(max(v), 2) if v else None} for k, v in per.items()}
    for k, v in load.items():
        if v:
            phases[k]['load'] = round(statistics.median(v), 2)
    loads = [x for v in load.values() for x in v]
    return {'write': {'reports': len(w), 'max': round(max((pct(r['gmax']) for r in w), default=0), 2),
                      'lost': sum(lost_of(r) for r in w)},
            'phases': phases,
            'median': round(statistics.median(allg), 2) if allg else None,
            'max': round(max(allg), 2) if allg else None,
            'lost': sum(lost_of(r) for _, r in h), 'reports': len(h),
            'load_max': round(max(loads), 2) if loads else None,
            'lost_all': sum(lost_of(r) for r in reports if r['time_ns'] > t_cut)}


def boot_writes(boot, *paths):
    """The writes boot has had, from the points.jsonl and tw.jsonl lines in paths (each line one write, but a skipped point)."""
    return sum(1 for p in paths for r in read_jsonl(p) if r.get('boot') == boot and not r.get('skipped'))


def next_run(out):
    """The next run's number, from the run-NN and tw-NN folders in out (a run stopped before its record still counts)."""
    import re
    nums = [int(m.group(1)) for d in (os.listdir(out) if os.path.isdir(out) else [])
            for m in [re.fullmatch(r'(?:run|tw)-(\d+)', d)] if m]
    return max(nums, default=0) + 1


def read_jsonl(path):
    return [json.loads(line) for line in open(path)] if os.path.exists(path) else []


# ---- the run ------------------------------------------------------------------------------------------------------
def row_b_held(sec):
    """A block on row B (path B) of the edit buffer: More Blocks then refuses every 0x15 silently when a column holds two or
    the preset is serial, so put selects the stored preset (no row B) first."""
    g = hx_ctl.blocks(sec)
    return any(isinstance(g[i], dict) and g[i].get(19) != 8 and g[i].get(20) is not None for i in hx_ctl.PATH_B_SLOTS)


def put(magic, sec, sent=None):
    """Write a point into preset SLOT's edit buffer; the model IDs on the paths, read back. sent (a list) gets the time the
    preset went to the unit."""
    with hx_ctl.HxCtl() as c:
        if c.current()['preset'] != st.SLOT or row_b_held(c.get_preset()[1]):
            c.select(st.SLOT)
            time.sleep(1.0)
            if row_b_held(c.get_preset()[1]):
                raise hx_ctl.HxError(f'preset {st.SLOT} still holds row B after a select: More Blocks would refuse 0x15')
        blob = hx_ctl.encode_preset(magic, sec, like=c.get_preset_blob())
        if sent is not None:
            sent.append(time.monotonic_ns())
        c.set_preset_blob(blob)
        time.sleep(2.0)
        return [b[24][25] for b in (e.get(20) for e in hx_ctl.blocks(c.get_preset()[1]))
                if isinstance(b, dict) and isinstance(b.get(24), dict)]


def probed(points, mid):
    """The highest cost a copy (graph or every task) an ok probe point of model mid measured, or None."""
    v = [max(p.get('per_copy_max') or 0, p.get('load_per_copy') or 0) for p in points
         if (p.get('probe') or {}).get('model') == int(mid) and p.get('ok') and p.get('per_copy_max') is not None]
    return max(v) if v else None


def predicted_now(p, points):
    """A whole-preset point's prediction moved by the probes measured so far: + copies x (measured - assumed)."""
    pred = p.get('predicted')
    if pred is None:
        return None
    for mid, n in (p.get('uses') or {}).items():
        got = probed(points, mid)
        if got is not None:
            pred += n * (got - (p.get('assumed') or {}).get(mid, 0.0))
    return round(pred, 1)


def measured_per_copy(points, mid):
    """The highest cost a copy any point of model mid measured (from its run's base), or None."""
    v = [p['per_copy_max'] for p in points if p.get('model') == mid and p.get('per_copy_max') is not None]
    return max(v) if v else None


def queue_of(plan_points, done, base_every=BASE_EVERY):
    """The points to run: a base first, then the plan's not done with a base after every base_every of them and at the
    end; [] when none is left."""
    todo = [p for p in plan_points if p['id'] not in done]
    if not todo:
        return []
    q = [None]
    for i, p in enumerate(todo, 1):
        q.append(p)
        if i % base_every == 0 or i == len(todo):
            q.append(None)
    return q


def run(out, boot, minutes, max_writes=MAX_WRITES, redo=()):
    import soak_run
    doc = json.load(open(os.path.join(out, PLAN)))
    models = model_table()
    points_path, runs_path = os.path.join(out, POINTS), os.path.join(out, RUNS)
    old = read_jsonl(points_path)
    done = {p['id'] for p in old if made_as_now(p, models)} - set(redo)   # a point that stopped a run: only redone
    queue = queue_of(doc['points'], done)
    if not queue:
        say('every point of the plan is done')
        return
    writes = boot_writes(boot, points_path, os.path.join(out, TW))
    if writes >= max_writes - 2:
        sys.exit(f'boot {boot} already has {writes} writes: reboot the unit (a new RAM run) and give a new --boot')
    if not os.path.exists(hx_ctl.FACTORY_PRESETS):
        sys.exit(f'no stock firmware at {hx_ctl.FACTORY_PRESETS}: set HX_STOMP_HXF (the models take their knobs from it)')
    sig = os.path.join(os.path.abspath(out), SIGNAL)
    if not os.path.exists(sig):
        make_signal(sig)
    import hx_unit
    unit = hx_unit.pick()
    if st.answers() is None:
        sys.exit('the unit does not answer hx_ctl')
    st.use_unit_base()
    n = next_run(out)
    folder = os.path.join(out, f'run-{n:02d}')
    state = {'stopped': None, 'made': 0}
    say(f'run {n} on boot {boot}: {len(queue)} points queued, {writes} writes in the boot so far')
    silence = soak_run.REPORT_SILENCE
    soak_run.REPORT_SILENCE = REPORT_GAP
    try:
        with soak_run.Soak(unit, folder, seconds=0, level=1.0, signal='f32:' + sig) as s:
            try:
                points(s, folder, queue, models, old, points_path, boot, n, writes, max_writes,
                       time.monotonic() + minutes * 60, state)
            except Exception as e:      # still close the Soak and write the run down
                state['stopped'] = f'error: {type(e).__name__}: {e}'
    finally:
        soak_run.REPORT_SILENCE = silence
        close_run(folder, runs_path, n, boot, state)


def close_run(folder, runs_path, n, boot, state, what='run'):
    import soak_analyze
    try:
        audio = soak_analyze.report(folder)
    except (OSError, ValueError, KeyError) as e:
        audio = f'no analysis: {e}'
    try:
        unit_sum = st.unit_summary(os.path.join(folder, 'unit-reports.jsonl'))
    except (KeyError, ValueError, ZeroDivisionError) as e:
        unit_sum = f'no summary: {type(e).__name__}: {e}'
    rec = {'run': n, 'boot': boot, 'what': what, 'writes': state['made'], 'stopped': state['stopped'],
           'answers_after': st.answers(tries=5) is not None, 'unit': unit_sum, 'audio': audio,
           'audio_note': 'dsp faults include each write\'s reload and the silence phase\'s mutes: lost blocks are the measure'}
    open(runs_path, 'a').write(json.dumps(rec) + '\n')
    say(json.dumps(rec))


def points(s, folder, queue, models, old, points_path, boot, n, writes, max_writes, t_stop, state):
    """The run's points, in its Soak s; state['stopped'] says why it ended early, state['made'] counts its writes."""
    anchors = Anchors(folder)
    reports_path = os.path.join(folder, 'unit-reports.jsonl')
    t0 = time.monotonic()
    while time.monotonic() - t0 < 15 and s.alive() and not (anchors.read().at and read_jsonl(reports_path)):
        s.wait(0.5)
    if not s.alive():
        state['stopped'] = 'soak_mac ended at its start (no device, a refusal, or a lapsed lease)'
    elif anchors.rate not in (None, RATE):
        state['stopped'] = f'the device runs at {anchors.rate} Hz, the signal is {RATE}'
    elif not anchors.at:
        state['stopped'] = 'soak_mac logged no anchor in 15 s'
    elif not read_jsonl(reports_path):
        state['stopped'] = 'no DSP Watch report in 15 s: not a DSP Watch build?'
    point_s = 7 + SETTLE + PHASE_S + LOOP_S
    base_last, prev_max, t_cut = None, None, time.monotonic_ns()
    while queue and not state['stopped']:
        p = queue[0]
        last = len(queue) == 1
        left = t_stop - time.monotonic()
        if p is not None and (left < 2 * point_s or writes >= max_writes - 1):
            queue[:] = [None]       # time or writes for the closing base only
            continue
        if p is None and (left < point_s or writes >= max_writes):
            state['stopped'] = 'no time or writes left for the closing base'
            break
        queue.pop(0)
        whole = p is not None and p.get('blocks') is not None
        load_lim = p.get('load_limit', LIMIT) if whole else LIMIT
        if p is None:
            mid, k, pid, lim = None, 0, 'base', LIMIT
        elif whole:
            mid, k, pid, lim = None, 0, p['id'], p.get('limit', LIMIT)
            pred = predicted_now(p, old)
            if pred is not None and pred > p.get('max_predicted', lim):
                say(f'== {pid}: skipped, predicted {pred}% over {p.get("max_predicted", lim)}%')
                rec = {'id': pid, 'run': n, 'boot': boot, 'model': None, 'preset': True, 'k': 0, 'ok': False,
                       'predicted': p.get('predicted'), 'predicted_now': pred, 'skipped': 'predicted over the limit'}
                old.append(rec)
                open(points_path, 'a').write(json.dumps(rec) + '\n')
                continue
        else:
            m = models[p['model']]
            base_now = base_last['max'] if base_last else BASE_PCT
            r = measured_per_copy(old, p['model'])
            r = r * 1.1 if r is not None else estimate(m)
            if p.get('values') is not None:
                r = max(r, estimate(m))
            k, least = p['k'], 1 if p.get('one') else 0
            while k > least and base_now + k * r > limit_of(m):
                k -= 1
            refused_k = min((q['k'] for q in old if q.get('refused') and q.get('model') == p['model']
                             and made_as_now(q, models)), default=None)
            if refused_k is not None and k >= refused_k:
                say(f'== {p["id"]}: skipped, the unit refused {refused_k} copies')
                rec = {'id': p['id'], 'run': n, 'boot': boot, 'model': p['model'], 'k': 0, 'ok': False,
                       'params': params_of(m), 'skipped': f'the unit refused {refused_k} copies'}
                old.append(rec)
                open(points_path, 'a').write(json.dumps(rec) + '\n')
                continue
            if k == 0:
                say(f'== {p["id"]}: skipped, one copy predicted over {limit_of(m)}%')
                rec = {'id': p['id'], 'run': n, 'boot': boot, 'model': p['model'], 'k': 0, 'ok': False,
                       'params': params_of(m), 'skipped': 'predicted over the limit'}
                old.append(rec)
                open(points_path, 'a').write(json.dumps(rec) + '\n')
                continue
            mid, pid, lim = p['model'], p['id'], limit_of(m)
        magic, sec = (build_blocks(p['blocks']) if whole else build(models, mid, k) if p is None or p.get('values') is None
                      else build(models, mid, k, p['values']))
        say(f'== {pid}: ' + (f'preset {p.get("note", "")}' if whole else 'Gain only' if mid is None
                             else f'Gain + {k} x {mid} ' + models[mid]['name']))
        s.mark(f'point {pid} k {k}')
        t_write = time.monotonic_ns()
        sent = []
        try:
            got = put(magic, sec, sent)
        except (Exception, SystemExit) as e:
            got = f'write failed: {type(e).__name__}: {e}'
        writes += 1
        state['made'] += 1
        t_done = time.monotonic_ns()
        t_set = sent[0] if sent else t_write
        s.mark(f'midi {t_set} 00')      # soak_analyze: the reload's mute is a control change, not a DSP fault
        anchors.read()
        t_hold = next_edge(anchors, t_done + int(SETTLE * 1e9))
        t_end = t_hold + int(LOOP_S * 1e9)
        ok_write = got == (p['expect'] if whole else expected(mid, k))
        s.wait(max(0.0, (t_end - time.monotonic_ns()) / 1e9 + TAIL_S) if ok_write else SETTLE + TAIL_S + 0.5)
        anchors.read()
        stats = point_stats(read_jsonl(reports_path), anchors, t_write, t_set, t_hold, t_end, t_cut)
        t_cut = time.monotonic_ns()
        rec = {'id': pid, 'run': n, 'boot': boot, 'model': mid, 'k': k, 'read_back': got, 't_write': t_write,
               't_set': t_set, 't_done': t_done, 't_hold': t_hold, 't_end': t_end, 'prev_max': prev_max, **stats}
        if mid is not None:
            rec['params'] = params_of(models[mid])
            if p.get('knobs'):
                rec['knobs'] = p['knobs']
        if whole:
            rec.update(preset=True, note=p.get('note'), predicted=p.get('predicted'), predicted_now=pred)
            if p.get('probe') and stats['max'] is not None and base_last and base_last['max'] is not None:
                kk = p['probe']['k']
                rec.update(probe=p['probe'], per_copy_max=round((stats['max'] - base_last['max']) / kk, 2))
                if stats.get('load_max') is not None and base_last.get('load_max') is not None:
                    rec['load_per_copy'] = round((stats['load_max'] - base_last['load_max']) / kk, 2)
        stopped = None
        if got == [] and (mid is not None or whole) and not stats['lost_all'] and s.alive() and not s.silent \
                and st.answers(tries=3) is not None:
            rec['refused'] = True       # the unit kept an empty edit buffer and goes on: a preset it does not load
        elif not ok_write:
            stopped = f'{pid}: the write read back {got}'
        elif stats['lost_all']:
            stopped = f'{pid}: {stats["lost_all"]} lost blocks ({stats["write"]["lost"]} at the write, {stats["lost"]} in the hold)'
        elif s.silent or not s.alive():
            stopped = f'{pid}: the reports stopped or soak_mac ended'
        elif stats['max'] is None:
            stopped = f'{pid}: no report in the hold'
        elif stats['max'] > lim:
            stopped = f'{pid}: steady max {stats["max"]}% over the limit {lim}%'
        elif (stats.get('load_max') or 0) > load_lim:
            stopped = f'{pid}: every task\'s load {stats["load_max"]}% (the stock idle word) over {load_lim}%'
        if mid is None and not whole:
            base_last = stats
        elif not whole and stats['max'] is not None and base_last and base_last['max'] is not None:
            rec['per_copy_max'] = round((stats['max'] - base_last['max']) / k, 2)
        prev_max = stats['max']
        rec['ok'] = stopped is None and not rec.get('refused')
        state['stopped'] = stopped
        old.append(rec)
        open(points_path, 'a').write(json.dumps(rec) + '\n')
        say(f'   write max {stats["write"]["max"]}% lost {stats["write"]["lost"]}; hold median {stats["median"]}% '
            f'max {stats["max"]}% lost {stats["lost"]}' + (f'; stopped: {stopped}' if stopped else '')
            + ('; refused: the unit kept an empty edit buffer' if rec.get('refused') else ''))
        if last:
            break


# ---- the report ---------------------------------------------------------------------------------------------------
def base_around(points, i):
    """The base points of points[i]'s run. A boot's first base runs about a point high for 20-30 s in some phases, so
    per_phase_base takes the median over them."""
    run = points[i]['run']
    return [p for p in points if p['run'] == run and p.get('model') is None and p.get('ok') and not p.get('skipped')
            and p.get('phases') and not p.get('preset')]


def per_phase_base(bases):
    out = {}
    for name in PHASES:
        med = [b['phases'][name]['median'] for b in bases if b['phases'][name]['median'] is not None]
        mx = [b['phases'][name]['max'] for b in bases if b['phases'][name]['max'] is not None]
        load = [b['phases'][name]['load'] for b in bases if b['phases'][name].get('load') is not None]
        out[name] = {'median': statistics.median(med) if med else None, 'max': statistics.median(mx) if mx else None,
                     'load': statistics.median(load) if load else None}
    return out


def costs(points):
    """Per model point: its cost a copy per phase (median over the base's), the worst phase, the tail and the write."""
    rows = []
    for i, p in enumerate(points):
        if p.get('model') is None or not p.get('ok') or 'phases' not in p:
            continue
        bases = base_around(points, i)
        if not bases:
            continue
        b = per_phase_base(bases)
        per, tails, load = {}, {}, {}
        for name in PHASES:
            q = p['phases'][name]
            if q['median'] is None or b[name]['median'] is None:
                continue
            per[name] = round((q['median'] - b[name]['median']) / p['k'], 2)
            tails[name] = round(max(0.0, (q['max'] - q['median']) - (b[name]['max'] - b[name]['median'])), 2)
            if q.get('load') is not None and b[name]['load'] is not None:
                load[name] = round((q['load'] - b[name]['load']) / p['k'], 2)
        if not per:
            continue
        worst = max(per, key=per.get)
        rows.append({'id': p['id'], 'model': p['model'], 'k': p['k'], 'run': p['run'], 'per_phase': per,
                     'worst_phase': worst, 'per_copy': per[worst], 'tail': max(tails.values()),
                     'spread': round(max(per.values()) - min(per.values()), 2),
                     'write_over_hold': round(p['write']['max'] - max(p['max'], p.get('prev_max') or 0), 2),
                     'write_lost': p['write']['lost'],
                     'bases': len(bases)})
        if load:            # a build that sends the stock idle word (DSP Watch version 2)
            rows[-1].update(load_per_phase=load, load_per_copy=max(load.values()))
        if p.get('knobs'):
            rows[-1]['knobs'] = p['knobs']
    return rows


def worst_presets(per_model, cap=CAP_BLOCKS, blocks=8, uses=None):
    """The heaviest preset (base aside) of exactly n blocks, for n = 1..blocks, whose declared costs sum to at most cap
    and whose counters (uses: {model: a count per USES}) stay within USES_MAX, from {model: (declared cost, measured points
    a copy)}: [(points, [models], declared sum)]. Each is exact for its n. It ignores the unit's other refusals (DSP
    memory, the I/O blocks' rule), so it is an upper bound."""
    import numpy as np
    uses = uses or {}
    none = (0,) * len(USES)
    by_use = {}
    for mid, (cost, r) in sorted(per_model.items(), key=lambda kv: (kv[1][0], -kv[1][1], kv[0])):
        kept = by_use.setdefault(tuple(uses.get(mid, none)), [])
        if not kept or r > kept[-1][2]:         # a cheaper model of the same counters that weighs as much replaces it
            kept.append((mid, int(cost), r))
    items = [(mid, c, r, u) for u, ks in by_use.items() for mid, c, r in ks]
    shape = tuple(m + 1 for m in USES_MAX) + (cap + 1,)
    layer = np.full(shape, -np.inf)
    layer[none + (0,)] = 0.0
    picks, out = [], []
    for _ in range(blocks):
        nxt, pick = np.full(shape, -np.inf), np.full(shape, -1, np.int32)
        for i, (_mid, c, r, u) in enumerate(items):
            if c > cap or any(x > m for x, m in zip(u, USES_MAX)):
                continue
            to = tuple(slice(x, None) for x in u) + (slice(c, None),)
            frm = tuple(slice(None, m + 1 - x) for x, m in zip(u, USES_MAX)) + (slice(None, cap + 1 - c),)
            v = layer[frm] + r
            better = v > nxt[to]
            nxt[to][better], pick[to][better] = v[better], i
        picks.append(pick)
        layer = nxt
        at = np.unravel_index(int(np.argmax(layer)), shape)
        if not np.isfinite(layer[at]):
            break
        ms, pos = [], at
        for pk in reversed(picks):
            mid, c, _r, u = items[pk[pos]]
            ms.append(mid)
            pos = tuple(int(x) - n for x, n in zip(pos, u + (c,)))
        out.append((float(layer[at]), sorted(ms), int(at[-1])))
    return out


# tools/qa/dsp_hold.py's ladder as measured: path A without a Gain, a 751 Hz sine at -12 dBFS, the highest per-second gmax %
LADDER_MEASURED = (((248, 238, 248, 238), 91.2), ((248, 238, 248, 238, 129), 93.3), ((389, 248, 238, 248, 238, 129), 102.8),
          ((389, 389, 248, 238, 248, 238, 129), 109.3))


def checks(summary, points):
    """The ladder's measured combos against the sum of the sine phase's costs a copy on the base's sine max."""
    sine = {r['model']: r['per_phase'].get('sine') for r in summary}
    base = [p['phases']['sine']['max'] for p in points if p.get('model') is None and p.get('ok') and p.get('phases')
            and p['phases']['sine']['max'] is not None and not p.get('preset')]
    out = []
    for ms, measured in LADDER_MEASURED:
        if base and all(sine.get(m) is not None for m in ms):
            out.append({'models': list(ms), 'measured': measured,
                        'predicted': round(statistics.median(base) + sum(sine[m] for m in ms), 1)})
    return out


def report(out):
    every = read_jsonl(os.path.join(out, POINTS))
    models = model_table()
    points = [p for p in every if made_as_now(p, models)]   # a model written with values it no longer gets: left out
    rows = costs(points)
    by_model = {}
    for r in rows:
        by_model.setdefault(r['model'], []).append(r)
    summary = []
    for mid, rs in sorted(by_model.items()):
        m = models[mid]
        best = max(rs, key=lambda r: (r['k'], r['per_copy']))   # the most copies: the smallest error a copy
        one = next((r for r in rs if r['k'] == 1), None)
        declared = m['cost'] * m.get('halves', 1)      # a dual cab's block holds the model twice
        meter = declared / 100
        row = {'model': mid, 'name': m['name'], 'declared': declared, 'meter': meter, 'per_copy': best['per_copy'],
               'worst_phase': best['worst_phase'], 'per_phase': best['per_phase'], 'ratio': round(best['per_copy'] / meter, 2),
               'tail': max(r['tail'] for r in rs), 'write_over_hold': max(r['write_over_hold'] for r in rs),
               'k': best['k'], 'runs': sorted({r['run'] for r in rs})}
        if one and best['k'] > 1 and one['per_copy'] > 0:
            row['linearity'] = round(best['per_copy'] / one['per_copy'], 2)
        if 'load_per_copy' in best:
            row['load_per_copy'], row['load_per_phase'] = best['load_per_copy'], best['load_per_phase']
        summary.append(row)
    base = [p for p in points if p.get('model') is None and p.get('ok') and p.get('max') is not None and not p.get('preset')]
    base_max = statistics.median([p['max'] for p in base]) if base else BASE_PCT   # a boot's first base runs high
    per = {r['model']: (r['declared'], r['per_copy']) for r in summary}
    uses = {mid: models[mid]['uses'] for mid in per if models[mid].get('uses')}
    res = {'models': summary, 'base_max': base_max, 'points': len(points),
           'stops': [p['id'] for p in points if not p.get('ok') and not p.get('refused') and not p.get('skipped')],
           'refused': sorted({p['id'] for p in points if p.get('refused')}),
           'refused_before': sorted({p['id'] for p in every if p.get('refused') and not made_as_now(p, models)}),
           'checks': checks(summary, points),
           'presets': [{k: p.get(k) for k in ('id', 'note', 'predicted', 'predicted_now', 'median', 'max', 'load_max', 'lost',
                                              'ok', 'refused', 'skipped', 'run', 'probe', 'per_copy_max', 'load_per_copy')}
                       for p in points if p.get('preset')]}
    res['heaviest_by_blocks'] = [{'blocks': len(ms), 'predicted_max': round(base_max + v, 1), 'meter': round(c / 100, 1),
                                  'models': ms} for v, ms, c in worst_presets(per, blocks=16, uses=uses)]
    json.dump(res, open(os.path.join(out, 'results.json'), 'w'), indent=1)
    lines = ['| model | name | meter a copy | real a copy (worst phase) | ratio | worst phase | tail | write over hold | k |',
             '|--|--|--|--|--|--|--|--|--|']
    for r in sorted(summary, key=lambda r: -r['ratio']):
        lines.append(f"| {r['model']} | {r['name']} | {r['meter']:.2f} | {r['per_copy']:.2f} | {r['ratio']:.2f} | "
                     f"{r['worst_phase']} | {r['tail']:.2f} | {r['write_over_hold']:.2f} | {r['k']} |")
    loads = [r for r in summary if 'load_per_copy' in r]
    if loads:
        lines += ['', 'every task (the stock idle word, a mean over its update, not a block\'s peak):', '',
                  '| model | name | meter a copy | graph a copy (peak) | every task a copy (mean) | every task - graph |',
                  '|--|--|--|--|--|--|']
        lines += [f"| {r['model']} | {r['name']} | {r['meter']:.2f} | {r['per_copy']:.2f} | {r['load_per_copy']:.2f} | "
                  f"{r['load_per_copy'] - r['per_copy']:+.2f} |" for r in sorted(loads, key=lambda r: -r['load_per_copy'])]
    lines += ['', f'base (Gain only) max {base_max}%', '', '| ladder combo | measured max % | predicted (sine) % |',
              '|--|--|--|']
    lines += [f"| {c['models']} | {c['measured']} | {c['predicted']} |" for c in res['checks']]
    lines += ['', '| blocks | predicted max % | meter | models |', '|--|--|--|--|']
    lines += [f"| {w['blocks']} | {w['predicted_max']} | {w['meter']} | {w['models']} |" for w in res['heaviest_by_blocks']]
    if res['presets']:
        lines += ['', '| preset | note | predicted % | predicted at the write % | hold median % | hold max % | '
                  'every task max % | lost | a copy (graph / every task) |', '|--|--|--|--|--|--|--|--|--|']
        lines += [f"| {q['id']} | {q['note'] or ''} | {q['predicted']} | {q['predicted_now']} | {q['median']} | {q['max']} | "
                  f"{q['load_max']} | {q['lost']} | "
                  + (f"{q['per_copy_max']} / {q['load_per_copy']}" if q.get('probe') else '') + ' |' for q in res['presets']]
    if res['refused']:
        lines += ['', 'refused (the unit kept an empty edit buffer): ' + ', '.join(res['refused'])]
    if res['refused_before']:
        lines += ['', 'refused with set_model\'s values, before the firmware defaults: ' + ', '.join(res['refused_before'])]
    open(os.path.join(out, 'results.md'), 'w').write('\n'.join(lines) + '\n')
    say('\n'.join(lines))
    return res


# ---- where preset writes start to stop the unit ------------------------------------------------------------------------
TW_BASE = (248, 238, 248, 238)
TW_FILL = (129, 132, 391, 269, 179, 124)
TW_LEVELS = (95.0, 97.0, 98.5)
TW_REWRITES = 9
TW_HOLD = 8.0
TW_LEVEL_HOLD = 12.0      # a level's first write: its max sets the level
TW_TOLERANCE = 0.6
TW_SINE = 0.25              # the ladder's level: a 751 Hz sine at -12 dBFS


def fills(costs, room, n=4, cand=TW_FILL):
    """(their summed cost, models) of up to n of cand whose summed cost (costs: points a copy) comes closest to room."""
    opts = [m for m in cand if costs.get(m) is not None]
    best = (abs(room), ())
    for j in range(1, n + 1):
        for ms in itertools.combinations_with_replacement(opts, j):
            d = abs(room - sum(costs[m] for m in ms))
            if d < best[0] - 1e-9:
                best = (d, ms)
    return round(sum(costs[m] for m in best[1]), 3), list(best[1])


def hold_stats(rs):
    g = [pct(r['gmax']) for r in rs]
    return {'n': len(rs), 'max': round(max(g), 2) if g else None, 'median': round(statistics.median(g), 2) if g else None,
            'lost': sum(lost_of(r) for r in rs)}


def tw(out, sweep, boot, levels=TW_LEVELS, rewrites=TW_REWRITES, max_writes=MAX_WRITES):
    import soak_run
    sweep = sweep or out
    res = json.load(open(os.path.join(sweep, 'results.json')))
    costs = {r['model']: r['per_phase'].get('sine') for r in res['models']}
    missing = [m for m in TW_BASE + TW_FILL if costs.get(m) is None]
    if any(m in missing for m in TW_BASE) or len(set(missing) & set(TW_FILL)) == len(TW_FILL):
        sys.exit(f'the sweep has no sine cost for {missing}')
    os.makedirs(out, exist_ok=True)
    runs_path, tw_path = os.path.join(out, RUNS), os.path.join(out, TW)
    writes = boot_writes(boot, tw_path, os.path.join(out, POINTS), os.path.join(sweep, POINTS), os.path.join(sweep, TW)) \
        if os.path.abspath(sweep) != os.path.abspath(out) else boot_writes(boot, tw_path, os.path.join(out, POINTS))
    need = 1 + len(levels) * (2 + rewrites)
    if writes + need > max_writes:
        sys.exit(f'boot {boot} has {writes} writes and tw needs up to {need}: give fewer --levels or --rewrites, '
                 'or reboot the unit and give a new --boot')
    if not os.path.exists(hx_ctl.FACTORY_PRESETS):
        sys.exit(f'no stock firmware at {hx_ctl.FACTORY_PRESETS}: set HX_STOMP_HXF')
    import hx_unit
    unit = hx_unit.pick()
    if st.answers() is None:
        sys.exit('the unit does not answer hx_ctl')
    st.use_unit_base()
    n = next_run(out)
    folder = os.path.join(out, f'tw-{n:02d}')
    state = {'stopped': None, 'made': 0}
    silence = soak_run.REPORT_SILENCE
    soak_run.REPORT_SILENCE = REPORT_GAP
    try:
        with soak_run.Soak(unit, folder, seconds=0, level=TW_SINE) as s:
            try:
                tw_levels(s, folder, tw_path, costs, levels, rewrites, boot, n, state)
            except Exception as e:      # still close the Soak and write the run down
                state['stopped'] = f'error: {type(e).__name__}: {e}'
    finally:
        soak_run.REPORT_SILENCE = silence
        close_run(folder, runs_path, n, boot, state, what='tw')


def tw_levels(s, folder, tw_path, costs, levels, rewrites, boot, n, state):
    reports_path = os.path.join(folder, 'unit-reports.jsonl')
    t0 = time.monotonic()
    while time.monotonic() - t0 < 15 and s.alive() and not read_jsonl(reports_path):
        s.wait(0.5)
    if not s.alive():
        state['stopped'] = 'soak_mac ended at its start (no device, a refusal, or a lapsed lease)'
        return
    if not read_jsonl(reports_path):
        state['stopped'] = 'no DSP Watch report in 15 s: not a DSP Watch build?'
        return
    cut = [time.monotonic_ns()]

    def write(level, i, models, hold_s):
        magic, sec = st.preset_of(models)
        s.mark(f'tw level {level} write {i} {list(models)}')
        t_write = time.monotonic_ns()
        sent = []
        try:
            got = put(magic, sec, sent)
        except (Exception, SystemExit) as e:
            got = f'write failed: {type(e).__name__}: {e}'
        state['made'] += 1
        t_done = time.monotonic_ns()
        t_set = sent[0] if sent else t_write
        s.mark(f'midi {t_set} 00')
        s.wait(hold_s)
        sn = snapped(read_jsonl(reports_path), t_write)
        t_hold = t_done + int(SETTLE * 1e9)
        w = [r for t, _, r in sn if t_set < t <= t_hold]
        h = [r for t, span, r in sn if t - span >= t_hold]
        rec = {'level': level, 'i': i, 'models': list(models), 'read_back': got, 'run': n, 'boot': boot,
               'write_s': round((t_done - t_write) / 1e9, 2), 'write': hold_stats(w), 'hold': hold_stats(h),
               'lost_all': sum(lost_of(r) for r in read_jsonl(reports_path) if r['time_ns'] > cut[0])}
        stopped = None
        if not s.alive():
            stopped = f'level {level} write {i}: soak_mac ended or the lease lapsed (not a sign of the unit)'
        elif rec['hold']['n'] == 0 or got != list(models):
            s.wait(REPORT_GAP)
            rec['reports_after'] = sum(1 for r in read_jsonl(reports_path) if r['time_ns'] > t_done)
            rec['answers_after'] = st.answers(tries=3) is not None
            if not s.alive():
                stopped = f'level {level} write {i}: soak_mac ended or the lease lapsed (not a sign of the unit)'
            elif rec['reports_after'] == 0 or not rec['answers_after']:
                stopped = (f'level {level} write {i}: the unit stopped (reports {rec["reports_after"]}, '
                           f'answers {rec["answers_after"]})')
            else:
                stopped = f'level {level} write {i}: the write read back {got}'
        elif rec['lost_all']:
            stopped = (f'level {level} write {i}: {rec["lost_all"]} lost blocks (write {rec["write"]["lost"]}, '
                       f'hold {rec["hold"]["lost"]})')
        cut[0] = time.monotonic_ns()
        rec['stopped'] = state['stopped'] = stopped
        open(tw_path, 'a').write(json.dumps(rec) + '\n')
        say(f'   level {level} write {i}: write max {rec["write"]["max"]}% lost {rec["write"]["lost"]}; hold max '
            f'{rec["hold"]["max"]}% median {rec["hold"]["median"]}% lost {rec["hold"]["lost"]}'
            + (f'; stopped: {stopped}' if stopped else ''))
        return rec

    r0 = write('springs', 0, TW_BASE, TW_LEVEL_HOLD)
    if state['stopped']:
        return
    m0 = r0['hold']['max']
    for level in levels:
        add, fill = fills(costs, level - m0)
        rec = write(level, 0, TW_BASE + tuple(fill), TW_LEVEL_HOLD)
        if state['stopped']:
            return
        off = rec['hold']['max'] - (m0 + add)
        if abs(rec['hold']['max'] - level) > TW_TOLERANCE:
            _, fill2 = fills(costs, level - m0 - off)
            if fill2 != fill:
                fill = fill2
                rec = write(level, 0, TW_BASE + tuple(fill), TW_LEVEL_HOLD)
                if state['stopped']:
                    return
        for i in range(1, rewrites + 1):
            write(level, i, TW_BASE + tuple(fill), TW_HOLD)
            if state['stopped']:
                return


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('what', choices=('plan', 'run', 'report', 'tw'))
    ap.add_argument('out')
    ap.add_argument('--set', default='a', choices=('a', 'cabs', 'a+cabs'))
    ap.add_argument('--models', help='plan: model IDs, comma-separated, in place of --set')
    ap.add_argument('--one', default='', help='plan: model IDs that get one copy even where the estimate passes the limit '
                                              '(the run stops on the steady load, the stock idle word\'s as well)')
    ap.add_argument('--presets', help='plan: a JSON file of whole-preset points to add (see the module\'s text)')
    ap.add_argument('--knobs', action='store_true', help='plan: knob points, each model at both ends of its knobs')
    ap.add_argument('--build', help='plan --knobs: the .hxf under test, for the knobs it adds to stock models (they '
                                    'stay at their defaults); without it, the stock knobs only')
    ap.add_argument('--boot', help='run: a label for this RAM run (writes are counted a boot)')
    ap.add_argument('--minutes', type=float, default=45)
    ap.add_argument('--redo', default='', help='run: plan point IDs to run again, comma-separated')
    ap.add_argument('--sweep', help='tw: the sweep OUT, for its results.json (default OUT)')
    ap.add_argument('--levels', default=','.join(str(x) for x in TW_LEVELS), help='tw: per-second gmax maxima, %%')
    ap.add_argument('--rewrites', type=int, default=TW_REWRITES)
    a = ap.parse_args()
    if a.what == 'plan':
        models = model_table()
        cabs = tuple(sorted(mid for mid, m in models.items() if is_cab(m) and mid not in SET_A))
        if a.models is not None:
            ids = tuple(int(x) for x in a.models.split(',') if x)
        else:
            ids = {'a': SET_A, 'cabs': cabs, 'a+cabs': SET_A + cabs}[a.set]
        one = {int(x) for x in a.one.split(',') if x}
        presets = json.load(open(a.presets)) if a.presets else ()
        knobs = None
        if a.knobs:
            import dsp_models
            knobs = (dsp_models.FW(dsp_models.tables(hx_ctl.FACTORY_PRESETS)),
                     dsp_models.FW(dsp_models.tables(a.build)) if a.build else None)
        doc = plan(a.out, ids, models, linear_for=None if a.models is not None else set(SET_A), one=one, presets=presets,
                   knobs=knobs)
        say(f"{len(doc['points'])} points, {sum(p.get('k', 0) for p in doc['points'])} copies; unplaced: {doc['unplaced'] or 'none'}; "
            f"one copy predicted over the limit, so no point: {doc['over_the_limit'] or 'none'}")
    elif a.what == 'run':
        if not a.boot:
            sys.exit('run needs --boot LABEL (one label a RAM run: the unit has passed 41 writes a boot)')
        run(a.out, a.boot, a.minutes, redo=[x for x in a.redo.split(',') if x])
    elif a.what == 'tw':
        if not a.boot:
            sys.exit('tw needs --boot LABEL')
        tw(a.out, a.sweep, a.boot, tuple(float(x) for x in a.levels.split(',')), a.rewrites)
    else:
        report(a.out)


if __name__ == '__main__':
    main()

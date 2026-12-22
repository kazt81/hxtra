#!/usr/bin/env python3
"""dsp_costs.py - each model's measured DSP cost from tools/qa/dsp_sweep.py's runs, and a cost table by rule D.

    python tools/qa/dsp_costs.py OUT.csv SWEEP [SWEEP ...] [--his HIS.csv] [--with-stock]

Costs are in the firmware table's unit, 1/100 % of the DSP (Entry 0 Table 1's; the meter shows a hundredth of it), a dual
cab's per half. SWEEP folders are dsp_sweep.py run folders (points.jsonl), from one unit or several, plain points and knob
points (plan --knobs) alike:
- ours: per model, the heaviest of the folders' costs a copy at the model's own values (each folder's from its point of
  the most copies, as dsp_sweep.py report), the stock idle word's every-task load where it is higher;
- knobs_min, knobs_max: the same from its knob points at each end of its knobs.
HIS.csv is another measure's table (columns preset_id, measured: costs in the same unit). Rule D, for a cap of LIMIT with
BASE for the rest of the preset in place of the stock 9000 and 1500: a model the other measure puts at TRUST of its stock
cost or more costs the heavier of the two measures; any other measured model the heavier of its stock cost and ours; a
model neither measured keeps its stock cost; then a model whose knob ends cost more takes the heavier end.

OUT.csv: model_id, name, his, ours, knobs_min, knobs_max, cost, one row a model of the stock table (HX_STOMP_HXF), cost
left blank where rule D keeps the stock cost; --with-stock adds the stock column and fills every cost.
"""
import argparse
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools')]
import dsp_sweep as sw  # noqa: E402

BASE, LIMIT, TRUST = 1900, 9500, 0.7
COLUMNS = ('model_id', 'name', 'his', 'ours', 'knobs_min', 'knobs_max', 'cost')


def cost_of(row, halves=1):
    """A dsp_sweep.costs row's cost a copy in table units: the worst phase's, or the every-task load where higher."""
    return 100 * max(row['per_copy'], row.get('load_per_copy') or row['per_copy']) / halves


def measured(folders, models):
    """(ours {model: cost}, ends {model: {'min'|'max': cost}}) over the run folders."""
    ours, ends = {}, {}
    for folder in folders:
        points = sw.read_jsonl(os.path.join(folder, sw.POINTS))
        plain, knob = {}, []
        for r in sw.costs([p for p in points if p.get('knobs') or sw.made_as_now(p, models)]):
            if r.get('knobs'):
                knob.append(r)
            else:
                plain.setdefault(r['model'], []).append(r)
        for mid, rs in plain.items():
            best = max(rs, key=lambda r: (r['k'], r['per_copy']))       # the most copies: the smallest error a copy
            c = cost_of(best, models.get(mid, {}).get('halves', 1))
            ours[mid] = max(ours.get(mid, c), c)
        for r in knob:
            c = cost_of(r, models.get(r['model'], {}).get('halves', 1))
            e = ends.setdefault(r['model'], {})
            e[r['knobs']] = max(e.get(r['knobs'], c), c)
    return ours, ends


def read_his(path):
    """{model: cost} of a table with columns preset_id and measured."""
    with open(path, newline='') as f:
        return {int(r['preset_id']): int(r['measured']) for r in csv.DictReader(f) if r.get('measured') not in (None, '')}


def rule_d(stock, his, ours, ends):
    """{model: {stock, his, trusted, ours, d, ends, cost, how}} for every model of stock ({model: stock cost})."""
    out = {}
    for m, s in stock.items():
        h, o = his.get(m), ours.get(m)
        trusted = h is not None and h >= TRUST * s
        if trusted:
            d, how = max(h, o if o is not None else h), 'his and ours' if o is not None else 'his'
        elif o is not None:
            d, how = max(s, o), 'stock and ours'
        else:
            d, how = s, 'stock'
        d = round(d)
        e = ends.get(m, {})
        top = round(max(e.values())) if e else None
        out[m] = {'stock': s, 'his': h, 'trusted': trusted, 'ours': o, 'd': d, 'ends': e,
                  'cost': d if top is None else max(d, top), 'how': how if top is None or top <= d else 'knob ends'}
    return out


def rows(table, names, with_stock=False):
    out = []
    for m in sorted(table):
        r = table[m]
        e = r['ends']
        row = {'model_id': m, 'name': names.get(m, ''), 'his': '' if r['his'] is None else r['his'],
               'ours': '' if r['ours'] is None else round(r['ours']),
               'knobs_min': round(e['min']) if 'min' in e else '', 'knobs_max': round(e['max']) if 'max' in e else '',
               'cost': r['cost'] if with_stock or r['cost'] != r['stock'] else ''}
        if with_stock:
            row['stock'] = r['stock']
        out.append(row)
    return out


def write(path, table, names, with_stock=False):
    cols = list(COLUMNS[:2]) + (['stock'] if with_stock else []) + list(COLUMNS[2:])
    with open(path, 'w', newline='') as f:
        w = csv.DictWriter(f, cols)
        w.writeheader()
        w.writerows(rows(table, names, with_stock))


def stock_table(hxf):
    """({model: stock cost}, {model: name}) of the stock firmware's Table 1."""
    import dsp_models
    t1 = dsp_models.FW(dsp_models.tables(hxf)).t1
    return {m: r['cost'] for m, r in t1.items()}, {m: r['name'] for m, r in t1.items()}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('out', help='the CSV to write')
    ap.add_argument('sweeps', nargs='+', help='dsp_sweep.py run folders')
    ap.add_argument('--his', help='another measure: a CSV with columns preset_id and measured')
    ap.add_argument('--with-stock', action='store_true', help='add the stock column and fill every cost')
    a = ap.parse_args(argv)
    hxf = os.environ.get('HX_STOMP_HXF')
    if not hxf or not os.path.exists(hxf):
        sys.exit('set HX_STOMP_HXF to your stock HX Stomp 3.80.0 .hxf (the stock costs come from it)')
    missing = [f for f in a.sweeps if not os.path.exists(os.path.join(f, sw.POINTS))]
    if missing:
        sys.exit(f'no {sw.POINTS} in {", ".join(missing)}')
    stock, names = stock_table(hxf)
    ours, ends = measured(a.sweeps, sw.model_table())
    table = rule_d(stock, read_his(a.his) if a.his else {}, ours, ends)
    sw.say(f'will write {os.path.abspath(a.out)}')
    write(a.out, table, names, a.with_stock)
    low = sum(r['cost'] < r['stock'] for r in table.values())
    high = sum(r['cost'] > r['stock'] for r in table.values())
    sw.say(f'rule D (base {BASE}, limit {LIMIT}, trust {TRUST}): {len(table)} models, {low} below their stock cost, '
           f'{high} above, {len(table) - low - high} at it; measured {len(ours)}, with knob ends {len(ends)}')
    return table


if __name__ == '__main__':
    main()

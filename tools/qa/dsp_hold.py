#!/usr/bin/env python3
"""dsp_hold.py - presets held one at a time on an HX Stomp running a DSP Watch build (HX_DSP_WATCH=1), from RAM or installed.

    python tools/qa/dsp_hold.py idle OUT
    python tools/qa/dsp_hold.py ladder OUT [--seconds 120] [--from N]
    python tools/qa/dsp_hold.py combo OUT 248,238,... [--seconds 600]

Each step writes a preset into preset SLOT's edit buffer with hx_ctl (the base: that preset as the unit holds it, its Input
on USB 5/6, path B and every position after the blocks cleared), closes hx_ctl (an open session holds the unit's MIDI back),
then runs soak_run.Soak:
a 751 Hz sine at -12 dBFS into USB 5/6, USB 1/2 recorded and analysed, the unit's DSP Watch reports in unit-reports.jsonl.
After it, a summary of both goes to OUT/<step>/summary.json and to stderr (hx_ctl swallows stdout). Its times (wall clock)
tell when the write began, the preset had gone to the unit and the read back came or failed; after a write that failed, the
unit is asked once a second during the hold and each answer or silence is kept with its times (pure stock sends no reports).

- idle: a Gain at 0 dB and nothing else. The tools' baseline: no lost block, about 3000 releases a second, a report a
  second, the M4 idle task's gaps and clean time.
- ladder: an 8-block preset the stock 9000 cap admits, built up a block at a time from the lightest step; it stops at the
  first step the unit stops answering in.
- combo: the models given, in order on path A.
Nothing is saved: the stored preset in SLOT stays as it was. The unit is the one HX Stomp on USB (tools/qa/hx_unit.py).
"""
import argparse
import copy
import json
import os
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools')]
import hx_ctl  # noqa: E402
import soak_run  # noqa: E402
import soak_analyze  # noqa: E402

SLOT = 120                  # the preset whose edit buffer the runs write
USB_56 = 6                  # the Input block's source (its key 5): USB 5/6, as tools/hx_reamp.py sets it
MAGIC = 'l6-helix\x00'
GAIN = 262                  # the Gain block, kind 1, one knob (dB)
PROBE_S = 1.0
P = 150000                  # a block's period in SHARC cycles (dsp_watch.asm's P)
SPRING, SPRING63, KINKY, GEQ, HARDGATE = 248, 238, 389, 129, 122
# (name, models on path A): each step adds one block to the last
LADDER = (('2rev', (SPRING, SPRING63)),
          ('3rev', (SPRING, SPRING63, SPRING)),
          ('4rev', (SPRING, SPRING63, SPRING, SPRING63)),
          ('4rev-geq', (SPRING, SPRING63, SPRING, SPRING63, GEQ)),
          ('4rev-geq-kinky', (KINKY, SPRING, SPRING63, SPRING, SPRING63, GEQ)),
          ('4rev-geq-2kinky', (KINKY, KINKY, SPRING, SPRING63, SPRING, SPRING63, GEQ)),
          ('full', (KINKY, KINKY, HARDGATE, SPRING, SPRING63, SPRING, SPRING63, GEQ)))


def say(*a):
    os.write(2, (' '.join(str(x) for x in a) + '\n').encode())


def answers(tries=20):
    """The unit's current preset through hx_ctl, or None when it does not answer."""
    for _ in range(tries):
        try:
            with hx_ctl.HxCtl() as c:
                return c.current()
        except (Exception, SystemExit):     # hx_ctl exits when a stuck session keeps interface 0 claimed
            time.sleep(2)
    return None


def clock():
    return time.strftime('%H:%M:%S') + f'.{time.time_ns() // 1_000_000 % 1000:03d}'


def probe(s, seconds):
    """Ask the unit once a second for `seconds` while the recording s runs: [[asked, answered or gave up, it answered]]."""
    out, end = [], time.monotonic() + seconds
    while time.monotonic() < end and s.alive():
        t0, next_at = clock(), time.monotonic() + PROBE_S
        try:
            with hx_ctl.HxCtl() as c:
                c.current()
            ok = True
        except (Exception, SystemExit):
            ok = False
        out.append([t0, clock(), ok])
        s.wait(max(0.0, min(next_at, end) - time.monotonic()))
    return out


_BASE = []


def offline_base():
    """(magic, sections) to plan with, without a unit: the first factory preset's grid (hx_ctl's, from HX_STOMP_HXF) with
    every path position cleared and its Input on USB 5/6. Placing blocks and encoding read the grid only."""
    grid = copy.deepcopy(hx_ctl._factory_block_lists()[0])
    for i in hx_ctl.PATH_A_SLOTS + hx_ctl.PATH_B_SLOTS:
        grid[i] = {19: hx_ctl.EMPTY_TYPE, 20: None}
    grid[0][20][5] = USB_56
    return MAGIC, {0: {22: grid}}


def use_unit_base():
    """Read preset SLOT from the unit (selected again, so the stored one) as every later write's base, its Input on USB 5/6."""
    with hx_ctl.HxCtl() as c:
        c.select(SLOT)
        time.sleep(1.0)
        magic, sec = c.get_preset()
    sec[0][22][0][20][5] = USB_56
    _BASE[:] = [(magic, sec)]
    return magic, sec


def base():
    """A copy of the base use_unit_base() read, or offline_base() before it."""
    return copy.deepcopy(_BASE[0]) if _BASE else offline_base()


def preset_of(models):
    magic, sec = base()
    if not models:
        hx_ctl.set_model(sec, 0, 0, GAIN, kind=1, params=[0.0], clear_after=True, clear_path_b=True)
    for pos, model in enumerate(models):
        hx_ctl.set_model(sec, 0, pos, model, clear_after=pos == len(models) - 1, clear_path_b=True)
    return magic, sec


def put(models, times=None):
    times = {} if times is None else times
    magic, sec = preset_of(models)
    with hx_ctl.HxCtl() as c:
        if c.current()['preset'] != SLOT:
            c.select(SLOT)
            time.sleep(1.0)
        blob = hx_ctl.encode_preset(magic, sec, like=c.get_preset_blob())
        times['write_start'] = clock()
        c.set_preset_blob(blob)
        times['write_returned'] = clock()
        time.sleep(2.0)
        got = [b[24][25] for b in (e.get(20) for e in hx_ctl.blocks(c.get_preset()[1]))
               if isinstance(b, dict) and isinstance(b.get(24), dict)]
    return got


def unit_summary(path):
    reps = [json.loads(line) for line in open(path)] if os.path.exists(path) else []
    d = [r for r in reps if r.get('delta')]
    if not d:
        return {'reports': len(reps)}
    span = (d[-1]['time_ns'] - reps[0]['time_ns']) / 1e9
    tot = {k: sum(r['delta'][k] for r in d) for k in ('lost', 'rel', 'takes', 'runs', 'behind_in', 'behind_out',
                                                      'g80', 'g90', 'g95', 'g100', 'link_gaps', 'link_behind', 'skipped')}
    idle, cyc = sum(r['idle'] for r in d), sum(r['dcyc'] for r in d)
    cmins = [r['cmin'] for r in d if r['cmin'] < 16383]
    return {'reports': len(reps), 'bad': reps[-1].get('bad', 0), 'seconds': round(span, 1), **tot,
            'rel_per_s': round(tot['rel'] / span, 1) if span else None,
            'gmax_pct': round(max(r['gmax'] for r in d) * 16 / P * 100, 1),
            'lmax_pct': round(max(r['lmax'] for r in d) * 16 / P * 100, 1),
            'sdmax': max(r['sdmax'] for r in d),
            'frames_median': statistics.median(r['frames'] for r in d),
            'm4_idle_pct': round(100 * idle / cyc, 1) if cyc else None,
            'gaps_per_s': round(sum(r['gaps'] for r in d) / span) if span else None,
            'cmin': min(cmins) if cmins else None, 'cmax': max(r['cmax'] for r in d)}


def step(out, name, models, seconds, unit):
    folder = os.path.join(out, name)
    say(f'== {name}: {models or "Gain only"}, {seconds} s')
    times, failed = {}, False
    try:
        got = put(models, times)
        times['read_back'] = clock()
    except (Exception, SystemExit) as e:   # a write the unit stops answering in: still record the audio and the reports
        got, failed = f'write failed: {type(e).__name__}: {e}', True
        times['failed'] = clock()
    say('   preset blocks', got, times)
    with soak_run.Soak(unit, folder, seconds=seconds + 30) as s:
        s.mark(f'step {name} {list(models)}')
        probes = probe(s, seconds) if failed else []
        if not failed:
            s.wait(seconds)
    summary = {'step': name, 'models': list(models), 'blocks_read_back': got, 'times': times, 'probes': probes, 'unit': unit_summary(os.path.join(folder, 'unit-reports.jsonl'))}
    try:
        summary['audio'] = soak_analyze.report(folder)
    except (OSError, ValueError) as e:
        summary['audio'] = f'no analysis: {e}'
    times['asked_after'] = clock()
    summary['answers_after'] = answers(tries=5) is not None
    times['answered_after' if summary['answers_after'] else 'gave_up_after'] = clock()
    json.dump(summary, open(os.path.join(folder, 'summary.json'), 'w'), indent=1)
    say(json.dumps(summary))
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('what', choices=('idle', 'ladder', 'combo'))
    ap.add_argument('out')
    ap.add_argument('models', nargs='?', help='combo: model IDs, comma-separated')
    ap.add_argument('--seconds', type=int)
    ap.add_argument('--from', dest='first', type=int, default=0, help='ladder: the step to start at')
    a = ap.parse_args()
    if a.what != 'idle' and not os.path.exists(hx_ctl.FACTORY_PRESETS):
        sys.exit(f'no stock firmware at {hx_ctl.FACTORY_PRESETS}: set HX_STOMP_HXF (the models take their knobs from it)')
    import hx_unit
    unit = hx_unit.pick()
    if answers() is None:
        sys.exit('the unit does not answer hx_ctl')
    use_unit_base()
    if a.what == 'idle':
        step(a.out, 'idle', (), a.seconds or 600, unit)
    elif a.what == 'combo':
        models = tuple(int(x) for x in a.models.split(','))
        step(a.out, 'combo-' + '-'.join(map(str, models)), models, a.seconds or 600, unit)
    else:
        for name, models in LADDER[a.first:]:
            s = step(a.out, name, models, a.seconds or 120, unit)
            if not s['answers_after']:
                say(f'stopped: the unit stopped answering at {name}')
                break


if __name__ == '__main__':
    main()

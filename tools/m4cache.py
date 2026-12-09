#!/usr/bin/env python3
"""m4cache.py - the M4 code of the web page's features, made at a release for the page, which has no clang.

usage: m4cache.py <HX_Stomp_v3.80.0_0x103966115.hxf> [-o build/m4cache.json] [--release v1.0.0] [--jobs N]
       m4cache.py <HX_Stomp_XL_v3.80.0_0x103966115.hxf> --unit HX_Stomp_XL [-o build/m4cache-xl.json] [--release v1.0.0]

Runs the features of tools/patch_menu.py for every combination the page offers (each NAM slot count with each set of DSP
features that fits beside it, tools/block3.py, with each set of the other opt-ins) on the image build.py gives them (the stock
file with NAM A2 Lite added, and without it for HX_NAM_SLOTS=0: the features' code reads addresses in it), keeping what every
module assembled to (keyed by m4asm.key: a module's .inc differs with the other features built). Then it builds each
combination with build.py through those modules, as the page does, to pin its MD5, so a module missing fails here, not on
the page. The page reads the room and the costs from "dsp", in Block 3 (words: "room", "cost") and in Entry 2 (bytes: "e2_room",
"e2_cost"; a page that finds no "e2_room" counts Block 3 alone). XL releases have two combinations: every supported feature
with two NAM slots, and Real Names off or on. tools/release.py attaches each unit's cache to the GitHub release, and the Pages
workflow publishes it next to the page; m4asm reads it when HX_M4_CACHE names it. A feature with WEB_WITH rides on another's
box: "dsp" "with" lists it for the page's worker, and the box's cost counts it. A feature on several switches (a tuple FLAG) has
no place on the page of its own: the combinations with any of its switches build it, so their modules hold its code. "less"
lists the boxes that take less together than their costs add up to (tools/block3.py BESIDE), and by how much: the page and its
worker take it off when all are ticked.
Both passes run on --jobs processes at once (default: every core but two, jobs()), each build with its own work
directory (build.py --work); the result is the same as with one.
"""
import argparse
import concurrent.futures as cf
import contextlib
import functools
import hashlib
import importlib.util
import itertools
import json
import os
import subprocess
import sys
import tempfile
import time

import block3
import features
import m4asm
import patch_amp as pa
import patch_menu as pm

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
UNIT = 'HX_Stomp'                   # the default unit; XL_UNIT's cache is m4cache-xl.json
XL_UNIT = 'HX_Stomp_XL'


def web_flags(unit=UNIT):
    """The switch of every feature the page always builds (WEB True, the default), in feature order."""
    return _web(True, unit)


def web_options(unit=UNIT):
    """The switch of every feature the page offers as a checkbox, off until ticked (WEB 'opt-in'), in feature order."""
    return _web('opt-in', unit)


def web_dsp(unit=UNIT):
    """The switch of every box among the page's DSP features, off until ticked (WEB 'dsp'), in feature order: a feature with
    WEB_WITH has no box of its own."""
    return [f for f in _web('dsp', unit) if f not in sum(web_with(unit).values(), [])]


def web_with(unit=UNIT):
    """{a DSP box's switch: the switches of the features the page builds with it (their WEB_WITH)}, in feature order."""
    out = {}
    for m in features.load():
        if (switch(m) and getattr(m, 'WEB', True) == 'dsp' and getattr(m, 'WEB_WITH', None)
                and (unit != XL_UNIT or getattr(m, 'XL_PORTED', False))):
            out.setdefault(m.WEB_WITH, []).append(switch(m))
    return out


def with_riders(dsp, unit=UNIT):
    """The DSP boxes' switches dsp, each followed by those of the features built with it."""
    w = web_with(unit)
    return [g for f in dsp for g in [f] + w.get(f, [])]


def box_cost(flag, unit=UNIT):
    """The Block 3 words a DSP box takes: its feature's and those of the features built with it."""
    return sum(block3.cost(f) for f in with_riders([flag], unit))


def box_e2(flag, unit=UNIT):
    """The Entry 2 bytes a DSP box takes: its feature's and those of the features built with it."""
    return block3.entry2(0, with_riders([flag], unit)) - block3.ENTRY2_BASE[0]


def switch(feature):
    """The one switch the page offers a feature by, else None: for a feature always on (no FLAG), and for one on any of several
    (a tuple FLAG), which every page build with one of them has, as build.py does; such a feature has no WEB or WEB_WITH."""
    f = features.flags(feature)
    if len(f) > 1 and any(hasattr(feature, k) for k in ('WEB', 'WEB_WITH')):
        raise SystemExit(f'm4cache: {features.name(feature)} is on with any of {", ".join(f)}: the page builds it with them, so it '
                         'takes no WEB or WEB_WITH')
    return f[0] if len(f) == 1 else None


def box_less(unit=UNIT):
    """[{"boxes": DSP boxes, "cost": words, "e2_cost": bytes}]: what each set of boxes, all ticked, takes less than their costs add up
    to (tools/block3.py BESIDE)."""
    box = {g: f for f in web_dsp(unit) for g in with_riders([f], unit)}
    out = []
    for f, g in block3.BESIDE.items():
        if f in box and g in box and box[f] != box[g]:
            both = with_riders([box[f], box[g]], unit)
            out.append({'boxes': sorted({box[f], box[g]}),
                        'cost': box_cost(box[f], unit) + box_cost(box[g], unit) - sum(block3.cost(x, both) for x in both),
                        'e2_cost': box_e2(box[f], unit) + box_e2(box[g], unit) - (block3.entry2(0, both) - block3.ENTRY2_BASE[0])})
    return out


def _web(kind, unit=UNIT):
    return [switch(m) for m in features.load() if switch(m) and getattr(m, 'WEB', True) == kind
            and (unit != XL_UNIT or getattr(m, 'XL_PORTED', False))]


def combo_key(flags):
    return '+'.join(sorted(flags))


def subsets(flags):
    return [list(c) for n in range(len(flags) + 1) for c in itertools.combinations(flags, n)]


def slots_flag(slots):
    """The NAM slot count as the pseudo-flag a combination's key and built_md5's environment take."""
    return f'{block3.VAR}={slots}'


def nam_base(stock, d, unit=UNIT):
    """The image build.py hands tools/patch_menu.py: build.py's STEPS on the stock file, written in the directory d."""
    spec = importlib.util.spec_from_file_location('build', os.path.join(ROOT, 'build.py'))
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    src = stock
    for k, step in enumerate(build.STEPS[unit]):
        dst = os.path.join(d, f'nam_lite_{k}.l6ia')
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'patch_amp.py'), step[0], src, dst, *step[1:]],
                           cwd=ROOT, capture_output=True, text=True)
        if r.returncode:
            raise SystemExit(f'm4cache: patch_amp.py {step[0]} failed:\n{r.stdout}{r.stderr}')
        src = dst
    return src


@functools.lru_cache(maxsize=None)
def image(stock, nam, unit=UNIT):
    """The image build.py hands tools/patch_menu.py: with NAM A2 Lite (nam), or the stock file's (HX_NAM_SLOTS=0)."""
    with tempfile.TemporaryDirectory() as d:
        return pa.load_l6ia_from_any(nam_base(stock, d, unit) if nam else stock)[0]


def flag_env(flags):
    """The environment flags turn on: '1' each, a 'VAR=value' one set to its value."""
    return dict(f.split('=', 1) if '=' in f else (f, '1') for f in flags)


@contextlib.contextmanager
def build_env(env):
    """os.environ's HX_ variables as build.py's would be (features read some through it), restored after."""
    saved = {k: v for k, v in os.environ.items() if k.startswith('HX_')}
    for k in saved:
        del os.environ[k]
    os.environ.update(env)
    try:
        yield
    finally:
        for k in [k for k in os.environ if k.startswith('HX_')]:
            del os.environ[k]
        os.environ.update(saved)


def modules(stock, flags, nam=True, out=None, unit=UNIT):
    """{m4asm.key: {code, symbols}} of every module the features of flags assemble, on the image with NAM A2 Lite (nam) or without,
    added to out: a module already in it isn't assembled again."""
    out, assemble = {} if out is None else out, m4asm.assemble_module

    def keep(src, include=()):
        k = m4asm.key(src, include)
        if k not in out:
            code, symbols = assemble(src, include)
            out[k] = {'code': code.hex(), 'symbols': symbols}
        return bytes.fromhex(out[k]['code']), out[k]['symbols']

    layout = pm.XL_MENU if unit == XL_UNIT else pm.STOMP_MENU
    data, env = image(stock, nam, unit), flag_env(flags)
    m4asm.assemble_module = keep
    try:
        with build_env(env):
            pm.menu_entries(lambda e: pa.get_entry_swapped(data, e), env=env, layout=layout)
    finally:
        m4asm.assemble_module = assemble
    return out


def built_md5(stock, flags, cache=None, unit=UNIT):
    """The MD5 of build.py's .hxf with flags on (a 'VAR=value' one set to its value) and no other HX_ variable, its modules from
    the m4cache.json cache, as the page builds, when given. Its files go in a directory of its own (build.py --work), so builds
    can run at once."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('HX_')}
    env.update(flag_env(flags))
    if cache:
        env[m4asm.CACHE] = os.path.abspath(cache)
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, 'out.hxf')
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'build.py'), os.path.abspath(stock), '-o', out, '--no-check',
                            '--work', os.path.join(d, 'work')],
                           env=env, cwd=ROOT, capture_output=True, text=True)
        if r.returncode or 'ALL OK' not in r.stdout:
            raise SystemExit(f'm4cache: the build with {combo_key(flags) or "no features"} failed:\n{r.stdout}{r.stderr}')
        return hashlib.md5(open(out, 'rb').read()).hexdigest()


def combos(unit=UNIT):
    """The flags of every combination the page offers: each NAM slot count with each set of DSP features that fits beside it,
    with each set of the other opt-ins."""
    flags, options, dsp = web_flags(unit), web_options(unit), web_dsp(unit)
    if unit == XL_UNIT:
        options = [option for option in options if option == 'HX_REAL_NAMES']
        if not options:
            raise SystemExit('m4cache: XL releases require the Real Names option')
        if not block3.fits(2, dsp):
            raise SystemExit('m4cache: XL DSP features do not fit beside two NAM slots')
        return [flags + with_riders(dsp, unit) + o + [slots_flag(2)] for o in subsets(options)]
    slots = block3.SLOTS
    return [flags + d + o + [slots_flag(s)] for s in slots
            for d in (with_riders(subset, unit) for subset in subsets(dsp)) if block3.fits(s, d)
            for o in subsets(options)]


def jobs():
    """How many processes make() runs at once by default: every core but two. On a MacBook Air M2 (4 performance and 4
    efficiency cores) a sample of 24 combinations took 20.6 s each on 1 and 5.3 s on 6 (2026-12-07, next a0c6633); on an
    earlier tree 5.0 s on 4, 4.3 s on 6 and 4.4 s on 8: more than 6 gains nothing, and two cores stay free for the rest of
    the machine."""
    return max(1, (os.cpu_count() or 1) - 2)


def job_count(text):
    """argparse type of --jobs: a whole number of processes, 1 or more."""
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError(f'{n}: needs 1 or more')
    return n


_SEEN = {}                          # a worker process's modules so far: each assembles a module once


def _modules_of(stock, flags, unit=UNIT):
    """The modules of flags that this worker process hadn't assembled yet."""
    before = set(_SEEN)
    modules(stock, flags, nam=flag_env(flags)[block3.VAR] != '0', out=_SEEN, unit=unit)
    return {k: _SEEN[k] for k in _SEEN.keys() - before}


def _all(pool, fn, args, what):
    """fn(*a) for each a of args on pool, every task queued at once (a free worker takes the next), results in args' order;
    the first failure stops the rest. A line every 5 %, since a release runs for hours."""
    futures = {pool.submit(fn, *a): i for i, a in enumerate(args)}
    out, t0, step = [None] * len(args), time.monotonic(), max(1, len(args) // 20)
    try:
        for n, f in enumerate(cf.as_completed(futures), 1):
            out[futures[f]] = f.result()
            if n % step == 0 or n == len(args):
                print(f'm4cache: {what} {n}/{len(args)} in {(time.monotonic() - t0) / 60:.1f} min', flush=True)
    except BaseException:
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    return out


def make(stock, release=None, n=None, only=None, unit=UNIT):
    """unit's m4cache.json of every combination (only: of these combinations alone), n processes at once (default jobs()).
    With n above 1 the workers are spawned (macOS), and each imports the caller's main module again: a script that calls
    make() needs an if __name__ == '__main__' guard, or it fails with BrokenProcessPool."""
    if os.environ.get(m4asm.CACHE):
        raise SystemExit(f'm4cache: unset {m4asm.CACHE}: this assembles with clang')
    if unit not in (UNIT, XL_UNIT):
        raise SystemExit(f'm4cache: unknown device {unit!r}')
    flags, options, dsp = web_flags(unit), web_options(unit), web_dsp(unit)
    costs = {f: box_cost(f, unit) for f in dsp}
    e2_costs = {f: box_e2(f, unit) for f in dsp}
    less = box_less(unit)
    if unit == XL_UNIT:
        options = [option for option in options if option == 'HX_REAL_NAMES']
        flags, dsp = flags + with_riders(dsp, unit), []
    every, n = only or combos(unit), n or jobs()
    # a module's key covers its .inc, which differs with the other features built, so each combination keeps its own;
    # a module two workers both assemble is the same (its key covers its source)
    mods = {}
    if n == 1:
        for c in every:
            modules(stock, c, nam=flag_env(c)[block3.VAR] != '0', out=mods, unit=unit)
    else:
        with cf.ProcessPoolExecutor(n) as pool:
            for part in _all(pool, _modules_of, [(stock, c, unit) for c in every], 'modules'):
                mods.update(part)
    mods = dict(sorted(mods.items()))
    with tempfile.TemporaryDirectory() as d:
        cache = os.path.join(d, 'm4cache.json')
        with open(cache, 'w') as f:
            json.dump({'modules': mods}, f)
        # each build is a build.py process: threads only wait for them
        with cf.ThreadPoolExecutor(n) as pool:
            sums = _all(pool, built_md5, [(stock, c, cache, unit) for c in every], 'builds')
        md5 = {combo_key(c): s for c, s in zip(every, sums)}
    slots = (2,) if unit == XL_UNIT else block3.SLOTS
    return {'release': release, 'unit': unit, 'features': flags, 'options': options,
            'dsp': {'features': dsp, 'slots': list(slots), 'room': {str(s): block3.words(s) for s in slots},
                    'cost': costs, 'with': {f: w for f, w in web_with(unit).items() if f in costs},
                    'e2_room': {str(s): block3.ENTRY2_MAX - block3.ENTRY2_BASE[s] for s in slots},
                    'e2_cost': e2_costs, 'less': less},
            'md5': {unit: md5}, 'modules': mods}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('stock', help='the stock device 3.80.0 .hxf')
    ap.add_argument('--unit', choices=(UNIT, XL_UNIT), default=UNIT)
    ap.add_argument('-o', '--out')
    ap.add_argument('--release', help='the release tag it is made for, shown on the page')
    ap.add_argument('--jobs', type=job_count, help=f'processes at once (default {jobs()}: every core but two)')
    a = ap.parse_args()
    out = a.out or os.path.join(ROOT, 'build', 'm4cache-xl.json' if a.unit == XL_UNIT else 'm4cache.json')
    cache = make(a.stock, a.release, n=a.jobs, unit=a.unit)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, 'w') as f:
        json.dump(cache, f, separators=(',', ':'), sort_keys=True)
    print(f'[+] Wrote {out}: {len(cache["modules"])} modules for {", ".join(cache["features"])}')


if __name__ == '__main__':
    main()

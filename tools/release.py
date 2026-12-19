#!/usr/bin/env python3
"""release.py - publish an HXtra release: a GitHub release of the commit you're on, with the web page's M4 code
(tools/m4cache.py) attached, which the Pages workflow (.github/workflows/pages.yml) then publishes with the page.

usage: release.py <HX_Stomp_v3.80.0_0x103966115.hxf> <tag> --xl-stock HX_Stomp_XL_v3.80.0_0x103966115.hxf
                   [--notes "text"] [--dry-run] [--jobs N]

Run it on a Mac (the code is assembled with clang) from a clean checkout of a pushed commit, usually main, with node and npm
installed. It refuses a tag the boot text doesn't show when that text is a version (tools/features/splash.py TEXT). Each cache is
made with tools/m4cache.py --one-pass --payload, and the page's own Pyodide must pack the HX Stomp's default build to the same
.hxf as build.py (pack_check). --dry-run makes both caches and stops before the release.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

import m4cache
from features import splash

ROOT = m4cache.ROOT
WORKER = os.path.join(ROOT, 'web', 'firmware-worker.js')
# web/firmware-worker.js's build step: tools/hxf.py pack, run by the worker's Pyodide (argv: node_modules, hxf.py, image, stock)
NODE_PACK = r"""
const { loadPyodide } = require(process.argv[1] + '/pyodide');
const fs = require('fs');
(async () => {
  const [, , hxf, image, stock] = process.argv;
  const py = await loadPyodide();
  py.FS.mkdir('/w');
  py.FS.writeFile('/w/hxf.py', fs.readFileSync(hxf));
  py.FS.writeFile('/w/in.l6ia', fs.readFileSync(image));
  py.FS.writeFile('/w/stock.hxf', fs.readFileSync(stock));
  process.stdout.write(py.runPython(
    "import contextlib, hashlib, io, runpy, sys\n" +
    "sys.argv = ['/w/hxf.py', 'pack', '/w/in.l6ia', '/w/out.hxf', '--donor', '/w/stock.hxf']\n" +
    "with contextlib.redirect_stdout(io.StringIO()):\n" +
    "    runpy.run_path('/w/hxf.py', run_name='__main__')\n" +
    "hashlib.md5(open('/w/out.hxf', 'rb').read()).hexdigest()"));
})().catch((e) => { console.error(e); process.exit(1); });
"""


def git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def repo(url):
    """owner/name of a GitHub remote URL."""
    m = re.search(r'github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$', url)
    if not m:
        raise SystemExit(f'release: {url} is not a GitHub repository')
    return m.group(1)


def check_version(tag, text):
    if not re.fullmatch(r'v\d+\.\d+\.\d+(-[\w.]+)?', tag):
        raise SystemExit(f'release: {tag} is not a version tag such as v1.0.0')
    if re.match(r'v\d', text) and text != tag:
        raise SystemExit(f'release: the boot text says {text} (tools/features/splash.py TEXT), not {tag}')


def pyodide_version(worker=WORKER):
    """The Pyodide the page builds with: web/firmware-worker.js's PYODIDE."""
    m = re.search(r'var PYODIDE = "https://cdn\.jsdelivr\.net/pyodide/v([\d.]+)/full/";', open(worker).read())
    if not m:
        raise SystemExit(f'release: no Pyodide version in {worker}')
    return m.group(1)


def pack_check(stock, cache):
    """The page's default combination, built with build.py through cache, then its image packed by tools/hxf.py under the
    page's Pyodide (npm, run in node): both .hxf must be the same bytes, or a page build's .hxf could differ from build.py's."""
    combo = m4cache.page_default(m4cache.combos())
    if combo is None:
        raise SystemExit("release: web/index.html's default boxes are no combination m4cache builds")
    with tempfile.TemporaryDirectory() as d:
        out, work = os.path.join(d, 'out.hxf'), os.path.join(d, 'work')
        env = {k: v for k, v in os.environ.items() if not k.startswith('HX_')} | m4cache.flag_env(combo)
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'build.py'), os.path.abspath(stock), '-o', out, '--no-check',
                            '--work', work], env=env | {m4cache.m4asm.CACHE: os.path.abspath(cache)}, cwd=ROOT,
                           capture_output=True, text=True)
        if r.returncode or 'ALL OK' not in r.stdout:
            raise SystemExit(f'release: the pack check build failed:\n{r.stdout}{r.stderr}')
        r = subprocess.run(['npm', 'install', '--prefix', d, '--ignore-scripts', '--no-audit', '--no-fund',
                            f'pyodide@{pyodide_version()}'],
                           capture_output=True, text=True)
        if r.returncode:
            raise SystemExit(f'release: npm could not install Pyodide:\n{r.stdout}{r.stderr}')
        r = subprocess.run(['node', '-e', NODE_PACK, os.path.join(d, 'node_modules'), os.path.join(ROOT, 'tools', 'hxf.py'),
                            os.path.join(work, 'nam_lite.l6ia'), os.path.abspath(stock)], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit(f'release: Pyodide could not pack the image:\n{r.stdout}{r.stderr}')
        want = hashlib.md5(open(out, 'rb').read()).hexdigest()
        if r.stdout.strip() != want:
            raise SystemExit(f'release: Pyodide packs {m4cache.combo_key(combo)} to {r.stdout.strip()}, build.py to {want}')
    print(f'[+] Pyodide {pyodide_version()} packs the same .hxf as build.py ({want})')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('stock', help='the stock HX Stomp 3.80.0 .hxf')
    ap.add_argument('tag', help='the release, e.g. v1.0.0')
    ap.add_argument('--xl-stock', required=True, help='the stock HX Stomp XL 3.80.0 .hxf')
    ap.add_argument('--notes', help='the release notes (default: generated from the pull requests since the last one)')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--jobs', type=m4cache.job_count, help=f'builds at once (default {m4cache.jobs()}: every core but two)')
    a = ap.parse_args()
    check_version(a.tag, splash.TEXT)
    for tool in ('node', 'npm'):
        if not shutil.which(tool):
            raise SystemExit(f"release: {tool} is needed to check the page's Pyodide pack (pack_check)")
    if git('status', '--porcelain', '--untracked-files=no'):
        raise SystemExit('release: commit or put away your changes first: the release is of the commit, not the files')
    sha = git('rev-parse', 'HEAD')
    if not git('branch', '-r', '--contains', sha):
        raise SystemExit('release: push this commit first')
    if git('rev-parse', '-q', '--verify', f'refs/tags/{a.tag}'):
        raise SystemExit(f'release: {a.tag} exists already')
    out = os.path.join(ROOT, 'build', 'm4cache.json')
    cache = m4cache.make(a.stock, a.tag, n=a.jobs, one_pass=True, payload=True)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, 'w') as f:
        json.dump(cache, f, separators=(',', ':'), sort_keys=True)
    print(f'[+] Wrote {out}: {len(cache["modules"])} modules for {", ".join(cache["features"])}')
    pack_check(a.stock, out)
    xl_out = os.path.join(ROOT, 'build', 'm4cache-xl.json')
    xl_cache = m4cache.make(a.xl_stock, a.tag, a.jobs, unit=m4cache.XL_UNIT, one_pass=True, payload=True)
    with open(xl_out, 'w') as f:
        json.dump(xl_cache, f, separators=(',', ':'), sort_keys=True)
    print(f'[+] Wrote {xl_out}: {len(xl_cache["modules"])} modules for {", ".join(xl_cache["features"])}')
    assets = [out, xl_out]
    if a.dry_run:
        return
    cmd = ['gh', 'release', 'create', a.tag, *assets, '-R', repo(git('remote', 'get-url', 'origin')), '--target', sha,
           '--title', f'HXtra {a.tag}', *(['--notes', a.notes] if a.notes else ['--generate-notes'])]
    subprocess.run(cmd, cwd=ROOT, check=True)
    print(f'[+] Released {a.tag}; the Pages workflow publishes the page for it')


if __name__ == '__main__':
    main()

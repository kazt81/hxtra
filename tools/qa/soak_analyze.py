#!/usr/bin/env python3
"""soak_analyze.py - find dropouts, repeated blocks and clicks in a soak_mac recording, and tell DSP faults from Mac ones.

    python3 tools/qa/soak_analyze.py OUTDIR [--watch] [--keep N] [--report]

OUTDIR is what tools/mac/soak_mac.swift writes: chunk-NNNNNN.wav and events.jsonl. Each finished chunk is read with
the end of the one before it, so a fault on a chunk boundary is still seen; results go to OUTDIR/analysis.jsonl, one
line a chunk, and a second of audio around each fault not explained by the Mac or a control change to OUTDIR/snips/.
--watch keeps reading until soak_mac logs its end; --keep N deletes analysed chunks but the newest N (a 72-hour run
would otherwise fill the disk: 2 channels are 1.4 GB an hour). --report sums analysis.jsonl and, for a DSP Watch build,
matches the faults with the unit's reports (OUTDIR/unit-reports.jsonl, written by tools/qa/soak_run.py).

What it finds, per recorded channel:
- zero: a run of exact zeros, ZERO_MIN to MUTE_MIN samples long, with sound on both sides (a dropout).
- mute: the same, longer than MUTE_MIN (a gated test signal's pauses are mutes; for a steady signal, a fault).
- repeat: a run of at least REPEAT_MIN samples equal, bit for bit, to the samples LAG earlier, for LAG 16, 32 and 48
  (the SHARC's 16-sample blocks: a block not computed in time leaves an older block in its slot; 48 is also one
  USB packet). Near-silent and constant stretches are not counted.
- click: a 64-sample block whose largest second difference is CLICK_RATIO times the median of the blocks around it.
Each fault is then put in one class, the first that fits:
- mac: within MAC_WINDOW of a gap in the device's sample times, a frame soak_mac dropped, a Core Audio overload, an
  input stall, or after a gap on the output side (that one reaches the recording after the unit's own latency).
- control: within CONTROL_WINDOW after a "midi" mark (a switch the test made on purpose).
- load: while the Mac's load average, from "load" marks, is above LOAD_LIMIT.
- start: in the first START_SKIP seconds of the recording.
- dsp: everything else; these are the faults the test counts.
Marks a test script writes to soak_mac's standard input: "midi NS HEX..." (NS = time.monotonic_ns() at the send),
"load AVG1" (uptime's 1-minute average). The latency of a "midi" mark is the time to the first 16-sample block whose
level (RMS over one cycle of the 751 Hz tone) moved by LATENCY_DB from the 100 ms before the send.
A DSP Watch report counts the blocks the SHARC lost (lost) up to its snapshot, and arrives LOST_BEFORE before to LOST_AFTER
after a fault from such a block: the lost block reaches the M4 within a window (about 85 ms), the next snapshot comes within
a second, its first CC about 10 ms after it, and a lost block late in a second goes to the report after. --report counts the
dsp faults with a report in that span whose lost went up, those without one, and the reports whose lost went up with no dsp
fault in the same span before them, besides the reports, the bad ones the run dropped and the "unit report gap" marks
(DSP Watch's reports stopped for 5 s: a freeze candidate).
"""
import argparse
import glob
import json
import os
import re
import struct
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dsp_watch_rx  # noqa: E402

RATE = 48000
ZERO_MIN = 8
MUTE_MIN = 4800                # 100 ms
REPEAT_MIN = 16
REPEAT_LAGS = (16, 32, 48)
QUIET = 2.0 ** -20            # about -120 dBFS: below this a stretch is silence, not a block
CONTEXT_RMS = 1e-3            # -60 dBFS: "sound on both sides" of a zero run
CLICK_BLOCK = 64
CLICK_RATIO = 8.0
CLICK_FLOOR = 1e-3
CLICK_SPAN = 32               # blocks on each side for the median
CARRY = 65536                 # samples of the previous chunk read again with each chunk (> LATENCY_MAX + 0.1 s)
MARGIN = 512                  # a fault starting this close to a stretch's end is left to the next stretch
MAC_WINDOW = 0.05
OUTPUT_DELAY = 0.2
CONTROL_WINDOW = 0.5
LOAD_LIMIT = 30.0
LATENCY_DB = 3.0
LATENCY_WINDOW = 64
START_SKIP = 1.0              # seconds at the start of a recording: the unit's own fade-in, not counted
LATENCY_MAX = 1.0
SNIPS_PER_CHUNK = 20
LOST_BEFORE = 0.2             # seconds: a report this long before a fault may hold its lost block (the audio's longer latency)
LOST_AFTER = 2.2              # and this long after it (the next report, or the one after for a block lost near a snapshot)


def read_wav(path):
    """(samples as float32 frames x channels, rate) of a 32-bit float WAV."""
    with open(path, 'rb') as f:
        data = f.read()
    if data[:4] != b'RIFF' or data[8:12] != b'WAVE':
        raise ValueError(f'{path}: not a WAV file')
    pos, fmt, body = 12, None, None
    while pos + 8 <= len(data):
        tag, size = data[pos:pos + 4], struct.unpack('<I', data[pos + 4:pos + 8])[0]
        if tag == b'fmt ':
            fmt = struct.unpack('<HHIIHH', data[pos + 8:pos + 24])
        elif tag == b'data':
            body = data[pos + 8:pos + 8 + size]
            break
        pos += 8 + size + (size & 1)
    if fmt is None or body is None or fmt[0] != 3 or fmt[5] != 32:
        raise ValueError(f'{path}: not 32-bit float')
    ch = fmt[1]
    x = np.frombuffer(body[:len(body) // (4 * ch) * 4 * ch], dtype='<f4').reshape(-1, ch)
    return x, fmt[2]


def write_wav(path, x, rate=RATE):
    x = np.asarray(x, dtype='<f4')
    if x.ndim == 1:
        x = x[:, None]
    body = x.tobytes()
    head = b'RIFF' + struct.pack('<I', 36 + len(body)) + b'WAVE' + b'fmt ' + struct.pack(
        '<IHHIIHH', 16, 3, x.shape[1], rate, rate * x.shape[1] * 4, x.shape[1] * 4, 32) + b'data' + struct.pack('<I', len(body))
    with open(path, 'wb') as f:
        f.write(head + body)


def runs(mask):
    """(start, length) of each run of True in a boolean array."""
    m = np.concatenate(([False], np.asarray(mask, bool), [False]))
    d = np.flatnonzero(m[1:] != m[:-1])
    return list(zip(d[0::2].tolist(), (d[1::2] - d[0::2]).tolist()))


def find_zero_runs(x, min_len=ZERO_MIN, max_len=None, ctx=256, ctx_rms=CONTEXT_RMS):
    """Runs of exact zeros, min_len to max_len long, with sound on both sides: [(start, length)]."""
    found = []
    for s, n in runs(x == 0):
        if n < min_len or (max_len is not None and n > max_len) or s == 0 or s + n >= len(x):
            continue
        before, after = x[max(0, s - ctx):s], x[s + n:s + n + ctx]
        if len(before) and len(after) and np.sqrt(np.mean(before ** 2)) > ctx_rms and np.sqrt(np.mean(after ** 2)) > ctx_rms:
            found.append((s, n))
    return found


def find_repeats(x, lags=REPEAT_LAGS, min_len=REPEAT_MIN, quiet=QUIET):
    """Runs of samples equal to those lag earlier, at least min_len long and not silence or a constant:
    [(start, length, lag)], start the first repeated sample. A run found at a shorter lag hides the same run at a
    longer one (a constant stretch repeats at every lag)."""
    found, taken = [], np.zeros(len(x), bool)
    loud = np.abs(x) > quiet
    for lag in lags:
        if len(x) <= lag:
            continue
        eq = (x[lag:] == x[:-lag]) & loud[lag:]
        for s, n in runs(eq):
            if n < min_len:
                continue
            seg = x[s + lag:s + lag + n]
            if np.ptp(seg) == 0 or taken[s + lag:s + lag + n].any():
                continue
            taken[s + lag:s + lag + n] = True
            found.append((s + lag, n, lag))
    return sorted(found)


def find_clicks(x, block=CLICK_BLOCK, ratio=CLICK_RATIO, floor=CLICK_FLOOR, span=CLICK_SPAN):
    """64-sample blocks whose largest second difference stands out from the blocks around them: [(start, peak, ref)]."""
    if len(x) < 3 * block:
        return []
    d2 = np.abs(x[2:] - 2 * x[1:-1] + x[:-2])
    nb = len(d2) // block
    m = d2[:nb * block].reshape(nb, block).max(axis=1)
    pad = np.concatenate((np.full(span, np.nan), m, np.full(span, np.nan)))
    win = np.lib.stride_tricks.sliding_window_view(pad, 2 * span + 1).copy()
    win[:, span] = np.nan                       # not the block itself
    ref = np.nanmedian(win, axis=1)
    hit = (m > floor) & (m > ratio * np.maximum(ref, 1e-12))
    return [(int(i * block + 1), float(m[i]), float(ref[i])) for i in np.flatnonzero(hit)]


def level_db(x):
    r = float(np.sqrt(np.mean(np.asarray(x, np.float64) ** 2))) if len(x) else 0.0
    return 20 * np.log10(r) if r > 0 else -200.0


class Timeline:
    """Frame <-> host nanoseconds from soak_mac's anchors, and the Mac-side events, control marks and load marks."""

    def __init__(self, events):
        self.events = events
        anchors = [e for e in events if e.get('ev') == 'anchor']
        self.af = np.array([e['frame'] for e in anchors], float)
        self.at = np.array([e['t'] for e in anchors], float)
        start = next((e for e in events if e.get('ev') == 'start'), {})
        self.rate = start.get('rate', RATE)
        self.mac_frames = []                      # frames of input-side faults
        self.mac_times = []                       # host times of faults placed by time
        self.out_times = []                       # output-side gaps
        for e in events:
            kind = e.get('ev')
            if kind in ('input_gap', 'dropped'):
                self.mac_frames.append(e['frame'])
            elif kind in ('overload', 'input_stall', 'device_gone'):
                self.mac_times.append(e['t'])
            elif kind == 'output_gap':
                self.out_times.append(e['t'])
        self.controls, self.loads = [], []
        for e in events:
            if e.get('ev') != 'mark':
                continue
            f = e.get('text', '').split()
            if f[:1] == ['midi'] and len(f) >= 2 and f[1].isdigit():
                self.controls.append((int(f[1]), ' '.join(f[2:])))
            elif f[:1] == ['load'] and len(f) >= 2:
                try:
                    self.loads.append((e['t'], float(f[1])))
                except ValueError:
                    pass

    @staticmethod
    def _map(v, xs, ys, scale):
        """ys at v, interpolated between anchors and extended at the ends by scale (ys per xs)."""
        if len(xs) == 0:
            return None
        if v <= xs[0]:
            return float(ys[0] + (v - xs[0]) * scale)
        if v >= xs[-1]:
            return float(ys[-1] + (v - xs[-1]) * scale)
        return float(np.interp(v, xs, ys))

    def t_of(self, frame):
        return self._map(frame, self.af, self.at, 1e9 / self.rate)

    def frame_of(self, t):
        return self._map(t, self.at, self.af, self.rate / 1e9)

    def load_at(self, t):
        before = [v for tt, v in self.loads if tt <= t]
        return before[-1] if before else None

    def classify(self, frame):
        if frame < START_SKIP * self.rate:
            return 'start'
        w = MAC_WINDOW * self.rate
        if any(abs(frame - f) <= w for f in self.mac_frames):
            return 'mac'
        t = self.t_of(frame)
        if t is None:
            return 'dsp'
        if any(abs(t - tt) <= MAC_WINDOW * 1e9 for tt in self.mac_times):
            return 'mac'
        if any(0 <= t - tt <= (OUTPUT_DELAY + MAC_WINDOW) * 1e9 for tt in self.out_times):
            return 'mac'
        if any(0 <= t - tt <= CONTROL_WINDOW * 1e9 for tt, _ in self.controls):
            return 'control'
        load = self.load_at(t)
        if load is not None and load > LOAD_LIMIT:
            return 'load'
        return 'dsp'


def read_events(outdir):
    path = os.path.join(outdir, 'events.jsonl')
    if not os.path.exists(path):
        return []
    out = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass                      # a line soak_mac is still writing
    return out


def read_reports(outdir):
    """The good reports soak_run.py wrote, in order; [] when there are none."""
    path = os.path.join(outdir, dsp_watch_rx.REPORTS)
    if not os.path.exists(path):
        return []
    out = []
    with open(path) as f:
        for line in f:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass                      # a line soak_run is still writing
    return out


def match_lost(fault_times, reports, before=LOST_BEFORE, after=LOST_AFTER):
    """(heard, unheard, unexplained) of dsp faults at fault_times (host ns) and DSP Watch reports: the faults with a report from
    before seconds before to after seconds after them whose lost went up, the faults without one, and the times of the reports
    whose lost went up with no fault in that span. A report with no difference (the run's first) matches nothing."""
    up = [r['time_ns'] for r in reports if r.get('delta') and r['delta']['lost'] > 0]
    heard = sum(1 for t in fault_times if any(t - before * 1e9 <= u <= t + after * 1e9 for u in up))
    unexplained = [u for u in up if not any(u - after * 1e9 <= t <= u + before * 1e9 for t in fault_times)]
    return heard, len(fault_times) - heard, unexplained


def find_faults(x, first_frame):
    """Every fault in x (frames x channels), frames counted from first_frame."""
    faults = []
    for ch in range(x.shape[1]):
        col = x[:, ch]
        for s, n in find_zero_runs(col):
            kind = 'mute' if n > MUTE_MIN else 'zero'
            faults.append({'kind': kind, 'ch': ch + 1, 'frame': first_frame + s, 'len': n})
        for s, n, lag in find_repeats(col):
            faults.append({'kind': 'repeat', 'ch': ch + 1, 'frame': first_frame + s, 'len': n, 'lag': lag})
        for s, peak, ref in find_clicks(col):
            faults.append({'kind': 'click', 'ch': ch + 1, 'frame': first_frame + s, 'peak': round(peak, 6), 'ref': round(ref, 6)})
    return faults


def latencies(x, first_frame, tl, done):
    """Latency of each control mark whose answer lies in x and that is not in done: [{mark, sent, latency_ms}].
    The level is the RMS over LATENCY_WINDOW samples (one cycle of the 751 Hz test tone, so it does not ripple),
    taken every 16 samples; the change is placed at the middle of the first window LATENCY_DB away from the level
    of the 100 ms before the send."""
    out = []
    mono = np.asarray(x, np.float64).mean(axis=1) if np.ndim(x) == 2 else np.asarray(x, np.float64)
    win, step = LATENCY_WINDOW, 16
    for t_send, what in tl.controls:
        if t_send in done:
            continue
        f0 = tl.frame_of(t_send)
        if f0 is None:
            continue
        i0 = int(round(f0)) - first_frame
        if i0 - int(0.1 * RATE) < 0 or i0 + int(LATENCY_MAX * RATE) > len(mono):
            continue                                  # not all in this stretch: a later chunk has it
        done.add(t_send)
        ref = level_db(mono[i0 - int(0.1 * RATE):i0])
        hit = None
        for end in range(i0 + win, i0 + int(LATENCY_MAX * RATE), step):
            if abs(level_db(mono[end - win:end]) - ref) > LATENCY_DB:
                hit = end - win // 2
                break
        ms = None if hit is None else (tl.t_of(first_frame + hit) - t_send) / 1e6
        out.append({'mark': what, 'sent': t_send, 'latency_ms': None if ms is None else round(ms, 2)})
    return out


def analyse_chunk(path, first_frame, carry, tl, done, final=True):
    """(result line, new carry). carry is the end of the previous chunk (frames x channels) or None. A fault starting
    in the last MARGIN samples is left to the next chunk unless this one is the last."""
    x, rate = read_wav(path)
    if rate != RATE:
        raise ValueError(f'{path}: {rate} Hz')
    joined = x if carry is None else np.concatenate((carry, x))
    base = first_frame - (0 if carry is None else len(carry))
    lo = base if carry is None else first_frame - MARGIN
    hi = base + len(joined) - (0 if final else MARGIN)
    faults = [f for f in find_faults(joined, base) if lo <= f['frame'] < hi]
    for f in faults:
        f['class'] = tl.classify(f['frame'])
        t = tl.t_of(f['frame'])
        f['t'] = None if t is None else int(t)
    per_sec = []
    for s in range(0, len(x) - RATE + 1, RATE):
        seg = x[s:s + RATE]
        d1 = np.diff(seg, axis=0)
        per_sec.append({'frame': first_frame + s,
                        'db': [round(level_db(seg[:, c]), 2) for c in range(x.shape[1])],
                        'hf_db': [round(level_db(d1[:, c]) - level_db(seg[:, c]), 2) for c in range(x.shape[1])]})
    counts = {}
    for f in faults:
        key = f"{f['class']}:{f['kind']}"
        counts[key] = counts.get(key, 0) + 1
    line = {'chunk': os.path.basename(path), 'first_frame': first_frame, 'frames': len(x), 't0': tl.t_of(first_frame),
            'counts': counts, 'faults': faults, 'per_second': per_sec, 'latency': latencies(joined, base, tl, done)}
    return line, joined[-CARRY:].copy()


def snip(outdir, joined_path, fault, first_frame):
    x, _ = read_wav(joined_path)
    i = fault['frame'] - first_frame
    lo, hi = max(0, i - RATE // 2), min(len(x), i + RATE // 2)
    os.makedirs(os.path.join(outdir, 'snips'), exist_ok=True)
    write_wav(os.path.join(outdir, 'snips', f"{fault['frame']:012d}-{fault['kind']}-ch{fault['ch']}.wav"), x[lo:hi])


def run(outdir, watch=False, keep=None, poll=2.0):
    state_path = os.path.join(outdir, 'analysis-state.json')
    state = json.load(open(state_path)) if os.path.exists(state_path) else {'next': 0, 'done_marks': []}
    carry_path = os.path.join(outdir, 'analysis-carry.npy')
    carry = np.load(carry_path) if os.path.exists(carry_path) and state['next'] > 0 else None
    done = set(state['done_marks'])
    while True:
        events = read_events(outdir)
        tl = Timeline(events)
        chunks = {e['index']: e for e in events if e.get('ev') == 'chunk'}
        progressed = False
        while state['next'] in chunks:
            c = chunks[state['next']]
            path = c['file']
            final = any(e.get('ev') == 'end' for e in events) and state['next'] == max(chunks)
            line, carry = analyse_chunk(path, c['first_frame'], carry, tl, done, final)
            for f in [f for f in line['faults'] if f['class'] == 'dsp'][:SNIPS_PER_CHUNK]:
                snip(outdir, path, f, c['first_frame'])
            with open(os.path.join(outdir, 'analysis.jsonl'), 'a') as out:
                out.write(json.dumps(line) + '\n')
            np.save(carry_path, carry)
            state['next'] += 1
            state['done_marks'] = sorted(done)
            json.dump(state, open(state_path, 'w'))
            if keep is not None:
                old = c['index'] - keep
                if old >= 0 and old in chunks and os.path.exists(chunks[old]['file']):
                    os.remove(chunks[old]['file'])
            progressed = True
        ended = any(e.get('ev') == 'end' for e in events)
        if not watch or (ended and not progressed and state['next'] not in chunks):
            return state['next']
        time.sleep(poll)


def report(outdir):
    lines = [json.loads(l) for l in open(os.path.join(outdir, 'analysis.jsonl'))]
    events = read_events(outdir)
    totals = {}
    for ln in lines:
        for k, v in ln['counts'].items():
            totals[k] = totals.get(k, 0) + v
    lat = [x['latency_ms'] for ln in lines for x in ln['latency'] if x['latency_ms'] is not None]
    mac = {k: sum(1 for e in events if e.get('ev') == k) for k in ('input_gap', 'output_gap', 'dropped', 'overload',
                                                                  'input_stall', 'device_gone')}
    seconds = sum(ln['frames'] for ln in lines) / RATE
    out = {'seconds': round(seconds, 1), 'faults': totals,
           'dsp_faults': sum(v for k, v in totals.items() if k.startswith('dsp:')), 'mac_events': mac,
           'latency_ms': None if not lat else {'n': len(lat), 'median': float(np.median(lat)), 'max': max(lat),
                                               'p95': float(np.percentile(lat, 95))},
           'unanswered_marks': sum(1 for ln in lines for x in ln['latency'] if x['latency_ms'] is None)}
    reports = read_reports(outdir)
    if reports:
        times = [f['t'] for ln in lines for f in ln['faults'] if f['class'] == 'dsp' and f.get('t') is not None]
        heard, unheard, unexplained = match_lost(times, reports)
        out['unit'] = {'reports': len(reports), 'bad': reports[-1].get('bad', 0),
                       'lost': sum(r['delta']['lost'] for r in reports if r.get('delta')),
                       'report_gaps': sum(1 for e in events if e.get('ev') == 'mark'
                                          and e.get('text', '').startswith('unit report gap')),
                       'dsp_faults_with_lost': heard, 'dsp_faults_without_lost': unheard,
                       'lost_without_dsp_fault': len(unexplained), 'lost_without_dsp_fault_at': unexplained[:20]}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('outdir')
    ap.add_argument('--watch', action='store_true')
    ap.add_argument('--keep', type=int)
    ap.add_argument('--report', action='store_true')
    a = ap.parse_args(argv)
    if a.report:
        print(json.dumps(report(a.outdir), indent=1))
        return 0
    n = run(a.outdir, watch=a.watch, keep=a.keep)
    print(f'soak_analyze: {n} chunk(s) analysed in {a.outdir}', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())

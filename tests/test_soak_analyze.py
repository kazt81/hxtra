"""tools/qa/soak_analyze.py against made-up recordings: each fault it must find, and clean signals it must pass."""
import json
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools', 'qa'))
import soak_analyze as sa  # noqa: E402

RATE = sa.RATE


def q24(x):
    """What the unit's 24-bit USB stream carries."""
    return (np.round(np.clip(x, -1, 1 - 2 ** -23) * 2 ** 23) / 2 ** 23).astype(np.float32)


def sine(seconds=20, hz=751.0, amp=0.25):
    n = np.arange(int(seconds * RATE))
    return q24(amp * np.sin(2 * np.pi * hz * n / RATE))


def noise(seconds=20, amp=0.1, seed=1):
    return q24(np.random.default_rng(seed).normal(0, amp, int(seconds * RATE)))


def distorted(seconds=20):
    return q24(0.5 * np.tanh(4 * sine(seconds).astype(np.float64)))


def chorus(seconds=20):
    n = np.arange(int(seconds * RATE))
    delay = 240 + 48 * np.sin(2 * np.pi * 0.7 * n / RATE)
    src = 0.25 * np.sin(2 * np.pi * 751.0 * (n - delay) / RATE)
    return q24(0.5 * src + 0.5 * 0.25 * np.sin(2 * np.pi * 751.0 * n / RATE))


def plucks(seconds=20, seed=2):
    """Karplus-Strong notes every 0.5 s: a guitar-like DI with attacks and decays."""
    rng = np.random.default_rng(seed)
    out = np.zeros(int(seconds * RATE))
    for k, start in enumerate(range(0, len(out), RATE // 2)):
        period = [109, 146, 218, 327][k % 4]
        buf = rng.uniform(-0.3, 0.3, period)
        n = min(RATE // 2, len(out) - start)
        y = np.empty(n)
        for i in range(n):
            y[i] = buf[i % period]
            buf[i % period] = 0.996 * 0.5 * (buf[i % period] + buf[(i + 1) % period])
        out[start:start + n] += y
    return q24(out)


def gated_noise(seconds=20, on=1.0, off=1.0):
    x = noise(seconds).astype(np.float64)
    t = np.arange(len(x)) / RATE
    x[(t % (on + off)) >= on] = 0
    return q24(x)


CLEAN = {'sine': sine, 'noise': noise, 'distorted': distorted, 'chorus': chorus, 'plucks': plucks, 'gated': gated_noise}


@pytest.mark.parametrize('name', sorted(CLEAN))
def test_clean_signals_have_no_faults(name):
    x = CLEAN[name]()
    assert sa.find_zero_runs(x, max_len=sa.MUTE_MIN) == []
    assert sa.find_repeats(x) == []
    if name in ('sine', 'distorted', 'chorus'):         # attacks and noise click by nature: counted against a control run
        assert sa.find_clicks(x) == []


def test_gated_noise_pauses_are_mutes():
    found = sa.find_faults(gated_noise()[:, None], 0)
    assert found and {f['kind'] for f in found} == {'mute'}


def test_the_test_tone_shows_every_block_lag():
    """The tone moves a quarter of a cycle or more in 16, 32 and 48 samples, so an old block never looks right."""
    for lag in (16, 32, 48):
        frac = (751.0 * lag / RATE) % 1
        assert 0.24 < frac < 0.76


def test_silence_and_constant_are_not_repeats():
    x = np.zeros(RATE, np.float32)
    x[1000:3000] = 0.125
    assert sa.find_repeats(x) == []
    assert sa.find_zero_runs(x) == []


def stale_block(x, s, lag=48):
    """A block the DSP did not compute in time: its slot still holds the block from lag samples earlier."""
    y = x.copy()
    y[s:s + 16] = x[s - lag:s - lag + 16]
    return y


@pytest.mark.parametrize('name', ['sine', 'noise', 'distorted', 'chorus', 'plucks'])
@pytest.mark.parametrize('lag', [16, 32, 48])
def test_stale_block_is_a_repeat(name, lag):
    x = CLEAN[name]()
    s = 5 * RATE + 7 * 16 + 3
    found = sa.find_repeats(stale_block(x, s, lag))
    assert found == [(s, 16, lag)]


@pytest.mark.parametrize('name', ['sine', 'distorted', 'chorus', 'plucks'])
def test_stale_block_clicks_on_tonal_signals(name):
    x = CLEAN[name]()
    s = 7 * RATE + 11
    clicks = sa.find_clicks(stale_block(x, s))
    near = [c for c in clicks if abs(c[0] - s) <= 2 * sa.CLICK_BLOCK]
    assert near
    if name != 'plucks':
        assert near == clicks


@pytest.mark.parametrize('name', ['sine', 'noise', 'plucks'])
def test_zero_block_is_a_dropout(name):
    x = CLEAN[name]().copy()
    s = 3 * RATE + 2 * RATE // 8 + 5           # inside a note for the plucks
    x[s:s + 16] = 0
    assert sa.find_zero_runs(x) == [(s, 16)]


def test_usb_packet_repeat():
    x = noise()
    s = 4 * RATE + 100
    y = x.copy()
    y[s:s + 48] = x[s - 48:s]
    assert sa.find_repeats(y) == [(s, 48, 48)]


def test_single_sample_spike_clicks():
    x = sine().copy()
    s = 9 * RATE + 333
    x[s] += 0.05
    clicks = sa.find_clicks(x)
    assert len(clicks) == 1 and abs(clicks[0][0] - s) < sa.CLICK_BLOCK


def test_short_zero_run_and_gate_edges_are_not_dropouts():
    x = sine().copy()
    x[RATE:RATE + 3] = 0                         # three zeros: shorter than ZERO_MIN
    assert sa.find_zero_runs(x) == []
    assert sa.find_zero_runs(gated_noise(), max_len=sa.MUTE_MIN) == []


def events_for(frames, start_t=10 ** 12, extra=()):
    ev = [{'ev': 'start', 'rate': RATE, 't': start_t}]
    for f in range(0, frames + 1, RATE):
        ev.append({'ev': 'anchor', 'frame': f, 'sample_time': f, 't': start_t + f * 10 ** 9 // RATE})
    return ev + list(extra)


def test_classes():
    t0 = 10 ** 12
    ev = events_for(20 * RATE, t0, [
        {'ev': 'input_gap', 'expected': 0, 'got': 0, 'frame': 2 * RATE, 't': t0},
        {'ev': 'mark', 'text': f'midi {t0 + 5 * 10 ** 9} c0 01', 't': t0 + 5 * 10 ** 9},
        {'ev': 'mark', 'text': 'load 45.2', 't': t0 + 10 * 10 ** 9},
        {'ev': 'mark', 'text': 'load 12.0', 't': t0 + 12 * 10 ** 9},
        {'ev': 'output_gap', 'expected': 0, 'got': 0, 'out_frame': 0, 't': t0 + 15 * 10 ** 9},
    ])
    tl = sa.Timeline(ev)
    assert tl.classify(RATE // 2) == 'start'
    assert tl.classify(2 * RATE + 1000) == 'mac'
    assert tl.classify(5 * RATE + RATE // 5) == 'control'
    assert tl.classify(5 * RATE - 100) == 'dsp'
    assert tl.classify(11 * RATE) == 'load'
    assert tl.classify(13 * RATE) == 'dsp'
    assert tl.classify(15 * RATE + RATE // 10) == 'mac'
    assert tl.classify(15 * RATE - RATE // 10) == 'dsp'


@pytest.mark.parametrize('gain', [0.1, 0.5, 2.0, 0.0])
@pytest.mark.parametrize('delay_ms', [1.7, 12.3, 250.0])
def test_latency_of_a_level_step(gain, delay_ms):
    t0 = 10 ** 12
    send_frame = 6 * RATE + 1234
    step = send_frame + int(delay_ms / 1000 * RATE)
    x = sine(10).astype(np.float64)
    x[step:] *= gain
    ev = events_for(10 * RATE, t0, [{'ev': 'mark', 'text': f'midi {t0 + send_frame * 10 ** 9 // RATE} b0 45 01',
                                     't': t0 + send_frame * 10 ** 9 // RATE}])
    tl = sa.Timeline(ev)
    lat = sa.latencies(q24(x / 2)[:, None], 0, tl, set())
    assert len(lat) == 1
    assert delay_ms - 0.7 <= lat[0]['latency_ms'] <= delay_ms + 0.7


def write_run(tmp_path, x, chunk, extra=()):
    """A soak_mac directory for x (frames x channels) in chunks of chunk frames."""
    ev = events_for(len(x), extra=extra)
    for i, s in enumerate(range(0, len(x), chunk)):
        p = str(tmp_path / f'chunk-{i:06d}.wav')
        sa.write_wav(p, x[s:s + chunk])
        ev.append({'ev': 'chunk', 'index': i, 'first_frame': s, 'frames': len(x[s:s + chunk]), 'file': p})
    ev.append({'ev': 'end'})
    with open(tmp_path / 'events.jsonl', 'w') as f:
        for e in ev:
            f.write(json.dumps(e) + '\n')


@pytest.mark.parametrize('offset', [-40, -8, 0, 8, 300, 600])
def test_fault_on_a_chunk_boundary_is_counted_once(tmp_path, offset):
    chunk = 4 * RATE
    x = sine(16)
    s = 2 * chunk + offset
    y = np.stack([stale_block(x, s), x], axis=1)
    write_run(tmp_path, y, chunk)
    assert sa.run(str(tmp_path)) == 4
    lines = [json.loads(ln) for ln in open(tmp_path / 'analysis.jsonl')]
    reps = [f for ln in lines for f in ln['faults'] if f['kind'] == 'repeat']
    assert [(f['frame'], f['ch'], f['lag'], f['class']) for f in reps] == [(s, 1, 48, 'dsp')]
    rep = sa.report(str(tmp_path))
    assert rep['faults'].get('dsp:repeat') == 1 and rep['seconds'] == 16.0
    assert len(os.listdir(tmp_path / 'snips')) >= 1


def test_keep_deletes_old_chunks(tmp_path):
    chunk = 2 * RATE
    write_run(tmp_path, np.stack([sine(10)] * 2, axis=1), chunk)
    sa.run(str(tmp_path), keep=2)
    left = sorted(p for p in os.listdir(tmp_path) if p.startswith('chunk-'))
    assert left == ['chunk-000003.wav', 'chunk-000004.wav']


def test_run_resumes_where_it_stopped(tmp_path):
    chunk = 2 * RATE
    x = sine(8)
    s = 5 * RATE + 77
    y = np.stack([stale_block(x, s)], axis=1)
    write_run(tmp_path, y, chunk)
    ev = [json.loads(ln) for ln in open(tmp_path / 'events.jsonl')]
    partial = [e for e in ev if e['ev'] != 'end' and not (e['ev'] == 'chunk' and e['index'] >= 2)]
    with open(tmp_path / 'events.jsonl', 'w') as f:
        f.write(''.join(json.dumps(e) + '\n' for e in partial))
    assert sa.run(str(tmp_path)) == 2
    with open(tmp_path / 'events.jsonl', 'w') as f:
        f.write(''.join(json.dumps(e) + '\n' for e in ev))
    assert sa.run(str(tmp_path)) == 4
    reps = [f for ln in map(json.loads, open(tmp_path / 'analysis.jsonl')) for f in ln['faults'] if f['kind'] == 'repeat']
    assert [f['frame'] for f in reps] == [s]


def test_lost_blocks_against_dsp_faults():
    """A report from LOST_BEFORE before to LOST_AFTER after a fault, with lost up, hears it; a report with lost up and no fault
    in that span before it is unexplained; the run's first report (no difference) counts for nothing."""
    s = 10 ** 9
    t = [100 * s, 200 * s, 300 * s]
    reports = [{'time_ns': 99 * s, 'delta': None, 'lost': 9},
               {'time_ns': 100 * s + 6 * s // 10, 'delta': {'lost': 1}},          # 0.6 s after the first fault
               {'time_ns': 202 * s + s // 10, 'delta': {'lost': 0}},
               {'time_ns': 203 * s, 'delta': {'lost': 1}},                       # 3 s after the second: too late
               {'time_ns': 300 * s - s // 10, 'delta': {'lost': 2}}]             # 0.1 s before the third
    heard, unheard, unexplained = sa.match_lost(t, reports)
    assert (heard, unheard, unexplained) == (2, 1, [203 * s])
    assert sa.match_lost([], reports[:1]) == (0, 0, [])


def test_the_report_matches_the_unit_s_reports(tmp_path):
    chunk = 4 * RATE
    x = sine(16)
    f = 9 * RATE + 77
    t0 = 10 ** 12
    write_run(tmp_path, np.stack([stale_block(x, f)], axis=1), chunk,
              extra=[{'ev': 'mark', 'text': 'unit report gap 5.0', 't': t0 + 14 * 10 ** 9}])
    assert sa.run(str(tmp_path)) == 4
    assert 'unit' not in sa.report(str(tmp_path)), 'no DSP Watch reports: nothing to match'
    t = t0 + f * 10 ** 9 // RATE
    lines = [{'time_ns': t0 + k * 10 ** 9, 'number': k, 'lost': 0, 'bad': 0, 'delta': {'lost': 0} if k else None}
             for k in range(1, 16)]
    lines[9]['delta'] = {'lost': 1}                     # the report 10 s in: 0.98 s after the fault
    lines[3]['delta'] = {'lost': 2}                     # 4 s in: no fault before it
    lines[-1]['bad'] = 3
    with open(tmp_path / 'unit-reports.jsonl', 'w') as out:
        out.write(''.join(json.dumps(ln) + '\n' for ln in lines) + '{"time_ns": ')
    faults = [f for ln in map(json.loads, open(tmp_path / 'analysis.jsonl')) for f in ln['faults'] if f['class'] == 'dsp']
    assert faults and {abs(f['t'] - t) < 10 ** 7 for f in faults} == {True}, 'the stale block\'s repeat (and click)'
    unit = sa.report(str(tmp_path))['unit']
    assert unit == {'reports': 15, 'bad': 3, 'lost': 3, 'report_gaps': 1, 'dsp_faults_with_lost': len(faults),
                    'dsp_faults_without_lost': 0, 'lost_without_dsp_fault': 1, 'lost_without_dsp_fault_at': [t0 + 4 * 10 ** 9]}

"""tools/qa/dsp_sweep.py without a unit: how many copies a point takes, the run's order of points, where the signal is when
a report comes, a point's numbers, a model's cost a copy, and the heaviest presets the cap admits."""
import itertools
import json
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools', 'qa'))
import dsp_sweep as sw  # noqa: E402

S = 10 ** 9


def model(cost, kinds=(1,), name='HD2_Some'):
    return {'name': name, 'cost': cost, 'kind': None, 'kinds': list(kinds)}


def gmax(p):
    """The report field for a load of p %."""
    return round(p / 100 * sw.st.P / 16)


# ---- copies -------------------------------------------------------------------------------------------------------
def test_k_adds_about_the_target_within_the_kind():
    assert sw.choose_k(model(180)) == 3                         # 2.73 a copy: ceil(8 / 2.73)
    assert sw.choose_k(model(128)) == 5
    assert sw.choose_k(model(1340, kinds=(8,))) == 1
    assert sw.choose_k(dict(model(250, kinds=(31,), name='HD2_CabMicIr_X'), uses=(0, 0, 1, 0))) == 2      # a cab
    assert sw.choose_k(dict(model(250, kinds=(32,), name='HD2_CabMicIr_X'), uses=(0, 0, 2, 0))) == 1      # a dual cab
    assert sw.choose_k(dict(model(100, kinds=(17,)), uses=(1, 0, 0, 0))) == 2                             # an amp
    assert sw.choose_k(dict(model(100, kinds=(9,)), io=True)) == 1                                        # an FX Loop
    assert sw.choose_k(model(2200)) == 1                                          # HEAVY
    assert sw.choose_k(model(10)) == sw.KMAX


def test_k_drops_until_the_prediction_is_within_the_limit():
    pitch = model(460, name='HD2_PitchPitchWhamMono')
    assert sw.limit_of(pitch) == sw.LIMIT_TIGHT
    assert sw.choose_k(pitch, base=60.0) == 2                     # 60 + 2 x 6.9 = 73.8
    assert sw.choose_k(pitch, base=65.0) == 1
    assert sw.choose_k(pitch, base=70.0) == 0                     # one copy would pass 75
    assert sw.choose_k(model(180), base=22.0, per_copy=1.0) == 7  # a measured cost in place of the estimate


def test_a_k1_point_comes_first_only_for_heavier_copies():
    assert [p['id'] for p in sw.points_of(295, model(530))] == ['295x1', '295x2']
    assert [p['id'] for p in sw.points_of(129, model(180))] == ['129x3']           # 2.7 a copy: below LINEAR_MIN
    assert [p['id'] for p in sw.points_of(248, model(1360))] == ['248x1']
    assert [p['id'] for p in sw.points_of(295, model(530), linear=False)] == ['295x2']


def test_a_one_copy_model_gets_its_point_where_the_estimate_passes_the_limit(tmp_path, monkeypatch):
    poly = model(4100, name='VIC_DelayPolySustain')
    assert sw.choose_k(poly) == 0 and sw.points_of(613, poly) == []
    assert sw.points_of(613, poly, one=True) == [{'id': '613x1', 'model': 613, 'k': 1, 'one': True}]
    monkeypatch.setattr(sw, 'build', lambda _m, mid, k: (mid, k))
    monkeypatch.setattr(sw.hx_ctl, 'encode_preset', lambda magic, sec: b'')
    doc = sw.plan(str(tmp_path), (613, 574), {613: poly, 574: model(3700, name='L6SPB_PolyDowntune')}, one={613})
    assert [p['id'] for p in doc['points']] == ['613x1'] and doc['over_the_limit'] == [574], 'never dropped unsaid'


def test_the_queue_has_a_base_first_after_every_eight_and_last():
    pts = [{'id': str(i)} for i in range(17)]
    q = sw.queue_of(pts, done={'0'})
    ids = ['B' if p is None else p['id'] for p in q]
    assert ids == ['B'] + [str(i) for i in range(1, 9)] + ['B'] + [str(i) for i in range(9, 17)] + ['B']
    assert sw.queue_of(pts[:3], done=set()) == [None, pts[0], pts[1], pts[2], None]
    assert sw.queue_of(pts[:1], done={'0'}) == []


# ---- the signal and where it is -----------------------------------------------------------------------------------
def test_the_plucked_part_is_two_strums_and_a_melody_at_a_peak_of_0_3():
    x = sw.plucked_part()
    assert x.dtype == np.dtype('<f4') and len(x) == sw.PLUCK_S * sw.RATE
    assert float(np.max(np.abs(x))) == pytest.approx(0.3, rel=1e-6)
    assert not x[:int(0.5 * sw.RATE)].any() and x[int(0.5 * sw.RATE):int(0.6 * sw.RATE)].any()     # the first strum at 0.5 s
    assert np.array_equal(x, sw.plucked_part())                                                     # the same every run


def test_the_signal_is_five_phases_at_their_levels(tmp_path):
    x = np.fromfile(sw.make_signal(str(tmp_path / 's.f32')), dtype='<f4')
    n = sw.PHASE_S * sw.RATE
    assert len(x) == len(sw.PHASES) * n
    peaks = [float(np.max(np.abs(x[i * n:(i + 1) * n]))) for i in range(len(sw.PHASES))]
    assert peaks[0] == 0
    assert peaks[1] == pytest.approx(10 ** (-12 / 20), rel=1e-3)
    assert peaks[2] == pytest.approx(10 ** (-12 / 20), rel=1e-2)
    assert peaks[3] == pytest.approx(10 ** (-3 / 20), rel=1e-2)
    assert peaks[4] == pytest.approx(10 ** (-6 / 20), rel=1e-3)
    assert max(peaks) < 1                                         # soak_mac refuses a file above 1


def write_events(folder, t0=1000 * S, seconds=200, rate=sw.RATE, frame0=0):
    with open(os.path.join(folder, 'events.jsonl'), 'w') as f:
        f.write(json.dumps({'ev': 'start', 'rate': rate, 't': t0}) + '\n')
        for i in range(seconds):
            f.write(json.dumps({'ev': 'anchor', 'frame': frame0 + i * rate, 'sample_time': 0, 't': t0 + i * S}) + '\n')


def test_the_played_frame_and_phase_come_from_the_anchors(tmp_path):
    write_events(tmp_path)
    a = sw.Anchors(str(tmp_path)).read()
    assert a.rate == sw.RATE and len(a.at) == 200
    assert a.frame(1000 * S + 12 * S + S // 2) == pytest.approx(12.5 * sw.RATE)
    assert a.frame(900 * S) == pytest.approx(-100 * sw.RATE)     # before the first anchor: from it
    assert sw.phase_of(12.5 * sw.RATE) == (1, pytest.approx(2.5))
    assert sw.phase_of((sw.LOOP_S + 41) * sw.RATE)[0] == 4
    t = 1000 * S
    assert sw.report_phase(a, t + 15 * S) == 1                   # 13.6..15.3 s: the sine
    assert sw.report_phase(a, t + 10 * S + S // 2) is None       # its span starts in the silence
    assert sw.report_phase(a, t + int(19.8 * S)) is None         # its margin reaches the noise
    assert sw.next_edge(a, t + int(12.5 * S)) == t + 20 * S
    assert sw.next_edge(a, t + 20 * S) == t + 20 * S


def test_anchors_read_only_whole_lines_as_they_come(tmp_path):
    p = tmp_path / 'events.jsonl'
    p.write_text(json.dumps({'ev': 'anchor', 'frame': 0, 't': 5}) + '\n' + '{"ev": "anch')
    a = sw.Anchors(str(tmp_path)).read()
    assert a.at == [(5, 0)]
    with open(p, 'a') as f:
        f.write('or", "frame": 48000, "t": 7}\n')
    assert a.read().at == [(5, 0), (7, 48000)]


# ---- a point ------------------------------------------------------------------------------------------------------
def reports(t0, loads, lost_at=()):
    """A report a second from t0 + 1 s, at loads[i] % (a function of the second), lost at the given seconds."""
    out = []
    for i, p in enumerate(loads):
        out.append({'time_ns': t0 + (i + 1) * S, 'gmax': gmax(p), 'dtick': sw.DTICK_HZ,
                    'delta': {'lost': 3 if i in lost_at else 0}})
    return out


def test_reports_held_back_by_a_session_are_placed_by_their_tick(monkeypatch):
    monkeypatch.setattr(sw, 'DTICK_LAG', 0)
    t0 = 1000 * S
    rs = [{'time_ns': t0, 'dtick': 100000}, {'time_ns': t0 + S, 'dtick': 100000},
          {'time_ns': t0 + int(6.2 * S), 'dtick': 100000}, {'time_ns': t0 + int(6.25 * S), 'dtick': 100000},
          {'time_ns': t0 + int(6.3 * S), 'dtick': 300000},                      # a snapshot skipped: 3 s since the last
          {'time_ns': t0 + int(7.1 * S), 'dtick': 100000, 'delta': {'number': 2}}]  # one report dropped before it
    got = [(t - t0) / S for t, _, _ in sw.snapped(rs, t0 + int(1.5 * S))]
    assert got == [1.0, 2.0, 3.0, 6.0, 8.0]
    assert sw.snapped(rs, t0 - S)[0][0] == t0, 'before any report: from the first'


def test_point_stats_split_the_write_from_the_hold_by_phase(tmp_path):
    write_events(tmp_path)
    a = sw.Anchors(str(tmp_path)).read()
    t0 = 1000 * S
    phase_load = [30.0, 31.0, 34.0, 36.0, 33.0]
    loads = [50.0] * 10 + [phase_load[(s // sw.PHASE_S) % 5] for s in range(10, 70)]   # report i covers second i
    rs = reports(t0 - S, loads)                                   # report i comes at t0 + i s and covers second i - 1..i
    st = sw.point_stats(rs, a, t_write=t0 + 2 * S, t_set=t0 + 2 * S, t_hold=t0 + 10 * S, t_end=t0 + 60 * S, t_cut=t0)
    assert st['write'] == {'reports': 8, 'max': pytest.approx(50.0, abs=0.01), 'lost': 0}
    for name, p in zip(sw.PHASES, phase_load):
        assert st['phases'][name]['median'] == pytest.approx(p, abs=0.02)
        assert 6 <= st['phases'][name]['n'] <= 8
    assert st['max'] == pytest.approx(36.0, abs=0.02)
    assert st['lost'] == 0
    st = sw.point_stats(reports(t0 - S, loads, lost_at=(4, 30, 11)), a, t0 + 2 * S, t0 + 2 * S, t0 + 10 * S,
                        t0 + 60 * S, t0)
    assert st['write']['lost'] == 3 and st['lost'] == 3
    assert st['lost_all'] == 9, 'the report that covers the hold start is in neither window but counts'


# ---- costs and the report -----------------------------------------------------------------------------------------
def point(pid, run, model_id, k, per_phase_med, per_phase_max=None, write_max=0.0, ok=True):
    mx = per_phase_max or per_phase_med
    return {'id': pid, 'run': run, 'model': model_id, 'k': k, 'ok': ok,
            'phases': {n: {'n': 8, 'median': per_phase_med[i], 'max': mx[i]} for i, n in enumerate(sw.PHASES)},
            'median': sorted(per_phase_med)[2], 'max': max(mx), 'write': {'max': write_max, 'lost': 0}}


def test_costs_use_the_bases_around_a_point_in_its_run():
    base1 = point('base', 1, None, 0, [20, 20, 20, 20, 20], [21, 21, 21, 21, 21])
    base2 = point('base', 1, None, 0, [22, 22, 22, 22, 22], [23, 23, 23, 23, 23])
    m = point('295x2', 1, 295, 2, [31, 33, 35, 37, 31], [32, 34, 36, 41, 32], write_max=45.0)
    other_run = point('base', 2, None, 0, [0, 0, 0, 0, 0])
    rows = sw.costs([base1, m, base2, other_run])
    assert len(rows) == 1
    r = rows[0]
    assert r['per_phase'] == {'silence': 5.0, 'sine': 6.0, 'noise-12': 7.0, 'noise-3': 8.0, 'pluck': 5.0}
    assert r['worst_phase'] == 'noise-3' and r['per_copy'] == 8.0
    assert r['tail'] == 3.0                                       # noise-3: 4 over its median against the base's 1
    assert r['write_over_hold'] == 4.0
    assert r['bases'] == 2


def test_a_boots_first_base_running_high_in_some_phases_does_not_move_the_costs():
    first = point('base', 1, None, 0, [20, 21, 21, 21, 20])         # about a point high for 20-30 s after the boot
    later = [point('base', 1, None, 0, [20] * 5) for _ in range(3)]
    m = point('295x1', 1, 295, 1, [27] * 5)
    r = sw.costs([first, m, *later])[0]
    assert set(r['per_phase'].values()) == {7.0} and r['bases'] == 4


def test_the_stock_idle_word_gives_every_task_s_load_a_copy_beside_the_graph_s(tmp_path):
    write_events(tmp_path)
    a = sw.Anchors(str(tmp_path)).read()
    t0 = 1000 * S

    def stats(graph, every):
        rs = reports(t0 - S, [graph] * 70)
        for r in rs:
            r['sidle'] = round((100 - every) * 1000)
        return sw.point_stats(rs, a, t0 + 2 * S, t0 + 2 * S, t0 + 10 * S, t0 + 60 * S, t0)

    base, poly = stats(21.0, 25.0), stats(38.0, 72.0)    # the FFT worker's time is in the idle word, not in gmax
    assert {p['load'] for p in base['phases'].values()} == {25.0}
    pts = [dict(base, id='base', run=1, model=None, k=0, ok=True), dict(poly, id='613x1', run=1, model=613, k=1, ok=True)]
    r, = sw.costs(pts)
    assert r['per_copy'] == pytest.approx(17.0, abs=0.02) and r['load_per_copy'] == pytest.approx(47.0, abs=0.02)
    assert set(r['load_per_phase']) == set(sw.PHASES)
    old = [dict(p, phases={n: {k: v for k, v in q.items() if k != 'load'} for n, q in p['phases'].items()}) for p in pts]
    assert 'load_per_copy' not in sw.costs(old)[0], 'a version 1 build has no idle word'


def test_a_point_without_a_base_in_its_run_or_that_stopped_has_no_cost():
    m = point('295x2', 3, 295, 2, [31] * 5)
    assert sw.costs([point('base', 2, None, 0, [20] * 5), m]) == []
    assert sw.costs([point('base', 3, None, 0, [20] * 5), dict(m, ok=False)]) == []


def test_the_heaviest_preset_for_each_block_count_matches_a_brute_force_search():
    import random
    rnd = random.Random(7)
    for _ in range(40):
        per = {m: (rnd.randrange(100, 2300), round(rnd.uniform(0.5, 25), 2)) for m in range(1, 7)}
        uses = {1: (1, 0, 0, 0), 2: (1, 1, 0, 0), 3: (0, 0, 2, 0), 4: (0, 0, 1, 0)}
        got = sw.worst_presets(per, cap=7500, blocks=6, uses=uses)

        def fits(ms):
            return all(sum(uses.get(m, (0,) * 4)[i] for m in ms) <= most for i, most in enumerate(sw.USES_MAX))
        for n in range(1, 7):
            every = [(sum(per[m][1] for m in ms), ms) for ms in itertools.combinations_with_replacement(sorted(per), n)
                     if sum(per[m][0] for m in ms) <= 7500 and fits(ms)]
            if not every:
                assert len(got) < n
                break
            v, ms, c = got[n - 1]
            assert len(ms) == n and c == sum(per[m][0] for m in ms) <= 7500 and fits(ms)
            assert v == pytest.approx(max(every)[0]) == pytest.approx(sum(per[m][1] for m in ms))


def test_the_report_writes_costs_checks_and_worst_presets(tmp_path, monkeypatch):
    models = {248: model(1360, (8,), 'HD2_ReverbSpringStereo'), 238: model(1340, (8,), 'HD2_Reverb63SpringStereo'),
              129: model(180, name='HD2_EQGraphic10BandMono')}
    monkeypatch.setattr(sw, 'model_table', lambda: models)
    base = [21.0] * 5
    pts = [point('base', 1, None, 0, base, [22.0] * 5),
           point('248x1', 1, 248, 1, [x + 17.6 for x in base]),
           point('238x1', 1, 238, 1, [x + 17.7 for x in base]),
           point('129x3', 1, 129, 3, [x + 6.0 for x in base]),
           point('base', 1, None, 0, base, [22.0] * 5)]
    with open(tmp_path / sw.POINTS, 'w') as f:
        f.write(''.join(json.dumps(p) + '\n' for p in pts))
    res = sw.report(str(tmp_path))
    by = {r['model']: r for r in res['models']}
    assert by[248]['per_copy'] == pytest.approx(17.6)
    assert by[129]['per_copy'] == pytest.approx(2.0)
    assert by[129]['ratio'] == pytest.approx(2.0 / 1.80, abs=0.01)
    assert res['checks'] == [{'models': [248, 238, 248, 238], 'measured': 91.2, 'predicted': 92.6},
                             {'models': [248, 238, 248, 238, 129], 'measured': 93.3, 'predicted': 94.6}]
    assert all(w['meter'] <= 75 for w in res['heaviest_by_blocks'])
    assert [w['blocks'] for w in res['heaviest_by_blocks']] == list(range(1, 17))
    assert (tmp_path / 'results.md').read_text().startswith('| model |')


@pytest.mark.skipif(not os.path.exists(sw.hx_ctl.FACTORY_PRESETS), reason='no stock firmware (HX_STOMP_HXF)')
@pytest.mark.skipif(not os.path.exists(sw.MODELS), reason='no build/dsp-models: run tools/qa/dsp_models.py')
def test_every_set_a_point_builds_offline(tmp_path):
    doc = sw.plan(str(tmp_path), sw.SET_A, sw.model_table())
    assert doc['unplaced'] == {}
    assert {p['model'] for p in doc['points']} == set(sw.SET_A)
    for p in doc['points']:
        assert p['predicted'] <= p['limit']
        magic, sec = sw.build(sw.model_table(), p['model'], p['k'])
        got = [b[24][25] for b in (e.get(20) for e in sw.hx_ctl.blocks(sec))
               if isinstance(b, dict) and isinstance(b.get(24), dict)]
        assert got == sw.expected(p['model'], p['k'])


# ---- a whole run, the unit and the Mac side faked ----------------------------------------------------------------------
class FakeUnit:
    """The unit's load: a Gain-only base and, per model, its points a copy; lost blocks above `lost_above`."""

    def __init__(self, per_copy, base=21.0, lost_above=100.0):
        self.per_copy, self.base, self.lost_above = per_copy, base, lost_above
        self.load, self.writes, self.picked, self.built = base, [], [], []

    refuse = ()
    worker = None           # {model: points a copy in the FFT worker}: reports carry the stock idle word (sidle)

    def put(self, models):
        self.writes.append(list(models))
        if any(m in self.refuse for m in models):    # the unit keeps an empty edit buffer
            self.load = self.base
            return []
        self.load = self.base + sum(self.per_copy[m] for m in models[1:])
        return list(models)


def fake_soak(unit, tick):
    import threading
    import time

    class Soak:
        def __init__(self, _unit, folder, **kw):
            self.folder, self.kw, self.silent, self.marks = folder, kw, False, []

        def __enter__(self):
            os.makedirs(self.folder, exist_ok=True)
            self.stop = threading.Event()
            self.t0 = time.monotonic_ns()
            ev = open(os.path.join(self.folder, 'events.jsonl'), 'w')
            ev.write(json.dumps({'ev': 'start', 'rate': sw.RATE, 't': self.t0}) + '\n')
            ev.flush()

            def loop():
                n = 0
                while not self.stop.is_set():
                    time.sleep(tick)
                    n += 1
                    t = time.monotonic_ns()
                    ev.write(json.dumps({'ev': 'anchor', 'frame': round((t - self.t0) / 1e9 * sw.RATE), 't': t}) + '\n')
                    ev.flush()
                    if getattr(unit, 'frozen', False):
                        continue
                    with open(os.path.join(self.folder, 'unit-reports.jsonl'), 'a') as f:
                        lost = 2 if unit.load > unit.lost_above else 0
                        r = {'time_ns': t, 'gmax': gmax(unit.load), 'dtick': round(tick * sw.DTICK_HZ),
                             'delta': {'lost': lost}}
                        if getattr(unit, 'worker', None) is not None:
                            on = unit.writes[-1][1:] if unit.writes else []
                            every = unit.load + sum(unit.worker.get(m, 0) for m in on)
                            r['sidle'] = round((100 - every) * 1000)
                        f.write(json.dumps(r) + '\n')
            self.thread = threading.Thread(target=loop, daemon=True)
            self.thread.start()
            return self

        def __exit__(self, *exc):
            self.stop.set()
            self.thread.join()
            return False

        def mark(self, text):
            self.marks.append(text)

        def wait(self, seconds):
            time.sleep(seconds)
            return True

        def alive(self):
            return True

    return Soak


@pytest.fixture
def fake_run(tmp_path, monkeypatch):
    import hx_unit
    import soak_analyze
    import soak_run

    models = {295: model(530), 129: model(180), 248: model(1360, (8,))}
    unit = FakeUnit({295: 7.0, 129: 2.0, 248: 17.6})
    tick = 0.02
    monkeypatch.setattr(sw, 'PHASE_S', 0.2)
    monkeypatch.setattr(sw, 'LOOP_S', 1.0)
    monkeypatch.setattr(sw, 'SETTLE', 0.05)
    monkeypatch.setattr(sw, 'REPORT_S', tick)
    monkeypatch.setattr(sw, 'MARGIN_S', 0.005)
    monkeypatch.setattr(sw, 'TAIL_S', 0.1)
    monkeypatch.setattr(sw, 'model_table', lambda: models)
    monkeypatch.setattr(sw, 'build', lambda _m, mid, k, values=None: unit.built.append(values) or (mid, k))
    monkeypatch.setattr(sw, 'put', lambda magic, sec, sent=None: unit.put(sw.expected(magic, sec)))
    monkeypatch.setattr(sw, 'DTICK_LAG', 0)
    monkeypatch.setattr(soak_run, 'REPORT_SILENCE', soak_run.REPORT_SILENCE)
    monkeypatch.setattr(sw, 'make_signal', lambda path: path)
    monkeypatch.setattr(sw.st, 'answers', lambda tries=20: {'preset': 120})
    monkeypatch.setattr(sw.hx_ctl, 'FACTORY_PRESETS', __file__)
    monkeypatch.setattr(soak_run, 'Soak', fake_soak(unit, tick))
    monkeypatch.setattr(soak_analyze, 'report', lambda folder: {'faults': {}})
    monkeypatch.setattr(hx_unit, 'pick', lambda: unit.picked.append('pick') or object())
    monkeypatch.setattr(sw.st, 'use_unit_base', lambda: unit.picked.append('base'))
    pts = [p for mid in (295, 129, 248) for p in sw.points_of(mid, models[mid])]
    (tmp_path / sw.PLAN).write_text(json.dumps({'points': pts}))
    return tmp_path, unit


def poly_run(out, unit, worker, monkeypatch):
    models = {**sw.model_table(), 613: model(4100, name='VIC_DelayPolySustain')}
    monkeypatch.setattr(sw, 'model_table', lambda: models)
    unit.per_copy[613], unit.worker = 12.0, {613: worker}
    (out / sw.PLAN).write_text(json.dumps({'points': sw.points_of(613, models[613], one=True)}))
    sw.run(str(out), 'b1', minutes=5)
    return sw.read_jsonl(str(out / sw.POINTS))


def test_a_one_copy_point_runs_and_the_idle_word_weighs_its_worker(fake_run, monkeypatch):
    out, unit = fake_run
    pts = poly_run(out, unit, 18.0, monkeypatch)
    assert [(p['id'], p['k'], p['ok']) for p in pts] == [('base', 0, True), ('613x1', 1, True), ('base', 0, True)]
    r, = sw.costs(pts)
    assert r['per_copy'] == pytest.approx(12.0, abs=0.05) and r['load_per_copy'] == pytest.approx(30.0, abs=0.05)


def test_a_run_stops_where_every_task_s_load_passes_the_limit_though_the_graph_s_does_not(fake_run, monkeypatch):
    out, unit = fake_run
    pts = poly_run(out, unit, 60.0, monkeypatch)          # 21 + 12 graph, 93 with the worker
    assert [(p['id'], p['ok']) for p in pts] == [('base', True), ('613x1', False)]
    assert pts[1]['max'] < sw.LIMIT_TIGHT and pts[1]['load_max'] > sw.LIMIT
    runs = sw.read_jsonl(str(out / 'runs.jsonl'))
    assert "every task's load" in runs[-1]['stopped']


def test_a_run_measures_every_point_between_bases(fake_run):
    out, unit = fake_run
    sw.run(str(out), 'b1', minutes=5)
    assert [w for w in unit.writes] == [[262], [262, 295], [262, 295, 295], [262, 129, 129, 129], [262, 248], [262]]
    pts = sw.read_jsonl(str(out / sw.POINTS))
    assert [p['id'] for p in pts] == ['base', '295x1', '295x2', '129x3', '248x1', 'base']
    assert all(p['ok'] for p in pts)
    rows = {r['id']: r for r in sw.costs(pts)}
    assert rows['295x2']['per_copy'] == pytest.approx(7.0, abs=0.05)
    assert rows['129x3']['per_copy'] == pytest.approx(2.0, abs=0.05)
    assert rows['248x1']['per_copy'] == pytest.approx(17.6, abs=0.05)
    run = sw.read_jsonl(str(out / sw.RUNS))
    assert run[0]['writes'] == 6 and run[0]['stopped'] is None
    sw.run(str(out), 'b1', minutes=5)                             # nothing left: no second run
    assert len(sw.read_jsonl(str(out / sw.RUNS))) == 1


def test_a_run_stops_at_the_first_lost_block_and_does_not_retry_it(fake_run):
    out, unit = fake_run
    unit.lost_above = 30.0                                        # 295x2 (35%) loses blocks
    sw.run(str(out), 'b1', minutes=5)
    pts = sw.read_jsonl(str(out / sw.POINTS))
    assert [p['id'] for p in pts] == ['base', '295x1', '295x2']
    assert pts[-1]['ok'] is False
    assert 'lost' in sw.read_jsonl(str(out / sw.RUNS))[0]['stopped']
    unit.lost_above = 100.0
    sw.run(str(out), 'b2', minutes=5)                             # goes on after it
    assert [p['id'] for p in sw.read_jsonl(str(out / sw.POINTS))][3:] == ['base', '129x3', '248x1', 'base']


def test_a_run_lowers_k_from_a_measured_cost_and_counts_writes_a_boot(fake_run):
    out, unit = fake_run
    unit.per_copy[295] = 30.0                                     # far above the estimate: 295x2 would be 81% + 10%
    sw.run(str(out), 'b1', minutes=5)
    pts = sw.read_jsonl(str(out / sw.POINTS))
    assert next(p for p in pts if p['id'] == '295x2')['k'] == 1
    with pytest.raises(SystemExit):
        sw.run(str(out), 'b1', minutes=5, max_writes=8, redo=['248x1'])   # 6 writes in boot b1 already


def test_knob_points_write_their_values_and_their_cost_rows_say_which_end(fake_run):
    out, unit = fake_run
    unit.per_copy[248] = 10.0       # below the estimate (20.25 a copy): 4 copies fit by the measure, 3 by the estimate
    pts = [{'id': f'248x4-{end}', 'model': 248, 'k': 4, 'knobs': end, 'values': [v]} for end, v in (('min', 0.0), ('max', 1.0))]
    (out / sw.PLAN).write_text(json.dumps({'points': pts}))
    sw.run(str(out), 'b1', minutes=5)
    got = sw.read_jsonl(str(out / sw.POINTS))
    assert [(p['id'], p['k'], p.get('knobs')) for p in got] == [('base', 0, None), ('248x4-min', 3, 'min'),
                                                                 ('248x4-max', 3, 'max'), ('base', 0, None)]
    assert unit.built == [None, [0.0], [1.0], None]
    rows = {r['id']: r for r in sw.costs(got)}
    assert rows['248x4-min']['knobs'] == 'min' and rows['248x4-max']['knobs'] == 'max'
    assert rows['248x4-max']['per_copy'] == pytest.approx(10.0, abs=0.05)
    plain = [{'id': '248x9', 'model': 248, 'k': 9}]
    (out / sw.PLAN).write_text(json.dumps({'points': plain}))
    sw.run(str(out), 'b2', minutes=5)
    assert next(p for p in sw.read_jsonl(str(out / sw.POINTS)) if p['id'] == '248x9')['k'] == 5, \
        'a point without values plans by the measured cost (11 a copy)'


@pytest.mark.skipif(not os.path.exists(sw.hx_ctl.FACTORY_PRESETS), reason='no stock firmware (HX_STOMP_HXF)')
def test_a_knob_point_s_copies_carry_its_values_and_a_record_keeps_its_count_past_the_knobs(tmp_path):
    rows = [{'pid': 129, 'name': 'HD2_EQGraphic10BandMono', 'cost': 180, 'browser_single_kinds': [1], 'nokind': {'ok': True}},
            {'pid': 75, 'name': 'HD2_DelayAdriaticDelayMono', 'cost': 400, 'browser_single_kinds': [8]}]
    delay = {'19': 6, '20': {'24': {'23': False, '25': 75, '26': -1}, '9': 8, '10': True,
                             '11': {'2': 3, '3': 2, '4': [0.4, 0.1, True]}, '12': {'2': 0, '3': 0, '4': []}}}
    (tmp_path / 'm.json').write_text(json.dumps(rows))
    (tmp_path / 'h.json').write_text(json.dumps([{'pid': 75, 'kind': 8, 'record': delay, 'counts_against': {}}]))
    ms = sw.model_table(str(tmp_path / 'm.json'), None, str(tmp_path / 'h.json'))
    eq = [-15.0] * 11
    magic, sec = sw.build(ms, 129, 2, eq)
    bl = sw.hx_ctl.blocks(sec)
    assert [bl[sw.hx_ctl.slot_index(0, pos)][20][11][4] for pos in (1, 2)] == [eq, eq]
    sw.hx_ctl.encode_preset(magic, sec)
    magic, sec = sw.build(ms, 75, 1, [2.0, 1.0, False])
    assert sw.hx_ctl.blocks(sec)[sw.hx_ctl.slot_index(0, 1)][20][11] == {2: 3, 3: 2, 4: [2.0, 1.0, False]}
    magic, sec = sw.build(ms, 75, 1)
    assert sw.hx_ctl.blocks(sec)[sw.hx_ctl.slot_index(0, 1)][20][11][4] == [0.4, 0.1, True], 'no values: the record as is'


# ---- where writes start to stop the unit ------------------------------------------------------------------------------
def test_fills_come_closest_to_the_room():
    costs = {129: 2.0, 132: 1.9, 391: 2.5, 269: None}
    assert fill_set(sw.fills(costs, 4.5)) == (4.5, [129, 391])
    assert sw.fills(costs, 0.4) == (0, [])
    assert sw.fills(costs, 30.0)[1] == [391] * 4               # at most n blocks
    assert sw.fills(costs, 3.85, cand=(132,))[1] == [132, 132]


def fill_set(f):
    return round(f[0], 6), sorted(f[1])


class FreezeUnit:
    """No Gain: the load is the blocks' sum on `base`; a write into `freeze_at` or more stops the unit."""

    def __init__(self, per_copy, base=20.0, freeze_at=1000.0):
        self.per_copy, self.base, self.freeze_at = per_copy, base, freeze_at
        self.load, self.writes, self.frozen, self.lost_above = base, [], False, 100.0

    def put(self, models):
        if self.frozen:
            raise RuntimeError('cannot claim interface 0')
        self.writes.append(list(models))
        self.load = self.base + sum(self.per_copy[m] for m in models)
        if self.load >= self.freeze_at:
            self.frozen = True
            raise RuntimeError('ProtocolError')
        return list(models)


@pytest.fixture
def fake_tw(tmp_path, monkeypatch):
    import hx_unit
    import soak_run

    unit = FreezeUnit({248: 17.6, 238: 17.7, 129: 2.0, 132: 1.9, 391: 2.5, 269: 1.5, 179: 3.0, 124: 3.5})
    monkeypatch.setattr(sw, 'REPORT_S', 0.02)
    monkeypatch.setattr(sw, 'SETTLE', 0.05)
    monkeypatch.setattr(sw, 'TW_HOLD', 0.3)
    monkeypatch.setattr(sw, 'TW_LEVEL_HOLD', 0.4)
    monkeypatch.setattr(sw, 'REPORT_GAP', 0.3)
    monkeypatch.setattr(sw.st, 'preset_of', lambda models: (list(models), None))
    monkeypatch.setattr(sw, 'put', lambda magic, sec, sent=None: unit.put(magic))
    monkeypatch.setattr(sw, 'DTICK_LAG', 0)
    monkeypatch.setattr(soak_run, 'REPORT_SILENCE', soak_run.REPORT_SILENCE)
    monkeypatch.setattr(sw.st, 'answers', lambda tries=20: None if unit.frozen else {'preset': 120})
    monkeypatch.setattr(sw.hx_ctl, 'FACTORY_PRESETS', __file__)
    monkeypatch.setattr(soak_run, 'Soak', fake_soak(unit, 0.02))
    monkeypatch.setattr(hx_unit, 'pick', lambda: object())
    monkeypatch.setattr(sw.st, 'use_unit_base', lambda: None)
    monkeypatch.setattr(sw.Anchors, 'read', lambda self: self)
    sweep = tmp_path / 'sweep'
    sweep.mkdir()
    (sweep / 'results.json').write_text(json.dumps({'models': [
        {'model': m, 'per_phase': {'sine': c}} for m, c in unit.per_copy.items()]}))
    return tmp_path / 'tw', sweep, unit


def run_tw(out, sweep, levels, rewrites=3):
    sw.tw(str(out), str(sweep), 'b1', levels=levels, rewrites=rewrites)


def test_tw_writes_each_level_again_and_again(fake_tw):
    out, sweep, unit = fake_tw
    run_tw(out, sweep, levels=(95.0, 97.0))
    recs = sw.read_jsonl(str(out / 'tw.jsonl'))
    assert [(r['level'], r['i']) for r in recs] == [('springs', 0)] + [(lv, i) for lv in (95.0, 97.0) for i in range(4)]
    assert all(r['stopped'] is None for r in recs)
    for r in recs[1:]:
        assert abs(r['hold']['max'] - r['level']) <= sw.TW_TOLERANCE
    assert sw.read_jsonl(str(out / sw.RUNS))[0]['writes'] == 9


def test_tw_stops_at_the_write_the_unit_stops_in(fake_tw):
    out, sweep, unit = fake_tw
    unit.freeze_at = 96.5
    run_tw(out, sweep, levels=(95.0, 97.0, 98.5))
    recs = sw.read_jsonl(str(out / 'tw.jsonl'))
    assert recs[-1]['level'] == 97.0 and recs[-1]['i'] == 0
    assert 'stopped' in recs[-1]['stopped'] and recs[-1]['answers_after'] is False
    assert len(unit.writes) == 1 + 4 + 1


def test_a_write_transient_counts_only_above_both_presets_loads():
    base = point('base', 1, None, 0, [20] * 5)
    after_heavy = dict(point('120x1', 1, 120, 1, [30] * 5, write_max=49.0), prev_max=49.8)
    real = dict(point('687x3', 1, 687, 3, [30] * 5, write_max=46.0), prev_max=30.0)
    rows = {r['id']: r for r in sw.costs([base, after_heavy, real, base])}
    assert rows['120x1']['write_over_hold'] < 0, "the last point's load is not this write's transient"
    assert rows['687x3']['write_over_hold'] == 16.0


def test_tw_refuses_before_the_unit_when_the_boot_lacks_writes(fake_tw):
    out, sweep, unit = fake_tw
    out.mkdir()
    (out / sw.POINTS).write_text(''.join(json.dumps({'id': 'x', 'boot': 'b1'}) + '\n' for _ in range(20)))
    with pytest.raises(SystemExit):
        sw.tw(str(out), str(sweep), 'b1', levels=(95.0, 97.0), rewrites=9)    # 20 + 1 + 2 x 11 > 38
    assert unit.writes == []


def test_a_run_picks_the_unit_and_reads_its_base_from_it_first(fake_run):
    out, unit = fake_run
    sw.run(str(out), 'b1', minutes=5, redo=['248x1'])
    sw.run(str(out), 'b2', minutes=5, redo=['248x1'])
    assert unit.picked == ['pick', 'base', 'pick', 'base'] and unit.writes


def test_a_preset_the_unit_empties_is_recorded_as_refused_and_the_run_goes_on(fake_run):
    out, unit = fake_run
    unit.refuse = (295,)
    sw.run(str(out), 'b1', minutes=5)
    pts = sw.read_jsonl(str(out / sw.POINTS))
    assert [p['id'] for p in pts] == ['base', '295x1', '295x2', '129x3', '248x1', 'base']
    assert pts[1]['refused'] and pts[2]['skipped'] and unit.writes.count([262, 295, 295]) == 0
    assert all(p['ok'] for p in pts if p['model'] != 295)
    assert sw.read_jsonl(str(out / sw.RUNS))[0]['stopped'] is None
    res = sw.report(str(out))
    assert res['refused'] == ['295x1'] and res['stops'] == []


def test_a_model_whose_stand_in_values_do_not_fit_gets_the_firmware_defaults(tmp_path):
    rows = [{'pid': 3, 'name': 'HD2_AmpGCougar800', 'cost': 1540, 'browser_single_kinds': [17], 'nokind': None,
             'withkind': {'ok': False}},
            {'pid': 6, 'name': 'HD2_AmpTucknGo', 'cost': 2000, 'browser_single_kinds': [17], 'nokind': None,
             'withkind': {'ok': True}},
            {'pid': 0, 'name': 'HD2_AmpCali400Ch1', 'cost': 2070, 'browser_single_kinds': [17], 'nokind': {'ok': True}}]
    records = [{'pid': 3, 'route': 'browser-single', 'record': {'20': {'9': 17, '11': {'2': 9, '3': 9, '4': [0.5] * 8 + [False]}}}},
               {'pid': 6, 'route': 'browser-single', 'record': {'20': {'9': 17, '11': {'2': 1, '3': 1, '4': [0.1]}}}}]
    (tmp_path / 'm.json').write_text(json.dumps(rows))
    (tmp_path / 'r.json').write_text(json.dumps(records))
    ms = sw.model_table(str(tmp_path / 'm.json'), str(tmp_path / 'r.json'))
    assert ms[3]['params'] == [0.5] * 8 + [False] and ms[6]['params'] is None and ms[0]['params'] is None
    assert sw.params_of(ms[3]) == 'firmware' and sw.params_of(ms[6]) == 'set_model'


def test_points_written_with_values_the_model_no_longer_gets_are_measured_again(fake_run):
    out, unit = fake_run
    unit.refuse = (295,)
    sw.run(str(out), 'b1', minutes=5)
    sw.model_table()[295]['params'] = [0.5]      # the firmware defaults from now on
    unit.refuse = ()
    sw.run(str(out), 'b2', minutes=5)
    pts = [p for p in sw.read_jsonl(str(out / sw.POINTS)) if p['run'] == 2]
    assert [p['id'] for p in pts] == ['base', '295x1', '295x2', 'base']
    assert all(p['ok'] and p['params'] == 'firmware' for p in pts if p['model'])
    res = sw.report(str(out))
    assert res['refused'] == [] and res['refused_before'] == ['295x1']
    assert {r['model'] for r in res['models']} == {295, 129, 248}


@pytest.mark.skipif(not os.path.exists(sw.hx_ctl.FACTORY_PRESETS), reason='no stock firmware (HX_STOMP_HXF)')
def test_a_model_set_model_cannot_place_is_written_as_its_firmware_record(tmp_path):
    """An IR (no factory block of its kind) and a model the browser does not list: their firmware-default grid entries go in
    whole, and their points say so, so the points made before with other values are told apart."""
    ir = {'19': 6, '20': {'24': {'23': False, '25': 708, '26': -1}, '9': 21, '10': True, '11': {'2': 1, '3': 1, '4': [1]},
                          '12': {'2': 0, '3': 0, '4': []}}}
    shaper = {'19': 6, '20': {'24': {'23': False, '25': 586, '26': -1}, '9': 1, '10': True, '11': {'2': 1, '3': 1, '4': [0.5]},
                              '12': {'2': 0, '3': 0, '4': []}}}
    rows = [{'pid': 708, 'name': 'HD2_ImpulseResponse1024DualStereo', 'cost': 510, 'browser_single_kinds': [21]},
            {'pid': 586, 'name': 'HD2_CompressorTransientShaperMono', 'cost': 2160, 'browser_single_kinds': []}]
    (tmp_path / 'm.json').write_text(json.dumps(rows))
    (tmp_path / 'r.json').write_text(json.dumps([{'pid': 708, 'route': 'browser-single', 'kind': 21, 'record': ir,
                                                  'counts_against': {'cab_ir_units': 2}}]))
    (tmp_path / 'h.json').write_text(json.dumps([{'pid': 586, 'kind': 1, 'record': shaper, 'counts_against': {'amps': 0}},
                                                 {'pid': 999, 'kind': 1, 'record': shaper, 'counts_against': {}}]))
    ms = sw.model_table(str(tmp_path / 'm.json'), str(tmp_path / 'r.json'), str(tmp_path / 'h.json'))
    assert sorted(ms) == [586, 708], 'a hidden record of a model not in the table is left out'
    assert ms[708]['by_record'] and sw.params_of(ms[708]) == 'record' and ms[708]['uses'] == (0, 0, 2, 0)
    assert ms[586]['by_record'] and ms[586]['hidden'] and ms[586]['kind'] == 1
    for mid, rec in ((708, ir), (586, shaper)):
        magic, sec = sw.build(ms, mid, 2)
        bl = sw.hx_ctl.blocks(sec)
        assert [bl[sw.hx_ctl.slot_index(0, pos)] for pos in (1, 2)] == [sw.int_keys(rec)] * 2
        assert bl[sw.hx_ctl.slot_index(0, 3)][20] is None, 'the positions after are cleared'
        sw.hx_ctl.encode_preset(magic, sec)
    assert not sw.made_as_now({'model': 708, 'params': 'set_model'}, ms)
    assert sw.made_as_now({'model': 708, 'params': 'record'}, ms)


# ---- whole presets -----------------------------------------------------------------------------------------------------
def preset_run(out, unit, monkeypatch, presets):
    monkeypatch.setattr(sw, 'build_blocks', lambda blocks: ('blocks', blocks))
    monkeypatch.setattr(sw, 'put', lambda magic, sec, sent=None: unit.put(sec if magic == 'blocks' else sw.expected(magic, sec)))
    pts = [p for p in json.loads((out / sw.PLAN).read_text())['points'] if p['id'] == '295x1']
    pts += [{'limit': sw.LIMIT, 'load_limit': sw.LIMIT, **q, 'expect': q['blocks']} for q in presets]
    (out / sw.PLAN).write_text(json.dumps({'points': pts}))
    sw.run(str(out), 'b1', minutes=5)
    return sw.read_jsonl(str(out / sw.POINTS))


def test_a_whole_preset_point_is_measured_against_its_own_limits_and_is_no_base(fake_run, monkeypatch):
    out, unit = fake_run
    pts = preset_run(out, unit, monkeypatch, [
        {'id': 'p1', 'blocks': [262, 248, 248, 248, 248], 'limit': 98.0, 'load_limit': 98.0, 'predicted': 91.4, 'note': 'springs'},
        {'id': 'p2', 'blocks': [262, 295, 248, 248, 248, 248], 'limit': 98.0, 'predicted': 99.5}])
    assert [(p['id'], p['ok']) for p in pts] == [('base', True), ('295x1', True), ('p1', True), ('p2', False), ('base', True)]
    assert unit.writes == [[262], [262, 295], [262, 248, 248, 248, 248], [262]], 'p2 is predicted over its limit: not written'
    assert pts[2]['preset'] and pts[2]['max'] == pytest.approx(21.0 + 4 * 17.6, abs=0.05)
    assert pts[2]['max'] > sw.LIMIT, 'past the model points\' limit, within its own'
    assert pts[3]['skipped'] and pts[3]['preset']
    r, = sw.costs(pts)
    assert r['id'] == '295x1' and r['bases'] == 2 and r['per_copy'] == pytest.approx(7.0, abs=0.05)
    res = sw.report(str(out))
    assert [q['id'] for q in res['presets']] == ['p1', 'p2'] and res['presets'][0]['predicted'] == 91.4
    assert res['base_max'] == pytest.approx(21.0, abs=0.05), 'a preset point is not a base'


def test_a_whole_preset_point_stops_the_run_past_its_limit(fake_run, monkeypatch):
    out, unit = fake_run
    pts = preset_run(out, unit, monkeypatch, [{'id': 'p1', 'blocks': [262, 248, 248, 248], 'limit': 60.0}])
    assert [(p['id'], p['ok']) for p in pts] == [('base', True), ('295x1', True), ('p1', False)]
    assert 'over the limit 60.0%' in sw.read_jsonl(str(out / sw.RUNS))[0]['stopped']


@pytest.mark.skipif(not os.path.exists(sw.hx_ctl.FACTORY_PRESETS), reason='no stock firmware (HX_STOMP_HXF)')
def test_a_whole_preset_point_writes_its_grid_in_place_of_the_bases(tmp_path):
    grid = sw.hx_ctl.blocks(sw.build({248: model(1360, (8,))}, 248, 2)[1])
    doc = sw.plan(str(tmp_path), (), {}, presets=[{'id': 'p1', 'blocks': sw.hx_ctl.to_json(grid), 'limit': 98.0}])
    p, = doc['points']
    assert p['expect'] == [262, 248, 248] and p['limit'] == 98.0 and p['load_limit'] == sw.LIMIT
    magic, sec = sw.build_blocks(p['blocks'])
    assert sw.hx_ctl.blocks(sec) == grid and sw.read_back_of(sec) == p['expect']


def test_a_probe_measures_a_model_and_moves_a_later_presets_prediction(fake_run, monkeypatch):
    out, unit = fake_run
    unit.per_copy[382] = 30.0                                     # far above its assumed 8 points
    pts = preset_run(out, unit, monkeypatch, [
        {'id': 'm382x1', 'blocks': [262, 382], 'limit': 98.0, 'predicted': 29.0, 'probe': {'model': 382, 'k': 1}},
        {'id': 'p07c', 'blocks': [262, 382, 248, 248], 'limit': 98.0, 'predicted': 80.0, 'uses': {'382': 1},
         'assumed': {'382': 8.0}},
        {'id': 'p2', 'blocks': [262, 248], 'limit': 98.0, 'predicted': 40.0, 'uses': {'181': 1}, 'assumed': {'181': 0.5}},
        {'id': 'p3', 'blocks': [262, 382, 248], 'limit': 98.0, 'max_predicted': 70.0, 'predicted': 49.0,
         'uses': {'382': 1}, 'assumed': {'382': 8.0}}])
    by = {p['id']: p for p in pts}
    assert by['m382x1']['per_copy_max'] == pytest.approx(30.0, abs=0.05) and by['m382x1']['probe'] == {'model': 382, 'k': 1}
    assert by['p07c']['skipped'] and by['p07c']['predicted_now'] == pytest.approx(102.0, abs=0.1)
    assert [262, 382, 248, 248] not in unit.writes
    assert by['p2']['ok'] and by['p2']['predicted_now'] == 40.0, 'a model no probe measured leaves the prediction'
    assert by['p3']['skipped'] and by['p3']['predicted_now'] == pytest.approx(71.0, abs=0.1), 'within its limit, over 70'


def test_put_selects_the_stored_preset_again_while_the_edit_buffer_holds_row_b(monkeypatch):
    gain = {19: 6, 20: {24: {23: False, 25: 262, 26: -1}, 9: 1, 10: True}}
    empty = {19: 8, 20: None}

    def grid(row_b):
        g = [{19: 0, 20: {}}] + [dict(empty) for _ in range(18)] + [{19: 3, 20: {}}]
        g[1] = dict(gain)
        if row_b:
            g[11] = dict(gain)
        return g

    class Fake:
        def __init__(self, row_b, stays=False):
            self.row_b, self.stays, self.calls = row_b, stays, []

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def current(self):
            return {'preset': sw.st.SLOT}

        def get_preset(self):
            return 'magic', {0: {22: grid(self.row_b)}}

        def select(self, n):
            self.calls.append(('select', n))
            self.row_b = self.row_b and self.stays

        def get_preset_blob(self):
            return b''

        def set_preset_blob(self, blob):
            self.calls.append(('set',))

    monkeypatch.setattr(sw.time, 'sleep', lambda s: None)
    monkeypatch.setattr(sw.hx_ctl, 'encode_preset', lambda magic, sec, like=None: b'x')
    for row_b, want in ((False, [('set',)]), (True, [('select', sw.st.SLOT), ('set',)])):
        unit = Fake(row_b)
        monkeypatch.setattr(sw.hx_ctl, 'HxCtl', lambda unit=unit: unit)
        assert sw.put('magic', {}) == [262]
        assert unit.calls == want
    unit = Fake(True, stays=True)
    monkeypatch.setattr(sw.hx_ctl, 'HxCtl', lambda: unit)
    with pytest.raises(sw.hx_ctl.HxError, match='row B'):
        sw.put('magic', {})
    assert unit.calls == [('select', sw.st.SLOT)]


DELAY = [('Time', 'float', 0.0, 1.0, 0.5), ('Tempo', 'bool', 0, 1, 0), ('Heads', 'int', 1, 4, 2),
         ('(extra: trails)', 'bool', 0, 1, 0)]


def test_knob_ends_take_each_stock_knob_to_its_end_and_keep_the_value_past_them():
    assert sw.knob_ends(DELAY, None, [0.3, True, 3, True]) == {'min': [0.0, False, 1, True], 'max': [1.0, True, 4, True]}
    ends = sw.knob_ends(DELAY, None, [0.3, False, 3, False])
    assert [type(v) for v in ends['min']] == [float, bool, int, bool] and ends['max'][-1] is False


def test_knob_ends_leave_the_knobs_a_build_adds_at_their_defaults():
    built = DELAY[:3] + [('Frequency', 'float', 19.9, 1000.0, 19.9), ('Mode', 'int', 0, 1, 0), DELAY[3]]
    assert sw.knob_ends(DELAY, built, [0.3, True, 3, True]) == {'min': [0.0, False, 1, 19.9, 0, True],
                                                                'max': [1.0, True, 4, 19.9, 0, True]}
    renamed = [('Time', 'float', 0.0, 1.0, 0.5), ('Added', 'float', 0.0, 1.0, 0.25)] + DELAY[1:]
    assert sw.knob_ends(DELAY, renamed, [0.3, True, 3, True])['max'] == [1.0, 0.25, 0, 2, True], \
        'a knob whose place holds another name is not a stock one: its default'


def test_knob_ends_refuse_a_values_list_of_another_length_or_a_data_knob():
    with pytest.raises(ValueError, match='3 values for 4'):
        sw.knob_ends(DELAY, None, [0.3, True, 3])
    with pytest.raises(ValueError, match='type6'):
        sw.knob_ends(DELAY[:1] + [('Data', 'type6', None, None, None)], None, [0.3, 0])


class FakeFW:
    def __init__(self, ranges):
        self.r = ranges

    def ranges(self, mid, kind):
        return self.r[mid]


@pytest.mark.skipif(not os.path.exists(sw.hx_ctl.FACTORY_PRESETS), reason='no stock firmware (HX_STOMP_HXF)')
def test_knob_points_come_in_pairs_with_the_build_s_knobs_and_one_copy_where_asked(tmp_path):
    rows = [{'pid': 129, 'name': 'HD2_EQGraphic10BandMono', 'cost': 180, 'browser_single_kinds': [1], 'nokind': {'ok': True}},
            {'pid': 613, 'name': 'VIC_DelayPolySustain', 'cost': 4100, 'browser_single_kinds': [1], 'nokind': {'ok': True}}]
    (tmp_path / 'm.json').write_text(json.dumps(rows))
    ms = sw.model_table(str(tmp_path / 'm.json'), None, None)
    bands = [(f'B{i}', 'float', -15.0, 15.0, 0.0) for i in range(11)]
    stock = FakeFW({129: bands})
    built = FakeFW({129: bands + [('Added', 'float', 0.0, 1.0, 0.25)]})
    doc = sw.plan(str(tmp_path / 'out'), (129, 613), ms, knobs=(stock, built))
    k = sw.choose_k(ms[129])
    assert [p['id'] for p in doc['points']] == [f'129x{k}-min', f'129x{k}-max']
    assert [p['values'] for p in doc['points']] == [[-15.0] * 11 + [0.25], [15.0] * 11 + [0.25]]
    assert doc['unplaced'] == {613: 'one copy predicted over the limit'}
    assert json.loads((tmp_path / 'out' / sw.PLAN).read_text())['points'] == doc['points']
    heavy = {129: dict(ms[129], cost=40000)}
    pts, bad = sw.knob_points((129,), heavy, stock, one={129})
    assert [(p['id'], p.get('one')) for p in pts] == [('129x1-min', True), ('129x1-max', True)] and bad == {}
    pts, bad = sw.knob_points((129,), ms, FakeFW({}))
    assert pts == [] and bad[129].startswith('KeyError'), 'no ranges for it: unplaced, not a half pair'


def test_a_model_set_model_finds_only_with_its_cab_gets_its_browser_kind(tmp_path):
    rows = [{'pid': 3, 'name': 'HD2_AmpSome', 'cost': 1540, 'browser_single_kinds': [17],
             'nokind': {'ok': True, 'two_model': True}},
            {'pid': 4, 'name': 'HD2_AmpOther', 'cost': 1500, 'browser_single_kinds': [17],
             'nokind': {'ok': True, 'two_model': False}}]
    (tmp_path / 'm.json').write_text(json.dumps(rows))
    ms = sw.model_table(str(tmp_path / 'm.json'), None, None)
    assert ms[3]['kind'] == 17, 'the factory block holds a cab too, which the point would measure'
    assert ms[4]['kind'] is None


def test_without_the_models_files_it_says_how_to_make_them(tmp_path):
    with pytest.raises(SystemExit, match='dsp_models.py'):
        sw.model_table(str(tmp_path / 'none.json'))


def test_a_dual_cab_gets_no_knob_point():
    pts, bad = sw.knob_points((700,), {700: dict(model(500, (16,)), halves=2)}, FakeFW({}))
    assert pts == [] and bad == {700: 'a dual cab: its values set one half only'}

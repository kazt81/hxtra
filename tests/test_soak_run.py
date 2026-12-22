"""tools/qa/soak_run.py without a unit: DSP Watch's reports from the MIDI it hears into unit-reports.jsonl (the good ones, with
the bad ones counted), the rest of the MIDI marked as before, and the marks for 5 s without a report."""
import io
import json
import os
import sys
import time
from types import SimpleNamespace

import pytest

from features import dsp_watch as dw

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools', 'qa'))
import dsp_watch_rx as rx  # noqa: E402
import soak_run  # noqa: E402

S = 10 ** 9


class Msg(SimpleNamespace):
    def hex(self):
        return f'{0xb0 | self.channel:02X} {self.control:02X} {self.value:02X}'


class Run:
    """A Soak with soak_mac's standard input in memory and a clock the test moves."""

    def __init__(self, tmp_path, monkeypatch):
        self.now = 1000 * S
        monkeypatch.setattr(soak_run.time, 'monotonic_ns', lambda: self.now)
        self.heard = []
        self.soak = soak_run.Soak(SimpleNamespace(audio='serial:x', env={}), str(tmp_path), on_unit=self.heard.append)
        self.soak.mac = SimpleNamespace(stdin=io.StringIO(), wait=lambda timeout: 0, returncode=0)
        self.soak.analyser = SimpleNamespace(wait=lambda timeout: 0)
        self.path = tmp_path / rx.REPORTS

    def hear(self, *ccs, channel=15, step=10 ** 7):
        for control, value in ccs:
            self.soak._heard(Msg(type='control_change', channel=channel, control=control, value=value))
            self.now += step

    def marks(self):
        return [ln[len('mark '):] for ln in self.soak.mac.stdin.getvalue().splitlines() if ln.startswith('mark ')]

    def reports(self):
        return [json.loads(ln) for ln in open(self.path)] if self.path.exists() else []


def fields(**values):
    out = {name: 0 for name, _, _ in dw.FIELDS}
    out.update(version=dw.VERSION, **values)
    return out


def test_reports_go_to_their_file_and_other_midi_is_marked(tmp_path, monkeypatch):
    r = Run(tmp_path, monkeypatch)
    start = r.now
    r.hear(*rx.encode(fields(lost=3, rel=3000), number=7))
    r.hear((69, 1), channel=0)
    bad = rx.encode(fields(lost=4), number=8)
    r.hear(*bad[:-1], (bad[-1][0], (bad[-1][1] + 1) & 0x7f))
    r.now = start + 3 * S
    r.hear(*rx.encode(fields(lost=5, rel=6000), number=9))
    a, b = r.reports()
    assert (a['time_ns'], a['number'], a['lost'], a['rel'], a['delta'], a['bad']) == (start, 7, 3, 3000, None, 0)
    assert (b['time_ns'], b['number'], b['lost'], b['delta']['lost'], b['delta']['rel'], b['bad']) == \
        (start + 3 * S, 9, 5, 2, 3000, 1), 'the bad one dropped and counted'
    assert r.marks() == ['unit B0 45 01'], 'the reports\' CCs are not marked'
    assert len(r.heard) == 3 * dw.REPORT_CCS + 1, 'on_unit hears every message'
    r.soak.__exit__(None, None, None)
    assert r.marks()[-2:] == ['unit reports 2 bad 1', 'end of run']


def test_five_seconds_without_a_report_is_marked_once(tmp_path, monkeypatch):
    r = Run(tmp_path, monkeypatch)
    start = r.now
    for at, marks in ((4.9, []), (5.1, ['unit report gap 5.1']), (9.0, ['unit report gap 5.1'])):
        r.soak.check_reports(start + int(at * S))
        assert r.marks() == marks
    r.now = start + 10 * S
    r.hear(*rx.encode(fields(), number=0), step=0)
    assert r.marks()[-1] == 'unit report back 10.0'
    r.soak.check_reports(r.now + int(4.9 * S))
    assert len(r.marks()) == 2
    r.soak.check_reports(r.now + int(5.2 * S))
    assert r.marks()[-1] == 'unit report gap 5.2'


def test_a_soak_mac_that_failed_without_its_end_stops_the_analyser(tmp_path):
    """soak_mac exits 1 or 2 at its setup before it logs its end; soak_analyze --watch waits for that end forever."""
    s = soak_run.Soak(SimpleNamespace(audio='serial:x', env={}), str(tmp_path))
    stopped = []
    s.mac = SimpleNamespace(stdin=io.StringIO(), wait=lambda timeout: 1, returncode=1)
    s.analyser = SimpleNamespace(wait=lambda timeout: 0, terminate=lambda: stopped.append(1))
    s.__exit__(None, None, None)
    assert stopped == [1]
    (tmp_path / 'events.jsonl').write_text('{"ev": "end", "frames": 0}\n')
    stopped.clear()
    s.__exit__(None, None, None)
    assert stopped == [], 'an end was logged: the analyser finishes its chunks'


def fake_listen(tmp_path, body):
    path = tmp_path / 'listen.py'
    path.write_text('import os, sys, time\n' + body)
    return str(path)


def test_the_listener_passes_each_message_with_the_time_it_came(tmp_path):
    listen = fake_listen(tmp_path, "os.write(1, b'open\\n123 B0 45 01\\nnot a message\\n456 BF 66 01\\n')\n"
                                   "sys.stdin.read()\n")
    got = []
    lst = soak_run.Listener('x', lambda msg, ns: got.append((msg.hex(), ns)), listen=listen)
    lst.thread.join(timeout=5)
    lst.close()
    assert got == [('B0 45 01', 123), ('BF 66 01', 456)]
    assert lst.proc.returncode == 0


def test_a_listener_that_hangs_at_its_close_is_ended(tmp_path):
    """midi_listen's port close can hang its process: the run must not wait for it."""
    listen = fake_listen(tmp_path, "os.write(1, b'open\\n')\nsys.stdin.read()\ntime.sleep(60)\n")
    lst = soak_run.Listener('x', lambda msg, ns: None, listen=listen)
    t0 = time.monotonic()
    lst.close(timeout=0.5)
    assert time.monotonic() - t0 < 5
    assert lst.proc.returncode != 0


def test_a_listener_that_could_not_open_raises(tmp_path):
    listen = fake_listen(tmp_path, "sys.exit('no such port')\n")
    with pytest.raises(OSError, match='could not open'):
        soak_run.Listener('x', lambda msg, ns: None, listen=listen)


def test_midi_listen_hears_a_virtual_port_and_ends_at_its_input_s_end():
    mido = pytest.importorskip('mido')
    try:
        out = mido.open_output('soak_run test', virtual=True)
    except (OSError, NotImplementedError) as e:
        pytest.skip(f'no virtual MIDI port: {e}')
    got = []
    with out:
        lst = soak_run.Listener('soak_run test', lambda msg, ns: got.append((msg.hex(), ns)))
        t0 = time.monotonic_ns()
        for v in range(20):
            out.send(mido.Message('control_change', channel=15, control=102, value=v))
        end = time.monotonic() + 5
        while len(got) < 20 and time.monotonic() < end:
            time.sleep(0.01)
        lst.close(timeout=5)
    assert [h for h, _ in got] == [f'BF 66 {v:02X}' for v in range(20)]
    assert all(t0 <= ns <= time.monotonic_ns() for _, ns in got)
    assert lst.proc.returncode == 0

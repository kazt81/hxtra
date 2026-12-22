#!/usr/bin/env python3
"""soak_run.py - the Mac side of a DSP-load run on one HX Stomp: soak_mac, the analyser, the Mac's load, MIDI.

    from soak_run import Soak
    with Soak(unit, outdir, seconds=3600) as s:        # unit from tools/qa/hx_unit.py: the one HX Stomp on USB
        s.snapshot(1); s.wait(30); s.preset(120); ...

Build soak_mac first: swiftc -O tools/mac/soak_mac.swift -o build/soak_mac

What it does:
- starts build/soak_mac on unit.audio (serial:<serial>) and keeps it running: the test signal on USB 5/6, USB 1/2
  recorded in chunks (tools/mac/soak_mac.swift), and tools/qa/soak_analyze.py --watch on the same folder in its own
  process, deleting analysed chunks but the newest KEEP;
- writes "load AVG1" marks every LOAD_EVERY seconds (os.getloadavg), which the analyser uses to set aside stretches
  when the Mac was too busy;
- sends MIDI through mido and marks each send as "midi NS HEX..", NS read
  just before the send with time.monotonic_ns(), the clock soak_mac's events use;
- logs what the unit sends back over MIDI as "unit HEX.." marks, and calls on_unit(msg) for each message, heard through
  tools/qa/midi_listen.py in its own process (a close of the port can hang its process: see there). A DSP Watch
  build's reports (CCs 102..104 on channel 16, tools/qa/dsp_watch_rx.py) are not marked: each good one goes to
  OUTDIR/unit-reports.jsonl with the time its start came (time.monotonic_ns()), its fields, its running counts' differences
  from the last good one and the bad reports dropped so far. No report for REPORT_SILENCE seconds (from the start or the last
  one) marks "unit report gap S", a freeze candidate, and the next one "unit report back S".
A unit that stops answering stays stopped until its power is cycled: the run records it and ends; the power is the user's.
"""
import json
import os
import subprocess
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dsp_watch_rx  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
SOAK_MAC = os.path.join(ROOT, 'build', 'soak_mac')
ANALYSE = os.path.join(HERE, 'soak_analyze.py')
LISTEN = os.path.join(HERE, 'midi_listen.py')
LOAD_EVERY = 10.0
KEEP = 30
REPORT_SILENCE = 5.0

CC_SNAPSHOT = 69          # 0..2 snapshots 1..3, 8 next, 9 previous (docs/research/m4/snapshots.md)
CC_TUNER = 68
CC_LOOPER = {'record': 60, 'play': 61, 'once': 62, 'undo': 63, 'reverse': 65, 'half': 66}


class Listener:
    """The MIDI input name through midi_listen.py: heard(msg, ns) for each message, ns the time it came."""

    def __init__(self, name, heard, env=None, listen=LISTEN):
        self.proc = subprocess.Popen([sys.executable, listen, name], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     text=True, env=env)
        if self.proc.stdout.readline().strip() != 'open':
            self.close()
            raise OSError(f'midi_listen could not open {name!r} (exit {self.proc.returncode})')
        self.thread = threading.Thread(target=self._read, args=(heard,), daemon=True)
        self.thread.start()

    def _read(self, heard):
        import mido

        for line in self.proc.stdout:
            ns, _, data = line.partition(' ')
            try:
                msg, ns = mido.Message.from_hex(data), int(ns)
            except ValueError:
                continue
            try:
                heard(msg, ns)
            except Exception:       # as python-rtmidi did with a callback's error: say it and keep listening
                traceback.print_exc()

    def close(self, timeout=10):
        try:
            self.proc.stdin.close()
        except (BrokenPipeError, ValueError):
            pass
        try:
            self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()


class Soak:
    def __init__(self, unit, outdir, seconds=0, level=0.25, signal='sine:751', play='5,6', record='1,2', chunk=60,
                 on_unit=None):
        self.unit, self.outdir, self.on_unit = unit, outdir, on_unit
        self.args = [SOAK_MAC, unit.audio, str(seconds), outdir, str(level), '--play', play, '--record', record,
                     '--signal', signal, '--chunk', str(chunk)]
        self.mac = self.analyser = self.out = self.inp = None
        self.stop_flag = threading.Event()
        self.lock = threading.Lock()
        self.reports = dsp_watch_rx.Decoder()
        self.reports_path = os.path.join(outdir, dsp_watch_rx.REPORTS)
        self.report_lock = threading.Lock()
        self.good_reports = 0
        self.last_report = time.monotonic_ns()      # of the last good report, or of the start
        self.silent = False

    # ---- life ---------------------------------------------------------------------------------------------------
    def __enter__(self):
        import mido

        os.makedirs(self.outdir, exist_ok=True)
        self.mac = subprocess.Popen(self.args, stdin=subprocess.PIPE, text=True, env=self.unit.env)
        self.analyser = subprocess.Popen([sys.executable, ANALYSE, self.outdir, '--watch', '--keep', str(KEEP)],
                                         env=self.unit.env)
        self.out = mido.open_output(self.unit.midi_port(output=True))
        self.last_report = time.monotonic_ns()
        self.inp = Listener(self.unit.midi_port(output=False), self._heard, self.unit.env)
        threading.Thread(target=self._load_loop, daemon=True).start()
        threading.Thread(target=self._report_loop, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.stop_flag.set()
        self.mark(f'unit reports {self.good_reports} bad {self.reports.bad}')
        self.mark('end of run')
        try:
            self.mac.stdin.write('quit\n')
            self.mac.stdin.flush()
        except (BrokenPipeError, ValueError):
            pass
        self.mac.wait(timeout=30)
        if self.mac.returncode != 0 and not self._ended():   # the analyser would watch for soak_mac's end forever
            self.analyser.terminate()
        try:
            self.analyser.wait(timeout=600)
        except subprocess.TimeoutExpired:
            self.analyser.terminate()
            self.analyser.wait(timeout=30)
        for port in (self.inp, self.out):
            if port is not None:
                port.close()
        return False

    def _ended(self):
        try:
            with open(os.path.join(self.outdir, 'events.jsonl')) as f:
                return any('"ev":"end"' in line.replace(' ', '') for line in f)
        except OSError:
            return False

    def alive(self):
        """soak_mac still running (it exits 4 when the unit's audio device goes away)."""
        return self.mac.poll() is None

    # ---- marks --------------------------------------------------------------------------------------------------
    def mark(self, text):
        with self.lock:
            try:
                self.mac.stdin.write(f'mark {text}\n')
                self.mac.stdin.flush()
            except (BrokenPipeError, ValueError):
                pass

    def _load_loop(self):
        while not self.stop_flag.wait(LOAD_EVERY):
            self.mark(f'load {os.getloadavg()[0]:.1f}')

    def _heard(self, msg, t=None):
        t = time.monotonic_ns() if t is None else t
        if dsp_watch_rx.is_report_cc(msg):
            with self.report_lock:
                report = self.reports.feed(t, msg)
                if report is not None:
                    self._report(t, report)
        else:
            self.mark('unit ' + msg.hex())
        if self.on_unit:
            self.on_unit(msg)

    # ---- DSP Watch's reports -----------------------------------------------------------------------------------------
    def _report(self, t, report):
        if self.silent:
            self.silent = False
            self.mark(f'unit report back {(t - self.last_report) / 1e9:.1f}')
        self.last_report = t
        self.good_reports += 1
        with open(self.reports_path, 'a') as f:
            f.write(json.dumps({**report, 'bad': self.reports.bad}) + '\n')

    def check_reports(self, now):
        """Marks "unit report gap S" once no good report has come for REPORT_SILENCE seconds (S since the last or the start)."""
        with self.report_lock:
            if not self.silent and now - self.last_report > REPORT_SILENCE * 1e9:
                self.silent = True
                self.mark(f'unit report gap {(now - self.last_report) / 1e9:.1f}')

    def _report_loop(self):
        while not self.stop_flag.wait(1.0):
            self.check_reports(time.monotonic_ns())

    # ---- MIDI -----------------------------------------------------------------------------------------------------
    def send(self, msg):
        t = time.monotonic_ns()
        self.out.send(msg)
        self.mark(f'midi {t} {msg.hex()}')
        return t

    def cc(self, number, value, channel=0):
        import mido

        return self.send(mido.Message('control_change', channel=channel, control=number, value=value))

    def snapshot(self, k):
        """Snapshot k (1..3)."""
        return self.cc(CC_SNAPSHOT, k - 1)

    def preset(self, program, channel=0):
        import mido

        return self.send(mido.Message('program_change', channel=channel, program=program))

    def wait(self, seconds):
        """Sleep, but return early (False) when soak_mac has stopped."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if not self.alive():
                return False
            time.sleep(min(0.2, end - time.monotonic()) if end > time.monotonic() else 0)
        return True

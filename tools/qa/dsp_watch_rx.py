#!/usr/bin/env python3
"""dsp_watch_rx.py - the reports of a DSP Watch build (tools/features/dsp_watch.py) back from the MIDI the unit sends.

A report is CCs on channel 16: CC 102 starts it (its value the report's number & 0x7f), CCs 103 carry the fields of FIELDS in
order, each k values of 7 bits, least significant first, and CC 104 ends it with the sum of the CC 103 values & 0x7f.

    rx = Decoder()
    for time_ns, msg in items:              # time.monotonic_ns() as it came, a mido message (or anything with type, channel,
        report = rx.feed(time_ns, msg)      # control and value): a dict when a report ends well, else None
    rx.bad                                  # reports dropped: a wrong count, sum or version, or a start or end lost

A report: time_ns (its CC 102 came), end_ns (its CC 104), number, every field by name, and delta: each running count's (kind
'total') and the number's difference from the last good report, modulo the field's width; None for the first one.
Nothing here divides: a report says what the unit counted."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from features import dsp_watch as dw  # noqa: E402

CHANNEL = dw.CHANNEL - 1                # mido's channels count from 0
DATA_CCS = dw.REPORT_CCS - 2
NUMBER_BITS = 7
REPORTS = 'unit-reports.jsonl'          # soak_run.py's file of good reports in a run's folder, one JSON object a line


def is_report_cc(msg):
    """A CC of a report: 102..104 on channel 16."""
    return (getattr(msg, 'type', None) == 'control_change' and msg.channel == CHANNEL
            and msg.control in (dw.CC_START, dw.CC_DATA, dw.CC_END))


def unpack(values):
    """{field: value} of a report's CC 103 values."""
    out, at = {}, 0
    for name, k, _ in dw.FIELDS:
        out[name] = sum(v << (7 * j) for j, v in enumerate(values[at:at + k]))
        at += k
    return out


def pack(fields):
    """The CC 103 values of {field: value}, as the unit sends them: a saturated field held at its top, any other its low bits."""
    out = []
    for name, k, kind in dw.FIELDS:
        v = fields.get(name, 0)
        top = (1 << (7 * k)) - 1
        v = min(v, top) if kind == dw.SATURATED else v & top
        out += [(v >> (7 * j)) & 0x7f for j in range(k)]
    return out


def encode(fields, number=0):
    """[(control, value)]: a whole report, as the unit sends it."""
    values = pack(fields)
    return [(dw.CC_START, number & 0x7f)] + [(dw.CC_DATA, v) for v in values] + [(dw.CC_END, sum(values) & 0x7f)]


def deltas(report, last):
    """The running counts' differences from the last report, modulo their widths."""
    out = {name: (report[name] - last[name]) % (1 << (7 * k)) for name, k, kind in dw.FIELDS if kind == dw.TOTAL}
    out['number'] = (report['number'] - last['number']) % (1 << NUMBER_BITS)
    return out


class Decoder:
    def __init__(self):
        self.bad = 0
        self.last = None            # the last good report
        self.start = None           # (time_ns, number) of the report coming in
        self.values = []
        self.stray = False          # CCs 103 came with no start: counted once, till the next end or start

    def feed(self, time_ns, msg):
        if not is_report_cc(msg):
            return None
        if msg.control == dw.CC_START:
            if self.start is not None:
                self.bad += 1       # the last report's end was lost
            self.start, self.values, self.stray = (time_ns, msg.value), [], False
        elif msg.control == dw.CC_DATA:
            if self.start is not None:
                self.values.append(msg.value)
            elif not self.stray:
                self.bad += 1       # its start was lost
                self.stray = True
        elif msg.control == dw.CC_END:
            start, values, stray = self.start, self.values, self.stray
            self.start, self.values, self.stray = None, [], False
            if start is None:
                if not stray:
                    self.bad += 1
                return None
            if len(values) != DATA_CCS or sum(values) & 0x7f != msg.value or values[0] not in dw.VERSIONS:
                self.bad += 1
                return None
            report = {'time_ns': start[0], 'end_ns': time_ns, 'number': start[1], **unpack(values)}
            if report['version'] == 1:
                report['sdsum'] = report.pop('sidle')
            report['delta'] = deltas(report, self.last) if self.last else None
            self.last = report
            return report
        return None


def decode(items):
    """(reports, bad) of (time_ns, message) items."""
    rx = Decoder()
    reports = [r for r in (rx.feed(t, msg) for t, msg in items) if r is not None]
    return reports, rx.bad

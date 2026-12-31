"""A stand-in for the unit on USB: it answers hx_ctl's three services (editor 6, notify 4, librarian 2) on the protocol
level, so the real Stream, Channel and HxCtl run against it. Time is its own clock, which only its reads advance."""
import copy
import struct
import types

import msgpack

import hx_ctl
import hx_dfu_reboot as hxu

EDITOR, NOTIFY, LIBRARIAN = 6, 4, 2
PORTS = {0x3ED: EDITOR, 0x3F0: NOTIFY, 0x3EF: LIBRARIAN}


def empty_preset():
    """Sections with 20 grid positions, an input, an output, a split and a join, values made up."""
    grid = [{19: 8, 20: None} for _ in range(20)]
    grid[0] = {19: 0, 20: {24: {25: 2}, 11: {2: 2, 3: 2, 4: [1, 0.25]}}}
    grid[9] = {19: 1, 20: {24: {25: 3}, 11: {2: 2, 3: 2, 4: [0.5, -3.0]}}}
    grid[10] = {19: 2, 20: {14: {5: 0}, 15: {8: 257, 13: 0, 10: True, 7: {2: 1, 3: 1, 4: [0.5]}}, 18: False}}
    grid[19] = {19: 3, 20: {16: {6: 0}, 17: {8: 151, 13: 0, 10: True, 7: {2: 1, 3: 1, 4: [0.0]}}, 18: False}}
    return {7: {1: 0}, 0: {21: 0, 22: grid}, 1: {1: 120.0}, 3: {5: [1, 2, 3]}, 4: {}, 2: {1: [{2: 0, 3: "SNAP"}]}, 5: {}, 6: {}, 10: {}}


def with_block(model_id=182, params=(1.0, 0, 12, 0.5, 0.0), path=0, pos=0, sec=None, kind=1):
    sec = sec or empty_preset()
    return hx_ctl.set_model(sec, path, pos, model_id, params=list(params), kind=kind)


class Clock:
    """time, for hx_ctl and hx_dfu_reboot."""
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.now += s

    @staticmethod
    def strftime(fmt):
        return "2026-01-01 00:00:00"


class FakeUnit:
    """The unit's state and what it does with a request. To misbehave: `refuse` {cmd: error}, `ignore` {cmd} (says yes, does
    nothing), `silent` {cmd} (no reply), `fail` {cmd: status} (accepted, then not done), `alter` (sections written -> sections kept).
    `pending` {cmd: seconds}: answered with status 1, the effect and the notification that it is done later; as recorded from
    a unit (3.80) for 0x14 and 0x15. `completes_on_editor`: the completion comes as a second reply too."""

    def __init__(self, sec=None):
        self.clock = Clock()
        self.setlist, self.preset = 0, 0
        self.edit = sec or empty_preset()
        self.names = ["P%02d" % i for i in range(126)]
        self.snaps = [True, 0, 0, ["A", "B", "C", "", "", ""]]
        self.colours = [0] * 6
        self.refuse, self.ignore, self.silent, self.fail = {}, set(), set(), {}
        self.pending = {hx_ctl.CMD_LOAD_PRESET: 0.002, hx_ctl.CMD_SET_EDITBUF: 0.23}
        self.completes_on_editor = False
        self.alter = lambda sec: sec
        self.requests = []                # (service, cmd, params) in order
        self.links = 0                    # links open now
        self.open_ports = set()           # streams not closed by a FIN
        self.dead = set()                 # ports that do not answer a SYN

    @property
    def cmds(self):
        return [c for svc, c, _ in self.requests if svc == EDITOR]

    @property
    def written(self):
        """The sections of every 0x15."""
        return [hx_ctl.decode_preset(p[hx_ctl.K_PBLOB])[1] for _, c, p in self.requests if c == hx_ctl.CMD_SET_EDITBUF]

    def do(self, cmd, p):
        """(result, effect): the effect is what an accepted request changes, or None."""
        h = hx_ctl
        if cmd == h.CMD_GET_CURRENT:
            return {h.K_SETLIST: self.setlist, h.K_PRESET: self.preset, h.K_NAME: self.names[self.preset].encode() + b"\0"}, None
        if cmd == h.CMD_LOAD_PRESET:
            return None, lambda: self.load(p[h.K_SETLIST], p[h.K_PRESET])
        if cmd == h.CMD_GET_EDITBUF:
            return h.encode_preset("l6-helix\0", self.edit), None
        if cmd == h.CMD_SET_EDITBUF:
            sec = h.decode_preset(p[h.K_PBLOB])[1]
            return None, lambda: self.set_edit(copy.deepcopy(sec))
        if cmd == h.CMD_MOVE_BLOCK:
            return None, lambda: self.move(p[h.K_MOVE_FROM], p[h.K_MOVE_TO])
        if cmd == h.CMD_SNAP_BANKS:
            if p and cmd not in self.ignore:
                if h.K_COLOUR in p:
                    self.colours[p[h.K_SNAPSHOT]] = p[h.K_COLOUR]
                elif h.K_NAME in p:
                    name = p[h.K_NAME]
                    self.snaps[3][p[h.K_SNAPSHOT]] = name if isinstance(name, str) else name.decode()
                else:
                    self.snaps[2] = p[h.K_SNAPSHOT]
            return dict(enumerate(self.snaps[:3] + [[n.encode() for n in self.snaps[3]], self.colours])), None
        raise AssertionError("the unit got cmd 0x%02x" % cmd)

    def set_edit(self, sec):
        """As measured on an HX Stomp: the unit works preset[0][21]'s routing out itself, puts a missing split and join in, moves
        them clear of path B's blocks, and refuses a join (its status is returned) with path B empty. A split or join down (routing
        2..4) is not modelled: it stays while path B holds a block."""
        grid = sec[0][22]
        used = [i for i in range(11, 19) if grid[i][19] == 6]
        split, join = grid[10][20], grid[19][20]
        if join[18] and not used:
            return 255
        if used and not join[18]:
            split[18] = join[18] = True
            split[15][13], join[17][13] = used[0] - 10, 9
        if used:
            split[15][13] = min(split[15][13], used[0] - 10)
            join[17][13] = max(join[17][13], used[-1] - 9)
        low = sec[0][21] & 0x0f
        sec[0][21] = sec[0][21] & ~0x0f | ((low if 2 <= low <= 4 else 1) if used else 0)
        self.edit = self.alter(sec)

    def load(self, setlist, preset):
        self.setlist, self.preset, self.edit = setlist, preset, empty_preset()

    def move(self, src, dst):
        g = self.edit[0][22]
        g[src], g[dst] = {19: 8, 20: None}, g[src]


class FakeLink:
    """hx_dfu_reboot.UsbLink's place."""
    mtu = 512

    def __init__(self, unit, dev=None):
        self.unit, self.clock = unit, unit.clock
        self.dev = dev
        self.queue, self.later, self.ports = [], [], {}
        self.closed = False
        unit.links += 1

    # -- the unit's side of one stream
    def _send(self, port, flags, data=b""):
        c = self.ports[port]
        c["seq"] = (c["seq"] + 1) & 0xFF
        sh = hxu.stream_hdr(flags, c["seq"], 1 << 30)
        syn = struct.pack("<I", self.mtu << 16) if flags & hxu.F_SYN else b""
        body = syn + sh + data
        self.queue.append(hxu.pad4(hxu.transport_hdr(2 if syn else 1, len(body), port, c["host"]) + body))

    def message(self, port, body):
        """One message, cut into packets as the unit does."""
        d = struct.pack("<HHI", 1, PORTS[port], len(body)) + body
        for i in range(0, len(d), self.mtu - 16):
            self._send(port, hxu.F_DATA, d[i:i + self.mtu - 16])

    def reply(self, port, seq, status, result):
        self.message(port, msgpack.packb({hx_ctl.K_SEQ: seq, hx_ctl.K_STATUS: status, hx_ctl.K_RESULT: result}, use_bin_type=False))

    def notify(self, what):
        if 0x3F0 in self.ports:
            self.message(0x3F0, msgpack.packb(what))

    def _request(self, port, req):
        u, svc = self.unit, PORTS[port]
        seq, cmd, p = (req[k] for k in (hx_ctl.K_SEQ, hx_ctl.K_CMD, hx_ctl.K_PARAMS))
        u.requests.append((svc, cmd, p))
        if cmd in u.silent:
            return
        if cmd in u.refuse:
            self.reply(port, seq, 255, {hx_ctl.K_ERR: u.refuse[cmd]})
            return
        if svc == LIBRARIAN:
            self.reply(port, seq, 0, [{i: {hx_ctl.K_NAME: n.encode() + b"\0"}} for i, n in enumerate(u.names)])
            return
        result, effect = u.do(cmd, p)
        if cmd in u.ignore or cmd in u.fail:
            effect = None

        def finish():
            status = effect() if effect else None
            self.notify({hx_ctl.K_NOTE: hx_ctl.NOTE_DONE, hx_ctl.K_NOTE_BODY: {
                hx_ctl.K_SEQ: seq, hx_ctl.K_STATUS: u.fail.get(cmd, 0) or status or 0, hx_ctl.K_RESULT: None}})
            self.notify({hx_ctl.K_NOTE: 21, hx_ctl.K_NOTE_BODY: None})
        if cmd in u.pending:
            self.reply(port, seq, 1, None)

            def later():
                finish()
                if u.completes_on_editor:
                    self.reply(port, seq, 0, result)
            self.later.append((self.clock.now + u.pending[cmd], later))
        else:
            if effect:
                finish()
            self.reply(port, seq, 0, result)

    # -- the host's side: UsbLink
    def write(self, data, what):
        assert not self.closed
        for m in hxu.parse_in_transfer(data):
            port = m["dst"]
            if m["flags"] & hxu.F_SYN:
                if port not in self.unit.dead:
                    self.ports[port] = dict(seq=0, host=m["src"], rx=b"", selected=False)
                    self.unit.open_ports.add(port)
                    self._send(port, hxu.F_SYN)
                continue
            if m["flags"] & hxu.F_FIN:
                self.ports.pop(port, None)
                self.unit.open_ports.discard(port)
                continue
            if not m["flags"] & hxu.F_DATA:
                continue
            c = self.ports[port]
            c["rx"] += m["data"]
            while len(c["rx"]) >= 8:
                ln = struct.unpack_from("<HHI", c["rx"])[2]
                if len(c["rx"]) < 8 + ln:
                    break
                body, c["rx"] = c["rx"][8:8 + ln], c["rx"][8 + ln:]
                if not c["selected"]:
                    assert body == bytes([PORTS[port]])
                    c["selected"] = True
                    self.message(port, body)
                else:
                    self._request(port, msgpack.unpackb(body, strict_map_key=False, raw=False,
                                                        unicode_errors="surrogateescape")
                                  if b"l6-helix" not in body else _with_blob(body))

    def read(self, timeout_ms=100):
        due = [x for x in self.later if x[0] <= self.clock.now]
        self.later = [x for x in self.later if x[0] > self.clock.now]
        for _, fn in due:
            fn()
        if self.queue:
            self.clock.now += 0.0005
            return self.queue.pop(0)
        self.clock.now += timeout_ms / 1000
        return b""

    def purge(self, seconds=1.0):
        self.queue = []

    def close(self):
        assert not self.closed
        self.closed = True
        self.unit.links -= 1


def _with_blob(body):
    """A 0x15 request: hx_ctl sends the blob as a MessagePack string, so read it as bytes."""
    r = msgpack.unpackb(body, strict_map_key=False, raw=True)
    return r


def attach(monkeypatch, unit, start="4246:1"):
    """Point hx_ctl at the unit. start: what unit_start() says (None: unknown)."""
    clock = types.SimpleNamespace(monotonic=unit.clock.monotonic, sleep=unit.clock.sleep, strftime=unit.clock.strftime)
    monkeypatch.setattr(hx_ctl, "time", clock)
    monkeypatch.setattr(hxu, "time", clock)
    dev = types.SimpleNamespace(idProduct=0x4246, bus=1, address=2)
    links = []

    def link(pid, timeout_ms, verbose):
        links.append(FakeLink(unit, dev))
        return links[-1]
    monkeypatch.setattr(hxu, "UsbLink", link)
    monkeypatch.setattr(hx_ctl, "unit_start", lambda *a: start)
    monkeypatch.setattr(hx_ctl, "_STREAMS", [])
    return links

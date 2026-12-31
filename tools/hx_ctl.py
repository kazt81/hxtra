#!/usr/bin/env python3
"""
hx_ctl.py - control a running HX Stomp (stock 3.80 app) over USB the way HX Edit
does: select presets, read the edit buffer, write the edit buffer (whole preset
or one block's model), list presets. Importable (class HxCtl) and a CLI.

Protocol (as seen from the host and checked on the unit):
  USB/transport/stream layer: tools/hx_dfu_reboot.py (UsbLink, Stream), reused.
  HX Edit opens three streams (modes 2, 3, 5):
     host 0x1000 <-> dev 0x03ED  mode 2 -> service 6  "editor"    (HelixEditorService)
     host 0x1001 <-> dev 0x03EF  mode 3 -> service 2  "librarian" (HelixLibrarianService)
     host 0x1002 <-> dev 0x03F0  mode 5 -> service 4  "notify"    (HelixNotifyService)
  On each stream: select service {u16 1, u16 svc, u32 1, u8 svc}; device replies
  {u16 0, u16 0, u32 1, u8 svc}. Then messages {u16 1, u16 svc, u32 len} + MessagePack
  request {0x66: seq, 0x64: cmd, 0x65: params}; reply {u16 0, u16 svc, u32 len} +
  {0x66: seq, 0x67: status (0 ok, 1 accepted, 255 error), 0x68: result or {0x6f: errcode}}.
  0x14 and 0x15 are answered with status 1; the notify stream says when they are done, up to a second or
  so later: {0x69: 0x14, 0x6a: {0x66: seq, 0x67: status, 0x68: result}}.
  Editor commands used here (service 6):
     0x14 load preset {0x6b: setlist, 0x6c: preset}   (switches preset; no flash write)
     0x15 set edit buffer {0x6e: <l6-helix preset blob>} (edit buffer only; no save)
     0x16 get edit buffer -> <l6-helix preset blob>
     0x17 get current preset -> {0x6b: setlist, 0x6c: preset, 0x6d: name, 0x75: modified?, ...}
     0x2b move a block {0x4b: from, 0x4c: to} (grid positions = preset[0][22] indices:
          10 * path + slot + 1 on the Stomp)
     0x51 UI events <8 bytes each> (HXtra builds with HX_USB_INPUT=1: tools/hx_input.py)
     0x65 snapshot banks (HXtra builds with HX_MORE_SNAPSHOTS=1): params nil -> {0: bank B exists,
          1: live bank 0..2, 2: current snapshot 0..8, 3: [9 names, "" unnamed], 4: [9 colours, 0 the
          default], 5: bank C exists}; {0x5c: n 0..8} selects n as MIDI CC 69 does; {0x5c: n, 0x6d:
          name} renames it (10 characters kept, "" back to the default); {0x5c: n, 0x5d: colour
          0..11} sets its colour; name and colour may go together
          (docs/research/features/more-snapshots.md). A build whose key 4 is not a list with a colour
          for each name ignores 0x5d and selects n: read first.
  Librarian (service 2): 0x01 preset list {0x6b: setlist}.
  Nothing here saves to the unit's storage (HX Edit's "save" is a separate command that
  this tool does not send).

Write count: the edit-buffer writes (0x15, 0x2b) the unit took since it started are counted, over
every run and program that uses this file; a start is known by its USB session (WriteCounter). There
is no limit unless one is set: --max-writes N, HX_MAX_WRITES=N, or "writes --limit N" for this start
of the unit. HX_NO_NOTIFY=1 brings one of 28 and counts preset loads (0x14) too.

"verified" means that everything written came back (missing()); what the unit filled in or changed itself is listed.
Exit status: 0 done, 1 error, 3 written but not all of it came back, 4 the write limit set is reached.

Preset blob (l6-helix): fixstr "l6-helix\\0", str16 48-byte offset table (12 x u32 LE),
then one MessagePack map {7: meta, 0: blocks, 1, 3, 4, 2, 5, 6, 10}. The table holds the
buffer offsets of: the map, key 0, 1, 3, 4, 2, 5, 6, 7, 10, end, end.
Blocks: preset[0][22] is a list of 20 entries {19: type, 20: body}:
  index 0 input A, 1..8 path A slots 0..7, 9 output A, 10 split, 11..18 path B slots 0..7,
  19 join. type 8 = empty slot (body None), 6 = processing block with
  body {24: {23: amp+cab?, 25: preset_id, 26: cab id or -1}, 9: kind, 10: enabled,
        11: {2: n, 3: n, 4: [values]}, 12: {2: 0, 3: 0, 4: []}}.
preset[0][21] is the routing byte beside that list. Low nibble: stock's routing, which the unit works out anew on a
write (0 no split, 1 split and join up, 2 join down, 3 split down, 4 both down). High nibble: More Blocks' 1 serial
(0x10) or 2 tail (0x20). docs/research/features/more-blocks.md
Split {15: {13: position, ..}, 18: on} and join {17: {13: position, ..}, 18: on} are on while path B holds a
block; with the join on and path B empty the unit refuses the preset (-304) or drops it. docs/research/m4/split-routing.md

Examples:
  hx_ctl.py status
  hx_ctl.py select 3                    # preset 3 (0-based) of the current setlist, via USB
  hx_ctl.py select 3 --midi             # same with a USB-MIDI Program Change
  hx_ctl.py presets
  hx_ctl.py snap-bank                   # the snapshot banks and the nine names (HX_MORE_SNAPSHOTS builds)
  hx_ctl.py snap-select 3               # snapshot 4 (0-based 3), making bank B if the preset has none
  hx_ctl.py snap-rename 3 Solo          # rename snapshot 4
  hx_ctl.py snap-colour 3 2             # snapshot 4 in colour 2
  hx_ctl.py get-preset -o cur.json
  hx_ctl.py set-model --slot 0 --model-id 572 --clear-after
  hx_ctl.py load-preset cur.json
  hx_ctl.py --dry-run set-model --slot 0 --model-id 572 --clear-after
  hx_ctl.py move --from 0:2 --to 0:0    # the block at path A slot 2 to slot 0, as HX Edit drags it
  hx_ctl.py writes                      # edit-buffer writes since the unit started, and the limit if one is set
"""

import argparse
import contextlib
import io
import json
import math
import copy
import os
import re
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import msgpack                                    # noqa: E402
import hx_dfu_reboot as hxu                       # noqa: E402  (UsbLink, Stream; not modified)

EDITOR = dict(local=0x1000, remote=0x03ED, svc=6)
LIBRARIAN = dict(local=0x1001, remote=0x03EF, svc=2)
NOTIFY = dict(local=0x1002, remote=0x03F0, svc=4)

K_SEQ, K_CMD, K_PARAMS, K_STATUS, K_RESULT, K_ERR = 0x66, 0x64, 0x65, 0x67, 0x68, 0x6F
K_NOTE, K_NOTE_BODY, NOTE_DONE = 0x69, 0x6A, 0x14        # a notification; body {seq, status, result} of the request that is done
K_SETLIST, K_PRESET, K_NAME, K_PBLOB = 0x6B, 0x6C, 0x6D, 0x6E

CMD_LOAD_PRESET, CMD_SET_EDITBUF, CMD_GET_EDITBUF, CMD_GET_CURRENT = 0x14, 0x15, 0x16, 0x17
CMD_MOVE_BLOCK = 0x2B
CMD_SNAP_BANKS = 0x65                  # HXtra builds with HX_MORE_SNAPSHOTS=1 (src/m4/more_snapshots.s)
K_SNAPSHOT = 0x5C
K_COLOUR = 0x5D                        # with K_SNAPSHOT in CMD_SNAP_BANKS: its colour
CMD_INPUT = 0x51                       # HXtra builds with HX_USB_INPUT=1: UI events (tools/usb_commands.py, tools/hx_input.py)
K_MOVE_FROM, K_MOVE_TO = 0x4B, 0x4C
CMD_LIB_PRESET_LIST = 0x01
EDIT_WRITES = (CMD_SET_EDITBUF, CMD_MOVE_BLOCK)     # what WriteCounter counts (counted())

PATH_A_SLOTS = list(range(1, 9))       # preset[0][22] indices
PATH_B_SLOTS = list(range(11, 19))
K_FLAGS, ROUTING = 21, 0x0f            # preset[0][21] and its low nibble, stock's routing
EMPTY_TYPE = 8
BLOCK_TYPE = 6
SECTION_ORDER = [0, 1, 3, 4, 2, 5, 6, 7, 10]   # offset-table order after the map offset

# Block "kind" (body key 9) of models no factory preset holds, or holds with another kind than the unit keeps.
# 572 (Kit Probe, amp category 12) and 147 (NAM) are amps without cab: 17. 377 and 379 (3 Note and 4 OSC
# Generator, mono) are 23, 573 (Poly Pitch) and 786 (Feedbacker) 24: whatever is sent, the unit reads back these
# (HX Stomp, 2026-12-26; 301 other effects 1). The factory presets carry the Feedbacker with 1.
KNOWN_KIND = {572: 17, 147: 17, 377: 23, 379: 23, 573: 24, 786: 24}
# Kinds whose parameter list carries one more value than its key-3 count says (delay and
# reverb 8, 9, 15, 16: every such block in the 122 factory presets; the rest list as many as
# they count). A block written with key 3 = len(values) for these is dropped by the unit,
# and a few such presets in a row hang it.
SHORT_COUNT_KINDS = {8, 9, 15, 16}
# Parameter values to use when neither the preset nor the factory presets have the model:
# 572 "Kit Probe" has one parameter; the unit's edit buffer held [0.5] on 2026-10-28.
KNOWN_PARAMS = {572: [0.5]}


class HxError(Exception):
    pass


class WriteLimit(HxError):
    """The unit has taken as many edit-buffer writes since it started as the limit allows."""


EXIT_DIFFERS, EXIT_LIMIT = 3, 4

PENDING_WAIT = 5.0      # seconds the effect of such a request may take to show
PENDING = object()      # request accepted (status 1); completion is reported on the notify port


# --------------------------------------------------------------------------- write count

# Edit-buffer writes per start of the unit, 0: no limit. 80 and 200 a start passed on an HX Stomp (stock 3.80,
# 3 of 3 each) with the notify stream read; HXtra builds are not measured that far. With HX_NO_NOTIFY=1 the
# unit hung on the 31st.
WRITE_LIMIT, WRITE_LIMIT_NO_NOTIFY = 0, 28
WRITE_WARN = 10                        # say so when this many or fewer are left
STARTS_KEPT = 20


def _ioreg_sessions(text, pids):
    """[(product id, bus, address, session id)] of the Line 6 devices in `ioreg -p IOUSB -l -w0`."""
    out = []
    for block in re.split(r'\n(?=[\s|]*\+-o )', text):
        v = {k: int(n) for k, n in re.findall(r'"(idVendor|idProduct|locationID|USB Address|sessionID)" = (\d+)', block)}
        if v.get('idVendor') == hxu.VID_LINE6 and v.get('idProduct') in pids and 'sessionID' in v:
            out.append((v['idProduct'], v.get('locationID', 0) >> 24, v.get('USB Address'), v['sessionID']))
    return out


def _sysfs_sessions(root, boot_id, pids):
    """The same from Linux's sysfs: a device gets a new number each time it appears on its bus."""
    out = []
    for name in sorted(os.listdir(root)):
        try:
            f = {k: open(os.path.join(root, name, k)).read().strip() for k in ('idVendor', 'idProduct', 'busnum', 'devnum')}
        except OSError:
            continue                                      # an interface or a hub's port
        if int(f['idVendor'], 16) == hxu.VID_LINE6 and int(f['idProduct'], 16) in pids:
            bus, dev = int(f['busnum']), int(f['devnum'])
            out.append((int(f['idProduct'], 16), bus, dev, '%s-%d-%d' % (boot_id, bus, dev)))
    return out


def unit_start(pid=None, bus=None, address=None):
    """A name for the unit's present USB session, or None when the system does not tell one (Windows) or the unit
    is not there or not the only one. It changes when the unit restarts; unplugging the cable changes it too."""
    pids = (pid,) if pid is not None else (hxu.PID_HX_STOMP, hxu.PID_HX_STOMP_XL)
    try:
        if sys.platform == 'darwin':
            text = subprocess.run(['/usr/sbin/ioreg', '-p', 'IOUSB', '-l', '-w0'], capture_output=True, timeout=10).stdout
            found = _ioreg_sessions(text.decode('utf-8', 'replace'), pids)
        elif sys.platform.startswith('linux'):
            boot = open('/proc/sys/kernel/random/boot_id').read().strip()
            found = _sysfs_sessions('/sys/bus/usb/devices', boot, pids)
        else:
            return None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if len(found) > 1:
        found = [f for f in found if (f[1], f[2]) == (bus, address)]
    return '%04x:%s' % (found[0][0], found[0][3]) if len(found) == 1 else None


def _counts_file():
    base = os.environ.get('XDG_CACHE_HOME') or os.path.join(
        os.path.expanduser('~'), *(('Library', 'Caches') if sys.platform == 'darwin' else ('.cache',)))
    return os.environ.get('HX_WRITE_COUNTS') or os.path.join(base, 'hx_ctl', 'writes.json')


def counted():
    """The requests WriteCounter counts."""
    # unread, a load's notices fill the unit's message pool as a write's do
    return EDIT_WRITES + (CMD_LOAD_PRESET,) if os.environ.get('HX_NO_NOTIFY') else EDIT_WRITES


def limit_from_env():
    v = os.environ.get('HX_MAX_WRITES')
    if not v:
        return None
    if not v.isdigit():
        raise HxError('HX_MAX_WRITES=%s: not a number (0: no limit)' % v)
    return int(v)


class WriteCounter:
    """Edit-buffer writes since the unit started, kept in a file so that every run counts on. start: unit_start();
    None counts this process only. The limit, 0 for none: `limit`, else HX_MAX_WRITES, else the one set for this
    start (set_limit), else WRITE_LIMIT."""
    _process = {}                      # what the file would hold, when the start is unknown

    def __init__(self, start, limit=None, path=None):
        self.start, self.path = start, path or _counts_file()
        self.own_limit = limit if limit is not None else limit_from_env()

    def _update(self, change=None):
        """This start's entry after change(entry), under a lock: two programs do not lose each other's writes."""
        if self.start is None:
            e = self._process
            if change:
                change(e)
            return dict(e)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path + '.lock', 'w') as lock:
            try:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX)
            except ImportError:
                pass
            try:
                with open(self.path) as f:
                    starts = json.load(f)
                if not isinstance(starts, dict):
                    raise ValueError('not a map')
            except FileNotFoundError:
                starts = {}
            except ValueError as e:
                raise HxError('%s does not read (%s): how many writes the unit took is unknown. Restart the unit, '
                              'then delete the file' % (self.path, e))
            e = starts.pop(self.start, {})
            if change:
                change(e)
                e['time'] = time.strftime('%Y-%m-%d %H:%M:%S')
                starts[self.start] = e                    # the newest last
                tmp = '%s.%d' % (self.path, os.getpid())
                with open(tmp, 'w') as f:
                    json.dump(dict(list(starts.items())[-STARTS_KEPT:]), f, indent=1)
                os.replace(tmp, self.path)
            return dict(e)

    def _limit(self, e):
        if self.own_limit is not None:
            return self.own_limit
        return e.get('limit', WRITE_LIMIT_NO_NOTIFY if os.environ.get('HX_NO_NOTIFY') else WRITE_LIMIT)

    def state(self):
        """(writes so far, limit or 0, writes left or None without a limit)"""
        e = self._update()
        used, limit = e.get('writes', 0), self._limit(e)
        return used, limit, max(0, limit - used) if limit else None

    def set_limit(self, n):
        self._update(lambda e: e.update(limit=n))

    def spend(self):
        """Count one write, before it is sent (one that fails may have reached the unit); WriteLimit at the limit."""
        def one(e):
            used, limit = e.get('writes', 0), self._limit(e)
            if limit and used >= limit:
                raise WriteLimit('the unit has taken %d preset writes since %s, the limit is %d: nothing sent. Restart the '
                                 'unit%s, or raise the limit with --max-writes' % (
                                     used, 'its start' if self.start else 'this run began', limit,
                                     '' if CMD_LOAD_PRESET in counted() else
                                     ' (selecting a preset still works and drops the edit buffer)'))
            e['writes'] = used + 1
        e = self._update(one)
        limit = self._limit(e)
        if limit and limit - e['writes'] <= WRITE_WARN:
            print('note: %d of %d preset writes since the unit started' % (e['writes'], limit), file=sys.stderr)


# --------------------------------------------------------------------------- preset codec

def _unpack(b):
    return msgpack.unpackb(b, raw=False, strict_map_key=False, unicode_errors='surrogateescape')


def _pack(o):
    return msgpack.packb(o, use_bin_type=True, use_single_float=True,
                         unicode_errors='surrogateescape')


def decode_preset(blob):
    """l6-helix blob -> (magic str, sections dict). Raises HxError if it isn't one."""
    up = msgpack.Unpacker(raw=False, strict_map_key=False, unicode_errors='surrogateescape')
    up.feed(blob)
    try:
        magic, table, sec = up.unpack(), up.unpack(), up.unpack()
    except Exception as e:
        raise HxError('not an l6-helix preset blob: %s' % e)
    if not (isinstance(magic, str) and magic.startswith('l6-helix') and isinstance(sec, dict)):
        raise HxError('not an l6-helix preset blob')
    if up.tell() != len(blob):
        raise HxError('trailing bytes after the preset map (%d of %d used)' % (up.tell(), len(blob)))
    return magic, sec


def raw_sections(blob):
    """{section key: (decoded value, exact value bytes)} of a unit-made blob."""
    up = msgpack.Unpacker(raw=False, strict_map_key=False, unicode_errors='surrogateescape')
    up.feed(blob)
    up.unpack(), up.unpack()
    p = up.tell()
    n = blob[p] & 0x0F
    if blob[p] & 0xF0 != 0x80:
        raise HxError('preset map is not a fixmap')
    p += 1
    up = msgpack.Unpacker(raw=False, strict_map_key=False, unicode_errors='surrogateescape')
    up.feed(blob[p:])
    out = {}
    for _ in range(n):
        k = up.unpack()
        a = up.tell()
        v = up.unpack()
        out[k] = (v, blob[p + a:p + up.tell()])
    return out


def _identical(a, b):
    """Equal with the same types: 1, 1.0 and True are three values to the unit."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return list(a) == list(b) and all(_identical(v, b[k]) for k, v in a.items())
    if isinstance(a, list):
        return len(a) == len(b) and all(map(_identical, a, b))
    return a == b


def encode_preset(magic, sec, like=None):
    """sections dict -> l6-helix blob with a recomputed offset table.
    like: an original blob; sections whose value is unchanged are copied byte for byte
    (the unit writes some ints wider than MessagePack needs, e.g. d1 00 00 in section 2)."""
    raw = raw_sections(like) if like else {}
    head = _pack(magic)
    table_len = 48
    table_hdr = b'\xda' + struct.pack('>H', table_len)       # str16, as the unit writes it
    map_off = len(head) + len(table_hdr) + table_len
    n = len(sec)
    if n > 15:
        raise HxError('too many sections')
    body = bytes([0x80 | n])
    offs = {}
    for k, v in sec.items():
        offs[k] = map_off + len(body)
        vb = raw[k][1] if k in raw and _identical(raw[k][0], v) else _pack(v)
        body += _pack(k) + vb
    end = map_off + len(body)
    words = [map_off] + [offs.get(k, end) for k in SECTION_ORDER] + [end, end]
    table = struct.pack('<12I', *words)
    return head + table_hdr + table + body


def blocks(sec):
    return sec[0][22]


def slot_index(path, pos):
    if not 0 <= pos <= 7:
        raise HxError('slot position must be 0..7')
    return (PATH_A_SLOTS if path == 0 else PATH_B_SLOTS)[pos]


def summarize(sec):
    out = []
    bl = blocks(sec)
    for path, idxs in ((0, PATH_A_SLOTS), (1, PATH_B_SLOTS)):
        for pos, i in enumerate(idxs):
            e = bl[i]
            if e.get(19) == EMPTY_TYPE or e.get(20) is None:
                continue
            body = e[20]
            m = body.get(24, {}) if isinstance(body, dict) else {}
            vals = body.get(11, {}).get(4) if isinstance(body.get(11), dict) else None
            out.append(dict(path=path, slot=pos, type=e.get(19), model_id=m.get(25), cab_id=m.get(26),
                            kind=body.get(9), enabled=body.get(10), params=vals))
    return out


# The stock factory presets (Entry 12 of a stock .hxf) give each model's block kind and default
# knob values. Read from your own stock firmware file: $HX_STOMP_HXF, or the Stomp's 3.80.0 .hxf
# in the repository root.
FACTORY_PRESETS = os.environ.get('HX_STOMP_HXF') or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'HX_Stomp_v3.80.0_0x103966115.hxf')


_FACTORY_BYTES = {}


def _factory_bytes(path):
    """Entry 12 (word-swapped) of a stock .hxf or .l6ia, or the bytes of an extracted entry; cached."""
    if path not in _FACTORY_BYTES:
        _FACTORY_BYTES[path] = _read_factory(path)
    return _FACTORY_BYTES[path]


def _read_factory(path):
    if path.endswith(('.hxf', '.l6ia')):
        import patch_amp
        l6ia_bytes, _ = patch_amp.load_l6ia_from_any(path)
        return patch_amp.get_entry_swapped(l6ia_bytes, 12)
    return open(path, 'rb').read()


def _find_in_blocks(bl, model_id):
    for e in bl:
        b = e.get(20) if isinstance(e, dict) else None
        if isinstance(b, dict) and isinstance(b.get(24), dict) and b[24].get(25) == model_id \
                and b[24].get(26, -1) == -1:
            return b.get(9), list(b.get(11, {}).get(4, []))
    return None, None


def _factory_block_lists(factory=FACTORY_PRESETS):
    """Each stock factory preset's block list (Entry 12 of the stock .hxf), cached."""
    if factory in _FACTORY_CACHE:
        return _FACTORY_CACHE[factory]
    out = []
    if factory and os.path.exists(factory):
        up = msgpack.Unpacker(raw=False, strict_map_key=False, unicode_errors='surrogateescape')
        up.feed(_factory_bytes(factory)[0x40:])
        try:
            for o in up:
                if isinstance(o, dict) and isinstance(o.get(22), list):
                    out.append(o[22])
                elif isinstance(o, (bytes, str)) and len(o) > 200 and not (isinstance(o, str) and o.startswith('l6-helix')):
                    try:
                        raw = o.encode('utf-8', 'surrogateescape') if isinstance(o, str) else o
                        out.append(blocks(decode_preset(raw)[1]))
                    except Exception:
                        pass
        except Exception:
            pass
    _FACTORY_CACHE[factory] = out
    return out


_FACTORY_CACHE = {}
# Cab blocks: a single cab (browser category 14 sub 0, e.g. 795) is an ordinary kind-31 block
# (7 knobs, the same for every cab); a dual cab (kind 32, 25 and 26 the two cabs), an amp + cab
# (kind 33, legacy 18) and a legacy cab (kind 16) carry a cab half: 24[23] set and a second
# values list under key 12 (find_cab_template).
SINGLE_CAB_KIND = 31


def kind_params(kind, factory=FACTORY_PRESETS):
    """The values of the first factory block of this kind (its knob layout), or None."""
    for bl in _factory_block_lists(factory):
        for e in bl:
            b = e.get(20) if isinstance(e, dict) else None
            if isinstance(b, dict) and b.get(9) == kind and isinstance(b.get(11), dict):
                return list(b[11][4])
    return None


def find_cab_template(sec, model_id, cab_id=None, factory=FACTORY_PRESETS):
    """A block body with a cab half (24[23], 26 a cab, values under key 12) for model_id (and cab_id):
    from the preset, then the factory presets; None when there is no such block to copy."""
    lists = [blocks(sec)] + _factory_block_lists(factory)
    def cabs():
        for bl in lists:
            for e in bl:
                b = e.get(20) if isinstance(e, dict) else None
                if isinstance(b, dict) and isinstance(b.get(24), dict) and b[24].get(23) and isinstance(b.get(12), dict):
                    yield b
    for b in cabs():
        if b[24].get(25) == model_id and (cab_id is None or b[24].get(26) == cab_id):
            return copy.deepcopy(b)
    return None


def find_kind_and_params(sec, model_id, factory=FACTORY_PRESETS):
    """(kind, values) of a block with this model: first in the given preset, then in the
    stock factory presets (Entry 12 of the stock .hxf), else (None, None). KNOWN_KIND goes before the kind found."""
    k, p = _find_in_blocks(blocks(sec), model_id)
    if k is not None:
        return KNOWN_KIND.get(model_id, k), p
    if not factory or not os.path.exists(factory):
        return k, p
    d = _factory_bytes(factory)
    up = msgpack.Unpacker(raw=False, strict_map_key=False, unicode_errors='surrogateescape')
    up.feed(d[0x40:])
    try:
        for o in up:
            cands = []
            if isinstance(o, dict) and isinstance(o.get(22), list):
                cands.append(o[22])
            elif isinstance(o, str) and o.startswith('l6-helix'):
                continue
            elif isinstance(o, (bytes, str)) and len(o) > 200:
                try:
                    raw = o.encode('utf-8', 'surrogateescape') if isinstance(o, str) else o
                    _, ps = decode_preset(raw)
                    cands.append(blocks(ps))
                except Exception:
                    pass
            for bl in cands:
                k, p = _find_in_blocks(bl, model_id)
                if k is not None:
                    return KNOWN_KIND.get(model_id, k), p
    except Exception:
        pass
    return None, None


def _used(bl, i):
    return bl[i].get(19) != EMPTY_TYPE and bl[i].get(20) is not None


def last_used_pos(sec, path=0):
    """The last position used on either path: the Stomp's paths share one row of 8 positions
    (a position holds one block, on path A or B; the unit shows only one of two blocks at the
    same position), so 'end' is after both."""
    bl = blocks(sec)
    used = [pos for pos in range(8) if _used(bl, PATH_A_SLOTS[pos]) or _used(bl, PATH_B_SLOTS[pos])]
    return used[-1] if used else -1


def check_position_free(sec, path, pos):
    """HxError when the other path has a block at pos (the Stomp's paths share the positions)."""
    other = PATH_B_SLOTS if path == 0 else PATH_A_SLOTS
    if _used(blocks(sec), other[pos]):
        raise HxError('position %d is used on path %d: the HX Stomp\'s paths share 8 positions, '
                      'one block each (use PATH:end or a free position)' % (pos, 1 - path))


def set_model(sec, path, pos, model_id, params=None, kind=None, enabled=True, clear_after=False,
              clear_path_b=False, cab_id=None):
    """Edit sections in place: put model_id into (path, pos). cab_id: a block with a cab half
    (a dual cab's second cab, an amp's cab); cab blocks are copied from a block of the same
    model (find_cab_template), params replacing its first values list."""
    bl = blocks(sec)
    i = slot_index(path, pos)
    k0, p0 = find_kind_and_params(sec, model_id)
    tpl = find_cab_template(sec, model_id, cab_id) if cab_id is not None or (k0 is None and kind is None) else None
    if cab_id is not None and tpl is None:
        raise HxError('no block with model %d and cab %d to copy, in the preset or the factory presets (%s): '
                      'nothing written' % (model_id, cab_id, FACTORY_PRESETS))
    if tpl is not None:
        if params is not None:
            short = tpl[11][2] - tpl[11][3]
            tpl[11] = {2: len(params), 3: len(params) - short, 4: list(params)}
        tpl[10] = bool(enabled)
        bl[i] = {19: BLOCK_TYPE, 20: tpl}
        _clear(sec, path, pos, clear_after, clear_path_b)
        check_position_free(sec, path, pos)
        return sec
    if kind is None:
        kind = k0 if k0 is not None else KNOWN_KIND.get(model_id)
    if kind is None:
        raise HxError('block kind for model %d unknown: pass --kind (amp 17)' % model_id)
    if params is None:
        params = p0 if p0 is not None else KNOWN_PARAMS.get(model_id)
    if params is None and k0 is None and model_id not in KNOWN_KIND:     # those have knobs of their own
        params = kind_params(kind)       # a model no preset holds: its kind's knob layout (single cabs)
    if params is None:
        raise HxError('no parameter values known for model %d: pass --params v1,v2,...' % model_id)
    bl[i] = {19: BLOCK_TYPE, 20: {24: {23: False, 25: model_id, 26: -1}, 9: kind, 10: bool(enabled),
                                  11: {2: len(params), 3: len(params) - (kind in SHORT_COUNT_KINDS),
                                       4: list(params)},
                                  12: {2: 0, 3: 0, 4: []}}}
    _clear(sec, path, pos, clear_after, clear_path_b)
    check_position_free(sec, path, pos)
    return sec


def _clear(sec, path, pos, clear_after, clear_path_b):
    """Empty what set_model is asked to, then keep split, join and preset[0][21] in step with path B (_path_b)."""
    bl = blocks(sec)
    if clear_after:
        idxs = PATH_A_SLOTS if path == 0 else PATH_B_SLOTS
        for j in idxs[pos + 1:]:
            bl[j] = {19: EMPTY_TYPE, 20: None}
    if clear_path_b:
        for j in PATH_B_SLOTS:
            bl[j] = {19: EMPTY_TYPE, 20: None}
    _path_b(sec)


def _path_b(sec):
    """What the unit does itself: split and join come on with the first block on path B (split before it, join at the end) and
    go off with the last one; in between they make way for a block outside them. It refuses or drops a preset with the join on
    and path B empty."""
    bl = blocks(sec)
    used = [j for j in PATH_B_SLOTS if bl[j][19] == BLOCK_TYPE]
    flags = sec[0].get(K_FLAGS)
    if type(flags) is int:
        low = flags & ROUTING
        sec[0][K_FLAGS] = flags & ~ROUTING | ((low or 1) if used else 0)      # 2..4 are a split or join down: kept
    for at, part in ((10, 15), (19, 17)):
        body = bl[at][20]
        if not isinstance(body, dict) or type(body.get(18)) is not bool or not isinstance(body.get(part), dict):
            continue
        was, now = body[18], body[part].get(13, 0)
        if used and at == 10:
            now = min(now, used[0] - 10) if was else used[0] - 10       # a position is the grid column it stands before
        elif used:
            now = max(now, used[-1] - 9) if was else 9
        elif was:
            now = 0
        body[18], body[part][13] = bool(used), now


# --------------------------------------------------------------------------- read-back

def _same_number(a, b):
    """The unit keeps 32-bit floats and works some values out again from the knob's range: 0.1 comes back as 0.10000002."""
    return math.isclose(a, b, rel_tol=1e-5, abs_tol=1e-5)


def _assignments(entries):
    """A block's list in section 4 (footswitch, pedal and snapshot assignments), [{0: running number, 1: assignment}], in
    an order of its own and without the numbers: the unit turns the list round and counts anew on every write."""
    def key(a):
        items = [(k, a[k]) for k in sorted(a, key=str)]
        return repr([x for x in items if not isinstance(x[1], float)]), [round(v, 3) for _, v in items if isinstance(v, float)]
    return sorted((e[1] for e in entries), key=key)


def missing(sent, got, at='preset'):
    """(lost, added): what of `sent` did not come back in `got`, and what `got` has beyond it, as lists of texts.
    A switch is not a number. Values a list has more at its end and keys a map has more were filled in by the unit
    (a build's added knobs): `added`, and so is another preset[0][21], which the unit works out itself."""
    if isinstance(sent, dict) and isinstance(got, dict):
        lost, added = [], ['%s[%s]' % (at, k) for k in got if k not in sent]
        sent = dict(sent)
        if isinstance(sent.get(4), list) and isinstance(got.get(4), list) and isinstance(sent.get(2), int):
            more = max(0, len(got[4]) - len(sent[4]))              # a values list: 2 and 3 count its values
            sent.update({k: sent[k] + more for k in (2, 3) if type(sent.get(k)) is int})
        for k, v in sent.items():
            if k not in got:
                lost.append('%s[%s] is gone' % (at, k))
                continue
            a, b = missing(v, got[k], '%s[%s]' % (at, k))
            lost, added = lost + a, added + b
        return lost, added
    if isinstance(sent, list) and isinstance(got, list):
        lost, added = [], []
        if at.startswith('preset[4][') and all(isinstance(e, dict) and isinstance(e.get(1), dict) for e in sent + got):
            sent, got = _assignments(sent), _assignments(got)
        for i, (v, w) in enumerate(zip(sent, got)):
            a, b = missing(v, w, '%s[%d]' % (at, i))
            lost, added = lost + a, added + b
        if len(got) < len(sent):
            lost.append('%s: %d of %d values came back' % (at, len(got), len(sent)))
        elif len(got) > len(sent):
            added.append('%s: %d more values' % (at, len(got) - len(sent)))
        return lost, added
    num = (int, float)
    if isinstance(sent, num) and isinstance(got, num) and isinstance(sent, bool) == isinstance(got, bool):
        same = _same_number(sent, got)
    else:
        same = type(sent) is type(got) and sent == got
    if not same and at == 'preset[0][%d]' % K_FLAGS and type(sent) is type(got) is int:
        return [], ['%s: sent %d, came back %d' % (at, sent, got)]
    return ([] if same else ['%s: sent %.60r, came back %.60r' % (at, sent, got)]), []


# --------------------------------------------------------------------------- JSON form

def to_json(o):
    """Lossless JSON form: dict keys -> strings, bytes -> {"$bin": hex}."""
    if isinstance(o, dict):
        return {str(k): to_json(v) for k, v in o.items()}
    if isinstance(o, list):
        return [to_json(v) for v in o]
    if isinstance(o, bytes):
        return {'$bin': o.hex()}
    return o


def from_json(o):
    if isinstance(o, dict):
        if set(o) == {'$bin'}:
            return bytes.fromhex(o['$bin'])
        return {(int(k) if k.lstrip('-').isdigit() else k): from_json(v) for k, v in o.items()}
    if isinstance(o, list):
        return [from_json(v) for v in o]
    return o


def clean_name(s):
    if isinstance(s, (bytes, bytearray)):
        s = s.decode('latin1')
    return s.split('\0')[0] if isinstance(s, str) else s


# --------------------------------------------------------------------------- USB session

class _Quiet:
    """Swallows hx_dfu_reboot's per-transfer prints unless verbose."""

    def __init__(self, verbose):
        self.verbose = verbose

    def __enter__(self):
        if self.verbose:
            return self
        self._ctx = contextlib.redirect_stdout(io.StringIO())
        self._ctx.__enter__()
        return self

    def __exit__(self, *a):
        if not self.verbose:
            self._ctx.__exit__(*a)


# Several streams share one USB link (HX Edit's editor, librarian and notify). hxu.Stream.poll
# drops whatever is not for the polling stream, so a notify message that arrives while the editor
# waits for its reply would be lost (and the device's notify sender then stalls on its window).
# Routed: every message goes to the stream it is for; every open stream keeps its heartbeat.
_STREAMS = []


def _routed_poll(self, timeout_ms=100):
    b = self.link.read(timeout_ms)
    for m in hxu.parse_in_transfer(b) if b else []:
        tgt = self
        if m['flags'] is not None:
            for s in _STREAMS:
                if s.link is self.link and (m['src'] & 0xFF) == (s.remote & 0xFF) and m['dst'] == s.local:
                    tgt = s
                    break
        if tgt is self:
            self._handle(m)
        else:
            try:
                tgt._handle(m)
            except hxu.ProtocolError as e:      # (another stream's trouble: that stream's, later)
                tgt.error = e
    now = time.monotonic()
    for s in [self] + [s for s in _STREAMS if s is not self and s.link is self.link]:
        if s.heartbeat and s.rx_seq is not None and now - s.last_tx >= hxu.HB_INTERVAL:
            s._send(hxu.F_HB, what='heartbeat')
    return bool(b)


hxu.Stream.poll = _routed_poll


MAX_MESSAGE = 1 << 20                  # bytes; a preset has about 5000, a screen 150 KB


class Channel:
    """One stream to a device service, with the select-service handshake done."""

    def __init__(self, link, local, remote, svc, verbose=False, timeout=3.0):
        self.link, self.svc, self.verbose, self.timeout = link, svc, verbose, timeout
        self.seq = 0
        self.log = []
        self.counter = None                     # a WriteCounter: the editor's (HxCtl)
        with _Quiet(verbose):
            self.st = hxu.Stream(link, local, remote, heartbeat=True)
            # the unit keeps a stream that was not closed until its heartbeat timeout
            # (~4 s); a new SYN is ignored meanwhile, so retry for a while
            for attempt in range(4):
                try:
                    self.st.connect(timeout)
                    break
                except hxu.ProtocolError:
                    if attempt == 3:
                        raise
                    self.st = hxu.Stream(link, local, remote, heartbeat=True)
            _STREAMS.append(self.st)
        try:
            with _Quiet(verbose):
                self._write(struct.pack('<HHIB', 1, svc, 1, svc))
                a, s, body = self._read_msg(timeout)
            if body != bytes([svc]):
                raise HxError('service %d select: unexpected reply %r' % (svc, (a, s, body)))
        except BaseException:
            self.close()
            raise

    def _check(self):
        """Raise what went wrong on this stream while another one was reading."""
        e = getattr(self.st, 'error', None)
        if e is not None:
            self.st.error = None
            raise e

    def _write(self, data):
        self._check()
        mx = (self.st.peer_mtu or 512) - 16
        for i in range(0, len(data), mx):
            self.st.write(data[i:i + mx], 'msg', self.timeout)

    def _read_msg(self, timeout):
        self._check()
        hdr = self.st.read(8, timeout, 'message header')
        a, s, ln = struct.unpack('<HHI', hdr)
        if ln > MAX_MESSAGE:
            raise hxu.ProtocolError('service %d: not a message header: %s' % (self.svc, hxu.hexs(hdr)))
        body = b''
        while len(body) < ln:
            body += self.st.read(min(ln - len(body), 0x400), timeout, 'message body')
            self.st.window_update()
        if not ln:
            self.st.window_update()
        return a, s, body

    def _reply(self, timeout):
        """The reply to the last request. A reply to an earlier one, whose completion came after request() stopped
        waiting, is dropped (and logged): the replies would be off by one from then on."""
        end = time.monotonic() + timeout
        while True:
            a, s, body = self._read_msg(max(0.05, end - time.monotonic()))
            rep = msgpack.unpackb(body, raw=True, strict_map_key=False)    # strings/buffers -> bytes
            if not isinstance(rep, dict):
                raise HxError('service %d: reply is not a map: %r' % (self.svc, rep))
            if rep.get(K_SEQ) == self.seq:
                return rep
            self.log.append(('late', rep.get(K_SEQ), rep.get(K_STATUS)))

    def request(self, cmd, params=None, timeout=None, pending_wait=1.5):
        """Send {seq, cmd, params}; return the result (key 0x68) or raise HxError.
        Status 1 means "accepted, completes later": HX Edit
        keeps such a request pending and the completion arrives as a notification on the
        notify service (0x3F0). After a status-1 reply we
        wait pending_wait seconds for a final reply on this stream and otherwise return
        PENDING; callers verify the effect by reading state back."""
        timeout = timeout or self.timeout
        if self.counter is not None and cmd in counted():
            self.counter.spend()
        self.seq = (self.seq + 1) & 0xFFFF
        # HX Edit's packer writes L6Buffer values as MessagePack str (not bin); do the same
        req = msgpack.packb({K_SEQ: self.seq, K_CMD: cmd, K_PARAMS: params}, use_bin_type=False)
        with _Quiet(self.verbose):
            self._write(struct.pack('<HHI', 1, self.svc, len(req)) + req)
            rep = self._reply(timeout)
        self.log.append((cmd, rep.get(K_SEQ), rep.get(K_STATUS)))
        if rep.get(K_STATUS) == 1:
            end = time.monotonic() + pending_wait
            with _Quiet(self.verbose):
                while time.monotonic() < end and len(self.st.rxbuf) < 8:
                    self.st.poll(50)
                if len(self.st.rxbuf) < 8:
                    return PENDING
                rep = self._reply(timeout)
            self.log.append((cmd, rep.get(K_SEQ), rep.get(K_STATUS)))
        if rep.get(K_STATUS) != 0:
            err = rep.get(K_RESULT, {}).get(K_ERR) if isinstance(rep.get(K_RESULT), dict) else None
            raise HxError('cmd 0x%02x refused: status %s, error %s' % (cmd, rep.get(K_STATUS), err))
        return rep.get(K_RESULT)

    def close(self):
        """Send FIN so the unit frees the port at once."""
        if self.st in _STREAMS:
            _STREAMS.remove(self.st)
        try:
            with _Quiet(self.verbose):
                self.st._send(hxu.F_FIN, what='FIN')
                self.st.sleep(0.2)
        except Exception:
            pass

    def drain(self, seconds):
        """Read every message that arrives within `seconds` (the notify stream); return them."""
        got = []
        end = time.monotonic() + seconds
        with _Quiet(self.verbose):
            while time.monotonic() < end:
                self._check()
                if len(self.st.rxbuf) < 8:
                    self.st.poll(50)
                    continue
                a, s, body = self._read_msg(self.timeout)
                try:
                    got.append(msgpack.unpackb(body, raw=True, strict_map_key=False))
                except Exception:
                    got.append(body)
        self.log += [('notify', m) for m in got]
        return got

    def idle(self, seconds):
        with _Quiet(self.verbose):
            self.st.sleep(seconds)


class HxCtl:
    """Session with the editor (and, on demand, librarian) service of a running HX Stomp."""

    def __init__(self, verbose=False, timeout=3.0, pid=None, max_writes=None):
        self.verbose, self.timeout = verbose, timeout
        self.ed = self._lib = self.nf = None
        self.notes = []
        with _Quiet(verbose):
            self.link = hxu.UsbLink(pid, int(timeout * 1000), verbose)
        try:
            self._open(max_writes)
        except BaseException:
            self.close()                        # else the interface stays claimed and the streams open
            raise

    def _open(self, max_writes):
        verbose, timeout = self.verbose, self.timeout
        dev = getattr(self.link, 'dev', None)
        self.writes = WriteCounter(unit_start(dev.idProduct, dev.bus, dev.address) if dev is not None else None, max_writes)
        with _Quiet(verbose):
            self.link.purge(0.5)
        self.ed = Channel(self.link, verbose=verbose, timeout=timeout, **EDITOR)
        self.ed.counter = self.writes
        # HX Edit keeps the notify stream open: 0x14/0x15 complete there, ~9 messages a preset write
        # (completion, block/footswitch/tempo changes). Unread, they piled up in the unit and it hung
        # on the 31st preset write a boot (stock too); read, 41 writes a boot passed (2026-11-01).
        # HX_NO_NOTIFY=1: without it (as before: then reboot within 30 writes)
        self.nf = None if os.environ.get('HX_NO_NOTIFY') else \
            Channel(self.link, verbose=verbose, timeout=timeout, **NOTIFY)

    def _complete(self, seconds=2.0):
        """Wait for (and consume) the notify stream's messages after a 0x14/0x15 request."""
        if self.nf is not None:
            self.notes += self.nf.drain(seconds)

    def _settle(self, seconds):
        if self.nf is not None:
            self._complete(max(seconds, 1.0))
        else:
            self.ed.idle(seconds)

    def _finish(self, r, settle):
        """After a request answered with r: let the unit settle, and wait for its word that the request is done. False if that
        does not come (no notify stream); HxError if the request failed."""
        seen = len(self.notes)
        end = time.monotonic() + PENDING_WAIT
        self._settle(settle)
        if r is not PENDING:
            return True
        while self.nf is not None:
            for m in self.notes[seen:]:
                body = m.get(K_NOTE_BODY) if isinstance(m, dict) and m.get(K_NOTE) == NOTE_DONE else None
                if isinstance(body, dict) and body.get(K_SEQ) == self.ed.seq:
                    if body.get(K_STATUS) != 0:
                        raise HxError('the unit could not do it: status %s, %s' % (body.get(K_STATUS), body.get(K_RESULT)))
                    return True
            if time.monotonic() >= end:
                break
            self._complete(0.3)
        return False

    def close(self):
        try:
            if self.nf is not None:
                self.notes += self.nf.drain(0.2)
        except Exception:                       # the streams and the interface are given back all the same
            pass
        if os.environ.get('HX_SHOW_NOTIFY'):
            print('notify: %d message(s): %s' % (len(self.notes), [str(m)[:160] for m in self.notes]))
        for ch in (self._lib, self.ed, self.nf):
            if ch is not None:
                ch.close()
        self.link.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    @property
    def lib(self):
        if self._lib is None:
            self._lib = Channel(self.link, verbose=self.verbose, timeout=self.timeout, **LIBRARIAN)
        return self._lib

    # -- editor
    def current(self):
        r = self.ed.request(CMD_GET_CURRENT)
        return dict(setlist=r.get(K_SETLIST), preset=r.get(K_PRESET), name=clean_name(r.get(K_NAME)),
                    raw={str(k): to_json(v) for k, v in r.items()})

    def select(self, preset, setlist=None, settle=0.5):
        """Load a preset; returns current(), or raises HxError when the unit is on another one afterwards."""
        if setlist is None:
            setlist = self.current()['setlist']
        r = self.ed.request(CMD_LOAD_PRESET, {K_SETLIST: setlist, K_PRESET: preset}, timeout=max(self.timeout, 10))
        end = time.monotonic() + (0 if self._finish(r, settle) else PENDING_WAIT)
        while True:
            c = self.current()
            if (c['setlist'], c['preset']) == (setlist, preset):
                return c
            if time.monotonic() >= end:
                raise HxError('the unit is on setlist %s preset %s, not on setlist %s preset %s'
                              % (c['setlist'], c['preset'], setlist, preset))
            self._settle(0.3)

    def get_preset_blob(self):
        r = self.ed.request(CMD_GET_EDITBUF, timeout=max(self.timeout, 5))
        if not isinstance(r, (bytes, bytearray)):
            raise HxError('get edit buffer: unexpected result %r' % type(r))
        return bytes(r)

    def get_preset(self):
        return decode_preset(self.get_preset_blob())

    def set_preset_blob(self, blob, settle=0.5):
        """Write the edit buffer. False: the unit accepted it, but did not say that it is done (PENDING)."""
        decode_preset(blob)                                   # refuse anything that isn't a preset
        r = self.ed.request(CMD_SET_EDITBUF, {K_PBLOB: blob}, timeout=max(self.timeout, 10))
        return self._finish(r, settle)

    def write_preset(self, blob, settle=0.5):
        """Write the edit buffer and read it back: (sections read back, lost, added), the last two from missing()."""
        want = decode_preset(blob)[1]
        done = self.set_preset_blob(blob, settle)
        end = time.monotonic() + (0 if done else PENDING_WAIT)
        while True:
            got = self.get_preset()[1]
            lost, added = missing(want, got)
            if not lost or time.monotonic() >= end:
                return got, lost, added
            self._settle(0.3)

    def move_block(self, src, dst, settle=0.5):
        """Move the block at grid position src (a preset[0][22] index) to dst, as HX Edit does."""
        r = self.ed.request(CMD_MOVE_BLOCK, {K_MOVE_FROM: src, K_MOVE_TO: dst}, timeout=max(self.timeout, 10))
        return self._finish(r, settle)

    def send_events(self, blob):
        """UI events, 8 bytes each, for the unit to queue as its controls queue theirs (a build with HX_USB_INPUT=1)."""
        self.ed.request(CMD_INPUT, bytes(blob))

    @staticmethod
    def _banks(r):
        return dict(has_bank_b=bool(r[0]), has_bank_c=bool(r.get(5)), live_bank=r[1], current=r[2],
                    names=[clean_name(n) for n in r[3]],
                    colours=list(r[4]) if isinstance(r.get(4), (list, tuple)) and len(r[4]) == len(r[3]) else None)

    def snap_banks(self):
        """HX_MORE_SNAPSHOTS builds: {has_bank_b, has_bank_c, live_bank 0 A / 1 B / 2 C, current 0..8, names: 9, '' unnamed,
        colours: one for each name, 0 the default (None from a build that gives no such list)}."""
        return self._banks(self.ed.request(CMD_SNAP_BANKS, None))

    def snap_select(self, n):
        """HX_MORE_SNAPSHOTS builds: select snapshot 0..8 as MIDI CC 69 does (a cross, making its bank, if n is in another bank)."""
        return self._banks(self.ed.request(CMD_SNAP_BANKS, {K_SNAPSHOT: n}))

    def snap_rename(self, n, name):
        """HX_MORE_SNAPSHOTS builds: rename snapshot 0..8 (10 characters kept; '' back to the default)."""
        return self._banks(self.ed.request(CMD_SNAP_BANKS, {K_SNAPSHOT: n, K_NAME: name[:10]}))

    def snap_colour(self, n, colour):
        """HX_MORE_SNAPSHOTS builds: set a snapshot's colour, 0..11 (0 the default), by its place in the names. Reads
        first: a build that gives no colour for each name would ignore the key and select the snapshot."""
        if self.snap_banks()['colours'] is None:
            raise HxError('this build has no snapshot colours over USB')
        return self._banks(self.ed.request(CMD_SNAP_BANKS, {K_SNAPSHOT: n, K_COLOUR: colour}))

    # -- librarian
    def preset_list(self, setlist=None):
        if setlist is None:
            setlist = self.current()['setlist']
        return self.lib.request(CMD_LIB_PRESET_LIST, {K_SETLIST: setlist}, timeout=max(self.timeout, 5))


def midi_program_change(program, channel=0, port_name='HX Stomp'):
    import mido
    names = [n for n in mido.get_output_names() if port_name.lower() in n.lower()]
    if not names:
        raise HxError('no MIDI output named like %r (have: %s)' % (port_name, mido.get_output_names()))
    with mido.open_output(names[0]) as out:
        out.send(mido.Message('program_change', channel=channel, program=program))
    return names[0]


# --------------------------------------------------------------------------- CLI

def _parse_slot(s, sec=None):
    """POS | PATH:POS | end | PATH:end ('end' = the slot after the last used one)."""
    p, q = s.split(':', 1) if ':' in s else ('0', s)
    if not (p in ('0', '1') and (q == 'end' or q.isdigit())):
        raise HxError('--slot %s: POS, PATH:POS, end or PATH:end, with path 0 or 1' % s)
    path = int(p)
    if q == 'end':
        if sec is None:
            raise HxError('--slot end needs the preset')
        pos = last_used_pos(sec, path) + 1
        if pos > 7:
            raise HxError('path %d is full' % path)
        return path, pos
    return path, int(q)


def _print_summary(sec, cur=None):
    if cur:
        print('setlist %s preset %s "%s"' % (cur['setlist'], cur['preset'], cur['name']))
    bl = summarize(sec)
    if not bl:
        print('  (no blocks)')
    for b in bl:
        print('  path %d slot %d: model %s kind %s %s params %s' % (
            b['path'], b['slot'], b['model_id'], b['kind'], 'on' if b['enabled'] else 'off', b['params']))


def preset_names(lst):
    """Librarian cmd 0x01 result [{key: {0x6d: name, 0x7b, 0x7c, 0x7d}}, ...], in preset order -> [(preset, name)].
    An entry's key is not its preset number (#239)."""
    out = []
    for preset, e in enumerate(lst or []):
        if isinstance(e, dict):
            for info in e.values():
                name = clean_name(info.get(K_NAME)) if isinstance(info, dict) else None
                out.append((preset, name))
    return out


def parse_params(text):
    """Comma-separated knob values with their preset types: 5 -> int, 0.5 -> float,
    true/false -> bool. The unit keeps types: a knob given the wrong type drops the whole
    preset (an integer knob given a float, and a float knob given 0 instead of 0.0, both did:
    NAM Lite Multi and kit-probe, 2026-10-28). Write floats with a point."""
    out = []
    for x in text.split(','):
        x = x.strip()
        if x.lower() in ('true', 'false'):
            out.append(x.lower() == 'true')
        elif re.fullmatch(r'[-+]?\d+', x):
            out.append(int(x))
        else:
            try:
                out.append(float(x))
            except ValueError:
                raise HxError('--params %s: %r is not a value' % (text, x))
    return out


def _print_changes(lost, added, most=12):
    """What missing() found, on stdout."""
    for head, items in (('did not come back', lost), ('filled in or changed by the unit', added)):
        for x in items[:most]:
            print('  %s: %s' % (head, x))
        if len(items) > most:
            print('  %s: %d more' % (head, len(items) - most))


def _writes_line(counter):
    used, limit, left = counter.state()
    return '%d preset writes since %s, %s' % (
        used, 'the unit started' if counter.start else 'this run began (the unit\'s start is not known)',
        'no limit' if not limit else 'limit %d, %d left' % (limit, left))


def _count(s):
    if not s.isdigit():
        raise argparse.ArgumentTypeError('%s is not a number of writes' % s)
    return int(s)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--dry-run', action='store_true',
                    help='for writes: read from the unit (or --from-file) and print what would be sent; send nothing that changes state')
    ap.add_argument('--from-file', help='with --dry-run: use this preset (.json from get-preset or raw .bin) instead of the unit')
    ap.add_argument('--verbose', action='store_true', help='print every USB transfer')
    ap.add_argument('--timeout', type=float, default=3.0)
    ap.add_argument('--pid', type=lambda s: int(s, 0), default=None)
    ap.add_argument('--max-writes', type=_count, metavar='N', help='edit-buffer writes the unit may take since its start '
                    '(default: HX_MAX_WRITES, else the limit set with "writes --limit", else none; 0: no limit)')
    sub = ap.add_subparsers(dest='cmd', required=True)

    sub.add_parser('status', help='current setlist/preset/name and the blocks in the edit buffer')
    sp = sub.add_parser('select', help='load preset N (0-based) of the current or given setlist')
    sp.add_argument('preset', type=int)
    sp.add_argument('--setlist', type=int)
    sp.add_argument('--midi', action='store_true', help='send a USB-MIDI Program Change instead (setlist untouched)')
    sp.add_argument('--midi-channel', type=int, default=1, help='1-16 (default 1)')
    sp = sub.add_parser('presets', help='list preset names of the current or given setlist')
    sp.add_argument('--setlist', type=int)
    sp.add_argument('--raw', action='store_true')
    sub.add_parser('snap-bank', help='HX_MORE_SNAPSHOTS builds: the snapshot banks and the nine names')
    sp = sub.add_parser('snap-select', help='HX_MORE_SNAPSHOTS builds: select snapshot N (0-based, 0..8)')
    sp.add_argument('n', type=int)
    sp = sub.add_parser('snap-rename', help='HX_MORE_SNAPSHOTS builds: rename snapshot N (0-based, 0..8; "" for the default)')
    sp.add_argument('n', type=int)
    sp.add_argument('name')
    sp = sub.add_parser('snap-colour', help='HX_MORE_SNAPSHOTS builds: set the colour (0..11, 0 the default) of snapshot N (0-based, 0..8)')
    sp.add_argument('n', type=int)
    sp.add_argument('colour', type=int)
    sp = sub.add_parser('get-preset', help='dump the edit buffer as JSON (and optionally the raw blob)')
    sp.add_argument('-o', '--output', help='JSON file (default stdout)')
    sp.add_argument('--bin', help='also write the raw l6-helix blob here')
    sp = sub.add_parser('load-preset', help='write a preset (JSON from get-preset, or raw .bin) into the edit buffer')
    sp.add_argument('file')
    sp = sub.add_parser('set-model', help='put a model (Table 1 preset_id) into a block slot of the edit buffer')
    sp.add_argument('--slot', required=True, help='POS (path A, 0..7), PATH:POS, or end / PATH:end (after the last position used on either path: the paths share 8 positions)')
    sp.add_argument('--model-id', type=int, required=True)
    sp.add_argument('--params', help='comma-separated values (default: copied from a block with this model in the preset)')
    sp.add_argument('--kind', type=int, help='block kind (body key 9); default from the preset or a known table')
    sp.add_argument('--cab-id', type=int, help='a block with a cab half: a dual cab\'s second cab or an amp\'s cab '
                    '(a single cab needs none; cab blocks are copied from a factory block of the same model)')
    sp.add_argument('--disabled', action='store_true')
    sp.add_argument('--clear-after', action='store_true', help='empty the later slots on the same path')
    sp.add_argument('--clear-path-b', action='store_true', help='also empty every slot on path B')
    sp.add_argument('--save-before', help='write the edit buffer before the change here (JSON)')
    sp = sub.add_parser('move', help='move a block to another slot (HX Edit\'s drag; the unit rebuilds the chain)')
    sp.add_argument('--from', dest='src', required=True, help='PATH:POS or POS (path A)')
    sp.add_argument('--to', dest='dst', required=True, help='PATH:POS or POS (path A)')
    sp = sub.add_parser('writes', help='the edit-buffer writes counted since the unit started, and the limit if one is set (nothing goes over USB)')
    sp.add_argument('--limit', type=_count, metavar='N', help='set the limit for this start of the unit (0: none)')
    sp.add_argument('--need', type=_count, metavar='N', help='exit status %d if fewer than N writes are left' % EXIT_LIMIT)
    args = ap.parse_args(argv)
    try:
        return _run(args)
    except WriteLimit as e:
        print('error: %s' % e, file=sys.stderr)
        return EXIT_LIMIT
    except (HxError, hxu.ProtocolError, OSError) as e:
        sys.exit('error: %s' % e)


def _run(args):
    if args.cmd == 'writes':
        counter = WriteCounter(unit_start(args.pid), args.max_writes)
        if args.limit is not None:
            if counter.start is None:
                raise HxError('the unit is not there, or its start is not known: use HX_MAX_WRITES or --max-writes')
            counter.set_limit(args.limit)
        print(_writes_line(counter))
        left = counter.state()[2]
        if args.need is not None and left is not None and left < args.need:
            print('error: %d writes needed: restart the unit, or raise the limit (--max-writes)' % args.need, file=sys.stderr)
            return EXIT_LIMIT
        return 0

    def load_file(path):
        d = open(path, 'rb').read()
        if d[:1] == b'{':
            try:
                j = json.loads(d)
            except ValueError as e:
                raise HxError('%s: %s' % (path, e))
            if 'preset' in j:
                return j.get('magic', 'l6-helix\0'), from_json(j['preset'])
            raise HxError('%s: no "preset" key' % path)
        return decode_preset(d)

    # ---- offline dry runs
    if args.dry_run and args.from_file and args.cmd in ('set-model', 'load-preset'):
        if args.cmd == 'set-model':
            magic, sec = load_file(args.from_file)
            path, pos = _parse_slot(args.slot, sec)
            params = parse_params(args.params) if args.params else None
            set_model(sec, path, pos, args.model_id, params, args.kind, not args.disabled,
                      args.clear_after, args.clear_path_b, args.cab_id)
        else:
            magic, sec = load_file(args.file)
        blob = encode_preset(magic, sec)
        print('[dry-run] would send cmd 0x15 with a %d-byte preset:' % len(blob))
        _print_summary(sec)
        return 0

    if args.cmd == 'select' and args.midi:
        prog = args.preset
        if args.dry_run:
            print('[dry-run] would send MIDI Program Change %d on channel %d' % (prog, args.midi_channel))
            return 0
        port = midi_program_change(prog, args.midi_channel - 1)
        print('sent Program Change %d ch %d to %s' % (prog, args.midi_channel, port))
        try:
            with HxCtl(args.verbose, args.timeout, args.pid) as hx:
                hx.ed.idle(0.7)
                c = hx.current()
        except (HxError, hxu.ProtocolError, SystemExit) as e:
            raise HxError('could not read back over USB: %s' % e)
        print('now: setlist %s preset %s "%s"' % (c['setlist'], c['preset'], c['name']))
        if c['preset'] != prog:
            raise HxError('the unit is on preset %s, not %d (USB MIDI off, or another channel?)' % (c['preset'], prog))
        return 0

    with HxCtl(args.verbose, args.timeout, args.pid, args.max_writes) as hx:
        if args.cmd == 'status':
            c = hx.current()
            magic, sec = hx.get_preset()
            _print_summary(sec, c)
        elif args.cmd == 'select':
            if args.dry_run:
                c = hx.current()
                print('[dry-run] now at setlist %s preset %s; would send cmd 0x14 {setlist %s, preset %d}'
                      % (c['setlist'], c['preset'], c['setlist'] if args.setlist is None else args.setlist,
                         args.preset))
            else:
                c = hx.select(args.preset, args.setlist)
                print('now: setlist %s preset %s "%s"' % (c['setlist'], c['preset'], c['name']))
        elif args.cmd == 'presets':
            r = hx.preset_list(args.setlist)
            if args.raw:
                print(json.dumps(to_json(r), indent=1))
            else:
                for i, name in preset_names(r):
                    print('%3d  %s' % (i, name))
        elif args.cmd in ('snap-bank', 'snap-select', 'snap-rename', 'snap-colour'):
            if args.dry_run and args.cmd != 'snap-bank':
                print('[dry-run] would send cmd 0x65 {snapshot %d%s}'
                      % (args.n, ', name %r' % args.name[:10] if args.cmd == 'snap-rename' else
                         ', colour %d' % args.colour if args.cmd == 'snap-colour' else ''))
                return 0
            if args.cmd == 'snap-select':
                b = hx.snap_select(args.n)
            elif args.cmd == 'snap-rename':
                b = hx.snap_rename(args.n, args.name)
            elif args.cmd == 'snap-colour':
                b = hx.snap_colour(args.n, args.colour)
            else:
                b = hx.snap_banks()
            print('bank B: %s, bank C: %s, live bank: %s, current: snapshot %d' % (
                'yes' if b['has_bank_b'] else 'no', 'yes' if b['has_bank_c'] else 'no', 'ABC'[b['live_bank']], b['current'] + 1))
            for i, name in enumerate(b['names']):
                colour = '' if b['colours'] is None else 'colour %2d  ' % b['colours'][i]
                print('%s %d  %s%s' % ('*' if i == b['current'] else ' ', i + 1, colour, name))
            end = time.monotonic() + PENDING_WAIT
            while args.cmd == 'snap-select' and b['current'] != args.n and time.monotonic() < end:
                hx.ed.idle(0.3)
                b = hx.snap_banks()
            if args.cmd == 'snap-select' and b['current'] != args.n:
                raise HxError('the unit is on snapshot %d, not %d' % (b['current'] + 1, args.n + 1))
            if args.cmd == 'snap-rename' and args.name and b['names'][args.n] != args.name[:10]:
                raise HxError('snapshot %d is named %r' % (args.n + 1, b['names'][args.n]))
            if args.cmd == 'snap-colour' and b['colours'][args.n] != args.colour:
                raise HxError('snapshot %d is in colour %d' % (args.n + 1, b['colours'][args.n]))
        elif args.cmd == 'get-preset':
            c = hx.current()
            blob = hx.get_preset_blob()
            magic, sec = decode_preset(blob)
            out = dict(setlist=c['setlist'], preset_index=c['preset'], name=c['name'], magic=magic,
                       blocks=summarize(sec), preset=to_json(sec))
            s = json.dumps(out, indent=1)
            if args.output:
                open(args.output, 'w').write(s + '\n')
                print('wrote %s (%d-byte blob)' % (args.output, len(blob)))
                _print_summary(sec, c)
            else:
                print(s)
            if args.bin:
                open(args.bin, 'wb').write(blob)
        elif args.cmd == 'move':
            (sp_, sq), (dp, dq) = _parse_slot(args.src), _parse_slot(args.dst)
            magic, before = hx.get_preset()
            e = blocks(before)[slot_index(sp_, sq)]
            mid = e.get(20, {}).get(24, {}).get(25) if isinstance(e.get(20), dict) else None
            if mid is None:
                raise HxError('no block at path %d slot %d' % (sp_, sq))
            if (dp, dq) != (sp_, sq) and dq != sq:
                check_position_free(before, dp, dq)
            if _used(blocks(before), slot_index(dp, dq)) and (dp, dq) != (sp_, sq):
                raise HxError('path %d slot %d holds a block: cmd 0x2b onto a used slot replaces it' % (dp, dq))
            if args.dry_run:
                print('[dry-run] would send cmd 0x2b {from %d, to %d} (model %d)'
                      % (slot_index(sp_, sq), slot_index(dp, dq), mid))
                return 0
            src, dst = slot_index(sp_, sq), slot_index(dp, dq)
            end = time.monotonic() + (0 if hx.move_block(src, dst) else PENDING_WAIT)
            while True:
                got = hx.get_preset()[1]
                there = blocks(got)[dst].get(20)
                moved = _used(blocks(got), dst) and there.get(24, {}).get(25) == mid and (src == dst or not _used(blocks(got), src))
                if moved or time.monotonic() >= end:
                    break
                hx._settle(0.3)
            print('edit buffer after move:')
            _print_summary(got, hx.current())
            had = sorted(b['model_id'] for b in summarize(before))
            has = sorted(b['model_id'] for b in summarize(got))
            if had != has:
                sys.exit('error: blocks before %s, after %s: the move lost or added a block' % (had, has))
            if not moved:
                sys.exit('error: model %d is not at path %d slot %d: the unit did not move it' % (mid, dp, dq))
            print('verified: same blocks (%s), model %d moved' % (has, mid))
        elif args.cmd in ('load-preset', 'set-model'):
            before_blob = hx.get_preset_blob()
            if args.cmd == 'load-preset':
                magic, sec = load_file(args.file)
            else:
                magic, sec = decode_preset(before_blob)
                if args.save_before:
                    c = hx.current()
                    open(args.save_before, 'w').write(json.dumps(dict(
                        setlist=c['setlist'], preset_index=c['preset'], name=c['name'], magic=magic,
                        blocks=summarize(sec), preset=to_json(sec)), indent=1) + '\n')
                path, pos = _parse_slot(args.slot, sec)
                params = parse_params(args.params) if args.params else None
                set_model(sec, path, pos, args.model_id, params, args.kind, not args.disabled,
                          args.clear_after, args.clear_path_b, args.cab_id)
            blob = encode_preset(magic, sec, like=before_blob)
            if args.dry_run:
                print('[dry-run] would send cmd 0x15 with a %d-byte preset (unit now holds %d bytes):'
                      % (len(blob), len(before_blob)))
                _print_summary(sec)
                return 0
            got, lost, added = hx.write_preset(blob)
            print('edit buffer after write:')
            _print_summary(got, hx.current())
            _print_changes(lost, added)
            if args.cmd == 'set-model':
                e = blocks(got)[slot_index(path, pos)]
                mid = e.get(20, {}).get(24, {}).get(25) if isinstance(e.get(20), dict) else None
                if mid != args.model_id:
                    hint = (' The edit buffer came back empty: the unit dropped the preset (a third'
                            ' kind-17 block, amp or preamp, does that; or over the DSP budget).') if not summarize(got) else ''
                    print('error: read back model %s at that slot, not %d.%s' % (mid, args.model_id, hint), file=sys.stderr)
                    return EXIT_DIFFERS
            if lost:
                print('error: read-back differs from what was written: %d value(s), the first: %s' % (len(lost), lost[0]),
                      file=sys.stderr)
                return EXIT_DIFFERS
            if args.cmd == 'set-model':
                print('verified: model %d at path %d slot %d, and the rest of the preset' % (mid, path, pos))
            else:
                print('verified: read-back blocks match, and the rest of the preset')
    return 0


if __name__ == '__main__':
    sys.exit(main())

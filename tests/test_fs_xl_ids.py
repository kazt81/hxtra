"""The footswitch functions' settings handler stores nothing for the HX Stomp XL's TAP, FS7 and FS8 Function IDs (0x81..0x83) on
the HX Stomp (tools/features/fs_xl_ids.py). In unicorn: the handler on the stock and the built Entry 0; then HX Edit's Global
Settings write (editor command 0x56) with its notifications queued and delivered as the firmware does, the listener lists and
a VIEW press."""
import collections
import struct

import msgpack
import pytest

import features
import patch_amp as pa
import patch_menu as pm
from features import fs_xl_ids as fix
from firmware import branch_target, built_e0, menu_entry0, reader, stock_e0

pytestmark = pytest.mark.firmware

MODS = features.load()
EVERY_FEATURE = {flag: '1' for m in MODS for flag in features.flags(m)}

FS_FN_OBJ, FS_FUNCTIONS, TOGGLE = 0x28128a70, 0x28128a74, 0x28128a6c  # its handler at +0, footswitch k's function at +2k; TOGGLE
HANDLER, FS_FN_INIT_LIT, FS_FN_BOOT_LIT = 0x28dd51cc, 0x28dd55b8, 0x28d96d30   # the init stores the literal's handler at +0
FS_OBJ, NODE_BYTES = 0x28128a80, 0x1c       # the footswitch handler: its class-1 node, where slots 6.. would be
CHORD, HOME, FS_EVENT = 0x2812d018, 0x2812a05c, 0x28dd1979      # list 1 at Home: the chord listener, FS_OBJ, the Play view
HOME_NODE = HOME + 0x24
MSG = 0x28f43000
XL_DEFAULTS = {0x81: 0, 0x82: 8, 0x83: 9}   # 129 False, 130 8, 131 9: TAP, FS7 and FS8 Function as a unit holds them
STOCK_WRITES = {FS_OBJ + 2: 0x01, FS_OBJ + 4: 0x0b, FS_OBJ + 6: 0x0c}      # what they give slots 7, 8 and 9 on stock
VECTORS = [(0x81, 0), (0x81, 1)] + [(pid, v) for pid in (0x82, 0x83) for v in range(10)]
FS4_FUNCTION = 0x62                         # set(3, value + 1)

# the notification's way to the handler: the setter's notify, the model's callback, the editor service's queue and listener
APPLY, MODEL_PTR, NOTIFY_SLOT = 0x28e04ea8, 0x28449e78, 0x3b64
BOOT_NOTIFY_LIT, NOTIFY_POST, QUEUE_POST = 0x28d971cc, 0x28d93d74, 0x28e1e704
LISTENER, LISTENER_LIT, LISTENER_OBJ_LIT, JOB_HOOKUP = 0x28d95488, 0x28d96a68, 0x28d95764, 0x28e1eac0
MODEL = 0x28f48000                          # the model: zeros as its create leaves [M], the callback slot set for the write


def handler_unit(m4emu, e0):
    """Entry 0's code in unicorn, the footswitch functions' object as boot leaves it and the footswitch handler's node at Home."""
    _, poff, slen, va, _ = pa._parse_e0_segments(e0)[6]
    m = m4emu.M4(e0[poff:poff + slen], va)
    handler = struct.unpack('<I', reader(e0)(FS_FN_INIT_LIT, 4))[0]
    assert handler == HANDLER | 1, "the init's handler"
    m.u32(FS_FN_OBJ, handler)
    m.write(FS_OBJ, struct.pack('<4IB', HOME_NODE, CHORD, FS_EVENT, FS_OBJ, 1).ljust(NODE_BYTES, b'\0'))
    return m


def notify(m, pid, value):
    """The handler's call with the message the setter's notification builds (0x28e05574): type 0x1909, ID, {type, value}."""
    kind = 1 if pid == 0x81 else 2
    m.write(MSG, struct.pack('<IHHHBI', 0, 0x1909, 0, pid, kind, value).ljust(0x58, b'\0'))
    return m.call(HANDLER, FS_FN_OBJ, MSG)


@pytest.fixture(scope='module')
def built():
    return built_e0({})


def test_only_hx_stomp_builds_have_it_and_every_one_does():
    assert fix.STOMP_ONLY and not getattr(fix, 'XL_PORTED', False)
    assert features.flags(fix) == () and getattr(fix, 'WEB', True) is True


def test_build_sends_the_three_ids_to_the_handler_return(built):
    n = 0x83 - fix.FIRST_ID + 1

    def words(e0):
        return struct.unpack(f'<{n}I', reader(e0)(fix.TABLE, 4 * n))
    changed = {fix.FIRST_ID + i: new for i, (old, new) in enumerate(zip(words(stock_e0()), words(built))) if old != new}
    assert changed == {pid: fix.NOT_MINE for pid in fix.XL_IDS}


def test_a_changed_stock_word_stops_the_build():
    e0 = bytearray(stock_e0())
    at = pa._e0_vaddr_to_foff(pa._parse_e0_segments(bytes(e0)), fix.entry(0x82), 4)
    e0[at:at + 4] = struct.pack('<I', fix.NOT_MINE)
    with pytest.raises(SystemExit, match='ID 0x82 is not at its stock address'):
        menu_entry0(bytes(e0), MODS, {})


def test_stock_handler_writes_the_xl_ids_into_the_footswitch_handlers_node(m4emu):
    m = handler_unit(m4emu, stock_e0())
    for pid, value in XL_DEFAULTS.items():
        assert notify(m, pid, value) == 0
    assert {at: m.read(at, 1)[0] for at in STOCK_WRITES} == STOCK_WRITES
    assert m.read(TOGGLE, 1) == b'\x01', "ID 0x83's set turns TOGGLE on"


def test_built_handler_stores_nothing_for_the_xl_ids(m4emu, built):
    m = handler_unit(m4emu, built)
    before = m.read(TOGGLE, FS_OBJ + NODE_BYTES - TOGGLE)
    for pid, value in VECTORS:
        assert notify(m, pid, value) == 0
        assert m.read(TOGGLE, FS_OBJ + NODE_BYTES - TOGGLE) == before, f'ID {pid:#x} = {value}'


def test_built_handler_still_sets_fs4_function(m4emu, built):
    m = handler_unit(m4emu, built)
    for value in (0, 4, 8):
        assert notify(m, FS4_FUNCTION, value) == 0
        assert m.read(FS_FUNCTIONS + 2 * 3, 1)[0] == value + 1


def test_the_notifications_reach_the_handler_through_the_editor_services_queue():
    """The setter's notify calls the model's callback at +0x3b64, which boot main sets to a post of kind 2 into the editor service's
    queue; boot main hands that queue's items to the listener, whose path for every ID above 0x60 but 0x86 calls the handler."""
    read = reader(stock_e0())

    def word(at):
        return struct.unpack('<I', read(at, 4))[0]
    assert word(BOOT_NOTIFY_LIT) == NOTIFY_POST | 1, "boot main's callback for the notify slot"
    assert read(0x28d96f94, 4) == bytes.fromhex('8d4b1c93'), 'ldr r3, [pc, #0x234]; str r3, [sp, #0x70]: the tenth of sp + 0x4c'
    assert read(0x28d96f9e, 2) == bytes.fromhex('13a9'), 'add r1, sp, #0x4c'
    assert branch_target(0x28d96fa0, read(0x28d96fa0, 4)) == 0x28e02480, 'boot main installs its callbacks'
    assert read(0x28e04f2e, 6) == bytes.fromhex('3c2200f56d50'), 'the 15 callbacks at +0x3b40: the tenth is at +0x3b64'
    assert read(0x28e0557c, 4) == bytes.fromhex('d7f8640b'), 'the notify reads its callback at +0x3b64'
    assert read(NOTIFY_POST + 4, 2) == bytes.fromhex('0220'), 'kind 2'
    assert branch_target(NOTIFY_POST + 6, read(NOTIFY_POST + 6, 4)) == QUEUE_POST, 'a post, not a call'
    assert word(LISTENER_LIT) == LISTENER | 1 and branch_target(0x28d96a38, read(0x28d96a38, 4)) == JOB_HOOKUP
    assert read(0x28d9549a, 4) == bytes.fromhex('022c1ad0'), 'kind 2 to 0x28d954d4'
    assert read(0x28d954d4, 8) == bytes.fromhex('44682389602b5ed8'), 'the message, its ID; above 0x60 on'
    assert read(0x28d9559a, 6) == bytes.fromhex('862b00f08980'), '0x86 apart, the rest to 0x28d955a0'
    assert read(0x28d955ac, 10) == bytes.fromhex('6d4803680bb121469847'), 'ldr r0, =obj; ldr r3, [r0]; cbz; mov r1, r4; blx r3'
    assert word(LISTENER_OBJ_LIT) == FS_FN_OBJ, "the listener's default path calls the footswitch functions' handler"


# ---- HX Edit's Global Settings write, with the lists of tests/test_freeze56.py's harness

POST, WALK, WALK_LOAD, WALK_CALL, WALK_NEXT = 0x28db8830, 0x28db8834, 0x28db884e, 0x28db8852, 0x28db885a
HEADS, CLASSES, MAX_NODES = 0x281f5d50, 7, 48                 # seven {next, prev} heads, one per class
LIST_INIT, ROM_LIST_INIT = 0x28e24a08, 0x10001228             # the veneer the boot's list set-up calls, and its boot ROM code
OBJECTS = (0x28110000, 0x28200000)                            # every listener node is a field of a static object here
LIST_CODE = ((0x28db95e8, 0x28db96c8), (0x28db9c84, 0x28db9cec))  # register, unregister, unlink, insert, append
JOB_NODE, JOB_START, JOB_DONE, JOB_INDEX = 0x2812d288, 0x28d973c8, 0x2812d284, 0x2812d2a4  # boot main's settings job, class 3
READY = 0x28128a6d                                            # boot main sets it once the views are up; the job steps only then
NODES = {CHORD: 'chord listener', FS_OBJ: 'footswitch handler', HOME_NODE: 'Play view', JOB_NODE: 'boot settings job',
         FS_OBJ + 0x1c: 'footswitch tick', HOME + 8: 'Play view, class 2', HOME + 0x40: 'Play view tick'}

RECORDS, RECORD, MAIN_IDS = 0x2845ee9c, 40, 0x89             # the main store: {type, value} at +8 of each 40-byte record
SETTER, RESET = 0x28e1f8f4, 0x28e20328
UPLOAD_CALL, UPLOAD_HOW, RX_BUFFER = 0x28e1bf22, 5, 0x28225170   # the 0x56 command's call of the handler, its how, its buffer
CONTEXT_PTR = 0x2823c0fc                                      # the DSP app context the setter takes for the I/O and 0xbe stores
VIEW_PRESS, TICK = bytes([1, 5, 0, 0, 1, 0, 0, 0]), bytes([3, 0, 0, 0, 0, 0, 0, 0])
EVENT, CONTEXT, APP, NOTE = 0x28f40000, 0x28f41000, 0x28f42000, 0x28f44000
BOOT_JOB_ITEMS, TICKS_AFTER, LISTENER_SKIPS = 4, 10, 0x86
DELIVERY = 'the queued notifications'

NO_OPS = {   # veneers into the boot ROM's RTOS: one task here, so locks, signals and sleeps do nothing
    0x28e249a0: 'recursive lock', 0x28e24a30: 'recursive unlock', 0x28e24a80: 'recursive mutex create',
    0x28e24c00: 'mutex lock', 0x28e24bb0: 'mutex unlock', 0x28e24af8: 'mutex create', 0x28e24ba8: 'semaphore create',
    0x28e24a90: 'critical section start', 0x28e249a8: 'critical section end', 0x28e24ac0: 'semaphore give',
    0x28e24960: 'semaphore give', 0x28e24c58: 'sleep'}
MEMCPY, MEMSET, CLOCK = 0x28e24c78, 0x28e24b78, 0x28da6458
PIN_WRITE = 0x28da35bc                                        # GPIO set/clear: setting 2's re-apply drives a pin
JOB_APPLY = 0x28e04f04
DSP_SET = 0x28e04a2c                                          # a main setting to the DSP model; it fails unless the DSP app runs
DSP_PATHS = 0x28e001c0                                        # setting 30's value 0 walks the DSP app's paths; the fake has none
APP_CALLS = (0x28df3550, 0x28df35e8, 0x28e02344)              # the DSP app's parameter lookup and sets, for the I/O and 0xbe stores
HOME_SHOW, HOME_PAINTS = 0x28dc9128, (0x28dc5964, 0x28dc58bc, 0x28db8554, 0x28d9615c, 0x28dc87cc)
CHORD_SPAN, FS_SPAN = (0x28d96b24, 0x28d96b4c), (0x28dd2816, 0x28dd2846)


def every_feature(mods):
    """Entry 0 with every feature of mods, and its modules by path."""
    modules, real = {}, pm.Patch.module

    def module(self, path, inc=None):
        modules[path] = real(self, path, inc)
        return modules[path]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(pm.Patch, 'module', module)
        e0, _ = menu_entry0(stock_e0(), mods, EVERY_FEATURE)
    return e0, modules


@pytest.fixture(scope='module')
def fixed():
    return every_feature(MODS)


@pytest.fixture(scope='module')
def unfixed():
    return every_feature([m for m in MODS if m is not fix])


def value_of(kind, word):
    """A record's {type, value} as the MessagePack value the handler types back into it (0x28de8ff4)."""
    if kind == 0:
        return None
    if kind == 1:
        return bool(word)
    if kind == 2:
        return struct.unpack('<i', struct.pack('<I', word))[0]
    return struct.unpack('<f', struct.pack('<I', word))[0]


class Unit:
    """The image in unicorn as boot leaves it at Home; the lists are audited after every step and their bytes watched."""

    def __init__(self, m4emu, image):
        e0, self.modules = image
        self.emu, self.read = m4emu, reader(e0)
        segments = pa._parse_e0_segments(e0)
        _, poff, slen, va, _ = segments[6]
        self.m = m = m4emu.M4(e0[poff:poff + slen], va)
        self.code = [(va, va + slen)]
        self.mapped = [(m4emu.RAM[0], sum(m4emu.RAM)), (m4emu.ROM[0], sum(m4emu.ROM))]
        for _, poff, slen, va, _ in segments[:6]:
            self._place(va, e0[poff:poff + slen])
            if va <= ROM_LIST_INIT < va + slen:
                self.code.append((va, va + slen))
        m.load(ROM_LIST_INIT, self.read(ROM_LIST_INIT, 6))
        self.phase, self.setting, self.failure, self.stopped = 'set-up', None, None, False
        self.failures, self.fs_writes, self.fs_armed, self.queue, self.delivered = [], [], False, [], []
        self.writes, self.calls, self.applied, self.notified, self.job_items, self.us = [], [], [], [], 0, 0
        self.blocks, self.unmapped, self.watching = collections.deque(maxlen=12), None, False
        uc, const = m.uc, m4emu.unicorn
        uc.hook_add(const.UC_HOOK_BLOCK, lambda uc, addr, size, _: self.blocks.append(addr))
        uc.hook_add(const.UC_HOOK_MEM_UNMAPPED, self._unmapped_access)
        for lo, hi in self.watched():
            uc.hook_add(const.UC_HOOK_MEM_WRITE, self._written, begin=lo, end=hi - 1)
        uc.hook_add(const.UC_HOOK_CODE, self._walk_load, begin=WALK_LOAD, end=WALK_LOAD)
        uc.hook_add(const.UC_HOOK_CODE, self._walk_call, begin=WALK_CALL, end=WALK_CALL)
        uc.hook_add(const.UC_HOOK_CODE, self._setter, begin=SETTER, end=SETTER)
        uc.hook_add(const.UC_HOOK_CODE, lambda uc, addr, size, _: self.notified.append(m.reg('r1')), begin=APPLY, end=APPLY)
        uc.hook_add(const.UC_HOOK_MEM_WRITE, self._fs_written, begin=FS_FUNCTIONS, end=FS_OBJ + NODE_BYTES - 1)
        for fn in NO_OPS:
            m.stub(fn, lambda m: m.reg('r0', 0))
        m.stub(MEMCPY, lambda m: m.write(m.reg('r0'), m.read(m.reg('r1'), m.reg('r2'))))
        m.stub(MEMSET, lambda m: m.write(m.reg('r0'), bytes([m.reg('r1') & 0xff]) * m.reg('r2')))
        m.stub(CLOCK, self._clock)
        m.stub(PIN_WRITE, lambda m: m.reg('r0', 0))
        m.stub(QUEUE_POST, self._post)
        m.stub(DSP_SET, lambda m: (self.applied.append(m.reg('r1')), m.reg('r0', 0)))
        m.stub(DSP_PATHS, lambda m: (self.applied.append(self.setting), m.reg('r0', 0)))
        m.stub(JOB_APPLY, self._job_apply)
        m.stub(JOB_HOOKUP)
        for fn in APP_CALLS + HOME_PAINTS:
            m.stub(fn, lambda m: m.reg('r0', 0))
        m.u32(CONTEXT_PTR, CONTEXT)
        m.u32(CONTEXT + 0xc, APP)
        m.u32(MODEL_PTR, MODEL)

    def _place(self, va, data):
        for page in range(va & ~0xfff, va + len(data), 0x1000):
            if not any(lo <= page < hi for lo, hi in self.mapped):
                self.m.map(page, 0x1000)
                self.mapped.append((page, page + 0x1000))
        self.m.write(va, data)

    def _clock(self, m):
        self.us += 10_000
        m.reg('r0', self.us)

    def _job_apply(self, m):
        self.job_items += 1
        m.reg('r0', 0 if self.job_items <= BOOT_JOB_ITEMS else -1)

    def _post(self, m):
        """The editor service's queue takes a copy of the message; its task hands it to the listener after the write."""
        self.queue.append((m.reg('r0'), m.read(m.reg('r1'), m.reg('r2'))))
        m.reg('r0', 0)

    def _unmapped_access(self, uc, access, addr, size, value, _):
        self.unmapped = (access, addr, self.m.reg('pc'))
        return False

    def _written(self, uc, access, addr, size, value, _):
        if self.watching:
            self.writes.append((self.doing(), addr, size, value, self.m.reg('pc'), self.m.reg('lr')))

    def doing(self):
        if self.phase == DELIVERY:
            return f'delivering the notification of setting {self.setting:#x}'
        if self.phase != 'upload':
            return self.phase
        return f're-applying setting {self.setting:#x}' if self.setting is not None else "in the handler's copy"

    def _walk_load(self, uc, addr, size, _):
        self.calls.append(self.m.reg('r3'))

    def _walk_call(self, uc, addr, size, _):
        callback = self.m.reg('r3')
        if not self.is_code(callback):
            self.fail(f'the walk called {callback:#x} (arg {self.m.reg("r1"):#x}) from {self.name(self.calls[-1])}')
            self.stopped = True
            uc.emu_stop()

    def _setter(self, uc, addr, size, _):
        if self.phase == 'upload':
            done = f'after setting {self.setting:#x}' if self.setting is not None else "after the handler's copy"
            self.audit(f'{done}, before the re-apply of setting {self.m.reg("r1"):#x}')
            self.setting = self.m.reg('r1')

    def _fs_written(self, uc, access, addr, size, value, _):
        """After boot, every footswitch function store; one into the footswitch handler's node fails unless list code made it."""
        if not self.fs_armed:
            return
        m = self.m
        pc, lr, old = m.reg('pc'), m.reg('lr'), int.from_bytes(m.read(addr, size), 'little')
        self.fs_writes.append((self.doing(), addr, size, value, old, pc, lr))
        if addr + size > FS_OBJ and not any(lo <= pc < hi for lo, hi in LIST_CODE):
            self.fail(f'a store past the footswitch functions: {self.name(FS_OBJ)} +{addr - FS_OBJ:#x} = {value:#x} over {old:#x} '
                      f'({size} B, slot {(addr - FS_FUNCTIONS) // 2}) at pc {pc:#x}, lr {lr:#x}, {self.doing()}')

    def watched(self):
        return [(HEADS, HEADS + 8 * CLASSES)] + [(n, n + NODE_BYTES) for n in NODES]

    def snapshot(self):
        return [self.m.read(lo, hi - lo) for lo, hi in self.watched()]

    def is_code(self, fn):
        return bool(fn & 1) and any(lo <= fn & ~1 < hi for lo, hi in self.code)

    def name(self, node):
        return f'node {node:#x} ({NODES[node]})' if node in NODES else f'node {node:#x}'

    def fail(self, what):
        self.failures.append(f'{self.phase}: {what} (boot job index {self.m.u32(JOB_INDEX)})')
        self.failure = self.failure or self.failures[-1]

    def broken(self):
        """The first fault in the seven lists, or None."""
        m = self.m
        for c in range(CLASSES):
            head = HEADS + 8 * c
            prev, node = head, m.u32(head)
            for i in range(MAX_NODES + 1):
                if node == head:
                    break
                at = f'list {c}, {self.name(node)} at {i}'
                if i == MAX_NODES:
                    return f'list {c}: more than {MAX_NODES} nodes, a loop'
                if not OBJECTS[0] <= node < OBJECTS[1]:
                    return f'{at}: outside the static objects, reached from {self.name(prev)}'
                nxt, back, callback, klass = m.u32(node), m.u32(node + 4), m.u32(node + 8), m.read(node + 0x10, 1)[0]
                if back != prev:
                    return f'{at}: prev {back:#x}, not {prev:#x}'
                if nxt == 0:
                    return f'{at}: next is 0, unlinked but still reached from {self.name(prev)}'
                if klass != c:
                    return f'{at}: class byte {klass}'
                if not self.is_code(callback):
                    return f'{at}: callback {callback:#x}, arg {m.u32(node + 0xc):#x}, not code'
                prev, node = node, nxt
            if m.u32(head + 4) != prev:
                return f'list {c}: head.prev {m.u32(head + 4):#x}, not its last node {prev:#x}'
        return None

    def audit(self, where):
        fault = self.broken()
        if fault:
            self.fail(f'{where}: {fault}')

    def members(self, c):
        out, node = [], self.m.u32(HEADS + 8 * c)
        while node != HEADS + 8 * c and len(out) < MAX_NODES and OBJECTS[0] <= node < OBJECTS[1]:
            out.append(node)
            node = self.m.u32(node)
        return out

    def context(self, what, error):
        m, trail = self.m, ' '.join(f'{a:#x}' for a in self.blocks)
        where = f'{self.phase}, {what}: pc {m.reg("pc"):#x}, lr {m.reg("lr"):#x}'
        if self.unmapped:
            access, addr, pc = self.unmapped
            where += f', unmapped access {access} of {addr:#x} at {pc:#x}'
        return f'{where}; last blocks {trail}; {error}'

    def walked_through_zero(self):
        """The walk's read of a next pointer that was 0 (address 0 is unmapped here; the unit read the M4's shadow area)."""
        last = self.blocks[-1] if self.blocks else None
        if self.unmapped and self.unmapped[1] < 0x10 and WALK_NEXT in (self.unmapped[2], last):
            self.fail(f'the walk went on from {self.name(self.calls[-1])}, whose next was 0: unlinked during its call or before')
            return True
        return False

    def guarded(self, what, fn, *args):
        """fn(args) with the listener heads and nodes watched: a write to them fails the test, with where it came from."""
        before, self.writes, self.watching = self.snapshot(), [], True
        r0 = self.call(what, fn, *args)
        self.watching = False
        if self.snapshot() != before or self.writes:
            self.fail(f'{what} wrote listener memory: ' + '; '.join(
                f'[{a:#x}] = {v:#x} ({n} B) at pc {pc:#x}, lr {lr:#x}, {w}' for w, a, n, v, pc, lr in self.writes))
        return r0

    def call(self, what, fn, *args):
        self.unmapped, self.stopped = None, False
        try:
            return self.m.call(fn, *args)
        except (AssertionError, self.emu.unicorn.UcError) as e:
            if self.stopped or self.walked_through_zero():
                return None
            if self.failure:
                self.fail(self.context(what, e))
                return None
            raise AssertionError(self.context(what, e)) from None

    def _emulate(self, what, start, end):
        m = self.m
        m.stray, self.unmapped, self.stopped = None, None, False
        try:
            m.uc.emu_start(start | 1, end, count=self.emu.STEPS)
        except self.emu.unicorn.UcError as e:
            if self.walked_through_zero():
                return
            if self.failure:
                self.fail(self.context(what, e))
                self.stopped = True
                return
            raise AssertionError(self.context(what, e)) from None
        if self.stopped:
            return
        assert m.stray is None, self.context(what, f'ran {m.stray:#x}, outside the code and the stubs')
        assert m.reg('pc') == end, self.context(what, 'did not get to its end: a loop?')

    def span(self, what, start, end, **regs):
        """Stock code from start to end, with the registers the boot code around it gives it."""
        assert self.read(start, end - start) == reader(stock_e0())(start, end - start), f'{what}: not the stock code'
        for r, v in regs.items():
            self.m.reg(r, v)
        self.m.reg('sp', self.emu.STACK_TOP - 0x100)
        self._emulate(what, start, end)

    def tick(self):
        """A class-3 event through the walk, entered as the post's trampoline enters it (push {r3-r7, lr}; mov r4, r0)."""
        m, top = self.m, self.emu.STACK_TOP
        self.calls = []
        m.write(EVENT, TICK)
        m.write(top - 24, struct.pack('<6I', 0, 0x1004, 0x1005, 0x1006, 0x1007, self.emu.RETURN | 1))
        m.reg('sp', top - 24)
        m.reg('r0', EVENT)
        m.reg('r4', EVENT)
        self._emulate('a class-3 tick', WALK, self.emu.RETURN)
        assert self.stopped or self.failure or m.reg('sp') == top, self.context('a class-3 tick', 'the stack is not balanced')

    def boot(self):
        """The lists at Home after boot: the heads; the chord listener, the footswitch handler and the Play view; the settings job."""
        m = self.m
        for c in range(CLASSES):
            self.call('list set-up', LIST_INIT, HEADS + 8 * c)
        assert m.u32(FS_FN_BOOT_LIT) == FS_FN_OBJ, "boot main's footswitch functions"
        m.u32(FS_FN_OBJ, m.u32(FS_FN_INIT_LIT))     # the init's slot set-up reads controllers this harness leaves empty
        self.span("boot main's chord listener", *CHORD_SPAN, r4=0)
        self.span('the footswitch handler turned on', *FS_SPAN, r4=FS_OBJ)
        m.stub(m.u32(FS_OBJ + 0x24))
        self.call('the Play view shown', HOME_SHOW, 0, 1, HOME)
        m.u8(READY, 1)
        self.call("boot main's settings job started", JOB_START)
        self.phase = 'boot settings job'
        for n in range(1, 200):
            self.tick()
            self.audit(f'after class-3 tick {n}')
            if m.read(JOB_DONE, 1)[0] == 1 or self.failure:
                break
        else:
            raise AssertionError(f'the settings job never ended: {self.job_items} items, index {m.u32(JOB_INDEX)}')
        self.fs_armed = True

    def record(self, pid):
        return struct.unpack('<BxxxI', self.m.read(RECORDS + RECORD * pid + 8, 8))

    def write_blob(self):
        """Global Settings from the firmware's own defaults, TAP, FS7 and FS8 Function as a unit holds them -> the write's
        MessagePack: every main record, unchanged."""
        self.phase = 'prep'
        assert self.call('the Global Settings reset', RESET) < 0x80000000
        for pid, value in XL_DEFAULTS.items():
            self.m.u32(RECORDS + RECORD * pid + 12, value)
        main = [{pid: value_of(*self.record(pid))} for pid in range(MAIN_IDS) if self.record(pid)[0] <= 3]
        return msgpack.packb({2: main}, use_single_float=True)

    def upload(self, blob):
        """The 0x56 handler as the command calls it once the whole write is in, through virt_globals; then the notifications it
        queued, and a few class-3 ticks."""
        m = self.m
        target = branch_target(UPLOAD_CALL, self.read(UPLOAD_CALL, 4))
        assert target == self.modules['src/m4/virtual_settings.s']['virt_globals'] & ~1, 'the call goes to virt_globals'
        m.write(RX_BUFFER, blob)
        m.u32(MODEL + NOTIFY_SLOT, struct.unpack('<I', self.read(BOOT_NOTIFY_LIT, 4))[0])
        self.phase, self.setting = 'upload', None
        r0 = self.guarded('the upload', target, RX_BUFFER, len(blob), UPLOAD_HOW)
        m.u32(MODEL + NOTIFY_SLOT, 0)
        self.audit('after the upload')
        self.deliver()
        self.phase = 'after the upload'
        for n in range(1, TICKS_AFTER + 1):
            self.tick()
            self.audit(f'after class-3 tick {n}')
        return r0

    def deliver(self):
        """The editor service's listener 0x28d95488 on each queued message: for an ID above 0x60 but 0x86 it calls the footswitch
        functions' handler with it (0x28d955ac..0x28d955b4); the handler takes nothing below 0x61."""
        self.phase = DELIVERY
        assert {kind for kind, _ in self.queue} <= {2}, 'every notification posted as kind 2'
        handler = self.m.u32(FS_FN_OBJ) & ~1
        for _, note in self.queue:
            self.setting = struct.unpack_from('<H', note, 8)[0]
            if self.setting < fix.FIRST_ID or self.setting == LISTENER_SKIPS:
                continue
            self.delivered.append(self.setting)
            self.m.write(NOTE, note)
            self.guarded(f'the notification of setting {self.setting:#x}', handler, FS_FN_OBJ, NOTE)
            self.audit(f'after the notification of setting {self.setting:#x}')

    def press_view(self):
        self.phase, self.calls = 'VIEW press', []
        self.m.write(EVENT, VIEW_PRESS)
        self.call('the VIEW press', POST, EVENT)
        self.audit('after the VIEW press')

    def report(self):
        walked = ', '.join(self.name(n) for n in self.calls[-8:])
        then = ''.join(f'; then {f}' for f in self.failures[1:4])
        stores = ', '.join(f'[{a:#x}] {o:#x}->{v:#x} at pc {pc:#x} ({w})' for w, a, n, v, o, pc, lr in self.fs_writes[:12])
        return (f'{self.failure}{then}; list 1: {[self.name(n) for n in self.members(1)]}; the last walk called: {walked}; '
                f'footswitch function stores: {stores or "none"}; {len(self.notified)} notifications, {len(self.queue)} queued, '
                f'{len(self.delivered)} delivered')


def written_then_view(m4emu, image, monkeypatch):
    monkeypatch.setattr(m4emu, 'STEPS', 20_000_000)
    u = Unit(m4emu, image)
    u.boot()
    assert u.failure is None, u.report()
    assert u.members(1) == [CHORD, FS_OBJ, HOME_NODE], u.report()
    node = u.m.read(FS_OBJ, NODE_BYTES)
    r0 = u.upload(u.write_blob())
    u.press_view()
    return u, r0, node


def test_globals_write_then_view_press_keeps_the_footswitch_handlers_node(m4emu, fixed, monkeypatch):
    """The 0x56 notifies every setting it re-applies; the queued notifications reach the handler, which leaves the node alone."""
    u, r0, node = written_then_view(m4emu, fixed, monkeypatch)
    assert u.failure is None, u.report()
    assert r0 == 0, f'the handler returned {r0:#x}'
    assert set(XL_DEFAULTS) <= set(u.delivered), u.report()
    assert u.m.read(FS_OBJ, NODE_BYTES) == node
    assert u.members(1) == [CHORD, FS_OBJ, HOME_NODE] and u.calls == [CHORD, FS_OBJ, HOME_NODE], u.report()


def test_without_the_fix_the_write_breaks_the_footswitch_handlers_node(m4emu, unfixed, monkeypatch):
    u, _, _ = written_then_view(m4emu, unfixed, monkeypatch)
    assert u.failure and 'a store past the footswitch functions' in u.failure, u.report()
    assert 'delivering the notification of setting 0x81' in u.failure, u.report()

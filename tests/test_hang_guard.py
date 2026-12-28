"""tools/features/hang_guard.py: the key queue's put (0x28db88fc), stock and built, run in unicorn with its queue full and with
room. Stock, a full queue ends at its bkpt; built, the put returns and the event is dropped."""
import functools
import os
import struct

import pytest
import unicorn

import features
import patch_amp as pa
import patch_menu as pm
from features import hang_guard as hg
from firmware import built_e0, menu_entry0, reader, stock_e0

pytestmark = pytest.mark.firmware

PUT, PUT_END = 0x28db88fc, 0x28db8a18         # the key queue's put, with its literals
LOCK, FREE, WRITE, UNLOCK, GIVE = 0x28e249a0, 0x28db9a58, 0x28db9b20, 0x28e24a30, 0x28e24960
QUEUE_LOCK, QUEUE, WAKE = 0x281f5d10, 0x281f3db0, 0x281f5d18    # WAKE: the semaphore the key task waits on
EVENT = 0x28600000


@functools.lru_cache(maxsize=None)
def built_image():
    return built_e0({})


def put(m4emu, e0, free, keep=None):
    """The put of Entry 0 e0 over a class-3 event with free bytes in the queue -> the emulator (keep, when given), its calls
    logged."""
    m = keep or m4emu.M4(b'', PUT)
    m.load(PUT, reader(e0)(PUT, PUT_END - PUT))
    m.stub(LOCK)
    m.stub(FREE, lambda m: m.reg('r0', free))
    m.stub(WRITE, lambda m: m.reg('r0', 8))
    m.stub(UNLOCK)
    m.stub(GIVE)
    m.write(EVENT, bytes([3, 0, 0, 0, 0, 0, 0, 0]))
    m.call(PUT, EVENT)
    return m


def test_every_build_has_it():
    assert features.name(hg) in [features.name(m) for m in features.load() if getattr(m, 'FLAG', None) is None]


def test_the_built_stop_is_a_nop():
    read = reader(built_image())
    assert read(hg.STOP, 2) == hg.NOP
    assert reader(stock_e0())(hg.STOP, len(hg.STOCK)) == hg.STOCK
    stock, at = reader(stock_e0())(PUT, PUT_END - PUT), hg.STOP - PUT
    assert read(PUT, PUT_END - PUT) == stock[:at] + hg.NOP + stock[at + 2:]     # the rest of the put is stock


def test_stock_stops_at_the_bkpt_when_the_queue_is_full(m4emu):
    m = m4emu.M4(b'', PUT)
    with pytest.raises(unicorn.UcError) as e:
        m = put(m4emu, stock_e0(), free=7, keep=m)
    assert e.value.errno == unicorn.UC_ERR_EXCEPTION and m.reg('pc') == hg.STOP
    assert [c[0] for c in m.calls(UNLOCK)] == [QUEUE_LOCK]      # the lock was let go first


def test_built_drops_the_event_and_returns_when_the_queue_is_full(m4emu):
    m = put(m4emu, built_image(), free=7)
    assert m.calls(WRITE) == []
    assert [c[0] for c in m.calls(UNLOCK)] == [QUEUE_LOCK]      # the lock is let go once, as stock
    assert m.calls(GIVE) == []                                  # the key task's semaphore is not given


@pytest.mark.parametrize('e0', ['stock', 'built'])
def test_with_room_both_queue_the_event_and_give_the_semaphore(m4emu, e0):
    m = put(m4emu, stock_e0() if e0 == 'stock' else built_image(), free=8)
    assert [c[:3] for c in m.calls(WRITE)] == [(QUEUE, EVENT, 8)]
    assert [c[0] for c in m.calls(GIVE)] == [WAKE]


def test_the_xl_put_has_the_stop_too():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    entries, enabled = pm.menu_entries(lambda index: pa.get_entry_swapped(archive, index), features.load(), {}, None,
                                       layout=pm.XL_MENU)
    assert 'hang_guard' in {features.name(m) for m in enabled}
    assert reader(pa.get_entry_swapped(archive, 0))(hg.XL.stop, len(hg.STOCK)) == hg.STOCK
    assert reader(entries[0])(hg.XL.stop, 2) == hg.NOP
    stock = reader(pa.get_entry_swapped(archive, 0))
    assert stock(hg.XL.stack_lit, 4) == struct.pack('<I', hg.XL.stack_base) and stock(hg.XL.stack_size, 4) == hg.STACK_MOV[0x1000]
    base = struct.unpack('<I', reader(entries[0])(hg.XL.stack_lit, 4))[0]
    assert base >= 0x28e46244 and base % 8 == 0 and reader(entries[0])(base, hg.STACK) == bytes(hg.STACK)
    assert reader(entries[0])(hg.XL.stack_size, 4) == hg.STACK_MOV[hg.STACK]
    assert restart_vectors(pa.get_entry_swapped(archive, 0), entries[0], hg.XL.bkpt) == 1 + 6 + 27


def test_a_put_that_is_not_stock_fails_the_build():
    e0 = bytearray(stock_e0())
    at = pa._e0_vaddr_to_foff(pa._parse_e0_segments(e0), hg.STOP, 2)
    e0[at:at + 2] = hg.NOP
    with pytest.raises(SystemExit, match="the key queue's stop is not"):
        menu_entry0(bytes(e0), [hg], {})


MAKE_REQ, MAKE_REQ_END = 0x28d969a8, 0x28d96a6c     # the request task's creation, with its literals
STOCK_END = 0x28e3fadc                              # the stock app's code ends; the code cave follows
SEM_INIT, LIST_INIT, TASK_CREATE, LOCK_SET = 0x28e249d8, 0x28e24a08, 0x28dada84, 0x28d99728


def make_request_task(m4emu, e0):
    """The request task's creation in Entry 0 e0, the task-create function failing (so it goes no further) -> its arguments
    (r0 0, r1 the priority, r2 the stack's base, r3 its size)."""
    m = m4emu.M4(reader(e0)(MAKE_REQ, MAKE_REQ_END - MAKE_REQ), MAKE_REQ)
    for fn in (SEM_INIT, LIST_INIT, LOCK_SET):
        m.stub(fn)
    m.stub(TASK_CREATE, lambda m: m.reg('r0', -1))
    m.call(MAKE_REQ)
    (args,) = m.calls(TASK_CREATE)
    return args


def test_stock_gives_the_request_task_4_kb(m4emu):
    assert make_request_task(m4emu, stock_e0()) == (0, 0x3c, hg.STOMP.stack_base, 0x1000)


def test_built_gives_the_request_task_the_stack_in_the_cave(m4emu):
    e0 = built_image()
    _, prio, base, size = make_request_task(m4emu, e0)
    assert (prio, size) == (0x3c, hg.STACK) and base % 8 == 0
    cave_end = max(d + n for _, _, n, d, _ in pa._parse_e0_segments(e0) if d >= 0x28000000)
    assert STOCK_END <= base and base + size <= cave_end
    assert reader(e0)(base, size) == bytes(size)


def test_a_request_task_stack_that_is_not_stock_fails_the_build():
    e0 = bytearray(stock_e0())
    at = pa._e0_vaddr_to_foff(pa._parse_e0_segments(e0), hg.STOMP.stack_lit, 4)
    e0[at:at + 4] = bytes(4)
    with pytest.raises(SystemExit, match="the request task's stack is not"):
        menu_entry0(bytes(e0), [hg], {})


DFU_STR = 0x1001ff00


def restart_vectors(stock, built, bkpt):
    """Checks that the built vector table points the HardFault vector and every stock bkpt vector at one restart, and leaves the
    rest stock -> how many it points there."""
    old, new = reader(stock)(hg.VECTORS, hg.VECTORS_END - hg.VECTORS), reader(built)(hg.VECTORS, hg.VECTORS_END - hg.VECTORS)
    old, new = struct.unpack(f'<{len(old) // 4}I', old), struct.unpack(f'<{len(new) // 4}I', new)
    restart = new[(hg.HARDFAULT - hg.VECTORS) // 4]
    assert restart & 1 and restart != hg.STOCK_HARDFAULT
    for va, o, n in zip(range(hg.VECTORS, hg.VECTORS_END, 4), old, new):
        assert n == (restart if va == hg.HARDFAULT or o == bkpt else o), f'{va:#x}'
    return new.count(restart)


def test_built_points_the_fault_vectors_at_the_restart():
    # HardFault; NMI, MemManage, BusFault, UsageFault, SVCall and DebugMonitor; 27 interrupts
    assert restart_vectors(stock_e0(), built_image(), hg.STOMP.bkpt) == 1 + 6 + 27


RECORD, MAGIC, EARLY = 0x10010000, 0x31524748, 6_000_000     # 60 s of the SysTick's count


def record(n, magic=MAGIC):
    return struct.pack('<3I', magic, n, ~(magic + n) & 0xffffffff)


def fault(m4emu, words, clock):
    """Hang Guard's restart, run in unicorn with words at RECORD and the SysTick's count at clock -> whether it restarted the
    unit, and the words it left at RECORD. When it does not restart, it stops as stock: in a b ., the DFU request kept."""
    e0 = built_image()
    restart = struct.unpack('<I', reader(e0)(hg.HARDFAULT, 4))[0] & ~1
    m = m4emu.M4(reader(e0)(restart, 0x100), restart)
    m.map(0x10010000, 0x10000)
    m.map(0x10081000, 0x1000)
    m.write(DFU_STR, b'BootIntoDfu!\0\0\0\0')
    m.write(RECORD, words)
    m.write(hg.CLOCK, struct.pack('<Q', clock))
    m.stub(hg.RESTART)
    m.reg('sp', m4emu.STACK_TOP)
    m.reg('lr', m4emu.RETURN | 1)
    m.uc.emu_start(restart | 1, m4emu.RETURN, count=1000)
    assert m.stray is None
    if m.calls(hg.RESTART):
        assert m.reg('pc') == m4emu.RETURN and m.read(DFU_STR, 16) == bytes(16)
    else:
        assert m.read(m.reg('pc'), 2) == bytes.fromhex('fee7') and m.read(DFU_STR, 12) == b'BootIntoDfu!'
    return bool(m.calls(hg.RESTART)), m.read(RECORD, 12)


def test_the_restart_clears_the_dfu_request_and_runs_the_stock_restart(m4emu):
    assert fault(m4emu, bytes(12), 2_100_000) == (True, record(1))


def test_the_third_early_fault_in_a_row_stops_and_the_next_power_cycle_starts_over(m4emu):
    words, seen = bytes(12), []
    for _ in range(4):
        restarted, words = fault(m4emu, words, EARLY - 1)
        seen.append((restarted, words))
    assert seen == [(True, record(1)), (True, record(2)), (False, record(0)), (True, record(1))]


@pytest.mark.parametrize('clock', [EARLY, 1 << 32])                  # 60 s; 11.9 h, when the low word has wrapped
def test_a_late_fault_ends_the_row(m4emu, clock):
    assert fault(m4emu, record(2), clock) == (True, record(0))


@pytest.mark.parametrize('words', [record(2, magic=MAGIC ^ 1), record(2)[:8] + bytes(4), record(3), record(0xffffffff),
                                   bytes.fromhex('a5') * 12], ids=['magic', 'check', 'three', 'huge', 'garbled'])
def test_a_record_that_does_not_agree_counts_as_none(m4emu, words):
    assert fault(m4emu, words, EARLY - 1) == (True, record(1))


def test_the_clock_is_the_systick_count():
    read = reader(stock_e0())
    assert read(hg.SYSTICK, 4) == struct.pack('<I', hg.SYSTICK_HANDLER)
    assert read(hg.CLOCK_LIT, 4) == struct.pack('<I', hg.CLOCK)


def test_a_hardfault_vector_that_is_not_stock_fails_the_build():
    e0 = bytearray(stock_e0())
    at = pa._e0_vaddr_to_foff(pa._parse_e0_segments(e0), hg.HARDFAULT, 4)
    e0[at:at + 4] = struct.pack('<I', 0x10000635)
    with pytest.raises(SystemExit, match='the HardFault vector is not'):
        menu_entry0(bytes(e0), [hg], {})

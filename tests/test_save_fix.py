"""The stock save's snapshot capture can store an unread controller value, and the serializer then drops it (issue: a preset saved
from HX Edit comes back one byte short and unreadable). Stock code run in unicorn (tests/m4emu.py).

Before every save (HX Edit's Save and Save As, editor commands 0x45..0x47, handler 0x28e1bdb5; the unit's own save 0x28dcbc30),
0x28de3924(manager) copies the live value of each of the current snapshot's controllers into its record: for a controller on a
block parameter (kind 0) it calls 0x28e0477c(model, block, param, &out) at 0x28de3b3c, with out the 5 bytes {type, u32} at sp+0x18,
and stores them at the record's +0x35 (0x28de3a10, 0x28de3a14) whatever that call returned. Nothing in 0x28de3924 writes sp+0x18,
and 0x28e0477c has returns that leave out alone (0x28e07328 failing returns 0; a model not in state 2 returns -0x2c). The record
then holds what the stack held. The value writer 0x28de90f0 writes types 0, 1, 2, 3, 4, 7, 8 and 9 and returns -1 with nothing
written for any other; the snapshot writer (0x28de3c9c, its 0x93 triple: renamed bool, index, value) does not look, so the array
says three items and holds two, and every byte after it moves by one."""
import functools
import struct

import pytest

import patch_amp as pa
from features import save_fix as sf
from firmware import branch_target, built, built_e0, reader, stock_e0

# Stock HX Stomp 3.80 M4 app (disassembly of the stock file)
CAPTURE, CAPTURE_END = 0x28de3924, 0x28de3c08   # 0x28de3924(manager): the save's snapshot capture
WRITE_VALUE, WRITE_VALUE_END = 0x28de90f0, 0x28de9234   # (stream, &{u8 type, pad, u32 value}): the MessagePack value writer
UNPACK, UNPACK_END = 0x28e0bc1c, 0x28e0bc60     # (&record value, &out): the 5 bytes to the writer's 8
CONVERT, CONVERT_END = 0x28e0f9d4, 0x28e0f9d8   # (&setting value, &out): a b.w to 0x28e0bbe0, which follows
CONVERT_BODY, CONVERT_BODY_END = 0x28e0bbe0, 0x28e0bc1c
CONSTANT_BYTES = (0x28de9224, 0x28de9228, 0x28de922c)   # the writer's literals: pointers to its nil, true and false bytes
MEMCPY = 0x28e24c78                             # (dst, src, n), the writer's copy of a big-endian value
STUBS = {                                       # the capture's other callees, each a bx lr here
    0x28e24c00: 'lock', 0x28e24bb0: 'unlock', 0x28d92a98: 'engine', 0x28e04514: 'store item', 0x28e04044: 'store item 10',
    0x28d9608c: 'controllers owner',
}
CONTROLLER_TABLE_GET = 0x28dde404               # () -> the controller table, 0x48 bytes an entry
NOT_IN_SETTINGS = 0x28d9685c                    # () -> nonzero: skips the capture's settings branch
MGR, TABLE, STREAM, WRITE = 0x28a00000, 0x28a10000, 0x28a20000, 0x28a30000
CURRENT, CONTROLLERS, SWITCHES = 0x743, 0x741, 0x742    # manager bytes: current snapshot, controller and footswitch counts
REC_INDEX, REC_VALUE = 0x34, 0x35               # record of controller i (snapshot 0): manager + 7 * i + these
KIND, SETTING_ID = 0x28, 0x30                   # controller entry: 0 a block parameter, 1 a setting (its ID)
GARBAGE = 0xee                                  # what the stack holds where the reads' results are
FAILED = -3 & 0xffffffff


@functools.lru_cache(maxsize=None)
def built_image():
    return built_e0({})


def capture(m4emu, e0, kind, read_fn):
    """The capture of Entry 0 e0 over one controller of kind (0 a block parameter, 1 a setting), with read_fn(m) as its read
    (0x28e0477c or 0x28e1f844); the stack below the caller filled with GARBAGE. -> the 5 bytes stored in the record."""
    read = reader(e0)
    m = m4emu.M4(read(CAPTURE, CAPTURE_END - CAPTURE), CAPTURE)
    if e0 is not stock_e0():                    # the module and the chain stubs, where the build put them
        stock_end = pa._parse_e0_segments(stock_e0())[6]
        _, _, slen, dst, _ = pa._parse_e0_segments(e0)[6]
        cave = stock_end[3] + stock_end[2]
        m.load(cave, read(cave, dst + slen - cave))
    for fn in STUBS:
        m.stub(fn)
    m.stub(NOT_IN_SETTINGS, lambda m: m.reg('r0', 1))
    m.stub(CONTROLLER_TABLE_GET, lambda m: m.reg('r0', TABLE))
    m.stub(sf.READ_VALUE if kind == 0 else sf.READ_SETTING, read_fn)
    m.load(CONVERT, read(CONVERT, CONVERT_END - CONVERT))
    m.load(CONVERT_BODY, read(CONVERT_BODY, CONVERT_BODY_END - CONVERT_BODY))
    m.write(MGR, bytes(0x800))
    m.write(MGR + CURRENT, b'\0')
    m.write(MGR + CONTROLLERS, b'\1')
    m.write(MGR + SWITCHES, b'\0')
    m.write(MGR + REC_INDEX, b'\0')
    m.write(MGR + REC_VALUE, b'\xc0' * 5)
    m.write(TABLE, bytes(0x48))
    m.write(TABLE + KIND, bytes([kind]))
    m.write(TABLE + SETTING_ID, struct.pack('<H', 0x17e))
    m.write(m4emu.STACK_TOP - 0x400, bytes([GARBAGE]) * 0x400)
    m.call(CAPTURE, MGR)
    assert m.calls(sf.READ_VALUE if kind == 0 else sf.READ_SETTING), 'the capture read the controller'
    return m.read(MGR + REC_VALUE, 5)


def value_fails(m):
    """0x28e0477c when 0x28e07328 cannot resolve the parameter: returns 0, writes nothing."""
    m.reg('r0', 0)


def setting_fails(m):
    """0x28e1f844 for an ID above 0x17d: returns -3, writes nothing."""
    m.reg('r0', FAILED)


def value_ok(m):
    m.write(m.reg('r3'), b'\x03' + struct.pack('<f', 0.5))
    m.reg('r0', 0)


def setting_ok(m):
    m.write(m.reg('r1'), b'\x03\0\0\0' + struct.pack('<f', 0.5))
    m.reg('r0', 0)


def written(m4emu, value5):
    """The bytes the stock writer puts out for a record's 5-byte value, through the stock unpack."""
    read = reader(stock_e0())
    m = m4emu.M4(read(WRITE_VALUE, WRITE_VALUE_END - WRITE_VALUE), WRITE_VALUE)
    m.load(UNPACK, read(UNPACK, UNPACK_END - UNPACK))
    for lit in CONSTANT_BYTES:                  # nil, true, false: one byte each, elsewhere in the image
        at = struct.unpack('<I', read(lit, 4))[0]
        m.write(at, read(at, 1))
    out = bytearray()
    m.stub(WRITE, lambda m: out.extend(m.read(m.reg('r1'), m.reg('r2'))))
    m.stub(MEMCPY, lambda m: m.write(m.reg('r0'), m.read(m.reg('r1'), m.reg('r2'))))
    m.write(STREAM, struct.pack('<II', 0, WRITE | 1))
    m.write(MGR, value5)
    m.call(UNPACK, MGR, MGR + 0x10)
    status = m.call(WRITE_VALUE, STREAM, MGR + 0x10)
    return bytes(out), status


@pytest.mark.firmware
@pytest.mark.parametrize('kind, fails', [(0, value_fails), (1, setting_fails)])
def test_stock_capture_stores_the_stack_when_the_read_fails(m4emu, kind, fails):
    """The read writes nothing: the record gets the stack's bytes (a setting's: its type, the value zeroed by the conversion)."""
    expected = bytes([GARBAGE]) * 5 if kind == 0 else bytes([GARBAGE]) + bytes(4)
    assert capture(m4emu, stock_e0(), kind, fails) == expected


@pytest.mark.firmware
@pytest.mark.parametrize('kind, fails', [(0, value_fails), (1, setting_fails)])
def test_with_the_fix_a_failed_read_stores_nil(m4emu, kind, fails):
    assert capture(m4emu, built_image(), kind, fails) == bytes(5)


@pytest.mark.firmware
@pytest.mark.parametrize('kind, ok', [(0, value_ok), (1, setting_ok)])
@pytest.mark.parametrize('image', ['stock', 'built'])
def test_a_read_value_is_stored_with_and_without_the_fix(m4emu, kind, ok, image):
    e0 = stock_e0() if image == 'stock' else built_image()
    assert capture(m4emu, e0, kind, ok) == b'\x03' + struct.pack('<f', 0.5)


@pytest.mark.firmware
def test_the_fix_is_in_every_build_and_only_adds_handlers():
    read, on = built({})
    assert 'save_fix' in on
    stock = reader(stock_e0())
    for site, fn in ((sf.VALUE_CALL, sf.READ_VALUE), (sf.SETTING_CALL, sf.READ_SETTING)):
        assert branch_target(site, stock(site, 4)) == fn, f'stock calls {fn:#x} at {site:#x}'
        assert branch_target(site, read(site, 4)) != fn, f'the build hooks {site:#x}'


@pytest.mark.firmware
@pytest.mark.parametrize('value5, expected', [
    (b'\0\0\0\0\0', b'\xc0'),                                   # nil, as the unit's own save left it
    (b'\x03' + struct.pack('<f', 0.5), b'\xca' + struct.pack('>f', 0.5)),
])
def test_stock_writer_writes_known_types(m4emu, value5, expected):
    assert written(m4emu, value5)[0] == expected


@pytest.mark.firmware
def test_stock_writer_drops_an_unknown_type(m4emu):
    """The stack's byte as a type: nothing written, -1 returned, which the snapshot writer ignores."""
    out, status = written(m4emu, bytes([GARBAGE]) * 5)
    assert out == b'' and status == 0xffffffff

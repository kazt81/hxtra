"""MIDI CC 49..53, which the stock firmware takes as presses of FS1..FS5 (stand-ins), sent through its own code in unicorn.

The MIDI task's producer 0x28d9b22e puts (key code, value) in a 32-entry ring. The UI's work item 0x28d9ae88 takes it, sets the
stand-in byte 0x28128a80 + 0x6d, posts the key events through 0x28db90ec and clears the byte. A latching switch posts PRESS,
RELEASE and CLICK back to back whatever the value; a momentary one posts PRESS on 127 and RELEASE and CLICK on 0."""

RING, RING_WRITE = 0x281ccab0, 0x281ccaf1
WORK_ITEM = 0x28d9ae88
STAND_IN = 0x28128a80 + 0x6d
CODES = {cc: cc - 37 for cc in range(49, 54)}          # FS1..FS5's key codes 12..16


def queue(m, cc, value):
    """MIDI CC cc (49..53) with value in the ring, as the producer leaves it for the work item."""
    w = m.read(RING_WRITE, 1)[0]
    m.write(RING + 2 * w, bytes([CODES[cc], value]))
    m.u8(RING_WRITE, (w + 1) & 0x1f)


def send(unit, cc, value):
    """queue, then the work item through unit.call (test_fs_xl_ids's Unit: the post's chain and the listeners run as on the unit)."""
    queue(unit.m, cc, value)
    return unit.call(f'MIDI CC {cc} {value}', WORK_ITEM)

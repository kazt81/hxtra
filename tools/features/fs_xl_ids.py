"""HX Edit's Global Settings write no longer freezes the HX Stomp at the next key press. In every HX Stomp build, no setting.

The write (editor command 0x56) re-applies every main setting through the setter 0x28e1f8f4 with how 5, which skips its
old/new compare, so every ID notifies, changed or not. The footswitch functions' object 0x28128a70 gets each notification in its
settings handler 0x28dd51cc, which takes IDs 0x61..0x83 through the table at 0x28dd5200. Its last three, 0x81..0x83, are the
HX Stomp XL's TAP, FS7 and FS8 Function: they store into function slots 7..9 (0x28128a74 + 2k), and the HX Stomp's object has
slots 0..5. Slots 7..9 are the footswitch handler's class-1 listener node at 0x28128a80, so the write breaks its next and prev,
and the next key event's walk of list 1 faults. With the defaults (129 False, 130 8, 131 9) the node gets 0x01, 0x0b and 0x0c at
+2, +4 and +6, and ID 0x83's set also turns on the byte 0x28128a6c. The three table entries go to the handler's return for IDs it
does not take, as the 29 between them do: the HX Stomp has none of the three switches. tests/test_fs_xl_ids.py runs the stock
handler and the write."""
import struct

STOMP_ONLY = True                   # left out of HX Stomp XL builds: TAP, FS7 and FS8 are real switches there

# Stock HX Stomp 3.80 (disassembly of the stock file)
DISPATCH = 0x28dd51f0               # the handler's table index: ldrb r3, [r4, #8]; subs r3, #0x61; cmp r3, #0x22
DISPATCH_STOCK = bytes.fromhex('237a613b222b')
TABLE, FIRST_ID = 0x28dd5200, 0x61
NOT_MINE = 0x28dd51e5               # movs r0, #0 and the return, for an ID the handler does not take
NOT_MINE_STOCK = bytes.fromhex('002003b030bd')
UNUSED_ID = 0x64                    # one of the 29 IDs whose entry is NOT_MINE in the stock table
XL_IDS = {0x81: 0x28dd52b9, 0x82: 0x28dd52a3, 0x83: 0x28dd528d}  # TAP, FS7 and FS8 Function: their stock entries


def entry(pid):
    return TABLE + 4 * (pid - FIRST_ID)


def apply(p):
    p.expect(DISPATCH, DISPATCH_STOCK, "the footswitch functions' settings dispatch")
    p.expect(NOT_MINE & ~1, NOT_MINE_STOCK, "the footswitch functions' settings handler's return")
    p.expect(entry(UNUSED_ID), struct.pack('<I', NOT_MINE), f'the settings handler entry of ID {UNUSED_ID:#x}')
    for pid, stock in XL_IDS.items():
        p.expect(entry(pid), struct.pack('<I', stock), f'the settings handler entry of ID {pid:#x}')
        p.put(entry(pid), struct.pack('<I', NOT_MINE), f'ID {pid:#x} to the settings handler return')

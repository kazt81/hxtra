# HX Stomp XL footswitch IDs

Always built on the HX Stomp, no setting; left out of HX Stomp XL builds. `tools/features/fs_xl_ids.py`, `tests/test_fs_xl_ids.py`.

## The fault [seen on the unit during a 0x56, 2026-12; tests/test_fs_xl_ids.py]

- **Every re-applied setting notifies.** HX Edit's Global Settings write (editor command `0x56`, handler `0x28dea09c`) re-applies main IDs 0..`0x1f`, `0x39..0x88` (not 105..116), `0x96..0xa4` and `0xbe..0xcb` through the setter `0x28e1f8f4` with how 5, which skips the old/new compare, so each ID notifies, changed or not.
- **The notification is queued.** The notify `0x28e04ea8` builds a `0x58`-byte message (`0x28e05574`: `[M]` at +0, type `0x1909` at +4, the ID at +8, `{type, value}` at +`0xa`) and calls the model's callback at `M + 0x3b64`. Boot main installs 15 callbacks at `M + 0x3b40` (`0x28d96fa0` → `0x28e02480` → `0x28e04f2c`); the tenth, `0x28d93d75`, posts a copy as kind 2 into the editor service's queue (`0x28e1e704`). The handlers run after the write, on the editor service's task.
- **The listener.** Boot main hands the queue's items to `0x28d95488` (`0x28d96a38`). For kind 2 it switches on the message's ID: every ID above `0x60` but `0x86` takes the path that calls the footswitch functions' handler, `[0x28128a70](0x28128a70, message)` at `0x28d955ac..0x28d955b4`.
- **The handler** `0x28dd51cc` takes type `0x1909` and IDs `0x61..0x83` through the 35 words at `0x28dd5200`: `0x61..0x63` are FS3..FS5 Function (slots 2..4), `0x64..0x80` go to its return `0x28dd51e5`, and `0x81..0x83` are the HX Stomp XL's TAP, FS7 and FS8 Function. `0x81` stores straight into slot 7 (`strb [r5, #0x12]`); `0x82` and `0x83` set slots 8 and 9 through `0x28dd511c`, which has no bound on k.
- **On the HX Stomp** the object has slots 0..5 (`0x28128a74..0x28128a7f`), and slots 7..9 are bytes +2, +4 and +6 of the footswitch handler's class-1 listener node at `0x28128a80`: its next and prev. With the defaults (129 False, 130 8, 131 9) they become `0x01`, `0x0b` and `0x0c`, and `0x83`'s set of `0xc` also sets `0x28128a6c`. The next key event's walk of list 1 follows next = `0x2801a080` and faults: the HX Stomp freezes at the first key after a Global Settings write from HX Edit.
- It is stock 3.80 code. HXtra's virtual settings and FS6..FS10 Function never reach the handler: the re-apply stops at `0xcb`, and they have IDs of their own.

## The fix

The table words of `0x81`, `0x82` and `0x83` (`0x28dd5280`, `0x28dd5284`, `0x28dd5288`) point at the handler's return `0x28dd51e5`, as the 29 unused IDs' do. A bound on k in `0x28dd511c` would not do: `0x81`'s store doesn't go through it. The build expects the three stock words, the dispatch at `0x28dd51f0`, the return's code and an unused ID's entry, and stops if any differs. HX Stomp XL builds leave it out (`STOMP_ONLY`): the three switches are real there.

The tests run the stock and the built handler with each value of the three IDs, check the route above in the stock code, and run the `0x56` in unicorn with the real notify, its queued messages handed to the handler, the listener lists audited and a VIEW press, with and without the fix.

# Editor extras (`HX_EDITOR_EXTRAS=1`, `tools/features/editor_extras.py`, `src/m4/editor_extras.s`) [verified offline: `tests/test_editor_extras.py`; not run on a unit; HX Stomp only; not on the setup page]

What a USB editor that speaks HX Edit's editor protocol needs to set HXtra's settings, which the stock editor service does not give. How the editor service calls a command: [m4/usb-editor.md](../m4/usb-editor.md). Virtual settings: [m4/settings.md](../m4/settings.md). Status tags as in [conventions.md](../conventions.md).

## Set Global Setting (`0x19`) writes virtual settings

- **Stock** [verified offline, disassembly]: the stub at `0x28e1d7dc` registers `0x19` with `first` `0x28e17c98` and `then` `0x28e1b310`, their literals at `0x28e1d7fc` and `0x28e1d7f8`. `first` wants the parameter `{0x76: ID, 0x77: value}` (a map of two, either order), accepts any ID under `0x17e` (`0x28e20274`), and leaves the ID at request `+0x10` and the value as `{u8 type, u32 value}` at `+0x14` (`0x28de8ff4`: a MessagePack int is type 2 with its low 32 bits, a float 3, a bool 1, nil 0). `then` calls the stock setter `0x28e1f8f4(context, ID, &value, 5)` at `0x28e1b32e`, then replies status 0 and nil (`0x28e15b30`), or the error reply `0x28e15c54(stream, seq, error)` when the setter refused. The setter's store write refuses a virtual ID with -3 and a container (105..116) with -21.
- **Get Global Setting (`0x18`)** needs nothing: its `then` `0x28e1c92c` reads through `GET_VALUE` (the call at `0x28e1c938`), which the settings engine owns, so it serves virtual IDs already.
- **With this feature**, in a build that has a virtual setting: the literal at `0x28e1d7f8` points at `ee_set`. An ID outside `0xcc..0xff` goes to the stock `then`, as before. A virtual ID:
  1. the value must be a MessagePack **int** (type 2), else **-22**;
  2. the engine's limits getter (`0x28e20280`, `virt_limits`) gives the setting's min and max: **-3** for an ID no setting of this build has; a value outside min..max (signed) is refused with **-22**, where `virt_set` alone would clamp it;
  3. the value the setting already has (the limits record's value, what `0x18` returns: the default on a unit no build wrote yet) is answered at once as a success: no store, so the Globals file stays saved, no hook and no repaint request;
  4. `virt_set(ID, value)` stores the field as a knob turn does (under the store's mutex, the unsaved flag set so the save worker writes the Globals file) and refuses a removed choice's number with **-22**;
  5. the repaint request `0x28db8508(1, 1)` (lists B and A: a setting may show in either), then the reply `{0x66: seq, 0x67: 0, 0x68: nil}`, the stock one.
  An error goes out through the stock error reply: `{0x66: seq, 0x67: 255, 0x68: {0x6f: error}}` (`tools/hx_ctl.py` raises `HxError`). Nothing is stored on an error.
- **One setting a command.** An editor that sets several sends several, and each is checked on its own.
- **Values are stored numbers**, as `0x18` returns them: a setting with a removed choice keeps the numbers of the choices after it. A `from_default` setting (Hold Time) is written and read as its value, not as the field's bits.
- A build with no virtual setting has no engine: `0x19` stays stock, and the reply's flag 4 is clear.

## Settings whose feature acts on a change [verified offline]

A knob turn repaints the slot (`0x28dceb30(view, ID)`) and a knob press the page (`0x28dce854(view)`); some features hang on those two to act on a change. A write over USB goes through neither, so `editor_extras.hooks` names each one's function, which `ee_set` calls before and after a virtual ID's store, and after a stock ID's write:

| setting (virtual ID, stock ID) | function | what it does on a write |
|---|---|---|
| Volume Controls (`0xf4`, `0x9c`) | `vo_sync` | the stock setting follows, and the knob's level or unity is sent ([volume-off.md](volume-off.md)) |
| Tap LED Color (`0xdf`, 26) | `tap_sync_page` | the stock Tap Tempo LED follows (Off or On) |
| Phones Monitor (`0xeb`, `0x9e`) | `phones_block_page` | the stock Phones Monitor follows, and the mode goes to the DSP ([phones-block.md](phones-block.md)) |
| Path A Out monitoring, USB In 3/4 Trim (`0xe0`, `0xf6`) | `um_page` | path A's destination or the code word goes to the DSP again when it differs from what went ([usb-monitor.md](usb-monitor.md)) |
| Auto-Gain (`0xfb`) | `ag_page` | the code word goes to the DSP when the setting differs from what went ([distortion-mix.md](distortion-mix.md)) |

The run before the store is what the syncs with a stock setting need: without it, on a unit that has not painted Global Settings yet, the stock value would win and put the setting back. The other settings are read where they are used (a footswitch event, a paint, a frame), so the repaint request is enough [verified offline: each feature's code read]. Label Color's own repaint of the Global Settings page is not run.

## Open, to check on a unit

- **Global Settings open on the setting's page**: whether the repaint request reaches that view is not known [hypothesis: it does not, and the slot shows the old value until the page is painted again].
- **Two tasks**: `ee_set` runs in the editor's task, as the stock `then` does, so the functions above run there as well as on the UI task. Volume Off's holds a mutex of its own in a build with this feature ([volume-off.md](volume-off.md), One task at a time). The others take none: a write that lands while the UI task runs the same function (Global Settings or Home being painted) could interleave with it [hypothesis].
- **Stack**: the dispatcher `0x28e16354` is the handler of a service (table `0x28001f60`), called by `0x28d9947c` on a stream task `0x28d9964c`. Three of the four places that make such a task give it 6,144 bytes (`0x28d975fe`, `0x28d98936`, `0x28d98a88`); the fourth gives 2,048 (`0x28e13f7e`), for another service [hypothesis: the editor's is not that one]. A write of `0x9c` or `0xf4` takes about 950 bytes [verified offline: disassembly, static call graph; calls through pointers not counted]. The DSP sends of the other functions were not measured.

## The status command (`0x36`)

One more editor command, `0x36` (its line in `tools/usb_commands.py`; free in stock 3.80, which answers an unregistered command with -45, `mvn r2, #0x2c` at `0x28e16534`). No parameter. `ee_register`, chained after the boot's call of the editor's command registrations (`0x28d96adc`), registers it as `{ee_status, 0x28e19205, 0}`. An editor sends it once on connecting: a reply means the build has this feature, -45 that it has not.

The reply's result is a MessagePack map:

| key | type | value |
|---|---|---|
| 0 | positive fixint | the version of this reply, 1 (`VERSION`); a key that changes its meaning, or a new key, raises it |
| 1 | positive fixint | flags: 4 `0x19` writes virtual settings. The other bits are 0 |

A host reads the keys it knows by number and passes over the rest.

## Tests

`tests/test_editor_extras.py`, in unicorn. The module alone against stubs: the registration, the reply's bytes, a stock ID's tail call, a virtual ID's checks, store, repaint request and reply, the value it already has answered with no store, each refusal, the hooks' order. In a build with every feature that has a setting (the stock file needed): the stock registration and the calls it rests on, the literal and the chain, a write of every value of every setting changing its container's field and reading back through `GET_VALUE`, the other fields of the container kept, a removed choice, values out of range and non-ints refused, a virtual ID with no setting, stock IDs handed on, and the functions above acting on a write.

Not run in unicorn: the stock `first` (its MessagePack reader allocates from the heap), so the request the tests hand `ee_set` is laid out from the disassembly; the editor's dispatch; the stock sender and error reply (stubs).

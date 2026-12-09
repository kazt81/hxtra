#!/usr/bin/env python3
"""hx_select.py - choose one HX Stomp when several are connected.

The tools that talk to the unit take the same selection:

    --serial SERIAL    its USB serial number (leading and trailing spaces are ignored on both sides)
    --usb-path PATH    its USB port path in dfu-util's -p form, BUS-PORT[.PORT...], e.g. 2-1.2.4
    --midi-port NAME   the MIDI ports whose names start with NAME (the tools that send MIDI)

HX_STOMP_SERIAL, HX_STOMP_USB_PATH and HX_STOMP_MIDI_PORT stand in for options not given, so a
tool passes its selection on to the tools it starts. Given a serial and a path, the unit must
match both. Given neither, the one HX Stomp on USB is used, and several are an error.

In update mode (1fc9:000c, serial "ABCD" on every unit) and in the RAM loader (1209:0001, no
serial) a unit can only be told by its USB path: the tools follow the path the unit had while it
ran, or the one given with --usb-path.

    python3 tools/hx_select.py usb-path [--serial S]    the USB path of the running unit selected
"""
import argparse
import os
import re
import sys

SERIAL_ENV, PATH_ENV, MIDI_ENV = "HX_STOMP_SERIAL", "HX_STOMP_USB_PATH", "HX_STOMP_MIDI_PORT"
LINE6_VID, HX_PIDS = 0x0E41, (0x4246, 0x4253)                   # a running HX Stomp, HX Stomp XL
DFU_VID, DFU_PID = 0x1FC9, 0x000C                               # the boot ROM's DFU loader (update mode)
LOADER_VID, LOADER_PID = 0x1209, 0x0001                         # tools/ramboot's RAM loader
PICK_HINT = "pick one with --serial or --usb-path"


class SelectError(Exception):
    pass


class NoMatch(SelectError):
    """A selection that matches no device."""


def parse_path(text):
    """'2-1.2.4' -> (2, (1, 2, 4))."""
    m = re.fullmatch(r"(\d+)-(\d+(?:\.\d+)*)", text.strip())
    if not m:
        raise SelectError(f"USB path {text!r} is not in dfu-util's form BUS-PORT[.PORT...], e.g. 2-1.2.4")
    return int(m.group(1)), tuple(int(p) for p in m.group(2).split("."))


def format_path(bus, ports):
    return f"{bus}-" + ".".join(str(p) for p in ports)


def device_path(dev):
    """A pyusb device's USB path in dfu-util's form; None when the USB back end does not report it."""
    bus, ports = getattr(dev, "bus", None), getattr(dev, "port_numbers", None)
    return format_path(bus, ports) if bus is not None and ports else None


def device_serial(dev):
    """A pyusb device's serial number without surrounding spaces; None when it has none or it cannot be read."""
    try:
        s = dev.serial_number
    except PermissionError:
        raise
    except Exception:
        return None
    return s.strip() if isinstance(s, str) else None


def _given(value, name, environ, strip=True):
    if value is None:
        value = (os.environ if environ is None else environ).get(name)
    if not (value or "").strip():
        return None
    return value.strip() if strip else value


class Selection:
    """The unit a tool was told to use: serial (stripped) and path (normalized), each None when not given.
    An option left None falls back to its environment variable; an empty string means not given."""

    def __init__(self, serial=None, usb_path=None, environ=None):
        self.serial = _given(serial, SERIAL_ENV, environ)
        path = _given(usb_path, PATH_ENV, environ)
        self.path = format_path(*parse_path(path)) if path else None

    @classmethod
    def from_args(cls, args, environ=None):
        return cls(getattr(args, "serial", None), getattr(args, "usb_path", None), environ)

    def __bool__(self):
        return bool(self.serial or self.path)

    def __str__(self):
        parts = ([f"serial {self.serial}"] if self.serial else []) + ([f"USB path {self.path}"] if self.path else [])
        return " and ".join(parts) or "no selection"


def add_arguments(ap, midi=False):
    """--serial and --usb-path (and --midi-port) on an argparse parser; read them with Selection.from_args."""
    ap.add_argument("--serial", help=f"the unit with this USB serial number (default ${SERIAL_ENV})")
    ap.add_argument("--usb-path", help=f"the unit at this USB path, dfu-util's -p form such as 2-1.2.4 "
                                       f"(default ${PATH_ENV})")
    if midi:
        ap.add_argument("--midi-port", help=f"the MIDI port whose name starts with this (default ${MIDI_ENV}; "
                                            f"else the one port named like HX Stomp)")


def export(args, environ=None):
    """Put the options given on the command line into the environment, for the tools this one starts."""
    environ = os.environ if environ is None else environ
    for attr, name in (("serial", SERIAL_ENV), ("usb_path", PATH_ENV), ("midi_port", MIDI_ENV)):
        value = getattr(args, attr, None)
        if value is not None:
            environ[name] = value
    return environ


def find_all(core, vid, pids):
    """The devices pyusb's usb.core (core) finds with this vendor ID and one of these product IDs."""
    return [d for d in core.find(find_all=True, idVendor=vid) if d.idProduct in pids]


def running_units(core, pids=HX_PIDS):
    return find_all(core, LINE6_VID, pids)


def describe(dev, serial=None):
    where = device_path(dev) or "an unknown USB path"
    return f"{dev.idVendor:04x}:{dev.idProduct:04x} at {where}" + (f", serial {serial}" if serial else "")


def pick(devs, sel, what="Line 6 device"):
    """The one device of devs the selection names; with no selection the only one (None if there is none).
    SelectError when the selection matches several, or when nothing is selected and there are several;
    NoMatch when the selection matches none. Serials are read only from devices at the selected path."""
    devs = list(devs)
    if not sel:
        if len(devs) > 1:
            raise SelectError(f"several {what}s ({', '.join(describe(d) for d in devs)}); {PICK_HINT}")
        return devs[0] if devs else None
    found = [d for d in devs if sel.path is None or device_path(d) == sel.path]
    serials = {}
    if sel.serial is not None:
        serials = {id(d): device_serial(d) for d in found}
        found = [d for d in found if serials[id(d)] == sel.serial]
    if len(found) == 1:
        return found[0]
    listing = ", ".join(describe(d, serials.get(id(d))) for d in devs) or "none"
    if not found:
        raise NoMatch(f"no {what} with {sel} on USB (on USB: {listing})")
    raise SelectError(f"several {what}s with {sel} ({listing}); pick one with --usb-path")


def at_path(devs, path, what):
    """The device of devs at path; with path None the only one. None when there is none there;
    SelectError when path is None and there are several."""
    devs = list(devs)
    if path is None:
        if len(devs) > 1:
            raise SelectError(f"several {what}s ({', '.join(describe(d) for d in devs)}); pick one with --usb-path")
        return devs[0] if devs else None
    return next((d for d in devs if device_path(d) == path), None)


def updating(core):
    """The update-mode (1fc9:000c) and RAM-loader (1209:0001) devices: units that give no serial to be selected by."""
    return find_all(core, DFU_VID, (DFU_PID,)) + find_all(core, LOADER_VID, (LOADER_PID,))


def check_alone(core, units, sel):
    """With nothing selected, SelectError when a running unit of units shares the USB with a unit in its DFU or RAM
    loader: the caller may mean either, and only its USB path names the one updating."""
    if sel or not units:
        return
    pending = updating(core)
    if pending:
        raise SelectError(f"several Line 6 devices ({', '.join(describe(d) for d in list(units) + pending)}): one is "
                          f"in its DFU or RAM loader, where only its USB path names it; pick one with --usb-path")


def updating_elsewhere(core, path):
    """Descriptions of the update-mode (1fc9:000c) and RAM-loader (1209:0001) devices not at path."""
    return [describe(d) for d in updating(core) if device_path(d) != path]


def serialless_hint(devs, path=None):
    """What to tell a caller whose selection matched no running unit, about the update-mode and RAM-loader devices devs:
    the one at path is the unit selected; with no path, any of them may be, and only its path can name it."""
    if path:
        return "".join(f"; {describe(d)} is there: that unit is in its DFU or RAM loader" for d in devs
                       if device_path(d) == path)
    return "".join(f"; {describe(d)} has no serial (a unit in its DFU or RAM loader): if it is this one, select it "
                   f"with --usb-path or {PATH_ENV}" for d in devs)


def pick_midi_port(names, prefix=None, environ=None, what="MIDI port", default="HX Stomp"):
    """The one port of names to open: the one whose name starts with prefix (default $HX_STOMP_MIDI_PORT),
    else the one named like default (case ignored). SelectError when that is not exactly one port: two ports with the
    same name count as two, since opening the name opens the first of them."""
    names = list(names)
    prefix = _given(prefix, MIDI_ENV, environ, strip=False)
    if prefix:
        found = [n for n in names if n.startswith(prefix)]
        if len(found) == 1:
            return found[0]
        if not found:
            raise SelectError(f"no {what} whose name starts with {prefix!r} (have: {names})")
        raise SelectError(f"several {what}s start with {prefix!r} ({found}): give more of the name")
    found = [n for n in names if default.lower() in n.lower()]
    if not found:
        raise SelectError(f"no {what} named like {default!r} (have: {names})")
    if len(found) > 1:
        raise SelectError(f"several {what}s named like {default!r} ({found}): pick one with --midi-port")
    return found[0]


def midi_port_given(prefix=None, environ=None):
    return _given(prefix, MIDI_ENV, environ) is not None


def audio_device(sel, default="HX Stomp", core=None):
    """The device argument for tools/mac's audio tools: "serial:<serial>" of the unit selected (its serial read over
    USB when only a path was given) or, with nothing selected, of the one HX Stomp on USB. With nothing selected,
    default (the first audio device named like it) when pyusb cannot look or finds no HX Stomp or no serial;
    SelectError when it finds several, or one beside a unit in its DFU or RAM loader."""
    if sel.serial:
        return "serial:" + sel.serial
    if core is None:
        try:
            import usb.core as core
        except ImportError:
            if sel.path:
                raise SelectError(f"pyusb is not installed: it reads the USB serial of the HX Stomp at {sel.path}, "
                                  f"which the audio tools select by") from None
            return default
    if sel.path:
        dev = pick(running_units(core), Selection(usb_path=sel.path, environ={}), "HX Stomp")
        serial = _serial_let_go(dev)
        if not serial:
            raise SelectError(f"cannot read the USB serial of the HX Stomp at {sel.path}: the audio tools select by serial")
        return "serial:" + serial
    try:
        units = running_units(core)
        dev = pick(units, sel, "HX Stomp")
        check_alone(core, units, sel)
    except getattr(core, "NoBackendError", ()):
        return default
    serial = _serial_let_go(dev) if dev is not None else None
    return "serial:" + serial if serial else default


def _serial_let_go(dev):
    """device_serial(dev), the device closed again afterwards: the tools that use the unit are other processes."""
    try:
        return device_serial(dev)
    finally:
        import usb.util
        usb.util.dispose_resources(dev)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Print the USB path of the running HX Stomp the selection names.")
    ap.add_argument("what", choices=["usb-path"])
    add_arguments(ap)
    args = ap.parse_args(argv)
    try:
        import usb.core
    except ImportError:
        sys.exit("hx_select: pyusb is not installed (pip install pyusb; libusb must be present)")
    try:
        sel = Selection.from_args(args)
        dev = pick(running_units(usb.core), sel)
    except NoMatch as e:
        sys.exit(f"hx_select: {e}{serialless_hint(updating(usb.core), sel.path)}")
    except SelectError as e:
        sys.exit(f"hx_select: {e}")
    if dev is None:
        sys.exit(f"hx_select: no HX Stomp on USB (0e41:4246 or 0e41:4253){serialless_hint(updating(usb.core))}")
    path = device_path(dev)
    if path is None:
        sys.exit("hx_select: this USB back end does not report port paths")
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())

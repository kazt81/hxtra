"""hx_unit.py - the HX Stomp a measuring run works on: its USB serial, MIDI port and audio device together.

    import hx_unit
    unit = hx_unit.pick()                      # the one HX Stomp on USB, or stops
    subprocess.Popen([SOAK_MAC, unit.audio, ...], env=unit.env)
    port = mido.open_output(unit.midi_port())

The unit must be the only HX Stomp on USB: tools/hx_ctl.py talks to the first one it finds. The MIDI port follows
HX_STOMP_MIDI_PORT (the start of its name) or, without it, is the only port named like "HX Stomp". The audio device is
serial:<serial>, which build/soak_mac takes (the device whose Core Audio UID carries that serial).
"""

import json
import os
import subprocess
from dataclasses import dataclass

VID_LINE6 = 0x0E41
PIDS = {0x4246, 0x4253}  # HX Stomp, HX Stomp XL (Line 6's updater in RAM also comes up as 0x4253)
MIDI_ENV = "HX_STOMP_MIDI_PORT"


@dataclass(frozen=True)
class Unit:
    serial: str
    midi_prefix: str
    environ: dict

    @property
    def audio(self):
        return f"serial:{self.serial}"

    @property
    def env(self):
        """The environment for the tools started from the run, so they pick the same MIDI port."""
        env = dict(self.environ)
        if self.midi_prefix:
            env[MIDI_ENV] = self.midi_prefix
        return env

    def midi_port(self, names=None, output=True):
        """The one MIDI port of this unit among names (default: mido's output or input names)."""
        if names is None:
            import mido

            names = mido.get_output_names() if output else mido.get_input_names()
        names = list(names)
        if self.midi_prefix:
            found = [n for n in names if n.startswith(self.midi_prefix)]
            what = f"starting with {self.midi_prefix!r}"
        else:
            found = [n for n in names if "hx stomp" in n.lower()]
            what = "named like 'HX Stomp'"
        if len(found) != 1:
            raise SystemExit(f"hx_unit: {len(found)} MIDI ports {what} (have: {names}); set {MIDI_ENV}")
        return found[0]


def usb_serials(run=subprocess.run):
    """The USB serials of the HX Stomps on USB, spaces stripped, in system_profiler's order."""
    out = run(["system_profiler", "-json", "SPUSBDataType"], capture_output=True, text=True, check=True).stdout
    found = []

    def walk(items):
        for it in items:
            try:
                vid = int(it.get("vendor_id", "0").split()[0], 16)
                pid = int(it.get("product_id", "0").split()[0], 16)
            except ValueError:
                vid = pid = 0
            if vid == VID_LINE6 and pid in PIDS:
                found.append(str(it.get("serial_num", "")).strip())
            walk(it.get("_items", []))

    walk(json.loads(out).get("SPUSBDataType", []))
    return found


def pick(environ=None, serials=None):
    """The unit to work on, or SystemExit."""
    environ = os.environ if environ is None else environ
    serials = usb_serials() if serials is None else list(serials)
    if len(serials) != 1:
        raise SystemExit(f"hx_unit: {len(serials)} HX Stomps on USB (serials {serials}); connect only the one to measure")
    return Unit(serials[0], environ.get(MIDI_ENV, ""), dict(environ))

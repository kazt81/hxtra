"""Choosing one HX Stomp among several (tools/hx_select.py) in hx_dfu_reboot, hxf_ram, hx_ctl and hx_ramrun.sh,
against fake USB and MIDI devices (tests/fake_usb.py): no unit is touched."""
import stat
import struct
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import fake_usb
from fake_usb import DFU, HX, LOADER, SPACED_SERIAL, BLANK_SERIAL, XL
import hx_select

ROOT = Path(__file__).resolve().parents[1]
PATH_A, PATH_B = "2-1.2.3", "2-1.2.4"


@pytest.fixture(autouse=True)
def no_selection_in_env(monkeypatch):
    for name in (hx_select.SERIAL_ENV, hx_select.PATH_ENV, hx_select.MIDI_ENV):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def bus(monkeypatch):
    b = fake_usb.Bus()
    b.install(monkeypatch)
    return b


@pytest.fixture
def two_units(bus):
    bus.add(HX, PATH_A, serial=SPACED_SERIAL)
    bus.add(HX, PATH_B, serial=BLANK_SERIAL)
    return bus


def sel(serial=None, usb_path=None):
    return hx_select.Selection(serial, usb_path, environ={})


def _core(bus):
    return SimpleNamespace(find=bus.find)


# ------------------------------------------------------------------ hx_select

def test_paths_in_dfu_utils_form():
    assert hx_select.parse_path(" 2-1.2.4 ") == (2, (1, 2, 4))
    assert hx_select.parse_path("20-3") == (20, (3,))
    assert hx_select.format_path(2, (1, 2, 4)) == "2-1.2.4"
    for bad in ("2", "2-", "2-1.", "a-1", "2-1,2", "0x02124000"):
        with pytest.raises(hx_select.SelectError, match="dfu-util's form"):
            hx_select.parse_path(bad)


def test_device_path_needs_the_port_numbers(bus):
    d = bus.add(HX, PATH_B)
    assert hx_select.device_path(d) == PATH_B
    d.port_numbers = None
    assert hx_select.device_path(d) is None


def test_selection_falls_back_to_the_environment_option_by_option():
    env = {hx_select.SERIAL_ENV: " 4294967295 ", hx_select.PATH_ENV: "2-1.2.4"}
    s = hx_select.Selection(environ=env)
    assert (s.serial, s.path, bool(s)) == (BLANK_SERIAL, PATH_B, True)
    s = hx_select.Selection(serial=SPACED_SERIAL, environ=env)
    assert (s.serial, s.path) == ("1234567", PATH_B)
    s = hx_select.Selection(serial="", usb_path="", environ=env)
    assert (s.serial, s.path, bool(s), str(s)) == (None, None, False, "no selection")
    assert str(sel(SPACED_SERIAL, PATH_A)) == "serial 1234567 and USB path 2-1.2.3"
    with pytest.raises(hx_select.SelectError):
        hx_select.Selection(environ={hx_select.PATH_ENV: "0x02124000"})


def test_without_a_selection_the_only_unit_or_an_error(two_units):
    devs = hx_select.running_units(_core(two_units))
    with pytest.raises(hx_select.SelectError, match=r"several Line 6 devices .*--serial or --usb-path"):
        hx_select.pick(devs, sel())
    assert hx_select.pick(devs[1:], sel()) is devs[1]
    assert hx_select.pick([], sel()) is None
    assert all(d.serial_reads == 0 for d in devs)


def test_serials_match_without_surrounding_spaces(two_units):
    main, sub = two_units.devices
    devs = hx_select.running_units(_core(two_units))
    assert hx_select.pick(devs, sel("1234567")) is main
    assert hx_select.pick(devs, sel(SPACED_SERIAL)) is main
    assert hx_select.pick(devs, sel(BLANK_SERIAL)) is sub


def test_a_path_is_matched_before_any_serial_is_read(two_units):
    main, sub = two_units.devices
    assert hx_select.pick(two_units.devices, sel(usb_path=PATH_B)) is sub
    assert hx_select.pick(two_units.devices, sel(BLANK_SERIAL, PATH_B)) is sub
    assert main.serial_reads == 0
    with pytest.raises(hx_select.NoMatch, match=r"no Line 6 device with serial 1234567 and USB path 2-1.2.4 on USB"
                                                r".*2-1.2.4, serial 4294967295"):
        hx_select.pick(two_units.devices, sel(SPACED_SERIAL, PATH_B))
    with pytest.raises(hx_select.NoMatch):
        hx_select.pick(two_units.devices, sel(usb_path="2-1.9"))


def test_the_same_serial_twice_asks_for_the_path(bus):
    bus.add(HX, PATH_A, serial=BLANK_SERIAL)
    bus.add(HX, PATH_B, serial=BLANK_SERIAL)
    with pytest.raises(hx_select.SelectError, match=r"several Line 6 devices with serial 4294967295 .*--usb-path"):
        hx_select.pick(bus.devices, sel(BLANK_SERIAL))


def test_an_unreadable_serial_matches_nothing_but_a_refusal_passes_on(bus):
    bus.add(HX, PATH_A, serial_error=ValueError("The device has no langid"))
    sub = bus.add(HX, PATH_B, serial=BLANK_SERIAL)
    assert hx_select.pick(bus.devices, sel(BLANK_SERIAL)) is sub
    bus.devices[0]._serial_error = PermissionError("refused")
    with pytest.raises(PermissionError):
        hx_select.pick(bus.devices, sel(BLANK_SERIAL))


def test_at_path(bus):
    a, b = bus.add(DFU, PATH_A), bus.add(DFU, PATH_B)
    assert hx_select.at_path(bus.devices, PATH_B, "x") is b
    assert hx_select.at_path(bus.devices, "2-1.9", "x") is None
    assert hx_select.at_path([a], None, "x") is a
    with pytest.raises(hx_select.SelectError, match="several update-mode devices .*--usb-path"):
        hx_select.at_path(bus.devices, None, "update-mode device")


def test_updating_elsewhere(bus):
    bus.add(HX, PATH_B)
    bus.add(DFU, PATH_A)
    assert hx_select.updating_elsewhere(_core(bus), PATH_B) == ["1fc9:000c at 2-1.2.3"]
    bus.add(LOADER, "2-1.1")
    assert hx_select.updating_elsewhere(_core(bus), PATH_A) == ["1209:0001 at 2-1.1"]


def test_midi_port_choice():
    one = ["IAC Driver Bus 1", "HX Stomp"]
    two = ["IAC Driver Bus 1", "HX Stomp A", "HX Stomp B"]
    assert hx_select.pick_midi_port(one, environ={}) == "HX Stomp"
    same = ["HX Stomp", "HX Stomp"]                      # two units whose ports were never renamed
    with pytest.raises(hx_select.SelectError, match="several MIDI ports named like 'HX Stomp'"):
        hx_select.pick_midi_port(same, environ={})
    with pytest.raises(hx_select.SelectError, match="several MIDI ports start with 'HX Stomp'"):
        hx_select.pick_midi_port(same, "HX Stomp", environ={})
    with pytest.raises(hx_select.SelectError, match=r"several MIDI ports named like 'HX Stomp' .*--midi-port"):
        hx_select.pick_midi_port(two, environ={})
    assert hx_select.pick_midi_port(two, "HX Stomp B", environ={}) == "HX Stomp B"
    assert hx_select.pick_midi_port(two, environ={hx_select.MIDI_ENV: "HX Stomp A"}) == "HX Stomp A"
    with pytest.raises(hx_select.SelectError, match="several MIDI ports start with 'HX Stomp '"):
        hx_select.pick_midi_port(two, "HX Stomp ", environ={})
    with pytest.raises(hx_select.SelectError, match="no MIDI port whose name starts with 'hx stomp b'"):
        hx_select.pick_midi_port(two, "hx stomp b", environ={})
    with pytest.raises(hx_select.SelectError, match="no MIDI output named like 'HX Stomp'"):
        hx_select.pick_midi_port(["IAC Driver Bus 1"], environ={}, what="MIDI output")
    assert hx_select.midi_port_given(environ={hx_select.MIDI_ENV: "HX"})
    assert not hx_select.midi_port_given("", environ={hx_select.MIDI_ENV: "HX"})


def test_check_alone(bus):
    core = _core(bus)
    unit = bus.add(HX, PATH_A, serial=SPACED_SERIAL)
    hx_select.check_alone(core, [unit], sel())
    bus.add(LOADER, PATH_B)
    with pytest.raises(hx_select.SelectError, match=r"several Line 6 devices \(0e41:4246 at 2-1.2.3, 1209:0001 at "
                                                    r"2-1.2.4\): one is in its DFU or RAM loader") as e:
        hx_select.check_alone(core, [unit], sel())
    assert "in update mode" not in str(e.value)          # scripts read that phrase as success
    hx_select.check_alone(core, [unit], sel(usb_path=PATH_A))
    hx_select.check_alone(core, [], sel())


def test_export_hands_the_options_to_children():
    env = {hx_select.PATH_ENV: "1-1"}
    args = SimpleNamespace(serial=BLANK_SERIAL, usb_path=None, midi_port="HX Stomp B")
    assert hx_select.export(args, env) == {hx_select.PATH_ENV: "1-1", hx_select.SERIAL_ENV: BLANK_SERIAL,
                                           hx_select.MIDI_ENV: "HX Stomp B"}


def test_audio_device(two_units):
    core = _core(two_units)
    with pytest.raises(hx_select.SelectError, match=r"several HX Stomps .*--serial or --usb-path"):
        hx_select.audio_device(sel(), core=core)
    assert hx_select.audio_device(sel(SPACED_SERIAL), core=core) == "serial:1234567"
    assert hx_select.audio_device(sel(usb_path=PATH_A), core=core) == "serial:1234567"
    two_units.devices[1]._serial = None
    with pytest.raises(hx_select.SelectError, match="cannot read the USB serial"):
        hx_select.audio_device(sel(usb_path=PATH_B), core=core)


def test_audio_device_without_a_selection_is_the_one_units_serial(bus):
    core = SimpleNamespace(find=bus.find, NoBackendError=fake_usb.NoBackendError)
    assert hx_select.audio_device(sel(), core=core) == "HX Stomp", "no HX Stomp on USB: the name, as before"
    unit = bus.add(HX, PATH_B, serial=SPACED_SERIAL)
    assert hx_select.audio_device(sel(), core=core) == "serial:1234567"
    assert unit.disposed, "closed again: hx_ctl and the audio tools open it from other processes"
    unit.disposed = False
    assert hx_select.audio_device(sel(usb_path=PATH_B), core=core) == "serial:1234567" and unit.disposed
    unit._serial = None
    assert hx_select.audio_device(sel(), core=core) == "HX Stomp", "no serial: the name, as before"
    bus.errors[None] = fake_usb.NoBackendError("No backend available")
    assert hx_select.audio_device(sel(), core=core) == "HX Stomp", "no libusb: the name, as before"


def test_audio_device_beside_a_unit_in_its_loader_needs_a_selection(bus):
    bus.add(HX, PATH_A, serial=SPACED_SERIAL)
    bus.add(LOADER, PATH_B)
    with pytest.raises(hx_select.SelectError, match="one is in its DFU or RAM loader"):
        hx_select.audio_device(sel(), core=_core(bus))
    assert hx_select.audio_device(sel(usb_path=PATH_A), core=_core(bus)) == "serial:1234567"


def test_audio_device_by_path_without_pyusb_is_a_selection_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "usb.core", None)
    with pytest.raises(hx_select.SelectError, match="pyusb is not installed: it reads the USB serial of the HX Stomp "
                                                    "at 2-1.2.4"):
        hx_select.audio_device(sel(usb_path=PATH_B))
    assert hx_select.audio_device(sel()) == "HX Stomp"


def test_usb_path_command(two_units, capsys):
    assert hx_select.main(["usb-path", "--serial", "1234567"]) == 0
    assert capsys.readouterr().out == "2-1.2.3\n"
    with pytest.raises(SystemExit, match="several Line 6 devices"):
        hx_select.main(["usb-path"])
    two_units.devices[:] = []
    with pytest.raises(SystemExit, match="no HX Stomp on USB"):
        hx_select.main(["usb-path"])


def test_usb_path_command_names_the_units_in_update_mode(bus):
    bus.add(HX, PATH_A, serial=SPACED_SERIAL)
    bus.add(DFU, PATH_B)
    bus.add(LOADER, "2-1.1")
    hint = (r"; 1fc9:000c at 2-1.2.4 has no serial \(a unit in its DFU or RAM loader\): if it is this one, select it "
            r"with --usb-path or HX_STOMP_USB_PATH; 1209:0001 at 2-1.1 has no serial")
    with pytest.raises(SystemExit, match=r"hx_select: no Line 6 device with serial 4294967295 on USB .*" + hint):
        hx_select.main(["usb-path", "--serial", BLANK_SERIAL])
    with pytest.raises(SystemExit, match=r"USB path 2-1.2.4 on USB .*; 1fc9:000c at 2-1.2.4 is there: that unit is in "
                                         r"its DFU or RAM loader$"):
        hx_select.main(["usb-path", "--usb-path", PATH_B])
    bus.devices.pop(0)
    with pytest.raises(SystemExit, match=r"no HX Stomp on USB \(0e41:4246 or 0e41:4253\)" + hint):
        hx_select.main(["usb-path"])


# ------------------------------------------------------------------ hx_dfu_reboot.UsbLink

def link(**kw):
    import hx_dfu_reboot
    return hx_dfu_reboot.UsbLink(kw.pop("pid", None), 3000, False, **kw)


def test_one_unit_is_used_as_before(bus, capsys):
    xl = bus.add(XL, PATH_B, serial=BLANK_SERIAL)
    lk = link()
    assert (lk.dev, lk.usb_path, lk.serial, xl.claimed, xl.serial_reads) == (xl, PATH_B, None, True, 0)
    assert "found 0e41:4253 at USB path 2-1.2.4, interface 0" in capsys.readouterr().out
    assert link(serial=BLANK_SERIAL).serial == BLANK_SERIAL
    assert "found 0e41:4253 at USB path 2-1.2.4 (serial 4294967295), interface 0" in capsys.readouterr().out


def test_two_units_need_a_selection(two_units):
    with pytest.raises(SystemExit, match=r"several Line 6 devices .*--serial or --usb-path"):
        link()
    with pytest.raises(SystemExit, match="several Line 6 devices"):
        link(pid=0x4246)
    assert link(serial="1234567").dev is two_units.devices[0]
    assert link(usb_path=PATH_B).dev is two_units.devices[1]


def test_one_running_unit_beside_one_in_its_loader_needs_a_selection(bus):
    main = bus.add(HX, PATH_A, serial=SPACED_SERIAL)
    bus.add(LOADER, PATH_B)
    with pytest.raises(SystemExit, match=r"several Line 6 devices .*one is in its DFU or RAM loader"):
        link()
    assert not main.claimed
    assert link(usb_path=PATH_A).dev is main


def test_the_selection_comes_from_the_environment(two_units, monkeypatch):
    monkeypatch.setenv(hx_select.SERIAL_ENV, BLANK_SERIAL)
    assert link().dev is two_units.devices[1]
    monkeypatch.setenv(hx_select.PATH_ENV, PATH_A)
    with pytest.raises(SystemExit, match="no Line 6 device with serial 4294967295 and USB path 2-1.2.3"):
        link()


def test_a_selected_unit_already_in_dfu(bus):
    bus.add(HX, PATH_A, serial=SPACED_SERIAL)
    bus.add(DFU, PATH_B)
    with pytest.raises(SystemExit, match="already present at USB path 2-1.2.4"):
        link(usb_path=PATH_B)
    with pytest.raises(SystemExit, match=r"1fc9:000c at 2-1.2.4 has no serial .*--usb-path"):
        link(serial=BLANK_SERIAL)
    bus.devices[:] = [bus.devices[1]]
    with pytest.raises(SystemExit, match="error: a 1fc9:000c DFU device is already present; the unit is already"):
        link()
    bus.devices[:] = []
    with pytest.raises(SystemExit, match="no 0e41:4246 device found"):
        link()


def test_wait_for_dfu_waits_for_the_units_path(bus, monkeypatch, capsys):
    import hx_dfu_reboot
    bus.add(DFU, PATH_A)                              # the other unit's
    ticks = []

    def sleep(s):
        ticks.append(s)
        if len(ticks) == 3:
            bus.add(DFU, PATH_B)
    monkeypatch.setattr(hx_dfu_reboot.time, "sleep", sleep)
    assert hx_dfu_reboot.wait_for_dfu(15, PATH_B)
    assert len(ticks) == 3 and "present: 1fc9:000c at USB path 2-1.2.4" in capsys.readouterr().out
    bus.devices[:] = [bus.devices[0]]
    assert hx_dfu_reboot.wait_for_dfu(15, None)


def test_reboot_refuses_while_another_unit_is_in_dfu(two_units, monkeypatch):
    import hx_dfu_reboot
    monkeypatch.setattr(hx_dfu_reboot, "run", lambda link, args: None)
    two_units.add(LOADER, "2-1.1")
    with pytest.raises(SystemExit, match=r"another unit is in its DFU or RAM loader \(1209:0001 at 2-1.1\)"):
        hx_dfu_reboot.main(["--serial", BLANK_SERIAL, "--wait", "0"])
    assert not two_units.devices[1].claimed
    two_units.devices.pop()
    hx_dfu_reboot.main(["--usb-path", PATH_B, "--wait", "0"])


def test_reboot_turns_a_refusal_into_one_line(two_units):
    import hx_dfu_reboot
    two_units.errors[0x1FC9] = PermissionError("hxunit: unit 1 (Main) is held by another session")
    with pytest.raises(SystemExit) as e:
        hx_dfu_reboot.main(["--serial", BLANK_SERIAL, "--wait", "0"])
    assert str(e.value) == "error: hxunit: unit 1 (Main) is held by another session"
    assert not two_units.devices[1].claimed, "the interface is given back"
    two_units.errors[None] = PermissionError("hxunit: run hxunit take first")
    with pytest.raises(SystemExit, match="^error: hxunit: run hxunit take first$"):
        hx_dfu_reboot.main(["--wait", "0"])


def test_reboot_turns_a_refusal_while_waiting_into_one_line(two_units, monkeypatch):
    import hx_dfu_reboot

    def run(link, args):
        two_units.errors[0x1FC9] = PermissionError("hxunit: an update-mode device no unit holds")
    monkeypatch.setattr(hx_dfu_reboot, "run", run)
    with pytest.raises(SystemExit, match="^error: hxunit: an update-mode device no unit holds$"):
        hx_dfu_reboot.main(["--serial", BLANK_SERIAL, "--wait", "5"])


# ------------------------------------------------------------------ hxf_ram

def loader_info():
    import hxf_ram as h
    return b"RAMB" + struct.pack("<12I", h.RB_VERSION, 3, 204, 102, 0, 7634944, 0, h.RB_HOOK_BASE, h.RB_STAGE_BASE,
                                 h.RB_DESC, h.RB_FREE_END, h.CHUNK)


def test_dfu_target(two_units):
    import hxf_ram
    core = _core(two_units)
    main, sub = two_units.devices
    with pytest.raises(SystemExit, match="several Line 6 devices"):
        hxf_ram.dfu_target(core, sel())
    assert hxf_ram.dfu_target(core, sel(BLANK_SERIAL)) is sub
    two_units.add(DFU, "2-1.1")
    with pytest.raises(SystemExit, match="another unit is in its DFU or RAM loader") as e:
        hxf_ram.dfu_target(core, sel(usb_path=PATH_B))
    assert "in update mode" not in str(e.value)          # scripts read that phrase as success
    two_units.devices[:] = [main]
    two_units.add(DFU, PATH_B)
    assert hxf_ram.dfu_target(core, sel(usb_path=PATH_B)) is None
    with pytest.raises(SystemExit, match=r"1fc9:000c at 2-1.2.4 has no serial \(a unit in its DFU or RAM loader\): "
                                         r"if it is this one, select it with --usb-path") as e:
        hxf_ram.dfu_target(core, sel(BLANK_SERIAL))
    assert "in update mode" not in str(e.value)


def test_dfu_target_without_a_selection_takes_a_dfu_device_only_when_no_unit_runs(bus):
    import hxf_ram
    core = _core(bus)
    bus.add(HX, PATH_A, serial=SPACED_SERIAL)
    bus.add(DFU, PATH_B)
    with pytest.raises(SystemExit, match=r"several Line 6 devices \(0e41:4246 at 2-1.2.3, 1fc9:000c at 2-1.2.4\): one "
                                         r"is in its DFU or RAM loader, .*pick one with --usb-path") as e:
        hxf_ram.dfu_target(core, sel())
    assert "in update mode" not in str(e.value)          # scripts read that phrase as success
    bus.devices[1:] = [fake_usb.Device(bus, LOADER, PATH_B)]
    with pytest.raises(SystemExit, match=r"several Line 6 devices \(0e41:4246 at 2-1.2.3, 1209:0001 at 2-1.2.4\)"):
        hxf_ram.dfu_target(core, sel())
    bus.devices[:] = [fake_usb.Device(bus, DFU, PATH_B)]
    assert hxf_ram.dfu_target(core, sel()) is None       # as before: the one unit is in update mode
    bus.add(DFU, "2-1.9")
    with pytest.raises(SystemExit, match=r"several DFU devices .*--usb-path"):
        hxf_ram.dfu_target(core, sel())


def test_dfu_command_follows_the_units_path(two_units, monkeypatch, capsys):
    import hxf_ram
    main, sub = two_units.devices
    ticks = []

    def reset(st):
        two_units.devices.remove(sub)
        two_units.add(DFU, "2-1.1")                   # another unit's, coming up meanwhile

    def sleep(s):
        ticks.append(s)
        if len(ticks) == 3:
            two_units.add(DFU, PATH_B)
    monkeypatch.setattr(hxf_ram, "enter_update_mode", reset)
    monkeypatch.setattr(hxf_ram.time, "sleep", sleep)
    hxf_ram.cmd_dfu(SimpleNamespace(serial=BLANK_SERIAL, usb_path=None))
    out = capsys.readouterr().out
    assert len(ticks) == 3, "waited for update mode at the unit's own path"
    assert "HX Stomp 4246 at USB path 2-1.2.4: asking" in out
    assert "in update mode (1fc9:000c at USB path 2-1.2.4); next: dfu-util -d 1fc9:000c -p 2-1.2.4 -a 0 -D" in out
    hxf_ram.cmd_dfu(SimpleNamespace(serial=None, usb_path=PATH_B))
    assert "already in update mode (1fc9:000c at USB path 2-1.2.4)" in capsys.readouterr().out


def test_loader_by_path(bus):
    import hxf_ram
    a = bus.add(LOADER, PATH_A, info=loader_info())
    b = bus.add(LOADER, PATH_B, info=loader_info())
    assert hxf_ram.Loader(sel=sel(usb_path=PATH_B)).dev is b
    with pytest.raises(SystemExit, match="several RAM loaders .*--usb-path"):
        hxf_ram.Loader(sel=sel())
    with pytest.raises(SystemExit, match="has no serial number: select the unit with --usb-path"):
        hxf_ram.Loader(sel=sel(BLANK_SERIAL))
    bus.devices[:] = [a]
    assert hxf_ram.Loader(sel=sel()).dev is a
    with pytest.raises(SystemExit, match=r"no loader on USB \(1209:0001\) at USB path 2-1.2.4: hxf_ram.py dfu "
                                         r"--usb-path 2-1.2.4 .* dfu-util -d 1fc9:000c -p 2-1.2.4 -a 0"):
        hxf_ram.Loader(wait=0, sel=sel(usb_path=PATH_B))


def test_run_waits_for_its_own_loader_to_leave(bus, monkeypatch, capsys):
    import hxf_ram
    bus.add(LOADER, PATH_A, info=loader_info())       # the other unit's, staying
    ours = bus.add(LOADER, PATH_B, info=loader_info())
    monkeypatch.setattr(hxf_ram, "plan", lambda *a: ([], [], {}))
    monkeypatch.setattr(hxf_ram, "describe", lambda *a: None)
    args = SimpleNamespace(firmware="x.hxf", stock="s.hxf", writes="ram", pool=4096, no_emmc_check=True,
                           serial=None, usb_path=PATH_B)
    hxf_ram.cmd_run(args)
    assert "[+] started" in capsys.readouterr().out
    assert [(d, r) for d, r, _, _ in bus.requests if r == hxf_ram.REQ_GO] == [(ours, hxf_ram.REQ_GO)]


def test_hxf_ram_turns_a_refusal_into_one_line(bus, monkeypatch):
    import hxf_ram
    bus.errors[None] = PermissionError("hxunit: run hxunit take first")
    for cmd in ("info", "dfu"):
        monkeypatch.setattr(sys, "argv", ["hxf_ram.py", cmd])
        with pytest.raises(SystemExit, match="^hxf_ram: hxunit: run hxunit take first$"):
            hxf_ram.main()


def test_hxf_ram_takes_the_options(bus, monkeypatch):
    import hxf_ram
    for cmd in ("info", "dfu"):
        monkeypatch.setattr(sys, "argv", ["hxf_ram.py", cmd, "--usb-path", "nonsense"])
        with pytest.raises(SystemExit, match="hxf_ram: USB path 'nonsense' is not in dfu-util's form"):
            hxf_ram.main()
    monkeypatch.setattr(sys, "argv", ["hxf_ram.py", "run", "x.hxf", "--stock", "s.hxf", "--serial", BLANK_SERIAL])
    with pytest.raises(SystemExit, match="has no serial number"):
        hxf_ram.main()


# ------------------------------------------------------------------ hx_ctl

def test_midi_output(monkeypatch):
    import hx_ctl
    fake_usb.Midi(["HX Stomp A", "HX Stomp B"]).install(monkeypatch)
    with pytest.raises(hx_ctl.HxError, match="several MIDI outputs"):
        hx_ctl.midi_output()
    assert hx_ctl.midi_output("HX Stomp B") == "HX Stomp B"
    m = fake_usb.Midi(["HX Stomp"])
    m.install(monkeypatch)
    assert hx_ctl.midi_program_change(5, 0) == "HX Stomp"
    assert m.sent == [("HX Stomp", ("program_change", {"channel": 0, "program": 5}))]


class FakeCtl:
    made = []

    def __init__(self, *a):
        FakeCtl.made.append(a)
        self.ed = SimpleNamespace(idle=lambda s: None)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def current(self):
        return dict(setlist=0, preset=3, name="x")


def test_select_midi_uses_one_unit_for_midi_and_usb(two_units, monkeypatch, capsys):
    import hx_ctl
    midi = fake_usb.Midi(["HX Stomp A", "HX Stomp B"])
    midi.install(monkeypatch)
    monkeypatch.setattr(hx_ctl, "HxCtl", FakeCtl)
    FakeCtl.made = []
    with pytest.raises(SystemExit, match="several Line 6 devices"):
        hx_ctl.main(["--midi-port", "HX Stomp B", "select", "3", "--midi"])
    with pytest.raises(SystemExit, match="2 HX Stomps on USB: name the MIDI port"):
        hx_ctl.main(["--serial", BLANK_SERIAL, "select", "3", "--midi"])
    assert midi.sent == [] and FakeCtl.made == []
    assert hx_ctl.main(["--serial", BLANK_SERIAL, "--midi-port", "HX Stomp B", "select", "3", "--midi"]) == 0
    assert [name for name, _ in midi.sent] == ["HX Stomp B"]
    assert FakeCtl.made == [(False, 3.0, None, BLANK_SERIAL, None)]
    assert "sent Program Change 3 ch 1 to HX Stomp B" in capsys.readouterr().out


def test_select_midi_with_one_unit_as_before(bus, monkeypatch):
    import hx_ctl
    bus.add(HX, PATH_B, serial=BLANK_SERIAL)
    midi = fake_usb.Midi(["HX Stomp"])
    midi.install(monkeypatch)
    monkeypatch.setattr(hx_ctl, "HxCtl", FakeCtl)
    FakeCtl.made = []
    assert hx_ctl.main(["select", "3", "--midi"]) == 0
    assert [name for name, _ in midi.sent] == ["HX Stomp"] and FakeCtl.made == [(False, 3.0, None, None, None)]
    assert bus.devices[0].serial_reads == 0


def test_select_midi_without_libusb_sends_as_before(bus, monkeypatch):
    import hx_ctl
    bus.errors[None] = fake_usb.NoBackendError("No backend available")
    midi = fake_usb.Midi(["HX Stomp"])
    midi.install(monkeypatch)
    monkeypatch.setattr(hx_ctl, "HxCtl", FakeCtl)
    FakeCtl.made = []
    assert hx_ctl.main(["select", "3", "--midi"]) == 0
    assert [name for name, _ in midi.sent] == ["HX Stomp"]


def test_select_midi_stops_on_a_refusal_before_sending(bus, monkeypatch):
    import hx_ctl
    bus.errors[None] = PermissionError("hxunit: run hxunit take first")
    midi = fake_usb.Midi(["HX Stomp"])
    midi.install(monkeypatch)
    monkeypatch.setattr(hx_ctl, "HxCtl", FakeCtl)
    with pytest.raises(SystemExit, match="^error: hxunit: run hxunit take first$"):
        hx_ctl.main(["select", "3", "--midi"])
    assert midi.sent == []


def test_hx_ctl_passes_the_selection_to_the_link(monkeypatch):
    import hx_ctl

    class Stop(Exception):
        pass

    def usb_link(*a):
        made.append(a)
        raise Stop
    made = []
    monkeypatch.setattr(hx_ctl.hxu, "UsbLink", usb_link)
    with pytest.raises(Stop):
        hx_ctl.main(["--usb-path", PATH_B, "status"])
    assert made == [(None, 3000, False, None, PATH_B)]


# ------------------------------------------------------------------ hx_ramrun.sh

def ramrun(tmp_path, env, dfu_list="", script=ROOT / "tools/hx_ramrun.sh", python=True, fails="", load_exit=0):
    """Runs hx_ramrun.sh with a fake dfu-util (dfu-util -l lists dfu_list) and a fake python; both log their arguments.
    The python run as fails ('tools/hxf_ram.py dfu', say) exits 1; dfu-util's download exits load_exit."""
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    log = tmp_path / "log"
    for p, body in ((bin_ / "dfu-util", f'echo "dfu-util $*" >> {log}\n[ "$1" = -l ] && printf \'{dfu_list}\'\n'
                                        f'[ "$1" = -l ] || exit {load_exit}\n'),
                    (tmp_path / "python", f'echo "python $* path=$HX_STOMP_USB_PATH" >> {log}\n'
                                          f'[ "$1 $2" = "{fails}" ] && exit 1\n'
                                          f'[ "$1" = tools/hx_select.py ] && echo 2-1.2.4\n')):
        p.write_text("#!/bin/sh\n" + body + "exit 0\n")
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
    py = tmp_path / "python"
    full = {"PATH": f"{bin_}:/usr/bin:/bin", "HOME": str(tmp_path), **({"PYTHON": str(py)} if python else {}), **env}
    r = subprocess.run(["sh", str(script), "img.hxf", "stock.hxf"], env=full, capture_output=True, text=True,
                       timeout=60)
    return r, log.read_text().splitlines() if log.exists() else []


def dfu_line(path):
    return f'Found DFU: [1fc9:000c] ver=0100, devnum=9, cfg=1, intf=0, path="{path}", alt=0, name="x", serial="ABCD"\\n'


def test_ramrun_without_a_selection_runs_as_before(tmp_path):
    r, log = ramrun(tmp_path, {})
    assert r.returncode == 0, r.stderr
    assert log == ["dfu-util -l", "python tools/hx_dfu_reboot.py path=",
                   "dfu-util -d 1fc9:000c -a 0 -D tools/ramboot/firmware-ramboot.dfu",
                   "python tools/hxf_ram.py info path=",
                   "python tools/hxf_ram.py run img.hxf --stock stock.hxf --no-emmc-check path="]
    (tmp_path / "log").unlink()
    r, log = ramrun(tmp_path, {}, dfu_line(PATH_A))
    assert r.returncode == 0 and "python tools/hx_dfu_reboot.py path=" not in log


def test_ramrun_without_a_selection_has_a_dfu_device_checked_before_loading_it(tmp_path):
    r, log = ramrun(tmp_path, {}, dfu_line(PATH_A))
    assert r.returncode == 0, r.stderr
    assert log[:3] == ["dfu-util -l", "python tools/hxf_ram.py dfu path=",
                       "dfu-util -d 1fc9:000c -a 0 -D tools/ramboot/firmware-ramboot.dfu"]
    (tmp_path / "log").unlink()
    r, log = ramrun(tmp_path, {}, dfu_line(PATH_A), fails="tools/hxf_ram.py dfu")
    assert r.returncode == 1 and log == ["dfu-util -l", "python tools/hxf_ram.py dfu path="]


def test_ramrun_with_a_path_passes_it_to_dfu_util(tmp_path):
    r, log = ramrun(tmp_path, {"HX_STOMP_USB_PATH": PATH_B}, dfu_line(PATH_A))
    assert r.returncode == 0, r.stderr
    assert log[1:3] == ["python tools/hx_dfu_reboot.py path=2-1.2.4",
                        "dfu-util -d 1fc9:000c -p 2-1.2.4 -a 0 -D tools/ramboot/firmware-ramboot.dfu"]
    (tmp_path / "log").unlink()
    r, log = ramrun(tmp_path, {"HX_STOMP_USB_PATH": PATH_B}, dfu_line(PATH_B))
    assert log[:2] == ["dfu-util -l", "dfu-util -d 1fc9:000c -p 2-1.2.4 -a 0 -D tools/ramboot/firmware-ramboot.dfu"]


@pytest.mark.parametrize("code", [75, 77])
def test_ramrun_stops_when_a_dfu_util_wrapper_refuses(tmp_path, code):
    r, log = ramrun(tmp_path, {"HX_STOMP_USB_PATH": PATH_B}, dfu_line(PATH_B), load_exit=code)
    assert r.returncode == code
    assert log == ["dfu-util -l", "dfu-util -d 1fc9:000c -p 2-1.2.4 -a 0 -D tools/ramboot/firmware-ramboot.dfu"]


def test_ramrun_goes_on_after_the_io_error_of_a_started_loader(tmp_path):
    r, log = ramrun(tmp_path, {"HX_STOMP_USB_PATH": PATH_B}, dfu_line(PATH_B), load_exit=74)
    assert r.returncode == 0, r.stderr
    assert log[-1] == "python tools/hxf_ram.py run img.hxf --stock stock.hxf --no-emmc-check path=2-1.2.4"


def test_ramrun_finds_the_path_of_a_serial(tmp_path):
    r, log = ramrun(tmp_path, {"HX_STOMP_SERIAL": BLANK_SERIAL})
    assert r.returncode == 0, r.stderr
    assert log[0] == "python tools/hx_select.py usb-path path="
    assert "dfu-util -d 1fc9:000c -p 2-1.2.4 -a 0 -D tools/ramboot/firmware-ramboot.dfu" in log
    assert log[-1].endswith("--no-emmc-check path=2-1.2.4")


def test_ramrun_refuses_a_malformed_path(tmp_path):
    r, log = ramrun(tmp_path, {"HX_STOMP_USB_PATH": "2-1.2.4 -D other.dfu"})
    assert r.returncode == 2 and "is not a USB path" in r.stderr and log == []


def test_ramrun_uses_the_repositorys_venv(tmp_path):
    tree = tmp_path / "tree"
    (tree / "tools").mkdir(parents=True)
    (tree / ".venv/bin").mkdir(parents=True)
    script = tree / "tools/hx_ramrun.sh"
    script.write_text((ROOT / "tools/hx_ramrun.sh").read_text())
    venv_py = tree / ".venv/bin/python"
    venv_py.write_text(f'#!/bin/sh\necho "venv $*" >> {tmp_path / "log"}\nexit 0\n')
    venv_py.chmod(0o755)
    r, log = ramrun(tmp_path, {}, script=script, python=False)
    assert r.returncode == 0, r.stderr
    assert "venv tools/hx_dfu_reboot.py" in log and not any(line.startswith("python") for line in log)

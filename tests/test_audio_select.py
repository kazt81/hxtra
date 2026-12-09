"""The audio tools reach the selected HX Stomp: tools/mac's play_mac, noise_mac, record_mac and mirror_mac take serial:SERIAL,
and hx_smoke, hx_reamp, hx_freqresp, hx_mirror, hx_devtest and hx_input pass the selection on (the Swift tools' argv, the
children's environment). Fake USB devices (tests/fake_usb.py) and fake processes: no unit is touched, no Swift tool runs."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import fake_usb
from fake_usb import BLANK_SERIAL, HX, SPACED_SERIAL
import hx_ctl
import hx_devtest as dt
import hx_freqresp as fr
import hx_input
import hx_mirror as hm
import hx_reamp
import hx_select
import hx_smoke as hs

ROOT = Path(__file__).resolve().parents[1]
PATH_A, PATH_B = "2-1.2.3", "2-1.2.4"
VARS = (hx_select.SERIAL_ENV, hx_select.PATH_ENV, hx_select.MIDI_ENV)
SWIFT = ("play_mac", "noise_mac", "record_mac", "mirror_mac")


@pytest.fixture(autouse=True)
def bus(monkeypatch):
    """No selection in the environment, restored afterwards even when a tool under test sets one; hx_smoke's device worked
    out again; an empty fake USB, so that no test reaches a real unit."""
    for name in VARS:
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    monkeypatch.setattr(hs, "_audio", None)
    b = fake_usb.Bus()
    b.install(monkeypatch)
    return b


@pytest.fixture
def two_units(bus):
    bus.add(HX, PATH_A, serial=SPACED_SERIAL)
    bus.add(HX, PATH_B, serial=BLANK_SERIAL)
    return bus


class Procs:
    """subprocess.Popen and subprocess.run as a tool calls them: each argv, with the selection the environment holds."""

    def __init__(self, stderr=b""):
        self.calls, self.stderr = [], stderr

    def env(self):
        return {k: os.environ[k] for k in VARS if k in os.environ}

    def popen(self, argv, **kw):
        self.calls.append((list(argv), self.env()))
        return SimpleNamespace(wait=lambda: 0)

    def run(self, argv, **kw):
        self.calls.append((list(argv), self.env()))
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr=self.stderr)

    def install(self, monkeypatch, module=subprocess):
        monkeypatch.setattr(module, "Popen", self.popen)
        monkeypatch.setattr(module, "run", self.run)
        return self

    def argv(self, tool):
        return [a for a, _ in self.calls if os.path.basename(a[0]) == tool]


# ------------------------------------------------------------------ the Swift tools

def test_each_swift_tool_reads_the_serial_from_the_same_uid_field():
    helpers = set()
    for tool in SWIFT:
        src = (ROOT / "tools" / "mac" / f"{tool}.swift").read_text()
        helpers.add(re.search(r"func uidSerial\(.*?\n}\n", src, re.S).group(0))
        assert 'hasPrefix("serial:")' in src and "trimmingCharacters(in: .whitespacesAndNewlines)" in src, tool
        assert "serial:SERIAL" in src, f"{tool} documents serial:SERIAL"
        chosen = re.search(r"let hits = \w+\.filter \{ uidSerial\(\$0\.(?:uid|uniqueID)\) == serial \}\n"
                           r"\s*guard hits\.count == 1 else \{\n(?:(?!\n\s*}\n).)*?exit\(1\)\n\s*}\n\s*return hits\[0\]",
                           src, re.S)
        assert chosen, f"{tool}: the device whose UID's serial field equals the serial, exactly one, else exit 1"
    assert len(helpers) == 1, "one rule in all four: the fourth ':' field of the UID, spaces dropped"
    assert "f[3].trimmingCharacters(in: .whitespacesAndNewlines)" in helpers.pop()


@pytest.mark.parametrize("tool", SWIFT)
def test_each_swift_tool_type_checks(tool):
    if sys.platform != "darwin" or not shutil.which("swiftc"):
        pytest.skip("needs macOS and swiftc")
    r = subprocess.run(["swiftc", "-typecheck", str(ROOT / "tools" / "mac" / f"{tool}.swift")], capture_output=True,
                       text=True, timeout=300)
    assert r.returncode == 0, r.stderr


# ------------------------------------------------------------------ hx_smoke

def test_the_audio_device_is_the_selected_units_serial(monkeypatch, two_units):
    with pytest.raises(hx_select.SelectError, match=r"several HX Stomps .*--serial or --usb-path"):
        hs.audio_device()
    monkeypatch.setenv(hx_select.SERIAL_ENV, SPACED_SERIAL)
    assert hs.audio_device() == "serial:1234567"
    assert all(d.serial_reads == 0 for d in two_units.devices), "a given serial is not read over USB"


def test_with_no_selection_the_audio_device_is_the_one_units_serial_once_it_runs(bus):
    assert hs.audio_device() == "HX Stomp", "no unit running yet (a RAM run between): the name, and asked again later"
    unit = bus.add(HX, PATH_B, serial=SPACED_SERIAL)
    assert hs.audio_device() == hs.audio_device() == "serial:1234567"
    assert unit.serial_reads == 1


def test_a_path_alone_reads_that_units_serial_once(monkeypatch, two_units):
    monkeypatch.setenv(hx_select.PATH_ENV, PATH_B)
    assert hs.audio_device() == hs.audio_device() == f"serial:{BLANK_SERIAL}"
    a, b = two_units.devices
    assert (a.serial_reads, b.serial_reads) == (0, 1)


def test_record_takes_the_selected_unit(monkeypatch, tmp_path):
    procs = Procs().install(monkeypatch, hs.subprocess)
    monkeypatch.setattr(hs, "RECORDER", __file__)
    monkeypatch.setenv(hx_select.SERIAL_ENV, BLANK_SERIAL)

    def recorded(argv, **kw):
        procs.run(argv)
        Path(argv[3]).write_bytes(b"\0" * 2000)
        return subprocess.CompletedProcess(argv, 0, stdout=b"", stderr=b"")
    monkeypatch.setattr(hs.subprocess, "run", recorded)
    path = hs.record(2)
    os.remove(path)
    assert procs.calls[0][0][1:3] == [f"serial:{BLANK_SERIAL}", "2"]


def test_record_says_why_the_recorder_found_no_unit(monkeypatch):
    msg = b"no audio input with USB serial '1234567'; have: MacBook Pro Microphone (BuiltInMicrophoneDevice)\n"
    Procs(stderr=msg).install(monkeypatch, hs.subprocess)
    monkeypatch.setattr(hs, "RECORDER", __file__)
    monkeypatch.setattr(hs.time, "sleep", lambda s: None)
    monkeypatch.setenv(hx_select.SERIAL_ENV, SPACED_SERIAL)
    with pytest.raises(hs.NoAudio, match=r"re-plug it\); record_mac: no audio input with USB serial '1234567'"):
        hs.record(1, tries=2)


def test_record_without_the_units_serial_is_no_audio(monkeypatch, two_units):
    procs = Procs().install(monkeypatch, hs.subprocess)
    monkeypatch.setattr(hs, "RECORDER", __file__)
    two_units.devices[1]._serial = None
    monkeypatch.setenv(hx_select.PATH_ENV, PATH_B)
    with pytest.raises(hs.NoAudio, match="cannot read the USB serial of the HX Stomp at 2-1.2.4"):
        hs.record(1)
    assert procs.calls == [], "nothing recorded from a unit it could not name"


def test_select_unit_hands_the_options_to_the_children():
    env = {hx_select.PATH_ENV: PATH_A}
    sel = hs.select_unit(SPACED_SERIAL, None, env)
    assert env == {hx_select.PATH_ENV: PATH_A, hx_select.SERIAL_ENV: SPACED_SERIAL}
    assert (sel.serial, sel.path) == ("1234567", PATH_A)
    with pytest.raises(SystemExit, match="hx_smoke: USB path '0x02124000' is not in dfu-util's form"):
        hs.select_unit(None, "0x02124000", {})


def test_hx_smoke_selects_the_unit_before_the_ram_run(monkeypatch):
    seen = []

    def ramrun(image, stock):
        seen.append({k: os.environ.get(k) for k in VARS[:2]})
        raise SystemExit(0)
    monkeypatch.setattr(hs, "ramrun", ramrun)
    monkeypatch.setattr(sys, "argv", ["hx_smoke.py", "image.hxf", "--usb-path", PATH_B, "--serial", BLANK_SERIAL])
    with pytest.raises(SystemExit):
        hs.main()
    assert seen == [{hx_select.SERIAL_ENV: BLANK_SERIAL, hx_select.PATH_ENV: PATH_B}]


# ------------------------------------------------------------------ hx_reamp

@pytest.fixture
def reamp(monkeypatch):
    """hx_reamp with its unit work faked: the image loads, every block places and reads back, every recording scans."""
    procs = Procs().install(monkeypatch, hx_reamp.subprocess)
    monkeypatch.setattr(hs.patch_amp, "load_l6ia_from_any", lambda p: (b"l6ia", None))
    monkeypatch.setattr(hs, "ramrun", lambda image, stock: (procs.calls.append((["ramrun", image], procs.env())), (True, b""))[1])
    monkeypatch.setattr(hs, "set_profile", lambda l6ia: None)
    monkeypatch.setattr(hs, "NAM", {"name": "donor"})
    monkeypatch.setattr(hs, "run", lambda *a, **kw: (procs.calls.append(([sys.executable, *a], procs.env())),
                                                     SimpleNamespace(returncode=0, stdout="verified"))[1])
    monkeypatch.setattr(hs, "place", lambda pids, model=None: True)
    monkeypatch.setattr(hx_reamp, "usb_input", lambda: True)
    monkeypatch.setattr(hs, "scan", lambda wav: (-20.0, 0.5, 0, 0, 0))
    monkeypatch.setattr(hx_reamp.os, "remove", lambda p: None)
    monkeypatch.setattr(hx_reamp.time, "sleep", lambda s: None)
    return procs


def test_reamp_plays_and_records_the_selected_unit(reamp, capsys):
    hx_reamp.main(["--no-ramrun", "dry", "--serial", SPACED_SERIAL, "147:4"])
    plays, records = reamp.argv("play_mac"), reamp.argv("record_mac")
    assert [a[1:] for a in plays] == [["serial:1234567", "6", "5,6"]] * 2
    assert [a[1] for a in records] == ["serial:1234567"] * 2
    ctl = [env for a, env in reamp.calls if "tools/hx_ctl.py" in a]
    assert ctl and all(env == {hx_select.SERIAL_ENV: SPACED_SERIAL} for env in ctl), "hx_ctl gets the unit too"
    assert capsys.readouterr().out.count("placed+usb True") == 2


def test_reamp_ram_runs_the_image_on_the_selected_unit(reamp, two_units):
    hx_reamp.main(["build/x.hxf", "dry", "--usb-path", PATH_A])
    (_, env), = [c for c in reamp.calls if c[0][0] == "ramrun"]
    assert env == {hx_select.PATH_ENV: PATH_A}
    assert reamp.argv("play_mac")[0][1] == reamp.argv("record_mac")[0][1] == "serial:1234567"


def test_reamp_without_a_selection_takes_the_one_units_serial(reamp, bus):
    hx_reamp.main(["--no-ramrun", "dry"])
    assert reamp.argv("play_mac")[0][1] == reamp.argv("record_mac")[0][1] == "HX Stomp", "no HX Stomp seen: the name"
    bus.add(HX, PATH_B, serial=BLANK_SERIAL)
    hx_reamp.main(["--no-ramrun", "dry"])
    assert reamp.argv("play_mac")[1][1] == reamp.argv("record_mac")[1][1] == f"serial:{BLANK_SERIAL}"


def test_reamp_stops_when_the_ram_run_does_not_come_up(reamp, monkeypatch):
    monkeypatch.setattr(hs, "WHY", "error: several Line 6 devices (0e41:4246 at 2-1.2.3, 1209:0001 at 2-1.2.4)")
    monkeypatch.setattr(hs, "ramrun", lambda image, stock: (False, b""))
    with pytest.raises(SystemExit, match=r"hx_reamp: the RAM run did not come up, so nothing was measured: "
                                         r"error: several Line 6 devices"):
        hx_reamp.main(["build/x.hxf", "dry"])
    assert not [a for a, _ in reamp.calls if "tools/hx_ctl.py" in a]
    assert not reamp.argv("play_mac")


def test_hx_smoke_says_why_the_unit_did_not_answer(monkeypatch):
    said = SimpleNamespace(returncode=1, stdout="", stderr="trace\nerror: several Line 6 devices (two)\n")
    monkeypatch.setattr(hs, "run", lambda *a, **kw: said)
    monkeypatch.setattr(hs.time, "sleep", lambda s: None)
    monkeypatch.setattr(hs, "WHY", "")
    assert hs.alive(2) is False
    assert hs.WHY == "error: several Line 6 devices (two)"
    monkeypatch.setattr(hs.patch_amp, "load_l6ia_from_any", lambda p: (b"l6ia", None))
    monkeypatch.setattr(hs.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=1, stdout="== dfu\n",
                                                                               stderr="error: no unit\n"))
    monkeypatch.setattr(hs, "alive", lambda tries=1: pytest.fail("no status calls after a failed RAM run"))
    assert hs.ramrun("x.hxf", "stock.hxf") == (False, b"l6ia")
    assert hs.WHY == "error: no unit"


def test_reamp_stops_on_a_refusal_before_any_case(reamp, bus):
    bus.errors[None] = PermissionError("unit 1 (Main) is held by another session")
    with pytest.raises(SystemExit, match="hx_reamp: unit 1 \\(Main\\) is held"):
        hx_reamp.main(["--no-ramrun", "dry"])
    assert not [a for a, _ in reamp.calls if "tools/hx_ctl.py" in a]


def test_reamp_stops_before_any_case_when_the_unit_gives_no_serial(reamp, two_units):
    two_units.devices[0]._serial = None
    with pytest.raises(SystemExit, match="hx_reamp: cannot read the USB serial of the HX Stomp at 2-1.2.3"):
        hx_reamp.main(["--no-ramrun", "dry", "--usb-path", PATH_A])
    assert not [a for a, _ in reamp.calls if "tools/hx_ctl.py" in a]
    with pytest.raises(SystemExit, match="hx_reamp: USB path '2-' is not in dfu-util's form"):
        hx_reamp.main(["--no-ramrun", "dry", "--usb-path", "2-"])


# ------------------------------------------------------------------ hx_freqresp

def test_freqresp_noise_and_recording_go_to_the_selected_unit(monkeypatch):
    procs = Procs().install(monkeypatch, fr.subprocess)
    monkeypatch.setattr(fr.time, "sleep", lambda s: None)
    monkeypatch.setenv(hx_select.SERIAL_ENV, BLANK_SERIAL)
    fr.take("out.wav", 8, -40)
    (noise,), (rec,) = procs.argv("noise_mac"), procs.argv("record_mac")
    assert noise[1:] == [f"serial:{BLANK_SERIAL}", "10", "5,6", "-40"]
    assert rec[1:] == [f"serial:{BLANK_SERIAL}", "8", "out.wav"]


@pytest.fixture
def freqresp(monkeypatch, tmp_path):
    cases = tmp_path / "cases.json"
    cases.write_text('{"cases": [{"name": "dry", "model": 260, "params": [0.0]}]}')
    monkeypatch.setattr(fr, "stock_hxf", lambda: None)
    monkeypatch.setattr(fr, "NOISE", __file__)
    monkeypatch.setattr(fr, "RECORDER", __file__)
    monkeypatch.setattr(hs, "alive", lambda tries=1: True)
    ctl = []
    monkeypatch.setattr(fr, "ctl", lambda *a, **kw: (ctl.append((a, {k: os.environ.get(k) for k in VARS[:2]})),
                                                      SimpleNamespace(stdout="", stderr=""))[1])
    return SimpleNamespace(args=[str(cases), str(tmp_path / "out")], ctl=ctl)


def test_freqresp_says_why_the_unit_does_not_answer(freqresp, monkeypatch):
    monkeypatch.setattr(hs, "alive", lambda tries=1: False)
    monkeypatch.setattr(hs, "WHY", "error: several Line 6 devices (two)")
    with pytest.raises(SystemExit, match=r"does not answer \(USB connected\? HX Edit closed\?\): error: several"):
        fr.main(freqresp.args)
    assert not freqresp.ctl


def test_freqresp_refuses_a_unit_without_its_serial_before_touching_the_edit_buffer(freqresp, two_units):
    two_units.devices[1]._serial = None
    with pytest.raises(SystemExit, match="hx_freqresp: cannot read the USB serial of the HX Stomp at 2-1.2.4"):
        fr.main(freqresp.args + ["--usb-path", PATH_B])
    assert freqresp.ctl == []


def test_freqresp_hands_the_selection_to_hx_ctl(freqresp, monkeypatch):
    monkeypatch.setattr(fr, "place", lambda c: (False, "not placed"))
    with pytest.raises(SystemExit, match="no reference recorded"):
        fr.main(freqresp.args + ["--serial", SPACED_SERIAL])
    assert freqresp.ctl and all(env == {hx_select.SERIAL_ENV: SPACED_SERIAL, hx_select.PATH_ENV: None}
                                for _, env in freqresp.ctl)


# ------------------------------------------------------------------ hx_mirror and hx_devtest

class LinkCtl:
    """An hx_ctl session whose link was opened on a selection, as hx_dfu_reboot.UsbLink keeps it."""

    def __init__(self, serial=None, usb_path=None, dev=None):
        self.link = SimpleNamespace(selection=hx_select.Selection(serial, usb_path, environ={}), dev=dev, usb_path=usb_path)
        self.closed = False

    def close(self):
        self.closed = True


def test_unit_audio_is_the_serial_of_the_unit_mirrored(bus):
    assert hm.unit_audio(object()) == hm.AUDIO, "a session without a USB link keeps the device name"
    assert hm.unit_audio(LinkCtl()) == hm.AUDIO
    dev = bus.add(HX, PATH_B, serial=BLANK_SERIAL)
    assert hm.unit_audio(LinkCtl(SPACED_SERIAL, PATH_A, dev=dev)) == "serial:1234567"
    assert dev.serial_reads == 0, "a given serial is not read over USB"
    assert hm.unit_audio(LinkCtl(usb_path=PATH_B, dev=dev)) == f"serial:{BLANK_SERIAL}"
    assert hm.unit_audio(LinkCtl(dev=dev)) == f"serial:{BLANK_SERIAL}", "no selection: the unit the session opened"
    dev._serial = None
    assert hm.unit_audio(LinkCtl(dev=dev)) == hm.AUDIO, "no selection and no serial: the name, as before"
    with pytest.raises(hx_ctl.HxError, match="cannot read the USB serial of the HX Stomp at 2-1.2.4"):
        hm.unit_audio(LinkCtl(usb_path=PATH_B, dev=dev))


def test_a_recording_session_takes_the_sound_of_the_unit_it_mirrors(monkeypatch):
    views = []
    monkeypatch.setattr(hm, "viewer", lambda *a, **kw: views.append(kw["audio"]))
    monkeypatch.setattr(hm.Session, "_run", lambda self: None)
    for kw in ({"record": "take.mov"}, {"record": "take.mov", "audio": None}, {"record": "take.mov", "audio": "Scarlett"},
               {"record": None}):
        hm.Session(window=True, ctl=LinkCtl(SPACED_SERIAL), **kw).close()
    assert views == ["serial:1234567", None, "Scarlett", hm.AUDIO]


class Viewer:
    """mirror_mac as Session runs it: a process taking frames on stdin, which has ended with exit status code."""

    def __init__(self, code):
        self.code, self.stdin = code, SimpleNamespace(write=self.write, flush=lambda: None, close=lambda: None)

    def write(self, data):
        raise BrokenPipeError(32, "Broken pipe")

    def wait(self, timeout=None):
        return self.code

    def poll(self):
        return self.code


@pytest.mark.parametrize("code", [0, 1])
def test_a_viewer_that_stopped_with_an_error_ends_the_session_with_it(monkeypatch, code):
    monkeypatch.setattr(hm, "viewer", lambda *a, **kw: Viewer(code))
    monkeypatch.setattr(hm.Mirror, "frame", lambda self: hm.rgb(np.zeros(hm.W * hm.H, np.uint16)))
    s = hm.Session(window=True, ctl=LinkCtl(), fps=0)
    if code == 0:                                   # the window was closed
        s.wait(2)
        s.close()
        assert not s.running and s.error is None
        return
    with pytest.raises(hx_ctl.HxError, match="mirror_mac\\) stopped with exit status 1"):
        s.wait(2)
    with pytest.raises(hx_ctl.HxError):
        s.close()


def test_a_session_that_cannot_name_the_units_sound_closes_its_ctl(monkeypatch):
    monkeypatch.setattr(hm, "viewer", lambda *a, **kw: pytest.fail("no recorder without the unit's sound"))
    bus = fake_usb.Bus()
    ctl = LinkCtl(usb_path=PATH_B, dev=bus.add(HX, PATH_B, serial=None))
    with pytest.raises(hx_ctl.HxError):
        hm.Session(window=False, ctl=ctl, record="take.mov")
    assert ctl.closed


class Seen(Exception):
    pass


def test_hx_mirror_hands_the_selection_to_its_session(monkeypatch):
    seen = []

    def mirror(verbose=False):
        seen.append({k: os.environ.get(k) for k in VARS[:2]})
        raise Seen
    monkeypatch.setattr(hm, "Mirror", mirror)
    with pytest.raises(Seen):
        hm.main(["--serial", SPACED_SERIAL, "--usb-path", PATH_A, "shot", "x.png"])
    assert seen == [{hx_select.SERIAL_ENV: SPACED_SERIAL, hx_select.PATH_ENV: PATH_A}]


def test_hx_devtest_hands_the_selection_to_its_session(monkeypatch):
    seen = []
    monkeypatch.setattr(dt, "run", lambda names, record, stop: seen.append({k: os.environ.get(k) for k in VARS[:2]}) or [])
    assert dt.main(["--usb-path", PATH_B]) == 0
    assert seen == [{hx_select.SERIAL_ENV: None, hx_select.PATH_ENV: PATH_B}]


def test_hx_input_opens_the_selected_unit(monkeypatch):
    seen = []

    def ctl(**kw):
        seen.append(kw)
        raise Seen
    monkeypatch.setattr(hx_ctl, "HxCtl", ctl)
    with pytest.raises(Seen):
        hx_input.main(["--serial", BLANK_SERIAL, "press", "fs2"])
    assert seen == [{"verbose": False, "serial": BLANK_SERIAL, "usb_path": None}]

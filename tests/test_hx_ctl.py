"""tools/hx_ctl.py against a stand-in for the unit (fake_unit.py): replies, writes and their read-back."""
import copy
import json

import pytest

msgpack = pytest.importorskip("msgpack")
import fake_unit  # noqa: E402
import hx_ctl as h  # noqa: E402
import hx_dfu_reboot as hxu  # noqa: E402

WRITE, MOVE, LOAD, SNAP = h.CMD_SET_EDITBUF, h.CMD_MOVE_BLOCK, h.CMD_LOAD_PRESET, h.CMD_SNAP_BANKS


@pytest.fixture(autouse=True)
def plain(monkeypatch):
    """No setting of the shell."""
    for v in ("HX_NO_NOTIFY", "HX_SHOW_NOTIFY"):
        monkeypatch.delenv(v, raising=False)


@pytest.fixture
def unit(monkeypatch):
    u = fake_unit.FakeUnit(fake_unit.with_block())
    u.sent_links = fake_unit.attach(monkeypatch, u)
    yield u
    assert u.links == 0 and not u.open_ports          # every run gives the interface and its streams back


@pytest.fixture
def run(unit, capsys):
    """run(args) -> (exit status, stdout, stderr)"""
    def go(*args):
        try:
            code = h.main([str(a) for a in args])
        except SystemExit as e:
            code = e.code
        out, err = capsys.readouterr()
        if isinstance(code, str):
            code, err = 1, err + code
        return code or 0, out, err
    return go


@pytest.fixture
def preset(tmp_path):
    def make(sec, name="p.json"):
        p = tmp_path / name
        p.write_text(json.dumps(dict(magic="l6-helix\0", preset=h.to_json(sec))))
        return p
    return make


# ---- requests and replies

def test_a_late_reply_is_not_taken_for_the_next_request(unit):
    """The completion of a pending request that comes after the wait: the next request still gets its own reply."""
    unit.pending, unit.completes_on_editor = {LOAD: 1.7}, True
    with h.HxCtl() as hx:
        assert hx.ed.request(LOAD, {h.K_SETLIST: 0, h.K_PRESET: 5}) is h.PENDING
        hx.ed.idle(1)
        assert hx.current()["preset"] == 5
        assert hx.current()["preset"] == 5
        assert [x[0] for x in hx.ed.log].count("late") == 1


def test_a_completion_in_time_is_the_reply(unit):
    unit.pending, unit.completes_on_editor = {LOAD: 0.5}, True
    with h.HxCtl() as hx:
        assert hx.ed.request(LOAD, {h.K_SETLIST: 0, h.K_PRESET: 5}) is None


def test_the_editor_and_the_notify_stream_tell_a_request_is_done(unit):
    blob = h.encode_preset("l6-helix\0", unit.edit)
    with h.HxCtl() as hx:
        assert hx.set_preset_blob(blob) is True
        unit.pending[WRITE] = 60
        assert hx.set_preset_blob(blob) is False
    unit.pending[WRITE], unit.fail = 0.2, {WRITE: 255}
    with h.HxCtl() as hx, pytest.raises(h.HxError, match="could not do it: status 255"):
        hx.set_preset_blob(blob)
    unit.fail = {}


def test_without_the_notify_stream_the_read_back_decides(unit, run, preset, monkeypatch):
    monkeypatch.setenv("HX_NO_NOTIFY", "1")
    unit.pending = {WRITE: 4, LOAD: 4}
    assert run("load-preset", preset(fake_unit.with_block(200)))[0] == 0
    assert run("select", 7)[0] == 0


def test_no_reply_is_a_timeout_not_a_hang(unit):
    unit.silent = {h.CMD_GET_CURRENT}
    with h.HxCtl(timeout=2) as hx, pytest.raises(hxu.ProtocolError, match="timed out"):
        hx.current()


def test_a_refusal_carries_the_units_error(unit):
    unit.refuse = {h.CMD_GET_CURRENT: 7}
    with h.HxCtl() as hx, pytest.raises(h.HxError, match="0x%02x refused: status 255, error 7" % h.CMD_GET_CURRENT):
        hx.current()


def test_an_error_of_another_stream_is_raised_on_its_own(unit):
    """The notify stream closes while the editor reads: the editor's reply is still its own, notify's next use raises."""
    with h.HxCtl() as hx:
        unit.sent_links[-1]._send(0x3F0, hxu.F_FIN)
        assert hx.current()["preset"] == 0
        with pytest.raises(hxu.ProtocolError, match="FIN"):
            hx._complete(1)


def test_a_header_out_of_step_is_an_error(unit):
    with h.HxCtl() as hx:
        unit.sent_links[-1]._send(0x3ED, hxu.F_DATA, b"\xff" * 16)
        with pytest.raises(hxu.ProtocolError, match="not a message header"):
            hx.current()


@pytest.mark.parametrize("port", [0x3ED, 0x3F0])
def test_a_failed_start_gives_the_interface_back(unit, port):
    unit.dead = {port}
    with pytest.raises(hxu.ProtocolError, match="no SYN reply"):
        h.HxCtl()


def test_events_and_two_services_at_once(unit, run):
    code, out, _ = run("presets")
    assert code == 0 and "  5  P05" in out
    assert run("presets", "--raw")[0] == 0


# ---- what each command says when the unit does it, refuses it, does nothing

def _args(preset):
    return {"select": (LOAD, ["select", 3]), "select-setlist": (LOAD, ["select", 0, "--setlist", 2]),
            "load-preset": (WRITE, ["load-preset", preset(fake_unit.with_block(200))]),
            "set-model": (WRITE, ["set-model", "--slot", "1", "--model-id", 200, "--kind", 1, "--params", "0.5,true"]),
            "move": (MOVE, ["move", "--from", 0, "--to", 3]), "snap-select": (SNAP, ["snap-select", 2]),
            "snap-rename": (SNAP, ["snap-rename", 1, "Solo"]), "snap-colour": (SNAP, ["snap-colour", 1, 5])}


COMMANDS = ["select", "select-setlist", "load-preset", "set-model", "move", "snap-select", "snap-rename", "snap-colour"]


@pytest.mark.parametrize("name", COMMANDS)
def test_command_done(run, preset, name):
    code, out, err = run(*_args(preset)[name][1])
    assert code == 0, err
    if name in ("load-preset", "set-model", "move"):
        assert "verified" in out


@pytest.mark.parametrize("name", COMMANDS)
def test_command_refused(unit, run, preset, name):
    cmd, args = _args(preset)[name]
    unit.refuse = {cmd: 9}
    code, out, err = run(*args)
    assert code == 1 and "refused" in err and "verified" not in out


@pytest.mark.parametrize("name", COMMANDS)
def test_command_without_effect(unit, run, preset, name):
    """The unit says yes and does nothing."""
    cmd, args = _args(preset)[name]
    unit.ignore = {cmd}
    code, out, err = run(*args)
    assert code == (h.EXIT_DIFFERS if name in ("load-preset", "set-model") else 1)
    assert "error" in err and "verified" not in out


@pytest.mark.parametrize("name", ["select", "load-preset", "set-model"])
def test_command_fails_after_it_was_accepted(unit, run, preset, name):
    cmd, args = _args(preset)[name]
    unit.fail = {cmd: 255}
    code, out, err = run(*args)
    assert code == 1 and "could not do it" in err and "verified" not in out


@pytest.mark.parametrize("name", COMMANDS)
def test_dry_run_changes_nothing(unit, run, preset, name):
    before = copy.deepcopy(unit.edit), unit.setlist, unit.preset, copy.deepcopy(unit.snaps), list(unit.colours)
    cmd, args = _args(preset)[name]
    code, out, _ = run("--dry-run", *args)
    assert code == 0 and "[dry-run]" in out
    assert cmd not in unit.cmds and before == (unit.edit, unit.setlist, unit.preset, unit.snaps, unit.colours)


@pytest.mark.parametrize("name", ["select", "load-preset", "set-model", "move"])
@pytest.mark.parametrize("seconds,code", [(4, 0), (60, None)])
def test_command_completes_later(unit, run, preset, name, seconds, code):
    """Status 1: done when the effect shows, an error when it does not within the wait."""
    cmd, args = _args(preset)[name]
    unit.pending = {cmd: seconds}
    got, out, err = run(*args)
    if code == 0:
        assert got == 0, err
    else:
        assert got in (1, h.EXIT_DIFFERS) and "error" in err and "verified" not in out


@pytest.mark.parametrize("args,text", [
    (["set-model", "--slot", "x", "--model-id", 1], "--slot"), (["set-model", "--slot", "2:1", "--model-id", 1], "--slot"),
    (["set-model", "--slot", "0", "--model-id", 1, "--params", "0.5,foo"], "foo"),
    (["load-preset", "/nonexistent.json"], "nonexistent"), (["move", "--from", 5, "--to", 1], "no block")])
def test_bad_input_is_one_error_line(unit, run, args, text):
    code, out, err = run(*args)
    assert code == 1 and text in err and "Traceback" not in err
    assert not {WRITE, MOVE} & set(unit.cmds)


# ---- verified: everything sent came back

def _set(at, value):
    def alter(sec):
        o = sec
        for k in at[:-1]:
            o = o[k]
        o[at[-1]] = value
        return sec
    return alter


@pytest.mark.parametrize("at,value", [
    ((0, 22, 1, 20, 11, 4, 3), 0.6), ((0, 22, 1, 20, 10), False), ((0, 22, 1, 20, 24, 26), 65),      # a block
    ((0, 22, 0, 20, 11, 4, 1), 0.5), ((0, 22, 9, 20, 11, 4, 1), 0.0), ((0, 22, 10, 20, 11, 4), []),  # input, output, split
    ((0, 22, 19, 20, 11, 4, 0), 1.0), ((0, 22, 15), {19: 6, 20: {24: {25: 1}}}),                      # join, a block more
    ((1, 1), 121.0), ((2, 1, 0, 3), "OTHER"), ((3, 5, 2), 4), ((7, 1), 1)])                         # the other sections
def test_any_change_the_unit_makes_is_reported(unit, run, preset, at, value):
    unit.alter = _set(at, value)
    code, out, err = run("load-preset", preset(fake_unit.with_block()))
    assert code == h.EXIT_DIFFERS and "verified" not in out
    assert "did not come back" in out and "preset[%d]" % at[0] in err


def test_set_model_reports_a_change_elsewhere(unit, run):
    unit.alter = _set((1, 1), 99.0)
    code, out, err = run("set-model", "--slot", 1, "--model-id", 200, "--kind", 1, "--params", "0.5")
    assert code == h.EXIT_DIFFERS and "preset[1][1]" in err and "verified" not in out


def test_a_dropped_preset_is_named(unit, run):
    unit.alter = lambda sec: fake_unit.empty_preset()
    code, _, err = run("set-model", "--slot", 1, "--model-id", 200, "--kind", 1, "--params", "0.5")
    assert code == h.EXIT_DIFFERS and "came back empty" in err


def test_a_value_the_unit_adds_is_a_note(unit, run, preset):
    def more(sec):
        v = sec[0][22][1][20][11]
        v[4].append(0.5)
        v[2], v[3] = v[2] + 1, v[3] + 1
        return sec
    unit.alter = more
    code, out, _ = run("load-preset", preset(fake_unit.with_block()))
    assert code == 0 and "filled in by the unit" in out and "verified" in out


def test_missing_compares_as_the_unit_stores():
    assert h.missing({1: [0.1, 1, True, -2.4]}, {1: [0.10000002384185791, 1.0, True, -2.3999977111816406]}) == ([], [])
    assert h.missing([1], [True])[0] and h.missing([True], [1])[0] and h.missing([0.1], [0.1001])[0]
    assert h.missing({1: 2}, {})[0] == ["preset[1] is gone"]
    assert h.missing([1, 2], [1])[0] == ["preset: 1 of 2 values came back"]
    assert h.missing({}, {1: 2}) == ([], ["preset[1]"])


def test_the_units_order_of_assignments_is_no_change():
    """It turns a block's list of assignments round and numbers it anew."""
    def a(n, knob, low):
        return {0: n, 1: {0: 3, 1: 4, 2: low, 3: 0.75, 6: {28: 0, 29: knob, 41: False}}}
    sent = {4: [None, [a(0, 0, 0.36), a(1, 4, 0.95)]]}
    assert h.missing(sent, {4: [None, [a(0, 4, 0.95), a(1, 0, 0.36)]]}) == ([], [])
    assert h.missing(sent, {4: [None, [a(0, 4, 0.95), a(1, 0, 0.5)]]})[0]
    assert h.missing(sent, {4: [None, [a(0, 4, 0.95)]]})[0]
    assert h.missing(sent, {4: [None, [a(0, 4, 0.95), a(1, 5, 0.36)]]})[0]


def test_a_change_of_type_alone_is_sent():
    """1 -> 1.0 -> True: equal to Python, three values to the unit."""
    a, b = fake_unit.with_block(params=[1]), fake_unit.with_block(params=[True])
    blob = h.encode_preset("l6-helix\0", b, like=h.encode_preset("l6-helix\0", a))
    assert h.blocks(h.decode_preset(blob)[1])[1][20][11][4][0] is True


@pytest.mark.parametrize("model,kind", [(377, 23), (379, 23), (573, 24), (786, 24)])
def test_set_model_sends_the_kind_the_unit_keeps(unit, run, model, kind):
    """The unit makes these kinds of any other: sent as 1, a block that works read back as different."""
    def keep(sec):
        sec[0][22][1][20][9] = kind
        return sec
    unit.alter = keep
    args = "set-model", "--slot", 0, "--model-id", model, "--params", "0.5"
    code, out, err = run(*args)
    assert code == 0 and "verified" in out, err
    code, _, err = run(*args, "--kind", 1)                       # what is asked for goes out as it is
    assert code == h.EXIT_DIFFERS and "sent 1, came back %d" % kind in err


def test_a_known_kind_goes_before_the_one_in_a_preset():
    """The factory presets carry the Feedbacker with kind 1."""
    old = fake_unit.with_block(model_id=786, params=[0.5], kind=1)
    assert h.find_kind_and_params(old, 786) == (24, [0.5])
    assert h.blocks(h.set_model(old, 0, 1, 786))[2][20][9] == 24


def test_a_known_kind_brings_no_knobs_of_another_model(monkeypatch):
    monkeypatch.setattr(h, "FACTORY_PRESETS", "")
    monkeypatch.setattr(h, "kind_params", lambda *a, **k: [0.5] * 24)
    with pytest.raises(h.HxError, match="no parameter values known for model 379"):
        h.set_model(fake_unit.empty_preset(), 0, 0, 379)


def test_a_cab_nobody_has_is_refused(unit, run, monkeypatch):
    """Without a template the block went out without its cab."""
    monkeypatch.setattr(h, "find_cab_template", lambda *a, **k: None)
    monkeypatch.setattr(h, "find_kind_and_params", lambda *a, **k: (17, [0.5]))
    code, _, err = run("set-model", "--slot", 1, "--model-id", 66, "--cab-id", 99)
    assert code == 1 and "cab 99" in err and WRITE not in unit.cmds


# ---- select over MIDI

def test_select_midi_reads_back(unit, run, monkeypatch):
    monkeypatch.setattr(h, "midi_program_change", lambda prog, ch: unit.load(0, prog) or "port")
    assert run("select", "--midi", 4)[0] == 0
    monkeypatch.setattr(h, "midi_program_change", lambda prog, ch: "port")
    code, _, err = run("select", "--midi", 5)
    assert code == 1 and "preset 4, not 5" in err
    unit.dead = {0x3ED}
    code, _, err = run("select", "--midi", 5)
    assert code == 1 and "could not read back" in err

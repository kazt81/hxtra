"""tools/m4asm.py's precomputed modules (HX_M4_CACHE) and tools/m4cache.py, which makes them at a release for the web page."""
import json
import os

import pytest

import m4asm
import m4cache


def sources(d, **files):
    d.mkdir()
    for name, text in files.items():
        (d / name).write_text(text)
    return d


def test_key_is_the_sources_not_their_paths(tmp_path):
    a = sources(tmp_path / "a", **{"x.s": "nop\n", "y.inc": ".equ Y, 1\n"})
    b = sources(tmp_path / "b", **{"x.s": "nop\n", "y.inc": ".equ Y, 1\n"})
    assert m4asm.key(a / "x.s", (a,)) == m4asm.key(b / "x.s", (b,))


def test_key_follows_every_neighbour(tmp_path):
    a = sources(tmp_path / "a", **{"x.s": "nop\n", "y.inc": ".equ Y, 1\n", "notes.txt": "1"})
    k = m4asm.key(a / "x.s", (a,))
    (a / "notes.txt").write_text("2")                  # not a source
    assert m4asm.key(a / "x.s", (a,)) == k
    (a / "y.inc").write_text(".equ Y, 2\n")
    assert m4asm.key(a / "x.s", (a,)) != k


def test_cached_module(tmp_path, monkeypatch):
    a = sources(tmp_path / "a", **{"x.s": "nop\n"})
    cache = tmp_path / "m4cache.json"
    cache.write_text(json.dumps({"modules": {m4asm.key(a / "x.s", (a,)): {"code": "00bf", "symbols": {"go": 0}}}}))
    monkeypatch.setenv(m4asm.CACHE, str(cache))
    monkeypatch.setattr(m4asm, "CLANG", "/nonexistent/clang")
    assert m4asm.assemble_module(str(a / "x.s"), (a,)) == (b"\x00\xbf", {"go": 0})
    (a / "x.s").write_text("bx lr\n")
    with pytest.raises(SystemExit, match="no code for x.s"):
        m4asm.assemble_module(str(a / "x.s"), (a,))


def test_web_flags_are_every_feature():
    assert set(m4cache.web_flags()) == {"HX_TUNER", "HX_BPM", "HX_DSP_METER", "HX_BREATHING_LINE", "HX_LONG_PRESS",
                                        "HX_MORE_SNAPSHOTS", "HX_TAP_COLOR", "HX_PRESET_COLOR", "HX_CC_TAP", "HX_LABEL_COLOR",
                                        "HX_LOOPER", "HX_EXP_DISPLAY", "HX_FOOTSWITCH_VIEW", "HX_VOLUME_OFF",
                                        "HX_MORE_BLOCKS", "HX_CC_SNAP_LIT", "HX_TAP_FINE_TUNE"}


def test_web_options_are_the_opt_in_features():
    assert m4cache.web_options() == ["HX_REAL_NAMES"]


def test_web_dsp_are_the_features_sharing_block_3():
    assert m4cache.web_dsp() == ["HX_GR", "HX_DI_BLEND", "HX_DIST_XOVER", "HX_FX_GATE", "HX_GATE_SC", "HX_CLICK", "HX_MIDI_BLOCK",
                                "HX_USB_MONITOR", "HX_HOLD_SUSTAIN"]


def test_the_phones_block_rides_on_the_midi_box():
    """No box of its own (WEB_WITH): every combination with the MIDI block has it, and the box's cost counts both."""
    import block3
    assert m4cache.web_with() == {"HX_MIDI_BLOCK": ["HX_PHONES_BLOCK"]}
    assert m4cache.box_cost("HX_MIDI_BLOCK") == block3.cost("HX_MIDI_BLOCK") + block3.cost("HX_PHONES_BLOCK")
    every = m4cache.combos()
    assert all(("HX_MIDI_BLOCK" in c) == ("HX_PHONES_BLOCK" in c) for c in every)
    assert all(block3.fits(int(m4cache.flag_env(c)[block3.VAR]), [f for f in c if f in dict(block3.FEATURES)]) for c in every)


def test_the_pages_sums_are_block3_fits():
    """The page adds up each ticked box's "cost" and "e2_cost" against "room" and "e2_room", less each "less" whose boxes are all
    ticked: that fits exactly when block3.fits the features the boxes build."""
    import block3
    dsp, less = m4cache.web_dsp(), m4cache.box_less()
    e2_room = {s: block3.ENTRY2_MAX - block3.ENTRY2_BASE[s] for s in block3.SLOTS}
    for s in block3.SLOTS:
        for d in m4cache.subsets(dsp):
            off = [x for x in less if set(x["boxes"]) <= set(d)]
            page = (sum(m4cache.box_cost(f) for f in d) - sum(x["cost"] for x in off) <= block3.words(s)
                    and sum(m4cache.box_e2(f) for f in d) - sum(x["e2_cost"] for x in off) <= e2_room[s])
            assert page == block3.fits(s, m4cache.with_riders(d)), (s, d)


def test_usb_monitoring_and_the_midi_box_take_less_together():
    """The MIDI box builds the Phones block, beside which USB monitoring leaves out its CTRL_80 (tools/block3.py BESIDE)."""
    import block3
    assert m4cache.box_less() == [{"boxes": ["HX_MIDI_BLOCK", "HX_USB_MONITOR"], "cost": 42,
                                   "e2_cost": block3.ENTRY2_SHARED}]
    both = m4cache.with_riders(["HX_MIDI_BLOCK", "HX_USB_MONITOR"])
    assert (m4cache.box_cost("HX_MIDI_BLOCK") + m4cache.box_cost("HX_USB_MONITOR") - 42
            == sum(block3.cost(f, both) for f in both))


def test_make_pins_every_combination_that_fits(monkeypatch):
    import block3
    monkeypatch.delenv(m4asm.CACHE, raising=False)
    monkeypatch.setattr(m4cache, "web_flags", lambda unit: ["HX_B", "HX_A"])
    monkeypatch.setattr(m4cache, "web_options", lambda unit: ["HX_X"])
    monkeypatch.setattr(m4cache, "web_dsp", lambda unit: ["HX_D", "HX_E"])
    monkeypatch.setattr(block3, "SLOTS", (2, 0))
    monkeypatch.setattr(block3, "cost", {"HX_D": 30, "HX_E": 40}.get)
    monkeypatch.setattr(block3, "words", {2: 50, 0: 100}.get)
    monkeypatch.setattr(block3, "ENTRY2", {"HX_D": 10, "HX_E": 10})                 # D + E: Block 3 alone at 2, Entry 2 alone at 0
    monkeypatch.setattr(block3, "ENTRY2_BASE", {2: block3.ENTRY2_MAX - 100, 0: block3.ENTRY2_MAX - 15})
    built = {}

    def built_md5(stock, flags, cache=None, unit=m4cache.UNIT):
        assert unit == m4cache.UNIT
        built[m4cache.combo_key(flags)] = json.load(open(cache))["modules"]
        return m4cache.combo_key(flags)

    def modules(stock, flags, nam=True, out=None, unit=m4cache.UNIT):
        assert unit == m4cache.UNIT
        out[m4cache.combo_key(flags)] = nam
        return out
    monkeypatch.setattr(m4cache, "built_md5", built_md5)
    monkeypatch.setattr(m4cache, "modules", modules)
    cache = m4cache.make("stock.hxf", "v1", 1)
    assert cache["features"] == ["HX_B", "HX_A"] and cache["options"] == ["HX_X"]
    assert cache["dsp"] == {"features": ["HX_D", "HX_E"], "slots": [2, 0], "room": {"2": 50, "0": 100},
                            "cost": {"HX_D": 30, "HX_E": 40}, "with": {},
                            "e2_room": {"2": 100, "0": 15}, "e2_cost": {"HX_D": 10, "HX_E": 10}, "less": []}
    want = sorted(m4cache.combo_key(["HX_A", "HX_B", f"HX_NAM_SLOTS={s}"] + d + o) for s in (2, 0)
                  for d in ([], ["HX_D"], ["HX_E"]) for o in ([], ["HX_X"]))
    assert sorted(cache["md5"]["HX_Stomp"]) == want
    # every combination's modules, NAM A2 Lite's image but with 0 slots, and each build reads them all, as the page does
    assert cache["modules"] == {k: "HX_NAM_SLOTS=0" not in k for k in want}
    assert built == {k: cache["modules"] for k in want}


def test_make_xl_uses_nam_slots_and_xl_profile(monkeypatch):
    import block3
    monkeypatch.delenv(m4asm.CACHE, raising=False)
    monkeypatch.setattr(m4cache, "web_flags", lambda unit: ["HX_B"])
    monkeypatch.setattr(m4cache, "web_options", lambda unit: ["HX_REAL_NAMES", "HX_OTHER"])
    monkeypatch.setattr(m4cache, "web_dsp", lambda unit: ["HX_D"])
    monkeypatch.setattr(block3, "fits", lambda slots, flags: slots == 2 and flags == ["HX_D"])
    monkeypatch.setattr(block3, "cost", lambda flag: 30)
    monkeypatch.setattr(m4cache, "box_cost", lambda flag, unit=m4cache.UNIT: 30)
    monkeypatch.setattr(m4cache, "box_e2", lambda flag, unit=m4cache.UNIT: 10)
    seen = []

    def modules(stock, flags, nam=True, out=None, unit=m4cache.UNIT):
        seen.append((nam, unit, m4cache.flag_env(flags)["HX_NAM_SLOTS"]))
        return out

    monkeypatch.setattr(m4cache, "modules", modules)
    monkeypatch.setattr(m4cache, "built_md5", lambda stock, flags, cache, unit: unit)
    result = m4cache.make("stock-xl.hxf", "v1", 1, unit=m4cache.XL_UNIT)
    assert seen == [(True, m4cache.XL_UNIT, "2")] * 2
    assert result["unit"] == m4cache.XL_UNIT and result["dsp"]["slots"] == [2]
    assert result["features"] == ["HX_B", "HX_D"] and result["options"] == ["HX_REAL_NAMES"]
    assert result["dsp"]["features"] == []
    assert result["dsp"]["cost"] == {"HX_D": 30}
    assert set(result["md5"][m4cache.XL_UNIT]) == {
        m4cache.combo_key(["HX_B", "HX_D", "HX_NAM_SLOTS=2"]),
        m4cache.combo_key(["HX_B", "HX_D", "HX_REAL_NAMES", "HX_NAM_SLOTS=2"]),
    }


def test_xl_rejects_all_features_if_they_do_not_fit(monkeypatch):
    import block3
    monkeypatch.setattr(block3, "fits", lambda slots, flags: False)
    with pytest.raises(SystemExit, match="XL DSP features do not fit beside two NAM slots"):
        m4cache.combos(m4cache.XL_UNIT)


def test_xl_requires_the_real_names_option(monkeypatch):
    monkeypatch.setattr(m4cache, "web_options", lambda unit: [])
    with pytest.raises(SystemExit, match="XL releases require the Real Names option"):
        m4cache.combos(m4cache.XL_UNIT)


def test_all_keeps_the_order_on_many_threads():
    import concurrent.futures as cf
    import time
    with cf.ThreadPoolExecutor(4) as pool:
        assert m4cache._all(pool, lambda i: time.sleep((7 - i) / 100) or i * i, [(i,) for i in range(8)], "x") == \
            [i * i for i in range(8)]


def test_all_stops_at_the_first_failure():
    import concurrent.futures as cf
    import time
    done = []

    def task(i):
        if i == 1:
            raise SystemExit("m4cache: the build with HX_GR failed")
        time.sleep(0.2)
        done.append(i)
    with cf.ThreadPoolExecutor(2) as pool:
        with pytest.raises(SystemExit, match="HX_GR failed"):
            m4cache._all(pool, task, [(i,) for i in range(20)], "builds")
    assert len(done) < 4                # the tasks still queued were cancelled


def test_jobs_is_a_core_count():
    assert 1 <= m4cache.jobs() <= os.cpu_count()


def test_jobs_below_one_are_refused():
    import argparse
    assert m4cache.job_count('3') == 3
    for text in ('0', '-1'):
        with pytest.raises(argparse.ArgumentTypeError):
            m4cache.job_count(text)


def test_built_md5_has_a_work_directory_of_its_own(monkeypatch, tmp_path):
    # builds at once would share build.py's build/ otherwise
    seen = []

    def run(argv, env, **kw):
        seen.extend(argv)
        (tmp_path / "out.hxf").write_bytes(b"x")
        return type("R", (), {"returncode": 0, "stdout": "ALL OK", "stderr": ""})()
    monkeypatch.setattr(m4cache.subprocess, "run", run)
    monkeypatch.setattr(m4cache.tempfile, "TemporaryDirectory", lambda: _Dir(tmp_path))
    m4cache.built_md5("stock.hxf", ["HX_GR"])
    assert seen[seen.index("--work") + 1] == os.path.join(str(tmp_path), "work")


def test_modules_assembles_a_module_once(monkeypatch):
    seen = []

    def assemble(src, include=()):
        seen.append(src)
        return b"\x00\xbf", {"go": 0}

    def menu_entries(load, env, layout):
        assert layout is m4cache.pm.STOMP_MENU
        assert os.environ["HX_GR"] == "1" and os.environ["HX_NAM_SLOTS"] == "2" and "HX_OLD" not in os.environ
        assert env == {"HX_GR": "1", "HX_NAM_SLOTS": "2"}
        for src in ("a.s", "b.s", "a.s"):
            assert m4asm.assemble_module(src) == (b"\x00\xbf", {"go": 0})
    monkeypatch.setenv("HX_OLD", "1")
    monkeypatch.setattr(m4asm, "assemble_module", assemble)
    monkeypatch.setattr(m4asm, "key", lambda src, include=(): src)
    monkeypatch.setattr(m4cache, "image", lambda stock, nam, unit: b"")
    monkeypatch.setattr(m4cache.pm, "menu_entries", menu_entries)
    out = m4cache.modules("stock.hxf", ["HX_GR", "HX_NAM_SLOTS=2"], out={"b.s": {"code": "00bf", "symbols": {"go": 0}}})
    assert seen == ["a.s"] and sorted(out) == ["a.s", "b.s"]
    assert m4asm.assemble_module is assemble and os.environ["HX_OLD"] == "1" and "HX_GR" not in os.environ


@pytest.mark.parametrize("cache", [None, "m4cache.json"])
def test_built_md5_sets_valued_flags(monkeypatch, tmp_path, cache):
    seen = {}

    def run(argv, env, **kw):
        seen.update(env)
        (tmp_path / "out.hxf").write_bytes(b"x")
        return type("R", (), {"returncode": 0, "stdout": "ALL OK", "stderr": ""})()
    monkeypatch.setenv(m4asm.CACHE, "stale.json")
    monkeypatch.setattr(m4cache.subprocess, "run", run)
    monkeypatch.setattr(m4cache.tempfile, "TemporaryDirectory", lambda: _Dir(tmp_path))
    m4cache.built_md5("stock.hxf", ["HX_GR", "HX_NAM_SLOTS=0"], cache)
    assert seen["HX_GR"] == "1" and seen["HX_NAM_SLOTS"] == "0"
    assert seen.get(m4asm.CACHE) == (cache and os.path.abspath(cache))


def test_built_md5_stops_at_a_failed_build(monkeypatch, tmp_path):
    # a page combination whose module isn't in the cache stops the release here, with m4asm's reason
    def run(argv, env, **kw):
        return type("R", (), {"returncode": 1, "stdout": "", "stderr": "m4asm: x has no code for bpm.s"})()
    monkeypatch.setattr(m4cache.subprocess, "run", run)
    monkeypatch.setattr(m4cache.tempfile, "TemporaryDirectory", lambda: _Dir(tmp_path))
    with pytest.raises(SystemExit, match="HX_GR failed:\n.*no code for bpm.s"):
        m4cache.built_md5("stock.hxf", ["HX_GR"], "m4cache.json")


class _Dir:
    def __init__(self, path):
        self.path = str(path)

    def __enter__(self):
        return self.path

    def __exit__(self, *a):
        return False


def test_make_refuses_a_cache_build(monkeypatch):
    monkeypatch.setenv(m4asm.CACHE, "m4cache.json")
    with pytest.raises(SystemExit, match="unset HX_M4_CACHE"):
        m4cache.make("stock.hxf")


def test_release_repo():
    import release
    assert release.repo("https://github.com/wisemandenny/hxtra.git") == "wisemandenny/hxtra"
    assert release.repo("git@github.com:wisemandenny/hxtra.git") == "wisemandenny/hxtra"
    with pytest.raises(SystemExit):
        release.repo("https://example.com/hxtra.git")


@pytest.mark.parametrize("tag, text, ok", [("v1.0.0", "v1.0.0", True), ("v1.0.1", "v1.0.0", False),
                                           ("v1.0.0", "HXtra", True), ("1.0.0", "HXtra", False),
                                           ("v1.1.0-rc.1", "HXtra", True)])
def test_release_version(tag, text, ok):
    import release
    if ok:
        release.check_version(tag, text)
    else:
        with pytest.raises(SystemExit):
            release.check_version(tag, text)

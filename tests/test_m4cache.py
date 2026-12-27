"""tools/m4asm.py's precomputed modules (HX_M4_CACHE) and tools/m4cache.py, which makes them at a release for the web page."""
import hashlib
import html.parser
import json
import os
import struct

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


def test_cached_reads_the_cache_once_until_it_changes(tmp_path, monkeypatch):
    a = sources(tmp_path / "a", **{"x.s": "nop\n", "y.s": "bx lr\n"})
    cache = tmp_path / "m4cache.json"
    mods = {m4asm.key(a / "x.s", (a,)): {"code": "00bf", "symbols": {"go": 0}},
            m4asm.key(a / "y.s", (a,)): {"code": "7047", "symbols": {}}}
    cache.write_text(json.dumps({"modules": mods}))
    monkeypatch.setenv(m4asm.CACHE, str(cache))
    loads = []
    real = m4asm.json.load
    monkeypatch.setattr(m4asm.json, "load", lambda f: loads.append(1) or real(f))
    code, symbols = m4asm.assemble_module(str(a / "x.s"), (a,))
    symbols["go"] = 2                               # a caller's copy: the next lookup still gives the cache's
    assert m4asm.assemble_module(str(a / "x.s"), (a,)) == (b"\x00\xbf", {"go": 0})
    assert m4asm.assemble_module(str(a / "y.s"), (a,)) == (b"\x70\x47", {})
    assert len(loads) == 1
    mods[m4asm.key(a / "x.s", (a,))]["code"] = "00bf00bf"      # longer: the file's size changes with it
    cache.write_text(json.dumps({"modules": mods}))
    assert m4asm.assemble_module(str(a / "x.s"), (a,))[0] == b"\x00\xbf\x00\xbf"
    assert len(loads) == 2


def test_web_flags_are_every_feature():
    assert set(m4cache.web_flags()) == {"HX_TUNER", "HX_BPM", "HX_DSP_METER", "HX_BREATHING_LINE", "HX_LONG_PRESS",
                                        "HX_MORE_SNAPSHOTS", "HX_TAP_COLOR", "HX_PRESET_COLOR", "HX_CC_TAP", "HX_LABEL_COLOR",
                                        "HX_LOOPER", "HX_EXP_DISPLAY", "HX_FOOTSWITCH_VIEW", "HX_VOLUME_OFF",
                                        "HX_MORE_BLOCKS", "HX_CC_SNAP_LIT", "HX_IO_METER", "HX_OVERLOAD_GUARD"}


def test_web_options_are_the_opt_in_features():
    assert m4cache.web_options() == ["HX_REAL_NAMES"]


def test_web_dsp_are_the_features_sharing_block_3():
    assert m4cache.web_dsp() == ["HX_GR", "HX_DI_BLEND", "HX_DIST_XOVER", "HX_FX_GATE", "HX_GATE_SC", "HX_CLICK", "HX_MIDI_BLOCK",
                                "HX_USB_MONITOR", "HX_ADAPTIVE_GATE", "HX_HOLD_SUSTAIN"]


def test_the_phones_block_rides_on_the_midi_box():
    """No box of its own (WEB_WITH): every combination with the MIDI block has it, and the box's cost counts both."""
    import block3
    assert m4cache.web_with() == {"HX_MIDI_BLOCK": ["HX_PHONES_BLOCK"]}
    assert m4cache.box_cost("HX_MIDI_BLOCK") == block3.cost("HX_MIDI_BLOCK") + block3.cost("HX_PHONES_BLOCK")
    every = m4cache.combos()
    assert all(("HX_MIDI_BLOCK" in c) == ("HX_PHONES_BLOCK" in c) for c in every)
    assert all(block3.fits(int(m4cache.flag_env(c)[block3.VAR]), [f for f in c if f in dict(block3.FEATURES)]) for c in every)


def test_the_pages_sums_are_block3_fits():
    """The page adds up the "cost" and "e2_cost" of every feature it builds and each ticked box against "room" and "e2_room", less
    each "less" whose boxes are all ticked: that fits exactly when block3.fits the features the build has."""
    import block3
    dsp, less, always = m4cache.web_dsp(), m4cache.box_less(), m4cache.web_always()
    e2_room = {s: block3.ENTRY2_MAX - block3.ENTRY2_BASE[s] for s in block3.SLOTS}
    for s in block3.SLOTS:
        for d in m4cache.subsets(dsp):
            off = [x for x in less if set(x["boxes"]) <= set(d)]
            page = (sum(m4cache.box_cost(f) for f in always + d) - sum(x["cost"] for x in off) <= block3.words(s)
                    and sum(m4cache.box_e2(f) for f in always + d) - sum(x["e2_cost"] for x in off) <= e2_room[s])
            assert page == block3.fits(s, always + m4cache.with_riders(d)), (s, d)


def test_the_io_meters_count_in_every_combination():
    """Built always (no box), the I/O meters take their Block 3 words and Entry 2 bytes beside every selection: the page offers 2
    NAM slots at most, and beside 3 USB monitoring and DI Blend would each have fit alone."""
    import block3
    assert m4cache.web_always() == ["HX_OVERLOAD_GUARD", "HX_IO_METER"] and m4cache.web_always(m4cache.XL_UNIT) == []
    every = m4cache.combos()
    assert all("HX_IO_METER" in c for c in every)
    picked = {(m4cache.flag_env(c)[block3.VAR], tuple(f for f in c if f in m4cache.web_dsp())) for c in every}
    assert {s for s, _ in picked} == {"2", "1", "0"}
    assert block3.fits(3, ["HX_USB_MONITOR"]) and not block3.fits(3, ["HX_IO_METER", "HX_USB_MONITOR"])
    assert block3.fits(3, ["HX_DI_BLEND"]) and not block3.fits(3, ["HX_IO_METER", "HX_DI_BLEND"])


def test_the_page_offers_two_nam_slots_at_most():
    """No combination and no room of 3 NAM slots, which leave no room for a DSP feature; build.py still takes 3."""
    import block3
    assert 3 in block3.SLOTS and m4cache.page_slots() == (2, 1, 0)
    assert {m4cache.flag_env(c)[block3.VAR] for c in m4cache.combos()} == {"2", "1", "0"}
    dsp = m4cache._dsp(m4cache.UNIT, [], {}, {}, [])
    assert dsp["slots"] == [2, 1, 0] and sorted(dsp["room"]) == sorted(dsp["e2_room"]) == ["0", "1", "2"]


def test_usb_monitoring_and_the_midi_box_take_less_together():
    """The MIDI box builds the Phones block, beside which USB monitoring leaves out its CTRL_80 (tools/block3.py BESIDE)."""
    import block3
    assert m4cache.box_less() == [{"boxes": ["HX_MIDI_BLOCK", "HX_USB_MONITOR"], "cost": 42,
                                   "e2_cost": block3.ENTRY2_SHARED},
                                  {"boxes": ["HX_ADAPTIVE_GATE", "HX_GATE_SC"], "cost": 93,
                                   "e2_cost": block3.ENTRY2_LESS["HX_ADAPTIVE_GATE"]}]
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
        return m4cache.combo_key(flags), "image " + m4cache.combo_key(flags)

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
    # every image too, which the page compares when another zlib packed the .hxf (#452)
    assert cache["payload_md5"] == {"HX_Stomp": {k: "image " + k for k in want}}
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
    monkeypatch.setattr(m4cache, "built_md5", lambda stock, flags, cache, unit: (unit, unit))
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
        (tmp_path / "out.hxf").write_bytes(_hxf())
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
        (tmp_path / "out.hxf").write_bytes(_hxf())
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


def _hxf(image_md5=bytes(range(16))):
    """An .hxf of a HEAD alone, which records image_md5 as its image's MD5."""
    head = bytearray(0x34)
    head[20:36] = image_md5
    return b"FORM" + struct.pack(">I", 4 + 8 + len(head)) + b"L6FF" + b"HEAD" + struct.pack(">I", len(head)) + bytes(head)


def test_built_md5_pins_the_hxf_and_the_image_it_holds(monkeypatch, tmp_path):
    # the image's MD5 is the one HEAD records, which no zlib changes (#452)
    def run(argv, env, **kw):
        (tmp_path / "out.hxf").write_bytes(_hxf(b"\xab" * 16))
        return type("R", (), {"returncode": 0, "stdout": "ALL OK", "stderr": ""})()
    monkeypatch.setattr(m4cache.subprocess, "run", run)
    monkeypatch.setattr(m4cache.tempfile, "TemporaryDirectory", lambda: _Dir(tmp_path))
    assert m4cache.built_md5("stock.hxf", ["HX_GR"]) == (hashlib.md5(_hxf(b"\xab" * 16)).hexdigest(), "ab" * 16)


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


def test_release_makes_one_pass_payload_caches_and_checks_the_pack(monkeypatch, tmp_path):
    import sys
    import release
    made, checked = [], []
    answers = {("rev-parse", "HEAD"): "abc", ("branch", "-r", "--contains", "abc"): "origin/main"}
    monkeypatch.setattr(release, "git", lambda *a: answers.get(a, ""))
    monkeypatch.setattr(release, "check_version", lambda tag, text: None)
    monkeypatch.setattr(release, "ROOT", str(tmp_path))
    monkeypatch.setattr(release.shutil, "which", lambda tool: "/bin/" + tool)
    monkeypatch.setattr(m4cache, "make", lambda stock, tag, n=None, unit=m4cache.UNIT, **kw:
                        made.append((stock, unit, kw)) or {"modules": {}, "features": []})
    monkeypatch.setattr(release, "pack_check", lambda stock, cache: checked.append((stock, cache)))
    monkeypatch.setattr(sys, "argv", ["release.py", "s.hxf", "v9.9.9", "--xl-stock", "xl.hxf", "--dry-run"])
    release.main()
    assert made == [("s.hxf", m4cache.UNIT, {"one_pass": True, "payload": True}),
                    ("xl.hxf", m4cache.XL_UNIT, {"one_pass": True, "payload": True})]
    assert checked == [("s.hxf", str(tmp_path / "build" / "m4cache.json"))]


def test_release_needs_node_and_npm(monkeypatch):
    import sys
    import release
    monkeypatch.setattr(release, "check_version", lambda tag, text: None)
    monkeypatch.setattr(release.shutil, "which", lambda tool: None if tool == "npm" else "/bin/" + tool)
    monkeypatch.setattr(sys, "argv", ["release.py", "s.hxf", "v9.9.9", "--xl-stock", "xl.hxf"])
    with pytest.raises(SystemExit, match="npm is needed"):
        release.main()


def test_release_pyodide_is_the_workers():
    import re
    import release
    v = release.pyodide_version()
    assert re.fullmatch(r"\d+\.\d+\.\d+", v) and f"/pyodide/v{v}/full/" in open(release.WORKER).read()


@pytest.mark.parametrize("same", [True, False])
def test_release_pack_check_compares_pyodide_with_build_py(monkeypatch, same):
    import hashlib
    import release
    seen = []

    def run(argv, **kw):
        seen.append(argv[0] if argv[0] in ("npm", "node") else "build.py")
        if argv[0] == "npm":
            assert "--ignore-scripts" in argv
        if argv[0] == "node":
            assert argv[-2].endswith("nam_lite.l6ia")
            return type("R", (), {"returncode": 0, "stdout": hashlib.md5(b"hxf").hexdigest() if same else "other", "stderr": ""})()
        if argv[0] != "npm":
            assert kw["env"]["HX_A"] == "1" and kw["env"]["HX_NAM_SLOTS"] == "2" and kw["env"][m4asm.CACHE].endswith("c.json")
            open(argv[argv.index("-o") + 1], "wb").write(b"hxf")
        return type("R", (), {"returncode": 0, "stdout": "ALL OK", "stderr": ""})()
    monkeypatch.setattr(release.subprocess, "run", run)
    monkeypatch.setattr(m4cache, "combos", lambda: [["HX_A", "HX_B", "HX_NAM_SLOTS=2"], ["HX_A", "HX_NAM_SLOTS=2"]])
    monkeypatch.setattr(m4cache, "page_default", lambda every: every[1])
    if same:
        release.pack_check("stock.hxf", "c.json")
    else:
        with pytest.raises(SystemExit, match="Pyodide packs HX_A\\+HX_NAM_SLOTS=2 to other"):
            release.pack_check("stock.hxf", "c.json")
    assert seen == ["build.py", "npm", "node"]


def _fake_step_script(calls):
    def script(args, cwd):
        calls.append(args)
        with open(args[4], 'wb') as f:
            f.write(b'out of ' + open(args[3], 'rb').read())
        return 0, 'ran'
    return script


def test_step_runs_a_nam_step_once(monkeypatch, tmp_path):
    import sys
    stock, memo = tmp_path / "stock.hxf", tmp_path / "memo"
    stock.write_bytes(b"stock")
    memo.mkdir()
    calls = []
    monkeypatch.setattr(m4cache, "_script", _fake_step_script(calls))
    m4cache._know(str(stock), "stock")
    for work in ("w1", "w2"):
        (tmp_path / work).mkdir()
        out = tmp_path / work / "nam_lite_0.l6ia"
        r = m4cache._step(str(memo), None, [sys.executable, "tools/patch_amp.py", "remove-model", str(stock), str(out),
                                            "--preset-id", "555"], cwd=str(tmp_path))
        assert r.returncode == 0 and r.stdout == "ran" and out.read_bytes() == b"out of stock"
    assert len(calls) == 1


def test_step_runs_a_step_on_an_unknown_input_every_time(monkeypatch, tmp_path):
    # a file the memo didn't make (patch_menu.py's output) may hold anything
    import sys
    memo = tmp_path / "memo"
    memo.mkdir()
    calls = []
    monkeypatch.setattr(m4cache, "_script", _fake_step_script(calls))
    for work in ("w1", "w2"):
        (tmp_path / work).mkdir()
        base = tmp_path / work / "nam_lite_menu.l6ia"
        base.write_bytes(work.encode())
        m4cache._step(str(memo), None, [sys.executable, "tools/patch_amp.py", "patch", str(base),
                                        str(tmp_path / work / "nam_lite.l6ia")], cwd=str(tmp_path))
        assert (tmp_path / work / "nam_lite.l6ia").read_bytes() == b"out of " + work.encode()
    assert len(calls) == 2


def test_step_payload_pins_skip_the_pack(monkeypatch, tmp_path):
    import hashlib
    import sys
    image = tmp_path / "nam_lite.l6ia"
    image.write_bytes(b"image")
    monkeypatch.setattr(m4cache, "_script", lambda args, cwd: pytest.fail("packed"))
    pins = {}
    m4cache._step(str(tmp_path), pins, [sys.executable, "tools/hxf.py", "pack", str(image), str(tmp_path / "o.hxf"),
                                        "--donor", "stock.hxf"], cwd=str(tmp_path))
    assert pins == {"payload": hashlib.md5(b"image").hexdigest()} and not (tmp_path / "o.hxf").exists()
    ran = []
    monkeypatch.setattr(m4cache, "_script", lambda args, cwd: ran.append(args) or (0, ""))
    pins = {"pack": True}
    m4cache._step(str(tmp_path), pins, [sys.executable, "tools/hxf.py", "pack", str(image), str(tmp_path / "o.hxf"),
                                        "--donor", "stock.hxf"], cwd=str(tmp_path))
    assert pins["payload"] == hashlib.md5(b"image").hexdigest() and len(ran) == 1


def _one_pass_fakes(monkeypatch, module, through_cache):
    import concurrent.futures as cf
    monkeypatch.setattr(m4cache.cf, "ProcessPoolExecutor", cf.ThreadPoolExecutor)
    monkeypatch.setattr(m4cache, "_took",
                        lambda stock, c, memo, unit, payload: (m4cache.combo_key(c), {m4cache.combo_key(c): module}))
    sampled = []

    def built_here(stock, c, cache, memo, unit, payload):
        sampled.append(c)
        assert memo is None
        assert json.load(open(cache))["modules"][m4cache.combo_key(c)] == module
        return through_cache(c)
    monkeypatch.setattr(m4cache, "built_here", built_here)
    return sampled


ONE_PASS = [["HX_A", "HX_NAM_SLOTS=3"], ["HX_B", "HX_NAM_SLOTS=3"], ["HX_A", "HX_NAM_SLOTS=0"], ["HX_B", "HX_NAM_SLOTS=0"]]


def test_one_pass_builds_the_first_of_each_slot_count_through_the_cache(monkeypatch):
    module = {"code": "00bf", "symbols": {"go": 0}}
    sampled = _one_pass_fakes(monkeypatch, module, m4cache.combo_key)
    md5, mods, whole = m4cache._one_pass("stock.hxf", ONE_PASS, 2, m4cache.UNIT, False)
    assert md5 == {m4cache.combo_key(c): m4cache.combo_key(c) for c in ONE_PASS}
    assert mods == {m4cache.combo_key(c): module for c in ONE_PASS}
    first = sorted(m4cache.combo_key(c) for c in (ONE_PASS[0], ONE_PASS[2]))
    assert sorted(map(m4cache.combo_key, sampled)) == first and sorted(whole) == first


def test_one_pass_payload_pins_the_sample_hxf_too(monkeypatch):
    # the page's default and the first of each slot count: their .hxf MD5 beside every image's
    import concurrent.futures as cf
    every = ONE_PASS + [["HX_A", "HX_B", "HX_NAM_SLOTS=2"], ["HX_A", "HX_NAM_SLOTS=2"]]
    monkeypatch.setattr(m4cache, "page_default", lambda every, unit: every[5])
    monkeypatch.setattr(m4cache.cf, "ProcessPoolExecutor", cf.ThreadPoolExecutor)
    monkeypatch.setattr(m4cache, "_took", lambda stock, c, memo, unit, payload: ("image " + m4cache.combo_key(c), {}))
    monkeypatch.setattr(m4cache, "built_here", lambda stock, c, cache, memo, unit, payload:
                        ("hxf " + m4cache.combo_key(c), "image " + m4cache.combo_key(c))
                        if payload == "both" and memo is None else pytest.fail())
    md5, mods, whole = m4cache._one_pass("stock.hxf", every, 2, m4cache.UNIT, True)
    assert md5 == {m4cache.combo_key(c): "image " + m4cache.combo_key(c) for c in every}
    assert whole == {m4cache.combo_key(c): "hxf " + m4cache.combo_key(c) for c in (ONE_PASS[0], ONE_PASS[2], every[4], every[5])}


def test_one_pass_stops_when_a_build_through_the_cache_differs(monkeypatch):
    _one_pass_fakes(monkeypatch, {"code": "00bf", "symbols": {}}, lambda c: "another")
    with pytest.raises(SystemExit, match="through the cache"):
        m4cache._one_pass("stock.hxf", ONE_PASS, 2, m4cache.UNIT, False)


def test_one_pass_stops_when_the_cache_lost_a_module(monkeypatch):
    # #163's failure: a module a build took, which the written cache doesn't give back as it was (a tuple comes back a list)
    _one_pass_fakes(monkeypatch, {"code": "00bf", "symbols": {"go": (0,)}}, m4cache.combo_key)
    with pytest.raises(SystemExit, match="lost a module"):
        m4cache._one_pass("stock.hxf", ONE_PASS, 2, m4cache.UNIT, False)


def test_make_payload_pins_need_one_pass(monkeypatch):
    monkeypatch.delenv(m4asm.CACHE, raising=False)
    with pytest.raises(SystemExit, match="one_pass"):
        m4cache.make("stock.hxf", payload=True)


def test_step_without_a_memo_runs_every_time(monkeypatch, tmp_path):
    import sys
    stock = tmp_path / "stock.hxf"
    stock.write_bytes(b"stock")
    calls = []
    monkeypatch.setattr(m4cache, "_script", _fake_step_script(calls))
    m4cache._know(str(stock), "stock")
    for work in ("w1", "w2"):
        (tmp_path / work).mkdir()
        m4cache._step(None, None, [sys.executable, "tools/patch_amp.py", "remove-model", str(stock),
                                   str(tmp_path / work / "nam_lite_0.l6ia")], cwd=str(tmp_path))
    assert len(calls) == 2


class _Checks(html.parser.HTMLParser):
    """The NAM box, the checked slot radio and the ticked data-dsp / data-option boxes of web/index.html, read as a browser does."""

    def __init__(self):
        super().__init__()
        self.box, self.nam, self.slots, self.on = None, False, None, []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "data-dsp" in a or "data-option" in a:
            self.box = a.get("data-dsp") or a.get("data-option")
        elif tag == "input" and a.get("id") == "namOn":
            self.nam = "checked" in a
        elif tag == "input" and a.get("name") == "slots" and "checked" in a:
            self.slots = int(a["value"])
        elif tag == "input" and a.get("type") == "checkbox" and self.box:
            if "checked" in a:
                self.on.append(self.box)
            self.box = None


def test_page_default_is_what_the_page_ticks_as_it_opens():
    import block3
    page = _Checks()
    page.feed(open(m4cache.PAGE).read())
    assert page.nam
    dsp = [f for f in page.on if f in m4cache.web_dsp()]
    options = [f for f in page.on if f in m4cache.web_options()]
    want = m4cache.web_flags() + m4cache.with_riders(dsp) + options + [m4cache.slots_flag(page.slots)]
    assert block3.fits(page.slots, m4cache.with_riders(dsp))           # else the page itself moves to the most that fit
    assert m4cache.combo_key(m4cache.page_default(m4cache.combos())) == m4cache.combo_key(want)
    assert m4cache.page_default(m4cache.combos(m4cache.XL_UNIT), m4cache.XL_UNIT) in m4cache.combos(m4cache.XL_UNIT)


def test_page_default_takes_the_most_slots_that_fit(monkeypatch, tmp_path):
    page = tmp_path / "index.html"
    page.write_text('<input type="checkbox" id="namOn" checked>'
                    '<input type="radio" name="slots" value="3"><input type="radio" name="slots" value="2" checked>'
                    '<input type="radio" name="slots" value="1">'
                    '<div class="feat" data-dsp="HX_D" hidden><label><input type="checkbox" checked> D</label></div>'
                    '<div class="feat" data-dsp="HX_E" hidden><label><input type="checkbox"> E</label></div>'
                    '<div class="feat" data-option="HX_X" hidden><label><input type="checkbox" checked> X</label></div>')
    monkeypatch.setattr(m4cache, "web_flags", lambda unit: ["HX_A"])
    monkeypatch.setattr(m4cache, "web_options", lambda unit: ["HX_X"])
    monkeypatch.setattr(m4cache, "web_dsp", lambda unit: ["HX_D", "HX_E"])
    monkeypatch.setattr(m4cache, "web_with", lambda unit: {})
    every = [["HX_A", "HX_D", "HX_X", "HX_NAM_SLOTS=1"], ["HX_A", "HX_D", "HX_X", "HX_NAM_SLOTS=0"], ["HX_A", "HX_NAM_SLOTS=2"]]
    assert m4cache.page_default(every, index=str(page)) == every[0]          # 2 doesn't fit D: 3 doesn't either, 1 does
    assert m4cache.page_default(every[1:], index=str(page)) is None          # NAM is on: the page never picks 0 for it
    assert m4cache.page_checks(str(page)) == {"nam": True, "radios": [3, 2, 1], "slots": 2, "dsp": ["HX_D"], "options": ["HX_X"]}


def test_make_payload_pins_every_image_where_the_worker_reads_them(monkeypatch):
    # web/firmware-worker.js pinFor reads payload_md5[unit][combo_key] and md5[unit][combo_key]
    import block3
    monkeypatch.delenv(m4asm.CACHE, raising=False)
    monkeypatch.setattr(m4cache, "web_flags", lambda unit: ["HX_A"])
    monkeypatch.setattr(m4cache, "web_options", lambda unit: [])
    monkeypatch.setattr(m4cache, "web_dsp", lambda unit: [])
    monkeypatch.setattr(m4cache, "box_less", lambda unit: [])
    monkeypatch.setattr(block3, "SLOTS", (2, 0))
    every = [["HX_A", "HX_NAM_SLOTS=2"], ["HX_A", "HX_NAM_SLOTS=0"]]
    images = {m4cache.combo_key(c): "image " + m4cache.combo_key(c) for c in every}
    sample = {m4cache.combo_key(every[0]): "hxf"}
    monkeypatch.setattr(m4cache, "_one_pass", lambda stock, e, n, unit, payload:
                        (images, {"k": {"code": "00bf", "symbols": {}}}, sample) if payload and e == every else pytest.fail())
    cache = m4cache.make("stock.hxf", "v1", 1, unit=m4cache.UNIT, one_pass=True, payload=True)
    assert cache["payload_md5"] == {"HX_Stomp": images} and cache["md5"] == {"HX_Stomp": sample}
    assert cache["modules"] == {"k": {"code": "00bf", "symbols": {}}} and cache["features"] == ["HX_A"]
    assert set(cache) == {"release", "unit", "features", "options", "dsp", "md5", "payload_md5", "modules"}

#!/usr/bin/env python3
"""Build HXtra, HX Stomp or HX Stomp XL firmware 3.80.0, from your own copy of the stock firmware.

usage: python3 build.py HX_Stomp_v3.80.0_0x103966115.hxf [-o out.hxf] [--no-check] [--work dir]
                        [--splash picture [--splash-fit fill|fit]] [--splash-text "text" [--splash-glyph EMOJI=picture ...]]

The input is Line 6's own HX Stomp or HX Stomp XL firmware file, version 3.80.0
(Line 6 Updater keeps a copy; see README.md). Nothing of it is in this
repository: the build reads it, adds HXtra features and writes a new .hxf
(default build/<unit>_v3.80.0_HXtra.hxf) for Line 6 Updater, with NAM A2 Lite on either unit. Its steps write their files in build/,
or in --work's directory: builds that run at once each need their own (tools/m4cache.py).

NAM A2 Lite runs as up to three blocks at once, each playing its own capture from a User IR slot.
HX_NAM_SLOTS=3, 2, 1 or 0 sets how many (0: no NAM A2 Lite); unset, the most that
leave room in Block 3 for the DSP features that are on (tools/block3.py: HX_GR=1 gives 2). The block's title shows the selected IR's name.
Amp > NAM > NAM A2 Lite, ten knobs: Input, Treble, Output, Polarity, Bass,
Mid, Model, Mid Freq, Q, High Cut. See STEPS.

Steps:
  1. tools/sharc/nam_multi.py: the SHARC kernel (none with HX_NAM_SLOTS=0, which skips steps 2 and 3's kernel too), checked in the simulator
     against src/sharc/nam_a2.asm bit for bit, each block on its own capture
     (--no-check skips it, ~2 min)
  2. tools/patch_amp.py, STEPS: the model (each block with its own
     SDRAM block), its menu entry and the IR name in the block title
  3. tools/patch_amp.py patch: the kernel into the SHARC boot stream
     (first: tools/patch_menu.py, the HXtra features of tools/features; --splash, --splash-fit,
     --splash-text and --splash-glyph are the splash feature's HX_SPLASH, HX_SPLASH_FIT, HX_SPLASH_TEXT and HX_SPLASH_GLYPHS;
     with HX_CLICK=1, then tools/patch_click.py: the Metronome block; with HX_HOLD_SUSTAIN=1, tools/patch_hold_sustain.py: the Hold
     Sustain block; with HX_ADAPTIVE_GATE=1, tools/patch_adaptive_gate.py: the Adaptive Gate block (HX Stomp only);
     with HX_MIDI_BLOCK=1, tools/patch_midi.py: the MIDI block;
     with HX_PHONES_BLOCK=1, tools/patch_phones.py: the Phones block and HP Block;
     with HX_FX_GATE=1, tools/patch_gate.py: the gate in
     the FX Loop and Return blocks; with HX_GATE_SC=1, tools/patch_sidechain.py: the Noise Gate's Input Sidechain;
     with HX_DIST_XOVER=1, tools/patch_dist.py: Freq, Mode and Mix on the mono distortions, and tools/patch_autogain.py:
       Global Setting Auto-Gain's DSP code;
     with HX_IO_METER=1 (HX Stomp only), tools/patch_iometer.py: the I/O meters' DSP code;
     with HX_OVERLOAD_GUARD=1 (HX Stomp only), tools/patch_overload.py: Overload Guard's DSP code;
     with HX_GR=1, tools/patch_comp.py: the GR meter's compressor knobs and DSP code;
     with HX_DIST_XOVER=1, last, tools/e4_compact.py: Entry 4 without dead copies, and the space each limited part uses)
  4. tools/l6ia_verify.py: every checksum of the result
  5. tools/hxf.py pack: the .hxf
"""
import hashlib
import os
import subprocess
import sys

STOCK_MD5 = {
    "a2cd8f4ae56f49415380270ebc484bf1": "HX_Stomp",       # HX_Stomp_v3.80.0_0x103966115.hxf
    "329e3a26d60d3de1988b6785fa833ee1": "HX_Stomp_XL",   # HX_Stomp_XL_v3.80.0_0x103966115.hxf
}
# The kernel and the patch_amp.py steps (tests/test_web_build.py keeps web/firmware-worker.js's copies
# equal). Each step reads the previous one's output: patch_amp.py CMD IN OUT ARGS...
#
# NAM A2 Lite with ten knobs and a tone stack in Amp > NAM, on Xenomorph Fuzz Mono's preset ID 555 (that
# stock model is removed), the knobs type for type on its own so HX Edit keeps NAM blocks and their
# values, in live order: Input, Treble, Output | Polarity, Bass, Mid | Model, Mid Freq, Q | High Cut.
# Tone stack (the kernel's --mid-sweep): Bass a 150 Hz shelf, Mid a peak at Mid Freq (150..3000 Hz)
# with Q 0.7/1.4/2.8, Treble a 2.5 kHz peak, High Cut a low-pass (10.0 off); +-12 dB, flat at 5.0.
# Presets saved with an earlier NAM build (IDs 147/148, or 461) don't open as NAM in this one.
KERNEL = {"HX_Stomp": ["tools/sharc/nam_multi.py", "--mid-sweep"],
          "HX_Stomp_XL": ["tools/sharc/nam_multi.py", "--mid-sweep"]}
NAM_EQ = [
    ["remove-model", "--preset-id", "555"],
    ["add-fx-model", "--knobs", "eq", "--name", "HD2_DistNAMLite", "--display-name", "NAM A2 Lite",
     "--category", "distortion", "--folder", "NAM", "--preset-id", "555", "--dsp-cost", "2275",
     "--sdram-words", "0x5000", "--dm-words", "0x303", "--pm-words", "0x147"],
    ["move-folder", "--name", "NAM", "--from", "2", "--to", "12"],
    ["ir-title", "--fx-preset-id", "555", "--knob", "6"],
]
# model-int: NAM's Model as a whole number.
STEPS = {"HX_Stomp": NAM_EQ + [["model-int"]], "HX_Stomp_XL": NAM_EQ + [["model-int"]]}
# The largest Entry 3 an HX Stomp is known to load amps from; at 0xf3888 it drops every amp and preamp [verified on unit]
E3_MAX = 0xf10f0
HERE = os.path.dirname(os.path.abspath(__file__))


def kernel(unit, slots=3):
    """KERNEL[unit] for `slots` NAM slots (1..3)."""
    return KERNEL[unit] + ([] if slots == 3 else ["--slots", str(slots)])


def run(*args):
    print("$ " + " ".join(args[1:] if args[0] == sys.executable else args), flush=True)
    r = subprocess.run(list(args), cwd=HERE, capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    if r.returncode:
        sys.stderr.write(r.stderr)
        sys.exit(f"build.py: step failed ({args[1]})")
    return r.stdout


def main():
    argv = sys.argv[1:]
    if not argv or argv[0].startswith("-"):
        sys.exit(__doc__)
    stock = os.path.abspath(argv[0])
    md5 = hashlib.md5(open(stock, "rb").read()).hexdigest()
    if md5 not in STOCK_MD5:
        sys.exit(f"{stock}: MD5 {md5}, not stock HX Stomp or HX Stomp XL 3.80.0 firmware.")
    unit = STOCK_MD5[md5]
    print(f"stock firmware: {unit.replace('_', ' ')} 3.80.0")
    if unit != "HX_Stomp" and os.environ.pop("HX_IO_METER", None):
        print("HX_IO_METER: the I/O meters are HX Stomp only, left out")
    splash = os.path.abspath(argv[argv.index("--splash") + 1]) if "--splash" in argv else None
    splash_text = argv[argv.index("--splash-text") + 1] if "--splash-text" in argv else None
    splash_fit = argv[argv.index("--splash-fit") + 1] if "--splash-fit" in argv else "fill"
    if splash:
        os.environ.update(HX_SPLASH=splash, HX_SPLASH_FIT=splash_fit)
    if splash_text:
        os.environ["HX_SPLASH_TEXT"] = splash_text
    glyphs = [argv[i + 1].split("=", 1) for i, a in enumerate(argv) if a == "--splash-glyph"]
    if any(len(g) != 2 for g in glyphs):
        sys.exit("build.py: --splash-glyph takes EMOJI=picture")
    if glyphs:
        os.environ["HX_SPLASH_GLYPHS"] = ",".join(f"{e}={os.path.abspath(path)}" for e, path in glyphs)
    out = os.path.abspath(argv[argv.index("-o") + 1]) if "-o" in argv else \
        os.path.join(HERE, "build", f"{unit}_v3.80.0_HXtra.hxf")
    build = os.path.abspath(argv[argv.index("--work") + 1]) if "--work" in argv else os.path.join(HERE, "build")
    os.makedirs(build, exist_ok=True)
    asm = os.path.join(build, "nam_lite.asm")
    image = os.path.join(build, "nam_lite.l6ia")
    titled = os.path.join(build, "nam_lite_title.l6ia")
    py = sys.executable

    sys.path.insert(0, os.path.join(HERE, "tools"))
    import block3
    slots = block3.slots()
    print(f"NAM slots: {slots}")
    if slots:
        run(py, *kernel(unit, slots), "-o", asm, *([] if "--no-check" in argv else ["--check"]))
    src = stock
    for k, step in enumerate(STEPS[unit] if slots else []):
        dst = os.path.join(build, f"nam_lite_{k}.l6ia")
        run(py, "tools/patch_amp.py", step[0], src, dst, *step[1:])
        if src != stock:
            os.remove(src)
        src = dst
    base = src
    run(py, "tools/patch_menu.py", base, titled, "--cwd", os.getcwd(), "--device", unit)
    if base == stock:
        base = os.path.join(build, "nam_lite_menu.l6ia")
    os.replace(titled, base)
    if slots:
        run(py, "tools/patch_amp.py", "patch", base, image, "--asm", asm)
    else:
        os.replace(base, image)
    if os.environ.get("HX_CLICK"):
        run(py, "tools/patch_click.py", image, titled, "--device", unit)
        os.replace(titled, image)
    if os.environ.get("HX_HOLD_SUSTAIN"):
        # before the MIDI block's step: it takes the primitive after Hold Sustain's (tools/fx_block.py free_prim)
        run(py, "tools/patch_hold_sustain.py", image, titled)
        os.replace(titled, image)
    if os.environ.get("HX_ADAPTIVE_GATE"):
        if unit != "HX_Stomp":
            sys.exit("build.py: HX_ADAPTIVE_GATE is not ported to the HX Stomp XL")
        run(py, "tools/patch_adaptive_gate.py", image, titled)
        os.replace(titled, image)
    if os.environ.get("HX_MIDI_BLOCK"):
        # beside the Metronome, before patch_gate and patch_sidechain move Entry 3's strings and model table back home: an add-model
        # after them copies both to the tail again
        run(py, "tools/patch_midi.py", image, titled)
        os.replace(titled, image)
    if os.environ.get("HX_PHONES_BLOCK"):
        # as the MIDI block's; before patch_usbmon.py, which leaves the phones' writer and the Level gain's control to its wrappers
        run(py, "tools/patch_phones.py", image, titled)
        os.replace(titled, image)
    if os.environ.get("HX_FX_GATE"):
        run(py, "tools/patch_gate.py", image, titled)
        os.replace(titled, image)
    if os.environ.get("HX_GATE_SC"):
        run(py, "tools/patch_sidechain.py", image, titled)
        os.replace(titled, image)
    if os.environ.get("HX_USB_MONITOR"):
        run(py, "tools/patch_usbmon.py", image, titled)
        os.replace(titled, image)
    if os.environ.get("HX_DIST_XOVER"):
        if unit != "HX_Stomp":
            sys.exit("build.py: HX_DIST_XOVER is not ported to the HX Stomp XL")
        # after every step that adds a model, before patch_comp: its knobs live in the tails those steps rebuild
        run(py, "tools/patch_dist.py", image, titled)
        os.replace(titled, image)
        # after patch_usbmon and patch_phones, before patch_diblend: DI Blend's wrapper of the Level gain's control function is outermost
        run(py, "tools/patch_autogain.py", image, titled)
        os.replace(titled, image)
    if os.environ.get("HX_DI_BLEND"):
        # after patch_phones, patch_sidechain and patch_usbmon: it wraps what they leave in the registry, 0x80's control
        # function outermost
        run(py, "tools/patch_diblend.py", image, titled)
        os.replace(titled, image)
    if os.environ.get("HX_IO_METER"):
        # after patch_diblend: its wrappers hand on to what DI Blend's leave in the registry
        run(py, "tools/patch_iometer.py", image, titled)
        os.replace(titled, image)
    if os.environ.get("HX_OVERLOAD_GUARD"):
        if unit != "HX_Stomp":
            sys.exit("build.py: HX_OVERLOAD_GUARD is not ported to the HX Stomp XL")
        run(py, "tools/patch_overload.py", image, titled)
        os.replace(titled, image)
    if os.environ.get("HX_GR"):
        # last: every step that adds a model rebuilds the Entry 3 and 4 tails the knobs live in
        run(py, "tools/patch_comp.py", image, titled)
        os.replace(titled, image)
    if os.environ.get("HX_DIST_XOVER"):
        # last on Entry 4: drops the dead copies later steps leave behind patch_dist's compact layout, and reports the space used
        run(py, "tools/e4_compact.py", image, titled, "--report", hex(E3_MAX))
        os.replace(titled, image)
    verify = [py, "tools/l6ia_verify.py", image]
    if unit == "HX_Stomp":
        verify += ["--e3-max", hex(E3_MAX)]
    report = run(*verify)
    if "ALL OK" not in report:
        sys.exit("build.py: the image failed its check")
    run(py, "tools/hxf.py", "pack", image, out, "--donor", stock)
    if slots:
        os.remove(base)
    print(f"\nDone: {out}\nInstall it with Line 6 Updater (Choose File); see README.md first.")


if __name__ == "__main__":
    main()

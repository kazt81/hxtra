# Building HXtra

Most people never need this page: the [setup page](https://wisemandenny.github.io/hxtra/web/) does the whole build in your browser. Build from the command line to pick features one by one, to use your own boot picture, or to work on HXtra.

## Requirements

- An **HX Stomp**, or an HX Stomp XL (see [HX Stomp XL](#hx-stomp-xl)). `build.py` refuses any other firmware file.
- Line 6's firmware 3.80.0 for the selected device. The build checks the MD5 and refuses any other file:
  - `HX_Stomp_v3.80.0_0x103966115.hxf`, MD5 `a2cd8f4ae56f49415380270ebc484bf1`. Download it from [line6.com](https://line6.com/software/readeula.html?rid=12906); you need to sign in with a free Line 6 (Helix) account to get the download.
  - `HX_Stomp_XL_v3.80.0_0x103966115.hxf`, MD5 `329e3a26d60d3de1988b6785fa833ee1`. Download it from [line6.com](https://line6.com/software/).
- Python 3.10 or newer with `numpy`: `pip install numpy`. To run a build from RAM from the command line, also `pyusb` and `dfu-util`.
- For every feature but the boot screen and real block names, clang: their M4 code is assembled with it at build time. On a Mac, Apple's Command Line Tools (`xcode-select --install`); on Linux or WSL, `apt install clang` (clang 18 gives the same bytes as Apple's). `tools/m4asm.py` takes `HX_CLANG` (a path, or a name on `PATH`) first, then the Command Line Tools' clang, then `clang` on `PATH`. For the boot screen, macOS converts pictures (`sips`) and renders emoji (`swift`); elsewhere give a 320x240 PNG and `--splash-glyph` pictures.
- **Line 6 Updater** to install, and **HX Edit** to import captures.

## Build

```sh
git clone https://github.com/wisemandenny/hxtra.git
cd hxtra
python3 build.py path/to/HX_Stomp_v3.80.0_0x103966115.hxf
```

This writes `build/HX_Stomp_v3.80.0_HXtra.hxf`. It takes about 2 minutes, most of it the kernel check of step 1. The build:

1. Assembles the NAM kernel for the NAM slot count and runs it in the SHARC simulator, checking every block's output bit for bit against a reference NAM A2 implementation (`src/sharc/nam_a2.asm`). Add `--no-check` to skip this step.
2. Adds NAM A2 Lite in place of Xenomorph Fuzz Mono (preset ID 555): `tools/patch_amp.py remove-model`, `add-fx-model --knobs eq`, `move-folder` (into Amp > NAM) and `ir-title --knob 6` (the IR name in the block title, from the Model knob). These are `build.py`'s `STEPS`.
3. Adds the HXtra features that are turned on to the main application (`tools/patch_menu.py`, from `tools/features/`); on the HX Stomp XL, only the ported ones (see [HX Stomp XL](#hx-stomp-xl)).
4. Adds the kernel to the DSP's boot code (`patch_amp.py patch`).
5. Recomputes and verifies every checksum: the container MD5, the archive Fletcher-32 and CRC-32, and the image CRCs.

For XL, supply its stock file instead. NAM A2 Lite uses the same slot counts and DSP memory budget as on the HX Stomp. Only features marked `XL_PORTED` are supported on XL.

The build is deterministic. The default HX Stomp build (no switches) has MD5 `4638b4a8d91a57082af956073544391b`, pinned in `tests/test_firmware.py`.

A default build changes only 5 of the 15 parts of the firmware: the main application, the DSP program, the model list, the DSP graph library and the image store (the boot picture; emoji in the boot text also change the font table). **The bootloader is never touched**, which is what keeps [recovery](https://wisemandenny.github.io/hxtra/web/#recovery) possible.

To add features, set their switches (the [features page](https://wisemandenny.github.io/hxtra/web/features.html) describes each feature):

| Feature | Switch |
|---|---|
| [Extra tuner settings](https://wisemandenny.github.io/hxtra/web/features.html#tuner-settings) | `HX_TUNER=1` |
| [BPM Display](https://wisemandenny.github.io/hxtra/web/features.html#bpm) | `HX_BPM=1` |
| [DSP Usage Display](https://wisemandenny.github.io/hxtra/web/features.html#dsp-usage-display) | `HX_DSP_METER=1` |
| [I/O Meters](https://wisemandenny.github.io/hxtra/web/features.html#io-meters) | `HX_IO_METER=1` |
| [Breathing Line](https://wisemandenny.github.io/hxtra/web/features.html#breathing-line) | `HX_BREATHING_LINE=1` |
| [More Snapshots (4-6)](https://wisemandenny.github.io/hxtra/web/features.html#more-snapshots) | `HX_MORE_SNAPSHOTS=1` |
| [TAP LED Color](https://wisemandenny.github.io/hxtra/web/features.html#tap-led-color) | `HX_TAP_COLOR=1` |
| [Preset Mode LED Color](https://wisemandenny.github.io/hxtra/web/features.html#preset-led-color) | `HX_PRESET_COLOR=1` |
| [Label Color](research/features/label-color.md) | `HX_LABEL_COLOR=1` |
| [Tap Command](https://wisemandenny.github.io/hxtra/web/features.html#tap-command) | `HX_CC_TAP=1` |
| [Footswitch View](https://wisemandenny.github.io/hxtra/web/features.html#footswitch-view) | `HX_FOOTSWITCH_VIEW=1` |
| [More Blocks](https://wisemandenny.github.io/hxtra/web/features.html#more-blocks) | `HX_MORE_BLOCKS=1` |
| [Real Block Names](https://wisemandenny.github.io/hxtra/web/features.html#real-block-names) | `HX_REAL_NAMES=1` |
| [EXP Display](https://wisemandenny.github.io/hxtra/web/features.html#exp-display) | `HX_EXP_DISPLAY=1` |
| [FX Loop Noise Gate](https://wisemandenny.github.io/hxtra/web/features.html#fx-loop-gate) | `HX_FX_GATE=1` |
| [Noise Gate Input Sidechain](https://wisemandenny.github.io/hxtra/web/features.html#gate-sidechain) | `HX_GATE_SC=1` |
| [Foot Switch Long Press](https://wisemandenny.github.io/hxtra/web/features.html#long-press) | `HX_LONG_PRESS=1` |
| [Virtual Footswitches (FS6-10)](https://wisemandenny.github.io/hxtra/web/features.html#virtual-footswitches) | `HX_LONG_PRESS=1`, with Foot Switch Long Press |
| [Looper](https://wisemandenny.github.io/hxtra/web/features.html#looper) | `HX_LOOPER=1` |
| [FS Mode Cycle](https://wisemandenny.github.io/hxtra/web/features.html#fs-mode-cycle) | `HX_FS_MODE_CYCLE=1` |
| [Metronome](https://wisemandenny.github.io/hxtra/web/features.html#metronome) | `HX_CLICK=1` |
| [USB & Send Routing](https://wisemandenny.github.io/hxtra/web/features.html#usb-monitoring) | `HX_USB_MONITOR=1` |
| [MIDI Block](https://wisemandenny.github.io/hxtra/web/features.html#midi-block) | `HX_MIDI_BLOCK=1` |
| [Phones Block](https://wisemandenny.github.io/hxtra/web/features.html#phones-block) | `HX_PHONES_BLOCK=1` |
| [Volume Off](https://wisemandenny.github.io/hxtra/web/features.html#volume-off) | `HX_VOLUME_OFF=1` |
| [Lit Snapshot Switches](https://wisemandenny.github.io/hxtra/web/features.html#cycling-snapshots) | `HX_CC_SNAP_LIT=1` |
| [Compressor Gain Reduction Meter](https://wisemandenny.github.io/hxtra/web/features.html#gr-meter) | `HX_GR=1` |
| [DI Blend](https://wisemandenny.github.io/hxtra/web/features.html#di-blend) | `HX_DI_BLEND=1` |
| [Distortion Mix](https://wisemandenny.github.io/hxtra/web/features.html#distortion-mix) | `HX_DIST_XOVER=1` |
| [Hold Sustain](https://wisemandenny.github.io/hxtra/web/features.html#hold-sustain) | `HX_HOLD_SUSTAIN=1` |
| [Overload Guard](research/features/overload-guard.md) | `HX_OVERLOAD_GUARD=1` |
| [NAM A2 Lite](https://wisemandenny.github.io/hxtra/web/features.html#nam-a2-lite) | `HX_NAM_SLOTS=3`, `2`, `1`, `0` (off); unset, the most that fit; the setup page offers 2 at most |
| [Boot screen](#boot-screen) | `--splash`, `--splash-text` |

Switches combine. The Metronome, the FX Loop gate, the GR meter, DI Blend, Distortion Mix, USB & Send Routing, Input Sidechain, the MIDI and Phones blocks, the Hold Sustain block, the I/O Meters and Overload Guard put code on the DSP, in the room NAM A2 Lite's blocks leave in Block 3 and in Entry 2, the DSP's boot stream (`python3 tools/block3.py` prints both; the Hold Sustain block fits only beside 1 NAM slot or none): `HX_NAM_SLOTS=3`, `2`, `1` or `0` sets how many NAM blocks can play at once (`0`: no NAM A2 Lite, which skips steps 1, 2 and 4), and unset, `build.py` takes the most that leave room for the features you turned on. A build whose DSP features don't fit beside `HX_NAM_SLOTS` stops with what they take and what is left. For example, every feature but the boot picture:

```sh
HX_TUNER=1 HX_BPM=1 HX_DSP_METER=1 HX_BREATHING_LINE=1 HX_LONG_PRESS=1 HX_MORE_SNAPSHOTS=1 HX_CLICK=1 HX_GR=1 HX_TAP_COLOR=1 HX_PRESET_COLOR=1 HX_CC_TAP=1 HX_REAL_NAMES=1 HX_LOOPER=1 HX_EXP_DISPLAY=1 HX_FOOTSWITCH_VIEW=1 HX_MORE_BLOCKS=1 HX_VOLUME_OFF=1 HX_CC_SNAP_LIT=1 HX_FS_MODE_CYCLE=1 \
  python3 build.py path/to/HX_Stomp_v3.80.0_0x103966115.hxf
```

## Boot screen

HX Stomp and HX Stomp XL; on the HX Stomp XL the default picture is the XL's own, relabelled the same way.
```sh
python3 build.py path/to/HX_Stomp_v3.80.0_0x103966115.hxf --splash my_picture.jpg --splash-text "HXS OS v0.1"
```

- Without `--splash`, the boot picture is the stock one with "HX STOMP" relabelled "HXtra STOMP" (`tools/splash_hxtra.py`). It's made from the firmware's own pixels at build time, so the repo holds no Line 6 artwork.
- `--splash` takes any picture macOS can open (PNG, JPEG, HEIC, ...) at any size. The screen is **320x240**; a 320x240 PNG is used exactly as it is, and anything else is converted to it with macOS's `sips`: scaled to cover the screen and cropped at the centre, or with `--splash-fit fit`, scaled to fit inside it on black. Off macOS, give a 320x240 PNG.
- The loading bar crosses the picture about halfway down, and the text sits on it in the bottom 40 rows, in grey (`0xb1b1b1`), so keep the bottom darkish.
- The boot text reads "v2.0.0", the HXtra version, in place of "Firmware 3.80.0". `--splash-text` replaces it with up to 23 characters: ASCII, and emoji, each of which counts as one, e.g. `--splash-text "HXS OS v0.1 🎸"`.
- Each emoji becomes a colour glyph of the line's font, 18 px tall, level with the capitals. On macOS it's rendered from Apple Color Emoji; `--splash-glyph 🎸=guitar.png` (repeatable) gives your own picture instead, and off macOS it's required. A line with emoji is drawn white, not grey, as the firmware shows a glyph's own colours only on a white line.
- The boot screen is an HXtra feature (`tools/features/splash.py`). The flags set its inputs `HX_SPLASH`, `HX_SPLASH_FIT`, `HX_SPLASH_TEXT` and `HX_SPLASH_GLYPHS`, which work as environment variables too, as the other features' flags do.
- `python3 tools/splash_topo.py out.png [--seed N]` draws a neon contour-map picture to start from; `python3 tools/patch_splash.py export firmware.hxf out.png` saves the picture an image has now.
- The bootloader shows its own copy of the stock picture for a moment at power-on, before the firmware starts; that copy is not changed.

This also changes the image store (part 8 of the 15), and with emoji, the font table (part 7).

## Build in the browser

The setup page, **[wisemandenny.github.io/hxtra](https://wisemandenny.github.io/hxtra/web/)**, does the same build in the browser, and your file never leaves your computer: you drop your stock `.hxf` and download `HXtra_v<version>.hxf` (e.g. `HXtra_v2.0.0.hxf`), with every feature on and the ones you tick: the DSP features (how many NAM A2 Lite blocks, the GR meter, the Metronome block, the FX Loop gate, USB & Send Routing, Input Sidechain), which share the DSP memory and show what is left as you tick, and the others (Real block names). It also runs the build from RAM and converts `.nam` captures, and it reads in 10 languages. It runs `build.py`'s own commands in [Pyodide](https://pyodide.org) (`web/firmware-worker.js`); its builds have the same MD5s as `build.py`'s.

The browser has no clang to assemble the features' M4 code, so each release brings that code made in advance: `tools/m4cache.py` runs the page's features on the stock file and keeps what each module assembled to, in `m4cache.json`, with the MD5 of the build, and `tools/m4asm.py` reads it when `HX_M4_CACHE` names it. The page compares its build with that MD5 and says **Verified**. The page runs `build.py`'s other steps for them too: the Metronome block (`tools/patch_click.py`), the FX Loop gate (`tools/patch_gate.py`), and the GR meter's knobs and DSP code (`tools/patch_comp.py`). `m4cache.json` also holds the DSP memory each NAM slot count leaves and each DSP feature's cost (`"dsp"`), and the MD5 of every combination that fits. A copy of the page served from a checkout (`python3 -m http.server`, then `/web/`) has no `m4cache.json` and builds without features, unless you make one: `python3 tools/m4cache.py path/to/HX_Stomp_v3.80.0_0x103966115.hxf -o m4cache.json`. Such a cache pins each build's image as well as its `.hxf`: a Python linked with another zlib (zlib-ng, as on some Linux systems) packs the same image to another `.hxf`, and the page then says **Verified** by the image's MD5, which its log shows next to the `.hxf`'s.

Select HX Stomp XL on the setup page to build its NAM and XL-ported features. The XL release has two NAM slots and every supported web feature enabled; Real block names is the only option. XL requires its own cache; generate it for a local page with `python3 tools/m4cache.py path/to/HX_Stomp_XL_v3.80.0_0x103966115.hxf --unit HX_Stomp_XL -o m4cache-xl.json`. New releases require `--xl-stock` with the stock XL file so both unit caches are published. Older releases without the XL cache cannot build XL firmware in the browser.

The page is published only for a release, never from `main`, so it always matches one; see [Releases](../CONTRIBUTING.md#releases).

## Developer USB tools

Optional developer builds can receive control events from a computer and stream the HX Stomp's LCD over USB. These tools use HX Edit's editor service, so **close HX Edit before running them**. They are not included in the browser builder or public release builds.

Build with either or both flags, then run the resulting firmware on the unit:

```sh
HX_USB_INPUT=1 HX_SCREEN_MIRROR=1 python3 build.py path/to/HX_Stomp_v3.80.0_0x103966115.hxf
```

Use the USB input tool to press or hold a footswitch, press buttons together, turn a knob, or touch a footswitch sensor:

```sh
python3 tools/hx_input.py press fs2
python3 tools/hx_input.py press view+action
python3 tools/hx_input.py hold fs1 --seconds 1.5
python3 tools/hx_input.py turn knob3 -4
```

Capture a frame or open the live viewer and record a take with its control events:

```sh
python3 tools/hx_mirror.py shot build/screen.png
python3 tools/hx_mirror.py view --record demo.mov
```

The live viewer and `.mov` recording are macOS-only; recordings with a bare filename go in `build/recordings/`. See `python3 tools/hx_input.py --help` and `python3 tools/hx_mirror.py --help` for the other controls and capture commands.

## Try it first, from RAM

You can run the built firmware from the HX Stomp's memory for one session before you install it. Nothing is written to the HX Stomp, and turning it off and on brings back what is installed. The HX Stomp must have stock 3.80.0 installed. This is how every HXtra change is tested.

Close HX Edit, then:

```sh
python3 tools/hxf_ram.py dfu    # or hold Page Right while you power on
dfu-util -d 1fc9:000c -a 0 -D tools/ramboot/firmware-ramboot.dfu
python3 tools/hxf_ram.py run build/HX_Stomp_v3.80.0_HXtra.hxf --stock HX_Stomp_v3.80.0_0x103966115.hxf
```

The setup page's **Run from RAM** step does the same in Chrome or Edge. Presets and IRs you change during the run are lost at power-off. [RAM_RUN.md](../RAM_RUN.md) explains how it works and its limits.

Then install it with Line 6 Updater, as the [setup page](https://wisemandenny.github.io/hxtra/web/)'s install step says.

## HX Stomp XL

`build.py` also builds for the HX Stomp XL, from your own copy of its firmware 3.80.0 (`HX_Stomp_XL_v3.80.0_0x103966115.hxf`, MD5 `329e3a26d60d3de1988b6785fa833ee1`), with the same switches:

```sh
python3 build.py path/to/HX_Stomp_XL_v3.80.0_0x103966115.hxf
```

This writes `build/HX_Stomp_XL_v3.80.0_HXtra.hxf` (`-o` names another file). The published setup page can build XL only from a release that includes its XL cache, `m4cache-xl.json`; older releases without that cache cannot build XL firmware.

The port goes feature by feature ([#222](https://github.com/wisemandenny/hxtra/issues/222)). A ported feature keeps one `tools/features/<name>.py` and its HX Stomp `src/m4/<name>.s`; XL code that needs its own file goes in `src/m4/<name>_xl.s` (see [CONTRIBUTING.md](../CONTRIBUTING.md#rules)). The XL browser release includes NAM A2 Lite with two slots, the boot screen and all supported web features: `HX_BPM`, `HX_BREATHING_LINE`, `HX_CC_SNAP_LIT`, `HX_CC_TAP`, `HX_CLICK`, `HX_DSP_METER`, `HX_FX_GATE`, `HX_GATE_SC`, `HX_GR` (without its Global Settings section), `HX_LABEL_COLOR`, `HX_LONG_PRESS`, `HX_LOOPER`, `HX_MORE_SNAPSHOTS`, `HX_OVERLOAD_GUARD`, `HX_PRESET_COLOR`, `HX_REAL_NAMES`, `HX_TAP_COLOR`, `HX_TUNER`, `HX_USB_MONITOR` and `HX_VOLUME_OFF`. The XL USB In 3/4 Trim and looper ports have been tested offline, but not yet on an XL unit. Real Names is the only release option, off or on. `HX_SCREEN_MIRROR` and `HX_USB_INPUT` are XL-ported developer tools; they are not included in browser release builds.

The remaining feature switches are not ported. Enabling `HX_DI_BLEND`, `HX_DIST_XOVER`, `HX_EXP_DISPLAY`, `HX_FOOTSWITCH_VIEW`, `HX_FS_MODE_CYCLE`, `HX_MIDI_BLOCK` or `HX_PHONES_BLOCK` for an XL build stops `patch-menu` with `patch-menu: HX Stomp XL features are not ported yet`. An XL build leaves out `HX_IO_METER` and `HX_MORE_BLOCKS`.

Then run it from RAM as in [Try it first, from RAM](#try-it-first-from-ram), with `--stock` naming your HX Stomp XL file (the HX Stomp XL must have stock 3.80.0 installed), or install it with Line 6 Updater.

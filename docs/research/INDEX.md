# Research index

What is known about the HX Stomp 3.80.0 firmware, one note per part of the system. Read this page first, then open only the notes your work needs. Each line gives the note, what it covers, and when you'd need it.

Before writing anything, read [conventions.md](conventions.md): the status tags, the rules (addresses only, never Line 6 code or data) and where a new finding goes.

## Start here

| note | covers | read it when |
|---|---|---|
| [conventions.md](conventions.md) | status tags, rules, where to add a finding, the working method (RAM runs, `--writes pass`, build names) | always, before adding a finding or testing on the unit |
| [tools.md](tools.md) | every tool in `tools/` and the build switches | looking for a tool, or how to build an experiment |
| [features/engine.md](features/engine.md) | a feature module: its settings, flag, inputs, and the hooks it shares (`chain_*`) or owns (`own_entry`, `own_call`); Entries 7 and 8 access | starting a new feature, or hooking a site |
| [../resource-limits.md](../resource-limits.md) | which resources are nearly full and what changes cost | planning a feature |
| [hx-stomp-xl-3.80.md](hx-stomp-xl-3.80.md) | HX Stomp XL 3.80.0 entry sizes, fixed eMMC partition map and preset DSP limit | checking XL firmware limits |
| [ideas.md](ideas.md) | open ideas from the old notes | looking for what to do next |

## Formats

| note | covers | read it when |
|---|---|---|
| [formats/containers.md](formats/containers.md) | the `.hxf`, its L6IA archive, Entries 0, 2, 3 and 4, internal CRCs | changing any entry, or reading the build pipeline |
| [formats/image-store.md](formats/image-store.md) | Entry 7 (image index) and Entry 8 (pixels): records, pixel format (blue high, red low), appending images and items | adding or changing an image, icon or glyph |

## The M4 (CPU) side

| note | covers | read it when |
|---|---|---|
| [m4/toolchain.md](m4/toolchain.md) | disassembling Entry 0, assembling Thumb-2 with clang, no VFP in hooks | writing any M4 code |
| [m4/settings.md](m4/settings.md) | setting IDs, the stores and the Globals file, the I/O store (its keys, init, setters, saves and reset), limits types, the menu, a knob turn's counts, pages, Ins/Outs with USB monitoring, feature sections, the icon strip, virtual settings and a setting kept from its default | adding or changing a setting, or a Global Settings page |
| [m4/home-screen.md](m4/home-screen.md) | the Home view and divider, widget types and setters, creating widgets, the paint passes and damage rectangles, the framebuffer, the top view and Edit view, block slots | drawing anything on the Home screen or the Edit view |
| [m4/text-and-fonts.md](m4/text-and-fonts.md) | the six fonts and their glyph tables, the text widget, anchors, glyph colour, the float formatter | drawing text |
| [m4/boot-screen.md](m4/boot-screen.md) | the stock boot picture, drawn by the bootloader then by the app | changing the boot screen |
| [m4/dsp-cost.md](m4/dsp-cost.md) | per-model DSP costs, block records and block objects, block IDs and slots, the preset total and its 90% limit | anything about DSP load, or finding a block's object from its slot |
| [m4/block-limit.md](m4/block-limit.md) | the 8-block limit: block IDs and columns, the free-slot counter, the nine typed block objects a path, why a 9th block fails, what was tried | anyone asks for more than 8 blocks, or adding a block fails |
| [m4/model-browser.md](m4/model-browser.md) | the model browser's view, rows, levels, categories and items | changing the model list, or adding a model to a category |
| [m4/tempo-and-leds.md](m4/tempo-and-leds.md) | the tempo settings (IDs 14..16), the tap tempo screen, the footswitch LEDs and LED task, the stock beat, the µs clock | anything tempo-synced, or lighting the LEDs |
| [m4/controls.md](m4/controls.md) | every front-panel control's key code, the stock shortcuts and button combinations (Save = VIEW + ACTION, Menu = PAGE◀ + PAGE▶, All Bypass, the tuner, footswitch-mode combos, action panels), and how to send each over USB | driving the UI from a script or a test, or reaching a screen the devtest doesn't |
| [m4/footswitches.md](m4/footswitches.md) | footswitch functions, key events and holds, the event handler and key task, the held-back press's 30-tick window, bypass assignment, controllers, MIDI CC bypass, the 1 Switch Looper's footswitch state machine | changing what a footswitch does |
| [m4/pedals.md](m4/pedals.md) | the expression pedal jacks' records and events, the class-6 listener and its learn, TogglEXP and its remap, EXP Position (its setting IDs, the re-drive at a preset load, which snapshot select recalls), MIDI CC 1 and 2, events from the host | reading or driving the expression pedals |
| [m4/command-center.md](m4/command-center.md) | the Command Center's object and slots, its command types and their tables, the Command knob's choice lists, how a footswitch press and a snapshot recall fire a command | adding or changing a Command Center command |
| [m4/snapshots.md](m4/snapshots.md) | the snapshot manager and records, select and its callers, the locks select, HX Edit's Get edit buffer, loads and saves take (D, the manager lock, the save lock, the ROM mutex), the snapshot footswitch mode, the snapshot icon, the preset list's snapshot, rename and clear | anything about snapshots |
| [m4/presets.md](m4/presets.md) | the eMMC stores (presets, globals, IRs), the preset file's layout, and the events a load posts ({1,6}) | storing data in a preset, reading preset files, or acting after a preset load |
| [m4/dsp-link.md](m4/dsp-link.md) | the SPI frames between the DSP and the M4, and sending DSP values in a frame's tail | getting a value from the DSP to the screen |
| [m4/split-routing.md](m4/split-routing.md) | a preset's split and merge in the edit buffer, how they are applied, why an empty path B is refused, the routing switches (`splitToLower`, `joinToLower`) the M4 sends | changing what path B, the split or the merge do |
| [m4/usb-editor.md](m4/usb-editor.md) | HX Edit's editor service on the M4: the command table, a command's request and reply, the reply functions, the free command numbers | adding a USB command, or reading the unit from a computer |

## The SHARC (DSP) side

| note | covers | read it when |
|---|---|---|
| [sharc/registry.md](sharc/registry.md) | the SHARC assembler and simulator, the primitive registry (194 rows; the 19 unused), wrapping a primitive (`--wrap-prim`), custom kernels, VISA code and the control-function ABI, the unused primitives' code our code reuses | writing DSP code, intercepting a primitive or its parameters, or looking for room outside Block 3 |
| [sharc/visa.md](sharc/visa.md) | Entry 2's VISA code: where it loads, the parcel order, instruction lengths, the 16/32-bit forms, the compiled C calling convention; `visa_dis.py` | reading SHARC code outside the 48-bit PM block, or disassembling Entry 2 |
| [sharc/model-blobs.md](sharc/model-blobs.md) | a model's parameters in Entry 3, Entry 4's parameter maps and node trees, sub-bindings (member path → node-tree position) and table F, the blob layout, the Entry 0 info row, tempo sync | adding a block parameter, a model or a composite member |
| [sharc/cores/gates.md](sharc/cores/gates.md) | the gate core `0x2720` and the return reader `0x2618`; the composite format (buffers, member records), sub-bindings and the node tree, op `0x2b`; why a new bound member kills a block; the FX Loop gate's wrapper | adding a gate or any member to a block, wrapping a primitive |
| [sharc/usb-routing.md](sharc/usb-routing.md) | the app graph `HelixStomp_App`: input/output select, USB trim, phones and volume routing parameters; the M4's load-time rewrite of Output select; what reaches USB; blob 1's size cap (no checksum; same-size edits load); how parameter maps turn values into DSP calls; the app's members in blob 0, its buffers, the Level gain `0x80` (its smoothing, its control function); what each output writer reads; the output section's order (USB out, Global EQ, the Volume knob's gains, the jack writers) | anything about where audio goes: outputs, Send, USB channels, monitoring; before touching blob 1 or the app's parameters |
| [sharc/app-graph.md](sharc/app-graph.md) | the DSP graph's members in order: Input A, pre, the Split, the lower and upper lanes, the Join (Mixer), post; the 48 switches that run or skip them; why a preset has one Split/Mixer pair | split and merge, path B, where a block runs in the graph; before adding routing |
| [sharc/cores/compressors.md](sharc/cores/compressors.md) | the compressor cores `0x271a`, `0x2719`, `0x2710`: which block uses which, wiring, pids, init values, the Deluxe core's loop | metering or changing a compressor |
| [sharc/cores/teemah.md](sharc/cores/teemah.md) | Teemah! (overdrive): composite `0x6000cb`, parameter map, init values; the `0x102` biquad's types, the `0x84`/`0x89` mixer, the stock primitives a crossover needs | changing Teemah!, building a crossover or dry blend into a block from stock primitives |
| [sharc/mix-laws.md](sharc/mix-laws.md) | how stock Mix and Blend knobs set their mixer (`0x89`, `0x84`, `0x222`): the Line 6 law of the modulations, Megaphone and Bitcrusher, the pedal-model blends (Scrambler, ZeroAmp, Obsidian 7000, Bronze Master), their sums | choosing or building a Mix or Blend knob |
| [sharc/cores/filters.md](sharc/cores/filters.md) | the filter primitives `0x102` (biquad) and `0x11c` (biquad with mix and feedback): every type number with its order, slope and how frequency, gain and Q act; the Split crossover's slope (LR4, 24 dB/oct) | reading or building a block's filters, a crossover or an EQ |

## Features

| note | covers | read it when |
|---|---|---|
| [features/gr-meter.md](features/gr-meter.md) | the GR meter end to end: knobs, DSP wrapper, frame words, M4 drawing | working on the GR meter, or another DSP-measured display |
| [features/gr-meter-log.md](features/gr-meter-log.md) | every GR meter image and its result, in order | checking whether an idea was already tried |
| [features/dsp-meter.md](features/dsp-meter.md) | per-block DSP cost in the Edit view and the model browser | working on the DSP meter |
| [features/dsp-meter-log.md](features/dsp-meter-log.md) | the DSP meter's images and results | checking what was tried |
| [features/bpm.md](features/bpm.md) | the BPM on Home and its beat dot, the hooks, the boot stagger, the half-drawn-dot known issue | working on the BPM, or the beat |
| [features/breathing-line.md](features/breathing-line.md) | the animated Home divider; on the HX Stomp XL, the paint loop's wait for a shown frame to reach the panel (the XL's delayed frame hand-off) | working on the breathing line, any animation on Home, or flicker on the HX Stomp XL |
| [features/exp-display.md](features/exp-display.md) | EXP 1 and EXP 2 as bars and values on Home: its hooks (the listener, the re-drive, the preset load's restore, snapshot select, the MIDI CC 1/2 post, the LED tick, both paints), the states, MIDI CC 1 and 2 held until a preset change, and the stale outline under EXP Position Preset or Snapsht, the changes that post no event, drawing without a visible wipe, the labels' layout after a move, the two value fonts and their metrics, the GR band's rows at Middle and the layout beside the GR meter, the checks on the unit | working on the EXP display |
| [features/tuner-page.md](features/tuner-page.md) | the tuner settings view and the page HXtra adds to it; how the tuner draws a note's letter and flat | changing the tuner's settings view, or how it names notes |
| [features/long-press.md](features/long-press.md) | holds per footswitch, FS6..FS10 on CC 20..24, CC text, the footswitch probes | working on long press, or footswitch holds |
| [features/looper.md](features/looper.md) | Looper Stop>Ply: the 1 Switch Looper's play held back to the release, so a hold clears a stopped loop without playing it; Looper DblPress: the stock gap between the double-press window and the deferred overdub, and the window kept open until the overdub; the owned state machine | working on the looper's footswitch |
| [features/more-snapshots.md](features/more-snapshots.md) | bank B (snapshots 4..6), the bank marker, saving and the preset file key, next and previous across the banks | working on more snapshots |
| [features/fs-mode-cycle.md](features/fs-mode-cycle.md) | FS Mode Cycle (#313): FS Mode> / <FS Mode and MIDI CC 71's 4 and 5 step past the footswitch modes left out; setting 21's writers, the two step calls, PAGE kept stock | working on footswitch modes, FS Mode> or CC 71 |
| [features/fx-gate.md](features/fx-gate.md) | the FX Loop gate (#69): decisions, the two designs and the boots, builds and their MD5s, what the unit has not checked | working on the gate in the FX Loop and Return blocks |
| [features/gate-sidechain.md](features/gate-sidechain.md) | Noise Gate Input Sidechain (#131): design, the two dropped designs, cost, unit results, builds | working on the Noise Gate's sidechain, or on the gate core |
| [features/metronome.md](features/metronome.md) | the Metronome block: model, browser folder, look, created off, loading off and snapshots, kernel | working on the Metronome, or adding an effect model |
| [features/hold-sustain.md](features/hold-sustain.md) | the Hold Sustain block (#180): model, the hidden Hold that the block's on/off drives (followEnable, block kind 24), loading off, the kernel and its reference model, unit results against the reference, DSP load and cost, size | working on Hold Sustain, or on a block whose kernel must see its on/off |
| [features/tap-color.md](features/tap-color.md) | Tap LED Color: the TAP ring, icon and label in a palette colour | working on the TAP footswitch's look |
| [features/label-color.md](features/label-color.md) | HXtra settings' and block parameters' labels in Label Color's colour (Teal by default, Displays, 0xf1); where Global Settings, the Edit view and the tuner page colour their labels; why Rainbow was dropped | working on label colours, or Global Settings' slot paint |
| [features/tap-command.md](features/tap-command.md) | the Tap command in the Command Center (#108): type 9, the knob's list, the press, the ring on the stock beat | working on the Tap command, or on the stock beat |
| [features/preset-color.md](features/preset-color.md) | Preset LED Color: the current preset's ring and icon in Preset mode, the stock Preset LED case and Home builder | working on Preset mode's look |
| [features/boot-splash.md](features/boot-splash.md) | a custom boot picture, the boot line's text, colour emoji | working on the boot screen |
| [features/di-blend.md](features/di-blend.md) | DI Blend: the unprocessed input added to the Main bus (USB out's dry channel arms the Input meters, the stereo bus reader adds), the level on USB Input Trim's code word, the knob on the Output block, the Edit view's maps that hide `select`, the preset load, Path A Out's modes | working on DI Blend, the Output block's knobs, the Main bus, or a fourth knob on a stock model |
| [features/io-meters.md](features/io-meters.md) | the I/O meters: input and Main output peaks taken by DSP wrappers (USB out's dry channel arms the Input meters, the Main bus reader), sent in frame words 219..224, path A's Input block only, drawn on Home and in the Edit view without a wipe, giving way to the GR meter; why the code is in Block 3 | working on the I/O meters, a level taken from the DSP, or drawing straight into the framebuffer |
| [features/usb-monitor.md](features/usb-monitor.md) | USB monitoring: Path A Out in Ins/Outs, the owned destination send, applying a change at once, USB Only's mode riding on USB Input Trim, Main+Snd's front-of-house feed; USB In 3/4 Trim: the virtual setting `0xf6` kept from its default, its sends, its code word (K 30) and why it sits above 500 and above every mode word's K, its gain on the Send writer's input, its size, the unit runs | working on USB monitoring, on path A's output, or on USB In 3/4 Trim |
| [features/cc-snap-lit.md](features/cc-snap-lit.md) | Lit Snapshot Switches: how stock draws a Command Center Snpsht switch (the LED and label reads), the records' per-snapshot entries, the reads HXtra owns | working on a Snpsht switch's LED or label, or on the Command Center's display |
| [features/footswitch-view.md](features/footswitch-view.md) | VIEW's Footswitches screen: the post handler, the paint over Play, leaving through the view controller, the tiles' tables | working on the Footswitches screen, or on VIEW |
| [features/more-blocks.md](features/more-blocks.md) | up to 16 blocks on two rows of eight, serial, parallel or with a tail: the added block objects on fx.5..fx.12, the serial flag and row B on post.0..7, the tail (row B's cells past the Merge on post.M..7, the Merge pinned, the Merge's Lower Knob), the Lower Knob's switch, which moves row B's blocks in place under stock's mute and takes the Merge to the end, both rows on screen and the widget lock across the paint, the cursor and the move mode, HX Edit's guards, the USB select run by the UI task | working on more blocks, a preset of more than 8 blocks, or a serial or tail preset |
| [features/more-blocks-log.md](features/more-blocks-log.md) | every stage of more blocks on the unit, HX Edit's drags, and the bisection of the USB select hang | checking whether an idea was already tried, or the hang after power-on |
| [features/midi-block.md](features/midi-block.md) | the MIDI block: model, Entry 3 (the strings and model table back home after the add-model), 20 looks a second at the preset's blocks, which load they act on ({1,6}) and why the Play view's texts are none, no looks while HX Edit's edit-buffer write rebuilds the preset, the MIDI send | working on the MIDI block, sending MIDI from the M4, or adding a model beside NAM |
| [features/distortion-mix.md](features/distortion-mix.md) | Distortion Mix (`HX_DIST_XOVER`): which models get Frequency, Mode and Mix, the DSP cost, the room it takes in Entries 2, 3 and 4 and Blob 0, Label Color and the RAM run's pool, presets with and without the knobs, what was ported from the fork | working on Distortion Mix, or before adding knobs to many models at once |
| [features/phones-block.md](features/phones-block.md) | the Phones block, HP Block, Dry and Input: the phones' gains and writers, the bus, the Input blocks' taps, the graph's order, the code word shared with USB monitoring, Phones Monitor replaced | working on the phones, on a block that sends to an output, or on USB Input Trim's code word |
| [features/volume-off.md](features/volume-off.md) | Volume Off: Volume Controls replaced with Off; the stock 0x9c/0x9d settings, the knob's curve, every send of its level and the boot order | working on the VOLUME knob, Volume Controls or the outputs' levels |
| [features/screen-mirror.md](features/screen-mirror.md) | the screen on a computer: the command, the frame coding, the Mac viewer and recorder | working on the screen mirror, or recording a demo |
| [features/editor-extras.md](features/editor-extras.md) | Editor extras: set Global Setting (`0x19`) writing virtual settings, which features act on a write, the status command `0x36` | writing a USB editor for an HXtra build, or changing a setting from a computer |
| [features/usb-input.md](features/usb-input.md) | footswitches, knobs and buttons pressed from a computer: the command, the key queue, `tools/hx_input.py` | driving the unit from a script or a test |
| [features/hang-guard.md](features/hang-guard.md) | Hang Guard: the key queue's put stops at a `bkpt` (0x28db89ac) when 1000 events fill, for ever; the `nop` that drops the event instead, the XL's stop, the unit check | working on a unit that stops answering, the key queue, or anything that can hold the key task for seconds |
| [features/overload-guard.md](features/overload-guard.md) | Overload Guard: why a preset write over 100% DSP load stops the unit, the audio task's wait that gives blocks away (`overload_guard.asm`, VISA 0x1763a7), which blocks it gives away (the link's free receive buffers, the blocks that follow, issue 441's late apply), the count in frame word 252, the "DSP Overload!" notice and its 2 s hold, the unit runs | working on DSP load past 100%, the audio task, the DSP link, or the Alert view |
| [features/draw-wait.md](features/draw-wait.md) | Draw Wait (HX Stomp XL): the UI task's three buffers and the copy after each paint, who waits for it, the Command Center's background drawn through the buffer getter, the #385 race and the wait | working on XL screen leftovers, a view that draws outside its paint, or the XL's screen clear |
| [features/save-fix.md](features/save-fix.md) | Save Fix: the stock save's snapshot capture (0x28de3924), its two reads that can fail without writing, the value writer that drops an unknown type, the two before-handlers | working on saving presets, snapshots, or a preset that comes back one byte short |
| [features/fs-xl-ids.md](features/fs-xl-ids.md) | HX Stomp XL footswitch IDs: HX Edit's Global Settings write notifies every setting; the notification's queue and listener; the footswitch functions' settings handler and its table, whose HX Stomp XL IDs store into the footswitch handler's listener node on the HX Stomp | working on the 0x56 globals write, setting notifications or footswitch functions, or a freeze at the first key press |
| [features/edit-keep.md](features/edit-keep.md) | Edit Keep: what HX Edit's whole-preset write loses of the knobs HXtra adds, an effect's record as `0x28e0cc80` applies it, the fix, and the HX Stomp XL's addresses | working on HX Edit's writes, a block's values in a preset, or an added knob |

## Other docs

| note | covers |
|---|---|
| [../gr-meter-standards.md](../gr-meter-standards.md) | how hardware GR meters behave, which the GR meter follows |
| [../icons.md](../icons.md) | picking a stock icon for a feature section |
| [../../RAM_RUN.md](../../RAM_RUN.md) | running a build from RAM on the unit |
| [../../QA.md](../../QA.md) | the on-unit test tools |

## NAM A2 Lite research

Measurements and studies from building NAM A2 Lite into the stock firmware, copied from the upstream project's working repository: see [README.md](README.md) for the list. In short:

| note | read it when |
|---|---|
| [NAM_LITE_DSP_LOAD.md](NAM_LITE_DSP_LOAD.md) | measuring or budgeting DSP cycles |
| [AMP_LIMIT.md](AMP_LIMIT.md) | the 2-amp limit per preset |
| [HX_EDIT_DROPS_NAM.md](HX_EDIT_DROPS_NAM.md) | a new model doesn't survive HX Edit |
| [NAM_INPUT_CALIBRATION.md](NAM_INPUT_CALIBRATION.md) | input levels in dBu |
| [STOMP_TEST_A_PRESET_SWEEP.md](STOMP_TEST_A_PRESET_SWEEP.md) | checking stock presets against new memory use |
| [KIT_HEAP_USE.md](KIT_HEAP_USE.md) | using stock DSP heaps |
| [KIT_UNIT_MEASUREMENTS.md](KIT_UNIT_MEASUREMENTS.md) | the DSP call rate and load word |
| [KIT_EP_DMA.md](KIT_EP_DMA.md) | external-port DMA on the SHARC |
| [STOCK_BITEXACT_OPT.md](STOCK_BITEXACT_OPT.md) | stock models' declared cost against their measured cycles |
| [SHARC_VISA.md](SHARC_VISA.md) | upstream's copy of [sharc/visa.md](sharc/visa.md); read ours |
| [KIT_NAM_A2_FULL.md](KIT_NAM_A2_FULL.md), [NAM_A2_FULL_STOCK_UNIT.md](NAM_A2_FULL_STOCK_UNIT.md) | NAM A2 Full, studied and stopped |
| [HELIX_FLOOR_FEASIBILITY.md](HELIX_FLOOR_FEASIBILITY.md), [HELIX_FLOOR_KERNEL_COST.md](HELIX_FLOOR_KERNEL_COST.md), [HELIX_FLOOR_RECALL.md](HELIX_FLOOR_RECALL.md) | the Helix Floor / LT |

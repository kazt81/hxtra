# Running a build from RAM

You can try a built `.hxf` on an HX Stomp or HX Stomp XL without installing it (not on the HX Effects). The firmware runs from the unit's SDRAM for one session, and nothing is written to the eMMC. Turn the unit off and on and it starts whatever is installed, as before.

**Status:** both ways have run builds on a real HX Stomp: the command line (`tools/hxf_ram.py`, the loader and the hook) and the browser version on the setup page (`web/ramrun.js`, the same steps over WebUSB). The browser version has also run an XL build on a real HX Stomp XL.

## From the setup page

Step 4 of the [setup page](https://wisemandenny.github.io/hxtra/web/#try-without-installing), "Try it without installing", has a **Run from RAM** button once step 3 has built the firmware. It needs:

- Chrome or Edge on a computer (WebUSB);
- HX Edit and Line 6 Updater closed, because they hold the USB connection;
- stock 3.80.0 installed on the unit; see [The eMMC](#the-emmc).

The browser asks for a device three times: the running unit, the unit in update mode and the RAM loader. The last two are new USB devices each time the unit restarts, so the browser doesn't remember them. If it ever already has permission for one, the page goes on without the click.

| Stage | USB ID | The browser may call it |
|---|---|---|
| HX Stomp, running | `0e41:4246` | HX Stomp |
| HX Stomp XL, running | `0e41:4253` | HX Stomp XL |
| Update mode (both units) | `1fc9:000c` | "LPC", or an unknown device |
| RAM loader (both units) | `1209:0001` | an unknown device |

If the running unit isn't listed, start it in update mode instead: turn it off, hold Page › while you turn it on (the screen stays dark), and click **Run from RAM** again.

### Windows: a driver for the RAM loader

On Windows the browser may not see the running unit, because Line 6's driver holds it; update mode (above) gets around that. The RAM loader has no driver at all at first, so when the browser asks for it the list is empty. Each computer needs this once:

1. Click **Cancel** in the browser's list. Leave the unit on: the RAM loader keeps waiting until you turn it off.
2. Download and open [Zadig](https://zadig.akeo.ie), and turn on **Options › List All Devices**.
3. Pick the device whose **USB ID** reads **1209 0001**. Check both numbers before going on. Never replace the driver of any other device: not the HX Stomp's own (its USB ID starts with `0E41`), not update mode's (`1FC9 000C`), and nothing else on the computer.
4. Leave the driver at **WinUSB** and click **Install Driver** (it reads **Replace Driver** if the device already has one). Wait for Zadig to report success.
5. Back on the setup page, click **Run from RAM** again and pick the RAM loader. The run carries on from there.

If you turn the unit off first, the RAM loader is gone from Zadig's list: start the run again and stop at the RAM loader.

### Linux: a udev rule

On Linux the browser needs access to all four USB devices. A rule such as `/etc/udev/rules.d/70-hxtra.rules` gives it to the person logged in:

```
SUBSYSTEM=="usb", ATTR{idVendor}=="0e41", ATTR{idProduct}=="4246", TAG+="uaccess"
SUBSYSTEM=="usb", ATTR{idVendor}=="0e41", ATTR{idProduct}=="4253", TAG+="uaccess"
SUBSYSTEM=="usb", ATTR{idVendor}=="1fc9", ATTR{idProduct}=="000c", TAG+="uaccess"
SUBSYSTEM=="usb", ATTR{idVendor}=="1209", ATTR{idProduct}=="0001", TAG+="uaccess"
```

Then run `sudo udevadm control --reload-rules`, and unplug and reconnect the unit.

### Recovery on the HX Stomp XL

A RAM run never needs recovery: turning the unit off and on is enough. To reinstall the stock firmware (the setup page's Recovery section), hold Page › while you turn the unit on and open Line 6 Updater. On the HX Stomp XL, Updater shows an **NXP - DFU** device and asks which unit it is: choose **HX Stomp XL**, then pick the stock XL file (`HX_Stomp_XL_v3.80.0_0x103966115.hxf`).

## From the command line

```sh
pip install pyusb                    # and libusb
python3 tools/hxf_ram.py dfu         # restarts the unit in update mode (or hold Page › at power-up)
dfu-util -d 1fc9:000c -a 0 -D tools/ramboot/firmware-ramboot.dfu
python3 tools/hxf_ram.py run build/HX_Stomp_v3.80.0_HXtra.hxf --stock HX_Stomp_v3.80.0_0x103966115.hxf
```

dfu-util may report an I/O error at the end: the loader has started and left update mode. `hxf_ram.py plan` makes the same checks and layout without a unit (`--out DIR` writes what would be sent), and `hxf_ram.py info` shows what the loader reports. `hxf_ram.py dfu` sends the same update-mode request as the setup page (step 1 below); it needs HX Edit and Line 6 Updater closed, and the installed firmware running.

## What to expect

- What you change during the run (presets, settings, imported IRs) goes to SDRAM and is gone at power-off. Import captures with the normal firmware first. (`--writes pass` sends writes outside the overlay to the card instead.)
- Knobs can react slowly during a RAM run, on every amp. An installed firmware doesn't do that.
- If a User IR slot model stays silent, run it again before looking further. This has happened on some RAM runs and not on others of the same image.
- If anything hangs, turn the unit off and on.

## How it works

1. **Update mode.** The page (or `hxf_ram.py dfu`) asks the running unit to restart in update mode, the same way Line 6 Updater does. It opens a message stream to port 0xEF on vendor interface 0 and sends update command 2. The unit then leaves `BootIntoDfu!` in RAM and resets, and its bootloader starts the boot ROM's DFU loader. Holding Page › at power-up skips this step.
2. **The RAM loader** (`src/ramboot/ramboot.c`, a 4 KB image) is sent to the boot ROM over DFU. It sets the clocks the way the stock bootloader does (PLL1 at 204 MHz), then starts the SDRAM (EMC at 102 MHz) and the eMMC, read only. The image contains no eMMC write. Vendor requests on the control pipe (`src/ramboot/ramboot.h`) write SDRAM 4 KB at a time and return CRC-32s of SDRAM and of eMMC sectors. `GO` starts the application.
3. **The application** (entry 0 of the build) is checked as the bootloader checks it: magic, size, CRC-32, flags and segment ranges. Segments for SDRAM go straight to their addresses. Segments for internal SRAM are staged in SDRAM and copied by a small routine at 0x10090000 just before the jump, because the loader itself runs in SRAM. The routine fills the parameter block as the bootloader does and jumps with interrupts off.
4. **The overlay.** Each of the other entries is compared with the stock `.hxf`, 512 bytes at a time, at its sectors on the eMMC. Every sector that differs, and every sector past the end of the stock entry, goes into a table in SDRAM. The application reaches the eMMC only through two functions, `read_blocks` and `write_blocks`. `hxf_ram.py` overwrites the first 8 bytes of each with a jump to `src/ramboot/ramboot_hook.c`. The hook serves overlay sectors from SDRAM and passes every other sector to the original function. For NAM A2 Lite the overlay is about 4,250 sectors of entries 2, 3 and 4, and the whole upload is about 3 MB.

SDRAM use: the application keeps below 0x28E50000. The hook, the overlay and the write pool sit at 0x29000000..0x29E00000, and staging and the boot descriptor at 0x29E00000..0x29F00000, under the bootloader's framebuffers. The hook addresses are those of the 3.80.0 application. `hxf_ram.py` refuses any other version.

## The eMMC

The overlay holds only the sectors that differ from stock, so every other sector is read from the card. The unit must therefore have stock 3.80.0 installed. If the loader can start the eMMC, the run first compares each entry the build changes with stock, by the CRC of its sectors as far as the stock entry reaches, and stops if one differs. That takes in the sectors the overlay replaces too, so a unit with an HXtra build installed, this same one included, stops there. If the loader cannot start the eMMC, which has happened on the unit, the check is skipped. A run against another installed version would most likely hang, and turning the unit off and on recovers.

## Rebuilding the loader

`tools/ramboot/firmware-ramboot.dfu` and `tools/ramboot/ramboot-hook.bin` are kept built, so the page and `hxf_ram.py` need no toolchain. To rebuild them, install `arm-none-eabi-gcc` and run `make -C src/ramboot`. `tests/test_ramrun.py` checks that they match the source whenever the toolchain is installed.

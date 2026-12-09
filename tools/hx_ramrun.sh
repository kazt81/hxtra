#!/bin/sh
# hx_ramrun.sh - start a changed HX Stomp (or XL) 3.80 image from RAM with no button:
# a running stock (or RAM-run) application is asked over USB to reboot into the
# DFU loader (tools/hx_dfu_reboot.py), then the RAM loader goes in and
# tools/hxf_ram.py runs the image. If the unit is already in DFU, the first
# step is skipped. Needs dfu-util and pyusb; the loader is tools/ramboot/ (RAM_RUN.md).
#   tools/hx_ramrun.sh build/HX_Stomp_v3.80.0_HXtra.hxf
#   tools/hx_ramrun.sh build/HX_Stomp_XL_v3.80.0_HXtra.hxf HX_Stomp_XL_v3.80.0_0x103966115.hxf
# With several units on USB, name one with HX_STOMP_USB_PATH (dfu-util's -p form, e.g. 2-1.2.4)
# or HX_STOMP_SERIAL (tools/hx_select.py); a unit already in DFU is named only by its path, and
# with neither, hxf_ram.py dfu stops if an HX Stomp runs beside the DFU device. Python: $PYTHON,
# else the repository's .venv (the main checkout's when run from a git worktree), else python3.
set -e
cd "$(dirname "$0")/.."
img=${1:?usage: tools/hx_ramrun.sh image.hxf|image.l6ia [stock.hxf]}
stock=${2:-${HX_STOMP_HXF:-HX_Stomp_v3.80.0_0x103966115.hxf}}
py=${PYTHON:-}
if [ -z "$py" ]; then
    for d in . "$(git rev-parse --git-common-dir 2>/dev/null)/.."; do
        if [ -x "$d/.venv/bin/python" ]; then py=$d/.venv/bin/python; break; fi
    done
fi
py=${py:-python3}
path=${HX_STOMP_USB_PATH:-}
if [ -z "$path" ] && [ -n "${HX_STOMP_SERIAL:-}" ]; then
    path=$("$py" tools/hx_select.py usb-path)
    HX_STOMP_USB_PATH=$path
    export HX_STOMP_USB_PATH
fi
case $path in
    *[!0-9.-]*) echo "hx_ramrun.sh: '$path' is not a USB path such as 2-1.2.4" >&2; exit 2 ;;
esac
here=1fc9:000c
if [ -n "$path" ]; then here="path=\"$path\""; fi
if ! dfu-util -l 2>/dev/null | grep 1fc9:000c | grep -qF "$here"; then
    "$py" tools/hx_dfu_reboot.py
elif [ -z "$path" ]; then
    "$py" tools/hxf_ram.py dfu
fi
rc=0
dfu-util -d 1fc9:000c ${path:+-p $path} -a 0 -D tools/ramboot/firmware-ramboot.dfu || rc=$?   # (it reports an I/O error once the loader starts)
case $rc in 75|77) exit $rc ;; esac      # EX_TEMPFAIL / EX_NOPERM: a dfu-util wrapper refused the unit, nothing was loaded
for i in 1 2 3 4 5 6 7 8 9 10; do        # until the RAM loader answers
    "$py" tools/hxf_ram.py info >/dev/null 2>&1 && break
    sleep 1
done
"$py" tools/hxf_ram.py run "$img" --stock "$stock" --no-emmc-check

#!/usr/bin/env python3
"""patch_phones.py - the Phones block, and Phones Monitor's HP Block, Dry and Input: what the headphones carry instead of Main.

usage: patch_phones.py <in .hxf | L6IA> <out .hxf | L6IA> [--donor stock.hxf]

Run after tools/patch_amp.py patch, tools/patch_click.py and tools/patch_midi.py, before tools/patch_gate.py and
tools/patch_usbmon.py (build.py does it for HX_PHONES_BLOCK=1 builds). It adds:
  - the model Send/Return > Phones > Phones (Entries 0, 3, 4; preset ID PRESET_ID) on the mono effect host, with the knobs Level
    (what it sends to the phones) and Dry Thru (what goes on down the chain; at -60 dB each is off), and its kernel
    src/sharc/phones_send.asm, which adds its input at Level into the Phones bus in HP Block (Dry and Input fill it themselves);
  - src/sharc/phones_block.asm: the Level gain 0x80 (process and control functions) and the phones' writer 0x2aab wrapped, so that
    while Global Settings > Ins/Outs > Phones Monitor is HP Block, Dry or Input the phones carry the Phones bus, through the Volume
    knob, and nothing else; USB out's writer 0x2aac (its USB 5/6, the guitar jacks) and the ramped gain 0x2338 (the two calls
    after the Input block) wrapped to fill that bus in Dry and Input. The mode rides in USB Input Trim
    (tools/features/phones_block.py, src/m4/phones_block.s), beside USB monitoring's in the same code word: in a build with both,
    this control wrapper takes both modes and hands USB In 3/4 Trim's word (K 30) to USB monitoring's reader of it
    (usb_monitor.asm's CTRL_T34), this 0x2aac wrapper goes on to main_send.asm's, and tools/patch_usbmon.py leaves 0x80's control
    and 0x2aac to them (USB monitoring never wraps the phones' writer).
Both go in Block 3 where tools/block3.py places them: phones_block.asm's data, then its code, then the kernel's.
"""
import argparse
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
sys.path.insert(0, os.path.join(SCRIPT_DIR, 'sharc'))

import block3
import fx_block
import kit_patch_amp as kit
import l6ia
import patch_amp as pa
import patch_usbmon

FLAG = 'HX_PHONES_BLOCK'
SHARC = os.path.join(SCRIPT_DIR, '..', 'src', 'sharc')
WRAP_ASM, KERNEL_ASM = os.path.join(SHARC, 'phones_block.asm'), os.path.join(SHARC, 'phones_send.asm')
NAME, DISPLAY = 'HD2_Phone', 'Phones'
FOLDER = (17, 'Phones')             # Send/Return > Phones
PRESET_ID = 381                     # fixed for ever: presets store it
DSP_COST = 10
P = fx_block.param
PARAMS = [P(1, 'Level', 5, 3, -60.0, 6.0, 0.0, [('displayType', 'db')]),
          P(2, 'Dry Thru', 6, 3, -60.0, 6.0, 0.0, [('displayType', 'db')])]
GAIN, GAIN_PROC, GAIN_CTRL = 0x80, 0x8d7f5, 0x60f3e2        # the Level gain: process code, control function
PHONES_W, PHONES_W_PROC = 0x2aab, 0x8ce30                   # the phones' writer and its stock process code
USB_OUT, USB_OUT_PROC = 0x2aac, 0x8ce11                     # USB out's writer: its channels 4 and 5 are USB 5/6, the dry jacks
RAMP, RAMP_PROC = 0x2338, 0x8d7cb                           # the ramped gain: the two calls after an Input block take its output


def usb_syms(env=os.environ):
    """USB monitoring's symbols (tools/patch_usbmon.py) in a build with it, else None."""
    if not env.get(patch_usbmon.FLAG):
        return None
    dm, pm = block3.place(patch_usbmon.FLAG, env)
    return pa.sasm.assemble(patch_usbmon.dsp_asm(dm, pm, bool(env.get(FLAG))), 'usb_monitor.asm')[1]


def usb_monitoring(env=os.environ):
    """USB monitoring's mode word in a build with it, else None."""
    usb = usb_syms(env)
    return usb and usb['USB_MODE']


def wrap_asm(dm, pm, env=os.environ):
    usb = usb_syms(env)
    return (open(WRAP_ASM).read().replace('PH_DM_BASE', f'{dm:#x}').replace('PH_PM_BASE', f'{pm:#x}')
            .replace('@USB_MODE@', f"{usb['USB_MODE']:#x}" if usb else 'C_SINK')
            .replace('@NEXT_2AAC@', f"{usb['ENTRY_2AAC']:#x}" if usb else 'ORIG_2AAC')
            .replace('@T34@', f"{usb['CTRL_T34']:#x}" if usb else 'c_ret'))


def layout(dm, pm, env=os.environ):
    """(phones_block.asm's sections, its symbols, the kernel's PM base, the kernel's text) with phones_block.asm at dm and pm."""
    secs, syms = pa.sasm.assemble(wrap_asm(dm, pm, env), 'phones_block.asm')
    n = sum(len(s.words) for s in secs if s.kind == 'pm')
    kpm = pm + n + (n & 1)              # from an even instruction
    kernel = (open(KERNEL_ASM).read().replace('@PH_BUS@', f"{syms['PH_BUS']:#x}").replace('@PH_MODE@', f"{syms['PH_MODE']:#x}")
              .replace('KIT_PM_BASE', f'{kpm:#x}'))
    return secs, syms, kpm, kernel


def dsp_size():
    """(data words, instructions) of phones_block.asm and the kernel, the instruction between them that evens the kernel's start counted."""
    secs, _, kpm, kernel = layout(0xe7000, 0xe0000, {})
    return sum(len(s.words) for s in secs if s.kind == 'dm'), kpm - 0xe0000 + fx_block.pm_words(kernel, 'phones_send.asm')


def add_phones(l6ia_bytes, log=print):
    dm, pm = block3.place(FLAG)
    secs, syms, kpm, kernel = layout(dm, pm)
    out, info = fx_block.add_block(l6ia_bytes, NAME, DISPLAY, FOLDER, PRESET_ID, DSP_COST, PARAMS, kernel, 'phones_send.asm',
                                   kpm, log)
    en = l6ia.parse(out)
    e2 = out[en[2]['payload_off']: en[2]['payload_off'] + en[2]['payload_len']]
    ldr = []
    for s in secs:
        ldr += (pa.pack_init_l48 if s.kind == 'pm' else pa.pack_init_l32)(s.addr, s.words)
        log(f"[+] Entry 2: phones_block.asm {len(s.words)} {'instructions' if s.kind == 'pm' else 'words'} @ {s.kind.upper()} {s.addr:#x}")
    ldr += pa.wrap_primitive(e2, f'{GAIN:#x}:{GAIN_PROC:#x}', syms['ENTRY_80'], (GAIN_CTRL, syms['CTRL_80']))
    ldr += pa.wrap_primitive(e2, f'{PHONES_W:#x}:{PHONES_W_PROC:#x}', syms['ENTRY_2AAB'])
    ldr += pa.wrap_primitive(e2, f'{USB_OUT:#x}:{USB_OUT_PROC:#x}', syms['ENTRY_2AAC'])
    ldr += pa.wrap_primitive(e2, f'{RAMP:#x}:{RAMP_PROC:#x}', syms['ENTRY_2338'])
    if usb_monitoring():
        log('[+] Entry 2: with USB monitoring: 0x80\'s control takes its mode and USB In 3/4 Trim too, and 0x2aac goes on to '
            'main_send.asm\'s')
    out, _, _ = l6ia.rebuild_archive(out, {2: l6ia.swap32(kit.inject_sharc_ldr_blocks(e2, ldr))})
    return out, dict(info, syms=syms)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input')
    ap.add_argument('output')
    ap.add_argument('--donor', help='Stock .hxf of the unit, when input is a raw L6IA and output a .hxf')
    args = ap.parse_args()
    data, is_hxf = kit.load_l6ia_from_any(args.input)
    out, _ = add_phones(data)
    kit.save_l6ia_to_any(out, args.output, donor_hxf=args.input if is_hxf else args.donor)
    print(f"[+] Wrote {args.output}")


if __name__ == '__main__':
    main()

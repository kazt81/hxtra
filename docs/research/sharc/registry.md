# SHARC tools, the primitive registry and control functions

The SHARC toolchain, the primitive registry, wrapping a primitive with a kernel of our own, and how control functions are called. Status tags as in [conventions.md](../conventions.md).

## Tools and kernels

- `tools/sharc/sasm.py`: assembler. `tools/sharc/ssim.py`: simulator (the `MANT` ALU op `0xAD` is not modelled). `tools/sharc/visa_dis.py`: disassembler for Entry 2's ISA and VISA code ([visa.md](visa.md)). Labels are case-insensitive (`fp_cur` clashes with `FP_CUR`). `IF EQ DM(I5,1) = I4` is illegal: copy to a data register first.
- `tools/sharc/nam_multi.py` generates the NAM A2 Lite kernel (checked in the simulator against `src/sharc/nam_a2.asm`).
- **Primitive registry**: in Entry 2's data at DM `0x200000..0x20060f`, 194 8-word entries `[id, init_fn, fn2, fn3, ctrl_fn, process_addr, dm_words, pm_words]`. A primitive's process code address is word 5. Words 2 and 3 are 0 or code addresses in the same VISA range as `init_fn` and `ctrl_fn`: word 2 is set in 6 entries, word 3 in 38, never both (`0x102`: word 3 `0x60ad36`, `0x11c`: `0x60ad4a`, [cores/filters.md](cores/filters.md); `0x80`, `0x84`, `0x89`: both 0). What calls them and when is not decoded. The same tag-4 LDR block (2,256 words) goes on to `0x2008cf` with 88 more 8-word rows that are another table: their words 5 and 6 are VISA addresses, and no stock graph names their first words as a type [verified offline 2026-12-07: `tests/test_sharc_prims.py`; earlier counts here took all 282 rows as primitives].
- **Where the primitives' code runs** [verified offline 2026-12-07]: 190 of the 194 process functions are 48-bit ISA in internal PM (`0x8c100..0x8ee95`); `0x271e`, `0x271f`, `0x271c` and `0x2729` run VISA in internal memory (`0x182d07..0x183039`). Control functions: 168 are VISA in DDR2 (149 distinct), 2 VISA in internal memory, 24 primitives have none. 175 primitives are members of a stock graph; the other 19 are `kit_patch_amp.UNUSED_SHARC_PRIMS`.
- **Registry-wrap technique [verified on unit for the transport]**: `tools/patch_amp.py patch --wrap-prim ID:ADDR` repoints a registry entry's process address at a custom kernel, which `CALL`s the stock address first (`ORIG`) and then does its own work. The patch asserts that the stock address equals `ADDR`, and adds a new tag-4 LDR block. No graph surgery is needed.
- Custom kernels: save and restore what they use (MODE1, R0..R7, I4..I6, L4..L6); clear `PEYEN|BDCST9` while running.
- A kernel is installed as the entry of an otherwise unused primitive; `patch_amp.py patch --asm file.asm` places code at the addresses the `.section` lines give.

## Control functions [verified offline]

- **[verified on unit]** A primitive's control function is called as (pid R4, pointer to the value R8, the core's state R12). R8 is one slot shared by all pids, followed by the writers {pid, 1, core}; R12's first words are the core's DM block (start, end, start), then its PM block. The value is not on the stack (`DM(1, I6)`) or in the core's state.
- A registry entry's `init_fn`/`ctrl_fn` addresses such as `0x6100bd` are VISA (16/32/48-bit) code in DDR2: short-word address `0x600000 + 2 * (word - 0x300000)`, from Entry 2's tag-10 boot blocks at `0x300000`. In each 32-bit word the low half is the first parcel: in that order, the 48-bit `MODIFY(I7,-2)` (`1607fffffffe`) occurs 229 times. `ssim.py` does not run VISA; [visa.md](visa.md) has its encodings.
- The generic store `0x611ddd` and `0x6100bd` copy R8 and R12 into I4 and I5 (in `0x611ddd`, `I5 = R8` = 32-bit `70be 0abf` and `I4 = R12` = `70fe 0a3f`; first read as `R0 = R8` / `R0 = R12` from their first parcels) and compare the pid in R4 with `COMPU(R4, ...)`: the C calling convention, arguments in R4, R8, R12 (decoded with `visa_dis.py`).
- In the Deluxe Comp, no member primitive uses the generic store: `0x239d` has none, and `0x102`, `0x271a`, `0x89`, `0x80` each have their own.

How the ABI was found, image by image: [features/gr-meter-log.md](../features/gr-meter-log.md) (Knobs-to-meter to Value-at-R8).

## Unused primitives' code, reused [verified offline 2026-12-07; not run on the unit yet]

No stock graph runs the 19 primitives of `UNUSED_SHARC_PRIMS` (Blob 0's root graph and composites, all 863 model node trees, Entry 6's two blobs), so their process code is dead, and our code can take its place in internal PM instead of Block 3's room (`tools/block3.py` `STOCK_PM`). Two ranges are in use:

| range | stock code | instructions | ours now | ceiling |
|---|---|---|---|---|
| `0x8cfdc..0x8d001` | `0x100`'s process (row `0x2000a0`) | 38 | the GR meter's `fc_slot` (34; `src/sharc/gr.asm`) | 38 |
| `0x8e938..0x8e970` | `0x105`'s (row `0x200550`, to `0x8e958`), then `0x104`'s (row `0x200558`) | 57 | Input Sidechain's `CTRL_2720` (49; `src/sharc/gate_sidechain.asm`) | 56: an odd count's LDR block loads a NOP after it (`patch_amp.pack_init_l48`), over the next function |

- Nothing else reaches them: no ISA or VISA branch, call, loop end or immediate names an address in either range, no DM word but those three rows' word 5, and the code before each ends in a return (`0x8cfdb` `RTS (LR)`; `0x8e935` `RTS (DB, LR)` with its two delay slots) (`tests/test_stock_pm.py`). The rows' control functions are VISA in DDR2, so they don't run there either.
- A build checks the SHA-256 of a range's 38 or 57 stock instructions before writing it (`block3.check_stock_pm`), so a second writer, or a file that isn't stock 3.80.0, stops the build. Entries 2, 4 and 6 are the same on the HX Stomp XL's 3.80.0, so the same addresses hold there.
- Each moved routine is the last of its file, in its own `.section pm` at the range's address, and ends in a return or a jump: it never runs on into what follows. It can't grow past the ceiling: a larger routine goes back into Block 3 or to another range.
- The rows of `0x105` and `0x104` still point at `0x8e938` and `0x8e959`. Nothing instantiates them, so nothing calls them; `tools/fx_block.py` may still take either row for a block of ours, which repoints it. `0x100`'s row is taken that way by the Phones block (or the MIDI block) when it is built.
- The larger pieces of the other 16 primitives' code are not free [verified offline, disassembly, 2026-12-18]: `0x45e`'s process (`0x8d434..0x8d485`, 81 instructions) is also live primitive `0x216`'s (row `0x2001c8`); `0x838` (`0x8d014..0x8d042`), `0x2392` (`0x8d1d3..0x8d206`) and `0xe`/`0x205` (`0x8d3f7..0x8d434`) are entered from the live code just before them (`0x8d012` `CALL 0x8d017` in `0x814`, `0x8d1d0` `JUMP 0x8d1d5 (DB)` in `0x23aa`, `0x8d3f4` `JUMP 0x8d3fa (DB)` in `0x228`). So these two ranges are the only dead stock code of any size; the I/O meters' code went into Block 3 ([../features/io-meters.md](../features/io-meters.md)). The smaller pieces are not checked.
- Before merge this needs a unit run: it is the first build that overwrites stock DSP code.

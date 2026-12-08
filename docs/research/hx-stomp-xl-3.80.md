# HX Stomp XL 3.80.0 measurements

**Status: verified offline from the stock 3.80.0 images.** Stock image MD5s: HX Stomp `a2cd8f4ae56f49415380270ebc484bf1`; HX Stomp XL `329e3a26d60d3de1988b6785fa833ee1`.

## Entry payloads

Payload sizes are read from each stock `.hxf`'s L6IA entries (`tools/hxf_ram.py load`) [verified offline]. The sector starts and capacities are the existing HX Stomp map used by `tools/hxf_ram.py`; whether the XL uses the same map remains unverified. Payload capacity excludes the 512-byte entry sub-header sector.

| Entry | XL payload bytes | Stomp payload bytes | Partition start (sector) | Partition sectors |      Payload capacity (bytes) |
| ----: | ---------------: | ------------------: | -----------------------: | ----------------: | ----------------------------: |
|     0 |          911,756 |             895,120 |                    `0x0` |            32,769 |                    16,777,216 |
|     1 |          181,516 |             181,516 |                 `0x8001` |             2,049 |                     1,048,576 |
|     2 |          490,648 |             490,648 |                 `0x8802` |             1,025 |                       524,288 |
|     3 |          830,900 |             830,900 |                 `0x8c03` |             2,057 |                     1,052,672 |
|     4 |       12,575,736 |          12,575,736 |                 `0x940c` |            31,737 |                    16,248,832 |
|     5 |           17,108 |              17,108 |                `0x11005` |             1,025 |                       524,288 |
|     6 |           26,372 |              26,372 |                `0x11406` |            32,769 |                    16,777,216 |
|     7 |           52,032 |              52,032 |                `0x19407` |             2,049 |                     1,048,576 |
|     8 |        4,822,676 |           4,822,676 |                `0x19c08` |         1,071,947 |                   548,836,352 |
|     9 |              132 |                 132 |               `0x11f753` |             4,611 |                     2,360,320 |
|    10 |              764 |                 764 |               `0x120956` |               161 |                        81,920 |
|    11 |            4,080 |               4,020 |               `0x1209f7` |               161 |                        81,920 |
|    12 |          444,196 |             350,028 |               `0x120a98` |           526,914 |                   269,779,456 |
|    13 |        1,046,388 |             952,612 |               `0x1a14da` |           529,276 |                   270,988,800 |
|    14 |       54,264,320 |          54,264,320 |               `0x222856` |         remainder | not bounded by the static map |

Entries 1–10 and 14 have equal HX Stomp and HX Stomp XL payload sizes. Entries 0, 11, 12 and 13 differ. Entry 14 is the final partition in the loader's map; its end depends on the physical eMMC size.

The physical XL eMMC sector count was not queried: the XL was in normal application mode, not the RAM loader's info mode. The listed partition values are not a live capacity or partition-table read from the XL.

## Preset DSP limit

The HX Stomp stock app's limit function at `0x28e01e88` and an identical XL function at `0x28e07fa8` were located by instruction signature [verified offline]. Unicorn calls return `[1, 1, 0]` for totals `[8999, 9000, 9001]` on both functions. The XL function's connection to preset admission and the XL's fixed overhead have not yet been verified; the shared 9,000-unit (90%) preset limit remains a hypothesis.

## HX Stomp-only parts of ported features

- **Metronome created off, loaded off, left alone by snapshots** [verified offline: XL builds, 2026-12-07]: `tools/features/blocks_off.py` (`STOMP_ONLY`) and the Metronome's created-off hooks (`tools/features/metronome.py` `CREATED_OFF`) hook HX Stomp addresses only, so an XL build with `HX_CLICK` leaves them out. On the XL the Metronome starts on when placed, loads as saved and follows each snapshot's Snapshot Bypass ([features/metronome.md](features/metronome.md)).
- **USB In 3/4 Trim** [verified offline: tests/test_usb_monitor.py, 2026-12-08; no XL file, the XL build itself not run]: the row is the HX Stomp's stock I/O record 0xa2 (`tools/features/usb_monitor.py` `STOCK_ROWS`), and its hooks (the I/O init, the three I/O setters' sends, the Global Settings reset's I/O step, the label slot) are HX Stomp addresses. `patch_menu.feature_rows` gives the XL only `XL_STOCK_ROWS`, which `usb_monitor` leaves empty, so an XL build with `HX_USB_MONITOR` has Path A Out alone: no `SETTING_USB_MONITOR_USB34_TRIM` in its `hxtra.inc`, so `src/m4/usb_monitor.s` assembles without the trim's handlers and sends the mode word alone, and `apply` makes none of the trim's hooks. The DSP code is the same on both units and keeps the 3/4 trim's gain at 0 dB until a code 30 word comes, which the XL's M4 never sends. Whether the XL's record 0xa2 is the same unused record has not been checked.
  - The XL still carries the trim's DSP code, which no XL path uses: `CTRL_T34` and the 3/4 trim's ramp in `main_send.asm`'s Send writer. That is 93 more words of Block 3 for `HX_USB_MONITOR` (`tools/block3.py` `cost`: 282 at next ce29fe2, 375 here) and 348 more Entry 2 bytes (`ENTRY2`: 996, 1344) [verified offline: tools/block3.py, 2026-12-08]. The DSP payload stays shared because `tests/test_usbmon.py` `test_xl_monitor_uses_the_same_dsp_payload` expects the XL's patched Entry 2 to equal the HX Stomp's. With the XL web combination (GR, FX gate, gate sidechain, click, USB monitoring, 2 NAM slots) `block3` gives 1860 of 2528 words and 519788 of 524288 Entry 2 bytes, and `fits` holds, but `ENTRY2_BASE` was measured on HX Stomp builds. The real XL check is `test_xl_monitor_uses_the_same_dsp_payload` and `tests/test_firmware.py` `test_xl_nam_and_ported_features_build_together`, which need `HX_STOMP_XL_HXF`.
  - The XL has no I/O-init restore guard: `um_io_init_save` and `um_io_init` are trim code, and the XL's I/O store addresses (the I/O init, USB In 1/2 Trim's record, the store lock) are not known. On the HX Stomp the guard also keeps a mode word that the init copied from the app's `usbInGain0_1` out of USB In 1/2 Trim's record ([features/usb-monitor.md](features/usb-monitor.md), "The M4 side"). So on the XL, as on next before the trim, a mode word may reach USB In 1/2 Trim after a Global Settings reset or HX Edit's globals [hypothesis]. Testing it on the XL needs the XL I/O store's addresses first.

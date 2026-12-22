"""DSP Watch: a measuring build for the DSP load of presets and models, never on the web page or in a release. The SHARC side
(tools/patch_dspwatch.py, src/sharc/dsp_watch.asm) counts lost audio blocks, each block's graph cycles and DDR2 read times and
writes them into the outgoing SPI frames' tail; this M4 side (src/m4/dsp_watch.s) reads them, adds the DSP link's own counters
and an idle-task meter of the M4, and sends a report once a second as MIDI CCs on channel 16.

The M4 side has two handlers and an idle task:
- before the DSP stream's receive callback (the literal 0x28da6134, shared with the GR meter): a frame whose word 239 reads
  0x0D5A in its high half (halfwords swapped, as every frame word) carries words 224..238 of the window in its low half, when
  the frame is whole (word 0 the magic) and its messages (from word 2, as many as word 1's low half says) stop before word 224:
  the SHARC fills a send buffer from its start and leaves the rest, so a longer batch overwrites the words and keeps the mark.
  The first such frame of a window is only noted, as it may be torn; the next one gives every word, once: the totals kept as
  received, the window maxima (230..232, 237) as the largest since the last report, and its word 239 as seq. A frame of an
  older window (a send buffer the SHARC left as it was) is not read;
- before the UI events' post (0x28db8830, shared with the MIDI block and the screen mirror): every 100th class-3 event (the key
  task's 100 Hz tick) takes a snapshot of every field, and the ticks after it send the report, at most PER_TICK CCs each,
  through the stock MIDI sender, as the MIDI block sends its messages (the MIDI Out jack and USB). The sender takes its mutex
  with a blocking lock, and a consumer stalled there lets the key task's queue fill (it stops the unit), so a tick sends only
  after the try-lock 0x28e24c20 takes that mutex, else its CCs wait for a later tick. A snapshot due while the last report
  still goes out is skipped and counted;
- with HX_DSP_WATCH_IDLE=1 (the default), the idle task (the literal 0x28dadd0c, read once at kernel start) runs the module's
  loop instead of the stock `b .`: it reads CYCCNT over and over, counts min(Δ, C) of each read-to-read time Δ as idle, and Δ > C
  as a gap (an interrupt or another task ran). A gap stores the counts, and a read after the store starts the next time: the
  store's pass counts min(Δ, C) as idle and is neither clean nor a gap. HX_DSP_WATCH_IDLE=0 leaves the idle task stock and
  sends 0 in fields 31..36.

The report (FIELDS, in this order): CC 102 with the report's number & 0x7f, then each field as k CCs 103 of 7 bits, least
significant first, then CC 104 with the sum of the CC 103 values & 0x7f; tools/qa/dsp_watch_rx.py reads it back.

It cannot be built with I/O Meters: both write the outgoing frames' word 224."""
from features import Input

FLAG = 'HX_DSP_WATCH'
WEB = False
CONFLICTS = ('io_meter',)
XL_PORTED = False
MODULE = 'src/m4/dsp_watch.s'

RX_CB_LIT, RX_CB = 0x28da6134, 0x10001095                   # the DSP stream's receive callback (as features/gr.py)
POST, POST_STOCK = 0x28db8830, bytes.fromhex('f8b5 0446')   # (event): every UI event to its listeners; push {r3-r7,lr}; mov r4,r0
IDLE_LIT, IDLE_STOCK = 0x28dadd0c, 0x100009cb               # the idle task's entry (TCB 40), loaded once at 0x28dadc6c: `b .`
LINK = 0x281e1030                                           # the DSP link's object: its counters at +0x64..+0x90

# The idle loop's C: the clean path (dw_loop up to dw_gap) is CLEAN_INSTRUCTIONS 16-bit instructions, about 26 cycles each from
# SDRAM (docs/research/features/screen-mirror.md), so a clean read-to-read time T0 is about 364 cycles. A gap's store is timed
# apart, from the gap's read to a read after it, and the pass from that read has the clean path's shape, so every time C
# classifies is a clean path's or one with something else in it: C is T0 and a margin of 2 instruction times for its
# fetches' spread, about 300 cycles below a SysTick gap (T0 plus the handler's 330..420 cycles). HX_DSP_WATCH_IDLE_C sets it
# again, from an idle run's cmin, cmax (both T0's) and gap count.
CYCLES_PER_INSTRUCTION = 26
CLEAN_INSTRUCTIONS = 14
IDLE_C_DEFAULT = CYCLES_PER_INSTRUCTION * (CLEAN_INSTRUCTIONS + 2)
IDLE_C_MAX = (1 << 14) - 1          # cmin and cmax go in 14 bits; "none" is 16383
INPUTS = (Input('HX_DSP_WATCH_IDLE', default='1', choices=('0', '1')),
          Input('HX_DSP_WATCH_IDLE_C', default=str(IDLE_C_DEFAULT)))

VERSION = 2
VERSIONS = (1, 2)                   # read both: version 1 sent the DDR2 reads' sum (sdsum) where 2 sends sidle
TICKS = 100                         # class-3 events a report
PER_TICK = 3                        # CCs a tick at most
CHANNEL = 16
CC_START, CC_DATA, CC_END = 102, 103, 104
TOTAL, SATURATED, VALUE = 'total', 'saturated', 'value'     # a running count sent as its low bits (the Mac takes the
                                                            # differences); a value held at the field's top; a value's low bits
FIELDS = (          # (name, CCs, kind), in the report's order
    ('version', 1, VALUE),
    ('dtick', 3, VALUE),            # the kernel tick (0x10081008, 100 kHz) since the last report
    ('seq', 2, TOTAL),              # word 239's window number, of the last marked frame
    ('frames', 2, SATURATED),       # marked frames since the last report
    ('lost', 3, TOTAL), ('rel', 3, TOTAL), ('takes', 3, TOTAL), ('runs', 3, TOTAL),
    ('behind_in', 3, TOTAL), ('behind_out', 3, TOTAL),                          # words 224..229
    ('gmax', 3, SATURATED), ('lmax', 3, SATURATED), ('gloss', 3, SATURATED),    # words 230..232: the most since the last report / 16
    ('g80', 3, TOTAL), ('g90', 3, TOTAL), ('g95', 3, TOTAL), ('g100', 3, TOTAL),  # words 233..236
    ('sdmax', 2, SATURATED),        # word 237: the most since the last report
    ('sidle', 3, SATURATED),        # word 238: the stock idle task's idle % x 1000, the last (it lags: see dsp_watch.asm)
    ('link_rx', 3, TOTAL), ('link_rx_data', 3, TOTAL), ('link_rx_words', 3, TOTAL), ('link_tx', 3, TOTAL),
    ('link_tx_data', 3, TOTAL), ('link_tx_words', 3, TOTAL), ('link_msgs', 3, TOTAL), ('link_closed', 3, TOTAL),
    ('link_behind', 3, TOTAL), ('link_gaps', 3, TOTAL), ('link_nobuf', 3, TOTAL),
    ('link_maxmsg', 2, VALUE),
    ('idle', 4, SATURATED),         # the idle task's idle cycles since the last report
    ('clean', 3, SATURATED), ('gaps', 3, SATURATED),
    ('cmin', 2, SATURATED), ('cmax', 2, SATURATED),     # the least and most clean read-to-read time since the last report
    ('dcyc', 4, SATURATED),         # CYCCNT since the last report
    ('skipped', 2, TOTAL),          # snapshots skipped
)
LINK_OFFSETS = (0x64, 0x84, 0x8c, 0x68, 0x88, 0x90, 0x7c, 0x70, 0x74, 0x78, 0x6c, 0x80)     # link_rx .. link_maxmsg, in order
IDLE_FIELDS = ('idle', 'clean', 'gaps', 'cmin', 'cmax', 'dcyc')
REPORT_CCS = 2 + sum(k for _, k, _ in FIELDS)


def index(name):
    return [f[0] for f in FIELDS].index(name)


def idle_c(raw):
    try:
        c = int(raw)
    except ValueError:
        c = 0
    if not 1 <= c <= IDLE_C_MAX:
        raise SystemExit(f'dsp_watch: HX_DSP_WATCH_IDLE_C is a whole number of cycles from 1 to {IDLE_C_MAX}, not {raw!r}')
    return c


def inc(idle=True, c=IDLE_C_DEFAULT):
    """dsp_watch.inc: the switches, the field table and each field's index."""
    lines = ['@ dsp_watch.inc - generated by tools/features/dsp_watch.py', f'.equ DW_IDLE, {int(idle)}', f'.equ DW_C, {c}',
             f'.equ DW_VERSION, {VERSION}', f'.equ DW_TICKS, {TICKS}', f'.equ DW_PER_TICK, {PER_TICK}',
             f'.equ DW_CHANNEL, {CHANNEL - 1}', f'.equ DW_CC_START, {CC_START}', f'.equ DW_CC_DATA, {CC_DATA}',
             f'.equ DW_CC_END, {CC_END}', f'.equ DW_LINK, {LINK:#x}', f'.equ DW_FIELDS, {len(FIELDS)}',
             f'.equ DW_CCS, {REPORT_CCS}', f'.equ DW_LINK_WORDS, {len(LINK_OFFSETS)}']
    lines += [f'.equ DW_F_{name.upper()}, {i}' for i, (name, _, _) in enumerate(FIELDS)]
    lines += ['.macro DW_FIELD_TABLE',            # bits 0..2 the CCs, bit 4 saturated
              '    .byte ' + ', '.join(str(k | (0x10 if kind == SATURATED else 0)) for _, k, kind in FIELDS), '.endm',
              '.macro DW_LINK_TABLE', '    .byte ' + ', '.join(f'{o:#x}' for o in LINK_OFFSETS), '.endm']
    return {'dsp_watch.inc': '\n'.join(lines) + '\n'}


def apply(p):
    idle = p.input('HX_DSP_WATCH_IDLE') == '1'
    m = p.module(MODULE, inc(idle, idle_c(p.input('HX_DSP_WATCH_IDLE_C'))))
    p.chain_ptr(RX_CB_LIT, RX_CB, before=m['dsp_watch_frame'])
    p.chain_entry(POST, POST_STOCK, before=m['dsp_watch_post'])
    if idle:
        p.expect(IDLE_LIT, IDLE_STOCK.to_bytes(4, 'little'), 'the idle task\'s entry')
        p.put(IDLE_LIT, (m['dsp_watch_idle'] | 1).to_bytes(4, 'little'), 'the idle task\'s entry')

"""I/O Meters: input and Main output peak meters on Home and in the Edit view (src/m4/io_meter.s; DSP side tools/patch_iometer.py)."""
import numbox
from features import Setting, gr

FLAG = 'HX_IO_METER'
STOMP_ONLY = True                   # left out of HX Stomp XL builds: its paint sites are the HX Stomp's alone
MENU = 'Displays'
ORDER = 116                         # after gr, whose LAYOUT it reads, and after exp_display in Displays
MODULE = 'src/m4/io_meter.s'
SETTINGS = (
    Setting('show', b'Meters\nI/O', (b'Off', b'Home', b'Edit', b'Both')),     # bit 0 Home, bit 1 Edit
    Setting('number', b'Number\nI/O', (b'Off', b'Live', b'Max 10s')),       # shown where the meters are
)
HELD = 60                           # io_data + 60: nonzero while Footswitch View's screen shows; the repaint waits

RX_CB_LIT, RX_CB = gr.RX_CB_LIT, gr.RX_CB
HOME_PAINT_LIT, HOME_PAINT = gr.HOME_PAINT_LIT, gr.HOME_PAINT
EDIT_PAINT_LIT, EDIT_PAINT = gr.EDIT_PAINT_LIT, gr.EDIT_PAINT
VIEW_PAINT_LIT, VIEW_PAINT = gr.VIEW_PAINT_LIT, gr.VIEW_PAINT
LED_TICK_CALL, LED_SLEEP = 0x28db7f44, 0x28e24c58                 # the LED task's 1 ms sleep: the meters' clock

TAG = 0x4E                          # word 219's top byte (src/sharc/io_meter.asm TAG)
WORD = 219                          # frame words 219..224: tag and window count, input peak, output peak, the XOR of the other five,
WORDS = 6                           # output's and input's K-weighted sums of squares over the window (L + R, each over b0 squared)
WINDOW = 1200                       # samples a window at 48 kHz: 25 ms, 16 to the 400 ms of momentary loudness
SHELF = (1.53512485958697, -2.69169618940638, 1.19839281085285, -1.69065929318241, 0.73248077421585)  # BS.1770-4 Annex 1: b0..b2, a1, a2
RLB = (-1.99004745483398, 0.99007225036621)                                                         # its high-pass's a1, a2 (b: 1, -2, 1)
SEGMENTS = 16
DB = tuple(-75 + 5 * k for k in range(SEGMENTS))   # segment k lights from DB[k] dBFS up: the top one is 0 dBFS, clip
GREEN, YELLOW, RED, UNLIT = 0x00d000, 0xf0c000, 0xff0000, 0x303030
SEG_W, PITCH = 6, 7                 # px: 16 segments of 6 with 1 px gaps, 111 px a meter
X = (43, 166)                       # input's and output's left column: clear of GR's readouts and edge lights, EXP's bars
NARROW = (5, 6, (59, 166))          # Edit with I/O Number on: segment width, pitch, x; 95 px a meter, clear of the number boxes
NUM_BOX = (58, 22)                  # w, h: "-88.8" is 57 px in hx21_regularFont with its trailing spacing; the font's 21 px cell
NUM_X = (0, 262)                    # the input's box from the left edge, the output's ending at x 319
NUM_ROWS = (123, 115)               # bottom rows: Home's over GR's Middle band below Mtr Size L, Edit's between the block title and path B
EDIT_TITLE_TO, PATH_B_FROM = 114, 137   # Edit: the selected block's icon and title reach row 114; the second path's blocks start at 137
GR_DRAWN_AT = 48                    # gr.s's data + 48: the layout it drew on this screen this paint (0 for none; Home's Large at Middle is stock's)
NUM_TEXT = ((0, 6), (320, 8))       # text x and anchor: the input's from the left edge (6), the output's ending at the right (8)
CUR_REF = 0x28df024d                # (ref) -> {setlist, slot} of the current preset (src/m4/preset_color.s)
LG = (1.33062122e-03, 1.41350816, -0.567784445, 0.153924649)   # log2(1 + t), t in [0, 1): within 0.0014 (0.004 dB), least squares
HOME_ROWS = (110, 3)                # bottom row and height: over the footswitch labels (to row 109), under the divider (117)
EDIT_ROWS = (128, 5)                # over GR's Middle band (to row 127), under the second path's blocks (from row 137)
REQUEST_MS, STALE_MS = 25, 250      # repaints at most this often; no new window for this long darkens the meters
DECAY_Q8 = 38                       # 30 dB/s: 0.15 of a 5 dB segment each REQUEST_MS, in 1/256 segments


def threshold(db):
    """The float bits of the linear peak at db dBFS: positive floats order as their bits do."""
    import struct
    return struct.unpack('<I', struct.pack('<f', 10.0 ** (db / 20.0)))[0]


def f32(x):
    import struct
    return struct.unpack('<I', struct.pack('<f', x))[0]


def kw_constants():
    """The K filter as src/sharc/io_meter.asm runs it: the shelf over b0, so a window's sums come out over b0 squared."""
    b0, b1, b2, a1, a2 = SHELF
    return {'KW_NA1': -a1, 'KW_NA2': -a2, 'KW_G1': b1 / b0 - a1, 'KW_G2': b2 / b0 - a2, 'KW_NC1': -RLB[0], 'KW_NC2': -RLB[1]}


def offset_tenths():
    """Tenths of a LU to add to 100 log10(2) log2(sum): the sums come over b0 squared, and 16 windows hold 19,200 samples."""
    import math
    return 10 * (10 * math.log10(SHELF[0] ** 2 / (16 * WINDOW)) - 0.691)


def loudness(sum_in, sum_out):
    """(input, output) momentary loudness as io_meter.s shows it: tenths of a LU, None under -70 LUFS."""
    import math
    out = []
    for s in (sum_in, sum_out):
        t = round(100 * math.log10(s) + offset_tenths()) if s > 0 else None
        out.append(None if t is None or t < -700 else min(t, 999))
    return tuple(out)


def colour(k):
    return RED if k == SEGMENTS - 1 else YELLOW if DB[k] >= -15 else GREEN


def rgb565(c):
    """0xRRGGBB in the screen's 5-6-5, blue high and red low."""
    r, g, b = c >> 16, (c >> 8) & 0xff, c & 0xff
    return (b >> 3) << 11 | (g >> 2) << 5 | r >> 3


def yield_from():
    """The smallest GR Mtr Size whose Middle band reaches Home's meter rows: there the meters give way (255: none)."""
    return next((t for t in gr.SIZES if gr.middle_rows(t)[0] < HOME_ROWS[0] + HOME_ROWS[1]), 255)


def inc(meter=None, exp=False, box=None):
    """io.inc and numbox.inc: meter the GR meter's module, exp whether the EXP display is built, box numbox.s's module
    (none: the numbers are worked out but not drawn)."""
    shown, layout = (meter['data'] + gr.SHOWN, meter['data'] + gr.LAYOUT) if meter else (0, 0)
    values = {'IO_TAG': TAG, 'IO_WORD': 4 * WORD, 'SEG_W': SEG_W, 'PITCH': PITCH, 'X_IN': X[0], 'X_OUT': X[1],
              'HOME_ROW': HOME_ROWS[0], 'HOME_H': HOME_ROWS[1], 'EDIT_ROW': EDIT_ROWS[0], 'EDIT_H': EDIT_ROWS[1],
              'REQUEST_MS': REQUEST_MS, 'STALE_MS': STALE_MS, 'DECAY_Q8': DECAY_Q8,
              'UNLIT': rgb565(UNLIT), 'CUR_REF': CUR_REF, 'TENTHS': f32(100 * 0.30102999566398120), 'OFFSET': f32(offset_tenths()),
              'LG0': f32(LG[0]), 'LG1': f32(LG[1]), 'LG2': f32(LG[2]), 'LG3': f32(LG[3]),
              'NUM_W': NUM_BOX[0], 'NUM_H': NUM_BOX[1], 'NUM_X_IN': NUM_X[0], 'NUM_X_OUT': NUM_X[1],
              'NUM_HOME_ROW': NUM_ROWS[0], 'NUM_EDIT_ROW': NUM_ROWS[1], 'NUM_TX_IN': NUM_TEXT[0][0], 'NUM_AN_IN': NUM_TEXT[0][1],
              'NUM_TX_OUT': NUM_TEXT[1][0], 'NUM_AN_OUT': NUM_TEXT[1][1], 'NUM_SIZE': numbox.size(*NUM_BOX), 'EXP_BUILT': int(exp),
              'GEO_BARS': PITCH | SEG_W << 8 | X[0] << 16 | X[1] << 24,
              'GEO_NARROW': NARROW[1] | NARROW[0] << 8 | NARROW[2][0] << 16 | NARROW[2][1] << 24, 'GR_SHOWN': shown, 'GR_LAYOUT': layout, 'GR_DRAWN': meter['data'] + GR_DRAWN_AT if meter else 0, 'YIELD_FROM': yield_from(), 'HELD': HELD}
    return {**numbox.inc(box), 'io.inc': '@ io.inc - generated by tools/features/io_meter.py\n'
                      + ''.join(f'.equ {k}, {v:#x}\n' for k, v in values.items())
                      + '.macro THRESHOLDS\n    .word ' + ', '.join(f'{threshold(d):#x}' for d in DB) + '\n.endm\n'
                      + '.macro COLOURS\n    .hword ' + ', '.join(f'{rgb565(colour(k)):#x}' for k in range(SEGMENTS)) + '\n.endm\n'}


def apply(p):
    from features import exp_display
    m = p.module(MODULE, inc(p.modules.get(gr.MODULE), exp_display.MODULE in p.modules, numbox.build(p)))
    p.chain_ptr(RX_CB_LIT, RX_CB, before=m['io_frame'])
    p.chain_bl(LED_TICK_CALL, LED_SLEEP, after=m['io_tick'])
    p.chain_ptr(HOME_PAINT_LIT, HOME_PAINT, after=m['io_home'])
    p.chain_ptr(EDIT_PAINT_LIT, EDIT_PAINT, after=m['io_edit_top'])
    p.chain_ptr(VIEW_PAINT_LIT, VIEW_PAINT, after=m['io_edit_params'])

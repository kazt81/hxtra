"""DSP Cap: the limit the firmware checks a preset's declared DSP costs against (9000: the fixed 1500 plus 75% for the blocks),
raised to HX_DSP_CAP_VALUE (9000..65535, default 65535: no cap in practice) for test builds with HX_DSP_CAP=1 that measure
what the DSP really holds. Never on the web page or in a release: HX Edit keeps its own limit, and a preset past 9000
will not load on a build without it.

One leaf holds the limit, 0x28e01e88 (movw r0,#9000; cmp r1,r0; fits when not higher), and three paths call it: adding a block,
the model browser's greying, and the fit check a preset load goes through. Only its first 4 bytes change. The DSP Meter keeps
showing the stock /75."""
import patch_amp as pa
from features import Input

FLAG = 'HX_DSP_CAP'
INPUTS = (Input('HX_DSP_CAP_VALUE', default='65535'),)
WEB = False
XL_PORTED = False
STOCK_CAP = 9000
LEAF = 0x28e01e88
LEAF_STOCK = bytes.fromhex('42f22830 8142 8cbf 0020 0120 7047 00bf')


def cap_of(text):
    cap = int(text, 0)
    if not STOCK_CAP <= cap <= 0xffff:
        raise SystemExit(f'dsp_cap: HX_DSP_CAP_VALUE is {STOCK_CAP}..65535, not {cap}')
    return cap


def apply(p):
    cap = cap_of(p.input('HX_DSP_CAP_VALUE'))
    p.expect(LEAF, LEAF_STOCK, 'the DSP limit leaf')
    p.put(LEAF, pa._encode_thumb_movw(0, cap), f'the DSP limit, {cap}')

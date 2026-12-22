"""tools/features/dsp_cap.py: the DSP limit's leaf takes the cap HX_DSP_CAP_VALUE gives, and nothing else changes."""
import pytest

import patch_amp as pa
from features import dsp_cap
from firmware import built, stock_e0, reader


def test_the_stock_cap_encodes_as_the_stock_leaf():
    assert pa._encode_thumb_movw(0, dsp_cap.STOCK_CAP) == dsp_cap.LEAF_STOCK[:4]


@pytest.mark.parametrize('text', ['8999', '65536', '-1'])
def test_a_cap_out_of_range_is_refused(text):
    with pytest.raises(SystemExit):
        dsp_cap.cap_of(text)


@pytest.mark.parametrize('text, cap', [('9000', 9000), ('12000', 12000), ('0xffff', 0xffff)])
def test_a_cap_in_range_is_taken(text, cap):
    assert dsp_cap.cap_of(text) == cap


@pytest.mark.firmware
def test_the_stock_leaf_is_where_the_feature_looks():
    assert reader(stock_e0())(dsp_cap.LEAF, len(dsp_cap.LEAF_STOCK)) == dsp_cap.LEAF_STOCK


@pytest.mark.firmware
@pytest.mark.parametrize('cap, first', [(9750, '42f21660'), (10000, '42f21070'), (12000, '42f6e060'), (0xffff, '4ff6ff70')])
def test_the_build_puts_the_cap_in_the_leaf_only(cap, first):
    read, on = built({'HX_DSP_CAP': '1', 'HX_DSP_CAP_VALUE': str(cap)})
    assert 'dsp_cap' in on
    assert read(dsp_cap.LEAF, 16) == bytes.fromhex(first) + dsp_cap.LEAF_STOCK[4:]


@pytest.mark.firmware
def test_the_cap_is_off_unless_a_value_is_given():
    read, on = built({'HX_DSP_CAP': '1'})
    assert 'dsp_cap' in on
    assert read(dsp_cap.LEAF, 16) == bytes.fromhex('4ff6ff70') + dsp_cap.LEAF_STOCK[4:]

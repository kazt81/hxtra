"""The SHARC primitives the patchers may take for a kernel of their own: none that stock audio runs through."""
import os

import pytest

import kit_patch_amp
import patch_amp
import visa_dis

IO_WRITERS = (0x2aa8, 0x2aaa, 0x2aab, 0x2aac)   # Main, Send, phones, USB out [verified on unit, docs/research/sharc/usb-routing.md]
ROOT_GRAPH = (0x261a, 0x238f)


def test_the_two_lists_agree():
    assert patch_amp.UNUSED_SHARC_PRIMS == kit_patch_amp.UNUSED_SHARC_PRIMS


def test_no_live_primitive_is_offered():
    ids = {pid for pid, _ in patch_amp.UNUSED_SHARC_PRIMS}
    assert not ids & set(IO_WRITERS + ROOT_GRAPH)


def test_rows_are_registry_rows():
    for pid, row in patch_amp.UNUSED_SHARC_PRIMS:
        assert 0x200000 <= row < 0x200610 and row % 8 == 0, f'{pid:#x}: {row:#x}'


@pytest.mark.firmware
def test_the_list_is_every_primitive_no_stock_graph_runs():
    """The registry's 194 rows (0x200000..0x20060f) less those any stock graph has as a member. The 88 rows after them, in the same
    LDR block, are another table: no graph names their ids."""
    stock = os.environ.get('HX_STOMP_HXF')
    if not stock:
        pytest.skip('HX_STOMP_HXF is not set')
    data = patch_amp.load_l6ia_from_any(stock)[0]
    e = patch_amp.l6ia.parse(data)[2]
    img = visa_dis.parse_entry2(data[e['payload_off']: e['payload_off'] + e['payload_len']])
    rows = [(img.dm[a], a) for a in range(0x200000, 0x200610, 8)]
    used = kit_patch_amp.stock_prims_in_use(data)
    assert len(rows) == 194 and sum(pid in used for pid, _ in rows) == 175
    assert sorted(r for r in rows if r[0] not in used) == sorted(patch_amp.UNUSED_SHARC_PRIMS)
    assert not {img.dm[a] for a in range(0x200610, 0x2008d0, 8)} & used

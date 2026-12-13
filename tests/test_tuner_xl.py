"""XL tuner control hooks against stock firmware."""
import os
import struct

import pytest

import features
import patch_amp as pa
import patch_menu as pm
import setting_ids
from features import label_color, splash, tuner
from firmware import branch_target, reader

MODS = features.load()
IDS = setting_ids.by_name()


@pytest.mark.firmware
def test_xl_tuner_hooks_and_two_settings_match_stock():
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    load = lambda index: pa.get_entry_swapped(archive, index)
    stock = reader(load(0))
    tuner_name = struct.unpack('<I', stock(0x28e2b4d4, 4))[0]
    assert stock(tuner_name, 13) == b'gTunerViewID\0'
    assert branch_target(0x28dda198, stock(0x28dda198, 4)) == tuner.XL.request
    assert stock(tuner.XL.tap_site, 4) == pm.thumb_bw(tuner.XL.tap_site, tuner.XL.tap_core)
    assert tuner.XL_SETTINGS == tuner.SETTINGS[:2]

    entries, enabled = pm.menu_entries(load, [label_color, tuner, splash],
                                       {'HX_TUNER': '1', 'HX_LABEL_COLOR': '1'}, IDS, layout=pm.XL_MENU)
    assert tuner in enabled and label_color in enabled
    read = reader(entries[0])
    for site in (tuner.XL.tap_site, tuner.XL.turn, *tuner.XL.reset_sites, tuner.XL.paint_switch,
                 tuner.XL.next_read, tuner.XL.prev_read, tuner.XL.page_store, tuner.XL.dots_read):
        assert branch_target(site, read(site, 4)) >= pm.XL_MENU.base
    assert read(tuner.XL.page_dots, 2) == bytes([tuner.PAGES, 0x20])

"""The XL tuner's hooks against its stock firmware: src/m4/tuner.s runs on both units' addresses in tests/test_tuner.py."""
import os
import struct

import pytest

import image_store
import patch_amp as pa
import patch_menu as pm
import setting_ids
from features import label_color, splash, tuner
from firmware import branch_target, reader
from test_tuner import FLATS

IDS = setting_ids.by_name()


@pytest.mark.firmware
def test_xl_tuner_hooks_and_three_settings_match_stock(monkeypatch):
    path = os.environ.get('HX_STOMP_XL_HXF')
    if not path:
        pytest.skip('HX_STOMP_XL_HXF is not set')
    archive = pa.load_l6ia_from_any(path)[0]
    load = lambda index: pa.get_entry_swapped(archive, index)
    stock = reader(load(0))
    tuner_name = struct.unpack('<I', stock(0x28e2b4b0 + 8 * tuner.XL.tuner_view + 4, 4))[0]
    assert stock(tuner_name, 13) == b'gTunerViewID\0'
    assert branch_target(0x28dda198, stock(0x28dda198, 4)) == tuner.XL.request
    assert stock(tuner.XL.tap_site, 4) == pm.thumb_bw(tuner.XL.tap_site, tuner.XL.tap_core)
    assert tuner.XL_SETTINGS == tuner.SETTINGS
    assert stock(tuner.XL.note_read, 4) == tuner.NOTE_READ_STOCK
    assert branch_target(tuner.XL.note_read + 4, stock(tuner.XL.note_read + 4, 4)) == tuner.XL.set_image
    assert stock(tuner.XL.flats, len(FLATS)) == bytes(FLATS)

    placed, original = {}, pm.Patch.module

    def module(self, path, inc=None):
        placed[path] = (original(self, path, inc), inc)
        return placed[path][0]

    monkeypatch.setattr(pm.Patch, 'module', module)
    entries, enabled = pm.menu_entries(load, [label_color, tuner, splash],
                                       {'HX_TUNER': '1', 'HX_LABEL_COLOR': '1'}, IDS, layout=pm.XL_MENU)
    assert tuner in enabled and label_color in enabled
    read = reader(entries[0])
    for site in (tuner.XL.tap_site, tuner.XL.turn, *tuner.XL.reset_sites, tuner.XL.paint_switch,
                 tuner.XL.next_read, tuner.XL.prev_read, tuner.XL.page_store, tuner.XL.dots_read, tuner.XL.note_read):
        assert branch_target(site, read(site, 4)) >= pm.XL_MENU.base
    assert read(tuner.XL.page_dots, 2) == bytes([tuner.PAGES, 0x20])
    m, inc = placed['src/m4/tuner.s']
    assert inc['tuner.inc'] == tuner.tuner_inc(tuner.XL, placed[tuner.LABEL_COLOR][0]['label_any']), "the XL's addresses"
    assert branch_target(tuner.XL.note_read, read(tuner.XL.note_read, 4)) == m['tuner_note']
    e7, e8 = entries[7], entries[8]
    stock_count = struct.unpack_from('<I', load(7), 0x18)[0]
    sharps = [i for i in range(stock_count, struct.unpack_from('<I', e7, 0x18)[0])
              if (lambda im: (im.width, im.height, e8[im.offset:im.offset + im.length]))(image_store.image_at(e7, e8, i))
              == (10, 28, tuner.sharp_pixels())]
    assert len(sharps) == 1 and inc['tuner_sharp.inc'] == tuner.sharp_inc(sharps[0])
    assert pa._encode_thumb_movw(1, sharps[0]) in read(m.va, m.symbols['knob_get'])
    disabled, _ = pm.menu_entries(load, [label_color, tuner, splash], {}, IDS, layout=pm.XL_MENU)
    assert reader(disabled[0])(tuner.XL.note_read, 4) == tuner.NOTE_READ_STOCK

"""tools/qa/hx_unit.py: the one HX Stomp on USB, its MIDI port and its audio device."""
import json
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools', 'qa'))
import hx_unit  # noqa: E402


def test_the_one_unit_on_usb():
    unit = hx_unit.pick(environ={}, serials=['1234'])
    assert unit.serial == '1234' and unit.audio == 'serial:1234'


@pytest.mark.parametrize('serials', [[], ['1234', '5678']])
def test_none_or_several_units_stop(serials):
    with pytest.raises(SystemExit, match=f'{len(serials)} HX Stomps on USB'):
        hx_unit.pick(environ={}, serials=serials)


def test_the_midi_port_is_the_one_named_like_hx_stomp():
    unit = hx_unit.pick(environ={}, serials=['1234'])
    assert unit.midi_port(['IAC Driver Bus 1', 'HX Stomp']) == 'HX Stomp'
    with pytest.raises(SystemExit, match='2 MIDI ports'):
        unit.midi_port(['HX Stomp', 'HX Stomp XL'])


def test_hx_stomp_midi_port_names_the_port_and_goes_on_to_the_tools():
    unit = hx_unit.pick(environ={hx_unit.MIDI_ENV: 'HX Stomp XL'}, serials=['1234'])
    assert unit.midi_port(['HX Stomp', 'HX Stomp XL']) == 'HX Stomp XL'
    assert unit.env[hx_unit.MIDI_ENV] == 'HX Stomp XL'


def test_usb_serials_reads_system_profiler():
    tree = {'SPUSBDataType': [{'_items': [
        {'vendor_id': '0x0e41  (Line 6)', 'product_id': '0x4246', 'serial_num': ' 1234 '},
        {'vendor_id': '0x05ac', 'product_id': '0x4246', 'serial_num': '9'},
        {'_items': [{'vendor_id': '0x0e41', 'product_id': '0x4253', 'serial_num': '5678'}]}]}]}
    run = lambda *a, **k: SimpleNamespace(stdout=json.dumps(tree))  # noqa: E731
    assert hx_unit.usb_serials(run) == ['1234', '5678']

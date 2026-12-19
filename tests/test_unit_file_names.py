"""The HX Stomp / HX Stomp XL file naming rule (CONTRIBUTING.md): a feature's HX Stomp assembly is src/m4/<name>.s, its HX Stomp
XL assembly, when it needs its own file, src/m4/<name>_xl.s, its DSP code src/sharc/<name>.asm, and one tools/features/<name>.py
carries both units' paths."""
from pathlib import Path

import features

ROOT = Path(__file__).resolve().parent.parent
NOT_NAMED_FOR_A_FEATURE = {
    'src/m4/page_mode_xl.s': "tools/patch_menu.py's XL page mode",
    'src/m4/numbox.s': "tools/numbox.py's number box, shared by gr and io_meter",
    'src/m4/preset_keys.s': "tools/patch_menu.py's preset-file key engine",
    'src/m4/strip.s': "tools/patch_menu.py's Global Settings icon strip",
    'src/m4/virtual_settings.s': "tools/patch_menu.py's virtual settings",
    'src/sharc/nam_a2.asm': 'NAM A2 Lite, built by build.py',
    'src/sharc/phones_send.asm': "phones_block's second file: the Phones block's kernel, beside phones_block.asm",
    'src/sharc/main_send.asm': "the output writers' wrappers usb_monitor and phones_block share",
}


def test_no_hx_stomp_only_assembly_names():
    assert [p.name for p in (ROOT / 'src').rglob('*_stomp.*')] == []


def test_no_split_feature_modules():
    assert [p.name for p in (ROOT / 'tools/features').glob('_*.py') if p.name != '__init__.py'] == []


def test_every_assembly_file_is_named_after_its_feature():
    names = {features.name(m) for m in features.load()}
    for path in sorted([*(ROOT / 'src/m4').glob('*.s'), *(ROOT / 'src/sharc').glob('*.asm')]):
        rel = path.relative_to(ROOT).as_posix()
        stem = path.stem.removesuffix('_xl')
        assert stem in names or rel in NOT_NAMED_FOR_A_FEATURE, f'{rel}: no tools/features/{stem}.py'
    assert [rel for rel in NOT_NAMED_FOR_A_FEATURE if not (ROOT / rel).is_file()] == []


def test_every_xl_assembly_belongs_to_a_ported_feature():
    mods = {features.name(m): m for m in features.load()}
    for path in sorted((ROOT / 'src/m4').glob('*_xl.s')):
        rel = path.relative_to(ROOT).as_posix()
        if rel in NOT_NAMED_FOR_A_FEATURE:
            continue
        name = path.stem.removesuffix('_xl')
        assert getattr(mods[name], 'XL_PORTED', False), f'{rel}: tools/features/{name}.py is not XL_PORTED'
        assert rel in (ROOT / f'tools/features/{name}.py').read_text(), f'{name}.py never loads {rel}'

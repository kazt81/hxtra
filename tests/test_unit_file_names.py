"""The HX Stomp / HX Stomp XL file naming rule (CONTRIBUTING.md): a feature's HX Stomp assembly is src/m4/<name>.s, its HX Stomp
XL assembly, when it needs its own file, src/m4/<name>_xl.s, and one tools/features/<name>.py carries both paths."""
from pathlib import Path

import features

ROOT = Path(__file__).resolve().parent.parent
PATCH_MENU_XL = {'page_mode'}       # tools/patch_menu.py's own XL-only module, not a feature's


def test_no_hx_stomp_only_assembly_names():
    assert [p.name for p in (ROOT / 'src').rglob('*_stomp.*')] == []


def test_no_split_feature_modules():
    assert [p.name for p in (ROOT / 'tools/features').glob('_*.py') if p.name != '__init__.py'] == []


def test_every_xl_assembly_belongs_to_a_ported_feature():
    mods = {features.name(m): m for m in features.load()}
    for path in sorted((ROOT / 'src/m4').glob('*_xl.s')):
        name = path.stem[:-len('_xl')]
        if name in PATCH_MENU_XL:
            continue
        assert name in mods, f'{path.name}: no tools/features/{name}.py'
        assert getattr(mods[name], 'XL_PORTED', False), f'{path.name}: tools/features/{name}.py is not XL_PORTED'
        assert f'src/m4/{path.name}' in (ROOT / f'tools/features/{name}.py').read_text(), f'{name}.py never loads {path.name}'

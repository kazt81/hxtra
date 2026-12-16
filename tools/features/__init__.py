"""features - the HXtra features tools/patch_menu.py builds in: one module a feature, named by its file.

A feature module may have:
  FLAG       the environment variable that turns it on (HX_BPM=1 python3 build.py ...), a tuple of them (on when any is set), or
             None (the default) for always on; any non-empty value turns it on, and apply(p) reads the value with p.input(FLAG)
  INPUTS     Input()s: the environment variables it reads besides FLAG, or FLAG itself to give its value a kind
  ORDER      its turn among the features (default 100): the order of their Global Settings sections and of their handlers on a shared hook
  CONFLICTS  names of features it cannot be built with
  WEB        True (the default): every web page build has it; 'opt-in': a checkbox on the page, off until ticked; 'dsp': a checkbox in
             the page's DSP features, which share Block 3 with NAM A2 Lite's slots (tools/block3.py FEATURES places its code); False:
             never on the page or in a release, built only from a checkout. Not for a feature with a tuple FLAG, nor WEB_WITH:
             the page has no switch of its own for it, and each page build with one of its switches has it (tools/m4cache.py
             switch refuses either)
  WEB_WITH   with WEB 'dsp': the switch of another DSP box the page builds it with, so it has no box of its own and that box's
             cost counts its Block 3 words too (tools/m4cache.py web_with)
  REPLACES   with MENU a stock category: the stock setting ID its first setting takes the slot of, which leaves the menu (the
             stock setting keeps its value, and the feature keeps it in step); one replacer per stock ID, claimed with
             @hxtra-coordinator first
  BESIDE     with MENU a stock category: a stock setting ID whose page's empty slots its settings take (the page of the setting
             that REPLACES it, when one does), so the settings added after keep their pages
  SETTINGS   Setting()s in its own Global Settings section, after Displays, three to a page; each takes the ID tools/setting_ids.py gives '<feature>.<key>'
             (a virtual ID, which the engine serves from a bit field: see tools/setting_ids.py VIRTUAL)
  EXTRAS     Extra()s, HX Stomp only: a value after the last of a stock setting's, on that setting's knob, which must be in the stock
             category its MENU names; choosing it sets a flag (the line of '<feature>.<key>' in tools/setting_ids.py VIRTUAL, on
             ID 0x8000 | the stock ID) and leaves the stock value as it was, so the stock code reading the setting acts as before
  TITLE      the title of its Global Settings section, on each of its pages (default: its name in words, breathing_line ->
             Breathing Line); 1..63 printable ASCII characters
  ICON       the stock image shown by that title, by name, e.g. 'Icon_Tempo' (default Icon_Displays); a name in
             tools/patch_menu.py ICONS. The icon strip at the top shows it too, at strip size, as a new lit and a new dim picture
  MENU       False when it shows its SETTINGS itself: they keep their IDs, limits and hxtra.inc lines but get no section
             (default True: a section of its own); or a stock
             category's name (patch_menu.STOCK_CATEGORIES, e.g. 'Footswitches'): its settings fill that category's trailing empty
             slots, then pages after its own
  apply(p)   its code and hooks, through tools/patch_menu.py's Patch: p.put() (a write no other feature may overlap), p.expect(),
             p.add() (bytes into the code cave), p.module() (an M4 .s assembled at build time), p.chain_ptr(), p.chain_bl() and
             p.chain_entry() (handlers on a hook other features may share), p.own_entry() and p.own_call() (a function start or
             a call for this feature alone, for a handler no chain can take), p.id('<feature>.<key>'), p.input('<VAR>'),
             p.modules (each module assembled so far, by path: a feature reads one built before it, by ORDER),
             p.entry(n) (Entry n by offset: read(), expect(), expect_md5(), and put(), checked for overlap as p.put() is; Entry 7
             also add_record(), Entry 8 add_item()), p.add_glyph() (a glyph in an empty slot of an Entry 7 font) and p.add_image()
             (a new image, by index); tools/image_store.py reads Entries 7 and 8.
             The web build imports every feature file, so a module imports only what Pyodide has at its top, and runs a
             tool such as sips only inside apply(p).

An M4 .s file gets `.include "hxtra.inc"`, generated at build time: SETTING_<FEATURE>_<KEY> (the ID), ..._MAX and ..._DEFAULT for
every setting, the macro HXTRA_SETTING_GET, a function hxtra_setting_get (r0 ID, r1 max, r2 default -> r0 the value, the
default when it is unset or above max: a unit may hold a value stored by another build), and the macro HXTRA_SETTING_SET, a function
hxtra_setting_set (r0 ID, r1 value) for a feature that stores a setting itself: the stock setter refuses virtual IDs. An extra's flag
gets SETTING_<FEATURE>_<KEY> too, read by hxtra_setting_get (max 1, default 0).
"""
import importlib
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Input:
    var: str                # the environment variable
    default: str = None     # the text used when the variable is unset or empty, checked as a set value is
    choices: tuple = None   # the values it may take
    path: bool = False      # a file, relative to the directory the build started in; it must exist
    mapping: bool = False   # 'key=value,key=value' -> {key: value} (each value a path when path is set); unset is {}


@dataclass(frozen=True)
class Setting:
    key: str
    label: bytes            # b'Section\nName', at most 8 characters before the newline and 9 after it, as the stock labels
    values: tuple           # the value strings, value 0 first; at most 19 bytes each; None for a removed choice, whose stored
                            # number the choices after it keep (a virtual setting only: the engine steps over it)
    default: int = 0        # what a reset sets; an unset ID reads 0
    from_default: bool = False      # the field holds the value less the default, modulo the values: a field a unit never wrote
                                    # (0, as a container another build wrote holds it) reads the default, not value 0

    @property
    def max(self):
        return len(self.values) - 1

    @property
    def removed(self):
        return tuple(i for i, v in enumerate(self.values) if v is None)

    @property
    def choices(self):
        return tuple(v for v in self.values if v is not None)


@dataclass(frozen=True)
class Extra:
    key: str                # its flag's '<feature>.<key>', on virtual ID 0x8000 | stock
    stock: int              # the stock setting ID whose knob gets the value
    after: int              # the stock setting's max: the extra value is after + 1
    value: bytes            # its text, at most 19 bytes


def name(feature):
    return feature.__name__.rsplit('.', 1)[1]


def load():
    """Every feature module, in ORDER then name."""
    here = os.path.dirname(os.path.abspath(__file__))
    mods = [importlib.import_module(f'{__name__}.{f[:-3]}') for f in sorted(os.listdir(here))
            if f.endswith('.py') and not f.startswith('_')]
    return sorted(mods, key=lambda m: (getattr(m, 'ORDER', 100), name(m)))


def flags(feature):
    f = getattr(feature, 'FLAG', None)
    return (f,) if isinstance(f, str) else tuple(f or ())


def inputs(feature):
    """Its Input()s by variable: INPUTS, and each FLAG not among them as plain text."""
    out = {f: Input(f) for f in flags(feature)}
    out.update((i.var, i) for i in getattr(feature, 'INPUTS', ()))
    return out


def value(feature, i, raw, cwd=None):
    """An input's value from its environment variable's text raw."""
    raw = raw or i.default
    if raw is None:
        return {} if i.mapping else None
    pairs = [kv.partition('=') for kv in raw.split(',')] if i.mapping else [('', '=', raw)]
    if any(not eq or not v for _, eq, v in pairs):
        raise SystemExit(f'{name(feature)}: {i.var} takes key=value pairs separated by commas, not {raw!r}')
    out = {}
    for k, _, v in pairs:
        if i.choices is not None and v not in i.choices:
            raise SystemExit(f'{name(feature)}: {i.var} is one of {", ".join(i.choices)}, not {v!r}')
        if i.path:
            v = os.path.join(cwd or os.getcwd(), os.path.expanduser(v))
            if not os.path.isfile(v):
                raise SystemExit(f'{name(feature)}: {i.var}: no file {v}')
        out[k] = v
    return out if i.mapping else out['']


def values(feature, env=os.environ, cwd=None):
    """{variable: value} of its inputs, each checked: a wrong one fails the build before any feature is applied."""
    return {var: value(feature, i, env.get(var), cwd) for var, i in inputs(feature).items()}


def enabled(mods, env=os.environ):
    on = [m for m in mods if not flags(m) or any(env.get(f) for f in flags(m))]
    names = {name(m) for m in on}
    for m in on:
        clash = names & set(getattr(m, 'CONFLICTS', ()))
        if clash:
            raise SystemExit(f'patch-menu: {name(m)} cannot be built with {", ".join(sorted(clash))}')
    return on

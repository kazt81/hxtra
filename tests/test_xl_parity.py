"""The HX Stomp XL's missing features, as the README, docs/features.md and the setup page list them, are the feature modules
an HX Stomp XL build leaves out (no XL_PORTED)."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import features

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text()
GUIDE = "https://wisemandenny.github.io/hxtra/web/features.html"

# A user-facing feature left out of XL builds: its name in the lists and its features page anchor
CARDS = {
    "exp_display": ("EXP Display", "exp-display"),
    "io_meter": ("I/O Meters", "io-meters"),
    "fs_mode_cycle": ("FS Mode Cycle", "fs-mode-cycle"),
    "footswitch_view": ("Footswitch View", "footswitch-view"),
    "midi_block": ("MIDI Block", "midi-block"),
    "phones_block": ("Phones Block", "phones-block"),
    "more_blocks": ("More Blocks", "more-blocks"),
    "dist_xover": ("Distortion Mix", "distortion-mix"),
    "hold_sustain": ("Hold Sustain", "hold-sustain"),
    "di_blend": ("DI Blend", "di-blend"),
}
# Left out of XL builds with no feature list entry of their own: the XL has real switches there, or no page build has them
UNLISTED = {"fs_xl_ids", "editor_extras"}


def missing():
    names = [m.__name__.split(".")[-1] for m in features.load() if not getattr(m, "XL_PORTED", False)]
    assert [n for n in names if n not in CARDS and n not in UNLISTED] == [], \
        "a feature left out of XL builds: add it to CARDS and to the README, docs/features.md and page lists"
    return [CARDS[n] for n in names if n in CARDS]


def listed(line):
    """The names of a line's 'A, B, ... and C.' list."""
    return set(re.split(r", | and ", line.rstrip(".")))


def test_every_card_is_a_feature_module():
    names = {m.__name__.split(".")[-1] for m in features.load()}
    assert set(CARDS) | UNLISTED <= names


def test_readme_install_note_links_every_missing_feature():
    note = next(line for line in README.splitlines() if "the HX Stomp XL build has fewer features" in line)
    assert set(re.findall(r"\]\(" + re.escape(GUIDE) + r"#([\w-]+)\)", note)) == {a for _, a in missing()}
    assert "#-does-hxtra-run-on-the-hx-stomp-xl" in note


def test_readme_marks_exactly_the_missing_features_hx_stomp_only():
    marked = re.findall(r"^- \*\*\[[^\]]+\]\(" + re.escape(GUIDE) + r"#([\w-]+)\)\*\* \(HX Stomp only\)", README, re.M)
    assert set(marked) == {a for _, a in missing()}


def test_readme_faq_and_docs_list_the_missing_features():
    faq = re.search(r"^- \*\*HX Stomp only\*\*: (.+)$", README, re.M).group(1)
    docs = re.search(r"^- \*\*Not on the HX Stomp XL\*\*: (.+)$", (ROOT / "docs/features.md").read_text(), re.M).group(1)
    assert listed(faq) == listed(docs) == {n for n, _ in missing()}


@pytest.mark.skipif(shutil.which("node") is None, reason="node parses the page's translations")
def test_page_xl_notice_names_every_missing_feature_in_every_language():
    page = (ROOT / "web/index.html").read_text()
    assert '<p class="tip" data-i18n="device.xlFewer" hidden></p>' in page
    assert """querySelector('[data-i18n="device.xlFewer"]').hidden =\n      device !== "HX_Stomp_XL";""" in page
    tr = page.split("// EN-BEGIN", 1)[1].split("</script>", 1)[0]
    en, langs = json.loads(subprocess.run(
        ["node", "-e", 'const vm = require("vm"), fs = require("fs"); const c = {}; '
         'vm.runInNewContext(fs.readFileSync(0, "utf8"), c); process.stdout.write(JSON.stringify([c.EN, c.LANGS]));'],
        input=tr, text=True, capture_output=True, check=True).stdout)
    for lang, d in [("en", en), *langs.items()]:
        notice = d["device.xlFewer"]
        assert [n for n, _ in missing() if n not in notice] == [], lang
        assert "#-does-hxtra-run-on-the-hx-stomp-xl" in notice, lang

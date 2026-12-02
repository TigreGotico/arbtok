"""The alif after tanwīn al-fatḥ is silent through the ``ar`` spec alone.

The expected values are the output of the pipeline when an arbtok rescorer
silenced the alif; the fixture is checked against the pipeline without it.
It covers both spelling orders (ًا and اً), alif maqṣūra (ًى and ىً), tāʾ
marbūṭa, hamza with no alif (مَسَاءً), and every tanwīn-fatḥ token in the tests.
"""
import json
from pathlib import Path

import pytest

from arbtok.lattice import word_ipa
from arbtok.plugin import ArbtokG2PPlugin

PARITY = json.loads(
    (Path(__file__).parent / "accusative_alif_parity.json").read_text(encoding="utf-8"))
CASES = [
    (lang, kind, text, ipa)
    for lang, kinds in PARITY.items()
    for kind, rows in kinds.items()
    for text, ipa in rows.items()
]
# orthography2ipa dev backs /a/ no more next to an emphatic after the bare sun-letter
# article rules, and reads a hamza before a sukūn with no vowel (arbtok#439).
DIVERGES_ON_O2I_DEV = {
    "أبطالاً", "إتصالاً", "اتصالاً", "صالحاً", "صالحًا", "طالباً", "مَأْوًى",
}
_PLUGINS = {}


def _plugin(lang):
    if lang not in _PLUGINS:
        _PLUGINS[lang] = ArbtokG2PPlugin(lang=lang, diacritize=False)
    return _PLUGINS[lang]


@pytest.mark.parametrize(
    "lang,kind,text,ipa",
    [
        pytest.param(
            *c, id=f"{c[0]}-{c[1]}-{i}",
            marks=pytest.mark.xfail(
                c[2] in DIVERGES_ON_O2I_DEV and c[0] == "ar",
                reason="o2i dev changes this row; see arbtok#439", strict=False))
        for i, c in enumerate(CASES)
    ])
def test_tanwin_fatha_alif_output_is_unchanged(lang, kind, text, ipa):
    if kind == "transcribe":
        assert _plugin(lang).transcribe(text) == ipa
    else:
        assert word_ipa(text, lang) == ipa


@pytest.mark.parametrize("word,ipa", [
    ("مَرْحَبًا", "ˈmarħaban"),
    ("مَرْحَبَا", "ˈmarħabaː"),
])
def test_alif_is_silent_only_after_tanwin(word, ipa):
    """The alif of ⟨مَرْحَبًا⟩ adds no segment; the bare ⟨مَرْحَبَا⟩ keeps its length."""
    assert word_ipa(word) == ipa

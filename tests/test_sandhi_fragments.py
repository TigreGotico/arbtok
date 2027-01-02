"""The cross-word rules of the orthography2ipa pipeline are IR data, not a hook.

The rules and their sources are in docs/sandhi-fragments.md. The expected strings follow
those rules, not the output of the code under test.
"""
import dataclasses
import json
import re
import sys
from pathlib import Path

import pytest
from orthography2ipa import G2P
from orthography2ipa.export_to_loom import host_hooks
from orthography2ipa.ir.compiler import build_ir

from arbtok.dialects import supported_lects
from arbtok.o2i_plugins import pipeline

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from sandhi_parity import CONSTRUCTED, Hook  # noqa: E402

LECTS = [lect.code for lect in supported_lects()]


def ipa(lect, text):
    return G2P(lect, pipeline=pipeline(lect)).transcribe(text)


# ─── the pipeline carries data, so a loom export has nothing to drop ────────────

def test_the_pipeline_has_no_sandhi_hook():
    p = pipeline("ar")
    assert p.sandhi is None
    assert [f["langs"] for f in p.fragments] == [
        ["afb", "afb-AE", "afb-KW", "afb-QA"], ["apc-LB", "arz-EG"], ["ar", "arb"], LECTS]


def test_a_loom_export_lists_the_expand_and_mark_hooks_only():
    hooks = host_hooks(G2P("ar", pipeline=pipeline("ar")))
    assert [h.split(":")[0] for h in hooks] == ["H1 expand", "H2 mark"]


@pytest.mark.parametrize("code", LECTS)
def test_every_fragment_compiles_for_every_lect(code):
    build_ir(code, fragments=pipeline("ar").fragments)


@pytest.mark.parametrize("code, added", [
    ("ar", 18), ("arb", 18),           # 5 nūn rules, 11 pause rules and the 2 waṣl rules
    ("afb-KW", 4), ("arz-EG", 4),      # waṣl: 1 word rule and 1 pair rule, article: the same
    ("ary-MA", 2),                     # waṣl only
    ("pt-PT", 0),                      # not Arabic
])
def test_each_lect_takes_only_the_rules_of_its_scope(code, added):
    fragments = pipeline("ar").fragments
    before = len(build_ir(code).get("sandhi", ()))
    assert len(build_ir(code, fragments=fragments).get("sandhi", ())) - before == added


# ─── nūn assimilation: Wright I §14(b), p. 15 and p. 7 ──────────────────────────

@pytest.mark.parametrize("text, expected", [
    ("مِنْ رَبِّهِمْ", "ˈmir ˈrabbihim"),
    ("مِنْ لِسَانٍ", "ˈmil liˈsaːn"),
    ("مَنْ يَقُولُ", "ˈmaj jaˈquːl"),
    ("مِنْ وَلَدٍ", "ˈmiw ˈwalad"),
    ("مِنْ بَيْتِكَ", "ˈmim ˈbajtik"),
    ("مَنْ مَعِي", "ˈman ˈmaʕiː"),
    ("مِنْ، رَبِّهِمْ", "ˈmin ˈrabbihim"),
])
def test_the_nun_of_min_and_man_takes_the_shape_of_what_follows(text, expected):
    assert ipa("ar", text) == expected


def test_a_dialect_keeps_the_nun():
    assert ipa("arz-EG", "مِنْ رَبِّهِمْ") == "ˈmin ˈrabbihim"


# ─── the pause: Wright II §§224–226 ───────────────────────────────────────────

@pytest.mark.parametrize("text, expected", [
    ("قَلَمٌ.", "ˈqalam"),
    ("مَدِينَةٌ،", "maˈdiːna"),
    ("كِتَابًا.", "kiˈtaːbaː"),
    ("مُؤْمِن", "ˈmuʔmin"),
    ("قَلَمٌ كِتَابٌ", "ˈqalamun kiˈtaːb"),
    ("هُوَ.", "ˈhuwa"),
    ("هُنَّ.", "ˈhunna"),
    ("أَنْتُنَّ.", "ʔanˈtunna"),
])
def test_a_pause_removes_a_case_ending_and_a_lexical_vowel_stays(text, expected):
    assert ipa("ar", text) == expected


# ─── the article and the waṣl onset ───────────────────────────────────────────

@pytest.mark.parametrize("lect, text, expected", [
    ("ar", "فِي الْبَيْتِ", "fiː lˈbajt"),
    ("afb-KW", "الْقَلَمُ، الْكِتَابُ", "alˈɡalamu altʃiˈtaːbu"),
    ("afb-KW", "ذَهَبَ، الْقَلَمُ", "ˈðahaba alˈɡalamu"),
    ("afb-KW", "عَنْ الْقَلَمِ", "ˈʕan ilˈɡalami"),
    ("afb-KW", "ذَهَبَ الْقَلَمُ", "ˈðahaba lˈɡalamu"),
    ("arz-EG", "فِي الْقَلَمِ", "fiː lˈʔalami"),
    ("apc-LB", "الْقَلَمُ", "ilˈʔalamu"),
    ("apc-LB", "هُنَا الْقَلَمُ", "ˈhuneː lˈʔalamu"),
])
def test_the_article_vowel_follows_the_lect(lect, text, expected):
    assert ipa(lect, text) == expected


@pytest.mark.parametrize("text, expected", [
    ("اِسْتَقْبَلَ", "ʔisˈtaɡbala"),
    ("هُوَ اِسْتَقْبَلَ", "ˈhuwa ʔisˈtaɡbala"),
    ("اُكْتُبْ", "ˈʔuktub"),
    ("هُوَ اُكْتُبْ", "ˈhuwa ˈʔuktub"),
])
def test_a_bare_waṣl_word_keeps_its_glottal_onset_and_its_stress(text, expected):
    assert ipa("afb-KW", text) == expected


# ─── the fragments give what the rules of arbtok.sandhi give ──────────────────

def _segments(text):
    return re.sub("[ˈˌ]", "", text)


@pytest.mark.parametrize("lect", ["ar", "arb", "afb-KW", "arz-EG", "apc-LB", "ary-MA", "ar-SA-x-najd"])
def test_the_fragments_give_the_segments_that_the_hook_gave(lect):
    """The hook put a stress mark back at its old index after it had changed the text in
    front of the mark, so the marks are the one thing that may differ. Two words do too
    (هُنَّ and أَنْتُنَّ at a pause), which the hook failed to match with its closed list."""
    data = pipeline(lect)
    by_hook = G2P(lect, pipeline=dataclasses.replace(data, sandhi=Hook(), fragments=()))
    by_data = G2P(lect, pipeline=data)
    shadda = {"هُنَّ.", "أَنْتُنَّ."}
    rows = [text for text in CONSTRUCTED if text not in shadda]
    assert [_segments(by_data.transcribe(text)) for text in rows] \
        == [_segments(by_hook.transcribe(text)) for text in rows]

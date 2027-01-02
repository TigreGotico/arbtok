"""The loom contact fragment carries the cited loanword tables of the lect."""
import re
import sys
from pathlib import Path

import pytest
from orthography2ipa import resolve
from orthography2ipa.ir.compiler import build_ir
from orthography2ipa.ir.interpreter import Interpreter

from arbtok import supported_lects, translit
from arbtok.donor_lexicon import donor_engine

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import loom_fragment  # noqa: E402


def test_the_egyptian_fragment_carries_the_egyptian_map():
    part = loom_fragment.fragment(resolve("ar-EG"))["contact"][0]
    # Hafez (1996), Watson (2002): Cairene ǧīm is a stop and the interdentals merge.
    assert (part["map"]["dʒ"], part["map"]["θ"], part["map"]["ð"]) == ("ɡ", "t", "d")
    assert part["map"]["ŋ"] == "nɡ"
    assert part["rewrite"] == [{"pattern": "ŋ(?=k)", "template": "n"}]
    assert part["words"]["model"] == "muːdiːl"
    assert part["donor"] == resolve("en-GB")


def test_the_donor_words_are_the_donor_engine_reading_of_each_listed_word():
    part = loom_fragment.fragment(resolve("ar-EG"))["contact"][0]
    # en-GB: the article "a" is weak /ə/, not the letter name /eɪ/.
    assert part["donor_words"]["a"] == "ə"
    engine = donor_engine()
    # The bundled list has the first three words, and only o2i-lexicons has the last three.
    for word in ("your", "live", "garage", "computers", "facebook", "shoes"):
        assert part["donor_words"][word] == engine.transcribe_word(word)
    assert set(part["donor_words"]) == set(engine.pipeline.lexicon)


def test_a_diphthong_maps_as_one_segment():
    # translit.segment_ipa cuts eɪ as one segment; a map of e and ɪ apart reads "array" as areːi.
    part = loom_fragment.fragment(resolve("ar-EG"))["contact"][0]
    assert part["map"]["eɪ"] == "eː"


def test_every_segment_of_the_donor_lexicon_has_a_map_entry():
    part = loom_fragment.fragment(resolve("ar-EG"))["contact"][0]
    segments = {s for ipa in part["donor_words"].values()
                for s in translit.segment_ipa(ipa.replace("ˈ", "").replace("ˌ", ""))}
    assert segments - {"ŋ", "ː"} <= set(part["map"])


def test_ng_is_the_reading_of_a_lect_without_g():
    # MSA has no /ɡ/: arbtok reads the English "singing" with /k/ after both nasals.
    assert translit.transliterate("singing", "ar") == "sinkink"
    part = loom_fragment.fragment(resolve("ar"))["contact"][0]
    assert part["map"]["ŋ"] == "nk"


#: Lects whose compiled reader cannot give arbtok's reading: arbtok reads a donor segment
#: or an established loan with a phone that the compiled spec lacks.
NOT_EXPORTABLE = {
    "abh", "acq", "acx-OM", "acy", "adf-OM", "ar-x-maghrebi", "ar-x-mashriqi", "auz",
    "ayh", "ayn-YE", "ayn-YE-x-highland", "ayn-YE-x-manakha", "pga", "shu-NG", "ssh",
}


@pytest.mark.parametrize("code", [lect.code for lect in supported_lects()])
def test_every_lect_compiles_or_says_why_it_cannot_be_exported(code):
    if code in NOT_EXPORTABLE:
        message = f"lect {code} cannot be exported: "
        with pytest.raises(ValueError, match=message):
            loom_fragment.fragment(code)
    else:
        build_ir(code, fragments=[loom_fragment.fragment(code)])


@pytest.mark.parametrize("tag", ["arz-EG", "apc", "ary", "ar"])
def test_the_compiled_fragment_reads_as_transliterate(tag):
    lect = resolve(tag)
    fragment = loom_fragment.fragment(lect)
    part = fragment["contact"][0]
    donor = Interpreter(build_ir(part["donor"]))
    reader = Interpreter(build_ir(lect, fragments=[fragment]),
                         donors={part["donor"]: (donor, part["donor_words"])})
    # Words the o2i en-GB exceptions and the bundled lexicon read differently, a spread
    # of the lexicon, the established loans, words that only o2i-lexicons has, and words
    # outside the lexicon.
    words = ["a", "an", "are", "live", "prove", "there", "were", "where", "your",
             "singing", "computers", "facebook", "cafes", "shoes",
             # The fragment reads no word with an apostrophe, a hyphen or ⟨í⟩ (issue #516).
             *[w for w in sorted(part["donor_words"])[::400] if re.fullmatch("[a-z]+", w)],
             *part["words"], "blorptastic", "zoomify"]
    differences = {w: (reader.transcribe_word(w, 1).ipa, translit.transliterate(w, lect))
                   for w in words if reader.transcribe_word(w, 1).ipa != translit.transliterate(w, lect)}
    assert differences == {}

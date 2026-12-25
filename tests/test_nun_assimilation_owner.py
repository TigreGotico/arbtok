"""Idghām and iqlāb belong to مِن and مَن, not to a run of three characters.

The character cascade carried its own copy of the rule, guarded on a nūn whose
two preceding characters were a kasra and a mīm. That is the spelling of مِن --
and also the spelling of the middle of اسْمِنَا, of مُؤْمِنُونَ, of any word at
all that happens to run م ِ ن. The word-level rule in :mod:`arbtok.sandhi` asks
whether the WORD is مِن or مَن, which is what the rule is about.
"""
import pytest

from arbtok.tokenizer import Sentence


@pytest.mark.parametrize("text, expected", [
    ("بِاسْمِنَا رَبِّنَا", "ˈbisminaː ˈrabbinaː"),   # not *bismiraː
    ("بِاسْمِنَا يَوْمَ", "ˈbisminaː ˈjawma"),        # not *bismijaː
    ("بِاسْمِنَا لَيْلًا", "ˈbisminaː ˈlajlan"),      # not *bismilaː
    ("بِاسْمِنَا بَعْدَ", "ˈbisminaː ˈbaʕda"),        # not *bismimaː
])
def test_a_word_that_merely_spells_min_keeps_its_nun(text, expected):
    """بِاسْمِنَا is "in our name" and its nūn is word-medial. The character
    guard read the next word's first letter and wrote it over that nūn, so the
    phrase changed shape with whatever followed it."""
    assert Sentence(text, lang="ar").ipa == expected


@pytest.mark.parametrize("text, expected", [
    ("مِنْ رَبِّهِمْ", "ˈmir ˈrabbihim"),   # idghām into r
    ("مِنْ بَيْتِكَ", "ˈmim ˈbajtika"),     # iqlāb before b
    ("مَنْ يَقُولُ", "ˈmaj jaˈquːlu"),      # idghām into j -- مَن, which the character guard never saw
    ("مَنْ لَهُ", "ˈmal ˈlahu"),            # idghām into l
])
def test_the_words_the_rule_is_about_still_assimilate(text, expected):
    assert Sentence(text, lang="ar").ipa == expected


@pytest.mark.parametrize("text, expected", [
    ("بِاسْمِنَا رَبِّنَا", "ˈbisminaː ˈrabbinaː"),
    ("مِنْ بَعْدِ", "ˈmin ˈbaʕdi"),
])
def test_a_dialect_reads_its_nun_as_written(text, expected):
    """Idghām of مِن is Classical recitation sandhi: the dialect gold reads
    *min baʕd*. The word-level rule is gated to the reference register; the
    character guard was not gated at all."""
    assert Sentence(text, lang="ar-EG").ipa == expected


@pytest.mark.parametrize("text, expected", [
    ("مِنْ وَلَدٍ", "ˈmiw ˈwaladin"),   # idghām into w
    ("مَنْ وَلَدَ", "ˈmaw ˈwalada"),    # idghām into w, مَن
])
def test_nun_before_waw_assimilates(text, expected):
    """Wright I §14(b), p. 15: the letters ر ل م و ي «after n with ǵezm»
    assimilate the nūn. مِنْ يَدِ is *mij jadi* (the ي row above), so نْ + و
    becomes *w* in the same way: مِنْ وَلَدٍ is *miw walad*."""
    assert Sentence(text, lang="ar").ipa == expected


def test_nun_before_ba_becomes_m():
    """Wright I p. 7: nūn followed by ب with no vowel between takes the sound
    of m (جنب ǵèmb, عنبر ʿambar). The passage names nūn inside a word; the
    rule here covers مِن and مَن before b by analogy."""
    assert Sentence("مِنْ بَعْدِ", lang="ar").ipa == "ˈmim ˈbaʕdi"

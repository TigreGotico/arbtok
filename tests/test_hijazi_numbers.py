"""The numbers of Hijazi in the words and the sounds of Omar 1975, Saudi Arabic: Urban
Hijazi Dialect, pp. 59, 68 and 69, whose transliteration stands beside each row (9 is ع, H
is ح, š is ش, a dot below marks an emphatic)."""
import pytest

from arbtok.dialect_lexicon import lexicon_file, parse
from arbtok.plugin import ArbtokG2PPlugin
from arbtok.textnorm import TtsNorm, normalize_for_tts

LECT = "ar-SA-x-hejaz"
DIALECT = TtsNorm(cardinal_numbers=True, dialect_numbers=True, oblique_numbers=True)

NUMBERS = [
    (2, "اتنين", "ʔitneːn"),            # itneen
    (3, "تلاتة", "talaːta"),            # talaata
    (11, "إحدعش", "ʔiħdaʕʃ"),           # iHḍa9š
    (12, "إتنعش", "ʔitnaʕʃ"),           # itna9š
    (13, "تلطعش", "talɑtˤɑʕʃ"),         # talaṭa9š
    (14, "اربعطعش", "ʔarbaʕtˤɑʕʃ"),     # arba9ṭa9š
    (15, "خمسطعش", "xamastˤɑʕʃ"),       # xamasṭa9š
    (16, "سطعش", "sɪtˤtˤɑʕʃ"),          # siṭṭa9š
    (17, "سبعطعش", "sabaʕtˤɑʕʃ"),       # saba9ṭa9š
    (18, "تمنطعش", "tamantˤɑʕʃ"),       # tamanṭa9š
    (19, "تسعطعش", "tisaʕtˤɑʕʃ"),       # tisa9ṭa9š
    (20, "عشرين", "ʕiʃriːn"),           # 9išriin
    (30, "تلاتين", "talaːtiːn"),        # talaatiin
    (100, "مية", "mijja"),              # miyya
    (200, "ميتين", "mijjateːn"),        # miyyateen
    (300, "تلتمية", "talatmijja"),      # talatmiyya
    (400, "اربعمية", "ʔarbaʕmijja"),    # arba9miyya
    (500, "خمسمية", "xamsmijja"),       # xamsmiyya
    (800, "تمنمية", "tamanmijja"),      # tamanmiyya
    (900, "تسعمية", "tisʕmijja"),       # tis9miyya
]


@pytest.fixture(scope="module")
def plugin():
    return ArbtokG2PPlugin(lang=LECT)


@pytest.mark.parametrize("value,word,ipa", NUMBERS, ids=[str(v) for v, _, _ in NUMBERS])
def test_a_number_sounds_the_same_alone_and_in_a_sentence(plugin, value, word, ipa):
    sentence = normalize_for_tts(f"عندي {value} ريال", LECT, DIALECT)
    assert sentence == f"عندي {word} ريال"
    assert plugin.transcribe(word).replace("ˈ", "") == ipa
    assert plugin.transcribe(sentence).split()[1].replace("ˈ", "") == ipa


@pytest.mark.parametrize("text,words,ipa", [
    ("113", "مية وتلطعش", "mijja watalɑtˤɑʕʃ"),
    ("33", "تلاتة وتلاتين", "talaːta watalaːtiːn"),
    ("2543", "ألفين وخمسمية وتلاتة وأربعين", "ʔalfeːn waxamsmijja watalaːta waʔarbaʕiːn"),
])
def test_a_number_word_behind_and_keeps_its_sound(plugin, text, words, ipa):
    assert normalize_for_tts(text, LECT, DIALECT) == words
    assert plugin.transcribe(words).replace("ˈ", "") == ipa


ROWS = parse(lexicon_file(LECT).read_text(encoding="utf-8"))
NUMERALS = [word for word in ROWS if "و" + word in ROWS]


def test_every_row_is_a_numeral_or_a_numeral_behind_and():
    assert len(NUMERALS) == 39 and len(ROWS) == 2 * 39


@pytest.mark.parametrize("word", NUMERALS)
def test_a_numeral_keeps_its_sound_in_every_place(plugin, word):
    alone = plugin.transcribe(word).replace("ˈ", "")
    assert plugin.transcribe(f"مية و{word}").replace("ˈ", "") == f"mijja wa{alone}"
    assert plugin.transcribe(f"عندي {word} ريال").split()[1].replace("ˈ", "") == alone


def test_a_feminine_count_has_the_standard_words():
    """Omar gives no count of its own before a feminine noun."""
    assert normalize_for_tts("عندي 3 سيارات", LECT, DIALECT) == "عندي ثلاث سيارات"


def test_najdi_does_not_take_the_hijazi_words():
    assert "ثلاثة" in normalize_for_tts("عندي 3 ريال", "ar-SA-x-najd", DIALECT)

"""The numbers, dates and times that ``normalize`` hands to numtag and chronologia."""
import pytest

from arbtok.textnorm import TtsNorm, normalize_for_tts
from arbtok.util import normalize

ZEROS = " ".join(["صفر"] * 24)


@pytest.mark.parametrize("written,spoken", [
    ("-5", "ناقص خمسة"),
    ("300", "ثلاثمئة"),
    ("2.5", "اثنان فاصلة خمسة"),
    ("1/5", "جزء من خمسة"),
    ("3/4", "ثلاثة أرباع"),
    ("3/1", "ثلاثة"),
    # Thatcher 1911, p. 228: a whole and a fraction are joined by و
    ("3/2", "واحد ونصف"),
    ("5/2", "اثنان ونصف"),
    ("7/4", "واحد وثلاثة أرباع"),
    ("22/7", "ثلاثة وجزء من سبعة"),
    ("24/7", "ثلاثة وثلاثة أسباع"),
    # past the last scale word of numtag: digit by digit, in Arabic
    ("1" + "0" * 24, f"واحد {ZEROS}"),
    ("-1" + "0" * 24, f"ناقص واحد {ZEROS}"),
    ("1" + "0" * 24 + ".5", f"واحد {ZEROS} فاصلة خمسة"),
    ("-1" + "0" * 24 + ".25", f"ناقص واحد {ZEROS} فاصلة اثنان خمسة"),
])
def test_an_arabic_number(written, spoken):
    assert normalize(f"عندي {written} ريال", "ar") == f"عندي {spoken} ريال"


@pytest.mark.parametrize("tag", ["acw", "arz-EG", "apc", "ayl-LY", "mey-MR"])
def test_a_lect_says_a_date_and_a_24_hour_time_in_the_literary_words(tag):
    assert normalize("12/03/2024", tag) == "الثلاثاء، الثاني عشر من مارس ألفين وأربعة وعشرين"
    assert normalize("15h01", tag) == "الساعة الخامسة عشرة ودقيقة"


@pytest.mark.parametrize("tag", ["ayl-LY", "acm-IQ", "mey-MR", "acy", "pga"])
def test_a_lect_with_no_words_of_its_own_takes_the_oblique(tag):
    assert normalize("عندي 20 ريال", tag) == "عندي عشرين ريال"


def test_the_hour_word_is_said_once():
    assert normalize("الساعة 15h01", "ar") == "الساعة الخامسة عشرة ودقيقة"


@pytest.mark.parametrize("tag,spoken", [("arz", "اتنين ونصف"), ("apc", "تنين ونصف"), ("ar-SA-x-hejaz", "اثنان ونصف")])
def test_a_lect_joins_the_whole_and_the_fraction(tag, spoken):
    assert normalize("5/2", tag) == spoken


@pytest.mark.parametrize("tag,written,spoken", [
    ("de", "9" * 40 + ".05", " ".join(["neun"] * 40) + " Komma null fünf"),
    ("de", "9" * 40 + ".9996", " ".join(["neun"] * 40) + " Komma neun neun neun sechs"),
    ("de", "-" + "9" * 40, "minus " + " ".join(["neun"] * 40)),
    # these two have no reading by digits, and the text stays as written
    ("de", "9" * 40 + "/2", "9" * 40 + "/2"),
    ("ja", "9" * 60 + ".5", "9" * 60 + ".5"),
])
def test_a_number_past_the_range_loses_no_digit_and_no_sign(tag, written, spoken):
    assert normalize(written, tag) == spoken


@pytest.mark.parametrize("tag,written,spoken", [
    ("ja", "2.5", "二・五"),
    ("ja", "-2.5", "マイナス二・五"),
    ("zh", "2.5", "二点五"),
    ("zh", "-2.5", "负二点五"),
    ("zh-CN", "2.5", "二点五"),
])
def test_a_decimal_that_numtag_has_no_word_for(tag, written, spoken):
    assert normalize(written, tag) == spoken


@pytest.mark.parametrize("count,spoken", [
    (3, "ثلاث"), (4, "أربع"), (5, "خمس"), (6, "ست"), (7, "سبع"), (8, "ثماني"), (9, "تسع"), (10, "عشر"),
])
@pytest.mark.parametrize("tag", ["apc", "ajp", "apc-SY", "ar-LB", "arz", "acw", "ary", "ar"])
def test_a_feminine_count_has_the_short_form(tag, count, spoken):
    config = TtsNorm(cardinal_numbers=True, dialect_numbers=True)
    assert normalize_for_tts(f"عندي {count} سيارات", tag, config) == f"عندي {spoken} سيارات"

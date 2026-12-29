"""The numbers, dates and times that ``normalize`` hands to numtag and chronologia."""
from decimal import Decimal

import numtag
import pytest

from arbtok.textnorm import TtsNorm, normalize_for_tts, spoken_number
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
    ("cmn", "2.5", "二点五"),
    ("kk", "2.5", "екі бүтін оннан бес"),
    ("kk", "-12.25", "минус он екі бүтін жүзден жиырма бес"),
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


@pytest.mark.parametrize("tag,written,spoken", [
    ("fo", "21", "tjúgoein"),
    ("fo", "2.5", "tvey komma fimm"),
    ("ky", "21", "жыйырма бир"),
    ("ky", "2.5", "эки бүтүн ондон беш"),
    ("qu", "21", "iskay chunka huk-ni-yuq"),
    ("qu", "2.5", "iskay comma phisqa"),
    ("su", "21", "dua puluh hiji"),
    ("su", "-2.5", "mineus dua titik lima"),
    ("zu", "21", "amashumi amabili nanye"),
    ("ee", "-2.5", "eve kple kakɛ atɔ̃ xlẽyimegbee"),
    # the closest language with rules
    ("quy", "21", "iskay chunka huk-ni-yuq"),
    ("tw", "21", "aduonu-biako"),
    ("vro", "21", "kakskümmend üks"),
    ("ltg", "2.5", "divas komats piecas"),
    ("yue-Latn-jyutping", "2.5", "二點五"),
])
def test_a_language_with_no_numtag_lexicon_takes_the_cldr_words(tag, written, spoken):
    assert normalize(written, tag) == spoken


def test_a_bosnian_date():
    assert normalize("12/03/2024", "bs").startswith("utorak")


def test_the_lect_is_resolved_once(monkeypatch):
    spoken_number(5, "apc-LB")
    monkeypatch.setattr(numtag, "capabilities", None)
    assert spoken_number(6, "apc-LB") == "ستة"


@pytest.mark.parametrize("value", [21, Decimal("2.5")])
def test_a_missing_form_is_not_a_missing_language(monkeypatch, value):
    def no_form(*args, **kwargs):
        raise numtag.UnsupportedFormError("de", "case genitive")
    monkeypatch.setattr(numtag, "spell", no_form)
    with pytest.raises(numtag.UnsupportedFormError):
        spoken_number(value, "de")
    assert normalize(str(value), "de") == str(value)


@pytest.mark.parametrize("tag", ["zh-Hant", "zh-TW", "zh-HK", "zh-MO"])
@pytest.mark.parametrize("written,spoken", [
    ("-5", "負五"), ("10000", "一萬"), ("100000000", "一億"), ("-2.5", "負二點五"), ("1/2", "二分之一"),
])
def test_traditional_chinese(tag, written, spoken):
    assert normalize(written, tag) == spoken


@pytest.mark.parametrize("tag", ["zh", "zh-CN", "zh-Hans-HK"])
def test_simplified_chinese(tag):
    assert normalize("-10000", tag) == "负一万"

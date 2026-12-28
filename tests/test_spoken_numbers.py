"""The numbers, dates and times that ``normalize`` hands to numtag and chronologia."""
import pytest

from arbtok.util import normalize

ZEROS = " ".join(["صفر"] * 24)


@pytest.mark.parametrize("written,spoken", [
    ("-5", "ناقص خمسة"),
    ("300", "ثلاثمئة"),
    ("2.5", "اثنان فاصلة خمسة"),
    ("1/5", "جزء من خمسة"),
    ("3/4", "ثلاثة أرباع"),
    ("3/1", "ثلاثة"),
    # past the last scale word of numtag: digit by digit, in Arabic
    ("1" + "0" * 24, f"واحد {ZEROS}"),
])
def test_an_arabic_number(written, spoken):
    assert normalize(f"عندي {written} ريال", "ar") == f"عندي {spoken} ريال"


@pytest.mark.parametrize("tag", ["acw", "arz-EG", "apc", "ayl-LY", "mey-MR"])
def test_a_lect_says_a_date_and_a_24_hour_time_in_the_literary_words(tag):
    assert normalize("12/03/2024", tag) == "الثلاثاء، الثاني عشر من مارس ألفين وأربعة وعشرين"
    assert normalize("15h01", tag) == "الساعة الخامسة عشرة ودقيقة"


@pytest.mark.parametrize("tag", ["ayl-LY", "acm-IQ"])
def test_a_lect_with_no_words_of_its_own_takes_the_oblique(tag):
    assert normalize("عندي 20 ريال", tag) == "عندي عشرين ريال"


def test_the_hour_word_is_said_once():
    assert normalize("الساعة 15h01", "ar") == "الساعة الخامسة عشرة ودقيقة"

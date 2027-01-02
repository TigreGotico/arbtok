"""Text normalization for the two directions speech work needs.

:func:`normalize_asr` prepares a transcript for comparison against another
transcript. What counts as "the same text" is a judgment call that differs by
purpose, so every rule is a boolean that is off unless asked for, and a bundle of
rules in production use has a name (:data:`TRUTH_CHECK`, :data:`CER_STRIP`, ...).
Two error rates are comparable only when the same bundle produced both, which is
why :meth:`AsrNorm.describe` exists: write its string beside the number.

A recognizer writes what it hears in the script it was trained on, so a Latin-
script term comes back spelled in Arabic letters and a number comes back as
words. A lexicon on the config maps such spellings back to the terms they are, and
``spoken_numbers_to_digits`` writes number words as digits: the inverse of what
:func:`normalize_for_tts` does to a number.

:func:`normalize_for_tts` prepares text to be spoken: numbers, dates and units
become words, and the string takes the canonical Unicode form the tokenizer
reads.

This module imports nothing beyond the standard library at import time; numtag
is imported when ``spoken_numbers_to_digits`` first runs.
"""
import dataclasses
import datetime
import functools
import hashlib
import json
import re
import unicodedata
from decimal import Decimal
from pathlib import Path
from typing import Dict, Mapping, Optional, Tuple

__all__ = ["AsrNorm", "TtsNorm", "normalize_asr", "normalize_for_tts",
           "TRUTH_CHECK", "CER_STRIP", "CER_NORM", "CER_MARKS_FIRST", "CER_NORM_MARKS_FIRST", "CER_CANONICAL",
           "INTELLIGIBILITY_GATE", "ARAB_PHONE_REGIONS",
           "IDENTIFIER_WORDS", "ASR_NORM_VERSION", "TTS_NORM_VERSION", "spelled_codes",
           "bundled_asr_lexicon", "bundled_tts_lexicon", "canonical_term_lexicon", "cldr_units"]

_HARAKAT = "\u064B-\u0652"
_EXTENDED_MARKS = "\u0653-\u065F\u0670"
_QURANIC_MARKS = "\u0610-\u061A\u06D6-\u06DC\u06DF-\u06E8\u06EA-\u06ED"
_TATWEEL = "\u0640"
_CONTROLS = re.compile("[\u200B-\u200F\u202A-\u202E\u2060-\u2064\u2066-\u2069\uFEFF\u061C]")

_ALEF = {"آ": "ا", "أ": "ا", "إ": "ا", "ٱ": "ا"}
_TA_MARBUTA = {"ة": "ه"}
_ALEF_MAQSURA = {"ى": "ي"}
_HAMZA_CARRIERS = {"ئ": "ي", "ؤ": "و"}
_DIGITS = {chr(base + i): str(i) for base in (0x0660, 0x06F0) for i in range(10)}

_PUNCTUATION = re.compile(r"[^\w\s]")
_NOT_ARABIC_BLOCK = re.compile("[^\u0600-\u06FF\\s]")
_WORD_FINAL_HAMZA = re.compile(r"ء(?!\S)")
_WHITESPACE = re.compile(r"\s+")
_WORDS_AND_GAPS = re.compile(r"(\s+)")
_DICTATED_DIGITS = re.compile(r"(?<!\S)\d(?:\s+\d){6,}(?!\S)")
# What may stand at the edge of a word without being part of it. A combining mark is
# not a word character to ``re`` and is very much part of the word it sits on.
_NOT_EDGE = r"\w\s\u0300-\u036F\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED"
_EDGE_PUNCTUATION = re.compile(rf"^([^{_NOT_EDGE}]*)(.*?)([^{_NOT_EDGE}]*)$", re.DOTALL)

# Markup a transcriber wrote and no recognizer can produce. Closed lists: a label
# or a wrapper belongs here once it has been seen in a reference, because a rule
# keyed on bracket shape or on script would also delete bracketed speech.
_EVENT_LABELS = ("exhale", "inhale", "laughter", "laugh", "laughs", "mumble",
                 "noise", "sigh", "clear_throat", "clear throat", "cough",
                 "cry", "gasp", "sound effect", "sound", "alert",
                 "notification", "emotion:angry", "?",
                 "موسيقى", "تصفيق", "آه", "بكاء", "ضحك", "آآ", "صوت_تنهد")
_LANGUAGE_DELIMITERS = ("foreign word", "foreign language", "code-switching",
                        "/code-switching", "/foreign", "/english", "foreign",
                        "fr", "en")
_LANGUAGE_NAMES = ("french", "fr", "english", "en", "arabic", "ar", "spanish",
                   "italian")
_SPAN_TAG = r"/?(?:foreign|english|french|arabic|lang)(?:\s+[^<>\]]*)?"
_OPEN, _CLOSE = r"[\[<(]+\s*", r"\s*[\]>)]"
_TIMESTAMP = r"\d{1,2}:\d{2}(?::\d{2})?"


def _alt(words):
    return "|".join(re.escape(w) for w in words)


_EVENT = re.compile(
    _OPEN + r"(?:" + _alt(_EVENT_LABELS) + r"|" + _TIMESTAMP + r"|"
    + _alt(_LANGUAGE_DELIMITERS) + r"|" + _SPAN_TAG + r")" + _CLOSE,
    re.IGNORECASE)
# The label is markup; the words after the colon were spoken and stay.
_LANGUAGE_WRAPPER = re.compile(
    _OPEN + r"(?:" + _alt(_LANGUAGE_NAMES) + r")\s*:\s*([^\]>)]*)" + _CLOSE,
    re.IGNORECASE)


def _as_lexicon(lexicon) -> Tuple[Tuple[str, str], ...]:
    """A mapping, or pairs, as the sorted tuple a frozen config holds."""
    entries = tuple(sorted(lexicon.items() if isinstance(lexicon, Mapping) else lexicon))
    for entry in entries:
        if len(entry) != 2 or not all(isinstance(part, str) for part in entry) or not entry[0].strip():
            raise ValueError(f"a lexicon entry is a non-empty string and the string it stands for, got {entry!r}")
    return entries


def _as_number_forms(forms) -> Tuple[Tuple[int, str], ...]:
    """A mapping from a value to a word, as sorted pairs; a bool is not a value."""
    pairs = forms.items() if isinstance(forms, Mapping) else forms
    out = {}
    for value, word in pairs:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise TypeError(f"a number form is keyed by a non-negative int, not {value!r}")
        if not isinstance(word, str) or not word.strip():
            raise TypeError(f"the form for {value} is {word!r}; it must be a word")
        out[value] = word.strip()
    return tuple(sorted(out.items()))


def _as_text(text, function: str) -> str:
    if not isinstance(text, str):
        raise TypeError(f"{function} takes a str, got {type(text).__name__}: a missing text is the "
                        "caller's to decide about, not to normalize")
    return text


def _describe_lexicon(entries: Tuple[Tuple[str, str], ...]) -> str:
    if not entries:
        return ""
    body = "\n".join(f"{k}\t{v}" for k, v in entries)
    return f"; lexicon {len(entries)} entries sha256:{hashlib.sha256(body.encode('utf-8')).hexdigest()[:16]}"


def _describe_package(name: str) -> str:
    # A description is written beside a result after the work is done; it names what it
    # can and never costs the caller that result.
    from importlib.metadata import PackageNotFoundError, version
    try:
        return f"; {name} {version(name)}"
    except PackageNotFoundError:
        return f"; {name} unknown"


@functools.lru_cache(maxsize=None)
def _describe_phone_plans() -> str:
    # The plans decide which runs are phone numbers, so a description names the table by
    # the libphonenumber release it was built from and by its own bytes.
    raw = _PHONE_PLANS.read_bytes()
    return (f"; phone plans libphonenumber {json.loads(raw)['source']['tag']}"
            f" sha256:{hashlib.sha256(raw).hexdigest()[:12]}")


def _rule_set(*definitions) -> str:
    """A name for a set of rules, computed from the rules: their flags in order, their
    patterns and their tables. It moves when any of them moves and at no other time."""
    parts = [d.pattern if hasattr(d, "pattern") else repr(sorted(d.items())) if isinstance(d, dict) else repr(d)
             for d in definitions]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:12]


@dataclasses.dataclass(frozen=True)
class AsrNorm:
    """Which rules :func:`normalize_asr` applies. Every rule is off by default.

    The rules run in the order the fields are listed, with two exceptions that are
    themselves flags: ``punctuation_before_marks`` moves ``blank_punctuation`` ahead
    of the mark rules, and ``number_forms`` reads digits both before and after
    ``spoken_numbers_to_digits`` and keeps the marks inside a number through
    ``blank_punctuation``. The second half of ``spell_codes``, which reads runs of
    letter names, runs after ``drop_word_final_hamza``. A lexicon, when one is passed,
    is applied after ``split_term_proclitics`` and before ``fix_asr_errors``.
    """
    #: Unicode NFC, so a composed and a decomposed spelling compare equal.
    nfc: bool = False
    #: Drop bracketed non-speech labels, timestamps and language tags; unwrap
    #: ``[french: ...]`` to the speech it carries.
    strip_event_markup: bool = False
    #: Drop zero-width and bidirectional control characters.
    strip_controls: bool = False
    #: Run ``blank_punctuation`` before the mark rules. ``\w`` does not match a
    #: combining mark, so in this order each mark is blanked to a space and a
    #: pointed word breaks into letters. Instruments with numbers on record run
    #: in this order; it is here so those numbers can be reproduced.
    punctuation_before_marks: bool = False
    #: Drop fathatan to sukun, U+064B-U+0652.
    strip_harakat: bool = False
    #: Drop maddah to wavy hamza below and the dagger alif, U+0653-U+065F, U+0670.
    strip_extended_marks: bool = False
    #: Drop honorific and Quranic annotation marks, U+0610-U+061A, U+06D6-U+06ED.
    strip_quranic_marks: bool = False
    #: Drop tatweel, U+0640.
    strip_tatweel: bool = False
    #: A proclitic written onto a Latin-script word is written apart from it, ``وMINI`` as
    #: ``و MINI``, and a lexicon spelling also matches after a proclitic on its first word,
    #: ``وام جي`` as ``و`` and the term of ``ام جي``. The proclitics are و and ف, then ب, ك,
    #: ل, ال or a combination of them (وبال, لل). A recognizer writes the proclitic onto the
    #: Arabic spelling and a written text puts it before the Latin word; both are one word
    #: said. A hyphen between two Latin words is a space: ``Test-Drive`` is ``Test Drive``.
    split_term_proclitics: bool = False
    #: Recognizer output repaired to the Arabic it transcribes, each repair named with its
    #: evidence where it is made. Inside a spoken number, the recognizer's ماية is the
    #: hundred مية (``اربعماية الف`` is 400,000), and the conjunction و that Saudi and
    #: Gulf speech says u-, written by a recognizer as the word او, is written و again
    #: (``ست مية او عشرة الف`` is 610,000). Arabic only; it runs after the lexicon and
    #: before ``spoken_numbers_to_digits``.
    fix_asr_errors: bool = False
    #: One spoken form written several ways is written one way: the dialect closing
    #: "في أمان الله" is one word in some transcripts (``فمانيلا``, ``فمان الله``) and three
    #: in a recognizer's, and the three-word form is what comes out. It reads unpointed
    #: spelling, so it runs after the mark rules, and it runs after ``fix_asr_errors``.
    unify_spoken_variants: bool = False
    #: A word that Saudi speech says or spells two ways is written one way, from the table
    #: :data:`_DIALECT_SPELLINGS`: ``هذي`` as ``هذه``, ``معاك`` as ``معك``, ``ايوا`` as ``ايوه``.
    #: Each pair is one where two recognizers wrote the two forms for the same audio.
    unify_dialect_spellings: bool = False
    #: Numbers written or said several ways are written one way. Written: digits are ASCII,
    #: the thousands separator goes (``400,000`` is ``400000``), the Arabic decimal mark is
    #: ``.``, a date is its day, the month's Gregorian name and its year (``18/9/2026`` and
    #: ``18 أيلول 2026`` are ``18 سبتمبر 2026``, and مي after a day is مايو), a Hijri date, one
    #: written with هـ or with a year from 1300 to 1599, takes the Hijri month's name and هـ is
    #: هجري (``15/9/1447هـ`` is ``15 رمضان 1447 هجري``), a month beside a year in digits or after
    #: شهر takes its Gregorian name (``جون 2026`` is ``يونيو 2026``), a clock time written with
    #: دقيقة takes the colon (``الساعة 8 ودقيقة 15`` is ``الساعة 8:15``), a unit symbol after a
    #: number is the unit's Arabic name, and the kilometre after a number, كم or كيلومتر, is
    #: كيلومتر, as is the كيلو Saudi speech says after a word of distance (المسافة, ممشاها,
    #: الصيانة, الضمان) or before في الساعة; a كيلو of weight stays كيلو. Said, with
    #: ``spoken_numbers_to_digits``: ونص is ونصف, the half;
    #: وحدة is واحدة; اطناش and اتناش are 12; فاصلة between two numbers is the decimal mark;
    #: بالمية and في المية after a number are ``%``; a year said ``عشرين ستة وعشرين`` after
    #: a month, سنة, عام or موديل is ``2026``; a day said as an ordinal before a month is
    #: its number; and a fraction word that follows no number, ``ربع ساعة``, stays a word.
    #: A clock time in digits is written after الساعة, as :func:`normalize_for_tts` says it:
    #: ``14:00`` is ``الساعة 14``, and an hour after الساعة with م, ص, am, pm or a period word
    #: is the hour of the 24-hour clock, ``الساعة 3 العصر`` as ``الساعة 15``.
    #: With ``blank_punctuation``, the marks inside a number, ``.`` ``:`` ``/`` and a ``%``
    #: after it, are kept, since ``5.5`` and ``5 5`` are different things said.
    number_forms: bool = False
    #: Write number words as digits: ``خمسة وأربعون ألف`` becomes ``45000``. Runs after
    #: the lexicon, so a term spelled with a number word is a term first. Arabic-Indic
    #: digits numtag meets come back as ASCII, and the words of a text it changed
    #: come back single-spaced.
    #: In Arabic, a clock time spoken after الساعة is written in the digits
    #: :func:`normalize_for_tts` reads as one: ``الساعة الثامنة والربع`` becomes
    #: ``الساعة 8:15`` and ``الساعة السادسة مساء ودقيقة خمسة واربعين`` the 24-hour
    #: ``الساعة 18:45``.
    #: With ``number_forms``, a cardinal from three to ten with the article before the
    #: thousands word in the singular is a number of its own: three to ten thousand take the
    #: plural, so ``الكفرات الاربعة الف وستمية`` is "the four tyres, 1600", ``4 1600``.
    spoken_numbers_to_digits: bool = False
    #: Digits read one by one that are one number become one run: seven or more single
    #: digits, as a phone number read aloud arrives, ``0 5 5 3 1 7 9 2 4 5``; a number written
    #: in groups as a phone number is, ``055 123 4567``, of seven to fifteen digits; and two to
    #: six single digits after one of :data:`IDENTIFIER_WORDS`, ``رقم الحجز 4 8 2 1 3``, or after
    #: a plate's three letters, which :func:`normalize_for_tts` reads one by one. A plate's
    #: letters said by their names before a number, ``الف باء جيم``, are written as the letters.
    #: Other short runs are left apart, because two small numbers side by side are two numbers.
    join_dictated_digits: bool = False
    #: A code is written as its letter names and its digits: ``X5`` as ``اكس 5``, ``520i``
    #: as ``520 اي``, ``GV70`` as ``جي في 70``. The letter names are those of
    #: :func:`spelled_codes`, unpointed. In a run of letter names an English digit name is
    #: its digit and the digits of the run are one number: ``اكس فايف`` is ``اكس 5`` and
    #: ``جي في سيفن زيرو`` is ``جي في 70``. A recognizer writes a code's names fused, and a
    #: word made only of names, at least one of them a digit name or a letter name that is
    #: no Arabic word, is read as those names: ``اكستري`` is ``اكس 3``. A letter name written
    #: against its digits, ``اتش1``, is the name and the digits: ``اتش 1``.
    spell_codes: bool = False
    #: Alef with madda, with hamza above or below, and alef wasla become bare alef.
    unify_alef: bool = False
    #: Ta marbuta becomes ha.
    unify_ta_marbuta: bool = False
    #: Alef maqsura becomes ya.
    unify_alef_maqsura: bool = False
    #: Ya with hamza becomes ya; waw with hamza becomes waw.
    unify_hamza_carriers: bool = False
    #: The letters Arabic writing borrows for sounds it lacks are written with the Arabic
    #: letter a recognizer writes for them: ڤ as ف, پ as ب, گ as ك, چ as ج, ڨ as ق.
    unify_loan_letters: bool = False
    #: Arabic-Indic and Extended Arabic-Indic digits become ASCII digits.
    fold_digits: bool = False
    #: ``str.lower()``, for Latin-script terms.
    fold_case: bool = False
    #: Blank every character outside U+0600-U+06FF: punctuation, ASCII digits and
    #: Latin-script words go; Arabic-Indic digits stay.
    arabic_block_only: bool = False
    #: Blank every character that is neither a word character nor whitespace.
    blank_punctuation: bool = False
    #: Drop a bare hamza that ends a word.
    drop_word_final_hamza: bool = False
    #: Words written apart or together are written together: a و standing alone joins the
    #: word after it, a ل with its pronoun (لك, لي, لهم ...) joins the word before it, and
    #: عبد with the name after it, ان شا الله, الحمد لله, يا رب and ما في are each one word.
    #: Joined, a final silent alif after و goes (``يعملوا لك`` is ``يعملولك``). A doubled ل
    #: stays: ``قال له`` "he said to him" is not ``قاله`` "he said it".
    join_clitics: bool = False
    #: Runs of whitespace become one space, and the ends are trimmed.
    collapse_whitespace: bool = False
    #: Spellings and the terms they stand for, set with :meth:`with_lexicon`. It lives
    #: here, and nowhere else, so that the config a text was normalized under says
    #: everything that was done to it.
    lexicon: Tuple[Tuple[str, str], ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "lexicon", _as_lexicon(self.lexicon))

    def with_lexicon(self, lexicon: Mapping[str, str]) -> "AsrNorm":
        """This config with ``lexicon``, a mapping from a spelling to its term."""
        return dataclasses.replace(self, lexicon=_as_lexicon(lexicon))

    def describe(self) -> str:
        """A stable string naming the rule set, the rules that are on, and the lexicon.

        A lexicon is named by its entry count and a digest of its sorted entries, so two
        runs that used different term lists do not describe themselves alike. When
        numbers are read or recognizer errors repaired, numtag, whose word tables they
        use, is named with its version, and so is chronologia when clock times are read.
        """
        on = [f.name for f in dataclasses.fields(self) if getattr(self, f.name) is True]
        return (f"arbtok-asr-norm {ASR_NORM_VERSION}: {','.join(on) or 'none'}"
                + _describe_lexicon(self.lexicon)
                + (_describe_package("chronologia") if self.spoken_numbers_to_digits else "")
                + (_describe_package("numtag") if self.spoken_numbers_to_digits or self.fix_asr_errors else ""))


# The conjunction و "and" is said wu, w or u in Saudi and Gulf speech. Margaret K. Omar,
# "Saudi Arabic Basic Course: Urban Hijazi Dialect" (Foreign Service Institute, 1975),
# p. 2: "The /wu/, 'and', may be reduced to /w/ or even /u/ when followed by a word which
# begins with a vowel" (archive.org micro_IA41153006_0711). Hamdi A. Qafisheh, "Basic Gulf
# Arabic" (1970), p. 8: "The particle wa 'and' is reduced to w in normal speech"
# (archive.org micro_IA41153126_0326). A recognizer writes the u- as the separate word او,
# which in Arabic writing is "or", so "ست مية او عشرة الف" is 610,000 as it was said. The
# او spelling is the recognizer's, not the language's, so it is repaired here, on the
# transcript, and not in numtag, which reads written Arabic.
_OR = "او"
_ALEF_TABLE = str.maketrans(_ALEF)
# A recognizer writes the Saudi "hundred" as ماية: "اربعماية الف" is 400,000. Written
# Arabic spells the hundred مئة, مائة or مية; ماية is attested as "water". Wiktionary,
# https://en.wiktionary.org/wiki/مية, Egyptian Arabic مَيَّة "water", a diminutive of
# مَاء, alternative forms مايَّه, مايَّة, مَيَّه; the numeral "hundred" there has no ماية
# form. The same entry gives مَيَّه, and ميه, as "water" too, with no source for it as
# "hundred", though recognisers write the hundred that way as well. So ماية, مايه and
# ميه are repaired to مية only where they stand inside a number.
_MAYA_SPELLINGS = ("ماية", "مايه", "ميه")
_HUNDRED = "مية"


# The Gulf and Saudi closing "في أمان الله" ("in God's keeping") is said as one run, fi-man-illah,
# and a transcriber writes the run as one word: فمان الله, or فمانيلا, which is also the name of
# Manila fused to ف. Only the spellings without a space between ف and مان are taken as the
# closing; "في مانيلا" is "in Manila" and stays. The hamza on أمان is written or left off, في is
# written with ya or alef maqsura, and a leading conjunction و stays on the closing.
_FAREWELL = "في أمان الله"
_FAREWELL_SPELLINGS = re.compile(
    r"(?<!\w)(و?)(?:(?:في|فى)\s+[أإا]?مان\s+الله|ف[أإا]?مان\s+الله|ف[أإا]?مانيلا)(?!\w)")
_SPOKEN_VARIANTS = ((_FAREWELL_SPELLINGS, r"\1" + _FAREWELL),)


def _spoken_variants(text: str) -> str:
    for spellings, canonical in _SPOKEN_VARIANTS:
        text = spellings.sub(canonical, text)
    return text


# A spoken clock time, read back to the digits ``الساعة 7:30`` that :func:`normalize_for_tts`
# speaks. Words are read without marks, since chronologia's ``spoken_time`` writes ربعًا
# with its tanween, and matched against the tables below in one letter form, since a
# recognizer writes الساعه for الساعة. numtag reads the word as written.
_CLOCK_MARKS = str.maketrans({_TATWEEL: None, **{chr(c): None for c in range(0x064B, 0x0653)}})
_CLOCK_FOLD = str.maketrans({**_ALEF, **_TA_MARBUTA, **_ALEF_MAQSURA})
#: الساعة "the hour", alone or after و, ف, ب or ل. ساعة without the article is a duration.
_CLOCK_WORD = re.compile(r"[وف]?(?:بال|لل|ال)ساعه")
_ARABIC_WORD = re.compile("[\u0621-\u064A]+")
#: The second word of the two-word hours الحادية عشرة and الثانية عشرة.
_HOUR_TENS = ("عشر", "عشره")
#: The parts of the hour said as fractions, in the words ``spoken_time`` writes after و
#: (والربع, والثلث, والنصف) and after إلا (إلا ربعاً, إلا ثلثاً). نص is the spoken half
#: a recognizer writes for نصف.
_HOUR_FRACTIONS = {"ربع": 15, "ربعا": 15, "ثلث": 20, "ثلثا": 20, "نص": 30, "نصف": 30}
_EXCEPT = "الا"
#: The minute words ``spoken_time`` writes: دقيقة alone is one minute and the dual two.
_MINUTE_WORDS = {"دقيقه": 1, "دقيقتان": 2, "دقيقتين": 2, "دقائق": None, "دقايق": None}
#: Hour twelve said with ليلا is midnight, 0 on the 24-hour clock; chronologia reads
#: ليلا as the afternoon words and gives 12.
_NIGHT = "ليلا"
#: Words after a bare hour that end the time rather than continue a noun phrase:
#: "الساعة الثامنة تماماً", "الساعة الثامنة يوم الخميس". A day chronologia reads,
#: اليوم or غدا, ends it too. Any other word may make الساعة "the hour" or "the watch":
#: "الساعة الأولى من العلاج", "الساعة الثانية اللي اشتريتها".
_TIME_ENDS = ("تماما", "بالضبط", "يوم")


_NOTHING = AsrNorm()


@functools.lru_cache(maxsize=None)
def _compiled(config: AsrNorm):
    ranges = "".join(r for on, r in ((config.strip_harakat, _HARAKAT),
                                     (config.strip_extended_marks, _EXTENDED_MARKS),
                                     (config.strip_quranic_marks, _QURANIC_MARKS),
                                     (config.strip_tatweel, _TATWEEL)) if on)
    table = {}
    for on, mapping in ((config.unify_alef, _ALEF),
                        (config.unify_ta_marbuta, _TA_MARBUTA),
                        (config.unify_alef_maqsura, _ALEF_MAQSURA),
                        (config.unify_hamza_carriers, _HAMZA_CARRIERS),
                        (config.unify_loan_letters, _LOAN_LETTERS),
                        (config.fold_digits, _DIGITS)):
        if on:
            table.update(mapping)
    return (re.compile(f"[{ranges}]") if ranges else None,
            str.maketrans(table) if table else None)


@functools.lru_cache(maxsize=None)
def _character_rules(config: AsrNorm) -> AsrNorm:
    """The rules a spelling and a word are both read under before they are compared: the
    rules that read one word, not those that join, split or read several."""
    return dataclasses.replace(config, spoken_numbers_to_digits=False, strip_event_markup=False,
                               collapse_whitespace=True, lexicon=(), split_term_proclitics=False,
                               number_forms=False, join_dictated_digits=False, spell_codes=False,
                               join_clitics=False)


@functools.lru_cache(maxsize=64)
def _lexicon_index(config: AsrNorm):
    """Spellings as word tuples, read under the same character rules as the text."""
    rules = _character_rules(config)
    index = {}
    for spelling, term in config.lexicon:
        words = tuple(normalize_asr(spelling, rules).split())
        if words:
            index[words] = term
    return index, max((len(w) for w in index), default=0)


@functools.lru_cache(maxsize=1 << 16)
def _word_form(rules: AsrNorm, word: str) -> str:
    return normalize_asr(word, rules)


def _apply_lexicon(text: str, config: AsrNorm) -> str:
    index, longest = _lexicon_index(config)
    parts = _WORDS_AND_GAPS.split(text)  # words at even positions, the gaps between them at odd
    rules = _character_rules(config)
    edges = [_EDGE_PUNCTUATION.match(w).groups() for w in parts[::2]]
    forms = [_word_form(rules, core) for _, core, _ in edges]

    def match(i, first):
        for n in range(min(longest, len(edges) - i), 0, -1):
            # Punctuation may open the first word and close the last; inside a spelling it
            # separates two things that were not said together.
            inside_clean = all(not edges[j][2] for j in range(i, i + n - 1)) and \
                all(not edges[j][0] for j in range(i + 1, i + n))
            words = (first,) + tuple(forms[i + 1:i + n])
            term = index.get(words) if inside_clean and all(words) else None
            if term is not None:
                return n, term
        return None

    out, i = [], 0
    while i < len(edges):
        found, proclitic = match(i, forms[i]), ""
        if found is None and config.split_term_proclitics and forms[i]:
            for k in range(len(forms[i]) - 2, 0, -1):
                if re.fullmatch(_TERM_PROCLITIC, forms[i][:k]):
                    found = match(i, forms[i][k:])
                    if found is not None:
                        proclitic = forms[i][:k] + " "
                        break
        if found is not None:
            n, term = found
            out.append(edges[i][0] + proclitic + term + edges[i + n - 1][2])
            out.append(parts[2 * (i + n) - 1] if 2 * (i + n) - 1 < len(parts) else "")
            i += n
        else:
            out.append(parts[2 * i])
            out.append(parts[2 * i + 1] if 2 * i + 1 < len(parts) else "")
            i += 1
    return "".join(out)


def _numbers_to_digits(text: str, lang: str) -> str:
    """``text`` with its number words as digits and its words joined by single spaces.
    Text with no number in it is returned as it came, and so is every text of a language
    numtag does not read; text that changes keeps its leading and trailing whitespace.
    Every Arabic variety is read with the literary table, as :func:`_number_value` reads."""
    from numtag import UnsupportedLanguageError, numbers_to_digits
    words = text.split()
    if not words:
        return text
    try:
        read = numbers_to_digits(" ".join(words), "ar" if is_arabic_lang(lang) else lang)
    except UnsupportedLanguageError:
        return text
    if read.split() == words:
        return text
    return text[:len(text) - len(text.lstrip())] + read + text[len(text.rstrip()):]


@functools.lru_cache(maxsize=1 << 16)
def _number_value(words: str):
    """The first number that is no ordinal in ``words``, or None when numtag reads none."""
    from numtag import Kind, tag_numbers
    return next((mention.number for mention in tag_numbers(words, "ar", native_digits=True)
                 if mention.kind is not Kind.ORDINAL and mention.number is not None), None)


#: The construct forms of three to nine that a hundred is built on (thalath-miya …
#: tisi-miya): Qafisheh, Basic Gulf Arabic (1970), p. 59, and Omar, Saudi Arabic Basic
#: Course (1975), p. 69, give 300 to 900 on these and no hundred on واحد, اثنين or the
#: full forms ثلاثة to تسعة; 100 is مية and 200 ميتين. A recogniser's ماية after any
#: other word is water: "اشتريت خمسة ماية".
_HUNDRED_UNITS = frozenset({"ثلاث", "تلات", "اربع", "أربع", "خمس", "ست", "سبع", "ثمان", "ثماني", "تمن", "تسع"})


#: The Arabic number words whose own first letter is و, so a leading و on them is not
#: the conjunction: "one", masculine and feminine.
_WAW_INITIAL_NUMBERS = frozenset({"واحد", "واحدة", "واحده"})


def _maya_as_hundred(text: str) -> str:
    """Write the recognizer's ماية as مية where it is the hundred of a number: fused to
    a unit (اربعماية), after a unit (ست ماية), before the thousands word (ماية الف), or
    after و that follows a number (الف وماية). Anywhere else, "كباية ماية" and
    "شربت ماية", it is water and stays."""
    parts = _WORDS_AND_GAPS.split(text)  # words at even positions, the gaps between them at odd
    words = parts[::2]

    def value(k):
        return _number_value(words[k]) if 0 <= k < len(words) and words[k] else None

    def thousands(k):
        """A hundred joined by و follows the thousands ("الف وميتين"), never a unit:
        "اثنين وميه" is "two, and water"."""
        v = value(k)
        return v is not None and v >= 1000

    for i, word in enumerate(words):
        lead, core, trail = _EDGE_PUNCTUATION.match(word).groups()
        spelling = next((s for s in _MAYA_SPELLINGS if core.endswith(s)), None)
        if spelling is None:
            continue
        head = core[:-len(spelling)]
        after_number = thousands(i - 1) or (i > 0 and words[i - 1] == "و" and thousands(i - 2))
        if head == "":
            inside = (i > 0 and words[i - 1] in _HUNDRED_UNITS) or value(i + 1) == 1000 or \
                (i > 0 and words[i - 1] == "و" and thousands(i - 2))
        elif head == "و":
            inside = after_number
        elif head[:1] == "و" and head[1:] in _HUNDRED_UNITS:
            # "الف وسبعماية": the hundreds of a number after its thousands, fused to و
            inside = after_number
        else:
            # one proclitic ب, ل or ف may lead the fused word: "بخمسميه الف"
            inside = head in _HUNDRED_UNITS or (head[:1] in "بلف" and head[1:] in _HUNDRED_UNITS)
        if inside:
            parts[2 * i] = f"{lead}{head}{_HUNDRED}{trail}"
    return "".join(parts)


def _or_as_and(text: str) -> str:
    """Write the recognizer's او as و where it joins the parts of one spoken number.

    That is one shape only: a hundreds word alone, perhaps after a larger part of the
    same number, then او, then tens or units that the thousands word multiplies with it.
    "ست مية او عشرة الف" and "مليون وست مية او عشرة الف" are one number each. Every
    other او is "or": "الف او خمسمية", "الفين او ثلاثة", "مية او اثنين",
    "تسعمية او عشرة ملايين" and "ثلاثة او اربعة" are two numbers each.

    A word is classed by the value numtag reads in it: 100 to 900 in
    hundreds is a hundreds word, 1 to 99 a unit, ten or teen, 1000 the thousands word,
    and a million or more a larger part of the same number.
    """
    parts = _WORDS_AND_GAPS.split(text)  # words at even positions, the gaps between them at odd
    words = parts[::2]

    def word(k):
        return words[k] if 0 <= k < len(words) else ""

    def value(k):
        return _number_value(word(k)) if word(k) else None

    def waw(k):
        """Whether the word at k is a number word with the conjunction written onto it.
        واحد and واحدة are the number words that begin with و themselves."""
        w = word(k)
        return w[:1] == "و" and w not in _WAW_INITIAL_NUMBERS and _number_value(w[1:]) is not None

    def hundreds(v):
        return v is not None and 100 <= v <= 900 and v % 100 == 0

    def counts(v):
        return v is not None and 1 <= v <= 99 and v == int(v)

    def joins(i):
        unit = value(i - 2)
        if value(i - 1) == 100 and counts(unit) and unit <= 9 and \
                _number_value(f"{word(i - 2)} {word(i - 1)}") == unit * 100:
            start = i - 2
        elif hundreds(value(i - 1)):
            start = i - 1
        else:
            return False
        k = start - 1
        if not waw(start) and word(k) == "و":
            k -= 1
        earlier = value(k)
        if earlier is not None and earlier < 1_000_000:
            return False
        if not counts(value(i + 1)) or waw(i + 1):
            return False
        for k in range(i + 2, len(words)):
            if value(k) == 1000:
                return True
            if word(k) != "و" and not counts(value(k)):
                return False
        return False

    for i in range(1, len(words) - 1):
        if words[i].translate(_ALEF_TABLE) == _OR and joins(i):
            parts[2 * i] = parts[2 * i + 1] = ""
            parts[2 * i + 2] = "و" + parts[2 * i + 2]
    return "".join(parts)


def _folded(word: str) -> str:
    return word.translate(_CLOCK_FOLD)


@functools.lru_cache(maxsize=1 << 12)
def _hour_value(words: str):
    """The hour ``words`` name, read as an ordinal or a cardinal: الثامنة and ثمانية are 8."""
    from numtag import tag_numbers
    return next((mention.number for mention in tag_numbers(words, "ar", native_digits=True)
                 if mention.number is not None), None)


#: The night as Saudi speech says it after an hour, which chronologia does not read:
#: بالليل covers 8 in the evening to 4 in the morning, as ``colloquial_clock`` says it.
_NIGHT_WORDS = ("بالليل", "الليل", "بليل")
#: The morning as Saudi speech says it after an hour: الصبح, which chronologia does not read.
_MORNING_WORDS = ("الصبح", "بالصبح", "الصباح", "بالصباح")
#: The evening as Saudi speech says it after an hour: المغرب, at 6 and 7, as ``colloquial_clock``
#: says it; chronologia does not read it.
_EVENING_WORDS = ("المغرب", "بالمغرب")
#: The afternoon as ``spoken_time`` says it after an hour, two words: 13:00 to 17:59.
_AFTERNOON = "بعد الظهر"


def _night_hour(hour: int):
    return hour + 12 if 8 <= hour <= 11 else 0 if hour == 12 else hour if 1 <= hour <= 4 else None


@functools.lru_cache(maxsize=1 << 12)
def _period_hour(hour: int, word: str, evening: bool = False):
    """The hour of the day chronologia reads in ``الساعة <hour> <word>``, or None
    when it leaves ``word`` unread. With ``evening``, which ``number_forms`` asks for,
    المغرب places hours 5 to 7 in the evening."""
    if _folded(word) in _NIGHT_WORDS:
        return _night_hour(hour)
    if _folded(word) in _MORNING_WORDS:
        return hour if 1 <= hour <= 11 else None
    if _folded(word) in _EVENING_WORDS:
        return hour + 12 if evening and 5 <= hour <= 7 else None
    if word == _AFTERNOON:
        return hour + 12 if 1 <= hour <= 11 else 12 if hour == 12 else None
    from chronologia import extract_timespan
    read = extract_timespan(f"الساعة {hour} {word}", "ar", datetime.datetime(2000, 1, 1))
    start = read and read.span.start_datetime
    return start.hour if start and not read.remainder.strip() else None


@functools.lru_cache(maxsize=1 << 12)
def _is_day(word: str) -> bool:
    """Whether chronologia reads ``word`` alone as a day: اليوم, غدا, الخميس."""
    from chronologia import extract_timespan
    read = extract_timespan(word, "ar", datetime.datetime(2000, 1, 1))
    return read is not None and read.span.start_datetime is not None and not read.remainder.strip()


def _ends_time(keys, end) -> bool:
    """Whether a bare hour at ``keys[end - 1]`` ends the phrase: the text or the clean
    run of words ends there, or the next word ends a time."""
    return end == len(keys) or _folded(keys[end]) in _TIME_ENDS or \
        (bool(_ARABIC_WORD.fullmatch(keys[end])) and _is_day(keys[end]))


def _is_day_period(word: str, evening: bool = False) -> bool:
    """Whether ``word`` places an hour of the 12-hour clock in the day: مساء, صباحا, ظهرا,
    ليلا and the other words chronologia reads that way, and with ``evening`` المغرب.
    A word it reads as a day, اليوم or غدا, moves no hour and is not one."""
    return bool(_ARABIC_WORD.fullmatch(word)) and (_folded(word) in _NIGHT_WORDS + _MORNING_WORDS or
        (evening and _folded(word) in _EVENING_WORDS) or
        _period_hour(1, word) not in (None, 1) or _period_hour(12, word) not in (None, 12))


def _period_at(keys, end, evening):
    """The period word at ``keys[end]`` and how many words it spans: بعد الظهر is two,
    every other period word one; (None, 0) when none is said there."""
    if keys[end:end + 2] == ["بعد", "الظهر"]:
        return _AFTERNOON, 2
    if end < len(keys) and _is_day_period(keys[end], evening):
        return keys[end], 1
    return None, 0


def _minute_number(keys, j):
    """The minutes a run of number words from ``keys[j]`` says, with the conjunction
    written onto its first word or not, and the index after the run; None when the run
    says no whole number of minutes. A run is words numtag reads as one
    number, each word changing what it reads, and the longest one wins: وإحدى عشرة is 11
    though إحدى alone is no number, and in خمسة كيلو the number is خمسة."""
    words = []
    for k in range(j, min(j + 4, len(keys))):
        if not _ARABIC_WORD.fullmatch(keys[k]):
            break
        words.append(keys[k])
    if words and words[0][:1] == "و" and words[0] not in _WAW_INITIAL_NUMBERS:
        words[0] = words[0][1:]
    for n in range(len(words), 0, -1):
        run = words[:n]
        read = _number_value(" ".join(run))
        if read is None or read != int(read) or not 1 <= read <= 59:
            continue
        if all(_number_value(" ".join(run[:k] + run[k + 1:])) != read for k in range(n)):
            return int(read), j + n
    return None


@functools.lru_cache(maxsize=1 << 12)
def _one_number(words: str):
    """The whole number numtag writes ``words`` as, when it writes them as one."""
    from numtag import numbers_to_digits
    read = numbers_to_digits(words, "ar")
    return int(read) if read.isascii() and read.isdigit() else None


def _indefinite_minute(word: str) -> str:
    """``word`` without its article when it is a minute word: الدقيقة is the definite form
    of دقيقة."""
    bare = word[2:]
    return bare if word.startswith("ال") and bare in _MINUTE_WORDS else word


def _minutes_before(keys, j):
    """The minutes said after إلا, from ``keys[j]``: ربع, ثلث, دقيقة, دقيقتين, or a number
    with or without a minute word after it; fewer than thirty, as a time before the hour
    is told. Returns (minutes, True, index after them) or None."""
    if j >= len(keys):
        return None
    word = _folded(keys[j])
    if word in _HOUR_FRACTIONS:
        minutes, end = _HOUR_FRACTIONS[word], j + 1
    elif _MINUTE_WORDS.get(word):
        minutes, end = _MINUTE_WORDS[word], j + 1
    else:
        said = _minute_number(keys, j)
        if said is None:
            return None
        minutes, end = said
        if end < len(keys) and _folded(keys[end]) in _MINUTE_WORDS:
            end += 1
    return (minutes, True, end) if minutes < 30 else None


def _read_minutes(keys, j, cardinal_hour):
    """The minutes said after the hour at ``keys[j]``: ``و`` and a number, دقيقة and a
    number, a fraction after و, or after إلا a fraction or a number of minutes, which
    count back from the hour. Returns (minutes, counted back, index after them) or None."""
    if j >= len(keys):
        return None
    if _folded(keys[j]) == _EXCEPT:
        return _minutes_before(keys, j + 1)
    word, k = _folded(keys[j]), j
    if word == "و" and j + 1 < len(keys):
        word, k = _folded(keys[j + 1]), j + 1
    elif word[:1] == "و":
        word = word[1:]
    elif _indefinite_minute(word) not in _MINUTE_WORDS:
        return None
    definite = _indefinite_minute(word) != word
    word = _indefinite_minute(word)
    bare = word[2:] if word.startswith("ال") else word
    if bare in _HOUR_FRACTIONS:
        return _HOUR_FRACTIONS[bare], False, k + 1
    if word in _MINUTE_WORDS:
        said = _minute_number(keys, k + 1)
        if said:
            return said[0], False, said[1]
        if definite and _MINUTE_WORDS[word] == 1:
            return None
        return (_MINUTE_WORDS[word], False, k + 1) if _MINUTE_WORDS[word] else None
    said = _minute_number(keys, j if k == j else k)
    if said is None:
        return None
    minutes, end = said
    if cardinal_hour is not None and _one_number(" ".join(keys[cardinal_hour:end])) is not None:
        # ثمانية وخمسين is fifty-eight: numtag writes the hour and the "minutes" as one number
        return None
    if end < len(keys) and _folded(keys[end]) in _MINUTE_WORDS:
        end += 1
    return minutes, False, end


#: The words a clock phrase can span from الساعة: hour, period, minutes and their words.
_CLOCK_WINDOW = 16
#: Spellings a recognizer writes for the period words with their tanween heard as a letter:
#: مساءً heard as مساءن or مساءنا, صباحاً as صباحن or صباحنا.
_PERIOD_SPELLINGS = {"مساءن": "مساء", "مساءنا": "مساء", "مساءا": "مساء", "صباحن": "صباحا", "صباحنا": "صباحا"}


def _period_spelling(word: str) -> str:
    return _PERIOD_SPELLINGS.get(_folded(word), word)


def _read_clock(keys, i, tolerant=False):
    """The digits of the clock time spoken from ``keys[i]``, which is الساعة, the index
    after it, and the words inside it that are not part of the time; None when no clock
    time is said there.

    With ``tolerant``, a period word may carry its tanween as a letter, and one word may
    stand between the hour and دقيقة, as in ``السابعة مساء انه دقيقة خمسة عشر`` where a
    recognizer heard و as انه. That word is not dropped: it is handed back to be written
    after the time, so it still counts as a word said."""
    j = i + 1
    if j >= len(keys) or not _ARABIC_WORD.fullmatch(keys[j]):
        return None
    # الحادية عشرة is one hour in two words; in الساعة عشرة or عشرة عشرة the first word or the
    # second is a repeat that changes nothing, and stays a word of its own
    words = 2 if j + 1 < len(keys) and _folded(keys[j + 1]) in _HOUR_TENS \
        and _every_word_counts(keys[j:j + 2], _hour_value(" ".join(keys[j:j + 2]))) else 1
    hour = _hour_value(" ".join(keys[j:j + words]))
    if hour is None or hour != int(hour) or not 0 <= hour <= 23:
        return None
    hour = int(hour)
    if tolerant:
        keys = [_period_spelling(k) for k in keys]
    # الواحدة with its article is the hour as Arabic tells it, though it reads as 1 alone too
    cardinal = not keys[j].startswith("ال") and _number_value(" ".join(keys[j:j + words])) == hour
    end = j + words
    minutes = None
    residue = ""
    period, width = _period_at(keys, end, tolerant)
    end += width
    said = _read_minutes(keys, end, j if cardinal else None)
    filler = tolerant and end + 1 < len(keys) and _ARABIC_WORD.fullmatch(keys[end]) \
        and _number_value(keys[end]) is None \
        and _indefinite_minute(_folded(keys[end + 1]).lstrip("و")) in _MINUTE_WORDS
    if not said and filler:
        said = _read_minutes(keys, end + 1, j if cardinal else None)
        if said:
            residue = keys[end]
    if said:
        minutes, back, end = said
        if period is None:
            period, width = _period_at(keys, end, tolerant)
            end += width
    if period is not None and _period_at(keys, end, tolerant)[0]:
        # a period word said twice is not read as one time, so the second still counts
        return None
    if period is None and minutes is None:
        return (f"{hour}", end, "") if not cardinal and _ends_time(keys, end) else None
    if period is not None and not 1 <= hour <= 12:
        return None
    minutes = minutes or 0
    if said and back:
        # "الثانية عشرة إلا ربعاً مساءً" is 23:45: the period word places the time said, an
        # hour before the one named. Counting back from one stays on the 12-hour clock:
        # "الواحدة إلا ربعاً" is 12:45.
        hour, minutes = hour - 1, 60 - minutes
        if hour == 0:
            hour = 12
        elif hour < 0:
            hour = 23
    if period is not None and hour == 12 and _folded(period) == _NIGHT:
        hour = 0
    elif period is not None:
        hour = _period_hour(hour, period, tolerant)
        if hour is None:
            return None
    return f"{hour}:{minutes:02d}", end, residue


def _clock_times(text: str, tolerant: bool = False) -> str:
    """Write a spoken clock time after الساعة in the digits :func:`normalize_for_tts`
    reads as one: ``الساعة الثامنة والربع`` is ``الساعة 8:15``, and with a period word,
    ``الساعة السادسة مساء ودقيقة خمسة واربعين``, the 24-hour ``الساعة 18:45``.

    numtag reads the hour, as an ordinal or a cardinal, and the minutes, as cardinals or
    the quarter, third and half of the hour; chronologia reads the period words. An ordinal is a digit here only as the hour after الساعة: "الطابق الثامن"
    stays as written. A cardinal hour with nothing after it, "الساعة ثمانية", is left to
    the number pass, since "الساعة" is also "the watch" and "ثمانية الاف" its price.
    """
    parts = _WORDS_AND_GAPS.split(text)  # words at even positions, the gaps between them at odd
    edges = [_EDGE_PUNCTUATION.match(w).groups() for w in parts[::2]]
    keys = [core.translate(_CLOCK_MARKS) for _, core, _ in edges]
    i = 0
    while i < len(keys):
        if not _CLOCK_WORD.fullmatch(_folded(keys[i])):
            i += 1
            continue
        # punctuation inside the phrase separates things that were not said together
        k = i + 1
        while k < len(keys) and not edges[k - 1][2] and not edges[k][0]:
            k += 1
        # a clock phrase is a dozen words at most: read it from a window, not the whole run
        read = _read_clock(keys[i:min(k, i + _CLOCK_WINDOW)], 0, tolerant)
        if read is None:
            i += 1
            continue
        time, end, residue = read
        end += i
        parts[2 * i] = f"{edges[i][0]}{edges[i][1]} {time}{' ' + residue if residue else ''}{edges[end - 1][2]}"
        for p in range(2 * i + 1, 2 * end - 1):
            parts[p] = ""
        i = end
    return "".join(parts)


# The rules below make two transcripts of the same speech compare equal: a written text and
# a recognizer's reading of it, or two recognizers' readings of one recording. Every
# equivalence among them was found where two recognizers wrote the same audio two ways, or
# where a written reference and a recognizer's reading of a correct rendering of it differ.


def _fold_key(word: str) -> str:
    """``word`` unpointed, with one alef, ha for ta marbuta and ya for alef maqsura: the
    form the tables below are written in."""
    return word.translate(_CLOCK_MARKS).translate(_CLOCK_FOLD)


def _map_words(text: str, read) -> str:
    """``text`` with each word that ``read`` gives a new form for in that form; punctuation
    at a word's edges stays."""
    parts = _WORDS_AND_GAPS.split(text)  # words at even positions, the gaps between them at odd
    for i in range(0, len(parts), 2):
        if parts[i]:
            lead, core, trail = _EDGE_PUNCTUATION.match(parts[i]).groups()
            new = read(core) if core else None
            if new is not None:
                parts[i] = f"{lead}{new}{trail}"
    return "".join(parts)


#: A proclitic chain: و or ف, then ب, ك, ل, ال or a combination of them.
_TERM_PROCLITIC = "(?:[وف]?(?:[بك]?ال|لل|[بكل])|[وف])"
_LATIN_PROCLITIC = re.compile(rf"(?<![^\s\W])({_TERM_PROCLITIC})(?=[A-Za-z])")
#: A hyphen between two Latin words, ``Test-Drive`` or ``M-Sport``: the words are said as two.
_LATIN_HYPHEN = re.compile(r"(?<=[A-Za-z])-(?=[A-Za-z])")


def _split_latin_proclitics(text: str) -> str:
    return _LATIN_HYPHEN.sub(" ", _LATIN_PROCLITIC.sub(r"\1 ", text))


#: Words Saudi speech says or spells two ways, each written the way of its right-hand side.
#: A "spelling" pair sounds alike, and one recognizer writes one form where another writes the
#: other. A "pronunciation" pair is two sayings of one word with one meaning: two Arabic
#: recognizers reading the same audio write it each way at least ten times, so the readback
#: cannot tell the two apart, and the form written away is no other word. Not here, for that
#: reason: رح, written away to راح, which is also "went"; طب, also "medicine"; فيه, also "in
#: it"; اتفضل and اتشرف, whose alif is also the first person; تانية and انو, which the two
#: recognizers wrote one way round fewer than ten times.
_DIALECT_SPELLINGS = {
    "هذي": "هذه",      # pronunciation: haadhi and haadhihi, "this"
    "معاك": "معك",     # pronunciation: maʿaak and maʿak, "with you"
    "كده": "كذا",      # pronunciation: kida and kidha, "like this"
    "ايوا": "ايوه",    # spelling: aywa, the final a written alif or ha
    "لسا": "لسه",      # spelling: lissa, "still"
    "بكرا": "بكره",    # spelling: bukra, "tomorrow"
    "حابب": "حاب",     # spelling: Habb, the doubled consonant written twice or once
}


def _dialect_spelling(word: str):
    key = _fold_key(word)
    if key in _DIALECT_SPELLINGS:
        return _DIALECT_SPELLINGS[key]
    if key[:1] in "وف" and key[1:] in _DIALECT_SPELLINGS:
        return key[0] + _DIALECT_SPELLINGS[key[1:]]
    return None


#: Spellings of number words that numtag does not read, written in one it does.
#: ونص is the spoken half numtag reads as ونصف; اطناش and اتناش are twelve said with t,
#: as numtag's اثناش is; ثلثمية is three hundred written without the long a; تالاف and
#: تلاف are the thousands said with t; التامنة and التالتة are the ordinals said with t.
#: Recognizers write each of them for Saudi agents' speech.
_NUMBER_SPELLINGS = {"ونص": "ونصف", "اطناش": "اثناش", "اتناش": "اثناش", "ثلثميه": "ثلاثميه",
                     "ثلثمية": "ثلاثمية", "تالاف": "الاف", "تلاف": "الاف", "التامن": "الثامن",
                     "التامنه": "الثامنه", "التالت": "الثالث", "التالته": "الثالثه"}
#: Of those, the ones a proclitic may be written onto: واتناش, لاطناش.
_NUMBER_SPELLINGS_PROCLITIC = ("اطناش", "اتناش", "ثلثميه", "ثلثمية")
#: وحدة, the one said waHda, is واحدة where it counts: after الساعة or مرة. Anywhere else it
#: is also "unit" or, in وحده, "alone".
_ONE_SAID = "وحده"
_ONE_COUNTS = ("الساعه", "مره", "ومره", "بالساعه")
#: The formal eleven and twelve, two words, and the one word numtag reads for each.
_FORMAL_TEENS = {("احد", "عشر"): "احداش", ("احدي", "عشره"): "احداش", ("اثنا", "عشر"): "اثناش",
                 ("اثني", "عشر"): "اثناش", ("اثنتا", "عشره"): "اثناش", ("اثنتي", "عشره"): "اثناش"}


def _number_spelling(word: str):
    key = _fold_key(word)
    if key in _NUMBER_SPELLINGS:
        return _NUMBER_SPELLINGS[key]
    if key[:1] in "ولب" and key[1:] in _NUMBER_SPELLINGS_PROCLITIC:
        return key[0] + _NUMBER_SPELLINGS[key[1:]]
    return None


#: Words after which a number is a reference to be read out, not a quantity.
#: :func:`normalize_for_tts` reads it digit by digit when ``identifier_words`` holds them,
#: and ``join_dictated_digits`` joins the digits read out after one.
IDENTIFIER_WORDS = ("كود", "الكود", "رمز", "الرمز",
                    "رقم", "الرقم", "رقمك", "رقمه", "رقمي",
                    "جوال", "جوالك", "جوالي", "هاتف", "موبايل", "تلفون",
                    "فرع", "الفرع", "شاسيه", "الطلب", "الحجز",
                    # Saudi Arabia's unified numbers, the 920 numbers a business gives.
                    "الموحد", "الرقم الموحد",
                    "code", "number", "no", "phone", "mobile", "branch", "ref", "pin", "otp")
#: An identifier word at the end of a text, after a proclitic and before at most one other word.
#: The word between may be a definite noun, ``رقم الحجز``, ``رمز التحقق``, and not a particle:
#: in ``الحجز في 45 دقيقة`` the number is a quantity. Punctuation may follow either word.
_IDENTIFIER_BEFORE = re.compile(rf"(?:^|[\s\W])(?:{_TERM_PROCLITIC})?(?:" + "|".join(map(re.escape, IDENTIFIER_WORDS))
                                + r")[^\w\s]*(?:\s+ال[^\s\d]+)?\s*$", re.IGNORECASE)
#: A number written in groups, as a phone number is: ``055 123 4567``, ``+966 55 123 4567``. It is
#: one number when it has three groups or more, or starts with ``+`` or ``0``: two numbers side
#: by side, ``64008 45``, are two.
_DIGIT_GROUPS = re.compile(r"(?<![\d.,:/٫٬+\-])(?<!\d )(?<!\d-)(\+?\d{1,5})((?:(?:\s*-\s*|\s+)\d{1,4})+)"
                           r"(?![\w%٪]|[.,:/٫٬]\d)")
#: The digits of a phone number, from ITU-T E.164: at least seven, at most fifteen.
_PHONE_LENGTHS = range(7, 16)
#: Two to six single digits standing one by one.
_SHORT_DICTATED = re.compile(r"(?<![\w.,:/٫٬+\-])(?<!\d\s)\d(?:\s+\d){1,5}(?!\s+\d)(?![\w%٪]|[.,:/٫٬]\d)")
#: A licence plate: three single Arabic letters, not after a fourth, then three or four digits.
_PLATE_DIGITS = re.compile(r"(?<!\S)(?<!\s[\u0621-\u064A] )(?<!^[\u0621-\u064A] )"
                           r"((?:[\u0621-\u064A] ){3})(\d(?: \d){2,3})"
                           r"(?![\w%٪]|[.,:/٫٬]\d)")


def _phone_groups(m: re.Match) -> str:
    digits = re.sub(r"\D", "", m.group(0))
    one = m.group(1)[:1] in "+0" or len(re.findall(r"\d+", m.group(2))) >= 2
    return digits if one and len(digits) in _PHONE_LENGTHS else m.group(0)


def _joined_digits(text: str) -> str:
    """Digits read one by one that are one number, joined: seven or more single digits; a
    number written in groups whose digits are as many as a phone number's; two to six single
    digits after one of :data:`IDENTIFIER_WORDS`; the digits of a plate. :func:`normalize_for_tts`
    reads each of these digit by digit."""
    text = _DICTATED_DIGITS.sub(lambda m: _WHITESPACE.sub("", m.group(0)), text)
    text = _DIGIT_GROUPS.sub(_phone_groups, text)
    text = _SHORT_DICTATED.sub(lambda m: _WHITESPACE.sub("", m.group(0))
                               if _IDENTIFIER_BEFORE.search(m.string, 0, m.start()) else m.group(0), text)
    return _PLATE_DIGITS.sub(lambda m: m.group(1) + m.group(2).replace(" ", ""), text)


@functools.lru_cache(maxsize=None)
def _plate_letter_names():
    """Each letter name of :data:`_LETTER_NAMES` as a recognizer writes it, unpointed and with
    or without its final hamza, as word tuples, mapped to its letter."""
    names = {}
    for letter, name in _LETTER_NAMES.items():
        words = tuple(_fold_key(name).split())
        names.setdefault(words, letter)
        names.setdefault(words[:-1] + (words[-1].rstrip("ء"),), letter)
    return names


def _plate_letters(text: str) -> str:
    """A plate's letters said by their names, ``الف باء جيم`` before a number, as the letters
    ``ا ب ج``: :func:`normalize_for_tts` reads a plate's letters by their names."""
    names = _plate_letter_names()
    parts = _WORDS_AND_GAPS.split(text)
    keys = [_fold_key(w) for w in parts[::2]]

    def name_at(i):
        for n in (2, 1):
            if i + n <= len(keys) and tuple(keys[i:i + n]) in names:
                return n, names[tuple(keys[i:i + n])]
        return None

    i = 0
    while i < len(keys):
        read, j = [], i
        while len(read) < 3 and j < len(keys) and name_at(j):
            n, letter = name_at(j)
            read.append((j, n, letter))
            j += n
        after = keys[j] if j < len(keys) else ""
        if len(read) == 3 and after and (after.isdigit() or _number_value(after) is not None):
            for start, n, letter in read:
                parts[2 * start] = letter
                for p in range(2 * start + 1, 2 * (start + n) - 1):
                    parts[p] = ""
            i = j
        else:
            i += 1
    return "".join(parts)


def _number_words(text: str) -> str:
    """The number spellings, وحدة where it counts, and the formal eleven and twelve as one word."""
    text = _map_words(text, _number_spelling)
    parts = _WORDS_AND_GAPS.split(text)
    keys = [_fold_key(w) for w in parts[::2]]
    for i in range(len(keys)):
        if keys[i] == _ONE_SAID and i > 0 and keys[i - 1] in _ONE_COUNTS:
            parts[2 * i] = "واحده"
        if i + 1 < len(keys):
            lead = "و" if keys[i][:1] == "و" and (keys[i][1:], keys[i + 1]) in _FORMAL_TEENS else ""
            pair = (keys[i][len(lead):], keys[i + 1])
            if pair in _FORMAL_TEENS:
                parts[2 * i], parts[2 * i + 1], parts[2 * i + 2] = lead + _FORMAL_TEENS[pair], "", ""
                keys[i + 1] = ""
    return "".join(parts)


_GROUPED_DIGITS = re.compile(r"(?<![0-9٠-٩.,٬٫])([0-9]{1,3}(?:[,٬][0-9]{3})+|[٠-٩]{1,3}(?:[,٬][٠-٩]{3})+)"
                             r"(?![0-9٠-٩]|[,٬][0-9٠-٩])")
_ARABIC_DECIMAL = re.compile(r"(?<=[0-9٠-٩])٫(?=[0-9٠-٩])")
#: The fraction words, which numtag reads alone as 0.25, 0.33... and 0.5.
_FRACTIONS = ("ربع", "ثلث", "نص", "نصف", "وربع", "وثلث", "ونصف", "الربع", "الثلث", "النص", "النصف",
              "والربع", "والثلث", "والنص", "والنصف")
#: Private-use characters hold a fraction word numtag must not read.
_HELD_FRACTION = 0xE100
#: The months, in the spellings written Arabic and Gulf speech use: the Gregorian names, the
#: Levantine ones, and the English names Gulf speech says. Written folded.
_MONTHS = {"يناير": 1, "فبراير": 2, "مارس": 3, "ابريل": 4, "مايو": 5, "يونيو": 6, "يونيه": 6,
           "يوليو": 7, "يوليه": 7, "اغسطس": 8, "سبتمبر": 9, "اكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12,
           "كانون الثاني": 1, "شباط": 2, "اذار": 3, "نيسان": 4, "ايار": 5, "حزيران": 6, "تموز": 7,
           "اب": 8, "ايلول": 9, "تشرين الاول": 10, "تشرين الثاني": 11, "كانون الاول": 12,
           "مارتش": 3, "جون": 6, "جولاي": 7, "اوقست": 8, "اوغست": 8, "مي": 5}
_MONTH = "|".join(sorted(map(re.escape, _MONTHS), key=len, reverse=True))
#: The name a month is written with: the Gregorian name of written Arabic.
_MONTH_NAMES = ("يناير", "فبراير", "مارس", "ابريل", "مايو", "يونيو", "يوليو", "اغسطس", "سبتمبر", "اكتوبر",
                "نوفمبر", "ديسمبر")
#: Words after which عشرين and a number past twenty is a year said the Saudi way: a month,
#: سنة, عام, موديل, or في, "in".
_YEAR_WORD = re.compile(rf"(?:[وفبل]?(?:ال)?(?:سنه|عام|موديل|موديله|موديلها|موديلات)|في|{_MONTH})")
_TWENTY = ("عشرين", "عشرون")
#: A date in digits, day first or year first, with the era written after it: هـ or ه for the
#: Hijri calendar, م for the Gregorian.
_DIGIT_DATE = re.compile(r"(?<![0-9/.\-])([0-9]{1,2})([/.\-])([0-9]{1,2})\2([0-9]{4}|[0-9]{2})(?![0-9]|[/.\-][0-9])"
                         r"(?: ?(هـ?|م)(?![\u0621-\u064A]))?")
_ISO_DATE = re.compile(r"(?<![0-9/.\-])([0-9]{4})([/\-])([0-9]{1,2})\2([0-9]{1,2})(?![0-9]|[/.\-][0-9])"
                       r"(?: ?(هـ?|م)(?![\u0621-\u064A]))?")
#: A month name with no day before it, which is a month where a year in digits follows it or
#: شهر comes before it: ``نهاية جون 2026``, ``شهر جون``.
_LONE_MONTH = re.compile(rf"(?<![^\s\W])([وفبل]?)({_MONTH})(?![^\s\W])")
_MONTH_BESIDE_YEAR = re.compile(r"\s+[0-9]{4}(?![0-9])")
_NAMED_DATE = re.compile(rf"(?<![0-9/.])([0-9]{{1,2}}) (?:من )?({_MONTH})(?: ([0-9]{{4}}))?(?![^\s\W])")
#: فاصلة, the decimal mark said, between a number and its decimals: one number, or digits said
#: one by one, as decimals are read.
_DECIMAL_WORD = re.compile(r"(?<![0-9.])([0-9]+) فاصل[ةهت]? ([0-9](?: [0-9])+|[0-9]+)(?![0-9.])")
#: Zeros that end a decimal say nothing: 1500.50 is 1500.5, as فاصلة خمسين and فاصلة خمسة both say.
_DECIMAL_ZEROS = re.compile(r"(?<![0-9.])([0-9]+)\.([0-9]*?)0+(?![0-9.])")
_PERCENT_WORDS = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(?:[%٪]|(?:بال|في ال)(?:مي[ةه]|مئ[ةه]|مائ[ةه]))(?![^\s\W])")
#: A time in digits with what places it in the day after it: م or pm, ص or am, or a period word.
_DIGIT_TIME_PERIOD = re.compile(r"(?<![0-9:])([0-9]{1,2}):([0-9]{2}) ?(pm|PM|am|AM|م|ص|[\u0621-\u064A]+)(?![^\s\W])")
#: The same after الساعة with the hour alone: ``الساعة 10 ص``, ``الساعة 3 العصر``, ``الساعة 12 pm``.
_HOUR_PERIOD = re.compile(r"(الساع[ةه]) ([0-9]{1,2})(?![0-9:.,٫]) ?(pm|PM|am|AM|م|ص|[\u0621-\u064A]+)(?![^\s\W])")
#: A clock time in digits with no الساعة before it, ``14:00``, or an hour with am or pm after
#: it, ``12 pm``: :func:`normalize_for_tts` says الساعة before each, so it is written there.
_BARE_CLOCK = re.compile(r"(?<![0-9:.,٫/])(?<!الساع[ةه] )(?=([0-9]{1,2})(?::([0-9]{2})(?![0-9:]|[.,٫][0-9])"
                         r"| ?(?:pm|PM|am|AM)(?![A-Za-z])))")
_PADDED_HOUR = re.compile(r"(?<![0-9:])0([0-9]):(?=[0-9]{2}(?![0-9]))")
#: A day and month in digits with no year, ``30/6``: read as a date when the day cannot be the
#: top of a fraction's month, from 13, or a date word comes before it. ``1/2`` alone is a half.
_DAY_MONTH = re.compile(r"(?<![0-9/.\-])([0-9]{1,2})/([0-9]{1,2})(?![0-9]|[/.\-][0-9])")
_DATE_WORDS = ("يوم", "تاريخ", "بتاريخ", "التاريخ", "ينتهي", "تنتهي")
_ON_THE_HOUR = re.compile(r"(?<![0-9:])([0-9]{1,2}):00(?![0-9:])")
_PERCENT_BEFORE = re.compile(r"(?<![0-9.])[%٪]([0-9]+(?:\.[0-9]+)?)")
#: The same with one word between the hour and دقيقة, which the clock reading did not place:
#: the time is still written as one, ``الساعة 3:45``, and the word follows it, so that a time
#: half read is compared as a time and not as digits against words.
_CLOCK_MINUTE_LOOSE = re.compile(r"(الساع[ةه]) ([0-9]{1,2}) ([\u0621-\u064A]+) و?دقيق[ةه] ([0-9]{1,2})(?![0-9])")
_CLOCK_MINUTE_WORD = re.compile(r"(الساع[ةه]) ([0-9]{1,2})(?: و?دقيق[ةه] ([0-9]{1,2})| و([0-9]{1,2}) دقيق[ةه])(?![0-9])")
_UNIT_AFTER_NUMBER = r"(?<=[0-9])( ?)({})(?![A-Za-z])"
#: The kilometre after a number, the symbol's name كيلومتر or the abbreviation كم, and the كيلو
#: Saudi speech says for it; كيلو is also the kilogram, and is the kilometre only after a word
#: of distance or before في الساعة.
_KILOMETRE_SAID = re.compile(r"(?<![A-Za-z0-9.,])([0-9]+(?:\.[0-9]+)?) ?(كيلو ?متر(?:ات)?|كم|كيلو)(?![\u0621-\u064A])")
#: The words before a number that make its كيلو a distance, folded: a distance, a car's
#: mileage, a service interval, a warranty, a speed.
_DISTANCE_WORDS = frozenset({"مسافه", "المسافه", "ممشي", "الممشي", "ممشاها", "ممشاه", "ماشيه", "ماشي", "مشت", "مشي",
                             "يبعد", "تبعد", "بعيد", "صيانه", "الصيانه", "ضمان", "الضمان", "سرعه", "السرعه"})
_PER_HOUR = re.compile(r"\s+(?:في\s+ال|بال)ساع[ةه](?![\u0621-\u064A])")


def _held(word: str) -> str:
    return chr(_HELD_FRACTION + _FRACTIONS.index(word))


def _hold_fractions(text: str) -> str:
    """Each fraction word that follows no number held from numtag: ``ربع ساعة`` is a
    quarter of an hour, and numtag would write it 0.25."""
    parts = _WORDS_AND_GAPS.split(text)
    words = parts[::2]
    for i, word in enumerate(words):
        key = _fold_key(word)
        if key not in _FRACTIONS:
            continue
        before = words[i - 1] if i > 0 else ""
        if before and (before[-1:].isdigit() or _number_value(before) is not None):
            continue
        parts[2 * i] = _held(key)
    return "".join(parts)


_PERCENT_SAID = re.compile(r"(?<![^\s\W])(?:بال|في ال)(?:مي[ةه]|مئ[ةه]|مائ[ةه])(?![^\s\W])")
#: A hundred said before بالمية or في المية: ``مية بالمية`` is 100%.
_HUNDRED_PERCENT = re.compile(r"(?<![^\s\W])(?:مي[ةه]|مئ[ةه]|مائ[ةه]|ماي[ةه])(\s+)"
                              r"(?=(?:بال|في ال)(?:مي[ةه]|مئ[ةه]|مائ[ةه])(?![^\s\W]))")


def _percent_words(text: str) -> str:
    """بالمية or في المية after a number word as ``٪``, before numtag reads its مية as a
    hundred: ``خمسة وعشرين في المية`` is 25%. After any other word it is "in the water".
    A hundred before it, ``مية بالمية``, is 100%, unless the hundred is a part of a larger
    number said before it, as in ``خمس مية بالمية``."""
    def hundred(m):
        before = text[:m.start()].split()
        last = before[-1] if before else ""
        part = last and (last[-1:].isdigit() or last in _HUNDRED_UNITS or _number_value(last) is not None)
        return m.group(0) if part else "100" + m.group(1)

    text = _HUNDRED_PERCENT.sub(hundred, text)

    def said(m):
        before = text[:m.start()].split()
        last = before[-1] if before else ""
        return "٪" if last and (last[-1:].isdigit() or _number_value(last) is not None) else m.group(0)
    return _PERCENT_SAID.sub(said, text)


#: The article, after at most one proclitic, on a word.
_DEFINITE = re.compile("[وفب]?ال(.+)")
#: The thousands word in the singular, folded.
_THOUSAND = "الف"


def _definite_count(word: str) -> bool:
    """Whether ``word`` is a cardinal from three to ten with the article: الاربعة, والخمسة."""
    m = _DEFINITE.fullmatch(_fold_key(word))
    value = _number_value(m.group(1)) if m else None
    return value is not None and value == int(value) and 3 <= value <= 10


def _numbers_read_apart(text: str, lang: str) -> str:
    """numtag's digits for ``text``, read in pieces where a definite cardinal from three to
    ten stands before the singular thousands word: three to ten thousand take the plural, so
    in ``الاربعة الف وستمية``, "the four, 1600", the two are two numbers."""
    parts = _WORDS_AND_GAPS.split(text)  # words at even positions, the gaps between them at odd
    words = parts[::2]
    pieces, start, offset = [], 0, 0
    for i in range(len(words) - 1):
        offset += len(parts[2 * i])
        if _definite_count(words[i]) and _fold_key(words[i + 1]) == _THOUSAND:
            pieces.append(text[start:offset])
            start = offset
        offset += len(parts[2 * i + 1])
    pieces.append(text[start:])
    return "".join(_numbers_to_digits(piece, lang) for piece in pieces)


def _release_fractions(text: str) -> str:
    return "".join(_FRACTIONS[ord(c) - _HELD_FRACTION] if _HELD_FRACTION <= ord(c) < _HELD_FRACTION + len(_FRACTIONS)
                   else c for c in text)


def _year_value(words):
    """The year 20xx said as عشرين and the number past two thousand, from 20 to 99, read
    from ``words``; with the count of words it took, or None."""
    for n in (3, 2, 1):
        if len(words) < n:
            continue
        value = _number_value(" ".join(words[:n]))
        if value is not None and value == int(value) and 20 <= value <= 99 \
                and all(_number_value(" ".join(words[:n][:k] + words[:n][k + 1:])) != value for k in range(n)):
            return int(value), n
    return None


def _spoken_years(text: str) -> str:
    """``موديل عشرين ستة وعشرين`` as ``موديل 2026``: the year said the way Saudi speech says
    a year from 2020, after a month, سنة, عام or موديل."""
    parts = _WORDS_AND_GAPS.split(text)
    words = [_fold_key(w) for w in parts[::2]]
    i = 1
    while i < len(words) - 1:
        if words[i] in _TWENTY and (_YEAR_WORD.fullmatch(words[i - 1])
                                    or (i > 1 and _YEAR_WORD.fullmatch(f"{words[i - 2]} {words[i - 1]}"))):
            read = _year_value(words[i + 1:i + 4])
            if read:
                value, n = read
                parts[2 * i] = f"20{value}"
                for p in range(2 * i + 1, 2 * (i + n) + 1):
                    parts[p] = ""
                i += n
        i += 1
    return "".join(parts)


def _ordinal_days(text: str) -> str:
    """A day said as an ordinal before a month, ``الثامن عشر من سبتمبر``, as its number,
    ``18 سبتمبر``. Read before the cardinals, which take the عشر of an ordinal teen alone."""
    parts = _WORDS_AND_GAPS.split(text)
    words = [_fold_key(w) for w in parts[::2]]
    i = 0
    while i < len(words):
        read = _ordinal_day(words, i) if words[i].startswith("ال") else None
        if read is None:
            i += 1
            continue
        value, end = read
        parts[2 * i] = str(value)
        for p in range(2 * i + 1, 2 * end - 1):
            parts[p] = ""
        i = end
    return "".join(parts)


def _every_word_counts(span, value) -> bool:
    """Whether each word of ``span`` changes the number it reads: in السابعة السابعة the second
    word is a repeat, not part of the number."""
    return len(span) == 1 or all(_hour_value(" ".join(span[:k] + span[k + 1:])) != value for k in range(len(span)))


def _ordinal_day(words, i):
    """The day of the month the ordinal from ``words[i]`` names when a month follows it, and
    the index after the ordinal; None otherwise. The first word must be no cardinal: الاثنين,
    which numtag reads as two, is Monday."""
    for n in (3, 2, 1):
        end = i + n
        month_at = end + 1 if end < len(words) and words[end] == "من" else end
        if month_at >= len(words) or not (words[month_at] in _MONTHS or
                                          " ".join(words[month_at:month_at + 2]) in _MONTHS):
            continue
        span = words[i:end]
        if not all(_ARABIC_WORD.fullmatch(w) and _hour_value(w) is not None for w in span) \
                or _number_value(span[0]) is not None:
            continue
        value = _hour_value(" ".join(span))
        if value is not None and value == int(value) and 1 <= value <= 31 and _every_word_counts(span, value):
            return int(value), end
    return None


def _month_number(name: str) -> int:
    return _MONTHS[_fold_key(name)]


def _named_date(m: re.Match) -> str:
    day, name, year = m.groups()
    month_number = _month_number(name)
    if not 1 <= int(day) <= 31:
        return m.group(0)
    return f"{int(day)} {_MONTH_NAMES[month_number - 1]}" + (f" {year}" if year else "")


def _date_words(m: re.Match, day: str, separator: str, month: str, year: str, era) -> str:
    """A date in digits as its day, its month's name and its year, as :func:`normalize_for_tts`
    says it: a date with هـ, or with a year from 1300 to 1599 and no era, takes the Hijri
    month's name, and the era is said, هـ as هجري and م as ميلادي. A date written with dots,
    a Hijri year and no era is a version number and stays as written."""
    day, month, year = int(day), int(month), int(year) if len(year) == 4 else 2000 + int(year)
    hijri = era in ("ه", "هـ") or (era is None and year in _HIJRI_YEARS)
    if not (1 <= day <= (30 if hijri else 31) and 1 <= month <= 12) or (hijri and year not in _HIJRI_YEARS) \
            or (hijri and era is None and separator == "."):
        return m.group(0)
    names = _HIJRI_MONTH_NAMES if hijri else _MONTH_NAMES
    said = {"ه": " هجري", "هـ": " هجري", "م": " ميلادي"}.get(era, "")
    return f"{day} {names[month - 1]} {year}{said}"


def _digit_date(m: re.Match) -> str:
    day, separator, month, year, era = m.groups()
    return _date_words(m, day, separator, month, year, era)


def _iso_date(m: re.Match) -> str:
    year, separator, month, day, era = m.groups()
    return _date_words(m, day, separator, month, year, era)


@functools.lru_cache(maxsize=None)
def _unit_names():
    names = {symbol: name.translate(_CLOCK_MARKS) for symbol, name in cldr_units("ar").items()
             if re.fullmatch("[A-Za-z]+", symbol)}
    names.update({u.upper(): names[u] for u in _CAPITALISED_UNITS if u in names})
    pattern = re.compile(_UNIT_AFTER_NUMBER.format("|".join(sorted(map(re.escape, names), key=len, reverse=True))))
    return pattern, names


def _written_numbers(text: str) -> str:
    """The rules of ``number_forms`` that read digits: before numtag and after it."""
    text = _GROUPED_DIGITS.sub(lambda m: re.sub("[,٬]", "", m.group(1)), text)
    text = _ARABIC_DECIMAL.sub(".", text)
    text = _ISO_DATE.sub(_iso_date, _DIGIT_DATE.sub(_digit_date, text.translate(_EASTERN_DIGITS)))
    folded = text.translate(_CLOCK_FOLD)  # one letter for one letter, so spans carry over
    out, last = [], 0
    for m in _NAMED_DATE.finditer(folded):
        out.append(text[last:m.start()] + _named_date(m))
        last = m.end()
    text = "".join(out) + text[last:]
    folded, out, last = text.translate(_CLOCK_FOLD), [], 0
    for m in _LONE_MONTH.finditer(folded):
        if _MONTH_BESIDE_YEAR.match(folded, m.end()) or folded[:m.start()].rstrip().endswith("شهر"):
            out.append(text[last:m.start(2)] + _MONTH_NAMES[_MONTHS[m.group(2)] - 1])
            last = m.end()
    text = "".join(out) + text[last:]
    text = _DECIMAL_WORD.sub(lambda m: f"{m.group(1)}.{m.group(2).replace(' ', '')}", text)
    text = _DECIMAL_ZEROS.sub(lambda m: f"{m.group(1)}.{m.group(2)}" if m.group(2) else m.group(1), text)
    text = _PERCENT_WORDS.sub(r"\1%", _PERCENT_BEFORE.sub(r"\1%", text))
    text = _CLOCK_MINUTE_WORD.sub(lambda m: f"{m.group(1)} {int(m.group(2))}:{int(m.group(3) or m.group(4)):02d}"
                                  if int(m.group(2)) <= 24 and int(m.group(3) or m.group(4)) <= 59 else m.group(0), text)
    text = _CLOCK_MINUTE_LOOSE.sub(lambda m: f"{m.group(1)} {int(m.group(2))}:{int(m.group(4)):02d} {m.group(3)}"
                                   if int(m.group(2)) <= 24 and int(m.group(4)) <= 59 else m.group(0), text)
    text = _HOUR_PERIOD.sub(_hour_period, _BARE_CLOCK.sub(_bare_clock, text))
    text = _DAY_MONTH.sub(_day_month, _PADDED_HOUR.sub(r"\1:", text))
    text = _ON_THE_HOUR.sub(r"\1", _DIGIT_TIME_PERIOD.sub(_digit_time_period, text))
    pattern, names = _unit_names()
    return _kilometres(pattern.sub(lambda m: " " + names[m.group(2)], text))


def _distance_before(text: str) -> bool:
    """Whether one of the last four Arabic words of ``text`` is a word of distance, with or
    without a proclitic; punctuation after it, ``المسافة؟``, does not hide it."""
    for word in _ARABIC_WORD.findall(text)[-4:]:
        key = _fold_key(word)
        if key in _DISTANCE_WORDS or (key[:1] in "وفبل" and key[1:] in _DISTANCE_WORDS):
            return True
    return False


def _kilometres(text: str) -> str:
    """The kilometre after a number as كيلومتر: كم and كيلومتر always, كيلو where the text says
    a distance. A weight in كيلو stays كيلو, so ``وزنها 5 كيلو`` and ``5 كيلومتر`` differ."""
    def unit(m):
        if m.group(2) == "كيلو" and not (_distance_before(text[:m.start()]) or _PER_HOUR.match(text, m.end())):
            return m.group(0)
        return f"{m.group(1)} كيلومتر"
    return _KILOMETRE_SAID.sub(unit, text)


def _day_month(m: re.Match) -> str:
    day, month = int(m.group(1)), int(m.group(2))
    before = m.string[:m.start()].split()
    dated = bool(before) and _fold_key(before[-1]) in _DATE_WORDS
    if not (1 <= day <= 31 and 1 <= month <= 12 and (day >= 13 or dated)):
        return m.group(0)
    return f"{day} {_MONTH_NAMES[month - 1]}"


def _rank_ordinals(text: str) -> str:
    """An ordinal after a rank noun as its number: ``الفئة الخامسة`` is ``الفئة 5``, as
    ``normalize_for_tts`` says ``الفئة 5``. The nouns are those of ``data/rank_ordinals.tsv``."""
    nouns = {_fold_key(n) for n in _RANK_NOUNS}
    parts = _WORDS_AND_GAPS.split(text)
    words = [_fold_key(w) for w in parts[::2]]
    for i in range(len(words) - 1):
        noun = words[i]
        bare = noun[2:] if noun.startswith("ال") else noun[3:] if noun[:3] in ("وال", "بال", "فال") else noun
        if bare not in nouns:
            continue
        for n in (3, 2, 1):
            span = words[i + 1:i + 1 + n]
            if len(span) < n or not all(_ARABIC_WORD.fullmatch(w) and _hour_value(w) is not None for w in span) \
                    or _number_value(span[0]) is not None:
                continue
            value = _hour_value(" ".join(span))
            if value is not None and value == int(value) and 1 <= value <= 99 and _every_word_counts(span, value):
                parts[2 * (i + 1)] = str(int(value))
                for p in range(2 * (i + 1) + 1, 2 * (i + n) + 1):
                    parts[p] = ""
                break
    return "".join(parts)


def _placed_hour(hour: int, word: str):
    """The hour of the 24-hour clock that ``hour`` of the 12-hour clock is with ``word``
    after it, م or pm, ص or am, or a period word; None when ``word`` places no hour."""
    if not 1 <= hour <= 12:
        return None
    if word in ("pm", "PM", "م"):
        return hour % 12 + 12
    if word in ("am", "AM", "ص"):
        return hour % 12
    if _is_day_period(word, True):
        return 0 if hour == 12 and _folded(word) == _NIGHT else _period_hour(hour, word, True)
    return None


def _digit_time_period(m: re.Match) -> str:
    """``9:30 م`` and ``4:30 العصر`` on the 24-hour clock, as the clock reading writes a time
    said with its period: ``21:30``, ``16:30``. A time on the hour is then the hour alone,
    since ``الساعة سبعة`` says 7:00."""
    hour = _placed_hour(int(m.group(1)), m.group(3))
    return m.group(0) if hour is None else f"{hour}:{m.group(2)}"


def _hour_period(m: re.Match) -> str:
    """``الساعة 3 العصر`` as ``الساعة 15``, as the clock reading writes ``الساعة ثلاثة العصر``."""
    hour = _placed_hour(int(m.group(2)), m.group(3))
    return m.group(0) if hour is None else f"{m.group(1)} {hour}"


def _bare_clock(m: re.Match) -> str:
    """الساعة before a clock time that has none, when its hour and minutes are a time of day."""
    hour, minute = int(m.group(1)), m.group(2)
    return "الساعة " if hour <= 23 and (minute is None or int(minute) <= 59) else ""


@functools.lru_cache(maxsize=None)
def _code_names():
    """Each Latin capital's name and each digit's English name, unpointed: from
    :func:`spelled_codes`, with the long-vowel spellings a recognizer writes for the digit
    names (فايف beside فيف, سيفن beside سفن, وان beside ون)."""
    names = {c: _fold_key(n) for c, n in spelled_codes("ar").items()}
    letters = {c: n for c, n in names.items() if c.isalpha()}
    # J and G share a spelling in the table; a recognizer writes J جاي where it hears it.
    # E and I are both اي in a recognizer's writing, and B and P both بي: those stay one.
    letters["J"] = "جاي"
    digits = {n: c for c, n in names.items() if c.isdigit()}
    digits.update({"وان": "1", "تري": "3", "فايف": "5", "سيكس": "6", "سيفن": "7", "ناين": "9", "ايت": "8"})
    digits.update(_ENGLISH_TENS)
    return letters, digits


#: Digit names that are also Arabic words: فور "at once", تو "just", ثري "rich", تري "you
#: see", سفن "ships". After a letter name that is a particle, في "in", بي "with me", او "or",
#: ان "that", كي "so that" or the article ال, alone, they are those words: بي فور is "me at
#: once" and او تو "or just", so V, B, O, N, K and L with these digits are not read as codes.
_WORD_DIGIT_NAMES = ("فور", "تو", "ثري", "تري", "سفن")
_PREPOSITION_LETTERS = ("في", "بي", "او", "ان", "كي", "ال")
#: The English tens a code's digits are said with, ``كيو فيفتي`` for Q50.
_ENGLISH_TENS = {"تونتي": "20", "ثيرتي": "30", "ثرتي": "30", "فورتي": "40", "فيفتي": "50", "سكستي": "60",
                 "سيكستي": "60", "سفنتي": "70", "سيفنتي": "70", "ايتي": "80", "ناينتي": "90"}


#: Letter names that are also Arabic words: في "in", اي "which", ام "mother", ان "that",
#: بي "with me", جي "came", دي, تي, سي, اس, ار, اف, او "or", ال, كي "so that", يو,
#: ايه "what". The others, اكس, دبليو, زد, كيو, اتش, واي, are names only.
_NAME_ONLY_LETTERS = ("اتش", "اكس", "دبليو", "زد", "كيو", "واي")
#: A word of Arabic letters and the digits after it, ``اتش1``: a letter name with its digit.
_NAME_AND_DIGITS = re.compile(r"([\u0621-\u064A]+)([0-9]+)")
#: The borrowed letters and the Arabic letter written for each.
_LOAN_LETTERS = {"ڤ": "ف", "پ": "ب", "گ": "ك", "چ": "ج", "ڨ": "ق"}
#: Punctuation outside a number: ``.`` ``:`` ``/`` between two digits and ``%`` after one stay.
_PUNCTUATION_OUTSIDE_NUMBERS = re.compile(r"(?<![0-9])[.:/]|[.:/](?![0-9])|(?<![0-9])%|[^\w\s.:/%]")
_LATIN_CODE = re.compile(r"(?<![A-Za-z0-9])(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]+(?![A-Za-z0-9])")


def _spelled_code(m: re.Match) -> str:
    token = m.group(0)
    # capitals beside a number, as on a plate, ABC 1234, are spelled whatever they spell
    beside_number = re.fullmatch("[A-Z]{1,4}", token) and (re.match(r" ?[0-9]", m.string[m.end():])
                                                            or re.search(r"[0-9] ?$", m.string[:m.start()]))
    is_code = any(c.isdigit() for c in token) or (2 <= len(token) <= 4 and all(c in _CONSONANT_CAPS for c in token)) \
        or re.fullmatch("[a-z]?[A-Z]", token) or re.fullmatch("[a-z][A-Z]{1,3}", token) or beside_number
    if not is_code:
        return token
    letters, _ = _code_names()
    pieces = re.findall("[0-9]+|[A-Za-z]", token)
    return " ".join(p if p.isdigit() else letters[p.upper()] for p in pieces)


@functools.lru_cache(maxsize=1 << 16)
def _split_names(rest: str):
    """``rest`` as a run of code names, longest name first, or None. Each tail is read once."""
    if not rest:
        return ()
    letters, digits = _code_names()
    names = set(letters.values()) | set(digits)
    for k in range(len(rest), 1, -1):
        if rest[:k] in names:
            tail = _split_names(rest[k:])
            if tail is not None:
                return (rest[:k],) + tail
    return None


@functools.lru_cache(maxsize=1 << 12)
def _fused_names(word: str):
    """``word`` as the code names it is made of, or None: two or more names, every one a
    digit name or one of them a letter name that is no Arabic word, and not beginning with
    ال, the article: التو is "just now", not L2."""
    letters, digits = _code_names()
    pieces = _split_names(word)
    if not pieces or len(pieces) < 2 or pieces[0] == "ال":
        return None
    if all(p in digits for p in pieces) or any(p in _NAME_ONLY_LETTERS for p in pieces):
        return list(pieces)
    return None


def _code_runs(text: str) -> str:
    """Runs of letter names, digit names and digits read as one code: English digit names as
    digits, the digits of the run as one number."""
    letters, digits = _code_names()
    letter_names = set(letters.values())
    words = []
    for word in text.split(" "):
        key = _fold_key(word)
        fused = _fused_names(key) if key and not word.isdigit() and key not in letter_names and key not in digits \
            else None
        glued = _NAME_AND_DIGITS.fullmatch(key)
        if glued and glued.group(1) in letter_names:
            fused = list(glued.groups())
        words.extend(fused or [word])

    def kind(w):
        k = _fold_key(w)
        return "L" if k in letter_names else "E" if k in digits else "D" if w.isdigit() else None

    out, i = [], 0
    while i < len(words):
        if kind(words[i]) is None:
            out.append(words[i])
            i += 1
            continue
        j = i
        while j < len(words) and kind(words[j]) is not None:
            j += 1
        run = words[i:j]
        kinds = [kind(w) for w in run]
        # A run is a code when it has an English digit name, a letter name that is no Arabic
        # word, or two letter names: في, اي and جي before a number are "in", "which" and
        # "came". A digit name that is a word does not count after في or بي alone.
        letters_said = [_fold_key(w) for w, k in zip(run, kinds) if k == "L"]
        digit_said = any(k == "E" and (_fold_key(w) not in _WORD_DIGIT_NAMES
                                       or not set(letters_said) <= set(_PREPOSITION_LETTERS))
                         for w, k in zip(run, kinds))
        if len(run) >= 2 and "L" in kinds and (digit_said or kinds.count("L") >= 2
                                                or any(_fold_key(w) in _NAME_ONLY_LETTERS for w in run)):
            merged, tens = [], False
            for w, k in zip(run, kinds):
                d = digits[_fold_key(w)] if k == "E" else w if k == "D" else None
                if d is not None and merged and merged[-1].isdigit():
                    if tens and len(d) == 1:
                        merged[-1] = str(int(merged[-1]) + int(d))
                    else:
                        merged[-1] += d
                else:
                    merged.append(d if d is not None else w)
                tens = k == "E" and _fold_key(w) in _ENGLISH_TENS
            run = merged
        out.extend(run)
        i = j
    return " ".join(out)


#: ل with an attached pronoun: "to you", "to me", "to them" ...
_LAM_PRONOUNS = ("لك", "لكم", "لكي", "لكو", "لنا", "له", "لها", "لهم", "لهن", "لي")
#: Pairs written as one word or two: the first word and what the second must be.
_COMPOUNDS = (("ان", ("شا", "شاء")), ("الحمد", ("لله",)), ("يا", ("رب",)), ("ما", ("في",)))


def _join_clitics(text: str) -> str:
    words = text.split(" ")
    out = []
    for w in words:
        if not w:
            out.append(w)
            continue
        prev = out[-1] if out else ""
        if prev == "و":
            out[-1] = "و" + w
        elif w in _LAM_PRONOUNS and re.fullmatch("[\u0621-\u064A]+", prev):
            if prev.endswith("وا"):
                prev = prev[:-1]
            out[-1] = prev + w
        elif prev in ("عبد", "وعبد") and w.startswith("ال"):
            out[-1] = prev + w
        elif any(prev in (first, "و" + first) and w in second for first, second in _COMPOUNDS):
            out[-1] = prev + w
        else:
            out.append(w)
    return " ".join(out)


#: Names the rule set of :func:`normalize_asr`. It is a digest of the flags in their
#: order and of every pattern and table the rules use, so it changes when a rule or
#: the order changes and cannot be left behind by an edit. It does not cover what a
#: config carries as values: a lexicon is named by :meth:`AsrNorm.describe`, not here.
ASR_NORM_VERSION = _rule_set([f.name for f in dataclasses.fields(AsrNorm)], _HARAKAT, _EXTENDED_MARKS,
                             _QURANIC_MARKS, _TATWEEL, _CONTROLS, _ALEF, _TA_MARBUTA, _ALEF_MAQSURA,
                             _HAMZA_CARRIERS, _DIGITS, _PUNCTUATION, _NOT_ARABIC_BLOCK, _WORD_FINAL_HAMZA,
                             _WHITESPACE, _DICTATED_DIGITS, _EDGE_PUNCTUATION, _EVENT, _LANGUAGE_WRAPPER,
                             IDENTIFIER_WORDS, _IDENTIFIER_BEFORE, _DIGIT_GROUPS, _PHONE_LENGTHS, _SHORT_DICTATED,
                             _PLATE_DIGITS, _LONE_MONTH, _MONTH_BESIDE_YEAR, _KILOMETRE_SAID, tuple(sorted(_DISTANCE_WORDS)),
                             _PER_HOUR,
                             _OR, _MAYA_SPELLINGS, _HUNDRED, _FAREWELL, _FAREWELL_SPELLINGS,
                             _CLOCK_WORD, _HOUR_TENS, _HOUR_FRACTIONS, _EXCEPT, _MINUTE_WORDS, _NIGHT,
                             _TIME_ENDS, _TERM_PROCLITIC, _LATIN_HYPHEN, _DIALECT_SPELLINGS, _MORNING_WORDS,
                             _PADDED_HOUR, _DAY_MONTH, _DATE_WORDS, _WORD_DIGIT_NAMES, _PREPOSITION_LETTERS,
                             _DECIMAL_ZEROS,
                             _NIGHT_WORDS, _EVENING_WORDS, _AFTERNOON, _PERIOD_SPELLINGS, _CLOCK_MINUTE_LOOSE, _CLOCK_WINDOW,
                             _ONE_SAID, _ONE_COUNTS, _FORMAL_TEENS, _DIGIT_TIME_PERIOD, _ON_THE_HOUR,
                             _PERCENT_BEFORE, _ENGLISH_TENS,
                             _HOUR_PERIOD, _BARE_CLOCK,
                             _NUMBER_SPELLINGS, _NUMBER_SPELLINGS_PROCLITIC, _GROUPED_DIGITS, _ARABIC_DECIMAL,
                             _FRACTIONS, _MONTHS, _MONTH_NAMES, _YEAR_WORD, _TWENTY, _DIGIT_DATE, _ISO_DATE, _NAMED_DATE,
                             _DECIMAL_WORD, _PERCENT_WORDS, _PERCENT_SAID, _CLOCK_MINUTE_WORD, _UNIT_AFTER_NUMBER,
                             _NAME_ONLY_LETTERS, _LOAN_LETTERS, _PUNCTUATION_OUTSIDE_NUMBERS, _LATIN_CODE,
                             _HUNDRED_PERCENT, _DEFINITE, _THOUSAND, _NAME_AND_DIGITS,
                             _LAM_PRONOUNS, _COMPOUNDS)


def normalize_asr(text: str, config: Optional[AsrNorm] = None, *, lang: str = "ar",
                  **flags: bool) -> str:
    """Normalize a transcript for comparison.

    Pass a named bundle, flags, or a bundle with flags that override it::

        normalize_asr(text, CER_NORM)
        normalize_asr(text, strip_harakat=True, collapse_whitespace=True)
        normalize_asr(text, TRUTH_CHECK, fold_digits=True)
        normalize_asr(text, CER_NORM.with_lexicon({"بي ام دبليو": "BMW"}))

    With nothing on, the text comes back unchanged. For tokens, split the result.

    A lexicon maps a spelling to the term it stands for and is part of the config, so
    that ``config.describe()`` names it; it cannot be passed beside the config.
    A spelling matches whole words only, the longest spelling first, and both it and
    the text are read under the character rules that are on: with ``unify_alef`` a
    spelling written with ``إ`` finds the word written with ``ا``, and without it
    does not. A prefixed form such as ``والبي ام دبليو`` is a different spelling and
    needs its own entry. ``lang`` is the language whose number words
    ``spoken_numbers_to_digits`` reads; ``fix_asr_errors`` repairs Arabic only.
    """
    config = config or _NOTHING
    if "lexicon" in flags:
        raise TypeError("a lexicon is part of the config: normalize_asr(text, config.with_lexicon(lexicon))")
    if flags:
        config = dataclasses.replace(config, **flags)
    marks, table = _compiled(dataclasses.replace(config, lexicon=()) if config.lexicon else config)
    text = _as_text(text, "normalize_asr")
    if config.nfc:
        text = unicodedata.normalize("NFC", text)
    if config.strip_event_markup:
        text = _LANGUAGE_WRAPPER.sub(r" \1 ", _EVENT.sub(" ", text))
    if config.strip_controls:
        text = _CONTROLS.sub("", text)
    if config.blank_punctuation and config.punctuation_before_marks:
        text = _PUNCTUATION.sub(" ", text)
    if marks:
        text = marks.sub("", text)
    arabic = is_arabic_lang(lang)
    if config.split_term_proclitics and arabic:
        text = _split_latin_proclitics(text)
    if config.lexicon:
        text = _apply_lexicon(text, config)
    if config.fix_asr_errors and arabic:
        text = _or_as_and(_maya_as_hundred(text))
    if config.unify_spoken_variants and arabic:
        text = _spoken_variants(text)
    if config.unify_dialect_spellings and arabic:
        text = _map_words(text, _dialect_spelling)
    if config.join_dictated_digits and arabic:
        text = _plate_letters(text)
    if config.number_forms:
        text = _written_numbers(text)
        if arabic:
            text = _number_words(text)
    if config.spoken_numbers_to_digits:
        if arabic:
            text = _clock_times(text, tolerant=config.number_forms)
            if config.number_forms:
                text = _percent_words(_hold_fractions(_rank_ordinals(_ordinal_days(_spoken_years(text)))))
        text = _numbers_read_apart(text, lang) if config.number_forms and arabic else _numbers_to_digits(text, lang)
        if config.number_forms:
            text = _release_fractions(_written_numbers(text))
    if config.join_dictated_digits:
        text = _joined_digits(text)
    if config.spell_codes and arabic:
        text = _LATIN_CODE.sub(_spelled_code, text)
    if table:
        text = text.translate(table)
    if config.fold_case:
        text = text.lower()
    if config.arabic_block_only:
        text = _NOT_ARABIC_BLOCK.sub(" ", text)
    if config.blank_punctuation and not config.punctuation_before_marks:
        text = (_PUNCTUATION_OUTSIDE_NUMBERS if config.number_forms else _PUNCTUATION).sub(" ", text)
    if config.drop_word_final_hamza:
        text = _WORD_FINAL_HAMZA.sub("", text)
    if config.spell_codes and arabic:
        text = _code_runs(text)
    if config.join_clitics and arabic:
        text = _join_clitics(text)
    if config.collapse_whitespace:
        text = _WHITESPACE.sub(" ", text).strip()
    return text


_ALL_MARKS = dict(strip_harakat=True, strip_extended_marks=True,
                  strip_quranic_marks=True, strip_tatweel=True)
_ALL_LETTER_FORMS = dict(unify_alef=True, unify_ta_marbuta=True,
                         unify_alef_maqsura=True, unify_hamza_carriers=True)

#: Letter forms and marks only; digits and punctuation pass through. For checking
#: a transcript against a re-transcription and for code-switch detection.
TRUTH_CHECK = AsrNorm(nfc=True, collapse_whitespace=True, **_ALL_MARKS, **_ALL_LETTER_FORMS)

#: The TTS bake-off CER instrument: punctuation blanked first, then harakat and
#: tatweel dropped. No letter form is unified.
CER_STRIP = AsrNorm(blank_punctuation=True, punctuation_before_marks=True,
                    strip_harakat=True, strip_tatweel=True, collapse_whitespace=True)

#: :data:`CER_STRIP` with letter forms unified, a word-final bare hamza dropped and the spoken
#: variants of one form written one way.
CER_NORM = dataclasses.replace(CER_STRIP, drop_word_final_hamza=True, unify_spoken_variants=True,
                               **_ALL_LETTER_FORMS)

#: Transcriber markup dropped, then every mark, then punctuation: a pointed word
#: stays one token. For references that carry diacritics or event labels.
CER_MARKS_FIRST = AsrNorm(strip_event_markup=True, blank_punctuation=True,
                          collapse_whitespace=True, **_ALL_MARKS)

#: :data:`CER_MARKS_FIRST` with letter forms unified, a word-final bare hamza dropped and the
#: spoken variants of one form written one way.
CER_NORM_MARKS_FIRST = dataclasses.replace(CER_MARKS_FIRST, drop_word_final_hamza=True,
                                           unify_spoken_variants=True, **_ALL_LETTER_FORMS)

#: Intelligibility gate for synthetic speech: marks dropped, letter forms unified,
#: and everything outside the Arabic block blanked, Latin code-switch included.
INTELLIGIBILITY_GATE = AsrNorm(strip_harakat=True, strip_extended_marks=True,
                               strip_tatweel=True, arabic_block_only=True,
                               collapse_whitespace=True, **_ALL_LETTER_FORMS)


_LATIN_RUN_EDGE = r"(?<![A-Za-z0-9])", r"(?![A-Za-z0-9])"
#: The Latin capitals that are not vowels. A run of two or more of them spells no
#: word, so it is an initialism: BMW, GMC, MG.
_CONSONANT_CAPS = "BCDFGHJKLMNPQRSTVWXZ"
#: A code: a run of capitals and digits carrying at least one of each, or an
#: initialism. A run of capitals that spells a word is neither, and TOYOTA and
#: LAND ROVER DEFENDER are read rather than spelled. The left boundary also
#: refuses a position right after a digit's decimal mark, so "1.5T" does not
#: start a code at "5T" and steal the fraction's digit from its decimal reading.
#: An English possessive or contraction clitic directly glued to the code
#: (``'s``, ``’s``, ``'S``) is matched with it and dropped: Arabic marks
#: possession by construction, not by a clitic, and a spoken "s" after Arabic
#: letter names is noise. Other punctuation after a code is not this clitic
#: and stays as written.
_CODE = re.compile(_LATIN_RUN_EDGE[0] + r"(?<!\d[.٫])"
                   + r"(?P<code>(?:(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*[0-9])[A-Z0-9]+"
                   + f"|[{_CONSONANT_CAPS}]{{2,}})"
                   + r")(?:['’][sS])?"
                   + _LATIN_RUN_EDGE[1])
#: A decimal glued straight to a following code-shaped run, with no space to carry the
#: fraction's last digit apart from it: "1.5T". :data:`_CODE` alone cannot read this,
#: since a code has nothing to say about the "1." before it and a lone "T" spells no
#: code on its own; this is read as the decimal followed by the spelled run before
#: :data:`_CODE` ever sees it, so the fraction keeps its own digit and its own wording.
#: An English possessive clitic right after the run is dropped, unread, the way a code
#: the decimal never touched loses it: "1.5T's" is "1.5T" owning something.
_DECIMAL_CODE = re.compile(_LATIN_RUN_EDGE[0] + r"(\d+[.٫]\d+)"
                           + r"((?:(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*[0-9])[A-Z0-9]+"
                           + f"|[{_CONSONANT_CAPS}]{{2,}}|[A-Z]))"
                           + r"(?:['’][sS])?"
                           + _LATIN_RUN_EDGE[1])
#: A tatweel written between an Arabic letter and a Latin term or code: ``للـNissan``.
_TATWEEL_BEFORE_LATIN = "(?<=[\u0621-\u064A])\u0640+"
_TATWEEL_BEFORE_CODE = re.compile(_TATWEEL_BEFORE_LATIN + "(?=" + _CODE.pattern + ")")
#: A code with one small letter before its capitals, BMW's ``iX3``: read as ``IX3`` is,
#: the way ``iX 3`` written with a space already is; and BMW's ``i4`` to ``i7``, a small
#: i before one or two digits, read as ``I4``.
_SMALL_LETTER_CODE = re.compile(r"(?<![A-Za-z0-9])(?:[a-z](?=[A-Z]{1,3}[0-9]{1,4}(?![A-Za-z0-9]))"
                                r"|i(?=[0-9]{1,2}(?![A-Za-z0-9])))")
#: A model number with one small letter after its digits, ``520i``, ``330e``, ``320d`` or
#: ``M340i``, BMW's suffixes for petrol, hybrid and diesel, after an L for the long
#: wheelbase, ``740Li``. It is a code, and its letters are read in capitals.
_SMALL_SUFFIX_CODE = re.compile(r"(?<![A-Za-z0-9])(?<!\d[.٫])([A-Z]{0,2}[0-9]{2,3})(L?[ide])(?![A-Za-z0-9])")
#: Digits written against the Arabic letters of a lexicon reading, the ``1`` of the bundled
#: ``أتش1`` for H1, which no number rule can read apart from the letters before them.
_READING_DIGITS = re.compile(r"(?<=[\u0621-\u064A\u064B-\u0652])[0-9]+")
#: A kilometre after a number in digits standing on its own, with or without a space:
#: ``km`` in any case, ``km/h``, or the Arabic ``كم`` standing as a word. The number is
#: not part of a code, ``MG5 كم صافي`` being "how much net for the MG5".
_KILOMETRE_SYMBOL = re.compile(r"(?<![A-Za-z0-9٠-٩.,٫٬])([0-9٠-٩]+(?:[.,٫٬][0-9٠-٩]+)*) ?"
                               r"(?:(?i:km)(/(?i:h))?(?![A-Za-z0-9])|(كم)(?![\u0621-\u064A]))")
#: A Latin word right before a number: the number is that name's, a model or its year.
_AFTER_LATIN_WORD = re.compile(r"[A-Za-z0-9]\s+$")
#: What follows كم when it is the kilometre: the end of the text, punctuation other than a
#: question mark, or a word that follows a distance. Anything else, a question mark or a
#: noun, makes it "how much" or "how many": كامري 2024 كم؟, عندي 3 كم سؤال.
_AFTER_KILOMETRE = re.compile(r"\s*(?:$|[^\w\s؟?]|(?:من|في|عن|الى|إلى|لين|حتى|بس|فقط|تقريبا|تقريباً|يوميا|يومياً"
                              r"|بالساعة|بالساعه|بالشهر|بالسنة|كل|و|او|أو)(?![\u0621-\u064A]))")
#: A year in digits, which كم after it asks about: موديل 2024 كم سعرها.
_YEAR_DIGITS = re.compile(r"(?:19|20)[0-9]{2}")
#: The post office box abbreviated, ``ص ب``, ``ص.ب`` or ``ص. ب.``, before its number.
_PO_BOX = re.compile(r'(?<![^\s(«"\[:\-])ص\.? ?ب\.?(?=:?\s*[0-9٠-٩])')
#: A code :data:`_CODE` found that is a vehicle identification number or a fragment of one.
_VIN = re.compile(r"(?=[A-Z0-9]*[0-9])[A-Z0-9]{8,17}")
#: A whole VIN written with small letters: seventeen of the characters ISO 3779 allows, any
#: case, a letter and a digit among them and a small letter, which :data:`_CODE` does not
#: take. It is read in capitals.
_SMALL_VIN = re.compile(r"(?<![A-Za-z0-9])(?=[A-Za-z0-9]*[0-9])(?=[A-Za-z0-9]*[a-z])"
                        r"[A-HJ-NPR-Za-hj-npr-z0-9]{17}(?![A-Za-z0-9])")
#: A VIN written in groups, ``JTDKB20U7-93456789`` or ``JTD KB20U 793456789``: runs of the
#: characters ISO 3779 allows, in capitals, joined by single hyphens or spaces.
_GROUPED_VIN = re.compile(r"(?<![A-Za-z0-9-])[A-HJ-NPR-Z0-9]+(?:[ -][A-HJ-NPR-Z0-9]+)+(?![A-Za-z0-9-])")
#: A word that says a VIN follows, ``رقم الهيكل``, ``الشاصي`` or ``VIN``, with up to two
#: Arabic words and a colon between it and the run: ``رقم الهيكل ينتهي بـ``.
_VIN_WORD = re.compile(r"(?:(?<![\u0621-\u064A])[وفبل]?(?:ال)?(?:هيكل|شاصي|شاصيه|شاسي|شاسيه)"
                       r"|(?<![A-Za-z])VIN(?![A-Za-z]))(?:\s+[\u0621-\u064A\u0640]+){0,2}\s*:?\s*$", re.IGNORECASE)
#: A number right before a :data:`_CODE`, which makes a unit symbol a unit.
_NUMBER_BEFORE = re.compile(r"[0-9٠-٩۰-۹]\s*$")
#: The unit symbols written in capitals often enough that capitals are no evidence of
#: a code: ``50 KM`` is kilometres. Every other symbol is read in the case it is
#: written in, because the capitals are the evidence — ``3 mg`` is milligrams where
#: ``3 MG`` is the make, and ``2 EV`` is a car rather than two electronvolts. Sorted,
#: because :data:`TTS_NORM_VERSION` names it and a set's repr is not stable.
_CAPITALISED_UNITS = ("hp", "kg", "km", "kw")
# A number written against one of those symbols, in any case and with "/h" after km, or
# against كم, the Arabic kilometre: ``100km``, ``100KM``, ``120km/h``, ``100كم``. The
# number and the unit are two words, and a space is put between them so each is read as
# it is when written apart; joined, the digits are no number to the cardinals and
# ``100KM`` is a code to ``spell_out_codes``.
_GLUED_UNIT = re.compile(r"(?<![0-9٠-٩A-Za-z.,٫٬])([0-9]+(?:[.,][0-9]+)*|[٠-٩]+(?:[٫٬][٠-٩]+)*)"
                         r"(?=(?:(?i:" + "|".join(_CAPITALISED_UNITS) + r")(?i:/h)?(?![A-Za-z0-9])"
                         r"|كم(?![\u0621-\u064A])))")
#: A run of letters and digits with a capital in it, in any of the three digit
#: scripts: an identifier like :data:`_CODE`, whose lowercase cases it holds, and an
#: identifier is spoken whole or character by character, never with a digit run read
#: as a number out of the middle of it. A run without a capital is not one:
#: ``15h01`` is a time, ``7abibi`` Arabizi. Its left boundary also refuses a position
#: right after a digit's decimal mark, for the same reason :data:`_CODE`'s does.
_CODE_CHARS = "A-Za-z0-9٠-٩۰-۹"
_MIXED_CODE = re.compile(f"(?<![{_CODE_CHARS}])(?<!\\d[.٫])(?=[{_CODE_CHARS}]*[A-Z])"
                         f"(?=[{_CODE_CHARS}]*[0-9٠-٩۰-۹])[{_CODE_CHARS}]+(?![{_CODE_CHARS}])")
_MIXED_CODE_AND_NUMBER = re.compile(f"(?P<code>{_MIXED_CODE.pattern})"
                                    f"(?:-(?P<number>[0-9٠-٩۰-۹]+)(?![{_CODE_CHARS}.,٫٬-])|-(?=[0-9٠-٩۰-۹]))?")
#: Abbreviations of a currency written in capitals that are not its ISO 4217 code. English
#: Wikipedia's "Saudi riyal" gives the riyal's symbol as "SAR, SR, ر.س"
#: (https://en.wikipedia.org/w/index.php?oldid=1252604873).
_CURRENCY_ABBREVIATIONS = ("SR",)
#: The words a numbered series is written with in Arabic script, besides the Latin ``Series``.
_SERIES_WORDS = ("سيريز", "سيرس", "سيريس")
#: A code written with a space between its letters and its digits, ``MG 4`` or ``iX 3``:
#: one to three capitals, after at most one small letter as in BMW's ``iX``, a space, and
#: one or two digits standing alone. It is joined, in capitals, and read as the joined
#: code is. The cited case is MG 4: German Wikipedia's page for the name opens "MG4 oder
#: MG 4 steht für:" and lists the car as "MG 4 EV, Pkw-Modell"
#: (https://de.wikipedia.org/w/index.php?oldid=236735370). That every model code written
#: with a space names its joined code is this package's generalisation from that case.
#: A paper size written with a space, ``A 4``, is joined too and reads as ``A4`` already
#: did. Not joined: a digit before a
#: series, ``BMW 5 SERIES`` or ``BMW 5 سيريز``, which numbers the series; a digit inside
#: a larger figure, ``MG 4,500``; and an amount after a currency code or a unit symbol,
#: ``SAR 50``, ``SR 50`` or ``KM 20``, which :func:`_not_code_letters` names.
_SPACED_CODE = re.compile(r"(?<![A-Za-z0-9])([a-z]?[A-Z]{1,3}) ([0-9]{1,2})(?![0-9A-Za-z])(?![.,٫٬][0-9])"
                          r"(?!\s+(?:(?i:series)\b|(?:" + "|".join(_SERIES_WORDS) + r")(?!\w)))")
#: A code written with a hyphen between its letters and its digits, ``F-150``, ``CX-5`` or
#: ``GV-70``: one to three capitals, after at most one small letter, a hyphen, and one to
#: four digits standing alone. It is joined and read as the joined code is. Not joined: a
#: digit inside a larger figure, and an amount after a currency code or a unit symbol,
#: ``SAR-50``, which :func:`_not_code_letters` names. The two spellings name one thing: English
#: Wikipedia redirects "Mazda CX5" to its article "Mazda CX-5"
#: (https://en.wikipedia.org/w/index.php?oldid=1379166699), and both "Ford F150" and
#: "Ford F-150" to "Ford F-Series" (https://en.wikipedia.org/w/index.php?oldid=1376068744).
#: A hyphenated term in the caller's lexicon keeps the lexicon's reading.
_HYPHENATED_CODE = re.compile(r"(?<![A-Za-z0-9-])([a-z]?[A-Z]{1,3})-([0-9]{1,4})(?![0-9A-Za-z])(?!-[0-9A-Za-z])"
                              r"(?![.,٫٬][0-9])")


@functools.lru_cache(maxsize=None)
def spelled_codes(lang: str = "ar") -> Dict[str, str]:
    """The bundled table: each Latin capital and ASCII digit to its spoken name, pointed.

    The names are the English ones as a speaker of ``lang`` says them. A pointed
    spelling is one the diacritizer leaves alone, so the reading is the table's and
    not a guess from the sentence around it. F is the exception and is unpointed, because
    a voice hears the pointed form as V.
    """
    if lang != "ar" and not is_arabic_lang(lang):
        raise ValueError(f"no bundled code spellings for {lang!r}; put the terms in the config's lexicon")
    path = Path(__file__).parent / "data" / "tts_lexicons" / "en-codes.ar.tsv"
    rows = (line.rstrip("\n").split("\t") for line in path.read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#"))
    return {character: pointed for character, _, pointed in rows}


#: How far a page speaks for a name, nearest first: the maker's own site, its
#: distributor's, then a marketplace.
_PUBLISHED_BY = ("brand-site", "distributor-site", "marketplace")


@functools.lru_cache(maxsize=None)
def _term_rows(name: str):
    path = Path(__file__).parent / "data" / "term_lexicons" / f"{name}.tsv"
    if not path.is_file():
        have = sorted(p.stem for p in path.parent.glob("*.tsv"))
        raise ValueError(f"no bundled term lexicon {name!r}; bundled: {have}")
    lines = path.read_text(encoding="utf-8").splitlines()
    # The header names the columns, as a comment line or as the first row of the table.
    header = [line for line in lines if line.startswith(("# latin\t", "latin\t"))][0]
    columns = header.lstrip("# ").split("\t")
    return tuple(dict(zip(columns, line.split("\t"))) for line in lines
                 if line and not line.startswith("#") and line != header)


# A CLDR display name that a voice can say: Arabic letters, their marks, spaces. Some are
# a symbol, a Latin abbreviation, or carry a slash or digits, and are names only on paper.
_SPEAKABLE = re.compile("[\u0621-\u064A\u064B-\u0652\u0670\u0671 ]+")
# Codes CLDR names for its own use: the two pseudo-locales and the unknown region.
_NOT_A_PLACE = ("XA", "XB", "ZZ")


def _cldr_rows(name: str):
    """The rows of a CLDR table worth saying: a speakable Arabic name for a real thing, the
    long form where CLDR gives several widths, one row per Latin name."""
    rows = [r for r in _term_rows(name) if _SPEAKABLE.fullmatch(r["arabic_form"])
            and r["cldr_key"].split("/")[-1] not in _NOT_A_PLACE
            and (not r["cldr_key"].startswith("units/") or r["cldr_key"].startswith("units/long/"))]
    return sorted(rows, key=lambda r: (len(r["cldr_key"]), r["cldr_key"]))


@functools.lru_cache(maxsize=None)
def _currency_codes() -> frozenset:
    """The ISO 4217 codes of the bundled CLDR currency table, ``SAR`` or ``USD``, and the
    abbreviations of :data:`_CURRENCY_ABBREVIATIONS`, ``SR``."""
    currencies = {r["cldr_key"].split("/")[2] for r in _term_rows("currencies-cldr")
                  if r["cldr_key"].startswith("numbers/currencies/")}
    return frozenset(currencies | set(_CURRENCY_ABBREVIATIONS))


@functools.lru_cache(maxsize=None)
def _not_code_letters(lang: str) -> frozenset:
    """Capitals before a number that make it an amount, not a code's digits: the currencies
    of :func:`_currency_codes` and the unit symbols written in capitals, ``KM`` or ``GB``."""
    units = {symbol for symbol in cldr_units(lang) if symbol.isupper()}
    return _currency_codes() | units | {u.upper() for u in _CAPITALISED_UNITS}


@functools.lru_cache(maxsize=None)
def cldr_units(lang: str = "ar") -> Dict[str, str]:
    """Unit symbols as English writes them, ``km`` ``kg`` ``hp``, each mapped to the unit's
    name in ``lang`` from Unicode CLDR. For reading a unit that follows a number; a bare
    ``in`` or ``m`` in running text is not a unit, which is why this is not a lexicon."""
    if lang != "ar" and not is_arabic_lang(lang):
        raise ValueError(f"no bundled CLDR unit names for {lang!r}")
    rows = _term_rows("units-cldr")
    names = {r["cldr_key"].split("/")[2]: r["arabic_form"] for r in rows
             if r["cldr_key"].startswith("units/long/") and _SPEAKABLE.fullmatch(r["arabic_form"])}
    symbols: Dict[str, str] = {}
    for r in rows:
        width, unit = r["cldr_key"].split("/")[1:3]
        symbol = r["latin"]
        # One Latin letter after a number is as often a model or a grade as a unit
        # (`15 S`, `Class 5 C`); only the metre is common enough to read.
        if len(symbol) == 1 and symbol.isascii() and symbol.isalpha() and symbol != "m":
            continue
        # A percentage is already spoken, in this package's settled spelling of مئة.
        if symbol in ("%", "\u066A"):
            continue
        if width != "long" and unit in names and not any(c.isdigit() for c in symbol):
            symbols.setdefault(symbol, names[unit])
    return symbols


def bundled_asr_lexicon(name: str = "cars-sa") -> Dict[str, str]:
    """Arabic spellings of a name, each mapped to the name: for ``normalize_asr``.

    ``cars-sa`` holds car makes and models as Saudi maker, distributor and marketplace
    sites spell them; every row carries the page it was read from and the day. A name
    has as many entries as it has published spellings, since a recognizer may write
    any of them. ``common-en`` holds English terms in everyday use in their
    conventional Arabic spelling. ``spoken-sa`` holds terms Saudi call-centre agents say, in
    the spelling two recognizers agree on for the same recording.
    """
    if name.endswith("-cldr"):
        raise ValueError(f"{name!r} holds Arabic names of things, not spellings of Latin-script terms: "
                         "read backwards it would translate Arabic words into English")
    return {row["arabic_form"]: row["latin"] for row in _term_rows(name)}


def bundled_tts_lexicon(name: str = "cars-sa", pointed: bool = True) -> Dict[str, str]:
    """Each name mapped to one Arabic spelling: for ``normalize_for_tts``.

    ``cars-sa``: where pages disagree the maker's own site wins, then its
    distributor's, then a marketplace. The maker publishes the name it wants said; a
    marketplace publishes the one buyers search for. These spellings are as published,
    which is unpointed, so their short vowels are still the diacritizer's to supply.

    ``common-en`` carries a pointed spelling beside the conventional one, and
    ``pointed`` chooses between them. Its pointing is authored by this package and
    cites no source; the file says so on every row.
    """
    if name.endswith("-cldr"):
        lexicon: Dict[str, str] = {}
        for row in _cldr_rows(name):
            lexicon.setdefault(row["latin"], row["arabic_form"])
            if row["cldr_key"].startswith("numbers/currencies/"):
                lexicon.setdefault(row["cldr_key"].split("/")[2], row["arabic_form"])  # SAR, USD
        return lexicon
    chosen: Dict[str, Tuple[int, str]] = {}
    for row in _term_rows(name):
        rank = _PUBLISHED_BY.index(row["form_kind"]) if "form_kind" in row else 0
        spelling = row["pointed"] if pointed and "pointed" in row else row["arabic_form"]
        if row["latin"] not in chosen or rank < chosen[row["latin"]][0]:
            chosen[row["latin"]] = (rank, spelling)
    return {latin: spelling for latin, (_, spelling) in chosen.items()}


def canonical_term_lexicon(names: Tuple[str, ...] = ("cars-sa", "common-en", "spoken-sa")) -> Dict[str, str]:
    """Every spelling of a term, the Latin one and each Arabic one, mapped to one Arabic
    spelling of the term: for ``normalize_asr`` comparing two transcripts.

    The one spelling is the term's in :func:`bundled_tts_lexicon`, unpointed, so a written
    ``LAND ROVER`` and a recognizer's ``لاند روفر`` both become what a voice is asked to say,
    and a recognizer's spelling that differs from it by a letter still counts one letter. An
    Arabic spelling of several words is also matched written as one word.
    Where two tables spell one thing, the first named wins.
    """
    lexicon: Dict[str, str] = {}
    for name in names:
        said = bundled_tts_lexicon(name, pointed=False)
        for spelling, term in bundled_asr_lexicon(name).items():
            lexicon.setdefault(spelling, said[term])
            # a recognizer writes a two-word name as one, لاندروفر for لاند روفر
            lexicon.setdefault(spelling.replace(" ", ""), said[term])
        for term, spelling in said.items():
            lexicon.setdefault(term, spelling)
    return lexicon


#: Two transcripts of the same speech, a written text and a recognizer's reading of it or two
#: readings, brought to one form, so that what is left between them is what was said
#: differently: :data:`CER_NORM_MARKS_FIRST` with numbers read as digits and written one way,
#: codes spelled as their letter names, the terms of :func:`canonical_term_lexicon` written
#: as they are said, dialect spellings unified and clitics joined.
CER_CANONICAL = dataclasses.replace(
    CER_NORM_MARKS_FIRST, split_term_proclitics=True, fix_asr_errors=True, unify_dialect_spellings=True,
    number_forms=True, spoken_numbers_to_digits=True, join_dictated_digits=True, spell_codes=True,
    unify_loan_letters=True, fold_case=True, join_clitics=True).with_lexicon(canonical_term_lexicon())


@functools.lru_cache(maxsize=64)
def _term_pattern(lexicon: Tuple[Tuple[str, str], ...]):
    said = {term.lower(): spoken for term, spoken in lexicon}
    longest_first = sorted(said, key=len, reverse=True)
    # A term made only of digits is not a group of a larger figure: 530 does not match in
    # 530,000, 1,530 or 530.5, where a group or decimal separator joins it to a digit.
    def alternative(term: str) -> str:
        return rf"(?<!\d[.,٫٬]){re.escape(term)}(?![.,٫٬]\d)" if term.isdigit() else re.escape(term)
    # A tatweel between an Arabic proclitic and the term only kept the Latin letters apart
    # from it; once the term is read in Arabic it joins the proclitic, so the tatweel goes.
    return re.compile(f"(?:{_TATWEEL_BEFORE_LATIN})?" + _LATIN_RUN_EDGE[0] + "("
                      + "|".join(alternative(t) for t in longest_first) + ")"
                      + _LATIN_RUN_EDGE[1], re.IGNORECASE), said


#: The member states of the Arab League, as ISO 3166-1 alpha-2 regions, Saudi Arabia
#: first and then the Gulf, the Levant, the Nile and the Maghreb. The numbering plan of
#: each is bundled in ``data/phone_plans.json``, built by ``scripts/build_phone_plans.py``
#: from Google's libphonenumber metadata (https://github.com/google/libphonenumber,
#: resources/PhoneNumberMetadata.xml) at the release the file's ``source`` names.
ARAB_PHONE_REGIONS = ("SA", "AE", "KW", "QA", "BH", "OM", "YE", "IQ", "JO", "LB", "SY",
                      "PS", "EG", "SD", "LY", "TN", "DZ", "MA", "MR", "SO", "DJ", "KM")

_DIGIT_WORDS = dict(zip("0123456789", ("صفر", "واحد", "اثنين", "ثلاثة", "أربعة", "خمسة",
                                       "ستة", "سبعة", "ثمانية", "تسعة")))
# The most digits a phone number has, the international limit of ITU-T E.164.
_LONGEST_NUMBER = 15
# The lengths the evidence of a phone number is read at, in digits: the shortest run led by
# ``+`` or by ``00`` and a country code, the shortest bare run led by a country code and a
# mobile number's first digit, and the lengths a toll-free, shared-cost or unified number
# is read at by its first three digits.
_PHONE_EVIDENCE = dict(international=5, country_code_and_mobile=9, marked_lengths=(8, 11))
_EASTERN_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_FUSED_HUNDREDS = {fused + spelling: spaced + " مئة"
                   for fused, spaced in (("ثلاث", "ثلاث"), ("أربع", "أربع"), ("خمس", "خمس"), ("ست", "ست"),
                                         ("سبع", "سبع"), ("ثمان", "ثمان"), ("تسع", "تسع"))
                   for spelling in ("مئة", "مائة")}
# The colloquial hundreds a lect's number table writes, spaced the same way and for the same reason.
_FUSED_HUNDREDS.update({stem + "مية": stem + " مية"
                        for stem in ("ثلاث", "ثلث", "تلت", "تلات", "اربع", "أربع", "خمس", "ست", "سبع", "ثمن",
                                     "ثمان", "تمن", "تمان", "تسع")})
_FUSED_HUNDREDS_RE = re.compile("|".join(map(re.escape, sorted(_FUSED_HUNDREDS, key=len, reverse=True))))
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*[%٪]")
# The sign written before its number, as right-to-left text often puts it: ``%10``. A sign
# with a Latin letter or a URL's punctuation beside it, ``a%20b`` or ``?q=%20``, is percent-
# encoding and is left.
_PERCENT_SIGN_FIRST = re.compile(r"(?<![0-9٠-٩A-Za-z.,٫٬%/=&?+])[%٪](\d+(?:\.\d+)?)"
                                 r"(?![0-9٠-٩A-Za-z%]|[.,٫٬][0-9٠-٩])")
# A number beside a Latin word, the word on either side of it.
_LATIN_WORD_BEFORE = re.compile(r"([A-Za-z]+) $")
_LATIN_WORD_AFTER = re.compile(r" ([A-Za-z]+)")
# ر.س, the riyal's Arabic symbol, after a number: English Wikipedia's "Saudi riyal" gives the
# symbol as "SAR, SR, ر.س" (https://en.wikipedia.org/w/index.php?oldid=1252604873). It is said
# ريال, written after the number with a space or without one, and with a space after its dot
# or without one. A dot after it may end the sentence, and is left.
_RIYAL_SIGN = re.compile(r"(?<=[0-9٠-٩]) ?ر\. ?س(?![\u0621-\u064A])")
_LONG_RUN = re.compile(r"(?<![0-9٠-٩])\+?\d{10,}(?![0-9])")
_CODE_DIGITS = re.compile(r"(?<![\dA-Za-z])(?<!\d[,.٬،٫])(?:(?<=[A-Za-z] )\d{1,4}|\d{1,4}(?= [A-Za-z]))"
                          r"(?![\dA-Za-z])(?![,.٬،٫]\d)(?! (?i:" + "|".join(_CAPITALISED_UNITS) + r")(?i:/h)?(?![A-Za-z0-9]))")
_DIGIT_RUN = re.compile(r"(?<![0-9A-Za-z٠-٩])(\+?\d+)(?![0-9A-Za-z])")
_WESTERN_NUMBER = re.compile(r"(?<![0-9A-Za-z])(\d+(?:,\d+)*(?:\.\d+)?)(?![0-9A-Za-z])")
_EASTERN_NUMBER = re.compile(r"(?<![0-9٠-٩A-Za-z])(?<![0-9٠-٩],)"
                             r"([٠-٩]{1,3}(?:[،٬][٠-٩]{3})+(?:[.٫][٠-٩]+)?"
                             r"|[٠-٩]+(?:[.٫][٠-٩]+)?)(?![0-9٠-٩A-Za-z])(?!,[0-9٠-٩])")
# A clock time written in digits: ``h:mm`` with two-digit minutes, an hour followed by
# "am" or "pm", or either after a written الساعة. Arabic abbreviates the two as ص
# (صباحًا) and م (مساءً), written as a word of their own after the time; they mark a time
# only after ``h:mm`` or after الساعة, since after a bare number م is also the metre, and
# not before ب standing alone, since ص ب and ص.ب are a post office box. A
# score written with a one-digit second part, ``2:1``, is none; neither is a time inside a
# longer run of digits, nor ``15h01``, which :mod:`arbtok.util` reads. After الساعة the
# minutes may follow a dot, ``الساعة 9.30``, unless an amount of money or a unit follows,
# as in ``سعر الساعة 12.50 ريال``, where it is a decimal.
_CLOCK = re.compile(r"(?<![0-9٠-٩A-Za-z:.,٫])"
                    r"(?:(?P<saa>الساع[ةه])\s+)?"
                    r"(?P<hour>[0-9٠-٩]{1,2})(?:(?P<sep>:|(?(saa)\.|(?!)))(?P<minute>[0-9٠-٩]{2}))?"
                    r"(?:\s?(?P<marker>[aApP][mM])(?![A-Za-z])|\s(?P<arabic_marker>[صم])(?![\u0621-\u064A\u064B-\u0652])"
                    r"(?!\s*[./]?\s*ب(?![\u0621-\u064A])))?"
                    r"(?![0-9٠-٩A-Za-z]|[:.,٫][0-9٠-٩])")
_ARABIC_MARKERS = {"ص": "am", "م": "pm"}
# A currency or a unit after a number, which makes the number an amount: a price, a distance,
# a volume or a power, and not a time or a year.
# كم is left out: it is also "how much", ``موديل 2025 كم سعرها``.
_AMOUNT_WORD = (r"(?:ريال|ر\.\s?س|دولار|درهم|دينار|جنيه|يورو|كيلومترات|كيلومتر|كيلوواط|كيلو|[أا]ميال|ميل|لترات|لتر|حصان"
                r"|(?i:SAR|SR|km|kg|hp|kw))(?![\u0621-\u064AA-Za-z])")
_AMOUNT_AFTER = re.compile(r"\s*" + _AMOUNT_WORD)
_PROCLITIC = r"[بولك]?ا?ل?"
# What may stand between an identifier word and its number: one other word, and a colon.
_IDENTIFIER_GAP = r"(?:\s+[^\s\d]+)?\s*:?\s*$"


def _rank_nouns() -> Dict[str, str]:
    """The rank nouns of ``data/rank_ordinals.tsv``, keyed by the noun without its
    article, with the gender the ordinal after it takes. The file cites the source of
    each row."""
    rows = {}
    for line in (Path(__file__).parent / "data" / "rank_ordinals.tsv").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            noun, gender = line.split("\t")[:2]
            rows[noun[len("ال"):]] = gender
    return rows


_RANK_NOUNS = _rank_nouns()
# A rank noun, definite, and the whole number written directly after it. The article is
# required: the proclitic before the noun ends in it (الطابق, والطابق, بالطابق) or is
# ل joined to it (للطابق). The number is an integer of one or two digits in one script,
# not part of a decimal or a longer run: from 100 the number stays a cardinal.
_RANK_NUMBER = re.compile(r"(?<![^\s\W])(ف?" + _PROCLITIC + ")(" + "|".join(map(re.escape, _RANK_NOUNS))
                          + r")(\s+)([0-9]{1,2}|[٠-٩]{1,2})(?![0-9٠-٩A-Za-z]|[.,٫٬،][0-9٠-٩])")


def _feminine_counted_nouns() -> Tuple[str, ...]:
    """The plurals of ``data/feminine_counted_nouns.tsv``, which cites the source of each."""
    lines = (Path(__file__).parent / "data" / "feminine_counted_nouns.tsv").read_text(encoding="utf-8").splitlines()
    return tuple(line.split("\t")[0] for line in lines if line and not line.startswith("#"))


# A plural of :func:`_feminine_counted_nouns` written right after a number, with a hamza on
# its alef or without one. A number from 3 to 10 before it takes its short form.
_FEMININE_COUNTED = re.compile(r"\s+(?:" + "|".join(re.escape(noun).replace("أ", "[أا]")
                                                     for noun in _feminine_counted_nouns())
                               + r")(?![\u0621-\u064A])")
# Two hundred before ألف, مليون or مليار, as the parser composes 200,000: the dual is in
# construct with the noun after it and drops its nun, مئتي ألف and in the nominative مئتا
# ألف. Ryding (2005), chapter 15, section 1.7: "The dual suffix here obeys the law of
# nuun-drop when it goes into an 'iDaafa with a following counted noun"; section 1.9 gives
# 200,000 as "mi'at-aa 'alf-in".
_CONSTRUCT_HUNDREDS = re.compile(r"(?<!\S)(و?مئت)(ين|ان)(?= (?:ألف|مليون|مليار)(?!\S))")
# A digit written against the Arabic letter after it: the number and the word are two words,
# and the number's last word must not fuse to the word, خمسة وأربعين ألفريال.
_NUMBER_AGAINST_WORD = re.compile(r"(?<=[0-9٠-٩])(?=[\u0621-\u063A\u0641-\u064A])")
# A date written in digits: day, month and year, as Arabic writes it and as the Gulf
# states order it (https://en.wikipedia.org/wiki/List_of_date_formats_by_country lists
# day-month-year for each of them), with a slash, a hyphen or a dot between the parts and
# a four-digit year; with slashes the year may have two digits. A four-digit year first
# is ISO 8601's year, month and day. The era may follow the year, with or without a
# space: هـ or ه for the Hijri calendar, م for the Gregorian. It may not touch a digit, a
# Latin letter or another separator and digit: that is a longer run, and a piece of it is
# no date.
_DATE_DIGIT = "[0-9٠-٩]"
_NUMERIC_DATE = re.compile(rf"(?<![0-9٠-٩A-Za-z])(?<![0-9٠-٩][/.\-:,٫])(?:"
                           rf"(?P<day>{_DATE_DIGIT}{{1,2}})(?P<sep>[/.\-])(?P<month>{_DATE_DIGIT}{{1,2}})(?P=sep)"
                           rf"(?P<year>{_DATE_DIGIT}{{4}}|(?<=/){_DATE_DIGIT}{{2}})"
                           rf"|(?P<iso_year>{_DATE_DIGIT}{{4}})(?P<iso_sep>[/.\-])(?P<iso_month>{_DATE_DIGIT}{{1,2}})"
                           rf"(?P=iso_sep)(?P<iso_day>{_DATE_DIGIT}{{1,2}}))"
                           rf"(?P<era> ?(?:هـ|ه|م)(?![\u0621-\u064A]))?"
                           rf"(?![0-9٠-٩A-Za-z])(?![/.\-:,٫][0-9٠-٩])")
#: The month names chronologia's ``spoken_date`` writes, January first.
_MONTH_NAMES = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر",
                "نوفمبر", "ديسمبر")
#: The months of the Hijri calendar, Muharram first, as
#: https://en.wikipedia.org/wiki/Islamic_calendar lists them in Arabic.
_HIJRI_MONTH_NAMES = ("محرم", "صفر", "ربيع الأول", "ربيع الآخر", "جمادى الأولى", "جمادى الآخرة", "رجب", "شعبان",
                      "رمضان", "شوال", "ذو القعدة", "ذو الحجة")
# The years a date is read in: Gregorian years of the last century and this one, and the
# Hijri years they overlap with (1900 is 1317 AH, 2099 is 1522 AH). A four-digit year in
# the Hijri range is a Hijri date even without هـ, since no Gregorian year has its value.
_GREGORIAN_YEARS = range(1900, 2100)
_HIJRI_YEARS = range(1300, 1600)
# The month names a year may follow: the ones chronologia's ``spoken_date`` writes, with
# the spellings that drop the hamza of أبريل, أغسطس and أكتوبر and the variants يونيه and
# يوليه, and the English names as Gulf speech says and writes them for March to August.
_YEAR_MONTHS = ("يناير", "فبراير", "مارس", "[أا]بريل", "مايو", "يوني[وه]", "يولي[وه]", "[أا]غسطس", "سبتمبر",
                "[أا]كتوبر", "نوفمبر", "ديسمبر", "مارتش", "مي", "ماي", "جون", "جولاي", "[أا]وقست", "[أا]وغست")
# A year after the word that says it is one, or after a month name: four digits in one
# script, not part of a longer number or a decimal, and a second year after a slash or a
# dash, a range or a choice, read in the same register as the first, or after و, read on
# its own; a number before a currency or a unit is an amount and not a year. The words are سنة, موديل with
# the pronoun of "its model" or as the plural موديلات, and عام when it is definite,
# carries a proclitic or follows a preposition, since a bare عام after a noun is
# "general", مدير عام. A proclitic و, ف, ب or ل may be written on a month name.
_YEAR_PREPOSITIONS = ("في", "من", "منذ", "حتى", "إلى", "الى", "قبل", "بعد", "خلال", "نهاية", "بداية")
_YEAR = re.compile(r"(?<![^\s\W])((?:ف?" + _PROCLITIC + r"(?:سن[ةه]|موديل(?:ات|ها|ه)?)"
                   r"|(?:ف?[بولك]ا?ل?|ال)عام|(?:" + "|".join(f"(?<={w} )" for w in _YEAR_PREPOSITIONS) + r"|^)عام"
                   r"|[وفبل]?(?:" + "|".join(_YEAR_MONTHS) + r"))\s+)([0-9]{4}|[٠-٩]{4})"
                   r"(?:(\s*[/\-–]\s*|\s+و\s*)([0-9]{4}|[٠-٩]{4})(?!\s*" + _AMOUNT_WORD + "))?"
                   r"(?![0-9٠-٩A-Za-z]|[.,٫٬،][0-9٠-٩])")
# The names a month is written with, January first: the ones chronologia's
# ``spoken_date`` writes, with the spellings that drop the hamza of أبريل, أغسطس and أكتوبر
# and the variants يونيه and يوليه. A name may carry the proclitic و, ف, ب or ل.
_WRITTEN_MONTHS = ("يناير", "فبراير", "مارس", "[أا]بريل", "مايو", "يوني[وه]", "يولي[وه]", "[أا]غسطس", "سبتمبر",
                   "[أا]كتوبر", "نوفمبر", "ديسمبر")
_WRITTEN_MONTH = re.compile(r"(?<![\u0621-\u064A])([وفبل]?)(?:"
                            + "|".join(f"(?P<m{i}>{name})" for i, name in enumerate(_WRITTEN_MONTHS))
                            + r")(?![\u0621-\u064A])")
# مارس is also the verb "he practised": it is the month next to a number, after شهر, or
# beside another month name joined to it by إلى, حتى, لين, أو, و or a dash, as in a
# range: من مارس إلى مايو.
_MONTH_JOINER = r"\s*(?:إلى|الى|حتى|لين|أو|او|-|–|و)\s*"
_ANY_MONTH = "(?:" + "|".join(_WRITTEN_MONTHS) + ")"
# A number next to it is a digit, or a span an earlier rule spoke and holds: a date's day or year.
_MARCH_BEFORE = re.compile("(?:[0-9٠-٩\uE000-\uF8FF]|" r"(?<![\u0621-\u064A])(?:ال)?شهر|(?<![\u0621-\u064A])[وفبل]?"
                           + _ANY_MONTH + _MONTH_JOINER + r")\s*$")
_MARCH_AFTER = re.compile("\\s*[0-9٠-٩\uE000-\uF8FF]|" + _MONTH_JOINER + "[فبل]?" + _ANY_MONTH + r"(?![\u0621-\u064A])")
# A run of digits in groups, with a leading ``+`` if any, split by spaces or hyphens as a
# phone number is written. Its digits are all ASCII or all Arabic-Indic: a number written
# after a phone number in the other script is another number. It may not touch a digit
# or a Latin letter, nor a digit across a decimal point, a thousands separator, a slash
# or a colon: that is a longer number, a date or a time, and a piece of it is not a
# phone number.
_PHONE_DIGIT = "0-9\u0660-\u0669"
_PHONE_JOINER = ",.:/\u060C\u066B\u066C"
_PHONE_CANDIDATE = re.compile(rf"(?<![{_PHONE_DIGIT}A-Za-z+])(?<![{_PHONE_DIGIT}][{_PHONE_JOINER}])"
                              + "(?:" + "|".join(rf"\+?[{d}](?:(?:\s*-\s*|\s+)?[{d}])*"
                                                 for d in ("0-9", "\u0660-\u0669")) + ")"
                              + rf"(?![{_PHONE_DIGIT}A-Za-z])(?![{_PHONE_JOINER}][{_PHONE_DIGIT}])")
_PHONE_GROUP = re.compile(f"[{_PHONE_DIGIT}]+")
_HELD_DIGITS = 0xE000  # private-use characters stand in for digits a rule must not read


def is_arabic_lang(lang: str) -> bool:
    """Whether ``lang`` names an Arabic variety: ``ar`` (``ara``), every ``ar-…`` tag,
    every tag led by an individual Arabic language (``arb``, ``arz-EG``, ``ary-MA``,
    ``ars-SA``), and Hassaniya (``mey-MR``), in any script. Case and an underscore
    written for a hyphen (``ar_SA``) do not matter.

    linguatag decides it: this is :func:`linguatag.is_arabic_variety`.

    This asks what the caller wrote. :func:`arbtok.spec_for_lang` raises ``ValueError``
    for a tag this calls not Arabic.
    """
    from linguatag import is_arabic_variety

    return is_arabic_variety(lang)


# What ``plain_orthography`` drops and folds. The harakat and tatweel go, and the Quranic
# annotation marks with the end-of-ayah and rub el hizb signs (U+0610 to U+061A, U+06D6 to
# U+06ED). A hamza or madda written as a combining mark (U+0653 to U+0655) goes after ا,
# which a hamza on alef is folded to; after و and ي it is the hamza of ؤ and ئ, which the
# transcripts keep, and it is composed with its letter. A dagger alef is a long a: after و,
# as in الصلوٰة, it is written ا in place of the و, الصلاة, and after ى it goes, علىٰ being
# على; elsewhere it is written ا, الكتٰب being الكتاب, except in the words whose standard
# spelling leaves it out, هذا, ذلك, لكن, الله, الرحمن and their kin.
_PLAIN_MARKS = re.compile("[\u064B-\u0652\u0640\u0610-\u061A\u06D6-\u06ED]")
_PLAIN_HAMZA_ON_ALEF = re.compile("(?<=ا)[\u0653-\u0655]+")
_PLAIN_COMPOSED = {"و\u0654": "ؤ", "ي\u0654": "ئ", "ى\u0654": "ئ"}
_PLAIN_STRAY_HAMZA = re.compile("[\u0653-\u0655]")
_PLAIN_LETTERS = str.maketrans({**_ALEF, "ڤ": "ف"})
_DAGGER_WORD = re.compile("[\u0621-\u064A\u0671\u064B-\u0655\u0670\u0640\u06D6-\u06ED]*\u0670"
                          "[\u0621-\u064A\u0671\u064B-\u0655\u0670\u0640\u06D6-\u06ED]*")
_DAGGER_SILENT = frozenset({"هذا", "هذه", "هذان", "هذين", "هؤلاء", "ذلك", "ذلكم", "ذلكما", "لكن", "لكنه", "لكنها",
                            "لكنهم", "لكنك", "الله", "لله", "اللهم", "اله", "الاله", "الرحمن", "طه", "اولئك", "هكذا"})


def _plain_dagger(m: re.Match) -> str:
    """The word ``m`` matched, carrying a dagger alef, with the dagger written as
    :data:`_PLAIN_MARKS` says."""
    word = m.group(0)
    skeleton = re.sub("[\u064B-\u0655\u0670\u0640\u06D6-\u06ED]", "", word).translate(_PLAIN_LETTERS)
    if skeleton in _DAGGER_SILENT or (skeleton[:1] in "وفبل" and skeleton[1:] in _DAGGER_SILENT):
        return word.replace("\u0670", "")
    word = re.sub("و[\u064B-\u0652]*\u0670", "ا", word)
    word = re.sub("ى[\u064B-\u0652]*\u0670", "ى", word)
    return word.replace("\u0670", "ا")


def _plain_orthography(text: str) -> str:
    """``text`` in the orthography :attr:`TtsNorm.plain_orthography` writes."""
    text = _DAGGER_WORD.sub(_plain_dagger, text)
    text = _PLAIN_MARKS.sub("", text)
    text = _PLAIN_HAMZA_ON_ALEF.sub("", text)
    for decomposed, composed in _PLAIN_COMPOSED.items():
        text = text.replace(decomposed, composed)
    return _PLAIN_STRAY_HAMZA.sub("", text).translate(_PLAIN_LETTERS)


#: Rules whose output is Arabic words whatever ``lang`` says.
_ARABIC_ONLY = ("speak_percent", "phone_shapes", "phone_regions", "long_digit_runs", "phone_prefixes", "identifier_words",
                "dialect_numbers", "number_forms", "month_names", "colloquial_units")

# A whitespace-separated word of two or three Arabic letters and a tatweel, held together
# with the whitespace after it, matched only where the word after it begins with the same
# letters: that is the restart, not a word on its own. ``drop_false_starts`` is on by
# default, so it is not in ``_ARABIC_ONLY``: raising on a non-Arabic ``lang`` for a rule
# every caller carries would break every such call, where the pattern itself already
# matches nothing outside the Arabic block.
_FALSE_START = re.compile(r"(?<!\S)([\u0621-\u064A]{2,3})\u0640(\s+)(?=\1)")

#: The name a letter standing on its own is read by: the names of the Arabic alphabet,
#: as https://en.wikipedia.org/wiki/Arabic_alphabet lists them, unpointed. Every alif form is
#: ألف. ى is ياء: on a Saudi plate it is the letter ي printed without its dots, which the
#: plate's Latin row writes V and Wikipedia transliterates ỳ
#: (https://en.wikipedia.org/w/index.php?oldid=1352834674), not the alif maqsura that ends a
#: word in running text.
_LETTER_NAMES = {
    "أ": "ألف", "إ": "ألف", "آ": "ألف", "ا": "ألف", "ى": "ياء", "ب": "باء", "ت": "تاء", "ث": "ثاء",
    "ج": "جيم", "ح": "حاء", "خ": "خاء", "د": "دال", "ذ": "ذال", "ر": "راء", "ز": "زاي", "س": "سين", "ش": "شين",
    "ص": "صاد", "ض": "ضاد", "ط": "طاء", "ظ": "ظاء", "ع": "عين", "غ": "غين", "ف": "فاء", "ق": "قاف", "ك": "كاف",
    "ل": "لام", "م": "ميم", "ن": "نون", "ه": "هاء", "و": "واو", "ي": "ياء",
}
# A licence plate in Arabic script: three single letters, each optionally printed with a
# tatweel (هـ) and separated by one space, then one to four digits in either script,
# optionally spaced, after one space, a dash or nothing: أ ب ج1234. It starts the text, follows whitespace or
# follows opening punctuation, and may not run on into a word, a longer number or a decimal.
_PLATE_EDGE = r'(?<![^\s(«"\[:\-])'
_PLATE_LETTERS = rf"([{''.join(_LETTER_NAMES)}]\u0640?(?: [{''.join(_LETTER_NAMES)}]\u0640?){{2}})"
_PLATE_DASH = r"(?: ?[-–—] ?| )"
_PLATE = re.compile(_PLATE_EDGE + _PLATE_LETTERS + f"(?:{_PLATE_DASH})?"
                    + r"([0-9٠-٩](?: ?[0-9٠-٩]){0,3})(?!\w|[ .,٫٬][0-9٠-٩])")
# The same plate written digits first, as text typed left to right puts it: three or four
# digits, then the three letters, which end at whitespace or closing punctuation and are
# not followed by another single letter other than the conjunction و.
_PLATE_DIGITS_FIRST = re.compile(_PLATE_EDGE + r"([0-9٠-٩](?: ?[0-9٠-٩]){2,3})" + _PLATE_DASH + _PLATE_LETTERS
                                 + r"(?![^\s)»\"\].,،؛؟!:])(?!\s+(?!و(?!\S))[\u0621-\u064A]\u0640?(?!\S))")
# The words that name a plate, with a proclitic and a possessive: لوحة, اللوحة, لوحتها, واللوحات.
_PLATE_WORD = r"(?<![\u0621-\u064A])[وفبل]?(?:ال)?لوح(?:ة|ه|ات|ت(?:ها|ه|ك|ي|كم|هم))"
# The plate's Latin row: three of the seventeen capitals the plate maps its letters to, in
# either case, and up to four digits, in either order, after a word that names a plate and at most one
# other word: ``اللوحة XTR 6477``, ``لوحة سيارتك 6477 XTR``.
_LATIN_PLATE_LETTERS = "[ABDEGHJKLNRSTUVXZabdeghjklnrstuvxz]{3}"
_LATIN_PLATE = re.compile(rf"({_PLATE_WORD}(?:\s+[\u0621-\u064A\u0640]+)?\s*:?\s*)"
                          rf"(?:({_LATIN_PLATE_LETTERS}){_PLATE_DASH}([0-9٠-٩](?: ?[0-9٠-٩]){{0,3}})"
                          rf"|([0-9٠-٩](?: ?[0-9٠-٩]){{0,3}}){_PLATE_DASH}({_LATIN_PLATE_LETTERS}))"
                          r"(?![A-Za-z0-9٠-٩]|[ .,٫٬][0-9٠-٩])")
# A single Arabic letter, or a tatweel, standing on its own right before a plate's letters:
# four letters, or letters spaced unevenly, are no plate, and the last three of them are
# not one either. The conjunction و is the exception, which joins two plates.
_LETTER_BEFORE = re.compile(_PLATE_EDGE + r"([\u0621-\u064A]\u0640?|\u0640)\s+$")
# normalize_asr reads plate letter names and Hijri month names from the tables above, which
# are defined after ASR_NORM_VERSION; they are folded into it here, so it moves with them.
ASR_NORM_VERSION = _rule_set(ASR_NORM_VERSION, _LETTER_NAMES, _HIJRI_MONTH_NAMES, _HIJRI_YEARS)


@dataclasses.dataclass(frozen=True)
class TtsNorm:
    """Which rules :func:`normalize_for_tts` applies, in the order they run.

    ``spoken_forms`` and ``canonical_unicode`` are on by default, which is what the
    G2P plugin runs. The rest are off. Those from ``speak_percent`` to
    ``space_fused_hundreds`` are rules a voice agent needs when it reads out prices,
    phone numbers and booking references. Such an agent turns all of them on, and
    ``spell_out_plates`` with them, with
    ``phone_regions=ARAB_PHONE_REGIONS`` and ``identifier_words=IDENTIFIER_WORDS``, and
    turns ``spoken_forms`` and ``canonical_unicode`` off, because the cardinals already
    speak its numbers.
    """
    #: Drop zero-width and bidirectional control characters.
    strip_controls: bool = False
    #: A licence plate written in Arabic script is read letter by letter by the letters'
    #: names and digit by digit: ``أ ب ج ١٢٣٤`` is ``ألف باء جيم واحد اثنين ثلاثة أربعة``.
    #: Left bare, the letters are spoken as a word (``س ع د`` as the name سعد) and the
    #: digits as one cardinal. A Saudi plate carries three letters from a set of
    #: seventeen, "There are only 17 Arabic letters used on the registration plates"
    #: (https://en.wikipedia.org/wiki/Vehicle_registration_plates_of_Saudi_Arabia),
    #: and prints ه with a tatweel, هـ, and "three letters and up to four numbers"; a
    #: personalised or older plate "may contain one, two or three numbers"
    #: (https://en.wikipedia.org/w/index.php?oldid=1352834674). A plate here is three
    #: single letters, each optionally followed by a tatweel, separated by one space, and
    #: then, after one space, a dash or nothing, one to four digits in either script, optionally
    #: spaced, not followed by a word character or by a separator and another digit. Three
    #: or four digits written first and the three letters after them are a plate too, read
    #: in the order written. ى is named ياء, the letter ي the plate prints without its
    #: dots. The plate's Latin row, three of the capitals the plate maps its letters to
    #: (A B J D R S X T E G K L Z N H U V), in either case, and up to four digits in either order, is read
    #: after a word that names a plate, ``اللوحة XTR 6477``: the capitals by the names of
    #: :func:`spelled_codes` and the digits one by one. The first letter starts the text or follows
    #: whitespace or opening punctuation: ``(أ ب ج ١٢٣٤)`` is a plate. Two letters
    #: are not one: ``ص ب 1234`` is a post office box. Any letter of
    #: :data:`_LETTER_NAMES` is taken, since running text writes the plate's ا as أ.
    #: Reading each letter by its name is the convention a speaker follows for a
    #: spelled sequence; the plate standard does not prescribe it. A single letter
    #: before a number is a label or a particle, not a plate: ``الباقة أ 1450 ريال``,
    #: ``و 1500 ريال``. Nor is a run of four letters or more, or letters spaced
    #: unevenly: a plate does not start right after another single letter or tatweel,
    #: except the conjunction و, so ``أ ب ج ١٢٣٤ و د ر س ٥٦٧٨`` is two plates. The digits
    #: take the words of a digit-by-digit reading, lect words included under
    #: ``dialect_numbers``. Arabic only; runs before the lexicon, so a term made only
    #: of digits, a model number such as ``530``, cannot take a plate's digits, and
    #: before every number and code rule.
    spell_out_plates: bool = False
    #: Read ``X5``-shaped codes character by character from :func:`spelled_codes`: a run of
    #: capitals and digits with at least one of each, not touching another letter or digit,
    #: or a run of two or more capitals with no vowel among them, which spells no word and
    #: is an initialism: ``BMW``, ``GMC``, ``MG``. A run of capitals that does spell a word
    #: is a word, and ``TOYOTA`` and ``LAND ROVER DEFENDER`` are left for the lexicon or
    #: the loanword path. A unit symbol of :data:`_CAPITALISED_UNITS` written after a
    #: number is the unit: ``50 KM`` is read as kilometres, as ``50 km`` is.
    #: A run of up to seven characters is a model code and every character takes the
    #: table's English name, so ``X5`` is ``إِكْسْ فَيْفْ``. A run of 8 to 17 characters with
    #: at least one digit is a vehicle identification number or a fragment of one: its
    #: letters take the table's names and its digits the Arabic words of a digit-by-digit
    #: reading, as a phone number or a booking reference is read, lect words included
    #: under ``dialect_numbers``. ISO 3779 fixes the VIN at 17 characters: "The VIN
    #: consists of 17 characters, and only uses capital letters (excluding I, O and Q)
    #: and digits (0-9)" (https://en.wikipedia.org/wiki/Vehicle_identification_number),
    #: so only capitals are read this way. The floor of eight is a choice, not the
    #: standard's: it takes the fragments an agent reads back, "the last eight are
    #: L457L680", and leaves every model code of seven characters or fewer as it was.
    #: A shorter run after a word that names the VIN, ``رقم الهيكل ينتهي بـ ABC1234`` or
    #: ``الشاصي``, is the end of one and is read as a VIN is. A whole VIN written with small
    #: letters is read in capitals, and a VIN written in groups, ``JTDKB20U7-93456789``, is
    #: joined: groups joined by hyphens when they make seventeen characters, and groups
    #: joined by hyphens or spaces after a word that names the VIN when they make eight to
    #: seventeen.
    spell_out_codes: bool = False
    #: ``4.5%`` becomes ``4.5 في المئة``, and the number is then spoken like any other.
    #: So does ``%4.5``, the sign written before its number, as right-to-left text often
    #: puts it.
    speak_percent: bool = False
    #: A number of up to four digits beside a Latin word, ``MG 5`` or ``7 Series``,
    #: belongs to the name and is kept from every number rule below. A number before a
    #: unit symbol, ``100 km`` or ``5 KG``, is a quantity and is not kept, and neither is
    #: one beside a currency code, ``500 SAR`` or ``SR 50``.
    keep_code_digits: bool = False
    #: Patterns of a phone number in running text; a match is read digit by digit.
    phone_shapes: Tuple[str, ...] = ()
    #: ISO 3166-1 alpha-2 regions whose numbering plans are recognised, from the plans
    #: bundled with arbtok (:data:`ARAB_PHONE_REGIONS` lists them). A run of 7 to 15
    #: digits in groups is read digit by digit when it is a valid number and says it is
    #: a phone number: it starts with ``+`` or ``00`` and a country code of the bundled
    #: plans, or with a region's three-digit country code and a mobile number, or with
    #: the region's trunk prefix (``0`` in most), or it is a toll-free, shared-cost or
    #: unified number of eight digits or more, or it follows one of
    #: ``identifier_words``. A run that carries its own evidence is read digit by digit
    #: whatever its length and whether or not the plans know it: one led by ``+`` (five
    #: digits or more, the ``+`` dropped), one led by ``00`` and a country code of the
    #: plans, one after an identifier word, one of nine digits or more that starts with a
    #: region's three-digit country code and a digit the region's mobile numbers start
    #: with, and one of 8 to 11 digits that starts with the three digits a region's
    #: toll-free, shared-cost or unified numbers start with and has a length the plan
    #: gives that type. A run shaped like a date is never read this way unless it
    #: starts with ``+`` or ``00``. Without that evidence a bare eight-digit number stays
    #: a quantity, because in the Gulf and the Maghreb a phone number and a price of
    #: that length cannot be told apart.
    phone_regions: Tuple[str, ...] = ()
    #: A run of ten or more digits is a reference and is read digit by digit, with a
    #: leading ``+`` dropped as :func:`_digit_by_digit` says. Ten unseparated digits are
    #: an order, account or policy number far more often than a quantity of billions. A
    #: run that ends in three zeros is a round quantity and is left to the cardinals,
    #: unless a ``+`` leads it; a number written with separators never forms a run.
    long_digit_runs: bool = False
    #: Patterns a bare digit run matches whole when it is a phone number. When any is
    #: given, a run written with a leading ``+`` is one too.
    phone_prefixes: Tuple[str, ...] = ()
    #: Words after which a digit run is a reference and is read digit by digit:
    #: ``الكود 4729``, ``برقم الحجز 3401``. One other word may stand between, and a
    #: colon may follow: ``الكود: 4729``.
    identifier_words: Tuple[str, ...] = ()
    #: Speak Arabic-Indic and ASCII numbers as cardinals here, ahead of
    #: ``spoken_forms``, so that the three flags below apply to them. A clock time is
    #: spoken as a time, not as two cardinals, whether or not ``spoken_forms`` is on. A
    #: whole number from 1 to 99 written directly after a rank noun is the ordinal that
    #: agrees with the noun: ``الطابق 3`` is ``الطابق الثالث`` and ``الفئة 5`` is
    #: ``الفئة الخامسة``. The nouns and their sources are in ``data/rank_ordinals.tsv``.
    #: A date written in digits, day, month and year as Arabic writes it or an ISO year
    #: first, is read as its day, its month by the name ``spoken_date`` gives it and its year:
    #: ``10/6/2026`` is ``عشرة يونيو ألفين وستة وعشرين``, where the cardinals alone would
    #: read three numbers and leave the slashes between them. A Hijri date, marked by هـ
    #: or ه or by a year from 1300 to 1599, takes the Hijri month's name and says its era
    #: as ``هجري``, and a م after a Gregorian year is said ``ميلادي``. A two-digit year is
    #: this century's, ``31/12/30`` being 2030: the dates an agent reads out are bookings
    #: and warranties. A year outside those ranges and 1900 to 2099, and a dotted run with a
    #: Hijri-range year and no era, a version number such as ``2.1.1400``, are left as
    #: written. A number from 3 to 10 written right before a plural whose singular is
    #: feminine takes its short form, ``5 سنوات`` being ``خمس سنوات`` and ``8 سيارات``
    #: ``ثماني سيارات``; the plurals and their sources are in
    #: ``data/feminine_counted_nouns.tsv``, and a value ``number_forms`` gives a word for
    #: keeps that word. Two hundred before ألف, مليون or مليار is in construct, ``مئتي ألف``.
    #: A number written against the Arabic word after it is read apart from the word:
    #: ``45,000ريال`` as ``45,000 ريال``.
    cardinal_numbers: bool = False
    #: Where a clock time is spoken, under ``cardinal_numbers`` or ``spoken_forms``, it is
    #: read the way Saudi speech says it rather than in chronologia's literary words:
    #: the hour as a cardinal, ``واحدة`` for one; a quarter past as ``وربع``, twenty past as
    #: ``وثلث`` and half past as ``ونص``; forty and fifty minutes counted back from the next
    #: hour, ``إلا ثلث`` and ``إلا عشرة``, since past a one-digit hour they would make one
    #: number with it, ``أربعة وأربعين`` being 44; any other minute as ``و`` and its
    #: cardinal, with ``دقيقة`` from eleven minutes up; and the part of the day by its
    #: common word where the text says the period: ``الصباح`` from 5 to 11, ``الظهر`` from
    #: 12 to 2, ``العصر`` from 3 to 5, ``المغرب`` at 6 and 7 and ``بالليل`` from 8 to 4.
    #: So ``9:30`` is ``الساعة تسعة ونص`` where the parser says ``الساعة التاسعة والنصف``,
    #: and ``14:00`` is ``الساعة اثنين الظهر`` where it says ``الساعة الثانية مساءً``.
    #: Forty-five minutes past stays past the hour, ``وخمسة وأربعين دقيقة``, as it is said.
    #: The numbers take the register ``oblique_numbers`` gives the cardinals and the lect's
    #: words under ``dialect_numbers``.
    colloquial_clock: bool = False
    #: A year from 2020 to 2099 among the numbers ``cardinal_numbers`` speaks is read the
    #: way Saudi speech says it, عشرين and then the number past two thousand: ``موديل 2026``
    #: is ``موديل عشرين ستة وعشرين`` where the cardinal is ``ألفين وستة وعشرين``, and 2020
    #: is ``عشرين عشرين``. A number is a year here when it follows a word that says so,
    #: سنة or موديل with a proclitic, the plural موديلات, عام when it is definite, carries a
    #: proclitic or follows a preposition (a bare عام after a noun is "general", ``مدير عام``), or a
    #: month name, ``15 يونيو 2026``; when it is the year of a date in digits,
    #: ``10/6/2026``; and when it is the second of two such years after a slash or a
    #: dash, ``موديل 2026/2027``, though a range crossing 2020 or 2099 leaves both years to the cardinals;
    #: a second year after و, ``موديل 2026 و 2025``, is read on its own, and a number
    #: before a currency or a unit, ``و 2050 كيلو``, is an amount. A year
    #: before 2020 keeps the cardinal, ``ألفين وخمسة عشر``, which is how it is said, and so
    #: does a bare four-digit number, which may as well be a price.
    colloquial_years: bool = False
    #: A kilometre written after a number in digits, as ``km`` in any case, ``km/h`` or the
    #: Arabic ``كم``, is said the way Saudi speech says it: ``كيلو``, and ``كيلو بالساعة`` for
    #: ``km/h``. Left alone, ``كم`` after a number reads as the word "how much" and ``km``
    #: reaches the synthesizer in Latin letters. Agents say ``كيلو`` for the kilometre where
    #: the written form is ``كيلومتر``. ``كم`` is the kilometre only before the end of the
    #: text, punctuation other than a question mark, or a word that follows a distance (من,
    #: في, بس, كل, و and the like), and not after a year or a Latin model name: before a
    #: question mark or a noun it asks, ``كامري 2024 كم؟``, ``عندي 3 كم سؤال``. A term in
    #: ``lexicon`` runs first and keeps its reading. Arabic only.
    colloquial_units: bool = False
    #: A number ``cardinal_numbers`` cannot speak is left as written and the rest of
    #: the text is still read, where otherwise the error is raised. For a caller that
    #: must say something: one odd number should not cost the whole sentence.
    leave_unspeakable_numbers: bool = False
    #: Cardinals in the oblique case, the one connected speech uses.
    oblique_numbers: bool = False
    #: In the cardinals ``cardinal_numbers`` speaks, ``ثلاثمئة`` becomes ``ثلاث مئة``: a
    #: synthesizer keeps the spaced form and garbles the fused one. Number words the
    #: author wrote are left as written.
    space_fused_hundreds: bool = False
    #: The cardinals and the digit-by-digit readings take the words of the lect ``lang``
    #: names, asked of the number parser under that lect's ISO 639-3 code: Jidda and
    #: Cairo do not say 15 alike. With no lect in the tag, or none the parser has
    #: cited words for, the words are the literary ones. Runs before
    #: ``space_fused_hundreds``. Speaks numbers as cardinals, as ``cardinal_numbers`` does.
    dialect_numbers: bool = False
    #: Your own words for values, ``{100: "مية"}``, laid over the lect's, or used
    #: alone when ``dialect_numbers`` is off. Set with :meth:`with_number_forms`.
    #: Speaks numbers as cardinals, as ``cardinal_numbers`` does.
    number_forms: Tuple[Tuple[int, str], ...] = ()
    #: Your own words for the twelve months, January first, said wherever a month name is
    #: written: ``("يناير", "فبراير", "مارتش", "أبريل", "مي", "جون", "جولاي", "أوقست",
    #: "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر")`` reads ``15 يونيو`` as ``15 جون``, the
    #: English names Gulf speech uses for March to August. A name is found in the spellings
    #: chronologia writes and their common variants, with a proclitic attached; مارس
    #: only next to a number, after شهر or joined to another month name, ``من مارس إلى
    #: مايو``, since it is also a verb. A date written in digits that the cardinals read is
    #: named before this rule runs, so its month takes the caller's word too; a date that
    #: ``spoken_forms`` alone reads is named after it, in text2spoken's words, and keeps
    #: them. Arabic only.
    month_names: Tuple[str, ...] = ()
    #: Dates, times, numbers and units as words in ``lang``. Arabic reads through
    #: text2spoken, in the lect of ``lang`` and, under ``dialect_numbers``, in the
    #: colloquial register; arbtok.util reads the digits of a lect written in Latin script.
    spoken_forms: bool = True
    #: Tatweel dropped, NFC, shadda ordered before its vowel, the spellings of مائة settled.
    canonical_unicode: bool = True
    #: A whitespace-separated word of two or three Arabic letters (U+0621-U+064A) and
    #: nothing else but a tatweel is a false start, and is dropped with the whitespace
    #: after it, where the word that follows begins with the same letters: ``الـ
    #: السيارة`` becomes ``السيارة``. On held-out SADA rows scored by the aligner's
    #: phone head, the audio fits better without such a fragment on 8 of the 9 held-out
    #: rows that carry one (mean +8.4 log-likelihood, 95% interval +3.8 to +13.2, sign test
    #: p = 0.039), while dropping a real two- or three-letter word the same way cost 5.4
    #: over 600 rows. A fragment with no restart ahead of it was not shown to fit better and
    #: is kept. A one-letter fragment is kept too: its restart rows gain 1.75 with a sign
    #: test at 0.109, the head cannot tell a dropped one-letter word from a spoken one, and
    #: a one-letter fragment before a word starting with the same letter is also how a
    #: detached clitic is written (الزواج بـ بنت is the preposition).
    #: Arabic only; runs right after the lexicon, before any number or code rule can
    #: read the fragment, and before ``canonical_unicode`` drops the tatweel itself.
    drop_false_starts: bool = True
    #: The output is written in the orthography speech-recognition transcripts use, the
    #: one a voice trained on such transcripts read in training: no harakat, tatweel or
    #: Quranic annotation marks, alef without its hamza (أ, إ, آ and ٱ are ا, and so is an
    #: alef written with a combining madda or hamza) and ڤ as ف. A dagger alef, a long a,
    #: is written ا, ``الكتٰب`` being ``الكتاب`` and ``الصلوٰة`` ``الصلاة``, except where the
    #: standard spelling leaves it out, ``هٰذا`` being ``هذا``. A reading arbtok writes
    #: pointed, a spelled code's ``بِي إِمْ دَبَلْيُو``, is written ``بي ام دبليو``, and the
    #: number words ``ألف`` and ``أربعة`` are ``الف`` and ``اربعة``. ة, ى, ؤ and ئ are kept,
    #: written composed or decomposed. The last rule to run, over the whole text.
    plain_orthography: bool = False
    #: Terms and the way each is said, set with :meth:`with_lexicon`; applied before
    #: every rule but ``strip_controls`` and ``spell_out_plates``.
    lexicon: Tuple[Tuple[str, str], ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "lexicon", _as_lexicon(self.lexicon))
        object.__setattr__(self, "number_forms", _as_number_forms(self.number_forms))
        for name in ("phone_shapes", "phone_regions", "phone_prefixes", "identifier_words", "month_names"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        if self.month_names and (len(self.month_names) != 12
                                 or not all(isinstance(w, str) and w.strip() for w in self.month_names)):
            raise ValueError(f"month_names holds a word for each of the twelve months, not {self.month_names!r}")

    def with_lexicon(self, lexicon: Mapping[str, str]) -> "TtsNorm":
        """This config with ``lexicon``, a mapping from a term to its spoken form."""
        return dataclasses.replace(self, lexicon=_as_lexicon(lexicon))

    def with_number_forms(self, forms: Mapping[int, str]) -> "TtsNorm":
        """This config with ``forms``, a mapping from a value to the word said for it."""
        return dataclasses.replace(self, number_forms=_as_number_forms(forms))

    def describe(self) -> str:
        """A stable string naming the rule set, what is on, and the lexicon by content."""
        on = [f.name if getattr(self, f.name) is True
              else f"{f.name}={hashlib.sha256(repr(getattr(self, f.name)).encode()).hexdigest()[:8]}"
              for f in dataclasses.fields(self) if getattr(self, f.name) and f.name != "lexicon"]
        # ``dialect_numbers`` takes its words from the parser as the cardinals do, so
        # the parser is named for it too: it is what identifies the words a run used.
        speaks = self.cardinal_numbers or self.spoken_forms or self.dialect_numbers
        return (f"arbtok-tts-norm {TTS_NORM_VERSION}: {','.join(on) or 'none'}"
                + _describe_lexicon(self.lexicon) + (_describe_phone_plans() if self.phone_regions else "")
                + (_describe_package("numtag") if speaks else ""))


_ANY_DIGIT = re.compile("[0-9٠-٩۰-۹]")
#: What arbtok.util reads after text2spoken: a digit, or a percent sign with no number.
_LEFT_FOR_UTIL = re.compile("[0-9٠-٩۰-۹%٪]")


#: Names the rule set of :func:`normalize_for_tts`, computed the way
#: :data:`ASR_NORM_VERSION` is. It covers the rules and their patterns. What a config
#: carries as values is configuration and is outside it: :data:`ARAB_PHONE_REGIONS`,
#: :data:`IDENTIFIER_WORDS` and a lexicon are named by
#: :meth:`TtsNorm.describe`, each by a digest. A record that must distinguish two runs
#: keeps the ``describe()`` string, not the version alone.
TTS_NORM_VERSION = _rule_set([f.name for f in dataclasses.fields(TtsNorm)], _CONTROLS, _CODE, _VIN,
                             _NUMBER_BEFORE, _CAPITALISED_UNITS, _GLUED_UNIT, _MIXED_CODE, _DIGIT_WORDS,
                             _FUSED_HUNDREDS, _PERCENT, _LONG_RUN, _CODE_DIGITS, _DIGIT_RUN, _WESTERN_NUMBER,
                             _EASTERN_NUMBER, _PROCLITIC, _LATIN_RUN_EDGE, _PHONE_CANDIDATE, _CLOCK, _ARABIC_MARKERS,
                             _FEMININE_COUNTED, _CONSTRUCT_HUNDREDS, _NUMBER_AGAINST_WORD,
                             _RANK_NOUNS, _RANK_NUMBER, _PHONE_EVIDENCE, _FALSE_START, _LETTER_NAMES, _PLATE,
                             _PLATE_EDGE, _LETTER_BEFORE, _PLATE_DIGITS_FIRST, _LATIN_PLATE, _SMALL_VIN, _GROUPED_VIN,
                             _VIN_WORD, _SPACED_CODE, _HYPHENATED_CODE, _CURRENCY_ABBREVIATIONS,
                             _PLAIN_MARKS, _PLAIN_HAMZA_ON_ALEF, _PLAIN_COMPOSED, _PLAIN_STRAY_HAMZA, _PLAIN_LETTERS,
                             _PERCENT_SIGN_FIRST, _LATIN_WORD_BEFORE, _LATIN_WORD_AFTER, _RIYAL_SIGN,
                             _DAGGER_WORD, tuple(sorted(_DAGGER_SILENT)),
                             _NUMERIC_DATE, _MONTH_NAMES, _HIJRI_MONTH_NAMES, _GREGORIAN_YEARS, _HIJRI_YEARS,
                             _YEAR, _KILOMETRE_SYMBOL, _AFTER_LATIN_WORD, _AFTER_KILOMETRE, _YEAR_DIGITS, _PO_BOX,
                             _AMOUNT_AFTER, _IDENTIFIER_GAP,
                             _WRITTEN_MONTH, _MARCH_BEFORE, _MARCH_AFTER,
                             _TATWEEL_BEFORE_LATIN, _SMALL_LETTER_CODE, _SMALL_SUFFIX_CODE, _READING_DIGITS,
                             _ANY_DIGIT, _LEFT_FOR_UTIL,
                             tuple(sorted(_not_code_letters("ar"))),
                             tuple(sorted(spelled_codes("ar").items())))
_PLUGIN_DEFAULT = TtsNorm()


@functools.lru_cache(maxsize=None)
def _tts_patterns(config: TtsNorm):
    phones = re.compile(r"(?<![0-9])(?:" + "|".join(config.phone_shapes) + ")") if config.phone_shapes else None
    prefixes = re.compile("|".join(f"(?:{p})" for p in config.phone_prefixes)) if config.phone_prefixes else None
    context = re.compile(r"(?:^|[\s\W])" + _PROCLITIC + r"(?:"
                         + "|".join(re.escape(w) for w in config.identifier_words)
                         + ")" + _IDENTIFIER_GAP, re.IGNORECASE) if config.identifier_words else None
    return phones, prefixes, context


_PHONE_PLANS = Path(__file__).parent / "data" / "phone_plans.json"
# Number types whose leading digits say what they are, so that one is read without a
# trunk prefix or a word before it: 800 and 920 in Saudi Arabia.
_MARKED_TYPES = ("toll_free", "shared_cost", "uan")


@functools.lru_cache(maxsize=None)
def _phone_plans():
    """The bundled numbering plans: each region's country code, trunk prefix and, for
    each number type, the compiled pattern and the lengths a national number has."""
    import json
    regions = json.loads(_PHONE_PLANS.read_text(encoding="utf-8"))["regions"]
    return {region: (plan["country_code"], plan["national_prefix"],
                     {kind: (re.compile(t["national_number_pattern"]), frozenset(t["possible_lengths"]))
                      for kind, t in plan["types"].items()})
            for region, plan in regions.items()}


@functools.lru_cache(maxsize=None)
def _plan_starts():
    """For each region and number type of the bundled plans, the digits a number of that
    type starts with and the lengths it has after each: its first digit, and for the
    toll-free, shared-cost and unified types also its first three digits. The build
    script reads them from the type's pattern."""
    import json
    regions = json.loads(_PHONE_PLANS.read_text(encoding="utf-8"))["regions"]
    return {region: {kind: ({lead: frozenset(counts) for lead, counts in t["leading_digits"].items()},
                            {lead: frozenset(counts) for lead, counts in t.get("leading_three_digits", {}).items()})
                     for kind, t in plan["types"].items()}
            for region, plan in regions.items()}


@functools.lru_cache(maxsize=None)
def _mobile_leads(region: str) -> frozenset:
    """The digits a mobile number of ``region`` can start with."""
    types = _plan_starts()[region]
    return frozenset(types["mobile"][0]) if "mobile" in types else frozenset()


@functools.lru_cache(maxsize=None)
def _marked_leads(region: str) -> Dict[str, frozenset]:
    """The first three digits of the toll-free, shared-cost and unified numbers of
    ``region``, each with the lengths a number of that type that starts with them has:
    800 at ten digits and 920 at nine in Saudi Arabia. A type whose pattern fixes fewer
    than its first three digits is left out, since those are the first digits of too
    many quantities."""
    out: Dict[str, frozenset] = {}
    for kind in _MARKED_TYPES:
        if kind not in _plan_starts()[region]:
            continue
        one, three = _plan_starts()[region][kind]
        if len(three) == len(one):
            for head, counts in three.items():
                out[head] = out.get(head, frozenset()) | counts
    return out


def _number_types(nsn: str, region: str):
    """The types of ``region`` that ``nsn``, a national significant number, is valid as."""
    return [kind for kind, (pattern, lengths) in _phone_plans()[region][2].items()
            if len(nsn) in lengths and pattern.fullmatch(nsn)]


def _is_date(groups) -> bool:
    """Whether the first groups of a run are a date: day and month in either order and
    then a year, or a four-digit year and then month and day. A two-digit year counts
    only when nothing follows it, since grouped phone numbers are written in pairs."""
    if len(groups) < 3:
        return False
    a, b, c = groups[:3]

    def day_month(x, y):
        return len(x) <= 2 and len(y) <= 2 and (1 <= int(x) <= 31 and 1 <= int(y) <= 12
                                                or 1 <= int(x) <= 12 and 1 <= int(y) <= 31)
    if day_month(a, b) and (len(c) == 4 or len(c) == 2 and len(groups) == 3):
        return True
    return len(a) == 4 and day_month(c, b)


def _is_phone_number(run: str, before: str, regions: Tuple[str, ...], context) -> bool:
    """Whether ``run``, a digit run written with its separators, is a valid number that
    says it is a phone number; ``before`` is the text ahead of it.

    A number written with ``+`` or ``00`` names its country, and is valid when the rest
    is a number of that country in the bundled plans. Without them it is read in the
    plans of ``regions``: after a three-digit country code, as a mobile number; after
    the region's trunk prefix; or bare, as a toll-free, shared-cost or unified number of
    eight digits or more, or as any number when an identifier word stands before it.
    """
    plans = _phone_plans()
    groups = [g.translate(_EASTERN_DIGITS) for g in _PHONE_GROUP.findall(run)]
    digits = "".join(groups)
    if not 7 <= len(digits) <= _LONGEST_NUMBER:
        return False
    if run.startswith("+") or digits.startswith("00"):
        digits = digits if run.startswith("+") else digits[2:]
        return any(digits.startswith(str(code)) and _number_types(digits[len(str(code)):], region)
                   for region, (code, _, _) in plans.items())
    if _is_date(groups):
        return False
    after_word = bool(context and context.search(before))
    for region in regions:
        code, trunk, _ = plans[region]
        code = str(code)
        if len(code) == 3 and digits.startswith(code) and "mobile" in _number_types(digits[3:], region):
            return True
        if trunk and digits.startswith(trunk) and _number_types(digits[len(trunk):], region):
            return True
        kinds = _number_types(digits, region)
        if kinds and (after_word or len(digits) >= 8 and set(kinds) & set(_MARKED_TYPES)):
            return True
    return False


def _says_it_is_a_phone_number(run: str, before: str, regions: Tuple[str, ...], context) -> bool:
    """Whether ``run`` says it is a phone number whether or not the plans know it as a
    valid one; ``before`` is the text ahead of it.

    A run led by ``+`` does: nobody writes ``+`` before a quantity. So does one led by
    ``00`` and a country code of the plans, and one of seven digits or more after an
    identifier word; a shorter one there is read by ``identifier_words`` itself. A bare
    run does when it starts with a three-digit country code of ``regions`` and a digit
    that region's mobile numbers start with and has nine digits or more, or when it
    starts with the leading digits of a toll-free, shared-cost or unified number of
    ``regions`` and has a length the plan gives that type. A run shaped like a date is
    none of the bare ones.
    """
    plans = _phone_plans()
    groups = [g.translate(_EASTERN_DIGITS) for g in _PHONE_GROUP.findall(run)]
    digits = "".join(groups)
    shortest = _PHONE_EVIDENCE["international"]
    if len(digits) > _LONGEST_NUMBER:
        return False
    if run.startswith("+"):
        return len(digits) >= shortest
    if digits.startswith("00"):
        return len(digits) - 2 >= shortest and any(digits[2:].startswith(str(code)) for code, _, _ in plans.values())
    if len(digits) < 7 or _is_date(groups):
        return False
    if context and context.search(before):
        return True
    low, high = _PHONE_EVIDENCE["marked_lengths"]
    for region in regions:
        code = str(plans[region][0])
        if (len(code) == 3 and len(digits) >= _PHONE_EVIDENCE["country_code_and_mobile"]
                and digits.startswith(code) and digits[3:4] in _mobile_leads(region)):
            return True
        marked = _marked_leads(region).get(digits[:3], ())
        if low <= len(digits) <= high and len(digits) in marked:
            return True
    return False


def _read_phone_numbers(text: str, regions: Tuple[str, ...], context, forms: Mapping[int, str]) -> str:
    """Every phone number of ``regions`` in ``text`` read digit by digit. A run of groups
    that is not one whole may be one up to a group before its end, ``0100 123 4567 3``.
    The longest valid number is taken first, and only without one the longest run that
    says it is a phone number, so a count written after a number is not read with it."""
    out, last = [], 0
    for m in _PHONE_CANDIDATE.finditer(text):
        ends = [g.end() for g in _PHONE_GROUP.finditer(m.group(0))]
        before = text[:m.start()]
        end = next((end for test in (_is_phone_number, _says_it_is_a_phone_number) for end in reversed(ends)
                    if test(m.group(0)[:end], before, regions, context)), None)
        if end is not None:
            out += [text[last:m.start()], _digit_by_digit(m.group(0)[:end], forms)]
            last = m.start() + end
    return "".join(out) + text[last:]


def _number_case(config: TtsNorm) -> str:
    """The register numtag speaks a number in. It is always stated: a lect's own
    default register is the oblique, and the register here is ``oblique_numbers``'s
    to decide whatever ``lang`` says."""
    return "genitive" if config.oblique_numbers else "nominative"


#: The spellings asked of numtag: ثلاثمئة in one word, which ``space_fused_hundreds``
#: reads, and تريليون. Hijazi also takes ``colloquial``, تلاتة for ثلاثة: the consonants
#: of the transliteration of Omar 1975, Saudi Arabic: Urban Hijazi Dialect.
_ARABIC_SPELLINGS = ("joined", "yaa")


@functools.lru_cache(maxsize=128)
def _arabic_words(lang: str) -> Tuple[str, Optional[str], Dict[str, object]]:
    """The tag numtag spells an Arabic ``lang`` under, the case of its numbers, and the
    spelling options. Cached: ``capabilities`` reads the lexicon at each call."""
    from numtag import capabilities
    words = capabilities(lang)
    # numtag has no words for Cypriot Maronite and Juba Arabic
    own = words["lang"] if words["writer"] else "ar"
    case = "genitive" if own == "ar" and lang.split("-")[0] not in ("ar", "arb") else None
    variant = (("colloquial",) if own == "acw" else ()) + _ARABIC_SPELLINGS
    return lang if words["writer"] else "ar", case, {"variant": variant, "decimal_word": "فاصلة"}


#: The languages whose RBNF decimals are a numerator over a power of ten, with the word
#: behind the whole number and the rule set of the power: "екі бүтін оннан бес".
_RBNF_DECIMALS = {"kk": ("бүтін", "fractions"), "ky": ("бүтүн", "z-spellout-fraction")}


@functools.lru_cache(maxsize=128)
def _rbnf_locale(lang: str) -> str:
    """The locale of the RBNF rules for ``lang``, or for the closest language with rules:
    Quechua for Cusco Quechua, Estonian for Võro, ``zh_Hant`` for Taiwan."""
    from linguatag import closest_lang
    from unicode_rbnf import RbnfEngine
    return closest_lang(lang, sorted(RbnfEngine.get_supported_languages())) or lang.split("-")[0]


@functools.lru_cache(maxsize=32)
def _rbnf_engine(locale: str):
    from unicode_rbnf import RbnfEngine
    return RbnfEngine.for_language(locale)


def _rbnf_number(value, lang: str) -> str:
    """``value``, an int or a Decimal, in the words of the Unicode RBNF rules, the decimals
    rounded to three places."""
    locale = _rbnf_locale(lang)
    engine = _rbnf_engine(locale)

    def words(number, *rules: str) -> str:
        return engine.format_number(number, ruleset_names=list(rules) or None).text

    value = round(value, 3) if isinstance(value, Decimal) else value
    if value == int(value):
        return words(int(value))
    if value < 0:  # the rules drop the decimals behind a sign
        return words(-1).replace(words(1), _rbnf_number(-value, lang), 1)
    decimals = _RBNF_DECIMALS.get(locale)
    if decimals is None:
        return words(float(value))
    whole, digits = f"{value:f}".rstrip("0").split(".")
    power = words(10 ** len(digits), decimals[1]).removesuffix(words(1))
    return f"{words(int(whole))} {decimals[0]} {power}{words(int(digits))}"


def spoken_number(value, lang: str, case: Optional[str] = None, gender: Optional[str] = None) -> str:
    """``value``, a number or a digit string such as "-2.5" or "3/4", in the words of
    ``lang``. A lect that numtag has no words for takes the oblique of the literary words, as
    every vernacular does. A number past the range of numtag is read digit by digit, and a
    fraction past it raises ``OutOfRangeError``. A language with no numtag lexicon, the
    decimals that numtag has no word for, and the numbers of Chinese in traditional
    characters, which numtag writes in simplified ones, take the Unicode RBNF rules."""
    from numtag import OutOfRangeError, UnsupportedFormError, UnsupportedLanguageError, spell
    options = {}
    if is_arabic_lang(lang):
        lang, default_case, options = _arabic_words(lang)
        case = case or default_case
    elif not isinstance(value, str) and _rbnf_locale(lang) == "zh_Hant":
        return _rbnf_number(value, lang)
    try:
        return spell(value, lang, case=case, gender=gender, first=True, **options)[0].text
    except OutOfRangeError:
        written = value if isinstance(value, str) else f"{Decimal(value):f}"
        digits = re.fullmatch(r"(-?\d)(\d+)(\d(?:\.(\d+))?)", written)
        if digits is None:
            raise
        # The first digit carries the sign and the last one the decimals.
        first, middle, last, decimals = digits.groups()
        return " ".join([spell(digit, lang, case=case, first=True, **options)[0].text for digit in (first, *middle)]
                        + [spell(last, lang, case=case, first=True, decimals="digits" if decimals else None,
                                 places=len(decimals) if decimals else None, **options)[0].text])
    except UnsupportedFormError:  # a subclass of UnsupportedLanguageError
        if not isinstance(value, Decimal) or _rbnf_locale(lang) not in ("ja", "zh", "kk"):
            raise
        return _rbnf_number(value, lang)
    except UnsupportedLanguageError:
        if isinstance(value, str):
            raise
        return _rbnf_number(value, lang)


@functools.lru_cache(maxsize=64)
def _number_lang(lang: str, config: TtsNorm) -> str:
    """The code numtag is asked to speak a number under: the ISO 639-3 code of the
    lect ``lang`` names, when a lect's own words are wanted, and ``ar``, the literary
    words, for any other Arabic tag. A lect numtag has no cited words for keeps the
    literary ones, Najdi among them, and so does one it does not serve, Hassaniya."""
    if not config.dialect_numbers:
        return "ar" if is_arabic_lang(lang) else lang
    from arbtok.dialects import lect_code
    import numtag
    code = lect_code(lang) or lang
    try:
        own = numtag.capabilities(code)["forms"]["cardinal"]["default_case"]
    except KeyError:
        return "ar"
    return code if own else "ar"


@functools.lru_cache(maxsize=64)
def _lect_forms(lang: str, config: TtsNorm):
    """The caller's own words for values, and the pattern that finds the word numtag
    said for each inside a cardinal it composed. That word is asked of numtag, in the
    code and the case this call speaks, so a form is keyed by value and never by a
    spelling."""
    forms = dict(config.number_forms)
    if not forms:
        return forms, None, {}
    spoken, case = _number_lang(lang, config), _number_case(config)
    said = {spoken_number(value, spoken, case): word for value, word in forms.items()}
    # A count before a scale word can take a form of its own, the construct: numtag says
    # 200,000 as مئتي ألف, not مئتين ألف. That form is asked of numtag too, as the words
    # before ألف in the value times a thousand, and gets the caller's word as well.
    thousand = spoken_number(1000, spoken, case)
    for value, word in forms.items():
        if 11 <= value <= 999:
            counted = spoken_number(value * 1000, spoken, case)
            if counted.endswith(" " + thousand):
                said.setdefault(counted[:-len(thousand) - 1], word)
    pattern = re.compile(r"(?<!\S)(و?)(" + "|".join(re.escape(w) for w in sorted(said, key=len, reverse=True))
                         + r")(?!\S)")
    return forms, pattern, said


@functools.lru_cache(maxsize=64)
def _digit_forms(lang: str, config: TtsNorm) -> Dict[int, str]:
    """The word a digit read on its own takes where it is not :data:`_DIGIT_WORDS`: the
    lect's own, where the lect says that digit differently from the literary reading,
    and the caller's over it. ``ar`` is the macrolanguage and reads the literary words,
    which is the comparison."""
    forms: Dict[int, str] = {}
    if config.dialect_numbers:
        spoken, case = _number_lang(lang, config), _number_case(config)
        for digit in range(10):
            word = spoken_number(digit, spoken, case)
            if word != spoken_number(digit, "ar", case):
                forms[digit] = word
    forms.update(config.number_forms)
    return forms


def _round_quantity(run: str) -> bool:
    """A run with no leading ``+`` that ends in three zeros, in either digit script."""
    return not run.startswith("+") and run.translate(_EASTERN_DIGITS).endswith("000")


def _digit_by_digit(run: str, forms: Mapping[int, str] = {}) -> str:
    """``run`` read one digit at a time, in the lect's words where ``forms`` has them.

    Everything that is not a digit is dropped: the spaces and hyphens of a grouped
    number, and a leading ``+``. The ``+`` is not spoken because the country code after
    it already says the number is international, and a word for it would differ by lect
    (زائد, بلس) where the digits do not. Every rule that reads a number this way takes a
    leading ``+`` into its match, so that no rule leaves the sign in the text.
    """
    return " ".join(forms.get(int(d), _DIGIT_WORDS[d]) for d in run.translate(_EASTERN_DIGITS) if d in _DIGIT_WORDS)


def _cardinal(number: str, lang: str, config: TtsNorm, feminine_noun: bool = False) -> str:
    """``number`` in words. ``feminine_noun`` says a plural whose singular is feminine follows
    it, so a number from 3 to 10 takes its short form, and eight its construct ثماني."""
    value = Decimal(number) if "." in number else int(number)
    short = feminine_noun and isinstance(value, int) and 3 <= value <= 10
    # The short forms are the literary words in every lect.
    words = spoken_number(value, "ar" if short else _number_lang(lang, config), _number_case(config),
                          "feminine" if short else None)
    if short and words == "ثمان":
        words = "ثماني"
    forms, pattern, said = _lect_forms(lang, config)
    if isinstance(value, int) and value in forms:
        words = forms[value]
    elif pattern:
        words = pattern.sub(lambda m: m.group(1) + said[m.group(2)], words)
    words = _CONSTRUCT_HUNDREDS.sub(lambda m: m.group(1) + ("ي" if m.group(2) == "ين" else "ا"), words)
    if config.space_fused_hundreds:
        words = _FUSED_HUNDREDS_RE.sub(lambda m: _FUSED_HUNDREDS[m.group(0)], words)
    return words


# The common word for the part of the day an hour of the 24-hour clock falls in, from
# the hour it starts at; an hour before the first is still the night.
_DAY_PARTS = ((5, "الصباح"), (12, "الظهر"), (15, "العصر"), (18, "المغرب"), (20, "بالليل"))


def _colloquial_clock(hour: int, minute: int, period: bool, lang: str, config: TtsNorm) -> str:
    """``hour:minute`` as :attr:`TtsNorm.colloquial_clock` reads it, with the part of the
    day after it when ``period`` asks for one."""
    # forty and fifty minutes count back from the next hour: past a one-digit hour they
    # would make one number with it, "أربعة وأربعين" being 44
    back = minute in (40, 50)
    twelve = (hour + back) % 12 or 12
    words = ["الساعة", "واحدة" if twelve == 1 else _cardinal(str(twelve), lang, config)]
    if minute == 15:
        words.append("وربع")
    elif minute == 20:
        words.append("وثلث")
    elif minute == 30:
        words.append("ونص")
    elif minute == 40:
        words.append("إلا ثلث")
    elif minute == 50:
        words.append("إلا " + _cardinal("10", lang, config))
    elif minute == 1:
        words.append("ودقيقة")
    elif minute == 2:
        words.append("ودقيقتين" if config.oblique_numbers else "ودقيقتان")
    elif minute:
        words.append("و" + _cardinal(str(minute), lang, config) + (" دقيقة" if minute > 10 else ""))
    if period:
        words.append(next((word for start, word in reversed(_DAY_PARTS) if hour >= start), _DAY_PARTS[-1][1]))
    return " ".join(words)


def _spoken_clock(m: re.Match, lang: str, config: TtsNorm) -> Optional[str]:
    """The words of the clock time ``m`` matched, from chronologia's ``spoken_time``,
    or None when the match is no clock time. ``spoken_time`` gives the period word when
    it is asked for one, and it is asked when the text writes "am" or "pm" and for an
    hour the 12-hour clock does not have. Under ``colloquial_clock`` the words are
    :func:`_colloquial_clock`'s, asked for the period in the same cases."""
    if m["sep"] == "." and _AMOUNT_AFTER.match(m.string, m.end()):
        return None
    hour = int(m["hour"].translate(_EASTERN_DIGITS))
    minute = int(m["minute"].translate(_EASTERN_DIGITS)) if m["minute"] else 0
    marker = m["marker"].lower() if m["marker"] else None
    if m["arabic_marker"]:
        if m["minute"] is None and m["saa"] is None:
            return None
        # on an hour the 12-hour clock does not have, the mark only repeats the period
        marker = _ARABIC_MARKERS[m["arabic_marker"]] if 1 <= hour <= 12 else None
    if marker is None and m["minute"] is None and m["saa"] is None:
        return None
    if minute > 59 or hour > 23 or (marker and not 1 <= hour <= 12):
        return None
    if marker == "pm" and hour < 12:
        hour += 12
    elif marker == "am" and hour == 12:
        hour = 0
    period = bool(marker) or hour == 0 or hour > 12
    if config.colloquial_clock:
        return _colloquial_clock(hour, minute, period, lang, config)
    if not (m["marker"] or m["arabic_marker"]):
        spoken = _text2spoken(f"الساعة {hour}:{minute:02d}", _text2spoken_tag(lang) or "ar", config)
        if not _ANY_DIGIT.search(spoken):
            return spoken
    # text2spoken reads a time only after الساعة, so the time is read with it. It leaves am
    # and pm after a time as written, and one o'clock, 13:00 to 13:59, 0:00 to 0:59 and
    # 12:45, a limit its Arabic page lists; spoken_time reads those, and every period mark.
    # TODO(text2spoken issue: CLOCK_NEEDS_WORD)
    # TODO(text2spoken issue: CLOCK_SPELLING_OR_DOT) https://github.com/TigreGotico/text2spoken/issues/368
    # TODO(text2spoken issue: CLOCK_PERIOD_MARK) https://github.com/TigreGotico/text2spoken/issues/333
    # TODO(text2spoken issue: CLOCK_DOCUMENTED_GAP)
    from chronologia.spoken import spoken_time
    return spoken_time("ar", hour, minute, clock="12h", style="phrase", period=period)


def _rank_ordinal(m: re.Match, config: TtsNorm) -> str:
    """The rank noun ``m`` matched with the number after it said as an ordinal agreeing
    with the noun, or the match unchanged when the noun has no article or the number is
    0. Ordinals show case only in the tens, which take the
    register ``oblique_numbers`` gives the cardinals: genitive or nominative."""
    proclitic, noun, gap, number = m.groups()
    value = int(number.translate(_EASTERN_DIGITS))
    if not proclitic.endswith(("ال", "لل")) or value == 0:
        return m.group(0)
    from numtag import spell
    ordinal = spell(value, "ar", form="ordinal", gender=_RANK_NOUNS[noun],
                    case="genitive" if config.oblique_numbers else "nominative", first=True)[0].text
    return proclitic + noun + gap + ordinal


def _spoken_date(m: re.Match, lang: str, config: TtsNorm, hold) -> str:
    """The date ``m`` matched as its day, its month by name and its year, the day and the
    year spoken as cardinals and held from every later rule; the match unchanged when it is
    no date of a year in :data:`_GREGORIAN_YEARS` or :data:`_HIJRI_YEARS`. A Hijri date
    takes the Hijri month's name. An era written after the year is said: هـ and ه as هجري,
    م as ميلادي. A two-digit year is this century's: the dates a voice agent reads out are
    bookings, deliveries and warranties, ahead rather than behind. A date written with dots
    and a year of the Hijri range but no era is a version number, ``2.1.1400``, and is left
    as written."""
    if m["iso_year"]:
        year, month, day = m["iso_year"], m["iso_month"], m["iso_day"]
    else:
        year, month, day = m["year"], m["month"], m["day"]
    written = len(year)
    year, month, day = (int(part.translate(_EASTERN_DIGITS)) for part in (year, month, day))
    if written == 2:
        year += 2000
    era = (m["era"] or "").strip()
    dotted = "." in (m["sep"], m["iso_sep"])
    if era in ("هـ", "ه") or (year in _HIJRI_YEARS and not era):
        if not (year in _HIJRI_YEARS and 1 <= month <= 12 and 1 <= day <= 30) or (dotted and not era):
            return m.group(0)
        name, after = _HIJRI_MONTH_NAMES[month - 1], " هجري" if era else ""
    else:
        if year not in _GREGORIAN_YEARS:
            return m.group(0)
        try:
            datetime.date(year, month, day)
        except ValueError:
            return m.group(0)
        name, after = _MONTH_NAMES[month - 1], " ميلادي" if era else ""
        if config.colloquial_years and 2020 <= year <= 2099:
            return (f"{hold(_cardinal(str(day), lang, config))} {name} "
                    f"{hold(_colloquial_year(str(year), lang, config))}{after}")
    return f"{hold(_cardinal(str(day), lang, config))} {name} {hold(_cardinal(str(year), lang, config))}{after}"


def _colloquial_year(year: str, lang: str, config: TtsNorm) -> str:
    """``year`` as :attr:`TtsNorm.colloquial_years` reads it, or as written when it is
    outside 2020 to 2099, for the cardinals to read."""
    value = int(year.translate(_EASTERN_DIGITS))
    if not 2020 <= value <= 2099:
        return year
    return _cardinal("20", lang, config) + " " + _cardinal(str(value - 2000), lang, config)


def _colloquial_years(m: re.Match, lang: str, config: TtsNorm) -> str:
    """The year ``m`` matched, and the second of a range when there is one, as
    :attr:`TtsNorm.colloquial_years` reads them. A range is read in one register: both
    years colloquially when both lie from 2020 to 2099, else both left for the cardinals,
    so ``2019/2020`` is not read half one way and half the other. Two years joined by و
    are two years, each read on its own."""
    cue, first, joint, second = m.groups()
    if second is None:
        return cue + _colloquial_year(first, lang, config)
    if joint.strip() == "و":
        return cue + _colloquial_year(first, lang, config) + joint + _colloquial_year(second, lang, config)
    if not all(2020 <= int(y.translate(_EASTERN_DIGITS)) <= 2099 for y in (first, second)):
        return m.group(0)
    return cue + _colloquial_year(first, lang, config) + joint + _colloquial_year(second, lang, config)


def _named_month(m: re.Match, names: Tuple[str, ...]) -> str:
    """The month ``m`` matched in the caller's word for it, after its proclitic; مارس
    unchanged where no number, شهر or joined month stands next to it."""
    month = int(m.lastgroup[1:])
    if m.group(m.lastgroup) == "مارس" and not (_MARCH_BEFORE.search(m.string, 0, m.start(m.lastgroup))
                                               or _MARCH_AFTER.match(m.string, m.end())):
        return m.group(0)
    return m.group(1) + names[month]


def _speak_numbers(text: str, lang: str, config: TtsNorm) -> str:
    from arbtok.util import resolve_thousands_or_decimal

    def speak(written: str, number: str, feminine_noun: bool = False) -> str:
        try:
            return _cardinal(number, lang, config, feminine_noun)
        except Exception:
            if config.leave_unspeakable_numbers:
                return written
            raise

    def eastern(m):
        number = m.group(0).translate(_EASTERN_DIGITS).replace("٬", "").replace("،", "").replace("٫", ".")
        return speak(m.group(0), number, bool(_FEMININE_COUNTED.match(m.string, m.end())))

    def western(m):
        raw = m.group(0)
        if "," not in raw:
            return speak(raw, raw, bool(_FEMININE_COUNTED.match(m.string, m.end())))
        # A comma reaches here only where it is not the (already ambiguity-resolved)
        # thousands grouping _WESTERN_NUMBER itself matches whole: see
        # resolve_thousands_or_decimal for the rule a lone or a malformed separator
        # reads by. The dot, if any, belongs to the fractional part and is never
        # itself a candidate separator.
        dot = raw.find(".")
        int_part, frac_part = (raw[:dot], raw[dot:]) if dot != -1 else (raw, "")
        resolved = resolve_thousands_or_decimal(int_part)
        if resolved is not None:
            return speak(raw, resolved + frac_part)
        # Two or more separators that do not form a grouping are not one fraction:
        # each comma-delimited group is read on its own, keeping every digit and the
        # separators exactly as written, the way a number this pass cannot merge was
        # always read.
        return ",".join(speak(g, g) for g in int_part.split(",")) + frac_part

    text = _NUMBER_AGAINST_WORD.sub(" ", text)
    if config.colloquial_years:
        text = _YEAR.sub(lambda m: _colloquial_years(m, lang, config), text)
    text = _RANK_NUMBER.sub(lambda m: _rank_ordinal(m, config), text)
    text = _EASTERN_NUMBER.sub(eastern, text)
    return _WESTERN_NUMBER.sub(western, text)


@functools.lru_cache(maxsize=64)
def _text2spoken_tag(lang: str) -> Optional[str]:
    """The tag text2spoken reads the Arabic tag ``lang`` under: the ISO 639-3 code of the
    lect's spec chain with the region of the spec or of ``lang``, ``arz-EG`` or ``ayl-LY``.
    The macrolanguage, Standard Arabic and a clade with no code of its own give ``ar``. A
    lect written in Latin script gives None: text2spoken reads Arabic script only."""
    from linguatag import standardize_lang

    if standardize_lang(lang) in ("ar", "arb"):
        # spec_for_lang loads every orthography2ipa spec on its first call.
        return "ar"
    from orthography2ipa import get
    from arbtok.dialects import spec_for_lang
    spec = spec_for_lang(lang)
    if get(spec).script == "Latin":
        return None
    node, code = spec, None
    while node and code is None:
        code, node = get(node).iso639_3, get(node).inherits
    if code in (None, "ara", "arb"):
        return "ar"
    region = next((sub.upper() for tag in (spec, lang) for sub in tag.split("-x-")[0].split("-")[1:]
                   if len(sub) == 2 and sub.isalpha()), None)
    return f"{code}-{region}" if region else code


def _text2spoken(text: str, tag: str, config: TtsNorm) -> str:
    """``text`` as text2spoken reads it under ``tag``: in the colloquial register when
    ``dialect_numbers`` asks for a lect's own words, else in the formal one."""
    import text2spoken
    register = "colloquial" if config.dialect_numbers else "formal"
    return text2spoken.normalize(text, tag, text2spoken.NormalizationParams(register=register))


@functools.lru_cache(maxsize=1)
def _unit_symbol_after_number():
    """The pattern of a CLDR unit symbol after a number, in any case. "am" and "pm" after
    an hour are clock marks, which the clock pass reads first. ``m²`` is not ``m``."""
    symbols = "|".join(re.escape(symbol) for symbol in sorted(cldr_units("ar"), key=len, reverse=True))
    return re.compile(rf"(?<=[0-9٠-٩])(\s*)({symbols})(?![A-Za-z0-9²³])", re.IGNORECASE)


def _unit_symbols_as_names(text: str) -> str:
    """Each unit symbol after a number but ``km`` written as its CLDR name, for text2spoken
    to read with the number: it reads ``km``, not the ``km`` of ``km/h``, and leaves the
    other symbols as written. A
    symbol in capitals the table does not write it in is a code, ``3 MG`` the make, unless
    people write that unit in capitals, ``100 KM``.

    TODO(text2spoken issue: UNIT_DECLINED) https://github.com/TigreGotico/text2spoken/issues/336
    """
    units = cldr_units("ar")
    # casefold, as the pattern matches: the micro sign µ folds to the Greek μ.
    folded = {symbol.casefold(): name for symbol, name in units.items()}

    def name(m):
        space, symbol = m.groups()
        if symbol == "km" and not m.string.startswith("/", m.end()):
            return m.group(0)
        if symbol in units:
            return (space or " ") + units[symbol]
        if symbol.isupper() and symbol.lower() not in _CAPITALISED_UNITS:
            return m.group(0)
        return (space or " ") + folded[symbol.casefold()]
    return _unit_symbol_after_number().sub(name, text)


def normalize_for_tts(text: str, lang: str = "ar", config: Optional[TtsNorm] = None, **flags) -> str:
    """Prepare text to be spoken.

    ``config`` is a :class:`TtsNorm`; with none given it is what the G2P plugin runs,
    ``spoken_forms`` and ``canonical_unicode``. Flags override it:
    ``normalize_for_tts(text, "ar", config, spell_out_codes=True)``.

    ``lexicon`` maps a Latin-script term to the way it is said, ``{"BMW": "بِي إِمْ
    دَبَلْيُو"}``. It is applied before every other rule but ``strip_controls`` and
    ``spell_out_plates``, the longest term first and without regard to case. A term
    ends where a Latin letter or digit ends, so an Arabic prefix written against it
    stays attached: ``بالBMW`` becomes ``بالبِي إِمْ دَبَلْيُو``, and a tatweel written
    between the two, ``للـNissan``, is dropped. A digit written against the letters of a
    reading, the bundled ``أتش1`` for H1, is read apart from them by its English name, as
    a spelled code's digit is: ``أتش وَنْ``. Give the
    spoken form fully pointed; an unpointed one leaves its vowels to the diacritizer.

    ``spell_out_codes`` reads what the lexicon did not claim and is written in
    capitals and digits with at least one of each, ``X5`` or ``GV70``, or in capitals
    with no vowel among them, ``BMW``, character by character from
    :func:`spelled_codes`. A code written with a space or a hyphen, ``MG 4``, ``iX 3`` or
    ``F-150``, is joined first, before the lexicon, and read as ``MG4``, ``IX3`` and
    ``F150`` are, unless the lexicon holds the hyphenated term itself; a digit before a
    series, inside a larger figure, or after a currency code or unit symbol is not a
    code's. One small letter before the capitals is part of the code, ``iX3`` read as
    ``IX3``, and so is one of BMW's small suffix letters after two or three digits,
    ``520i``, ``330e`` or ``320d``, read as ``520I`` would be: every model code is spelled
    character by character with the English names, ``LX600`` being "six zero zero" and
    not "six hundred". Neither a number on its own nor a run of capitals that
    spells a word is a code: ``TOYOTA`` is read as a word. A run of
    8 to 17 such characters with a digit in it is a vehicle identification number, or
    a fragment of one, and its digits are read as Arabic words, one at a time. A run of
    letters and digits with a capital in it that is not read this way is left exactly as
    written: ``L809UPZ3V361`` stays whole rather than its digit runs being spoken. A run
    with a hyphen inside it that is not joined, ``SAR-50`` or ``COVID-19``, is read part
    by part, so its digits are spoken. With ``spell_out_codes`` off and the cardinals on,
    a code written with a hyphen, ``CX-5``, is left whole as the joined ``CX5`` is, and its
    digit is not read as a number.

    A number written against a unit symbol, ``100km``, ``120km/h`` or ``100كم``, is
    read as the number and the unit written apart are, wherever ``spell_out_codes`` or
    the cardinals run: ``100KM`` is no code and ``100km`` no unreadable run of digits.
    Where the cardinals run, ر.س after a number, the riyal's Arabic symbol, is said
    ``ريال``: ``1,200 ر.س`` is ``ألف ومئتين ريال``.

    ``spell_out_plates`` reads a licence plate written in Arabic script, three single
    letters and one to four digits, by the letters' names and digit by digit:
    ``أ ب ج ١٢٣٤`` becomes ``ألف باء جيم واحد اثنين ثلاثة أربعة``, and the plate's Latin
    row after a word that names a plate, ``اللوحة XTR 6477``, by the capitals' names and
    digit by digit. Arabic only.

    ``spoken_forms`` writes dates, times, numbers and units as words in ``lang``. In
    Arabic, text2spoken reads them, under the tag of the lect ``lang`` names and in the
    colloquial register when ``dialect_numbers`` is on. A unit symbol it leaves as written
    after a number is given its CLDR name first, and :func:`arbtok.util.normalize` reads
    the digits it leaves: telephone numbers, codes and the like. It also reads the digits
    of a lect written in Latin script, which text2spoken does not read.
    In an Arabic-script lect, a clock time written in digits is read first, before any rule reads its
    digits: ``19:30`` becomes ``الساعة السابعة والنصف مساء``, in text2spoken's words, and
    ``7:30 pm`` becomes ``الساعة السابعة والنصف مساءً``, in the words of chronologia's
    ``spoken_time``, which reads a time with a period mark and a time text2spoken leaves as
    written. A time is ``h:mm`` with two-digit minutes, an
    hour of the 12-hour clock followed by "am" or "pm", or either after a written
    ``الساعة``. ص and م after ``h:mm`` or after ``الساعة`` are "am" and "pm" in Arabic:
    ``4:15 م`` is ``الساعة الرابعة والربع بعد الظهر``. A score written with two-digit minutes,
    ``3:10``, reads as a time too. After ``الساعة`` the minutes may follow a dot,
    ``الساعة 9.30``, unless a currency or a unit follows: ``سعر الساعة 12.50 ريال`` is a
    decimal.
    ``canonical_unicode`` drops tatweel, applies NFC, orders shadda before its
    vowel and settles the spellings of مائة: the form the tokenizer reads.
    ``strip_controls`` drops zero-width and bidirectional control characters,
    which otherwise reach the tokenizer as characters it has no reading for.
    ``drop_false_starts`` drops a two- or three-letter fragment ending in tatweel where
    the word after it begins the same way, Arabic only: ``الـ السيارة`` becomes
    ``السيارة``.

    Diacritization is not part of this: it is a model, and it lives in
    :func:`arbtok.vocalize`.
    """
    config = config or _PLUGIN_DEFAULT
    if "lexicon" in flags:
        raise TypeError("a lexicon is part of the config: normalize_for_tts(text, lang, config.with_lexicon(lexicon))")
    if flags:
        config = dataclasses.replace(config, **flags)
    text = _as_text(text, "normalize_for_tts")
    speaks_arabic = [name for name in _ARABIC_ONLY if getattr(config, name)]
    if speaks_arabic and not is_arabic_lang(lang):
        raise ValueError(f"{', '.join(speaks_arabic)} speak Arabic and lang is {lang!r}")
    digit_forms = _digit_forms(lang, dataclasses.replace(config, lexicon=()))
    phones, prefixes, context = _tts_patterns(dataclasses.replace(config, lexicon=()) if config.lexicon else config)
    if config.strip_controls:
        text = _CONTROLS.sub("", text)
    held: Dict[str, str] = {}
    # A private-use character stands in for each span no later rule may read; one the
    # text already holds is never used, so nothing of the text's own is rewritten on
    # the way back.
    free = (chr(c) for c in range(_HELD_DIGITS, 0xF900) if chr(c) not in text)
    def hold(span: str) -> str:
        placeholder = next(free)
        held[placeholder] = span
        return placeholder
    if config.spell_out_plates and is_arabic_lang(lang):
        def letter_names(letters):
            return " ".join(_LETTER_NAMES[c] for c in letters.replace(_TATWEEL, "").split())
        def plate(m):
            before = _LETTER_BEFORE.search(m.string[:m.start()])
            if before and before.group(1) != "و":
                return m.group(0)
            return hold(f"{letter_names(m.group(1))} {_digit_by_digit(m.group(2), digit_forms)}")
        def latin_plate(m):
            names = spelled_codes(lang)
            letters, digits = (m.group(2), m.group(3)) if m.group(2) else (m.group(5), m.group(4))
            spelled = " ".join(names[c] for c in letters.upper())
            said = _digit_by_digit(digits, digit_forms)
            return m.group(1) + hold(f"{spelled} {said}" if m.group(2) else f"{said} {spelled}")
        # Before the lexicon: a plate is found by its Arabic letters, and a term that is
        # only digits, a model number such as 530, must not take the plate's digits.
        text = _PLATE.sub(plate, text)
        text = _PLATE_DIGITS_FIRST.sub(lambda m: hold(f"{_digit_by_digit(m.group(1), digit_forms)} "
                                                      f"{letter_names(m.group(2))}"), text)
        # Before the codes, which would spell the letters and leave the digits to the cardinals.
        text = _LATIN_PLATE.sub(latin_plate, text)
    if config.spell_out_codes:
        # Before the units, the lexicon and the codes, which would each read one group
        # of the VIN on its own.
        def grouped_vin(m):
            run = re.sub("[ -]", "", m.group(0))
            if not (re.search("[A-Z]", run) and re.search("[0-9]", run)):
                return m.group(0)
            # A group with no letter after a shorter run is a number of its own, a mileage or
            # a year: رقم الهيكل L457L680 100 ألف.
            if _VIN_WORD.search(m.string[:m.start()]) and 8 <= len(run) <= 17 \
                    and (len(run) == 17 or all(re.search("[A-Z]", g) for g in re.split("[ -]", m.group(0)))):
                return run
            return run if len(run) == 17 and " " not in m.group(0) else m.group(0)
        text = _SMALL_VIN.sub(lambda m: m.group(0).upper(), text)
        text = _GROUPED_VIN.sub(grouped_vin, text)
    if config.spell_out_codes or config.cardinal_numbers or config.dialect_numbers or config.number_forms:
        # Before the lexicon and the codes, so a unit written apart takes its own reading.
        text = _GLUED_UNIT.sub(r"\1 ", text)
    if config.spell_out_codes:
        text = _SMALL_LETTER_CODE.sub(lambda m: m.group(0).upper(), text)
        # Before the lexicon, so a code written with a space reaches it joined, as the
        # joined code does: "X 5" takes the lexicon's reading of "X5".
        amounts = _not_code_letters(lang)
        text = _SPACED_CODE.sub(lambda m: m.group(0) if m.group(1) in amounts
                                else m.group(1).upper() + m.group(2), text)
        terms = {term.lower() for term, _ in config.lexicon}
        text = _HYPHENATED_CODE.sub(lambda m: m.group(0) if m.group(1) in amounts or m.group(0).lower() in terms
                                    else m.group(1).upper() + m.group(2), text)
    if config.lexicon:
        pattern, said = _term_pattern(config.lexicon)
        if is_arabic_lang(lang):
            # A digit in a reading takes the English name a code's digit takes, apart from
            # the letters it was written against: أتش1 is أتش وَنْ, as H1 spelled is إِتْشْ وَنْ.
            def reading(m):
                return _READING_DIGITS.sub(lambda d: " " + " ".join(spelled_codes("ar")[c] for c in d.group(0)),
                                           said[m.group(1).lower()])
            text = pattern.sub(reading, text)
        else:
            text = pattern.sub(lambda m: said[m.group(1).lower()], text)
    if config.colloquial_units:
        # After the lexicon, which keeps a consumer's own reading of a unit symbol.
        def kilometre(m):
            # كم after a model's number or year, or before a question or a noun, asks:
            # "HS 2026 كم؟" and "كامري 2024 كم؟" are "how much".
            if m.group(3) and (_AFTER_LATIN_WORD.search(m.string[:m.start()])
                               or _YEAR_DIGITS.fullmatch(m.group(1).translate(_EASTERN_DIGITS))
                               or not _AFTER_KILOMETRE.match(m.string, m.end())):
                return m.group(0)
            return m.group(1) + (" كيلو بالساعة" if m.group(2) else " كيلو")
        text = _KILOMETRE_SYMBOL.sub(kilometre, text)
    if (config.cardinal_numbers or config.dialect_numbers or config.number_forms) and is_arabic_lang(lang):
        # Spoken as two letter names or as the word ص, the abbreviation says nothing. Not
        # after another single letter, where ص ب ends a plate (ح ص ب 1234), and not after a
        # number, where ص is the morning.
        def po_box(m):
            before = m.string[:m.start()]
            letter = _LETTER_BEFORE.search(before)
            if letter and letter.group(1) != "و" or re.search(r"[0-9٠-٩]\s*$", before):
                return m.group(0)
            return "صندوق بريد"
        text = _PO_BOX.sub(po_box, text)
    if config.drop_false_starts and is_arabic_lang(lang):
        text = _FALSE_START.sub("", text)
    if (config.spoken_forms or config.cardinal_numbers) and is_arabic_lang(lang):
        # Clock times are spoken before any rule reads their digits as a number, a
        # phone number or a code, and before "pm" can be read as the picometre. A
        # config that speaks numbers as cardinals speaks times too: a time left to the
        # cardinals comes out "سبعة:30 pm".
        def clock(m):
            spoken = _spoken_clock(m, lang, config)
            if spoken is None:
                return m.group(0)
            if m["saa"] and spoken.startswith("الساعة "):
                spoken = m["saa"] + spoken[len("الساعة"):]
            return hold(spoken)
        text = _CLOCK.sub(clock, text)
    if config.spell_out_codes:
        names = spelled_codes(lang)
        units = {symbol for symbol in cldr_units(lang) if symbol.isupper()}
        def spell(run: str, vin: bool = False) -> str:
            if vin or _VIN.fullmatch(run):
                return " ".join(_digit_by_digit(c, digit_forms) if c.isdigit() else names[c] for c in run)
            return " ".join(names[c] for c in run)
        def code(m):
            run = m["code"]
            # KM after a number is the unit, and so is GB, which the table capitalises
            # too; MG after one is the make, and mg the unit.
            if (run in units or run.lower() in _CAPITALISED_UNITS) \
                    and _NUMBER_BEFORE.search(m.string[:m.start()]):
                return run
            # A short run after a word that names the VIN is the end of one, read as the VIN is.
            return spell(run, vin=any(c.isdigit() for c in run) and bool(_VIN_WORD.search(m.string[:m.start()])))
        def decimal_code(m):
            number, run = m.group(1), m.group(2)
            number = number.translate(_EASTERN_DIGITS).replace("٫", ".")
            spoken_number = _cardinal(number, lang, config)
            # A unit symbol glued to its decimal reads the decimal and keeps the unit
            # exactly as written, the same reading a space before it already gets: the
            # unit is never this rule's to spell, only the fraction's digit is.
            if run in units or run.lower() in _CAPITALISED_UNITS:
                return hold(f"{spoken_number} {run}")
            return hold(f"{spoken_number} {spell(run)}")
        text = _SMALL_SUFFIX_CODE.sub(lambda m: m.group(1) + m.group(2).upper(), text)
        text = _DECIMAL_CODE.sub(decimal_code, text)
        # Spelled, a code is Arabic and joins the proclitic before it: بـABC is بإِيهْ.
        text = _TATWEEL_BEFORE_CODE.sub("", text)
        text = _CODE.sub(code, text)
    elif (config.cardinal_numbers or config.dialect_numbers or config.number_forms) and is_arabic_lang(lang):
        # A hyphenated code left unspelled is an identifier like any other, and its digit
        # is not a number: CX-5 stays CX-5 rather than becoming CX-خمسة.
        amounts = _not_code_letters("ar")
        text = _HYPHENATED_CODE.sub(lambda m: m.group(0) if m.group(1) in amounts else hold(m.group(0)), text)
    # What the code reading did not take is an identifier all the same, and no rule
    # below reads a digit out of the middle of one. A number joined to it by a hyphen is
    # part of the label: it is read here in its citation form, or text2spoken reads the
    # hyphen as a minus sign (JTD-KB20U-793456789) and gives the number the gender of the
    # next word (BMW X5-3 جديدة).
    def code_and_number(m):
        if m.group("number") and config.spoken_forms and is_arabic_lang(lang):
            return hold(f"{m.group('code')}-{_cardinal(m.group('number'), lang, config)}")
        return hold(m.group(0))
    text = _MIXED_CODE_AND_NUMBER.sub(code_and_number, text)
    if (config.cardinal_numbers or config.dialect_numbers or config.number_forms) and is_arabic_lang(lang):
        # Before any rule reads a digit of it: the cardinals would read each part on its
        # own and leave the separators between them, and a day after an identifier word
        # would be read digit by digit.
        text = _NUMERIC_DATE.sub(lambda m: _spoken_date(m, lang, config, hold), text)
    if config.month_names:
        text = _WRITTEN_MONTH.sub(lambda m: _named_month(m, config.month_names), text)
    if config.speak_percent:
        text = _PERCENT.sub(lambda m: f"{m.group(1)} في المئة", text)
        text = _PERCENT_SIGN_FIRST.sub(lambda m: f"{m.group(1)} في المئة", text)
    if config.keep_code_digits:
        def code_digits(m):
            beside = (_LATIN_WORD_BEFORE.search(m.string, 0, m.start())
                      or _LATIN_WORD_AFTER.match(m.string, m.end()))
            return m.group(0) if beside and beside.group(1) in _currency_codes() else hold(m.group(0))
        text = _CODE_DIGITS.sub(code_digits, text)
    if phones:
        text = phones.sub(lambda m: _digit_by_digit(m.group(0), digit_forms), text)
    if config.phone_regions:
        text = _read_phone_numbers(text, config.phone_regions, context, digit_forms)
    if config.long_digit_runs:
        text = _LONG_RUN.sub(lambda m: m.group(0) if _round_quantity(m.group(0))
                             else _digit_by_digit(m.group(0), digit_forms), text)
    if prefixes or context:
        whole = text
        def reference(m):
            run = m.group(0)
            if prefixes and (run.startswith("+") or prefixes.fullmatch(run)):
                return _digit_by_digit(run, digit_forms)
            if context and context.search(whole[:m.start()]):
                return _digit_by_digit(run, digit_forms)
            return run
        text = _DIGIT_RUN.sub(reference, text)
    # Asking for a lect's words, or for your own, is asking for numbers to be spoken:
    # both reach a number only through the cardinals.
    if config.cardinal_numbers or config.dialect_numbers or config.number_forms:
        text = _RIYAL_SIGN.sub(" ريال", text)
        text = _speak_numbers(text, lang, config)
    if config.spoken_forms and is_arabic_lang(lang) and (tag := _text2spoken_tag(lang)):
        text = _text2spoken(_unit_symbols_as_names(text), tag, config)
        if _LEFT_FOR_UTIL.search(text):
            # arbtok.util reads the digits text2spoken leaves as written: telephone numbers
            # and codes, which text2spoken leaves by design, and the forms below, until
            # text2spoken reads them. Where text2spoken reads part of a span, this pass
            # completes it wrong; tests/test_text2spoken_fallbacks.py holds those as xfails.
            # TODO(text2spoken issue: SPACE_GROUPED) https://github.com/TigreGotico/text2spoken/issues/148
            # TODO(text2spoken issue: DATE_TWO_DIGIT_YEAR)
            # TODO(text2spoken issue: DECIMAL_COMMA) https://github.com/TigreGotico/text2spoken/issues/370
            # TODO(text2spoken issue: DECIMAL_DECLINED) https://github.com/TigreGotico/text2spoken/issues/371
            # TODO(text2spoken issue: CODE_DIGIT_SUFFIX)
            # TODO(text2spoken issue: LEADING_ZERO) https://github.com/TigreGotico/text2spoken/issues/366
            # TODO(text2spoken issue: FRACTION_OTHER)
            # TODO(text2spoken issue: NUMBER_AGAINST_WORD) https://github.com/TigreGotico/text2spoken/issues/367
            # TODO(text2spoken issue: T2S_DECLINES_OTHER)
            from arbtok.util import normalize
            text = normalize(text, "ar")
    elif config.spoken_forms:
        # A tag that is not Arabic, or a lect written in Latin script, which text2spoken
        # does not read.
        from arbtok.util import normalize
        text = normalize(text, "ar" if is_arabic_lang(lang) else lang)
    for placeholder, digits in held.items():
        text = text.replace(placeholder, digits)
    if config.canonical_unicode:
        from arbtok.tokenizer import normalize_unicode
        text = normalize_unicode(text)
    if config.plain_orthography:
        text = _plain_orthography(text)
    return text

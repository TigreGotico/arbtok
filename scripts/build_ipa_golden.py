"""Build or check tests/data/ipa_golden.tsv, the pin of arbtok.lattice.word_ipa.

Each row records the IPA that word_ipa gives today for one word in one lect, and
the rescorers of DEFAULT_RESCORERS whose removal changes that IPA. Nothing is
written without --write.
"""
import argparse
import csv
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from orthography2ipa import (  # noqa: E402
    PhonetokTokenizer, compile_allophone_rescorer, get, is_cliticless)

from arbtok.dialects import spec_for_lang, supported_lects  # noqa: E402
from arbtok.lattice import (  # noqa: E402
    DEFAULT_RESCORERS, spec_word_exception, word_ipa)
from arbtok.stress import stress_ipa  # noqa: E402
from arbtok.tokenizer import normalize_unicode  # noqa: E402

GOLDEN = ROOT / "tests" / "data" / "ipa_golden.tsv"
GOLD_DIR = ROOT / "data" / "gold_code_switched"
HEADER = ["lang", "word", "ipa", "rescorers"]
ARABIC_WORD = re.compile(r"^[ء-ٰٟٱ]+$")

# Hand-picked words, each group aimed at one rescorer. Bare and pointed forms.
HAND_PICKED = [
    # SunLetterRescorer: sun-letter articles, moon-letter controls, proclitics
    "الشَّمْس", "التَّمْر", "الدَّار", "النُّور", "السَّلَام", "الرَّجُل",
    "الشمس", "التمر", "الدار", "النور", "السلام", "الرجل",
    "القَمَر", "البَاب", "الكِتَاب", "القمر", "الباب", "الكتاب",
    "وَالشَّمْس", "بِالشَّمْس", "لِلشَّمْس", "والشمس", "بالشمس", "للشمس",
    "فالشمس", "الثالث", "خالد",
    # WaslRescorer: waṣl alif bare and after و/ف
    "ابْن", "اِسْم", "امْرَأَة", "اثْنَان", "اِسْتِقْبَال", "اِجْتِمَاع",
    "انْتِمَاء", "وَاسْمُه", "فَاسْتَقْبَل",
    "ابن", "اسم", "امرأة", "اثنان", "استقبل", "اجتماع", "انتماء", "واسمه",
    "فاستقبل", "إِيْمَان",
    # waṣl nouns alone and after و / ف, pointed and bare
    *[prefix + noun
      for noun in ("اِسْت", "اِبْنَة", "اِمْرُؤٌ", "اِثْنَتَانِ", "اِيْمُنُ", "ابْنُم",
                   "است", "ابنة", "امرؤ", "اثنتان", "ايمن", "ابنم")
      for prefix in ("", "و", "ف")],
    # SunLetterRescorer: ⟨ال⟩ + lām (relative pronouns, the divine name)
    "اللِّي", "اللي", "الَّذِي", "الذي", "الَّتِي", "التي", "اللَّاتِي", "اللاتي",
    "اللّٰه", "اللَّه", "الله",
    # WaslRescorer: a word-initial alif before no harakah and no consonant
    "ا", "او", "ايْمُنُ",
    # the ar spec: ⟨ُو⟩ before a vowel slot, geminate wāw and yāʾ
    "قُوِيَ", "حُوِيَ", "هُوِيَ", "دُوِيَ", "بُوى", "بُوُ", "بُوِ", "بُوٰ",
    "نَبِيّ", "عَدُوّ", "قُوَّة", "نُمُوّ", "عَرَبِيَّة",
    # the ar spec: hamza carrier before a sukūn or at a word edge
    "سُؤَال", "مَسْؤُول", "رَئِيس", "بِئْر", "شَيْء", "قَرَأ", "مَأْكُول",
    "تَأْثِير", "نَبَأ",
    "سؤال", "مسؤول", "رئيس", "بئر", "شيء", "قرأ", "مأكول",
    # the ar spec: a glide before a vowel or its own geminate
    "أَتْشِيُوت", "أَبْخَازِيَا", "أَحُوَل", "أَشُورِيّ", "أَرْمِيَّة", "أُبُوَّة",
    "يَوْم", "وَلَد", "دَوَاء", "دَاوُود", "فِي", "كِيف",
    "يوم", "ولد", "دواء", "داوود",
]


def lects():
    return [l.code for l in supported_lects() if "Latn" not in l.code]


def gold_words():
    """Arabic-script words of the code-switched gold, by the spec that the file's tag resolves to."""
    words = {}
    for path in sorted(GOLD_DIR.glob("*.tsv")):
        spec = spec_for_lang(path.stem)
        with path.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                for w in row["sentence"].split():
                    w = unicodedata.normalize("NFC", w)
                    if ARABIC_WORD.match(w):
                        words.setdefault(spec, set()).add(w)
    return words


def word_rows():
    gold = gold_words()
    rows = []
    for lang in lects():
        words = list(dict.fromkeys(HAND_PICKED + sorted(gold.get(lang, ()))))
        rows += [(lang, w) for w in words]
    return rows


def ipa_with(word, lang, rescorers):
    """word_ipa with an explicit rescorer list in place of DEFAULT_RESCORERS."""
    ipa = spec_word_exception(word, lang)
    if ipa is None:
        chain = list(rescorers)
        allophones = compile_allophone_rescorer(get(lang).allophone_rules)
        if allophones is not None:
            chain.append(allophones)
        lattice = PhonetokTokenizer(get(lang)).ipa_lattice(
            normalize_unicode(word), rescorer=chain)
        ipa = "".join(slot.top.ipa for slot in lattice)
    if is_cliticless(word, get(lang)):
        return ipa
    return stress_ipa(ipa, lang)


def rescorer_names():
    return [type(r).__name__ for r in DEFAULT_RESCORERS]


def changed_by(word, lang, ipa):
    """Names of the rescorers whose removal changes the IPA of the row."""
    changed = []
    for i, name in enumerate(rescorer_names()):
        rest = DEFAULT_RESCORERS[:i] + DEFAULT_RESCORERS[i + 1:]
        if ipa_with(word, lang, rest) != ipa:
            changed.append(name)
    return changed


def build():
    out = []
    for lang, word in word_rows():
        ipa = word_ipa(word, lang)
        assert ipa_with(word, lang, DEFAULT_RESCORERS) == ipa, (lang, word)
        out.append((lang, word, ipa, ",".join(changed_by(word, lang, ipa)) or "-"))
    return out


def render(rows):
    lines = ["\t".join(HEADER)] + ["\t".join(r) for r in rows]
    return "\n".join(lines) + "\n"


def counts(rows):
    c = Counter(n for r in rows for n in r[3].split(","))
    return {name: c[name] for name in rescorer_names()}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    planned = word_rows()
    rows = build()
    print(f"rows in: {len(planned)}")
    print(f"rows out: {len(rows)}")
    for name, n in counts(rows).items():
        print(f"{name} changes {n} rows")
    text = render(rows)
    if args.write:
        GOLDEN.write_text(text, encoding="utf-8")
        return 0
    if GOLDEN.read_text(encoding="utf-8") != text:
        print("ipa_golden.tsv is out of date", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

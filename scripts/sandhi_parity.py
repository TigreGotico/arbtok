"""Parity of the sandhi IR fragments with the rules of ``arbtok.sandhi``.

For every lect, run the pipeline twice over the code-switched gold (both its vocalized
``sentence`` and its bare ``raw`` column) and over constructed sentences that cover each
rule. One run passes the fragments, as ``pipeline`` does. The other passes ``Hook``, the
rules of ``arbtok.sandhi`` as the ``sandhi`` hook of the pipeline. Every difference is put
in one class:

* ``stress mark``: only a stress mark is elsewhere. The hook put a mark back at its old
  index after it had deleted or added a character in front of the mark.
* ``dropped word``: the text has a Latin word that the spec cannot read. The hook looks
  past its empty IPA. An IR pair rule does not.
* ``lexical shadda``: a closed-class word with a shadda. The hook compared it with the
  listed spelling, which has a shadda as a mark, and the surface has it as a doubled letter.
* ``unexplained``: anything else. The count must be zero.

Usage: ``python scripts/sandhi_parity.py [lect ...]``
"""
from __future__ import annotations

import csv
import dataclasses
import re
import sys
from collections import Counter
from pathlib import Path

from orthography2ipa import G2P, SandhiPlugin, registry

from arbtok.dialects import supported_lects
from arbtok.o2i_plugins import pipeline
from arbtok.sandhi import apply_cross_word

ROOT = Path(__file__).resolve().parent.parent
STRESS = re.compile("[ˈˌ]")
#: The words of arbtok.waqf.LEXICAL_FINAL_VOWEL that are written with a shadda.
SHADDA_WORDS = ("هُنَّ", "أَنْتُنَّ", "الَّذِي", "الَّتِي", "الَّذِينَ", "اللَّاتِي")

CONSTRUCTED = [
    # nūn: min / man before r, l, j, w, b and before another consonant
    "مِنْ رَبِّهِمْ", "مِنْ بَيْتِكَ", "مَنْ يَقُولُ", "مِنْ لِسَانٍ", "مِنْ وَلَدٍ", "مَنْ مَعِي",
    "مِنْ كِتَابٍ", "مِنْ الْبَيْتِ", "مِنْ بَعْدِ ذَلِكَ", "مِنْ، رَبِّهِمْ",
    "مِنْ رَبِّهِمْ بَيْتٌ", "فَمِنْ رَبِّهِمْ", "مِنْ رَبِّهِمْ. مَنْ بَيْتِكَ",
    # pause: tanwīn, tāʾ marbūṭa, a final vowel, the lexical words
    "قَلَمٌ.", "مَدِينَةٌ،", "مَدِينَةً.", "كِتَابًا.", "قَاضٍ.", "مُؤْمِنٌ؟", "كَتَبَ.",
    "مَدْرَسَةُ.", "مَدْرَسَةِ.", "بَيْتِكَ.", "يَقُولُ،", "مَدْرَسَة", "قَلَمٌ كِتَابٌ",
    "قَلَمٌ، كِتَابٌ.", "هُوَ.", "نَحْنُ،", "هُنَّ.", "أَنْتُنَّ.", "الَّذِي.", "اللَّاتِي،",
    "هَذَا.", "كُتُبٌ وَأَقْلَامٌ.", "الْمَدِينَةُ الْكَبِيرَةُ.", "الْبَيْتُ.", "مَدِينَةَ.",
    # the article after a vowel, after a consonant, at the start and after a pause
    "فِي الْبَيْتِ", "عَنْ الْبَيْتِ", "ذَهَبَ الرَّجُلُ", "الْقَلَمُ، الْكِتَابُ", "الْقَلَمُ",
    "الْكِتَابُ الْجَدِيدُ", "مِنْ الْقَلَمِ", "هُوَ الْقَلَمُ", "وَالْقَلَمُ",
    "فِي الْمَدِينَةِ، الْكِتَابُ", "عَلَى الشَّمْسِ", "ثُمَّ الْكِتَابُ", "الَّذِي الْقَلَمُ",
    "ٱلْكِتَابُ", "هُنَا الْبَيْتُ", "قَالَ الْأُسْتَاذُ", "مَعَ الطِّفْلِ",
    # a bare waṣl word at the start, after a pause and in the middle
    "اِنْتَ هُنَا", "هُوَ اِنْتَ", "هُوَ اِنْتَ، اِسْمٌ", "اِسْتَقْبَلَ", "هُوَ اِسْتَقْبَلَ",
    "هُوَ اِسْتِقْبَالٌ", "اُكْتُبْ", "هُوَ اُكْتُبْ", "قَالَ، اِسْمٌ", "ٱسْمٌ", "هُوَ ٱسْمٌ",
    "مِنْ اِبْنِهِ", "ذَهَبَ اِبْنُ", "اَنَا", "هُوَ اَنَا", "اِنْتَ", "ا",
    # no vowels written
    "من رب", "من بيت", "في البيت", "قلم. كتاب", "هو اسم", "ذهب الرجل", "الكتاب الجديد، القلم", "من الكتاب",
]


class Hook(SandhiPlugin):
    """The rules of ``arbtok.sandhi`` as a ``sandhi`` hook, with the stress marks put back at their index."""

    def apply(self, words, surfaces, pausal, lang):
        rows = []
        for word, surface, at_pause in zip(words, surfaces, pausal):
            rows.append((STRESS.sub("", word), surface, False))
            if at_pause:
                rows.append(("", "", True))
        out = apply_cross_word(rows, lang=lang)
        restored = []
        for word, new in zip(words, out):
            mark = next((i for i, ch in enumerate(word) if ch in "ˈˌ"), None)
            restored.append(new if mark is None else new[:mark] + word[mark] + new[mark:])
        return restored

    @property
    def language_codes(self):
        return [lect.code for lect in supported_lects()]


def gold_rows():
    rows = {}
    for path in sorted((ROOT / "data" / "gold_code_switched").glob("*.tsv")):
        with open(path, encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                rows.setdefault(registry.resolve(path.stem), []).extend([row["sentence"], row["raw"]])
    return rows


def classify(text, hook, data):
    if STRESS.sub("", hook) == STRESS.sub("", data):
        return "stress mark"
    if re.search("[A-Za-z]", text):
        return "dropped word"
    if any(word in text for word in SHADDA_WORDS):
        return "lexical shadda"
    return "unexplained"


def compare(code, gold):
    """(rows, differences) of one lect; a difference is ``(class, text, hook, fragments)``."""
    p = pipeline(code)
    by_hook = G2P(code, pipeline=dataclasses.replace(p, sandhi=Hook(), fragments=()))
    by_data = G2P(code, pipeline=p)
    texts = CONSTRUCTED + gold.get(code, [])
    diffs = []
    for text in texts:
        a, b = by_hook.transcribe(text), by_data.transcribe(text)
        if a != b:
            diffs.append((classify(text, a, b), text, a, b))
    return len(texts), diffs


def main(codes):
    gold = gold_rows()
    total, classes, shown = 0, Counter(), []
    for code in codes or [lect.code for lect in supported_lects()]:
        rows, diffs = compare(code, gold)
        total += rows
        classes.update(d[0] for d in diffs)
        shown += [(code, *d) for d in diffs]
        print(f"{code:24s} rows {rows:4d}  identical {rows - len(diffs):4d}  differ {len(diffs)}")
    print(f"TOTAL rows {total}  identical {total - len(shown)}  differ {len(shown)}  {dict(classes)}")
    for code, kind, text, a, b in shown:
        print(f"{code}\t{kind}\t{text}\thook={a}\tfragments={b}")


if __name__ == "__main__":
    main(sys.argv[1:])

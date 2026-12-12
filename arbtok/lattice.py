"""Arabic word phonology on the orthography2ipa shared lattice.

arbtok reads a word with orthography2ipa's grapheme tokenizer
(:class:`~orthography2ipa.phonetok.PhonetokTokenizer`) and the variety's spec,
then rescores the per-position lattice
(:meth:`~orthography2ipa.phonetok.PhonetokTokenizer.ipa_lattice`) for what the
shared ``ar`` table cannot express. The ``ar`` spec holds every such rule, so
the chain of arbtok rescorers is empty and the rescorer compiled from the
spec's allophone rules is the only one that runs. A word-initial alif keeps the
glottal onset the spec gives it: bare script does not show whether the alif is hamzat al-waṣl or
hamzat al-qaṭʿ, and waṣl elides only after a preceding vowel (Wright I §18-19).
Cross-word sandhi (clitic joining, waṣl elision, idghām, pausal forms) is in
:mod:`arbtok.sandhi`.
"""
from __future__ import annotations

import unicodedata
from typing import Dict, List, Sequence, Tuple

from orthography2ipa import get
from orthography2ipa import compile_allophone_rescorer
from orthography2ipa import is_cliticless
from orthography2ipa import Candidate, PhonetokTokenizer, SegmentSlot, expand_arabic_gemination
from orthography2ipa import LatticeRescorer, RescoreContext

from arbtok.constants import (
    ALIF,
    CLITIC_BASES,
    FATHA,
    DAMMA,
    KASRA,
    LAM,
    SHADDA,
    PUNCT,
)
from arbtok.stress import stress_ipa
from arbtok.tokenizer import normalize_unicode

# Explicit short-vowel harakāt that, when they follow a hamza carrier,
# already supply the syllable's vowel.
_SHORT_HARAKAT = {FATHA, DAMMA, KASRA}

# The full set of harakāt (vowel/sukūn diacritic slots), used to strip a
# word down to its bare consonantal skeleton in :func:`defers_to_cascade`.
_HARAKAT = _SHORT_HARAKAT | {"ً", "ٌ", "ٍ", "ْ"}


# Rescorer pipeline.
DEFAULT_RESCORERS: List[LatticeRescorer] = []

#: The spec code used when a caller names no variety.
DEFAULT_LANG = "ar"

#: One tokenizer + rescorer chain per orthography2ipa spec code.
_ENGINES: Dict[str, Tuple[PhonetokTokenizer, List[LatticeRescorer]]] = {}


def _engine(lang: str) -> Tuple[PhonetokTokenizer, List[LatticeRescorer]]:
    """The cached tokenizer and rescorer chain for a spec code.

    arbtok's structural rescorers decide which segment a slot is; the rescorer
    compiled from the spec's ``allophone_rules`` runs last, because it realizes
    those segments in context (emphatic backing, Najdi affrication).
    """
    engine = _ENGINES.get(lang)
    if engine is None:
        spec = get(lang)
        rescorers = list(DEFAULT_RESCORERS)
        allophones = compile_allophone_rescorer(spec.allophone_rules)
        if allophones is not None:
            rescorers.append(allophones)
        engine = (PhonetokTokenizer(spec), rescorers)
        _ENGINES[lang] = engine
    return engine


def word_lattice(word: str, lang: str = DEFAULT_LANG) -> List[SegmentSlot]:
    """Return the rescored shared lattice for a single diacritized *word*.

    *lang* is an orthography2ipa spec code — ``ar`` (MSA), ``ar-SA-x-najd``,
    ``ar-SA-x-hejaz``, ``ar-EG``, … — and selects both the grapheme table
    and the allophone rules the variety declares.
    """
    text = normalize_unicode(word)
    tokenizer, rescorers = _engine(lang)
    return tokenizer.ipa_lattice(text, rescorer=rescorers)


def word_ipa(word: str, lang: str = DEFAULT_LANG, stress: bool = True) -> str:
    """Transcribe one diacritized *word* via the shared lattice + rescorers.

    Concatenates the best (lowest-cost) candidate of each rescored slot.
    Input must be diacritized (tashkeel) — the same contract the ar spec
    and arbtok share. *lang* selects the variety; see :func:`word_lattice`.

    *stress* marks the stressed syllable, placed by weight on the transcription:
    superheavy final (kiˈtaːb) > heavy penult (muˈdarris) > antepenult (ˈmadrasa).
    Turn it off to score against stress-free gold.
    """
    ipa = spec_word_exception(word, lang)
    if ipa is None:
        ipa = "".join(slot.top.ipa for slot in word_lattice(word, lang))
    # A declared prosodic clitic (a preposition, a vocative particle) bears no
    # word stress: it leans on its host, as in the o2i engine.
    if not stress or is_cliticless(word, get(lang)):
        return ipa
    return stress_ipa(ipa, lang)


def spec_word_exception(word: str, lang: str = DEFAULT_LANG):
    """The spec's whole-word IPA override for *word*, or ``None``.

    These are the lexical forms a variety's rules cannot derive (Lebanese هَيْدَا →
    ``hajda``, Emirati عِيش → ``ʕeːʃ``), and the o2i engine consults them before its
    rules. Tried on the NFC key the engine uses, on arbtok's normalization, and with
    the shadda expanded to a doubled letter, as o2i stores keys (التتِلِيفُون).
    """
    exceptions = get(lang).word_exceptions
    if not exceptions:
        return None
    hit = exceptions.get(unicodedata.normalize("NFC", word))
    if hit is None:
        hit = exceptions.get(normalize_unicode(word))
    if hit is None:
        hit = exceptions.get(expand_arabic_gemination(normalize_unicode(word)))
    return hit


_ALL_DIACRITICS = _HARAKAT | {SHADDA, "ٰ", "ٓ"}


def defers_to_cascade(word: str) -> bool:
    """True when a word needs the cascade's cross-word or lexical rules.

    - **Punctuation** in the word marks a pausal form, an utterance-level effect.
    - **A proclitic (و ف ب ك ل س) before a stem that opens on a bare waṣl-alif that
      is not the article** (وَبِاسْمِ → ``wabismi``): the elision crosses the
      clitic boundary, and the lattice reads the alif as a vowel (``wabiaːsmi``).

    A proclitic before the article (وَالرُّطُوبَة) stays on the lattice, which
    elides and assimilates it as orthography2ipa does.
    """
    norm = normalize_unicode(word)
    if any(c in PUNCT for c in norm):
        return True
    # Peel leading proclitics (a clitic-base consonant + optional harakah);
    # if the stem then opens on a bare waṣl-alif that does not start the
    # article (بِاسْمِ but not بِالْبَيْت), the waṣl elision crosses the
    # proclitic boundary and only the cascade models it. A FATḤA on the
    # peeled consonant rules the case out: ⟨بَا⟩ is that consonant plus the
    # mater-lectionis /aː/ — the ب is part of the word, not a clitic
    # (بَاش /baːʃ/, بَاچِر /baːtʃir/) — and the lattice reads it correctly.
    i, peeled, last_harakah = 0, False, None
    while i < len(norm) and norm[i] in CLITIC_BASES:
        j = i + 1
        # A letter carrying shadda is a geminate — part of the stem, never a
        # clitic (لِسَّا is li-ssa the word, not لِ+سَّا): stop peeling here,
        # or a stem-internal alif would be mistaken for a waṣl-alif and the
        # word sent to the cascade, off the spec lattice.
        if j < len(norm) and norm[j] == SHADDA:
            break
        last_harakah = None
        if j < len(norm) and norm[j] in _SHORT_HARAKAT:
            last_harakah = norm[j]
            j += 1
        i, peeled = j, True
    if peeled and last_harakah != FATHA:
        stem = "".join(c for c in norm[i:] if c not in _ALL_DIACRITICS)
        if stem[:1] == ALIF and stem[1:2] != LAM:
            return True
    return False

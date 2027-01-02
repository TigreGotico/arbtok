"""A Latin-script word in an Arabic sentence.

Real Arabic text is full of English: *عندي meeting الساعة ٣*. The engine's input
contract is Arabic script, so a Latin word has no graphemes and no reading, and
what came out was the letters themselves — ``meeting`` transcribed as ``meeˈting``,
``Google`` as ``ˈGoogle``. Those are not phonemes. Fed to a TTS frontend they are
symbols with no embedding vector, and the word is unpronounceable, permanently and
silently.

So a Latin span has to be *read*. The question is how, and the obvious answer is
wrong.

## Why "transcribe it as English" is wrong

Running the span through an English G2P and splicing the result in gives::

    عندي meeting الساعة   →   ˈʕindiː ˈmiːtɪŋ asˈsaːʕa

No Saudi speaker says that. And every one of /ɪ/ and /ŋ/ is outside the Arabic
phoneme inventory, so the two symbols the naive answer introduces are exactly the
two the TTS model cannot say.

A loanword is not pronounced in its donor's phonology. It is **nativised** — mapped
into the phonology of the language actually being spoken. That is the whole content
of the loanword-adaptation literature, and for this variety it has been measured.

## The map is per-lect, not one-size-fits-all

A loanword is adapted into *the lect actually being spoken*, and lects adapt
differently: a Cairene says *manager* with the native ǧīm stop [ɡ] where a Najdi
keeps the affricate [dʒ], and merges the English interdental of *think* into [t]
where the Najdi keeps [θ]. So there is not one nativisation table but several, each
cited to the loanword phonology *of its own lect*, and the table is chosen by the
matrix spec — walking the o2i parent chain, so a leaf inherits its group's table
(``ar-LB`` → the Levantine table) and an un-studied lect falls back to a
conservative pan-Arabic default rather than borrowing a neighbour's map.

### Najdi — ``ar-SA-x-najd`` (:data:`SEGMENT_MAP`)

Alhoody, M. M. A. (2019), *Phonological Adaptation of English Loanwords into
Qassimi Arabic: an Optimality-Theoretic Account*, PhD thesis, Newcastle University.
Qassimi **is** Najdi — the variety of the ``ar-SA-x-najd`` spec — so this is not a
map borrowed from a neighbouring dialect, it is the map for the language we are
transcribing.

* Consonants English has and Arabic does not: /p/ → [b], /v/ → [f], /tʃ/ → [ʃ],
  /ʒ/ → [dʒ] (§5.1). The native ǧīm reflex /dʒ/ is a Najdi phoneme and is kept.
* **/ŋ/ is conditioned** (§5.1.10): [n] before /k/, but **[nɡ]** elsewhere. So
  *meeting* ends [-inɡ] and *pancreas* is [ban.kirˈjaːs]. This is why the naive
  answer's /ŋ/ is not merely mapped to /n/.
* Vowels collapse into the Arabic three-quality system: the English inventory has
  no /ɪ ʊ ɛ æ ə/ to give.

### Egyptian — ``ar-EG`` (:data:`_EGYPTIAN_MAP`)

Hafez, O. (1996), *Phonological and Morphological Integration of Loanwords into
Egyptian Arabic*, Égypte/Monde arabe 27–28, 383–410; with the consonant inventory
of Watson, J. C. E. (2002), *The Phonology and Morphology of Arabic*, OUP.

* /p/ → [b], /v/ → [f], /tʃ/ → [ʃ] (Hafez 1996).
* The native ǧīm of Cairene is the **stop [ɡ]**, so a loan /dʒ/ adapts to it —
  *manager* → [manaɡar], not the Najdi [manadʒar] (Watson 2002 §1; Hafez p. 386).
* /ʒ/ is a retained marginal loan phoneme, **[ʒ]** — *garage* keeps its final
  [ʒ] where Najdi has no /ʒ/ and refuses or substitutes [dʒ].
* Cairene has merged the interdentals into the dental stops, so English /θ/ → [t]
  (Hafez 1996, *thermos* → [tormos]) and /ð/ → [d]. The Najdi keeps [θ]/[ð].
* Vowels are limited to the EA set (Hafez 1996); the /e/ and /o/ of the donor
  fall into that set.

### Levantine — ``ar-x-levantine`` (:data:`_LEVANTINE_MAP``; inherited by ``ar-LB``,
``ar-SY``, ``ar-PS``, ``ar-JO``)

Al-Saidat, E. (2011), *English Loanwords in Jordanian Arabic: Gender and Number
Assignment*, Language Forum 37(1); with the Syrian consonant/vowel system of
Cowell, M. W. (1964), *A Reference Grammar of Syrian Arabic*, Georgetown UP.

* /v/ → [f], /tʃ/ → [ʃ], /ɹ/ → [r] and — basilectally — /p/ → [b] (Al-Saidat
  2011; he records /p/ variably approximated by more anglicised speakers, so this
  is the integrated, monolingual value).
* The urban Levantine ǧīm is [ʒ], retained; interdentals /θ/ /ð/ are retained in
  the group as a whole (the spec declares them), so unlike Cairene they are kept.
* The mid long vowels [eː] [oː] are native (Cowell 1964), so /eɪ/ → [eː] and
  /əʊ/ → [oː] — monophthongisation the three-vowel lects do not have.

### Default — ``ar`` (:data:`_DEFAULT_MAP`)

The conservative pan-Arabic core for a lect with no studied table of its own
(e.g. ``ar-KW``, which walks ``ar-x-gulf`` → ``ar-x-peninsular`` → ``arb`` and
finds none): the substitutions every survey agrees on — /p/ → [b], /v/ → [f],
/tʃ/ → [ʃ] — over MSA's three-vowel system, with interdentals kept (Watson 2002;
Holes, C. (2004), *Modern Arabic: Structures, Functions and Varieties*, GUP).
The inventory check does the rest: /ɡ/ passes for a Gulf lect that declares it and
is refused for MSA that does not.

Stress is **not** carried over by any table. It is re-derived by the matrix
language's own rule — Arabic's quantity-sensitive weight rule, over the Arabic
syllabification of the *adapted* form. *album* /ˈæl.bəm/ surfaces as [ʔalˈbuːm]:
the stress has moved, and the engine that moves it is the one already in this
library.

## What this deliberately does not do

**Detect languages.** A Latin-script run is not a language, and guessing one from
character ranges is how ⟨Arabizi⟩ ("3ala", "7abibi") gets read as English — it is
Arabic, in Latin letters. This module assumes the donor it is told, and the caller
is what tells it. The engine never sniffs.

**Emit a symbol the matrix spec does not declare.** Every output is checked against
the spec's own inventory, and an escape is an error rather than a silent token with
no embedding. If a variety really does keep /p/ in loans, that is a claim about its
phonology and it belongs in the spec, where it can be read and cited.
"""

from __future__ import annotations

import functools
import re
import unicodedata
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from orthography2ipa import G2P
from orthography2ipa import segment_distance
from orthography2ipa import phoneme_inventory
from orthography2ipa import tokenize as ipa_tokenize

from arbtok.donor_lexicon import donor_engine

__all__ = ["nativize", "transliterate", "is_latin", "guest_script", "segment_ipa",
           "SEGMENT_MAP", "DONOR_LANG", "DONOR_BY_SCRIPT", "nativization_table"]

#: The donor assumed when the caller names none. English is the overwhelming
#: source of live code-switching in Gulf Arabic, and it is the donor the map is
#: measured for — but it is a DEFAULT, not an assumption baked into the code:
#: :func:`transliterate` takes any orthography2ipa language as its donor.
DONOR_LANG = "en-GB"

#: A guess at the donor from the script alone, for a caller who has not said. This
#: is weak evidence and it is meant to be overridden — a script is not a language.
#: Latin letters spell English, French, Malay and *Arabizi* (Arabic in Latin
#: letters), and only the caller knows which.
DONOR_BY_SCRIPT = {
    "Latin": "en-GB",
    "Cyrillic": "ru",
    "Greek": "el",
}

#: Alhoody (2019) §5.1: the English phonemes Arabic has no room for. Ordered
#: longest-first at use so a two-character symbol wins over its first character.
SEGMENT_MAP: Dict[str, str] = {
    # consonants Arabic lacks
    "p": "b",
    "v": "f",
    "tʃ": "ʃ",
    "dʒ": "dʒ",   # Arabic HAS this one; listed so it is not touched by /ʒ/ below
    "ʒ": "dʒ",
    "ɡ": "ɡ",     # a Najdi phoneme (the reflex of qāf) — kept
    "ɹ": "r",
    "ɫ": "l",
    # vowels: English has no /ɪ ʊ ɛ æ ə/ to give, so they fall into the three
    # Arabic qualities.
    "ɪ": "i",
    "iː": "iː",
    "ʊ": "u",
    "uː": "uː",
    "ɛ": "i",
    "æ": "a",
    "ə": "a",
    "ʌ": "a",
    "ɑː": "aː",
    "ɔː": "uː",
    "ɒ": "u",
    "ɜː": "a",
    "eɪ": "eː",
    "əʊ": "oː",
    "aɪ": "aj",
    "aʊ": "aw",
    "ɔɪ": "uj",
    "ɪə": "iː",
    "eə": "eː",
    "ʊə": "uː",
}

#: The pan-Arabic consonant substitutions every loanword survey agrees on, and the
#: three-quality vowel collapse shared by lects without a mid-vowel system. Each
#: cited table is built on top of this and overrides only what its own literature
#: says differs. ``ɡ`` is the script-g (U+0261), the Arabic reflex — not ASCII ``g``.
_PAN_ARABIC_CONSONANTS: Dict[str, str] = {
    "p": "b",
    "v": "f",
    "tʃ": "ʃ",
    "ɹ": "r",
    "ɫ": "l",
}
_THREE_VOWELS: Dict[str, str] = {
    "ɪ": "i",
    "iː": "iː",
    "ʊ": "u",
    "uː": "uː",
    "ɛ": "i",
    "æ": "a",
    "ə": "a",
    "ʌ": "a",
    "ɑː": "aː",
    "ɔː": "uː",
    "ɒ": "u",
    "ɜː": "a",
    "aɪ": "aj",
    "aʊ": "aw",
    "ɔɪ": "uj",
    "ɪə": "iː",
    "ʊə": "uː",
}

#: Egyptian (Cairene), ``ar-EG``. Hafez (1996); Watson (2002). The ǧīm is the stop
#: [ɡ], so a loan /dʒ/ lands on it; /ʒ/ is a retained loan phoneme; the interdentals
#: are merged into the dental stops. Vowels stay in the EA set (Hafez 1996).
_EGYPTIAN_MAP: Dict[str, str] = {
    **_PAN_ARABIC_CONSONANTS,
    **_THREE_VOWELS,
    "dʒ": "ɡ",   # Cairene ǧīm is a stop (Watson 2002 §1) — manager → [manaɡar]
    "ʒ": "ʒ",    # retained marginal loan phoneme — garage keeps [ʒ]
    "ɡ": "ɡ",    # native ǧīm
    "θ": "t",    # interdental merger (Hafez 1996) — think → [tink]
    "ð": "d",
}

#: Levantine, ``ar-x-levantine`` (inherited by ``ar-LB``/``ar-SY``/``ar-PS``/``ar-JO``).
#: Al-Saidat (2011); Cowell (1964). Urban ǧīm is [ʒ], interdentals kept, and the
#: native mid long vowels [eː]/[oː] give monophthongised reflexes.
_LEVANTINE_MAP: Dict[str, str] = {
    **_PAN_ARABIC_CONSONANTS,
    **_THREE_VOWELS,
    "dʒ": "dʒ",  # kept where the spec declares it
    "ʒ": "ʒ",    # urban ǧīm is [ʒ] (Cowell 1964)
    "ɡ": "ɡ",
    "eɪ": "eː",  # monophthongisation to the native mid long vowels (Cowell 1964)
    "əʊ": "oː",
}

#: The conservative pan-Arabic default, ``ar`` — for any lect with no cited table
#: of its own. Interdentals are kept (MSA declares them); /ɡ/ passes for a lect
#: that declares it and is refused by the inventory check for one that does not.
_DEFAULT_MAP: Dict[str, str] = {
    **_PAN_ARABIC_CONSONANTS,
    **_THREE_VOWELS,
    "dʒ": "dʒ",
    "ʒ": "dʒ",   # MSA/Gulf have no /ʒ/; the nearest declared segment is /dʒ/
    "ɡ": "ɡ",
    "eɪ": "eː",  # in-inventory for Gulf/peninsular lects; refused for MSA
    "əʊ": "oː",
}

#: Maghrebi, ``ar-x-maghrebi`` (inherited by ``ar-MA``/``ar-DZ``/``ar-TN``, and by
#: the ISO codes ``ary``/``arq``/``aeb`` that share the parent). These lects borrow
#: from French, so this table answers segments no other table has had to: the uvular
#: rhotic and the front rounded vowels. Reach them by naming the donor --
#: ``transliterate(word, "ar-MA", donor="fr-FR")``.
#:
#: Built from :data:`_DEFAULT_MAP` so that every line below is a divergence with a
#: source, and the rest of the lect's behaviour is unchanged.
#:
#: * **/ʁ/ → [r]**, not the [ɣ] the feature metric picks. Three corpora, three
#:   countries. It is the majority outcome rather than the only one: Ziadna 2018
#:   p. 185 reports [ɣ] as the socially FEMININE variant against [r]/[rˤ] as the
#:   male one, with attested *courage* > [kuːɣaːʒ]. Register is not recoverable
#:   from an input string, so the table holds the unmarked value.
#:   Kenstowicz, M. & Louriz, N. (2009), *Reverse
#:   Engineering: Emphatic Consonants and the Adaptation of Vowels in French
#:   Loanwords into Moroccan Arabic*, Brill's Annual of Afroasiatic Languages and
#:   Linguistics 1, 41-74, whose Moroccan forms contain no ɣ at all (*train* >
#:   [tran], *carrefour* > [kaRfur]); Ziadna, T. (2018), *On the How, What, and Why
#:   of the Adaptation of French Loanwords in Algerian Arabic*, PhD dissertation,
#:   University of Wisconsin-Madison, p. 185, which states the alternative and
#:   rejects it -- Algerian has /ɣ/ and does not use it here, *garage* > [gɑːrˤɑːʤ]
#:   (p. 196) -- and that [rˤ] is Ziadna's general rule for a rhotic beside a
#:   non-high vowel (p. 185), not a dialect trait; K&L write emphatics in upper
#:   case (p. 44), so their [kaRfur] is /rˤ/ too. The table holds plain [r] and
#:   the emphatic context is a separate change needing its own rule.
#:   Oueslati, J. (2021), *French Loans in Tunisian Arabic from Phonetic
#:   and Phonological Perspective*, Rocznik Orientalistyczny LXXIV(1), 95-113,
#:   p. 101 *bureau* > [biːru] and p. 102 *comptoir* > [kuntwaːr]. He prints
#:   *bureau* twice and not identically -- [biːru] on p. 101, [biːruː] on
#:   p. 103 -- so the page matters when the form is quoted.
#: * **/ʒ/ retained.** The Maghrebi ǧīm is [ʒ] and the lects declare it; the
#:   pan-Arabic default maps it to [dʒ] for the stated reason that MSA and Gulf have
#:   no /ʒ/, which is not true here. Kenstowicz & Louriz 2009 keep it in every loan
#:   they print (*stage* > [STaʒ], *bagage* > [bagaʒ]) and affricate none; Oueslati
#:   2021 likewise (*rouge* > [ruːʒ], *jupe* > [ʒiːb]).
#:   Algeria is the one place this is a CHOICE rather than a fact: Ziadna 2018
#:   p. 172 reports the split -- urban dialects have [ʒ], rural and Bedouin ones
#:   affricate to [dʒ]. His p. 58, in the background survey and before any corpus
#:   is introduced, places himself: Setifian affricates, while Algiers, Skikda and
#:   Annaba do not. That is the citation that matters, because it says his 77.5%
#:   affrication rate measures one side of the isogloss rather than the country.
#:   [ʒ] covers the urban north and not Setif.
#: * **/y/ → [i], /ø/ → [u], /œ/ → [u].** Heath, J. (2020),
#:   *Moroccan Arabic*, in Lucas & Manfredi (eds.), *Arabic and Contact-Induced
#:   Change*, Language Science Press, p. 217: "French {i ü e ɛ} merge as MA i.
#:   French {u o ɔ œ} merge as MA u."; Kenstowicz & Louriz 2009 pp. 53-54
#:   (*jupe* > [ʒipp-a], *pneu* > [pnu], *meuble* > [mubəl]); Ziadna 2018
#:   pp. 196-197 (*bureau* > [biːruː], *moteur* > [muːtuːr]); Oueslati 2021
#:   pp. 101-102 (*bureau* > [biːru], *chauffeur* > [ʃifuːr]).
#:   /y/ → [u] is a real competing outcome and Oueslati's own summary states it as
#:   the Tunisian rule -- "[y], [œ], [ø] and [u] coincide to Tunisian [u:]" -- with
#:   his p. 101 examples splitting five and five. So the four sources agree on /ø/
#:   and /œ/ and are divided on /y/. A table holds one value, and [i] is the
#:   plurality in the two counted corpora: K&L 4 against 3, Ziadna 14 against 13.
#:
#: **/p/ and /v/ carry no rule at all**, and their absence is the decision. Every
#: corpus makes substitution the majority outcome -- Ziadna 2018 counts /p/ → [b]
#: at 59 of 74 tokens (79.7%, p. 172) and /v/ → [f] at 28 of 39 (71.8%, p. 177);
#: his 83.8% and 89.7% are the rates at which the segment is adapted AT ALL, not
#: the rates of these two outcomes -- but the
#: conditioning he and Oueslati both name is loan age and the speaker's access to
#: French, neither of which is recoverable from an input string. The specs declare
#: /p/ and /v/, so omitting them here passes them through unchanged, and that is the
#: right side to land on for THIS path: it fires on a Latin-script run, which is a
#: code-switch or a recent loan, the register where retention is reported. The
#: established stratum is written in Arabic letters and never reaches here.
#:
#: Nasal vowels are NOT handled. The unpacking of /ɑ̃ ɔ̃ ɛ̃/ to a vowel plus a nasal
#: consonant is uncontested across all three corpora, but the vowel quality is not:
#: Moroccan gives ɛ̃ > [an] and Tunisian ɛ̃ > [in], both well attested. It needs a
#: context rule and per-lect rows, and it is left out rather than guessed.
_MAGHREBI_MAP: Dict[str, str] = {
    **{k: v for k, v in _DEFAULT_MAP.items() if k not in ("p", "v")},
    "ʒ": "ʒ",
    "ʁ": "r",
    "y": "i",
    "ø": "u",
    "œ": "u",
}

#: Nativisation tables keyed by the o2i spec code they are cited FOR. Selection
#: (:func:`nativization_table`) resolves the matrix tag to a spec, then walks its
#: parent chain and takes the first code carrying a table — so a leaf inherits its
#: group's map and an un-tabled lect lands on the default. There is no hardcoded
#: lang→zone map here: the chain is o2i's own declared genealogy.
_TABLES: Dict[str, Dict[str, str]] = {
    "ar-SA-x-najd": SEGMENT_MAP,      # Alhoody (2019)
    "ar-EG": _EGYPTIAN_MAP,           # Hafez (1996), Watson (2002)
    "ar-x-levantine": _LEVANTINE_MAP,  # Al-Saidat (2011), Cowell (1964)
    # Two Maghrebi leaves are held OUT of the Maghrebi table by naming the default
    # ahead of their parent. The walk takes the first code carrying a table, so this
    # is the whole mechanism -- an exclusion needs no code of its own.
    "ar-LY": _DEFAULT_MAP,            # Italian, not French — Benkato (2020) 199, 201
    "ar-MR": _DEFAULT_MAP,            # Hassaniya declares /ʁ/; no source read covers it
    "ar-x-maghrebi": _MAGHREBI_MAP,   # Kenstowicz & Louriz (2009), Ziadna (2018),
                                      # Oueslati (2021), Heath (2020)
    "ar": _DEFAULT_MAP,               # conservative pan-Arabic default
}


#: The tables :func:`_project` may borrow a cited value from when the matrix lect's
#: own table is silent. NOT ``_TABLES.values()``: that scan hands one lect's cited
#: adaptation to another, which the comment inside ``_project`` licenses only on the
#: observation that "where several tables name it they have so far agreed".
#:
#: :data:`_MAGHREBI_MAP` is the first table to break that condition. It is the only
#: one naming /ʁ y ø œ/, its values are cited for the Maghreb and for a French donor,
#: and a scan over every table therefore handed Heath's Moroccan vowel merger to
#: Levantine and Gulf speakers: 24 lects that declare a mid vowel began reading /ø/
#: as [u], and ``ar-LB``'s *chauffeur* moved on a source that says nothing about
#: Levantine. That is the "borrowing a neighbour's map" this module's own docstring
#: says the per-lect design exists to prevent.
#:
#: A Maghrebi lect loses nothing: all five mappings are in its OWN table, so
#: :func:`_map_segments` applies them and never reaches the projector.
_BORROWABLE_TABLES = (SEGMENT_MAP, _EGYPTIAN_MAP, _LEVANTINE_MAP, _DEFAULT_MAP)


@functools.lru_cache(maxsize=256)
def nativization_table(lang: str) -> Dict[str, str]:
    """The nativisation map for matrix *lang*, by walking o2i's parent chain.

    *lang* is resolved to a spec code (:func:`arbtok.dialects.spec_for_lang`), then
    the code and each of its ancestors is tried against :data:`_TABLES` in order,
    so ``ar-EG`` takes the Egyptian table, ``ar-LB`` inherits the Levantine one
    (``ar-LB`` → ``ar-x-levantine``), and ``ar-KW`` — whose chain
    ``ar-x-gulf`` → ``ar-x-peninsular`` → ``arb`` carries no table — falls back to
    the conservative :data:`_DEFAULT_MAP`. Cached; the returned dict is read-only.
    """
    from arbtok.dialects import spec_for_lang
    from orthography2ipa import get, resolve

    # A table is keyed by the code it was cited for, and orthography2ipa may install
    # that lect under its ISO 639-3 key, so the keys are resolved before the walk.
    tables = {resolve(key): table for key, table in _TABLES.items()}
    code: Optional[str] = spec_for_lang(lang)
    seen = set()
    while code and code not in seen:
        table = tables.get(code)
        if table is not None:
            return table
        seen.add(code)
        try:
            code = get(code).primary_parent
        except Exception:
            break
    return _DEFAULT_MAP


#: /ŋ/ is not a simple substitution (Alhoody §5.1.10): [n] before /k/, [nɡ] else.
_NG = "ŋ"

_LATIN = re.compile(r"[A-Za-z]")


#: Loans that are already Arabic words, keyed by donor tag then by the donor spelling
#: lowercased. The value is the settled Arabic reading, before the matrix lect's own
#: inventory is applied to it.
#:
#: Nativisation adapts a donor pronunciation. That is the right account of a nonce
#: borrowing and the wrong one of an established loan: `model` did not enter Arabic
#: from modern English /ˈmɒdəl/, it entered long ago and has been an Arabic word since,
#: with a lexicalised form that no longer tracks the donor. Adapting the English reading
#: gives *mudal*, which nobody says; the Arabic word is *muːdiːl*, which this package's
#: own Arabic lexicon already carries as الْمُودِيلُ → aːlmuːdiːl. Integrated loans are
#: looked up, nonce borrowings are derived (Poplack & Sankoff 1984).
#:
#: The value is IPA and not the Arabic spelling, which was tried first and is wrong.
#: Arabic has no letters for [o] and [e], so a loan spelling presses و ي ا into those
#: roles, and reading it with the native mater-lectionis rules lengthens vowels that are
#: not long -- أوتوماتيك comes out [ʔuːtuːmaːtiːk] where the shipped gold pins
#: [ʔotomaˈtik] for that very spelling in both ar-JO and ar-LB, and فيديو ends in [o]
#: rather than [uː], as the bundled Arabic lexicon has it twice (فيديو → feːdiːjo,
#: الفيديو → ælfiːdiːjo).
#:
#: Keyed by donor rather than by lect. The borrowing route is the donor's, so a French
#: *automatique* and an English *automatic* need not land on the same reading -- but no
#: French entries ship, because none of the values could be cited.
#:
#: A value is returned as it stands, WITHOUT the inventory projection a nativised form
#: goes through. That projection lands a donor phone on the nearest thing the matrix
#: declares; these are not donor phones, they are the Arabic word, and putting them
#: through it lengthened أوتوماتيك to ʔoːtoːmatik on the 22 lects declaring /oː/ and no
#: short /o/.
ESTABLISHED_LOANS: Dict[str, Dict[str, str]] = {
    "en-GB": {
        "model": "muːdiːl",
        "video": "fiːdjo",
        "automatic": "ʔotomatik",
    },
}


def _established(word: str, donor: str) -> Optional[str]:
    """The settled reading for *word*, or None. Accent- and case-insensitive.

    The table belongs to the spec that orthography2ipa reads *donor* with, so ``en``
    and ``en_GB`` read the ``en-GB`` table. A code that names a spec only by
    nearest-language guessing reads none.
    """
    from orthography2ipa import resolve, resolves_exactly

    if not resolves_exactly(donor):
        return None
    table = ESTABLISHED_LOANS.get(resolve(donor))
    if not table:
        return None
    key = unicodedata.normalize("NFD", word.strip().lower())
    key = "".join(c for c in key if not unicodedata.combining(c))
    return table.get(key)


def is_latin(word: str) -> bool:
    """True when *word* is written in Latin letters."""
    return bool(_LATIN.search(word))


#: Multi-character IPA segments that must not be split: affricates, long vowels and
#: the diphthongs the donor maps name. Longest-first at use.
_LIGATURES = tuple(sorted(
    set(SEGMENT_MAP) | {"tʃ", "dʒ", "ts", "dz", "aː", "iː", "uː", "eː", "oː"},
    key=len, reverse=True,
))

_COMBINING = "ːʰʲˤ̃"
_LENGTH = "ː"


def segment_ipa(ipa: str) -> List[str]:
    """Split an IPA string into phonemes.

    Not ``orthography2ipa.inventory.tokenize``: that matches greedily against a
    spec's declared readings, and a declared reading may be a whole syllable — it
    segments ``miːtɪŋ`` as ``miː | t | ɪ | ŋ``, and a guest segment that is really a
    consonant plus a vowel gets adapted as if it were one sound. A phoneme is what
    a map is stated over, so a phoneme is what we cut.
    """
    out: List[str] = []
    i = 0
    while i < len(ipa):
        for lig in _LIGATURES:
            if ipa.startswith(lig, i):
                out.append(lig)
                i += len(lig)
                break
        else:
            j = i + 1
            while j < len(ipa) and ipa[j] in _COMBINING:
                j += 1
            out.append(ipa[i:j])
            i = j
    return out


@functools.lru_cache(maxsize=32)
def _targets(lang: str) -> Tuple[str, ...]:
    """The phonemes a guest may be projected ONTO: *lang*'s own, and only those.

    The declared inventory also carries multi-segment readings — a grapheme that
    spells a whole syllable contributes its whole reading — and those are not
    phonemes and cannot be projection targets. A guest segment must land on a
    single sound.

    The cut is :func:`segment_ipa`, not ``ipa_tokenize``. Asking the spec whether
    one of its own declared readings is a single token is circular — it answers yes
    *because* it declared it — so ``al``, ``bil``, ``kal``, ``ʔa`` and 2,744 other
    article and clitic readings across the Arabic specs were offered to the
    projector as if they were sounds. French /y/ came back ``bi``: one guest vowel
    replaced by a syllable, on 34 lects. A phoneme is what this module cuts
    everywhere else, so it is what decides membership here.
    """
    spec = G2P(lang).spec
    return tuple(sorted(
        p for p in phoneme_inventory(spec) if p and len(segment_ipa(p)) == 1
    ))


#: Where the feature metric cannot discriminate, and ONLY there. A tie means the
#: matrix declares nothing of that quality at all: every candidate comes back at the
#: same constant distance, and `min` would then return whichever sorts first. A mid
#: vowel with nowhere mid to go takes the high vowel of its own backness and
#: rounding rather than the low one alphabetical order lands on.
#:
#: This is not the general behaviour of three-quality systems. Alhoody (2019) §6.1.8
#: (p. 121) says a lect that has [oː] takes it for English /əʊ, ɔː/ (44 of 64 tokens),
#: and Hafez (1996) keeps mid vowels in Egyptian loans (kwafeer, doktoor). What
#: licenses this table is the narrow case, no mid quality available, so the nearest
#: high one of the same backness and rounding, plus the loans' own spelling with wāw:
#: داونلود, موبايل, أوكي. A lect that declares a mid vowel never reaches here.
_RAISED = {"o": "u", "ɔ": "u", "e": "i", "ɛ": "i", "ø": "i", "œ": "i"}

#: An alveolar affricate the matrix lacks keeps its frication and loses its closure.
#: No source read counts /ts/ or /dz/; the value is inferred from the affricate that is
#: counted: Alhoody (2019) §5.1.6, table 9 (p. 66), has /tʃ/ → [ʃ] in 8 of 13 tokens,
#: a kept [tʃ] in the other 5 and the bare stop in none. The metric cannot decide it,
#: because a feature table that has affricates puts /ts/ nearest to [t].
_DEAFFRICATED = {"ts": "s", "dz": "z"}


@functools.lru_cache(maxsize=4096)
def _project(segment: str, lang: str) -> Optional[str]:
    """The phoneme of *lang* that is closest to *segment*, by phonological features.

    The generic answer, for a donor nobody has studied against this matrix. A cited
    map beats it wherever one exists — measured adaptation beats feature arithmetic,
    because what a speaker actually does is not always what the features predict
    (Alhoody's /tʃ/ → [ʃ], where the nearest Arabic segment by features is /dʒ/).
    """
    targets = _targets(lang)
    if not targets:
        return None
    if segment in targets:
        return segment
    # The cited tables are asked before the metric: on ar-MA and ar-DZ the metric's
    # unique answer for ð is [dʒ], where every cited table naming ð says [d].
    #
    # Only a lect that does NOT declare the segment reaches here, so a lect keeping its
    # own interdentals is untouched. Where several tables name it they have so far
    # agreed; the first that the matrix can pronounce wins, and that order is arbitrary
    # if they ever disagree.
    for table in _BORROWABLE_TABLES:
        cited = table.get(segment)
        if cited is not None and cited in targets:
            return cited
    fricative = _DEAFFRICATED.get(segment)
    if fricative in targets:
        return fricative
    scored = [(segment_distance(segment, t), t) for t in targets]
    best = min(d for d, _ in scored)
    tied = sorted(t for d, t in scored if d == best)
    if len(tied) == 1:
        return tied[0]
    # The metric returns one constant for every candidate when the guest's quality is
    # absent from the matrix, and a tie would go to whichever sorts first ([o] to [a]).
    base, length = (segment[:-1], segment[-1]) if segment.endswith("ː") else (segment, "")
    raised = _RAISED.get(base)
    for candidate in (raised + length, raised) if raised else ():
        if candidate in targets:
            return candidate
    # A short vowel with no cited mapping of its own follows what the tables do with its
    # long counterpart (every cited table maps ɜː to [a]).
    if not length:
        for table in _BORROWABLE_TABLES:
            cited = table.get(segment + "ː")
            if cited is not None:
                short = cited[:-1] if cited.endswith("ː") else cited
                if short in targets:
                    return short
    return tied[0]


def _map_segments(segments: Sequence[str], lang: str) -> List[str]:
    seg_map = nativization_table(lang)
    out: List[str] = []
    for i, seg in enumerate(segments):
        if seg == _LENGTH:
            # A length mark the donor segmentation left on its own (əː is cut ə | ː)
            # lengthens the segment before it; it is not a sound to project.
            out.append(seg)
            continue
        if seg == _NG:
            nxt = segments[i + 1] if i + 1 < len(segments) else ""
            # [n] before /k/, [nɡ] elsewhere — meeting → -inɡ, pancreas → ban.k…
            out.append("n" if nxt == "k" else "nɡ")
            continue
        cited = seg_map.get(seg)
        if cited is not None:
            # A cited mapping still has to land inside the matrix inventory —
            # a table written for a Gulf lect may name a segment MSA lacks, and
            # the adaptation literature's own principle applies to the mapped
            # value too: it surfaces as the nearest native segment.
            out.append("".join(
                t if t in _targets(lang) else (_project(t, lang) or t)
                for t in segment_ipa(cited)
            ))
            continue
        projected = _project(seg, lang)
        out.append(projected if projected is not None else seg)
    return out


def guest_script(word: str) -> Optional[str]:
    """The script *word* is written in, or ``None`` for Arabic script.

    A script is not a language. This says only what alphabet the word uses, which
    is where the caller's knowledge has to take over.
    """
    for char in word:
        if not char.isalpha():
            continue
        name = unicodedata.name(char, "")
        for script in DONOR_BY_SCRIPT:
            if name.startswith(script.upper()):
                return script
        if name.startswith("ARABIC"):
            return None
    return None


def nativize(donor_ipa: str, lang: str, donor: str = DONOR_LANG) -> str:
    """Map *donor_ipa* into the phonology of *lang*.

    The donor's stress is dropped: it is re-derived by the matrix language's own
    rule over the adapted form, which is why *album* comes out [ʔalˈbuːm] and not
    [ˈʔalbuːm].
    """
    stripped = donor_ipa.replace("ˈ", "").replace("ˌ", "")
    return "".join(_map_segments(segment_ipa(stripped), lang))


def transliterate(
    word: str, lang: str, donor: Optional[str] = None, strict: bool = False,
    donor_lexicons: Optional[Mapping[str, Mapping[str, str]]] = None,
) -> Optional[str]:
    """Read a foreign-script *word* as a speaker of *lang* would say it.

    *lang* is the **matrix** — the language actually being spoken, and the one with
    the last word on every symbol emitted. Any orthography2ipa variety works, so the
    same English word is adapted differently for Najdi and for MSA, out of each
    one's own declared inventory.

    *donor* is the language the word comes FROM. It is the caller's to name, because
    a script does not determine a language: Latin letters spell English, French and
    *Arabizi* (Arabic in Latin letters) alike. When it is not given, the script is
    used as a weak guess (:data:`DONOR_BY_SCRIPT`).

    Every segment lands on the nearest phoneme *lang* declares — loanword
    adaptation never drops a word; a speaker says *something*, and what they say
    is the closest native sound (Alhoody 2019 §5; Hafez 1996). So the MSA
    reading of *meeting* maps the final /ɡ/ onto MSA's nearest segment instead
    of refusing the word.

    ``strict=True`` restores the refusal contract for linguistic callers:
    ``None`` when the adapted form would need a phoneme *lang* does not declare,
    because for analysis a symbol with no embedding is not a pronunciation.

    *donor_lexicons* replaces the bundled lexicon of each donor it names
    (:func:`arbtok.donor_lexicon.donor_engine`).
    """
    if donor is None:
        script = guest_script(word)
        donor = DONOR_BY_SCRIPT.get(script or "", DONOR_LANG)

    # An established loan is already an Arabic word, not a donor phone, so it is
    # returned without the inventory projection below, which would lengthen
    # أوتوماتيك to ʔoːtoːmatik on the lects declaring /oː/ and no short /o/.
    settled = _established(word, donor)
    if settled is not None:
        return settled
    # The donor's own lexicon, if this package ships one for it (arbtok.donor_lexicon).
    try:
        donor_ipa = donor_engine(donor, donor_lexicons).transcribe_word(word)
    except Exception:
        return None
    if not donor_ipa:
        return None
    adapted = nativize(donor_ipa, lang, donor=donor)

    spec = G2P(lang).spec
    declared = phoneme_inventory(spec) | {_LENGTH}
    outside = [t for t in ipa_tokenize(adapted, spec) if t not in declared]
    if outside:
        if strict:
            return None
        # Project each residual symbol onto the nearest declared phoneme: the word
        # is pronounced, not dropped.
        for t in set(outside):
            repl = _project(t, lang)
            if repl is not None:
                adapted = adapted.replace(t, repl)
    return adapted

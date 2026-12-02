"""arbtok, as steps orthography2ipa can run.

arbtok is an engine built ON orthography2ipa — it is not a plugin to it. But the
*pieces* it owns are exactly the steps orthography2ipa made pluggable, and there
is no reason to keep them locked inside one package:

===============  ========================================================
Pipeline field   what arbtok contributes
===============  ========================================================
``expand``       prepare the text to be spoken: spoken forms and canonical
                 Unicode (:func:`arbtok.textnorm.normalize_for_tts`)
``mark``         restore the tashkeel the writing omits, under the lattice's
                 guard — the model proposes, the lattice disposes
``rescore``      the Arabic morpho-phonology no grapheme table can express:
                 sun-letter assimilation, hamzat al-waṣl, the hamza carrier,
                 the consonantal glide
``sandhi``       what happens BETWEEN words: idghām/iqlāb, the pause that
                 removes a case ending, waṣl
===============  ========================================================

Passed in a Pipeline, these make plain orthography2ipa able to transcribe
**undiacritized** Arabic — which it cannot do alone, and by design: its input
contract is diacritized text and it ships no weights::

    from orthography2ipa import G2P
    from arbtok.o2i_plugins import pipeline
    G2P("ar").transcribe("كتب")                                     # 'ˈktb' — no vowels to read
    G2P("ar", pipeline=pipeline("ar")).transcribe("كتب")            # 'ˈkatab'

Note the second line. The steps are **passed**, not merely installed. Installing
arbtok must not silently change what orthography2ipa says about Arabic — the
caller asks for it, in code, where anyone reading the call site can see that a
model is putting the vowels in.

The classes are plain objects that :func:`pipeline` passes to the
:class:`~orthography2ipa.Pipeline` fields. The named entry points
(``plugins={"normalize": "arbtok"}``) still resolve to them until orthography2ipa
8.0.0 removes ``plugins=``. That resolver reads ``normalize``, ``rescorers``,
``apply``, ``language_codes`` and ``priority``, and checks no base class.
"""

from __future__ import annotations

import functools
import unicodedata
from typing import TYPE_CHECKING, List, Sequence

from orthography2ipa import SandhiPlugin

if TYPE_CHECKING:
    from orthography2ipa import Pipeline

__all__ = [
    "ArbtokDiacritizer",
    "ArbtokRescorers",
    "ArbtokSandhi",
    "pipeline",
]


def _arabic_codes() -> List[str]:
    """Every Arabic variety arbtok speaks for, read from the orthography2ipa
    registry — not pinned in a list here.

    :func:`arbtok.dialects.supported_lects` already enumerates the ``ar*`` specs
    installed upstream; a second hand-kept copy drifts the moment o2i registers a
    new lect (a Saudi variety, a qeltu group, a Sahelian code). Deriving the
    ``language_codes`` the plugins advertise from that same source means a spec
    added upstream is spoken for the instant it is installed, with no list to
    update in step.
    """
    from arbtok.dialects import supported_lects

    return [lect.code for lect in supported_lects()]


class ArbtokDiacritizer:
    """Put back the vowels the writing leaves out — guarded by the lattice.

    Restoring tashkeel is a statistical problem, so it belongs to a model. But a
    model asked to write into a word can write anything, and downstream that is
    undetectable — the phonemizer will faithfully transcribe the hallucination.
    So the model proposes and the lattice disposes: only act where the writing is
    actually silent, never overwrite a human's marks, and refuse a result the
    variety's grapheme table does not license (:mod:`arbtok.diacritize`).
    """

    #: Which generator answers a word nobody has written down. ``lattice`` tokenizes
    #: one constrained-argmax guess and refuses it if the orthography does not license
    #: it; ``fusion`` enumerates the licensed readings and lets rawi score them.
    #:
    #: The default is ``lattice`` and the reason is a measurement rather than a
    #: preference. On a code-switched gold of 881 rows across 44 lects (the shipped gold
    #: has 843 rows in 46 lects, and no script in the repository repeats this
    #: measurement), scored per character position against the editor-authored
    #: vocalization: rawi alone 0.1757, lattice 0.0989, fusion 0.1012. Fusion is 52
    #: positions in 22,800 behind
    #: the simpler path — about one standard error before within-sentence correlation
    #: widens it — so that gold cannot separate them, and the cheaper path wins a tie.
    #:
    #: Pass ``path="fusion"`` to select the other one. It exists so the comparison
    #: can be re-run on a gold that might separate them; it is not dead code and it
    #: is not the default.
    PATHS = ("lattice", "fusion")

    def __init__(self, path: str = "lattice") -> None:
        if path not in self.PATHS:
            raise ValueError(
                f"path={path!r} is not one of {self.PATHS}. Refusing rather than "
                "falling back: a typo that silently kept the default would read "
                "exactly like the setting working."
            )
        self.path = path
        self._by_lang: dict = {}

    def normalize(self, text: str, lang: str) -> str:
        if lang not in self._by_lang:
            if self.path == "fusion":
                from arbtok.fusion import FusionDiacritizer as _D
            else:
                from arbtok.diacritize import LatticeDiacritizer as _D
            self._by_lang[lang] = _D(lang=lang)
        return self._by_lang[lang].diacritize(text)

    @property
    def language_codes(self) -> List[str]:
        return _arabic_codes()


class ArbtokRescorers:
    """The Arabic morpho-phonology the shared grapheme table cannot express.

    Sun-letter assimilation (the lām of ⟨ال⟩ into a following coronal), hamzat
    al-waṣl, a hamza carrier before a sukūn, the otiose alif after tanwīn
    al-fatḥ. These are rules about *words*, not about *letters*, which is why they
    are rescorers and not grapheme entries.
    """

    #: orthography2ipa's ``who_answers`` and ``get_rescorers`` sort the entry-point
    #: rescorers by this value. 50 is the default of its ``RescorerPlugin``.
    priority = 50

    def rescorers(self, lang: str) -> Sequence:
        from arbtok.lattice import DEFAULT_RESCORERS

        return list(DEFAULT_RESCORERS)

    @property
    def language_codes(self) -> List[str]:
        return _arabic_codes()


class ArbtokSandhi(SandhiPlugin):
    """What happens between words.

    A final /n/ takes the shape of what follows it — مِنْ رَبِّهِمْ is *mir
    rabbihim*, مِنْ بَيْتِكَ is *mim bajtika*. A pause removes a case ending, and
    takes a tāʾ marbūṭa with it, because the tāʾ was only voiced by the ending that
    just left.

    The spelling is not redundant here: whether a word ends in a case ending is a
    fact about the page, and guessing it from the last characters of the IPA
    confuses an ending with a stem — the ``-in`` of قَاضٍ is an ending and the
    ``-in`` of مُؤْمِن is the word.
    """

    def apply(
        self,
        words: Sequence[str],
        surfaces: Sequence[str],
        pausal: Sequence[bool],
        lang: str,
    ) -> List[str]:
        from arbtok.sandhi import apply_cross_word

        # orthography2ipa places stress per word BEFORE sandhi runs, so the IPA
        # arriving here carries a mark that arbtok's own pipeline has not applied
        # yet: `ˈmin` is still *min*, and a rule matching on the shape of a word
        # would miss it. Strip the marks for the match, put them back after — the
        # rewrite is at the word's END, so a leading mark survives untouched.
        # The mark sits INSIDE the word (maˈdiːnatun), so it has to go back where
        # it was — not on the front. Sandhi only ever rewrites a word's END (a
        # final /n/ assimilates; a pause removes a case ending), so the mark's
        # index is stable, and it is dropped only if the word shrank past it.
        stripped, marks = [], []
        for w in words:
            idx = next((i for i, ch in enumerate(w) if ch in "ˈˌ"), None)
            marks.append((idx, w[idx]) if idx is not None else None)
            stripped.append(w.replace("ˈ", "").replace("ˌ", ""))

        # arbtok models the pause as a punctuation token; orthography2ipa hands it
        # to us as a flag, because it has already dropped the punctuation.
        rows = []
        for ipa, surface, at_pause in zip(stripped, surfaces, pausal):
            rows.append((ipa, surface, False))
            if at_pause:
                rows.append(("", "", True))   # the pause itself

        rewritten = apply_cross_word(rows, lang=lang)

        restored = []
        for word, mark in zip(rewritten, marks):
            if mark is None or mark[0] > len(word):
                restored.append(word)
            else:
                idx, ch = mark
                restored.append(word[:idx] + ch + word[idx:])
        return restored

    @property
    def language_codes(self) -> List[str]:
        return _arabic_codes()


def _base(text: str) -> str:
    """*text* in NFD, without its combining marks: what orthography2ipa compares."""
    return "".join(ch for ch in unicodedata.normalize("NFD", text)
                   if unicodedata.category(ch) != "Mn")


def _keep_letters(original: str, proposed: str) -> str:
    """*proposed* with the letters of *original*, so only marks are added.

    A model letter stays when its NFD base is the written letter: ⟨أ⟩ for a bare
    ⟨ا⟩ is a hamza mark on the same letter. Any other swap, ⟨ة⟩ for ⟨ه⟩ or ⟨ى⟩ for
    ⟨ي⟩, gets the written letter back, as :func:`arbtok.diacritize.repair_skeleton`
    does. A word whose letters do not align keeps its written form.
    """
    from arbtok.diacritize import _MARKS, strip_marks

    if _base(original) == _base(proposed):
        return proposed
    letters = strip_marks(original)
    if len(letters) != len(strip_marks(proposed)):
        return original
    out, i = [], 0
    for ch in proposed:
        if ch in _MARKS:
            out.append(ch)
            continue
        out.append(ch if _base(ch) == _base(letters[i]) else letters[i])
        i += 1
    kept = "".join(out)
    return kept if _base(kept) == _base(original) else original


def pipeline(lang: str = "ar", path: str = "lattice") -> "Pipeline":
    """The orthography2ipa :class:`~orthography2ipa.Pipeline` arbtok builds for *lang*.

    ``expand`` is :func:`arbtok.textnorm.normalize_for_tts`. ``mark`` restores the
    tashkeel through :class:`ArbtokDiacritizer` and keeps the written letters, as
    the ``mark`` contract requires. ``rescore`` and ``sandhi`` carry arbtok's
    morpho-phonology and its cross-word rules::

        G2P("ar", pipeline=pipeline("ar")).transcribe("كتب")
    """
    from orthography2ipa import Pipeline

    from arbtok.textnorm import normalize_for_tts

    diacritizer = ArbtokDiacritizer(path)

    def mark(text: str) -> str:
        proposed = diacritizer.normalize(text, lang)
        written, marked = text.split(" "), proposed.split(" ")
        if len(written) != len(marked):
            marked = [diacritizer.normalize(w, lang) if w else w for w in written]
        return " ".join(_keep_letters(w, m) for w, m in zip(written, marked))

    return Pipeline(
        expand=functools.partial(normalize_for_tts, lang=lang),
        mark=mark,
        rescore=tuple(ArbtokRescorers().rescorers(lang)),
        sandhi=ArbtokSandhi(),
    )

"""The rawi flagship ensemble, read through text2tashkeel — the ONLY
diacritization model arbtok consults at runtime.

text2tashkeel owns the model and its contract (``Diacritizer.logits``,
``.decode`` and the orthography constraints): ``rawi-ensemble`` is a stitched
``rawi-v2 + rawi-v3`` gated ensemble (rawi-v2 decides WHERE a mark goes,
rawi-v3's value head decides WHICH) whose ``logits`` rows keep the value head's
per-class scores, with the gate in class 0. That gives every caller the
ensemble's decision **as a distribution** — which is what lets the writing
constrain the decision (mask, below) and lets the lattice score licensed
readings (:mod:`arbtok.fusion`). The model file is in the text2tashkeel wheel,
so it loads offline.

The scorer (:mod:`arbtok.fusion`), the guarded generator
(:mod:`arbtok.diacritize`) and the convenience wrapper (:mod:`arbtok.tashkeel`)
all read this one model — they are decision rules over one distribution.

Decision-time constraints (``text2tashkeel.orthography``): because the
distribution is available, :meth:`EnsembleDiacritizer.diacritize` masks the
classes the writing contradicts *before* the argmax — the model cannot rewrite a
letter the writing spells (the madda-destruction class of errors) and cannot
overwrite a mark a human wrote, because the classes that would do either are
never choosable at all.
"""

from __future__ import annotations

import unicodedata
from functools import lru_cache

import numpy as np
from text2tashkeel import (
    ORTHOGRAPHIC_MARKS, Diacritizer, allowed_classes, pinned_class,
    register_model, source_marks,
)

#: The text2tashkeel model name of the stitched flagship ensemble.
DEFAULT_MODEL = "rawi-ensemble"


class EnsembleDiacritizer:
    """Read a stitched rawi ensemble through text2tashkeel.

    rawi normalizes to NFD (أ → ا + hamza) and drops Unicode symbol (``So``)
    characters; marks (category ``Mn``) are stripped so the model always predicts
    from a bare skeleton, and are re-applied only to letters (``L*``).
    """

    def __init__(self, model: str = DEFAULT_MODEL, providers=None) -> None:
        # threads=1: multithreaded int8 reductions are not bit-reproducible, and
        # an argmax near-tie then flips from run to run.
        self.model = Diacritizer(model, providers=providers, threads=1)
        # One call loads the session, so a wrong model fails here.
        self._classes = list(self.model.logits("\u0628")[2])

    @property
    def classes(self):
        """The diacritic-class strings, indexed by class id."""
        return self._classes

    @staticmethod
    def _normalize(text: str) -> str:
        return "".join(
            c for c in unicodedata.normalize("NFD", text)
            if unicodedata.category(c) != "So"
        )

    def logits(self, text: str):
        """Return ``(bare, logits[T, C], classes)`` — the raw distribution, before
        any decision. ``bare`` is the NFD base sequence the model saw; ``logits``
        is ``None`` when there is nothing to mark.

        Raw and unconstrained by design: masking is a *decision-time* concern,
        and a scorer (fusion) applies its own constraints — the variety's
        licensing — instead of the generic orthographic ones."""
        return self.model.logits(text)

    def decode(self, bare: str, class_ids) -> str:
        """Recompose *bare* with one class id per character (NFC)."""
        return self.model.decode(bare, class_ids)

    def _constrained_argmax(self, text: str, bare: str, logits) -> np.ndarray:
        """Argmax under the orthographic mask of ``text2tashkeel.orthography``.

        The classes that contradict the source are removed BEFORE the argmax: a
        letter the writing spells (hamza, madda) cannot be rewritten, and a mark
        a human already wrote is pinned to exactly what is written. Where the
        writing is silent the model stays free — restoring a hamza to a
        defectively-spelled alif is its documented job, not a bug.
        """
        src_bare, src_marks = source_marks(text, self._normalize)
        if src_bare != bare or len(src_marks) != len(bare):
            # The decompositions disagree, so a mask built from one cannot be
            # trusted against the other. Decide unconstrained rather than guess.
            return logits.argmax(-1)
        classes = self.classes
        out = np.empty(len(bare), dtype=np.int64)
        for i, ch in enumerate(bare):
            if not unicodedata.category(ch).startswith("L"):
                out[i] = 0
                continue
            marks = src_marks[i]
            if marks - ORTHOGRAPHIC_MARKS:
                # The writing already says it. Pin to exactly what is written.
                pin = pinned_class(classes, marks)
                if pin >= 0:
                    out[i] = pin
                    continue
            allowed = allowed_classes(classes, marks, allow_restoration=True, letter=ch)
            row = logits[i]
            out[i] = max(allowed, key=lambda j: row[j]) if allowed else 0
        return out

    def diacritize(self, text: str) -> str:
        """Return *text* with the ensemble's constrained-argmax reading applied.

        The generator's decision rule: mask the classes the writing contradicts,
        then take the best of what remains (:meth:`_constrained_argmax`)."""
        bare, logits, _ = self.logits(text)
        if not bare:
            return text
        return self.decode(bare, self._constrained_argmax(text, bare, logits))


@lru_cache(maxsize=None)
def _build_ensemble(model_path, vocab_path) -> EnsembleDiacritizer:
    if model_path is None:
        return EnsembleDiacritizer()
    name = f"arbtok:{model_path}"
    register_model(name, str(model_path), None if vocab_path is None else str(vocab_path),
                   arch="stitched")
    return EnsembleDiacritizer(name)


def get_ensemble(model_path=None, vocab_path=None) -> EnsembleDiacritizer:
    """A shared, lazily-built ensemble reader (one session per model).

    With no paths it reads text2tashkeel's ``rawi-ensemble``. *model_path* and
    *vocab_path* name another stitched export with pre-argmax logits over the
    same class vocabulary; it is registered in text2tashkeel under the path.
    Cached per (model_path, vocab_path), so the default pair builds one reader.
    """
    return _build_ensemble(model_path, vocab_path)

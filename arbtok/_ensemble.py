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
distribution is available, :meth:`EnsembleDiacritizer.diacritize` (text2tashkeel's
constrained decode with ``allow_restoration=True``) masks the
classes the writing contradicts *before* the argmax — the model cannot rewrite a
letter the writing spells (the madda-destruction class of errors) and cannot
overwrite a mark a human wrote, because the classes that would do either are
never choosable at all.
"""

from __future__ import annotations

import unicodedata
from functools import lru_cache

from text2tashkeel import Diacritizer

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
        self._restoring = Diacritizer(model, providers=providers, threads=1,
                                      allow_restoration=True)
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

    def diacritize(self, text: str) -> str:
        """Return *text* with the ensemble's constrained reading applied.

        text2tashkeel masks the classes the writing contradicts before the
        argmax, lets the model restore a hamza on a silent letter, and keeps
        each input character, non-Arabic marks included."""
        return self._restoring.diacritize(text)


@lru_cache(maxsize=None)
def _build_ensemble(model: str) -> EnsembleDiacritizer:
    return EnsembleDiacritizer(model)


def get_ensemble(model: str = DEFAULT_MODEL) -> EnsembleDiacritizer:
    """A shared, lazily-built ensemble reader (one session per model).

    *model* is a text2tashkeel model name; a caller with its own stitched export
    registers it with ``text2tashkeel.register_model`` and passes that name."""
    # A positional cache key: get_ensemble() and get_ensemble(DEFAULT_MODEL) share one reader.
    return _build_ensemble(model)

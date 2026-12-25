"""Write the orthography2ipa IR fragment that carries arbtok's loanword reading for one lect.

    python scripts/loom_fragment.py --lect arz-EG --out arz-EG.contact.json

The fragment has one `contact` part for Latin script: the established loans, the
donor reading of each word of the bundled lexicon, the ŋ rewrite, and arbtok's own reading of every donor segment
(arbtok.translit): the cited map of the lect's zone, else arbtok's projection. The
segments are the donor phonemes and arbtok's ligatures, so a diphthong such as eɪ maps
as one unit, as `translit.segment_ipa` cuts it.
"""
import argparse
import functools
import json
from pathlib import Path

from orthography2ipa import phoneme_set, resolve
from orthography2ipa.ir.compiler import build_ir
from orthography2ipa.ir.interpreter import Interpreter

from arbtok import translit
from arbtok.donor_lexicon import bundled_path, donor_engine

IR_VERSION = 1


@functools.lru_cache(maxsize=None)
def donor_words(code: str) -> dict:
    """arbtok's donor reading of each word of the bundled lexicon. The donor engine gives it,
    because a weak form of the spec, such as English *a*, comes before the lexicon row."""
    path = bundled_path(code)
    if path is None:
        return {}
    engine = donor_engine(code)
    words = (line.split("\t", 1)[0] for line in path.read_text(encoding="utf-8").splitlines()
             if line and not line.startswith("#"))
    return {word: engine.transcribe_word(word) for word in words}


def phone_map(lect: str, donor: str, words: dict) -> dict:
    """arbtok's reading in *lect* of each segment of the donor phoneme set, of arbtok's
    ligatures and of the donor lexicon *words*. ŋ is left out: the rewrite and its own
    entry handle it."""
    segments = set(phoneme_set(donor)) | set(translit._LIGATURES)
    for ipa in words.values():
        segments.update(translit.segment_ipa(ipa.replace("ˈ", "").replace("ˌ", "")))
    segments -= {"ŋ", "ː"}
    return {seg: "".join(translit._map_segments([seg], lect)) for seg in sorted(segments)}


def ng_reading(lect: str) -> str:
    """arbtok's reading of donor ŋ: its ŋ mapping, then the projection that
    `translit.transliterate` applies to a symbol the lect does not declare."""
    segments = translit.segment_ipa(translit.nativize("ŋ", lect))
    return "".join(translit._project(seg, lect) for seg in segments)


@functools.lru_cache(maxsize=None)
def donor_reader(code: str) -> Interpreter:
    return Interpreter(build_ir(code))


def fragment(lect: str) -> dict:
    """The fragment for *lect*.

    Raises:
        ValueError: orthography2ipa refuses the fragment or changes an established
            loan, so the lect cannot be exported.
    """
    donor = resolve(translit.DONOR_BY_SCRIPT["Latin"])
    lexicon = donor_words(donor)
    doc = {
        "ir_version": IR_VERSION,
        "langs": [lect],
        "contact": [{
            "script": "Latn",
            "donor": donor,
            "words": dict(sorted(translit.ESTABLISHED_LOANS.get(donor, {}).items())),
            "donor_words": dict(sorted(lexicon.items())),
            "rewrite": [{"pattern": "ŋ(?=k)", "template": "n"}],
            "map": {**phone_map(resolve(lect), donor, lexicon), "ŋ": ng_reading(resolve(lect))},
        }],
    }
    try:
        ir = build_ir(resolve(lect), fragments=[doc])
    except ValueError as error:
        raise ValueError(f"lect {lect} cannot be exported: {error}") from error
    # The compiled reader applies the segment map to an established loan too, and
    # `translit.transliterate` returns the loan as it stands.
    reader = Interpreter(ir, donors={donor: (donor_reader(donor), lexicon)})
    for word, loan in doc["contact"][0]["words"].items():
        reading = reader.transcribe_word(word, 1).ipa
        if reading != loan:
            raise ValueError(f"lect {lect} cannot be exported: the established loan "
                             f"{word!r} is {loan!r}, and the fragment reads it {reading!r}")
    return doc


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lect", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        doc = fragment(args.lect)
    except ValueError as error:
        parser.error(str(error))
    part = doc["contact"][0]
    args.out.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{args.lect}: {len(part['words'])} loans, {len(part['donor_words'])} donor words, "
          f"{len(part['map'])} map entries -> {args.out}")


if __name__ == "__main__":
    main()

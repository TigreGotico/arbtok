"""Pin the IPA that arbtok.lattice.word_ipa gives for each lect.

tests/data/ipa_golden.tsv records what the code gives, not what is right. It
exists so that a rule moved out of a lattice rescorer can be checked row by row.
"""
import csv
import importlib.util
from pathlib import Path

import pytest

from arbtok.lattice import word_ipa

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "build_ipa_golden.py"
GOLDEN = Path(__file__).parent / "data" / "ipa_golden.tsv"
RESCORERS = ["SunLetterRescorer", "WaslRescorer"]
MIN_ROWS = 1


def _rows():
    with GOLDEN.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


ROWS = _rows()


def _builder():
    spec = importlib.util.spec_from_file_location("build_ipa_golden", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def built():
    """The table as the builder computes it today: one build for the whole file."""
    return _builder().build()


def test_every_row_is_reproduced():
    wrong = [(r["lang"], r["word"], r["ipa"], word_ipa(r["word"], r["lang"]))
             for r in ROWS if word_ipa(r["word"], r["lang"]) != r["ipa"]]
    assert wrong == []


@pytest.mark.parametrize("name", RESCORERS)
def test_each_rescorer_changes_the_rows_the_file_names(name, built):
    in_file = {(r["lang"], r["word"]) for r in ROWS
               if name in r["rescorers"].split(",")}
    live = {(lang, word) for lang, word, _, names in built
            if name in names.split(",")}
    assert len(in_file) >= MIN_ROWS
    assert live == in_file


def test_the_glide_rescorer_changes_no_row(built):
    """From orthography2ipa 9.1.17a2 the spec reads the glides itself, so removing
    the rescorer changes no pinned row."""
    assert [r for r in ROWS if "ConsonantalGlideRescorer" in r["rescorers"].split(",")] == []
    assert [row for row in built if "ConsonantalGlideRescorer" in row[3].split(",")] == []


def test_the_file_is_what_the_builder_writes(built):
    assert GOLDEN.read_text(encoding="utf-8") == _builder().render(built)

"""Pin the IPA that arbtok.lattice.word_ipa gives for each lect.

tests/data/ipa_golden.tsv records what the code gives, not what is right. It
exists so that a rule moved out of a lattice rescorer can be checked row by row.
"""
import csv
import importlib.util
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from arbtok.lattice import word_ipa

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "build_ipa_golden.py"
GOLDEN = Path(__file__).parent / "data" / "ipa_golden.tsv"
RESCORERS = ["SunLetterRescorer", "WaslRescorer", "HamzaCarrierRescorer",
             "ConsonantalGlideRescorer"]


def _rows():
    with GOLDEN.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


ROWS = _rows()


def _builder():
    spec = importlib.util.spec_from_file_location("build_ipa_golden", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_row_is_reproduced():
    wrong = [(r["lang"], r["word"], r["ipa"], word_ipa(r["word"], r["lang"]))
             for r in ROWS if word_ipa(r["word"], r["lang"]) != r["ipa"]]
    assert wrong == []


@pytest.fixture(scope="module")
def live_changes():
    builder = _builder()
    live = Counter()
    for r in ROWS:
        live.update(builder.changed_by(r["word"], r["lang"], r["ipa"]))
    return live


@pytest.mark.parametrize("name", RESCORERS)
def test_each_rescorer_changes_the_rows_the_file_names(name, live_changes):
    in_file = sum(name in r["rescorers"].split(",") for r in ROWS)
    assert in_file >= 10
    assert live_changes[name] == in_file


def test_the_builder_check_passes():
    done = subprocess.run([sys.executable, "-W", "ignore", str(SCRIPT), "--check"],
                          capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0, done.stderr

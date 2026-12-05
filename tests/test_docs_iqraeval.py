"""Each IqraEval number on docs/benchmarks.md equals benchmarks/iqraeval_results.json."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = json.loads((ROOT / "benchmarks" / "iqraeval_results.json").read_text(encoding="utf-8"))
PAGE = (ROOT / "docs" / "benchmarks.md").read_text(encoding="utf-8")
DEV, TRAIN = RESULTS["splits"]


def errors(split):
    return round(split["diac"]["per"] * split["diac"]["char_len"])


def class_count(split, keep):
    return sum(c for (g, p), c in split["confusions_diac"] if keep(g, p))


def test_the_per_table_matches_the_results_file():
    for label, split in (("dev (2,588 rows, full)", DEV), ("train (5,000-row sample)", TRAIN)):
        assert (split["n"], label.split()[0]) in ((2588, "dev"), (5000, "train"))
        for arm, column in (("diac", "`tashkeel_sentence`, `diacritize=False`"),
                            ("bare", "`sentence`, `diacritize=True`")):
            assert f"| {label} | {arm} | {column} | {split[arm]['per']:.3f} |" in PAGE


def test_the_adjusted_per_matches_the_results_file():
    adjusted, raw = DEV["diac"]["convention_adjusted_per"], DEV["diac"]["per"]
    assert f"is **{adjusted:.3f}** (raw {raw:.3f})" in PAGE
    assert f"{adjusted:.3f} is what a tajwīd-aware" in PAGE


def test_the_confusion_counts_match_the_results_file():
    gem = lambda g, p: g == "ː" and p != "∅"
    tan = lambda g, p: g == "∅" and p in ("in", "un", "tan")
    emph = lambda g, p: (g, p) in (("ɑ", "a"), ("ɪ", "i"), ("ʊ", "u"))
    other = lambda g, p: (g, p) in (("∅", "a"), ("∅", "i"), ("∅", "u"), ("ʔ", "∅"), ("a", "∅"))
    for claim in (f"(dev: {class_count(DEV, gem):,} of {errors(DEV):,} error chars; train\n  5k: "
                  f"{class_count(TRAIN, gem):,} of {errors(TRAIN):,})",
                  f"(dev: {class_count(DEV, tan):,} chars; train 5k: {class_count(TRAIN, tan):,} chars)",
                  f"(dev: {class_count(DEV, emph):,} of {errors(DEV):,} error chars, the",
                  f"{class_count(DEV, other):,} chars combined"):
        assert claim in PAGE, claim


def test_the_results_file_names_the_dataset_commit():
    assert len(RESULTS["dataset_revision"]) == 40
    assert RESULTS["dataset_revision"] in PAGE
    assert RESULTS["orthography2ipa_version"]


def test_the_irab_alt_text_matches_the_figure_data():
    data = json.loads((ROOT / "docs" / "img" / "irab-register.json").read_text(encoding="utf-8"))
    first, second = zip(data["lects"], data["pausal_wer"], data["full_irab_wer"])
    assert f"{first[0]} {first[1]:.3f} in the pausal register against {first[2]:.3f} with full iʿrāb" in PAGE
    assert f"{second[0]} {second[1]:.3f} against {second[2]:.3f}" in PAGE

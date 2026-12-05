"""The committed figure data equals a fresh read of its result file, and each result file names its versions."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
IMG = ROOT / "docs" / "img"


@pytest.mark.parametrize("script", sorted(IMG.glob("plot_[!s]*.py")), ids=lambda p: p.name)
def test_figure_data_matches_its_result_file(script):
    data = script.with_name(script.name[len("plot_"):-len(".py")].replace("_", "-") + ".json")
    before = data.read_text(encoding="utf-8")
    try:
        subprocess.run([sys.executable, str(script)], check=True, cwd=ROOT,
                       env={**os.environ, "DOCS_FIGURES_DATA_ONLY": "1"})
        assert data.read_text(encoding="utf-8") == before
    finally:
        data.write_text(before, encoding="utf-8")


@pytest.mark.parametrize("name", ["lect_results.json", "lect_results_full_irab.json"])
def test_result_file_names_its_versions(name):
    report = json.loads((ROOT / "benchmarks" / name).read_text(encoding="utf-8"))
    assert report["arbtok_version"]
    assert report["orthography2ipa_version"]
    assert len(report["lexicon_revision"]) == 40

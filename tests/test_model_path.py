"""A caller names the text2tashkeel model the diacritizer reads."""
import pytest

from arbtok._ensemble import get_ensemble
from arbtok.diacritize import LatticeDiacritizer


def test_the_default_model_is_one_session():
    assert get_ensemble() is get_ensemble()
    assert get_ensemble("rawi-ensemble") is get_ensemble()


def test_the_default_name_reads_rawi_ensemble():
    d = get_ensemble("rawi-ensemble")
    assert len(d.classes) == 75
    assert d.classes[0] == ""
    assert d.diacritize("كتب") == "كَتَبَ"


def test_the_lattice_passes_the_name_down():
    d = LatticeDiacritizer(lang="ar-EG", model="rawi-ensemble")
    assert d.diacritizer is get_ensemble("rawi-ensemble")


def test_an_unknown_name_is_refused_by_text2tashkeel():
    with pytest.raises(ValueError, match="no-such-model"):
        get_ensemble("no-such-model")

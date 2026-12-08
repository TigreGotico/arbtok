"""A caller can name the rawi export the diacritizer reads.

With no path the reader is text2tashkeel's ``rawi-ensemble``. A path is
registered in text2tashkeel as a stitched model under ``arbtok:<path>``.
"""
import pytest
from text2tashkeel import available_models

from arbtok._ensemble import get_ensemble
from arbtok.diacritize import LatticeDiacritizer


def test_the_default_pair_is_still_one_session():
    """The cache keys on the paths, so asking twice for the default builds once."""
    assert get_ensemble() is get_ensemble()
    assert get_ensemble(None, None) is get_ensemble()


def test_the_default_reader_is_rawi_ensemble():
    classes = get_ensemble().classes
    assert len(classes) == 75
    assert classes[0] == ""
    assert get_ensemble().diacritize("كتب") == "كَتَبَ"


def test_the_diacritizer_passes_the_paths_down():
    d = LatticeDiacritizer(lang="ar-EG", model_path="/nonexistent/rawi.onnx")
    assert d.model_path == "/nonexistent/rawi.onnx"
    with pytest.raises(Exception):
        _ = d.diacritizer
    assert "arbtok:/nonexistent/rawi.onnx" in available_models()


def test_a_missing_model_is_refused_at_load_not_at_the_first_word():
    """A wrong path must fail when it is named, not on some later sentence."""
    with pytest.raises(Exception):
        get_ensemble("/nonexistent/other.onnx")

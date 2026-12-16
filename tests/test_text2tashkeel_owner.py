"""arbtok reads the ensemble and its constraints from text2tashkeel."""
from pathlib import Path

import arbtok
from arbtok._ensemble import get_ensemble


def test_arbtok_has_no_private_copy_of_the_model_or_the_constraints():
    pkg = Path(arbtok.__file__).parent
    assert not (pkg / "orthography.py").exists()
    assert not (pkg / "models" / "rawi_ensemble.logits.int8.onnx").exists()


def test_a_bare_alif_still_gets_its_hamza_restored():
    # «اكرم» is أَكْرَمَ: the writer omitted the hamza of the af'ala verb.
    assert get_ensemble().diacritize("اكرم").startswith("أ")


def test_non_arabic_marks_of_the_input_are_kept():
    d = get_ensemble()
    assert "ḥaraka" in d.diacritize("writes الْمُوبَايِل -- a ḥaraka disagreement ")
    assert d.diacritize("كتبـ࣠").endswith("࣠")

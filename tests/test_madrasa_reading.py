"""The word المدرسة must read madrasa, with the stem vowel a. Tracks issue #445."""
from __future__ import annotations

import pytest

pytest.importorskip("orthography2ipa", reason="the pipeline needs orthography2ipa")


@pytest.mark.xfail(raises=AssertionError, strict=True,
                   reason="issue #445: the diacritizer writes الْمُدْرَسَة, read mudrasa")
def test_the_school_after_a_preposition_reads_madrasa():
    from arbtok.plugin import ArbtokG2PPlugin
    assert ArbtokG2PPlugin(lang="ar").transcribe("في المدرسة") == "fiː lˈmadrasa"


def test_the_school_without_the_article_reads_madrasa():
    from arbtok.plugin import ArbtokG2PPlugin
    assert ArbtokG2PPlugin(lang="ar").transcribe("مدرسة") == "ˈmadrasa"

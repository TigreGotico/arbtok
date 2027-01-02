"""The bundled English donor lexicon and the engine that holds it."""
from pathlib import Path

import pytest

import orthography2ipa as o2i
from orthography2ipa import G2P, load_lexicon

from arbtok import donor_lexicon as dl
from arbtok.donor_lexicon import BUNDLED_DONOR, bundled_path, donor_engine
from arbtok.plugin import ArbtokG2PPlugin
from arbtok.translit import transliterate

DATA = Path(dl.__file__).parent / "data" / "donor_lexicons"


def _entry(name, word):
    """The reading the shipped file *name* gives *word*, read without the code under test."""
    for line in (DATA / name).read_text(encoding="utf-8").splitlines():
        key, _, ipa = line.partition("\t")
        if key == word:
            return ipa
    raise KeyError(word)


@pytest.fixture
def own_word(tmp_path, monkeypatch):
    """A made-up word in a bundled lexicon of its own: no English spec can hold a row for it."""
    lexicon = tmp_path / "en-GB.tsv"
    lexicon.write_text("blorfic\tˈtɛst\n", encoding="utf-8")
    monkeypatch.setattr(dl, "bundled_path", lambda code=BUNDLED_DONOR: lexicon)
    return "blorfic"


def test_the_lexicon_ships_with_the_package():
    path = bundled_path()
    assert path is not None and path.is_file()
    assert sum(1 for _ in path.open(encoding="utf-8")) > 50_000


def test_the_bundled_file_is_a_valid_lexicon():
    from orthography2ipa import validate_lexicon_text
    assert validate_lexicon_text(bundled_path().read_text(encoding="utf-8")) == []


def test_the_donor_engine_holds_the_bundled_lexicon():
    engine = donor_engine()
    assert engine is donor_engine()
    assert load_lexicon(bundled_path()).items() <= engine.pipeline.lexicon.items()


def test_a_compound_that_no_lexicon_lists_keeps_the_sounds_of_its_stem():
    # Britfone: photo [fˈəʊ t əʊ].
    engine = donor_engine("en-GB")
    assert "photobook" not in engine.pipeline.lexicon
    assert engine.transcribe_word("photobook").startswith("ˈfəʊt")


def test_no_other_engine_reads_the_bundled_lexicon(own_word):
    """The donor engine holds the lexicon. An engine the caller builds for the
    same code reads the rules, as the orthography2ipa contract requires."""
    assert donor_engine().transcribe_word(own_word) == "ˈtɛst"
    assert G2P(BUNDLED_DONOR).transcribe_word(own_word) != "ˈtɛst"
    assert G2P(BUNDLED_DONOR).pipeline.lexicon is None


def test_a_donor_with_no_bundled_lexicon_reads_the_rules():
    assert bundled_path("de-DE") is None
    assert donor_engine("de-DE").pipeline.lexicon is None


@pytest.mark.parametrize("donor", ["en", "EN-gb", "en_GB", "en-gb"])
def test_a_donor_tag_finds_the_lexicon_of_the_spec_it_names(donor):
    """A bare tag names the variety of the language's motherland, and a tag is
    read without regard to case or separator: each of these is en-GB."""
    assert bundled_path(donor) == DATA / "en-GB.tsv"
    assert donor_engine(donor) is donor_engine(BUNDLED_DONOR)
    assert donor_engine(donor).transcribe_word("engine") == _entry("en-GB.tsv", "engine")


@pytest.mark.parametrize("word, reading", [
    ("engine", "indʒin"),
    ("machine", "maʃiːn"),
    ("medicine", "midisin"),
    ("laptop", "labtub"),
])
def test_a_bare_english_donor_tag_gives_the_documented_reading(word, reading):
    """en names en-GB, so it gives the en-GB readings that
    test_a_loanword_takes_its_documented_reading pins."""
    assert transliterate(word, "ar", donor="en") == reading


@pytest.mark.parametrize("code", ["fr-FR.sources", "FR-fr.SOURCES", "fr-FR.sources.tsv"])
def test_no_donor_code_finds_the_french_source_table(code):
    """The French source table sits beside the lexicons and is not one. A lexicon
    file is named for a spec, so no donor code finds the source table, whatever
    spec orthography2ipa reads the code with."""
    assert bundled_path(code) != DATA / "fr-FR.sources.tsv"


def test_a_code_that_names_a_spec_only_by_guessing_finds_no_lexicon():
    """orthography2ipa reads ``en-GB.sources`` as ``en-GB`` by nearest-language
    guessing only, so the code finds no lexicon, and the engine reads the rules."""
    assert not o2i.resolves_exactly("en-GB.sources")
    assert (DATA / "en-GB.tsv").is_file()
    assert bundled_path("en-GB.sources") is None
    assert donor_engine("en-GB.sources").pipeline.lexicon is None


OWN = {BUNDLED_DONOR: {"cello": "ˈtɛst"}}


def test_a_callers_own_lexicon_wins():
    """A caller's English lexicon is read in place of the bundled one, by the
    engine, the function and the plugin."""
    assert donor_engine(donor_lexicons=OWN).pipeline.lexicon == OWN[BUNDLED_DONOR]
    assert donor_engine("en", {"en": OWN[BUNDLED_DONOR]}).pipeline.lexicon == OWN[BUNDLED_DONOR]
    assert transliterate("cello", "ar", donor_lexicons=OWN) == "tist"
    assert ArbtokG2PPlugin(donor_lexicons=OWN).transcribe_word("cello") == "tist"
    assert ArbtokG2PPlugin(donor_lexicons=OWN).transcribe("cello") == "tist"


def test_a_callers_lexicon_does_not_stay_for_the_next_call():
    """misaki gb_gold reads cello [tʃˈɛləʊ]."""
    assert transliterate("cello", "ar", donor_lexicons=OWN) == "tist"
    assert donor_engine().transcribe_word("cello") == _entry("en-GB.tsv", "cello")
    assert transliterate("cello", "ar") == "ʃiluː"


@pytest.mark.parametrize("word, reading", [
    ("engine", "indʒin"),
    ("machine", "maʃiːn"),
    ("medicine", "midisin"),
    ("project", "brudʒikt"),
    ("laptop", "labtub"),
    ("weekend", "wiːkind"),
])
def test_a_loanword_takes_its_documented_reading(word, reading):
    """These are the readings this repository's own gold `notes` column
    documents. English spelling does not determine them, so they come from the
    lexicon or from a word row of the English spec."""
    assert transliterate(word, "ar") == reading


def test_without_the_lexicon_a_reading_is_not_reached(own_word, monkeypatch):
    """The lexicon gives the reading of a word that the English spec does not
    hold."""
    assert transliterate(own_word, "ar") == "tist"
    monkeypatch.setattr(dl, "bundled_path", lambda code=BUNDLED_DONOR: None)   # ship nothing
    assert transliterate(own_word, "ar") != "tist"


def test_french_age_loans_have_a_fricative():
    """CMUdict gives ZH for barrage, camouflage, garage, massage and sabotage; Britfone gives [ʒ] for
    camouflage, garage and massage. The two derived words follow their stems."""
    rows = dict(line.split("\t") for line in (DATA / "en-GB.tsv").read_text(encoding="utf-8").splitlines())
    words = ["barrage", "camouflage", "garage", "garaging", "hydromassage", "massage", "sabotage"]
    assert [w for w in words if "ɑːʒ" not in rows[w]] == []


def test_the_bundled_lexicon_has_wifi():
    """Britfone 3.0.1, entry WIFI: w ˈaɪ f aɪ. The spelling rules read the ⟨i⟩ of "wifi" as [ɪ] or [iː]."""
    assert _entry("en-GB.tsv", "wifi") == "wˈaɪfaɪ"
    assert transliterate("wifi", "ar") == "wajfaj"


@pytest.mark.parametrize("word, reading", [
    ("doesn't", "ˈdʌzənt"),
    ("you're", "ˈjɔː"),
    ("can't", "ˈkɑːnt"),
    ("shoes", "ˈʃuːz"),
])
def test_a_word_that_the_bundled_file_does_not_have_comes_from_o2i_lexicons(word, reading):
    assert word not in load_lexicon(bundled_path())
    assert donor_engine().transcribe_word(word) == reading


def test_a_donor_with_no_bundled_file_holds_its_packaged_lexicon():
    assert bundled_path("it-IT") is None
    assert donor_engine("it-IT").pipeline.lexicon == o2i.packaged_lexicon("it-IT")


def test_the_articles_are_weak():
    assert [donor_engine().transcribe_word(word) for word in ("a", "an")] == ["ə", "ən"]

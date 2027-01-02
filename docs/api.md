# API reference

<!-- agent-hint
covers: every public name of arbtok with its signature and default
source: arbtok/__init__.py, arbtok/plugin.py, arbtok/tokenizer.py, arbtok/textnorm.py, arbtok/dialects.py, arbtok/o2i_plugins.py
generated: no
verify: .venv/bin/python scripts/check_docs_examples.py docs/api.md
see: quickstart.md, advanced.md
-->

Every public symbol, with real signatures and return shapes. Import paths are
module-qualified (`from arbtok.plugin import ArbtokG2PPlugin`).

`arbtok.__version__` is the installed version, as the PEP 440 string the
distribution carries. The package root also re-exports `Lect`, `spec_for_lang`, `lect_code`, `supported_lects`,
`vocalize`, `ModelUnavailableError`, `AsrNorm`, `TtsNorm`, `normalize_asr`,
`normalize_for_tts` and `is_arabic_lang`.

## `arbtok.plugin`

The primary entry point, the full engine, including automatic diacritization,
dialects, loanword nativization, and Arabizi.

### `ArbtokG2PPlugin(lang="ar", diacritize=True, stress=True, lexicon=..., dialect_lexicon=True, nativize=True, arabizi=True, pausal=None, register="pausal", fusion=True, donor_lexicons=None)`

Constructs an Arabic G2P engine. Every argument is a policy switch:

| kwarg | default | meaning |
| --- | --- | --- |
| `lang` | `"ar"` | The variety: any orthography2ipa Arabic spec code (`ar`, `arb`, `ar-EG`, `ar-SA-x-najd`, …). Resolves by narrowing subtags, falling back to `ar`. |
| `diacritize` | `True` | Restore the marks bare text omits before transcribing. |
| `stress` | `True` | Mark the stressed syllable (quantity-sensitive, read off the transcription). |
| `lexicon` | default HF id | Diacritized-stem lexicon consulted before the model, a path, URL, `hf://` id, or `None`. |
| `dialect_lexicon` | `True` | Consult the lect's closed-class lexicon (function words) as a hard prior. |
| `nativize` | `True` | Read a Latin-script run as a loanword, nativized into the lect's phonology. |
| `arabizi` | `True` | Read a digit-guttural Latin run (`7abibi`) as Arabic (see [arabizi.md](arabizi.md)). |
| `register` | `"pausal"` | The waqf policy by name: `"pausal"` (the TTS register, Wright II §§224–226. Ryding 2005 §2.4) or `"full"` (continuous full-iʿrāb passthrough: waqf reductions disabled, every written ending read out, recitation/pedagogy, and MSA gold that keeps its iʿrāb). MSA/Classical only. A dialect lect has no iʿrāb to drop under either value. |
| `pausal` | `None` | The same switch as an explicit boolean (`True` = pausal, `False` = full). Wins over `register` when passed. |
| `fusion` | `True` | Score the diacritizer distribution under dialect licensing (see [rawi-fusion.md](rawi-fusion.md)). `False` for the plain generator. |
| `donor_lexicons` | `None` | Your own lexicons for loanwords, `{donor code: {word: ipa}}` with lowercase NFC words. Each one takes the place of the bundled lexicon of its donor. |

```python
from arbtok.plugin import ArbtokG2PPlugin

p = ArbtokG2PPlugin(lang="ar-EG")
```

| Method | Returns | Description |
| --- | --- | --- |
| `transcribe(text, arabizi=None)` | `str` | Full-sentence IPA, with clitic joining and cross-word sandhi. Latin runs are read as loanwords or Arabizi. `arabizi` overrides the instance default per call. |
| `transcribe_word(word, context=None)` | `str` | IPA for one isolated word on the shared lattice (the variety's grapheme table + allophone rules). |
| `normalize(text)` | `str` | The lifecycle step: speech normalization, Unicode/diacritic reordering, and (if `diacritize`) tashkeel restoration. |
| `language_codes` | `List[str]` | `["ar", "arb"]`. |

```python
p.transcribe("ذهب الولد الى المدينة")            # 'ˈdahab ˈilwalad ˈʔilaː lmaˈdiːna' — bare input, auto-diacritized
p.transcribe_word("قَهْوَة")                      # 'ˈʔahwa' — single word
p.transcribe("عِنْدِي meeting", arabizi=False)    # 'ˈʕindiː miːtinɡ' — force the loanword reading
```

Diacritization degrades, with one exception. If the model cannot load or fails,
the engine transcribes whatever diacritics are already present. The exception is a
stem lexicon that cannot be read: a missing or unreadable file, or a Hugging Face
dataset that does not exist, raises `arbtok.lexicon.LexiconUnavailable`, a
`RuntimeError`. A Hugging Face file that is not in the local cache while the Hub is
offline or cannot be reached raises its subclass `arbtok.ModelUnavailableError`,
which is also a `ValueError` and names the dataset and the file. Pass
`lexicon=None` to run with no stem lexicon and no network. The bundled `ar.tsv`
and `arb.tsv` lexicons still apply; `dialect_lexicon=False` turns them off.

## Loanwords with your own lexicon

`arbtok.translit.transliterate(word, lang, donor=None, strict=False, donor_lexicons=None)`
reads a foreign-script word in the phonology of `lang`.
`arbtok.donor_lexicon.donor_engine(code="en-GB", donor_lexicons=None)` gives the
engine that reads a donor word. Both take the same `donor_lexicons` map as the
plugin ([dialects.md](dialects.md#the-maghreb-borrows-from-french)).

## `arbtok.tokenizer`

The phonemization core. Three dataclasses form a three-level hierarchy:
`Sentence` holds `WordToken`s, and each `WordToken` holds `CharToken`s, linked
bidirectionally so phonology can read neighbors.

### `Sentence(surface: str, lang="ar", stress=True, pausal=True)`

The main entry point. Build it from raw (diacritized) Arabic text. `lang` is the
variety, `stress` marks the stressed syllable, and `pausal` applies the waqf
reductions at a written pause.

```python
from arbtok.tokenizer import Sentence

s = Sentence("قَالَ ٱلْمَلِكُ")
```

| Member | Type | Description |
| --- | --- | --- |
| `surface` | `str` | The original text you passed in. |
| `normalized` | `str` | NFC-normalized text with diacritics reordered (consonant → shadda → vowel). |
| `tokens` | `List[WordToken]` | Words and punctuation as linked `WordToken`s. Whitespace is dropped, punctuation kept as its own token. |
| `ipa` | `str` | The IPA transcription of the whole sentence. **This is what you want.** |

```python
print(s.ipa)              # "ˈqaːla lˈmaliku"
print(len(s.tokens))      # 2 — word and punctuation tokens
```

`Sentence` compares equal to its surface string (`Sentence("x") == "x"`).

### `WordToken(surface: str, word_idx: int, prev_word=None, next_word=None, lang="ar")`

One word (or one punctuation mark). You rarely construct these directly, read
them off `Sentence.tokens`, but the properties are useful for inspection.

| Member | Type | Description |
| --- | --- | --- |
| `surface` | `str` | The word text. |
| `word_idx` | `int` | Position in the sentence. |
| `prev_word` / `next_word` | `Optional[WordToken]` | Neighbors in the linked list. |
| `tokens` | `List[CharToken]` | The word's characters as linked `CharToken`s (cached). |
| `normalized` | `str` | NFC-normalized surface. |
| `is_punct` | `bool` | True if the surface is a punctuation token. |
| `is_first_word` / `is_last_word` | `bool` | Sentence boundary checks (last accounts for trailing punctuation). |
| `has_definite_article` | `bool` | Starts with `ال` (alif + lam). |
| `is_proclitic` | `bool` | Short clitic heuristic (1-2 chars starting with a clitic base, e.g. `و`, `بِ`). |
| `is_sun` | `bool` | First real letter (after any article) is a sun letter. |
| `end_with_vowel` | `bool` | Final char's IPA is a vowel, used for wasl elision. |
| `ipa` | `str` | IPA for this word (consults `WORD_EXCEPTIONS` first). |

```python
word = Sentence("الْمَدْرَسَةِ").tokens[0]
print(word.has_definite_article)   # True
print(word.ipa)                    # almadrasati — IPA for the word
```

### `CharToken(surface, char_idx, prev_token=None, next_token=None, word=None)`

One character, a letter, a diacritic, or punctuation. The IPA of a character
depends on its neighbors, so these are linked both ways and back to their
`word`.

Boolean properties: `is_first_char`, `is_last_char`, `is_first_word`,
`is_last_word`, `is_punct`, `is_vowel`, `is_sun`, `is_moon`, `is_silent`,
`is_tanwin`, `has_diacritic`, `has_shada`, `has_sukun`, `has_vowel_mark`.

| Member | Type | Description |
| --- | --- | --- |
| `surface` | `str` | The single character. |
| `char_idx` | `int` | Position within its word. |
| `normalized` | `str` | NFC-normalized character. |
| `ipa` | `str` | Context-sensitive IPA fragment for this character. |

```python
chars = Sentence("بِت").tokens[0].tokens
print(chars[0].surface, chars[0].is_first_char)   # ب True
print(chars[-1].is_last_char)                      # True
```

### Module-level normalization helpers

```text
from arbtok.tokenizer import normalize_unicode

normalize_unicode(text: str) -> str
```

NFC-normalizes and enforces consonant → shadda → vowel ordering. Both `Sentence`
and the token classes use it internally via their `.normalized` property.

The module also re-exports named grapheme constants (`ALIF`, `LAM`, `SHADDA`,
`SUKUN`, `FATHA`, `KASRA`, `WAW`, `TANWIN_FATH`, `SUN_LETTERS`, …) for readable
rule code, see `arbtok/constants.py`.

## `arbtok.textnorm`

Text normalization in both directions; usage and recipes are in
[normalization.md](normalization.md). `normalize_asr`, `normalize_for_tts`,
`AsrNorm`, `TtsNorm` and `is_arabic_lang` are also exported from `arbtok`.

### `normalize_asr(text, config=None, *, lang="ar", **flags) -> str`

Normalize a transcript. `config` is an `AsrNorm` (a named bundle or your own),
`**flags` override it, and `lang` is the language whose number words
`spoken_numbers_to_digits` reads. With nothing on, `text` comes back unchanged.
An unknown flag raises `TypeError`, and so does a `text` that is not a `str`.

### `AsrNorm(**flags)`

A frozen dataclass with one boolean per rule, all `False` by default; the rules
and their order are listed in [normalization.md](normalization.md#every-rule).
`with_lexicon(mapping)` returns the config with a lexicon of Arabic-script
spellings and the terms they stand for, and `AsrNorm(lexicon=mapping)` builds one
directly; the functions take a lexicon no other way. An entry with an empty
spelling raises `ValueError`.
`describe() -> str` returns the string to record beside an error rate, lexicon
included. Named bundles: `TRUTH_CHECK`, `CER_STRIP`, `CER_NORM`, `CER_MARKS_FIRST`,
`CER_NORM_MARKS_FIRST`, `CER_CANONICAL`, `INTELLIGIBILITY_GATE`. `ASR_NORM_VERSION`
names the rule set and is computed from it. `canonical_term_lexicon(names)` maps every
Latin and Arabic spelling of a bundled term to one Arabic spelling; `CER_CANONICAL`
carries it.

### `normalize_for_tts(text, lang="ar", config=None, **flags) -> str`

Prepare text to be spoken. `config` is a `TtsNorm`; with none it runs
`spoken_forms` and `canonical_unicode`, which is what `ArbtokG2PPlugin.normalize`
calls before diacritizing. `**flags` override the config. An unknown flag raises `TypeError`.

### `TtsNorm(**flags)`

A frozen dataclass of the rules, listed with their order in
[normalization.md](normalization.md#numbers-a-voice-agent-reads-out).
`with_lexicon(mapping)` sets the Latin-script terms and their spoken Arabic
forms; `describe() -> str` returns the string to record. `ARAB_PHONE_REGIONS`
and `IDENTIFIER_WORDS` are the values a voice agent gives `phone_regions` and
`identifier_words`. The numbering plans `phone_regions` reads are
bundled in `arbtok/data/phone_plans.json`, built from Google's libphonenumber
metadata by `scripts/build_phone_plans.py`.
`TTS_NORM_VERSION` names the rule set. `with_number_forms(mapping)` sets your own
word for a value, `{100: "مية"}`, which `number_forms` then uses; `dialect_numbers`
takes the lect's own words from the number parser instead, under the ISO 639-3 code
`lect_code` gives for `lang`. A code the parser does not serve, such as Hassaniya
`mey`, keeps the literary words, and so does every Arabic tag when
`dialect_numbers` is off. Both write Arabic words, so they raise `ValueError`
for a `lang` that is not Arabic.

### `is_arabic_lang(lang) -> bool`

Whether `lang` names an Arabic variety: `ar` (`ara`), every `ar-…` tag, the ISO
639-3 code of an individual Arabic language (`arb`, `arz`, `ary`, `ars`, …) and
Hassaniya (`mey`), in any script. It is `linguatag.is_arabic_variety`. Case and an
underscore written for a hyphen (`ar_SA`) do not matter. `spec_for_lang` raises
`ValueError` for a tag that this calls not Arabic.

### `spelled_codes(lang="ar") -> Dict[str, str]`

Each Latin capital and ASCII digit mapped to its spoken English name in pointed
Arabic, except `F`, which is written unpointed (`إف`) because a Saudi Arabic TTS
voice hears the pointed `إِفْ` as `في`. Every Arabic variety (`is_arabic_lang`) reads this table. Raises `ValueError` for any other language.

### `cldr_units(lang="ar") -> Dict[str, str]`

English unit symbols (`km`, `kg`, `hp`) mapped to the unit's Arabic name from Unicode
CLDR. `normalize_for_tts` writes a symbol after a number that text2spoken leaves as
written as its name from it, and `arbtok.util.normalize` reads a symbol after a number
from it. Every Arabic variety (`is_arabic_lang`) reads this table; any other language raises
`ValueError`.

### `bundled_asr_lexicon(name="cars-sa")`, `bundled_tts_lexicon(name="cars-sa", pointed=True) -> Dict[str, str]`

A bundled term lexicon read in each direction: every Arabic spelling to its name,
and each name to one spelling. `cars-sa` holds car makes and models as public
Saudi sites spell them; `common-en` holds everyday English terms, with an
authored pointed spelling that `pointed` selects. Raises `ValueError`, naming
the bundled lexicons, for a name that is not one.

## `arbtok.util`

### `normalize(text: str, lang: str) -> str`

Expand contractions, titles, numbers, dates, times, units and fractions into
spoken words for the given locale tag (`"ar"`, `"en"`, `"en-US"`, `"pt"`, …). The tag is
read as `linguatag.standardize_lang` reads it, so `en_US`, `eng-US` and `en-Latn-US` are one tag.
Date/time normalization is attempted and silently skipped where unsupported.

```python
from arbtok.util import normalize

normalize("عندي 3 كتب", "ar")          # "عندي ثلاثة كتب"
normalize("I'm Dr. 3/3", "en")          # "I am Doctor three thirds"
```

Public helper: `is_fraction(word: str) -> bool` (e.g. `"3/4"` → `True`).
`pronounce_date(date_obj, full_lang)` and `pronounce_time(time_string,
full_lang)` speak a date and a 24-hour time with chronologia.

## `arbtok.dialects`

Variety resolution and the base phoneme maps.

| Symbol | Type | Description |
| --- | --- | --- |
| `spec_for_lang(lang)` | `str` | The orthography2ipa spec code a tag resolves to, narrowing a subtag at a time and falling back to `ar`. Raises `ValueError` for a tag that is not Arabic. |
| `lect_code(lang)` | `Optional[str]` | The ISO 639-3 code of the lect a tag names, for a consumer that keys its data by 639-3, or `None` when it names none. Read off the spec's parent chain, so a leaf takes its group's code. |
| `supported_lects()` | `List[Lect]` | Every Arabic variety `lang=` resolves to, sorted by code, enumerated from the installed registry. |
| `Lect` | `NamedTuple` | `code` and `tier`, the spec's orthography2ipa quality tier. |
| `ARABIC_TO_IPA_CONSONANTS` | `dict[str, str]` | Grapheme → IPA consonant. |
| `VOWEL_MAP` | `dict[str, str]` | Vowel grapheme → IPA. |
| `DIACRITIC_TO_IPA` | `dict[str, str]` | Diacritic → IPA. |
| `TANWIN_TO_IPA` | `dict[str, str]` | Tanwin marks → IPA. |
| `WORD_EXCEPTIONS` | `dict[str, str]` | Whole-word IPA overrides consulted before rule-based phonemization. |

```python
from arbtok.dialects import ARABIC_TO_IPA_CONSONANTS, lect_code, spec_for_lang

print(spec_for_lang("ar-SA"))          # "ars-SA" — Najdi, keyed by its ISO 639-3 code
print(lect_code("ar-KW"))              # "afb" — Gulf, off the parent chain
print(ARABIC_TO_IPA_CONSONANTS["ب"])   # "b"
```

## `arbtok.tashkeel`

See [tashkeel.md](tashkeel.md). Key symbols: `TashkeelDiacritizer`,
`TashkeelError`.

## `arbtok.espeak_wrapper`

A baseline phonemizer that shells out to the `espeak-ng` binary, for comparison
against the rule-based path. See [advanced.md](advanced.md#espeak-baseline).
Key symbols: `EspeakPhonemizer`, `EspeakError`.

## `arbtok.o2i_plugins`, the orthography2ipa steps

arbtok is an engine built *on* orthography2ipa, but the pieces it owns are exactly
the steps an orthography2ipa `Pipeline` takes. With them, plain orthography2ipa can
transcribe **undiacritized** Arabic, which it cannot do alone, since its input
contract is diacritized text:

| `Pipeline` field | from | contribution |
| --- | --- | --- |
| `expand` | `arbtok.textnorm.normalize_for_tts` | the text prepared to be spoken |
| `mark` | `ArbtokDiacritizer` | restore tashkeel, guarded by the lattice, with the written letters kept |
| `rescore` | `ArbtokRescorers` | no rule: the `ar` spec holds them |
| `fragments` | `sandhi_fragments()` | IR data for cross-word idghām/iqlāb, the pausal case-ending drop and waṣl ([sandhi-fragments.md](sandhi-fragments.md)) |

Installing arbtok does not change what orthography2ipa says about Arabic. The
caller passes the pipeline at the call site:

```python
from orthography2ipa import G2P
from arbtok.o2i_plugins import pipeline

G2P("ar").transcribe("كتب")                              # 'ˈktb' — no vowels to read
G2P("ar", pipeline=pipeline("ar")).transcribe("كتب")    # 'ˈkatab' — arbtok restores them
```

`pipeline(lang)` gives orthography2ipa every arbtok step: `normalize_for_tts` as `expand`, the diacritizer as `mark`, the rescorers and the cross-word sandhi fragments. `pipeline(lang, path="fusion")` selects the fusion diacritizer.

### `ArbtokDiacritizer(path="lattice")`

The `mark` step. `path` selects the generator: `"lattice"` (the default) or
`"fusion"`. Any other value raises `ValueError`. The path is a constructor
argument only, and no environment variable changes it. The measurement behind the
default is in [dialects.md](dialects.md#which-generator-answers-a-word-nobody-has-written-down).
`normalize(text, lang)` returns *text* with the tashkeel restored.

## Where next

- [quickstart.md](quickstart.md), install and the core idea
- [tashkeel.md](tashkeel.md), the diacritizer subsystem
- [rawi-fusion.md](rawi-fusion.md), the fusion scorer
- [dialects.md](dialects.md), varieties and per-lect phonology
- [normalization.md](normalization.md), cleaning recognizer output and preparing text to be spoken
- [advanced.md](advanced.md), internals, espeak baseline, recipes, gotchas

---
[← Code-switched gold](gold-code-switched.md) · [Home](index.md) · [Advanced →](advanced.md)

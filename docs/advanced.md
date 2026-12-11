# Advanced

<!-- agent-hint
covers: the token tree, sun and moon letters, wasl, the espeak baseline, recipes and the known sharp edges
source: arbtok/tokenizer.py, arbtok/sandhi.py, arbtok/espeak_wrapper.py
generated: no
verify: .venv/bin/python scripts/check_docs_examples.py docs/advanced.md
see: api.md, benchmarks.md
-->

Token internals, the espeak baseline, recipes, and the sharp edges.

## Inspecting the token tree

`Sentence.ipa` hides a three-level linked structure. When a transcription looks
wrong, drop down a level and read where each phoneme came from.

```python
from arbtok.tokenizer import Sentence

s = Sentence("الْمَدْرَسَةِ")
word = s.tokens[0]
print("definite article:", word.has_definite_article)
for ch in word.tokens:
    print(repr(ch.surface), "->", repr(ch.ipa),
          "sun" if ch.is_sun else "moon")
```

Each `CharToken` decides its IPA from neighbors: the article's `ل` assimilates
before sun letters and doubles them, tanwin resolves to `aː`/silence in pausal
position, and `ن` undergoes idgham/iqlab before `ر ي ل م ب`. None of this is
configurable, it is the rule set, but reading `.ipa` per character tells you
exactly which rule fired.

## Sun vs moon letters

The classic assimilation case. `is_sun` on a `WordToken` looks at the first real
letter, skipping the definite article:

```python
from arbtok.tokenizer import Sentence

print(Sentence("الشَّمْس").ipa)    # aʃˈʃams — sun letter: the ل assimilates, ش doubles
print(Sentence("الْقَمَر").ipa)    # ˈalqamar — moon letter: the ل is pronounced
```

## Wasl and clitics across word boundaries

The article's initial `a` elides after a vowel or a proclitic, modeling
connected speech. Proclitics (`و`, `بِ`, `لِ`, `كَ`, …) are detected by
`WordToken.is_proclitic` and joined to the following word's IPA:

```python
from arbtok.tokenizer import Sentence

print(Sentence("قَالَ ٱلْمَلِكُ").ipa)   # "ˈqaːla lˈmaliku" — article 'a' gone
```

## Normalizing real TTS input

`arbtok.normalize_for_tts` is the one call for this, and [normalization.md](normalization.md)
covers it together with its inverse for recognizer output.

Raw sentences carry numbers, dates, units and percent signs. `normalize_for_tts`
writes them as words, and `speak_percent` is what turns the sign into one:

```python
from arbtok import TtsNorm, normalize_for_tts
from arbtok.tokenizer import Sentence

raw = "عندي 3 كتب و 50%"
spoken = normalize_for_tts(raw, "ar", TtsNorm(speak_percent=True))
print(spoken)
print(Sentence(spoken).ipa)
```

`arbtok.util.normalize` is the language-agnostic layer underneath, and it serves
other languages (`"en"`, `"pt"`, `"es"`, `"fr"`, `"de"`) for contractions, titles
and locale-aware decimal separators, handy when the same front-end handles
mixed-language metadata.

## espeak baseline

`EspeakPhonemizer` shells out to the `espeak-ng` binary to produce a comparison
transcription. It is a baseline, not the primary path, and it requires
`espeak-ng` on `PATH`.

```python
import shutil
from arbtok.espeak_wrapper import EspeakPhonemizer, EspeakError

if shutil.which("espeak-ng"):
    esp = EspeakPhonemizer()
    print(esp.phonemize("قال الملك", "ar"))   # list[list[str]] grouped by sentence
    print(esp.phonemize_string("قال الملك", "ar"))
else:
    print("espeak-ng not installed; skipping baseline")
```

Key methods:

- `phonemize(text, lang="ar") -> list[list[str]]`, chunks text, phonemizes each
  chunk, returns phonemes grouped by sentence. For Arabic it diacritizes first
  via the rawi model of text2tashkeel.
- `phonemize_string(text, lang) -> str`, raw espeak IPA string.
- `phonemize_to_list(text, lang="ar") -> List[str]`, that string as a char list.
- `add_diacritics(text, lang="ar") -> str`, diacritize input in any Arabic variety
  (`linguatag.is_arabic_variety`); pass-through for other langs.
- `get_lang(target_lang) -> str`, closest supported espeak voice; `en_GB` and `en-GB` name the same voice.

`EspeakError` wraps a missing binary or a non-zero espeak exit.

## Gotchas

- **Diacritics are mandatory for vowels.** `Sentence` reads vowels from combining
  marks. Undiacritized text phonemizes to a consonant skeleton, diacritize first
  (see [tashkeel.md](tashkeel.md)).
- **Accuracy is experimental and unverified.** The rule set and the IPA gold set
  (`tests/test_msa_pausal.py::ALL_TEST_CASES`) are LLM-generated, since revised
  case-by-case under the declared waqf policy (Wright II §§224–226) with the disputed
  rows resolved and justified in that module. Passing tests is still not
  native-speaker validation.
- **Reuse the diacritizer.** `TashkeelDiacritizer()` loads an ONNX session. Build
  one and keep it, don't construct per sentence.
- **The diacritizer is in the text2tashkeel wheel.** `arbtok.tashkeel` reads the
  `rawi-ensemble` model of text2tashkeel (`text2tashkeel>=6.1.0a1`, a dependency of
  arbtok). There is no model to download.
- **`Sentence` is the low-level core.** It does the phonology only, on
  already-diacritized text. For everyday (bare) input, dialects, nativization and
  Arabizi, use `ArbtokG2PPlugin`, which diacritizes first and then runs the same
  lattice.

## Where next

- [quickstart.md](quickstart.md), the core path
- [api.md](api.md), full public surface
- [tashkeel.md](tashkeel.md), diacritizer details

---
[← API reference](api.md) · [Home](index.md) · [Per-lect benchmarks →](benchmarks.md)

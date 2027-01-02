# Cross-word sandhi as IR fragments

<!-- agent-hint
covers: the four sandhi fragment files that the orthography2ipa pipeline of arbtok loads, the lects each one covers, each rule with its citation, and the cases the fragments cannot express
source: arbtok/data/ir/sandhi_msa.json, arbtok/data/ir/sandhi_wasl.json, arbtok/data/ir/sandhi_article_i.json, arbtok/data/ir/sandhi_article_gulf.json, arbtok/o2i_plugins.py, arbtok/sandhi.py
generated: no
verify: .venv/bin/python -m pytest tests/test_sandhi_fragments.py
see: waqf.md, api.md, dialects.md
-->

`arbtok.o2i_plugins.pipeline(lang)` passes the cross-word rules to orthography2ipa as IR data, in the `fragments` field of the `Pipeline`. The pipeline has no `sandhi` hook. An export to loom therefore lists only the `expand` and `mark` hooks of arbtok.

A fragment cannot carry a citation key, because the compiler refuses a key that it does not know. This page holds the citations. The word-level path `arbtok.plugin.ArbtokG2PPlugin` does not read the fragments. It applies the same rules in `arbtok/sandhi.py`.

## The files

`pipeline` loads every file `arbtok/data/ir/sandhi_*.json`. The `langs` list of a file scopes it, and the scope is exact after `registry.resolve`.

| File | `langs` | Rules |
| --- | --- | --- |
| `sandhi_msa.json` | `ar`, `arb` | 5 nūn rules, 11 pause rules |
| `sandhi_wasl.json` | every lect of `arbtok.dialects.supported_lects()` | 1 word rule, 1 pair rule |
| `sandhi_article_i.json` | `arz-EG`, `apc-LB` | 1 word rule, 1 pair rule |
| `sandhi_article_gulf.json` | `afb`, `afb-AE`, `afb-KW`, `afb-QA` | 1 word rule, 1 pair rule |

orthography2ipa runs the stress step before the sandhi step. A pattern on the IPA of a word therefore allows `[ˈˌ]*` at its start. A `*_spelling` pattern reads the casefolded surface of the word with its marks, and a shadda is a doubled letter.

## Nūn assimilation and the pause (`sandhi_msa.json`)

Only the reference register has these rules. A dialect has no case endings, and the gold of a dialect lect keeps *min baʕd*.

| Rule | Effect | Source |
| --- | --- | --- |
| Pair rules, left `^([ˈˌ]*m[ai])n$` | The /n/ of مِن and مَن takes the sound of a following r, l, j or w: مِنْ رَبِّهِمْ is *mir rabbihim* | Wright I §14(b), p. 15, the letters ر ل م و ي after a nūn with ǵezm |
| Pair rule with right `^[ˈˌ]*b` | The /n/ becomes /m/ before b: مِنْ بَيْتِكَ is *mim bajtika* | Wright I, p. 7: nūn before ب with no vowel between takes the sound of m. The passage covers nūn inside a word, so the rule extends it to the two words by analogy |
| First pause rule | A closed list of function words keeps its final vowel at a pause. The list has the words of `arbtok.waqf.LEXICAL_FINAL_VOWEL`, with a shadda written as a doubled letter | Wright II §§224–226 name the case endings, and the list is arbtok's own closed class |
| Pause rules with a tanwīn | At a pause tanwīn ḍamm and kasr go with their /n/. Tanwīn al-fatḥ becomes *aː*. A word with a tāʾ marbūṭa and a tanwīn ends in *a*: مَدِينَةٌ is *maˈdiːna* | Wright II §§224–226 |
| Pause rules with a final vowel mark | A final fatḥa, ḍamma or kasra written on the page goes at a pause, with the tāʾ marbūṭa that it voiced | Wright II §224 |

A pause rule reads the spelling, because only the page tells a case ending from a stem: the *-in* of قَاضٍ is an ending and the *-in* of مُؤْمِن is the word. The tāʾ marbūṭa of an iḍāfa keeps no /t/ at a pause, because arbtok has no morphosyntax to find an iḍāfa.

## The article and the waṣl onset (`sandhi_wasl.json`, `sandhi_article_i.json`, `sandhi_article_gulf.json`)

| Rule | Effect | Source |
| --- | --- | --- |
| Pair rule in `sandhi_wasl.json` | The seat vowel *a* of the article drops after a word that ends in a vowel: فِي الْبَيْت is *fiː lbajt*. A stress mark on the vowel keeps it | Ryding 2005 §2.10 |
| Word rule in `sandhi_wasl.json` | A word that opens on a bare waṣl alif and not on the article gets a glottal onset over a prosthetic *i* or *u*: اِنْتَ is *ʔinta*, in every position | The varieties of the gold record it |
| `sandhi_article_i.json` | The article has the vowel *i* in every position, and it drops after a vowel | Abdel-Massih et al. 1979 for Cairene, Feghali 1919 for Lebanese |
| `sandhi_article_gulf.json` | The article has *a* at the start and after a pause, and *i* after a consonant | Qafisheh 1970, Basic Gulf Arabic, pp. 20–21 |

The citations above come from `arbtok/sandhi.py`. This page does not repeat their page locators beyond that file.

## What a fragment cannot say

An orthography2ipa pair rule does not look past a word with an empty IPA. A Latin word that the spec cannot read is such a word. A rule reads it as the word next to the Arabic word. In a text with a Latin word, the article after that word keeps its vowel, the nūn before it keeps its /n/, and the last Arabic word before a final Latin word keeps its case ending. arbtok's own word-level path nativizes Latin words, so it does not meet the case.

`scripts/sandhi_parity.py` compares the fragments with the rules of `arbtok/sandhi.py` on the gold and on sentences for each rule, for every lect. It puts each difference in a class and prints the counts.

# Finding skills in Nepali

Skills can be found and entered in English, Romanized Nepali, Nepali (Devanagari)
and a mix of them. Every route ends at the same local skill, with the same ID and
English name.

**Status: draft.** No Nepali speaker with trade knowledge has reviewed the
aliases yet.

## Searching is not assigning

| | Searching | Assigning |
|---|---|---|
| Where | Skill picker, `/api/taxonomy/skills/?search=` | Typed skills, job inference, AI analysis |
| Who decides | The person picks a result | The application, then the person confirms |
| Reads | Names, aliases **and** Nepali display names | Names and aliases only |
| Code | `SkillMatcher.search()` | `SkillMatcher.match()` |

A display name explains a skill and may be loose. An alias must mean the same
task, so display names are never copied into the aliases.

| A phrase that is | Goes to |
|---|---|
| A translation to show | `name_ne` (`taxonomy_ne.json`) |
| Another way to say exactly this skill | `skills` in `skill_aliases_ne.json` |
| Ambiguous, broader, narrower or unresolved | `review` in the same file, with the reason. Never loaded |

## Matching rules for Nepali

- Unicode is normalized to NFC. Vowel signs, virama and nasal marks are kept.
  Only the invisible joiners (ZWJ, ZWNJ) are dropped: पुर्‍याउने and पुर्याउने are one word.
- **Similar spelling never assigns a Nepali phrase.** कपडा काट्ने (cloth) and कपाल
  काट्ने (hair) differ by one letter. Look-alikes are only suggested, and accepted
  spelling variants are listed as aliases. English and Romanized typos work as before.
- The same words in another order match, and गर्ने ("to do") is ignored between words.
- लुगा धुने मेसिन is a machine, not the task लुगा धुने, so a task followed by a word
  for a tool does not count.
- Text in Latin letters is not compared with Nepali labels, and Nepali aliases do
  not count when two skills share a name.
  E5 queries without Devanagari skip the Nepali passages for the same reason. English and Romanized results stay the same.
- There is no transliteration between the scripts.

The checks for denial, stated details and equivalence are unchanged. In a sentence
they hold back some aliases, such as भित्तामा रङ लगाउने, because "wall" with -मा reads
as a place. The phrase still matches when typed as a skill.

## Loading the aliases

```bash
python manage.py load_nepali_aliases --dry-run   # report only
python manage.py load_nepali_aliases
python manage.py build_embedding_index --corpus local_skill
```

The loader only adds rows, all or none, and can be repeated. It refuses an unclear
file: a phrase used for two skills, held for review, or that reads as a denial. It
skips and reports a phrase

- that already leads to another skill, also with its words in another order;
- that an administrator rejected, resolved differently, or deleted in the admin;
- of an inactive skill;
- that adds a detail (a material, place or object) no other label of the skill has.
  The checks on English text read all aliases, so "leaking tap" as an alias would
  let a tap pass for any leak.

An alias whose text was **edited** in the admin cannot be recognized: the original
phrase is added again. Reject it as an unmatched term, or remove it from the file.

**New aliases make the `local_skill` index stale.** Until it is rebuilt, semantic
retrieval leaves local skills out. Load and rebuild in one maintenance step.
To undo: delete the aliases whose language is *Nepali (Devanagari)* and restore the
previous index.

## Checking

`python manage.py evaluate_skill_terms [--index-dir DIR]` measures matching and E5
retrieval offline with `skill_terms_ne_dev.json`. The author of the aliases wrote
those phrases too. They catch regressions; they say nothing about accuracy with
real users. That needs phrases collected and labelled by other people.

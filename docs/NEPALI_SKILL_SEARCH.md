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
  काट्ने (hair) differ by one letter. Look-alikes are only suggested, whatever
  `SKILL_MATCH_THRESHOLD` is, and accepted spelling variants are listed as aliases.
  English and Romanized typos work as before.
- **A name or alias that several skills share assigns none of them**, in any script.
  All of them are suggested, and a person chooses. Labels are compared after
  normalization, so two that differ only by an invisible joiner are shared.
- The same words in another order match, and गर्ने ("to do") is ignored between words.
- लुगा धुने मेसिन is a machine, not the task लुगा धुने, so a task followed by a word
  for a tool does not count.
- Text in Latin letters is not compared with Nepali labels.
  E5 queries without Devanagari skip the Nepali passages for the same reason. English and Romanized results stay the same.
- There is no transliteration between the scripts.

The checks for denial, stated details and equivalence are unchanged. In a sentence
they hold back some aliases, such as भित्तामा रङ लगाउने, because "wall" with -मा reads
as a place. The phrase still matches when typed as a skill.

## Loading the aliases

`load_nepali_aliases` only adds rows, all or none, and can be repeated. It refuses an
unclear file: a phrase used for two skills, held for review, or that reads as a denial.
It skips and reports a phrase

- that already leads to another skill, also with its words in another order;
- that an administrator edited, moved, deleted, rejected or resolved differently;
- of an inactive skill;
- that adds a detail (a material, place or object) no other label of the skill has.
  The checks on English text read all aliases, so "leaking tap" as an alias would
  let a tap pass for any leak.

### Who owns an alias

Every entry of the file has an ID, such as `ne-0001`. `DatasetAlias` records what
became of each entry, by dataset name and ID. **Never change the dataset name, or
renumber or reuse an ID.** A corrected phrase keeps its ID.

| Record | Meaning | Next load | Rollback |
|---|---|---|---|
| `CREATED`, alias unchanged | The loader made this alias | Nothing to do | Removes it |
| `CREATED`, alias differs or is gone | Somebody edited, moved or deleted it | Skips it | Keeps it as it is |
| `EXISTING` | An equal alias was there already | Nothing to do. Skips it if that alias is gone | Never touches it |
| `DECLINED` | An administrator had rejected the phrase, resolved it differently or deleted it | Skips it, also when a user reopens the term. Loads it once an administrator resolves a rejected term to this skill | Never touches it |
| `ROLLED_BACK` | A rollback removed the alias | Adds it again | Nothing to do |

The database allows only a `CREATED` record to point to an alias. Aliases added by hand
have no record. Records are read-only in the admin. To bring back an entry whose alias
was deleted, add the alias by hand.

A rejection is stored with the unmatched term itself (`rejected_at`) at the moment it is made,
and it removes an earlier approval. Reopening the term keeps it. Only an administrator
who resolves the term to a skill ends it.

To load a corrected phrase, or an entry that moved to another skill, roll back first.

### Rolling back

```bash
python manage.py rollback_nepali_aliases --dry-run
python manage.py rollback_nepali_aliases               # or --load ID for one load
```

It removes the aliases that the loader created and nobody changed since. It never goes
by language or script. **Do not delete all aliases in Devanagari instead**: that would
also delete the ones people added or corrected.

## Rollout: one maintenance window

Not carried out yet. It needs an alias file that a Nepali speaker with trade knowledge
has approved. The aliases and the `local_skill` index must match, so **the backend stays
stopped from step 3 to step 8**. The ESCO indexes are not touched. `INDEX_DIR` below is
`EMBEDDINGS["INDEX_DIR"]`.

1. **Before the window**, on a copy of the database: load the approved file, build the
   index with `build_embedding_index --corpus local_skill --output DIR`, and note its
   `corpus_content_hash`. The hash covers skill IDs, so the copy must be recent.
2. **Dry run**: `load_nepali_aliases --file FILE --dry-run`. Read every skipped line. It needs
   migrations 0009 and 0010, so run it on the copy.
3. **Stop** the backend. Nothing may serve requests until step 8.
4. **Back up and verify**: `pg_dump -Fc` and a test restore into a scratch database; copy
   `INDEX_DIR/local_skill` and compare checksums. Note the `corpus_content_hash` in its `metadata.json`.
5. **Migrate**: `migrate taxonomy`. 0008 changes the choices of a field; 0009 adds the
   table `taxonomy_datasetalias`; 0010 adds `rejected_at` to unmatched terms, fills it
   for terms rejected earlier and clears their old approval. Nothing else changes.
6. **Load**: repeat the dry run here, then `load_nepali_aliases --file FILE`. Note the load
   ID and the hash it prints.
7. **Index**: if the hash equals that of the prepared index, replace the directory
   `INDEX_DIR/local_skill` with it. Otherwise run `build_embedding_index --corpus local_skill`.
   Then check that `build_embedding_index --corpus local_skill --dry-run` prints the hash in
   the installed `metadata.json`. If it does not, do not go on.
8. **Start** the backend. `/api/readiness/` must answer `"status": "ready"` and
   `"semantic": "ready"`. Try one search and one typed skill in each script.

**To undo**, also with the backend stopped:

1. `rollback_nepali_aliases --dry-run`, then without `--dry-run`. Note the hash it prints.
2. If it equals the hash in the `metadata.json` of the backed-up index, restore that index.
   It does not if administrators added or changed aliases or skills in the meantime.
   Then keep their changes and rebuild with `build_embedding_index --corpus local_skill`.
3. Check the hash as in step 7 and start the backend as in step 8.

Keep the migrations. The previous code works with them, but do not reverse 0009 or 0010:
that deletes the record of who owns what and of past rejections. Restore the database backup only if the rollback itself fails,
because it also loses everything that was saved after the backup.

## Checking

`python manage.py evaluate_skill_terms [--index-dir DIR]` measures matching and E5
retrieval offline with `skill_terms_ne_dev.json`. The author of the aliases wrote
those phrases too. They catch regressions; they say nothing about accuracy with
real users. That needs phrases collected and labelled by other people.

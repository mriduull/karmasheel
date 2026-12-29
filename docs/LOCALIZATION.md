# Localization

The interface is available in English (`en`, the default) and Nepali (`ne`),
chosen with the **NP | EN** switch in the navigation. All text ships with the
app: nothing is sent to a translation service.

## Current scope

Every screen, dialog, message and accessibility label written in the frontend is
in both languages. The Nepali text is a draft: see
[NEPALI_TERMINOLOGY.md](NEPALI_TERMINOLOGY.md).

Still English in the Nepali interface:

| Text | Why |
|---|---|
| A few API messages about malformed requests, which the app does not send | No message code: see [API_MESSAGES.md](API_MESSAGES.md#messages-without-a-code) |
| Categories and skills without a Nepali name, such as newly added ones | Nothing is translated automatically: see [Category and skill names](#category-and-skill-names) |
| Official ESCO skill names | Published text, not part of the local skill list |
| Record names and permission names in the administration, and internal codes in them | Stored in English: see [The administration](#the-administration) |
| File chooser, date and time pickers | Drawn by the browser, in the browser's language |
| Map credits | Required attribution |
| Job posts, names, notes, reviews | Users' own words, never translated |

## Nepali style

Write natural, conversational, everyday Nepali that ordinary people understand
easily, above all blue-collar and local service workers. **The objective is
comprehension, not linguistic purity.**

- Translate the meaning and intent, not word by word.
- Avoid formal, bureaucratic and Sanskrit-heavy words.
- Keep familiar borrowed words: लग इन, लग आउट, पासवर्ड, प्रोफाइल, फोटो, सीभी,
  डाउनलोड. Do not just spell an unfamiliar technical word in Devanagari; say
  what it means in practice.
- Be respectful and friendly: तपाईं and -नुहोस्.
- Keep labels short, above all in the mobile navigation.
- Keep the exact meaning of money, eligibility, application statuses,
  verification and warnings. Never suggest that a job is guaranteed or that a
  qualification has been verified.

| English | Not | But |
|---|---|---|
| Recommended Jobs | सिफारिस गरिएका कामहरू | तपाईंलाई मिल्ने कामहरू |
| Opportunity Advisory | अवसर सल्लाह | थप काम पाउने सुझाव |
| Skill gap | सीप अन्तर | सिक्नुपर्ने थप सीप |
| Availability | उपलब्धता | काम गर्न सक्ने समय |
| Loading | लोड हुँदैछ | एकछिन पर्खनुहोस् |

## How it works

| Part | Where (`frontend/src`) |
|---|---|
| Text, one file per module | `i18n/locales/en/`, `i18n/locales/ne/` |
| Setup and `setLanguage()` | `i18n/index.ts` |
| Saved choice, `textLanguage()` | `i18n/language.ts` |
| Form and server messages | `i18n/messages.ts`, `api/errors.ts` |
| Text of the API's message codes | `server.ts` in both `locales/` folders |
| Category and skill names | `i18n/taxonomy.ts`, `hooks/useSkillLabels.ts` |
| Dates, numbers, wages | `lib/formatters.ts`, `lib/useFormatters.ts` |
| Fonts and their licences | `assets/fonts/`, `index.css` |

- **Saved choice:** in browser storage, apart from the login token, so login and
  logout do not affect it. The browser's own language is ignored.
- **Keys are typed.** A missing or extra Nepali key, or an unknown key in
  `t('...')`, fails the build.
- **State never holds finished text.** Validation errors keep a key. Other
  messages are a `LocalizedText` (`i18n/messages.ts`), a function called with `t`
  while rendering, so an open message changes language with the page.
- **Server messages:** the API sends English with a message code and its values
  ([API_MESSAGES.md](API_MESSAGES.md)). `serverText()` words the code in the
  reader's language. A message whose code is missing, unknown or incomplete is
  shown as the server sent it.
- **Data stays as stored:** job posts and typed skills. Show them
  with `<StoredText>`, or `lang={textLanguage(text)}` on the element, so screen
  readers pronounce them correctly.
- **Addresses:** a map point without an address is saved as "Selected map
  location", as before. In Nepali, `addressText()` displays known comma-separated
  place names in Devanagari and preserves unfamiliar names. It leaves saved data alone.
- **Formats:** Both languages use Gregorian dates. The Nepali interface displays
  Devanagari digits and groups large numbers as १२,३४,५६७.

## Category and skill names

Categories, subcategories and skills have an optional Nepali name, `name_ne`,
**for display**. People can also search by it, in the skill picker and in
`/api/taxonomy/skills/?search=`. It never assigns a skill: matching, the AI
services and the embedding indexes use only names and aliases, so changing a
Nepali name needs no index rebuild. Nepali aliases are a separate, stricter list:
see [NEPALI_SKILL_SEARCH.md](NEPALI_SKILL_SEARCH.md).

The drafts are in `backend/taxonomy/data/taxonomy_ne.json`, nested by category
and subcategory because a skill name alone need not be unique. Load them from
`backend/` after `migrate` and `seed_taxonomy`:

```bash
python manage.py load_taxonomy_translations --dry-run   # report only
python manage.py load_taxonomy_translations
```

It fills empty names and keeps names edited in the admin. `--replace` overwrites
those too. It reports coverage, entries without a Nepali name and entries that
exist only in the file, and stops without saving anything if the file is invalid
or an entry is ambiguous. `--file` reads another file.

- **A new entry:** add its English name to `taxonomy_v1.json` and its Nepali name
  to `taxonomy_ne.json`; a test compares the two. In the admin, fill in *Nepali
  name*; the filter *By Nepali name: Empty* lists what is missing.
- **API:** each name has a field with `_ne` beside it (`name_ne`,
  `category_name_ne`, ...). It is empty when there is no Nepali name.
- **Frontend:** show names with the helpers in `i18n/taxonomy.ts`, which fall back
  to English. State and requests keep IDs and English names. Forms that hold
  skills as English names get their labels from `useSkillLabels()`; a name shared
  by two known skills stays in English there.
- Lists keep the API's order, which is alphabetical in English.

## The CV

The CV has its own language. The CV page starts with the language of the
interface; the worker can choose the other one there, which changes only the CV.

- **API:** `GET /api/profiles/worker/me/cv/preview/` and `.../cv/pdf/` take
  `?language=en` or `?language=ne`. Without it, the CV is in English, as before.
  The browser's language is not used. Any other value is refused with 400
  (`cv_language_unsupported`).
- **Translated:** headings, labels and the generated summary
  (`backend/profiles/cv_text.py`), and the names of skills and their subcategory
  if they have a Nepali name. Both summaries state the same facts.
- **Never translated:** names, addresses and anything else a person wrote.
- **Numbers:** digits are 0-9 in both. Digits a worker typed in Devanagari stay.
  The font draws ५, ८ and झ in their Nepali forms in a Nepali CV.
- **File name:** a Nepali CV ends in `-ne.pdf`, so that both can be kept.
- **PDF:** a Nepali CV needs WeasyPrint, or Chrome in development. The ReportLab
  renderer, which Render uses, refuses it with 503: see
  [DEPLOYMENT.md](DEPLOYMENT.md#which-pdf-engine-shows-nepali). The preview works
  everywhere.

Skills are joined with commas in Nepali, without a final "र" (and), because many
Nepali skill names contain that word.

## The administration

`/admin/` is in English until somebody chooses **नेपाली** in its header or on its
login page. The choice is kept in a cookie of that browser (`admin_language`, only
sent to `/admin/`), separate from the website's. The browser's language is not
used. Changing the language reloads the page. On pages with something to fill in,
the switch first asks whether unsaved changes may be lost (needs JavaScript).

- **Only `/admin/` is translated by Django** (`config/admin_language.py`). The API
  always answers in English with codes, whatever cookie or header it gets.
- **Text:** `backend/locale/ne/LC_MESSAGES/django.po`, and `djangojs.po` for
  scripts. They hold this project's names and messages, and replace what Django's
  own Nepali leaves in English, misspells or words misleadingly. All of it is a
  draft.
- **After changing a `.po` file**, compile and commit both files. The server does
  not need gettext, and a test fails if they differ:

  ```bash
  cd backend/locale/ne/LC_MESSAGES
  msgfmt --check-format -o django.mo django.po
  msgfmt --check-format -o djangojs.mo djangojs.po
  ```

- **A new model, field or choice** needs only an entry in `django.po`, with the
  English name in lower case as Django makes it (`expected wage`). Names are made
  translatable at startup, so this needs no migration. A test lists what is
  missing and looks for English text on every page.
- **The language never changes what is stored:** permissions, statuses,
  rejections, who decided and when, and the origin of an alias are the same.
  History is stored in English and shown in the chosen language.
- **Still English:** the names of records (`Worker profile: ...`), because the
  history keeps them; permission names (`Can add job post`), which Django stores in
  the database; and codes such as a mapping's `match method`. Lists show the stored
  English category and skill names; *Nepali name* has its own column.

## Devanagari web fonts

The two web fonts are cut from the CV module's fonts. They keep every character
Unicode assigns to Devanagari and every combining mark in the originals, since
registration accepts any of these in names, plus ₹, the joiners and the dotted
circle. `frontend/tests/fonts.test.ts` compares them, and the ranges in
`index.css`, with the originals.

To rebuild them, run this from the repository root (it works offline). If the
list changes, use the same list, without the two spaces `U+0020` and `U+00A0`,
for both `unicode-range` values in `index.css`.

```bash
for weight in Regular Bold; do
  .venv/bin/pyftsubset backend/profiles/fonts/NotoSansDevanagari-$weight.ttf \
    --unicodes='U+0020,U+00A0,U+02BC,U+0300-0304,U+0306-0308,U+030A-030C,U+0326-0328,U+0900-097F,U+1CD0-1CF6,U+1CF8-1CF9,U+200C-200D,U+20B9,U+20F0,U+25CC,U+A830-A839,U+A8E0-A8FF,U+11B00-11B09' \
    --layout-features='*' --name-IDs='*' --no-hinting --flavor=woff2 \
    --output-file=frontend/src/assets/fonts/noto-sans-devanagari-${weight,,}.woff2
done
```

## Adding text

1. Add it to a module file in `locales/en/` and to the same file in
   `locales/ne/`. A new module must also be added to both `index.ts` files.
2. Use `t('...')`, and `useFormatters()` instead of the plain formatters. Pass
   `t` to `toBannerMessage` or `failureMessage` while rendering. When a sentence
   contains a link or bold text, use `<Trans>` so Nepali can order the words.
   `<Trans>` reads tags in its `values` as markup, so pass category and skill
   names, and other stored text, as `<TransText>` components instead.
3. For a sentence written by the backend, add a message code
   ([API_MESSAGES.md](API_MESSAGES.md#adding-a-message)). Do not recognise
   backend sentences by their English text.
4. Show category and skill names with the helpers in `i18n/taxonomy.ts`.
5. Add new recurring terms to the terminology review.

Tests in `frontend/src/i18n`:

- `catalog.test.ts`: both languages have the same keys and placeholders.
- `hardcodedText.test.ts`: no interface text is written directly in the source.
  The few exceptions are listed there, each with its reason.
- `serverMessages.test.ts`: message codes, their fallback and error bodies.
  `frontend/tests/apiMessages.test.ts` compares the English text with the API's.
- `translatedScreens.test.tsx`: opens every screen in Nepali and fails on
  English text that is not marked as stored data. Add new screens to its list.
  It also changes language in the middle of tasks.
- `taxonomy.test.tsx`: names of categories and skills, and their English fallback.

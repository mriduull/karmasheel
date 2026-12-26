# Localization

The interface is available in English (`en`, the default) and Nepali (`ne`),
chosen with the **NP | EN** switch in the navigation. All text ships with the
app: nothing is sent to a translation service.

## Current scope

Translated: landing page, login, registration, all navigation, the footer, and
the "not found" and "not available" pages.

Every other screen stays in English inside `<UntranslatedContent>`
(`src/i18n/UntranslatedContent.tsx`), including shared components that already
have Nepali text. This avoids half-translated screens.

The Nepali text is a draft: see [NEPALI_TERMINOLOGY.md](NEPALI_TERMINOLOGY.md).

## How it works

| Part | Where (`frontend/src`) |
|---|---|
| Text, one file per module | `i18n/locales/en/`, `i18n/locales/ne/` |
| Setup and `setLanguage()` | `i18n/index.ts` |
| Saved choice, `textLanguage()` | `i18n/language.ts` |
| Form and server messages | `i18n/messages.ts` |
| Dates, numbers, wages | `lib/formatters.ts`, `lib/useFormatters.ts` |
| Fonts and their licences | `assets/fonts/`, `index.css` |

- **Saved choice:** in browser storage, apart from the login token, so login and
  logout do not affect it. The browser's own language is ignored.
- **Keys are typed.** A missing or extra Nepali key, or an unknown key in
  `t('...')`, fails the build.
- **Errors keep a key or the error object in state**, never finished text, so an
  open message changes language with the page.
- **Server messages:** the API sends English only. Fixed login and registration
  sentences are recognised by their exact text (`en.server`). If the backend
  wording changes, that message appears in English until the text is updated.
  Message codes from the API should replace this.
- **Data stays as stored:** taxonomy names, job posts and addresses. Mark them
  with `lang={textLanguage(text)}` so screen readers pronounce them correctly.
- **Formats:** 0-9 digits and Gregorian dates in both languages. Nepali groups
  large numbers as 12,34,567.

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

## Translating a screen

1. Move its text into a module file in `locales/en/`, and add the Nepali text to
   the same file in `locales/ne/`. A new module must also be added to both
   `index.ts` files.
2. Use `t('...')`, and `useFormatters()` instead of the plain formatters. Pass
   `t` to `toBannerMessage` or `failureMessage` while rendering.
3. Remove `<UntranslatedContent>` around that screen. Worker and employer pages
   are wrapped together in their layout; wrap the remaining routes one by one.
4. Update the list of remaining English text, and check that it only got shorter:
   `npx vitest run src/i18n/hardcodedText.test.ts -u`
5. Add new recurring terms to the terminology review.

`catalog.test.ts` checks that both languages have the same keys and
placeholders. `hardcodedText.test.ts` fails when new text is written directly in
a component instead of the text files.

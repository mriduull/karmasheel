import { describe, expect, it } from 'vitest'
import { en } from './locales/en'
import { ne } from './locales/ne'

type Catalog = { readonly [key: string]: string | Catalog }

function flatten(catalog: Catalog, prefix = ''): Record<string, string> {
  return Object.fromEntries(
    Object.entries(catalog).flatMap(([key, value]) =>
      typeof value === 'string'
        ? [[prefix + key, value]]
        : Object.entries(flatten(value, `${prefix}${key}.`)),
    ),
  )
}

/** `{{name}}` placeholders and `<name>` or `<name/>` tags. Order may differ, not the set. */
const placeholders = (text: string) => (text.match(/\{\{.*?\}\}|<\/?\w+\/?>/g) ?? []).sort()

const english = flatten(en)
const nepali = flatten(ne)

/** Text that is the same in both languages. */
const NOT_TRANSLATED = ['brand.name', 'language.code']

describe('translation catalogs', () => {
  it('have the same keys', () => {
    expect(Object.keys(nepali).sort()).toEqual(Object.keys(english).sort())
  })

  it.each(Object.keys(english))('%s keeps its placeholders and has Nepali text', (key) => {
    expect(english[key].trim()).not.toBe('')
    expect(placeholders(nepali[key])).toEqual(placeholders(english[key]))

    const words = nepali[key].replace(/\{\{.*?\}\}|<\/?\w+\/?>/g, '')
    if (!NOT_TRANSLATED.includes(key) && /\p{L}/u.test(english[key].replace(/\{\{.*?\}\}/g, ''))) {
      expect(words).toMatch(/\p{Script=Devanagari}/u)
    }
    // Approved: both languages show 0-9 digits.
    expect(words).not.toMatch(/[०-९]/)
  })
})

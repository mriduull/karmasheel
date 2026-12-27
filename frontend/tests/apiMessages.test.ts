import { readFileSync } from 'node:fs'
import path from 'node:path'
import { expect, it } from 'vitest'
import { server } from '../src/i18n/locales/en/server.ts'

/** The API and the app word each message code from their own file. If the
 * English differed, a message would change with the way it is shown. */
type Entry = string | { one: string; other: string }

const inCatalogForm = (text: string) => text.replace(/\{(\w+)\}/g, '{{$1}}')

it('has the same English text as the API for every message code', () => {
  const file = path.join(process.cwd(), '../backend/config/api_messages.json')
  const backend = JSON.parse(readFileSync(file, 'utf8')) as Record<string, Entry>
  const expected = Object.fromEntries(
    Object.entries(backend).flatMap(([code, entry]) =>
      typeof entry === 'string'
        ? [[code, inCatalogForm(entry)]]
        : [
            [`${code}_one`, inCatalogForm(entry.one)],
            [`${code}_other`, inCatalogForm(entry.other)],
          ],
    ),
  )
  expect(server).toEqual(expected)
})

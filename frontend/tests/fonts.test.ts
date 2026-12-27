import { readFileSync } from 'node:fs'
import path from 'node:path'
import { brotliDecompressSync } from 'node:zlib'
import { describe, expect, it } from 'vitest'

/**
 * Compares the bundled Devanagari web fonts, and the `unicode-range` that
 * tells browsers when to use them, with the fonts they were made from. A
 * missing character would be drawn in whatever font the device has, or not at
 * all. docs/LOCALIZATION.md has the command that rebuilds the files.
 */
const FRONTEND = process.cwd()
const SOURCES = path.join(FRONTEND, '../backend/profiles/fonts')
const CSS = readFileSync(path.join(FRONTEND, 'src/index.css'), 'utf8')

/** Characters in a font's `cmap` table (formats 4 and 12, the ones used here). */
function readCmap(cmap: Buffer): Set<number> {
  const characters = new Set<number>()
  for (let record = 0; record < cmap.readUInt16BE(2); record += 1) {
    const table = cmap.subarray(cmap.readUInt32BE(4 + record * 8 + 4))
    const format = table.readUInt16BE(0)
    if (format === 12) {
      for (let group = 0; group < table.readUInt32BE(12); group += 1) {
        const at = 16 + group * 12
        for (let code = table.readUInt32BE(at); code <= table.readUInt32BE(at + 4); code += 1) {
          characters.add(code)
        }
      }
    } else if (format === 4) {
      const size = table.readUInt16BE(6)
      for (let at = 0; at < size; at += 2) {
        const end = table.readUInt16BE(14 + at)
        const start = table.readUInt16BE(16 + size + at)
        const delta = table.readUInt16BE(16 + size * 2 + at)
        const offsetAt = 16 + size * 3 + at
        const offset = table.readUInt16BE(offsetAt)
        for (let code = start; code <= end && code !== 0xffff; code += 1) {
          const glyph = offset
            ? table.readUInt16BE(offsetAt + offset + (code - start) * 2)
            : (code + delta) & 0xffff
          if (glyph !== 0) characters.add(code)
        }
      }
    } else {
      throw new Error(`Unexpected cmap format ${format}`)
    }
  }
  return characters
}

function readTtf(file: string): Set<number> {
  const font = readFileSync(file)
  for (let table = 0; table < font.readUInt16BE(4); table += 1) {
    const at = 12 + table * 16
    if (font.toString('latin1', at, at + 4) === 'cmap') {
      const start = font.readUInt32BE(at + 8)
      return readCmap(font.subarray(start, start + font.readUInt32BE(at + 12)))
    }
  }
  throw new Error(`No cmap table in ${file}`)
}

/** WOFF2 lists its tables with variable-length sizes, then holds them all in
 * one Brotli stream. `cmap` is stored as it is in a TTF. */
function readWoff2(file: string): Set<number> {
  const font = readFileSync(file)
  let at = 48
  const readSize = () => {
    let value = 0
    let byte: number
    do {
      byte = font[at++]
      value = value * 128 + (byte & 0x7f)
    } while (byte & 0x80)
    return value
  }

  let offset = 0
  let cmap: [start: number, end: number] | null = null
  for (let table = 0; table < font.readUInt16BE(12); table += 1) {
    const flags = font[at++]
    const tag = flags & 0x3f
    const version = flags >> 6
    if (tag === 63) at += 4
    let length = readSize()
    // glyf (10) and loca (11) are transformed unless their version is 3.
    const isTransformed = tag === 10 || tag === 11 ? version !== 3 : version !== 0
    if (isTransformed) length = readSize()
    if (tag === 0) cmap = [offset, offset + length]
    offset += length
  }

  if (!cmap) throw new Error(`No cmap table in ${file}`)
  const compressed = font.subarray(at, at + font.readUInt32BE(20))
  return readCmap(brotliDecompressSync(compressed).subarray(...cmap))
}

function readUnicodeRange(fontFile: string): Set<number> {
  const rule = CSS.split('@font-face').find((part) => part.includes(fontFile))
  const declared = rule?.match(/unicode-range:([^;]+);/)?.[1]
  if (!declared) throw new Error(`No unicode-range for ${fontFile}`)

  const characters = new Set<number>()
  for (const range of declared.split(',')) {
    const [start, end = start] = range.trim().slice(2).split('-')
    for (let code = parseInt(start, 16); code <= parseInt(end, 16); code += 1) characters.add(code)
  }
  return characters
}

const names = (characters: Iterable<number>) =>
  [...characters]
    .sort((a, b) => a - b)
    .map((code) => `U+${code.toString(16).toUpperCase().padStart(4, '0')}`)

/** Used with Devanagari, but shared with other scripts: joiners, ₹ and ◌. */
const SHARED = [0x200c, 0x200d, 0x20b9, 0x25cc]
const SPACES = [0x20, 0xa0]

describe.each([
  ['Regular', 'noto-sans-devanagari-regular.woff2'],
  ['Bold', 'noto-sans-devanagari-bold.woff2'],
])('Devanagari web font, %s', (weight, fontFile) => {
  const source = readTtf(path.join(SOURCES, `NotoSansDevanagari-${weight}.ttf`))
  const bundled = readWoff2(path.join(FRONTEND, 'src/assets/fonts', fontFile))
  const declared = readUnicodeRange(fontFile)

  // The same characters registration accepts in a name (src/validation/auth.ts).
  const required = [...source].filter(
    (code) =>
      SHARED.includes(code) ||
      /[\p{Script_Extensions=Devanagari}\p{M}]/u.test(String.fromCodePoint(code)),
  )

  it('keeps every Devanagari character and combining mark of the original', () => {
    expect(required.length).toBeGreaterThan(200)
    expect(names(required.filter((code) => !bundled.has(code)))).toEqual([])
  })

  it('is declared for exactly the characters it has', () => {
    expect(names(declared)).toEqual(names([...bundled].filter((code) => !SPACES.includes(code))))
  })

  it.each([
    ['combining asterisk above', 0x20f0],
    ['combining acute accent', 0x0301],
    ['Vedic tone', 0x1cd0],
    ['extended sign', 0xa8e0],
    ['head mark', 0x11b00],
  ])('has the %s', (_name, code) => {
    expect(bundled.has(code)).toBe(true)
    expect(declared.has(code)).toBe(true)
  })
})

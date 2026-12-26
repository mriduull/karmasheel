import ts from 'typescript'
import { describe, expect, it } from 'vitest'

/**
 * Finds interface text written directly in the source instead of the catalogs.
 * New text fails this test. Move it to the catalogs; list it here only when it
 * is not interface text, and say why.
 */
const NOT_INTERFACE_TEXT: Record<string, { reason: string; texts: string[] }> = {
  'src/api/errors.ts': {
    reason: 'Error.message for developers. People see toBannerMessage().',
    texts: ['Request failed…'],
  },
  'src/lib/address.ts': {
    reason: 'Saved as the address of a point without one. addressText() words it for the reader.',
    texts: ['Selected map location', 'Unnamed place'],
  },
  'src/pages/public/Landing.tsx': {
    reason: 'Example data standing in for a real job: taxonomy names, an address, an employer.',
    texts: [
      'Baneshwor, Kathmandu',
      'Circuit Breaker Installation',
      'Conduit Fitting',
      'Construction & Repair',
      'Electrical Safety',
      'House Wiring',
      'Kathmandu Home Services Pvt. Ltd.',
      'Panel Fault Diagnosis',
    ],
  },
}

const SOURCES = import.meta.glob<string>(
  ['/src/**/*.{ts,tsx}', '!/src/**/*.test.{ts,tsx}', '!/src/test/**', '!/src/i18n/**'],
  { query: '?raw', import: 'default', eager: true },
)

/** Attributes and object properties whose text people read or hear. */
const TEXT_NAMES =
  /^(alt|title|label|placeholder|hint|description|message|heading|subtitle|body|error|text|aria-(label|description|valuetext|roledescription)|.*Label)$/

const isCatalogKey = (text: string) => /^[a-z]\w*(\.\w+)+$/.test(text)
const hasWords = (text: string) =>
  /\p{L}{2}/u.test(text.replace(/&\w+;/g, '')) && !isCatalogKey(text)
/** Several words that start with a capital or end like a sentence. */
const isSentence = (text: string) =>
  /\s\p{L}/u.test(text) && (/^[^\p{L}]*\p{Lu}/u.test(text) || /[.!?।]$/.test(text))

/** `a && b`, `a || b`, `a ?? b`: the result can be one of the two sides. */
const isChoice = (node: ts.BinaryExpression) =>
  [
    ts.SyntaxKind.AmpersandAmpersandToken,
    ts.SyntaxKind.BarBarToken,
    ts.SyntaxKind.QuestionQuestionToken,
  ].includes(node.operatorToken.kind)

/** Whether an expression is what a JSX child shows: `{text}`, `{a ? text : b}`. */
function isShownInJsx(node: ts.Node): boolean {
  const { parent } = node
  if (ts.isJsxExpression(parent)) return !ts.isJsxAttribute(parent.parent)
  if (ts.isConditionalExpression(parent)) return parent.condition !== node && isShownInJsx(parent)
  if (ts.isBinaryExpression(parent)) return isChoice(parent) && isShownInJsx(parent)
  return ts.isParenthesizedExpression(parent) && isShownInJsx(parent)
}

/** The attribute or property an expression gives a value to, if any. */
function namedTarget(node: ts.Node): string | null {
  const { parent } = node
  if (ts.isJsxAttribute(parent) || ts.isPropertyAssignment(parent)) return parent.name.getText()
  if (ts.isBindingElement(parent)) return parent.name.getText()
  if (
    ts.isJsxExpression(parent) ||
    ts.isParenthesizedExpression(parent) ||
    (ts.isConditionalExpression(parent) && parent.condition !== node) ||
    (ts.isBinaryExpression(parent) && isChoice(parent))
  ) {
    return namedTarget(parent)
  }
  return null
}

function isDeveloperText(node: ts.Node): boolean {
  const { parent } = node
  return (
    ts.isImportDeclaration(parent) ||
    ts.isExportDeclaration(parent) ||
    ts.isLiteralTypeNode(parent) ||
    (ts.isNewExpression(parent) && parent.expression.getText().endsWith('Error'))
  )
}

function findHardcodedText(path: string, source: string): string[] {
  const file = ts.createSourceFile(
    path,
    source,
    ts.ScriptTarget.Latest,
    true,
    path.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS,
  )
  const found: string[] = []

  const visit = (node: ts.Node) => {
    if (ts.isJsxText(node)) {
      if (hasWords(node.text)) found.push(node.text)
    } else if (
      (ts.isStringLiteralLike(node) || ts.isTemplateExpression(node)) &&
      !isDeveloperText(node)
    ) {
      const text = ts.isStringLiteralLike(node)
        ? node.text
        : [node.head, ...node.templateSpans.map((span) => span.literal)]
            .map((part) => part.text)
            .join('…')
      const target = namedTarget(node)
      const isShown = isShownInJsx(node) || (target !== null && TEXT_NAMES.test(target))
      if (hasWords(text) && (isShown || (target !== 'className' && isSentence(text)))) {
        found.push(text)
      }
    }
    ts.forEachChild(node, visit)
  }
  visit(file)

  return found.map((text) => text.replace(/\s+/g, ' ').trim()).sort()
}

describe('hardcoded interface text', () => {
  it.each([
    ['JSX text', '<p>Hello</p>'],
    ['a choice in JSX', "<p>{open ? 'Hide' : t('show')}</p>"],
    ['a template in JSX', '<p>{`${n} km away`}</p>'],
    ['an attribute', '<img alt="Cook" />'],
    ['a named property', "const tab = { label: 'Jobs' }"],
    ['a sentence anywhere', "setError('Could not save.')"],
    ['a template sentence', 'const m = `${label} is required.`'],
    ['Nepali text', '<p>नमस्ते</p>'],
  ])('is found in %s', (_name, code) => {
    expect(findHardcodedText('/x.tsx', code)).toHaveLength(1)
  })

  it.each([
    ['translated text', "<p title={t('a.b')}>{t('nav.login')}</p>"],
    ['catalog keys', "const tab = { label: 'nav.browseJobs' }"],
    ['class names', "<p className={on ? 'Flex gap' : 'block'} />"],
    ['keys and codes', "if (event.key === 'Escape') headers.set('Authorization', role)"],
    ['compared values', "<Tag label={status === 'REJECTED' ? a : b} />"],
    ['errors for developers', "throw new Error('Not set here')"],
    ['typed errors for developers', "throw new GeoapifyError(kind, 'Not set here')"],
  ])('ignores %s', (_name, code) => {
    expect(findHardcodedText('/x.tsx', code)).toEqual([])
  })

  it('exists only where there is a reason for it', () => {
    const found = Object.entries(SOURCES)
      .map(([path, source]) => [path.slice(1), findHardcodedText(path, source)] as const)
      .filter(([, texts]) => texts.length > 0)

    expect(Object.fromEntries(found)).toEqual(
      Object.fromEntries(
        Object.entries(NOT_INTERFACE_TEXT).map(([path, { texts }]) => [path, texts]),
      ),
    )
  })
})

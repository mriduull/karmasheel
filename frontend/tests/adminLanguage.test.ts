/// <reference lib="dom" />
/// <reference lib="dom.iterable" />
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, expect, it, vi } from 'vitest'

const SCRIPT = readFileSync(
  join(import.meta.dirname, '../../backend/accounts/static/accounts/admin_language.js'),
  'utf8',
)

/** Presses the language switch and tells whether the switch was carried out. */
function switchLanguage(content: string, answer: boolean) {
  document.body.innerHTML = `
    <form id="language-form" method="post" data-confirm="Lose changes?">
      <button name="language" value="ne">नेपाली</button>
    </form>
    <div id="content">${content}</div>`
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(answer)
  new Function(SCRIPT)()
  let switched = false
  const form = document.getElementById('language-form')!
  form.addEventListener('submit', (event) => {
    switched = !event.defaultPrevented
    event.preventDefault()
  })
  form.querySelector('button')!.click()
  return { asked: confirm.mock.calls, switched }
}

afterEach(() => {
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

const CHANGE_FORM = '<form method="post"><input type="text" value="edited"></form>'

it('asks on a page with a form, and obeys the answer', () => {
  expect(switchLanguage(CHANGE_FORM, false)).toEqual({ asked: [['Lose changes?']], switched: false })
  expect(document.querySelector<HTMLInputElement>('#content input')!.value).toBe('edited')
  vi.restoreAllMocks()
  expect(switchLanguage(CHANGE_FORM, true)).toEqual({ asked: [['Lose changes?']], switched: true })
})

it.each([
  ['a search', '<form method="get"><input type="text"></form>'],
  ['the login', '<form method="post" id="login-form"><input type="text"></form>'],
  [
    'a list with actions',
    `<form method="post"><div class="actions"><select></select></div>
      <input type="checkbox" class="action-select"><input type="hidden"></form>`,
  ],
])('does not ask on %s', (_, content) => {
  expect(switchLanguage(content, false)).toEqual({ asked: [], switched: true })
})

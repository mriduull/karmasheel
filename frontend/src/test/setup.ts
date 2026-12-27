import '@testing-library/jest-dom/vitest'
import i18next from '@/i18n'
import { toHaveNoViolations } from 'jest-axe'
import { afterAll, afterEach, beforeAll, expect } from 'vitest'
import { server } from './msw/server'

expect.extend(toHaveNoViolations)

beforeAll(() => {
  server.listen({ onUnhandledRequest: 'error' })
  // The first call in each test file makes jsdom parse its built-in style sheet
  // (about 600 ms). Role queries need it, so without this the first `findByRole`
  // of a file spends most of its 1,000 ms limit on it.
  window.getComputedStyle(document.body)
})
afterEach(async () => {
  server.resetHandlers()
  localStorage.clear()
  if (i18next.language !== 'en') await i18next.changeLanguage('en')
})
afterAll(() => server.close())

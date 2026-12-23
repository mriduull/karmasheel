import '@testing-library/jest-dom/vitest'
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
afterEach(() => {
  server.resetHandlers()
  localStorage.clear()
})
afterAll(() => server.close())

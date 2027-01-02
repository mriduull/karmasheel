import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'
import { http, HttpResponse } from 'msw'
import { getConfig } from '@testing-library/react'
import { server } from './msw/server'
import { API_ROOT } from './msw/handlers'
import { watchForResponse } from './utils'

const PATH = '/taxonomy/subcategories/?category=1'
const request = (path: string) => fetch(`${API_ROOT}${path}`)
const actMode = () => (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT

/** `it.fails` tests are meant to fail. The test after each one checks what it
 * left behind, so the order matters. */
describe('watchForResponse', () => {
  const listeners = new Set<unknown>()
  let abandonedWait = 'not started'
  let resumed = false

  beforeAll(() => {
    const { on, removeListener } = server.events
    vi.spyOn(server.events, 'on').mockImplementation(((event: never, listener: never) => {
      listeners.add(listener)
      return on.call(server.events, event, listener)
    }) as never)
    vi.spyOn(server.events, 'removeListener').mockImplementation(((event: never, listener: never) => {
      listeners.delete(listener)
      return removeListener.call(server.events, event, listener)
    }) as never)
  })
  afterAll(() => vi.restoreAllMocks())

  function answerRequests() {
    server.use(http.get(`${API_ROOT}/taxonomy/subcategories/`, () => HttpResponse.json([])))
  }

  it('waits for the exact path and query string', async () => {
    answerRequests()
    let answered = false
    const wait = watchForResponse(PATH)().then(() => {
      answered = true
    })
    expect(listeners.size).toBe(1)

    await request('/taxonomy/subcategories/?category=2')
    await getConfig().asyncWrapper(async () => {})
    expect(answered).toBe(false)

    await request(PATH)
    await wait
    expect(answered).toBe(true)
  })

  it('leaves no listener after a passing test', () => {
    expect(listeners.size).toBe(0)
    expect(actMode()).toBe(true)
  })

  it.fails('times out when the response never arrives', { timeout: 100 }, async () => {
    const wait = watchForResponse(PATH)()
    wait.catch((error: Error) => {
      abandonedWait = error.message
    })
    abandonedWait = 'waiting'
    await wait
    resumed = true
  })

  it('leaves nothing behind after a timeout, even when the response comes later', async () => {
    expect(listeners.size).toBe(0)
    expect(actMode()).toBe(true)
    expect(abandonedWait).toBe(`The test ended before ${PATH} was answered.`)

    answerRequests()
    await request(PATH)
    await getConfig().asyncWrapper(async () => {})
    expect(resumed).toBe(false)
  })

  it.fails('fails before it starts to wait', () => {
    watchForResponse(PATH)
    expect(listeners.size).toBe(0)
  })

  it('leaves no listener after a failed test', () => {
    expect(listeners.size).toBe(0)
    expect(actMode()).toBe(true)
  })
})

// Whether the frontend publishes a given key, as the installed Vite resolves its configuration.
// Run by routing_setup.py in the folder of the frontend. Gets the key on stdin and prints only
// {"<target>": {"same": bool, "known": bool}}, never a value. Loads the Vite config, as a build does.

import { readFileSync } from 'node:fs'
import { loadEnv, resolveConfig } from 'vite'

const { key, name, targets, others, builds } = JSON.parse(readFileSync(0, 'utf8'))

// The same arguments as the commands `vite`, `vite build` and `vite build --mode <mode>`.
function resolve({ command, mode }) {
  const config = { ...(mode && { mode }), configLoader: 'runner', logLevel: 'silent' }
  const usual = command === 'build' ? 'production' : 'development'
  return resolveConfig(config, command, usual, usual) // the mode, and NODE_ENV if it is not set
}

async function look(environment, target) {
  for (const variable of Object.keys(process.env)) delete process.env[variable]
  Object.assign(process.env, environment)
  const expected = target.mode ?? (target.command === 'build' ? 'production' : 'development')
  let env
  let define = ''
  let known = true
  try {
    const config = await resolve(target)
    env = config.env
    define = JSON.stringify(config.define ?? {})
    known = config.mode === expected && !define.includes(name)
  } catch {
    known = false
    try {
      env = loadEnv(expected, '.') // still enough to find the same key
    } catch {
      env = {}
    }
  }
  // Every variable that Vite publishes counts, not only the one that is meant for the key.
  const same = [define, ...Object.values(env)].some((value) => String(value).includes(key))
  return { same, known, value: (env[name] ?? '').trim() }
}

const answer = {}
for (const target of targets) {
  const results = []
  for (const environment of builds) results.push(await look(environment, target))
  const value = results[0].value
  const known = value !== '' && results.every((result) => result.known && result.value === value)
  for (const environment of others) results.push(await look(environment, target))
  answer[target.name] = { same: results.some((result) => result.same), known }
}
process.stdout.write('\n' + JSON.stringify(answer))

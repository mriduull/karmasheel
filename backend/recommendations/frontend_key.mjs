// Whether the frontend publishes a given key, as the installed Vite resolves its configuration.
// Run by routing_setup.py in the folder of the frontend. Gets the key on stdin and prints only
// {"same": bool, "known": bool}, never a value. Loads the Vite config, as a build does.

import { readFileSync, readdirSync } from 'node:fs'
import { loadEnv, resolveConfig } from 'vite'

const { key, name, others, builds } = JSON.parse(readFileSync(0, 'utf8'))
const named = readdirSync('.')
  .filter((file) => file.startsWith('.env.') && !file.endsWith('example'))
  .map((file) => file.slice('.env.'.length).replace(/\.local$/, ''))
const modes = new Set(['development', 'production', ...named.filter((mode) => mode !== 'local')])
let same = false
let known = true

async function look(environment, mode, isBuild) {
  for (const variable of Object.keys(process.env)) delete process.env[variable]
  Object.assign(process.env, environment)
  let env
  let define = ''
  try {
    const command = mode === 'development' ? 'serve' : 'build'
    const config = await resolveConfig({ root: '.', mode, configLoader: 'runner', logLevel: 'silent' }, command)
    env = config.env
    define = JSON.stringify(config.define ?? {})
  } catch {
    if (isBuild) known = false
    env = loadEnv(mode, '.') // still enough to find the same key
  }
  // Every variable that Vite publishes counts, not only the one that is meant for the key.
  if ([define, ...Object.values(env)].some((value) => String(value).includes(key))) same = true
  if (define.includes(name)) known = false
  return (env[name] ?? '').trim()
}

for (const mode of modes) {
  const values = new Set()
  for (const environment of builds) values.add(await look(environment, mode, true))
  for (const environment of others) await look(environment, mode, false)
  const isUsed = mode === 'development' || mode === 'production'
  if (values.size !== 1 || (isUsed && values.has(''))) known = false
}
process.stdout.write('\n' + JSON.stringify({ same, known }))

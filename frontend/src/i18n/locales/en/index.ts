import { auth, server, validation } from './auth'
import { common } from './common'
import { errors } from './errors'
import { format } from './format'
import { landing } from './landing'
import { match } from './match'
import { nav } from './nav'

export const en = { ...common, nav, errors, auth, validation, server, format, match, landing } as const

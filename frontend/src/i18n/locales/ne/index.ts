import type { Translation } from '../../types'
import type { en } from '../en'
import { auth, server, validation } from './auth'
import { common } from './common'
import { errors } from './errors'
import { format } from './format'
import { landing } from './landing'
import { match } from './match'
import { nav } from './nav'

/**
 * DRAFT: machine-written Nepali, not yet approved by a human reviewer. Update
 * docs/NEPALI_TERMINOLOGY.md when terms are reviewed. Digits stay 0-9.
 */
export const ne: Translation<typeof en> = { ...common, nav, errors, auth, validation, server, format, match, landing }

import { applications } from './applications'
import { assistant } from './assistant'
import { auth } from './auth'
import { common } from './common'
import { commute } from './commute'
import { cv } from './cv'
import { dashboard } from './dashboard'
import { errors } from './errors'
import { format } from './format'
import { jobForm } from './jobForm'
import { jobs } from './jobs'
import { landing } from './landing'
import { location } from './location'
import { match } from './match'
import { nav } from './nav'
import { profile } from './profile'
import { ratings } from './ratings'
import { recommendations } from './recommendations'
import { server, serverStatus } from './server'
import { skills } from './skills'
import { validation } from './validation'

export const en = {
  ...common,
  auth,
  applications,
  assistant,
  commute,
  cv,
  dashboard,
  errors,
  format,
  jobForm,
  jobs,
  landing,
  location,
  match,
  nav,
  profile,
  ratings,
  recommendations,
  server,
  serverStatus,
  skills,
  validation,
} as const

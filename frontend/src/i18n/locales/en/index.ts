import { applications } from './applications'
import { assistant } from './assistant'
import { auth, server } from './auth'
import { common } from './common'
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
import { skills } from './skills'
import { validation } from './validation'

export const en = {
  ...common,
  auth,
  server,
  applications,
  assistant,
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
  skills,
  validation,
} as const

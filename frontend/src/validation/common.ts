import { z } from 'zod'
import type { ValidationKey } from '@/i18n/messages'

/**
 * Shared Zod building blocks, reused by business-form schemas starting in
 * Phase F1 (no business schemas are defined in F0 itself).
 */

export const nonEmptyString = (message: ValidationKey) => z.string().trim().min(1, message)

/**
 * A number input kept as a form-level `string` (not coerced) so an empty
 * value is distinguishable from `0` — the caller maps `''` to `null` at
 * submit time to explicitly clear a nullable field (e.g. `expected_wage`,
 * `preferred_travel_radius_km`), rather than silently coercing blank to
 * zero. `integer: true` matches `PositiveIntegerField`-backed fields;
 * omitted for `DecimalField`-backed ones (`expected_wage`).
 */
export const optionalNonNegativeNumberString = (message: ValidationKey, { integer = false } = {}) =>
  z.string().trim().refine(
    (value) => {
      if (value === '') return true
      const numeric = Number(value)
      if (Number.isNaN(numeric) || numeric < 0) return false
      return integer ? Number.isInteger(numeric) : true
    },
    { message },
  )

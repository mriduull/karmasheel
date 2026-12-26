import { z } from 'zod'

/**
 * Shared Zod building blocks, reused by business-form schemas starting in
 * Phase F1 (no business schemas are defined in F0 itself).
 */

/**
 * Exactly `length` digits, no separators. Matches
 * `profiles/models.py:pan_vat_number_validator` (`^\d{9}$`) exactly.
 *
 * Registration validates phone numbers in `validation/auth.ts` to match
 * the account serializer's ten-ASCII-digit requirement.
 */
export const digitsOfLength = (length: number) =>
  z
    .string()
    .trim()
    .regex(new RegExp(`^\\d{${length}}$`), `Must be exactly ${length} digits.`)

export const nonEmptyString = (label: string) => z.string().trim().min(1, `${label} is required.`)

/**
 * A number input kept as a form-level `string` (not coerced) so an empty
 * value is distinguishable from `0` — the caller maps `''` to `null` at
 * submit time to explicitly clear a nullable field (e.g. `expected_wage`,
 * `preferred_travel_radius_km`), rather than silently coercing blank to
 * zero. `integer: true` matches `PositiveIntegerField`-backed fields;
 * omitted for `DecimalField`-backed ones (`expected_wage`).
 */
export const optionalNonNegativeNumberString = (label: string, { integer = false } = {}) =>
  z.string().trim().refine(
    (value) => {
      if (value === '') return true
      const numeric = Number(value)
      if (Number.isNaN(numeric) || numeric < 0) return false
      return integer ? Number.isInteger(numeric) : true
    },
    {
      message: integer ? `${label} must be a whole number, zero or more.` : `${label} must be zero or more.`,
    },
  )

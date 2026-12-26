import { z } from 'zod'
import { validationKey } from '@/i18n/messages'
import { optionalNonNegativeNumberString } from './common'

/**
 * Every numeric field here is kept as a form-level `string` (never
 * `z.coerce.number()`/`valueAsNumber`) so the component can convert to a
 * real number (or `null`, to explicitly clear an optional field) at
 * submit time — see pages/worker/Profile.tsx. This sidesteps the
 * React-Hook-Form-plus-Zod-coercion typing friction entirely rather than
 * fighting it.
 *
 * Mirrors `profiles/models.py:WorkerProfile` + `WorkerProfileSerializer`
 * exactly, split into the same independently-PATCHable sections used in
 * the form. `address` is deliberately NOT here — it moved into the
 * unified Location section (`LocationPicker`, F4.5), submitted together
 * with `latitude`/`longitude` as one `LocationValue` rather than as a
 * plain text field alongside `experience_years`.
 * - `experience_years`: `PositiveSmallIntegerField(default=0)`, NOT
 *   nullable — always a real integer ≥ 0 when this section is submitted.
 */
export const workerBasicsSchema = z.object({
  experience_years: z
    .string()
    .trim()
    .min(1, validationKey('validation.experienceRequired'))
    .refine(
      (value) => !Number.isNaN(Number(value)) && Number(value) >= 0 && Number.isInteger(Number(value)),
      { message: validationKey('validation.experienceWhole') },
    ),
})

export type WorkerBasicsFormValues = z.infer<typeof workerBasicsSchema>

/**
 * `is_available`: `BooleanField(default=True)`.
 * `expected_wage`: `DecimalField(..., null=True, blank=True, validators=[MinValueValidator(0)])`.
 * `preferred_travel_radius_km`: `PositiveIntegerField(null=True, blank=True)`.
 * Both numeric fields are optional/nullable — an empty form value means
 * "clear this field" (sent as `null`), not zero.
 */
export const workerAvailabilitySchema = z.object({
  is_available: z.boolean(),
  expected_wage: optionalNonNegativeNumberString('validation.expectedWageNegative'),
  preferred_travel_radius_km: optionalNonNegativeNumberString('validation.travelRadiusWhole', {
    integer: true,
  }),
})

export type WorkerAvailabilityFormValues = z.infer<typeof workerAvailabilitySchema>

/** Same separators and Unicode normalization as preprocess_skill_phrase in Django. */
export const skillPhraseKey = (phrase: string) =>
  phrase.toLowerCase().normalize('NFC').replace(/[^\p{L}\p{N}\p{M}]+/gu, ' ').trim()

/** `skill_input`: `ListField(child=CharField(max_length=150), required=False)`.
 * Individual chip validation only — the chip list itself is plain
 * component state (src/components/shared/SkillChipInput.tsx), not a form
 * field, since it has its own add/remove interaction rather than a
 * single input value. */
export const skillPhraseSchema = z
  .string()
  .trim()
  .min(1, validationKey('validation.skillRequired'))
  .max(150, validationKey('validation.tooLong150'))
  .regex(/\p{L}/u, validationKey('validation.skillLetters'))

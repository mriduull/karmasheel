import { z } from 'zod'
import { validationKey, type ValidationKey } from '@/i18n/messages'
import { nonEmptyString, optionalNonNegativeNumberString } from './common'

/**
 * Every numeric field is kept as a form-level `string` (never
 * `z.coerce.number()`), converted to a real number at submit time — same
 * approach as `validation/workerProfile.ts`, for the same reason
 * (sidesteps React-Hook-Form-plus-Zod-coercion typing friction).
 *
 * All schemas here mirror `jobs/models.py:JobPost` +
 * `jobs/serializers.py:JobPostSerializer` exactly, verified directly
 * against the model/serializer, not assumed:
 * - `title`: `CharField(max_length=150)` — required, no `blank=True`.
 * - `description`: `TextField()` — required, no `blank=True`.
 * - `category`/`subcategory`: required foreign keys.
 */
export const jobBasicsSchema = z.object({
  title: nonEmptyString('validation.jobTitleRequired').max(150, validationKey('validation.tooLong150')),
  description: nonEmptyString('validation.jobDescriptionRequired'),
  category: z.string().min(1, validationKey('validation.categoryRequired')),
  subcategory: z.string().min(1, validationKey('validation.subcategoryRequired')),
})

export type JobBasicsFormValues = z.infer<typeof jobBasicsSchema>

const requiredNonNegativeIntString = (
  messages: { missing: ValidationKey; invalid: ValidationKey },
  { min = 0 }: { min?: number } = {},
) =>
  z
    .string()
    .trim()
    .min(1, messages.missing)
    .refine(
      (value) => !Number.isNaN(Number(value)) && Number(value) >= min && Number.isInteger(Number(value)),
      { message: messages.invalid },
    )

/**
 * `address`/`latitude`/`longitude` are all REQUIRED on `JobPost` — unlike
 * `WorkerProfile`/`EmployerProfile`, where all three are optional. No
 * `blank=True`/`null=True` on any of the three model fields.
 *
 * Unlike `jobBasicsSchema`/`jobTermsSchema`, location is NOT a
 * react-hook-form-registered field group — `JobForm` holds it as a single
 * `LocationValue | null` (`src/types/location.ts`), same pattern as its
 * `requiredSkills`/`preferredSkills` chip state, since `LocationPicker`
 * (F4.5) owns address+lat+lon as one controlled value rather than three
 * separate form fields. `isLocationValue` is the runtime check `JobForm`
 * uses in place of a zod-registered field.
 */
export function isValidJobLocation(value: { latitude: number; longitude: number } | null): boolean {
  if (!value) return false
  return (
    Number.isFinite(value.latitude) &&
    Number.isFinite(value.longitude) &&
    value.latitude >= -90 &&
    value.latitude <= 90 &&
    value.longitude >= -180 &&
    value.longitude <= 180
  )
}

/**
 * - `wage_type`/`work_type`: choice fields with defaults — always sent
 *   explicitly here (never omitted), so the default is only a form
 *   pre-fill, not a request-time omission.
 * - `wage_amount`: `DecimalField(validators=[MinValueValidator(0)])` — no
 *   default, no `blank=True` — genuinely required, unlike
 *   `WorkerProfile.expected_wage`.
 * - `required_experience_years`: `PositiveSmallIntegerField(default=0)` — required.
 * - `number_of_workers_required`: `PositiveIntegerField(default=1, validators=[MinValueValidator(1)])` — required, minimum 1.
 * - `scheduled_datetime`/`duration_days`/`application_deadline`: all
 *   `null=True, blank=True` — genuinely optional.
 */
export const jobTermsSchema = z.object({
  wage_type: z.enum(['HOURLY', 'DAILY', 'MONTHLY', 'FIXED']),
  wage_amount: z
    .string()
    .trim()
    .min(1, validationKey('validation.wageAmountRequired'))
    .refine((value) => !Number.isNaN(Number(value)) && Number(value) >= 0, {
      message: validationKey('validation.wageAmountNegative'),
    }),
  work_type: z.enum(['FULL_TIME', 'PART_TIME', 'CONTRACT', 'ONE_TIME']),
  required_experience_years: requiredNonNegativeIntString({
    missing: 'validation.requiredExperienceRequired',
    invalid: 'validation.requiredExperienceWhole',
  }),
  number_of_workers_required: requiredNonNegativeIntString(
    { missing: 'validation.workersRequired', invalid: 'validation.workersMinimum' },
    { min: 1 },
  ),
  scheduled_datetime: z.string().trim(),
  duration_days: optionalNonNegativeNumberString('validation.durationWhole', { integer: true }),
  application_deadline: z.string().trim(),
})

export type JobTermsFormValues = z.infer<typeof jobTermsSchema>

/** The whole job form submits as ONE request (unlike the Worker/Employer
 * profile forms' independent per-section PATCHes) — `POST /api/jobs/`
 * has no concept of partial creation, so Basics/Location/Terms are
 * visually sectioned but validated and submitted together. Location
 * itself is validated separately (see `isValidJobLocation`), not part of
 * this schema. */
export const jobFormSchema = jobBasicsSchema.merge(jobTermsSchema)

export type JobFormValues = z.infer<typeof jobFormSchema>

/** `application_deadline` can only be validated as "not in the past" on
 * CREATE — `JobPostSerializer.validate_application_deadline` only checks
 * `self.instance is None`, i.e. editing an existing job never re-checks
 * this, even if the stored deadline has since passed. */
export function isDeadlineInPast(value: string): boolean {
  if (!value) return false
  return new Date(value).getTime() < Date.now()
}

/** Both values come from `datetime-local` controls and therefore share the
 * same local-time basis. An equal deadline is also invalid: employers must
 * leave workers some time to apply before work starts. */
export function isDeadlineOnOrAfterScheduledStart(
  applicationDeadline: string,
  scheduledStart: string,
): boolean {
  if (!applicationDeadline || !scheduledStart) return false

  const deadlineTime = new Date(applicationDeadline).getTime()
  const scheduledTime = new Date(scheduledStart).getTime()

  if (!Number.isFinite(deadlineTime) || !Number.isFinite(scheduledTime)) return false
  return deadlineTime >= scheduledTime
}

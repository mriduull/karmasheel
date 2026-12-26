import { z } from 'zod'
import { nonEmptyString } from './common'

export const loginSchema = z.object({
  username: nonEmptyString('Phone number'),
  password: nonEmptyString('Password'),
})

export type LoginFormValues = z.infer<typeof loginSchema>

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
/** Letters of any script with their combining marks and joiners (Nepali uses
 * both), plus spaces, hyphens, apostrophes and full stops. */
const FULL_NAME_PATTERN = /^(?=.*\p{L})(?:\p{L}[\p{M}\u200c\u200d]*|[\s.'\u2019-])+$/u

/**
 * Mirrors `accounts/serializers.py:RegisterSerializer` exactly:
 * - `full_name`: required, letters of any script and common name
 *   punctuation; stored server-side on
 *   the account's name field while Django keeps an internal generated username.
 * - `email`: OPTIONAL — `AbstractUser.email` has `blank=True`, so DRF marks
 *   it `required=False`. Format is still checked client-side if provided.
 * - `phone_number`: required, exactly 10 ASCII digits.
 * - `password`: `django.contrib.auth.password_validation.validate_password`
 *   with `MinimumLengthValidator` (default threshold 8) as the only rule
 *   checkable client-side; `UserAttributeSimilarityValidator`,
 *   `CommonPasswordValidator`, and `NumericPasswordValidator` can only be
 *   evaluated server-side — their messages surface via field-error
 *   translation (src/api/errors.ts:toFieldErrors) on submit.
 * - `role`: `WORKER` | `EMPLOYER` only, enforced by the RoleToggle UI
 *   itself (no free-text role input exists to validate).
 */
export const registerSchema = z.object({
  full_name: nonEmptyString('Full name').max(150, 'Must be at most 150 characters.').regex(
    FULL_NAME_PATTERN,
    'Name can only contain letters, spaces, hyphens, apostrophes and full stops.',
  ),
  email: z
    .string()
    .trim()
    .optional()
    .refine((value) => !value || EMAIL_PATTERN.test(value), {
      message: 'Enter a valid email address.',
    }),
  phone_number: nonEmptyString('Phone number').regex(
    /^[0-9]{10}$/,
    'Phone number must contain exactly 10 digits.',
  ),
  password: nonEmptyString('Password').min(8, 'Must be at least 8 characters.'),
  role: z.enum(['WORKER', 'EMPLOYER']),
})

export type RegisterFormValues = z.infer<typeof registerSchema>

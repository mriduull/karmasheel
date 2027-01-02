import { z } from 'zod'
import { validationKey, type ValidationKey } from '@/i18n/messages'

/** Messages are translation keys; `fieldErrorText` turns them into text when
 * the form renders. */
const required = (key: ValidationKey) => z.string().trim().min(1, validationKey(key))

export const loginSchema = z.object({
  username: required('validation.identifierRequired'),
  password: required('validation.passwordRequired'),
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
 *   evaluated server-side — their messages surface as field
 *   errors on submit.
 * - `role`: `WORKER` | `EMPLOYER` only, enforced by the RoleToggle UI
 *   itself (no free-text role input exists to validate).
 */
export const registerSchema = z.object({
  full_name: required('validation.fullNameRequired')
    .max(150, validationKey('validation.fullNameTooLong'))
    .regex(FULL_NAME_PATTERN, validationKey('validation.fullNameCharacters')),
  email: z
    .string()
    .trim()
    .optional()
    .refine((value) => !value || EMAIL_PATTERN.test(value), {
      message: validationKey('validation.emailInvalid'),
    }),
  phone_number: required('validation.phoneRequired').regex(
    /^[0-9]{10}$/,
    validationKey('validation.phoneDigits'),
  ),
  password: required('validation.passwordRequired').min(
    8,
    validationKey('validation.passwordTooShort'),
  ),
  role: z.enum(['WORKER', 'EMPLOYER']),
})

export type RegisterFormValues = z.infer<typeof registerSchema>

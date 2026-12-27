import { useEffect, useState } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { Trans, useTranslation } from 'react-i18next'
import { TransText } from '@/components/primitives/TransText'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { register as registerAccount } from '@/api/endpoints/auth'
import { ApiError, failureMessage, toFieldErrors } from '@/api/errors'
import { fieldErrorText } from '@/i18n/messages'
import { registerSchema, type RegisterFormValues } from '@/validation/auth'
import type { Role } from '@/types/user'
import { AuthCard } from '@/components/auth/AuthCard'
import { RoleToggle } from '@/components/auth/RoleToggle'
import { TextField } from '@/components/primitives/TextField'
import { PhoneField } from '@/components/primitives/PhoneField'
import { PasswordField } from '@/components/primitives/PasswordField'
import { Button } from '@/components/primitives/Button'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'

/** How long the confirmation screen auto-redirects to Login after — a
 * visible "Continue to Log In" link/button is always available too, so
 * nothing depends on this timer actually firing (accessibility, tests). */
const AUTO_REDIRECT_DELAY_MS = 3000

function isRole(value: string | null): value is Role {
  return value === 'WORKER' || value === 'EMPLOYER'
}

export function Register() {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const { t } = useTranslation()
  // The error itself, not its text, so the banner follows the language.
  const [failure, setFailure] = useState<{ error: unknown } | null>(null)
  const [registeredName, setRegisteredName] = useState<string | null>(null)

  const roleParam = searchParams.get('role')
  const preselectedRole: Role = isRole(roleParam) ? roleParam : 'WORKER'

  const {
    register: registerField,
    handleSubmit,
    watch,
    setValue,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<RegisterFormValues>({
    resolver: zodResolver(registerSchema),
    defaultValues: {
      full_name: '',
      email: '',
      phone_number: '',
      password: '',
      role: preselectedRole,
    },
  })

  const role = watch('role')

  // Successful registration never logs the user in — this effect only
  // redirects away from a confirmed registration, never toward one.
  useEffect(() => {
    if (!registeredName) return

    const timer = setTimeout(() => {
      navigate('/login', { replace: true })
    }, AUTO_REDIRECT_DELAY_MS)

    return () => clearTimeout(timer)
  }, [registeredName, navigate])

  const onSubmit = async (values: RegisterFormValues) => {
    setFailure(null)

    try {
      const account = await registerAccount({
        full_name: values.full_name,
        email: values.email || undefined,
        phone_number: values.phone_number,
        password: values.password,
        role: values.role,
      })
      setRegisteredName(account.full_name)
    } catch (error) {
      const fieldErrors = error instanceof ApiError && toFieldErrors(error)
      if (fieldErrors) {
        for (const [field, message] of Object.entries(fieldErrors)) {
          setError(field as keyof RegisterFormValues, { type: 'server', message })
        }
      } else {
        setFailure({ error })
      }
    }
  }

  if (registeredName) {
    return (
      <AuthCard title={t('auth.register.createdTitle')}>
        <p className="text-base text-text-secondary">
          <Trans
            i18nKey="auth.register.createdBody"
            components={{
              name: <strong className="text-text-primary" />,
              value: <TransText text={registeredName} />,
            }}
          />
        </p>
        <Button
          variant="primary"
          className="mt-6 w-full"
          onClick={() => navigate('/login', { replace: true })}
        >
          {t('auth.register.continueToLogin')}
        </Button>
      </AuthCard>
    )
  }

  return (
    <AuthCard title={t('auth.register.title')}>
      {failure && (
        <div className="mb-4">
          <ErrorBanner message={failureMessage(failure.error, t)} />
        </div>
      )}

      <form onSubmit={handleSubmit(onSubmit)} noValidate className="flex flex-col gap-4">
        <RoleToggle
          label={t('auth.register.roleLabel')}
          value={role}
          onChange={(nextRole) => setValue('role', nextRole, { shouldValidate: true })}
        />

        <div className="order-1">
          <TextField
            label={t('auth.register.fullName')}
            autoComplete="section-register name"
            error={fieldErrorText(t, errors.full_name?.message)}
            {...registerField('full_name')}
          />
        </div>
        <div className="order-4">
          <PasswordField
            label={t('auth.password')}
            autoComplete="section-register new-password"
            error={fieldErrorText(t, errors.password?.message)}
            {...registerField('password')}
          />
        </div>
        <div className="order-2">
          <TextField
            label={t('auth.register.email')}
            type="email"
            autoComplete="section-register email"
            hint={t('auth.register.emailHint')}
            error={fieldErrorText(t, errors.email?.message)}
            {...registerField('email')}
          />
        </div>
        <div className="order-3">
          <PhoneField
            label={t('auth.phoneNumber')}
            autoComplete="section-register tel-national"
            hint={t('auth.register.phoneHint')}
            error={fieldErrorText(t, errors.phone_number?.message)}
            {...registerField('phone_number')}
          />
        </div>
        <Button type="submit" variant="primary" isLoading={isSubmitting} className="order-5 mt-2">
          {t('auth.register.submit')}
        </Button>
      </form>

      <p className="mt-6 text-center text-base text-text-secondary">
        {t('auth.register.haveAccount')}{' '}
        <Link to="/login" className="font-semibold text-brand-primary hover:underline">
          {t('auth.register.loginLink')}
        </Link>
      </p>
    </AuthCard>
  )
}

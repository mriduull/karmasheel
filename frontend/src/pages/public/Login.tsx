import type { TFunction } from 'i18next'
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { useTranslation } from 'react-i18next'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { fetchCurrentUser, login } from '@/api/endpoints/auth'
import { ApiError, failureMessage } from '@/api/errors'
import { fieldErrorText } from '@/i18n/messages'
import { tokenStorage } from '@/api/tokenStorage'
import { useAuthStore } from '@/state/authStore'
import { queryClient } from '@/lib/queryClient'
import { loginSchema, type LoginFormValues } from '@/validation/auth'
import { AuthCard } from '@/components/auth/AuthCard'
import { TextField } from '@/components/primitives/TextField'
import { PasswordField } from '@/components/primitives/PasswordField'
import { Button } from '@/components/primitives/Button'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'

/** Distinguishes a bad-credentials 401 from every other failure — the
 * design spec calls for its own plain-language copy rather than the
 * generic session-ended fallback in src/api/errors.ts, which is written
 * for an already-authenticated session unexpectedly expiring, not a
 * failed login attempt. */
function loginFailureMessage(error: unknown, t: TFunction): string {
  return error instanceof ApiError && error.kind === 'unauthorized'
    ? t('auth.login.invalidCredentials')
    : failureMessage(error, t)
}

export function Login() {
  const navigate = useNavigate()
  const location = useLocation()
  const { t } = useTranslation()
  // The error itself, not its text, so the banner follows the language.
  const [failure, setFailure] = useState<{ error: unknown } | null>(null)

  const {
    register: registerField,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<LoginFormValues>({
    resolver: zodResolver(loginSchema),
    defaultValues: { username: '', password: '' },
  })

  const onSubmit = async (values: LoginFormValues) => {
    setFailure(null)

    try {
      const tokens = await login(values)
      tokenStorage.setRefreshToken(tokens.refresh)
      useAuthStore.getState().setAccessToken(tokens.access)

      const user = await fetchCurrentUser()
      useAuthStore.getState().setUser(user)
      queryClient.setQueryData(['me'], user)

      const from = (location.state as { from?: { pathname?: string } } | null)?.from
      const roleHome = user.role === 'WORKER' ? '/worker' : '/employer'
      navigate(from?.pathname ?? roleHome, { replace: true })
    } catch (error) {
      // Login can succeed while the follow-up /me request fails. Never
      // leave a refresh token behind for a session that did not finish
      // bootstrapping into a known user/role.
      useAuthStore.getState().logout()

      setFailure({ error })
    }
  }

  return (
    <AuthCard title={t('auth.login.title')}>
      {failure && (
        <div className="mb-4">
          <ErrorBanner message={loginFailureMessage(failure.error, t)} />
        </div>
      )}

      <form
        onSubmit={handleSubmit(onSubmit)}
        autoComplete="off"
        noValidate
        className="flex flex-col gap-4"
      >
        <TextField
          label={t('auth.login.identifier')}
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          hint={t('auth.login.identifierHint')}
          error={fieldErrorText(t, errors.username?.message)}
          {...registerField('username')}
        />
        <PasswordField
          label={t('auth.password')}
          error={fieldErrorText(t, errors.password?.message)}
          {...registerField('password')}
        />

        <Button type="submit" variant="primary" isLoading={isSubmitting} className="mt-2">
          {t('auth.login.submit')}
        </Button>
      </form>

      <p className="mt-6 text-center text-base text-text-secondary">
        {t('auth.login.newHere')}{' '}
        <Link to="/register" className="font-semibold text-brand-primary hover:underline">
          {t('auth.login.registerLink')}
        </Link>
      </p>
    </AuthCard>
  )
}

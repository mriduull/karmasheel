import { forwardRef, useState, type InputHTMLAttributes } from 'react'
import { Eye, EyeOff } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { TextField } from './TextField'

interface PasswordFieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'type'> {
  label: string
  error?: string
  hint?: string
}

export const PasswordField = forwardRef<HTMLInputElement, PasswordFieldProps>(
  function PasswordField({ className = '', ...props }, ref) {
    const { t } = useTranslation()
    const [visible, setVisible] = useState(false)
    const Icon = visible ? EyeOff : Eye

    return (
      <TextField
        ref={ref}
        autoComplete="current-password"
        {...props}
        type={visible ? 'text' : 'password'}
        className={`w-full pr-12 ${className}`}
        inputAction={
          <button
            type="button"
            aria-label={visible ? t('auth.hidePassword') : t('auth.showPassword')}
            disabled={props.disabled}
            onClick={() => setVisible((shown) => !shown)}
            className="absolute inset-y-0 right-0 flex w-11 items-center justify-center rounded-sm text-text-secondary hover:text-brand-primary"
          >
            <Icon size={20} aria-hidden="true" />
          </button>
        }
      />
    )
  },
)

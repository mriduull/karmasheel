import { forwardRef, type InputHTMLAttributes } from 'react'
import { TextField } from './TextField'

interface PhoneFieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'type'> {
  label: string
  error?: string
  hint?: string
}

/** Shapes the on-screen keyboard. Registration validates the phone format. */
export const PhoneField = forwardRef<HTMLInputElement, PhoneFieldProps>(function PhoneField(
  props,
  ref,
) {
  return <TextField ref={ref} type="tel" inputMode="tel" autoComplete="tel" {...props} />
})

import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { MapPinned, X } from 'lucide-react'
import { Button } from '@/components/primitives/Button'
import type { LocationValue } from '@/types/location'
import { LocationDetails } from './LocationDetails'
import { LocationPicker } from './LocationPicker'

interface LocationFieldProps {
  value: LocationValue | null
  onChange: (value: LocationValue | null) => void
  label: string
  description?: string
  error?: string
}

/**
 * A saved place in a form. The map and the place search contact outside services as soon
 * as they are there, so they are added only after the person has read the notice and asked
 * for them. Opening and closing them never changes the value: what was chosen stays.
 */
export function LocationField({ value, onChange, label, description, error }: LocationFieldProps) {
  const { t } = useTranslation()
  const id = useId()
  const [isOpen, setIsOpen] = useState(false)

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h3 className="text-lg font-semibold text-text-primary">{label}</h3>
        {description && <p className="mt-1 text-sm text-text-secondary">{description}</p>}
      </div>

      {error && (
        <p role="alert" className="text-sm font-medium text-danger-text">
          {error}
        </p>
      )}

      {!isOpen && (
        <div className="flex flex-col gap-2 rounded-md border border-text-secondary/20 bg-surface-muted p-3">
          {value ? (
            <>
              <LocationDetails value={value} />
              <Button variant="secondary" className="self-start" onClick={() => onChange(null)}>
                <X size={18} aria-hidden="true" />
                {t('location.clear')}
              </Button>
            </>
          ) : (
            <p className="text-sm text-text-secondary">{t('commute.browse.noPlace')}</p>
          )}
        </div>
      )}

      <p id={`${id}-notice`} className="text-sm text-text-secondary">
        {t('location.privacyNotice')}
      </p>
      <Button
        variant="secondary"
        className="self-start"
        aria-expanded={isOpen}
        aria-describedby={`${id}-notice`}
        onClick={() => setIsOpen(!isOpen)}
      >
        {!isOpen && <MapPinned size={18} aria-hidden="true" />}
        {isOpen ? t('commute.browse.close') : t('location.open')}
      </Button>

      {isOpen && <LocationPicker value={value} onChange={onChange} />}
    </div>
  )
}

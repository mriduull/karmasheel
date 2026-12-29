import { displayNumber } from '@/i18n/digits'
import type { Ref } from 'react'
import { useTranslation } from 'react-i18next'
import { textLanguage } from '@/i18n/language'
import { addressText, MAP_POINT_ADDRESS } from '@/lib/address'
import type { LocationValue } from '@/types/location'

interface LocationDetailsProps {
  value: LocationValue
  /** Shown in place of the address, for example while it is looked up. */
  summary?: string
  summaryRef?: Ref<HTMLParagraphElement>
}

/** A chosen place as text, without a map and without asking any outside service. */
export function LocationDetails({ value, summary, summaryRef }: LocationDetailsProps) {
  const { t } = useTranslation()
  const text = summary ?? addressText(t, value.address || MAP_POINT_ADDRESS)
  return (
    <>
      <p
        ref={summaryRef}
        tabIndex={summaryRef ? -1 : undefined}
        className="text-base font-semibold text-text-primary [overflow-wrap:anywhere]"
        lang={textLanguage(text)}
      >
        {text}
      </p>
      <dl className="grid grid-cols-1 gap-x-4 gap-y-1 text-sm text-text-secondary sm:grid-cols-2">
        <div>
          <dt className="inline font-semibold">{t('location.latitude')} </dt>
          <dd className="inline">{displayNumber(t, value.latitude.toFixed(6))}</dd>
        </div>
        <div>
          <dt className="inline font-semibold">{t('location.longitude')} </dt>
          <dd className="inline">{displayNumber(t, value.longitude.toFixed(6))}</dd>
        </div>
      </dl>
    </>
  )
}

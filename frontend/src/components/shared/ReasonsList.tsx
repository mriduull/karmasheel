import { CheckCircle2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { StoredText } from '@/components/primitives/StoredText'
import { serverText, type MessageReference } from '@/i18n/messages'

interface ReasonsListProps {
  reasons: string[]
  codes?: (MessageReference | null)[]
}

/** `reasons` are plain-language sentences from the backend
 * (recommendations/services.py:_build_reasons_and_warnings), shown in the
 * reader's language where they have a code and as sent otherwise — never
 * re-derived here. Green, visually distinct from `WarningsList`. */
export function ReasonsList({ reasons, codes }: ReasonsListProps) {
  const { t } = useTranslation()
  if (reasons.length === 0) return null

  return (
    <ul className="flex flex-col gap-1">
      {reasons.map((reason, index) => (
        <li key={reason} className="flex items-start gap-2 text-sm text-success-text">
          <CheckCircle2 size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
          <StoredText>{serverText(t, reason, codes?.[index])}</StoredText>
        </li>
      ))}
    </ul>
  )
}

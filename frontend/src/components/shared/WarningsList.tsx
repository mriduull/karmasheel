import { AlertTriangle } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { StoredText } from '@/components/primitives/StoredText'
import { serverText, type MessageReference } from '@/i18n/messages'

interface WarningsListProps {
  warnings: string[]
  codes?: (MessageReference | null)[]
}

/** `warnings` are plain-language sentences from the backend
 * (recommendations/services.py:_build_reasons_and_warnings), shown in the
 * reader's language where they have a code and as sent otherwise — never
 * re-derived here. Amber, visually distinct from `ReasonsList`. */
export function WarningsList({ warnings, codes }: WarningsListProps) {
  const { t } = useTranslation()
  if (warnings.length === 0) return null

  return (
    <ul className="flex flex-col gap-1">
      {warnings.map((warning, index) => (
        <li key={warning} className="flex items-start gap-2 text-sm text-warning-text">
          <AlertTriangle size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
          <StoredText>{serverText(t, warning, codes?.[index])}</StoredText>
        </li>
      ))}
    </ul>
  )
}

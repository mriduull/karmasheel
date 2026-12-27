import type { ReactNode } from 'react'
import { textLanguage } from '@/i18n/language'

interface TransTextProps {
  text: string
  /** The element around the text, marked with the text's language. Without it, only the text. */
  as?: 'span' | 'strong'
  className?: string
}

/**
 * Stored text inside a `<Trans>` sentence: `components={{ skill: <TransText text={name} /> }}`
 * for `<skill/>` in the catalog. `<Trans>` reads tags in its `values` as markup, so a
 * name must not be passed there. Here React writes it as plain text, whatever it contains.
 */
export function TransText({ text, as: Tag, className }: TransTextProps): ReactNode {
  return Tag ? <Tag className={className} lang={textLanguage(text)}>{text}</Tag> : text
}

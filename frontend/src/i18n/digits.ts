import type { TFunction } from 'i18next'

export function nepaliDigits(text: string): string {
  return text.replace(/[0-9]/g, digit => '०१२३४५६७८९'.charAt(Number(digit)))
}

export function displayNumber(t: TFunction, value: number | string): string {
  return (t('language.code') as string) === 'ne' ? nepaliDigits(String(value)) : String(value)
}

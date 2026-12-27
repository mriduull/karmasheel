import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { fetchCategories } from '@/api/endpoints/taxonomy'
import { textLanguage } from '@/i18n/language'
import { taxonomyName } from '@/i18n/taxonomy'

interface CategorySelectProps {
  value: number | null
  onChange: (categoryId: number | null) => void
}

export function CategorySelect({ value, onChange }: CategorySelectProps) {
  const { t } = useTranslation()
  const { data, isLoading } = useQuery({
    queryKey: ['taxonomy', 'categories'],
    queryFn: fetchCategories,
  })

  return (
    <div className="flex flex-col gap-1">
      <label htmlFor="job-filter-category" className="text-base font-semibold text-text-primary">
        {t('match.category')}
      </label>
      <select
        id="job-filter-category"
        className="min-h-touch rounded-sm border border-text-secondary/30 bg-surface px-3 text-base text-text-primary focus:border-brand-primary"
        value={value ?? ''}
        onChange={(event) => onChange(event.target.value ? Number(event.target.value) : null)}
        disabled={isLoading}
      >
        <option value="">{t('match.allCategories')}</option>
        {data?.map((category) => (
          <option key={category.id} value={category.id} lang={textLanguage(taxonomyName(t, category))}>
            {taxonomyName(t, category)}
          </option>
        ))}
      </select>
    </div>
  )
}

import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import type { CategoryTree } from '@/types/taxonomy'
import { textLanguage } from '@/i18n/language'
import { taxonomyName } from '@/i18n/taxonomy'

interface CategoryTileProps {
  category: CategoryTree
}

/** Landing-page category teaser tile — deep-links into Job Browse
 * pre-filtered by this category (JobBrowse reads `?category=` from the URL). */
export function CategoryTile({ category }: CategoryTileProps) {
  const { t } = useTranslation()
  const subcategoryCount = category.subcategories.length

  return (
    <Link
      to={`/jobs?category=${category.id}`}
      className="flex min-h-touch flex-col gap-1 rounded-md border border-text-secondary/10 bg-surface p-4 shadow-card transition-colors hover:bg-surface-muted"
    >
      <span className="text-lg font-semibold text-text-primary" lang={textLanguage(taxonomyName(t, category))}>
        {taxonomyName(t, category)}
      </span>
      <span className="text-sm text-text-secondary">
        {t('landing.categories.subcategories', { count: subcategoryCount })}
      </span>
    </Link>
  )
}

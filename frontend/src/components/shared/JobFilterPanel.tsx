import { useTranslation } from 'react-i18next'
import type { WorkType } from '@/types/job'
import { Button } from '@/components/primitives/Button'
import { CategorySelect } from './CategorySelect'
import { SubcategorySelect } from './SubcategorySelect'
import { WorkTypeSelect } from './WorkTypeSelect'

interface JobFilterPanelProps {
  categoryId: number | null
  subcategoryId: number | null
  workType: WorkType | null
  onCategoryChange: (categoryId: number | null) => void
  onSubcategoryChange: (subcategoryId: number | null) => void
  onWorkTypeChange: (workType: WorkType | null) => void
  onClearFilters: () => void
  hasActiveFilters: boolean
}

/**
 * Category → subcategory (dependent) and work type — the filters of the
 * ordinary list. There is no keyword/title search field, deliberately: the
 * endpoint has no such parameter. Distance is a search of its own, see
 * `RoadSearchPanel`.
 *
 * Always visible and responsively stacked (1 column on mobile, a wider
 * row on larger screens) rather than a slide-up sheet — a simpler,
 * F0-primitive-only foundation for this phase; a true bottom-sheet
 * pattern is a candidate follow-up, not required by this phase's scope.
 */
export function JobFilterPanel({
  categoryId,
  subcategoryId,
  workType,
  onCategoryChange,
  onSubcategoryChange,
  onWorkTypeChange,
  onClearFilters,
  hasActiveFilters,
}: JobFilterPanelProps) {
  const { t } = useTranslation()

  return (
    <div className="rounded-md border border-text-secondary/10 bg-surface p-4 shadow-card">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <CategorySelect
          value={categoryId}
          onChange={onCategoryChange}
        />
        <SubcategorySelect
          categoryId={categoryId}
          value={subcategoryId}
          onChange={onSubcategoryChange}
        />
        <WorkTypeSelect value={workType} onChange={onWorkTypeChange} />
      </div>

      {hasActiveFilters && (
        <div className="mt-4">
          <Button type="button" variant="secondary" onClick={onClearFilters}>
            {t('jobs.browse.clearFilters')}
          </Button>
        </div>
      )}
    </div>
  )
}

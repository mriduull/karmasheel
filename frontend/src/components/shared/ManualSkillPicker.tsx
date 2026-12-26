import { useEffect, useId, useMemo, useState } from 'react'
import { flushSync } from 'react-dom'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import { fetchTaxonomyTree, searchSkills } from '@/api/endpoints/taxonomy'
import type { SkillTagSummary } from '@/types/skill'
import { Button } from '@/components/primitives/Button'
import { textLanguage } from '@/i18n/language'
import { nameMatches, skillPath, taxonomyName } from '@/i18n/taxonomy'

interface ManualSkillPickerProps {
  id: string
  onSelect: (skill: SkillTagSummary) => void
  onCancel: () => void
}

const MAX_RESULTS = 10
const MAX_AREAS = 4

export function ManualSkillPicker({ id, onSelect, onCancel }: ManualSkillPickerProps) {
  const { t } = useTranslation()
  const searchId = useId()
  const searchHintId = useId()
  const [search, setSearch] = useState('')
  const [submittedSearch, setSubmittedSearch] = useState('')
  const categoryId = useId()
  const subcategoryId = useId()
  const skillId = useId()
  const [selectedCategoryId, setSelectedCategoryId] = useState<number | null>(null)
  const [selectedSubcategoryId, setSelectedSubcategoryId] = useState<number | null>(null)
  const [selectedSkillId, setSelectedSkillId] = useState<number | null>(null)

  const taxonomyQuery = useQuery({
    queryKey: ['taxonomy', 'tree'],
    queryFn: fetchTaxonomyTree,
  })

  useEffect(() => {
    const timeout = window.setTimeout(() => setSubmittedSearch(search.trim()), 300)
    return () => window.clearTimeout(timeout)
  }, [search])
  const searching = search.trim().length >= 2
  const searchQuery = useQuery({
    queryKey: ['taxonomy', 'skill-search', submittedSearch],
    queryFn: ({ signal }) => searchSkills(submittedSearch, signal),
    enabled: submittedSearch.length >= 2,
    retry: false,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  })
  const isSearchPending = search.trim() !== submittedSearch || searchQuery.isFetching

  // Results are looked up in the tree, so a search selects exactly what the lists would.
  const skillsById = useMemo(() => new Map<number, SkillTagSummary>(
    (taxonomyQuery.data ?? []).flatMap((category) => category.subcategories.flatMap((subcategory) =>
      subcategory.skills.map((skill) => [skill.id, {
        ...skill,
        category: category.name,
        category_ne: category.name_ne,
        subcategory: subcategory.name,
        subcategory_ne: subcategory.name_ne,
      }] as const),
    )),
  ), [taxonomyQuery.data])
  // Never offer the results of an earlier text while the next ones load.
  const found = searching && !isSearchPending && !searchQuery.isError
    ? (searchQuery.data ?? []).flatMap((result) => skillsById.get(result.id) ?? [])
    : []
  const areas = searching
    ? (taxonomyQuery.data ?? []).flatMap((category) => [
        ...(nameMatches(category, search) ? [{ category, subcategory: null }] : []),
        ...category.subcategories
          .filter((subcategory) => nameMatches(subcategory, search))
          .map((subcategory) => ({ category, subcategory })),
      ]).slice(0, MAX_AREAS)
    : []

  const selectedCategory = taxonomyQuery.data?.find(
    (category) => category.id === selectedCategoryId,
  )
  const selectedSubcategory = selectedCategory?.subcategories.find(
    (subcategory) => subcategory.id === selectedSubcategoryId,
  )
  const selectedSkill = selectedSubcategory?.skills.find((skill) => skill.id === selectedSkillId)

  if (taxonomyQuery.isLoading) {
    return <p id={id} className="text-sm text-text-secondary">{t('skills.picker.loading')}</p>
  }

  if (taxonomyQuery.isError) {
    return (
      <div id={id} role="alert" className="flex flex-wrap items-center gap-2 text-sm text-danger-text">
        <span>{t('skills.picker.failed')}</span>
        <Button type="button" variant="secondary" onClick={() => taxonomyQuery.refetch()}>
          {t('common.retry')}
        </Button>
        <Button type="button" variant="secondary" onClick={onCancel}>
          {t('common.cancel')}
        </Button>
      </div>
    )
  }

  return (
    <div id={id} className="flex flex-col gap-3 rounded-sm border border-text-secondary/20 bg-surface p-3">
      <p className="text-sm font-semibold text-text-primary">{t('skills.picker.title')}</p>
      <div className="flex flex-col gap-1">
        <label htmlFor={searchId} className="text-sm font-medium text-text-primary">
          {t('skills.picker.search')}
        </label>
        <input
          id={searchId}
          type="search"
          autoFocus
          autoComplete="off"
          maxLength={150}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          onKeyDown={(event) => {
            // The picker is inside a form that Enter would submit.
            if (event.key === 'Enter') event.preventDefault()
          }}
          aria-describedby={searchHintId}
          className="min-h-touch rounded-sm border border-text-secondary/30 bg-surface px-3 text-base text-text-primary focus:border-brand-primary"
        />
        <span id={searchHintId} className="text-sm text-text-secondary">{t('skills.picker.searchHint')}</span>
      </div>
      <div className="flex flex-col gap-2">
        <div role="status">
          {searching && (isSearchPending || searchQuery.isError || found.length + areas.length === 0) && (
            <p className="text-sm text-text-secondary">
              {t(
                isSearchPending
                  ? 'skills.picker.searching'
                  : searchQuery.isError
                    ? 'skills.picker.searchFailed'
                    : 'skills.picker.noResults',
              )}
            </p>
          )}
        </div>
        {found.length + areas.length > 0 && (
          <ul aria-label={t('skills.picker.results')} className="flex flex-col gap-2">
            {areas.map(({ category, subcategory }) => (
              <li key={`${category.id}-${subcategory?.id ?? ''}`}>
                <button
                  type="button"
                  className="min-h-touch text-left text-sm font-semibold text-brand-primary underline"
                  onClick={() => {
                    // The next list is disabled, and cannot take focus, until this renders.
                    flushSync(() => {
                      setSelectedCategoryId(category.id)
                      setSelectedSubcategoryId(subcategory?.id ?? null)
                      setSelectedSkillId(null)
                      setSearch('')
                    })
                    document.getElementById(subcategory ? skillId : subcategoryId)?.focus()
                  }}
                >
                  {t('skills.picker.openArea', { area: taxonomyName(t, subcategory ?? category) })}
                </button>
              </li>
            ))}
            {found.slice(0, MAX_RESULTS).map((skill) => (
              <li key={skill.id}>
                <Button
                  type="button"
                  variant="secondary"
                  className="w-full justify-start py-2 text-left"
                  onClick={() => onSelect(skill)}
                >
                  <span className="min-w-0 break-words" lang={textLanguage(taxonomyName(t, skill))}>
                    {taxonomyName(t, skill)}
                    <span className="block text-sm font-normal" lang={textLanguage(skillPath(t, skill))}>
                      {skillPath(t, skill)}
                    </span>
                  </span>
                </Button>
              </li>
            ))}
          </ul>
        )}
        {found.length > MAX_RESULTS && (
          <p className="text-sm text-text-secondary">{t('skills.picker.moreResults', { max: MAX_RESULTS })}</p>
        )}
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="flex flex-col gap-1">
          <label htmlFor={categoryId} className="text-sm font-medium text-text-primary">
            {t('skills.picker.category')}
          </label>
          <select
            id={categoryId}
            value={selectedCategoryId ?? ''}
            onChange={(event) => {
              setSelectedCategoryId(event.target.value ? Number(event.target.value) : null)
              setSelectedSubcategoryId(null)
              setSelectedSkillId(null)
            }}
            className="min-h-touch rounded-sm border border-text-secondary/30 bg-surface px-3 text-base text-text-primary focus:border-brand-primary"
          >
            <option value="">{t('skills.picker.selectCategory')}</option>
            {taxonomyQuery.data?.map((category) => (
              <option key={category.id} value={category.id} lang={textLanguage(taxonomyName(t, category))}>
                {taxonomyName(t, category)}
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-col gap-1">
          <label htmlFor={subcategoryId} className="text-sm font-medium text-text-primary">
            {t('skills.picker.subcategory')}
          </label>
          <select
            id={subcategoryId}
            value={selectedSubcategoryId ?? ''}
            disabled={!selectedCategory}
            onChange={(event) => {
              setSelectedSubcategoryId(event.target.value ? Number(event.target.value) : null)
              setSelectedSkillId(null)
            }}
            className="min-h-touch rounded-sm border border-text-secondary/30 bg-surface px-3 text-base text-text-primary focus:border-brand-primary disabled:cursor-not-allowed disabled:opacity-60"
          >
            <option value="">{t('skills.picker.selectSubcategory')}</option>
            {selectedCategory?.subcategories.map((subcategory) => (
              <option key={subcategory.id} value={subcategory.id} lang={textLanguage(taxonomyName(t, subcategory))}>
                {taxonomyName(t, subcategory)}
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-col gap-1">
          <label htmlFor={skillId} className="text-sm font-medium text-text-primary">
            {t('skills.picker.skill')}
          </label>
          <select
            id={skillId}
            value={selectedSkillId ?? ''}
            disabled={!selectedSubcategory}
            onChange={(event) =>
              setSelectedSkillId(event.target.value ? Number(event.target.value) : null)
            }
            className="min-h-touch rounded-sm border border-text-secondary/30 bg-surface px-3 text-base text-text-primary focus:border-brand-primary disabled:cursor-not-allowed disabled:opacity-60"
          >
            <option value="">{t('skills.picker.selectSkill')}</option>
            {selectedSubcategory?.skills.map((skill) => (
              <option key={skill.id} value={skill.id} lang={textLanguage(taxonomyName(t, skill))}>
                {taxonomyName(t, skill)}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="secondary"
          disabled={!selectedSkill}
          onClick={() =>
            selectedSkill &&
            selectedSubcategory &&
            onSelect({
              ...selectedSkill,
              subcategory: selectedSubcategory.name,
              subcategory_ne: selectedSubcategory.name_ne,
            })
          }
        >
          {t('skills.picker.select')}
        </Button>
        <Button type="button" variant="secondary" onClick={onCancel}>
          {t('common.cancel')}
        </Button>
      </div>
    </div>
  )
}

import type { TFunction } from 'i18next'

/**
 * Names of categories, subcategories and skills, for display only. English
 * names stay in state and in requests: the API matches skills by them, and it
 * does not know the Nepali ones. An entry without a Nepali name is shown in
 * English; `textLanguage()` marks the result for screen readers.
 */
interface Named {
  name: string
  name_ne?: string | null
}

const choose = (t: TFunction, name: string, nepali: unknown) =>
  (t('language.code') as string) === 'ne' && typeof nepali === 'string' && nepali.trim() ? nepali : name

export const taxonomyName = (t: TFunction, entry: Named) => choose(t, entry.name, entry.name_ne)

interface InTrade {
  category_name: string
  category_name_ne?: string | null
  subcategory_name: string
  subcategory_name_ne?: string | null
}

/** Of a job, or a term matched in one. */
export const categoryName = (t: TFunction, job: Omit<InTrade, 'subcategory_name'>) =>
  choose(t, job.category_name, job.category_name_ne)
export const subcategoryName = (t: TFunction, job: Omit<InTrade, 'category_name'>) =>
  choose(t, job.subcategory_name, job.subcategory_name_ne)

interface SkillTrade {
  category?: string
  category_ne?: string
  subcategory: string
  subcategory_ne?: string
}

export const skillSubcategory = (t: TFunction, skill: SkillTrade) =>
  choose(t, skill.subcategory, skill.subcategory_ne)

/** "Category → Subcategory" of a skill. */
export const skillPath = (t: TFunction, skill: SkillTrade) =>
  [skill.category && choose(t, skill.category, skill.category_ne), skillSubcategory(t, skill)]
    .filter(Boolean)
    .join(' → ')

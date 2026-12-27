import { describe, expect, it } from 'vitest'
import { act, render, renderHook, screen } from '@testing-library/react'
import i18next from '@/i18n'
import { SkillChipList } from '@/components/shared/SkillChipList'
import { useSkillLabels } from '@/hooks/useSkillLabels'
import { serverText } from './messages'
import { categoryName, skillPath, subcategoryName, taxonomyName } from './taxonomy'

const english = i18next.getFixedT('en')
const nepali = i18next.getFixedT('ne')

const WALL = { id: 1, name: 'Finishing', name_ne: 'भित्ताको फिनिसिङ', subcategory: 'Masonry' }
const CAR = { id: 2, name: 'Finishing', name_ne: 'गाडीको फिनिसिङ', subcategory: 'Body Work' }

describe('taxonomy display names', () => {
  it('are Nepali only in the Nepali interface', () => {
    expect(taxonomyName(english, WALL)).toBe('Finishing')
    expect(taxonomyName(nepali, WALL)).toBe('भित्ताको फिनिसिङ')
  })

  it.each([undefined, null, '', '  ', 5, {}])('fall back to English for %j', (name_ne) => {
    expect(taxonomyName(nepali, { name: 'Finishing', name_ne: name_ne as string })).toBe('Finishing')
  })

  it('cover the trade of a job and of a skill, each part on its own', () => {
    const job = { category_name: 'Construction', category_name_ne: 'निर्माण', subcategory_name: 'Masonry', subcategory_name_ne: '' }
    expect([categoryName(nepali, job), subcategoryName(nepali, job)]).toEqual(['निर्माण', 'Masonry'])
    expect(skillPath(nepali, { category: 'Construction', category_ne: 'निर्माण', subcategory: 'Masonry' })).toBe('निर्माण → Masonry')
    expect(skillPath(english, { subcategory: 'Masonry', subcategory_ne: 'डकर्मी' })).toBe('Masonry')
  })

  it('tell apart skills that share an English name, and mark the language', async () => {
    await i18next.changeLanguage('ne')
    const { rerender } = render(<SkillChipList skills={[WALL, CAR]} />)
    expect(screen.getByText('भित्ताको फिनिसिङ')).toHaveAttribute('lang', 'ne')
    expect(screen.getByText('गाडीको फिनिसिङ')).toBeInTheDocument()
    rerender(<SkillChipList skills={[{ ...WALL, name_ne: '' }]} />)
    expect(screen.getByText('Finishing')).toHaveAttribute('lang', 'en')
  })
})

describe('useSkillLabels', () => {
  it('labels known skills only, and does not guess between two of the same name', async () => {
    await i18next.changeLanguage('ne')
    const { result } = renderHook(() => useSkillLabels([WALL]))
    expect(result.current.skillLabel('Finishing')).toBe('भित्ताको फिनिसिङ')
    expect(result.current.skillLabel('finishing walls')).toBe('finishing walls')

    act(() => result.current.rememberSkills([WALL]))
    expect(result.current.skillLabel('Finishing')).toBe('भित्ताको फिनिसिङ')
    act(() => result.current.rememberSkills([CAR]))
    expect(result.current.skillLabel('Finishing')).toBe('Finishing')
  })
})

describe('skills in server messages', () => {
  const missing = (skill: object) => ({ code: 'match_missing_required_skills', params: { skills: [skill] } })

  it('use the Nepali name in Nepali and the English one in English', () => {
    expect(serverText(nepali, 'sent', missing(WALL))).toContain('भित्ताको फिनिसिङ')
    expect(serverText(english, 'sent', missing(WALL))).toBe('Missing required skill(s): Finishing.')
  })

  it('use the English name when there is no usable Nepali one', () => {
    for (const skill of [{ name: 'Finishing' }, { ...WALL, name_ne: 7 }, { ...WALL, name_ne: ' ' }]) {
      expect(serverText(nepali, 'sent', missing(skill))).toContain('Finishing')
    }
  })
})

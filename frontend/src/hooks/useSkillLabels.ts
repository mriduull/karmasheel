import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { taxonomyName } from '@/i18n/taxonomy'

interface KnownSkill {
  id: number
  name: string
  name_ne?: string
}

const add = (known: ReadonlyMap<string, KnownSkill[]>, skills: KnownSkill[]) => {
  const next = new Map(known)
  for (const skill of skills) {
    const others = (next.get(skill.name) ?? []).filter(({ id }) => id !== skill.id)
    next.set(skill.name, [...others, skill])
  }
  return next
}

/**
 * Display names for forms that hold skills as English names, because that is
 * what they send. Only skills the person picked or the job already had are
 * known; typed words are shown as typed. A name that belongs to two known
 * skills stays in English instead of guessing which one is meant.
 */
export function useSkillLabels(initial: KnownSkill[] = []) {
  const { t } = useTranslation()
  const [known, setKnown] = useState(() => add(new Map(), initial))

  return {
    rememberSkills: (skills: KnownSkill[]) => setKnown((current) => add(current, skills)),
    skillLabel: (name: string) => {
      const skills = known.get(name)
      return skills?.length === 1 ? taxonomyName(t, skills[0]) : name
    },
  }
}

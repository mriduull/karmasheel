/** Skill names are compared without case or surrounding spaces. */
export const skillNameKey = (name: string) => name.trim().toLocaleLowerCase()

export const includesSkill = (names: string[], name: string) =>
  names.some((candidate) => skillNameKey(candidate) === skillNameKey(name))

export const withoutSkills = (names: string[], removed: string[]) =>
  names.filter((name) => !includesSkill(removed, name))

/** Replaces one name, without leaving the replacement in the list twice. */
export const replaceSkill = (names: string[], from: string, to: string) =>
  names
    .map((name) => (skillNameKey(name) === skillNameKey(from) ? to : name))
    .filter((name, index, all) => all.findIndex((other) => skillNameKey(other) === skillNameKey(name)) === index)

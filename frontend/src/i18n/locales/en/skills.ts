/** Entering skills and checking how they were matched. */
export const skills = {
  add: 'Add',
  placeholder: 'e.g. House Wiring, ghar wiring',
  waitingToSave: '{{label}} waiting to be saved',
  remove: 'Remove {{skill}}',
  pendingReview:
    'Not submitted yet. When you save, our team will be asked to review {{skills}}. This does not add a matching skill.',
  percentMatch: '{{percent}}% match',
  use: 'Use {{skill}}',
  otherMatches: 'Other matches',
  unmatched: {
    title_one: "We couldn't confidently match this skill:",
    title_other: "We couldn't confidently match these skills:",
    body: 'Our team will review it and it may appear as a matched skill soon.',
  },
  submitted: {
    title: 'Review request recorded',
    body_one: 'Sent to our team for review. Not saved as a matching skill.',
    body_other: 'Sent to our team for review. Not saved as matching skills.',
  },
  picker: {
    title: 'Choose a standardized skill',
    loading: 'Loading available skills…',
    failed: 'Available skills could not be loaded.',
    category: 'Category',
    subcategory: 'Subcategory',
    skill: 'Skill',
    selectCategory: 'Select a category',
    selectSubcategory: 'Select a subcategory',
    selectSkill: 'Select a skill',
    select: 'Select skill',
  },
  review: {
    label: 'Review match for {{term}}',
    title: 'Check this automatic match',
    matched: '“{{term}}” was matched to <skill>{{skill}}</skill>.',
    matchedPercent: '“{{term}}” was matched to <skill>{{skill}}</skill> ({{percent}}% match).',
    similar: 'Similar skills',
    keep: 'Keep this match',
    chooseAnother: 'Choose another skill',
    sendForReview: 'Remove this match and send original for review',
    notThis: 'Not the job I was looking for',
  },
  inference: {
    label: 'Recognized skills',
    possible: 'Possible match: {{skill}}',
    howMatched: 'Click to see how this was matched',
    entered:
      'You entered <term>“{{term}}”</term>. It mapped to <skill>{{skill}}</skill> with {{percent}}% confidence.',
    enteredAlias:
      'You entered <term>“{{term}}”</term>. It mapped to <skill>{{skill}}</skill> with {{percent}}% confidence using a saved alias.',
    enteredReordered:
      'You entered <term>“{{term}}”</term>. It mapped to <skill>{{skill}}</skill> with {{percent}}% confidence using the same words in another order.',
    enteredTypo:
      'You entered <term>“{{term}}”</term>. It mapped to <skill>{{skill}}</skill> with {{percent}}% confidence using typo-tolerant matching.',
    taxonomy: 'Taxonomy: <path>{{category}} — {{subcategory}}</path>',
    differentSubcategory:
      'This skill belongs to a different subcategory than the one currently selected for the job.',
    others: 'Other suggestions',
    useSuggested: 'Use suggested skill {{skill}}',
  },
  suggestions: {
    tooMany: 'Save up to {{max}} new skill phrases at a time.',
    checking: 'Checking skill matches…',
    failed: 'Skill matches could not be checked. You can still choose a skill manually or save.',
    label: 'Skill matches for {{term}}',
    none: 'No close match for “{{term}}”',
    best: 'Best match for “{{term}}”',
    possible: 'Possible matches for “{{term}}”',
    reviewHint: 'Send this phrase for review when you save.',
  },
} as const

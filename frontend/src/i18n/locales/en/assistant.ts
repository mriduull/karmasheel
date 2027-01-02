/** The "describe your work" skill assistant. */
export const assistant = {
  label: 'Natural-language skill assistant',
  describe: {
    worker: 'Describe your work experience',
    job: 'Describe the work needed',
  },
  languages: 'English, नेपाली, Romanized Nepali, or mixed language. Remove names and contact details.',
  preview: 'Preview of the text to be processed',
  aiNotice:
    'When AI suggestions are enabled, this text is sent to an external AI provider (Google Gemini or Groq). Otherwise it is only checked against known local skills.',
  privacyConfirm:
    'I removed names, contact details, exact addresses, employer identities, and confidential information.',
  privacyLimit: 'Automated checks cannot guarantee removal of all personal information.',
  submit: 'Suggest skills',
  processing: 'Processing…',
  checking: 'Checking your description…',
  starting: 'Similar-skill search is still starting, so this may take longer than usual.',
  keepAdding: 'You can keep adding skills manually below.',
  canStillAdd: 'You can still add skills manually below.',
  failed: 'The description could not be processed.',
  textStillChecked:
    'Your text was still checked for skills we already know. You can also add skills manually below.',
  similarUnavailable: 'Some similar-skill suggestions are unavailable right now.',
  similarStarting: 'The search was still starting, so trying again shortly may help.',
  conflictsUnchecked:
    'We could not confirm that every suggestion was checked against what your description rules out.',
  providerError: {
    feature_disabled: 'AI suggestions are turned off.',
    not_configured: 'AI suggestions are not set up.',
    quota_exhausted: 'The AI service has reached its usage limit. Try again later.',
    quota_deferred: 'The AI service has reached its usage limit. Try again later.',
    timeout: 'The AI service took too long to answer.',
    invalid_response: 'The AI service sent an answer we could not use.',
    provider_unavailable: 'The AI service is temporarily unavailable.',
    other: 'AI suggestions are not available right now.',
  },
  local: {
    title: 'Skills you can add',
  },
  esco: {
    title: 'Not in our skill list yet',
    body: 'These names come from ESCO, the European skills list. If you add one, it is sent to our team for review when you save this form. It is not saved as a matching skill.',
  },
  reviewOnly: {
    title: 'Similar skills, for review only',
    body: 'We could not confirm these, so they cannot be added from here. If one is right, add it manually below.',
    fromEsco: 'from ESCO, not our skill list',
  },
  unresolved: {
    title: 'Could not be confirmed',
    body: 'We could not confirm a skill for these. If they matter, add the skill manually below.',
    reviewHint: 'When you save, an admin will receive the phrases you select for review. They won’t count as matching skills.',
    request: 'Add for admin review',
    required: 'Review as required',
    preferred: 'Review as preferred',
  },
  negated: {
    title: 'Read as a “no”, so not suggested',
    body: 'If we misread one, add the skill manually below.',
  },
  occupations: 'Occupational suggestions (not verified identities):',
  qualifications:
    'Qualifications or authorizations were detected for review; they are not verified credentials or skill assignments.',
  none: 'No skills were suggested. Add them manually below.',
  readAs: '(read as “{{text}}”)',
  checkDetail: 'Check this detail, which the skill may not cover: {{details}}',
  youWrote: 'You wrote “{{text}}”',
  requirement: {
    required: 'required',
    preferred: 'preferred',
    unspecified: 'requirement not specified',
    preference: 'described as a preference',
    claimed: 'from your description',
  },
  inList: {
    required: 'In your required skills',
    preferred: 'In your preferred skills',
  },
  notSubmitted: 'Not submitted yet. Save to send it for review.',
  sent: 'Sent for review',
  add: 'Add',
  added: 'Added',
  addAs: {
    required: 'Add as required',
    preferred: 'Add as preferred',
  },
  moveTo: {
    required: 'Move to required',
    preferred: 'Move to preferred',
  },
  relation: {
    broader: 'more general than what you described',
    narrower: 'more specific than what you described',
    related: 'related, but not the same skill',
    other: 'not confirmed as the same skill',
  },
  occupationRelation: {
    broader: 'more general than what you described',
    narrower: 'more specific than what you described',
    related: 'related, but not the same occupation',
    other: 'not confirmed as the same occupation',
  },
  /** Why a suggestion or a claim was held back. */
  reason: {
    contradictory_provider_claims: 'read as both a yes and a no in your description',
    possible_contradiction: 'may conflict with something your description rules out',
    contradiction_not_checked: 'could not be checked against what your description rules out',
    normalized_concept_more_specific_than_source: 'was read as something more specific than you wrote',
    learning_is_not_possessed_skill: 'described as something to learn',
    uncertain_clause: 'your description sounds unsure about this',
    authorization_is_not_skill: 'a licence or authorization, not a skill',
    other: 'needs a manual check',
  },
  negation: {
    ability: 'described as something you do not do',
    not_mandatory: 'described as not mandatory',
    excluded: 'described as not wanted',
  },
} as const

/** Shared job, filter and match components. */
export const match = {
  category: 'Category',
  allCategories: 'All categories',
  workType: 'Work type',
  anyWorkType: 'Any work type',
  employerVerification: {
    VERIFIED: 'Verified employer',
    PENDING: 'Verification pending',
    UNVERIFIED: 'Not yet verified',
    REJECTED: 'Verification not approved',
  },
  estimateNote:
    'Match scores are estimates based on the available information. They do not guarantee eligibility, selection or employment.',
  outOf100: 'out of 100 match',
  straightLine: '{{distance}} km away in a straight line',
  distanceUnknown: 'Distance unknown',
  why: 'Why this match?',
  hideDetails: 'Hide details',
  score: {
    skills: 'Skills',
    distance: 'Distance',
    experience: 'Experience',
    availability: 'Availability & wage fit',
    trust: 'Trust & reliability',
  },
  requiredMatched: 'Required skills matched: {{matched}} · coverage {{coverage}}%',
  missingRequired: 'Missing required skills:',
  noSkills: 'None specified.',
  mutualFit: 'Mutual fit: {{score}}',
  mutualFitHint: 'How well this suits both sides — not part of the match score above.',
} as const

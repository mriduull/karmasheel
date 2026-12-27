/** Worker and employer profiles, the profile photo and verification. */
export const profile = {
  save: 'Save',
  saved: 'Saved',
  optional: 'Optional',
  optionalClear: 'Optional — leave blank to remove',
  location: 'Location',
  photo: {
    title: 'Profile photo',
    hint: 'Shown on your profile and generated CV.',
    cvHint: 'Shown in the CV preview and PDF.',
    empty: 'Photo',
    formats: 'JPG, PNG, or WebP. Maximum 2 MB.',
    previewOnly: 'Preview only — click Upload photo to save it to your profile.',
    chooseFirst: 'Choose a photo before saving.',
    upload: 'Upload photo',
  },
  readiness: {
    ready: 'Your profile is ready to show employers.',
    suggest: 'Add {{items}} to improve your matches. <page>Update profile</page>',
    notReady: 'Add a few more details to get better matches.',
    missing: 'Still needed: {{items}}. <page>Complete your profile</page>',
    and: ' and ',
    item: {
      address: 'your address',
      skill: 'at least one skill',
      location: 'your location, so distance-based matching can work',
      wage: 'your expected wage',
    },
  },
  worker: {
    title: 'Worker Profile',
    basics: 'Basics',
    basicsHint: 'Your address and experience.',
    experience: 'Years of experience',
    locationHint:
      'Optional. We use your saved location for road distances only if you agree separately. We never guess it from your address.',
    locationLabel: 'Your usual starting location for work',
    availability: 'Availability & Wage',
    available: 'Available for work',
    expectedWage: 'Expected wage',
    travelRadius: 'How far you can travel for work (km)',
  },
  skills: {
    title: 'Skills',
    hint: 'Enter a skill in English or Romanized Nepali, such as “wiring ghar” or “wiring at house”.',
    yours: 'Your skills',
    yoursHint:
      'Press Add or Enter to compare matches. Choose a skill or leave the phrase for automatic matching when you save.',
    readyToSave_one: '{{count}} skill is ready to save. Review the matches above, then click Save.',
    readyToSave_other: '{{count}} skills are ready to save. Review the matches above, then click Save.',
    chooseManually: 'Choose a skill manually',
    selectedNotice: '{{skill}} selected. Save this section to apply the change.',
    removedNotice: '{{skill}} removed. Save this section to apply the change.',
    keptNotice: 'Automatic match kept: {{skill}}.',
    reviewCancelledKept: 'Review request for “{{term}}” cancelled. The current match is kept.',
    reviewCancelled: 'Review request for “{{term}}” cancelled. Choose a match or remove the phrase.',
    tooMany:
      'Save up to {{max}} phrases and {{max}} review requests at once. Choose matches or remove extra entries first.',
    alreadyQueued:
      '“{{term}}” is already queued for review. Cancel that review or remove the duplicate phrase.',
    queuedLabel: 'Skill reviews waiting to be saved',
    queuedTitle: 'Admin review queued',
    queued: '“{{term}}” will be sent when you save.',
    queuedRemoves:
      '“{{term}}” will be sent when you save, and {{skill}} will be removed from your profile.',
    cancelReview: 'Cancel review',
    cancelReviewFor: 'Cancel review for {{term}}',
    selected: 'Selected standardized skills',
    viewDetails: 'View details',
    remove: 'Remove {{skill}} ({{subcategory}})',
    detailsLabel: 'Match details for {{skill}}',
    matched: '“<term/>” matched to <skill/> with a <score>{{percent}}% score</score>.',
    otherOptions: 'Other match options',
    noOthers: 'No other close matches were found.',
    noScore:
      'This saved skill has no match score from the current session. Add the phrase again and save to recalculate it.',
  },
  employer: {
    title: 'Employer Profile',
    details: 'Business Details',
    detailsHint: 'Your organization name, address, and PAN/VAT registration number.',
    organization: 'Organization name',
    panVat: 'PAN/VAT number',
    panVatHint: '9 digits, e.g. 123456789 — optional',
    locationHint: 'Optional — helps complete your profile. Never guessed from your address.',
    locationLabel: 'Business location',
  },
  verification: {
    VERIFIED: 'Your account is verified. You can post jobs and see everything My Jobs offers.',
    PENDING:
      "An administrator is reviewing your account. You'll be able to post jobs once verified — there's no in-app way to speed this up.",
    UNVERIFIED:
      "Your account hasn't been reviewed yet. An administrator verifies new employer accounts — there's no in-app way to request this.",
    REJECTED:
      "Your verification wasn't approved. There's no in-app appeal — contact an administrator through your organization's usual channel if you believe this is a mistake.",
  },
} as const

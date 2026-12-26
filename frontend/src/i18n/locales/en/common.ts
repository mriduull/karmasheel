export const common = {
  brand: {
    name: 'Workforce Matching',
  },
  language: {
    /** Tells code that has only `t` which language it writes. */
    code: 'en',
    label: 'Language',
  },
  common: {
    loading: 'Loading',
    loadingApp: 'Loading Workforce Matching',
    retry: 'Try again',
    cancel: 'Cancel',
    backHome: 'Back to Workforce Matching',
    unknown: 'Unknown',
    role: {
      WORKER: 'Worker',
      EMPLOYER: 'Employer',
    },
  },
  notFound: {
    title: 'Page not found',
    body: "We couldn't find the page you're looking for.",
  },
  unauthorized: {
    title: 'Not available',
    genericBody: "You don't have permission to view this page.",
    unverifiedEmployer:
      "Available once your account is verified. An administrator reviews new employer accounts — there's no in-app way to speed this up.",
    rejectedEmployer:
      "Your employer verification wasn't approved, so this isn't available. There's no in-app appeal — contact an administrator through your organization's usual channel if you believe this is a mistake.",
    checkingVerification: 'Checking verification status',
    verificationCheckFailed: "We couldn't check your verification status.",
  },
  comingSoon: {
    body: 'This screen is built in {{phase}} of the implementation plan. This route, its guard, and the surrounding navigation are already wired up.',
  },
} as const

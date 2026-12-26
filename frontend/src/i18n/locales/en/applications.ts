/** Applying, and everything that happens to an application afterwards. */
export const applications = {
  status: {
    APPLIED: 'Applied',
    SHORTLISTED: 'Shortlisted',
    CONTACTED: 'Contacted',
    HIRED: 'Hired',
    COMPLETED: 'Completed',
    REJECTED: 'Not selected',
  },
  /** Only the worker can withdraw and only the employer can cancel. */
  withdrawn: {
    WORKER: 'Withdrawn by you',
    EMPLOYER: 'Withdrawn by worker',
  },
  cancelled: {
    WORKER: 'Cancelled by employer',
    EMPLOYER: 'Cancelled by you',
  },
  action: {
    SHORTLISTED: 'Shortlist',
    CONTACTED: 'Mark as Contacted',
    HIRED: 'Hire',
    REJECTED: 'Reject',
    COMPLETED: 'Mark Completed',
    CANCELLED: 'Cancel',
  },
  confirm: {
    REJECTED: {
      title: 'Reject this application?',
      body: "{{name}} will be marked as not selected for this job. This can't be undone.",
    },
    CANCELLED: {
      title: 'Cancel this application?',
      body: "This application will be cancelled. This can't be undone.",
    },
    back: 'Go back',
  },
  apply: {
    submit: 'Apply',
    loginPrompt: '<page>Log in as a worker</page> to apply.',
    closed: 'This job is no longer accepting applications.',
    already: 'You applied to this job.',
    viewYours: 'View your applications',
    sent: 'Application sent.',
    sentBody: 'The employer will review your application.',
    note: 'Note to the employer (optional)',
    noProfile: 'We could not find your worker profile. Please try logging in again.',
  },
  applied: 'Applied {{date}}',
  yourNote: 'Your note: {{note}}',
  employerNote: 'Employer note: {{note}}',
  workerNote: "Worker's note: {{note}}",
  withdraw: 'Withdraw',
  withdrawDialog: {
    title: 'Withdraw this application?',
    body: "You're about to withdraw your application for <job>{{title}}</job>. This can't be undone, and you won't be able to apply to this job again from this account.",
    confirm: 'Withdraw application',
    cancel: 'Keep application',
  },
  mine: {
    title: 'My Applications',
    emptyTitle: "You haven't applied to any jobs yet",
    emptyBody: 'Browse active jobs and apply to get started.',
    browse: 'Browse Jobs',
  },
  summary: {
    none: "You haven't applied to any jobs yet.",
    browse: 'Browse jobs to get started',
    total_one: 'application total',
    total_other: 'applications total',
    inProgress: '{{count}} in progress',
    viewAll: 'View all applications',
  },
  forJob: {
    title: 'Applications',
    emptyTitle: 'No applications yet for this job',
    emptyBody: 'Check back once workers start applying.',
    filterLabel: 'Filter by status',
    group: {
      ALL: 'All',
      NEW: 'New',
      IN_PROGRESS: 'In progress',
      CLOSED_OUT: 'Closed out',
    },
    groupEmpty: 'No applications in "{{group}}"',
    tryAnotherFilter: 'Try a different filter.',
  },
} as const

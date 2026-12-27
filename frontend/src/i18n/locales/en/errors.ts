export const errors = {
  offline: "You appear to be offline — some actions won't work until you're back online.",
  unreachable:
    'Cannot reach the server. It may be down, or this address may be blocked — please try again in a moment.',
  sessionEnded: 'Your session ended — please log in again.',
  forbidden: "You don't have permission to do that.",
  invalidForm: 'Please check the highlighted fields and try again.',
  generic: 'Something went wrong — please try again.',
} as const

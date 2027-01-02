/** Matched jobs, matched workers and what would open up more jobs. */
export const recommendations = {
  jobs: {
    title: 'Recommended Jobs',
    intro: 'Jobs matched to your profile, with the reasons why.',
    emptyTitle: 'No job suggestions right now',
    emptyBody:
      "We couldn't find an active job matching your skills, availability, and travel preferences. Browse all jobs or check back later.",
    browse: 'Browse Jobs',
    noProfileTitle: 'Complete your profile to see matches',
    noProfileBody:
      'Add your skills to get better job suggestions. Add a location and give permission separately if you want road distances.',
    completeProfile: 'Complete your profile',
  },
  opportunities: {
    title: 'Opportunity Advisory',
    intro:
      'These are jobs that came close in our match estimate. See which skills could improve your match. Recommended Jobs shows your stronger matches. The employer makes the final hiring decision.',
    emptyTitle: 'No near-miss jobs to show right now',
    emptyBody: 'Check Recommended Jobs for your strongest matches.',
    viewRecommended: 'View Recommended Jobs',
    nearMiss: 'Near-miss jobs',
    skills: 'Skills that would help',
    skillsIntro: 'Learning these skills could improve your match for more of the jobs above.',
    updateSkills: 'Update your skills',
    neededFor_one:
      '<skill/> — a required skill for {{count}} job that came close in our match estimate.',
    neededFor_other:
      '<skill/> — a required skill for {{count}} jobs that came close in our match estimate.',
    uncertain: 'This may change once the road distance is known.',
    groupCounts: 'Road distance known: {{verified}} · not known: {{notVerified}}',
    jobNumber: 'Job #{{id}}',
  },
  workers: {
    title: 'Recommended Workers',
    emptyTitle: 'No matching workers yet for this job',
    emptyBody: 'Check back once more workers with relevant skills complete their profiles.',
    alreadyApplied: 'Already applied to this job:',
    experience_one: '{{count}} year experience',
    experience_other: '{{count}} years experience',
    available: 'Available',
    notAvailable: 'Not currently available',
    expects: 'Expects Rs. {{amount}}',
  },
  candidates: {
    title: 'Candidates',
    intro:
      'A simple list of available workers whose skills roughly match this job — not ranked or scored. For a fully explained, ranked comparison, see <page>Recommended Workers</page>.',
    emptyTitle: 'No candidates found',
    emptyBody: "No available workers currently match this job's subcategory.",
  },
} as const

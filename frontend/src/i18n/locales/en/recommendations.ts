/** Matched jobs, matched workers and what would open up more jobs. */
export const recommendations = {
  jobs: {
    title: 'Recommended Jobs',
    intro: 'Jobs matched to your profile, with the reasons why.',
    emptyTitle: 'No recommended jobs right now',
    emptyBody:
      "We couldn't find an active job matching your skills, availability, and travel preferences. Browse all jobs or check back later.",
    browse: 'Browse Jobs',
    noProfileTitle: 'Complete your profile to see matches',
    noProfileBody: 'We need your skills and location to recommend jobs.',
    completeProfile: 'Complete your profile',
  },
  opportunities: {
    title: 'Opportunity Advisory',
    intro:
      "Jobs you're close to qualifying for, and what would help. This is different from Recommended Jobs — those are jobs you already match strongly; this page is about closing the gap on jobs you don't match yet.",
    emptyTitle: "You're either well-matched already or there's nothing close yet",
    emptyBody: 'Check Recommended Jobs for your strongest matches.',
    viewRecommended: 'View Recommended Jobs',
    nearMiss: 'Near-miss jobs',
    skills: 'Skills that would help',
    skillsIntro: 'Learning these would help you qualify for more of the jobs above.',
    updateSkills: 'Update your skills',
    neededFor_one: "<skill/> — needed for {{count}} job you're close to qualifying for.",
    neededFor_other: "<skill/> — needed for {{count}} jobs you're close to qualifying for.",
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

import type { Translation } from '../../types'
import type * as en from '../en/applications'

export const applications: Translation<typeof en.applications> = {
  status: {
    APPLIED: 'आवेदन दिइएको',
    SHORTLISTED: 'पहिलो छनोटमा परेको',
    CONTACTED: 'सम्पर्क गरिएको',
    HIRED: 'काममा लगाइएको',
    COMPLETED: 'काम सकिएको',
    REJECTED: 'छानिएन',
  },
  withdrawn: {
    WORKER: 'तपाईंले फिर्ता लिएको',
    EMPLOYER: 'कामदारले फिर्ता लिएको',
  },
  cancelled: {
    WORKER: 'रोजगारदाताले रद्द गरेको',
    EMPLOYER: 'तपाईंले रद्द गरेको',
  },
  action: {
    SHORTLISTED: 'पहिलो छनोटमा राख्नुहोस्',
    CONTACTED: 'सम्पर्क गरियो भनी राख्नुहोस्',
    HIRED: 'काममा लगाउनुहोस्',
    REJECTED: 'अस्वीकार गर्नुहोस्',
    COMPLETED: 'काम सकियो भनी राख्नुहोस्',
    CANCELLED: 'रद्द गर्नुहोस्',
  },
  confirm: {
    REJECTED: {
      title: 'यो आवेदन अस्वीकार गर्ने?',
      body: '{{name}} यो कामका लागि छानिएन भनेर राखिनेछ। यो फेरि बदल्न मिल्दैन।',
    },
    CANCELLED: {
      title: 'यो आवेदन रद्द गर्ने?',
      body: 'यो आवेदन रद्द हुनेछ। यो फेरि बदल्न मिल्दैन।',
    },
    back: 'पछाडि जानुहोस्',
  },
  apply: {
    submit: 'आवेदन दिनुहोस्',
    loginPrompt: 'आवेदन दिन <page>कामदारको खाताबाट लग इन गर्नुहोस्</page>।',
    closed: 'यो काममा अब आवेदन दिन मिल्दैन।',
    already: 'तपाईंले यो काममा आवेदन दिइसक्नुभयो।',
    viewYours: 'आफ्ना आवेदन हेर्नुहोस्',
    sent: 'आवेदन पठाइयो।',
    sentBody: 'रोजगारदाताले तपाईंको आवेदन हेर्नुहुनेछ।',
    note: 'रोजगारदातालाई केही भन्नु छ? (नलेखे पनि हुन्छ)',
    noProfile: 'तपाईंको कामदार प्रोफाइल भेटिएन। फेरि लग इन गरेर हेर्नुहोस्।',
  },
  applied: '{{date}} मा आवेदन दिइएको',
  yourNote: 'तपाईंले लेखेको: {{note}}',
  employerNote: 'रोजगारदाताले लेखेको: {{note}}',
  workerNote: 'कामदारले लेखेको: {{note}}',
  withdraw: 'फिर्ता लिनुहोस्',
  withdrawDialog: {
    title: 'यो आवेदन फिर्ता लिने?',
    body: 'तपाईं <job>{{title}}</job> को आवेदन फिर्ता लिँदै हुनुहुन्छ। यो फेरि बदल्न मिल्दैन, र यो खाताबाट यही काममा फेरि आवेदन दिन पनि मिल्दैन।',
    confirm: 'आवेदन फिर्ता लिनुहोस्',
    cancel: 'आवेदन रहन दिनुहोस्',
  },
  mine: {
    title: 'मेरा आवेदन',
    emptyTitle: 'तपाईंले अहिलेसम्म कुनै काममा आवेदन दिनुभएको छैन',
    emptyBody: 'खुला कामहरू हेर्नुहोस् र मन परेकोमा आवेदन दिनुहोस्।',
    browse: 'काम खोज्नुहोस्',
  },
  summary: {
    none: 'तपाईंले अहिलेसम्म कुनै काममा आवेदन दिनुभएको छैन।',
    browse: 'काम खोज्न सुरु गर्नुहोस्',
    total_one: 'जम्मा आवेदन',
    total_other: 'जम्मा आवेदन',
    inProgress: '{{count}} वटा अझै चल्दै',
    viewAll: 'सबै आवेदन हेर्नुहोस्',
  },
  forJob: {
    title: 'आवेदनहरू',
    emptyTitle: 'यो काममा अहिलेसम्म आवेदन आएको छैन',
    emptyBody: 'कामदारले आवेदन दिन थालेपछि यहाँ देखिन्छ।',
    filterLabel: 'अवस्था हेरेर छान्नुहोस्',
    group: {
      ALL: 'सबै',
      NEW: 'नयाँ',
      IN_PROGRESS: 'चल्दै गरेका',
      CLOSED_OUT: 'टुङ्गिएका',
    },
    groupEmpty: '“{{group}}” मा कुनै आवेदन छैन',
    tryAnotherFilter: 'अर्को छानेर हेर्नुहोस्।',
  },
}

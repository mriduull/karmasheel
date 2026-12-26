import type { Translation } from '../../types'
import type * as en from '../en/common'

export const common: Translation<typeof en.common> = {
  brand: {
    name: 'Workforce Matching',
  },
  language: {
    /** Tells code that has only `t` which language it writes. */
    code: 'ne',
    label: 'भाषा',
  },
  common: {
    loading: 'एकछिन पर्खनुहोस्',
    loadingApp: 'Workforce Matching खुल्दै छ, एकछिन पर्खनुहोस्',
    retry: 'फेरि प्रयास गर्नुहोस्',
    cancel: 'रद्द गर्नुहोस्',
    backHome: 'Workforce Matching मा फर्कनुहोस्',
    unknown: 'थाहा छैन',
    role: {
      WORKER: 'कामदार',
      EMPLOYER: 'रोजगारदाता',
    },
  },
  notFound: {
    title: 'पेज भेटिएन',
    body: 'तपाईंले खोज्नुभएको पेज भेटिएन।',
  },
  unauthorized: {
    title: 'यो पेज अहिले हेर्न मिल्दैन',
    genericBody: 'तपाईंको खाताबाट यो पेज हेर्न मिल्दैन।',
    unverifiedEmployer:
      'तपाईंको खाता प्रमाणित भएपछि यो पेज खुल्छ। नयाँ रोजगारदाताको खाता एडमिनले जाँच्नुहुन्छ — यहाँबाट छिटो गराउन भने मिल्दैन।',
    rejectedEmployer:
      'तपाईंको खाता प्रमाणित गरिएन, त्यसैले यो पेज हेर्न मिल्दैन। यहाँबाट फेरि जाँच गर्न भन्न मिल्दैन — गल्ती भएको जस्तो लागे आफ्नो संस्थाले सधैं सम्पर्क गर्ने बाटोबाट एडमिनलाई भन्नुहोस्।',
    checkingVerification: 'तपाईंको खाता प्रमाणित भयो कि भएन हेर्दै छौं',
    verificationCheckFailed: 'तपाईंको खाता प्रमाणित भयो कि भएन हेर्न सकिएन।',
  },
  comingSoon: {
    body: 'यो पेज अझै बन्दै छ ({{phase}})।',
  },
}

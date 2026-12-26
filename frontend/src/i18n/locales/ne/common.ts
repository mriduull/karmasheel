import type { Translation } from '../../types'
import type * as en from '../en/common'

export const common: Translation<typeof en.common> = {
  brand: {
    name: 'Workforce Matching',
  },
  language: {
    label: 'भाषा',
  },
  common: {
    loading: 'लोड हुँदै छ',
    loadingApp: 'Workforce Matching लोड हुँदै छ',
    retry: 'फेरि प्रयास गर्नुहोस्',
    backHome: 'Workforce Matching मा फर्कनुहोस्',
    unknown: 'थाहा छैन',
    role: {
      WORKER: 'कामदार',
      EMPLOYER: 'रोजगारदाता',
    },
  },
  notFound: {
    title: 'पृष्ठ भेटिएन',
    body: 'तपाईंले खोज्नुभएको पृष्ठ भेटिएन।',
  },
  unauthorized: {
    title: 'उपलब्ध छैन',
    genericBody: 'तपाईंलाई यो पृष्ठ हेर्ने अनुमति छैन।',
    unverifiedEmployer:
      'तपाईंको खाता प्रमाणित भएपछि यो उपलब्ध हुनेछ। नयाँ रोजगारदाताका खाताहरू प्रशासकले जाँच गर्नुहुन्छ — यसलाई छिटो गराउने सुविधा यहाँ छैन।',
    rejectedEmployer:
      'तपाईंको रोजगारदाता प्रमाणीकरण स्वीकृत भएन, त्यसैले यो उपलब्ध छैन। यहाँबाट पुनरावेदन गर्न मिल्दैन — यो गल्ती हो जस्तो लागेमा आफ्नो संस्थाको सामान्य माध्यमबाट प्रशासकलाई सम्पर्क गर्नुहोस्।',
    checkingVerification: 'प्रमाणीकरणको अवस्था जाँच हुँदै छ',
    verificationCheckFailed: 'तपाईंको प्रमाणीकरणको अवस्था जाँच गर्न सकिएन।',
  },
  comingSoon: {
    body: 'यो पृष्ठ कार्यान्वयन योजनाको {{phase}} मा बनाइनेछ। यसको ठेगाना, पहुँच नियन्त्रण र नेभिगेसन भने तयार छन्।',
  },
}

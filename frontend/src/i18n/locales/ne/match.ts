import type { Translation } from '../../types'
import type * as en from '../en/match'

export const match: Translation<typeof en.match> = {
  category: 'वर्ग',
  allCategories: 'सबै वर्ग',
  workType: 'कामको प्रकार',
  anyWorkType: 'जुनसुकै प्रकार',
  employerVerification: {
    VERIFIED: 'प्रमाणित रोजगारदाता',
    PENDING: 'प्रमाणीकरण हुन बाँकी',
    UNVERIFIED: 'अझै प्रमाणित छैन',
    REJECTED: 'प्रमाणीकरण स्वीकृत भएन',
  },
  outOf100: '100 मा मिलान अङ्क',
  kmAway: '{{distance}} किमि टाढा',
  distanceUnknown: 'दूरी थाहा छैन',
  why: 'किन मिल्यो?',
  hideDetails: 'विवरण लुकाउनुहोस्',
  score: {
    skills: 'सीप',
    distance: 'दूरी',
    experience: 'अनुभव',
    availability: 'उपलब्धता र ज्याला मिलान',
    trust: 'विश्वास र भरपर्दोपन',
  },
  requiredMatched: 'मिलेका आवश्यक सीप: {{matched}} · पूरा भएको {{coverage}}%',
  missingRequired: 'नपुगेका आवश्यक सीप:',
  noSkills: 'केही उल्लेख गरिएको छैन।',
  mutualFit: 'दुवैतर्फको मिलान: {{score}}',
  mutualFitHint: 'यो दुवै पक्षलाई कति मिल्छ भन्ने हो — माथिको मिलान अङ्कमा जोडिँदैन।',
}

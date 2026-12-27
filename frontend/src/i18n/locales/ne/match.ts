import type { Translation } from '../../types'
import type * as en from '../en/match'

export const match: Translation<typeof en.match> = {
  category: 'कामको क्षेत्र',
  allCategories: 'सबै क्षेत्र',
  workType: 'कामको प्रकार',
  anyWorkType: 'जुनसुकै प्रकार',
  employerVerification: {
    VERIFIED: 'प्रमाणित रोजगारदाता',
    PENDING: 'प्रमाणित हुन बाँकी',
    UNVERIFIED: 'अझै प्रमाणित छैन',
    REJECTED: 'प्रमाणित गरिएन',
  },
  estimateNote:
    'उपलब्ध जानकारीका आधारमा काम कति मिल्छ भन्ने अनुमान गरिएको हो। यो अङ्कले कामका लागि योग्य ठहरिने, छनोट हुने वा काम पाइने निश्चित गर्दैन।',
  outOf100: '100 मा कति मिल्छ',
  straightLine: 'सिधा नाप्दा {{distance}} किमि टाढा',
  distanceUnknown: 'दूरी थाहा छैन',
  why: 'किन मिल्यो?',
  hideDetails: 'विवरण लुकाउनुहोस्',
  score: {
    skills: 'सीप',
    distance: 'दूरी',
    experience: 'अनुभव',
    availability: 'काम गर्न सक्ने समय र ज्याला',
    trust: 'कति भरपर्दो',
  },
  requiredMatched: 'चाहिनेमध्ये मिलेका सीप: {{matched}} · {{coverage}}% पुग्यो',
  missingRequired: 'अझै चाहिने सीप:',
  noSkills: 'केही लेखिएको छैन।',
  mutualFit: 'दुवैलाई कति मिल्छ: {{score}}',
  mutualFitHint: 'कामदार र रोजगारदाता दुवैलाई कति मिल्छ भन्ने हो — माथिको अङ्कमा यो जोडिएको छैन।',
}

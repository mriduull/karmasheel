import type { Translation } from '../../types'
import type * as en from '../en/errors'

export const errors: Translation<typeof en.errors> = {
  offline: 'इन्टरनेट चलेको छैन जस्तो छ — इन्टरनेट नआएसम्म केही काम गर्न मिल्दैन।',
  unreachable:
    'अहिले हाम्रो सेवामा जोडिन सकिएन। सेवा बन्द भएको वा रोकिएको हुन सक्छ — केही बेरपछि फेरि प्रयास गर्नुहोस्।',
  sessionEnded: 'तपाईं लग आउट हुनुभयो — फेरि लग इन गर्नुहोस्।',
  forbidden: 'तपाईंको खाताबाट यो गर्न मिल्दैन।',
  invalidForm: 'रातो अक्षरमा देखाइएका कुरा मिलाएर फेरि प्रयास गर्नुहोस्।',
  generic: 'केही गडबड भयो — फेरि प्रयास गर्नुहोस्।',
}

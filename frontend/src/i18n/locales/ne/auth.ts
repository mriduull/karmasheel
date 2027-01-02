import type { Translation } from '../../types'
import type * as en from '../en/auth'

export const auth: Translation<typeof en.auth> = {
  phoneNumber: 'फोन नम्बर',
  password: 'पासवर्ड',
  showPassword: 'पासवर्ड देखाउनुहोस्',
  hidePassword: 'पासवर्ड लुकाउनुहोस्',
  login: {
    title: 'लग इन',
    identifier: 'फोन नम्बर वा इमेल',
    identifierHint: 'पहिले नै खाता छ भने युजरनेम लेखे पनि हुन्छ।',
    submit: 'लग इन गर्नुहोस्',
    newHere: 'पहिलो पटक आउनुभएको हो?',
    registerLink: 'खाता खोल्नुहोस्',
    invalidCredentials: 'लग इन विवरण मिलेन। फेरि प्रयास गर्नुहोस्।',
  },
  register: {
    title: 'खाता खोल्नुहोस्',
    roleLabel: 'तपाईं को हुनुहुन्छ?',
    fullName: 'पूरा नाम',
    email: 'इमेल',
    emailHint: 'नलेखे पनि हुन्छ',
    phoneHint: 'तपाईंलाई यही नम्बरमा सम्पर्क गर्छौं — नलेखी हुँदैन',
    submit: 'खाता खोल्नुहोस्',
    haveAccount: 'पहिले नै खाता छ?',
    loginLink: 'लग इन गर्नुहोस्',
    createdTitle: 'खाता खुल्यो',
    createdBody:
      'स्वागत छ, <name><value/></name> — तपाईंको खाता तयार छ। अब आफ्नो प्रोफाइल बनाउन लग इन गर्नुहोस्।',
    continueToLogin: 'लग इनमा जानुहोस्',
  },
}

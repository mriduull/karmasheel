import type { Translation } from '../../types'
import type * as en from '../en/auth'

export const auth: Translation<typeof en.auth> = {
  phoneNumber: 'फोन नम्बर',
  password: 'पासवर्ड',
  login: {
    title: 'लग इन',
    identifierHint: 'पहिले नै खाता छ भने युजरनेम लेखे पनि हुन्छ।',
    submit: 'लग इन गर्नुहोस्',
    newHere: 'पहिलो पटक आउनुभएको हो?',
    registerLink: 'खाता खोल्नुहोस्',
    invalidCredentials: 'फोन नम्बर वा पासवर्ड मिलेन। फेरि प्रयास गर्नुहोस्।',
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
      'स्वागत छ, <name>{{name}}</name> — तपाईंको खाता तयार छ। अब आफ्नो प्रोफाइल बनाउन लग इन गर्नुहोस्।',
    continueToLogin: 'लग इनमा जानुहोस्',
  },
}

export const server: Translation<typeof en.server> = {
  phoneTaken: 'यो फोन नम्बरबाट पहिले नै खाता खोलिएको छ।',
  phoneDigits: 'फोन नम्बर ठ्याक्कै 10 अङ्कको हुनुपर्छ।',
  nameCharacters: "नाममा अक्षर, खाली ठाउँ र - ' . चिन्ह मात्र राख्न मिल्छ।",
  nameTooLong: 'नाममा बढीमा 150 अक्षर लेख्न मिल्छ।',
  emailInvalid: 'इमेल मिलेन। सही इमेल लेख्नुहोस्।',
  fieldRequired: 'यो नभरी हुँदैन।',
  fieldBlank: 'यो खाली छोड्न मिल्दैन।',
  passwordTooShort: 'यो पासवर्ड धेरै छोटो छ। यसमा कम्तीमा 8 अक्षर हुनुपर्छ।',
  passwordTooCommon: 'यो पासवर्ड धेरैले राख्ने खालको छ, अर्को राख्नुहोस्।',
  passwordNumeric: 'पासवर्डमा अङ्क मात्र छ, अक्षर पनि राख्नुहोस्।',
  passwordLikeUsername: 'पासवर्ड युजरनेमसँग धेरै मिल्छ, अर्को राख्नुहोस्।',
  passwordLikeEmail: 'पासवर्ड इमेलसँग धेरै मिल्छ, अर्को राख्नुहोस्।',
  passwordLikeName: 'पासवर्ड तपाईंको नामसँग धेरै मिल्छ, अर्को राख्नुहोस्।',
}

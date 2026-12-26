import type { Translation } from '../../types'
import type * as en from '../en/auth'

export const auth: Translation<typeof en.auth> = {
  phoneNumber: 'फोन नम्बर',
  password: 'पासवर्ड',
  login: {
    title: 'लग इन',
    identifierHint: 'पहिलेका खाताहरूले आफ्नो प्रयोगकर्ता नाम पनि प्रयोग गर्न सक्छन्।',
    submit: 'लग इन गर्नुहोस्',
    newHere: 'यहाँ नयाँ हुनुहुन्छ?',
    registerLink: 'दर्ता गर्नुहोस्',
    invalidCredentials: 'फोन नम्बर वा पासवर्ड मिलेन। कृपया फेरि प्रयास गर्नुहोस्।',
  },
  register: {
    title: 'दर्ता',
    roleLabel: 'तपाईं को हुनुहुन्छ?',
    fullName: 'पूरा नाम',
    email: 'इमेल',
    emailHint: 'ऐच्छिक',
    phoneHint: 'तपाईंलाई सम्पर्क गर्न यही नम्बर प्रयोग गर्नेछौं — अनिवार्य',
    submit: 'खाता खोल्नुहोस्',
    haveAccount: 'पहिले नै खाता छ?',
    loginLink: 'लग इन गर्नुहोस्',
    createdTitle: 'खाता खुल्यो',
    createdBody:
      'स्वागत छ, <name>{{name}}</name> — तपाईंको खाता तयार छ। अब आफ्नो प्रोफाइल बनाउन लग इन गर्नुहोस्।',
    continueToLogin: 'लग इनमा जानुहोस्',
  },
}

export const validation: Translation<typeof en.validation> = {
  phoneRequired: 'फोन नम्बर आवश्यक छ।',
  phoneDigits: 'फोन नम्बर ठ्याक्कै 10 अङ्कको हुनुपर्छ।',
  passwordRequired: 'पासवर्ड आवश्यक छ।',
  passwordTooShort: 'कम्तीमा 8 अक्षर हुनुपर्छ।',
  fullNameRequired: 'पूरा नाम आवश्यक छ।',
  fullNameTooLong: 'बढीमा 150 अक्षर हुनुपर्छ।',
  fullNameCharacters: 'नाममा अक्षर, खाली ठाउँ, हाइफन, एपोस्ट्रोफी र फुलस्टप मात्र राख्न मिल्छ।',
  emailInvalid: 'सही इमेल ठेगाना लेख्नुहोस्।',
}

export const server: Translation<typeof en.server> = {
  phoneTaken: 'यो फोन नम्बरबाट पहिले नै खाता खोलिएको छ।',
  phoneDigits: 'फोन नम्बर ठ्याक्कै 10 अङ्कको हुनुपर्छ।',
  nameCharacters: 'नाममा अक्षर, खाली ठाउँ, हाइफन, एपोस्ट्रोफी र फुलस्टप मात्र राख्न मिल्छ।',
  nameTooLong: 'नाम बढीमा 150 अक्षरको हुनुपर्छ।',
  emailInvalid: 'सही इमेल ठेगाना लेख्नुहोस्।',
  fieldRequired: 'यो विवरण आवश्यक छ।',
  fieldBlank: 'यो विवरण खाली छोड्न मिल्दैन।',
  passwordTooShort: 'यो पासवर्ड धेरै छोटो छ। यसमा कम्तीमा 8 अक्षर हुनुपर्छ।',
  passwordTooCommon: 'यो पासवर्ड धेरैले प्रयोग गर्ने खालको छ।',
  passwordNumeric: 'यो पासवर्डमा अङ्क मात्र छन्।',
  passwordLikeUsername: 'पासवर्ड प्रयोगकर्ता नामसँग धेरै मिल्दोजुल्दो छ।',
  passwordLikeEmail: 'पासवर्ड इमेल ठेगानासँग धेरै मिल्दोजुल्दो छ।',
  passwordLikeName: 'पासवर्ड तपाईंको नामसँग धेरै मिल्दोजुल्दो छ।',
}

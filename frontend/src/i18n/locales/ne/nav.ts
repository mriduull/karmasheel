import type { Translation } from '../../types'
import type * as en from '../en/nav'

export const nav: Translation<typeof en.nav> = {
  browseJobs: 'काम खोज्नुहोस्',
  login: 'लग इन',
  register: 'दर्ता',
  logout: 'लग आउट',
  more: 'थप',
  primary: 'मुख्य नेभिगेसन',
  bottomNavigation: 'तल्लो नेभिगेसन',
  worker: {
    dashboard: 'गृहपृष्ठ',
    applications: 'आवेदनहरू',
    recommendations: 'सिफारिसहरू',
    opportunities: 'अवसर सल्लाह',
    cv: 'सीभी',
    ratings: 'मूल्याङ्कन',
    profile: 'प्रोफाइल',
  },
  employer: {
    dashboard: 'गृहपृष्ठ',
    myJobs: 'मेरा कामहरू',
    profile: 'प्रोफाइल',
    postAJob: 'काम राख्नुहोस्',
    ratings: 'मूल्याङ्कन',
  },
  dashboard: 'ड्यासबोर्ड',
  footerTagline: '{{brand}} — स्थानीय कामदार र रोजगारदातालाई जोड्दै।',
}

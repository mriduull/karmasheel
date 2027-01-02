import type { Translation } from '../../types'
import type * as en from '../en/nav'

export const nav: Translation<typeof en.nav> = {
  browseJobs: 'काम खोज्नुहोस्',
  login: 'लग इन',
  register: 'खाता खोल्नुहोस्',
  logout: 'लग आउट',
  profileMenu: 'प्रोफाइल मेनु',
  more: 'थप',
  primary: 'मुख्य मेनु',
  bottomNavigation: 'तलको मेनु',
  worker: {
    dashboard: 'होम',
    applications: 'आवेदन',
    recommendations: 'मिल्ने काम',
    opportunities: 'थप सुझाव',
    cv: 'सीभी',
    ratings: 'रेटिङ',
    profile: 'प्रोफाइल',
  },
  employer: {
    dashboard: 'होम',
    myJobs: 'मेरा कामहरू',
    profile: 'प्रोफाइल',
    postAJob: 'काम राख्नुहोस्',
    ratings: 'रेटिङ',
  },
  dashboard: 'ड्यासबोर्ड',
  footerTagline: '{{brand}} — आफ्नै ठाउँका कामदार र रोजगारदातालाई जोड्ने।',
}

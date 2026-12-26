import type { Translation } from '../../types'
import type * as en from '../en/dashboard'

export const dashboard: Translation<typeof en.dashboard> = {
  welcome: 'नमस्ते, <name>{{name}}</name>',
  worker: {
    editProfile: 'प्रोफाइल पूरा गर्नुहोस् / बदल्नुहोस्',
    browseJobs: 'काम खोज्नुहोस्',
    applications: 'मेरा आवेदन',
    recommendations: 'तपाईंलाई मिल्ने कामहरू',
    opportunities: 'थप काम पाउने सुझाव',
    cv: 'तपाईंको सीभी',
    ratings: 'तपाईंको रेटिङ',
    yourApplications: 'तपाईंका आवेदन',
  },
  employer: {
    myJobs: 'मेरा कामहरू',
    postJob: 'काम राख्नुहोस्',
    postNeedsVerification: 'तपाईंको खाता प्रमाणित भएपछि मिल्छ',
    profile: 'रोजगारदाताको प्रोफाइल',
    ratings: 'तपाईंको रेटिङ',
    yourJobs: 'तपाईंका कामहरू',
    noJobs: 'तपाईंले अहिलेसम्म कुनै काम राख्नुभएको छैन।',
    jobsTotal_one: 'जम्मा काम · {{active}} खुला · {{closed}} बन्द',
    jobsTotal_other: 'जम्मा काम · {{active}} खुला · {{closed}} बन्द',
    viewAllJobs: 'सबै काम हेर्नुहोस्',
    viewVerification: 'खाता प्रमाणित भयो कि भएन हेर्नुहोस्',
  },
}

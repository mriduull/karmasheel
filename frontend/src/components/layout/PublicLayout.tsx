import { Outlet, useLocation } from 'react-router-dom'
import {
  Briefcase,
  ClipboardList,
  FileText,
  Home,
  Lightbulb,
  LogIn,
  Star,
  TrendingUp,
  User,
  UserPlus,
} from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useAuthStore } from '@/state/authStore'
import { NavShell, type NavItem } from './NavShell'

/**
 * Public routes are reachable by anyone. Authenticated Workers should keep
 * the same header they see on Home while browsing jobs from that dashboard.
 *
 * `showAccount={false}` is for the routes that send a signed-in user on to their dashboard.
 * Right after login they are still shown for a moment. A logout button there would be
 * replaced by the one of the next layout, and a click during that would be lost.
 */
export function PublicLayout({ showAccount = true }: { showAccount?: boolean }) {
  const { t } = useTranslation()
  const user = useAuthStore((state) => state.user)
  const location = useLocation()
  // Signed-in navigation needs the full-width dashboard header, even on /.
  const navVariant = !user && location.pathname === '/' ? 'public' : 'app'

  let brandHref = '/'
  let items: NavItem[]

  if (user?.role === 'WORKER') {
    brandHref = '/worker'
    items = [
      { to: '/worker', label: t('nav.worker.dashboard'), icon: Home },
      { to: '/jobs', label: t('nav.browseJobs'), icon: Briefcase },
      { to: '/worker/applications', label: t('nav.worker.applications'), icon: ClipboardList },
      { to: '/worker/recommendations', label: t('nav.worker.recommendations'), icon: TrendingUp },
      { to: '/worker/opportunities', label: t('nav.worker.opportunities'), icon: Lightbulb },
      { to: '/worker/profile', label: t('nav.worker.profile'), icon: User },
      { to: '/worker/cv', label: t('nav.worker.cv'), icon: FileText },
      { to: '/worker/ratings', label: t('nav.worker.ratings'), icon: Star },
    ]
  } else if (user?.role === 'EMPLOYER') {
    brandHref = '/employer'
    items = [
      { to: '/jobs', label: t('nav.browseJobs'), icon: Briefcase },
      { to: '/employer', label: t('nav.dashboard'), icon: Home },
    ]
  } else {
    // A client-side route change removes the filled login form, which some
    // password managers interpret as a successful sign-in.
    items = [
      {
        to: '/jobs',
        label: t('nav.browseJobs'),
        icon: Briefcase,
        reloadDocument: location.pathname === '/login',
      },
      { to: '/login', label: t('nav.login'), icon: LogIn },
      { to: '/register', label: t('nav.register'), icon: UserPlus },
    ]
  }

  return (
    <NavShell items={items} brandHref={brandHref} variant={navVariant} showAccount={showAccount}>
      <Outlet />
    </NavShell>
  )
}

import { Outlet, useLocation } from 'react-router-dom'
import { Briefcase, LogIn, UserPlus } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useAuthStore } from '@/state/authStore'
import { EmployerLayout } from './EmployerLayout'
import { WorkerLayout } from './WorkerLayout'
import { NavShell, type NavItem } from './NavShell'

export function PublicLayout({ showAccount = true }: { showAccount?: boolean }) {
  const { t } = useTranslation()
  const user = useAuthStore((state) => state.user)
  const { pathname } = useLocation()

  // Reuse the same navigation on public pages, including job details.
  // Login and registration redirect immediately, so skip the transient menu there.
  if (showAccount && user?.role === 'WORKER') return <WorkerLayout />
  if (showAccount && user?.role === 'EMPLOYER') return <EmployerLayout />

  const items: NavItem[] = [
    {
      to: '/jobs',
      label: t('nav.browseJobs'),
      icon: Briefcase,
      // Avoid a client-side login form removal that can trigger password managers.
      reloadDocument: pathname === '/login',
    },
    { to: '/login', label: t('nav.login'), icon: LogIn },
    { to: '/register', label: t('nav.register'), icon: UserPlus },
  ]

  return (
    <NavShell items={items} brandHref="/" variant={pathname === '/' ? 'public' : 'app'}>
      <Outlet />
    </NavShell>
  )
}

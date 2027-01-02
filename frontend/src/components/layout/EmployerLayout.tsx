import { Outlet } from 'react-router-dom'
import { Briefcase, ClipboardList, Home, Plus, Star, User } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useEmployerVerificationStatus } from '@/hooks/useEmployerVerificationStatus'
import { NavShell, type NavItem } from './NavShell'

export function EmployerLayout() {
  const { t } = useTranslation()
  const { status } = useEmployerVerificationStatus()

  const items: NavItem[] = [
    { to: '/employer', label: t('nav.employer.dashboard'), icon: Home },
    { to: '/jobs', label: t('nav.browseJobs'), icon: Briefcase },
  ]
  const profileItems: NavItem[] = [
    { to: '/employer/profile', label: t('nav.employer.profile'), icon: User },
    { to: '/employer/jobs', label: t('nav.employer.myJobs'), icon: ClipboardList },
  ]
  // Keep job creation hidden until the employer's verification is confirmed.
  if (status === 'VERIFIED') {
    profileItems.push({ to: '/employer/jobs/new', label: t('nav.employer.postAJob'), icon: Plus })
  }
  profileItems.push({ to: '/employer/ratings', label: t('nav.employer.ratings'), icon: Star })

  return (
    <NavShell items={items} profileItems={profileItems} brandHref="/employer">
      <Outlet />
    </NavShell>
  )
}

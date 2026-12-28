import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { Link, NavLink, useLocation } from 'react-router-dom'
import { ChevronDown, Languages, LogOut, type LucideIcon } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { textLanguage } from '@/i18n/language'
import { useAuthStore } from '@/state/authStore'
import { useWorkerProfile } from '@/hooks/useWorkerProfile'
import { logoutRequest } from '@/api/endpoints/auth'
import type { CurrentUser } from '@/types/user'
import { LanguageSwitch } from './LanguageSwitch'

export interface NavItem {
  to: string
  label: string
  icon: LucideIcon
  reloadDocument?: boolean
}

interface NavShellProps {
  items: NavItem[]
  profileItems?: NavItem[]
  brandHref: string
  children: ReactNode
  variant?: 'app' | 'public'
}

export function NavShell({ items, profileItems, brandHref, children, variant = 'app' }: NavShellProps) {
  const { t } = useTranslation()
  const user = useAuthStore((state) => state.user)
  const isPublic = variant === 'public'

  return (
    <div className="flex min-h-screen flex-col bg-bg">
      <header className={`border-b border-text-secondary/10 ${isPublic ? 'bg-bg' : 'bg-surface'}`}>
        <div
          className={`flex items-center ${isPublic
            ? 'mx-auto min-h-20 max-w-6xl justify-between gap-4 px-4 sm:px-6 lg:px-8'
            : 'min-h-16 w-full max-w-none gap-2 px-3 sm:px-4 xl:px-5'}`}
        >
          <Link
            to={brandHref}
            className={isPublic
              ? 'font-display text-xl font-bold text-brand-primary'
              : 'text-base font-semibold text-brand-primary'}
          >
            {t('brand.name')}
          </Link>
          <nav
            aria-label={t('nav.primary')}
            className={`flex min-w-0 items-center gap-1 ${isPublic ? 'ml-auto' : 'flex-1 justify-center'}`}
          >
            <div className="hidden flex-wrap items-center justify-center gap-1 md:flex">
              {items.map((item) => <NavLinkItem key={item.to} item={item} pill={isPublic} />)}
            </div>
          </nav>
          {user && profileItems ? (
            <ProfileMenu user={user} items={profileItems} />
          ) : (
            <LanguageSwitch />
          )}
        </div>
      </header>

      <main className="flex-1 pb-20 md:pb-0">{children}</main>
      <nav
        aria-label={t('nav.bottomNavigation')}
        className="fixed inset-x-0 bottom-0 z-10 flex border-t border-text-secondary/10 bg-surface md:hidden"
      >
        {items.map(({ to, label, icon: Icon, reloadDocument }) => (
          <NavLink
            key={to}
            to={to}
            end={to === brandHref}
            reloadDocument={reloadDocument}
            className={({ isActive }) =>
              `flex min-h-touch flex-1 flex-col items-center justify-center gap-0.5 py-2 text-center text-xs font-semibold max-[374px]:[&:lang(en)]:text-[11px] ${
                isActive ? 'text-brand-primary' : 'text-text-secondary'
              }`
            }
          >
            <Icon size={22} aria-hidden="true" />
            {label}
          </NavLink>
        ))}
      </nav>
    </div>
  )
}

function WorkerAvatar({ fallback }: { fallback: string }) {
  const photo = useWorkerProfile().data?.profile_photo_url
  const [failedUrl, setFailedUrl] = useState<string>()
  if (!photo || photo === failedUrl) return fallback

  return <img src={photo} alt="" className="h-full w-full object-cover" onError={() => setFailedUrl(photo)} />
}

function ProfileMenu({ user, items }: { user: CurrentUser; items: NavItem[] }) {
  const { t } = useTranslation()
  const location = useLocation()
  const [open, setOpen] = useState(false)
  useEffect(() => setOpen(false), [location])
  const root = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const menuId = useId()
  const displayName = user.display_name?.trim() || user.full_name?.trim() || user.username
  const initials = displayName
    .split(/[\s_.-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => Array.from(part)[0])
    .join('')
    .toUpperCase() || displayName[0]

  useEffect(() => {
    if (!open) return
    function dismissOutside(event: PointerEvent | FocusEvent) {
      if (!root.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('pointerdown', dismissOutside)
    document.addEventListener('focusin', dismissOutside)
    return () => {
      document.removeEventListener('pointerdown', dismissOutside)
      document.removeEventListener('focusin', dismissOutside)
    }
  }, [open])

  async function handleLogout() {
    await logoutRequest()
    useAuthStore.getState().logout()
    // A full reload avoids racing the protected route's redirect to /login.
    window.location.assign('/')
  }

  return (
    <div
      ref={root}
      className="relative shrink-0"
      onKeyDown={(event) => {
        if (open && event.key === 'Escape') {
          setOpen(false)
          trigger.current?.focus()
        }
      }}
    >
      <button
        ref={trigger}
        type="button"
        aria-label={t('nav.profileMenu')}
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => setOpen(!open)}
        className="flex min-h-touch items-center gap-1 rounded-full p-1 text-text-secondary hover:bg-surface-muted aria-expanded:bg-surface-muted"
      >
        <span lang={textLanguage(initials)} className="flex h-10 w-10 items-center justify-center overflow-hidden rounded-full bg-brand-primary text-sm font-bold text-white">
          {user.role === 'WORKER' ? <WorkerAvatar fallback={initials} /> : initials}
        </span>
        <ChevronDown size={16} aria-hidden="true" className={open ? 'rotate-180' : ''} />
      </button>
      {open && (
        <div
          id={menuId}
          className="absolute right-0 z-40 mt-2 max-h-[calc(100dvh-5rem)] w-72 max-w-[calc(100vw-1.5rem)] overflow-y-auto rounded-md border border-text-secondary/10 bg-surface p-2 shadow-float"
        >
          <div className="mb-1 border-b border-text-secondary/10 px-3 py-2">
            <p lang={textLanguage(displayName)} className="break-words font-semibold text-text-primary">{displayName}</p>
            <p className="text-sm text-text-secondary">{t(`common.role.${user.role}`)}</p>
          </div>
          <nav aria-label={t('nav.profileMenu')} className="flex flex-col">
            {items.map((item) => (
              <NavLinkItem key={item.to} item={item} onClick={() => setOpen(false)} />
            ))}
          </nav>
          <div className="mt-1 flex items-center justify-between border-t border-text-secondary/10 pl-3">
            <span className="flex items-center gap-2 text-sm font-semibold text-text-primary">
              <Languages size={19} aria-hidden="true" />
              {t('language.label')}
            </span>
            <LanguageSwitch />
          </div>
          <button
            type="button"
            onClick={handleLogout}
            className="flex min-h-touch w-full items-center gap-2 rounded-sm px-3 text-sm font-semibold text-danger-text hover:bg-danger-bg"
          >
            <LogOut size={19} aria-hidden="true" />
            {t('nav.logout')}
          </button>
        </div>
      )}
    </div>
  )
}

function NavLinkItem({ item, onClick, pill = false }: {
  item: NavItem
  onClick?: () => void
  pill?: boolean
}) {
  const Icon = item.icon
  return (
    <NavLink
      to={item.to}
      end={item.to !== '/jobs'}
      reloadDocument={item.reloadDocument}
      onClick={onClick}
      className={({ isActive }) =>
        `inline-flex min-h-touch items-center gap-2 font-semibold ${
          pill ? 'rounded-full px-4 text-base' : 'rounded-sm px-3 text-sm'
        } ${isActive ? 'bg-surface-muted text-brand-primary' : 'text-text-primary hover:bg-surface-muted'}`
      }
    >
      <Icon size={19} aria-hidden="true" />
      {item.label}
    </NavLink>
  )
}

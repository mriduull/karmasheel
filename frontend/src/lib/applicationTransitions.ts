import type { TFunction } from 'i18next'
import type { ApplicationStatus } from '@/types/application'

/** Mirrors `applications/services.py:WORKER_ALLOWED_TRANSITIONS` exactly
 * — a Worker may only ever request `WITHDRAWN`, and only from these three
 * statuses. Kept as a direct, testable copy of the backend's own table
 * rather than an independently-invented one. */
export const WORKER_WITHDRAWABLE_STATUSES: ApplicationStatus[] = [
  'APPLIED',
  'SHORTLISTED',
  'CONTACTED',
]

export function canWorkerWithdraw(status: ApplicationStatus): boolean {
  return WORKER_WITHDRAWABLE_STATUSES.includes(status)
}

/** The four statuses a Worker can never act on further — rendered as
 * read-only history rows. */
export const TERMINAL_STATUSES: ApplicationStatus[] = [
  'REJECTED',
  'WITHDRAWN',
  'COMPLETED',
  'CANCELLED',
]

export function isTerminalStatus(status: ApplicationStatus): boolean {
  return TERMINAL_STATUSES.includes(status)
}

type Tone = 'success' | 'warning' | 'danger' | 'neutral'

/** Semantic tone — color is never the only signal (paired with text in
 * ApplicationStatusChip). */
export const APPLICATION_STATUS_TONE: Record<ApplicationStatus, Tone> = {
  APPLIED: 'neutral',
  SHORTLISTED: 'warning',
  CONTACTED: 'warning',
  HIRED: 'success',
  COMPLETED: 'success',
  REJECTED: 'danger',
  WITHDRAWN: 'neutral',
  CANCELLED: 'neutral',
}

/**
 * `WITHDRAWN` and `CANCELLED` are each initiated by exactly one side
 * (`applications/services.py`: only a Worker can reach `WITHDRAWN`, only
 * an Employer can reach `CANCELLED`), so their wording depends on who is
 * looking. Every other status is actor-neutral ("Not selected", "Hired",
 * etc.).
 */
export function applicationStatusLabel(
  t: TFunction,
  status: ApplicationStatus,
  viewerRole: 'WORKER' | 'EMPLOYER' = 'WORKER',
): string {
  if (status === 'WITHDRAWN') return t(`applications.withdrawn.${viewerRole}`)
  if (status === 'CANCELLED') return t(`applications.cancelled.${viewerRole}`)
  return t(`applications.status.${status}`)
}

/** Statuses an Employer can request. Their buttons are worded as actions
 * (`applications.action`): "Shortlist", not "Shortlisted". */
export type EmployerTransitionTarget = Exclude<ApplicationStatus, 'APPLIED' | 'WITHDRAWN'>

/** Mirrors `applications/services.py:EMPLOYER_ALLOWED_TRANSITIONS`
 * exactly — a direct, testable copy of the backend's own table, not an
 * independently-invented one. Every status not listed (REJECTED,
 * WITHDRAWN, COMPLETED, CANCELLED) has no legal Employer transition —
 * terminal for both sides. */
export const EMPLOYER_ALLOWED_TRANSITIONS: Record<ApplicationStatus, EmployerTransitionTarget[]> = {
  APPLIED: ['SHORTLISTED', 'CONTACTED', 'REJECTED'],
  SHORTLISTED: ['CONTACTED', 'HIRED', 'REJECTED'],
  CONTACTED: ['HIRED', 'REJECTED'],
  HIRED: ['COMPLETED', 'CANCELLED'],
  REJECTED: [],
  WITHDRAWN: [],
  COMPLETED: [],
  CANCELLED: [],
}

export function employerAllowedTransitions(status: ApplicationStatus): EmployerTransitionTarget[] {
  return EMPLOYER_ALLOWED_TRANSITIONS[status]
}

/** Consequential/hard-to-reverse targets that require an explicit
 * confirmation before submitting; every other legal target is
 * forward-progress and may submit directly. */
export function transitionRequiresConfirmation(
  target: EmployerTransitionTarget,
): target is 'REJECTED' | 'CANCELLED' {
  return target === 'REJECTED' || target === 'CANCELLED'
}

export type Role = 'WORKER' | 'EMPLOYER'

/**
 * Shape returned by GET /api/auth/me/ (accounts/serializers.py:CurrentUserSerializer).
 * This is the only source of truth for `role` — never decoded from the JWT.
 */
export interface CurrentUser {
  id: number
  username: string
  full_name?: string
  display_name?: string
  email: string
  phone_number: string
  role: Role
  is_contact_verified: boolean
}

/** POST /api/auth/login/ returns the SimpleJWT token pair. */
export interface TokenPair {
  access: string
  refresh: string
}

export interface LoginPayload {
  /** The phone number, email, or legacy username is sent as the username field. */
  username: string
  password: string
}

/** accounts/serializers.py:RegisterSerializer request fields — `email` is
 * optional (the model field has `blank=True`, so DRF marks it not-required). */
export interface RegisterPayload {
  full_name: string
  email?: string
  phone_number: string
  password: string
  role: Role
}

/** accounts/serializers.py:RegisterSerializer response — password is
 * write-only and never present in the response body. Not the same shape
 * as CurrentUser (no `is_contact_verified`) — registration never logs the
 * user in, so this response is only used to confirm success, not to
 * populate auth state. */
export interface RegisteredAccount {
  id: number
  username: string
  full_name: string
  email: string
  phone_number: string
  role: Role
}

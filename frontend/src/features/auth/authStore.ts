import { create } from 'zustand'
import { WORKSPACE_STORAGE_KEY } from '@/features/workspace/browserNavigation'
import { getAuthToken, onUnauthorized, setAuthToken } from '@/services/api'
import { authApi, type AuthUser, type TokenResponse } from '@/services/auth'

export type AuthStatus = 'checking' | 'anonymous' | 'authenticated' | 'unavailable'

interface AuthState {
  status: AuthStatus
  user: AuthUser | null
  /** The API has not answered the session check yet; it is usually still starting. */
  waitingForServer: boolean
  bootstrap: () => Promise<void>
  acceptSession: (session: TokenResponse) => void
  signOut: () => void
}

/** Pause between session checks while the API is unreachable (the last value repeats). */
export const SERVER_RETRY_DELAYS_MS = [500, 1000, 2000, 3000, 5000] as const

export function serverRetryDelay(attempt: number): number {
  return SERVER_RETRY_DELAYS_MS[Math.min(attempt, SERVER_RETRY_DELAYS_MS.length - 1)] ?? 5000
}
/**
 * How long the app keeps waiting before it reports the server as unreachable. A cold
 * start of the API can take about a minute while the AI provider SDKs load, and the
 * web app is usually up (and reloads the open tab) long before that.
 */
export const SERVER_START_GRACE_MS = 120_000

function isUnauthorized(error: unknown): boolean {
  return (error as { response?: { status?: number } } | null)?.response?.status === 401
}

function forgetWorkspace() {
  try {
    localStorage.removeItem(WORKSPACE_STORAGE_KEY)
  } catch {
    /* ignore */
  }
}

function pause(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

// Each bootstrap (and any sign-in or sign-out) starts a new run; an older run stops
// at its next step so it can never overwrite a newer session state.
let sessionRun = 0

export const useAuthStore = create<AuthState>()((set, get) => ({
  status: getAuthToken() ? 'checking' : 'anonymous',
  user: null,
  waitingForServer: false,

  async bootstrap() {
    const run = ++sessionRun
    if (!getAuthToken()) {
      set({ status: 'anonymous', user: null, waitingForServer: false })
      return
    }
    // A manual retry from the "unreachable" screen stays on that screen until it succeeds.
    if (get().status !== 'unavailable') set({ status: 'checking' })
    const reportUnavailableAt = Date.now() + SERVER_START_GRACE_MS

    for (let attempt = 0; ; attempt++) {
      try {
        const user = await authApi.me()
        if (run !== sessionRun) return
        set({ status: 'authenticated', user, waitingForServer: false })
        return
      } catch (error) {
        if (run !== sessionRun) return
        if (isUnauthorized(error)) {
          get().signOut()
          return
        }
        // Keep the token and keep trying: the server is usually still starting.
        if (Date.now() >= reportUnavailableAt) set({ status: 'unavailable', waitingForServer: false })
        else set({ waitingForServer: true })
      }
      await pause(serverRetryDelay(attempt))
      if (run !== sessionRun) return
    }
  },

  acceptSession(session) {
    sessionRun++
    setAuthToken(session.access_token)
    set({ status: 'authenticated', user: session.user, waitingForServer: false })
  },

  signOut() {
    sessionRun++
    setAuthToken(null)
    forgetWorkspace()
    set({ status: 'anonymous', user: null, waitingForServer: false })
  },
}))

// An expired/revoked token on any request returns the user to the sign-in screen.
onUnauthorized(() => {
  if (useAuthStore.getState().status === 'authenticated') useAuthStore.getState().signOut()
})

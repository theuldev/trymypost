import { create } from 'zustand'
import { WORKSPACE_STORAGE_KEY } from '@/features/workspace/browserNavigation'
import { getAuthToken, onUnauthorized, setAuthToken } from '@/services/api'
import { authApi, type AuthUser, type TokenResponse } from '@/services/auth'

export type AuthStatus = 'checking' | 'anonymous' | 'authenticated' | 'unavailable'

interface AuthState {
  status: AuthStatus
  user: AuthUser | null
  bootstrap: () => Promise<void>
  acceptSession: (session: TokenResponse) => void
  signOut: () => void
}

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

export const useAuthStore = create<AuthState>()((set, get) => ({
  status: getAuthToken() ? 'checking' : 'anonymous',
  user: null,

  async bootstrap() {
    if (!getAuthToken()) {
      set({ status: 'anonymous', user: null })
      return
    }
    set({ status: 'checking' })
    try {
      const user = await authApi.me()
      set({ status: 'authenticated', user })
    } catch (error) {
      if (isUnauthorized(error)) {
        get().signOut()
        return
      }
      // Keep the token: the server may just be unreachable.
      set({ status: 'unavailable' })
    }
  },

  acceptSession(session) {
    setAuthToken(session.access_token)
    set({ status: 'authenticated', user: session.user })
  },

  signOut() {
    setAuthToken(null)
    forgetWorkspace()
    set({ status: 'anonymous', user: null })
  },
}))

// An expired/revoked token on any request returns the user to the sign-in screen.
onUnauthorized(() => {
  if (useAuthStore.getState().status === 'authenticated') useAuthStore.getState().signOut()
})

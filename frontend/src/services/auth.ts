import { api } from './api'

export interface AuthUser {
  id: string
  email: string
  display_name: string | null
}

export interface TokenResponse {
  access_token: string
  token_type: string
  expires_in: number
  user: AuthUser
}

export const authApi = {
  register(email: string, password: string, displayName?: string): Promise<TokenResponse> {
    return api.post('/auth/register', {
      email,
      password,
      display_name: displayName?.trim() || null,
    })
  },
  login(email: string, password: string): Promise<TokenResponse> {
    return api.post('/auth/login', { email, password })
  },
  me(): Promise<AuthUser> {
    return api.get('/auth/me')
  },
}

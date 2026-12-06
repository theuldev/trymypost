// Contract for the YouTube connection endpoints of the organizer sidecar (`/api/v1/integrations/youtube`). It mirrors
// `driveApi` (same OAuth transaction flow and response shapes). The publishing endpoints live in `organizerApi`.
import { api } from '@/services/api'

export interface YoutubeConnectionStatus {
  connected: boolean
  email: string | null
  needs_reconnect: boolean
}

export interface YoutubeOAuthStart {
  transaction_id: string
  authorization_url: string
}

export interface YoutubeOAuthStatus {
  status: 'pending' | 'connected' | 'failed' | 'expired'
  email: string | null
  error: string | null
}

const basePath = '/integrations/youtube'

export const youtubeApi = {
  connection: () => api.get<YoutubeConnectionStatus>(basePath),
  startOAuth: (clientId: string, clientSecret: string) =>
    api.post<YoutubeOAuthStart>(`${basePath}/oauth/start`, {
      client_id: clientId,
      client_secret: clientSecret,
    }),
  oauthStatus: (transactionId: string) =>
    api.get<YoutubeOAuthStatus>(`${basePath}/oauth/${encodeURIComponent(transactionId)}`),
  cancelOAuth: (transactionId: string) =>
    api.post(`${basePath}/oauth/${encodeURIComponent(transactionId)}/cancel`),
  /** The address to register as an authorized redirect URI in the person's Google OAuth client. */
  redirectUri: () => api.get<{ redirect_uri: string }>(`${basePath}/oauth/redirect-uri`),
  /** Removes the connection from this app only; the grant at Google stays until the person revokes it there. */
  disconnect: () => api.delete<void>(basePath),
}

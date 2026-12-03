import { api } from './api'

export interface GmailConnection {
  connected: boolean
  email: string | null
}

export interface GmailOAuthStart {
  transaction_id: string
  authorization_url: string
}

export interface GmailOAuthStatus {
  status: 'pending' | 'connected' | 'failed' | 'expired'
  email: string | null
  error: string | null
}

export interface GmailSendResult {
  status: 'sent' | 'failed' | 'unknown'
  sent_at?: string | null
  sent_from_email?: string | null
  gmail_message_id?: string | null
  error?: string | null
}

export const gmailApi = {
  connection: () => api.get<GmailConnection>('/integrations/gmail'),
  startOAuth: (clientId: string, clientSecret: string) =>
    api.post<GmailOAuthStart>('/integrations/gmail/oauth/start', {
      client_id: clientId,
      client_secret: clientSecret,
    }),
  redirectUri: () => api.get<{ redirect_uri: string }>('/integrations/gmail/oauth/redirect-uri'),
  oauthStatus: (transactionId: string) =>
    api.get<GmailOAuthStatus>(`/integrations/gmail/oauth/${encodeURIComponent(transactionId)}`),
  cancelOAuth: (transactionId: string) =>
    api.post(`/integrations/gmail/oauth/${encodeURIComponent(transactionId)}/cancel`),
  disconnect: () => api.delete('/integrations/gmail'),
  send: (emailId: string, payload: { recipient: string; subject: string; body: string }) =>
    api.post<GmailSendResult>(`/emails/history/${encodeURIComponent(emailId)}/send`, payload),
}

import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { GmailConnectionSettings } from './GmailConnectionSettings'

const gmail = vi.hoisted(() => ({
  connection: vi.fn(),
  redirectUri: vi.fn(),
  startOAuth: vi.fn(),
  oauthStatus: vi.fn(),
  cancelOAuth: vi.fn(),
  disconnect: vi.fn(),
}))

vi.mock('@/services/gmail', () => ({ gmailApi: gmail }))

beforeEach(() => {
  vi.clearAllMocks()
  gmail.connection.mockResolvedValue({ connected: false, email: null })
  gmail.redirectUri.mockResolvedValue({ redirect_uri: 'https://api.example.test/api/v1/integrations/gmail/oauth/callback' })
  gmail.cancelOAuth.mockResolvedValue(undefined)
})

it('shows the redirect URI the user must register in their Google OAuth client', async () => {
  render(<GmailConnectionSettings />)

  expect(await screen.findByTestId('gmail-redirect-uri')).toHaveTextContent(
    'https://api.example.test/api/v1/integrations/gmail/oauth/callback',
  )
})

it('opens the Google consent page in a new tab and reports the connected account', async () => {
  const open = vi.spyOn(window, 'open').mockReturnValue(null)
  gmail.startOAuth.mockResolvedValue({
    transaction_id: 'tx-1',
    authorization_url: 'https://accounts.google.com/o/oauth2/v2/auth?client_id=abc&state=s',
  })
  gmail.oauthStatus.mockResolvedValue({ status: 'connected', email: 'ana@gmail.example', error: null })
  render(<GmailConnectionSettings />)

  fireEvent.change(await screen.findByLabelText('ID do cliente OAuth'), { target: { value: 'client-id.apps.googleusercontent.com' } })
  fireEvent.change(screen.getByLabelText('Segredo do cliente OAuth'), { target: { value: 'client-secret' } })
  fireEvent.click(screen.getByRole('button', { name: 'Conectar conta Google' }))

  await waitFor(() => expect(open).toHaveBeenCalledWith(
    'https://accounts.google.com/o/oauth2/v2/auth?client_id=abc&state=s', '_blank', 'noopener,noreferrer',
  ))
  await waitFor(() => expect(gmail.oauthStatus).toHaveBeenCalledWith('tx-1'))
  open.mockRestore()
})

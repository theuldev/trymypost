import { validateGoogleOAuthUrl } from '@/platform/googleOAuthUrl'
import { driveApi } from '../../drive'
import { useOAuthConnect } from '../publishing/useOAuthConnect'

export interface DriveConnectOptions {
  /** Runs once the account is connected, after the status has been read again. */
  onConnected: () => void | Promise<void>
  /** Delay between polls of the authorization. */
  pollMs?: number
}

/**
 * Connecting Google Drive: the shared OAuth flow with Google's consent page. The server reports the same `oauth_*`
 * codes as for Gmail, so their texts are reused.
 */
export function useDriveConnect({ onConnected, pollMs }: DriveConnectOptions) {
  return useOAuthConnect({
    api: driveApi,
    isAuthorizationUrl: validateGoogleOAuthUrl,
    oauthErrorKey: (code) => `gmail.${code}`,
    fallbackKey: 'organizer.drive.connectFailed',
    onConnected,
    pollMs,
  })
}

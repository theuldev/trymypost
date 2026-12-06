import { validateGoogleOAuthUrl } from '@/platform/googleOAuthUrl'
import { youtubeApi } from '../../youtubeApi'
import { useOAuthConnect } from '../publishing/useOAuthConnect'

export interface YoutubeConnectOptions {
  /** Runs once the account is connected, after the status has been read again. */
  onConnected: () => void | Promise<void>
  /** Delay between polls of the authorization. */
  pollMs?: number
}

/**
 * Connecting YouTube: the shared OAuth flow with Google's consent page. `oauth_scope_missing` (the permission was
 * unticked on the Google screen) and the other `oauth_*` codes have their own wording; anything else gets the
 * generic text, never the raw code.
 */
export function useYoutubeConnect({ onConnected, pollMs }: YoutubeConnectOptions) {
  return useOAuthConnect({
    api: youtubeApi,
    isAuthorizationUrl: validateGoogleOAuthUrl,
    oauthErrorKey: (code) => `organizer.youtube.oauth.${code.slice('oauth_'.length)}`,
    fallbackKey: 'organizer.youtube.connectFailed',
    onConnected,
    pollMs,
  })
}

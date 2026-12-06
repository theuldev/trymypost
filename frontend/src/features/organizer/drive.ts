// Contract for the Google Drive connection and sync endpoints of the organizer sidecar.
// Same conventions as ./types.ts (snake_case JSON, ISO-8601 UTC timestamps ending in "Z").
import { api } from '@/services/api'
import type { DriveFolderRef } from './types'

export type DriveSyncState =
  | 'disconnected' // no Google account connected
  | 'not_configured' // connected, but the four folders are not all mapped yet
  | 'idle'
  | 'syncing'
  | 'error' // transient failure; the loop keeps retrying with backoff
  | 'needs_reconnect' // Google rejected the refresh token (invalid_grant)

export interface DriveConnectionStatus {
  connected: boolean
  email: string | null
  needs_reconnect: boolean
}

export interface DriveOAuthStart {
  transaction_id: string
  authorization_url: string
}

export interface DriveOAuthStatus {
  status: 'pending' | 'connected' | 'failed' | 'expired'
  email: string | null
  error: string | null
}

/**
 * A folder as the picker sees it. `can_move` says whether the connected account may move files in and out of
 * it (add AND remove children). `null` when Google did not say, which the UI treats as "unknown", not "no".
 */
export interface DriveFolderItem extends DriveFolderRef {
  can_move: boolean | null
}

export interface DriveFolderPage {
  /** The folder being listed; null for the root of "My Drive" and for the "Shared with me" list. */
  parent: DriveFolderItem | null
  items: DriveFolderItem[]
  next_page_token: string | null
}

/**
 * Result of resolving a pasted Drive folder link (or bare id). The server only extracts the id from the text,
 * never requests the link, and asks the Drive API for that id with the connected account.
 */
export type DriveFolderResolution = DriveFolderItem

export interface DriveSyncStatus {
  state: DriveSyncState
  last_sync_at: string | null
  last_error: string | null
  /** Move jobs waiting to run or retrying. */
  pending_moves: number
  /** Move jobs that gave up (posts with sync_state "move_failed"). */
  failed_moves: number
  /** Result of the most recent sync run that created posts; the UI notifies when `at` changes. */
  last_import: { count: number; at: string } | null
}

const basePath = '/integrations/drive'

export const driveApi = {
  connection: () => api.get<DriveConnectionStatus>(basePath),
  startOAuth: (clientId: string, clientSecret: string) =>
    api.post<DriveOAuthStart>(`${basePath}/oauth/start`, {
      client_id: clientId,
      client_secret: clientSecret,
    }),
  oauthStatus: (transactionId: string) =>
    api.get<DriveOAuthStatus>(`${basePath}/oauth/${encodeURIComponent(transactionId)}`),
  cancelOAuth: (transactionId: string) =>
    api.post(`${basePath}/oauth/${encodeURIComponent(transactionId)}/cancel`),
  /** The address to register as an authorized redirect URI in the person's Google OAuth client. */
  redirectUri: () => api.get<{ redirect_uri: string }>(`${basePath}/oauth/redirect-uri`),
  disconnect: () => api.delete<void>(basePath),
  folders: (parent = 'root', pageToken?: string) =>
    api.get<DriveFolderPage>(`${basePath}/folders`, {
      parent,
      ...(pageToken ? { page_token: pageToken } : {}),
    }),
  /** Folders other people shared with the connected account ("Shared with me"); `parent` is null. */
  sharedFolders: (pageToken?: string) =>
    api.get<DriveFolderPage>(`${basePath}/folders/shared`, pageToken ? { page_token: pageToken } : undefined),
  /**
   * Turns a pasted folder link or id into a folder the account can open. Errors (`detail`): `invalid_folder_reference`
   * (422, no folder id found or not a drive.google.com link), `folder_not_found` (404, no access or does not
   * exist for the connected account), `not_a_folder` (422), plus `drive_not_connected` / `needs_reconnect` (409).
   */
  resolveFolder: (reference: string) =>
    api.post<DriveFolderResolution>(`${basePath}/folders/resolve`, { reference }),

  syncStatus: () => api.get<DriveSyncStatus>('/organizer/sync/status'),
  syncNow: () => api.post<DriveSyncStatus>('/organizer/sync'),
  retryMove: (postId: string) =>
    api.post<unknown>(`/organizer/posts/${encodeURIComponent(postId)}/drive/retry`),
}

/**
 * Full API path of the cached thumbnail, for `useAuthenticatedMedia` (which resolves static media paths and
 * does not add the `/api/v1` prefix the way `api.get` does).
 */
export const postThumbnailPath = (postId: string, version?: string | null) =>
  `/api/v1/organizer/posts/${encodeURIComponent(postId)}/thumbnail${version ? `?v=${encodeURIComponent(version)}` : ''}`

/** Opens the file in Drive's own viewer. Needs the opener allow-list entry for drive.google.com/file/d/*. */
export const driveFileUrl = (driveFileId: string) =>
  `https://drive.google.com/file/d/${encodeURIComponent(driveFileId)}/view`


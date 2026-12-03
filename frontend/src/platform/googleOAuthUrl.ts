export function validateGoogleOAuthUrl(value: string): boolean {
  try {
    const url = new URL(value)
    return url.protocol === 'https:' && url.hostname === 'accounts.google.com' &&
      url.pathname.startsWith('/o/oauth2/')
  } catch {
    return false
  }
}

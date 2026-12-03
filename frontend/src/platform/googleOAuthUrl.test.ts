import { describe, expect, it } from 'vitest'
import { validateGoogleOAuthUrl } from './googleOAuthUrl'

describe('Google OAuth URL validation', () => {
  it('accepts the Google authorization endpoint only', () => {
    expect(validateGoogleOAuthUrl('https://accounts.google.com/o/oauth2/v2/auth?client_id=demo')).toBe(true)
    expect(validateGoogleOAuthUrl('https://accounts.google.evil.test/auth')).toBe(false)
    expect(validateGoogleOAuthUrl('http://accounts.google.com/auth')).toBe(false)
    expect(validateGoogleOAuthUrl('file:///C:/private')).toBe(false)
  })
})

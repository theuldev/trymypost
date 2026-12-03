import { describe, expect, it } from 'vitest'
import { getProviderReadiness } from './providerReadiness'

describe('getProviderReadiness', () => {
  it('requires saved credentials and a model', () => {
    expect(getProviderReadiness({ provider: 'GOOGLE', model_name: 'gemini-2.5-flash', api_key_configured: false })).toBe('key')
    expect(getProviderReadiness({ provider: 'OPENROUTER', model_name: '', api_key_configured: true })).toBe('model')
    expect(getProviderReadiness({ provider: 'GOOGLE', model_name: 'gemini-2.5-flash', api_key_configured: true })).toBeNull()
  })
})

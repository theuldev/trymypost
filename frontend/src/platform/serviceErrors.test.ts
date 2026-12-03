import { describe, expect, it } from 'vitest'
import { getDocumentImportErrorMessage, getServiceErrorMessage } from './serviceErrors'

const translate = (key: string) => key

describe('getServiceErrorMessage', () => {
  it('maps provider error codes to localized retry guidance', () => {
    expect(getServiceErrorMessage('provider_missing_credentials', translate)).toBe('serviceError.missingCredentials')
    expect(getServiceErrorMessage('provider_rate_limited', translate)).toBe('serviceError.rateLimited')
    expect(getServiceErrorMessage('too_many_active_tasks', translate)).toBe('serviceError.tooManyTasks')
    expect(getServiceErrorMessage('provider_unavailable', translate)).toBe('serviceError.providerUnavailable')
    expect(getServiceErrorMessage('provider_rejected', translate)).toBe('serviceError.providerRejected')
    expect(getServiceErrorMessage('local_storage_unavailable', translate)).toBe('serviceError.localStorageUnavailable')
  })

  it('maps local sidecar failures separately from provider connectivity', () => {
    expect(getServiceErrorMessage(undefined, translate, true)).toBe('serviceError.sidecarUnavailable')
    expect(getServiceErrorMessage('operation_failed', translate)).toBe('serviceError.operationFailed')
  })

  it('never displays arbitrary server or exception detail', () => {
    expect(getServiceErrorMessage('token=private-secret', translate)).toBe('serviceError.operationFailed')
  })
})

describe('getDocumentImportErrorMessage', () => {
  it('directs a failed import to the dedicated embedding key', () => {
    expect(getDocumentImportErrorMessage('provider_missing_credentials', translate))
      .toBe('storage.toast.embeddingKeyMissing')
  })

  it('keeps unknown native failures generic', () => {
    expect(getDocumentImportErrorMessage('arbitrary provider response', translate))
      .toBe('serviceError.operationFailed')
  })
})

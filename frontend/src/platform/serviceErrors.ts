type Translate = (key: string) => string

const errorKeys: Record<string, string> = {
  provider_missing_credentials: 'serviceError.missingCredentials',
  provider_rate_limited: 'serviceError.rateLimited',
  too_many_active_tasks: 'serviceError.tooManyTasks',
  provider_unavailable: 'serviceError.providerUnavailable',
  provider_rejected: 'serviceError.providerRejected',
  local_storage_unavailable: 'serviceError.localStorageUnavailable',
  operation_failed: 'serviceError.operationFailed',
}

export function getServiceErrorMessage(
  code: string | undefined,
  translate: Translate,
  sidecarUnavailable = false,
): string {
  if (sidecarUnavailable && !code) return translate('serviceError.sidecarUnavailable')
  return translate(errorKeys[code ?? ''] ?? 'serviceError.operationFailed')
}

export function getDocumentImportErrorMessage(
  code: string | undefined,
  translate: Translate,
  sidecarUnavailable = false,
): string {
  if (code === 'provider_missing_credentials') return translate('storage.toast.embeddingKeyMissing')
  if (code === 'backend_not_ready') return translate('serviceError.sidecarUnavailable')
  return getServiceErrorMessage(code, translate, sidecarUnavailable)
}

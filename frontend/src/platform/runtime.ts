export interface RuntimeApiOptions {
  isDevelopment: boolean;
  configuredApiUrl: string | undefined;
}

export function resolveApiBaseUrl({
  configuredApiUrl,
}: RuntimeApiOptions): string {
  const configured = configuredApiUrl?.trim();
  if (configured) return configured.replace(/\/+$/, "");
  return "/api/v1";
}

type ToastReporter = (message: string) => void;
type LanguageProvider = () => string;
type Clock = () => number;

function getHttpStatus(error: unknown): number | undefined {
  if (typeof error !== "object" || error === null || !("response" in error)) {
    return undefined;
  }
  const response = error.response;
  if (typeof response !== "object" || response === null || !("status" in response)) {
    return undefined;
  }
  return typeof response.status === "number" ? response.status : undefined;
}

export function createQueryErrorReporter(
  report: ToastReporter,
  getLanguage: LanguageProvider,
  now: Clock = Date.now,
  cooldownMs = 5_000,
): (error: unknown) => void {
  let lastReportedAt = Number.NEGATIVE_INFINITY;

  return (error) => {
    const timestamp = now();
    if (timestamp - lastReportedAt < cooldownMs) return;
    lastReportedAt = timestamp;

    const language = getLanguage();
    const status = getHttpStatus(error);
    const message = language.startsWith("pt")
      ? status
        ? `O serviço TryMyPost respondeu com erro (HTTP ${status}).`
        : "Não foi possível conectar ao serviço TryMyPost."
      : status
        ? `TryMyPost service returned an error (HTTP ${status}).`
        : "Could not connect to the TryMyPost service.";
    report(message);
  };
}

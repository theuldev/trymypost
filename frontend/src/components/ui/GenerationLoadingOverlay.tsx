import { Loader2, X } from "@/components/ui/icons";
import { Button } from "./Button";

export interface GenerationLoadingOverlayProps {
  isVisible?: boolean;
  title?: string;
  subtitle?: string;
  currentStep?: string;
  progress?: number;
  message?: string;
  fullScreen?: boolean;
  /** Quando informado, exibe um botão para cancelar a operação em andamento. */
  onCancel?: () => void;
  /** Desabilita o botão após o primeiro clique (evita cancel duplicado). */
  isCancelling?: boolean;
  cancelLabel?: string;
  cancellingLabel?: string;
}

export function GenerationLoadingOverlay({
  isVisible = true,
  title,
  subtitle,
  currentStep = "Processando...",
  progress = 0,
  message,
  fullScreen = false,
  onCancel,
  isCancelling = false,
  cancelLabel = "Cancelar",
  cancellingLabel = "Cancelando...",
}: GenerationLoadingOverlayProps) {
  if (!isVisible) return null;

  const displayTitle = title || currentStep;
  const displaySubtitle =
    subtitle || message || "A IA está gerando o conteúdo. Isso pode levar alguns segundos...";

  const cancelButton = onCancel ? (
    <Button
      variant="secondary"
      size="sm"
      onClick={onCancel}
      disabled={isCancelling}
      leftIcon={<X className="h-3.5 w-3.5" />}
    >
      {isCancelling ? cancellingLabel : cancelLabel}
    </Button>
  ) : null;

  if (fullScreen) {
    return (
      <div role="status" aria-live="polite" className="flex min-h-[70vh] items-center justify-center py-16">
        <div className="mx-auto w-full max-w-md space-y-5 text-center">
          <div className="inline-flex items-center gap-2 text-sm font-semibold text-surface-900 dark:text-ink-primary">
            <Loader2 className="h-4 w-4 animate-spin text-primary-600 motion-reduce:animate-none dark:text-primary-400" aria-hidden="true" />
            <span>{displayTitle}</span>
          </div>

          {progress > 0 && (
            <div role="progressbar" aria-label={displayTitle} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.min(100, Math.max(0, progress))} className="h-1.5 w-full overflow-hidden rounded-full bg-surface-200 dark:bg-surface-800">
              <div
                className="h-full rounded-full bg-primary-600 transition-[width] duration-300 motion-reduce:transition-none"
                style={{ width: `${Math.min(100, Math.max(0, progress))}%` }}
              />
            </div>
          )}

          <p className="text-xs text-surface-500 dark:text-ink-secondary">
            {displaySubtitle}
          </p>

          {cancelButton}
        </div>
      </div>
    );
  }

  return (
    <div role="status" aria-live="polite" className="mt-8 border-t border-surface-200 pt-6 dark:border-border-subtle">
      <div className="mx-auto max-w-sm space-y-3 text-center">
        <div className="inline-flex items-center gap-2 text-xs font-semibold text-surface-900 dark:text-ink-primary">
          <Loader2 className="h-3.5 w-3.5 animate-spin text-primary-600 motion-reduce:animate-none dark:text-primary-400" aria-hidden="true" />
          <span>{displayTitle}</span>
        </div>

        {progress > 0 && (
          <div role="progressbar" aria-label={displayTitle} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.min(100, Math.max(0, progress))} className="w-full h-1 bg-surface-200 dark:bg-surface-800 rounded-full overflow-hidden">
            <div
              className="h-full bg-primary-600 transition-[width] duration-300 motion-reduce:transition-none rounded-full"
              style={{ width: `${Math.min(100, Math.max(0, progress))}%` }}
            />
          </div>
        )}

        <p className="text-[11px] text-surface-500 dark:text-ink-secondary">
          {displaySubtitle}
        </p>

        {cancelButton}
      </div>
    </div>
  );
}

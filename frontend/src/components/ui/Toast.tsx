import { AlertTriangle, CheckCircle, Info, X } from "@/components/ui/icons";
import { cn } from "@/utils/cn";

export interface ToastItem {
  id: string;
  type: "success" | "error" | "warning" | "info";
  message: string;
  duration?: number;
  /** Optional button after the message (for example "Undo"). The toast closes once it has run. */
  action?: { label: string; onClick: () => void };
}

export type ToastProps = ToastItem;

export interface ToastContainerProps {
  toasts: ToastItem[];
  onRemove: (id: string) => void;
}

export function ToastContainer({ toasts, onRemove }: ToastContainerProps) {
  if (toasts.length === 0) return null;

  return (
    <div
      aria-live="polite"
      aria-relevant="additions"
      className="pointer-events-none fixed bottom-5 right-0 z-50 flex w-full max-w-sm flex-col gap-2 px-4 sm:right-5 sm:px-0"
    >
      {toasts.map((toast) => (
        <div
          key={toast.id}
          className={cn(
            "toast-enter pointer-events-auto flex min-w-0 items-center justify-between gap-3 rounded-xl border border-surface-200 bg-white px-3.5 py-3 text-sm text-surface-800 dark:border-border-subtle dark:bg-elevated dark:text-ink-primary",
          )}
        >
          <div className="flex items-center gap-2.5 min-w-0">
            {toast.type === "success" && (
              <CheckCircle className="h-4 w-4 shrink-0 text-emerald-500" />
            )}
            {toast.type === "error" && (
              <AlertTriangle className="h-4 w-4 shrink-0 text-red-500" />
            )}
            {toast.type === "warning" && (
              <AlertTriangle className="h-4 w-4 shrink-0 text-amber-500" />
            )}
            {toast.type === "info" && (
              <Info className="h-4 w-4 shrink-0 text-blue-500" />
            )}

          <p className="min-w-0 break-words font-medium leading-5 text-xs">
              {toast.message}
            </p>
          </div>

          {toast.action && (
            <button
              type="button"
              onClick={() => {
                toast.action?.onClick();
                onRemove(toast.id);
              }}
              className="shrink-0 rounded-full px-2.5 py-1 text-xs font-medium text-primary-600 transition-colors hover:bg-primary-500/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600 dark:text-primary-400"
            >
              {toast.action.label}
            </button>
          )}

          <button
            type="button"
            onClick={() => onRemove(toast.id)}
            className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-surface-500 transition-colors hover:bg-surface-100 hover:text-surface-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600 dark:text-ink-secondary dark:hover:bg-surface-hover dark:hover:text-ink-primary"
            aria-label="Fechar notificação"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      ))}
    </div>
  );
}

export const Toast = ToastContainer;

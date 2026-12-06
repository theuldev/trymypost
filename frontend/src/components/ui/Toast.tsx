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
      className="pointer-events-none fixed bottom-4 right-0 z-[800] flex w-full max-w-sm flex-col gap-2 px-4 sm:right-4 sm:px-0"
    >
      {toasts.map((toast) => (
        <div
          key={toast.id}
          className={cn(
            "toast-enter lin-popover pointer-events-auto flex min-w-0 items-center justify-between gap-3 py-2.5 pl-3.5 pr-2 text-ink-primary",
          )}
        >
          <div className="flex items-center gap-2.5 min-w-0">
            {toast.type === "success" && (
              <CheckCircle className="h-4 w-4 shrink-0 text-[rgb(var(--status-green))]" />
            )}
            {toast.type === "error" && (
              <AlertTriangle className="h-4 w-4 shrink-0 text-[rgb(var(--status-red))]" />
            )}
            {toast.type === "warning" && (
              <AlertTriangle className="h-4 w-4 shrink-0 text-[rgb(var(--status-yellow))]" />
            )}
            {toast.type === "info" && (
              <Info className="h-4 w-4 shrink-0 text-[rgb(var(--status-blue))]" />
            )}

          <p className="min-w-0 break-words text-[13px] font-medium leading-5">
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
              className="lin-btn-secondary shrink-0 rounded-full px-2.5 py-1 text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600"
            >
              {toast.action.label}
            </button>
          )}

          <button
            type="button"
            onClick={() => onRemove(toast.id)}
            className="lin-btn-ghost flex h-6 w-6 shrink-0 items-center justify-center rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600"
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

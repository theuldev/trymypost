export function ErrorMessage({ message }: { message?: string }) {
  return message ? <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-700 dark:border-red-800 dark:bg-red-950/30 dark:text-red-300">{message}</p> : null
}

export const sectionTitle = 'text-sm font-semibold text-surface-900 dark:text-ink-primary'
export const mutedText = 'text-xs leading-5 text-surface-500 dark:text-ink-secondary'

import { AlertTriangle, Mail } from "@/components/ui/icons"
import { Button } from "@/components/ui/Button"
import { Textarea } from "@/components/ui"
import { useTranslation } from "@/i18n"

const MAX_DESCRIPTION_LENGTH = 10000
const MIN_DESCRIPTION_LENGTH = 50

interface EmailGenerationFormProps {
  description: string
  onChange: (value: string) => void
  onSubmit: (e: React.FormEvent<HTMLFormElement>) => void
  isSubmitting: boolean
  isGenerating: boolean
  error?: string
  resumeMissing?: boolean
}

export function EmailGenerationForm({
  description,
  onChange,
  onSubmit,
  isSubmitting,
  isGenerating,
  error,
  resumeMissing,
}: EmailGenerationFormProps) {
  const { t } = useTranslation()

  const isValid = description.trim().length >= MIN_DESCRIPTION_LENGTH

  return (
    <form onSubmit={onSubmit} className="space-y-8">
      <section className="space-y-4">
        <div>
          <h2 className="text-sm font-semibold text-surface-900 dark:text-ink-primary">
            {t("emailGeneration.jobDescriptionLabel")}
          </h2>
          <p className="mt-1 text-xs text-surface-500 dark:text-ink-secondary">
            {t("emailGeneration.jobDescriptionHint")}
          </p>
        </div>

        <Textarea
          id="job-description"
          value={description}
          onChange={onChange}
          placeholder={t("emailGeneration.jobDescriptionPlaceholder")}
          rows={10}
          maxLength={MAX_DESCRIPTION_LENGTH}
          disabled={isGenerating}
        />

        {!isValid && description.length > 0 && (
          <p className="text-[11px] text-amber-600 dark:text-amber-400">
            {t("emailGeneration.minLengthError")}
          </p>
        )}
      </section>

      {error && (
        <div className="rounded-md border border-red-300 bg-red-100 p-3 dark:border-red-700 dark:bg-red-900">
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-600 dark:text-red-400" />
            <div className="text-xs text-red-900 dark:text-red-300">{error}</div>
          </div>
        </div>
      )}

      <div className="flex justify-end border-t border-surface-200 pt-4 dark:border-border-subtle">
        <Button
          type="submit"
          loading={isSubmitting || isGenerating}
          disabled={!isValid || resumeMissing}
          title={resumeMissing ? t("emailGeneration.resumeRequired") : undefined}
          leftIcon={<Mail className="h-4 w-4" />}
          className="w-full sm:w-auto"
        >
          {isGenerating || isSubmitting
            ? t("emailGeneration.generating")
            : t("emailGeneration.generateButton")}
        </Button>
      </div>
    </form>
  )
}

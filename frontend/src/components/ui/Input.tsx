import {
  forwardRef,
  useId,
  type InputHTMLAttributes,
  type TextareaHTMLAttributes,
  type LabelHTMLAttributes,
} from 'react'
import { Upload } from "@/components/ui/icons"
import { cn } from '@/utils/cn'
import { useWorkspaceId } from '@/features/workspace/WorkspaceContext'


export interface InputProps
  extends Omit<InputHTMLAttributes<HTMLInputElement>, 'onChange'> {
  label?: string
  error?: string
  hint?: string
  onChange?: (value: string) => void
}

export const Input = forwardRef<HTMLInputElement, InputProps>(
  (
    {
      label,
      error,
      hint,
      onChange,
      className,
      id,
      value,
      type = 'text',
      ...rest
    },
    ref
  ) => {
    const generatedId = useId()
    const inputId = useWorkspaceId(id || rest.name || generatedId)

    return (
      <div className={cn('w-full', className)}>
        {/* Label */}
        {label && (
          <label
            htmlFor={inputId}
            className="mb-1.5 block text-xs font-medium text-ink-label"
          >
            {label}
          </label>
        )}

        {/* Input */}
        <input
          ref={ref}
          id={inputId}
          type={type}
          value={value}
          className={cn(
            'lin-field w-full min-h-8 px-2.5 py-1',
            'rounded-lg',
            'text-[13px]',
            'placeholder:text-ink-disabled'
          )}
          aria-invalid={error ? 'true' : 'false'}
          onChange={(e) => onChange?.(e.target.value)}
          {...rest}
        />

        {/* Hint / Error */}
        {(hint || error) && (
          <div className="mt-1.5">
            {error ? (
              <p
                className="text-xs text-red-600 dark:text-red-400"
                role="alert"
              >
                {error}
              </p>
            ) : (
              <p className="text-xs text-ink-secondary">
                {hint}
              </p>
            )}
          </div>
        )}
      </div>
    )
  }
)

Input.displayName = 'Input'

/* -------------------------------------------------------------------------- */
/*                                 TEXTAREA                                   */
/* -------------------------------------------------------------------------- */

export interface TextareaProps
  extends Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, 'onChange'> {
  label?: string
  error?: string
  hint?: string
  maxLength?: number
  onChange?: (value: string) => void
}

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(
  (
    {
      label,
      error,
      hint,
      maxLength,
      onChange,
      className,
      id,
      value,
      ...rest
    },
    ref
  ) => {
    const generatedId = useId()
    const textareaId = useWorkspaceId(id || rest.name || generatedId)
    const length = typeof value === 'string' ? value.length : 0

    return (
      <div className={cn('w-full', className)}>
        {/* Label */}
        {label && (
          <label
            htmlFor={textareaId}
            className="mb-1.5 block text-xs font-medium text-ink-label"
          >
            {label}
          </label>
        )}

        {/* Textarea */}
        <textarea
          ref={ref}
          id={textareaId}
          value={value}
          maxLength={maxLength}
          className={cn(
            'lin-field w-full min-h-[88px] px-2.5 py-2',
            'rounded-lg',
            'text-[13px] leading-relaxed',
            'placeholder:text-ink-disabled',
            'resize-y'
          )}
          aria-invalid={error ? 'true' : 'false'}
          onChange={(e) => onChange?.(e.target.value)}
          {...rest}
        />

        {/* Hint / Counter / Error */}
        {(hint || error || maxLength) && (
          <div className="mt-1.5 flex items-center justify-between gap-2">
            <div className="min-w-0">
              {error ? (
                <p
                  className="text-xs text-red-600 dark:text-red-400"
                  role="alert"
                >
                  {error}
                </p>
              ) : hint ? (
                <p className="text-xs text-ink-secondary">
                  {hint}
                </p>
              ) : null}
            </div>

            {maxLength && (
              <span
                className={cn(
                  'shrink-0 text-[10px]',
                  length > maxLength
                    ? 'text-red-500'
                    : 'text-ink-muted'
                )}
              >
                {length}/{maxLength}
              </span>
            )}
          </div>
        )}
      </div>
    )
  }
)

Textarea.displayName = 'Textarea'

/* -------------------------------------------------------------------------- */
/*                                    LABEL                                   */
/* -------------------------------------------------------------------------- */

export type LabelProps = LabelHTMLAttributes<HTMLLabelElement>

export const Label = forwardRef<HTMLLabelElement, LabelProps>(
  ({ className, children, htmlFor, ...rest }, ref) => {
    const targetId = useWorkspaceId(htmlFor)
    return (
    <label
      ref={ref}
      htmlFor={targetId}
      className={cn(
        'block text-xs font-medium',
        'text-ink-label',
        className
      )}
      {...rest}
    >
      {children}
    </label>
    )
  }
)

Label.displayName = 'Label'

/* -------------------------------------------------------------------------- */
/*                                 FILE INPUT                                 */
/* -------------------------------------------------------------------------- */

export interface FileInputProps {
  label?: string
  error?: string
  hint?: string
  accept?: string
  onChange?: (file: File | null) => void
  multiple?: boolean
  value?: File | null
  className?: string
  id?: string
  name?: string
  disabled?: boolean
  required?: boolean
}

export const FileInput = forwardRef<HTMLInputElement, FileInputProps>(
  (
    {
      label,
      error,
      hint,
      accept,
      onChange,
      className,
      id,
      multiple,
      value,
      disabled,
      ...rest
    },
    ref
  ) => {
    const generatedId = useId()
    const inputId = useWorkspaceId(id || rest.name || generatedId)

    return (
      <div className={cn('w-full', className)}>
        {/* Label */}
        {label && (
          <label
            htmlFor={inputId}
            className="mb-1.5 block text-xs font-medium text-ink-label"
          >
            {label}
          </label>
        )}

        {/* File selector */}
        <div className="relative">
          <input
            ref={ref}
            id={inputId}
            type="file"
            multiple={multiple}
            accept={accept}
            disabled={disabled}
            className="absolute inset-0 z-10 h-full w-full cursor-pointer opacity-0 disabled:cursor-not-allowed"
            onChange={(e) =>
              onChange?.(e.target.files?.[0] ?? null)
            }
            aria-invalid={error ? 'true' : 'false'}
            {...rest}
          />

          <div
            className={cn(
              'lin-field flex min-h-8 items-center gap-2',
              'rounded-md px-2.5 py-1',
              disabled && 'cursor-not-allowed opacity-50',
              error && '!border-red-500'
            )}
          >
            {/* Icon */}
            <Upload
              className="h-3.5 w-3.5 shrink-0 text-ink-secondary"
              aria-hidden="true"
            />

            {/* Filename */}
            <span className="min-w-0 flex-1 truncate text-[13px] text-ink-label">
              {value
                ? value.name
                : multiple
                  ? 'Selecione arquivos...'
                  : 'Selecione um arquivo...'}
            </span>
          </div>
        </div>

        {/* Hint / Error */}
        {(hint || error) && (
          <div className="mt-1.5">
            {error ? (
              <p
                className="text-xs text-red-600 dark:text-red-400"
                role="alert"
              >
                {error}
              </p>
            ) : (
              <p className="text-xs text-ink-secondary">
                {hint}
              </p>
            )}
          </div>
        )}
      </div>
    )
  }
)

FileInput.displayName = 'FileInput'

export default Input

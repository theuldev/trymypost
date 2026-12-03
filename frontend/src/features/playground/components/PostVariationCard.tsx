import { Copy, Eye, FileText, Code2 } from "@/components/ui/icons"
import type { IconComponent } from "@/components/ui/icons"
import { cn } from '@/utils/cn'
import { Card, CardBody } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { useTranslation } from '@/i18n'
import type { PostVariation } from '@/types'

interface PostVariationCardProps {
  post: PostVariation
  index: number
  isSelected: boolean
  onSelect: () => void
  onCopy: () => void
  onPreview: () => void
  onGenerateCodeImage: () => void
  styleIcon?: IconComponent
}

export function PostVariationCard({
  post,
  index,
  isSelected,
  onSelect,
  onCopy,
  onPreview,
  onGenerateCodeImage,
  styleIcon: StyleIcon = FileText,
}: PostVariationCardProps) {
  const { t } = useTranslation()

  return (
    <Card
      variant="bordered"
      className={cn(
        'group cursor-pointer rounded-lg border transition-[border-color,background-color,box-shadow] duration-150',
        isSelected
          ? 'border-primary-500 bg-primary-100 dark:bg-primary-900'
          : 'border-surface-200 hover:border-surface-300 dark:border-border-subtle',
      )}
      onClick={onSelect}
    >
      <CardBody className="p-4">
        <div className="mb-3 flex items-start justify-between gap-3">
          <div className="flex items-center gap-2">
            <span className="rounded-full bg-primary-100 px-2 py-1 text-xs font-medium text-primary-700 dark:bg-primary-900 dark:text-primary-100">
              {t('pg.variation', { n: post.variation || index + 1 })}
            </span>

            <StyleIcon className="h-4 w-4 text-primary-500 dark:text-primary-400" />
          </div>

          <div
            className="flex items-center gap-1 opacity-0 transition-opacity group-hover:opacity-100"
            role="group"
            aria-label={t('pg.postActions')}
          >
            <Button
              variant="ghost"
              size="sm"
              onClick={(event) => {
                event.stopPropagation()
                onCopy()
              }}
              leftIcon={<Copy className="h-3.5 w-3.5" />}
            >
              {t('pg.copy')}
            </Button>

            <Button
              variant="ghost"
              size="sm"
              onClick={(event) => {
                event.stopPropagation()
                onPreview()
              }}
              leftIcon={<Eye className="h-3.5 w-3.5" />}
            >
              {t('pg.preview')}
            </Button>

            <Button
              variant="ghost"
              size="sm"
              onClick={(event) => {
                event.stopPropagation()
                onGenerateCodeImage()
              }}
              leftIcon={<Code2 className="h-3.5 w-3.5" />}
            >
              {t('pg.codeImage')}
            </Button>
          </div>
        </div>

        <p className="line-clamp-4 whitespace-pre-wrap break-words text-xs leading-relaxed text-surface-700 dark:text-ink-secondary">
          {post.content}
        </p>
      </CardBody>
    </Card>
  )
}

import type { ReactNode } from 'react'
import { cn } from '@/utils/cn'

export type PageContentWidth = 'narrow' | 'wide' | 'full'

export interface PageContentProps {
  width?: PageContentWidth
  children: ReactNode
  className?: string
}

const widthClasses: Record<PageContentWidth, string> = {
  narrow: 'max-w-3xl',
  wide: 'max-w-6xl',
  full: 'max-w-none',
}

export function PageContent({
  width = 'wide',
  children,
  className,
}: PageContentProps) {
  return (
    <div className={cn('mx-auto w-full min-w-0 px-4 py-6 sm:px-6 lg:px-8', widthClasses[width], className)}>
      {children}
    </div>
  )
}

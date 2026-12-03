import { cloneElement, useCallback, useEffect, useId, useRef, useState, type ReactElement } from 'react'
import { createPortal } from 'react-dom'
import { useWorkspaceActive } from '@/features/workspace/WorkspaceContext'

interface TooltipProps {
  content: string
  children: ReactElement
  disabled?: boolean
  delay?: number
}

export function Tooltip({ content, children, disabled = false, delay = 450 }: TooltipProps) {
  const active = useWorkspaceActive()
  const id = `tooltip-${useId().replaceAll(':', '')}`
  const wrapperRef = useRef<HTMLSpanElement>(null)
  const timerRef = useRef<number | null>(null)
  const [isOpen, setIsOpen] = useState(false)
  const [position, setPosition] = useState({ top: 0, left: 0 })

  const updatePosition = useCallback(() => {
    const rect = wrapperRef.current?.getBoundingClientRect()
    if (!rect) return
    setPosition({
      top: rect.top + rect.height / 2,
      left: Math.min(rect.right + 8, window.innerWidth - 12),
    })
  }, [])

  const show = useCallback(() => {
    if (timerRef.current !== null) window.clearTimeout(timerRef.current)
    updatePosition()
    setIsOpen(true)
  }, [updatePosition])

  const scheduleShow = useCallback(() => {
    if (timerRef.current !== null) window.clearTimeout(timerRef.current)
    timerRef.current = window.setTimeout(show, delay)
  }, [delay, show])

  const hide = useCallback(() => {
    if (timerRef.current !== null) window.clearTimeout(timerRef.current)
    timerRef.current = null
    setIsOpen(false)
  }, [])

  useEffect(() => () => {
    if (timerRef.current !== null) window.clearTimeout(timerRef.current)
  }, [])

  useEffect(() => {
    if (!isOpen) return
    const reposition = () => updatePosition()
    window.addEventListener('resize', reposition)
    window.addEventListener('scroll', reposition, true)
    return () => {
      window.removeEventListener('resize', reposition)
      window.removeEventListener('scroll', reposition, true)
    }
  }, [isOpen, updatePosition])

  if (disabled || !content) return children

  const childProps = children.props as { 'aria-describedby'?: string }
  const describedBy = [childProps['aria-describedby'], id].filter(Boolean).join(' ')
  const accessibleChild = cloneElement(children, { 'aria-describedby': describedBy } as Partial<typeof children.props>)

  return (
    <>
      <span
        ref={wrapperRef}
        className="block"
        onPointerEnter={scheduleShow}
        onPointerLeave={hide}
        onFocusCapture={show}
        onBlurCapture={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node | null)) hide()
        }}
        onKeyDown={(event) => {
          if (event.key === 'Escape') hide()
        }}
      >
        {accessibleChild}
      </span>
      {createPortal(
        <div
          id={id}
          role="tooltip"
          aria-hidden={!isOpen || !active}
          data-visible={isOpen && active}
          className="app-tooltip"
          style={{ top: position.top, left: position.left, transform: 'translateY(-50%)' }}
        >
          {content}
        </div>,
        document.body,
      )}
    </>
  )
}

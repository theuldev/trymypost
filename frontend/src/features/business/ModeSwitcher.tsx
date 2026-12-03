import { useLocation, useNavigate } from 'react-router-dom'
import { Briefcase, LayoutDashboard } from '@/components/ui/icons'
import { Select } from '@/components/ui/Select'
import { Tooltip } from '@/components/ui/Tooltip'
import { useUIStore } from '@/store'
import { useWorkspaceTab } from '@/features/workspace/WorkspaceContext'

const modeOptions = [
  { value: 'personal', label: 'Modo pessoal', icon: <LayoutDashboard className="h-4 w-4" aria-hidden="true" /> },
  { value: 'business', label: 'Modo empresa', icon: <Briefcase className="h-4 w-4" aria-hidden="true" /> },
]

interface ModeSwitcherProps {
  compact?: boolean
  onModeChange?: () => void
}

export function ModeSwitcher({ compact = false, onModeChange }: ModeSwitcherProps) {
  const appMode = useUIStore((state) => state.appMode)
  const setAppMode = useUIStore((state) => state.setAppMode)
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const tab = useWorkspaceTab()
  const mode = pathname.startsWith('/business') ? 'business' : (tab?.mode ?? appMode)

  return (
    <Tooltip content={mode === 'business' ? 'Modo empresa' : 'Modo pessoal'} disabled={!compact}>
      <Select
        ariaLabel="Modo da aplicação"
        label={compact ? undefined : 'Modo da aplicação'}
        options={modeOptions}
        value={mode}
        placement="top"
        compact={compact}
        onChange={(value) => {
          const next = value === 'business' ? 'business' : 'personal'
          if (next !== mode) {
            setAppMode(next)
            navigate(next === 'business' ? '/business' : '/playground')
          }
          onModeChange?.()
        }}
      />
    </Tooltip>
  )
}

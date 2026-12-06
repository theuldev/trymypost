import { useState } from 'react'
import { Badge, Button, Modal, SettingsGroup, SettingsRow } from '@/components/ui'
import { AlertTriangle, Sparkles } from '@/components/ui/icons'
import { useTranslation } from '../../i18nRuntime'
import { useUIStore } from '@/store'
import { detectFolderMapping } from '../../detectFolderMapping'
import type { DriveFolderItem } from '../../drive'
import { useDriveErrorMessage, useReadOnlyFolders } from '../../driveHooks'
import {
  applySuggestion,
  folderSlots,
  suggestionFoundCount,
  type FolderSlotKey,
  type FolderSuggestion,
} from '../../suggestFolderMapping'
import type { OrganizerSettings } from '../../types'
import { FolderPickerModal } from './FolderPickerModal'

export interface DriveFolderMappingProps {
  settings: OrganizerSettings
  /** The Drive needs reconnecting, so it cannot be browsed right now. */
  disabled: boolean
  saving: boolean
  onSave: (settings: OrganizerSettings, message?: string) => void
}

type Detection = 'idle' | 'choosing-root' | 'scanning'

/** The four mapped folders, picked one by one or detected from a root folder and confirmed before saving. */
export function DriveFolderMapping({ settings, disabled, saving, onSave }: DriveFolderMappingProps) {
  const { t } = useTranslation()
  const addToast = useUIStore((state) => state.addToast)
  const driveError = useDriveErrorMessage()
  const readOnlyIds = useReadOnlyFolders((state) => state.ids)
  const markReadOnly = useReadOnlyFolders((state) => state.mark)
  const [picking, setPicking] = useState<FolderSlotKey | null>(null)
  const [detection, setDetection] = useState<Detection>('idle')
  const [suggestion, setSuggestion] = useState<FolderSuggestion | null>(null)

  const slotLabel = (key: FolderSlotKey) => {
    const slot = folderSlots.find((entry) => entry.key === key)
    if (!slot) return key
    return `${t(`organizer.filter.format.${slot.format}`)} · ${t(slot.posted ? 'organizer.drive.dest.posted' : 'organizer.drive.dest.unposted')}`
  }

  const readOnlyBadge = (
    <Badge variant="warning" size="sm" title={t('organizer.drive.readOnly.warning')}>
      <AlertTriangle className="h-3 w-3" aria-hidden="true" />
      {t('organizer.drive.readOnly.badge')}
    </Badge>
  )

  const chooseFolder = (key: FolderSlotKey, folder: DriveFolderItem) => {
    setPicking(null)
    markReadOnly(folder.id, folder.can_move === false)
    // Only `{ id, name }` is saved: the settings endpoint replaces the object and does not know `can_move`.
    onSave(
      { ...settings, folders: { ...settings.folders, [key]: { id: folder.id, name: folder.name } } },
      'organizer.drive.foldersSaved',
    )
  }

  const scan = async (root: DriveFolderItem) => {
    setDetection('scanning')
    try {
      setSuggestion(await detectFolderMapping(root.id))
    } catch (error) {
      addToast({ type: 'error', message: driveError(error) })
    } finally {
      setDetection('idle')
    }
  }

  const confirmSuggestion = () => {
    if (!suggestion) return
    for (const { key } of folderSlots) {
      const found = suggestion.slots[key]
      if (found) markReadOnly(found.folder.id, found.canMove === false)
    }
    onSave({ ...settings, folders: applySuggestion(settings.folders, suggestion) }, 'organizer.drive.foldersSaved')
    setSuggestion(null)
  }

  return (
    <>
      <SettingsGroup title={t('organizer.drive.folders.title')} description={t('organizer.drive.folders.description')}>
        {folderSlots.map(({ key }) => {
          const folder = settings.folders[key]
          return (
            <SettingsRow
              key={key}
              title={slotLabel(key)}
              description={folder ? (
                <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span>{folder.name}</span>
                  {readOnlyIds[folder.id] && readOnlyBadge}
                </span>
              ) : t('organizer.drive.notSet')}
              control={(
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={disabled || saving}
                  aria-label={`${t('organizer.drive.choose')} ${slotLabel(key)}`}
                  onClick={() => setPicking(key)}
                >
                  {t('organizer.drive.choose')}
                </Button>
              )}
            />
          )
        })}
        <SettingsRow
          title={t('organizer.drive.detectTitle')}
          description={t('organizer.drive.detectHint')}
          control={(
            <Button
              variant="secondary"
              size="sm"
              disabled={disabled || saving || detection !== 'idle'}
              loading={detection === 'scanning'}
              leftIcon={<Sparkles className="h-3.5 w-3.5" aria-hidden="true" />}
              onClick={() => setDetection('choosing-root')}
            >
              {detection === 'scanning' ? t('organizer.drive.scanning') : t('organizer.drive.detect')}
            </Button>
          )}
        />
      </SettingsGroup>

      {picking && (
        <FolderPickerModal
          title={t('organizer.drive.pick', { slot: slotLabel(picking) })}
          selectLabel={t('organizer.drive.select')}
          onSelect={(folder) => chooseFolder(picking, folder)}
          onClose={() => setPicking(null)}
        />
      )}

      {detection === 'choosing-root' && (
        <FolderPickerModal
          title={t('organizer.drive.detectRoot')}
          selectLabel={t('organizer.drive.detectUse')}
          allowRoot
          onSelect={(root) => void scan(root)}
          onClose={() => setDetection('idle')}
        />
      )}

      <Modal
        isOpen={suggestion !== null}
        onClose={() => setSuggestion(null)}
        size="lg"
        title={t('organizer.drive.reviewTitle')}
        description={t('organizer.drive.reviewText')}
        footer={(
          <>
            <Button variant="secondary" onClick={() => setSuggestion(null)}>{t('common.cancel')}</Button>
            <Button
              variant="primary"
              disabled={!suggestion || suggestionFoundCount(suggestion) === 0}
              onClick={confirmSuggestion}
            >
              {t('organizer.drive.reviewApply')}
            </Button>
          </>
        )}
      >
        {suggestion && (
          <div className="space-y-3">
            <ul className="m-0 list-none space-y-2 p-0">
              {folderSlots.map(({ key }) => {
                const found = suggestion.slots[key]
                return (
                  <li key={key} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 text-[13px]">
                    <span className="font-medium text-ink-primary">{slotLabel(key)}</span>
                    <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1">
                      <span className={found ? 'text-ink-secondary' : 'text-ink-muted'}>
                        {found
                          ? found.path
                          : suggestion.ambiguous.includes(key)
                            ? t('organizer.drive.ambiguous')
                            : t('organizer.drive.notFound')}
                      </span>
                      {found?.canMove === false && readOnlyBadge}
                    </span>
                  </li>
                )
              })}
            </ul>
            {folderSlots.some(({ key }) => suggestion.slots[key]?.canMove === false) && (
              <p
                role="status"
                className="flex items-start gap-2 rounded-lg bg-amber-100 px-3 py-2 text-xs text-amber-900 dark:bg-amber-900 dark:text-amber-100"
              >
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{t('organizer.drive.readOnly.review')}</span>
              </p>
            )}
          </div>
        )}
      </Modal>
    </>
  )
}


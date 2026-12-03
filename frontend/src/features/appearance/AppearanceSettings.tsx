import { useEffect, useId, useRef, useState, type CSSProperties } from 'react'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { Switch } from '@/components/ui/Switch'
import { useTranslation } from '@/i18n'
import { useUIStore } from '@/store'
import { useHistoryNavigationGuard } from '@/hooks/useHistoryNavigationGuard'
import { useWorkspaceActive } from '@/features/workspace/WorkspaceContext'
import { BackgroundError, prepareBackground } from './image'
import { appearanceTokens, backgroundImage } from './runtime'
import { useAppearanceStore } from './store'
import { defaultAppearance, type AppearanceRecord } from './types'
import { useImageUrl } from './useImageUrl'

interface Draft { record: AppearanceRecord; dark: boolean; revision: number; baseDark: boolean }
function equal(a: AppearanceRecord, b: AppearanceRecord) {
  return a.background === b.background && a.adaptive === b.adaptive && a.image === b.image
}

export function AppearanceSettings({ onDirtyChange, onBusyChange }: { onDirtyChange?: (dirty: boolean) => void; onBusyChange?: (busy: boolean) => void }) {
  const { t } = useTranslation()
  const record = useAppearanceStore(s => s.record)
  const revision = useAppearanceStore(s => s.revision)
  const saving = useAppearanceStore(s => s.saving)
  const loadError = useAppearanceStore(s => s.loadError)
  const darkMode = useUIStore(s => s.darkMode)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [processing, setProcessing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const request = useRef(0)
  const fileId = useId()
  const active = useWorkspaceActive()
  const selected = draft?.record ?? record
  const dark = draft?.dark ?? darkMode
  const dirty = draft !== null
  const busy = processing || saving
  const guard = useHistoryNavigationGuard(dirty || busy)
  const url = useImageUrl(selected.image?.blob)
  const tokens = appearanceTokens(selected, dark)
  const previewStyle = { ...tokens, '--workspace-image': backgroundImage(selected, url), '--workspace-rendering': selected.background === 'default' ? 'pixelated' : 'auto', colorScheme: dark ? 'dark' : 'light' } as CSSProperties

  useEffect(() => { onDirtyChange?.(dirty || busy); return () => onDirtyChange?.(false) }, [dirty, busy, onDirtyChange])
  useEffect(() => { onBusyChange?.(busy); return () => onBusyChange?.(false) }, [busy, onBusyChange])
  useEffect(() => () => { request.current++ }, [])
  useEffect(() => {
    if (!dirty && !busy) return
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
    const intercept = (event: MouseEvent) => {
      if (!active || event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
      const anchor = event.target instanceof Element ? event.target.closest<HTMLAnchorElement>('a[href]') : null
      if (!anchor || anchor.target === '_blank' || anchor.hasAttribute('download')) return
      if (busy || !window.confirm(t('settings.unsaved.confirm'))) { event.preventDefault(); event.stopPropagation() }
      else { request.current++; setDraft(null) }
    }
    window.addEventListener('beforeunload', warn)
    document.addEventListener('click', intercept, true)
    return () => { window.removeEventListener('beforeunload', warn); document.removeEventListener('click', intercept, true) }
  }, [dirty, busy, active, t])

  const edit = (next: AppearanceRecord, nextDark = dark) => {
    setDraft(equal(next, record) && nextDark === darkMode ? null : { record: next, dark: nextDark, revision: draft?.revision ?? revision, baseDark: draft?.baseDark ?? darkMode })
    setSaved(false); setError(null)
  }
  const discard = () => { request.current++; setDraft(null); setProcessing(false); setError(null); setSaved(false) }
  const chooseBackground = (background: AppearanceRecord['background']) => {
    request.current++; setProcessing(false)
    edit({ ...selected, background, image: background === 'custom' ? selected.image : null, adaptive: background === 'custom' && selected.adaptive })
  }
  const importImage = async (file: File) => {
    const id = ++request.current
    setProcessing(true); setError(null); setSaved(false)
    try {
      const image = await prepareBackground(file)
      if (id !== request.current) return
      // Use the latest mode if the header was toggled during decoding.
      const globalMode = useUIStore.getState().darkMode
      setDraft({ record: { ...defaultAppearance(), background: 'custom', adaptive: true, image }, dark: draft?.dark ?? globalMode, baseDark: draft?.baseDark ?? globalMode, revision: draft?.revision ?? useAppearanceStore.getState().revision })
    } catch (cause) {
      if (id === request.current) setError(t(`appearance.error.${cause instanceof BackgroundError ? cause.code : 'decode'}`))
    } finally { if (id === request.current) setProcessing(false) }
  }
  const save = async () => {
    setError(null); setSaved(false)
    try {
      await useAppearanceStore.getState().save(selected)
      useUIStore.getState().setDarkMode(dark)
      setDraft(null); setSaved(true)
    } catch { setError(t('appearance.error.save')) }
  }

  return <section className="appearance-settings space-y-5" aria-label={t('appearance.title')}>
    <div><h3 className="text-sm font-semibold text-ink-primary">{t('appearance.title')}</h3><p className="mt-1 text-xs text-ink-secondary">{t('appearance.description')}</p></div>
    {loadError && <p className="text-xs text-ink-secondary" role="status">{t('appearance.loadError')}</p>}
    <fieldset disabled={saving} className="space-y-4">
      <legend className="mb-2 text-xs font-medium text-ink-primary">{t('appearance.background')}</legend>
      <div className="flex flex-wrap gap-3">
        {(['default', 'custom', 'none'] as const).map(option => <label key={option} className="appearance-choice">
          <input type="radio" name={`${fileId}-background`} checked={selected.background === option} disabled={option === 'custom' && !selected.image} onChange={() => chooseBackground(option)} />
          <span>{t(`appearance.${option}`)}</span>
        </label>)}
      </div>
      <div className="appearance-import">
        <label htmlFor={fileId} className="text-xs font-medium text-ink-primary">{t('appearance.choose')}</label>
        <input id={fileId} type="file" accept="image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp" aria-describedby={`${fileId}-hint`} onChange={event => {
          const file = event.target.files?.[0]
          event.target.value = ''
          if (file) void importImage(file)
        }} />
        <p id={`${fileId}-hint`} className="text-[11px] text-ink-secondary">{t('appearance.limits')}</p>
        {selected.image && <p className="break-all text-xs text-ink-secondary">{selected.image.name} · {selected.image.width} × {selected.image.height}</p>}
      </div>
      <Switch label={t('appearance.adaptive')} description={t('appearance.adaptiveHint')} checked={selected.adaptive} disabled={selected.background !== 'custom' || processing} onChange={adaptive => edit({ ...selected, adaptive })} />
      <Switch label={t('settings.darkMode.label')} description={t('appearance.modeHint')} checked={dark} disabled={processing} onChange={value => edit(selected, value)} />
    </fieldset>
    <div className="appearance-preview" role="region" aria-label={t('appearance.preview')} data-dark={dark} data-background={selected.background} style={previewStyle}>
      <div className="appearance-preview-header"><span>TryMyPost</span><span>{t('appearance.preview')}</span></div>
      <div className="appearance-preview-body">
        <div className="appearance-preview-sidebar" aria-hidden="true"><span /><span /><span /></div>
        <div className="appearance-preview-canvas"><div className="appearance-preview-card"><strong>{t('appearance.previewTitle')}</strong><p>{t('appearance.previewText')}</p><span className="appearance-preview-action">{t('appearance.previewAction')}</span></div></div>
      </div>
      <div className="appearance-swatches" aria-label={t('appearance.colors')}>{['--app-background', '--route-background', '--surface-selected', '--color-action', '--text-primary'].map(token => <span key={token} style={{ background: `rgb(var(${token}))` }} />)}</div>
    </div>
    {processing && <p role="status" className="text-xs text-ink-secondary">{t('appearance.processing')}</p>}
    {draft && (draft.revision !== revision || draft.baseDark !== darkMode) && <p role="status" className="text-xs text-ink-secondary">{t('appearance.externalChange')}</p>}
    {error && <p role="alert" className="text-xs text-red-600 dark:text-red-400">{error}</p>}
    {saved && <p role="status" className="text-xs text-ink-secondary">{t('appearance.saved')}</p>}
    <div className="flex flex-wrap items-center gap-2">
      <Button variant="secondary" disabled={busy} onClick={() => { request.current++; edit(defaultAppearance()) }}>{t('appearance.restore')}</Button>
      <div className="flex-1" />
      <Button variant="ghost" disabled={!dirty || busy} onClick={discard}>{t('appearance.discard')}</Button>
      <Button disabled={!dirty || busy} loading={saving} onClick={() => void save()}>{t('appearance.save')}</Button>
    </div>
    <Modal isOpen={guard.pendingNavigation !== null} onClose={guard.cancelNavigation} title={t('appearance.unsavedTitle')} size="sm">
      <p className="text-sm text-ink-secondary">{busy ? t('appearance.processing') : t('settings.unsaved.confirm')}</p>
      <div className="mt-5 flex justify-end gap-2"><Button variant="secondary" onClick={guard.cancelNavigation}>{t('appearance.stay')}</Button><Button disabled={busy} onClick={() => { discard(); guard.confirmNavigation() }}>{t('appearance.discard')}</Button></div>
    </Modal>
  </section>
}

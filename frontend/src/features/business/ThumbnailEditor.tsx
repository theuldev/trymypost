import { useEffect, useRef, useState } from 'react'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { Input, FileInput } from '@/components/ui/Input'
import { useAuthenticatedMedia } from '@/services/media'
import { saveBlob } from '@/platform/native'
import { api } from '@/services/api'
import { businessApi, filePath } from './api'
import { defaultThumbnail, type Thumbnail, type VideoKit } from './types'
import { ErrorMessage, mutedText, sectionTitle } from './shared'
import { useBusinessAction } from './useBusinessAction'

function loadImage(url: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image(); image.onload = () => resolve(image); image.onerror = reject; image.src = url
  })
}

async function drawPreview(canvas: HTMLCanvasElement, source: string, kit: VideoKit, config: Thumbnail) {
  const profile = { ...kit.company_snapshot, primary_color: config.primary_color || kit.company_snapshot.primary_color,
    secondary_color: config.secondary_color || kit.company_snapshot.secondary_color,
    logo: config.show_logo === false ? null : config.logo || kit.company_snapshot.logo }
  const background = await loadImage(source)
  await document.fonts.ready
  const context = canvas.getContext('2d')
  if (!context) return
  canvas.width = 1080; canvas.height = 1920
  const scale = Math.max(1080 / background.width, 1920 / background.height) * config.zoom
  const width = background.width * scale; const height = background.height * scale
  context.drawImage(background, -(width - 1080) * config.crop_x, -(height - 1920) * config.crop_y, width, height)
  const gradient = context.createLinearGradient(0, 1920 * 0.35, 0, 1920)
  gradient.addColorStop(0, `${profile.secondary_color}00`)
  gradient.addColorStop(1, `${profile.secondary_color}d2`)
  context.fillStyle = gradient; context.fillRect(0, 0, 1080, 1920)
  const x = config.text_x * 1080; const y = config.text_y * 1920
  const fontFamily = getComputedStyle(document.documentElement).fontFamily
  let lines: string[] = []; let size = 88
  for (; size > 24; size -= 2) {
    context.font = `${size}px ${fontFamily}`
    lines = []; let line = ''
    for (const word of config.title.trim().split(/\s+/)) {
      const candidate = `${line} ${word}`.trim()
      if (context.measureText(candidate).width <= 1080 - x - 64) { line = candidate; continue }
      if (line) { lines.push(line); line = '' }
      for (const char of word) {
        if (context.measureText(line + char).width > 1080 - x - 64) { lines.push(line); line = '' }
        line += char
      }
    }
    if (line.trim()) lines.push(line.trimEnd())
    if (lines.length * (size + 16) <= 1920 - y - 80) break
  }
  context.fillStyle = profile.primary_color; context.fillRect(x, y - 34, 100, 14)
  context.fillStyle = 'white'; context.textBaseline = 'top'
  lines.forEach((line, index) => context.fillText(line, x, y + index * (size + 16)))
  if (profile.logo) {
    const logo = await loadImage(profile.logo)
    const logoScale = Math.min(230 / logo.width, 180 / logo.height, 1)
    context.drawImage(logo, config.logo_x * 1080, config.logo_y * 1920, logo.width * logoScale, logo.height * logoScale)
  }
}

function FrameOption({ kit, index, selected, onSelect, revision }: { kit: VideoKit; index: number; selected: boolean; onSelect: () => void; revision: number }) {
  const media = useAuthenticatedMedia(`${filePath(kit.id, `frame-${index}.png`)}?v=${revision}-${kit.updated_at}`)
  return <button type="button" aria-label={`Escolher cena ${index + 1}`} aria-pressed={selected} onClick={onSelect}
    className={`overflow-hidden rounded-lg border-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600 ${selected ? 'border-primary-600' : 'border-transparent'}`}>
    {media.url ? <img src={media.url} alt={`Cena ${index + 1}`} className="aspect-video w-full object-cover" /> : <span className="text-xs">Cena {index + 1}</span>}
  </button>
}

function Range({ label, value, min = 0, max = 1, onChange }: { label: string; value: number; min?: number; max?: number; onChange: (value: number) => void }) {
  return <label className="block space-y-1 text-xs text-surface-600 dark:text-ink-secondary"><span>{label}</span><input className="w-full accent-primary-600" type="range" min={min} max={max} step="0.01" value={value} onChange={(event) => onChange(Number(event.target.value))} /></label>
}

export function ThumbnailEditor({ kit, busy, refresh, player }: { kit: VideoKit; busy: boolean; refresh: () => Promise<unknown>; player: React.RefObject<HTMLVideoElement> }) {
  const [config, setConfig] = useState<Thumbnail>({ ...defaultThumbnail, title: kit.copies[kit.platforms[0]!]?.title.slice(0, 100) || '', ...kit.thumbnail })
  const [revision, setRevision] = useState(0)
  const [guides, setGuides] = useState(true)
  const [previewError, setPreviewError] = useState('')
  const { run, pending, error } = useBusinessAction()
  const canvas = useRef<HTMLCanvasElement>(null)
  const source = useAuthenticatedMedia(`${filePath(kit.id, config.mode === 'ai' ? 'background.png' : `frame-${config.frame_index}.png`)}?v=${revision}-${kit.updated_at}`)
  const update = <K extends keyof Thumbnail>(key: K, value: Thumbnail[K]) => setConfig((current) => ({ ...current, [key]: value }))
  useEffect(() => {
    let active = true
    if (canvas.current && source.url) {
      // Draw offscreen so a slow image decode cannot overwrite a newer edit.
      const offscreen = document.createElement('canvas')
      void drawPreview(offscreen, source.url, kit, config).then(() => {
        if (!active || !canvas.current) return
        canvas.current.width = 1080; canvas.current.height = 1920
        canvas.current.getContext('2d')?.drawImage(offscreen, 0, 0)
        setPreviewError('')
      }).catch(() => { if (active) setPreviewError('Não foi possível desenhar a prévia.') })
    }
    return () => { active = false }
  }, [source.url, kit, config])
  const disabled = busy || pending
  return <Card className="space-y-4"><div><h2 className={sectionTitle}>4. Capa com a sua identidade</h2><p className={mutedText}>1080 × 1920 · PNG · arquivo para publicação manual</p></div>
    <fieldset disabled={disabled} className="contents">
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(180px,280px)]">
      <div className="space-y-4"><div className="flex flex-wrap gap-2"><Button variant={config.mode === 'frame' ? 'primary' : 'secondary'} disabled={disabled} onClick={() => update('mode', 'frame')}>Frame do vídeo</Button><Button variant={config.mode === 'ai' ? 'primary' : 'secondary'} disabled={disabled} onClick={() => update('mode', 'ai')}>Arte por IA</Button></div>
        {config.mode === 'frame' ? <><div className="grid grid-cols-3 gap-2">{[0, 1, 2].map((index) => <FrameOption key={index} kit={kit} index={index} selected={config.frame_index === index} revision={revision} onSelect={() => update('frame_index', index)} />)}</div>
          <Button variant="secondary" disabled={disabled} onClick={() => void run(async () => {
            await businessApi.frame(kit.id, player.current?.currentTime || 0)
            update('frame_index', 0); setRevision((current) => current + 1)
          }, 'Frame atual selecionado.')}>Usar momento atual do player</Button></> : <div><p className={`${mutedText} mb-2`}>Gere um fundo com o assunto do vídeo. O texto e o logo são aplicados localmente.</p><Button variant="secondary" disabled={disabled} onClick={() => void run(async () => { await businessApi.generateThumbnail(kit.id, config); await refresh() })}>Gerar novo fundo por IA</Button></div>}
        <Input id="thumbnail-title" label="Título curto da capa" maxLength={100} value={config.title} onChange={(value) => update('title', value)} />
        <div className="grid gap-3 sm:grid-cols-2"><Input id="thumb-primary" type="color" label="Cor principal da capa" value={config.primary_color || kit.company_snapshot.primary_color} onChange={(value) => update('primary_color', value)} /><Input id="thumb-secondary" type="color" label="Cor de apoio da capa" value={config.secondary_color || kit.company_snapshot.secondary_color} onChange={(value) => update('secondary_color', value)} /></div>
        <FileInput id="thumb-logo" label="Trocar logo nesta capa" accept="image/png,image/jpeg,image/webp" hint="Até 2 MB. A identidade original do kit permanece salva." disabled={disabled} onChange={(file) => {
          if (!file) return
          void run(async () => {
            if (file.size > 2 * 1024 * 1024) throw new Error('Logo acima do limite')
            const logo = await new Promise<string>((resolve, reject) => {
              const reader = new FileReader(); reader.onload = () => resolve(String(reader.result)); reader.onerror = reject; reader.readAsDataURL(file)
            })
            update('logo', logo); update('show_logo', true)
          })
        }} />
        {(config.logo || kit.company_snapshot.logo) && <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={config.show_logo !== false} onChange={(event) => update('show_logo', event.target.checked)} />Mostrar logo na capa</label>}
        <div className="grid gap-3 sm:grid-cols-2"><Range label="Enquadramento horizontal" value={config.crop_x} onChange={(v) => update('crop_x', v)} /><Range label="Enquadramento vertical" value={config.crop_y} onChange={(v) => update('crop_y', v)} /><Range label="Zoom da imagem" value={config.zoom} min={1} max={3} onChange={(v) => update('zoom', v)} /><Range label="Posição vertical do texto" value={config.text_y} min={0.05} max={0.85} onChange={(v) => update('text_y', v)} /><Range label="Posição horizontal do texto" value={config.text_x} min={0.04} max={0.4} onChange={(v) => update('text_x', v)} /></div>
        {(config.logo || kit.company_snapshot.logo) && <div className="grid gap-3 sm:grid-cols-2"><Range label="Posição horizontal do logo" value={config.logo_x} max={0.75} onChange={(v) => update('logo_x', v)} /><Range label="Posição vertical do logo" value={config.logo_y} max={0.9} onChange={(v) => update('logo_y', v)} /></div>}
        <div className="flex flex-wrap gap-2"><Button loading={pending} disabled={busy || !source.url} onClick={() => void run(async () => { await businessApi.saveThumbnail(kit.id, config); await refresh() }, 'Capa salva.')}>Salvar capa</Button>
          <Button variant="secondary" disabled={disabled || !source.url} onClick={() => void run(async () => {
            await businessApi.saveThumbnail(kit.id, config); await refresh()
            await saveBlob(await api.getBlob(`/video-kits/${kit.id}/files/thumbnail.png`), 'capa.png')
          })}>Baixar PNG</Button></div>
        <ErrorMessage message={error || previewError} />
        <p className={mutedText}>A aplicação da capa depende das opções disponíveis em cada plataforma.</p>
      </div>
      <div className="w-full max-w-[280px] space-y-2 lg:justify-self-end"><div className="relative aspect-[9/16] overflow-hidden rounded-xl bg-surface-950">
        {source.url ? <canvas ref={canvas} aria-label="Prévia da capa" className="h-full w-full" /> : <div className="flex h-full items-center justify-center p-4 text-center text-xs text-white/70">{source.isLoading ? 'Carregando imagem…' : config.mode === 'ai' ? 'Gere o fundo por IA para visualizar a capa.' : 'Frame indisponível.'}</div>}
        {guides && source.url && <div className="pointer-events-none absolute inset-x-0 top-[21.875%] h-[56.25%] border-y border-dashed border-white/70"><span className="bg-black/50 px-1 text-[10px] text-white">Recorte central 1:1</span></div>}
      </div><label className="flex items-center gap-2 text-xs text-surface-500"><input type="checkbox" checked={guides} onChange={(event) => setGuides(event.target.checked)} />Mostrar guia de recorte</label></div>
    </div>
    </fieldset>
  </Card>
}

import { useEffect, useRef, useState } from 'react'
import { useWorkspaceBusy } from '@/store/scope'
import { useNavigate, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Card } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { Input, Textarea } from '@/components/ui/Input'
import { PageHeader } from '@/components/ui/PageHeader'
import { PageContent } from '@/components/ui/PageContent'
import { Modal } from '@/components/ui/Modal'
import { useAuthenticatedMedia } from '@/services/media'
import { copyText, saveBlob } from '@/platform/native'
import { connectTaskEvents } from '@/services/taskEvents'
import { businessApi, filePath } from './api'
import { platformLabels, type Analysis, type Copy, type Platform, type VideoKit } from './types'
import { ErrorMessage, mutedText, sectionTitle } from './shared'
import { useBusinessAction } from './useBusinessAction'
import { ThumbnailEditor } from './ThumbnailEditor'

const terminal = (status: string) => ['completed', 'failed', 'cancelled'].includes(status)

function AnalysisEditor({ kit, busy, refresh }: { kit: VideoKit; busy: boolean; refresh: () => Promise<unknown> }) {
  const [analysis, setAnalysis] = useState<Analysis>(kit.analysis || { summary: '', speech: '', key_messages: [], visual_demonstrations: [], on_screen_text: [], thumbnail_moments: [], needs_more_context: true, missing_information: '' })
  const [briefing, setBriefing] = useState(kit.briefing)
  const { run, pending, error } = useBusinessAction()
  const update = <K extends keyof Analysis>(key: K, value: Analysis[K]) => setAnalysis((current) => ({ ...current, [key]: value }))
  return <Card className="space-y-4"><div className="flex flex-wrap items-start justify-between gap-2"><div><h2 className={sectionTitle}>2. Revise o que o vídeo comunica</h2><p className={mutedText}>Confirme os fatos antes de gerar os textos. Corrija o que for necessário.</p></div><Button variant="ghost" disabled={busy || pending} onClick={() => void run(async () => { await businessApi.analyze(kit.id); await refresh() })}>Analisar novamente</Button></div>
    {analysis.needs_more_context && <p className="rounded-lg bg-amber-50 p-3 text-xs text-amber-800 dark:bg-amber-950/30 dark:text-amber-200">{analysis.missing_information || 'O conteúdo precisa de mais informações. Complete a análise ou acrescente um complemento abaixo.'}</p>}
    <Textarea id="analysis-summary" label="Resumo" maxLength={12000} value={analysis.summary} onChange={(v) => update('summary', v)} />
    <Textarea id="analysis-speech" label="Fala identificada" maxLength={30000} value={analysis.speech} onChange={(v) => update('speech', v)} hint="Pode ficar vazio quando o vídeo não tem fala." />
    <div className="grid gap-4 sm:grid-cols-2">{([
      ['key_messages', 'Mensagens principais'], ['visual_demonstrations', 'Demonstrações visuais'], ['on_screen_text', 'Textos relevantes na tela'],
    ] as const).map(([key, label]) => <Textarea key={key} id={`analysis-${key}`} label={label} value={analysis[key].join('\n')} onChange={(value) => update(key, value.split('\n'))} hint="Um item por linha." />)}</div>
    <Textarea id="video-complement" label="Complemento sobre o vídeo (opcional)" maxLength={8000} value={briefing.complement} onChange={(complement) => setBriefing((current) => ({ ...current, complement }))} placeholder="Esclareça o produto, o benefício demonstrado ou o que falta para entender o vídeo." />
    <div className="grid gap-4 sm:grid-cols-2"><Input id="kit-objective" label="Objetivo" maxLength={4000} value={briefing.objective} onChange={(objective) => setBriefing((current) => ({ ...current, objective }))} /><Input id="kit-cta" label="Chamada para ação" maxLength={2000} value={briefing.cta} onChange={(cta) => setBriefing((current) => ({ ...current, cta }))} /></div>
    <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={!analysis.needs_more_context} onChange={(event) => update('needs_more_context', !event.target.checked)} />As informações são suficientes para representar o vídeo.</label>
    <ErrorMessage message={error} /><Button loading={pending} disabled={busy} onClick={() => void run(async () => {
      await businessApi.briefing(kit.id, briefing)
      await businessApi.review(kit.id, analysis)
      await refresh()
    }, 'Análise revisada e salva.')}>Salvar análise revisada</Button>
    {kit.analysis_reviewed && <span className="ml-3 text-xs text-green-700 dark:text-green-400">Revisão salva</span>}
  </Card>
}

function CopyEditor({ kit, platform, initial, busy, refresh }: { kit: VideoKit; platform: Platform; initial: Copy; busy: boolean; refresh: () => Promise<unknown> }) {
  const [copy, setCopy] = useState(initial)
  const { run, pending, error } = useBusinessAction()
  const changed = copy.title !== initial.title || copy.description !== initial.description
  return <Card className="space-y-3"><div className="flex flex-wrap items-center justify-between gap-2"><h3 className={sectionTitle}>{platformLabels[platform]}</h3><Button variant="ghost" disabled={busy || pending} onClick={() => void run(async () => {
    // Persist this platform's manual edit before a deliberate regeneration.
    if (changed) await businessApi.saveCopy(kit.id, platform, copy)
    await businessApi.generateCopy(kit.id, platform); await refresh()
  })}>Regenerar esta plataforma</Button></div>
    <Input id={`${platform}-title`} disabled={busy || pending} label={platform === 'youtube_shorts' ? 'Título' : 'Título sugerido (editorial)'} value={copy.title} maxLength={platform === 'youtube_shorts' ? 100 : 300} onChange={(title) => setCopy((current) => ({ ...current, title }))} />
    <Textarea id={`${platform}-description`} disabled={busy || pending} label="Descrição" rows={6} maxLength={12000} value={copy.description} onChange={(description) => setCopy((current) => ({ ...current, description }))} />
    <div className="flex flex-wrap gap-2"><Button variant="secondary" loading={pending} disabled={busy || !changed} onClick={() => void run(async () => { await businessApi.saveCopy(kit.id, platform, copy); await refresh() }, 'Texto salvo.')}>Salvar edição</Button><Button variant="ghost" onClick={() => void run(() => copyText(copy.title), 'Título copiado.')}>Copiar título</Button><Button variant="ghost" onClick={() => void run(() => copyText(copy.description), 'Descrição copiada.')}>Copiar descrição</Button></div><ErrorMessage message={error} />
  </Card>
}

function KitWorkspace({ kit, refresh }: { kit: VideoKit; refresh: () => Promise<unknown> }) {
  const busy = Boolean(kit.task && !terminal(kit.task.status))
  const player = useRef<HTMLVideoElement>(null)
  const media = useAuthenticatedMedia(filePath(kit.id, 'preview.mp4'))
  const { run, pending, error } = useBusinessAction()
  const [confirmDelete, setConfirmDelete] = useState(false)
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  return <PageContent><PageHeader eyebrow={`Business Mode · ${kit.company_snapshot.name}`} title={kit.video.filename} description="Revise, ajuste e exporte os materiais para publicação manual."
    actions={<><Button variant="secondary" disabled={pending} onClick={() => void run(async () => { await saveBlob(await businessApi.export(kit.id), 'kit-divulgacao.zip') })}>Baixar ZIP salvo</Button><Button variant="ghost" disabled={busy} onClick={() => setConfirmDelete(true)}>Excluir</Button></>} />
    <div className="space-y-5"><ErrorMessage message={error} />
      <Card className="space-y-3"><div className="flex flex-wrap items-center justify-between gap-3"><p className={mutedText}>1. Vídeo recebido · {Math.round(kit.video.duration)} s · {kit.video.has_audio ? 'Com áudio' : 'Sem áudio'}</p>{busy && <Button variant="secondary" loading={pending} onClick={() => void run(async () => { await businessApi.cancel(kit.id); await refresh() })}>Cancelar etapa</Button>}</div>
        {media.url ? <video ref={player} controls preload="metadata" aria-label="Vídeo enviado" src={media.url} className="max-h-80 w-full rounded-lg bg-black" /> : <p className={mutedText}>{media.hasError ? 'Não foi possível carregar o vídeo.' : 'Carregando vídeo…'}</p>}
        {busy && <div role="status" className="space-y-2"><p className={mutedText}>{kit.task?.current_step}</p><progress aria-label="Progresso da etapa" value={kit.task?.progress || 0} max={100} className="h-1.5 w-full accent-primary-600" /><p className={mutedText}>Você pode sair desta tela ou alternar de modo. O kit continua salvo.</p></div>}
        {kit.task && ['failed', 'cancelled'].includes(kit.task.status) && <div className="space-y-2"><ErrorMessage message={kit.task.error || 'Etapa cancelada. Os materiais já salvos foram preservados.'} /><Button variant="secondary" disabled={pending} onClick={() => void run(async () => {
          await businessApi.retry(kit.id)
          await refresh()
        })}>Tentar novamente esta etapa</Button></div>}
        {!kit.analysis && !busy && <Button disabled={pending} onClick={() => void run(async () => { await businessApi.analyze(kit.id); await refresh() })}>Analisar vídeo</Button>}
      </Card>
      {kit.analysis && <AnalysisEditor key={JSON.stringify([kit.analysis, kit.briefing])} kit={kit} busy={busy} refresh={refresh} />}
      {kit.analysis_reviewed && <section className="space-y-3"><div className="flex flex-wrap items-center justify-between gap-2"><div><h2 className={sectionTitle}>3. Textos por plataforma</h2><p className={mutedText}>Cada plataforma tem sua própria adaptação. Salve suas edições antes de exportar o ZIP.</p></div><Button disabled={busy || pending || kit.platforms.every((p) => kit.copies[p])} onClick={() => void run(async () => { await businessApi.generateCopy(kit.id); await refresh() })}>Gerar textos pendentes</Button></div>
        {kit.platforms.map((platform) => kit.copies[platform] ? <CopyEditor key={`${platform}-${JSON.stringify(kit.copies[platform])}`} kit={kit} platform={platform} initial={kit.copies[platform]!} busy={busy} refresh={refresh} /> : <Card key={platform}><p className={mutedText}>{platformLabels[platform]} · texto ainda não gerado</p></Card>)}
      </section>}
      <ThumbnailEditor key={JSON.stringify(kit.thumbnail)} kit={kit} busy={busy} refresh={refresh} player={player} />
      {kit.usage.length > 0 && <details className="rounded-xl border border-surface-200 p-4 dark:border-border-subtle"><summary className="cursor-pointer text-xs text-surface-500">Modelos e consumo</summary><div className="mt-3 space-y-1">{kit.usage.map((item, index) => <p key={index} className={mutedText}>{item.model} · {item.total_tokens != null ? `${item.total_tokens} tokens` : 'Tokens não informados'}{item.cost_usd != null ? ` · US$ ${item.cost_usd.toFixed(4)}` : item.estimated_cost_usd != null ? ` · estimativa US$ ${item.estimated_cost_usd.toFixed(4)}` : ' · custo não informado'}</p>)}</div></details>}
    </div>
    <Modal isOpen={confirmDelete} onClose={() => setConfirmDelete(false)} title="Excluir kit?">
      <p className="mb-4 text-sm">O vídeo e os materiais locais deste kit serão removidos.</p><div className="flex justify-end gap-2"><Button variant="secondary" onClick={() => setConfirmDelete(false)}>Voltar</Button><Button variant="danger" loading={pending} onClick={() => void run(async () => { await businessApi.remove(kit.id); await queryClient.invalidateQueries({ queryKey: ['video-kits'] }); navigate('/business/history') })}>Excluir kit</Button></div>
    </Modal>
  </PageContent>
}

export function VideoKitPage() {
  const { id = '' } = useParams()
  const queryClient = useQueryClient()
  const query = useQuery({ queryKey: ['video-kit', id], queryFn: () => businessApi.get(id), refetchInterval: (state) => state.state.data?.task && !terminal(state.state.data.task.status) ? 2000 : false })
  const taskId = query.data?.task?.id
  const active = Boolean(query.data?.task && !terminal(query.data.task.status))
  useWorkspaceBusy(active)
  useEffect(() => {
    if (!taskId || !active) return
    const controller = new AbortController()
    void connectTaskEvents<{ status: string }>(`/video-kits/${id}/events`, {
      signal: controller.signal, isTerminal: (event) => terminal(event.status),
      onEvent: () => { void queryClient.invalidateQueries({ queryKey: ['video-kit', id] }) },
    }).catch(() => { /* Query polling remains available if the stream disconnects. */ })
    return () => controller.abort()
  }, [taskId, active, id, queryClient])
  async function refresh() {
    await Promise.all([queryClient.invalidateQueries({ queryKey: ['video-kit', id] }), queryClient.invalidateQueries({ queryKey: ['video-kits'] })])
  }
  return query.isPending ? <PageContent><p role="status">Carregando kit…</p></PageContent> : query.isError ? <PageContent><ErrorMessage message="Kit não encontrado ou serviço indisponível." /><Button onClick={() => void query.refetch()}>Tentar novamente</Button></PageContent> : <KitWorkspace kit={query.data} refresh={refresh} />
}

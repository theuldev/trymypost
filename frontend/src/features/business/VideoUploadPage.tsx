import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import { FileInput, Input, Textarea } from '@/components/ui/Input'
import { PageHeader } from '@/components/ui/PageHeader'
import { PageContent } from '@/components/ui/PageContent'
import { businessApi } from './api'
import { platformLabels, type Platform } from './types'
import { ErrorMessage, mutedText, sectionTitle } from './shared'
import { useBusinessAction } from './useBusinessAction'

export function VideoUploadPage() {
  const profile = useQuery({ queryKey: ['company-profile'], queryFn: businessApi.profile })
  const [file, setFile] = useState<File | null>(null)
  const [url, setUrl] = useState('')
  const [platforms, setPlatforms] = useState<Platform[]>(['instagram', 'tiktok', 'linkedin', 'youtube_shorts'])
  const [objective, setObjective] = useState('')
  const [cta, setCta] = useState('')
  const [validation, setValidation] = useState('')
  const { run, pending, error } = useBusinessAction()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  useEffect(() => {
    if (!file) { setUrl(''); return }
    const next = URL.createObjectURL(file); setUrl(next)
    return () => URL.revokeObjectURL(next)
  }, [file])
  return <PageContent><PageHeader eyebrow="Business Mode" title="Criar conteúdo a partir de vídeo" description="Envie um vídeo pronto. Primeiro, vamos analisar seu conteúdo para você revisar." />
    {profile.isPending ? <p role="status">Carregando empresa…</p> : profile.isError ? <ErrorMessage message="Não foi possível carregar a empresa. Tente novamente." /> : !profile.data ? <Card><p className="mb-4 text-sm">Cadastre o perfil da empresa antes de criar seu primeiro kit.</p><Link to="/business/company-profile"><Button>Cadastrar empresa</Button></Link></Card> :
      <form className="grid gap-5 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]" onSubmit={(event) => {
        event.preventDefault()
        if (!file || !platforms.length) { setValidation('Envie um vídeo e selecione ao menos uma plataforma.'); return }
        void run(async () => {
          const kit = await businessApi.upload(file, platforms, objective, cta)
          await queryClient.invalidateQueries({ queryKey: ['video-kits'] })
          if (mounted.current) navigate(`/business/kits/${kit.id}`)
          await businessApi.analyze(kit.id)
          await queryClient.invalidateQueries({ queryKey: ['video-kit', kit.id] })
        })
      }}>
        <Card className="space-y-4"><h2 className={sectionTitle}>1. Seu vídeo</h2>
          <FileInput id="business-video" label="Arquivo de vídeo" accept=".mp4,.mov,video/mp4,video/quicktime" value={file} disabled={pending} required hint="MP4 ou MOV · até 3 minutos · até 250 MB" onChange={(next) => {
            setValidation('')
            if (next && (!/\.(mp4|mov)$/i.test(next.name) || next.size > 250 * 1024 * 1024)) {
              setValidation('Envie MP4 ou MOV de até 250 MB.'); setFile(null); return
            }
            setFile(next)
          }} />
          {url ? <video aria-label="Prévia do vídeo" src={url} controls preload="metadata" className="max-h-[420px] w-full rounded-lg bg-black" onLoadedMetadata={(event) => {
            if (event.currentTarget.duration > 180) setValidation('O vídeo deve ter até 3 minutos.')
          }} /> : <div className="flex aspect-video items-center justify-center rounded-xl border border-dashed border-surface-300 bg-surface-50 p-6 text-center dark:border-border-subtle dark:bg-elevated"><p className={mutedText}>Demonstração, apresentação ou vídeo de produto.<br />O assunto pode estar na fala, na imagem ou nos dois.</p></div>}
          <p className={mutedText}>O vídeo será enviado ao Gemini para análise externa. Após a análise, o aplicativo solicitará a exclusão do arquivo no provedor.</p>
        </Card>
        <Card className="space-y-5"><div><h2 className={sectionTitle}>2. Onde você quer divulgar?</h2><div className="mt-3 grid grid-cols-2 gap-2">{(Object.keys(platformLabels) as Platform[]).map((p) => <label key={p} className="flex cursor-pointer items-center gap-2 rounded-lg border border-surface-200 px-3 py-3 text-xs dark:border-border-subtle"><input type="checkbox" checked={platforms.includes(p)} disabled={pending} className="accent-primary-600" onChange={(event) => setPlatforms((current) => event.target.checked ? [...current, p] : current.filter((item) => item !== p))} />{platformLabels[p]}</label>)}</div></div>
          <Textarea id="video-objective" label="Objetivo deste vídeo (opcional)" maxLength={4000} value={objective} onChange={setObjective} placeholder="Ex.: apresentar o produto e convidar para uma demonstração" />
          <Input id="video-cta" label="Chamada para ação (opcional)" maxLength={2000} value={cta} onChange={setCta} placeholder={profile.data.default_cta} />
          <ErrorMessage message={validation || error} /><Button type="submit" fullWidth loading={pending} disabled={!file || !platforms.length || Boolean(validation)}>{pending ? 'Validando e preparando vídeo…' : 'Enviar e analisar vídeo'}</Button>
          <p className={mutedText}>Empresa: {profile.data.name}. A análise fica disponível para correção antes de gerar os materiais.</p>
        </Card>
      </form>}
  </PageContent>
}

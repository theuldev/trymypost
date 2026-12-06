import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Card } from '@/components/ui/Card'
import { PageHeader } from '@/components/ui/PageHeader'
import { PageContent } from '@/components/ui/PageContent'
import { Button } from '@/components/ui/Button'
import { Image, ChevronRight, Plus } from '@/components/ui/icons'
import { businessApi } from './api'
import { platformLabels, type VideoKit } from './types'
import { ErrorMessage, mutedText, sectionTitle } from './shared'

export function KitList({ kits }: { kits: VideoKit[] }) {
  return <div className="space-y-2">{kits.map((kit) => <Link key={kit.id} className="block rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600" to={`/business/kits/${kit.id}`}>
    <Card className="flex items-center gap-3 transition-colors hover:border-surface-300 dark:hover:border-border-hover">
      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-surface-100 text-surface-500 dark:bg-elevated"><Image className="h-5 w-5" /></div>
      <div className="min-w-0 flex-1"><p className="truncate text-sm font-medium">{kit.summary || kit.video.filename}</p><p className={mutedText}>{kit.platforms.map((p) => platformLabels[p]).join(' · ')} · {new Date(kit.created_at).toLocaleDateString('pt-BR')}</p></div>
      <span className="text-xs text-surface-500">{kit.task?.status === 'processing' || kit.task?.status === 'pending' ? 'Em andamento' : kit.task?.status === 'failed' ? 'Requer atenção' : kit.analysis_reviewed ? 'Análise revisada' : 'Rascunho'}</span>
      <ChevronRight className="h-4 w-4 shrink-0 text-surface-400" />
    </Card>
  </Link>)}</div>
}

export function BusinessHomePage({ history = false }: { history?: boolean }) {
  const profile = useQuery({ queryKey: ['company-profile'], queryFn: businessApi.profile })
  const kits = useQuery({ queryKey: ['video-kits'], queryFn: businessApi.list, refetchInterval: 5000 })
  return <PageContent><PageHeader placement="header" eyebrow="Business Mode" title={history ? 'Histórico de kits' : profile.data?.name || 'Seu espaço empresarial'}
    description={history ? 'Retome, revise e exporte os materiais da sua empresa.' : 'Transforme seus vídeos em conteúdo com a voz da sua empresa.'}
    actions={<Link to="/business/create"><Button leftIcon={<Plus className="h-4 w-4" />}>Criar conteúdo</Button></Link>} />
    <div className="space-y-6">
      {!history && <Card className="space-y-4" padding="lg"><div className="flex items-start gap-3"><div className="rounded-xl bg-primary-50 p-3 text-primary-600 dark:bg-primary-950/30"><Image className="h-6 w-6" /></div>
        <div><h2 className={sectionTitle}>Um vídeo. Novas formas de divulgar.</h2><p className={`${mutedText} mt-1 max-w-xl`}>Títulos, descrições e uma capa com a sua identidade para Instagram, TikTok, LinkedIn e YouTube Shorts.</p></div></div>
        <p className={mutedText}>Enviar vídeo → revisar análise → gerar materiais → editar e exportar</p>
        <div className="flex flex-wrap gap-2"><Link to={profile.data ? '/business/create' : '/business/company-profile'}><Button>{profile.data ? 'Começar com um vídeo' : 'Configurar minha empresa'}</Button></Link><Link to="/business/company-profile"><Button variant="secondary">Perfil da empresa</Button></Link></div>
        <p className={mutedText}>Publicação manual. Você revisa os materiais antes de usar.</p>
      </Card>}
      <section className="space-y-3"><div className="flex items-center justify-between"><h2 className={sectionTitle}>{history ? 'Seus kits' : 'Kits recentes'}</h2>{!history && <Link className="text-xs text-primary-600 hover:underline" to="/business/history">Ver histórico</Link>}</div>
        {kits.isPending ? <p role="status" className={mutedText}>Carregando kits…</p> : kits.isError ? <><ErrorMessage message="Não foi possível carregar o histórico." /><Button onClick={() => void kits.refetch()}>Tentar novamente</Button></> : kits.data?.length ? <KitList kits={history ? kits.data : kits.data.slice(0, 5)} /> : <Card><p className={mutedText}>Seu primeiro kit começa com um vídeo pronto. Os materiais ficarão salvos aqui.</p></Card>}
      </section>
    </div>
  </PageContent>
}

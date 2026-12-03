import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/services/api'
import { Card } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { ErrorMessage, mutedText, sectionTitle } from './shared'
import { useBusinessAction } from './useBusinessAction'

interface Config { model: string; api_key_configured: boolean }

function VideoSettingsForm({ initial, onDirtyChange }: { initial: Config; onDirtyChange: (dirty: boolean) => void }) {
  const [model, setModel] = useState(initial.model)
  const [savedModel, setSavedModel] = useState(initial.model)
  const [key, setKey] = useState('')
  const { run, error, pending } = useBusinessAction()
  const queryClient = useQueryClient()
  const dirty = model !== savedModel || key.length > 0

  useEffect(() => onDirtyChange(dirty), [dirty, onDirtyChange])

  return <form className="space-y-4" onSubmit={(event) => {
    event.preventDefault()
    void run(async () => {
      await api.put('/video-settings', { model, api_key: key || undefined })
      setSavedModel(model)
      setKey('')
      await queryClient.invalidateQueries({ queryKey: ['video-settings'] })
    }, 'Configurações de vídeo salvas.')
  }}>
    <div className="grid gap-4 sm:grid-cols-2">
      <Input id="video-model" label="Modelo Gemini para vídeos" required value={model} onChange={setModel} disabled={pending} />
      <Input id="video-api-key" label="Chave Gemini" type="password" autoComplete="new-password" value={key} onChange={setKey} disabled={pending} placeholder={initial.api_key_configured ? 'Chave salva. Preencha para substituir.' : 'Informe a chave da API'} />
    </div>
    <p className={mutedText}>A análise usa áudio e imagem. A chave fica no cofre deste dispositivo. Textos e imagens usam os provedores configurados na aplicação.</p>
    <ErrorMessage message={error} /><Button type="submit" variant="secondary" loading={pending}>Salvar análise de vídeos</Button>
  </form>
}

export function VideoSettings({ onDirtyChange }: { onDirtyChange: (dirty: boolean) => void }) {
  const query = useQuery({ queryKey: ['video-settings'], queryFn: () => api.get<Config>('/video-settings') })
  return <Card className="space-y-4"><div><h2 className={sectionTitle}>Business Mode · Análise de vídeos</h2><p className={mutedText}>Configurações técnicas compartilhadas entre os modos.</p></div>
    <Link className="text-xs text-primary-600 hover:underline" to="/business/company-profile">Editar perfil da empresa</Link>
    {query.isPending ? <p role="status">Carregando…</p> : query.isError ? <><ErrorMessage message="Não foi possível carregar as configurações de vídeo." /><Button onClick={() => void query.refetch()}>Tentar novamente</Button></> : <VideoSettingsForm initial={query.data} onDirtyChange={onDirtyChange} />}
  </Card>
}

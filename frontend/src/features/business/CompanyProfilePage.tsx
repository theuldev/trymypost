import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Card } from '@/components/ui/Card'
import { Button } from '@/components/ui/Button'
import { Input, Textarea, FileInput } from '@/components/ui/Input'
import { PageHeader } from '@/components/ui/PageHeader'
import { PageContent } from '@/components/ui/PageContent'
import { businessApi } from './api'
import type { CompanyProfile } from './types'
import { ErrorMessage, mutedText } from './shared'
import { useBusinessAction } from './useBusinessAction'

const emptyProfile: CompanyProfile = {
  name: '', presentation: '', products_services: '', audience: '', tone: '', differentiators: '',
  default_cta: '', website: '', primary_color: '#2563eb', secondary_color: '#0f172a', logo: null,
}

export function CompanyProfileForm({ initial }: { initial: CompanyProfile | null }) {
  const [profile, setProfile] = useState(initial || emptyProfile)
  const queryClient = useQueryClient()
  const { run, pending, error } = useBusinessAction()
  const change = (key: keyof CompanyProfile, value: string | null) => setProfile((current) => ({ ...current, [key]: value }))
  return <form className="space-y-5" onSubmit={(event) => {
    event.preventDefault()
    void run(async () => {
      await businessApi.saveProfile(profile)
      await queryClient.invalidateQueries({ queryKey: ['company-profile'] })
    }, 'Perfil da empresa salvo.')
  }}>
    <Card className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <Input id="company-name" label="Nome da empresa" required maxLength={200} value={profile.name} onChange={(value) => change('name', value)} />
        <Input id="company-site" label="Site (opcional)" type="url" maxLength={500} value={profile.website} onChange={(value) => change('website', value)} />
      </div>
      <Textarea id="company-presentation" label="Apresentação da empresa" required maxLength={8000} value={profile.presentation} onChange={(value) => change('presentation', value)} />
      <Textarea id="company-products" label="Produtos ou serviços" required maxLength={8000} value={profile.products_services} onChange={(value) => change('products_services', value)} />
      <div className="grid gap-4 sm:grid-cols-2">
        <Textarea id="company-audience" label="Público" required maxLength={8000} value={profile.audience} onChange={(value) => change('audience', value)} />
        <Textarea id="company-tone" label="Tom de voz" required maxLength={8000} value={profile.tone} onChange={(value) => change('tone', value)} placeholder="Ex.: direto, acolhedor e sem jargões" />
      </div>
      <Textarea id="company-differences" label="Diferenciais (opcional)" maxLength={8000} value={profile.differentiators} onChange={(value) => change('differentiators', value)} />
      <Input id="company-cta" label="Chamada para ação padrão" required maxLength={8000} value={profile.default_cta} onChange={(value) => change('default_cta', value)} placeholder="Ex.: Agende uma demonstração pelo nosso site" />
    </Card>
    <Card className="space-y-4">
      <h2 className="text-sm font-semibold">Identidade visual (opcional)</h2>
      <div className="grid gap-4 sm:grid-cols-2">
        <Input id="company-primary" label="Cor principal" type="color" value={profile.primary_color} onChange={(value) => change('primary_color', value)} />
        <Input id="company-secondary" label="Cor de apoio" type="color" value={profile.secondary_color} onChange={(value) => change('secondary_color', value)} />
      </div>
      <FileInput id="company-logo" label="Logo" accept="image/png,image/jpeg,image/webp" hint="PNG, JPEG ou WebP, até 2 MB. Prefira fundo transparente." onChange={(file) => {
        if (!file) return
        void run(async () => {
          if (file.size > 2 * 1024 * 1024) throw new Error('Logo acima do limite')
          const result = await new Promise<string>((resolve, reject) => {
            const reader = new FileReader()
            reader.onload = () => resolve(String(reader.result)); reader.onerror = reject; reader.readAsDataURL(file)
          })
          change('logo', result)
        })
      }} />
      {profile.logo && <div className="flex items-center gap-4"><img src={profile.logo} alt="Logo da empresa" className="h-16 max-w-40 rounded bg-surface-100 object-contain p-2" /><Button type="button" variant="ghost" onClick={() => change('logo', null)}>Remover logo</Button></div>}
      <p className={mutedText}>Cada kit guarda uma cópia do perfil e da identidade usados na criação.</p>
    </Card>
    <ErrorMessage message={error} />
    <Button type="submit" loading={pending}>Salvar perfil da empresa</Button>
  </form>
}

export function CompanyProfilePage() {
  const { data, isPending, isError, refetch } = useQuery({ queryKey: ['company-profile'], queryFn: businessApi.profile })
  return <PageContent width="narrow"><PageHeader eyebrow="Business Mode" title="Perfil da empresa" description="Configure a voz e a identidade que acompanharão seus conteúdos." />
    {isPending ? <p role="status">Carregando perfil…</p> : isError ? <><ErrorMessage message="Não foi possível carregar o perfil." /><Button onClick={() => void refetch()}>Tentar novamente</Button></> : <CompanyProfileForm initial={data ?? null} />}
  </PageContent>
}

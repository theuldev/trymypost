import { fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { makeChannel } from '../postFixtures'
import type { AiField, PostChannel } from '../types'
import { ChannelEditor } from './ChannelEditor'

vi.mock('@/platform/native', () => ({ copyText: vi.fn() }))

// No QueryClientProvider anywhere in this file: the editor must stay free of react-query hooks.
function renderEditor(channel: PostChannel, aiFields?: AiField[]) {
  render(
    <ChannelEditor channel={channel} aiFields={aiFields} onSave={vi.fn()} onChangeStatus={vi.fn()} onRemove={vi.fn()} />,
  )
  return screen.getByRole('region', { name: channel.platform === 'youtube_shorts' ? 'YouTube Shorts' : 'TikTok' })
}

const chips = (section: HTMLElement) => [...section.querySelectorAll<HTMLElement>('[data-ai-field]')]
const chipFields = (section: HTMLElement) => chips(section).map((chip) => chip.dataset.aiField)

const shorts = makeChannel('youtube_shorts', { title: 'Título da IA', description: 'Descrição da IA', hashtags: ['ia', 'short'] })

beforeEach(() => {
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

describe('ChannelEditor "Gerado por IA" chip', () => {
  it('marks only the fields listed in aiFields', () => {
    const section = renderEditor(shorts, ['title', 'hashtags'])
    expect(chipFields(section)).toEqual(['title', 'hashtags'])
    for (const chip of chips(section)) expect(chip).toHaveTextContent('Gerado por IA')
  })

  it.each([[undefined], [[]]] as const)('shows no chip when the AI wrote nothing (%j)', (aiFields) => {
    const section = renderEditor(shorts, aiFields as AiField[] | undefined)
    expect(chips(section)).toEqual([])
    expect(within(section).queryByText('Gerado por IA')).not.toBeInTheDocument()
  })

  it('puts the chip on the field it describes, for screen readers too', () => {
    const section = renderEditor(shorts, ['description'])
    expect(within(section).getByLabelText('Descrição')).toHaveAccessibleDescription(/Gerado por IA/)
    expect(within(section).getByLabelText('Título')).not.toHaveAccessibleDescription(/Gerado por IA/)
    expect(within(section).getByLabelText('Hashtags')).not.toHaveAccessibleDescription(/Gerado por IA/)
  })

  it('has no title chip on a channel without a title field', () => {
    const section = renderEditor(makeChannel('tiktok', { description: 'Legenda da IA' }), ['title', 'description'])
    expect(chipFields(section)).toEqual(['description'])
  })

  it('takes the chip off a field once it is edited, and puts it back when the text is restored', () => {
    const section = renderEditor(shorts, ['title', 'description', 'hashtags'])
    const description = within(section).getByLabelText('Descrição')

    fireEvent.change(description, { target: { value: 'Minha versão' } })
    expect(chipFields(section)).toEqual(['title', 'hashtags'])

    fireEvent.change(description, { target: { value: 'Descrição da IA' } })
    expect(chipFields(section)).toEqual(['title', 'description', 'hashtags'])
  })

  it('treats the hashtags as edited when the tags change, not when only the spacing does', () => {
    const section = renderEditor(shorts, ['hashtags'])
    const hashtags = within(section).getByLabelText('Hashtags')

    fireEvent.change(hashtags, { target: { value: '#ia   #short' } })
    expect(chipFields(section)).toEqual(['hashtags'])

    fireEvent.change(hashtags, { target: { value: '#ia #outra' } })
    expect(chipFields(section)).toEqual([])
  })

  it('is written in English too', () => {
    useUIStore.setState({ appLanguage: 'en-US' })
    const section = renderEditor(shorts, ['title'])
    expect(within(section).getByText('AI-generated')).toBeInTheDocument()
  })
})

import { fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { makeChannel } from '../postFixtures'
import type { PostChannel } from '../types'
import { ChannelEditor } from './ChannelEditor'

vi.mock('@/platform/native', () => ({ copyText: vi.fn() }))

function renderEditor(channel: PostChannel, onSave = vi.fn()) {
  render(<ChannelEditor channel={channel} onSave={onSave} onChangeStatus={vi.fn()} onRemove={vi.fn()} />)
  const section = screen.getByRole('region', { name: /./ })
  return { section, onSave }
}

const counter = (container: HTMLElement, state?: string) =>
  container.querySelector(`[data-limit-state${state ? `="${state}"` : ''}]`) as HTMLElement | null
const counters = (container: HTMLElement) => [...container.querySelectorAll<HTMLElement>('[data-limit-state]')]

beforeEach(() => {
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

describe('ChannelEditor character counters', () => {
  it('counts the TikTok caption, description and hashtags together, against 2,200', () => {
    const { section } = renderEditor(makeChannel('tiktok', { description: 'a'.repeat(812), hashtags: [] }))
    expect(counters(section)).toHaveLength(1)
    expect(counters(section)[0]).toHaveTextContent('812 / 2.200')
    expect(counters(section)[0]).toHaveAttribute('data-limit-state', 'ok')

    fireEvent.change(within(section).getByLabelText('Hashtags'), { target: { value: '#um #dois' } })
    // 812 + a newline + "#um #dois"
    expect(counters(section)[0]).toHaveTextContent('822 / 2.200')
  })

  it('shows English numbers in English', () => {
    useUIStore.setState({ appLanguage: 'en-US' })
    const { section } = renderEditor(makeChannel('tiktok', { description: 'abc' }))
    expect(counters(section)[0]).toHaveTextContent('3 / 2,200')
  })

  it('is neutral below 90%, a warning from 90%, and in danger over the limit', () => {
    const { section } = renderEditor(makeChannel('tiktok', { description: 'a'.repeat(100) }))
    const field = within(section).getByLabelText('Descrição')

    expect(counter(section)).toHaveAttribute('data-limit-state', 'ok')
    expect(counter(section)).toHaveClass('text-ink-muted')

    fireEvent.change(field, { target: { value: 'a'.repeat(1980) } })
    expect(counter(section)).toHaveAttribute('data-limit-state', 'near')
    expect(counter(section)).toHaveClass('text-amber-700')

    fireEvent.change(field, { target: { value: 'a'.repeat(2200) } })
    expect(counter(section)).toHaveAttribute('data-limit-state', 'near')

    fireEvent.change(field, { target: { value: 'a'.repeat(2201) } })
    expect(counter(section)).toHaveAttribute('data-limit-state', 'over')
    expect(counter(section)).toHaveClass('text-red-700')
  })

  it('describes the count to assistive technology and ties it to the field', () => {
    const { section } = renderEditor(makeChannel('tiktok', { description: 'a'.repeat(2300) }))
    const field = within(section).getByLabelText('Descrição')
    const describedBy = field.getAttribute('aria-describedby') ?? ''
    expect(describedBy).not.toBe('')

    const description = document.getElementById(describedBy)
    expect(description).toHaveTextContent('2.300 de 2.200 caracteres.')
    expect(description).toHaveTextContent('Acima do limite.')
    expect(description).toHaveTextContent('Inclui as hashtags.')
    expect(description).toHaveTextContent('É só um aviso: você pode salvar assim.')
    expect(description).toHaveClass('sr-only')
    // The visible compact text is not read twice.
    expect(counter(section)).toHaveAttribute('aria-hidden', 'true')
  })

  it('never blocks saving, even far over the limit', () => {
    const { section, onSave } = renderEditor(makeChannel('tiktok', { description: 'curta' }))
    fireEvent.change(within(section).getByLabelText('Descrição'), { target: { value: 'a'.repeat(5000) } })

    expect(counter(section)).toHaveAttribute('data-limit-state', 'over')
    const save = within(section).getByRole('button', { name: 'Salvar canal' })
    expect(save).toBeEnabled()
    fireEvent.click(save)
    expect(onSave).toHaveBeenCalledWith({ description: 'a'.repeat(5000) }, expect.any(Function))
    expect(within(section).getByLabelText('Descrição')).not.toHaveAttribute('maxlength')
    expect(within(section).getByLabelText('Descrição')).toHaveAttribute('aria-invalid', 'false')
  })

  it('counts Instagram Reels distinct hashtags against 30, and the caption against 2,200', () => {
    const tags = Array.from({ length: 31 }, (_, index) => `tag${index}`)
    const { section } = renderEditor(makeChannel('instagram_reels', { description: 'Texto', hashtags: tags }))

    const [caption, hashtags] = counters(section)
    expect(caption).toHaveTextContent(/\d+ \/ 2\.200/)
    expect(hashtags).toHaveTextContent('31 / 30')
    expect(hashtags).toHaveAttribute('data-limit-state', 'over')
    expect(counters(section)).toHaveLength(2)

    const described = document.getElementById(within(section).getByLabelText('Hashtags').getAttribute('aria-describedby') ?? '')
    expect(described).toHaveTextContent('31 de 30 hashtags.')
  })

  it('counts a hashtag typed in the description once, together with the hashtag field', () => {
    const { section } = renderEditor(makeChannel('instagram_reels', { description: 'Receita #dica', hashtags: ['dica', 'rapido'] }))
    expect(counters(section)[1]).toHaveTextContent('2 / 30')
  })

  it('counts a YouTube title against 100 characters and the description against 5,000 bytes', () => {
    const { section } = renderEditor(makeChannel('youtube', { title: 'Título', description: 'ação' }))
    const [title, description] = counters(section)
    expect(title).toHaveTextContent('6 / 100')
    // "ação" is 4 characters but 6 bytes in UTF-8.
    expect(description).toHaveTextContent('6 / 5.000')
    expect(counters(section)).toHaveLength(2)

    const described = document.getElementById(within(section).getByLabelText('Descrição').getAttribute('aria-describedby') ?? '')
    expect(described).toHaveTextContent('6 de 5.000 bytes.')

    fireEvent.change(within(section).getByLabelText('Título'), { target: { value: 't'.repeat(101) } })
    expect(counters(section)[0]).toHaveAttribute('data-limit-state', 'over')
    expect(within(section).getByRole('button', { name: 'Salvar canal' })).toBeEnabled()
  })

  it('shows the unconfirmed YouTube Shorts description limit as approximate, with a "may change" note', () => {
    const { section } = renderEditor(makeChannel('youtube_shorts', { title: 'Short', description: 'texto' }))
    const [title, description] = counters(section)

    expect(title).toHaveTextContent('5 / 100')
    expect(title).not.toHaveAttribute('title')
    expect(description).toHaveTextContent('5 / ~5.000')
    expect(description).toHaveAttribute('title', 'Limite não confirmado, pode mudar.')
    const described = document.getElementById(within(section).getByLabelText('Descrição').getAttribute('aria-describedby') ?? '')
    expect(described).toHaveTextContent('Limite não confirmado, pode mudar.')
  })

  it('does not tie a field to a counter it does not have', () => {
    const { section } = renderEditor(makeChannel('tiktok'))
    expect(within(section).getByLabelText('Hashtags')).not.toHaveAttribute('aria-describedby')
    expect(within(section).queryByLabelText('Título')).not.toBeInTheDocument()
  })

  it('speaks English', () => {
    useUIStore.setState({ appLanguage: 'en-US' })
    const { section } = renderEditor(makeChannel('youtube', { title: 'x'.repeat(95), description: '' }))
    const described = document.getElementById(within(section).getByLabelText('Title').getAttribute('aria-describedby') ?? '')
    expect(described).toHaveTextContent('95 of 100 characters. Close to the limit. This is only a heads-up: you can still save.')
  })
})

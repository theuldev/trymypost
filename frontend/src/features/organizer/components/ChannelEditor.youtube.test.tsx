import { fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { makeChannel, makeYoutube } from '../postFixtures'
import type { PostChannel, PostYoutube } from '../types'
import { ChannelEditor, type ChannelEditorProps } from './ChannelEditor'

vi.mock('@/platform/native', () => ({ copyText: vi.fn() }))

const youtubeHandlers = { onPublish: vi.fn(), onCancel: vi.fn(), onRetry: vi.fn() }
const onSave = vi.fn()

// No QueryClientProvider and no Router anywhere in this file: the editor, panel included, must stay free of both.
function renderEditor(
  channel: PostChannel,
  state: Partial<PostYoutube> | null,
  extra: Partial<ChannelEditorProps> = {},
  scheduledAt: string | null = null,
) {
  render(
    <ChannelEditor
      channel={channel}
      onSave={onSave}
      onChangeStatus={vi.fn()}
      onRemove={vi.fn()}
      youtube={state === null ? undefined : { state: makeYoutube(state), scheduledAt, ...youtubeHandlers }}
      {...extra}
    />,
  )
  return screen.getByRole('region', { name: channel.platform === 'youtube' ? 'YouTube' : channel.platform === 'youtube_shorts' ? 'YouTube Shorts' : 'TikTok' })
}

const shorts = makeChannel('youtube_shorts', { title: 'Meu short', description: 'Descrição' })

beforeEach(() => {
  localStorage.clear()
  for (const mock of [...Object.values(youtubeHandlers), onSave]) mock.mockReset()
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

describe('ChannelEditor YouTube panel', () => {
  it('shows the publish button on the YouTube channel that the post block names', () => {
    const section = renderEditor(shorts, { platform: 'youtube_shorts' })
    expect(within(section).getByRole('group', { name: 'Envio ao YouTube' })).toBeInTheDocument()
    expect(within(section).getByRole('button', { name: 'Publicar no YouTube' })).toBeEnabled()
  })

  it('shows the panel on the YouTube channel of a long video', () => {
    const section = renderEditor(makeChannel('youtube', { title: 'Aula' }), { platform: 'youtube' })
    expect(within(section).getByRole('button', { name: 'Publicar no YouTube' })).toBeEnabled()
  })

  it('has no panel without the optional prop, so the plain editor stays as it was', () => {
    const section = renderEditor(shorts, null)
    expect(within(section).queryByRole('group', { name: 'Envio ao YouTube' })).not.toBeInTheDocument()
    expect(within(section).queryByRole('button', { name: 'Publicar no YouTube' })).not.toBeInTheDocument()
  })

  it('has no panel on a channel that is not a YouTube one, even when handed the block', () => {
    const section = renderEditor(makeChannel('tiktok', { description: 'Legenda' }), { platform: 'youtube_shorts' })
    expect(within(section).queryByRole('group', { name: 'Envio ao YouTube' })).not.toBeInTheDocument()
  })

  it('has no panel when the block names another channel or none', () => {
    const section = renderEditor(shorts, { platform: 'youtube' })
    expect(within(section).queryByRole('group', { name: 'Envio ao YouTube' })).not.toBeInTheDocument()
  })

  it('has no panel when the block names no channel', () => {
    const section = renderEditor(shorts, { platform: null })
    expect(within(section).queryByRole('group', { name: 'Envio ao YouTube' })).not.toBeInTheDocument()
  })

  it('hands the publish request to the caller, which owns the request', () => {
    const section = renderEditor(shorts, { platform: 'youtube_shorts' })
    fireEvent.click(within(section).getByRole('button', { name: 'Publicar no YouTube' }))
    fireEvent.click(within(section).getByRole('radio', { name: 'Não listado' }))
    fireEvent.click(within(section).getByRole('button', { name: 'Publicar agora' }))
    expect(youtubeHandlers.onPublish).toHaveBeenCalledExactlyOnceWith({ mode: 'now', privacy: 'unlisted' })
  })

  it('passes the schedule to the panel: "Agendar no horário" is on only with a time', () => {
    const section = renderEditor(shorts, { platform: 'youtube_shorts' })
    fireEvent.click(within(section).getByRole('button', { name: 'Publicar no YouTube' }))
    expect(within(section).getByRole('button', { name: 'Agendar no horário' })).toBeDisabled()
  })

  it('turns "Agendar no horário" on when the channel has a time, and asks for a scheduled upload', () => {
    const section = renderEditor(shorts, { platform: 'youtube_shorts' }, {}, '2026-12-10T21:00:00Z')
    fireEvent.click(within(section).getByRole('button', { name: 'Publicar no YouTube' }))
    fireEvent.click(within(section).getByRole('button', { name: /^Agendar no horário \(/ }))
    expect(youtubeHandlers.onPublish).toHaveBeenCalledExactlyOnceWith({ mode: 'schedule' })
  })

  it('blocks publishing while the channel has unsaved edits, and lets it go once they are saved', () => {
    const section = renderEditor(shorts, { platform: 'youtube_shorts' })
    const publish = within(section).getByRole('button', { name: 'Publicar no YouTube' })
    expect(publish).toBeEnabled()

    fireEvent.change(within(section).getByLabelText('Título'), { target: { value: 'Outro título' } })
    expect(publish).toBeDisabled()
    expect(within(section).getByText('Salve as alterações deste canal antes de publicar.')).toBeInTheDocument()

    // The caller saves, then runs `done`, which drops the drafts.
    onSave.mockImplementation((_input: unknown, done: () => void) => done())
    fireEvent.click(within(section).getByRole('button', { name: 'Salvar canal' }))
    expect(onSave).toHaveBeenCalledWith({ title: 'Outro título' }, expect.any(Function))
    expect(within(section).getByRole('button', { name: 'Publicar no YouTube' })).toBeEnabled()
  })

  it('disables the panel buttons while the editor is busy', () => {
    const section = renderEditor(shorts, { platform: 'youtube_shorts' }, { busy: true })
    expect(within(section).getByRole('button', { name: 'Publicar no YouTube' })).toBeDisabled()
  })

  it('shows the state of an upload in the channel, with the upload handlers wired', () => {
    const section = renderEditor(shorts, { platform: 'youtube_shorts', status: 'failed', error: 'youtube_unavailable' })
    fireEvent.click(within(section).getByRole('button', { name: 'Tentar de novo' }))
    fireEvent.click(within(section).getByRole('button', { name: 'Cancelar' }))
    expect(youtubeHandlers.onRetry).toHaveBeenCalledOnce()
    expect(youtubeHandlers.onCancel).toHaveBeenCalledOnce()
  })
})

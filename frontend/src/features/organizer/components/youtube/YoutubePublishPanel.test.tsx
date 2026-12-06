import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { makeYoutube } from '../../postFixtures'
import { formatDateTime } from '../../postUtils'
import type { PostYoutube } from '../../types'
import { YOUTUBE_PRIVACY_KEY, YOUTUBE_PUBLIC_CONFIRMED_KEY } from '../../youtubePrefs'
import { YoutubePublishPanel, type YoutubePublishPanelProps } from './YoutubePublishPanel'

const openWindow = vi.fn()

vi.stubGlobal('open', openWindow)

const VIDEO_URL = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'
const SCHEDULE = '2026-12-10T21:00:00Z'

const handlers = { onPublish: vi.fn(), onCancel: vi.fn(), onRetry: vi.fn() }

function renderPanel(youtube: Partial<PostYoutube> = {}, props: Partial<YoutubePublishPanelProps> = {}, router = true) {
  const ui = (
    <YoutubePublishPanel
      youtube={makeYoutube({ platform: 'youtube_shorts', ...youtube })}
      scheduledAt={null}
      {...handlers}
      {...props}
    />
  )
  return render(router ? <MemoryRouter>{ui}</MemoryRouter> : ui)
}

const panel = () => screen.getByRole('group', { name: 'Envio ao YouTube' })
const openMenu = () => fireEvent.click(screen.getByRole('button', { name: 'Publicar no YouTube' }))

beforeEach(() => {
  localStorage.clear()
  for (const mock of [...Object.values(handlers), openWindow]) mock.mockReset()
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

describe('the publish menu', () => {
  it('starts closed, and opens with the privacy choice, "Publicar agora" and "Agendar no horário"', () => {
    renderPanel()
    const button = screen.getByRole('button', { name: 'Publicar no YouTube' })
    expect(button).toBeEnabled()
    expect(button).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('button', { name: 'Publicar agora' })).not.toBeInTheDocument()

    fireEvent.click(button)
    expect(button).toHaveAttribute('aria-expanded', 'true')
    const menu = screen.getByRole('group', { name: 'Como publicar no YouTube' })
    const radios = within(menu).getAllByRole('radio').map((radio) => radio.parentElement?.textContent)
    expect(radios).toEqual(['Público', 'Não listado', 'Privado'])
    expect(within(menu).getByRole('radio', { name: 'Público' })).toBeChecked()
    expect(within(menu).getByRole('button', { name: 'Publicar agora' })).toBeEnabled()
    expect(within(menu).getByRole('button', { name: 'Agendar no horário' })).toBeInTheDocument()

    fireEvent.click(button)
    expect(screen.queryByRole('group', { name: 'Como publicar no YouTube' })).not.toBeInTheDocument()
  })

  it('disables "Agendar no horário" when there is no schedule, and says why', () => {
    renderPanel({}, { scheduledAt: null })
    openMenu()
    expect(screen.getByRole('button', { name: 'Agendar no horário' })).toBeDisabled()
    expect(screen.getByText('Defina um horário para este canal para poder agendar.')).toBeInTheDocument()
  })

  it('schedules at the set time with mode "schedule" and no privacy', () => {
    renderPanel({}, { scheduledAt: SCHEDULE })
    openMenu()
    expect(screen.getByText(`O vídeo é enviado agora como privado e o YouTube o publica em ${formatDateTime(SCHEDULE, 'pt-BR')}, mesmo com o app fechado.`)).toBeInTheDocument()
    // The label carries the date the video will go public.
    const button = screen.getByRole('button', { name: `Agendar no horário (${formatDateTime(SCHEDULE, 'pt-BR')})` })
    fireEvent.click(button)
    expect(handlers.onPublish).toHaveBeenCalledExactlyOnceWith({ mode: 'schedule' })
    expect(screen.queryByRole('group', { name: 'Como publicar no YouTube' })).not.toBeInTheDocument()
  })

  it('publishes now with the chosen privacy and remembers it for the next time', () => {
    const { unmount } = renderPanel()
    openMenu()
    fireEvent.click(screen.getByRole('radio', { name: 'Não listado' }))
    expect(localStorage.getItem(YOUTUBE_PRIVACY_KEY)).toBe('unlisted')
    fireEvent.click(screen.getByRole('button', { name: 'Publicar agora' }))
    expect(handlers.onPublish).toHaveBeenCalledExactlyOnceWith({ mode: 'now', privacy: 'unlisted' })
    // Not public: nothing to confirm.
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    unmount()

    renderPanel()
    openMenu()
    expect(screen.getByRole('radio', { name: 'Não listado' })).toBeChecked()
    expect(screen.getByRole('radio', { name: 'Público' })).not.toBeChecked()
  })

  it('starts from the privacy saved earlier, and from "Público" when the saved value is not one of the three', () => {
    localStorage.setItem(YOUTUBE_PRIVACY_KEY, 'private')
    const { unmount } = renderPanel()
    openMenu()
    expect(screen.getByRole('radio', { name: 'Privado' })).toBeChecked()
    unmount()

    localStorage.setItem(YOUTUBE_PRIVACY_KEY, 'everyone')
    renderPanel()
    openMenu()
    expect(screen.getByRole('radio', { name: 'Público' })).toBeChecked()
  })
})

describe('the first public upload', () => {
  it('asks once before publishing as public; cancelling sends nothing', () => {
    renderPanel()
    openMenu()
    fireEvent.click(screen.getByRole('button', { name: 'Publicar agora' }))

    const dialog = screen.getByRole('dialog', { name: 'Publicar como público?' })
    expect(within(dialog).getByText(/visível para qualquer pessoa no YouTube/)).toBeInTheDocument()
    expect(handlers.onPublish).not.toHaveBeenCalled()

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(handlers.onPublish).not.toHaveBeenCalled()
    expect(localStorage.getItem(YOUTUBE_PUBLIC_CONFIRMED_KEY)).toBeNull()
  })

  it('publishes after the confirmation, and never asks again', () => {
    const { unmount } = renderPanel()
    openMenu()
    fireEvent.click(screen.getByRole('button', { name: 'Publicar agora' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Publicar como público' }))

    expect(handlers.onPublish).toHaveBeenCalledExactlyOnceWith({ mode: 'now', privacy: 'public' })
    expect(localStorage.getItem(YOUTUBE_PUBLIC_CONFIRMED_KEY)).toBe('1')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    unmount()

    handlers.onPublish.mockReset()
    renderPanel()
    openMenu()
    fireEvent.click(screen.getByRole('button', { name: 'Publicar agora' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(handlers.onPublish).toHaveBeenCalledExactlyOnceWith({ mode: 'now', privacy: 'public' })
  })

  it('does not ask for a private or unlisted video', () => {
    renderPanel()
    openMenu()
    fireEvent.click(screen.getByRole('radio', { name: 'Privado' }))
    fireEvent.click(screen.getByRole('button', { name: 'Publicar agora' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(handlers.onPublish).toHaveBeenCalledExactlyOnceWith({ mode: 'now', privacy: 'private' })
    expect(localStorage.getItem(YOUTUBE_PUBLIC_CONFIRMED_KEY)).toBeNull()
  })
})

describe('what stops a publish', () => {
  it('disables the button and links to the settings when YouTube is not connected', () => {
    renderPanel({ connection: 'not_connected' })
    const button = screen.getByRole('button', { name: 'Publicar no YouTube' })
    expect(button).toBeDisabled()
    expect(within(panel()).getByText('Conecte o YouTube nas configurações para publicar.')).toBeInTheDocument()
    expect(button).toHaveAccessibleDescription(/Conecte o YouTube nas configurações/)
    expect(within(panel()).getByRole('link', { name: 'Abrir as configurações' })).toHaveAttribute('href', '/settings/organizer')
    fireEvent.click(button)
    expect(screen.queryByRole('group', { name: 'Como publicar no YouTube' })).not.toBeInTheDocument()
  })

  it('asks to reconnect when Google refused the saved access', () => {
    renderPanel({ connection: 'needs_reconnect' })
    expect(screen.getByRole('button', { name: 'Publicar no YouTube' })).toBeDisabled()
    expect(screen.getByText('O Google recusou o acesso ao YouTube. Reconecte nas configurações para publicar.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Abrir as configurações' })).toBeInTheDocument()
  })

  it('still renders, without the link, outside a router', () => {
    renderPanel({ connection: 'not_connected' }, {}, false)
    expect(screen.getByText('Conecte o YouTube nas configurações para publicar.')).toBeInTheDocument()
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
  })

  it.each([
    ['youtube_title_required', 'Escreva o título do YouTube antes de publicar.'],
    ['youtube_title_too_long', 'O título do YouTube passa de 100 caracteres.'],
    ['youtube_description_too_long', 'A descrição, com as hashtags, passa de 5.000 bytes, o limite do YouTube.'],
    ['youtube_invalid_characters', 'O YouTube não aceita os caracteres < e > no título nem na descrição.'],
    ['youtube_no_file', 'Este post não está ligado a um vídeo do Drive para enviar ao YouTube.'],
    ['youtube_file_too_large', 'O vídeo passa de 2 GB, o limite para enviar ao YouTube por aqui.'],
    ['youtube_invalid_platform', 'Só os canais YouTube e YouTube Shorts publicam direto no YouTube.'],
  ] as const)('shows why a post that is not eligible (%s) cannot be published', (reason, text) => {
    renderPanel({ eligible: false, ineligible_reason: reason })
    expect(screen.getByRole('button', { name: 'Publicar no YouTube' })).toBeDisabled()
    expect(screen.getByText(text)).toBeInTheDocument()
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
  })

  it('waits for the unsaved edits of the channel, because the server publishes the saved text', () => {
    renderPanel({}, { unsaved: true })
    expect(screen.getByRole('button', { name: 'Publicar no YouTube' })).toBeDisabled()
    expect(screen.getByText('Salve as alterações deste canal antes de publicar.')).toBeInTheDocument()
  })

  it('disables every button while another request runs', () => {
    renderPanel({}, { busy: true })
    expect(screen.getByRole('button', { name: 'Publicar no YouTube' })).toBeDisabled()
  })
})

describe('an upload that is running', () => {
  it('shows the queue with a Cancel button that cancels', () => {
    renderPanel({ status: 'queued' })
    expect(within(panel()).getByRole('status')).toHaveTextContent('Na fila para enviar ao YouTube…')
    expect(screen.queryByRole('button', { name: 'Publicar no YouTube' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(handlers.onCancel).toHaveBeenCalledOnce()
  })

  it('shows "Enviando… 42%" with a progress bar, and no Cancel (the server refuses it)', () => {
    renderPanel({ status: 'uploading', bytes_sent: 42_000_000, bytes_total: 100_000_000 })
    expect(screen.getByText('Enviando… 42%')).toBeInTheDocument()
    const bar = screen.getByRole('progressbar')
    expect(bar).toHaveAttribute('aria-valuenow', '42')
    expect(bar).toHaveAttribute('aria-valuemin', '0')
    expect(bar).toHaveAttribute('aria-valuemax', '100')
    expect(screen.queryByRole('button', { name: 'Cancelar' })).not.toBeInTheDocument()
  })

  it('says "Finalizando o envio…" instead of 100% once every byte is recorded as sent, since the last chunk may be in flight', () => {
    renderPanel({ status: 'uploading', bytes_sent: 100_000_000, bytes_total: 100_000_000 })
    expect(screen.getByText('Finalizando o envio…')).toBeInTheDocument()
    expect(screen.queryByText(/100%/)).not.toBeInTheDocument()
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Cancelar' })).not.toBeInTheDocument()
  })

  it('still shows 99% while one byte is missing', () => {
    renderPanel({ status: 'uploading', bytes_sent: 99_999_999, bytes_total: 100_000_000 })
    expect(screen.getByText('Enviando… 99%')).toBeInTheDocument()
    expect(screen.queryByText('Finalizando o envio…')).not.toBeInTheDocument()
  })

  it('does not invent a percentage while the size is unknown', () => {
    renderPanel({ status: 'uploading', bytes_sent: 0, bytes_total: null })
    expect(screen.getByText('Enviando…')).toBeInTheDocument()
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  })

  it('says a queued job that has an error is trying again, without showing the error as a failure', () => {
    renderPanel({ status: 'queued', error: 'youtube_unavailable' })
    expect(screen.getByText('Na fila, tentando de novo')).toBeInTheDocument()
    expect(screen.queryByText('Na fila para enviar ao YouTube…')).not.toBeInTheDocument()
    expect(screen.queryByText(/indisponível/)).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    // It can still be cancelled while it waits.
    expect(screen.getByRole('button', { name: 'Cancelar' })).toBeEnabled()
  })

  it.each(['youtube_title_required', 'youtube_schedule_in_past', 'youtube_file_missing', 'a_code_from_a_newer_version'])(
    'does not print the stored code (%s) of a job that is only waiting in the queue',
    (error) => {
      renderPanel({ status: 'queued', error })
      expect(screen.getByText('Na fila, tentando de novo')).toBeInTheDocument()
      expect(screen.getByRole('status')).not.toHaveTextContent(error)
      expect(screen.getByRole('status').textContent).toBe('Na fila, tentando de novo')
    },
  )

  it('shows no error line for a job that is uploading', () => {
    renderPanel({ status: 'uploading', bytes_sent: 1, bytes_total: 10, error: 'youtube_unavailable' })
    expect(screen.getByText('Enviando… 10%')).toBeInTheDocument()
    expect(screen.queryByText(/indisponível/)).not.toBeInTheDocument()
  })

  it('explains a queue that waits for the reconnection, and a quota wait', () => {
    renderPanel({ status: 'queued', connection: 'needs_reconnect', error: 'youtube_quota_exceeded' })
    expect(screen.getByText('Na fila, tentando de novo')).toBeInTheDocument()
    expect(screen.getByText('O envio espera você reconectar o YouTube nas configurações.')).toBeInTheDocument()
    expect(screen.getByText(/limite diário de envios do YouTube acabou/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Abrir as configurações' })).toBeInTheDocument()
  })
})

describe('a video that is on YouTube', () => {
  it('says it was published, shows the visibility and opens the video in the system browser', async () => {
    renderPanel({ status: 'published', video_id: 'dQw4w9WgXcQ', video_url: VIDEO_URL, privacy: 'unlisted' })
    expect(screen.getByText('Publicado no YouTube')).toBeInTheDocument()
    expect(screen.getByText('Visibilidade: Não listado')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Publicar no YouTube' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Abrir no YouTube' }))
    await waitFor(() => expect(openWindow).toHaveBeenCalledWith(VIDEO_URL, '_blank', 'noopener,noreferrer'))
  })

  it('says "Agendado no YouTube para ..." while the publish time has not come', () => {
    const publishAt = new Date(Date.now() + 3 * 86_400_000).toISOString()
    renderPanel({ status: 'published', video_id: 'dQw4w9WgXcQ', video_url: VIDEO_URL, privacy: 'private', publish_at: publishAt })
    expect(screen.getByText(`Agendado no YouTube para ${formatDateTime(publishAt, 'pt-BR')}`)).toBeInTheDocument()
    expect(screen.queryByText('Publicado no YouTube')).not.toBeInTheDocument()
    expect(screen.getByText('Visibilidade: Privado')).toBeInTheDocument()
  })

  it('says "Publicado" once the scheduled time is behind us', () => {
    const publishAt = new Date(Date.now() - 86_400_000).toISOString()
    renderPanel({ status: 'published', video_id: 'dQw4w9WgXcQ', video_url: VIDEO_URL, privacy: 'public', publish_at: publishAt })
    expect(screen.getByText('Publicado no YouTube')).toBeInTheDocument()
  })

  it.each([
    ['another host', 'https://evil.example/watch?v=dQw4w9WgXcQ'],
    ['user info', 'https://www.youtube.com@evil.example/watch?v=dQw4w9WgXcQ'],
    ['plain http', 'http://www.youtube.com/watch?v=dQw4w9WgXcQ'],
    ['no link at all', null],
  ])('offers no link when the address is not a YouTube video (%s)', (_name, url) => {
    renderPanel({ status: 'published', video_id: 'dQw4w9WgXcQ', video_url: url })
    expect(screen.getByText('Publicado no YouTube')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Abrir no YouTube' })).not.toBeInTheDocument()
  })

  it('has no way to undo or publish again', () => {
    renderPanel({ status: 'published', video_id: 'dQw4w9WgXcQ', video_url: VIDEO_URL, privacy: 'public' })
    expect(screen.queryByRole('button', { name: /Desfazer|Tentar de novo|Publicar/ })).not.toBeInTheDocument()
  })

  it('reports a link that cannot be opened', async () => {
    openWindow.mockImplementation(() => {
      throw new Error('no browser')
    })
    renderPanel({ status: 'published', video_id: 'dQw4w9WgXcQ', video_url: VIDEO_URL, privacy: 'public' })
    fireEvent.click(screen.getByRole('button', { name: 'Abrir no YouTube' }))
    await waitFor(() => expect(useUIStore.getState().toasts.map((toast) => toast.message)).toContain('Não foi possível abrir o YouTube.'))
  })
})

describe('an upload that failed', () => {
  it('shows the error with "Tentar de novo" and "Cancelar"', () => {
    renderPanel({ status: 'failed', error: 'youtube_rejected' })
    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent('Não foi possível enviar ao YouTube')
    expect(alert).toHaveTextContent('O YouTube recusou o vídeo ou os textos.')
    fireEvent.click(within(alert).getByRole('button', { name: 'Tentar de novo' }))
    expect(handlers.onRetry).toHaveBeenCalledOnce()
    fireEvent.click(within(alert).getByRole('button', { name: 'Cancelar' }))
    expect(handlers.onCancel).toHaveBeenCalledOnce()
  })

  it.each([
    ['youtube_title_required', 'Escreva o título do YouTube antes de publicar.'],
    ['youtube_schedule_in_past', 'O horário precisa estar pelo menos 2 minutos no futuro.'],
    ['youtube_file_missing', 'O vídeo não está mais no Drive.'],
    ['youtube_no_file', 'Este post não está ligado a um vídeo do Drive para enviar ao YouTube.'],
    ['youtube_description_too_long', 'A descrição, com as hashtags, passa de 5.000 bytes, o limite do YouTube.'],
  ])('says in words a failure whose stored code is a validation one (%s)', (error, text) => {
    renderPanel({ status: 'failed', error })
    expect(screen.getByRole('alert')).toHaveTextContent(text)
    expect(screen.getByRole('alert')).not.toHaveTextContent(error)
  })

  it('falls back to a generic text for a code this version does not know', () => {
    renderPanel({ status: 'failed', error: 'a_code_from_a_newer_version' })
    expect(screen.getByRole('alert')).toHaveTextContent('Não foi possível concluir o envio ao YouTube. Tente de novo.')
  })

  it('shows the file size limit with the same words as the refusal', () => {
    renderPanel({ status: 'failed', error: 'youtube_file_too_large' })
    expect(screen.getByRole('alert')).toHaveTextContent('O vídeo passa de 2 GB')
  })
})

describe('an upload whose outcome is unknown', () => {
  it('says the app does not resend on its own, and only retries after the person checked', () => {
    renderPanel({ status: 'unknown', error: 'youtube_outcome_unknown' })
    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent('Não foi possível confirmar o envio. Confira no YouTube Studio antes de tentar de novo; o app não reenvia sozinho.')
    expect(within(alert).queryByRole('button', { name: 'Cancelar' })).not.toBeInTheDocument()
    expect(handlers.onRetry).not.toHaveBeenCalled()
    fireEvent.click(within(alert).getByRole('button', { name: 'Já conferi, tentar de novo' }))
    expect(handlers.onRetry).toHaveBeenCalledOnce()
  })
})

describe('in English', () => {
  beforeEach(() => useUIStore.setState({ appLanguage: 'en-US' }))

  it('words the menu, the progress and the unknown outcome', () => {
    const { unmount } = renderPanel({}, { scheduledAt: SCHEDULE })
    fireEvent.click(screen.getByRole('button', { name: 'Publish to YouTube' }))
    expect(screen.getByRole('radio', { name: 'Unlisted' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Publish now' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: `Schedule at the set time (${formatDateTime(SCHEDULE, 'en-US')})` })).toBeEnabled()
    unmount()

    const second = renderPanel({ status: 'uploading', bytes_sent: 1, bytes_total: 4 })
    expect(screen.getByText('Uploading… 25%')).toBeInTheDocument()
    second.unmount()

    renderPanel({ status: 'unknown' })
    expect(screen.getByRole('alert')).toHaveTextContent('We could not confirm the upload. Check YouTube Studio before trying again; the app does not resend on its own.')
  })
})

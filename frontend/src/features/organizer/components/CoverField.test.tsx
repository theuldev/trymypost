import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useUIStore } from '@/store'
import { makePost } from '../postFixtures'
import { CoverField } from './CoverField'

vi.mock('./PostThumbnail', () => ({ PostThumbnail: () => <span data-testid="stored-cover" /> }))

const file = (name = 'capa.webp', type = 'image/webp', size = 2048) => {
  const picture = new File(['x'], name, { type })
  Object.defineProperty(picture, 'size', { value: size })
  return picture
}
const input = () => document.querySelector<HTMLInputElement>('input[type="file"]') as HTMLInputElement

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => 'blob:preview')
  URL.revokeObjectURL = vi.fn()
  useUIStore.setState({ appLanguage: 'pt-BR', toasts: [] })
})

describe('CoverField', () => {
  it('offers to choose an image when there is none, and reports a usable file', () => {
    const onFile = vi.fn()
    render(<CoverField label="Capa" onFile={onFile} />)

    expect(screen.getByRole('button', { name: 'Escolher imagem' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Remover' })).not.toBeInTheDocument()
    const picked = file()
    fireEvent.change(input(), { target: { files: [picked] } })

    expect(onFile).toHaveBeenCalledWith(picked)
  })

  it('accepts a dropped image and refuses a dropped file that is not one', () => {
    const onFile = vi.fn()
    const { container } = render(<CoverField label="Capa" onFile={onFile} />)
    const zone = container.querySelector('[class*="border-dashed"]') as HTMLElement

    fireEvent.drop(zone, { dataTransfer: { files: [file('nota.txt', 'text/plain')] } })
    expect(onFile).not.toHaveBeenCalled()
    expect(screen.getByRole('alert')).toHaveTextContent('Escolha uma imagem')

    const dropped = file('solta.png', 'image/png')
    fireEvent.drop(zone, { dataTransfer: { files: [dropped] } })
    expect(onFile).toHaveBeenCalledWith(dropped)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('previews the chosen file and frees its blob URL when it goes away', () => {
    const { rerender } = render(<CoverField label="Capa" file={file()} onFile={vi.fn()} onClearFile={vi.fn()} />)

    expect(screen.getByAltText('Prévia da capa')).toHaveAttribute('src', 'blob:preview')
    expect(screen.getByText('capa.webp')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Trocar' })).toBeInTheDocument()

    rerender(<CoverField label="Capa" file={null} onFile={vi.fn()} onClearFile={vi.fn()} />)
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:preview')
  })

  it('shows the stored cover of a post and removes it only when asked', () => {
    const onRemoveStored = vi.fn()
    const post = makePost({ has_cover: true, has_thumbnail: true, thumbnail_version: '2026-12-06T10:00:00Z' })
    render(<CoverField label="Capa" post={post} onFile={vi.fn()} onRemoveStored={onRemoveStored} />)

    expect(screen.getByTestId('stored-cover')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Remover' }))
    expect(onRemoveStored).toHaveBeenCalledTimes(1)
  })

  it('does not offer to remove a Drive thumbnail, which is not a cover', () => {
    const post = makePost({ has_cover: false, has_thumbnail: true })
    render(<CoverField label="Capa" post={post} onFile={vi.fn()} onRemoveStored={vi.fn()} />)

    expect(screen.queryByRole('button', { name: 'Remover' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Escolher imagem' })).toBeInTheDocument()
  })

  it('is inert while busy and can hide the picture', () => {
    const onFile = vi.fn()
    render(<CoverField label="Capa" onFile={onFile} busy compact />)

    expect(screen.getByRole('button', { name: 'Escolher imagem' })).toBeDisabled()
    expect(input()).toBeDisabled()
    expect(document.querySelector('img')).toBeNull()
  })
})

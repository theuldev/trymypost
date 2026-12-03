import { describe, expect, it, vi, afterEach } from 'vitest'
import { prepareBackground } from './image'

afterEach(() => vi.unstubAllGlobals())
describe('background import', () => {
  it('rejects oversized files before allocating a bitmap', async () => {
    const file = new File(['x'], 'big.png', { type: 'image/png' })
    Object.defineProperty(file, 'size', { value: 15 * 1024 * 1024 + 1 })
    await expect(prepareBackground(file)).rejects.toThrow('size')
  })
  it('rejects SVG and corrupt files', async () => {
    await expect(prepareBackground(new File(['<svg/>'], 'x.svg', { type: 'image/svg+xml' }))).rejects.toThrow('format')
    await expect(prepareBackground(new File(['not png'], 'x.png', { type: 'image/png' }))).rejects.toThrow('format')
  })
  it('rejects animated PNG before decoding', async () => {
    const data = new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 0, 97, 99, 84, 76, 0, 0, 0, 0])
    await expect(prepareBackground(new File([data], 'animated.png', { type: 'image/png' }))).rejects.toThrow('animated')
  })
  it('closes decoded images that exceed the pixel limit', async () => {
    const close = vi.fn()
    vi.stubGlobal('createImageBitmap', vi.fn().mockResolvedValue({ width: 8000, height: 6000, close }))
    await expect(prepareBackground(new File([new Uint8Array([255, 216, 255, 217])], 'huge.jpg', { type: 'image/jpeg' }))).rejects.toThrow('dimensions')
    expect(close).toHaveBeenCalled()
  })
  it('preserves proportions, extracts a seed and stores only the normalized blob', async () => {
    const close = vi.fn()
    vi.stubGlobal('createImageBitmap', vi.fn().mockResolvedValue({ width: 4000, height: 2000, close }))
    const draw = vi.fn()
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({ drawImage: draw, getImageData: () => ({ data: new Uint8ClampedArray([10, 150, 60, 255]) }) } as unknown as CanvasRenderingContext2D)
    vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation(callback => callback(new Blob(['normalized'], { type: 'image/png' })))
    const image = await prepareBackground(new File([new Uint8Array([255, 216, 255, 217])], 'photo.jpg', { type: 'image/jpeg' }))
    expect(image.width).toBe(2560)
    expect(image.height).toBe(1280)
    expect(image.seed[1]).toBeGreaterThan(image.seed[0])
    expect(image.blob.type).toBe('image/png')
    expect(draw).toHaveBeenCalledWith(expect.anything(), 0, 0, 2560, 1280)
    expect(close).toHaveBeenCalled()
    vi.restoreAllMocks()
  })
})

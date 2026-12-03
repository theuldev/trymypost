import { extractSeedColor } from './palette'
import type { PreparedBackground } from './types'

export class BackgroundError extends Error {
  constructor(public code: 'size' | 'format' | 'animated' | 'dimensions' | 'decode') { super(code) }
}
function readBytes(file: Blob): Promise<ArrayBuffer> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result as ArrayBuffer)
    reader.onerror = () => reject(new BackgroundError('decode'))
    reader.readAsArrayBuffer(file)
  })
}
function validateDimensions(width: number, height: number) {
  if (width < 1 || height < 1 || width * height > 40_000_000) throw new BackgroundError('dimensions')
}
function validateContent(bytes: Uint8Array): string {
  const text = (start: number, length: number) => String.fromCharCode(...bytes.subarray(start, start + length))
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  if (bytes[0] === 255 && bytes[1] === 216 && bytes[2] === 255) {
    for (let i = 2; i + 8 < bytes.length;) {
      if (bytes[i] !== 255) break
      const marker = bytes[i + 1]!
      if (marker === 218 || marker === 217) break
      const length = view.getUint16(i + 2)
      if (length < 2) break
      if ([192, 193, 194, 195, 197, 198, 199, 201, 202, 203, 205, 206, 207].includes(marker)) validateDimensions(view.getUint16(i + 7), view.getUint16(i + 5))
      i += length + 2
    }
    return 'image/jpeg'
  }
  if (bytes.length >= 8 && bytes[0] === 137 && text(1, 7) === 'PNG\r\n\x1a\n') {
    for (let i = 8; i + 8 <= bytes.length;) {
      const length = view.getUint32(i)
      const chunk = text(i + 4, 4)
      if (chunk === 'acTL') throw new BackgroundError('animated')
      if (chunk === 'IHDR' && i + 16 <= bytes.length) validateDimensions(view.getUint32(i + 8), view.getUint32(i + 12))
      i += length + 12
    }
    return 'image/png'
  }
  if (text(0, 4) === 'RIFF' && text(8, 4) === 'WEBP') {
    for (let i = 12; i + 8 <= bytes.length;) {
      const chunk = text(i, 4), length = view.getUint32(i + 4, true)
      if (chunk === 'ANIM' || (chunk === 'VP8X' && (bytes[i + 8]! & 2))) throw new BackgroundError('animated')
      if (chunk === 'VP8X' && length >= 10 && i + 18 <= bytes.length) {
        const u24 = (offset: number) => bytes[offset]! + (bytes[offset + 1]! << 8) + (bytes[offset + 2]! << 16) + 1
        validateDimensions(u24(i + 12), u24(i + 15))
      }
      i += 8 + length + (length % 2)
    }
    return 'image/webp'
  }
  throw new BackgroundError('format')
}

export async function prepareBackground(file: File): Promise<PreparedBackground> {
  if (file.size > 15 * 1024 * 1024) throw new BackgroundError('size')
  if (!/\.(jpe?g|png|webp)$/i.test(file.name)) throw new BackgroundError('format')
  const mime = validateContent(new Uint8Array(await readBytes(file)))
  let bitmap: ImageBitmap
  try { bitmap = await createImageBitmap(new Blob([file], { type: mime }), { imageOrientation: 'from-image' }) }
  catch { throw new BackgroundError('decode') }
  try {
    validateDimensions(bitmap.width, bitmap.height)
    const ratio = Math.min(1, 2560 / Math.max(bitmap.width, bitmap.height))
    const width = Math.max(1, Math.round(bitmap.width * ratio)), height = Math.max(1, Math.round(bitmap.height * ratio))
    const canvas = document.createElement('canvas')
    canvas.width = width; canvas.height = height
    const context = canvas.getContext('2d')
    if (!context) throw new BackgroundError('decode')
    context.drawImage(bitmap, 0, 0, width, height)
    const sample = document.createElement('canvas')
    const sampleRatio = Math.min(1, 128 / Math.max(width, height))
    sample.width = Math.max(1, Math.round(width * sampleRatio)); sample.height = Math.max(1, Math.round(height * sampleRatio))
    const sampling = sample.getContext('2d')
    if (!sampling) throw new BackgroundError('decode')
    sampling.drawImage(canvas, 0, 0, sample.width, sample.height)
    const seed = extractSeedColor(sampling.getImageData(0, 0, sample.width, sample.height).data)
    // Lossless normalization strips metadata, animation and file-path dependencies.
    const blob = await new Promise<Blob>((resolve, reject) => canvas.toBlob(value => value ? resolve(value) : reject(new BackgroundError('decode')), 'image/png'))
    return { blob, name: file.name, width, height, seed }
  } finally { bitmap.close() }
}

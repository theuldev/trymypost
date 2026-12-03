import { defaultAppearance, type AppearanceRecord } from './types'

const DATABASE = 'trymypost-appearance'
function validRecord(value: unknown): value is AppearanceRecord {
  if (!value || typeof value !== 'object') return false
  const r = value as AppearanceRecord
  if (r.version !== 1 || r.algorithmVersion !== 1 || !['default', 'custom', 'none'].includes(r.background) || typeof r.adaptive !== 'boolean') return false
  if (r.background !== 'custom') return r.image === null
  const image = r.image
  return !!image && image.blob instanceof Blob && image.blob.type === 'image/png' && image.blob.size > 0 && typeof image.name === 'string' &&
    Number.isInteger(image.width) && Number.isInteger(image.height) && image.width > 0 && image.height > 0 && Math.max(image.width, image.height) <= 2560 &&
    Array.isArray(image.seed) && image.seed.length === 3 && image.seed.every(c => Number.isFinite(c) && c >= 0 && c <= 255)
}

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    if (!globalThis.indexedDB) { reject(new Error('Appearance storage unavailable')); return }
    let settled = false
    const timer = setTimeout(() => { settled = true; reject(new Error('Appearance storage timed out')) }, 4000)
    const request = indexedDB.open(DATABASE, 1)
    request.onupgradeneeded = () => { request.result.createObjectStore('preferences') }
    request.onsuccess = () => {
      clearTimeout(timer)
      if (settled) { request.result.close(); return }
      settled = true
      request.result.onversionchange = () => request.result.close()
      resolve(request.result)
    }
    request.onerror = () => { clearTimeout(timer); settled = true; reject(request.error ?? new Error('Appearance storage unavailable')) }
  })
}

async function access(mode: IDBTransactionMode, record?: AppearanceRecord): Promise<unknown> {
  const database = await open()
  try {
    return await new Promise((resolve, reject) => {
      const transaction = database.transaction('preferences', mode)
      const store = transaction.objectStore('preferences')
      const request = mode === 'readwrite' ? store.put(record, 'current') : store.get('current')
      const timer = setTimeout(() => { transaction.abort() }, 4000)
      transaction.oncomplete = () => { clearTimeout(timer); resolve(request.result) }
      transaction.onabort = transaction.onerror = () => { clearTimeout(timer); reject(transaction.error ?? new Error('Appearance storage failed')) }
    })
  } finally { database.close() }
}

export const appearanceRepository = {
  async load(): Promise<AppearanceRecord> {
    const saved = await access('readonly')
    if (saved === undefined) return defaultAppearance()
    if (!validRecord(saved)) throw new Error('Invalid appearance record')
    return saved
  },
  async save(record: AppearanceRecord): Promise<void> {
    if (!validRecord(record)) throw new Error('Invalid appearance record')
    await access('readwrite', record)
  },
}

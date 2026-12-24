// All calls to the backend go through here, so errors look the same everywhere.
const TOKEN_KEY = 'mma_token'

export const getToken = () => localStorage.getItem(TOKEN_KEY) || ''
export const setToken = (t) => (t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY))

export class ApiError extends Error {
  constructor(status, error, warnings = []) {
    super(error?.message || 'Request failed')
    this.status = status
    this.error = error || {}
    this.warnings = warnings
  }
}

export async function api(path, { method = 'GET', body, form, raw } = {}) {
  const headers = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  let payload
  if (form) payload = form
  else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  let res
  try {
    res = await fetch(`/api${path}`, { method, headers, body: payload })
  } catch {
    throw new ApiError(0, {
      message: 'Cannot reach the server',
      hint: 'Check your internet connection. A free server can take up to a minute to wake up after being idle; wait and try again.',
    })
  }
  if (res.status === 401) {
    setToken('')
    window.dispatchEvent(new Event('auth-required'))
  }
  if (!res.ok) {
    let data = {}
    try { data = await res.json() } catch { /* not JSON */ }
    const error = data.error || {
      message: typeof data.detail === 'string' ? data.detail : `Server error (${res.status})`,
      hint: res.status >= 500 ? 'The server had a problem or took too long. Press Retry.' : '',
    }
    throw new ApiError(res.status, error, data.warnings || [])
  }
  if (raw) return res
  return res.json()
}

// Audio and files need the login header, so fetch them as blobs.
// A blob URL also lets the player jump to any second.
const blobCache = new Map()
export async function blobUrl(path) {
  if (blobCache.has(path)) return blobCache.get(path)
  const res = await api(path, { raw: true })
  const url = URL.createObjectURL(await res.blob())
  blobCache.set(path, url)
  return url
}

// Where the player gets a source file's link. Shared pages (no login) use another path.
let itemUrlPath = (itemId) => `/items/${itemId}/url`
export const setItemUrlPath = (fn) => { itemUrlPath = fn }
export const itemUrl = (itemId) => itemUrlPath(itemId)

// Asks the backend for a playable link. Cloud storage gives a signed link the
// browser can use directly; local storage is fetched with the login header.
export async function mediaUrl(path) {
  const { url } = await api(path)
  return url.startsWith('/api/') ? blobUrl(url.slice(4)) : url
}

// PUT with upload progress (fetch cannot report upload progress).
function putWithProgress(url, body, headers, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('PUT', url)
    Object.entries(headers).forEach(([k, v]) => xhr.setRequestHeader(k, v))
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total)
    xhr.onload = () => resolve({ ok: xhr.status >= 200 && xhr.status < 300, status: xhr.status, text: xhr.responseText || '' })
    xhr.onerror = () => reject(new Error('network'))
    xhr.send(body)
  })
}

// Upload a file straight to cloud storage (skips the 4.5 MB limit of serverless functions).
// onProgress receives a number from 0 to 1.
export async function directUpload(sessionId, file, onProgress) {
  const start = await api(`/sessions/${sessionId}/uploads`, {
    method: 'POST', body: { filename: file.name, mime: file.type, size: file.size },
  })
  const form = new FormData()
  form.append('cacheControl', '3600')
  form.append('', file)
  let res
  try {
    res = await putWithProgress(start.upload_url, form, { 'x-upsert': 'true' }, onProgress)
  } catch {
    await api(`/items/${start.item_id}`, { method: 'DELETE' }).catch(() => {})
    throw new ApiError(0, { message: `Could not upload "${file.name}"`, hint: 'Check your internet connection and try again.' })
  }
  if (!res.ok) {
    const text = res.text
    await api(`/items/${start.item_id}`, { method: 'DELETE' }).catch(() => {})
    throw new ApiError(res.status, {
      message: `Upload of "${file.name}" was refused by storage`,
      hint: res.status === 413 || /size|large/i.test(text)
        ? 'The file is too large for the storage plan (Supabase free: 50 MB per file).'
        : 'Check the Supabase settings (URL, service key, bucket) and try again.',
      detail: text.slice(0, 300),
    })
  }
  return api(`/items/${start.item_id}/uploaded`, { method: 'POST' })
}

export async function downloadFile(path, body, fallbackName) {
  const res = await api(path, body ? { method: 'POST', body, raw: true } : { raw: true })
  const cd = res.headers.get('content-disposition') || ''
  const name = (cd.match(/filename="([^"]+)"/) || [])[1] || fallbackName
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 5000)
}

export function fmtTime(sec) {
  if (sec == null) return ''
  const s = Math.floor(sec)
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const ss = String(s % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${ss}` : `${m}:${ss}`
}

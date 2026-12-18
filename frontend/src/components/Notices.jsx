import React, { createContext, useCallback, useContext, useState } from 'react'

// ---------- Toast notifications (errors stay until closed) ----------
const NotifyContext = createContext(null)
export const useNotify = () => useContext(NotifyContext)

let nextId = 1

export function NotifyProvider({ children }) {
  const [toasts, setToasts] = useState([])
  const close = useCallback((id) => setToasts((t) => t.filter((x) => x.id !== id)), [])
  const push = useCallback((toast, ms) => {
    const id = nextId++
    setToasts((t) => [...t.slice(-4), { ...toast, id }])
    if (ms) setTimeout(() => close(id), ms)
  }, [close])

  const notify = {
    ok: (message) => push({ type: 'ok', message }, 3000),
    warn: (warnings) => (warnings || []).forEach((w) => push({ type: 'warn', message: 'Warning', hint: w }, 15000)),
    // Accepts an ApiError: shows what went wrong and what to do about it.
    error: (e) => {
      const err = e?.error || { message: e?.message || 'Something went wrong' }
      push({ type: 'error', message: err.message, detail: err.detail, hint: err.hint })
      if (e?.warnings?.length) notify.warn(e.warnings)
    },
  }

  return (
    <NotifyContext.Provider value={notify}>
      {children}
      <div className="toasts">
        {toasts.map((t) => (
          <div key={t.id} className={`toast toast-${t.type}`}>
            <button className="toast-x" onClick={() => close(t.id)} aria-label="Close">×</button>
            <strong>{t.type === 'error' ? '⚠ ' : t.type === 'warn' ? '⚠ ' : '✓ '}{t.message}</strong>
            {t.hint && <p>{t.hint}</p>}
            {t.detail && <details><summary>Technical details</summary><code>{t.detail}</code></details>}
          </div>
        ))}
      </div>
    </NotifyContext.Provider>
  )
}

// ---------- Inline error box with an optional Retry button ----------
export function ErrorBox({ error, onRetry }) {
  if (!error) return null
  return (
    <div className="errorbox">
      <strong>⚠ {error.message || 'Failed'}</strong>
      {error.hint && <p>{error.hint}</p>}
      {error.detail && <details><summary>Technical details</summary><code>{error.detail}</code></details>}
      {onRetry && <button className="btn btn-small" onClick={onRetry}>↻ Retry</button>}
    </div>
  )
}

export function Warnings({ items }) {
  if (!items?.length) return null
  return (
    <ul className="warnings">
      {items.map((w, i) => <li key={i}>⚠ {w}</li>)}
    </ul>
  )
}

// ---------- Provider status banner (from /api/health) ----------
const NAMES = {
  gemini: 'Gemini', groq: 'Groq', elevenlabs: 'ElevenLabs', ffmpeg: 'ffmpeg',
  database: 'Database', storage: 'File storage', security: 'Security',
}

export function StatusBanner({ health, onRecheck, checking }) {
  const [open, setOpen] = useState(true)
  if (!health) return null
  const bad = Object.entries(health).filter(([, v]) => v.ok === false)
  if (!bad.length) {
    return (
      <div className="banner banner-ok">
        ✓ All AI services are connected.
        <button className="link" onClick={onRecheck} disabled={checking}>{checking ? 'Checking…' : 'Check again'}</button>
      </div>
    )
  }
  return (
    <div className="banner banner-warn">
      <div className="banner-head">
        <strong>⚠ {bad.length} service{bad.length > 1 ? 's need' : ' needs'} attention: {bad.map(([k]) => NAMES[k] || k).join(', ')}</strong>
        <span>
          <button className="link" onClick={() => setOpen(!open)}>{open ? 'Hide' : 'Show'} details</button>
          <button className="link" onClick={onRecheck} disabled={checking}>{checking ? 'Checking…' : 'Check again'}</button>
        </span>
      </div>
      {open && bad.map(([k, v]) => (
        <div key={k} className="banner-item">
          <b>{NAMES[k] || k}</b>
          {v.problems.map((p, i) => (
            <div key={i}>
              {p.message}{p.hint ? ` — ${p.hint}` : ''}
              {p.detail && <details><summary>Technical details</summary><code>{p.detail}</code></details>}
            </div>
          ))}
          {v.affects && <div className="muted">Effect: {v.affects}</div>}
        </div>
      ))}
    </div>
  )
}

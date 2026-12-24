import React, { createContext, useCallback, useContext, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { AlertTriangle, CheckCircle2, ChevronDown, MinusCircle, RefreshCw, X, XCircle } from 'lucide-react'
import { EASE } from '../motion'

// ---------- Toast notifications (errors stay until closed) ----------
const NotifyContext = createContext(null)
export const useNotify = () => useContext(NotifyContext)

let nextId = 1
const TOAST_ICON = { ok: CheckCircle2, warn: AlertTriangle, error: XCircle }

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
    // Good news from the server, such as "the saved result was reused".
    note: (notes) => (notes || []).forEach((n) => push({ type: 'ok', message: 'Saved result used', hint: n }, 5000)),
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
      <div className="toasts" role="status" aria-live="polite">
        <AnimatePresence initial={false}>
          {toasts.map((t) => {
            const Icon = TOAST_ICON[t.type]
            return (
              <motion.div key={t.id} layout className={`toast toast-${t.type}`}
                initial={{ opacity: 0, x: 40, scale: 0.95 }} animate={{ opacity: 1, x: 0, scale: 1 }}
                exit={{ opacity: 0, x: 40, scale: 0.95, transition: { duration: 0.2 } }}
                transition={{ duration: 0.45, ease: EASE }}>
                <span className="toast-icon"><Icon size={18} /></span>
                <div className="toast-body">
                  <strong>{t.message}</strong>
                  {t.hint && <p>{t.hint}</p>}
                  {t.detail && <details><summary>Technical details</summary><code>{t.detail}</code></details>}
                </div>
                <button className="toast-x" onClick={() => close(t.id)} aria-label="Close"><X size={15} /></button>
              </motion.div>
            )
          })}
        </AnimatePresence>
      </div>
    </NotifyContext.Provider>
  )
}

// ---------- Inline error box with an optional Retry button ----------
export function ErrorBox({ error, onRetry }) {
  if (!error) return null
  return (
    <motion.div className="errorbox" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4, ease: EASE }}>
      <strong><XCircle size={16} /> {error.message || 'Failed'}</strong>
      {error.hint && <p>{error.hint}</p>}
      {error.detail && <details><summary>Technical details</summary><code>{error.detail}</code></details>}
      {onRetry && <button className="btn btn-small btn-light" onClick={onRetry}><RefreshCw size={14} /> Retry</button>}
    </motion.div>
  )
}

export function Warnings({ items }) {
  if (!items?.length) return null
  return (
    <ul className="warnings">
      {items.map((w, i) => <li key={i}><AlertTriangle size={14} /> <span>{w}</span></li>)}
    </ul>
  )
}

// ---------- Provider status panel (from /api/health) ----------
const NAMES = {
  gemini: 'Gemini', groq: 'Groq', elevenlabs: 'ElevenLabs', ffmpeg: 'ffmpeg',
  database: 'Database', storage: 'File storage', security: 'Security', usage: 'Daily limit',
  openrouter: 'OpenRouter (backup)',
}

export function StatusBanner({ health, onRecheck, checking, open, setOpen }) {
  if (!health) return null
  const bad = Object.entries(health).filter(([, v]) => v.ok === false)
  return (
    <AnimatePresence initial={false}>
      {(bad.length > 0 || open) && (
        <motion.div className={`banner ${bad.length ? 'banner-warn' : 'banner-ok'}`}
          initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} exit={{ opacity: 0, height: 0 }}
          transition={{ duration: 0.4, ease: EASE }}>
          <div className="banner-inner">
            <div className="banner-head">
              {bad.length
                ? <strong><AlertTriangle size={17} /> {bad.length} service{bad.length > 1 ? 's need' : ' needs'} attention: {bad.map(([k]) => NAMES[k] || k).join(', ')}</strong>
                : <strong><CheckCircle2 size={17} /> All AI services are connected.</strong>}
              <span className="banner-actions">
                <button className="link" onClick={onRecheck} disabled={checking}>
                  <RefreshCw size={14} className={checking ? 'spin' : ''} /> {checking ? 'Checking…' : 'Check again'}
                </button>
                {setOpen && <button className="link" onClick={() => setOpen(!open)}>
                  <ChevronDown size={14} style={{ transform: open ? 'rotate(180deg)' : 'none', transition: 'transform .3s' }} /> {open ? 'Hide' : 'Details'}
                </button>}
              </span>
            </div>
            {open && (
              <div className="banner-grid">
                {Object.entries(health).map(([k, v]) => (
                  <div key={k} className={`svc ${v.ok === false ? 'svc-bad' : v.ok == null ? 'svc-off' : 'svc-ok'}`}>
                    <b>{v.ok === false ? <XCircle size={14} /> : v.ok == null ? <MinusCircle size={14} /> : <CheckCircle2 size={14} />} {NAMES[k] || k}</b>
                    {v.ok == null && v.affects && <div className="muted small">{v.affects}</div>}
                    {k === 'usage' && v.limit > 0 && <div className="muted small">{v.used} of {v.limit} AI requests today</div>}
                    {(v.problems || []).map((p, i) => (
                      <div key={i} className="small">
                        {p.message}{p.hint && p.hint !== p.message ? ` — ${p.hint}` : ''}
                        {p.detail && <details><summary>Technical details</summary><code>{p.detail}</code></details>}
                      </div>
                    ))}
                    {(v.notes || []).map((n, i) => <div key={`n${i}`} className="muted small">{n}</div>)}
                    {v.ok === false && v.affects && <div className="muted small">Effect: {v.affects}</div>}
                  </div>
                ))}
              </div>
            )}
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  )
}

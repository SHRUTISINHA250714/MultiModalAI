// Page chrome: animated background, header and footer.
import React, { useEffect, useState } from 'react'
import { motion } from 'framer-motion'
import { Activity, Download, Github, LogOut, ShieldCheck, Sparkles } from 'lucide-react'
import { APP_NAME, TAGLINE, Wordmark } from './Brand'
import { EASE } from '../motion'

export function Aurora() {
  return (
    <div className="aurora" aria-hidden="true">
      <span className="blob b1" /><span className="blob b2" /><span className="blob b3" />
      <div className="grain" />
    </div>
  )
}

// Offers "Install app" when the browser allows installing EchoLens (PWA).
function useInstall() {
  const [evt, setEvt] = useState(null)
  useEffect(() => {
    const on = (e) => { e.preventDefault(); setEvt(e) }
    window.addEventListener('beforeinstallprompt', on)
    return () => window.removeEventListener('beforeinstallprompt', on)
  }, [])
  return evt ? async () => { evt.prompt(); await evt.userChoice.catch(() => {}); setEvt(null) } : null
}

export function Header({ health, onStatus, onLogout, children }) {
  const install = useInstall()
  const bad = health ? Object.values(health).filter((v) => v.ok === false).length : null
  return (
    <motion.header className="header" initial={{ y: -24, opacity: 0 }} animate={{ y: 0, opacity: 1 }}
      transition={{ duration: 0.6, ease: EASE }}>
      <div className="header-inner">
        <Wordmark size={32} />
        <div className="header-center">{children}</div>
        <div className="header-right">
          {health && (
            <button className={`status-pill ${bad ? 'warn' : 'ok'}`} onClick={onStatus}
              title={bad ? 'Some services need attention' : 'All services connected'}>
              <span className="pulse-dot" />
              {bad ? `${bad} issue${bad > 1 ? 's' : ''}` : 'All systems live'}
            </button>
          )}
          {install && (
            <button className="btn btn-ghost btn-small" onClick={install} title="Install EchoLens as an app">
              <Download size={15} /> Install app
            </button>
          )}
          {onLogout && (
            <button className="btn btn-ghost btn-small" onClick={onLogout}>
              <LogOut size={15} /> Log out
            </button>
          )}
        </div>
      </div>
    </motion.header>
  )
}

export function Footer({ health }) {
  const u = health?.usage
  const pct = u?.limit ? Math.min(100, Math.round((u.used / u.limit) * 100)) : 0
  return (
    <footer className="footer">
      <div className="footer-inner">
        <div className="footer-brand">
          <Wordmark size={26} />
          <p>{TAGLINE}</p>
        </div>
        <div className="footer-cols">
          <div>
            <h5>Product</h5>
            <span><Sparkles size={14} /> Transcribe · Translate · Ask · Listen</span>
            <span><ShieldCheck size={14} /> Private by design: you choose what to keep</span>
          </div>
          {u && u.limit > 0 && (
            <div>
              <h5>Today's AI usage</h5>
              <div className="usage-bar"><motion.i initial={{ width: 0 }} animate={{ width: `${pct}%` }} transition={{ duration: 1, ease: EASE }} /></div>
              <span><Activity size={14} /> {u.used} of {u.limit} requests</span>
            </div>
          )}
          <div>
            <h5>Project</h5>
            <a href="https://github.com/SHRUTISINHA250714/MultiModalAI" target="_blank" rel="noreferrer"><Github size={14} /> Source on GitHub</a>
          </div>
        </div>
      </div>
      <div className="footer-base">
        <span>© {new Date().getFullYear()} {APP_NAME}</span>
        <span>AI can make mistakes. Check important answers against the source.</span>
      </div>
    </footer>
  )
}

import React from 'react'
import { motion } from 'framer-motion'
import { EASE } from '../motion'

// A small animated Echo drawn in SVG (no 3D), for empty screens.
export function MiniEcho({ mood = 'idle', size = 96 }) {
  const think = mood === 'think'
  return (
    <motion.svg width={size} height={size} viewBox="0 0 100 100" aria-hidden="true"
      animate={{ y: [0, -5, 0] }} transition={{ duration: 3, repeat: Infinity, ease: 'easeInOut' }}>
      <defs>
        <linearGradient id="me-shell" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#ffffff" /><stop offset="1" stopColor="#ece9ff" />
        </linearGradient>
      </defs>
      <ellipse cx="50" cy="93" rx="22" ry="4" fill="#7a5af8" opacity="0.15" />
      <line x1="50" y1="14" x2="50" y2="22" stroke="#c4b5fd" strokeWidth="3" strokeLinecap="round" />
      <motion.circle cx="50" cy="11" r="5" fill="#f472b6"
        animate={{ scale: [1, 1.25, 1] }} transition={{ duration: think ? 0.6 : 1.8, repeat: Infinity }} style={{ transformOrigin: '50px 11px' }} />
      <rect x="20" y="22" width="60" height="44" rx="18" fill="url(#me-shell)" stroke="#ddd6fe" strokeWidth="1.5" />
      <rect x="28" y="31" width="44" height="26" rx="11" fill="#1e1b4b" />
      <motion.g animate={{ scaleY: [1, 1, 0.1, 1, 1] }} transition={{ duration: 4, repeat: Infinity, times: [0, 0.45, 0.5, 0.55, 1] }}
        style={{ transformOrigin: '50px 44px' }}>
        <rect x={think ? 37 : 36} y={think ? 39 : 39} width="7" height="10" rx="3.5" fill="#67e8f9" />
        <rect x={think ? 56 : 57} y="39" width="7" height="10" rx="3.5" fill="#67e8f9" />
      </motion.g>
      <rect x="30" y="68" width="40" height="20" rx="10" fill="url(#me-shell)" stroke="#ddd6fe" strokeWidth="1.5" />
      <circle cx="50" cy="78" r="4" fill="#7a5af8" />
      <rect x="15" y="38" width="6" height="12" rx="3" fill="#7c6cf6" />
      <rect x="79" y="38" width="6" height="12" rx="3" fill="#7c6cf6" />
    </motion.svg>
  )
}

export function EmptyState({ title, text, mood, children }) {
  return (
    <motion.div className="empty" initial={{ opacity: 0, scale: 0.97 }} animate={{ opacity: 1, scale: 1 }} transition={{ duration: 0.5, ease: EASE }}>
      <MiniEcho mood={mood} />
      <b>{title}</b>
      <p className="muted">{text}</p>
      {children}
    </motion.div>
  )
}

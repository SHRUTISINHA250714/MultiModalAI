import React from 'react'
import { motion } from 'framer-motion'

export const APP_NAME = 'EchoLens'
export const TAGLINE = 'See it. Hear it. Understand it — in any language.'

// Logo: a lens with a sound wave inside.
export function Logo({ size = 34, animate = true }) {
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" aria-hidden="true">
      <defs>
        <linearGradient id="lg-lens" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#a165f9" />
          <stop offset="0.55" stopColor="#7a5af8" />
          <stop offset="1" stopColor="#4f46e5" />
        </linearGradient>
        <linearGradient id="lg-glint" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#ffffff" stopOpacity="0.9" />
          <stop offset="1" stopColor="#ffffff" stopOpacity="0.4" />
        </linearGradient>
      </defs>
      <rect x="2" y="2" width="36" height="36" rx="12" fill="url(#lg-lens)" />
      <circle cx="20" cy="20" r="10.5" fill="none" stroke="#fff" strokeOpacity="0.35" strokeWidth="1.5" />
      {[[-6, 4], [-3, 7], [0, 10], [3, 7], [6, 4]].map(([x, h], i) => (
        <motion.rect key={i} x={20 + x - 1} width="2" rx="1" fill="url(#lg-glint)"
          initial={{ y: 20 - h / 2, height: h }}
          animate={animate ? { y: [20 - h / 2, 20 - (h * 0.45) / 2, 20 - h / 2], height: [h, h * 0.45, h] } : undefined}
          transition={{ duration: 1.4, repeat: Infinity, delay: i * 0.12, ease: 'easeInOut' }} />
      ))}
    </svg>
  )
}

export function Wordmark({ size = 34 }) {
  return (
    <span className="wordmark">
      <Logo size={size} />
      <span className="wordmark-text">Echo<span className="grad-text">Lens</span></span>
    </span>
  )
}

// Animated waveform bars, used for "listening / working" states.
export function Waveform({ bars = 5, className = '' }) {
  return (
    <span className={`waveform ${className}`} aria-hidden="true">
      {Array.from({ length: bars }).map((_, i) => <i key={i} style={{ animationDelay: `${i * 0.11}s` }} />)}
    </span>
  )
}

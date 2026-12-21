// src/components/common/LoadingScreen.jsx
import { motion } from 'framer-motion'

export function LoadingScreen({ label = 'Loading…' }) {
  return (
    <div
      className="fixed inset-0 flex flex-col items-center justify-center z-50"
      style={{ background: 'var(--bg-void)' }}
    >
      <motion.div
        animate={{ rotate: 360 }}
        transition={{ duration: 1.2, repeat: Infinity, ease: 'linear' }}
        className="w-10 h-10 rounded-full mb-4"
        style={{
          border: '2px solid rgba(6,182,212,0.15)',
          borderTopColor: 'var(--cyan-glow)',
        }}
      />
      <div
        className="text-xs tracking-widest uppercase"
        style={{ color: 'var(--text-muted)', fontFamily: 'var(--font-display)' }}
      >
        {label}
      </div>
    </div>
  )
}

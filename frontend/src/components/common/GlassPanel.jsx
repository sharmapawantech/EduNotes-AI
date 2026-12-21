// src/components/common/GlassPanel.jsx
// Reusable glass-morphism panel. Accepts all motion.div props so callers
// can pass initial/animate/transition directly.
import { motion } from 'framer-motion'

export default function GlassPanel({ children, className = '', style = {}, ...motionProps }) {
  return (
    <motion.div
      className={`rounded-2xl ${className}`}
      style={{
        background: 'rgba(13,17,23,0.6)',
        backdropFilter: 'blur(20px)',
        WebkitBackdropFilter: 'blur(20px)',
        border: '1px solid var(--border-subtle)',
        boxShadow: '0 8px 32px rgba(0,0,0,0.3), inset 0 1px 0 rgba(255,255,255,0.04)',
        ...style,
      }}
      {...motionProps}
    >
      {children}
    </motion.div>
  )
}

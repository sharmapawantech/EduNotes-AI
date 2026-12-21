// src/components/workspace/TimestampChip.jsx
import { motion } from 'framer-motion'
import { Clock } from 'lucide-react'
import { formatTime } from '../../utils/utils'

export function TimestampChip({ seconds = 0, label, onSeek, size = 'md' }) {
  const isSmall = size === 'sm'
  const ts = formatTime(seconds)
  const text = label ? `${label} — ${ts}` : ts

  return (
    <motion.button
      type="button"
      whileHover={{ scale: 1.04 }}
      whileTap={{ scale: 0.96 }}
      onClick={() => onSeek?.(Number(seconds) || 0)}
      title={`Jump to ${ts}`}
      className="inline-flex items-center gap-1 rounded-lg font-mono transition-all duration-200 max-w-full"
      style={{
        background: 'var(--cyan-dim)',
        border: '1px solid rgba(6,182,212,0.28)',
        color: 'var(--cyan-soft)',
        padding: isSmall ? '2px 7px' : '4px 9px',
        fontSize: isSmall ? '10px' : '11px',
      }}
    >
      <Clock size={isSmall ? 9 : 10} className="flex-shrink-0" />
      <span className="truncate">{text}</span>
    </motion.button>
  )
}

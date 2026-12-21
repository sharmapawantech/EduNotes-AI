// src/components/workspace/ChatMessage.jsx
import { motion } from 'framer-motion'
import { Sparkles, User } from 'lucide-react'
import { TimestampChip } from './TimestampChip'

export function ChatMessage({ msg, onSeek, videoTitle }) {
  const isAI = msg.role === 'ai' || msg.role === 'assistant'
  const chunks = msg.chunks || msg.citations || []

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.22 }}
      className={`flex gap-2 ${isAI ? 'items-start' : 'items-start flex-row-reverse'}`}
    >
      <div
        className="w-6 h-6 rounded-lg flex items-center justify-center flex-shrink-0 mt-0.5"
        style={{
          background: isAI
            ? 'linear-gradient(135deg, var(--cyan-dim), var(--purple-dim, rgba(139,92,246,0.15)))'
            : 'var(--bg-elevated)',
          border: isAI ? '1px solid rgba(6,182,212,0.2)' : '1px solid var(--border-subtle)',
        }}
      >
        {isAI ? (
          <Sparkles size={10} style={{ color: 'var(--cyan-soft)' }} />
        ) : (
          <User size={10} style={{ color: 'var(--text-muted)' }} />
        )}
      </div>

      <div className="flex-1 min-w-0" style={{ maxWidth: '88%' }}>
        <div
          className="rounded-xl px-3 py-2.5 text-xs leading-relaxed whitespace-pre-wrap"
          style={{
            background: isAI ? 'var(--bg-elevated)' : 'var(--cyan-dim)',
            border: isAI ? '1px solid var(--border-subtle)' : '1px solid rgba(6,182,212,0.2)',
            color: isAI
              ? msg.error
                ? 'rgba(248,113,113,0.9)'
                : 'var(--text-secondary)'
              : 'var(--text-primary)',
            fontFamily: 'var(--font-body)',
            wordBreak: 'break-word',
          }}
        >
          {msg.text ?? msg.content}
        </div>

        {isAI && msg.answerMode === 'excerpt' && (
          <p className="mt-1 text-[10px]" style={{ color: 'var(--text-muted)' }}>
            The AI tutor is unavailable, so this is the closest excerpt from the transcript.
          </p>
        )}
        {isAI && msg.unverifiedTimestamps?.length > 0 && (
          <p className="mt-1 text-[10px]" role="note" style={{ color: 'rgba(251,191,36,0.9)' }}>
            Check the transcript: {msg.unverifiedTimestamps.join(', ')} could not be matched to the retrieved sources.
          </p>
        )}

        {isAI && chunks.length > 0 && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ delay: 0.12 }}
            className="mt-1.5 flex flex-wrap gap-1.5 items-center"
          >
            <span style={{ fontSize: '10px', color: 'var(--text-dim)' }}>Sources:</span>
            {chunks.slice(0, 4).map((chunk, i) => {
              const startSec = chunk.start_seconds ?? chunk.start ?? 0
              const sourceTitle = chunk.title || videoTitle
              const shortLabel = sourceTitle
                ? sourceTitle.length > 24
                  ? sourceTitle.slice(0, 24) + '…'
                  : sourceTitle
                : undefined
              return (
                <TimestampChip
                  key={i}
                  seconds={startSec}
                  label={shortLabel}
                  onSeek={onSeek}
                  size="sm"
                />
              )
            })}
          </motion.div>
        )}
      </div>
    </motion.div>
  )
}

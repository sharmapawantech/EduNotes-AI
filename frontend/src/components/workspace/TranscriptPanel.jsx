// src/components/workspace/TranscriptPanel.jsx
import { useRef, useEffect, useState, useMemo } from 'react'
import { motion } from 'framer-motion'
import { AlignLeft, Search, X } from 'lucide-react'
import { formatTime } from '../../utils/utils'

export function TranscriptPanel({ segments = [], currentTime = 0, onSeek, loading = false }) {
  const activeRef = useRef(null)
  const containerRef = useRef(null)
  const [filter, setFilter] = useState('')

  const filtered = useMemo(() => {
    const q = filter.trim().toLowerCase()
    if (!q) return segments
    return segments.filter((s) => String(s.text || '').toLowerCase().includes(q))
  }, [segments, filter])

  const activeIdx = useMemo(() => {
    if (filter.trim()) return -1
    let idx = -1
    for (let i = 0; i < filtered.length; i++) {
      if (currentTime >= (filtered[i].start ?? 0)) idx = i
      else break
    }
    return idx
  }, [filtered, currentTime, filter])

  useEffect(() => {
    if (!activeRef.current || !containerRef.current || filter.trim()) return
    const container = containerRef.current
    const el = activeRef.current
    const offset = el.offsetTop - container.clientHeight / 2 + el.clientHeight / 2
    container.scrollTo({ top: offset, behavior: 'smooth' })
  }, [activeIdx, filter])

  return (
    <div
      className="flex flex-col h-full overflow-hidden rounded-2xl"
      style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-subtle)' }}
    >
      {/* Header + search */}
      <div className="px-4 py-3 flex-shrink-0 space-y-2.5" style={{ borderBottom: '1px solid var(--border-dim)' }}>
        <div className="flex items-center gap-2.5">
          <div
            className="w-7 h-7 rounded-lg flex items-center justify-center"
            style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)' }}
          >
            <AlignLeft size={12} style={{ color: 'var(--cyan-soft)' }} />
          </div>
          <div>
            <div
              className="text-xs font-semibold tracking-wider uppercase"
              style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}
            >
              Transcript
            </div>
            <div className="text-[10px]" style={{ color: 'var(--text-muted)' }}>
              {segments.length > 0 ? `${filtered.length} of ${segments.length} segments · click to seek` : 'Auto-generated'}
            </div>
          </div>
        </div>

        {segments.length > 0 && (
          <div className="relative">
            <Search
              size={12}
              className="absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none"
              style={{ color: 'var(--text-muted)' }}
            />
            <input
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder="Search transcript…"
              className="w-full h-8 pl-8 pr-7 rounded-lg text-xs outline-none"
              style={{
                background: 'var(--bg-elevated)',
                border: '1px solid var(--border-subtle)',
                color: 'var(--text-primary)',
              }}
            />
            {filter && (
              <button
                type="button"
                onClick={() => setFilter('')}
                className="absolute right-2 top-1/2 -translate-y-1/2"
                style={{ color: 'var(--text-muted)' }}
              >
                <X size={11} />
              </button>
            )}
          </div>
        )}
      </div>

      {/* Body */}
      <div ref={containerRef} className="flex-1 overflow-y-auto py-2 px-2" style={{ scrollbarWidth: 'thin' }}>
        {loading && (
          <div className="flex items-center justify-center py-12">
            <motion.div
              animate={{ rotate: 360 }}
              transition={{ duration: 1, repeat: Infinity, ease: 'linear' }}
              className="w-6 h-6 rounded-full"
              style={{ border: '2px solid rgba(6,182,212,0.2)', borderTopColor: 'var(--cyan-glow)' }}
            />
          </div>
        )}

        {!loading && filtered.length === 0 && (
          <div className="flex flex-col items-center justify-center py-12 text-center gap-1.5">
            <div className="text-xs" style={{ color: 'var(--text-secondary)' }}>
              {filter ? 'No matching transcript lines.' : 'Transcript unavailable yet.'}
            </div>
            <div className="text-[10px]" style={{ color: 'var(--text-muted)' }}>
              {filter ? 'Try a different keyword.' : 'Once processed, clickable timestamps appear here.'}
            </div>
          </div>
        )}

        <div className="space-y-0.5">
          {filtered.map((seg, i) => {
            const isActive = i === activeIdx
            return (
              <button
                type="button"
                key={`${seg.start}-${i}`}
                ref={isActive ? activeRef : null}
                onClick={() => onSeek?.(seg.start)}
                className="w-full text-left flex gap-3 px-3 py-2 rounded-xl transition-colors group hover:bg-white/[0.03]"
                style={{
                  background: isActive ? 'rgba(6,182,212,0.08)' : 'transparent',
                  border: isActive ? '1px solid rgba(6,182,212,0.25)' : '1px solid transparent',
                }}
              >
                <span
                  className="flex-shrink-0 text-[10px] font-mono mt-0.5"
                  style={{ color: isActive ? 'var(--cyan-glow)' : 'var(--text-muted)', minWidth: '40px' }}
                >
                  {formatTime(seg.start)}
                </span>
                <span
                  className="text-xs leading-relaxed"
                  style={{ color: isActive ? 'var(--text-primary)' : 'var(--text-secondary)' }}
                >
                  {seg.text}
                </span>
              </button>
            )
          })}
        </div>
      </div>
    </div>
  )
}

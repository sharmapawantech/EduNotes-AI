// src/components/workspace/VideoCard.jsx
import { motion } from 'framer-motion'
import { Link } from 'react-router-dom'
import { Play, Folder, Clock, MessageSquare } from 'lucide-react'
import { formatTime } from '../../utils/utils'

export default function VideoCard({ video, index = 0, view = 'grid' }) {
  const isList = view === 'list'
  const dateStr = video.published_at || video.created_at
  const formattedDate = dateStr
    ? new Date(dateStr).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
    : null

  return (
    <motion.div
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: Math.min(index * 0.03, 0.3), duration: 0.35 }}
    >
      <Link
        to={`/learn/video/${video.id}`}
        className={`group flex ${isList ? 'flex-row gap-4 items-center' : 'flex-col'} rounded-2xl overflow-hidden transition-all duration-300 h-full`}
        style={{
          background: 'var(--bg-surface)',
          border: '1px solid var(--border-subtle)',
        }}
        onMouseEnter={(e) => {
          e.currentTarget.style.borderColor = 'rgba(6,182,212,0.35)'
          e.currentTarget.style.boxShadow = '0 0 28px rgba(6,182,212,0.08)'
        }}
        onMouseLeave={(e) => {
          e.currentTarget.style.borderColor = 'var(--border-subtle)'
          e.currentTarget.style.boxShadow = 'none'
        }}
      >
        {/* Thumbnail */}
        <div
          className={`relative flex-shrink-0 flex items-center justify-center overflow-hidden ${isList ? 'w-36 h-20 m-3 rounded-xl' : 'w-full'}`}
          style={{
            aspectRatio: isList ? undefined : '16/9',
            background: 'linear-gradient(135deg, rgba(6,182,212,0.12), rgba(13,17,23,0.95) 60%, rgba(139,92,246,0.12))',
          }}
        >
          <div
            className="w-11 h-11 rounded-full flex items-center justify-center opacity-70 group-hover:opacity-100 group-hover:scale-110 transition-all duration-300"
            style={{
              background: 'rgba(6,182,212,0.18)',
              border: '1px solid rgba(6,182,212,0.4)',
              backdropFilter: 'blur(8px)',
            }}
          >
            <Play size={16} style={{ color: 'var(--cyan-soft)', marginLeft: 2 }} />
          </div>

          {video.folder_name && (
            <div
              className="absolute top-2.5 left-2.5 inline-flex items-center gap-1 text-[10px] px-2 py-0.5 rounded-md font-medium"
              style={{
                background: 'rgba(4,5,7,0.72)',
                color: 'var(--cyan-soft)',
                border: '1px solid rgba(6,182,212,0.2)',
                backdropFilter: 'blur(6px)',
              }}
            >
              <Folder size={9} />
              <span className="truncate max-w-[120px]">{video.folder_name}</span>
            </div>
          )}

          {video.duration_seconds > 0 && (
            <div
              className="absolute bottom-2 right-2 inline-flex items-center gap-1 text-[10px] px-1.5 py-0.5 rounded font-mono"
              style={{ background: 'rgba(0,0,0,0.75)', color: '#fff' }}
            >
              <Clock size={9} />
              {formatTime(video.duration_seconds)}
            </div>
          )}
        </div>

        {/* Metadata */}
        <div className={`${isList ? 'flex-1 min-w-0 py-3 pr-4' : 'p-4 flex flex-col flex-1'}`}>
          <div
            className="text-sm font-semibold mb-1 leading-snug group-hover:text-white transition-colors line-clamp-2"
            style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}
          >
            {video.title}
          </div>

          {video.summary && (
            <p className="text-xs line-clamp-2 mb-2" style={{ color: 'var(--text-secondary)' }}>
              {video.summary}
            </p>
          )}

          <div className="mt-auto flex items-center justify-between gap-2 pt-2 text-[11px]" style={{ color: 'var(--text-muted)' }}>
            <span>{formattedDate || 'Published lecture'}</span>
            {!isList && (
              <span
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg"
                style={{ background: 'rgba(6,182,212,0.1)', color: 'var(--cyan-soft)' }}
              >
                <MessageSquare size={10} /> Ask AI
              </span>
            )}
          </div>
        </div>
      </Link>
    </motion.div>
  )
}

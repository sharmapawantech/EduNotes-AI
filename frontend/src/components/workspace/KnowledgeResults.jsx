// src/components/workspace/KnowledgeResults.jsx
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { AlertCircle, FileText, FolderOpen, Search } from 'lucide-react'
import GlassPanel from '../common/GlassPanel'
import { searchLibrary } from '../../api/search.api'
import { formatTime } from '../../utils/utils'

const MATCH_LABELS = { title: 'Title', description: 'Description', transcript: 'Transcript' }

function MatchBadges({ matchType }) {
  return (
    <span className="flex gap-1">
      {matchType.split('+').map((kind) => (
        <span
          key={kind}
          className="px-1.5 py-0.5 rounded text-[10px]"
          style={{ background: 'var(--cyan-dim)', color: 'var(--cyan-soft)' }}
        >
          {MATCH_LABELS[kind] || kind}
        </span>
      ))}
    </span>
  )
}

/**
 * Search results across the whole published library.
 * Each hit is one video with the matching transcript passage and a link that
 * opens the player at that exact timestamp.
 */
export default function KnowledgeResults({ query, folderId }) {
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['library-search', query, folderId],
    queryFn: () => searchLibrary({ q: query, folder_id: folderId, limit: 8 }),
    enabled: query.length >= 2,
    staleTime: 30_000,
    retry: false,
  })

  if (query.length < 2) return null

  return (
    <section aria-labelledby="knowledge-results-heading" className="space-y-3">
      <h2
        id="knowledge-results-heading"
        className="flex items-center gap-2 text-sm font-semibold"
        style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}
      >
        <Search size={14} style={{ color: 'var(--cyan-soft)' }} />
        Knowledge search
        {data && (
          <span className="text-xs font-normal" style={{ color: 'var(--text-muted)' }}>
            {data.total} {data.total === 1 ? 'video' : 'videos'} with matches
          </span>
        )}
      </h2>

      {isLoading && (
        <div className="space-y-2" aria-busy="true" aria-label="Searching the library">
          {[0, 1].map((i) => (
            <div key={i} className="h-20 rounded-xl animate-pulse" style={{ background: 'var(--bg-surface)' }} />
          ))}
        </div>
      )}

      {isError && (
        <GlassPanel className="p-4 flex items-center gap-3 text-xs" role="alert">
          <AlertCircle size={16} className="text-red-400" />
          <span style={{ color: 'var(--text-secondary)' }}>Search is unavailable right now.</span>
          <button type="button" onClick={() => refetch()} className="underline" style={{ color: 'var(--cyan-soft)' }}>
            Try again
          </button>
        </GlassPanel>
      )}

      {data && data.semantic_available === false && (
        <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
          Transcript search is temporarily unavailable; showing title and description matches only.
        </p>
      )}

      {data && data.total === 0 && (
        <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
          No passages matched “{query}”. Try different words, or browse the videos below.
        </p>
      )}

      {data && data.results.length > 0 && (
        <ul className="space-y-2">
          {data.results.map((hit) => {
            const best = hit.excerpts[0]
            const href = `/learn/video/${hit.video_id}${best ? `?t=${Math.floor(best.start_seconds)}` : ''}`
            return (
              <li key={hit.video_id}>
                <GlassPanel className="p-3.5 space-y-2">
                  <div className="flex items-start justify-between gap-3 flex-wrap">
                    <Link
                      to={href}
                      className="text-sm font-semibold hover:underline focus-visible:outline focus-visible:outline-2"
                      style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}
                    >
                      {hit.title}
                    </Link>
                    <div className="flex items-center gap-2 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      {hit.folder_name && (
                        <span className="inline-flex items-center gap-1">
                          <FolderOpen size={10} /> {hit.folder_name}
                        </span>
                      )}
                      <MatchBadges matchType={hit.match_type} />
                    </div>
                  </div>
                  {hit.excerpts.slice(0, 2).map((ex) => (
                    <Link
                      key={ex.start_seconds}
                      to={`/learn/video/${hit.video_id}?t=${Math.floor(ex.start_seconds)}`}
                      className="flex gap-2 items-start rounded-lg p-2 text-xs hover:bg-white/5"
                      style={{ color: 'var(--text-secondary)' }}
                    >
                      <span
                        className="inline-flex items-center gap-1 font-mono text-[11px] flex-shrink-0 px-1.5 py-0.5 rounded"
                        style={{ background: 'var(--cyan-dim)', color: 'var(--cyan-soft)' }}
                      >
                        <FileText size={9} /> {formatTime(ex.start_seconds)}
                      </span>
                      <span className="line-clamp-3">{ex.text}</span>
                    </Link>
                  ))}
                </GlassPanel>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}

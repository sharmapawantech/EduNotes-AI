// src/pages/public/ExplorePage.jsx
import { useState, useEffect } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { FolderOpen, LayoutGrid, List, AlertCircle } from 'lucide-react'
import AmbientOrbs from '../../components/common/AmbientOrbs'
import SearchBar from '../../components/workspace/SearchBar'
import VideoCard from '../../components/workspace/VideoCard'
import KnowledgeResults from '../../components/workspace/KnowledgeResults'
import GlassPanel from '../../components/common/GlassPanel'
import { getPublicVideos } from '../../api/videos.api'
import { getPublicFolders } from '../../api/folders.api'

export function ExplorePage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const [search, setSearch] = useState(searchParams.get('q') || '')
  const [folderId, setFolderId] = useState(searchParams.get('folder') ? Number(searchParams.get('folder')) : null)
  const [sort, setSort] = useState('published')
  const [view, setView] = useState('grid')

  useEffect(() => {
    const q = searchParams.get('q') || ''
    if (q !== search) setSearch(q)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams])

  // Debounce typing so we do not fire a request (and burn rate limit) on every keystroke.
  const [debouncedSearch, setDebouncedSearch] = useState(search.trim())
  useEffect(() => {
    const handle = setTimeout(() => setDebouncedSearch(search.trim()), 350)
    return () => clearTimeout(handle)
  }, [search])

  const { data: folders = [] } = useQuery({
    queryKey: ['public-folders'],
    queryFn: () => getPublicFolders(),
  })

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['public-videos', { search: debouncedSearch, folderId, sort }],
    queryFn: () =>
      getPublicVideos({
        search: debouncedSearch || undefined,
        folder_id: folderId || undefined,
        sort,
        page: 1,
        page_size: 48,
      }),
  })

  const videos = data?.items || []

  const selectFolder = (id) => {
    setFolderId(id)
    const next = new URLSearchParams(searchParams)
    if (id) next.set('folder', String(id))
    else next.delete('folder')
    setSearchParams(next)
  }

  return (
    <div className="relative flex-1" style={{ background: 'var(--bg-base)' }}>
      <AmbientOrbs variant="library" />

      <div className="relative z-10 max-w-7xl mx-auto px-4 sm:px-6 pt-10 pb-16 space-y-6">
        <div className="flex items-end justify-between flex-wrap gap-4">
          <div>
            <div className="text-[11px] uppercase tracking-widest mb-1" style={{ color: 'var(--text-muted)' }}>
              Public Library
            </div>
            <h1 className="text-3xl font-bold text-white" style={{ fontFamily: 'var(--font-display)' }}>
              Explore Videos
            </h1>
            <p className="text-xs mt-1" style={{ color: 'var(--text-secondary)' }}>
              {data?.total ?? 0} published {data?.total === 1 ? 'lecture' : 'lectures'} available
            </p>
          </div>

          <div className="flex items-center gap-2">
            <select
              aria-label="Sort videos"
              value={sort}
              onChange={(e) => setSort(e.target.value)}
              className="h-9 px-3 rounded-xl text-xs outline-none"
              style={{
                background: 'var(--bg-elevated)',
                border: '1px solid var(--border-subtle)',
                color: 'var(--text-primary)',
              }}
            >
              <option value="published">Recently published</option>
              <option value="newest">Newest uploaded</option>
              <option value="oldest">Oldest first</option>
              <option value="title">Title A–Z</option>
              <option value="title_desc">Title Z–A</option>
            </select>

            <div
              className="flex gap-1 p-1 rounded-xl"
              style={{ background: 'rgba(255,255,255,0.04)', border: '1px solid var(--border-subtle)' }}
            >
              {[
                ['grid', LayoutGrid],
                ['list', List],
              ].map(([mode, Icon]) => (
                <button
                  key={mode}
                  type="button"
                  aria-pressed={view === mode}
                  onClick={() => setView(mode)}
                  className="p-1.5 rounded-lg transition-colors"
                  style={{
                    background: view === mode ? 'var(--cyan-dim)' : 'transparent',
                    color: view === mode ? 'var(--cyan-soft)' : 'var(--text-muted)',
                  }}
                  aria-label={`${mode} view`}
                >
                  <Icon size={14} />
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Search + folder pills */}
        <div className="space-y-3">
          <SearchBar value={search} onChange={setSearch} />
          <div className="flex flex-wrap gap-2">
            <button
              onClick={() => selectFolder(null)}
              className="px-3 py-1.5 rounded-full text-xs font-medium transition-colors"
              style={{
                background: folderId === null ? 'var(--cyan-dim)' : 'var(--bg-elevated)',
                border: folderId === null ? '1px solid rgba(6,182,212,0.35)' : '1px solid var(--border-subtle)',
                color: folderId === null ? 'var(--cyan-soft)' : 'var(--text-secondary)',
                fontFamily: 'var(--font-display)',
              }}
            >
              All Folders
            </button>
            {folders.map((f) => (
              <button
                key={f.id}
                onClick={() => selectFolder(f.id)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium transition-colors"
                style={{
                  background: folderId === f.id ? 'var(--cyan-dim)' : 'var(--bg-elevated)',
                  border: folderId === f.id ? '1px solid rgba(6,182,212,0.35)' : '1px solid var(--border-subtle)',
                  color: folderId === f.id ? 'var(--cyan-soft)' : 'var(--text-secondary)',
                  fontFamily: 'var(--font-display)',
                }}
              >
                <FolderOpen size={11} />
                {f.name} ({f.published_video_count})
              </button>
            ))}
          </div>
        </div>

        <KnowledgeResults query={debouncedSearch} folderId={folderId} />

        {folderId && (
          <div className="text-xs">
            <Link to={`/folders/${folderId}`} style={{ color: 'var(--cyan-soft)' }} className="hover:underline">
              Open dedicated folder page →
            </Link>
          </div>
        )}

        {/* Content states */}
        {isLoading ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {[0, 1, 2, 3, 4, 5].map((i) => (
              <div
                key={i}
                className="h-64 rounded-2xl animate-pulse"
                style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-dim)' }}
              />
            ))}
          </div>
        ) : isError ? (
          <GlassPanel className="p-10 text-center space-y-3">
            <AlertCircle size={22} className="mx-auto text-red-400" />
            <div className="text-sm" style={{ color: 'var(--text-primary)' }}>
              Failed to load videos.
            </div>
            <button
              onClick={() => refetch()}
              className="px-4 py-1.5 rounded-lg text-xs"
              style={{ background: 'var(--cyan-dim)', color: 'var(--cyan-soft)' }}
            >
              Retry
            </button>
          </GlassPanel>
        ) : videos.length === 0 ? (
          <GlassPanel className="p-16 text-center space-y-2">
            <div className="text-sm font-semibold" style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}>
              No matching published videos
            </div>
            <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
              Try adjusting your search query or selecting a different folder.
            </p>
            {(search || folderId) && (
              <button
                onClick={() => {
                  setSearch('')
                  selectFolder(null)
                }}
                className="mt-2 text-xs hover:underline"
                style={{ color: 'var(--cyan-soft)' }}
              >
                Clear filters
              </button>
            )}
          </GlassPanel>
        ) : (
          <div
            className={
              view === 'grid'
                ? 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4'
                : 'space-y-3'
            }
          >
            {videos.map((v, i) => (
              <VideoCard key={v.id} video={v} index={i} view={view} />
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

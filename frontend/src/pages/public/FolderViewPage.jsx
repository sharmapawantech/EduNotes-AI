// src/pages/public/FolderViewPage.jsx
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, FolderOpen, AlertCircle } from 'lucide-react'
import AmbientOrbs from '../../components/common/AmbientOrbs'
import SearchBar from '../../components/workspace/SearchBar'
import VideoCard from '../../components/workspace/VideoCard'
import GlassPanel from '../../components/common/GlassPanel'
import { getPublicFolder } from '../../api/folders.api'
import { getPublicVideos } from '../../api/videos.api'

export function FolderViewPage() {
  const { id } = useParams()
  const folderId = Number(id)
  const [search, setSearch] = useState('')
  const [sort, setSort] = useState('published')

  const { data: folder, isLoading: folderLoading, isError: folderError } = useQuery({
    queryKey: ['public-folder', folderId],
    queryFn: () => getPublicFolder(folderId),
    enabled: Number.isFinite(folderId),
  })

  const { data: videoData, isLoading: videosLoading } = useQuery({
    queryKey: ['public-videos', { folderId, search, sort }],
    queryFn: () =>
      getPublicVideos({
        folder_id: folderId,
        search: search.trim() || undefined,
        sort,
        page: 1,
        page_size: 100,
      }),
    enabled: !!folder,
  })

  const videos = videoData?.items || []

  if (folderError) {
    return (
      <div className="flex-1 flex items-center justify-center p-8">
        <GlassPanel className="p-10 text-center space-y-3 max-w-md">
          <AlertCircle size={24} className="mx-auto text-red-400" />
          <h1 className="text-base font-semibold" style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}>
            Folder not found
          </h1>
          <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
            This folder does not exist or has no published videos yet.
          </p>
          <Link to="/explore" className="inline-block text-xs hover:underline" style={{ color: 'var(--cyan-soft)' }}>
            ← Back to Explore Videos
          </Link>
        </GlassPanel>
      </div>
    )
  }

  return (
    <div className="relative flex-1" style={{ background: 'var(--bg-base)' }}>
      <AmbientOrbs variant="library" />

      <div className="relative z-10 max-w-7xl mx-auto px-4 sm:px-6 pt-10 pb-16 space-y-6">
        <Link
          to="/explore"
          className="inline-flex items-center gap-1.5 text-xs transition-colors hover:text-white"
          style={{ color: 'var(--text-muted)' }}
        >
          <ArrowLeft size={13} /> All Videos
        </Link>

        <GlassPanel className="p-6 flex items-center gap-4">
          <div
            className="w-12 h-12 rounded-2xl flex items-center justify-center flex-shrink-0"
            style={{ background: 'var(--cyan-dim)', color: 'var(--cyan-soft)', border: '1px solid rgba(6,182,212,0.25)' }}
          >
            <FolderOpen size={22} />
          </div>
          <div className="min-w-0 flex-1">
            <h1 className="text-2xl font-bold text-white" style={{ fontFamily: 'var(--font-display)' }}>
              {folderLoading ? 'Loading folder…' : folder?.name}
            </h1>
            {folder?.description && (
              <p className="text-xs mt-1" style={{ color: 'var(--text-secondary)' }}>
                {folder.description}
              </p>
            )}
            {folder && (
              <div className="text-[11px] mt-1" style={{ color: 'var(--text-muted)' }}>
                {folder.published_video_count} published {folder.published_video_count === 1 ? 'video' : 'videos'}
              </div>
            )}
          </div>
        </GlassPanel>

        <div className="flex flex-col sm:flex-row gap-3">
          <div className="flex-1">
            <SearchBar value={search} onChange={setSearch} />
          </div>
          <select
            value={sort}
            onChange={(e) => setSort(e.target.value)}
            className="h-10 px-3 rounded-xl text-xs outline-none"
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
          </select>
        </div>

        {videosLoading ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {[0, 1, 2].map((i) => (
              <div
                key={i}
                className="h-64 rounded-2xl animate-pulse"
                style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-dim)' }}
              />
            ))}
          </div>
        ) : videos.length === 0 ? (
          <GlassPanel className="p-14 text-center text-xs" style={{ color: 'var(--text-muted)' }}>
            No published videos match your search in this folder.
          </GlassPanel>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {videos.map((v, i) => (
              <VideoCard key={v.id} video={v} index={i} view="grid" />
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

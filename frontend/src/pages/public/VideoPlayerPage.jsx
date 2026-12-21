// src/pages/public/VideoPlayerPage.jsx
import { useParams, Link, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, AlertCircle, Lock, FolderOpen } from 'lucide-react'
import {
  getPublicVideoById,
  getPublicTranscript,
  getPublicVideoStreamUrl,
  getVideoById,
  getOwnerTranscript,
  getOwnerStreamToken,
} from '../../api/videos.api'
import { API_ROOT } from '../../api/axios'
import { useAuthStore } from '../../store/authStore'
import { VideoPlayerLayout } from '../../components/workspace/VideoPlayerLayout'
import GlassPanel from '../../components/common/GlassPanel'

export function VideoPlayer() {
  const { id } = useParams()
  const [searchParams] = useSearchParams()
  const previewMode = searchParams.get('preview') === '1'
  const startAt = Math.max(0, Number(searchParams.get('t')) || 0) // timestamp deep link from search / shared links
  const { token, user } = useAuthStore()
  const isOwner = !!token && user?.role === 'admin'
  const useOwnerApi = isOwner && previewMode

  const { data: video, isLoading, isError, error } = useQuery({
    queryKey: [useOwnerApi ? 'owner-video' : 'public-video', id],
    queryFn: () => (useOwnerApi ? getVideoById(id) : getPublicVideoById(id)),
    enabled: !!id,
  })

  const { data: transcriptData, isLoading: transcriptLoading } = useQuery({
    queryKey: [useOwnerApi ? 'owner-transcript' : 'public-transcript', id],
    queryFn: () => (useOwnerApi ? getOwnerTranscript(id) : getPublicTranscript(id)),
    enabled: !!video,
    retry: false,
  })

  const { data: streamTokenData } = useQuery({
    queryKey: ['owner-stream-token', id],
    queryFn: () => getOwnerStreamToken(id),
    enabled: !!video && useOwnerApi && !video.is_published,
  })

  const resolveStreamUrl = (raw) => {
    if (!raw) return null
    if (/^https?:\/\//i.test(raw)) return raw
    return `${API_ROOT}${raw.startsWith('/') ? '' : '/'}${raw}`
  }

  const videoSrc = video
    ? video.is_published
      ? getPublicVideoStreamUrl(video.id)
      : streamTokenData?.stream_url
        ? resolveStreamUrl(streamTokenData.stream_url)
        : null
    : null

  if (isLoading) {
    return (
      <div className="max-w-7xl w-full mx-auto px-6 py-8">
        <div
          className="w-full rounded-2xl animate-pulse"
          style={{ aspectRatio: '16/9', background: 'var(--bg-surface)', border: '1px solid var(--border-dim)' }}
        />
      </div>
    )
  }

  if (isError || !video) {
    return (
      <div className="flex-1 flex items-center justify-center p-8">
        <GlassPanel className="p-10 text-center space-y-3 max-w-md">
          <AlertCircle size={26} className="mx-auto text-red-400" />
          <div className="text-base font-semibold" style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}>
            Video unavailable
          </div>
          <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
            {error?.response?.data?.error?.message || 'This video may be private or does not exist.'}
          </p>
          <Link to="/explore" className="inline-block text-xs hover:underline" style={{ color: 'var(--cyan-soft)' }}>
            ← Back to Explore Videos
          </Link>
        </GlassPanel>
      </div>
    )
  }

  return (
    <div className="flex-1 flex flex-col" style={{ background: 'var(--bg-base)' }}>
      {/* Context bar */}
      <div style={{ borderBottom: '1px solid var(--border-dim)', background: 'var(--bg-surface)' }}>
        <div className="max-w-7xl mx-auto px-4 sm:px-6 py-3 flex items-center gap-3 flex-wrap">
          <Link
            to={useOwnerApi ? '/owner/videos' : '/explore'}
            className="inline-flex items-center gap-1.5 text-xs transition-colors hover:text-white"
            style={{ color: 'var(--text-muted)' }}
          >
            <ArrowLeft size={13} /> {useOwnerApi ? 'Owner Studio' : 'Explore'}
          </Link>
          <span style={{ color: 'var(--border-muted)' }}>/</span>
          {video.folder_id && video.folder_name && (
            <>
              <Link
                to={`/folders/${video.folder_id}`}
                className="inline-flex items-center gap-1 text-xs hover:underline"
                style={{ color: 'var(--cyan-soft)' }}
              >
                <FolderOpen size={11} /> {video.folder_name}
              </Link>
              <span style={{ color: 'var(--border-muted)' }}>/</span>
            </>
          )}
          <h1
            className="text-sm font-semibold truncate flex-1"
            style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}
          >
            {video.title}
          </h1>
          {!video.is_published && (
            <span
              className="inline-flex items-center gap-1 text-[10px] px-2 py-0.5 rounded-full font-medium"
              style={{ background: 'rgba(245,158,11,0.15)', color: '#f59e0b', border: '1px solid rgba(245,158,11,0.3)' }}
            >
              <Lock size={9} /> Unpublished Preview
            </span>
          )}
        </div>
      </div>

      <VideoPlayerLayout
        key={video.id}
        startAt={startAt}
        videoId={video.id}
        videoSrc={videoSrc}
        title={video.title}
        folderLabel={video.folder_name || undefined}
        summary={video.summary}
        chapters={video.chapters || []}
        isPublished={!!video.is_published}
        segments={transcriptData?.segments || []}
        transcriptLoading={transcriptLoading}
      />
    </div>
  )
}

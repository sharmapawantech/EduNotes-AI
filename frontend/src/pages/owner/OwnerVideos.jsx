// src/pages/owner/OwnerVideos.jsx
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  Globe,
  Lock,
  Pencil,
  Trash2,
  RotateCcw,
  Sparkles,
  BookOpenCheck,
  ExternalLink,
  Upload,
  Check,
  X,
} from 'lucide-react'
import toast from 'react-hot-toast'
import AmbientOrbs from '../../components/common/AmbientOrbs'
import GlassPanel from '../../components/common/GlassPanel'
import SearchBar from '../../components/workspace/SearchBar'
import {
  getVideos,
  updateVideo,
  publishVideo,
  unpublishVideo,
  retryVideo,
  generateStudyMaterials,
  deleteVideo,
  generateVideoSummary,
} from '../../api/videos.api'
import { getFolders } from '../../api/folders.api'
import { apiErrorMessage } from '../../api/auth.api'
import { formatTime } from '../../utils/utils'

export function OwnerVideos() {
  const queryClient = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()
  const [search, setSearch] = useState('')
  const [folderFilter, setFolderFilter] = useState(searchParams.get('folder') || '')
  const [statusFilter, setStatusFilter] = useState('')
  const [editingId, setEditingId] = useState(null)
  const [editTitle, setEditTitle] = useState('')

  const { data: folders = [] } = useQuery({
    queryKey: ['owner-folders'],
    queryFn: () => getFolders(),
  })

  const { data, isLoading } = useQuery({
    queryKey: ['owner-videos', { search, folderFilter, statusFilter }],
    queryFn: () =>
      getVideos({
        search: search.trim() || undefined,
        folder_id: folderFilter && folderFilter !== 'unfiled' ? Number(folderFilter) : undefined,
        unfiled: folderFilter === 'unfiled' ? true : undefined,
        status: statusFilter || undefined,
        page: 1,
        page_size: 100,
      }),
    refetchInterval: (query) => {
      const items = query.state.data?.items || []
      return items.some((v) => v.status === 'processing' || v.status === 'pending') ? 4000 : false
    },
  })

  const videos = data?.items || []

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['owner-videos'] })
    queryClient.invalidateQueries({ queryKey: ['owner-dashboard'] })
    queryClient.invalidateQueries({ queryKey: ['owner-folders'] })
    queryClient.invalidateQueries({ queryKey: ['public-videos'] })
    queryClient.invalidateQueries({ queryKey: ['public-folders'] })
  }

  const updateMut = useMutation({
    mutationFn: ({ id, payload }) => updateVideo(id, payload),
    onSuccess: () => {
      toast.success('Video updated')
      setEditingId(null)
      refresh()
    },
    onError: (err) => toast.error(apiErrorMessage(err, 'Update failed')),
  })

  const togglePubMut = useMutation({
    mutationFn: (v) => (v.is_published ? unpublishVideo(v.id) : publishVideo(v.id)),
    onSuccess: (v) => {
      toast.success(v.is_published ? 'Published to public library' : 'Unpublished (now private)')
      refresh()
    },
    onError: (err) => toast.error(apiErrorMessage(err, 'Failed to change visibility')),
  })

  const retryMut = useMutation({
    mutationFn: retryVideo,
    onSuccess: () => {
      toast.success('Processing started')
      refresh()
    },
    onError: (err) => toast.error(apiErrorMessage(err, 'Retry failed')),
  })

  const studyMut = useMutation({
    mutationFn: ({ id, force }) => generateStudyMaterials(id, { force }),
    onSuccess: (res) => {
      const failed = ['quiz', 'flashcards'].filter((k) => res?.[k]?.status === 'failed')
      if (failed.length === 0) toast.success('Quiz & flashcards are ready')
      else failed.forEach((k) => toast.error(`${k}: ${res[k].error || 'generation failed'}`))
      refresh()
    },
    onError: (err) => toast.error(apiErrorMessage(err, 'Could not generate study materials')),
  })

  const summaryMut = useMutation({
    mutationFn: generateVideoSummary,
    onSuccess: () => {
      toast.success('Summary & chapters generated')
      refresh()
    },
    onError: (err) => toast.error(apiErrorMessage(err, 'Could not generate summary yet')),
  })

  const deleteMut = useMutation({
    mutationFn: deleteVideo,
    onSuccess: () => {
      toast.success('Video deleted')
      refresh()
    },
    onError: (err) => toast.error(apiErrorMessage(err, 'Delete failed')),
  })

  return (
    <div className="min-h-full relative" style={{ background: 'var(--bg-base)' }}>
      <AmbientOrbs variant="library" />

      <div className="relative z-10 max-w-6xl mx-auto px-4 sm:px-6 pt-8 pb-16 space-y-6">
        <div className="flex items-end justify-between flex-wrap gap-4">
          <div>
            <div className="text-[11px] uppercase tracking-widest mb-1" style={{ color: 'var(--text-muted)' }}>
              Library Management
            </div>
            <h1 className="text-3xl font-bold text-white" style={{ fontFamily: 'var(--font-display)' }}>
              Videos
            </h1>
            <p className="text-xs mt-1" style={{ color: 'var(--text-secondary)' }}>
              {data?.total ?? 0} total {data?.total === 1 ? 'video' : 'videos'} · only published videos appear publicly.
            </p>
          </div>

          <Link
            to="/owner/upload"
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-semibold"
            style={{
              background: 'linear-gradient(135deg, var(--cyan-glow), var(--emerald-glow))',
              color: '#000',
              fontFamily: 'var(--font-display)',
            }}
          >
            <Upload size={13} /> Upload Video
          </Link>
        </div>

        {/* Filter bar */}
        <div className="grid grid-cols-1 md:grid-cols-12 gap-3">
          <div className="md:col-span-6">
            <SearchBar value={search} onChange={setSearch} />
          </div>
          <div className="md:col-span-3">
            <select
              value={folderFilter}
              onChange={(e) => {
                setFolderFilter(e.target.value)
                const next = new URLSearchParams(searchParams)
                if (e.target.value) next.set('folder', e.target.value)
                else next.delete('folder')
                setSearchParams(next)
              }}
              className="w-full h-10 px-3 rounded-xl text-xs outline-none"
              style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)', color: 'var(--text-primary)' }}
            >
              <option value="">All folders</option>
              <option value="unfiled">Unfiled</option>
              {folders.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.name}
                </option>
              ))}
            </select>
          </div>
          <div className="md:col-span-3">
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="w-full h-10 px-3 rounded-xl text-xs outline-none"
              style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)', color: 'var(--text-primary)' }}
            >
              <option value="">All statuses</option>
              <option value="ready">Ready</option>
              <option value="processing">Processing</option>
              <option value="pending">Uploaded</option>
              <option value="failed">Failed</option>
            </select>
          </div>
        </div>

        {isLoading ? (
          <div className="py-12 text-center text-xs" style={{ color: 'var(--text-muted)' }}>Loading videos…</div>
        ) : videos.length === 0 ? (
          <GlassPanel className="p-14 text-center space-y-2">
            <div className="text-sm font-semibold text-white" style={{ fontFamily: 'var(--font-display)' }}>No videos found</div>
            <p className="text-xs" style={{ color: 'var(--text-muted)' }}>Upload a video or clear your filters.</p>
          </GlassPanel>
        ) : (
          <div className="space-y-3">
            {videos.map((v) => {
              const isEditing = editingId === v.id
              return (
                <GlassPanel key={v.id} className="p-4 flex flex-col lg:flex-row lg:items-center gap-4">
                  <div className="flex-1 min-w-0 space-y-1.5">
                    {isEditing ? (
                      <div className="flex items-center gap-2">
                        <input
                          value={editTitle}
                          onChange={(e) => setEditTitle(e.target.value)}
                          className="flex-1 h-8 px-2.5 rounded-lg text-xs outline-none"
                          style={{ background: 'var(--bg-elevated)', border: '1px solid rgba(6,182,212,0.4)', color: 'var(--text-primary)' }}
                        />
                        <button
                          type="button"
                          onClick={() => updateMut.mutate({ id: v.id, payload: { title: editTitle.trim() } })}
                          className="p-1.5 rounded-lg"
                          style={{ background: 'var(--cyan-dim)', color: 'var(--cyan-soft)' }}
                        >
                          <Check size={13} />
                        </button>
                        <button
                          type="button"
                          onClick={() => setEditingId(null)}
                          className="p-1.5 rounded-lg"
                          style={{ background: 'var(--bg-elevated)', color: 'var(--text-muted)' }}
                        >
                          <X size={13} />
                        </button>
                      </div>
                    ) : (
                      <div className="flex items-center gap-2 flex-wrap">
                        <Link
                          to={`/learn/video/${v.id}?preview=1`}
                          className="text-sm font-semibold text-white hover:underline truncate"
                          style={{ fontFamily: 'var(--font-display)' }}
                        >
                          {v.title}
                        </Link>
                        <span
                          className="text-[10px] px-2 py-0.5 rounded-full font-medium"
                          style={{
                            background:
                              v.status === 'ready'
                                ? 'rgba(6,182,212,0.14)'
                                : v.status === 'failed'
                                  ? 'rgba(239,68,68,0.14)'
                                  : 'rgba(245,158,11,0.14)',
                            color:
                              v.status === 'ready'
                                ? '#22d3ee'
                                : v.status === 'failed'
                                  ? '#f87171'
                                  : '#fbbf24',
                          }}
                        >
                          {v.pipeline_stage || v.status}
                        </span>
                      </div>
                    )}

                    <div className="text-[11px] flex items-center gap-2 flex-wrap" style={{ color: 'var(--text-muted)' }}>
                      <span>{v.filename}</span>
                      {v.duration_seconds > 0 && <span>· {formatTime(v.duration_seconds)}</span>}
                      <span>· Uploaded {new Date(v.created_at).toLocaleDateString()}</span>
                    </div>

                    {v.status === 'ready' && (
                      <div className="text-[11px] flex items-center gap-2 flex-wrap" data-testid="study-status">
                        {[['Quiz', v.quiz_status], ['Flashcards', v.flashcards_status]].map(([label, st]) => (
                          <span
                            key={label}
                            className="px-2 py-0.5 rounded-md"
                            style={{
                              background: st === 'ready' ? 'rgba(16,185,129,0.12)' : st === 'failed' ? 'rgba(239,68,68,0.12)' : 'var(--bg-elevated)',
                              color: st === 'ready' ? '#34d399' : st === 'failed' ? '#fca5a5' : 'var(--text-muted)',
                            }}
                          >
                            {label}: {st === 'ready' ? 'ready' : st === 'failed' ? 'failed' : 'not generated'}
                          </span>
                        ))}
                      </div>
                    )}
                    {v.status === 'ready' && v.study_materials_error && (
                      <div className="text-[11px] text-red-300 bg-red-500/10 border border-red-500/20 rounded-lg px-2.5 py-1 whitespace-pre-line">
                        {v.study_materials_error}
                      </div>
                    )}

                    {v.status === 'failed' && v.failure_reason && (
                      <div className="text-[11px] text-red-300 bg-red-500/10 border border-red-500/20 rounded-lg px-2.5 py-1">
                        {v.failure_reason}
                      </div>
                    )}
                  </div>

                  {/* Folder move + Actions */}
                  <div className="flex items-center gap-2 flex-wrap">
                    <select
                      value={v.folder_id ?? ''}
                      onChange={(e) =>
                        updateMut.mutate({
                          id: v.id,
                          payload: { folder_id: e.target.value ? Number(e.target.value) : null },
                        })
                      }
                      aria-label="Move to folder"
                      className="h-8 px-2.5 rounded-lg text-[11px] outline-none"
                      style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)', color: 'var(--text-secondary)' }}
                    >
                      <option value="">Unfiled</option>
                      {folders.map((f) => (
                        <option key={f.id} value={f.id}>
                          {f.name}
                        </option>
                      ))}
                    </select>

                    <button
                      type="button"
                      onClick={() => togglePubMut.mutate(v)}
                      disabled={togglePubMut.isPending}
                      className="inline-flex items-center gap-1 h-8 px-2.5 rounded-lg text-[11px] font-medium"
                      style={{
                        background: v.is_published ? 'rgba(16,185,129,0.15)' : 'var(--bg-elevated)',
                        border: v.is_published ? '1px solid rgba(16,185,129,0.35)' : '1px solid var(--border-subtle)',
                        color: v.is_published ? '#34d399' : 'var(--text-secondary)',
                      }}
                    >
                      {v.is_published ? <Globe size={11} /> : <Lock size={11} />}
                      {v.is_published ? 'Published' : 'Publish'}
                    </button>

                    <button
                      type="button"
                      onClick={() => {
                        setEditingId(v.id)
                        setEditTitle(v.title)
                      }}
                      title="Rename video"
                      className="h-8 w-8 rounded-lg flex items-center justify-center hover:bg-white/5"
                      style={{ border: '1px solid var(--border-subtle)', color: 'var(--text-muted)' }}
                    >
                      <Pencil size={12} />
                    </button>

                    {(v.status === 'failed' || v.status === 'pending') && (
                      <button
                        type="button"
                        onClick={() => retryMut.mutate(v.id)}
                        title="Process / Retry"
                        className="h-8 w-8 rounded-lg flex items-center justify-center hover:bg-white/5"
                        style={{ border: '1px solid var(--border-subtle)', color: '#fbbf24' }}
                      >
                        <RotateCcw size={12} />
                      </button>
                    )}

                    {v.status === 'ready' && (
                      <button
                        type="button"
                        onClick={() => summaryMut.mutate(v.id)}
                        disabled={summaryMut.isPending}
                        title="Generate summary & chapters"
                        className="h-8 w-8 rounded-lg flex items-center justify-center hover:bg-white/5"
                        style={{ border: '1px solid var(--border-subtle)', color: 'var(--purple-glow)' }}
                      >
                        <Sparkles size={12} />
                      </button>
                    )}

                    {v.status === 'ready' && (
                      <button
                        type="button"
                        onClick={() => {
                          const has = v.quiz_status === 'ready' || v.flashcards_status === 'ready'
                          if (!has || window.confirm('Replace this video\'s existing quiz and flashcards with new ones?')) {
                            studyMut.mutate({ id: v.id, force: has })
                          }
                        }}
                        disabled={studyMut.isPending}
                        title={v.quiz_status === 'ready' || v.flashcards_status === 'ready' ? 'Regenerate quiz & flashcards' : 'Generate quiz & flashcards'}
                        className="h-8 w-8 rounded-lg flex items-center justify-center hover:bg-white/5"
                        style={{ border: '1px solid var(--border-subtle)', color: '#f59e0b' }}
                      >
                        <BookOpenCheck size={12} />
                      </button>
                    )}

                    <Link
                      to={`/learn/video/${v.id}?preview=1`}
                      title="Open video workspace"
                      className="h-8 w-8 rounded-lg flex items-center justify-center hover:bg-white/5"
                      style={{ border: '1px solid var(--border-subtle)', color: 'var(--cyan-soft)' }}
                    >
                      <ExternalLink size={12} />
                    </Link>

                    <button
                      type="button"
                      onClick={() => {
                        if (window.confirm(`Delete "${v.title}" permanently?`)) {
                          deleteMut.mutate(v.id)
                        }
                      }}
                      title="Delete video"
                      className="h-8 w-8 rounded-lg flex items-center justify-center hover:bg-red-500/10"
                      style={{ border: '1px solid var(--border-subtle)', color: '#f87171' }}
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                </GlassPanel>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}

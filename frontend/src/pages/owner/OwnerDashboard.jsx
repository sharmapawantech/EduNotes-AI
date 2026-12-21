// src/pages/owner/OwnerDashboard.jsx
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  Film,
  FolderOpen,
  Globe,
  Lock,
  Loader2,
  AlertTriangle,
  Upload,
  ArrowRight,
  CheckCircle2,
} from 'lucide-react'
import AmbientOrbs from '../../components/common/AmbientOrbs'
import GlassPanel from '../../components/common/GlassPanel'
import { getOwnerDashboard } from '../../api/videos.api'
import { formatTime } from '../../utils/utils'

function StatusPill({ status, isPublished }) {
  if (isPublished) {
    return (
      <span
        className="inline-flex items-center gap-1 text-[10px] px-2 py-0.5 rounded-full font-medium"
        style={{ background: 'rgba(16,185,129,0.15)', color: '#34d399', border: '1px solid rgba(16,185,129,0.3)' }}
      >
        <Globe size={9} /> Published
      </span>
    )
  }
  const map = {
    ready: { color: '#22d3ee', bg: 'rgba(6,182,212,0.15)', label: 'Ready (Draft)' },
    processing: { color: '#f59e0b', bg: 'rgba(245,158,11,0.15)', label: 'Processing' },
    pending: { color: '#94a3b8', bg: 'rgba(148,163,184,0.15)', label: 'Uploaded' },
    failed: { color: '#f87171', bg: 'rgba(239,68,68,0.15)', label: 'Failed' },
    cancelled: { color: '#94a3b8', bg: 'rgba(148,163,184,0.12)', label: 'Cancelled' },
  }
  const cfg = map[status] || map.pending
  return (
    <span
      className="inline-flex items-center gap-1 text-[10px] px-2 py-0.5 rounded-full font-medium"
      style={{ background: cfg.bg, color: cfg.color, border: `1px solid ${cfg.color}33` }}
    >
      {cfg.label}
    </span>
  )
}

export function OwnerDashboard() {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['owner-dashboard'],
    queryFn: getOwnerDashboard,
    refetchInterval: (query) => (query.state.data?.processing_videos > 0 ? 5000 : false),
  })

  const stats = [
    { label: 'Total Videos', value: data?.total_videos ?? 0, icon: Film, color: '#06b6d4' },
    { label: 'Total Folders', value: data?.total_folders ?? 0, icon: FolderOpen, color: '#8b5cf6' },
    { label: 'Published', value: data?.published_videos ?? 0, icon: Globe, color: '#10b981' },
    { label: 'Unpublished', value: data?.unpublished_videos ?? 0, icon: Lock, color: '#94a3b8' },
    { label: 'Processing', value: data?.processing_videos ?? 0, icon: Loader2, color: '#f59e0b' },
    { label: 'Failed', value: data?.failed_videos ?? 0, icon: AlertTriangle, color: '#ef4444' },
  ]

  const recent = data?.recent_videos || []

  return (
    <div className="min-h-full relative" style={{ background: 'var(--bg-base)' }}>
      <AmbientOrbs variant="dashboard" />

      <div className="relative z-10 max-w-6xl mx-auto px-4 sm:px-6 pt-8 pb-16 space-y-8">
        <div className="flex items-start justify-between flex-wrap gap-4">
          <div>
            <div className="text-[11px] uppercase tracking-widest mb-1" style={{ color: 'var(--text-muted)' }}>
              Personal Owner Studio
            </div>
            <h1 className="text-3xl font-bold text-white" style={{ fontFamily: 'var(--font-display)' }}>
              Dashboard
            </h1>
            <p className="text-xs mt-1" style={{ color: 'var(--text-secondary)' }}>
              Manage uploads, folders, processing status, and public visibility.
            </p>
          </div>

          <Link
            to="/owner/upload"
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl text-xs font-semibold transition-transform hover:scale-[1.02]"
            style={{
              background: 'linear-gradient(135deg, var(--cyan-glow), var(--emerald-glow))',
              color: '#000',
              fontFamily: 'var(--font-display)',
              boxShadow: '0 0 24px rgba(6,182,212,0.25)',
            }}
          >
            <Upload size={14} /> Upload Video
          </Link>
        </div>

        {isError && (
          <GlassPanel className="p-4 text-xs text-red-300">
            Could not load dashboard metrics. Check backend connectivity.
          </GlassPanel>
        )}

        {/* Stats Grid */}
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
          {stats.map((s) => (
            <GlassPanel key={s.label} className="p-4">
              <div
                className="w-8 h-8 rounded-xl flex items-center justify-center mb-3"
                style={{ background: `${s.color}18`, border: `1px solid ${s.color}35` }}
              >
                <s.icon size={15} style={{ color: s.color }} />
              </div>
              <div className="text-2xl font-bold text-white" style={{ fontFamily: 'var(--font-display)' }}>
                {isLoading ? '—' : s.value}
              </div>
              <div className="text-[11px] mt-0.5" style={{ color: 'var(--text-muted)' }}>
                {s.label}
              </div>
            </GlassPanel>
          ))}
        </div>

        {/* Quick actions */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <Link to="/owner/upload">
            <GlassPanel className="p-5 hover:border-cyan-500/40 transition-colors flex items-center gap-3">
              <div className="w-10 h-10 rounded-xl flex items-center justify-center" style={{ background: 'var(--cyan-dim)', color: 'var(--cyan-soft)' }}>
                <Upload size={18} />
              </div>
              <div className="flex-1">
                <div className="text-sm font-semibold text-white" style={{ fontFamily: 'var(--font-display)' }}>Quick Upload</div>
                <div className="text-xs" style={{ color: 'var(--text-muted)' }}>Add a new MP4 lecture</div>
              </div>
              <ArrowRight size={14} style={{ color: 'var(--text-muted)' }} />
            </GlassPanel>
          </Link>
          <Link to="/owner/folders">
            <GlassPanel className="p-5 hover:border-purple-500/40 transition-colors flex items-center gap-3">
              <div className="w-10 h-10 rounded-xl flex items-center justify-center" style={{ background: 'var(--purple-dim)', color: 'var(--purple-glow)' }}>
                <FolderOpen size={18} />
              </div>
              <div className="flex-1">
                <div className="text-sm font-semibold text-white" style={{ fontFamily: 'var(--font-display)' }}>Manage Folders</div>
                <div className="text-xs" style={{ color: 'var(--text-muted)' }}>Create, rename &amp; organize</div>
              </div>
              <ArrowRight size={14} style={{ color: 'var(--text-muted)' }} />
            </GlassPanel>
          </Link>
          <Link to="/owner/videos">
            <GlassPanel className="p-5 hover:border-emerald-500/40 transition-colors flex items-center gap-3">
              <div className="w-10 h-10 rounded-xl flex items-center justify-center" style={{ background: 'var(--emerald-dim)', color: 'var(--emerald-soft)' }}>
                <CheckCircle2 size={18} />
              </div>
              <div className="flex-1">
                <div className="text-sm font-semibold text-white" style={{ fontFamily: 'var(--font-display)' }}>Publish Library</div>
                <div className="text-xs" style={{ color: 'var(--text-muted)' }}>Review &amp; toggle visibility</div>
              </div>
              <ArrowRight size={14} style={{ color: 'var(--text-muted)' }} />
            </GlassPanel>
          </Link>
        </div>

        {/* Recently uploaded */}
        <GlassPanel className="p-6 space-y-4">
          <div className="flex items-center justify-between">
            <div className="text-xs uppercase tracking-widest" style={{ color: 'var(--text-muted)' }}>
              Recently Uploaded Videos
            </div>
            <Link to="/owner/videos" className="text-xs hover:underline" style={{ color: 'var(--cyan-soft)' }}>
              Manage all →
            </Link>
          </div>

          {isLoading ? (
            <div className="py-8 text-center text-xs" style={{ color: 'var(--text-muted)' }}>Loading…</div>
          ) : recent.length === 0 ? (
            <div className="py-10 text-center space-y-2">
              <div className="text-sm font-semibold text-white" style={{ fontFamily: 'var(--font-display)' }}>
                No videos uploaded yet
              </div>
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                Upload your first educational video to start transcribing and indexing with AI.
              </p>
            </div>
          ) : (
            <div className="divide-y" style={{ borderColor: 'var(--border-dim)' }}>
              {recent.map((v) => (
                <div key={v.id} className="py-3 flex items-center justify-between gap-4 flex-wrap">
                  <div className="min-w-0 flex-1">
                    <Link
                      to={`/learn/video/${v.id}?preview=1`}
                      className="text-sm font-medium text-white hover:underline block truncate"
                      style={{ fontFamily: 'var(--font-display)' }}
                    >
                      {v.title}
                    </Link>
                    <div className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      {v.pipeline_stage ? `Stage: ${v.pipeline_stage}` : v.filename}
                      {v.duration_seconds ? ` · ${formatTime(v.duration_seconds)}` : ''}
                      {v.created_at ? ` · ${new Date(v.created_at).toLocaleDateString()}` : ''}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusPill status={v.status} isPublished={v.is_published} />
                    <Link
                      to={`/learn/video/${v.id}?preview=1`}
                      className="text-[11px] px-2.5 py-1 rounded-lg hover:bg-white/5"
                      style={{ border: '1px solid var(--border-subtle)', color: 'var(--text-secondary)' }}
                    >
                      Open
                    </Link>
                  </div>
                </div>
              ))}
            </div>
          )}
        </GlassPanel>
      </div>
    </div>
  )
}

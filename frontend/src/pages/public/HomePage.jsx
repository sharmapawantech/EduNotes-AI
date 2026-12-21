// src/pages/public/HomePage.jsx
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { motion } from 'framer-motion'
import { useQuery } from '@tanstack/react-query'
import { ArrowRight, FolderOpen, MessageSquare, Search, BookOpen, Sparkles } from 'lucide-react'
import AmbientOrbs from '../../components/common/AmbientOrbs'
import GlassPanel from '../../components/common/GlassPanel'
import VideoCard from '../../components/workspace/VideoCard'
import { getPublicVideos } from '../../api/videos.api'
import { getPublicFolders } from '../../api/folders.api'

const FEATURES = [
  {
    icon: Search,
    title: 'Search across every lecture',
    desc: 'Find any topic in titles, descriptions and transcripts, then jump straight to the moment it is explained.',
    color: '#06b6d4',
  },
  {
    icon: MessageSquare,
    title: 'A tutor that shows its sources',
    desc: 'Ask questions about a video and get answers grounded in its transcript, with timestamp citations you can click.',
    color: '#10b981',
  },
  {
    icon: BookOpen,
    title: 'Summaries, flashcards and quizzes',
    desc: 'Review chapters and a summary, flip through flashcards, and check your understanding with a graded quiz.',
    color: '#8b5cf6',
  },
]

export function HomePage() {
  const navigate = useNavigate()
  const [heroQuery, setHeroQuery] = useState('')

  const submitSearch = (e) => {
    e.preventDefault()
    const q = heroQuery.trim()
    navigate(q ? `/explore?q=${encodeURIComponent(q)}` : '/explore')
  }

  const { data: videoData, isLoading: videosLoading, isError: videosError } = useQuery({
    queryKey: ['public-videos', 'featured'],
    queryFn: () => getPublicVideos({ sort: 'published', page: 1, page_size: 6 }),
  })

  const { data: folders = [] } = useQuery({
    queryKey: ['public-folders'],
    queryFn: () => getPublicFolders(),
  })

  const videos = videoData?.items || []

  return (
    <div className="relative flex-1" style={{ background: 'var(--bg-base)' }}>
      <AmbientOrbs variant="dashboard" />

      <div className="relative z-10 max-w-7xl mx-auto px-4 sm:px-6 pt-16 pb-20 space-y-16">
        {/* Hero */}
        <motion.section
          initial={{ opacity: 0, y: 18 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.55 }}
          className="text-center max-w-3xl mx-auto space-y-6"
        >
          <div
            className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full text-xs"
            style={{
              background: 'var(--cyan-dim)',
              border: '1px solid rgba(6,182,212,0.28)',
              color: 'var(--cyan-soft)',
              fontFamily: 'var(--font-display)',
            }}
          >
            <Sparkles size={12} />
            AI-Powered Personal Video Learning
          </div>

          <h1
            className="text-4xl sm:text-5xl lg:text-6xl font-bold leading-tight text-white"
            style={{ fontFamily: 'var(--font-display)' }}
          >
            Turn videos into{' '}
            <span
              style={{
                background: 'linear-gradient(90deg, var(--cyan-glow), var(--emerald-glow))',
                WebkitBackgroundClip: 'text',
                WebkitTextFillColor: 'transparent',
              }}
            >
              searchable knowledge
            </span>
          </h1>

          <p className="text-base max-w-2xl mx-auto" style={{ color: 'var(--text-secondary)' }}>
            Search across every published lecture, jump to the exact moment a topic is explained, ask an AI tutor that
            cites its sources, and test yourself with flashcards and quizzes — no signup required.
          </p>

          <form onSubmit={submitSearch} role="search" className="max-w-xl mx-auto flex gap-2">
            <label htmlFor="hero-search" className="sr-only">
              Search the knowledge library
            </label>
            <input
              id="hero-search"
              type="search"
              value={heroQuery}
              onChange={(e) => setHeroQuery(e.target.value)}
              placeholder="Try “database normalization” or “TCP handshake”…"
              className="flex-1 h-12 px-4 rounded-xl text-sm outline-none focus-visible:ring-2"
              style={{
                background: 'var(--bg-elevated)',
                border: '1px solid var(--border-subtle)',
                color: 'var(--text-primary)',
              }}
            />
            <button
              type="submit"
              className="inline-flex items-center gap-2 px-5 h-12 rounded-xl text-sm font-semibold transition-transform hover:scale-[1.02] focus-visible:outline focus-visible:outline-2"
              style={{
                background: 'linear-gradient(135deg, var(--cyan-glow), var(--emerald-glow))',
                color: '#000',
                fontFamily: 'var(--font-display)',
              }}
            >
              <Search size={15} /> Search
            </button>
          </form>

          <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
            <Link
              to="/explore"
              className="inline-flex items-center gap-2 px-6 py-3 rounded-xl text-sm font-semibold transition-transform hover:scale-[1.02]"
              style={{
                background: 'linear-gradient(135deg, var(--cyan-glow), var(--emerald-glow))',
                color: '#000',
                fontFamily: 'var(--font-display)',
                boxShadow: '0 0 28px rgba(6,182,212,0.25)',
              }}
            >
              Browse all videos <ArrowRight size={15} />
            </Link>
            {folders.length > 0 && (
              <Link
                to={`/folders/${folders[0].id}`}
                className="inline-flex items-center gap-2 px-5 py-3 rounded-xl text-sm font-medium transition-colors hover:bg-white/5"
                style={{
                  border: '1px solid var(--border-muted)',
                  color: 'var(--text-primary)',
                  fontFamily: 'var(--font-display)',
                }}
              >
                <FolderOpen size={15} /> Browse Folders
              </Link>
            )}
          </div>
        </motion.section>

        {/* Feature highlights */}
        <section className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {FEATURES.map((f) => (
            <GlassPanel key={f.title} className="p-6">
              <div
                className="w-10 h-10 rounded-xl flex items-center justify-center mb-4"
                style={{ background: `${f.color}18`, border: `1px solid ${f.color}35` }}
              >
                <f.icon size={18} style={{ color: f.color }} />
              </div>
              <h3
                className="text-sm font-semibold mb-1.5"
                style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}
              >
                {f.title}
              </h3>
              <p className="text-xs leading-relaxed" style={{ color: 'var(--text-secondary)' }}>
                {f.desc}
              </p>
            </GlassPanel>
          ))}
        </section>

        {/* Folders */}
        {folders.length > 0 && (
          <section className="space-y-4">
            <div className="flex items-end justify-between">
              <div>
                <div className="text-[11px] uppercase tracking-widest" style={{ color: 'var(--text-muted)' }}>
                  Library
                </div>
                <h2 className="text-2xl font-bold text-white" style={{ fontFamily: 'var(--font-display)' }}>
                  Browse by Folder
                </h2>
              </div>
              <Link to="/explore" className="text-xs hover:underline" style={{ color: 'var(--cyan-soft)' }}>
                View all →
              </Link>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              {folders.map((folder) => (
                <Link key={folder.id} to={`/folders/${folder.id}`}>
                  <GlassPanel className="p-4 h-full transition-colors hover:border-cyan-500/40">
                    <div className="flex items-center gap-3 mb-2">
                      <div
                        className="w-9 h-9 rounded-xl flex items-center justify-center flex-shrink-0"
                        style={{ background: 'var(--cyan-dim)', color: 'var(--cyan-soft)' }}
                      >
                        <FolderOpen size={16} />
                      </div>
                      <div className="min-w-0">
                        <div
                          className="text-sm font-semibold truncate"
                          style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}
                        >
                          {folder.name}
                        </div>
                        <div className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                          {folder.published_video_count} {folder.published_video_count === 1 ? 'video' : 'videos'}
                        </div>
                      </div>
                    </div>
                    {folder.description && (
                      <p className="text-xs line-clamp-2" style={{ color: 'var(--text-secondary)' }}>
                        {folder.description}
                      </p>
                    )}
                  </GlassPanel>
                </Link>
              ))}
            </div>
          </section>
        )}

        {/* Featured videos */}
        <section className="space-y-4">
          <div className="flex items-end justify-between">
            <div>
              <div className="text-[11px] uppercase tracking-widest" style={{ color: 'var(--text-muted)' }}>
                Latest Lectures
              </div>
              <h2 className="text-2xl font-bold text-white" style={{ fontFamily: 'var(--font-display)' }}>
                Published Videos
              </h2>
            </div>
            <Link to="/explore" className="text-xs hover:underline" style={{ color: 'var(--cyan-soft)' }}>
              Explore library →
            </Link>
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
          ) : videosError ? (
            <GlassPanel className="p-10 text-center text-xs" style={{ color: 'var(--text-secondary)' }}>
              Could not load published videos right now. Please try again in a moment.
            </GlassPanel>
          ) : videos.length === 0 ? (
            <GlassPanel className="p-12 text-center space-y-2">
              <div className="text-sm font-semibold" style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}>
                No published videos yet
              </div>
              <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                Check back soon — the owner has not published any lectures yet.
              </p>
            </GlassPanel>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              {videos.map((v, i) => (
                <VideoCard key={v.id} video={v} index={i} view="grid" />
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  )
}

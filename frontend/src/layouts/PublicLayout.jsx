// src/layouts/PublicLayout.jsx
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom'
import { BookOpen, Compass, LayoutDashboard, LogIn, Search } from 'lucide-react'
import { useState } from 'react'
import { useAuthStore } from '../store/authStore'

export function PublicLayout() {
  const { token, user } = useAuthStore()
  const isOwner = !!token && user?.role === 'admin'
  const navigate = useNavigate()
  const [search, setSearch] = useState('')

  const handleSearch = (e) => {
    e.preventDefault()
    const q = search.trim()
    navigate(q ? `/explore?q=${encodeURIComponent(q)}` : '/explore')
  }

  return (
    <div className="min-h-screen flex flex-col" style={{ background: 'var(--bg-void)' }}>
      {/* Top public navbar */}
      <header
        className="sticky top-0 z-40 h-16 flex items-center"
        style={{
          background: 'rgba(8,11,16,0.85)',
          backdropFilter: 'blur(20px)',
          borderBottom: '1px solid var(--border-dim)',
        }}
      >
        <div className="max-w-7xl w-full mx-auto px-4 sm:px-6 flex items-center justify-between gap-4">
          <Link to="/" className="flex items-center gap-2.5 flex-shrink-0">
            <div
              className="w-8 h-8 rounded-lg flex items-center justify-center"
              style={{
                background: 'linear-gradient(135deg, var(--cyan-glow), var(--emerald-glow))',
                boxShadow: '0 0 18px rgba(6,182,212,0.3)',
              }}
            >
              <BookOpen size={15} strokeWidth={2.4} className="text-black" />
            </div>
            <div>
              <div
                className="text-sm font-bold leading-none"
                style={{ fontFamily: 'var(--font-display)', color: 'var(--text-primary)' }}
              >
                EduNotes <span style={{ color: 'var(--cyan-glow)' }}>AI</span>
              </div>
              <div className="text-[10px]" style={{ color: 'var(--text-muted)' }}>
                Video knowledge platform
              </div>
            </div>
          </Link>

          <form onSubmit={handleSearch} className="hidden md:flex flex-1 max-w-md relative">
            <Search
              size={14}
              className="absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none"
              style={{ color: 'var(--text-muted)' }}
            />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search lectures, topics, transcripts…"
              aria-label="Search the knowledge library"
              className="w-full h-9 pl-9 pr-4 text-xs rounded-xl outline-none transition-colors"
              style={{
                background: 'var(--bg-elevated)',
                border: '1px solid var(--border-subtle)',
                color: 'var(--text-primary)',
                fontFamily: 'var(--font-body)',
              }}
            />
          </form>

          <nav className="flex items-center gap-2">
            <NavLink
              to="/explore"
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium transition-colors"
              style={({ isActive }) => ({
                color: isActive ? 'var(--cyan-soft)' : 'var(--text-secondary)',
                background: isActive ? 'var(--cyan-dim)' : 'transparent',
                border: isActive ? '1px solid rgba(6,182,212,0.25)' : '1px solid transparent',
                fontFamily: 'var(--font-display)',
              })}
            >
              <Compass size={13} />
              <span className="hidden sm:inline">Explore</span>
            </NavLink>

            {isOwner ? (
              <Link
                to="/owner"
                className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-semibold transition-transform hover:scale-[1.02]"
                style={{
                  background: 'linear-gradient(135deg, rgba(6,182,212,0.22), rgba(16,185,129,0.16))',
                  border: '1px solid rgba(6,182,212,0.35)',
                  color: 'var(--cyan-soft)',
                  fontFamily: 'var(--font-display)',
                }}
              >
                <LayoutDashboard size={13} />
                <span>Studio</span>
              </Link>
            ) : (
              <Link
                to="/login"
                className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-medium transition-colors hover:bg-white/5"
                style={{
                  border: '1px solid var(--border-subtle)',
                  color: 'var(--text-secondary)',
                  fontFamily: 'var(--font-display)',
                }}
              >
                <LogIn size={13} />
                <span>Owner</span>
              </Link>
            )}
          </nav>
        </div>
      </header>

      <main className="flex-1 flex flex-col">
        <Outlet />
      </main>

      <footer
        className="py-6 text-center text-xs"
        style={{
          borderTop: '1px solid var(--border-dim)',
          color: 'var(--text-muted)',
          background: 'var(--bg-base)',
        }}
      >
        EduNotes AI — Personal AI-Powered Video Learning &amp; Knowledge Management Platform
      </footer>
    </div>
  )
}

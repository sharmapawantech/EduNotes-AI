// src/components/layout/Navbar.jsx
import { Link } from 'react-router-dom'
import { Menu, Sparkles, Upload, LogOut } from 'lucide-react'
import { useAuthStore } from '../../store/authStore'
import { useAuth } from '../../hooks/useAuth'

export function Navbar({ onMenuToggle }) {
  const { user } = useAuthStore()
  const { logout } = useAuth()
  const displayName = user?.full_name || user?.email || 'Owner'

  return (
    <header
      className="relative flex items-center justify-between px-4 lg:px-6 h-14 flex-shrink-0"
      style={{ background: 'var(--bg-surface)', borderBottom: '1px solid var(--border-dim)', zIndex: 20 }}
    >
      <div className="flex items-center gap-3">
        <button
          onClick={onMenuToggle}
          className="lg:hidden p-2 rounded-lg hover:bg-white/5"
          style={{ color: 'var(--text-secondary)' }}
          aria-label="Toggle menu"
        >
          <Menu size={16} />
        </button>
        <div
          className="hidden sm:flex items-center gap-2 px-3 py-1 rounded-full"
          style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)' }}
        >
          <div className="w-1.5 h-1.5 rounded-full" style={{ background: 'var(--emerald-glow)' }} />
          <span className="text-xs" style={{ color: 'var(--text-secondary)', fontFamily: 'var(--font-display)' }}>
            Single-Owner Studio
          </span>
          <Sparkles size={10} style={{ color: 'var(--cyan-glow)' }} />
        </div>
      </div>

      <div className="flex items-center gap-2.5">
        <Link
          to="/owner/upload"
          className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold transition-transform hover:scale-[1.02]"
          style={{
            background: 'var(--cyan-dim)',
            border: '1px solid rgba(6,182,212,0.3)',
            color: 'var(--cyan-soft)',
            fontFamily: 'var(--font-display)',
          }}
        >
          <Upload size={12} />
          <span className="hidden sm:inline">Upload Video</span>
        </Link>

        <div className="hidden sm:flex items-center gap-2 pl-2" style={{ borderLeft: '1px solid var(--border-subtle)' }}>
          <span className="text-xs font-medium max-w-[140px] truncate" style={{ color: 'var(--text-secondary)' }}>
            {displayName}
          </span>
          <button
            onClick={logout}
            title="Sign out"
            className="p-2 rounded-lg hover:bg-red-500/10 transition-colors"
            style={{ color: 'var(--text-muted)' }}
          >
            <LogOut size={14} />
          </button>
        </div>
      </div>
    </header>
  )
}

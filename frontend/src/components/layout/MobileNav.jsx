// src/components/layout/MobileNav.jsx
import { NavLink } from 'react-router-dom'
import { LayoutDashboard, Film, FolderOpen, Upload } from 'lucide-react'

const OWNER_TABS = [
  { to: '/owner', icon: LayoutDashboard, label: 'Home' },
  { to: '/owner/videos', icon: Film, label: 'Videos' },
  { to: '/owner/folders', icon: FolderOpen, label: 'Folders' },
  { to: '/owner/upload', icon: Upload, label: 'Upload' },
]

export function MobileNav() {
  return (
    <nav
      className="fixed bottom-0 left-0 right-0 z-50 lg:hidden flex items-center justify-around px-2 py-2"
      style={{
        background: 'rgba(8,11,16,0.92)',
        backdropFilter: 'blur(20px)',
        borderTop: '1px solid var(--border-dim)',
      }}
    >
      {OWNER_TABS.map(({ to, icon: Icon, label }) => (
        <NavLink
          key={to}
          to={to}
          end={to === '/owner'}
          className="flex flex-col items-center gap-1 px-3 py-1.5 rounded-xl transition-all duration-200"
        >
          {({ isActive }) => (
            <>
              <Icon
                size={18}
                style={{ color: isActive ? 'var(--cyan-glow)' : 'var(--text-muted)' }}
                strokeWidth={isActive ? 2 : 1.5}
              />
              <span
                className="text-xs"
                style={{
                  color: isActive ? 'var(--cyan-glow)' : 'var(--text-muted)',
                  fontFamily: 'var(--font-display)',
                  fontSize: '9px',
                }}
              >
                {label}
              </span>
            </>
          )}
        </NavLink>
      ))}
    </nav>
  )
}

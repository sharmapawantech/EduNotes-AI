// src/components/layout/Sidebar.jsx
import { NavLink, Link, useLocation } from 'react-router-dom'
import { motion, AnimatePresence } from 'framer-motion'
import {
  LayoutDashboard,
  Film,
  FolderOpen,
  Upload,
  ExternalLink,
  ChevronRight,
  BookOpen,
  LogOut,
} from 'lucide-react'
import { useAuthStore } from '../../store/authStore'
import { useAuth } from '../../hooks/useAuth'

const OWNER_NAV = [
  { to: '/owner', icon: LayoutDashboard, label: 'Dashboard', sub: 'Library Overview' },
  { to: '/owner/videos', icon: Film, label: 'Videos', sub: 'Manage & Publish' },
  { to: '/owner/folders', icon: FolderOpen, label: 'Folders', sub: 'Organize Topics' },
  { to: '/owner/upload', icon: Upload, label: 'Upload', sub: 'Add New Video' },
]

export function Sidebar({ isOpen, onClose }) {
  const { user } = useAuthStore()
  const { logout } = useAuth()
  const displayName = user?.full_name || user?.email || 'Owner'

  return (
    <>
      <AnimatePresence>
        {isOpen && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-30 lg:hidden"
            style={{ background: 'rgba(4,5,7,0.8)', backdropFilter: 'blur(4px)' }}
            onClick={onClose}
          />
        )}
      </AnimatePresence>

      <motion.aside
        initial={false}
        animate={{ x: isOpen ? 0 : '-100%' }}
        transition={{ type: 'spring', stiffness: 300, damping: 30 }}
        className="fixed top-0 left-0 h-full z-40 flex flex-col lg:translate-x-0 lg:static lg:z-auto"
        style={{
          width: '240px',
          background: 'linear-gradient(180deg, var(--bg-surface) 0%, var(--bg-base) 100%)',
          borderRight: '1px solid var(--border-dim)',
        }}
      >
        {/* Brand */}
        <Link to="/" className="px-5 pt-6 pb-4 flex items-center gap-3">
          <div
            className="w-8 h-8 rounded-lg flex items-center justify-center"
            style={{
              background: 'linear-gradient(135deg, var(--cyan-glow), var(--emerald-glow))',
              boxShadow: '0 0 20px rgba(6,182,212,0.3)',
            }}
          >
            <BookOpen size={14} strokeWidth={2.5} className="text-black" />
          </div>
          <div>
            <div
              className="text-sm font-bold tracking-tight leading-none"
              style={{ fontFamily: 'var(--font-display)', color: 'var(--text-primary)' }}
            >
              EduNotes <span style={{ color: 'var(--cyan-glow)' }}>AI</span>
            </div>
            <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
              Owner Studio
            </div>
          </div>
        </Link>

        <div style={{ height: '1px', background: 'var(--border-dim)', margin: '0 20px' }} />

        {/* Owner chip */}
        <div className="px-4 py-3">
          <div
            className="rounded-xl p-3 flex items-center gap-3"
            style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)' }}
          >
            <div
              className="w-8 h-8 rounded-lg flex items-center justify-center text-xs font-bold flex-shrink-0"
              style={{
                background: 'var(--purple-dim)',
                color: 'var(--purple-glow)',
                fontFamily: 'var(--font-display)',
                border: '1px solid rgba(139,92,246,0.3)',
              }}
            >
              {displayName[0]?.toUpperCase() || 'O'}
            </div>
            <div className="min-w-0 flex-1">
              <div
                className="text-xs font-semibold truncate"
                style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}
              >
                {displayName}
              </div>
              <div
                className="text-[10px] px-1.5 py-0.5 rounded-full inline-flex items-center mt-0.5"
                style={{ background: 'var(--purple-dim)', color: 'var(--purple-glow)' }}
              >
                Owner
              </div>
            </div>
          </div>
        </div>

        {/* Navigation */}
        <nav className="flex-1 px-3 pb-4 overflow-y-auto">
          <div className="mb-2 px-2">
            <span
              className="text-[10px] font-semibold tracking-widest uppercase"
              style={{ color: 'var(--text-dim)', fontFamily: 'var(--font-display)' }}
            >
              Manage
            </span>
          </div>
          <div className="space-y-0.5">
            {OWNER_NAV.map((item, i) => (
              <NavItem key={item.to} item={item} delay={0.04 * i} onClick={onClose} />
            ))}
          </div>

          <div className="mt-6 mb-2 px-2">
            <span
              className="text-[10px] font-semibold tracking-widest uppercase"
              style={{ color: 'var(--text-dim)', fontFamily: 'var(--font-display)' }}
            >
              Public Site
            </span>
          </div>
          <Link
            to="/explore"
            onClick={onClose}
            className="flex items-center gap-3 px-3 py-2.5 rounded-xl text-xs transition-colors hover:bg-white/5"
            style={{ color: 'var(--text-secondary)' }}
          >
            <ExternalLink size={14} />
            <span>View Public Library</span>
          </Link>
        </nav>

        {/* Sign out */}
        <div className="p-3" style={{ borderTop: '1px solid var(--border-dim)' }}>
          <button
            onClick={logout}
            className="w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-xs transition-colors hover:bg-red-500/10"
            style={{ color: 'var(--text-secondary)' }}
          >
            <LogOut size={15} />
            <span className="font-medium">Sign Out</span>
          </button>
        </div>
      </motion.aside>
    </>
  )
}

function NavItem({ item, delay, onClick }) {
  const location = useLocation()
  const exactOnly = item.to === '/owner'
  const active = exactOnly
    ? location.pathname === '/owner'
    : location.pathname === item.to || location.pathname.startsWith(item.to + '/')

  return (
    <motion.div
      initial={{ opacity: 0, x: -10 }}
      animate={{ opacity: 1, x: 0 }}
      transition={{ delay: 0.08 + delay }}
    >
      <NavLink to={item.to} onClick={onClick}>
        <div
          className="relative flex items-center gap-3 px-3 py-2.5 rounded-xl transition-all duration-200 cursor-pointer"
          style={{
            background: active ? 'rgba(6,182,212,0.08)' : 'transparent',
            border: active ? '1px solid rgba(6,182,212,0.25)' : '1px solid transparent',
          }}
        >
          {active && (
            <motion.div
              layoutId="owner-nav-indicator"
              className="absolute left-0 top-1/2 -translate-y-1/2 w-0.5 h-4 rounded-full"
              style={{ background: 'var(--cyan-glow)', boxShadow: '0 0 8px var(--cyan-glow)' }}
            />
          )}
          <div
            className="flex items-center justify-center w-7 h-7 rounded-lg"
            style={{
              background: active ? 'var(--cyan-dim)' : 'transparent',
              color: active ? 'var(--cyan-soft)' : 'var(--text-muted)',
            }}
          >
            <item.icon size={14} strokeWidth={active ? 2 : 1.5} />
          </div>
          <div className="min-w-0 flex-1">
            <div
              className="text-xs font-semibold leading-none"
              style={{
                color: active ? 'var(--text-primary)' : 'var(--text-secondary)',
                fontFamily: 'var(--font-display)',
              }}
            >
              {item.label}
            </div>
            <div className="text-[10px] mt-0.5" style={{ color: 'var(--text-muted)' }}>
              {item.sub}
            </div>
          </div>
          <ChevronRight
            size={10}
            style={{ color: 'var(--cyan-glow)', opacity: active ? 1 : 0 }}
          />
        </div>
      </NavLink>
    </motion.div>
  )
}

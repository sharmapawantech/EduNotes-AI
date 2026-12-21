// src/components/layout/AppShell.jsx
import { useState } from 'react'
import { Outlet, useLocation } from 'react-router-dom'
import { motion, AnimatePresence } from 'framer-motion'
import { Sidebar } from '../components/layout/Sidebar'
import { Navbar } from '../components/layout/Navbar'
import { MobileNav } from '../components/layout/MobileNav'

export function AppShell() {
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const location = useLocation()

  // fix: PROD-3 — VideoPlayer needs overflow-hidden; default overflow-y-auto fights h-full panels
  const isVideoPlayer = location.pathname.startsWith("/learn/video/")

  return (
    <div
      className="flex h-screen overflow-hidden"
      style={{ background: 'var(--bg-void)' }}
    >
      {/* Ambient background orbs */}
      <div
        className="fixed pointer-events-none z-0"
        style={{
          top: '-20%',
          left: '-10%',
          width: '600px',
          height: '600px',
          borderRadius: '50%',
          background: 'radial-gradient(circle, rgba(6,182,212,0.03) 0%, transparent 70%)',
          filter: 'blur(40px)',
        }}
      />
      <div
        className="fixed pointer-events-none z-0"
        style={{
          bottom: '-10%',
          right: '10%',
          width: '400px',
          height: '400px',
          borderRadius: '50%',
          background: 'radial-gradient(circle, rgba(139,92,246,0.04) 0%, transparent 70%)',
          filter: 'blur(40px)',
        }}
      />

      {/* Sidebar: desktop always visible, mobile controlled */}
      <div className="hidden lg:flex flex-shrink-0" style={{ width: '240px', zIndex: 10 }}>
        <Sidebar isOpen={true} onClose={() => {}} />
      </div>

      {/* Mobile sidebar */}
      <div className="lg:hidden">
        <Sidebar isOpen={sidebarOpen} onClose={() => setSidebarOpen(false)} />
      </div>

      {/* Main content area */}
      <div className="flex flex-col flex-1 min-w-0 relative z-10">
        <Navbar onMenuToggle={() => setSidebarOpen(prev => !prev)} />

        {/* Page content */}
        <main
          className={`flex-1 pb-20 lg:pb-0 ${isVideoPlayer ? "overflow-hidden" : "overflow-y-auto"}`}
          style={{ background: 'var(--bg-base)' }}
        >
          {/* Subtle grid overlay */}
          <div
            className="absolute inset-0 pointer-events-none opacity-30"
            style={{
              backgroundImage: `
                linear-gradient(rgba(6,182,212,0.015) 1px, transparent 1px),
                linear-gradient(90deg, rgba(6,182,212,0.015) 1px, transparent 1px)
              `,
              backgroundSize: '48px 48px',
              zIndex: 0,
            }}
          />

          <AnimatePresence mode="wait">
            <motion.div
              key={location.pathname}
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -6 }}
              transition={{ duration: 0.3, ease: [0.4, 0, 0.2, 1] }}
              className="relative z-10 h-full"
            >
              <Outlet />
            </motion.div>
          </AnimatePresence>
        </main>
      </div>

      {/* Mobile bottom nav */}
      <MobileNav />
    </div>
  )
}

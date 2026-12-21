// src/pages/auth/Login.jsx
import { useState } from 'react'
import { Link, Navigate } from 'react-router-dom'
import { motion } from 'framer-motion'
import { ArrowLeft, Lock } from 'lucide-react'
import { useAuth } from '../../hooks/useAuth'

export function Login() {
  const { login, isLoading, isOwner } = useAuth()
  const [form, setForm] = useState({ email: '', password: '' })

  if (isOwner) {
    return <Navigate to="/owner" replace />
  }

  const handle = (e) => {
    e.preventDefault()
    login(form)
  }

  return (
    <div
      className="min-h-screen flex items-center justify-center relative overflow-hidden px-4"
      style={{ background: 'var(--bg-void)' }}
    >
      <div className="absolute inset-0 pointer-events-none">
        <div
          className="absolute top-[-20%] left-[-10%] w-96 h-96 rounded-full"
          style={{ background: 'radial-gradient(circle, rgba(6,182,212,0.08) 0%, transparent 70%)', filter: 'blur(60px)' }}
        />
        <div
          className="absolute bottom-[-10%] right-[-5%] w-80 h-80 rounded-full"
          style={{ background: 'radial-gradient(circle, rgba(139,92,246,0.07) 0%, transparent 70%)', filter: 'blur(50px)' }}
        />
      </div>

      <motion.div
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.45 }}
        className="w-full max-w-sm relative z-10"
      >
        <Link
          to="/"
          className="inline-flex items-center gap-1.5 text-xs mb-4 transition-colors hover:text-white"
          style={{ color: 'var(--text-muted)' }}
        >
          <ArrowLeft size={13} /> Back to EduNotes AI
        </Link>

        <div
          className="rounded-3xl p-8"
          style={{
            background: 'rgba(13,17,23,0.85)',
            backdropFilter: 'blur(24px)',
            border: '1px solid var(--border-subtle)',
          }}
        >
          <div className="text-center mb-7">
            <div
              className="inline-flex items-center justify-center w-12 h-12 rounded-2xl mb-4"
              style={{
                background: 'linear-gradient(135deg, var(--cyan-glow), var(--emerald-glow))',
                boxShadow: '0 0 30px rgba(6,182,212,0.3)',
              }}
            >
              <Lock size={20} className="text-black" />
            </div>
            <h1 className="text-xl font-bold" style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}>
              Owner Sign In
            </h1>
            <p className="text-xs mt-1" style={{ color: 'var(--text-muted)' }}>
              Sign in to manage videos, folders, and publishing.
            </p>
          </div>

          <form onSubmit={handle} className="space-y-4">
            <div>
              <label className="block text-xs mb-1.5" style={{ color: 'var(--text-secondary)', fontFamily: 'var(--font-display)' }}>
                Email
              </label>
              <input
                type="email"
                value={form.email}
                onChange={(e) => setForm((p) => ({ ...p, email: e.target.value }))}
                required
                autoComplete="email"
                placeholder="owner@example.com"
                className="w-full h-10 px-3 text-sm rounded-xl outline-none transition-colors"
                style={{
                  background: 'var(--bg-elevated)',
                  border: '1px solid var(--border-subtle)',
                  color: 'var(--text-primary)',
                }}
              />
            </div>

            <div>
              <label className="block text-xs mb-1.5" style={{ color: 'var(--text-secondary)', fontFamily: 'var(--font-display)' }}>
                Password
              </label>
              <input
                type="password"
                value={form.password}
                onChange={(e) => setForm((p) => ({ ...p, password: e.target.value }))}
                required
                autoComplete="current-password"
                placeholder="••••••••"
                className="w-full h-10 px-3 text-sm rounded-xl outline-none transition-colors"
                style={{
                  background: 'var(--bg-elevated)',
                  border: '1px solid var(--border-subtle)',
                  color: 'var(--text-primary)',
                }}
              />
            </div>

            <motion.button
              whileHover={{ scale: 1.01 }}
              whileTap={{ scale: 0.98 }}
              type="submit"
              disabled={isLoading}
              className="w-full h-10 rounded-xl text-sm font-semibold transition-all"
              style={{
                background: isLoading
                  ? 'var(--bg-elevated)'
                  : 'linear-gradient(135deg, var(--cyan-glow), var(--emerald-glow))',
                color: isLoading ? 'var(--text-muted)' : '#000',
                fontFamily: 'var(--font-display)',
              }}
            >
              {isLoading ? 'Signing in…' : 'Sign In'}
            </motion.button>
          </form>

          <p className="text-center text-[11px] mt-6 leading-relaxed" style={{ color: 'var(--text-muted)' }}>
            Public visitors can watch published videos and ask AI questions without an account. Public registration is disabled.
          </p>
        </div>
      </motion.div>
    </div>
  )
}

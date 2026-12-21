// src/components/workspace/SearchBar.jsx
import { Search, X } from 'lucide-react'

export default function SearchBar({ value, onChange }) {
  return (
    <div className="relative">
      <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none"
        style={{ color: 'var(--text-muted)' }} />
      <input
        value={value}
        onChange={e => onChange(e.target.value)}
        placeholder="Search videos, topics and transcripts…"
        aria-label="Search the knowledge library"
        type="search"
        className="w-full h-10 pl-9 pr-9 text-sm rounded-xl outline-none transition-all duration-200"
        style={{
          background: 'var(--bg-elevated)',
          border: '1px solid var(--border-subtle)',
          color: 'var(--text-primary)',
          fontFamily: 'var(--font-body)',
        }}
        onFocus={e => (e.target.style.borderColor = 'var(--border-active, rgba(6,182,212,0.35))')}
        onBlur={e  => (e.target.style.borderColor = 'var(--border-subtle)')}
      />
      {value && (
        <button type="button" aria-label="Clear search" onClick={() => onChange('')}
          className="absolute right-3 top-1/2 -translate-y-1/2"
          style={{ color: 'var(--text-muted)' }}>
          <X size={12} />
        </button>
      )}
    </div>
  )
}

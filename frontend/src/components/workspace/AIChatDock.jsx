// src/components/workspace/AIChatDock.jsx
import { useState, useRef, useEffect, useCallback } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { Send, Sparkles, Bot, ChevronRight, RotateCcw } from 'lucide-react'
import { ragChat, getConversations, getConversation } from '../../api/rag.api'
import { apiErrorMessage } from '../../api/auth.api'
import { ChatMessage } from './ChatMessage'

const makeMessageId = () =>
  globalThis.crypto?.randomUUID?.() ?? `msg-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`

const QUICK_PROMPTS = [
  'Summarize the key concept here',
  'Give me a practical example',
  'What are the main takeaways?',
  'Explain this step by step',
]

export function AIChatDock({ onSeek, videoId, videoTitle }) {
  const [messages, setMessages] = useState([])
  const [conversationId, setConversationId] = useState(null)
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const bottomRef = useRef(null)

  // Reset and load latest isolated conversation for this video
  useEffect(() => {
    let active = true
    setMessages([])
    setConversationId(null)
    if (!videoId) return undefined

    getConversations(videoId)
      .then(async (convs) => {
        if (!active || !convs?.length) return
        const latest = convs[0]
        const detail = await getConversation(latest.id)
        if (!active) return
        setConversationId(detail.id)
        setMessages(
          (detail.messages || []).map((m) => ({
            _id: `msg-${m.id}`,
            role: m.role === 'assistant' ? 'ai' : 'user',
            text: m.content,
            chunks: m.citations || [],
          }))
        )
      })
      .catch(() => {
        // Silent — visitor simply starts a fresh conversation
      })

    return () => {
      active = false
    }
  }, [videoId])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, loading])

  const send = useCallback(
    async (query) => {
      const q = (query ?? input).trim()
      if (!q || loading) return

      setInput('')
      setMessages((prev) => [...prev, { role: 'user', text: q, _id: makeMessageId() }])
      setLoading(true)

      try {
        const data = await ragChat({
          query: q,
          video_id: videoId,
          conversation_id: conversationId,
          top_k: 5,
        })
        if (data.conversation_id) {
          setConversationId(data.conversation_id)
        }
        setMessages((prev) => [
          ...prev,
          {
            role: 'ai',
            text: data.answer,
            chunks: data.chunks || [],
            answerMode: data.answer_mode,
            unverifiedTimestamps: data.unverified_timestamps || [],
            _id: makeMessageId(),
          },
        ])
      } catch (err) {
        const msg = apiErrorMessage(err, 'Unable to answer right now. Please try again.')
        setMessages((prev) => [
          ...prev,
          {
            role: 'ai',
            text: msg,
            chunks: [],
            error: true,
            _id: makeMessageId(),
          },
        ])
      } finally {
        setLoading(false)
      }
    },
    [input, loading, videoId, conversationId]
  )

  const handleNewChat = () => {
    setConversationId(null)
    setMessages([])
  }

  const handleKey = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      send()
    }
  }

  return (
    <div
      className="flex flex-col h-full overflow-hidden rounded-2xl"
      style={{ background: 'var(--bg-surface)', border: '1px solid var(--border-subtle)' }}
    >
      {/* Header */}
      <div
        className="flex items-center gap-2.5 px-4 py-3 flex-shrink-0"
        style={{ borderBottom: '1px solid var(--border-dim)' }}
      >
        <div
          className="w-7 h-7 rounded-lg flex items-center justify-center flex-shrink-0"
          style={{
            background: 'linear-gradient(135deg, var(--cyan-dim), var(--purple-dim))',
            border: '1px solid rgba(6,182,212,0.2)',
          }}
        >
          <Sparkles size={12} style={{ color: 'var(--cyan-soft)' }} />
        </div>
        <div className="min-w-0 flex-1">
          <div
            className="text-xs font-semibold tracking-wider uppercase"
            style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}
          >
            AI Assistant
          </div>
          <div className="text-[10px] truncate" style={{ color: 'var(--text-muted)' }}>
            Grounded strictly in this video&apos;s transcript
          </div>
        </div>
        {messages.length > 0 && (
          <button
            type="button"
            onClick={handleNewChat}
            title="Start new conversation"
            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[10px] transition-colors hover:bg-white/5"
            style={{ color: 'var(--text-muted)', border: '1px solid var(--border-subtle)' }}
          >
            <RotateCcw size={10} /> New
          </button>
        )}
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto py-3 px-3 space-y-3" style={{ scrollbarWidth: 'thin' }}>
        {messages.length === 0 && !loading && (
          <div className="flex flex-col items-center justify-center py-8 text-center gap-2">
            <div
              className="w-10 h-10 rounded-xl flex items-center justify-center"
              style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)' }}
            >
              <Bot size={18} style={{ color: 'var(--text-muted)' }} />
            </div>
            <div className="text-xs" style={{ color: 'var(--text-secondary)' }}>
              Ask anything about this lecture
            </div>
            <div className="text-[10px]" style={{ color: 'var(--text-muted)' }}>
              Follow-up questions and clickable timestamps supported
            </div>
          </div>
        )}

        <AnimatePresence initial={false}>
          {messages.map((msg, i) => (
            <ChatMessage
              key={msg._id ?? `${msg.role}-${i}`}
              msg={msg}
              onSeek={onSeek}
              videoTitle={videoTitle}
            />
          ))}
        </AnimatePresence>

        {loading && (
          <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex items-start gap-2">
            <div
              className="w-6 h-6 rounded-lg flex items-center justify-center flex-shrink-0"
              style={{
                background: 'linear-gradient(135deg, var(--cyan-dim), var(--purple-dim))',
                border: '1px solid rgba(6,182,212,0.2)',
              }}
            >
              <Sparkles size={10} style={{ color: 'var(--cyan-soft)' }} />
            </div>
            <div
              className="flex items-center gap-1.5 px-3 py-3 rounded-xl"
              style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)' }}
            >
              {[0, 0.15, 0.3].map((delay, i) => (
                <motion.div
                  key={i}
                  animate={{ y: [0, -4, 0], opacity: [0.4, 1, 0.4] }}
                  transition={{ duration: 0.8, repeat: Infinity, delay }}
                  className="w-1.5 h-1.5 rounded-full"
                  style={{ background: 'var(--cyan-glow)' }}
                />
              ))}
            </div>
          </motion.div>
        )}
        <div ref={bottomRef} />
      </div>

      {/* Quick prompts */}
      {messages.length === 0 && (
        <div className="flex-shrink-0 px-3 pb-2 flex flex-wrap gap-1.5">
          {QUICK_PROMPTS.map((p) => (
            <button
              key={p}
              type="button"
              onClick={() => send(p)}
              className="text-[11px] px-2.5 py-1.5 rounded-lg transition-colors flex items-center gap-1 hover:border-cyan-500/30"
              style={{
                background: 'var(--bg-elevated)',
                border: '1px solid var(--border-subtle)',
                color: 'var(--text-secondary)',
              }}
            >
              <ChevronRight size={9} style={{ color: 'var(--cyan-glow)' }} />
              {p}
            </button>
          ))}
        </div>
      )}

      {/* Input */}
      <div className="flex-shrink-0 p-3" style={{ borderTop: '1px solid var(--border-dim)' }}>
        <div
          className="flex items-end gap-2 rounded-xl px-3 py-2"
          style={{
            background: 'var(--bg-elevated)',
            border: '1px solid var(--border-subtle)',
          }}
        >
          <textarea
            rows={1}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKey}
            placeholder="Ask a question about this video…"
            disabled={loading}
            className="flex-1 bg-transparent outline-none resize-none text-xs leading-relaxed"
            style={{ color: 'var(--text-primary)', maxHeight: '84px', minHeight: '22px' }}
          />
          <button
            type="button"
            onClick={() => send()}
            disabled={loading || !input.trim()}
            className="flex-shrink-0 w-7 h-7 rounded-lg flex items-center justify-center transition-colors disabled:opacity-40"
            style={{
              background: input.trim() && !loading ? 'var(--cyan-dim)' : 'var(--bg-overlay)',
              border: input.trim() && !loading ? '1px solid rgba(6,182,212,0.35)' : '1px solid transparent',
              color: input.trim() && !loading ? 'var(--cyan-soft)' : 'var(--text-dim)',
            }}
            aria-label="Send message"
          >
            <Send size={12} />
          </button>
        </div>
      </div>
    </div>
  )
}

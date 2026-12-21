// src/components/workspace/VideoPlayerLayout.jsx
import { useState } from 'react'
import { AlignLeft, BookOpen, Layers, Zap, Sparkles } from 'lucide-react'
import { VideoSection } from './VideoSection'
import { TranscriptPanel } from './TranscriptPanel'
import { AIChatDock } from './AIChatDock'
import { SummaryChaptersPanel, FlashcardsPanel, QuizPanel } from './StudyPanels'

const LEFT_TABS = [
  { id: 'transcript', icon: AlignLeft, label: 'Transcript' },
  { id: 'summary', icon: BookOpen, label: 'Summary' },
  { id: 'flashcards', icon: Layers, label: 'Flashcards' },
  { id: 'quiz', icon: Zap, label: 'Quiz' },
]

export function VideoPlayerLayout({
  videoId,
  videoSrc,
  title,
  folderLabel,
  summary,
  chapters = [],
  isPublished = false,
  segments = [],
  transcriptLoading = false,
  startAt = 0,
}) {
  const [currentTime, setCurrentTime] = useState(0)
  const [seekTo, setSeekTo] = useState(startAt > 0 ? startAt : null)
  const [seekKey, setSeekKey] = useState(0)
  const [activeTab, setActiveTab] = useState('transcript')
  const [mobileShowChat, setMobileShowChat] = useState(false)

  const handleSeek = (seconds) => {
    setSeekTo(Number(seconds) || 0)
    setSeekKey((k) => k + 1)
  }

  return (
    <div className="max-w-7xl w-full mx-auto px-4 sm:px-6 py-4 grid grid-cols-1 lg:grid-cols-12 gap-4">
      {/* Left column: Video + tabbed learning panels */}
      <div className="lg:col-span-8 flex flex-col gap-4 min-w-0">
        {videoSrc ? (
          <VideoSection
            videoSrc={videoSrc}
            title={title}
            dayLabel={folderLabel}
            currentTime={currentTime}
            onTimeUpdate={setCurrentTime}
            seekTo={seekTo}
            seekKey={seekKey}
          />
        ) : (
          <div
            className="w-full rounded-2xl flex items-center justify-center text-xs"
            style={{
              aspectRatio: '16/9',
              background: 'var(--bg-surface)',
              border: '1px solid var(--border-subtle)',
              color: 'var(--text-muted)',
            }}
          >
            Video stream unavailable.
          </div>
        )}

        {/* Tab switcher */}
        <div className="flex flex-wrap items-center gap-1.5 p-1 rounded-xl" style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid var(--border-subtle)' }}>
          {LEFT_TABS.map(({ id, icon: Icon, label }) => {
            const active = !mobileShowChat && activeTab === id
            return (
              <button
                type="button"
                key={id}
                onClick={() => {
                  setMobileShowChat(false)
                  setActiveTab(id)
                }}
                className="flex-1 min-w-[90px] inline-flex items-center justify-center gap-1.5 py-2 px-3 rounded-lg text-xs font-medium transition-colors"
                style={{
                  background: active ? 'var(--cyan-dim)' : 'transparent',
                  color: active ? 'var(--cyan-soft)' : 'var(--text-secondary)',
                  border: active ? '1px solid rgba(6,182,212,0.3)' : '1px solid transparent',
                  fontFamily: 'var(--font-display)',
                }}
              >
                <Icon size={12} /> {label}
              </button>
            )
          })}
          <button
            type="button"
            onClick={() => setMobileShowChat(true)}
            className="lg:hidden flex-1 min-w-[90px] inline-flex items-center justify-center gap-1.5 py-2 px-3 rounded-lg text-xs font-medium transition-colors"
            style={{
              background: mobileShowChat ? 'var(--cyan-dim)' : 'transparent',
              color: mobileShowChat ? 'var(--cyan-soft)' : 'var(--text-secondary)',
              border: mobileShowChat ? '1px solid rgba(6,182,212,0.3)' : '1px solid transparent',
              fontFamily: 'var(--font-display)',
            }}
          >
            <Sparkles size={12} /> AI Chat
          </button>
        </div>

        <div className="h-[440px]">
          {mobileShowChat ? (
            <div className="lg:hidden h-full">
              <AIChatDock onSeek={handleSeek} videoId={videoId} videoTitle={title} />
            </div>
          ) : activeTab === 'transcript' ? (
            <TranscriptPanel
              segments={segments}
              currentTime={currentTime}
              onSeek={handleSeek}
              loading={transcriptLoading}
            />
          ) : activeTab === 'summary' ? (
            <SummaryChaptersPanel summary={summary} chapters={chapters} onSeek={handleSeek} />
          ) : activeTab === 'flashcards' ? (
            <FlashcardsPanel videoId={videoId} isPublished={isPublished} />
          ) : (
            <QuizPanel videoId={videoId} isPublished={isPublished} />
          )}
        </div>
      </div>

      {/* Right column (desktop): Persistent AI Chat Dock */}
      <div className="hidden lg:block lg:col-span-4 min-w-0">
        <div className="sticky top-20 h-[calc(100vh-6.5rem)]">
          <AIChatDock onSeek={handleSeek} videoId={videoId} videoTitle={title} />
        </div>
      </div>
    </div>
  )
}

// src/components/videoplayer/VideoSection.jsx
import { useRef, useState, useEffect, useCallback } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import {
  Play, Pause, Volume2, VolumeX,
  Maximize, Minimize, SkipBack, SkipForward,
} from 'lucide-react'
import { formatTime } from '../../utils/utils' // fix: CLEAN-2 — formatTime belongs in utils, not a UI component

/**
 * Cinematic video player section.
 *
 * Props:
 *   videoSrc    – string URL  (from getVideoStream(id))
 *   title       – string
 *   dayLabel    – e.g. "Day 01"
 *   currentTime – controlled by parent (seconds)
 *   onTimeUpdate – (seconds) => void  – called on timeupdate
 *   seekTo      – seconds or null; when changed, the video seeks
 */
export function VideoSection({ videoSrc, title, dayLabel, currentTime, onTimeUpdate, seekTo, seekKey }) {
  const videoRef = useRef(null)
  const containerRef = useRef(null)
  const hideControlsTimer = useRef(null)

  const [playing, setPlaying]       = useState(false)
  const [muted, setMuted]           = useState(false)
  const [volume, setVolume]         = useState(1)
  const [duration, setDuration]     = useState(0)
  const [buffered, setBuffered]     = useState(0)
  const [showControls, setShowControls] = useState(true)
  const [fullscreen, setFullscreen] = useState(false)
  const [loaded, setLoaded]         = useState(false)
  const [streamError, setStreamError] = useState(false)

  useEffect(() => {
    setLoaded(false)
    setStreamError(false)
    setPlaying(false)
    setDuration(0)
    setBuffered(0)
  }, [videoSrc])

  /* ── Seek when parent updates seekTo ─────────────────── */
  useEffect(() => {
    if (seekTo != null && videoRef.current) {
      videoRef.current.currentTime = seekTo
      // Browsers may block autoplay (e.g. when arriving from a search link): reflect the real state.
      videoRef.current.play().then(() => setPlaying(true)).catch(() => setPlaying(false))
    }
  }, [seekTo, seekKey]) // fix: MED-3 — seekKey ensures duplicate timestamps re-trigger the seek

  /* ── Video event handlers ─────────────────────────────── */
  const handleTimeUpdate = useCallback(() => {
    const v = videoRef.current
    if (!v) return
    onTimeUpdate?.(v.currentTime)
    // update buffered
    if (v.buffered.length > 0) {
      setBuffered((v.buffered.end(v.buffered.length - 1) / v.duration) * 100)
    }
  }, [onTimeUpdate])

  const handleLoaded = () => {
    setDuration(videoRef.current?.duration || 0)
    setLoaded(true)
  }

  const togglePlay = () => {
    const v = videoRef.current
    if (!v) return
    if (playing) { v.pause(); setPlaying(false) }
    else { v.play().catch(() => {}); setPlaying(true) }
  }

  const handleScrub = (e) => {
    const v = videoRef.current
    if (!v || !duration) return
    const rect = e.currentTarget.getBoundingClientRect()
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width))
    v.currentTime = ratio * duration
  }

  const skip = (delta) => {
    if (videoRef.current) videoRef.current.currentTime += delta
  }

  const toggleMute = () => {
    const v = videoRef.current
    if (!v) return
    v.muted = !muted
    setMuted(!muted)
  }

  const handleVolume = (e) => {
    const val = parseFloat(e.target.value)
    if (videoRef.current) videoRef.current.volume = val
    setVolume(val)
    setMuted(val === 0)
  }

  const toggleFullscreen = () => {
    if (!document.fullscreenElement) {
      containerRef.current?.requestFullscreen()
      setFullscreen(true)
    } else {
      document.exitFullscreen()
      setFullscreen(false)
    }
  }

  /* ── Auto-hide controls ───────────────────────────────── */
  const revealControls = () => {
    setShowControls(true)
    clearTimeout(hideControlsTimer.current)
    if (playing) {
      hideControlsTimer.current = setTimeout(() => setShowControls(false), 2800)
    }
  }

  useEffect(() => () => clearTimeout(hideControlsTimer.current), [])

  const progress = duration ? (currentTime / duration) * 100 : 0

  return (
    <div
      ref={containerRef}
      className="relative w-full overflow-hidden"
      style={{
        background: '#000',
        borderRadius: fullscreen ? 0 : '16px',
        border: '1px solid var(--border-subtle)',
        boxShadow: '0 0 60px rgba(6,182,212,0.07), 0 24px 48px rgba(0,0,0,0.6)',
        aspectRatio: '16/9',
      }}
      onMouseMove={revealControls}
      onMouseLeave={() => playing && setShowControls(false)}
      onClick={togglePlay}
    >
      {/* ── Ambient top glow ───────────────────────────── */}
      <div
        className="absolute inset-x-0 top-0 h-24 pointer-events-none z-10"
        style={{
          background: 'linear-gradient(to bottom, rgba(6,182,212,0.05) 0%, transparent 100%)',
        }}
      />

      {/* ── Video element ─────────────────────────────── */}
      <video
        ref={videoRef}
        src={videoSrc}
        preload="metadata"
        className="absolute inset-0 w-full h-full object-contain"
        style={{ zIndex: 1 }}
        onTimeUpdate={handleTimeUpdate}
        onLoadedMetadata={handleLoaded}
        onError={() => {
          setStreamError(true)
          setLoaded(true)
          setPlaying(false)
        }}
        onEnded={() => setPlaying(false)}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
      />

      {/* ── Stream error overlay ───────────────────────── */}
      {streamError && (
        <div
          className="absolute inset-0 flex items-center justify-center z-40 px-6 text-center"
          style={{ background: 'var(--bg-void)' }}
          onClick={(e) => e.stopPropagation()}
        >
          <div className="space-y-1.5 max-w-sm">
            <div className="text-sm font-semibold text-red-400" style={{ fontFamily: 'var(--font-display)' }}>
              Could not play this video stream
            </div>
            <div className="text-xs" style={{ color: 'var(--text-muted)' }}>
              The file may be missing, unavailable, or encoded in a format your browser cannot decode (MP4/H.264 is recommended).
            </div>
          </div>
        </div>
      )}

      {/* ── Loading overlay ────────────────────────────── */}
      <AnimatePresence>
        {!loaded && !streamError && (
          <motion.div
            initial={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="absolute inset-0 flex items-center justify-center z-20"
            style={{ background: 'var(--bg-void)' }}
          >
            <div className="text-center">
              <motion.div
                animate={{ rotate: 360 }}
                transition={{ duration: 1.2, repeat: Infinity, ease: 'linear' }}
                className="w-10 h-10 rounded-full mx-auto mb-3"
                style={{
                  border: '2px solid rgba(6,182,212,0.2)',
                  borderTopColor: 'var(--cyan-glow)',
                }}
              />
              <div className="text-xs" style={{ color: 'var(--text-muted)', fontFamily: 'var(--font-display)' }}>
                Loading stream…
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* ── Big play/pause center flash ───────────────── */}
      <AnimatePresence>
        {!playing && loaded && !streamError && (
          <motion.div
            key="pause-icon"
            initial={{ opacity: 0, scale: 0.6 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0, scale: 1.3 }}
            transition={{ duration: 0.2 }}
            className="absolute inset-0 flex items-center justify-center pointer-events-none z-20"
          >
            <div
              className="w-16 h-16 rounded-full flex items-center justify-center"
              style={{
                background: 'rgba(6,182,212,0.15)',
                border: '1px solid rgba(6,182,212,0.3)',
                backdropFilter: 'blur(12px)',
              }}
            >
              <Play size={28} style={{ color: 'var(--cyan-soft)', marginLeft: 3 }} />
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* ── Controls overlay ──────────────────────────── */}
      <AnimatePresence>
        {showControls && loaded && !streamError && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            className="absolute inset-0 flex flex-col justify-end z-30"
            style={{
              background: 'linear-gradient(to top, rgba(0,0,0,0.85) 0%, transparent 55%)',
              pointerEvents: 'none',
            }}
            onClick={(e) => e.stopPropagation()}
          >
            {/* Top meta */}
            <div
              className="absolute top-0 inset-x-0 px-4 pt-4 flex items-start justify-between"
              style={{
                background: 'linear-gradient(to bottom, rgba(0,0,0,0.7) 0%, transparent 100%)',
                pointerEvents: 'auto',
              }}
            >
              <div>
                {dayLabel && (
                  <div
                    className="text-xs mb-0.5 font-mono"
                    style={{ color: 'var(--cyan-soft)', letterSpacing: '0.1em' }}
                  >
                    {dayLabel}
                  </div>
                )}
                {title && (
                  <div
                    className="text-sm font-semibold leading-tight"
                    style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-display)' }}
                  >
                    {title}
                  </div>
                )}
              </div>
            </div>

            {/* Bottom controls */}
            <div className="px-4 pb-4 space-y-2" style={{ pointerEvents: 'auto' }}>
              {/* Progress bar */}
              <div
                className="relative h-1 w-full rounded-full cursor-pointer group"
                style={{ background: 'rgba(255,255,255,0.12)' }}
                onClick={handleScrub}
              >
                {/* Buffered */}
                <div
                  className="absolute top-0 left-0 h-full rounded-full transition-all"
                  style={{ width: `${buffered}%`, background: 'rgba(255,255,255,0.15)' }}
                />
                {/* Played */}
                <motion.div
                  className="absolute top-0 left-0 h-full rounded-full"
                  style={{
                    width: `${progress}%`,
                    background: 'linear-gradient(90deg, var(--cyan-glow), var(--emerald-glow))',
                    boxShadow: '0 0 6px rgba(6,182,212,0.6)',
                  }}
                />
                {/* Scrubber handle */}
                <div
                  className="absolute top-1/2 -translate-y-1/2 w-3 h-3 rounded-full opacity-0 group-hover:opacity-100 transition-opacity"
                  style={{
                    left: `${progress}%`,
                    marginLeft: '-6px',
                    background: 'var(--cyan-soft)',
                    boxShadow: '0 0 8px rgba(6,182,212,0.8)',
                  }}
                />
              </div>

              {/* Buttons row */}
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <ControlBtn onClick={(e) => { e.stopPropagation(); skip(-10) }} title="−10s">
                    <SkipBack size={14} />
                  </ControlBtn>

                  <ControlBtn
                    onClick={(e) => { e.stopPropagation(); togglePlay() }}
                    primary
                    title={playing ? 'Pause' : 'Play'}
                  >
                    {playing
                      ? <Pause size={15} fill="currentColor" />
                      : <Play size={15} fill="currentColor" style={{ marginLeft: 2 }} />
                    }
                  </ControlBtn>

                  <ControlBtn onClick={(e) => { e.stopPropagation(); skip(10) }} title="+10s">
                    <SkipForward size={14} />
                  </ControlBtn>

                  {/* Volume */}
                  <div className="flex items-center gap-1.5">
                    <ControlBtn onClick={(e) => { e.stopPropagation(); toggleMute() }} title="Mute">
                      {muted || volume === 0
                        ? <VolumeX size={14} />
                        : <Volume2 size={14} />
                      }
                    </ControlBtn>
                    <input
                      type="range"
                      min={0} max={1} step={0.02}
                      value={muted ? 0 : volume}
                      onChange={handleVolume}
                      onClick={(e) => e.stopPropagation()}
                      className="w-16 h-0.5 rounded-full cursor-pointer appearance-none"
                      style={{
                        accentColor: 'var(--cyan-glow)',
                        background: `linear-gradient(to right, var(--cyan-glow) ${(muted ? 0 : volume) * 100}%, rgba(255,255,255,0.15) 0)`,
                      }}
                    />
                  </div>

                  <span
                    className="text-xs font-mono"
                    style={{ color: 'rgba(255,255,255,0.5)', letterSpacing: '0.05em' }}
                  >
                    {formatTime(currentTime)} / {formatTime(duration)}
                  </span>
                </div>

                <div className="flex items-center gap-2">
                  <ControlBtn
                    onClick={(e) => { e.stopPropagation(); toggleFullscreen() }}
                    title="Fullscreen"
                  >
                    {fullscreen ? <Minimize size={14} /> : <Maximize size={14} />}
                  </ControlBtn>
                </div>
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* ── Cinematic corner accent ───────────────────── */}
      <div
        className="absolute top-0 left-0 w-16 h-16 pointer-events-none z-5"
        style={{
          background: 'radial-gradient(circle at 0% 0%, rgba(6,182,212,0.08) 0%, transparent 70%)',
        }}
      />
    </div>
  )
}

function ControlBtn({ children, onClick, primary, title }) {
  return (
    <motion.button
      whileHover={{ scale: 1.1 }}
      whileTap={{ scale: 0.9 }}
      onClick={onClick}
      title={title}
      className="flex items-center justify-center rounded-lg transition-all duration-150"
      style={{
        width: primary ? '34px' : '28px',
        height: primary ? '34px' : '28px',
        background: primary ? 'var(--cyan-dim)' : 'rgba(255,255,255,0.08)',
        border: primary ? '1px solid rgba(6,182,212,0.3)' : '1px solid rgba(255,255,255,0.08)',
        color: primary ? 'var(--cyan-soft)' : 'rgba(255,255,255,0.7)',
        boxShadow: primary ? '0 0 12px rgba(6,182,212,0.2)' : 'none',
        flexShrink: 0,
      }}
    >
      {children}
    </motion.button>
  )
}

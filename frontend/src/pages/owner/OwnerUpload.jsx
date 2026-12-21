// src/pages/owner/OwnerUpload.jsx
import { useState, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Upload, Film, X, CheckCircle2 } from 'lucide-react'
import toast from 'react-hot-toast'
import AmbientOrbs from '../../components/common/AmbientOrbs'
import GlassPanel from '../../components/common/GlassPanel'
import { uploadVideo } from '../../api/videos.api'
import { getFolders } from '../../api/folders.api'
import { apiErrorMessage } from '../../api/auth.api'

const ALLOWED_EXTS = ['.mp4', '.mkv', '.mov', '.avi']

export function OwnerUpload() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const inputRef = useRef(null)

  const [file, setFile] = useState(null)
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [folderId, setFolderId] = useState('')
  const [autoProcess, setAutoProcess] = useState(true)
  const [progress, setProgress] = useState(0)
  const [uploading, setUploading] = useState(false)
  const [uploadedVideo, setUploadedVideo] = useState(null)

  const { data: folders = [] } = useQuery({
    queryKey: ['owner-folders'],
    queryFn: () => getFolders(),
  })

  const pickFile = (candidate) => {
    if (!candidate) return
    const lower = candidate.name.toLowerCase()
    if (!ALLOWED_EXTS.some((ext) => lower.endsWith(ext))) {
      toast.error('Please select a valid video file (.mp4, .mkv, .mov, or .avi).')
      return
    }
    setFile(candidate)
    if (!title) {
      setTitle(candidate.name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ').trim())
    }
  }

  const handleDrop = (e) => {
    e.preventDefault()
    pickFile(e.dataTransfer.files?.[0])
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (!file || uploading) return
    setUploading(true)
    setProgress(0)

    const formData = new FormData()
    formData.append('file', file)
    if (title.trim()) formData.append('title', title.trim())
    if (description.trim()) formData.append('description', description.trim())
    if (folderId) formData.append('folder_id', folderId)
    formData.append('auto_process', autoProcess ? 'true' : 'false')

    try {
      const video = await uploadVideo(formData, (evt) => {
        if (evt.total) setProgress(Math.round((evt.loaded / evt.total) * 100))
      })
      setUploadedVideo(video)
      queryClient.invalidateQueries({ queryKey: ['owner-videos'] })
      queryClient.invalidateQueries({ queryKey: ['owner-dashboard'] })
      queryClient.invalidateQueries({ queryKey: ['owner-folders'] })
      toast.success('Video uploaded successfully!')
    } catch (err) {
      toast.error(apiErrorMessage(err, 'Video upload failed.'))
    } finally {
      setUploading(false)
    }
  }

  return (
    <div className="min-h-full relative" style={{ background: 'var(--bg-base)' }}>
      <AmbientOrbs variant="dashboard" />

      <div className="relative z-10 max-w-3xl mx-auto px-4 sm:px-6 pt-8 pb-16 space-y-6">
        <div>
          <div className="text-[11px] uppercase tracking-widest mb-1" style={{ color: 'var(--text-muted)' }}>
            Ingest Pipeline
          </div>
          <h1 className="text-3xl font-bold text-white" style={{ fontFamily: 'var(--font-display)' }}>
            Upload Video
          </h1>
          <p className="text-xs mt-1" style={{ color: 'var(--text-secondary)' }}>
            Uploaded videos stay private until you review and publish them.
          </p>
        </div>

        {uploadedVideo ? (
          <GlassPanel className="p-8 text-center space-y-4">
            <CheckCircle2 size={36} className="mx-auto text-emerald-400" />
            <h2 className="text-lg font-bold text-white" style={{ fontFamily: 'var(--font-display)' }}>
              {uploadedVideo.title}
            </h2>
            <p className="text-xs" style={{ color: 'var(--text-secondary)' }}>
              Status: <span className="font-mono" style={{ color: 'var(--cyan-soft)' }}>{uploadedVideo.status}</span>
              {uploadedVideo.pipeline_stage ? ` · Stage: ${uploadedVideo.pipeline_stage}` : ''}
            </p>
            <div className="flex flex-wrap justify-center gap-3 pt-2">
              <button
                type="button"
                onClick={() => navigate('/owner/videos')}
                className="px-5 py-2.5 rounded-xl text-xs font-semibold"
                style={{
                  background: 'linear-gradient(135deg, var(--cyan-glow), var(--emerald-glow))',
                  color: '#000',
                  fontFamily: 'var(--font-display)',
                }}
              >
                Monitor in Videos Manager
              </button>
              <button
                type="button"
                onClick={() => {
                  setUploadedVideo(null)
                  setFile(null)
                  setTitle('')
                  setDescription('')
                  setProgress(0)
                }}
                className="px-5 py-2.5 rounded-xl text-xs font-medium"
                style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)', color: 'var(--text-secondary)' }}
              >
                Upload Another
              </button>
            </div>
          </GlassPanel>
        ) : (
          <GlassPanel className="p-6">
            <form onSubmit={handleSubmit} className="space-y-5">
              {/* Drop zone */}
              <div
                onDragOver={(e) => e.preventDefault()}
                onDrop={handleDrop}
                onClick={() => inputRef.current?.click()}
                className="rounded-2xl p-8 text-center cursor-pointer transition-colors hover:border-cyan-500/40"
                style={{
                  background: 'var(--bg-elevated)',
                  border: '1.5px dashed rgba(6,182,212,0.35)',
                }}
              >
                <input
                  ref={inputRef}
                  type="file"
                  accept=".mp4,.mkv,.mov,.avi,video/mp4,video/x-matroska,video/quicktime,video/x-msvideo"
                  className="hidden"
                  onChange={(e) => pickFile(e.target.files?.[0])}
                />
                {file ? (
                  <div className="flex items-center justify-center gap-3">
                    <Film size={20} style={{ color: 'var(--cyan-soft)' }} />
                    <div className="text-left">
                      <div className="text-xs font-semibold text-white">{file.name}</div>
                      <div className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                        {(file.size / (1024 * 1024)).toFixed(1)} MB
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation()
                        setFile(null)
                      }}
                      className="p-1 rounded hover:bg-white/10"
                      style={{ color: 'var(--text-muted)' }}
                    >
                      <X size={14} />
                    </button>
                  </div>
                ) : (
                  <div className="space-y-2">
                    <Upload size={28} className="mx-auto" style={{ color: 'var(--cyan-soft)' }} />
                    <div className="text-sm font-medium text-white">Drop an MP4 video here or click to browse</div>
                    <div className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      Supports MP4, MKV, MOV, AVI · streamed in chunks to storage
                    </div>
                  </div>
                )}
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs mb-1.5" style={{ color: 'var(--text-secondary)' }}>Title</label>
                  <input
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="Lecture 1 — Introduction"
                    className="w-full h-10 px-3 rounded-xl text-xs outline-none"
                    style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)', color: 'var(--text-primary)' }}
                  />
                </div>
                <div>
                  <label className="block text-xs mb-1.5" style={{ color: 'var(--text-secondary)' }}>Destination Folder</label>
                  <select
                    value={folderId}
                    onChange={(e) => setFolderId(e.target.value)}
                    className="w-full h-10 px-3 rounded-xl text-xs outline-none"
                    style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)', color: 'var(--text-primary)' }}
                  >
                    <option value="">Unfiled</option>
                    {folders.map((f) => (
                      <option key={f.id} value={f.id}>
                        {f.name}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div>
                <label className="block text-xs mb-1.5" style={{ color: 'var(--text-secondary)' }}>Description (optional)</label>
                <textarea
                  rows={3}
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Brief overview of what this video covers…"
                  className="w-full px-3 py-2.5 rounded-xl text-xs outline-none resize-none"
                  style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)', color: 'var(--text-primary)' }}
                />
              </div>

              <label className="flex items-center gap-2.5 text-xs cursor-pointer" style={{ color: 'var(--text-secondary)' }}>
                <input
                  type="checkbox"
                  checked={autoProcess}
                  onChange={(e) => setAutoProcess(e.target.checked)}
                />
                Start transcription, chunking, embedding, and FAISS indexing automatically after upload
              </label>

              {uploading && (
                <div className="space-y-1.5">
                  <div className="flex justify-between text-[11px]" style={{ color: 'var(--text-secondary)' }}>
                    <span>Uploading…</span>
                    <span className="font-mono">{progress}%</span>
                  </div>
                  <div className="w-full h-2 rounded-full overflow-hidden" style={{ background: 'var(--bg-elevated)' }}>
                    <div
                      className="h-full transition-all duration-150"
                      style={{
                        width: `${progress}%`,
                        background: 'linear-gradient(90deg, var(--cyan-glow), var(--emerald-glow))',
                      }}
                    />
                  </div>
                </div>
              )}

              <button
                type="submit"
                disabled={!file || uploading}
                className="w-full h-11 rounded-xl text-sm font-semibold transition-opacity disabled:opacity-40"
                style={{
                  background: 'linear-gradient(135deg, var(--cyan-glow), var(--emerald-glow))',
                  color: '#000',
                  fontFamily: 'var(--font-display)',
                }}
              >
                {uploading ? `Uploading (${progress}%)…` : 'Upload Video'}
              </button>
            </form>
          </GlassPanel>
        )}
      </div>
    </div>
  )
}

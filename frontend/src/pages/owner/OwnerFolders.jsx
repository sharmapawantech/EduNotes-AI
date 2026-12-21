// src/pages/owner/OwnerFolders.jsx
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { FolderOpen, FolderPlus, Pencil, Trash2, Check, X, ArrowRight } from 'lucide-react'
import toast from 'react-hot-toast'
import AmbientOrbs from '../../components/common/AmbientOrbs'
import GlassPanel from '../../components/common/GlassPanel'
import SearchBar from '../../components/workspace/SearchBar'
import { getFolders, createFolder, updateFolder, deleteFolder } from '../../api/folders.api'
import { apiErrorMessage } from '../../api/auth.api'

export function OwnerFolders() {
  const queryClient = useQueryClient()
  const [search, setSearch] = useState('')
  const [newName, setNewName] = useState('')
  const [newDesc, setNewDesc] = useState('')
  const [editingId, setEditingId] = useState(null)
  const [editName, setEditName] = useState('')
  const [editDesc, setEditDesc] = useState('')

  const { data: folders = [], isLoading } = useQuery({
    queryKey: ['owner-folders', search],
    queryFn: () => getFolders(search.trim() ? { search: search.trim() } : {}),
  })

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['owner-folders'] })
    queryClient.invalidateQueries({ queryKey: ['owner-dashboard'] })
    queryClient.invalidateQueries({ queryKey: ['public-folders'] })
  }

  const createMut = useMutation({
    mutationFn: createFolder,
    onSuccess: () => {
      toast.success('Folder created')
      setNewName('')
      setNewDesc('')
      refresh()
    },
    onError: (err) => toast.error(apiErrorMessage(err, 'Failed to create folder')),
  })

  const updateMut = useMutation({
    mutationFn: ({ id, payload }) => updateFolder(id, payload),
    onSuccess: () => {
      toast.success('Folder updated')
      setEditingId(null)
      refresh()
    },
    onError: (err) => toast.error(apiErrorMessage(err, 'Failed to update folder')),
  })

  const deleteMut = useMutation({
    mutationFn: deleteFolder,
    onSuccess: (res) => {
      toast.success(res.message || 'Folder deleted safely')
      refresh()
    },
    onError: (err) => toast.error(apiErrorMessage(err, 'Failed to delete folder')),
  })

  const handleCreate = (e) => {
    e.preventDefault()
    if (!newName.trim()) return
    createMut.mutate({ name: newName.trim(), description: newDesc.trim() || null })
  }

  const handleDelete = (folder) => {
    if (!window.confirm(`Delete folder "${folder.name}"? Videos inside will NOT be deleted — they will move to Unfiled.`)) {
      return
    }
    deleteMut.mutate(folder.id)
  }

  return (
    <div className="min-h-full relative" style={{ background: 'var(--bg-base)' }}>
      <AmbientOrbs variant="library" />

      <div className="relative z-10 max-w-6xl mx-auto px-4 sm:px-6 pt-8 pb-16 space-y-6">
        <div>
          <div className="text-[11px] uppercase tracking-widest mb-1" style={{ color: 'var(--text-muted)' }}>
            Organization
          </div>
          <h1 className="text-3xl font-bold text-white" style={{ fontFamily: 'var(--font-display)' }}>
            Folders
          </h1>
          <p className="text-xs mt-1" style={{ color: 'var(--text-secondary)' }}>
            Group lectures into topics. Deleting a folder safely preserves all video files and AI indexes.
          </p>
        </div>

        {/* Create Folder */}
        <GlassPanel className="p-5">
          <form onSubmit={handleCreate} className="grid grid-cols-1 md:grid-cols-12 gap-3 items-end">
            <div className="md:col-span-4">
              <label className="block text-[11px] mb-1" style={{ color: 'var(--text-secondary)' }}>Folder Name</label>
              <input
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                required
                placeholder="e.g. Data Structures"
                className="w-full h-10 px-3 rounded-xl text-xs outline-none"
                style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)', color: 'var(--text-primary)' }}
              />
            </div>
            <div className="md:col-span-5">
              <label className="block text-[11px] mb-1" style={{ color: 'var(--text-secondary)' }}>Description (optional)</label>
              <input
                value={newDesc}
                onChange={(e) => setNewDesc(e.target.value)}
                placeholder="Short summary of lectures in this folder"
                className="w-full h-10 px-3 rounded-xl text-xs outline-none"
                style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)', color: 'var(--text-primary)' }}
              />
            </div>
            <div className="md:col-span-3">
              <button
                type="submit"
                disabled={createMut.isPending}
                className="w-full h-10 inline-flex items-center justify-center gap-1.5 rounded-xl text-xs font-semibold"
                style={{
                  background: 'linear-gradient(135deg, var(--cyan-glow), var(--emerald-glow))',
                  color: '#000',
                  fontFamily: 'var(--font-display)',
                }}
              >
                <FolderPlus size={14} /> {createMut.isPending ? 'Creating…' : 'Create Folder'}
              </button>
            </div>
          </form>
        </GlassPanel>

        <SearchBar value={search} onChange={setSearch} />

        {isLoading ? (
          <div className="py-12 text-center text-xs" style={{ color: 'var(--text-muted)' }}>Loading folders…</div>
        ) : folders.length === 0 ? (
          <GlassPanel className="p-12 text-center text-xs" style={{ color: 'var(--text-muted)' }}>
            No folders yet. Create your first folder above to organize your videos.
          </GlassPanel>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {folders.map((folder) => {
              const isEditing = editingId === folder.id
              return (
                <GlassPanel key={folder.id} className="p-5 flex flex-col gap-3">
                  {isEditing ? (
                    <div className="space-y-2.5">
                      <input
                        value={editName}
                        onChange={(e) => setEditName(e.target.value)}
                        className="w-full h-9 px-3 rounded-lg text-xs outline-none"
                        style={{ background: 'var(--bg-elevated)', border: '1px solid rgba(6,182,212,0.4)', color: 'var(--text-primary)' }}
                      />
                      <input
                        value={editDesc}
                        onChange={(e) => setEditDesc(e.target.value)}
                        placeholder="Description"
                        className="w-full h-9 px-3 rounded-lg text-xs outline-none"
                        style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)', color: 'var(--text-primary)' }}
                      />
                      <div className="flex gap-2">
                        <button
                          type="button"
                          onClick={() => updateMut.mutate({ id: folder.id, payload: { name: editName.trim(), description: editDesc.trim() || null } })}
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-medium"
                          style={{ background: 'var(--cyan-dim)', color: 'var(--cyan-soft)' }}
                        >
                          <Check size={12} /> Save
                        </button>
                        <button
                          type="button"
                          onClick={() => setEditingId(null)}
                          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs"
                          style={{ background: 'var(--bg-elevated)', color: 'var(--text-muted)' }}
                        >
                          <X size={12} /> Cancel
                        </button>
                      </div>
                    </div>
                  ) : (
                    <>
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-3 min-w-0">
                          <div className="w-10 h-10 rounded-xl flex items-center justify-center flex-shrink-0" style={{ background: 'var(--cyan-dim)', color: 'var(--cyan-soft)' }}>
                            <FolderOpen size={18} />
                          </div>
                          <div className="min-w-0">
                            <div className="text-sm font-semibold text-white truncate" style={{ fontFamily: 'var(--font-display)' }}>
                              {folder.name}
                            </div>
                            <div className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                              {folder.video_count} total · {folder.published_video_count} published
                            </div>
                          </div>
                        </div>

                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => {
                              setEditingId(folder.id)
                              setEditName(folder.name)
                              setEditDesc(folder.description || '')
                            }}
                            title="Rename folder"
                            className="p-1.5 rounded-lg hover:bg-white/5"
                            style={{ color: 'var(--text-muted)' }}
                          >
                            <Pencil size={13} />
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDelete(folder)}
                            title="Delete folder"
                            className="p-1.5 rounded-lg hover:bg-red-500/10"
                            style={{ color: '#f87171' }}
                          >
                            <Trash2 size={13} />
                          </button>
                        </div>
                      </div>

                      {folder.description && (
                        <p className="text-xs line-clamp-2" style={{ color: 'var(--text-secondary)' }}>
                          {folder.description}
                        </p>
                      )}

                      <Link
                        to={`/owner/videos?folder=${folder.id}`}
                        className="mt-auto inline-flex items-center gap-1 text-xs pt-2 hover:underline"
                        style={{ color: 'var(--cyan-soft)' }}
                      >
                        Open folder videos <ArrowRight size={12} />
                      </Link>
                    </>
                  )}
                </GlassPanel>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}

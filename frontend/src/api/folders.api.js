// src/api/folders.api.js
import api from './axios'

// Public folders (only folders with published videos)
export const getPublicFolders = (search) =>
  api.get('/public/folders', { params: search ? { search } : {} }).then((r) => r.data.items || [])

export const getPublicFolder = (id) =>
  api.get(`/public/folders/${id}`).then((r) => r.data)

// Owner folder management
export const getFolders = (params = {}) =>
  api.get('/folders', { params }).then((r) => r.data.items || [])

export const createFolder = (payload) =>
  api.post('/folders', payload).then((r) => r.data)

export const updateFolder = (id, payload) =>
  api.patch(`/folders/${id}`, payload).then((r) => r.data)

export const deleteFolder = (id) =>
  api.delete(`/folders/${id}`).then((r) => r.data)

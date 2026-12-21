// src/api/search.api.js
import api from './axios'

// Global knowledge search across PUBLISHED videos (titles, descriptions, transcript passages).
export const searchLibrary = ({ q, folder_id, limit = 10 }) =>
  api.get('/public/search', { params: { q, folder_id: folder_id || undefined, limit } }).then((r) => r.data)

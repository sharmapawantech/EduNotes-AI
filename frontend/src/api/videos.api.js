// src/api/videos.api.js
import api, { API_BASE_URL } from './axios'

// ── Public library APIs (published videos only) ──────────
export const getPublicVideos = (params = {}) =>
  api.get('/public/videos', { params }).then((r) => r.data)

export const getPublicVideoById = (id) =>
  api.get(`/public/videos/${id}`).then((r) => r.data)

export const getPublicTranscript = (id) =>
  api.get(`/public/videos/${id}/transcript`).then((r) => r.data)

export const getPublicVideoStreamUrl = (id) =>
  `${API_BASE_URL}/public/videos/${id}/stream`

export const getPublicFlashcards = (id) =>
  api.get(`/public/videos/${id}/flashcards`).then((r) => r.data)

export const getPublicQuiz = (id) =>
  api.get(`/public/videos/${id}/quiz`).then((r) => r.data)

export const submitPublicQuiz = (id, answers) =>
  api.post(`/public/videos/${id}/quiz/submit`, { answers }).then((r) => r.data)

// ── Owner management APIs ────────────────────────────────
export const getOwnerDashboard = () =>
  api.get('/owner/dashboard').then((r) => r.data)

export const getVideos = (params = {}) =>
  api.get('/videos', { params }).then((r) => r.data)

export const getVideoById = (id) =>
  api.get(`/videos/${id}`).then((r) => r.data)

export const getOwnerTranscript = (id) =>
  api.get(`/videos/${id}/transcript`).then((r) => r.data)

export const getOwnerStreamToken = (id) =>
  api.get(`/videos/${id}/stream-token`).then((r) => r.data)

export const getVideoStream = (id) =>
  `${API_BASE_URL}/videos/stream/${id}`

export const uploadVideo = (formData, onUploadProgress) =>
  api
    .post('/videos/upload', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 0,
      onUploadProgress,
    })
    .then((r) => r.data)

export const updateVideo = (id, payload) =>
  api.patch(`/videos/${id}`, payload).then((r) => r.data)

export const publishVideo = (id) =>
  api.post(`/videos/${id}/publish`).then((r) => r.data)

export const unpublishVideo = (id) =>
  api.post(`/videos/${id}/unpublish`).then((r) => r.data)

export const retryVideo = (id) =>
  api.post(`/videos/${id}/retry`).then((r) => r.data)

export const generateVideoSummary = (id) =>
  api.post(`/videos/${id}/summary`).then((r) => r.data)

export const deleteVideo = (id) =>
  api.delete(`/videos/${id}`).then((r) => r.data)

export const getVideoStatus = (id) =>
  api.get(`/videos/${id}/status`).then((r) => r.data)

// Owner: (re)generate a video's quiz and/or flashcards without reprocessing the video.
// force=false reuses existing material; force=true replaces only this video's material.
export const generateStudyMaterials = (id, options = {}) =>
  api.post(`/videos/${id}/study-materials`, options).then((r) => r.data)

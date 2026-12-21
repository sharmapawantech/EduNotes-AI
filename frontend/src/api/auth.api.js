// src/api/auth.api.js
import api from './axios'

export const login = (creds) => api.post('/users/login', creds).then((r) => r.data)
export const getMe = (token) =>
  api
    .get('/users/me', token ? { headers: { Authorization: `Bearer ${token}` } } : undefined)
    .then((r) => r.data)
export const initPublicSession = () => api.post('/public/session').then((r) => r.data)

/** Extract a human-readable message from the backend error envelope. */
export const apiErrorMessage = (err, fallback) =>
  err?.response?.data?.error?.message ||
  err?.response?.data?.detail ||
  fallback

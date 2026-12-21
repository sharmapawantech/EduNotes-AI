// src/api/axios.js
import axios from 'axios'
import { useAuthStore } from '../store/authStore'

export const API_ROOT = (import.meta.env.VITE_API_URL || '').replace(/\/+$/, '')
export const API_BASE_URL = `${API_ROOT}/api/v1`

const api = axios.create({
  baseURL: API_BASE_URL,
  timeout: 60_000,
  withCredentials: true,
  headers: {
    'Content-Type': 'application/json',
  },
})

api.interceptors.request.use(
  (config) => {
    const { token, visitorSession } = useAuthStore.getState()
    if (token) {
      config.headers.Authorization = `Bearer ${token}`
    }
    if (visitorSession && !token) {
      config.headers['X-Visitor-Session'] = visitorSession
    }
    return config
  },
  (error) => Promise.reject(error)
)

api.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error.response?.status
    const url = error.config?.url || ''
    const isAuthAttempt = url.includes('/users/login') || url.includes('/users/register')
    const hasToken = !!useAuthStore.getState().token
    // Only clear session and redirect when an authenticated owner token becomes invalid.
    if (status === 401 && hasToken && !isAuthAttempt) {
      useAuthStore.getState().logout()
      if (window.location.pathname.startsWith('/owner')) {
        window.location.href = '/login'
      }
    }
    return Promise.reject(error)
  }
)

export default api

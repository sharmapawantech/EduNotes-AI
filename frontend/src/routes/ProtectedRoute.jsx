// src/routes/ProtectedRoute.jsx
import { Navigate, useLocation } from 'react-router-dom'
import { useAuthStore } from '../store/authStore'
import { LoadingScreen } from '../components/common/LoadingScreen'

export function ProtectedRoute({ children }) {
  const { token, isReady } = useAuthStore() // fix: MED-8 / PROD-6 — now consumes isReady
  const location = useLocation()

  // Wait for Zustand to rehydrate from localStorage before evaluating auth.
  // Without this, a valid session causes a flash-to-login on every cold load.
  if (!isReady) {
    return <LoadingScreen label="Authenticating…" />
  }

  if (!token) {
    return <Navigate to="/login" state={{ from: location }} replace />
  }

  return children
}

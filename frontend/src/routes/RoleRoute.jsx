// src/routes/RoleRoute.jsx
import { Navigate } from 'react-router-dom'
import { useAuthStore } from '../store/authStore'

export function RoleRoute({ role, children }) {
  const { user, token } = useAuthStore()
  if (!token) return <Navigate to="/login" replace />
  const allowed = Array.isArray(role) ? role : [role]
  if (!allowed.includes(user?.role)) {
    return <Navigate to="/" replace />
  }
  return children
}

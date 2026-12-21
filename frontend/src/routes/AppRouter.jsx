// src/routes/AppRouter.jsx
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { ProtectedRoute } from './ProtectedRoute'
import { RoleRoute } from './RoleRoute'
import { PublicLayout } from '../layouts/PublicLayout'
import { AppShell } from '../layouts/AppShell'

// Public pages
import { HomePage } from '../pages/public/HomePage'
import { ExplorePage } from '../pages/public/ExplorePage'
import { FolderViewPage } from '../pages/public/FolderViewPage'
import { VideoPlayer } from '../pages/public/VideoPlayerPage'

// Auth
import { Login } from '../pages/auth/Login'

// Owner pages
import { OwnerDashboard } from '../pages/owner/OwnerDashboard'
import { OwnerFolders } from '../pages/owner/OwnerFolders'
import { OwnerVideos } from '../pages/owner/OwnerVideos'
import { OwnerUpload } from '../pages/owner/OwnerUpload'

export function AppRouter() {
  return (
    <BrowserRouter>
      <Routes>
        {/* Owner login (public registration disabled) */}
        <Route path="/login" element={<Login />} />
        <Route path="/register" element={<Navigate to="/login" replace />} />

        {/* Public visitor experience (no login required) */}
        <Route element={<PublicLayout />}>
          <Route path="/" element={<HomePage />} />
          <Route path="/explore" element={<ExplorePage />} />
          <Route path="/videos" element={<Navigate to="/explore" replace />} />
          <Route path="/folders/:id" element={<FolderViewPage />} />
          <Route path="/learn/video/:id" element={<VideoPlayer />} />
        </Route>

        {/* Owner-only studio */}
        <Route
          path="/owner"
          element={
            <ProtectedRoute>
              <RoleRoute role="admin">
                <AppShell />
              </RoleRoute>
            </ProtectedRoute>
          }
        >
          <Route index element={<OwnerDashboard />} />
          <Route path="videos" element={<OwnerVideos />} />
          <Route path="folders" element={<OwnerFolders />} />
          <Route path="upload" element={<OwnerUpload />} />
        </Route>

        {/* Legacy multi-user route redirects */}
        <Route path="/admin/*" element={<Navigate to="/owner" replace />} />
        <Route path="/teacher/*" element={<Navigate to="/owner" replace />} />
        <Route path="/dashboard" element={<Navigate to="/owner" replace />} />

        {/* Fallback */}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  )
}

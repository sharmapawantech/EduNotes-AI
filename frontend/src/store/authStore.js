// src/store/authStore.js
import { create } from 'zustand'
import { persist, createJSONStorage } from 'zustand/middleware'

export const useAuthStore = create(
  persist(
    (set, get) => ({
      token: null,
      user: null,
      visitorSession: null,
      isReady: false,

      setAuth: (token, user) => set({ token, user }),
      setUser: (user) => set({ user }),
      setVisitorSession: (visitorSession) => set({ visitorSession }),
      logout: () => set({ token: null, user: null }),

      isOwner: () => {
        const { user } = get()
        return user?.role === 'admin'
      },
      isAdmin: () => get().isOwner(),

      setReady: () => set({ isReady: true }),
    }),
    {
      name: 'edunotes-auth',
      storage: createJSONStorage(() => localStorage),
      partialize: (state) => ({
        token: state.token,
        user: state.user,
        visitorSession: state.visitorSession,
      }),
      onRehydrateStorage: () => (state) => {
        state?.setReady()
      },
    }
  )
)

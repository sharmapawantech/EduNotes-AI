// src/hooks/useAuth.js
import { useEffect } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import { useAuthStore } from '@/store/authStore'
import { login, getMe, apiErrorMessage } from '@/api/auth.api'

export function useAuth() {
  const { token, user, setAuth, setUser, logout: storeLogout } = useAuthStore()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const loginMutation = useMutation({
    mutationFn: login,
    onSuccess: async (data) => {
      try {
        const { access_token } = data
        const me = await getMe(access_token)
        if (me.role !== 'admin') {
          storeLogout()
          toast.error('Owner access required.')
          return
        }
        setAuth(access_token, me)
        queryClient.setQueryData(['me'], me)
        const firstName = (me.full_name || 'Owner').split(' ')[0]
        toast.success(`Welcome back, ${firstName}!`)
        navigate('/owner')
      } catch (err) {
        storeLogout()
        toast.error(apiErrorMessage(err, 'Could not load owner profile.'))
      }
    },
    onError: (err) => {
      const msg = apiErrorMessage(err, 'Invalid email or password.')
      toast.error(msg)
    },
  })

  const meQuery = useQuery({
    queryKey: ['me'],
    queryFn: () => getMe(),
    enabled: !!token,
    staleTime: 5 * 60 * 1000,
    retry: false,
  })

  useEffect(() => {
    if (meQuery.data) {
      setUser(meQuery.data)
    }
  }, [meQuery.data, setUser])

  const logout = () => {
    storeLogout()
    queryClient.clear()
    toast.success('Signed out')
    navigate('/')
  }

  return {
    user,
    token,
    isAuthenticated: !!token && !!user,
    isOwner: !!token && user?.role === 'admin',
    isLoading: loginMutation.isPending || meQuery.isLoading,
    login: loginMutation.mutate,
    logout,
  }
}

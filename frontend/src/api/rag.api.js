// src/api/rag.api.js
import api from './axios'

export const ragChat = ({ query, video_id, conversation_id, top_k = 5 }) =>
  api
    .post('/chat', {
      query,
      video_id: video_id ? Number(video_id) : undefined,
      conversation_id: conversation_id ? Number(conversation_id) : undefined,
      top_k,
    })
    .then((r) => r.data)

export const getConversations = (video_id) =>
  api
    .get('/chat/conversations', { params: video_id ? { video_id: Number(video_id) } : {} })
    .then((r) => r.data)

export const getConversation = (conversationId) =>
  api.get(`/chat/conversations/${conversationId}`).then((r) => r.data)

export const getRagDays = () => api.get('/chat/days').then((r) => r.data)

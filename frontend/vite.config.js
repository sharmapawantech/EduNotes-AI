import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'
import { fileURLToPath } from 'url'

// fix: CLEAN-7 — __dirname is not defined in ESM ("type": "module") projects.
// Use import.meta.url to reconstruct it portably across Node versions.
const __dirname = fileURLToPath(new URL('.', import.meta.url))

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        // NO REWRITE - backend expects /api/v1 prefix
      },
    },
  },
})

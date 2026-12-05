import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Dev: Vite on 127.0.0.1:5173, API (python -m app) on 127.0.0.1:5070.
export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: { '/api': 'http://127.0.0.1:5070', '/auth': 'http://127.0.0.1:5070' },
  },
  preview: { host: '127.0.0.1' },
})
